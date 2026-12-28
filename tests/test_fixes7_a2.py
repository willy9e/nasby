"""What a scan lists and what it forgets, and a locked folder or drive that's reached or changed in a second way. The test
of each fault failed before its fix. Some beside them hold what was right before, and is to stay so."""
import errno
import json
import os
import stat
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: the scans here list nothing of what other tests left."""
    from onenas import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _file(rel, body=b"x", **cols):
    """A file on the disk that Nasby knows, as after a scan a minute ago, with what somebody gave it (tags, say). Its number."""
    from onenas import db, scanner
    _write(rel, body)
    cols = {"status": "done", **cols}
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute(f"UPDATE items SET seen_at = now() - interval '1 minute', {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s", (*cols.values(), i))
    return i


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _scan(sub=None):
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.scan(c, sub)


def _known():
    """What Nasby knows: each file's number and tags, by its path."""
    return {r["path"]: (r["id"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items ORDER BY path")}


def _account(cl, name, role="editor", **more):
    """Another account, signed in."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- a folder that's left out in Settings
LEFT_OUT = "Apps data is one of the folders to leave out (Settings → Drives & folders), so a file that's moved there would lose its tags and drop out of search"


def test_what_onenas_knows_isnt_moved_to_where_scans_dont_look(cl, monkeypatch):
    """A file moved in Browse into one of the folders to leave out was gone from every list after the next scan, with its
    tags, its place in albums and its earlier versions, and nobody was told. So was a folder with such files in it, and
    one moved by asking, or in Review to a place picked there. "Move to…" offered those folders."""
    from onenas import config, db, scanner
    will = _file("Docs/will.pdf", b"%PDF my will", tags=["will", "keep"])
    _file("Papers/Deeds/deed.pdf", tags=["house"])
    os.makedirs(_full("Apps data/Sync")), os.makedirs(_full("Media"))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Apps data"])
    was = _known()
    for body, what in (({"item_ids": [will]}, "Docs/will.pdf"), ({"folders": ["Papers/Deeds"]}, "Papers/Deeds")):
        for to in ("Apps data", "Apps data/Sync"):
            r = cl.post("/api/fs/move", json={**body, "to": to})
            assert r.status_code == 200 and r.json() == {"moved": 0, "errors": [f"{what}: {LEFT_OUT}"]}, r.text
    # by asking
    for said in ("move the will into Apps data", 'move the will into "Apps data/Sync"', "move the will into Apps data/New"):
        for r in (cl.post("/api/ask/plan", json={"text": said}), cl.post("/api/ask/apply", json={"text": said, "ids": [will]})):
            assert r.status_code == 400 and r.json()["detail"] == LEFT_OUT, (said, r.text)
    # and in Review, where somebody picks another place than the one that's suggested
    [s] = _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, 'Docs/will.pdf', 'Papers/will.pdf', 0.9, 'x') RETURNING id", will)
    for to in ("Apps data/", "Apps data/Sync/last will.pdf"):
        r = cl.post(f"/api/suggestions/{s['id']}/approve", json={"to_path": to})
        assert r.status_code == 400 and r.json()["detail"] == LEFT_OUT, r.text
    _scan()
    assert _known() == was and _rows("SELECT 1 FROM moves") == []
    assert os.path.isfile(_full("Docs/will.pdf")) and os.path.isfile(_full("Papers/Deeds/deed.pdf")) and os.listdir(_full("Apps data")) == ["Sync"]
    # "Move to…" doesn't offer such a folder any more. The other boxes do: what a phone or an upload link sends may land there
    assert cl.get("/api/folders?depth=4").json() == ["Apps data", "Apps data/Sync", "Docs", "Media", "Papers", "Papers/Deeds"]
    assert cl.get("/api/folders?depth=4&scanned=1").json() == ["Docs", "Media", "Papers", "Papers/Deeds"]
    with db.connect() as c:                     # nor is the AI offered one to file into
        assert scanner.filing_folders(c) == ["Docs", "Media", "Papers", "Papers/Deeds"]
    # where it does go, it goes as before
    assert cl.post("/api/fs/move", json={"item_ids": [will], "folders": ["Papers/Deeds"], "to": "Media"}).json() == {"moved": 2, "errors": []}
    # what waits in Review for a file that has been moved since goes by where the file is now, and can be approved
    assert cl.post(f"/api/suggestions/{s['id']}/approve", json={"to_path": "Papers/"}).status_code == 200
    assert os.path.isfile(_full("Papers/will.pdf")) and not os.path.exists(_full("Media/will.pdf"))


def test_a_folder_doesnt_get_the_place_of_one_thats_left_out(cl, monkeypatch):
    """One of the folders to leave out can be gone from the disk, and stay on the list in Settings. A folder that was renamed or
    moved to its very place in Browse, or put there in Review, was left out from then on, and the next scan forgot its files."""
    from onenas import config
    will = _file("Docs/will.pdf", tags=["will"])
    _file("Papers/Old/deed.pdf", tags=["house"]), _file("Media/film.mkv")
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Old", "Media/Cache"])
    was = _known()
    why = LEFT_OUT.replace("Apps data", "Old")
    r = cl.post("/api/fs/rename", json={"path": "Docs", "name": "Old"})
    assert (r.status_code, r.json().get("detail")) == (400, why), r.text
    assert cl.post("/api/fs/move", json={"folders": ["Papers/Old"], "to": ""}).json() == {"moved": 0, "errors": [f"Papers/Old: {why}"]}
    [s] = _rows("INSERT INTO suggestions (item_id, from_path, to_path, folder, confidence, reason) VALUES (%s, 'Docs', 'Papers/Docs', true, 0.9, 'x') RETURNING id", will)
    r = cl.post(f"/api/suggestions/{s['id']}/approve", json={"to_path": "Media/Cache"})
    assert (r.status_code, r.json().get("detail")) == (400, LEFT_OUT.replace("Apps data", "Media/Cache")), r.text
    assert _scan() == 3 and _known() == was
    # a name that's taken is said to be, and beside a folder that's there it goes as ever
    os.makedirs(_full("Old"))
    assert cl.post("/api/fs/rename", json={"path": "Docs", "name": "Old"}).status_code == 409
    assert cl.post("/api/fs/move", json={"folders": ["Papers/Old"], "to": ""}).json() == {"moved": 1, "errors": []}
    assert _scan() == 3 and sorted(_known()) == ["Docs/will.pdf", "Media/film.mkv", "Old (2)/deed.pdf"]


def test_a_folder_doesnt_get_a_name_that_scans_pass_by(cl):
    """docker, say, or an app library's: renamed to that in Browse, a folder was gone from every list after the next scan, with its tags."""
    _file("Docs/will.pdf", tags=["will"])
    os.makedirs(_full("Empty"))
    was = _known()
    for name in ("docker", "node_modules", "Trips.lrdata"):
        r = cl.post("/api/fs/rename", json={"path": "Docs", "name": name})
        assert r.status_code == 400 and r.json()["detail"].startswith(f"Nasby passes by a folder called {name}, so the files in it would lose their tags"), r.text
    assert _scan() == 1 and _known() == was
    assert cl.post("/api/fs/rename", json={"path": "Empty", "name": "docker"}).json() == {"path": "docker"}         # nothing is known of that one


def test_what_isnt_known_goes_into_a_folder_thats_left_out_and_comes_out_again(cl, monkeypatch):
    """A phone's folder or an upload link's can be one that's left out, an app's that everything sent is for: files go
    on landing there. A folder that nothing is known of can be put there, and what's in such a folder can be moved out."""
    from onenas import config
    _file("Docs/a.txt")
    _write("Apps data/Sync/state.db"), os.makedirs(_full("Empty"))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Apps data"])
    from fastapi.testclient import TestClient
    from onenas import api
    link = cl.post("/api/upload-links", json={"folder": "Apps data"})
    assert link.status_code == 200, link.text
    sent = TestClient(api.app).put(f"/u/{link.json()['url'].rsplit('/', 1)[1]}/file", params={"name": "sent.txt"}, content=b"sent")
    assert sent.status_code == 200 and os.path.isfile(_full("Apps data/sent.txt")), sent.text
    assert cl.post("/api/phone", json={"name": "iPhone", "folder": "Apps data/Phone"}).status_code == 200
    r = cl.post("/api/fs/upload", params={"path": "Apps data", "name": "put.txt"}, content=b"hello")
    assert r.status_code == 200 and os.path.isfile(_full("Apps data/put.txt")), r.text
    assert cl.post("/api/fs/move", json={"folders": ["Empty"], "to": "Apps data"}).json() == {"moved": 1, "errors": []}
    assert cl.post("/api/fs/move", json={"folders": ["Apps data/Sync"], "to": "Docs"}).json() == {"moved": 1, "errors": []}
    _scan()
    assert sorted(_known()) == ["Docs/Sync/state.db", "Docs/a.txt"] and os.path.isdir(_full("Apps data/Empty"))


def test_nothing_is_moved_into_the_nas_own_recycle_bin(cl):
    """Nor into the bin a NAS keeps in a shared folder and empties by itself, when its path is given by hand. (Refused
    since 0.29.0 already: this holds it.)"""
    will = _file("Docs/will.pdf", tags=["will"])
    _file("Papers/deed.pdf")
    os.makedirs(_full("Docs/#recycle")), os.makedirs(_full("#recycle"))
    for to in ("#recycle", "Docs/#recycle"):
        for body in ({"item_ids": [will]}, {"folders": ["Papers"]}):
            r = cl.post("/api/fs/move", json={**body, "to": to})
            assert r.status_code == 400 and r.json()["detail"] == "The NAS keeps that folder for itself", r.text
    assert os.listdir(_full("#recycle")) == os.listdir(_full("Docs/#recycle")) == [] and sorted(_known()) == ["Docs/will.pdf", "Papers/deed.pdf"]


# ---------------------------------------------------------------- a part of the files that's away while a scan passes
@pytest.fixture()
def usb(cl, monkeypatch):
    """A drive beside the main folder, which the scan comes to after it."""
    from onenas import storage
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Usb", "path": "/mnt/Usb"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    _file("Usb/x.txt")


def _told(cl):
    """What Nasby is on hold for, what it says is gone, and what Status says it couldn't read."""
    return ((cl.get("/api/changes").json()["hold"] or {}).get("by"), sorted(r["path"] for r in _rows("SELECT path FROM file_events WHERE kind = 'deleted'")),
            [e["path"] for e in cl.get("/api/stats").json()["errors"]])


def _scan_without(monkeypatch, *folders, sub=None):
    """A scan that doesn't find these folders: they're put aside before it starts on the files, and back when it has been through
    all of them. What it looked into after that, each time it listed the files again."""
    from onenas import scanner
    walk, aside, looks = scanner.walk, os.path.normpath(_full("")) + "-aside", []

    def later(root, skip_paths=(), *a, **k):
        looks.append(sorted(set(os.listdir(_full(""))) - set(skip_paths)))
        yield from walk(root, skip_paths, *a, **k)

    def meanwhile(*a, **k):
        monkeypatch.setattr(scanner, "walk", later)
        for d in folders:
            os.renames(_full(d), os.path.join(aside, d))
        yield from walk(*a, **k)
        for d in folders:
            os.renames(os.path.join(aside, d), _full(d))
    monkeypatch.setattr(scanner, "walk", meanwhile)
    n = _scan(sub)
    monkeypatch.setattr(scanner, "walk", walk)
    return n, looks


def test_a_folder_thats_back_before_the_scan_is_through_isnt_forgotten(cl, usb, monkeypatch):
    """One folder of the main folder wasn't there when the scan passed, and one on the drive beside it: the drive gave back
    some of its folders and not the others, or they were put aside for a moment. All was back when the scan was through.
    What a scan doesn't meet though it's on the disk was taken for what's left out on purpose, as long as the rest of the
    main folder was there: every such file was forgotten, with its tags and earlier versions, and nobody was told."""
    for i in range(25):
        _file(f"Docs/{i:02d}.txt", tags=["tax"]), _file(f"Photos/{i:02d}.jpg"), _file(f"Usb/Films/{i:02d}.mkv", tags=["film"])
    _file("Usb/Music/a.mp3"), _file("Top.txt", tags=["top"])
    assert _scan() == 78
    before = _known()
    n, looks = _scan_without(monkeypatch, "Docs", "Usb/Films")
    assert n == 28 and _known() == before and _told(cl) == (None, [], [])
    assert looks == [["Docs", "Usb"]]                   # one more look, at the folders that such files are in and no others
    n, looks = _scan_without(monkeypatch)               # and none when nothing was passed by
    assert n == 78 and looks == [] and _known() == before


def test_nor_by_a_look_at_one_folder(cl, usb, monkeypatch):
    """The inbox is looked at by itself, every few seconds: what was away in it for that moment and is back stays known as well."""
    for i in range(3):
        _file(f"Inbox/Scans/{i}.pdf", tags=["tax"])
    _file("Inbox/a.txt"), _file("Docs/b.txt")
    before = _known()
    assert _scan_without(monkeypatch, "Inbox/Scans", sub="Inbox")[0] == 1
    assert _known() == before and _told(cl) == (None, [], [])


def test_what_a_scan_leaves_out_on_purpose_still_goes_when_a_folder_was_away(cl, usb, monkeypatch):
    """What's passed by for its name or as a program's own goes on leaving the index without a word, in the same scan."""
    from onenas import config
    for i in range(25):
        _file(f"Docs/{i:02d}.txt", tags=["tax"]), _file(f"Usb/Films/{i:02d}.mkv")
    _file("Docs/site/node_modules/a.js"), _file("Usb/Films/.cache/b.bin"), _file("Photos/a.jpg")
    before = _known()
    monkeypatch.setattr(config, "EXCLUDE", [*config.EXCLUDE, "node_modules", ".cache"])
    n, looks = _scan_without(monkeypatch, "Docs", "Usb/Films")
    kept = {p: v for p, v in before.items() if "node_modules" not in p and ".cache" not in p}
    assert n == 2 and _known() == kept and len(kept) == 52 and _told(cl) == (None, [], [])


# ---------------------------------------------------------------- a drive or an encrypted folder inside the main folder
def _mounted(monkeypatch, *rels):
    """What's mounted inside the files, as Nasby's own container lists it: a stand-in for /proc/self/mountinfo."""
    from onenas import config, storage
    at = lambda rel: os.path.join(config.DATA_ROOT, rel).rstrip("/").replace(" ", "\\040")
    lines = ["22 28 0:21 / /proc rw,nosuid - proc proc rw", f"30 29 8:1 / {at('')} rw,relatime - ext4 /dev/sda1 rw",
             *(f"{31 + n} 30 0:{50 + n} / {at(rel)} rw,relatime - ecryptfs /volume1/@share{n}@ rw" for n, rel in enumerate(rels))]
    listed = config.DATA_ROOT.rstrip("/") + "-mounts"
    with open(listed, "w") as f:
        f.write("\n".join(lines) + "\n")
    monkeypatch.setattr(storage, "MOUNTS", listed)


def _reachable():
    """The files that the jobs open: not those that Nasby goes on knowing though they can't be got at."""
    from onenas import db, scanner
    with db.connect() as c:
        return sorted(r["path"] for r in c.execute(f"SELECT path FROM items WHERE true{scanner.reachable_sql(c)}"))


def _aside(rel, back=False):
    """Takes what's in this folder away, as a drive or an encrypted folder does that isn't mounted: the empty folder stays. Or puts it `back`."""
    aside = os.path.normpath(_full("")) + "-aside-" + rel.replace("/", "-")
    if back:
        os.rmdir(_full(rel)) if os.path.isdir(_full(rel)) else None
        os.rename(aside, _full(rel))
    else:
        os.rename(_full(rel), aside), os.mkdir(_full(rel))


def test_an_encrypted_folder_that_isnt_unlocked_keeps_what_onenas_knows(cl, monkeypatch):
    """An encrypted shared folder, or another disk, lies as a folder inside the main folder. After a restart it isn't unlocked
    yet, and comes up empty. The first scan forgot everything about its files: tags, albums, people and earlier versions.
    Back again, they were listed as new and bare, and with fewer than 200 of them nobody was even told."""
    for i in range(5):
        _file(f"Private share/p{i}.txt", tags=["tax", "keep"])
    _file("Docs/a.txt"), _file("Docs/b.txt")
    _mounted(monkeypatch, "Private share")
    assert _scan() == 7
    before = _known()
    _aside("Private share"), _mounted(monkeypatch)
    for n in range(4):                                  # for as long as it's away, not for a scan or two
        if n == 2:
            os.rmdir(_full("Private share"))            # some take the folder itself away
        assert _scan() == 2 and _known() == before, n
        hold, gone, said = _told(cl)
        assert (hold, gone, said) == (None, [], ["Private share"]), n
    why = cl.get("/api/stats").json()["errors"][0]["error"]
    assert "a drive or an encrypted folder of its own" in why and "wasn't connected or unlocked" in why and "Restart Nasby" in why and "kept" in why
    assert _reachable() == ["Docs/a.txt", "Docs/b.txt"]             # nothing reads them meanwhile: they'd be taken for empty, or gone
    # What arrives meanwhile lands in the empty folder underneath. It's there, but it says nothing about the files that aren't
    _file("Private share/Phone/new.jpg")
    for n in range(2):
        assert _scan() == 3 and {p: v for p, v in _known().items() if p in before} == before, n
        assert _told(cl) == (None, [], ["Private share"]) and _reachable() == ["Docs/a.txt", "Docs/b.txt"]
    os.remove(_full("Private share/Phone/new.jpg")), os.rmdir(_full("Private share/Phone"))
    _aside("Private share", back=True), _mounted(monkeypatch, "Private share")
    assert _scan() == 7 and _known() == before and _told(cl) == (None, ["Private share/Phone/new.jpg"], []) and len(_reachable()) == 7
    _rows("DELETE FROM file_events RETURNING id")
    # what's deleted from it while it's there is forgotten as ever
    os.remove(_full("Private share/p0.txt"))
    assert _scan() == 6 and _told(cl) == (None, ["Private share/p0.txt"], []) and len(_known()) == 6


def test_a_drive_inside_the_main_folder_thats_gone_for_good_can_be_forgotten(cl, monkeypatch):
    """It's kept until the owner says otherwise: leaving the folder out in Settings forgets it, as Status says. And a folder
    that was a drive of its own once and is an ordinary one now is treated as one: what's deleted from it is gone."""
    from onenas import config
    for i in range(5):
        _file(f"Old disk/{i}.txt"), _write(f"Was a disk/{i}.txt")       # one of them is new: the scan that first finds it there lists its files
    _file("Docs/a.txt")
    _mounted(monkeypatch, "Old disk", "Was a disk")
    assert _scan() == 11
    _aside("Old disk"), _mounted(monkeypatch)                       # one is gone, the other's files are in a folder of the main one now
    for n in (1, 2, 3, 4):
        os.remove(_full(f"Was a disk/{n}.txt"))
    assert _scan() == 2 and len(_known()) == 7
    assert _told(cl) == (None, [f"Was a disk/{n}.txt" for n in (1, 2, 3, 4)], ["Old disk"])
    os.remove(_full("Was a disk/0.txt"))                            # nothing holds on to it from here on either
    assert _scan() == 1 and sorted(_known()) == ["Docs/a.txt", *(f"Old disk/{i}.txt" for i in range(5))]
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Old disk"])
    assert _scan() == 1 and sorted(_known()) == ["Docs/a.txt"] and _told(cl)[2] == []
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    assert _scan() == 1 and _told(cl)[2] == [] and _rows("SELECT value FROM state WHERE key = 'mounts_inside' AND value <> '[]'") == []


def test_a_big_encrypted_folder_is_asked_about_with_the_main_folder_as_ever(cl, monkeypatch):
    """Where it holds most of what's in the main folder, Nasby goes on hold with the question, as it did: that keeps the
    off-site copy of it too. Carrying on from there says that the files were taken out, and that holds for this folder too."""
    from onenas import changes, db
    _rows("""INSERT INTO items (path, name, ext, size, mtime, seen_at, tags)
             SELECT 'Vault/' || n || '.txt', n || '.txt', '.txt', 1, now(), now() - interval '1 minute', '{tax}' FROM generate_series(1, 205) n RETURNING id""")
    _file("Docs/a.txt"), _file("Docs/b.txt")
    os.makedirs(_full("Vault"))
    _mounted(monkeypatch)
    with db.connect() as c:
        db.set_state(c, "mounts_inside", json.dumps({"Vault": "2026-12-01T00:00:00+00:00"}))
    before = _known()
    for n in range(2):
        assert _scan() == 2 and _known() == before and len(before) == 207 and _told(cl)[:2] == ("main", []), n
    with db.connect() as c:
        assert list(json.loads(db.get_state(c, "mounts_inside"))) == ["Vault"]          # it's still known for what it is
        changes.release(c)
    assert _scan() == 2 and sorted(_known()) == ["Docs/a.txt", "Docs/b.txt"]
    hold, gone, said = _told(cl)
    assert (hold, len(gone), said) == (None, 205, [])
    with db.connect() as c:
        assert db.get_state(c, "mounts_inside") is None


def _started():
    """Nasby has just started: the worker's look before its first scan."""
    from onenas import db, scanner
    with db.connect() as c:
        scanner.look_first(c)


def test_a_folder_at_the_top_thats_empty_when_onenas_starts_is_kept_for_two_scans(cl, usb, monkeypatch):
    """Where Nasby can't tell that a folder is a drive of its own (it was never there at a scan since this is written down),
    one at the top that has lost all its files when Nasby starts is kept for two scans' time. A drive that wasn't up yet
    is back by then. A folder that somebody emptied or deleted is forgotten after that, and What changed says so."""
    from onenas import config, db
    for i in range(25):
        _file(f"Share/{i:02d}.txt", tags=["tax"]), _file(f"Usb/Films/{i:02d}.mkv", tags=["film"]), _file(f"Docs/{i:02d}.txt")
    for i in range(3):
        _file(f"Few/{i}.txt")
    assert _scan() == 79
    before = _known()
    _aside("Share"), _aside("Usb/Films"), _aside("Few")
    _started()
    few = [f"Few/{i}.txt" for i in range(3)]                        # a few files cleared out by hand are gone at once, as ever
    assert _scan() == 26 and _known() == {p: v for p, v in before.items() if p not in few}
    assert _told(cl) == (None, few, ["Share", "Usb/Films"])
    why = cl.get("/api/stats").json()["errors"][0]["error"]
    assert why.startswith("Came up empty when Nasby started") and "is kept for 2 hours" in why and "Restart Nasby" in why
    assert all(p.startswith(("Docs/", "Usb/x")) for p in _reachable())
    assert _scan("Share") == 0 and _scan("Usb/Films") == 0 and len(_known()) == 76         # nor does a look at one of them forget it meanwhile
    assert _told(cl) == (None, few, ["Share", "Usb/Films"])
    _aside("Share", back=True)                                      # one was a drive that's up now
    _file("Usb/Films/new.mkv")                                      # and something new in the other doesn't say that the rest is there
    assert _scan() == 52 and _told(cl) == (None, few, ["Usb/Films"])
    with db.connect() as c:                                         # that one is still empty two scans' time later
        at = json.loads(db.get_state(c, "folders_empty"))
        assert list(at) == ["Usb/Films"]
        c.execute("UPDATE state SET value = %s WHERE key = 'folders_empty'", (json.dumps({"Usb/Films": "2026-01-01T00:00:00+00:00"}),))
    assert 2 * config.SCAN_INTERVAL_MIN < 60 * 24
    films = [f"Usb/Films/{i:02d}.mkv" for i in range(25)]
    assert _scan() == 52 and {p: v for p, v in _known().items() if p in before} == {p: v for p, v in before.items() if p not in [*few, *films]}
    assert "Usb/Films/new.mkv" in _known() and _told(cl) == (None, sorted([*few, *films]), [])
    with db.connect() as c:
        assert db.get_state(c, "folders_empty") is None


def test_a_folder_emptied_while_onenas_runs_is_forgotten_by_the_next_scan(cl):
    """As ever: it sees what was mounted when it started, so a folder that loses its files later was emptied by somebody. The
    alarm for files deleted in bulk goes by what the scan says is gone, and isn't to hear of it two hours late."""
    for i in range(25):
        _file(f"Share/{i:02d}.txt"), _file(f"Docs/{i:02d}.txt")
    _started()
    assert _scan() == 50                                            # the first scan since the start is over
    _aside("Share")
    assert _scan() == 25 and not [p for p in _known() if p.startswith("Share/")]
    hold, gone, said = _told(cl)
    assert (hold, len(gone), said) == (None, 25, [])


def test_a_folder_renamed_over_the_network_isnt_waited_for(cl, usb, monkeypatch):
    """Its files aren't away: the scan finds them under the new name, and what was known at the old one goes at once, as it
    always has. Also when it's an encrypted folder that got another name."""
    for i in range(25):
        _file(f"Usb/Films/{i:02d}.mkv", f"film {i}".encode()), _file(f"Private share/{i:02d}.txt", f"paper {i}".encode()), _file(f"Docs/{i:02d}.txt")
    _mounted(monkeypatch, "Private share")
    assert _scan() == 76
    os.rename(_full("Usb/Films"), _full("Usb/Movies")), os.rename(_full("Private share"), _full("Papers"))
    _mounted(monkeypatch, "Papers")
    _started()
    assert _scan() == 76 and not [p for p in _known() if p.startswith(("Usb/Films/", "Private share/"))]
    hold, gone, said = _told(cl)
    assert (hold, len(gone), said) == (None, 50, [])
    from onenas import db
    with db.connect() as c:
        assert list(json.loads(db.get_state(c, "mounts_inside"))) == ["Papers"] and db.get_state(c, "folders_empty") is None


# ---------------------------------------------------------------- the lock of a folder that's gone
def _lock_left(cl, rel):
    """A folder that was locked, and then deleted over the network: its lock stays on the list."""
    os.makedirs(_full(rel))
    assert cl.post("/api/locked", json={"path": rel}).status_code == 200
    os.rmdir(_full(rel))
    assert rel in cl.get("/api/locked").json()["folders"]


def test_nothing_takes_the_place_of_a_locked_folder_thats_gone(cl):
    """The lock of a folder that was deleted over the network stays, so that the folder is locked again when it's back. One
    that was renamed or moved to its place in Browse was locked without a word, and the next scan took its files off every
    list, with their tags. The owner reads why not, and how to stop that lock. Another account only that the name can't be
    used: what's locked is the owner's business."""
    _lock_left(cl, "Vault"), _lock_left(cl, "Archive/Deeds"), _lock_left(cl, "Archive/Wills")
    _file("Papers/will.pdf", tags=["keep"]), _file("Other/Deeds/house.pdf", tags=["keep"])
    wills, notes = _file("Other/Wills", tags=["keep"]), _file("Archive/notes", tags=["keep"])       # files can have a folder's name
    before = _known()
    ed = _account(cl, "Ed")

    def tried(who):
        """What each way to give something that name answers: a folder's and a file's new name, a move of each, a new folder."""
        moved = who.post("/api/fs/move", json={"folders": ["Other/Deeds"], "item_ids": [wills], "to": "Archive"})
        assert moved.status_code == 200 and moved.json()["moved"] == 0, moved.text
        said = [who.post("/api/fs/rename", json={"path": "Papers", "name": "Vault"}), who.post("/api/fs/rename", json={"item_id": notes, "name": "Deeds"}),
                who.post("/api/fs/folder", json={"path": "", "name": "Vault"}), who.post("/api/fs/folder", json={"path": "Archive", "name": "Wills"})]
        assert [r.status_code for r in said] == [400] * 4, [r.text for r in said]
        return [r.json()["detail"] for r in said] + [e.split(": ", 1)[1] for e in moved.json()["errors"]]
    owner = tried(cl)
    assert len(owner) == 6 and all("is still locked" in s and "“Stop locking”" in s for s in owner), owner
    assert "The folder Vault " in owner[0] and "The folder Archive/Deeds " in owner[1]
    assert tried(ed) == ["That name can't be used here"] * 6
    assert _scan() == 4 and _known() == before and os.path.isdir(_full("Papers")) and os.path.isfile(_full("Other/Wills"))
    # The way that the owner reads: Browse shows a locked folder that's there, with Stop locking in its menu
    os.makedirs(_full("Vault"))
    assert [f["locked"] for f in cl.get("/api/browse").json()["folders"] if f["name"] == "Vault"] == [True]
    assert cl.post("/api/locked/remove", json={"path": "Vault", "password": TEST_PASSWORD}).json()["folders"] == ["Archive/Deeds", "Archive/Wills"]
    os.rmdir(_full("Vault"))
    assert cl.post("/api/fs/rename", json={"path": "Papers", "name": "Vault"}).json() == {"path": "Vault"}
    assert _scan() == 4 and _known() == {p.replace("Papers/", "Vault/"): v for p, v in before.items()}


def test_nor_in_other_capitals(cl, monkeypatch):
    """Some disks take vault for Vault, and there the lock would go along with whatever got the name."""
    from onenas import db, files
    _lock_left(cl, "Vault"), _lock_left(cl, "Archive/Deeds")
    _file("Papers/will.pdf", tags=["keep"]), _file("Other/deeds/house.pdf", tags=["keep"])
    before = _known()
    for r in (cl.post("/api/fs/rename", json={"path": "Papers", "name": "vault"}), cl.post("/api/fs/folder", json={"path": "", "name": "VAULT"})):
        assert r.status_code == 400 and "The folder Vault is still locked" in r.json()["detail"], r.text
    r = cl.post("/api/fs/move", json={"folders": ["Other/deeds"], "to": "Archive"}).json()
    assert r["moved"] == 0 and "The folder Archive/Deeds is still locked" in r["errors"][0], r
    assert _scan() == 2 and _known() == before
    # Where the disk tells the two apart, a folder called vault that's there is another one, and goes on taking files
    os.makedirs(_full("vault"))
    monkeypatch.setattr(files, "_gone", lambda rel: os.path.basename(rel) not in os.listdir(os.path.dirname(_full(rel))))
    monkeypatch.setattr(files, "_leads", lambda rel, *a, **k: rel)          # (a Mac's disk says that it's Vault)
    with db.connect() as c:
        files._no_lock_left(c, "vault/will.pdf")
        with pytest.raises(Exception, match="The folder Vault is still locked"):
            files._no_lock_left(c, "VAULT/will.pdf")


def test_a_locked_folder_thats_there_takes_what_it_did(cl):
    """Nothing is moved into one, and its name is taken: the answers for that are as they were."""
    os.makedirs(_full("Safe"))
    assert cl.post("/api/locked", json={"path": "Safe"}).status_code == 200
    i = _file("Docs/a.txt")
    os.makedirs(_full("Docs/Safe"))
    r = cl.post("/api/fs/move", json={"item_ids": [i], "to": "Safe"})
    assert (r.status_code, r.json()["detail"]) == (400, "That's in a locked folder")
    r = cl.post("/api/fs/rename", json={"path": "Docs", "name": "Safe"})
    assert (r.status_code, r.json()["detail"]) == (409, "There's already something with that name here")
    assert cl.post("/api/fs/move", json={"folders": ["Docs/Safe"], "to": ""}).json()["moved"] == 1
    assert sorted(os.listdir(_full(""))) == ["Docs", "Safe", "Safe (2)"] and os.listdir(_full("Safe")) == []       # beside it, not into it


# ---------------------------------------------------------------- what's locked, reached in a second way
def _drives(monkeypatch, *names):
    """The drives beside the main folder, in this order and all connected, as Settings → Drives & folders saves the list:
    what's locked on one that's taken off is remembered, and scans pass by its folder until Nasby has started without it."""
    from onenas import db, locked, storage
    with db.connect() as c:
        was, now = storage.configured(c), [{"name": n, "path": f"/mnt/{n}"} for n in names]
        with c.transaction():
            db.set_state(c, "drives", json.dumps(now))
            db.set_state(c, "drives_removed", json.dumps(sorted({d["name"] for d in was} - set(names))))
            locked.volumes_chosen(c, was, now)
    monkeypatch.setattr(storage, "offline", lambda conn: [])


def _one_folder(monkeypatch, again, first):
    """The disk says that the folder `again` is the folder `first`, reached in a second way, with all that's in it: a drive
    that the NAS shows inside another one too, a folder that it has mounted once more. Until what comes back is switched off."""
    real, one, at, to = os.stat, {"on": True}, _full(again), _full(first)

    def stat(p, *a, **k):
        if one["on"] and isinstance(p, str) and (p == at or p.startswith(at + os.sep)) and os.path.lexists(to + p[len(at):]):
            p = to + p[len(at):]
        return real(p, *a, **k)
    monkeypatch.setattr(os, "stat", stat)
    return one


def _finds(who, q="passport"):
    return sorted(r["path"] for r in who.get("/api/search", params={"q": q}).json()["results"])


def _shown(who, at=""):
    """The folders that Browse lists for somebody, each with whether it's locked."""
    return {f["name"]: f["locked"] for f in who.get("/api/browse", params={"path": at}).json().get("folders", [])}


def _roads():
    from onenas import db, scanner
    with db.connect() as c:
        return scanner.locked_roads(c), scanner.main_twice(c)


def test_a_drive_locked_as_a_folder_of_another_drive_is_shut_under_its_own_name(cl, monkeypatch):
    """A drive that Nasby reaches twice: by its own name (Usb), and as a folder of another drive (Volume1/usbshare). It was
    locked there, by a version that didn't know the two for one, and stayed open under its own name: scans listed it as
    ever, other accounts found what's on it, and Browse showed it to them."""
    _drives(monkeypatch, "Volume1", "Usb")
    for at in ("Volume1/usbshare", "Usb"):
        _write(f"{at}/passport.txt", b"my passport"), _write(f"{at}/Taxes/passport copy.txt", b"the same")
    _write("Volume1/notes.txt")
    kim = _account(cl, "Kim")
    assert _scan() == 5 and cl.post("/api/locked", json={"path": "Volume1/usbshare"}).json() == {"folders": ["Volume1/usbshare"], "forgot": 2}
    _rows("UPDATE items SET tags = '{travel}' WHERE path LIKE 'Usb/%%' RETURNING id")
    was = _known()                                  # by its own name, and what it was given there since
    assert sorted(was) == ["Usb/Taxes/passport copy.txt", "Usb/passport.txt", "Volume1/notes.txt"]
    _one_folder(monkeypatch, "Volume1/usbshare", "Usb")             # as the disk has said all along
    for _ in range(2):                              # at the next scan, and at the one after it
        assert _scan() == 1
        assert _finds(kim) == [] and _shown(kim) == {"Users": False, "Volume1": False} and _shown(kim, "Volume1") == _shown(kim, "Usb") == {}
        assert kim.get(f"/api/items/{was['Usb/passport.txt'][0]}").status_code == 404
        # nothing can be put there either, by the one name or by the other
        made = [who.post("/api/fs/folder", json={"path": at, "name": "New"}).status_code for who in (kim, cl) for at in ("Usb", "Volume1/usbshare")]
        assert made == [404, 400, 400, 400] and not os.path.exists(_full("Usb/New")) and not os.path.exists(_full("Volume1/usbshare/New"))
        # the owner has it where it was locked, and under its own name what Nasby knew there: nothing is forgotten for this
        assert _shown(cl) == {"Users": False, "Volume1": False} and _shown(cl, "Volume1") == {"usbshare": True}
        assert _known() == was and cl.get("/api/locked").json()["folders"] == ["Volume1/usbshare"] and _roads() == ({"Usb"}, {"Usb"})
    assert _scan("Usb") == 0 and _scan("Usb/Taxes") == 0 and _known() == was
    # not locked any more: it's listed once, under its own name, as a drive with two ways to it is
    assert cl.post("/api/locked/remove", json={"path": "Volume1/usbshare", "password": TEST_PASSWORD}).status_code == 200
    assert _scan() == 3 and _known() == was and _roads() == (set(), {"Volume1/usbshare"})
    assert _finds(kim) == ["Usb/Taxes/passport copy.txt", "Usb/passport.txt"] and _shown(kim) == {"Usb": False, "Users": False, "Volume1": False}


def test_a_locked_drive_thats_taken_off_the_list_stays_shut_by_its_other_way(cl, monkeypatch):
    """A locked drive (Usb) that's a folder of another drive too (Volume1/usb): scans pass that folder by. When the drive
    was taken off the list in Settings → Drives & folders they stopped doing so, though it was still locked: all that's on
    it was listed again, for every account."""
    _drives(monkeypatch, "Volume1", "Usb")
    one = _one_folder(monkeypatch, "Volume1/usb", "Usb")
    for at in ("Volume1/usb", "Usb"):
        _write(f"{at}/passport.txt", b"my passport"), _write(f"{at}/Wills/passport of 1990.txt", b"old")
    _write("Volume1/notes.txt")
    kim = _account(cl, "Kim")
    assert _scan() == 3 and _finds(kim) == ["Usb/Wills/passport of 1990.txt", "Usb/passport.txt"]
    assert cl.post("/api/locked", json={"path": "Usb"}).json() == {"folders": ["Usb"], "forgot": 2}
    assert _scan() == 1 and _finds(kim) == [] and _roads() == ({"Volume1/usb"}, {"Volume1/usb"})
    _drives(monkeypatch, "Volume1")                 # off the list: until Nasby has started again it's still mounted
    assert _scan() == 1 and _finds(kim) == [] and _roads() == ({"Volume1/usb"}, {"Volume1/usb"})
    # Nasby has started without it: an empty folder is all that's left under the drive's name
    one["on"] = False
    for f in ("Usb/passport.txt", "Usb/Wills/passport of 1990.txt"):
        os.remove(_full(f))                         # (the test's own stand-in for the drive)
    os.rmdir(_full("Usb/Wills"))
    _rows("UPDATE state SET value = '[]' WHERE key = 'drives_removed' RETURNING key")
    for _ in range(2):
        assert _scan() == 1 and sorted(_known()) == ["Volume1/notes.txt"] and _finds(kim) == [] and _shown(kim, "Volume1") == {}
        assert kim.get("/api/browse", params={"path": "Volume1/usb"}).status_code == 404
        assert cl.get("/api/locked").json()["folders"] == ["Usb"] and _roads() == ({"Volume1/usb"}, {"Volume1/usb"})
        # the owner is asked for the password there, as for any locked folder, and nothing can be put there
        assert cl.get("/api/browse", params={"path": "Volume1/usb"}).json() == {"path": "Volume1/usb", "folders": [], "files": [], "locked": True}
        assert cl.post("/api/fs/folder", json={"path": "Volume1/usb", "name": "New"}).status_code == 400 and not os.path.exists(_full("Volume1/usb/New"))
        assert cl.get("/api/locked/list", params={"path": "Volume1/usb"}).status_code == 423
        assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
        assert [f["name"] for f in cl.get("/api/locked/list", params={"path": "Volume1/usb"}).json()["files"]] == ["passport.txt"]
        assert cl.post("/api/locked/close").status_code == 200
    assert _scan("Volume1/usb") == 0 and _scan("Volume1") == 1 and sorted(_known()) == ["Volume1/notes.txt"]
    # the owner stops locking it, at the folder that the drive left: all the ways to it are open again
    assert _shown(cl) == {"Usb": True, "Users": False, "Volume1": False}
    assert cl.post("/api/locked/remove", json={"path": "Usb", "password": TEST_PASSWORD}).json() == {"folders": []}
    assert _scan() == 3 and _finds(kim) == ["Volume1/usb/Wills/passport of 1990.txt", "Volume1/usb/passport.txt"] and _roads() == (set(), set())
    assert _shown(kim, "Volume1") == {"usb": False}


def test_a_locked_folder_that_the_nas_shows_at_a_second_place_is_shut_there_too(cl, monkeypatch):
    """Some NASes mount a folder once more at another place, home folders say. A locked folder in it was open there: scans
    listed its files by that place, where every account found them. Only whole drives were known at a second place."""
    for at in ("Docs", "Second/Docs"):
        _write(f"{at}/Private/passport.txt", b"my passport"), _write(f"{at}/Private/Old/passport of 1990.txt", b"old"), _write(f"{at}/passport photo.txt")
    kim = _account(cl, "Kim")
    one = _one_folder(monkeypatch, "Second/Docs", "Docs")
    assert _scan() == 6 and cl.post("/api/locked", json={"path": "Docs/Private"}).json() == {"folders": ["Docs/Private"], "forgot": 2}
    _rows("UPDATE items SET tags = '{travel}' WHERE path LIKE 'Second/%%' RETURNING id")
    was = _known()                                  # what Nasby knew by the second place stays the owner's, as by another way to a locked drive
    assert sorted(was) == ["Docs/passport photo.txt", "Second/Docs/Private/Old/passport of 1990.txt", "Second/Docs/Private/passport.txt", "Second/Docs/passport photo.txt"]
    _write("Docs/Private/passport scan.txt"), _write("Second/Docs/Private/passport scan.txt")         # put there after it was locked
    for _ in range(2):
        assert _scan() == 2 and _known() == was and _roads() == ({"Second/Docs/Private"}, {"Second/Docs/Private"})
        # a folder that isn't locked is listed at both places, as it was
        assert _finds(kim) == ["Docs/passport photo.txt", "Second/Docs/passport photo.txt"] and _shown(kim, "Second/Docs") == _shown(kim, "Docs") == {}
        assert kim.get("/api/browse", params={"path": "Second/Docs/Private"}).status_code == 404
        assert kim.get(f"/api/items/{was['Second/Docs/Private/passport.txt'][0]}").status_code == 404
        assert kim.post("/api/fs/folder", json={"path": "Second/Docs/Private", "name": "New"}).status_code == 404 and not os.path.exists(_full("Second/Docs/Private/New"))
    assert _scan("Second/Docs/Private") == 0 and _scan("Second/Docs/Private/Old") == 0 and _scan("Second/Docs") == 1 and _known() == was
    said = {e["path"]: e["error"] for e in cl.get("/api/stats").json()["errors"]}
    assert list(said) == ["Second/Docs/Private"] and said["Second/Docs/Private"].startswith("This is a folder you locked, shown at a second place."), said
    # not locked any more: it's listed at both places again, with what was known there
    assert cl.post("/api/locked/remove", json={"path": "Docs/Private", "password": TEST_PASSWORD}).status_code == 200
    assert _scan() == 8 and {p: v for p, v in _known().items() if p in was} == was and _roads() == (set(), set())
    assert len(_finds(kim)) == 8 and cl.get("/api/stats").json()["errors"] == []
    # nor is it shut there for good once the NAS doesn't show it there any more: a folder like any other is in its place
    assert cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200
    assert _scan() == 2 and _roads()[0] == {"Second/Docs/Private"}
    one["on"] = False
    assert _scan() == 5 and _roads() == (set(), set()) and len(_finds(kim)) == 5


def test_a_second_place_that_isnt_connected_for_a_while_stays_shut(cl, monkeypatch):
    """What's known of a drive inside the main folder is kept while the drive is away, and what was known there of a locked
    folder is the owner's alone all that time. Other accounts found it, as soon as there was nothing left to compare."""
    for at in ("Docs", "Second/Docs"):
        _write(f"{at}/Private/passport.txt", b"my passport"), _write(f"{at}/passport photo.txt")
    kim = _account(cl, "Kim")
    one = _one_folder(monkeypatch, "Second/Docs", "Docs")
    _mounted(monkeypatch, "Second")
    assert _scan() == 4 and cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200 and _scan() == 2
    was, open_to_all = _known(), ["Docs/passport photo.txt", "Second/Docs/passport photo.txt"]
    assert len(was) == 3 and _finds(kim) == open_to_all and len(_finds(cl)) == 3
    one["on"] = False
    _aside("Second"), _mounted(monkeypatch)
    for _ in range(2):
        assert _scan() == 1 and _known() == was and _finds(kim) == open_to_all and len(_finds(cl)) == 3
        assert _roads() == ({"Second/Docs/Private"}, {"Second/Docs/Private"})
    _aside("Second", back=True), _mounted(monkeypatch, "Second")
    one["on"] = True
    assert _scan() == 2 and _known() == was and _finds(kim) == open_to_all
    # gone for good, it takes along what was known there, as any folder does
    one["on"] = False
    os.remove(_full("Second/Docs/Private/passport.txt")), os.rmdir(_full("Second/Docs/Private"))
    assert _scan() == 2 and sorted(_known()) == open_to_all and _told(cl) == (None, ["Second/Docs/Private/passport.txt"], [])


def test_a_folder_that_isnt_locked_isnt_left_out_for_a_locked_ones_numbers(cl, monkeypatch):
    """Some drivers give many folders one number, or all of them. That says nothing: a folder is taken for a locked one at a
    second place when the same things are in it, too."""
    _write("Docs/Private/passport.txt"), _write("Docs/Private/Old/will.txt"), _write("Docs/a.txt")
    _write("Media/Films/film.mkv"), _write("Media/Films/Old/short.mkv"), _write("Media/Empty/keep.txt")
    assert _scan() == 6 and cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200
    _file("Media/Films/film.mkv", tags=["film"])
    was = _known()
    one = _one_folder(monkeypatch, "Media/Films", "Docs/Private")           # its number, and a folder of the same name in it: other files
    assert _scan() == 4 and _known() == was and _roads() == (set(), set())
    one["on"] = False
    real, top = os.stat, _full("")

    def no_numbers(p, *a, **k):                     # every folder of the NAS has the main folder's
        st = real(p, *a, **k)
        return real(top) if isinstance(p, str) and p.startswith(top) and stat.S_ISDIR(st.st_mode) else st
    monkeypatch.setattr(os, "stat", no_numbers)
    assert _scan() == 4 and _known() == was and _roads() == (set(), set())


def test_what_was_known_at_a_second_place_outlives_a_scan_that_loses_it(cl, monkeypatch):
    """The NAS can stop showing a locked folder at its second place while a scan is on. What Nasby knew there isn't known
    anywhere else, so it isn't forgotten as something that's listed twice."""
    from onenas import scanner
    for at in ("Docs", "Second"):
        _write(f"{at}/Private/passport.txt", b"my passport")
    one = _one_folder(monkeypatch, "Second/Private", "Docs/Private")
    assert _scan() == 2 and cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200
    _rows("UPDATE items SET tags = '{travel}' RETURNING id")
    was, real = _known(), scanner.walk
    assert list(was) == ["Second/Private/passport.txt"]
    for lost in (False, True, False, True):         # when it's met for the first time, and when it was known already

        def walk(*a, **k):
            one["on"] = True
            yield from real(*a, **k)
            one["on"] = not lost
        monkeypatch.setattr(scanner, "walk", walk)
        assert _scan() == 0 and _known() == was and _roads()[0] == {"Second/Private"}, lost
    monkeypatch.setattr(scanner, "walk", real)
    assert _scan() == 1 and _known() == was and _roads() == (set(), set())              # a folder like any other by now


def test_a_link_to_a_locked_folder_is_no_second_place(cl):
    """Scans don't go by links. The folder that has one in it can be renamed, as ever, which the one around a second place can't."""
    _write("Docs/Private/passport.txt"), _write("Media/film.mkv")
    os.symlink(_full("Docs/Private"), _full("Media/papers"))
    assert cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200
    assert _scan() == 1 and _roads() == (set(), set())
    assert cl.post("/api/fs/rename", json={"path": "Media", "name": "Films"}).status_code == 200
    assert os.path.islink(_full("Films/papers")) and list(_known()) == ["Films/film.mkv"]


def test_the_folder_that_a_link_in_a_locked_ones_place_leads_to_isnt_shut(cl):
    """What was in the locked folder was put with other files, and a link that leads there was left in its place. Nobody
    locked that folder: its files are listed, and every account finds them."""
    kim = _account(cl, "Kim")
    _write("Box/Private/plans.txt"), _file("Documents/passport.txt", tags=["travel"])
    assert cl.post("/api/locked", json={"path": "Box/Private"}).status_code == 200
    os.rename(_full("Box/Private/plans.txt"), _full("Documents/plans.txt")), os.rmdir(_full("Box/Private"))
    os.symlink("../Documents", _full("Box/Private"))
    for _ in range(2):
        assert _scan() == 2 and _finds(kim) == ["Documents/passport.txt"] and _roads() == (set(), set())
        assert cl.get("/api/locked").json()["folders"] == ["Box/Private"]


def test_a_scan_comes_right_after_a_lock(cl):
    """Whether the NAS shows the folder at a second place too, only a scan finds out. The next one can be an hour away."""
    _write("Docs/Private/passport.txt")
    asked = lambda: [r["value"] for r in _rows("SELECT value FROM state WHERE key = 'scan_requested'")]
    assert asked() != ["1"] and cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200 and asked() == ["1"]


def test_an_import_knows_nothing_of_a_locked_folders_second_place(cl, monkeypatch):
    """An import looks for each of its photos on the NAS, also among the files the last scan didn't list, and brings none that's
    there already. One in a locked folder doesn't count, by whatever way there is to it."""
    from onenas import db, importer
    for at in ("Docs/Private", "Second/Private"):
        _write(f"{at}/passport.jpg", b"a picture of it")
    _write("Photos/new.jpg", b"a picture")
    _one_folder(monkeypatch, "Second/Private", "Docs/Private")
    assert cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200 and _scan() == 1
    _rows("DELETE FROM items RETURNING id")
    with db.connect() as c:
        assert [p for lst in importer._Unsure(c, [])._meet().values() for p in lst] == [_full("Photos/new.jpg")]


# ---------------------------------------------------------------- a locked folder that's renamed or moved over the network
def _locks(cl):
    return cl.get("/api/locked").json()["folders"]


def _lock(cl, rel):
    assert cl.post("/api/locked", json={"path": rel}).status_code == 200


def _said(who):
    return [r["detail"] for r in who.get("/api/activity", params={"kind": "security"}).json()["rows"]]


def test_a_locked_folder_thats_renamed_or_moved_over_the_network_stays_locked(cl):
    """In Finder or Explorer, with no link left in its place. The lock stayed with the old name, and the next scan listed all
    that's in the folder: every account found its files."""
    kim, ann = _account(cl, "Kim"), _account(cl, "Ann", level="admin", everything=True)
    for rel in ("Docs/Private/passport.txt", "Docs/Private/Old/passport of 1990.txt", "Docs/passport photo.txt", "Media/film.mkv"):
        _write(rel)
    _scan(), _lock(cl, "Docs/Private")
    was, now, on = _known(), "Docs/Private", ["Docs/Private"]
    assert sorted(was) == ["Docs/passport photo.txt", "Media/film.mkv"]
    # right after it was locked, and again at each place where a scan found it: another name, another folder, the top, and back again
    for to in ("Docs/Our papers", "Media/2026/Private", "Papers", "Docs/Private"):
        os.makedirs(os.path.dirname(_full(to)), exist_ok=True), os.rename(_full(now), _full(to))
        parent, _, name = to.rpartition("/")
        on = sorted({*on, to})
        for _ in range(2):
            assert _scan() == 2 and _known() == was and _finds(kim) == _finds(cl) == ["Docs/passport photo.txt"], to
            assert _locks(cl) == on and _roads() == (set(), set()), to
        assert name not in _shown(kim, parent) and _shown(cl, parent)[name] is True
        inside = kim.get("/api/browse", params={"path": f"{to}/Old"}).json()        # what a folder that never was gets, word for word
        assert inside == {"path": f"{to}/Old", "folders": [], "files": [], "missing": True}
        # the owner opens it there with the password, as any locked folder
        assert cl.get("/api/locked/list", params={"path": to}).status_code == 423
        assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
        assert [f["name"] for f in cl.get("/api/locked/list", params={"path": to}).json()["files"]] == ["passport.txt"]
        assert cl.post("/api/locked/close").status_code == 200
        now = to
    assert [t for t in _said(cl) if "outside Nasby" in t] == [
        f"Locked {to} too: it's the locked folder {was}, which was renamed or moved outside Nasby"
        for to, was in (("Papers", "Media/2026/Private"), ("Media/2026/Private", "Docs/Our papers"), ("Docs/Our papers", "Docs/Private"))]
    assert not any("Papers" in t or "Private" in t or "Our papers" in t for t in _said(ann))
    assert all(name not in json.dumps(_rows("SELECT value FROM state WHERE key = 'locked_marks'")) for name in ("passport", "Old"))


def test_an_import_doesnt_look_into_a_locked_folder_thats_renamed(cl):
    """An import goes through the NAS for photos that aren't on the list, and can come by before the next scan does."""
    from onenas import db, importer
    _write("Docs/Private/passport.jpg", b"a picture of it"), _write("Photos/new.jpg", b"a picture"), _lock(cl, "Docs/Private")
    assert _scan() == 1
    _rows("DELETE FROM items RETURNING id")
    os.rename(_full("Docs/Private"), _full("Docs/Our papers"))
    with db.connect() as c:
        assert [p for lst in importer._Unsure(c, [])._meet().values() for p in lst] == [_full("Photos/new.jpg")]
    assert _locks(cl) == ["Docs/Our papers", "Docs/Private"]


def test_a_locked_folder_in_one_thats_renamed_stays_locked(cl):
    """Along with the folder around it, whose other files are listed under its new name. And with the lock on the outer one, one
    that's locked inside it keeps its own: it's still shut when the outer one isn't to be any more."""
    for rel in ("Docs/Private/passport.txt", "Docs/Private/Inner/passport of 1990.txt", "Docs/passport photo.txt"):
        _write(rel)
    _lock(cl, "Docs/Private/Inner"), _lock(cl, "Docs/Private")
    assert _scan() == 1
    os.rename(_full("Docs"), _full("Paperwork"))
    assert _scan() == 1 and list(_known()) == ["Paperwork/passport photo.txt"]
    assert _locks(cl) == ["Docs/Private", "Docs/Private/Inner", "Paperwork/Private", "Paperwork/Private/Inner"]
    assert cl.post("/api/locked/remove", json={"path": "Paperwork/Private", "password": TEST_PASSWORD}).status_code == 200
    for _ in range(2):
        assert _scan() == 2 and sorted(_known()) == ["Paperwork/Private/passport.txt", "Paperwork/passport photo.txt"]
        assert _locks(cl) == ["Docs/Private", "Docs/Private/Inner", "Paperwork/Private/Inner"]


def test_a_renamed_folder_that_isnt_to_be_locked_any_more_stays_open(cl):
    """The lock at its old name stays on the list, and doesn't shut it again at every scan."""
    _write("Docs/Private/passport.txt"), _lock(cl, "Docs/Private")
    os.rename(_full("Docs/Private"), _full("Docs/Papers"))
    assert _scan() == 0 and _locks(cl) == ["Docs/Papers", "Docs/Private"]
    assert cl.post("/api/locked/remove", json={"path": "Docs/Papers", "password": TEST_PASSWORD}).json() == {"folders": ["Docs/Private"]}
    for _ in range(3):
        assert _scan() == 1 and _finds(cl) == ["Docs/Papers/passport.txt"] and _locks(cl) == ["Docs/Private"]
    # so too when the owner locked it there by hand, before a scan came by
    _lock(cl, "Docs/Papers"), os.rename(_full("Docs/Papers"), _full("Docs/IDs")), _lock(cl, "Docs/IDs")
    assert cl.post("/api/locked/remove", json={"path": "Docs/IDs", "password": TEST_PASSWORD}).status_code == 200
    for _ in range(2):
        assert _scan() == 1 and _finds(cl) == ["Docs/IDs/passport.txt"] and _locks(cl) == ["Docs/Papers", "Docs/Private"]


def test_a_new_folder_by_the_old_name_is_locked_and_so_is_the_one_that_was_renamed(cl):
    """Somebody makes a new one in the place of the one that was renamed. The lock on the name holds for the new one, as ever."""
    _write("Docs/Private/passport.txt"), _write("Docs/a.txt"), _lock(cl, "Docs/Private")
    assert _scan() == 1
    os.rename(_full("Docs/Private"), _full("Docs/Private 2025")), _write("Docs/Private/passport of 2026.txt")
    assert _scan() == 1 and _locks(cl) == ["Docs/Private", "Docs/Private 2025"]
    for was, now in (("Docs/Private", "New"), ("Docs/Private 2025", "Old")):
        os.rename(_full(was), _full(now))
    assert _scan() == 1 and _locks(cl) == ["Docs/Private", "Docs/Private 2025", "New", "Old"] and list(_known()) == ["Docs/a.txt"]


def _given(rel, had, other_disk=False):
    """The disk has given the folder at `rel` the number of the one that was locked as Docs/Private, which had these things in it: what's
    written down of that one is changed, in place of a disk that does so. Or it's a disk that has another number since the NAS was started."""
    from onenas import db, locked
    st, had_it = os.stat(_full(rel)), f"{os.path.normpath(_full(''))}-had-{rel}"
    for name in had:
        os.makedirs(os.path.join(had_it, name), exist_ok=True)
    with db.connect() as c:
        v = json.loads(db.get_state(c, "locked_marks"))
        v["of"]["Docs/Private"] = [[st.st_dev + other_disk, st.st_ino, 1_700_000_000_000_000, locked.things(had_it, st.st_ino)]]
        db.set_state(c, "locked_marks", json.dumps(v))


def test_a_locked_folder_is_known_again_by_when_it_was_made(cl):
    """Also an empty one, and one whose files have other names by now. As far as the disk says when a folder was made."""
    import subprocess
    import sys
    from onenas import locked
    os.makedirs(_full("Docs/Private"))
    at = locked.made("Docs/Private", os.lstat(_full("Docs/Private")))
    said = subprocess.run(["/usr/bin/stat", *(("-f", "%B") if sys.platform == "darwin" else ("-c", "%W")), _full("Docs/Private")],
                          capture_output=True, text=True).stdout.strip()
    assert said in ("", "-", "0") or at // 1_000_000 == int(said)               # what the system's own tool says
    if not at:
        pytest.skip("this disk doesn't say when a folder was made")
    _lock(cl, "Docs/Private")
    for to in ("Docs/Papers", "Our papers"):
        os.rename(_full("Docs/Private") if to == "Docs/Papers" else _full("Docs/Papers"), _full(to)), _write(f"{to}/passport for {to[:4]}.txt")
        assert _scan() == 0 and to in _locks(cl)
        for name in os.listdir(_full(to)):
            os.rename(_full(f"{to}/{name}"), _full(f"{to}/another name"))


def test_a_folder_that_gets_the_number_of_a_locked_one_thats_deleted_isnt_locked(cl, monkeypatch):
    """A disk gives a folder's number out again once that's deleted. A new folder that has it by now isn't the locked one: it was made
    later. Where the disk doesn't say when, it isn't when it has other things in it. Nor is one that Nasby knew files in before,
    whatever is put into it later."""
    from onenas import locked
    had = ["passport.txt", "2026", "will.txt", "deeds"]
    _write("Docs/Private/passport.txt"), _write("Docs/a.txt"), _file("Media/film.mkv", tags=["film"]), _lock(cl, "Docs/Private")
    assert _scan() == 2
    os.rename(_full("Docs/Private"), os.path.normpath(_full("")) + "-deleted")
    monkeypatch.setattr(locked, "made", lambda rel, st: 1_800_000_000_000_000)
    for name in had:
        _write(f"Shed/{name}/a.txt")
    for other_disk in (False, True):
        _given("Shed", had, other_disk)
        assert _scan() == 6 and _locks(cl) == ["Docs/Private"] and _roads() == (set(), set())
    monkeypatch.setattr(locked, "made", lambda rel, st: 0)
    _write("Garden/roses.txt"), _given("Garden", had)
    for more in (None, "Garden/2026/tulips.txt", "Garden/will.txt"):        # and then things of the names that were in the locked one
        _write(more) if more else None
        was = _known()
        n = _scan()
        assert _locks(cl) == ["Docs/Private"] and _roads() == (set(), set()) and {p: v for p, v in _known().items() if p in was} == was, more
        assert n == len(_known()) and "Garden/roses.txt" in _known() and (more or "Garden/roses.txt") in _known(), more
    _write("Media/2026/short.mkv"), _given("Media", had)
    was = _known()
    assert _scan() == len(was) + 1 and _locks(cl) == ["Docs/Private"] and _known()["Media/film.mkv"] == was["Media/film.mkv"] == (was["Media/film.mkv"][0], ["film"])
    # a disk that isn't the one it was on, going by its number, and one or two of four things that were in it: that takes half of them
    for name, there, shut in (("One", ["2026"], False), ("Two", ["2026", "deeds"], True)):
        for d in there:
            _write(f"{name}/{d}/a.txt")
        _given(name, had, other_disk=True)
        assert _scan() == len(_known()) and (name in _locks(cl)) is shut and (f"{name}/2026/a.txt" in _known()) is not shut, name


def test_a_locked_folder_thats_put_over_one_that_was_listed_is_locked(cl):
    """What Nasby knew at that path isn't there any more. A file of the same name is another one."""
    _write("Docs/Private/passport.txt", b"my passport"), _write("Docs/Private/notes.txt", b"to myself"), _lock(cl, "Docs/Private")
    _write("Papers/notes.txt", b"of the garden club"), _write("Papers/minutes.txt")
    assert _scan() == 2
    os.remove(_full("Papers/notes.txt")), os.remove(_full("Papers/minutes.txt")), os.rmdir(_full("Papers"))
    os.rename(_full("Docs/Private"), _full("Papers"))
    # a file that came into it since is no sign either that Nasby has looked at it: nothing had been said of this folder yet
    _file("Papers/upload.txt")
    _rows("UPDATE items SET seen_at = now() WHERE path = 'Papers/upload.txt' RETURNING id")
    assert _scan() == 0 and _known() == {} and _locks(cl) == ["Docs/Private", "Papers"]


def test_a_locked_folder_thats_moved_into_the_inbox_is_left_alone(cl, monkeypatch):
    """Nasby makes the scans in the inbox searchable and files them, a few seconds after they came. It did so with those in a
    locked folder too, and put their originals outside of it."""
    from onenas import config, db, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "Inbox")
    monkeypatch.setattr(config, "OCR_INBOX", True)
    monkeypatch.setattr(intake, "SETTLE_SECONDS", 0)
    tried = []
    monkeypatch.setattr(intake, "make_searchable", lambda conn, rel: tried.append(rel) or (None, None))
    _write("Docs/Private/passport.pdf"), _write("Inbox/Mine/passport of 1990.pdf"), _write("Inbox/letter.pdf")
    _lock(cl, "Docs/Private"), _lock(cl, "Inbox/Mine")
    os.rename(_full("Docs/Private"), _full("Inbox/Private"))
    with db.connect() as c:
        assert intake.process_inbox(c) == 1 and tried == ["Inbox/letter.pdf"] and intake.process_inbox(c) == 0
    assert _locks(cl) == ["Docs/Private", "Inbox/Mine", "Inbox/Private"] and list(_known()) == ["Inbox/letter.pdf"]


def test_a_look_at_one_folder_finds_a_locked_one_thats_moved_there(cl):
    """As after new files have come to it. That one says nothing of when the whole NAS was looked at last."""
    _write("Docs/Private/passport.txt"), _write("In/a.txt"), _lock(cl, "Docs/Private")
    at = lambda: json.loads(_rows("SELECT value FROM state WHERE key = 'locked_marks'")[0]["value"])["at"]
    first = at()
    for to in ("In/Private", "In/Box/Papers"):
        os.makedirs(os.path.dirname(_full(to)), exist_ok=True), os.rename(_full("Docs/Private") if to == "In/Private" else _full("In/Private"), _full(to))
        assert _scan("In") == 1 and _known().keys() == {"In/a.txt"} and to in _locks(cl) and at() == first
    os.rename(_full("In/Box/Papers"), _full("In/Box/IDs"))
    assert _scan("In/Box/IDs") == 0 and "In/Box/IDs" in _locks(cl)          # also when it's that one itself
    assert _scan() == 1 and at() > first


# ---------------------------------------------------------------- names from an old computer
OLD = "caf\udce9"                # how Python has a name that an old computer wrote as b"caf\xe9"


class _Entry:
    def __init__(self, entry):
        self.entry, self.name, self.path = entry, entry.name.replace("OLD", OLD), entry.path.replace("OLD", OLD)

    def __getattr__(self, what):
        return getattr(self.entry, what)


class _Listing:
    def __init__(self, listing):
        self.listing = listing

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.listing.close()

    def __iter__(self):
        return self

    def __next__(self):
        return _Entry(next(self.listing))


def _an_old_computers(monkeypatch):
    """What's called OLD on the disk has a name there that an old computer wrote, "caf\\xe9": no text today, but any bytes will do
    for a name on a NAS. (A Mac's disk takes none, so it's played here.)"""
    real, back = {n: getattr(os, n) for n in ("scandir", "listdir", "stat", "lstat")}, lambda p: p.replace(OLD, "OLD") if isinstance(p, str) else p
    monkeypatch.setattr(os, "scandir", lambda path=".": _Listing(real["scandir"](back(path))))
    monkeypatch.setattr(os, "listdir", lambda path=".": [n.replace("OLD", OLD) for n in real["listdir"](back(path))])
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: real["stat"](back(p), *a, **k))
    monkeypatch.setattr(os, "lstat", lambda p, *a, **k: real["lstat"](back(p), *a, **k))


def _errors(cl):
    return {e["path"]: e["error"] for e in cl.get("/api/stats").json()["errors"]}


def test_a_name_from_an_old_computer_doesnt_stop_the_scans(cl, monkeypatch):
    """One such file or folder, and every scan ended in an error: no new file was listed any more, and what was deleted stayed. It's
    passed by now, and Status says which it is and what to do."""
    for rel in ("Docs/a.txt", "Docs/gone.txt", "Photos/2020/b.jpg"):
        _file(rel, tags=["keep"])
    assert _scan() == 3
    was = _known()
    os.remove(_full("Docs/gone.txt"))
    for rel in ("Docs/new.txt", "Docs/OLD.txt", "Photos/OLD 1998/c.jpg", "OLD.txt", "Docs/OLD.tmp", "Docs/.git/OLD"):
        _write(rel)
    _an_old_computers(monkeypatch)
    for _ in range(2):
        assert _scan() == 3 and sorted(_known()) == ["Docs/a.txt", "Docs/new.txt", "Photos/2020/b.jpg"]
        assert _known()["Docs/a.txt"] == was["Docs/a.txt"] and _known()["Photos/2020/b.jpg"] == was["Photos/2020/b.jpg"]
        assert _told(cl) == (None, ["Docs/gone.txt"], [r"Docs/caf\xe9.txt", r"Photos/caf\xe9 1998", r"caf\xe9.txt"])        # not what's left out anyway
        assert _scan("Docs") == 2                           # a look at one folder: what the whole NAS has of such names stays said
    assert all("Give it a new name" in why for why in _errors(cl).values()) and len(_reachable()) == 3
    # with another name they're listed as any others. Nothing on the disk was touched
    os.rename(_full("Docs/OLD.txt"), _full("Docs/café.txt")), os.rename(_full("Photos/OLD 1998"), _full("Photos/café 1998"))
    assert _scan() == 5 and {"Docs/café.txt", "Photos/café 1998/c.jpg"} < set(_known()) and list(_errors(cl)) == [r"caf\xe9.txt"]
    os.remove(_full("OLD.txt"))
    assert _scan() == 5 and _errors(cl) == {}


def test_a_disk_with_a_name_from_an_old_computer_doesnt_stop_the_scans(cl, monkeypatch, tmp_path_factory):
    """One that's mounted among the files: the system's own list of what's mounted has its name as it is."""
    import builtins
    from onenas import scanner
    _write("Docs/a.txt"), _write("Docs/proc/1/status")
    mounts, real = tmp_path_factory.mktemp("proc") / "mountinfo", open
    mounts.write_bytes(b"".join(b"36 35 8:1 / " + os.fsencode(_full(at)) + b" rw - " + kind + b" x rw\n" for at, kind in ((f"Usb/{OLD}", b"ext4"), ("Docs/proc", b"proc"))))
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: real(mounts if f == "/proc/self/mountinfo" else f, *a, **k))
    monkeypatch.setattr(scanner, "_pseudo", (0.0, frozenset()))
    assert _scan() == 1 and list(_known()) == ["Docs/a.txt"]


