"""A phone's photo backup (photo_backup.py): every photo arrives whole, once and checked, and nobody learns what's not for them."""
import errno
import hashlib
import json
import os
import threading
import time
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_accounts_files import ALL, PW, nas  # noqa: F401  (nas: a fixture)

P = 1000                                # a piece, here
TAKEN = "2026-12-24T23:30:00-05:00"     # on the 25th in UTC, and the phone says the 24th
AT = 1798173000
INTO = "Photos/2026/2026-12"


@pytest.fixture(autouse=True)
def small(monkeypatch):
    from nasby import photo_backup
    monkeypatch.setattr(photo_backup, "PIECE", P)
    photo_backup._failed.clear()


def _hash(data):
    h = hashlib.blake2b(str(len(data)).encode(), digest_size=20)
    h.update(data)
    return h.hexdigest()


def part(kind, name, data):
    return {"kind": kind, "name": name, "size": len(data), "hash": _hash(data), "sha256": hashlib.sha256(data).hexdigest()}


def photo(parts, id="one", taken=TAKEN):
    """parts: {kind: (name, data)}"""
    return {"id": id, "taken": taken, "parts": [part(k, *v) for k, v in parts.items()]}


def ask(t, *photos, status=200, **more):
    r = t.post("/api/photos/backup", json={"folder": "Photos", "device": "iPhone", "photos": photos, **more})
    assert r.status_code == status, r.text
    return r.json()["photos"] if status == 200 else r.json()["detail"]


def put(t, send, kind, n, data, status=200):
    r = t.put(f"/api/photos/backup/{send}/{kind}/{n}", content=data[n * P:(n + 1) * P])
    assert r.status_code == status, r.text
    return r.json()


def later(t, *photos, **more):
    """Asked until it isn't "later" any more."""
    for _ in range(200):
        a = ask(t, *photos, **more)
        if all(x["state"] != "later" for x in a):
            return a
        time.sleep(0.02)
    raise AssertionError(a)


def send(t, parts, id="one", taken=TAKEN, **more):
    """All of it: the last answer."""
    a, = later(t, photo(parts, id, taken), **more)
    assert a["state"] == "send", a
    out = None
    for p in a["parts"]:
        for n in p["missing"]:
            out = put(t, a["send"], p["kind"], n, parts[p["kind"]][1])
    assert out["done"], out
    return out


def there(nas, sub="Photos"):  # noqa: F811
    top = nas.root / sub
    return {str(p.relative_to(top)): p.read_bytes() for p in top.rglob("*") if p.is_file()} if top.exists() else {}


def rows(sql, *a):
    from nasby import db
    with db.connect() as c:
        r = c.execute(sql, a)
        return r.fetchall() if r.description else []


def bytes_(n, seed=1):
    return hashlib.shake_128(str(seed).encode()).digest(n)


LIVE = {"photo": ("IMG_0001.HEIC", bytes_(2500)), "motion": ("IMG_0001.MOV", bytes_(1200, 2))}
FULL = {**LIVE, "raw": ("IMG_0001.DNG", bytes_(900, 3)), "edit": ("FullSizeRender.heic", bytes_(1100, 4)), "edit_motion": ("FullSizeRender.mov", bytes_(700, 5))}


# ---------------------------------------------------------------- the plain case
def test_a_photo_comes_with_all_its_parts_or_not_at_all(nas):  # noqa: F811
    a, = ask(nas.api, photo(FULL))
    assert a["state"] == "send" and [(p["kind"], p["missing"]) for p in a["parts"]] == [
        ("photo", [0, 1, 2]), ("motion", [0, 1]), ("raw", [0]), ("edit", [0, 1]), ("edit_motion", [0])]
    todo = [(p["kind"], n) for p in a["parts"] for n in p["missing"]][::-1]         # the last piece first
    for i, (kind, n) in enumerate(todo[:-1]):
        assert put(nas.api, a["send"], kind, n, FULL[kind][1]) == {"left": len(todo) - 1 - i, "done": False}
        assert all(os.path.basename(f).startswith(".nasby-upload-") for f in there(nas))
        assert not rows("SELECT 1 FROM items WHERE path LIKE 'Photos/%%'")
    out = put(nas.api, a["send"], *todo[-1], FULL["photo"][1])
    names = {"photo": "IMG_0001.HEIC", "motion": "IMG_0001.MOV", "raw": "IMG_0001.DNG", "edit": "IMG_E0001.heic", "edit_motion": "IMG_E0001.mov"}
    assert there(nas) == {f"2026/2026-12/{n}": FULL[k][1] for k, n in names.items()}
    assert out["left"] == 0 and out["done"] and out["path"] == f"{INTO}/IMG_0001.HEIC" and len(out["items"]) == 5
    r = {x["path"]: x for x in rows("SELECT * FROM items WHERE path LIKE 'Photos/%%'")}
    assert r[out["path"]]["id"] == out["items"][0] and {x["mtime"].timestamp() for x in r.values()} == {AT}
    assert r[out["path"]]["hash"] == _hash(FULL["photo"][1])
    assert len(rows("SELECT 1 FROM file_events WHERE kind = 'added' AND path LIKE 'Photos/%%'")) == 5
    assert (nas.root / out["path"]).stat().st_mode & 0o777 == (nas.root / INTO).stat().st_mode & 0o666
    assert ask(nas.api, photo(FULL)) == [{"id": "one", "state": "there"}]


def test_asked_again_it_goes_on_where_it_stopped(nas):  # noqa: F811
    a, = ask(nas.api, photo(LIVE))
    put(nas.api, a["send"], "photo", 1, LIVE["photo"][1])
    b, = ask(nas.api, photo(LIVE))
    assert b["send"] == a["send"] and b["parts"] == [{"kind": "photo", "missing": [0, 2]}, {"kind": "motion", "missing": [0, 1]}]
    # the hidden file went away meanwhile: that part comes again, from the start
    for f in (nas.root / INTO).iterdir():
        f.unlink()
    put(nas.api, a["send"], "photo", 0, LIVE["photo"][1], status=409)
    c, = ask(nas.api, photo(LIVE))
    assert c["send"] == a["send"] and c["parts"][0] == {"kind": "photo", "missing": [0, 1, 2]}
    send(nas.api, LIVE)


def test_the_answer_to_the_last_piece_gets_lost(nas):  # noqa: F811
    a, = ask(nas.api, photo(LIVE))
    out = send(nas.api, LIVE)
    assert put(nas.api, a["send"], "motion", 1, LIVE["motion"][1]) == out
    assert ask(nas.api, photo(LIVE))[0]["state"] == "there" and len(there(nas)) == 2
    # another phone with the same photo, or the same one after the app was installed anew
    assert ask(nas.api, photo(LIVE, id="else"), device="iPad")[0]["state"] == "there"


