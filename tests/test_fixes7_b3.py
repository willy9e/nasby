"""A locked folder by other doors: a locked drive's other road in Browse and in what goes to the AI, the backups on a locked
drive in Analytics, a recycle folder that lies in a locked folder, and a phone whose folder is locked. Each test here failed
before its fix."""
import json
import os
import sys
import time

import pytest

from conftest import TEST_PASSWORD, client, reset_db
from test_fixes_y11 import _browser, _takes_the_room
from test_fixes_y12 import SECRET, _file, _full, _kid, _known, _lock_usb, _rows, _scan, _two_roads, _write
from test_last_look_eyes2 import _account


def _nas(tmp_path, monkeypatch, addons=()):
    """Signed in as the owner, with a NAS folder of its own."""
    from nasby import config, memo
    reset_db()
    t = client(addons=addons)
    (tmp_path / "nas").mkdir()
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "nas"))
    memo.forget()
    return t


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    from nasby import memo
    yield _nas(tmp_path, monkeypatch)
    memo.forget()


# ---------------------------------------------------------------- a locked drive's other road
def _locked_with_a_road(cl, monkeypatch):
    """The drive Usb is locked, and the NAS shows it inside Volume1 as well. Two papers were listed by that road before
    Nasby knew it for that. What comes back says whether the two are one folder, and the number of the first paper."""
    one = _two_roads(monkeypatch)
    old = _file("Volume1/usb/passport.txt", b"passport number of the owner " * 30, text_content="passport number of the owner " * 30)
    _file("Volume1/usb/Medical/test.txt")
    for at in ("Volume1/usb", "Usb"):
        _write(f"{at}/Divorce 2025/letter.txt")
    _lock_usb(cl)
    _scan()
    assert sorted(_known()) == ["Volume1/usb/Medical/test.txt", "Volume1/usb/passport.txt"]
    return one, old


def _unplug(tmp_path, monkeypatch, one):
    """The drive Usb is pulled out: its folder is empty, and so is the place in Volume1 where the NAS showed it."""
    from nasby import storage
    for n, at in enumerate(("Usb", "Volume1/usb")):
        os.rename(_full(at), tmp_path / f"unplugged{n}")
        os.makedirs(_full(at))
    one["one"] = False
    monkeypatch.setattr(storage, "offline", lambda conn: ["Usb"])


def _browse(who, at):
    r = who.get("/api/browse", params={"path": at})
    return r.json() if r.status_code == 200 else r.status_code


def test_browse_names_nothing_by_a_locked_drives_other_road_while_the_drive_is_away(cl, monkeypatch, tmp_path):
    """Browse asked the disk whether a folder is a locked drive by another road. With the drive unplugged the disk can't say, and
    the owner's browser was given the folders and files that Nasby knew there from before, without the password."""
    one, _ = _locked_with_a_road(cl, monkeypatch)
    shut = lambda at: {"path": at, "folders": [], "files": [], "locked": True}
    inside = lambda at: cl.get("/api/locked/list", params={"path": at})
    assert _browse(cl, "Volume1/usb") == shut("Volume1/usb")                # as long as the drive is there, the disk says so
    _unplug(tmp_path, monkeypatch, one)
    kid, admin = _kid(cl)[0], _account(cl, "Kim", "admin")
    for scanned in (False, True):                                           # the scan after it keeps what was known, and the lock
        for at in ("Volume1/usb", "Volume1/usb/Medical"):
            assert _browse(cl, at) == shut(at), (scanned, at)
            assert inside(at).status_code == 423, (scanned, at)             # the page for the password, not "it isn't there"
            assert _browse(kid, at) == _browse(admin, at) == 404
        assert [f["name"] for f in _browse(cl, "Volume1")["folders"]] == []
        _scan()
        assert sorted(_known()) == ["Volume1/usb/Medical/test.txt", "Volume1/usb/passport.txt"]
    # with the password it opens as any locked folder does: what's there now, which is nothing while the drive is away
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert inside("Volume1/usb").json() == {"path": "Volume1/usb", "folders": [], "files": []}
    assert _browse(cl, "Volume1/usb")["locked"] is True
    assert cl.post("/api/locked/close").status_code == 200
    assert _browse(cl, "Volume1/usb") == shut("Volume1/usb") and inside("Volume1/usb").status_code == 423
    assert _browse(cl, "Volume1/Docs") == {"path": "Volume1/Docs", "folders": [], "files": [], "missing": True}       # another folder there is as it was


# ---------------------------------------------------------------- what the AI is given
SECRET_WORDS = "The tenant's passport number is X1234567."