def test_a_name_from_an_old_computer_doesnt_stop_the_inbox(cl, monkeypatch):
    """No scan in the inbox was filed any more, and no mail fetched: each round ended there."""
    from onenas import config, db, intake
    monkeypatch.setattr(config, "INBOX_FOLDER", "Inbox")
    monkeypatch.setattr(intake, "SETTLE_SECONDS", 0)
    _write("Inbox/OLD.txt"), _write("Inbox/OLD/letter.txt"), _write("Inbox/letter.txt")
    _an_old_computers(monkeypatch)
    with db.connect() as c:
        assert intake.process_inbox(c) == 1 and list(_known()) == ["Inbox/letter.txt"] and intake.process_inbox(c) == 0


def test_a_folder_with_a_name_from_an_old_computer_in_it_opens(cl, monkeypatch):
    """Browse gave an error for the folder it's in, "Move to..." had no folders at all, and so with the pages that name folders."""
    from onenas import db, movein, scanner
    for rel in ("Docs/a.txt", "Docs/OLD/b.txt", "Docs/More/c.txt", "OLD/d.txt", "Docs/Private/OLD.txt", "Docs/Private/OLD/e.txt", "Docs/Private/will.txt", "Docs/.OLD/f.txt"):
        _write(rel)
    _an_old_computers(monkeypatch)
    assert cl.post("/api/locked", json={"path": "Docs/Private"}).status_code == 200 and _scan() == 2
    assert _shown(cl, "Docs") == {"More": False, "Private": True} and _shown(cl) == {"Docs": False}
    assert cl.get("/api/folders").json() == ["Docs", "Docs/More"]
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    inside = cl.get("/api/locked/list", params={"path": "Docs/Private"})
    assert inside.status_code == 200 and [f["name"] for f in inside.json()["files"]] == ["will.txt"] and inside.json()["folders"] == []
    with db.connect() as c:
        assert sorted(scanner.filing_folders(c)) == ["Docs", "Docs/More"] and movein._scanned(c, ["Docs", OLD]) == ["Docs"]
    # Drives & folders shows what was left out as programs' files, hidden folders among them
    assert [f["path"] for f in cl.get("/api/storage").json()["app_files"]["folders"]] == [r"Docs/.caf\xe9"]