def test_the_same_piece_twice_at_once(nas):  # noqa: F811
    a, = ask(nas.api, photo(LIVE))
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda j: nas.api.put(f"/api/photos/backup/{a['send']}/{j[0]}/{j[1]}", content=LIVE[j[0]][1][j[1] * P:(j[1] + 1) * P]),
                            [("photo", 0), ("photo", 0), ("photo", 1), ("photo", 2), ("motion", 0), ("motion", 1), ("motion", 1), ("photo", 1)]))
    assert {r.status_code for r in got} <= {200, 409} and any(r.json().get("done") for r in got), [r.text for r in got]
    assert there(nas) == {"2026/2026-12/IMG_0001.HEIC": LIVE["photo"][1], "2026/2026-12/IMG_0001.MOV": LIVE["motion"][1]}
    assert len(rows("SELECT 1 FROM file_events WHERE path LIKE 'Photos/%%'")) == 2          # its last step ran once


def test_who_sends_a_piece_again_takes_over_from_the_one_that_hangs(nas):  # noqa: F811
    from fastapi import HTTPException
    from nasby import photo_backup
    a, = ask(nas.api, photo(LIVE))
    old, path, at, size = photo_backup._begin(a["send"], "photo", 0)
    put(nas.api, a["send"], "photo", 0, LIVE["photo"][1])
    fd = os.open(path, os.O_WRONLY)
    with pytest.raises(HTTPException) as e:                 # it wakes up, and would write over what was checked
        old.write(fd, b"\0" * 10, 0)
    os.close(fd)
    assert e.value.status_code == 409
    assert photo_backup._begin(a["send"], "photo", 0) is None
    send(nas.api, LIVE)