class _Answer:
    """What the AI's computer answers, whatever it's asked."""
    status_code, ok = 200, True

    def json(self):
        return {"message": {"content": "{}"}}

    def raise_for_status(self):
        pass

    def iter_lines(self):
        yield json.dumps({"message": {"content": "An answer."}, "done": True}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture()
def ai(tmp_path, monkeypatch):
    """A NAS with an AI and two leases with the same words in them: one in a folder that's open, one that was listed by the
    other road to the drive Usb before the drive was locked. What comes back: the owner's browser, and all that is sent to
    the AI's computer from here on, as text."""
    import requests
    from nasby import meaning, memo
    cl = _nas(tmp_path, monkeypatch, addons=("ai", "rentals"))
    ollama = next(m for n, m in sys.modules.items() if n.endswith("addon_ai.ollama"))
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(ollama, "can_embed", lambda: False)
    _two_roads(monkeypatch)
    words = "Lease for 12 Oak St. The rent is 1500 a month, paid on the first. " * 12
    _file("Volume1/usb/Lease 12 Oak St.pdf", b"%PDF a", text_content=words + SECRET_WORDS, doc_type="lease", amount=1500)
    _file("Volume1/Papers/Lease 12 Oak St Unit B.pdf", b"%PDF b", text_content=words + "This one is for unit B.", doc_type="lease", amount=900)
    _file("Volume1/Papers/Roof.pdf", b"%PDF c", text_content="The roof of 12 Oak St was repaired in May. " * 20, amount=300)
    _lock_usb(cl)
    _scan()
    assert sorted(_known()) == ["Volume1/Papers/Lease 12 Oak St Unit B.pdf", "Volume1/Papers/Roof.pdf", "Volume1/usb/Lease 12 Oak St.pdf"]
    sent: list[str] = []
    monkeypatch.setattr(requests, "post", lambda url, json=None, **kw: sent.append(str(json)) or _Answer())
    yield cl, sent
    memo.forget()


def _only_the_open_one(sent):
    """The AI was asked, about the lease that's open, and nothing of the one on the locked drive went with it."""
    assert any("This one is for unit B." in s for s in sent), sent
    assert not any("X1234567" in s or "Volume1/usb" in s for s in sent), [s[:300] for s in sent if "X1234567" in s or "Volume1/usb" in s]


def test_ask_gives_the_ai_nothing_from_a_locked_drives_other_road(ai):
    """Ask looked for its sources in everything the owner's Search finds, which still has what was listed by a locked drive's
    other road. The text of such a file went to the AI with the question, and its amount into the total worked out for it."""
    cl, sent = ai
    r = cl.post("/api/ask", json={"messages": [{"role": "user", "content": "How much rent was paid for the lease of Oak St?"}]})
    said = [json.loads(line) for line in r.text.splitlines()]
    sources = next(s["sources"] for s in said if "sources" in s)
    assert sorted(s["path"] for s in sources) == ["Volume1/Papers/Lease 12 Oak St Unit B.pdf", "Volume1/Papers/Roof.pdf"]
    total = next(s["totals"] for s in said if "totals" in s)
    assert (total["n"], total["sum"]) == (1, 900.0)
    assert {"t": "An answer."} in said
    _only_the_open_one(sent)
    # asked about that folder alone, there's nothing to answer from
    r = cl.post("/api/ask", json={"messages": [{"role": "user", "content": "How much rent was paid for the lease of Oak St?"}], "folder": "Volume1/usb"})
    assert next(json.loads(line)["sources"] for line in r.text.splitlines() if "sources" in line) == []
    _only_the_open_one(sent)


def test_the_ais_speed_test_reads_nothing_from_a_locked_drives_other_road(ai):
    """The AI page's speed test has the AI read the newest few documents again. One of them could be on a locked drive."""
    cl, sent = ai
    _rows("UPDATE items SET mtime = now() + interval '1 day' WHERE path LIKE 'Volume1/usb/%%' RETURNING id")       # the newest of all
    r = cl.post("/api/ai/speed", json={"model": "a-model", "parallel": 1})
    assert r.status_code == 200 and (r.json()["files"], r.json()["failed"]) == (2, 0), r.text
    _only_the_open_one(sent)


def test_the_worker_gives_the_ai_nothing_from_a_locked_drives_other_road(ai):
    """A scan takes what's on a locked drive's other road out of the AI's queue. "Read documents again" put it back in, and
    until the next scan the worker could hand it to the AI."""
    from nasby import db, reading
    cl, sent = ai
    assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 3}
    with db.connect() as c:
        assert reading.process_batch(c, [], 10) == 2
    _only_the_open_one(sent)
    read = {r["path"]: r["read_by"] for r in _rows("SELECT path, read_by FROM items")}
    assert read == {"Volume1/Papers/Lease 12 Oak St Unit B.pdf": "ai", "Volume1/Papers/Roof.pdf": "ai", "Volume1/usb/Lease 12 Oak St.pdf": None}
    _scan()                                                                 # and the next scan takes it out of the queue, as before
    assert _rows("SELECT status FROM items WHERE path LIKE 'Volume1/usb/%%'") == [{"status": "done"}]
    with db.connect() as c:
        assert reading.process_batch(c, [], 10) == 0
    _only_the_open_one(sent)