# ---------------------------------------------------------------- many folders that can't be read
def test_the_jobs_leave_every_folder_alone_that_couldnt_be_read(cl, monkeypatch):
    """Status names twenty, and no more were written down. So the jobs went on trying the photos in the others, couldn't open
    them, and wrote down that they had looked: no face was ever found in those, and documents there ended as errors."""
    real, shut = os.scandir, set()

    def scandir(path="."):
        if path in shut:
            raise OSError(errno.EACCES, os.strerror(errno.EACCES), path)
        return real(path)
    monkeypatch.setattr(os, "scandir", scandir)
    photos = [f"Photos/{i:02d}" for i in range(30)]
    for at in photos:
        _file(f"{at}/a.jpg"), _file(f"{at}/2025/b.jpg")
    _file("Photos/30x/a.jpg"), _file("Docs/a.txt")
    assert _scan() == 62
    was = _known()
    shut.update(_full(at) for at in photos)
    assert _scan() == 2 and _known() == was and _reachable() == ["Docs/a.txt", "Photos/30x/a.jpg"]
    assert _told(cl) == (None, [], [*photos[:20], "10 more folders or files"])
    # one of those that aren't named can be read again, and one more can't: a look at just that one says so, and nothing of the rest
    shut.remove(_full("Photos/25")), shut.add(_full("Photos/30x"))
    assert _scan("Photos/25") == 2 and _reachable() == ["Docs/a.txt", "Photos/25/2025/b.jpg", "Photos/25/a.jpg", "Photos/30x/a.jpg"]
    assert _told(cl)[2] == [*photos[:20], "9 more folders or files"]
    assert _scan("Photos/30x") == 0 and _reachable() == ["Docs/a.txt", "Photos/25/2025/b.jpg", "Photos/25/a.jpg"]
    assert _told(cl)[2] == [*photos[:20], "10 more folders or files"]
    shut.clear()
    assert _scan() == 62 and _known() == was and len(_reachable()) == 62 and _told(cl) == (None, [], [])