def test_two_phones_each_with_another_img_0001(nas):  # noqa: F811
    other = {"photo": ("IMG_0001.HEIC", bytes_(2500, 11)), "motion": ("IMG_0001.MOV", bytes_(1200, 12)), "edit": ("x.jpg", bytes_(300, 13))}
    sends = [(ask(nas.api, photo(x), device=d)[0]["send"], x) for d, x in (("A", LIVE), ("B", other))]
    for s, x in sends:
        for k, (_, data) in x.items():
            for n in range(-(-len(data) // P)):
                if (k, n) != ("photo", 0):
                    put(nas.api, s, k, n, data)
    with ThreadPoolExecutor(2) as pool:
        outs = list(pool.map(lambda j: put(nas.api, j[0], "photo", 0, j[1]["photo"][1]), sends))
    assert all(o["done"] for o in outs)
    for o, (_, x) in zip(outs, sends):
        stem = o["path"][:-5]
        assert (nas.root / o["path"]).read_bytes() == x["photo"][1] and (nas.root / f"{stem}.MOV").read_bytes() == x["motion"][1]
    edit = outs[1]["path"].replace("IMG_0001", "IMG_E0001").replace(".HEIC", ".jpg")
    assert (nas.root / edit).read_bytes() == other["edit"][1] and len(there(nas)) == 5
    assert {os.path.basename(o["path"]) for o in outs} == {"IMG_0001.HEIC", "IMG_0001 (2).HEIC"}


def test_the_same_photo_from_two_phones_is_stored_once(nas):  # noqa: F811
    a, b = (ask(nas.api, photo(LIVE, id=d), device=d)[0]["send"] for d in "AB")
    for s in (a, b):
        for k, n in (("photo", 0), ("photo", 1), ("photo", 2), ("motion", 0)):
            put(nas.api, s, k, n, LIVE[k][1])
    with ThreadPoolExecutor(2) as pool:
        x, y = pool.map(lambda s: put(nas.api, s, "motion", 1, LIVE["motion"][1]), (a, b))
    assert x == y and len(there(nas)) == 2


@pytest.mark.parametrize("left, first", [("IMG_0001.MOV", "IMG_0001 (2)"), ("IMG_E0001.JPG", "IMG_0001 (2)"), ("img_0001.png", "IMG_0001 (2)"), ("IMG_0001.txt", "IMG_0001")])
def test_a_name_is_taken_when_its_another_pictures(nas, left, first):  # noqa: F811
    nas.file(f"{INTO}/{left}", b"somebody's")
    assert send(nas.api, LIVE)["path"] == f"{INTO}/{first}.HEIC"
    assert (nas.root / INTO / left).read_bytes() == b"somebody's"


def test_a_name_that_only_the_index_still_has_is_taken(nas):  # noqa: F811
    i = nas.file(f"{INTO}/IMG_0001.HEIC", b"it went", tags=["beach"])
    (nas.root / INTO / "IMG_0001.HEIC").unlink()
    out = send(nas.api, LIVE)
    assert out["path"] == f"{INTO}/IMG_0001 (2).HEIC" and i not in out["items"]


def test_edit_names():
    from nasby.photo_backup import _edit_of, edit_name
    for stem, edit in (("IMG_0001", "IMG_E0001"), ("IMG_0001 (2)", "IMG_E0001 (2)"), ("Trip", "Trip-edited"), ("Trip (3)", "Trip-edited (3)"), ("img_1", "img_1-edited")):
        assert edit_name(stem) == edit and _edit_of(edit) == stem
    assert _edit_of("Trip") is None and _edit_of("-edited") is None


# ---------------------------------------------------------------- what counts as there
def test_what_another_program_copied_isnt_sent(nas):  # noqa: F811
    for k, (n, d) in LIVE.items():
        nas.file(f"Old phone/{k}/x{n}", d, hash=_hash(d))
    assert ask(nas.api, photo(LIVE))[0]["state"] == "there"


def test_one_that_wasnt_read_yet_is_compared(nas):  # noqa: F811
    nas.file("Old/a.HEIC", LIVE["photo"][1])
    nas.file("Old/b.MOV", bytes(1200))                  # as long as the clip, and not it
    p = photo({"photo": LIVE["photo"]})
    assert ask(nas.api, p)[0]["state"] == "later" and later(nas.api, p)[0]["state"] == "there"
    assert [x["kind"] for x in later(nas.api, photo(LIVE))[0]["parts"]] == ["motion"]


@pytest.mark.parametrize("how", ["changed", "dated", "gone", "link", "damaged", "trash", "restored", "originals", "ann", "locked", "hidden"])
def test_what_doesnt_count(nas, how):  # noqa: F811
    from nasby import db, prefs
    data = LIVE["photo"][1]
    place = {"trash": "_to_delete/a.HEIC", "restored": "_restored/a.HEIC", "originals": "_originals/a.HEIC", "ann": "Users/Ann/a.HEIC", "locked": "Vault/a.HEIC"}.get(how, "Old/a.HEIC")
    i = nas.file(place, data, hash=_hash(data), sensitive=how == "hidden")
    full, want = nas.root / place, photo({"photo": LIVE["photo"]})
    if how not in ("trash", "restored", "originals", "ann", "locked", "hidden"):
        assert ask(nas.api, want)[0]["state"] == "there"
    if how == "changed":
        full.write_bytes(data[:-1])
    elif how == "dated":
        os.utime(full, (AT, AT))
    elif how == "gone":
        full.unlink()
    elif how == "link":
        full.rename(nas.root / "else.HEIC")
        full.symlink_to(nas.root / "else.HEIC")
    elif how == "damaged":
        rows("INSERT INTO integrity_issues (item_id, path, expected, found) VALUES (%s, 'x', 'a', 'b')", i)
    elif how == "locked":
        with db.connect() as c:
            db.set_state(c, "locked_folders", json.dumps(["Vault"]))
    elif how == "hidden":
        assert ask(nas.api, want)[0]["state"] == "there"
        assert nas.api.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200, prefs
    a, = ask(nas.api, want)
    assert a["state"] == "send" and a["parts"] == [{"kind": "photo", "missing": [0, 1, 2]}]


def test_a_large_file_is_compared_to_the_last_byte(nas, monkeypatch):  # noqa: F811
    """The index's hash of a file over 64 MB is of its size and three pieces of it."""
    from nasby import extract, organize
    monkeypatch.setattr(extract, "FULL_HASH_LIMIT", 1000)
    monkeypatch.setattr(extract, "CHUNK", 10)
    real, read = organize._digest, []
    monkeypatch.setattr(organize, "_digest", lambda p: read.append(p) or real(p))
    film = bytes_(5000)
    other = film[:100] + b"\0" + film[101:]                 # the same samples
    nas.file("Films/a.MOV", other)
    h = extract.file_hash(nas.root / "Films/a.MOV", 5000)
    rows("UPDATE items SET hash = %s WHERE path = 'Films/a.MOV'", h)
    want = photo({"video": ("a.MOV", film)})
    want["parts"][0]["hash"] = h
    assert ask(nas.api, want)[0]["state"] == "later"
    assert later(nas.api, want)[0]["state"] == "send" and len(read) == 1
    want["parts"][0]["sha256"] = hashlib.sha256(other).hexdigest()
    assert ask(nas.api, want)[0]["state"] == "there" and len(read) == 1          # remembered
    (nas.root / "Films/a.MOV").write_bytes(film)
    st = os.stat(nas.root / "Films/a.MOV")
    rows("UPDATE items SET mtime = to_timestamp(%s) WHERE path = 'Films/a.MOV'", st.st_mtime)
    want["parts"][0]["sha256"] = hashlib.sha256(film).hexdigest()
    assert ask(nas.api, want)[0]["state"] == "later" and later(nas.api, want)[0]["state"] == "there" and len(read) == 2


def test_nobody_learns_what_isnt_for_them(nas):  # noqa: F811
    """The owner, an Admin, an Editor and an account kept to one folder ask for photos in every kind of place. Of one that isn't for them
    they read, letter by letter, what they read of one that isn't on the NAS at all, and no file of it is touched."""
    from nasby import db, photo_backup
    from nasby.prefs import SPEC
    assert "photos.sensitive" in SPEC
    nas.account("Boss", ALL, level="admin"), nas.account("Ed", ALL, level="editor"), nas.account("Kay", ("add",), folders=("Kept",), level="contributor")
    places = ("Shared", "Kept", "Users/Ann", "Users/Bob", "Users/Kay", "Vault", "Shared/marked", "Users/Ann/Trip")
    data = {p: bytes_(400, p) for p in places}
    for p in places:
        nas.file(f"{p}/IMG_5.HEIC", data[p], hash=_hash(data[p]), sensitive=p == "Shared/marked")
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["Vault"]))
    who = {"owner": (nas.api, "Photos"), **{n: (nas.signin(n), f"Users/{n}/Phone") for n in ("Boss", "Ed", "Kay", "Bob")}}
    who["Kay"] = (who["Kay"][0], "Kept/Phone")
    sees = {"owner": {"Shared", "Kept", "Shared/marked"}, "Boss": {"Shared", "Kept", "Shared/marked"}, "Ed": {"Shared", "Kept", "Shared/marked"},
            "Kay": {"Kept", "Users/Kay"}, "Bob": {"Shared", "Kept", "Users/Bob", "Shared/marked"}}
    looked, real = [], photo_backup._counts

    def counts(c, row, shut):
        looked.append(row["path"])
        return real(c, row, shut)
    photo_backup._counts = counts
    try:
        for n, (t, folder) in who.items():
            for p in places:
                looked.clear()
                a, = ask(t, photo({"photo": ("IMG_5.HEIC", data[p])}, id="x"), folder=folder)
                assert (a["state"] == "there") == (p in sees[n]), (n, p, a)
                if p not in sees[n]:
                    none, = ask(t, photo({"photo": ("IMG_5.HEIC", bytes_(400, "nowhere"))}, id="x"), folder=folder)
                    assert {**a, "send": 0} == {**none, "send": 0}
                    if n in ("Kay", "Ed"):
                        assert not looked                   # sifted out in the index: nothing is asked of the disk
    finally:
        photo_backup._counts = real


def test_somebody_elses_send_isnt_there(nas):  # noqa: F811
    a, = ask(nas.api, photo(LIVE))
    ed = nas.account("Ed", ALL, level="editor") and nas.signin("Ed")
    for r in (ed.put(f"/api/photos/backup/{a['send']}/photo/0", content=b"x" * P), ed.delete(f"/api/photos/backup/{a['send']}"),
              ed.put("/api/photos/backup/nothing/photo/0", content=b"x" * P), ed.delete("/api/photos/backup/nothing")):
        assert r.status_code == 404 and r.json()["detail"].startswith("Nobody is waiting")
    assert not there(nas) and put(nas.api, a["send"], "photo", 0, LIVE["photo"][1])["left"] == 4


# ---------------------------------------------------------------- where it goes
def test_only_what_misses_goes_beside_the_photo(nas):  # noqa: F811
    i = nas.file("Holiday/Beach.HEIC", LIVE["photo"][1], hash=_hash(LIVE["photo"][1]))
    a, = ask(nas.api, photo(FULL))
    assert [p["kind"] for p in a["parts"]] == ["motion", "raw", "edit", "edit_motion"]
    out = send(nas.api, FULL)
    assert out["items"][0] == i and out["path"] == "Holiday/Beach.HEIC" and len(out["items"]) == 5
    assert set(there(nas, "Holiday")) == {"Beach.HEIC", "Beach.MOV", "Beach.DNG", "Beach-edited.heic", "Beach-edited.mov"} and not there(nas)