def test_the_ai_makes_no_numbers_for_a_short_file_on_a_locked_drives_other_road(ai, monkeypatch):
    """A file with next to nothing in it is read by the rules, and isn't in the AI's queue. But where the AI's computer makes the
    numbers for search by meaning, its name and its words went there all the same after "Read documents again"."""
    from nasby import db, reading
    cl, sent = ai
    ollama = next(m for n, m in sys.modules.items() if n.endswith("addon_ai.ollama"))
    monkeypatch.setattr(ollama, "can_embed", lambda: True)
    monkeypatch.setattr(ollama, "embed", lambda text, kind="document": sent.append(text) or [0.0] * 768)
    _rows("UPDATE items SET ocr_source = 'vision', text_content = CASE WHEN path LIKE 'Volume1/usb/%%' THEN 'PIN X1234567' ELSE 'This one is for unit B.' END RETURNING id")
    assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 3}
    with db.connect() as c:
        done = reading.process_plain(c, []), reading.process_batch(c, [], 10)       # the quick loop, and the AI's
    _only_the_open_one(sent)
    assert not any("12 Oak St.pdf" in s for s in sent) and done == (2, 0)


def test_finding_leases_gives_the_ai_nothing_from_a_locked_drives_other_road(ai):
    """A property's "Find leases" has the AI read each lease that names the property. One on a locked drive went there too.
    It's still suggested to the owner, whose own search has it, by what its name says."""
    cl, sent = ai
    pid = cl.post("/api/properties", json={"name": "Oak", "keywords": ["12 Oak St"]}).json()["id"]
    found = cl.post(f"/api/properties/{pid}/units/find").json()
    assert sorted(s["path"] for s in found["suggestions"]) == ["Volume1/Papers/Lease 12 Oak St Unit B.pdf", "Volume1/usb/Lease 12 Oak St.pdf"]
    assert (found["used_ai"], found["leases_found"], len(sent)) == (True, 2, 1)
    _only_the_open_one(sent)


# ---------------------------------------------------------------- what takes the room on a locked drive
def _measured(monkeypatch, nas, host, drives, files):
    """The daily look at what takes the room, of the whole volume: `nas` here is `host` on the NAS. These drives are added,
    and these files are there, by their paths on the NAS."""
    from nasby import analytics, db
    monkeypatch.setattr(analytics, "VOLUME", str(nas)), monkeypatch.setattr(analytics, "VOLUME_HOST", host)
    for path in files:
        full = f"{nas}{path[len(host.rstrip('/')):]}"
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(os.urandom(20_000))
        if ".sparsebundle/" in path:                                        # a backup that hasn't been made for weeks
            os.utime(full, (time.time() - 40 * 86400,) * 2)
    for d in drives:
        os.makedirs(_full(d["name"]), exist_ok=True)
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps(drives))
        analytics.scan_volume(c)


def _room(nas, rel):
    """What a folder of the volume takes, and how many files are in it."""
    sizes = [os.stat(os.path.join(d, n)).st_blocks * 512 for d, _, names in os.walk(f"{nas}/{rel}") for n in names]
    return sum(sizes), len(sizes)