# ---------------------------------------------------------------- two locks in the same moment
def test_folders_locked_and_unlocked_in_the_same_moment_all_count(cl, monkeypatch):
    """From two tabs, or the web and the phone: each answer says that it's done, so each has to be on the list after."""
    from onenas import db, locked
    for rel in ("Vault", "Papers", "Deeds"):
        os.makedirs(_full(rel))
    assert cl.post("/api/locked", json={"path": "Deeds"}).status_code == 200
    change = locked._change

    def slow(conn, new):
        """Takes a moment between reading the list and writing it, so that the requests meet there."""
        def later(held):
            time.sleep(0.5)
            return new(held)
        change(conn, later)
    monkeypatch.setattr(locked, "_change", slow)
    with ThreadPoolExecutor(3) as pool:
        asked = [pool.submit(cl.post, "/api/locked", json={"path": "Vault"}),
                 pool.submit(cl.post, "/api/locked", json={"path": "Papers"}),
                 pool.submit(cl.post, "/api/locked/remove", json={"path": "Deeds", "password": TEST_PASSWORD})]
        assert [a.result().status_code for a in asked] == [200, 200, 200]
    assert cl.get("/api/locked").json()["folders"] == ["Papers", "Vault"]
    # Asking what's locked doesn't wait for one that's being written down
    with db.connect() as c, c.transaction():
        c.execute("SELECT 1 FROM state WHERE key = 'locked_folders' FOR UPDATE")
        assert cl.get("/api/locked").json()["folders"] == ["Papers", "Vault"]