def test_where_the_account_adds_nothing_the_whole_photo_goes_to_its_own(nas):  # noqa: F811
    nas.file("Shared/Beach.HEIC", LIVE["photo"][1], hash=_hash(LIVE["photo"][1]))
    out = send(nas.signin("Bob"), LIVE, folder="Users/Bob/Phone")
    assert out["path"] == "Users/Bob/Phone/2026/2026-12/IMG_0001.HEIC" and len(there(nas, "Users/Bob/Phone")) == 2
    assert set(there(nas, "Shared")) == {"a.pdf", "Beach.HEIC"}


def test_beside_a_photo_whose_clip_is_another_one_the_whole_photo_is_new(nas):  # noqa: F811
    nas.file("Old/IMG_0001.HEIC", LIVE["photo"][1], hash=_hash(LIVE["photo"][1]))
    nas.file("Old/IMG_0001.MOV", b"another", hash="x")
    assert send(nas.api, LIVE)["path"] == f"{INTO}/IMG_0001.HEIC" and len(there(nas)) == 2
    assert (nas.root / "Old/IMG_0001.MOV").read_bytes() == b"another"


def test_the_photo_moves_while_its_edit_is_on_the_way(nas):  # noqa: F811
    first = send(nas.api, LIVE)
    parts = {**LIVE, "edit": FULL["edit"]}
    a, = ask(nas.api, photo(parts))
    put(nas.api, a["send"], "edit", 0, parts["edit"][1])
    assert nas.api.post("/api/fs/move", json={"item_ids": [first["items"][0]], "to": "Shared"}).status_code == 200
    put(nas.api, a["send"], "edit", 1, parts["edit"][1], status=409)
    assert send(nas.api, parts)["path"] == "Shared/IMG_0001.HEIC" and "IMG_E0001.heic" in there(nas, "Shared")
    assert not there(nas)


def test_a_photo_edited_while_its_sent_and_again_a_year_later(nas):  # noqa: F811
    from nasby import thumbs
    a, = ask(nas.api, photo(LIVE))
    put(nas.api, a["send"], "photo", 0, LIVE["photo"][1])
    one, two, three = ({**LIVE, "edit": (n, bytes_(k, k))} for n, k in (("F.HEIC", 1500), ("F.HEIC", 1600), ("F.JPG", 1700)))
    b, = ask(nas.api, photo(one))
    assert b["send"] != a["send"] and b["parts"][0] == {"kind": "photo", "missing": [1, 2]}        # what had arrived counts
    put(nas.api, a["send"], "photo", 1, LIVE["photo"][1], status=404)
    out = send(nas.api, one)
    edit = next(i for i in out["items"] if rows("SELECT 1 FROM items WHERE id = %s AND name LIKE 'IMG_E%%'", i))
    pictures = set()
    for x, name in ((two, "IMG_E0001.HEIC"), (three, "IMG_E0001.JPG")):
        it = rows("SELECT * FROM items WHERE id = %s", edit)[0]
        pictures.add(thumbs._cache_path(it))
        c, = ask(nas.api, photo(x))
        assert c["parts"] == [{"kind": "edit", "missing": [0, 1]}]
        assert send(nas.api, x)["items"] == [out["items"][0], edit]
        assert set(there(nas)) == {f"2026/2026-12/{n}" for n in ("IMG_0001.HEIC", "IMG_0001.MOV", name)}
        assert (nas.root / INTO / name).read_bytes() == x["edit"][1] and (nas.root / INTO / "IMG_0001.HEIC").read_bytes() == LIVE["photo"][1]
        assert ask(nas.api, photo(x))[0]["state"] == "there"
    assert thumbs._cache_path(rows("SELECT * FROM items WHERE id = %s", edit)[0]) not in pictures and len(pictures) == 2
    vs = nas.api.get(f"/api/items/{edit}/versions").json()
    assert {v["size"] for v in vs} == {1500, 1600}
    v = next(v for v in vs if v["size"] == 1500)
    assert nas.api.get(f"/api/items/{edit}/versions/{v['id']}/file").content == one["edit"][1]


def test_a_later_edit_says_it_is_another_picture(nas):  # noqa: F811
    """It takes the earlier one's place under the same id, and a browser keeps a picture for days: `edit_v` is what
    changes in the picture's address."""
    one, two = ({**LIVE, "edit": ("F.HEIC", bytes_(n, n))} for n in (1500, 1600))
    out = send(nas.api, one)
    main = out["items"][0]
    aid = nas.api.post("/api/albums", json={"name": "Trip"}).json()["id"]
    assert nas.api.put(f"/api/albums/{aid}", json={"add": [main]}).status_code == 200

    def said():
        rows_ = [next(r for r in nas.api.get("/api/photos/nas").json()["items"] if r["id"] == main),
                 nas.api.get(f"/api/items/{main}").json(), nas.api.get(f"/api/albums/{aid}").json()["items"][0]]
        got = {(r["edit_id"], r["edit_v"]) for r in rows_}
        assert len(got) == 1, rows_
        return got.pop()

    first = said()
    send(nas.api, two)
    later_ = said()
    assert later_[0] == first[0] and later_[1] > first[1]



def test_who_may_only_add_doesnt_change_an_edit_thats_there(nas):  # noqa: F811
    nas.account("Con", ("add",), level="contributor")
    nas.file("Shared/IMG_0001.HEIC", LIVE["photo"][1], hash=_hash(LIVE["photo"][1]))
    nas.file("Shared/IMG_E0001.HEIC", b"Ann's edit", hash=_hash(b"Ann's edit"))
    parts = {"photo": LIVE["photo"], "edit": ("F.HEIC", b"mine")}
    assert send(nas.signin("Con"), parts, folder="Shared", pattern="")["path"] == "Shared/IMG_0001 (2).HEIC"
    assert there(nas, "Shared")["IMG_E0001.HEIC"] == b"Ann's edit" and there(nas, "Shared")["IMG_E0001 (2).HEIC"] == b"mine"


@pytest.mark.parametrize("pattern, sub", [("", ""), ("{year}", "2026/"), ("{device}/{year}-{month}-{day}", "Kim-s phone/2026-12-24/"), ("Camera roll", "Camera roll/"), ("/{month}/", "12/")])
def test_the_folders(nas, pattern, sub):  # noqa: F811
    assert send(nas.api, LIVE, pattern=pattern, device='Kim"s phone.')["path"] == f"Photos/{sub}IMG_0001.HEIC"


@pytest.mark.parametrize("pattern", ["..", "a/../../b", "{year}/..", ".hidden", "{Year}", "{", "a//b", "a/b/c/d/e/f/g", "x" * 201, "a\\b", "a\0b", ".nasby-x", "@eaDir", "#recycle", 7, ["a"],
                                     "_to_delete", "docker", "a:b", "{device}{"])