@pytest.mark.parametrize("host, at", (("/volume1", "/volume1/usb"), ("/", "/mnt/usb")))
def test_analytics_names_nothing_thats_on_a_locked_drive(cl, monkeypatch, tmp_path_factory, host, at):
    """Analytics keeps what's in a locked folder out of its lists. It looked for that folder's path in Nasby along the path on
    the NAS, where a drive has another name. So with all of a drive locked, its folders and the backups on it were listed all
    the same, for the owner without the password and for an Admin, and an alert named a backup on it."""
    from nasby import config, connections, db, notify
    nas = tmp_path_factory.mktemp("nas")
    drives = [{"path": f"{at}1", "name": "Letters"}, {"path": f"{at}10", "name": "Films"}]
    macs = [f"{d['path']}/{mac}.sparsebundle" for d, mac in zip(drives, ("Ann's MacBook", "Den's MacBook"))]
    _measured(monkeypatch, nas, host, drives, [f"{m}/bands/0" for m in macs] + [f"{d['path']}/{f}" for d in drives for f in ("Medical/scan.pdf", "Medical/2024/more.pdf", "list.txt")])
    drive = drives[0]["path"][len(host.rstrip("/")):].strip("/")            # the locked one, as the look at the volume has it
    inside = lambda p: f"{p}/".startswith(f"{drive}/")
    admin, was = _account(cl, "Kim", "admin"), _takes_the_room(cl)
    assert was[1] == set(macs) and sum(inside(p) for p in was[0]) in (1, 3) and _takes_the_room(admin) == was
    assert cl.post("/api/locked", json={"path": "Letters"}).status_code == 200
    # the owner sees in Browse that the drive is there: it's one line, with all that it holds
    now, named = _takes_the_room(cl)
    assert named == {macs[1]} and now == {**{p: v for p, v in was[0].items() if not inside(p)}, drive: _room(nas, drive)}
    # to an Admin it isn't there
    assert _takes_the_room(admin) == ({p: v for p, v in was[0].items() if not inside(p)}, {macs[1]})
    # with the password it's all there, in that browser
    other = _browser(cl)
    assert other.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert _takes_the_room(other) == was and _takes_the_room(cl)[0] == now
    # and an alert says that a backup is overdue, but not which
    monkeypatch.setattr(config, "NOTIFY_EVENTS", ["backup"])
    with db.connect() as c:
        assert sorted(a[0] for a in notify.alerts(c)) == ["Backup overdue: Den's MacBook", "Backup overdue: one in a locked folder"]
        assert sorted(connections.summary(c)["backups_overdue_names"]) == ["Den's MacBook", "one in a locked folder"]


def test_analytics_names_nothing_thats_in_a_folder_locked_on_a_drive(cl, monkeypatch, tmp_path_factory):
    """So with one folder of a drive locked: Letters/tax is /volume1/usb1/tax on the NAS."""
    from nasby import connections, db
    nas = tmp_path_factory.mktemp("nas")
    macs = ["/volume1/usb1/tax/Old Mac.sparsebundle", "/volume1/usb1/Mac.sparsebundle"]
    _measured(monkeypatch, nas, "/volume1", [{"path": "/volume1/usb1", "name": "Letters"}],
              [f"{m}/bands/0" for m in macs] + ["/volume1/usb1/tax/2024/return.pdf", "/volume1/usb1/open/a.pdf", "/volume1/taxes/a.pdf", "/volume1/tax/a.pdf"])
    admin, was = _account(cl, "Kim", "admin"), _takes_the_room(cl)
    assert was[0].keys() == {"usb1/tax", "usb1/Mac.sparsebundle", "usb1/open", "taxes", "tax"} and was[1] == set(macs)
    os.makedirs(_full("Letters/tax"))
    assert cl.post("/api/locked", json={"path": "Letters/tax"}).status_code == 200
    assert _takes_the_room(cl) == (was[0], {macs[1]})                       # one line, as it was: the folder is there, and what it holds
    assert _takes_the_room(admin) == ({p: v for p, v in was[0].items() if p != "usb1/tax"}, {macs[1]})
    with db.connect() as c:
        assert sorted(connections.summary(c)["backups_overdue_names"]) == ["Mac", "one in a locked folder"]


@pytest.mark.parametrize("host, root", (("/", "/volume2/nas"), ("/", "/home/me"), ("/volume2", "/volume2/nas")))
def test_analytics_still_names_whats_in_the_main_folder_on_a_locked_drive(cl, monkeypatch, tmp_path_factory, host, root):
    """The main folder can lie on a drive that's added too, and so can another drive. With that drive locked as a whole they
    are as open as before, to a scan and here: only what else is on the drive is kept out of the lists. The drive is one
    line for the owner, by its path on the NAS when it's the very volume that is measured."""
    from nasby import config
    nas, cut = tmp_path_factory.mktemp("nas"), len(host.rstrip("/"))
    monkeypatch.setattr(config, "DATA_ROOT", f"{nas}{'/volume2/nas'[cut:]}")
    monkeypatch.setenv("NAS_ROOT", root)                    # /home/me: the NAS has another path for it, and the look at the volume met it where it is
    macs = [f"/volume2/{m}.sparsebundle" for m in ("nas/Docs/Mac", "films/Film Mac", "tm/Old Mac")]
    drives = [{"path": "/volume2", "name": "Second"}, {"path": "/volume2/films/", "name": "Films"}]
    _measured(monkeypatch, nas, host, drives, [f"{m}/bands/0" for m in macs] + ["/volume2/nas/Docs/a.pdf", "/volume2/films/film.mkv", "/volume2/tm/notes/a.txt", "/volume2/b.txt"])
    admin, was = _account(cl, "Kim", "admin"), _takes_the_room(cl)
    on = lambda *tops: {p: v for p, v in was[0].items() if any(f"{host.rstrip('/')}/{p}/".startswith(f"/volume2/{t}/") for t in tops)}
    open_, line = on("nas", "films"), "/volume2"[cut:].strip("/") or "/volume2"
    assert 2 <= len(open_) <= len(was[0]) - 2 and line not in open_ and was[1] == set(macs)
    assert cl.post("/api/locked", json={"path": "Second"}).status_code == 200
    rest = tuple(all_ - sum(v[i] for v in open_.values()) for i, all_ in enumerate(_room(nas, "/volume2"[cut:].strip("/"))))
    assert _takes_the_room(cl) == ({**open_, line: rest}, set(macs[:2]))
    assert _takes_the_room(admin) == (open_, set(macs[:2]))
    assert cl.post("/api/locked", json={"path": "Films"}).status_code == 200            # that drive is locked by itself now
    assert _takes_the_room(admin) == (on("nas"), {macs[0]})


# ---------------------------------------------------------------- what's sent to a folder that's locked
SHUT = (400, {"detail": "That's in a locked folder"})
NOT_TAKEN = "That's in a locked folder. Nothing this phone sends is taken: add it again with another folder."


def _anon():
    from fastapi.testclient import TestClient
    from nasby import api
    return TestClient(api.app)


def _phone(who, name, folder):
    """A phone that sends into this folder. What comes back sends one photo from it, and says what the phone was told."""
    r = who.post("/api/phone", json={"name": name, "folder": folder})
    assert r.status_code == 200, r.text
    n = iter(range(100))

    def send():
        body = b"\xff\xd8\xff " + f"{name} {next(n)}".encode()
        sent = _anon().post("/api/send", params={"name": f"{name}.jpg"}, content=body, headers={"Authorization": f"Bearer {r.json()['key']}"})
        return sent.status_code, sent.json()
    return send


def _cards(who):
    """The phones on the account's page in Settings, each with why nothing it sends is taken. "" when nothing is said of that."""
    return {d["name"]: d.get("stopped", "") for d in who.get("/api/phone").json()["devices"]}


def _on_disk(*folders):
    return sorted(os.path.relpath(os.path.join(d, n), _full("")) for f in folders for d, _, names in os.walk(_full(f)) for n in names)


def test_nothing_is_saved_to_a_locked_drive_by_its_other_road_while_the_drive_is_away(cl, monkeypatch, tmp_path):
    """With the drive there, a phone that sends to it by the other road is told that it's in a locked folder. With the drive
    unplugged it was told "Saved": the photo went into the empty folder at the drive's place, where no list shows it, and
    was out of sight for good once the drive was back. The same for an upload in Browse and for a new folder there."""
    from nasby import storage
    one = _two_roads(monkeypatch)
    for at in ("Volume1/usb/Camera", "Usb/Camera", "Volume1/Inbox"):
        os.makedirs(_full(at))
    ann, ipad = _phone(cl, "Ann", "Volume1/usb/Camera"), _phone(cl, "iPad", "Volume1/Inbox")
    assert ann()[0] == ipad()[0] == 200 and _on_disk("Volume1/usb", "Usb") == ["Usb/Camera/Ann.jpg"]
    _lock_usb(cl)
    _scan()
    said = lambda r: (r.status_code, r.json())
    asks = {"a phone": ann, "an upload": lambda: said(cl.post("/api/fs/upload", params={"path": "Volume1/usb/Camera", "name": "a.txt"}, content=b"a")),
            "a new folder": lambda: said(cl.post("/api/fs/folder", json={"path": "Volume1/usb", "name": "New"}))}
    assert {how: ask() for how, ask in asks.items()} == dict.fromkeys(asks, SHUT)
    _unplug(tmp_path, monkeypatch, one)
    for _ in range(2):                                      # the scan after it keeps the lock
        assert {how: ask() for how, ask in asks.items()} == dict.fromkeys(asks, SHUT)
        assert os.listdir(_full("Volume1/usb")) == [] and ipad()[0] == 200
        _scan()
    # the drive is back, and when it isn't to be locked any more it's open by that road at once, before the next scan
    one["one"] = True
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    assert {how: ask() for how, ask in asks.items()} == dict.fromkeys(asks, SHUT)
    assert cl.post("/api/locked/remove", json={"path": "Usb", "password": TEST_PASSWORD}).status_code == 200
    assert {how: ask()[0] for how, ask in asks.items()} == dict.fromkeys(asks, 200)
    assert _on_disk("Usb") == ["Usb/Camera/Ann.jpg", "Usb/Camera/a.txt"] and os.listdir(_full("Volume1/usb")) == []