def test_folders_that_cant_be(nas, pattern):  # noqa: F811
    ask(nas.api, photo(LIVE), pattern=pattern, status=400)


@pytest.mark.parametrize("device", ["..", "../../x", "/etc", "a/b", ".nasby-upload-x", "\0", "", "..."])
def test_a_phones_name_leads_nowhere(nas, device):  # noqa: F811
    before = {p.name for p in nas.root.iterdir()} | {"Photos"}
    r = nas.api.post("/api/photos/backup", json={"folder": "Photos", "device": device, "pattern": "{device}", "photos": [photo(LIVE)]})
    if r.status_code == 200:
        out = send(nas.api, LIVE, pattern="{device}", device=device)
        assert out["path"].count("/") == 2 and out["path"].startswith("Photos/")
    else:
        assert r.status_code == 400
    assert {p.name for p in nas.root.iterdir()} <= before


@pytest.mark.parametrize("name, to", [("../../x.jpg", "..-..-x.jpg"), ("/etc/x.jpg", "-etc-x.jpg"), ("a\\b:c.jpg", "a-b-c.jpg"), ("a\0b\n.jpg", "a b.jpg"), ("é" * 150 + ".jpg", "é" * 90 + ".jpg")])
def test_a_photos_name_leads_nowhere(nas, name, to):  # noqa: F811
    assert send(nas.api, {"photo": (name, b"abc")})["path"] == f"{INTO}/{to}"


def test_a_photo_that_cant_be_taken_doesnt_stop_the_others(nas):  # noqa: F811
    big = photo({"photo": ("b.jpg", b"b")}, id="big")
    big["parts"][0]["size"] = 21 << 30
    got = ask(nas.api, photo({"photo": (".nasby-x.jpg", b"a")}, id="hid"), big, photo({"photo": ("c.jpg", b"")}, id="none"), photo({"photo": ("noending", b"d")}, id="no"),
              photo({"photo": ("d.jpg", b"d"), "raw": ("d.jpg", b"e")}, id="same"), photo(LIVE, id="ok"))
    assert [x["state"] for x in got] == ["no"] * 5 + ["send"] and all(x["why"] for x in got[:5]) and "20 GB" in got[1]["why"]


@pytest.mark.parametrize("wrong", [{"id": 3}, {"parts": []}, {"parts": None}, {"taken": "yesterday"}, {"taken": "0001-01-01T00:00:00+14:00"}, {"parts": [part("motion", "a.mov", b"x")]},
                                   {"parts": [part("photo", "a.jpg", b"x")] * 2}, {"parts": [{**part("photo", "a.jpg", b"x"), "size": -1}]}, {"parts": [{**part("photo", "a.jpg", b"x"), "size": True}]},
                                   {"parts": [{**part("photo", "a.jpg", b"x"), "hash": "x' OR 1=1"}]}, {"parts": [part("other", "a.jpg", b"x")]}])
def test_what_no_app_says_is_refused(nas, wrong):  # noqa: F811
    ask(nas.api, {**photo(LIVE), **wrong}, status=400)


def test_other_questions_that_are_refused(nas):  # noqa: F811
    for more in ({"folder": ""}, {"folder": None}, {"folder": "../x"}, {"folder": "_to_delete"}, {"folder": "Users/Ann"}, {"folder": "Users/Ann/Phone"}, {"device": None}, {"folder": ".nasby-versions"},
                 {"folder": "Shared/a.pdf"}):
        ask(nas.api, photo(LIVE), status=400, **more)
    ask(nas.api, *[photo(LIVE)] * 51, status=400)
    ask(nas.signin("Bob"), photo(LIVE), folder="Shared", status=403)
    ask(nas.signin("Bob"), photo(LIVE), folder="Users/Ann/Trip", status=403)
    ask(nas.signin("Bob"), photo(LIVE), folder="Users/Ann", status=404)
    assert not (nas.root / "Photos").exists()


# ---------------------------------------------------------------- pieces that aren't right
def test_pieces_of_the_wrong_size_or_place(nas):  # noqa: F811
    a, = ask(nas.api, photo(LIVE))
    url = f"/api/photos/backup/{a['send']}"
    for where, data, status in (("photo/0", b"x" * (P - 1), 400), ("photo/0", b"x" * (P + 1), 400), ("photo/2", b"x" * P, 400), ("photo/0", b"", 400), ("photo/3", b"x", 404), ("raw/0", b"x", 404),
                                ("nothing/0", b"x", 404), ("photo/-1", b"x", 404), ("photo/99999999999999999999", b"x", 404)):
        assert nas.api.put(f"{url}/{where}", content=data).status_code == status, where

    def bits():                                 # without saying how much it is
        yield b"x" * P
        yield b"y" * P
    assert nas.api.put(f"{url}/photo/0", content=bits()).status_code == 400
    assert ask(nas.api, photo(LIVE))[0]["parts"][0]["missing"] == [0, 1, 2]
    send(nas.api, LIVE)


def test_what_isnt_what_the_phone_said_is_never_shown(nas):  # noqa: F811
    from nasby.photo_backup import TRIES
    one = {"photo": ("a.jpg", b"right")}
    for _ in range(TRIES):
        a, = ask(nas.api, photo(one))
        assert put(nas.api, a["send"], "photo", 0, b"wrong") == {"left": 1, "done": False} and not there(nas)
    assert ask(nas.api, photo(one))[0]["state"] == "no"                 # not for ever, over a phone's battery
    wrong = photo({"photo": ("b.jpg", b"b")}, id="b")
    wrong["parts"][0]["hash"] = "0" * 40                                # it would never be found again
    a, = ask(nas.api, wrong)
    assert put(nas.api, a["send"], "photo", 0, b"b")["left"] == 1 and not there(nas)


def test_no_room(nas, monkeypatch):  # noqa: F811
    from nasby import photo_backup
    use = namedtuple("use", "total used free")
    monkeypatch.setattr(photo_backup.shutil, "disk_usage", lambda p: use(0, 0, 4000))
    a, b = ask(nas.api, photo(LIVE), photo({"photo": ("b.jpg", bytes_(400, 7))}, id="b"))
    assert a["state"] == "send" and b["state"] == "no" and "room" in b["why"]           # 3,700 are spoken for
    put(nas.api, a["send"], "photo", 0, LIVE["photo"][1])
    assert ask(nas.api, photo(LIVE))[0]["send"] == a["send"]
    write = os.pwrite
    monkeypatch.setattr(os, "pwrite", lambda *x: (_ for _ in ()).throw(OSError(errno.ENOSPC, "full")))
    assert put(nas.api, a["send"], "photo", 1, LIVE["photo"][1], status=507)["detail"] == "The NAS is full"
    monkeypatch.setattr(os, "pwrite", write)
    assert ask(nas.api, photo(LIVE))[0]["parts"][0]["missing"] == [1, 2]