def test_a_phones_card_says_why_nothing_it_sends_is_taken(cl, monkeypatch, tmp_path):
    """A phone whose folder was locked since, or is on a locked drive by another road, is refused with each photo. Whoever sends
    by a Shortcut may not see that, and in Settings the phone was listed as if all was well."""
    one = _two_roads(monkeypatch)
    for at in ("Volume1/usb/Camera", "Usb/Camera", "Volume1/Vault/Phone", "Volume1/Inbox"):
        os.makedirs(_full(at))
    kid, uid = _kid(cl)
    mine = {n: _phone(cl, n, at) for n, at in (("by the road", "Volume1/usb/Camera"), ("in a folder", "Volume1/Vault/Phone"), ("open", "Volume1/Inbox"))}
    theirs = {n: _phone(kid, n, at) for n, at in (("Kid by the road", "Volume1/usb/Camera"), ("Kid in a folder", "Volume1/Vault/Phone"), ("Kid open", "Volume1/Inbox"))}
    assert {send()[0] for send in (*mine.values(), *theirs.values())} == {200}
    assert _cards(cl) == dict.fromkeys(mine, "") and _cards(kid) == dict.fromkeys(theirs, "")
    assert not any("stopped" in d for d in cl.get("/api/phone").json()["devices"])
    _lock_usb(cl)
    assert cl.post("/api/locked", json={"path": "Volume1/Vault"}).status_code == 200
    _scan()
    # to another account a locked folder isn't there: it's told that nothing is taken, and not why
    no = "Your account can't put files into that folder any more. Nothing this phone sends is taken: add it again with another folder."
    for away in (False, True):
        if away:
            _unplug(tmp_path, monkeypatch, one)
        assert _cards(cl) == {"by the road": NOT_TAKEN, "in a folder": NOT_TAKEN, "open": ""}
        assert _cards(kid) == {"Kid by the road": no, "Kid in a folder": no, "Kid open": ""}
        assert [n for n, send in (*mine.items(), *theirs.items()) if send()[0] == 200] == ["open", "Kid open"]
    for at in ("Usb", "Volume1/Vault"):
        assert cl.post("/api/locked/remove", json={"path": at, "password": TEST_PASSWORD}).status_code == 200
    assert _cards(cl)["in a folder"] == _cards(kid)["Kid in a folder"] == ""
    # the drive's own name says that it isn't connected, for as long as that is so
    _rows("UPDATE device_keys SET folder = 'Usb/Camera' WHERE name LIKE '%%by the road' RETURNING id")
    assert _cards(cl)["by the road"] == _cards(kid)["Kid by the road"] == "The drive it goes to isn't connected right now. Nothing this phone sends is taken meanwhile."
    # and so does the card of an account that may do less than it could when the phone was added
    assert cl.put(f"/api/accounts/{uid}", json={"role": "viewer"}).status_code == 200
    assert kid.post("/api/login", json={"name": "Kid", "password": SECRET}).status_code == 200
    assert _cards(kid)["Kid open"] == no and theirs["Kid open"]()[0] == 403


def test_an_upload_link_into_a_locked_folder_says_so_in_the_list(cl, monkeypatch, tmp_path):
    """The same in the list of upload links beside the phones: the link was shown as one to send on, with its address, while
    every file sent through it was refused."""
    one = _two_roads(monkeypatch)
    for at in ("Volume1/usb/Camera", "Usb/Camera", "Volume1/Vault", "Volume1/Inbox"):
        os.makedirs(_full(at))
    links = {at: cl.post("/api/upload-links", json={"folder": at, "title": at, "ask_name": False}).json()["url"] for at in ("Volume1/usb/Camera", "Volume1/Vault", "Volume1/Inbox")}
    links = {at: url[url.index("/u/"):] for at, url in links.items()}
    listed = lambda: {r["title"]: (bool(r["url"]), r.get("stopped")) for r in cl.get("/api/upload-links").json()}
    send = lambda at: _anon().put(f"{links[at]}/file", params={"name": "a.txt"}, content=b"a").status_code
    assert listed() == dict.fromkeys(links, (True, None)) and {send(at) for at in links} == {200}
    _lock_usb(cl)
    assert cl.post("/api/locked", json={"path": "Volume1/Vault"}).status_code == 200
    _scan()
    for away in (False, True):
        if away:
            _unplug(tmp_path, monkeypatch, one)
        no = (False, "That's in a locked folder. Nobody can use it.")
        assert listed() == {"Volume1/usb/Camera": no, "Volume1/Vault": no, "Volume1/Inbox": (True, None)}
        assert send("Volume1/Inbox") == 200 and send("Volume1/Vault") == 409 and send("Volume1/usb/Camera") == 409     # a stranger isn't told why
    # one that has ended says that, as before
    gone = next(r["id"] for r in cl.get("/api/upload-links").json() if r["title"] == "Volume1/Vault")
    assert cl.post(f"/api/upload-links/{gone}/end").status_code == 200 and listed()["Volume1/Vault"] == (False, None)
    assert cl.post("/api/locked/remove", json={"path": "Usb", "password": TEST_PASSWORD}).status_code == 200
    _scan()
    assert listed()["Volume1/usb/Camera"] == (True, None)


# ---------------------------------------------------------------- where the NAS's own recycle folders are
def _bins(who):
    """The Recycle bin page: each recycle folder it names, with what's in it, what it says of all of them together, and how much
    it says is in locked folders."""
    b = who.get("/api/analytics/recycle").json()["bin"]
    return {f["path"]: (f["bytes"], f["files"]) for f in b["folders"]}, (b["bytes"], b["files"], b["count"]), b.get("locked")


def _all_of(bins, locked=None):
    """What that page says when these are all it names."""
    return bins, (sum(b for b, _ in bins.values()), sum(n for _, n in bins.values()), len(bins)), locked


def _measure():
    from nasby import analytics, db
    with db.connect() as c:
        analytics.scan_volume(c)


@pytest.mark.parametrize("home", ("home/me", ""))
def test_the_recycle_bin_page_doesnt_say_that_theres_one_in_a_locked_folder(cl, monkeypatch, tmp_path_factory, home):
    """A NAS keeps a recycle folder in some folders. Of one in a locked folder no file was named, but the page said where it is and what's
    in it, and so how the folders above it are called: to the owner without the password, and to an Admin, to whom a locked folder isn't there."""
    from nasby import analytics, config
    nas = tmp_path_factory.mktemp("nas")
    if home:                                                # the main folder is somewhere on the volume that's measured
        monkeypatch.setattr(config, "DATA_ROOT", f"{nas}/{home}")
        top = f"/volume1/{home}/"
        _measured(monkeypatch, nas, "/volume1", [], [])
    else:                                                   # or it's all there is to measure
        monkeypatch.setattr(analytics, "VOLUME", str(nas / "none"))
        top = ""
    open_ = [f"{top}{f}" for f in (".recycle", "Docs/.recycle", "Private/Taxes 2/.recycle")]
    shut = [f"{top}{f}" for f in ("Private/Taxes/.recycle", "Private/Taxes/Divorce 2025/#recycle")]
    for f in (".recycle/Private/Taxes/old.pdf", "Docs/.recycle/a.pdf", "Docs/.recycle/b.pdf", "Private/Taxes 2/.recycle/c.pdf",
              "Private/Taxes/.recycle/w2.pdf", "Private/Taxes/Divorce 2025/#recycle/letter.pdf"):
        _write(f, os.urandom(20_000))
    _measure()
    admin, every = _account(cl, "Kim", "admin"), _bins(cl)
    assert sorted(every[0]) == sorted(open_ + shut) and every == _all_of(every[0]) == _bins(admin)
    assert cl.post("/api/locked", json={"path": "Private/Taxes"}).status_code == 200
    rest, held, other = {p: b for p, b in every[0].items() if p in open_}, sum(every[0][p][0] for p in shut), _browser(cl)
    assert other.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    for _ in range(2):                                      # locked after it was measured, and before
        # the owner, who knows of the locked folder, is told how much is in there: Analytics counts that too, and leads here
        assert _bins(cl) == _all_of(rest, held) and _bins(admin) == _all_of(rest)
        assert _bins(other) == every                        # opened with the password, in that browser
        _measure()
    assert cl.post("/api/locked/remove", json={"path": "Private/Taxes", "password": TEST_PASSWORD}).status_code == 200
    assert _bins(cl) == _bins(admin) == every