def test_giving_up(nas):  # noqa: F811
    a, = ask(nas.api, photo(LIVE))
    put(nas.api, a["send"], "photo", 0, LIVE["photo"][1])
    assert nas.api.delete(f"/api/photos/backup/{a['send']}").json() == {"ok": True} and not there(nas)
    put(nas.api, a["send"], "photo", 1, LIVE["photo"][1], status=404)
    out = send(nas.api, LIVE)
    done = rows("SELECT id FROM photo_sends")[0]["id"]
    assert nas.api.delete(f"/api/photos/backup/{done}").json() == {"ok": True} and (nas.root / out["path"]).exists()


# ---------------------------------------------------------------- what changes on the way
def test_what_an_account_may_do_is_asked_with_every_piece(nas):  # noqa: F811
    from nasby import db
    uid = nas.account("Con", ("add",), level="contributor")
    t = nas.signin("Con")
    a, = ask(t, photo(LIVE), folder="Shared")
    put(t, a["send"], "photo", 0, LIVE["photo"][1])
    nas.give(uid)
    put(t, a["send"], "photo", 1, LIVE["photo"][1], status=403)
    nas.give(uid, "add")
    put(t, a["send"], "photo", 1, LIVE["photo"][1])
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["Shared"]))
    put(t, a["send"], "photo", 2, LIVE["photo"][1], status=404)         # to all but the owner it isn't there
    ask(t, photo(LIVE), folder="Shared", status=404)
    with db.connect() as c:
        db.set_state(c, "locked_folders", "[]")
    assert send(t, LIVE, folder="Shared")["path"] == "Shared/2026/2026-12/IMG_0001.HEIC"


def test_a_drive_thats_unplugged_in_the_middle(nas, monkeypatch):  # noqa: F811
    from nasby import storage
    a, = ask(nas.api, photo(LIVE))
    put(nas.api, a["send"], "photo", 0, LIVE["photo"][1])
    away, no = nas.root / "Photos", storage.not_there
    away.rename(nas.root.parent / "unplugged")
    monkeypatch.setattr(storage, "not_there", lambda c, rel: "The drive Photos isn't connected" if rel.startswith("Photos") else no(c, rel))
    assert "isn't connected" in put(nas.api, a["send"], "photo", 1, LIVE["photo"][1], status=409)["detail"]
    assert "isn't connected" in ask(nas.api, photo(LIVE), status=409)
    monkeypatch.setattr(storage, "not_there", no)
    # nobody told Nasby of the drive: the folder's just gone, or its empty place is there
    put(nas.api, a["send"], "photo", 1, LIVE["photo"][1], status=409)
    ask(nas.api, photo(LIVE), status=409)
    away.mkdir()
    put(nas.api, a["send"], "photo", 1, LIVE["photo"][1], status=409)
    ask(nas.api, photo(LIVE), status=409)
    assert not list(away.iterdir())
    away.rmdir()
    (nas.root.parent / "unplugged").rename(away)
    b, = ask(nas.api, photo(LIVE))
    assert b["send"] == a["send"] and b["parts"][0]["missing"] == [1, 2]
    send(nas.api, LIVE)


def _refusal(nas, folder="Photos"):
    r = nas.api.post("/api/photos/backup", json={"folder": folder, "device": "iPhone", "photos": [photo(LIVE)]})
    assert r.status_code == 409, r.text
    return r.json()


def test_the_refusal_says_whether_the_folder_is_gone_or_a_drive_away(nas, monkeypatch):  # noqa: F811
    """An app shows two different pages for them, and doesn't go by the words."""
    from nasby import storage
    send(nas.api, LIVE)
    no = storage.not_there
    monkeypatch.setattr(storage, "not_there", lambda c, rel: "The drive Photos isn't connected" if rel.startswith("Photos") else no(c, rel))
    assert _refusal(nas) == {"detail": "The drive Photos isn't connected", "gone": False}
    monkeypatch.setattr(storage, "not_there", no)
    (nas.root / "Photos").rename(nas.root / "Renamed")
    said = _refusal(nas)
    assert said["gone"] is True and "aren't there any more" in said["detail"]
    from nasby import db
    with db.connect() as c:
        assert db.get_state(c, "scan_requested") == "1"             # Nasby looks at once where they are now
    (nas.root / "Photos").mkdir()                       # there again, and empty
    assert _refusal(nas)["gone"] is True


def test_a_renamed_folder_chosen_under_its_new_name_gets_nothing_twice(nas):  # noqa: F811
    from nasby import db, scanner
    send(nas.api, LIVE)
    (nas.root / "Photos").rename(nas.root / "Renamed")
    with db.connect() as c:
        scanner.scan(c)                                 # until it has, the app waits: it lists no files there
    a, = later(nas.api, photo(LIVE), folder="Renamed")  # no `again`: nobody was asked to make anything
    assert a["state"] == "there", a
    assert not (nas.root / "Photos").exists()
    (nas.root / "Renamed").rename(nas.root / "Once more")          # nothing was ever sent to it under that name
    assert "aren't there any more" in ask(nas.api, photo(LIVE), folder="Renamed", status=409)
    assert not (nas.root / "Renamed").exists()


def test_an_edit_that_joins_its_photo_counts_for_the_folder_too(nas):  # noqa: F811
    send(nas.api, LIVE)
    rows("DELETE FROM photo_backup_folders")            # as when the photo itself came another way
    assert send(nas.api, {**LIVE, "edit": FULL["edit"]})["done"]
    (nas.root / "Photos").rename(nas.root / "Renamed")
    ask(nas.api, photo(LIVE), status=409)


def test_a_photo_thats_somewhere_else_says_nothing_about_the_folder(nas):  # noqa: F811
    send(nas.api, LIVE)
    a, = ask(nas.api, photo(LIVE), folder="New one")
    assert a["state"] == "there"
    ask(nas.api, photo(LIVE), folder="New one")         # it isn't there yet, and that's no reason to stop


def test_a_folder_that_was_emptied_isnt_filled_again_by_itself(nas):  # noqa: F811
    import shutil
    send(nas.api, LIVE)
    shutil.rmtree(nas.root / "Photos")
    assert "aren't there any more" in ask(nas.api, photo(LIVE), status=409)
    (nas.root / "Photos").mkdir()
    (nas.root / "Photos/.DS_Store").write_bytes(b"x")
    ask(nas.api, photo(LIVE), status=409)
    assert ask(nas.api, photo(LIVE), again=True)[0]["state"] == "send"
    assert send(nas.api, LIVE)["done"]
    rows("DELETE FROM items WHERE path LIKE 'Other/%%'")
    assert ask(nas.api, photo(LIVE), folder="Other")[0]["state"] == "there"