@pytest.mark.parametrize("whole", (True, False))
@pytest.mark.parametrize("lock", ("Usb", "Usb/Medical"))
def test_whats_locked_on_a_drive_isnt_named_where_the_nas_shows_that_drive_a_second_time(cl, monkeypatch, tmp_path_factory, lock, whole):
    """The NAS can show a drive inside another one that was added too. The daily look at what takes the room meets it there as well, and that wasn't
    known for the locked drive: its recycle folders were listed, what's in them could be opened, and Analytics named the backups on it."""
    from nasby import analytics, db, storage
    nas, one = tmp_path_factory.mktemp("nas"), {"one": True}
    drive = (".recycle/a.pdf", "Medical/.recycle/b.pdf", "Medical/Divorce/.recycle/c.pdf", "Medical/Den.sparsebundle/bands/0")
    files = [f"{at}/{f}" for at in ("Usb", "Volume1/disk") for f in drive]
    # Volume1 has a recycle folder of its own, also with what was deleted on that drive, and the main folder inside it, with a
    # folder that's called like the locked one. Those are as open as they were
    own, not_own = "Volume1/.recycle/d.pdf", "Volume1/.recycle/disk/Medical/f.pdf"
    files += [own, not_own, "Volume1/@home/me/Medical/.recycle/e.pdf"]
    for f in files:
        _write(f, os.urandom(20_000))
    real, same = os.stat, {_full("Volume1/disk"): _full("Usb"), _full("Volume1/@home/me"): _full("").rstrip("/")}
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: real(same.get(str(p), p) if one["one"] else p, *a, **k))
    monkeypatch.setattr(storage, "offline", lambda conn: [] if one["one"] else ["Usb"])
    named = lambda f: f"/{f}".replace("/Usb", "/mnt/usb").replace("/Volume1", "/volume1") if whole else f
    _measured(monkeypatch, nas, "/", [{"path": "/volume1", "name": "Volume1"}, {"path": "/mnt/usb", "name": "Usb"}], [named(f) for f in files] if whole else [])
    if not whole:                                           # the volume isn't there to be measured: the main folder is, and in it what was added
        monkeypatch.setattr(analytics, "VOLUME", str(nas / "none"))
    _scan(), _measure()
    admin, every, room = _account(cl, "Kim", "admin"), _bins(cl), _takes_the_room(cl)
    deleted = {f: (named(f[:f.index("/.recycle/")] + "/.recycle"), f[f.index("/.recycle/") + 10:]) for f in files if "/.recycle/" in f}
    assert {b for b, _ in deleted.values()} == set(every[0]) and len(every[0]) == 8 and every == _bins(admin) and len(room[1]) == 2
    asked = lambda who, f: [who.get(f"/api/recycle/{what}", params=at).status_code
                            for what, at in (("list", {"folder": deleted[f][0]}), ("file", dict(zip(("folder", "path"), deleted[f]))))]
    assert all(asked(admin, f) == [200, 200] for f in deleted)
    assert cl.post("/api/locked", json={"path": lock}).status_code == 200
    both = (lock, lock.replace("Usb", "Volume1/disk"))
    lines = [named(at).strip("/") for at in both]           # as Analytics has them
    shut = [f for f in deleted if f.startswith(tuple(f"{at}/" for at in both))]
    rest = {p: b for p, b in every[0].items() if p not in {deleted[f][0] for f in shut}}
    held = sum(b for b, _ in every[0].values()) - sum(b for b, _ in rest.values())
    assert len(shut) == (6 if lock == "Usb" else 4)

    def closed():
        assert _bins(cl) == _all_of(rest, held) and _bins(admin) == _all_of(rest)
        for who in (cl, admin):
            assert all(asked(who, f) == [404, 404] for f in shut) and asked(who, own) == [200, 200] and asked(who, not_own) == [200, 404]
            page = who.get("/api/analytics/recycle").text
            assert "d.pdf" in page and not any(os.path.basename(f) in page for f in (*shut, not_own))
            folders, backups = _takes_the_room(who)         # in Analytics it's one line for the owner at most, and isn't there for an Admin
            assert not backups and not [p for p in folders if p.startswith(tuple(f"{at}/" for at in lines)) or who is admin and p in lines]
        with db.connect() as c:                             # and what an alert calls the backups
            assert [b["name"] for b in analytics.told_backups(c, json.loads(db.get_state(c, "analytics_volume")))] == ["one in a locked folder"] * 2
    closed()                                                # locked after it was measured
    _scan(), _measure(), closed()                           # and before
    if lock == "Usb":                                       # with the drive unplugged the disk can't say any more which one it is: the last scan did
        one["one"] = False
        closed()
        one["one"] = True
    assert cl.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert _bins(cl) == every and _takes_the_room(cl) == room and _bins(admin) == _all_of(rest)