def test_a_link_in_place_of_the_folder(nas, tmp_path_factory):  # noqa: F811
    nas.account("Con", ("add",), level="contributor")
    t, out = nas.signin("Con"), tmp_path_factory.mktemp("outside")
    for name, to in (("Out", out), ("Anns", nas.root / "Users/Ann"), ("Bin", nas.root / "_to_delete")):
        if name == "Bin":
            (nas.root / "_to_delete").mkdir(exist_ok=True)
        (nas.root / name).symlink_to(to)
        for who in (t, nas.api):
            r = who.post("/api/photos/backup", json={"folder": name, "device": "x", "photos": [photo(LIVE)]})
            assert r.status_code in (400, 404), (name, r.text)
    # and one that takes the folder's place in the middle
    a, = ask(t, photo(LIVE), folder="Shared", pattern="")
    put(t, a["send"], "photo", 0, LIVE["photo"][1])
    (nas.root / "Shared").rename(nas.root / "Shared before")
    (nas.root / "Shared").symlink_to(nas.root / "Users/Ann")
    put(t, a["send"], "photo", 1, LIVE["photo"][1], status=404)
    assert not list(out.iterdir()) and set(there(nas, "Users/Ann")) == {"a.pdf", "Trip/a.pdf"}


def test_a_folder_that_the_index_leaves_out(nas, monkeypatch):  # noqa: F811
    from nasby import config, photo_backup
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["Photos"])
    monkeypatch.setattr(config, "refresh", lambda *a, **k: None)
    out = send(nas.api, LIVE)
    assert out["items"] == [] and out["path"] == f"{INTO}/IMG_0001.HEIC"
    assert ask(nas.api, photo(LIVE))[0]["state"] == "there"
    rows("UPDATE photo_sends SET at = now() - interval '30 days'")
    from nasby import db
    with db.connect() as c:
        photo_backup.clear(c)
    assert ask(nas.api, photo(LIVE))[0]["state"] == "there"             # nothing else knows of it
    (nas.root / out["path"]).unlink()
    assert ask(nas.api, photo(LIVE))[0]["state"] == "send"


# ---------------------------------------------------------------- stopped in the middle
class Cut(BaseException):
    """The power goes."""


@pytest.mark.parametrize("at", ["first name", "second name", "record"])
def test_a_power_cut_while_it_gets_its_names(nas, monkeypatch, at):  # noqa: F811
    from nasby import db, organize, photo_backup, scanner
    real, n = organize._give, []

    def give(src, dst):
        n.append(dst)
        if at == "first name" or at == "second name" and len(n) == 2:
            raise Cut
        real(src, dst)
        if at == "record" and len(n) == 2:
            monkeypatch.setattr(photo_backup, "_record", lambda *a: (_ for _ in ()).throw(Cut()))
    record, back = photo_backup._record, photo_backup._take_back
    monkeypatch.setattr(organize, "_give", give)
    monkeypatch.setattr(photo_backup, "_take_back", lambda *a: None)            # no more than anything else, once the power's gone
    a, = ask(nas.api, photo(LIVE))
    jobs = [("photo", 0), ("photo", 1), ("photo", 2), ("motion", 0)]
    for k, i in jobs:
        put(nas.api, a["send"], k, i, LIVE[k][1])
    with pytest.raises(BaseException):
        nas.api.put(f"/api/photos/backup/{a['send']}/motion/1", content=LIVE["motion"][1][P:])
    assert rows("SELECT state FROM photo_sends")[0]["state"] == "placing"
    with db.connect() as c:                     # a scan comes by before Nasby is up again: half a photo isn't shown
        scanner.scan(c)
        assert not rows("SELECT 1 FROM items WHERE path LIKE 'Photos/%%'")
        monkeypatch.setattr(organize, "_give", real)
        monkeypatch.setattr(photo_backup, "_record", record)
        monkeypatch.setattr(photo_backup, "_take_back", back)
        photo_backup.settle(c)
    assert there(nas) == {f"2026/2026-12/{LIVE[k][0]}": LIVE[k][1] for k in LIVE}
    assert ask(nas.api, photo(LIVE))[0]["state"] == "there" and len(rows("SELECT 1 FROM items WHERE path LIKE 'Photos/%%'")) == 2
    assert len(rows("SELECT 1 FROM file_events WHERE kind = 'added' AND path LIKE 'Photos/%%'")) == 2


def test_a_power_cut_while_an_edit_goes_over_the_earlier_one(nas, monkeypatch):  # noqa: F811
    from nasby import db, photo_backup
    one, two = ({**LIVE, "edit": ("F.HEIC", bytes_(k, k))} for k in (500, 600))
    ids = send(nas.api, one)["items"]
    a, = ask(nas.api, photo(two))
    listed = photo_backup._list
    monkeypatch.setattr(photo_backup, "_list", lambda *a: (_ for _ in ()).throw(Cut()))
    monkeypatch.setattr(photo_backup, "_take_back", lambda *a: None)
    with pytest.raises(BaseException):
        nas.api.put(f"/api/photos/backup/{a['send']}/edit/0", content=two["edit"][1])
    monkeypatch.setattr(photo_backup, "_list", listed)
    with db.connect() as c:
        photo_backup.settle(c)
    assert ask(nas.api, photo(two))[0]["state"] == "there" and there(nas)["2026/2026-12/IMG_E0001.HEIC"] == two["edit"][1] and len(there(nas)) == 3
    edit = rows("SELECT id FROM items WHERE name = 'IMG_E0001.HEIC'")[0]["id"]
    assert edit in ids and [v["size"] for v in nas.api.get(f"/api/items/{edit}/versions").json()] == [500]


def test_an_earlier_edit_that_cant_be_kept_stays(nas, monkeypatch):  # noqa: F811
    from nasby import versions
    one, two = ({**LIVE, "edit": ("F.HEIC", bytes_(k, k))} for k in (500, 600))
    send(nas.api, one)
    a, = ask(nas.api, photo({**two, "raw": FULL["raw"]}))
    put(nas.api, a["send"], "raw", 0, FULL["raw"][1])
    monkeypatch.setattr(versions, "_keep_now", lambda *a: False)
    assert "kept" in put(nas.api, a["send"], "edit", 0, two["edit"][1], status=409)["detail"]
    now = {f: d for f, d in there(nas).items() if "/.nasby-" not in f}
    assert set(now) == {f"2026/2026-12/{n}" for n in ("IMG_0001.HEIC", "IMG_0001.MOV", "IMG_E0001.HEIC")} and now["2026/2026-12/IMG_E0001.HEIC"] == one["edit"][1]


def test_when_one_part_cant_get_its_name_none_has_it(nas, monkeypatch):  # noqa: F811
    from nasby import organize
    real, n = organize._give, []

    def give(src, dst):
        n.append(dst)
        if len(n) == 2:
            raise OSError(errno.EIO, "Input/output error")
        real(src, dst)
    monkeypatch.setattr(organize, "_give", give)
    a, = ask(nas.api, photo(LIVE))
    for k, i in (("photo", 0), ("photo", 1), ("photo", 2), ("motion", 0)):
        put(nas.api, a["send"], k, i, LIVE[k][1])
    put(nas.api, a["send"], "motion", 1, LIVE["motion"][1], status=500)
    assert len(there(nas)) == 2 and all("/.nasby-upload-" in f for f in there(nas))
    assert later(nas.api, photo(LIVE))[0]["state"] == "there" and len(there(nas)) == 2      # nothing had to come again


def test_an_account_thats_gone_leaves_no_half_photo(nas, monkeypatch):  # noqa: F811
    from nasby import db, photo_backup
    uid = nas.account("Con", ("add",), level="contributor")
    t = nas.signin("Con")
    a, = ask(t, photo(LIVE), folder="Shared")
    put(t, a["send"], "photo", 0, LIVE["photo"][1])
    tmp = rows("SELECT tmp FROM photo_send_parts WHERE tmp IS NOT NULL")[0]["tmp"]
    one = nas.root / "Shared/2026/2026-12"
    (one / tmp).write_bytes(LIVE["photo"][1])
    (one / tmp).rename(one / "IMG_0001.HEIC")
    rows("UPDATE photo_sends SET state = 'placing'")
    rows("UPDATE photo_send_parts SET path = 'Shared/2026/2026-12/IMG_0001.HEIC' WHERE kind = 'photo'")
    rows("DELETE FROM users WHERE id = %s", uid)
    with db.connect() as c:
        photo_backup.settle(c)
    assert [p.name for p in one.iterdir()] == [tmp] and rows("SELECT state FROM photo_sends")[0]["state"] == "open"


def test_a_large_file_doesnt_hold_the_last_piece_for_minutes(nas, monkeypatch):  # noqa: F811
    from nasby import photo_backup
    go, real = threading.Event(), photo_backup._is_it
    monkeypatch.setattr(photo_backup, "WAIT", 0.05)
    monkeypatch.setattr(photo_backup, "_is_it", lambda *a: go.wait(20) and real(*a))
    one = {"photo": ("a.jpg", b"right")}
    a, = ask(nas.api, photo(one))
    assert put(nas.api, a["send"], "photo", 0, b"right") == {"left": 0, "done": False}
    assert ask(nas.api, photo(one))[0]["state"] == "later"
    go.set()
    assert later(nas.api, photo(one))[0]["state"] == "there" and len(there(nas)) == 1


def test_asked_at_the_moment_it_gets_its_place_it_isnt_sent_again(nas, monkeypatch):  # noqa: F811
    from nasby import photo_backup
    one, real = {"photo": ("a.jpg", b"right")}, photo_backup._open
    a, = ask(nas.api, photo(one))

    def slow(*its):                             # it was looked for, and wasn't there yet: now it comes
        monkeypatch.setattr(photo_backup, "_open", real)
        assert put(nas.api, a["send"], "photo", 0, b"right")["done"]
        return real(*its)
    monkeypatch.setattr(photo_backup, "_open", slow)
    assert ask(nas.api, photo(one))[0]["state"] == "later"
    assert ask(nas.api, photo(one))[0]["state"] == "there" and len(there(nas)) == 1
    assert not rows("SELECT 1 FROM photo_sends WHERE state <> 'done'")
    # thrown away since, it's a new one again
    next((nas.root / "Photos").rglob("a.jpg")).unlink()
    rows("DELETE FROM items")
    assert ask(nas.api, photo(one), again=True)[0]["state"] == "send"


def test_what_nobody_sent_on_is_cleared_after_a_week(nas, monkeypatch):  # noqa: F811
    from nasby import db, files, photo_backup, storage
    a, = ask(nas.api, photo(LIVE))
    put(nas.api, a["send"], "photo", 0, LIVE["photo"][1])
    tmp, = there(nas)
    os.utime(nas.root / "Photos" / tmp, (1, 1))
    monkeypatch.setattr(files, "UNFINISHED_DAYS", -1)
    with db.connect() as c:
        db.set_state(c, "unfinished", json.dumps([f"Photos/{tmp}"]))
        assert files.clear_unfinished(c) == 0 == photo_backup.clear(c) and there(nas)       # younger, and spoken for
        c.execute("UPDATE photo_sends SET at = now() - interval '8 days'")
        no = storage.not_there
        monkeypatch.setattr(storage, "not_there", lambda c, rel: "away")
        assert photo_backup.clear(c) == 0 and there(nas)
        monkeypatch.setattr(storage, "not_there", no)
        db.set_state(c, "locked_folders", json.dumps(["Photos"]))
        assert photo_backup.clear(c) == 0 and there(nas)
        db.set_state(c, "locked_folders", "[]")
        assert photo_backup.clear(c) == 1 and not there(nas) and not rows("SELECT 1 FROM photo_sends")


def test_the_values_the_apps_check_their_hashing_against(tmp_path):
    """The same are in the iPhone app's tests. Byte i of a file is (i * 31 + i // 65536) % 251."""
    from nasby import extract, organize
    for size, blake, sha in VALUES:
        f, block = tmp_path / "x", 65536
        with open(f, "wb") as out:
            for b in range(-(-size // block)):
                start = b * block
                line = bytes((k * 31 + b) % 251 for k in range(start % 251, start % 251 + 251))
                out.write((line * (block // 251 + 1))[:min(block, size - start)])
        assert (extract.file_hash(f, size), organize._digest(f)) == (blake, sha), size


VALUES = [          # (size, hash, sha256)
    (0, "5986a7c7ba2f2785346f974320032cb3bc6e1860", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    (3, "e181f70c54ee096f104e3d8ced5e1d060a8518c0", "94e1c77d23e949c5fe5b5309709054b595ae0ddd29b86b0b4f89ba8a7de870fe"),
    (1000, "b0e4382286be80ceaae96fade9816656cf594dfa", "f3f55c45264850b8475533289ff43ab81fa1eb3bf781267db645e1ce0c193379"),
    (67108864, "efefb5d7713aa8e39192e930241659dfc23d4be5", "4d26983e4820cae390072245a6c55461cb6b9da846c6580bf0e633eae5ff02ca"),
    (67108865, "41202521b98044b6d98f8e0e25f16a9381c248fe", "154e0694b0c9a2ef95b341cac8b8b78c457e8d75cd44007149b7dbb5c00ed272"),
    (70000000, "f3615dc230e8d520cd32fe34e3b712b1a31e1e16", "44014eaa1033ef60ead4baa17a33e44c6b9f80286d391ee521652635fe448080"),
]
