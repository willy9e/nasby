"""Sensitive pictures, accounts and what they share, the Trash, and names in Browse. Each test here failed before its fix."""
import contextlib
import json
import os
import posixpath
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import TEST_PASSWORD, client, reset_db

SECRET = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its Trash and its private folders are nobody else's."""
    from nasby import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from nasby import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _file(rel, body=b"x", **cols):
    """A file on the disk that Nasby knows and has read, as after a scan a minute ago. Its number."""
    from nasby import db, scanner
    _write(rel, body)
    cols = {"status": "done", **cols}
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute(f"UPDATE items SET seen_at = now() - interval '1 minute', {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s", (*cols.values(), i))
    return i


def _rows(sql, *a):
    from nasby import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _scan():
    from nasby import db, scanner
    with db.connect() as c:
        return scanner.scan(c)


def _listed():
    return sorted(r["path"] for r in _rows("SELECT path FROM items"))


def _signin(name):
    """An account that's there, signed in."""
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": SECRET}).status_code == 200
    return t


def _account(cl, name, role="editor", **more):
    """Another account, signed in."""
    assert cl.post("/api/accounts", json={"name": name, "password": SECRET, "role": role, **more}).status_code == 200
    return _signin(name)


def _number(cl, name):
    return next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)


def _hides(cl, name):
    """The owner makes this account hide sensitive pictures."""
    assert cl.put(f"/api/accounts/{_number(cl, name)}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200


def _marks(*ids):
    """What Nasby has for each of these files: whether it's sensitive, and who said so."""
    had = {r["id"]: (r["sensitive"], r["sensitive_by"]) for r in _rows("SELECT id, sensitive, sensitive_by FROM items WHERE id = ANY(%s)", list(ids))}
    return [had[i] for i in ids]


def _say(who, item, on=False):
    return who.post(f"/api/items/{item}/sensitive", json={"on": on})


# ---------------------------------------------------------------- sensitive pictures
def test_an_account_made_to_hide_doesnt_speak_for_the_check(cl):
    """Its "not sensitive" of a picture that nobody had looked at yet stood for the check: the AI never looked at that one, and it
    stayed in sight of every account that's to be spared such pictures."""
    new, fine, marked = (_file(f"Photos/{name}.jpg", b"a picture") for name in ("new", "fine", "marked"))
    _rows("UPDATE items SET sensitive = id = %s, sensitive_by = 'ai' WHERE id = ANY(%s) RETURNING id", marked, [fine, marked])
    kid = _account(cl, "Kid")
    _hides(cl, "Kid")
    r = _say(kid, new)
    assert r.status_code == 403 and "nobody has checked" in r.json()["detail"], r.text
    assert _marks(new, fine, marked) == [(None, None), (False, "ai"), (True, "ai")]
    # of one that was looked at and is fine it says nothing new. Its word doesn't take the AI's place there either:
    # a person's word holds when another picture is saved over that one
    assert _say(kid, fine).json() == {"ok": True, "sensitive": False} and _marks(fine) == [(False, "ai")]
    assert _say(kid, marked).status_code == 404 and _marks(marked) == [(True, "ai")]
    # marking one is still theirs to do
    assert _say(kid, new, True).json() == {"ok": True, "sensitive": True} and _marks(new) == [(True, "you")]
    # and the owner says it of any picture, as an account does that hides them by its own choice
    other = _file("Photos/other.jpg", b"another picture")
    mom = _account(cl, "Mom")
    assert mom.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert _say(mom, other).status_code == 200 and _marks(other) == [(False, "you")]
    assert _say(cl, new).status_code == 200 and _marks(new) == [(False, "you")]


def test_nor_for_the_video_of_a_live_photo(cl):
    """The photo was looked at and is fine, its short video not yet: "not sensitive" of the photo was said of both."""
    from psycopg.types.json import Jsonb
    photo = _file("Photos/IMG_0068.HEIC", b"the still", sensitive=False, sensitive_by="ai")
    clip = _file("Photos/IMG_0068.MOV", b"three seconds with sound", meta=Jsonb({"Length": "0:03"}))
    kid = _account(cl, "Kid")
    _hides(cl, "Kid")
    assert _say(kid, photo).status_code == 200 and _marks(photo, clip) == [(False, "ai"), (None, None)]
    assert _say(cl, photo).status_code == 200 and _marks(photo, clip) == [(False, "you"), (False, "you")]


def test_nor_for_one_of_immichs_photos(cl):
    from conftest import PIC
    assert cl.put("/api/settings", json={"immich_others": True}).status_code == 200     # the others have Immich's photos here
    kid = _account(cl, "Kid")
    _hides(cl, "Kid")
    say = lambda who, on=False: who.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": on})
    marks = lambda: [(r["sensitive"], r["by"]) for r in _rows("SELECT sensitive, by FROM immich_sensitive WHERE asset_id = %s", PIC)]
    r = say(kid)
    assert r.status_code == 403 and "nobody has checked" in r.json()["detail"] and marks() == []
    _rows("INSERT INTO immich_sensitive (asset_id, sensitive) VALUES (%s, false) RETURNING asset_id", PIC)
    by_the_ai = marks()
    assert say(kid).json() == {"ok": True, "sensitive": False} and marks() == by_the_ai
    assert say(kid, True).status_code == 200 and marks() == [(True, "you")] and say(kid).status_code == 404
    assert say(cl).status_code == 200 and marks() == [(False, "you")]


def test_an_undo_leaves_what_the_account_is_made_not_to_see(cl):
    """Undo of a rename of many, as Ask's own Undo is, and of one move in History also moved back a picture that the owner had
    hidden from the account as sensitive, and counted it."""
    a, b, nude = (_file(f"In/{name}.jpg", b"a picture of " + name.encode()) for name in ("a", "b", "nude"))
    renamed = cl.post("/api/rename/apply", json={"ids": [a, b, nude], "pattern": "trip {name}"}).json()
    assert renamed["done"] == 3 and sorted(os.listdir(_full("In"))) == ["trip a.jpg", "trip b.jpg", "trip nude.jpg"]
    _rows("UPDATE items SET sensitive = true, sensitive_by = 'ai' WHERE id = %s RETURNING id", nude)
    kid = _account(cl, "Kid")
    _hides(cl, "Kid")
    one = _rows("SELECT id FROM moves WHERE item_id = %s", nude)[0]["id"]
    r = kid.post(f"/api/moves/{one}/undo")
    assert r.status_code == 409 and r.json()["detail"] == "move not found or already undone", r.text
    assert kid.post(f"/api/moves/batch/{renamed['batch']}/undo").json() == {"done": 2, "skipped": []}
    assert sorted(os.listdir(_full("In"))) == ["a.jpg", "b.jpg", "trip nude.jpg"]
    # in the Trash it's the same picture, and Undo doesn't take it out of there
    assert cl.post("/api/fs/trash", json={"item_ids": [nude]}).json()["trashed"] == 1
    went = _rows("SELECT max(id) AS id FROM moves WHERE item_id = %s", nude)[0]["id"]
    assert kid.post(f"/api/moves/{went}/undo").status_code == 409 and os.path.exists(_full("_to_delete/In/trip nude.jpg"))
    # for the owner, and for an account that isn't made to hide them, it's all there to be undone
    mom = _account(cl, "Mom")
    assert mom.post(f"/api/moves/{went}/undo").json() == {"path": "In/trip nude.jpg"}
    assert mom.post(f"/api/moves/batch/{renamed['batch']}/undo").json() == {"done": 1, "skipped": []}
    assert sorted(os.listdir(_full("In"))) == ["a.jpg", "b.jpg", "nude.jpg"] and _marks(nude) == [(True, "ai")]


def _history(who):
    """Where the moves in History took something from, as this account is told."""
    return sorted(m["from_path"] for m in who.get("/api/moves").json())


def test_the_trash_doesnt_name_what_the_account_is_made_not_to_see(cl):
    """The Trash and History listed a picture that the owner had hidden from the account as sensitive, and the account
    could put it back."""
    nude = _file("Photos/nude.jpg", b"a picture", sensitive=True, sensitive_by="ai")
    plain = _file("Photos/plain.jpg", b"another one")
    _file("Old/also.jpg", b"one in a folder", sensitive=True, sensitive_by="you")
    assert cl.post("/api/fs/trash", json={"item_ids": [nude, plain], "folders": ["Old"]}).json()["trashed"] == 3
    kid, mom = _account(cl, "Kid"), _account(cl, "Mom")
    _hides(cl, "Kid")
    trash = lambda who: sorted(e["from"] for e in who.get("/api/trash").json()["items"])
    assert trash(kid) == ["Old", "Photos/plain.jpg"] and kid.get("/api/trash").json()["total"] == 2       # a folder is one thing in there
    assert _history(kid) == ["Old", "Photos/plain.jpg"]
    for asked in ("_to_delete/Photos/nude.jpg", "_to_delete/Photos"):        # nor with the folder it lies in there, asked for by hand
        r = kid.post("/api/trash/restore", json={"paths": [asked]})
        assert r.status_code == 404 and os.path.exists(_full("_to_delete/Photos/nude.jpg")), r.text
    # the owner and every other account find it there as before, and it comes back marked as it was
    assert trash(cl) == trash(mom) == ["Old", "Photos/nude.jpg", "Photos/plain.jpg"]
    assert _history(cl) == _history(mom) == ["Old", "Photos/nude.jpg", "Photos/plain.jpg"]
    assert mom.post("/api/trash/restore", json={"paths": ["_to_delete/Photos/nude.jpg"]}).json()["paths"] == ["Photos/nude.jpg"]
    assert _marks(nude) == [(True, "ai")]
    # the move that put it back names no file by its number: History has it by where it lies now
    assert _history(kid) == ["Old", "Photos/plain.jpg"]
    assert _history(mom) == ["Old", "Photos/nude.jpg", "Photos/plain.jpg", "_to_delete/Photos/nude.jpg"]
    # and still when it has been moved on since
    os.makedirs(_full("Elsewhere"))
    assert cl.post("/api/fs/move", json={"item_ids": [nude], "to": "Elsewhere"}).status_code == 200
    assert _rows("SELECT path FROM items WHERE id = %s", nude)[0]["path"] == "Elsewhere/nude.jpg"
    assert _history(kid) == ["Old", "Photos/plain.jpg"]


def _changed(who):
    """What changed, as this account is told."""
    return sorted((e["kind"], e["path"]) for e in who.get("/api/changes").json()["events"])


def test_nor_does_what_changed_or_history_once_its_gone_for_good(cl):
    """What changed went on naming such a picture, by the moves and by what a scan had met. And History named it again as soon as
    the Trash was emptied: that it was a sensitive one was known of what's in there, and went with it."""
    nude, plain = _file("In/nude.jpg", b"a picture", sensitive=True, sensitive_by="ai"), _file("In/plain.jpg", b"another one")
    _rows("INSERT INTO file_events (kind, path, size) VALUES ('added', 'In/nude.jpg', 9), ('added', 'In/plain.jpg', 11) RETURNING id")
    kid, mom = _account(cl, "Kid"), _account(cl, "Mom")
    _hides(cl, "Kid")
    os.makedirs(_full("Photos"))
    assert cl.post("/api/fs/move", json={"item_ids": [nude, plain], "to": "Photos"}).status_code == 200
    hers = [("added", "In/plain.jpg"), ("moved", "In/plain.jpg")]
    everybodys = sorted([*hers, ("added", "In/nude.jpg"), ("moved", "In/nude.jpg")])
    assert _changed(kid) == hers and _changed(cl) == _changed(mom) == everybodys
    assert cl.post("/api/fs/trash", json={"item_ids": [nude]}).json()["trashed"] == 1
    everybodys = sorted([*everybodys, ("deleted", "Photos/nude.jpg")])
    assert _changed(kid) == hers and _changed(cl) == _changed(mom) == everybodys
    assert cl.post("/api/trash/delete", json={"paths": ["_to_delete/Photos/nude.jpg"]}).json()["deleted"] == 1
    assert _rows("SELECT 1 FROM trash_kept") == []
    assert _changed(kid) == hers and _changed(cl) == _changed(mom) == everybodys
    assert _history(kid) == ["In/plain.jpg"] and _history(cl) == _history(mom) == ["In/nude.jpg", "In/plain.jpg", "Photos/nude.jpg"]


def test_a_picture_that_came_back_and_is_fine_is_named_again(cl):
    """Where a marked picture was is kept once it's gone. Back again, it goes by its own mark."""
    photo = _file("Photos/beach.jpg", b"a picture", sensitive=True, sensitive_by="ai")
    kid = _account(cl, "Kid")
    _hides(cl, "Kid")
    assert cl.post("/api/fs/trash", json={"item_ids": [photo]}).json()["trashed"] == 1
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Photos/beach.jpg"]}).json()["restored"] == 1
    assert _history(kid) == [] and _changed(kid) == []
    assert _say(cl, photo).status_code == 200
    assert _history(kid) == ["Photos/beach.jpg", "_to_delete/Photos/beach.jpg"]
    assert cl.post("/api/fs/trash", json={"item_ids": [photo]}).json()["trashed"] == 1       # nor does its old mark come back with that
    assert _history(kid) == ["Photos/beach.jpg", "Photos/beach.jpg", "_to_delete/Photos/beach.jpg"]


class _AI:
    """An AI add-on that does nothing but look at pictures."""
    def can_embed(self):
        return False


def _checking(monkeypatch, judge):
    """The check for sensitive pictures is on, with an AI that answers as `judge` does, and no photos in Immich."""
    from nasby import config, db, reading, sensitive
    monkeypatch.setattr(config, "SENSITIVE_CHECK", True)
    monkeypatch.setattr(config, "IMMICH_URL", "")
    monkeypatch.setattr(reading, "ai", _AI)
    monkeypatch.setattr(sensitive, "_jpeg", lambda path, ext: open(path, "rb").read())
    monkeypatch.setattr(sensitive, "judge", judge)
    monkeypatch.setattr(sensitive, "_saw", 0.0, raising=False)
    with db.connect() as c:
        db.set_state(c, "ai_ok", "1")
        db.set_state(c, "sensitive_follows_edits", "1")


def _turns(n, limit=2):
    """What that many turns of the check did, each."""
    from nasby import db, sensitive
    with db.connect() as c:
        return [sensitive.next_batch(c, limit=limit) for _ in range(n)]


def _later(table, minutes=11):
    _rows(f"UPDATE {table} SET at = at - make_interval(mins => %s), tried = tried - make_interval(mins => %s) RETURNING 1", minutes, minutes)


def test_the_check_goes_on_past_a_picture_the_ai_fails_at(cl, monkeypatch):
    """At one picture that the AI couldn't do, the check stood still for good: every turn began with that one, and none after
    it was ever looked at. Unchecked pictures are shown to the accounts that are to be spared sensitive ones."""
    import requests
    from nasby import db, sensitive, tasks

    def judge(jpeg):
        if jpeg == b"too much for it":
            raise requests.ReadTimeout("the AI took too long")
        return jpeg == b"explicit"
    _checking(monkeypatch, judge)
    others = [_file(f"Photos/{name}.jpg", body) for name, body in (("a", b"plain"), ("b", b"explicit"), ("c", b"plain"), ("d", b"plain"))]
    hard = _file("Photos/hard.jpg", b"too much for it")             # the newest: every turn begins with it
    assert sum(_turns(3)) == 4
    assert _marks(*others, hard) == [(False, "ai"), (True, "ai"), (False, "ai"), (False, "ai"), (None, None)]
    # set aside isn't checked: it has no answer, and counts as one that's still to be looked at
    assert cl.get("/api/sensitive").json()["nas_checked"] == 4
    with db.connect() as c:
        assert tasks._waiting(c)["sensitive"] == 1
    told = next(t for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "sensitive")
    assert told["left"] == 1 and told["why"].endswith("1 couldn't be checked yet and is tried again later"), told
    # it's tried again, though not at every turn, and has its answer once the AI can do it
    monkeypatch.setattr(sensitive, "judge", lambda jpeg: True)
    assert _turns(1) == [0] and _marks(hard) == [(None, None)]
    _later("sensitive_aside")
    assert _turns(2) == [1, 0] and _marks(hard) == [(True, "ai")] and _rows("SELECT 1 FROM sensitive_aside") == []

    # an AI that doesn't answer at all ends the turn, and no picture is set aside for that
    more = _file("Photos/more.jpg", b"plain")

    def away(jpeg):
        raise requests.ConnectionError("nothing answers there")

    def broken(jpeg):
        raise requests.HTTPError("500 Server Error: the model isn't loaded")
    for how in (away, broken):
        monkeypatch.setattr(sensitive, "judge", how)
        monkeypatch.setattr(sensitive, "_saw", 0.0)
        assert _turns(2) == [0, 0] and _rows("SELECT 1 FROM sensitive_aside") == [] and _marks(more) == [(None, None)]
    # what somebody says of a picture by hand is its answer, set aside or not
    monkeypatch.setattr(sensitive, "judge", judge)
    again = _file("Photos/again.jpg", b"too much for it")
    assert _turns(1) == [1] and len(_rows("SELECT 1 FROM sensitive_aside")) == 1
    assert _say(cl, again, True).status_code == 200
    _later("sensitive_aside")
    assert _turns(1) == [0] and _marks(again) == [(True, "you")] and _rows("SELECT 1 FROM sensitive_aside") == []


def test_nor_does_it_stand_still_at_one_of_immichs_photos(cl, monkeypatch):
    """Immich had no preview of one photo: the check never got past it, to that photo's page or any after."""
    import requests
    from nasby import config, sensitive
    from nasby.connectors import immich
    ids = [f"aaaaaaaa-0000-4000-8000-00000000010{k}" for k in range(6)]
    no_preview, there = {ids[0]}, set(ids)

    def preview(asset_id, size="thumbnail"):
        if asset_id in no_preview:
            raise requests.HTTPError("404 Client Error: Not Found")
        return asset_id.encode(), "image/jpeg"

    def one(asset_id):
        if asset_id not in there:
            gone = requests.Response()
            gone.status_code = 404
            raise requests.HTTPError("404 Client Error: Not Found", response=gone)
        return {"id": asset_id}
    _checking(monkeypatch, lambda jpeg: jpeg == ids[3].encode())
    monkeypatch.setattr(config, "IMMICH_URL", "http://immich.test")
    monkeypatch.setattr(immich, "timeline", lambda page=1, size=120, kind=None: {"items": [{"id": i} for i in ids if i in there], "next": None})
    monkeypatch.setattr(immich, "thumbnail_sized", preview)
    monkeypatch.setattr(immich, "asset", one)
    checked = lambda: {r["asset_id"]: r["sensitive"] for r in _rows("SELECT asset_id, sensitive FROM immich_sensitive")}
    assert sum(_turns(4)) == 5 and checked() == {i: i == ids[3] for i in ids[1:]}
    assert cl.get("/api/sensitive").json()["immich_checked"] == 5           # the one it couldn't look at isn't among them
    # Immich has made the preview by the next try
    no_preview.clear()
    assert _turns(1) == [0]
    _later("immich_sensitive_aside")
    assert _turns(2) == [1, 0] and checked()[ids[0]] is False and _rows("SELECT 1 FROM immich_sensitive_aside") == []
    # one that was deleted in Immich meanwhile isn't tried for ever
    _rows("DELETE FROM immich_sensitive WHERE asset_id = %s RETURNING 1", ids[1])
    no_preview.add(ids[1])
    assert _turns(1) == [0] and len(_rows("SELECT 1 FROM immich_sensitive_aside")) == 1
    there.discard(ids[1])
    _later("immich_sensitive_aside")
    assert _turns(1) == [0] and _rows("SELECT 1 FROM immich_sensitive_aside") == [] and ids[1] not in checked()

    # when Immich doesn't answer at all, the turn ends and no photo is set aside
    _rows("DELETE FROM immich_sensitive RETURNING 1")

    def away(asset_id, size="thumbnail"):
        raise requests.ConnectionError("nothing answers there")
    monkeypatch.setattr(immich, "thumbnail_sized", away)
    assert _turns(2) == [0, 0] and _rows("SELECT 1 FROM immich_sensitive_aside") == [] and checked() == {}


def test_a_live_photos_video_that_turns_up_later_is_marked_without_the_ai(cl):
    """The photo was marked by hand before its short video was found. Only the AI's check passed the mark on, and that's off
    as Nasby comes: accounts that hide sensitive pictures saw the video in Browse, and played it."""
    from psycopg.types.json import Jsonb
    from nasby import db, sensitive
    short = Jsonb({"Length": "0:03"})
    photo = _file("Trip/IMG_0068.HEIC", b"the still")
    assert _say(cl, photo, True).status_code == 200
    clip = _file("Trip/IMG_0068.MOV", b"three seconds with sound", meta=short)        # as a later scan finds it
    kid = _account(cl, "Kid")
    _hides(cl, "Kid")
    browse = lambda: sorted(f["name"] for f in kid.get("/api/browse", params={"path": "Trip"}).json()["files"])
    assert _marks(photo, clip) == [(True, "you"), (None, None)]
    with db.connect() as c:
        assert sensitive.next_batch(c) == 0                     # the check is off
        assert sensitive.pass_on(c) == 1 and sensitive.pass_on(c) == 0
    assert _marks(photo, clip) == [(True, "you"), (True, "photo")]
    assert browse() == [] and kid.get(f"/api/file/{clip}").status_code == 404
    # marked with its photo, it's unmarked with it too
    assert _say(cl, photo).status_code == 200 and _marks(photo, clip) == [(False, "you"), (False, "you")]
    # a video of which somebody said that it isn't sensitive stays so, and a film beside its poster is no photo's half
    assert _say(cl, photo, True).status_code == 200 and _say(cl, clip).status_code == 200
    poster = _file("Trip/Wedding.jpg", b"its poster", sensitive=True, sensitive_by="you")
    film = _file("Trip/Wedding.mp4", b"the film", meta=Jsonb({"Length": "1:12:00"}))
    fine = _file("Trip/IMG_0070.HEIC", b"a still that's fine", sensitive=False, sensitive_by="ai")
    beside = _file("Trip/IMG_0070.MOV", b"three seconds", meta=short)
    with db.connect() as c:
        assert sensitive.pass_on(c) == 0
    assert _marks(photo, clip, poster, film, fine, beside) == [(True, "you"), (False, "you"), (True, "you"), (None, None), (False, "ai"), (None, None)]
    assert browse() == ["IMG_0068.MOV", "IMG_0070.HEIC", "IMG_0070.MOV", "Wedding.mp4"]


# ---------------------------------------------------------------- accounts, and what they share
def _finds(who):
    return sorted(x["path"] for x in who.get("/api/search", params={"q": ""}).json()["results"])


def test_an_account_isnt_given_a_name_whose_private_folder_is_somebody_elses(cl):
    """Dad's account was removed, his private folder is still there. Kid, renamed Dad, saw what's in it and lost sight of his
    own files, which stayed in the folder of the old name. The answer said that all had gone well."""
    kid = _account(cl, "Kid")
    uid = _number(cl, "Kid")
    his, dads = _file("Users/Kid/diary of Kid.txt"), _file("Users/Dad/diary of Dad.txt")
    assert _finds(kid) == ["Users/Kid/diary of Kid.txt"]
    r = cl.put(f"/api/accounts/{uid}", json={"name": "Dad"})
    assert r.status_code == 409 and "Users/Dad" in r.json()["detail"], r.text
    assert [a["name"] for a in cl.get("/api/accounts").json() if a["id"] == uid] == ["Kid"]
    assert _finds(kid) == ["Users/Kid/diary of Kid.txt"] and sorted(os.listdir(_full("Users"))) == ["Dad", "Kid"]
    assert _rows("SELECT path FROM items WHERE id = ANY(%s) ORDER BY id", [his, dads]) == [{"path": "Users/Kid/diary of Kid.txt"}, {"path": "Users/Dad/diary of Dad.txt"}]
    # nor when the account has no folder of its own to take along: it would get that one
    os.rename(_full("Users/Kid"), _full("Elsewhere"))
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Dad"}).status_code == 409 and not os.path.exists(_full("Users/Kid"))
    os.rename(_full("Elsewhere"), _full("Users/Kid"))
    # any other name is given as before, and so is one that only spells its own another way
    for name, folder in (("KID", "KID"), ("Kim", "Kim")):
        assert cl.put(f"/api/accounts/{uid}", json={"name": name}).status_code == 200
        assert sorted(os.listdir(_full("Users"))) == ["Dad", folder]
    # an empty folder of that name is in the way as well: the account's own can't take its place, and would stay behind
    os.rename(_full("Users/Dad"), _full("Dad's old files"))
    os.makedirs(_full("Users/Dad"))
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Dad"}).status_code == 409 and sorted(os.listdir(_full("Users"))) == ["Dad", "Kim"]
    # and Dad's name is free once nothing is there by it
    os.rmdir(_full("Users/Dad"))
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Dad"}).status_code == 200
    assert sorted(os.listdir(_full("Users"))) == ["Dad"] and os.listdir(_full("Users/Dad")) == ["diary of Kid.txt"]


def test_nor_its_old_name_back_while_its_folder_is_on_its_way_to_the_new_one(cl):
    """Kid became Kim, and Nasby stopped before the folder had the new name too. Named Kid again at once, the account kept
    the folder for a moment: then the move that was written down was finished, and its files were in Users/Kim, out of its sight."""
    from nasby import db, organize
    kid = _account(cl, "Kid")
    uid = _number(cl, "Kid")
    _file("Users/Kid/diary.txt")
    _rows("UPDATE users SET name = 'Kim' WHERE id = %s RETURNING id", uid)                  # as it's left when the power goes
    _rows("INSERT INTO moving (what, from_path, to_path) VALUES ('home', 'Users/Kid', 'Users/Kim') RETURNING id")
    r = cl.put(f"/api/accounts/{uid}", json={"name": "Kid"})
    assert (r.status_code, r.json()["detail"]) == (409, organize.BUSY)
    assert [a["name"] for a in cl.get("/api/accounts").json()] == ["Kim"] and os.listdir(_full("Users")) == ["Kid"]
    # what was begun is finished first, as it is at the next start; then the old name is given, and the folder with it
    with db.connect() as c:
        assert organize.recover(c) == 1
    assert os.listdir(_full("Users")) == ["Kim"] and _finds(_signin("Kim")) == ["Users/Kim/diary.txt"]
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Kid"}).status_code == 200
    assert os.listdir(_full("Users")) == ["Kid"] and _finds(_signin("Kid")) == ["Users/Kid/diary.txt"]


def test_an_empty_folder_of_the_new_name_is_as_good_as_none_for_an_account_that_takes_none_along(cl):
    """What stays as it was: of two accounts from long ago that have one folder between them, one gets another name and leaves
    the folder to the other. An empty folder of the new name is the one it gets. One with files in it isn't."""
    _account(cl, "Ann"), _account(cl, "Bob")
    bob = _number(cl, "Bob")
    _rows("UPDATE users SET name = 'Ann.' WHERE id = %s RETURNING id", bob)
    _file("Users/Ann/diary.txt"), _file("Users/Cleo/letters.txt")
    assert os.listdir(_full("Users/Bob")) == []
    r = cl.put(f"/api/accounts/{bob}", json={"name": "Cleo"})
    assert r.status_code == 409 and "Users/Cleo" in r.json()["detail"], r.text
    assert cl.put(f"/api/accounts/{bob}", json={"name": "Bob"}).status_code == 200
    assert _finds(_signin("Bob")) == [] and _finds(_signin("Ann")) == ["Users/Ann/diary.txt"]


@pytest.mark.parametrize("own", [True, False], ids=["an empty one", "none"])
def test_nor_is_it_in_the_way_of_an_account_with_nothing_in_its_own(cl, own):
    """Kit's account was removed, and left an empty folder. Bob has nothing in his: he can be called Kit. What he had put in the
    Trash goes by the path of the folder it was in, and is still his."""
    bob = _account(cl, "Bob")
    uid = _number(cl, "Bob")
    old = _file("Users/Bob/old.txt")
    assert bob.post("/api/fs/trash", json={"item_ids": [old]}).json()["trashed"] == 1
    os.makedirs(_full("Users/Kit"))
    if not own:
        os.rmdir(_full("Users/Bob"))
    r = cl.put(f"/api/accounts/{uid}", json={"name": "Kit"})
    assert r.status_code == 200 and r.json()["name"] == "Kit", r.text
    kit = _signin("Kit")
    assert [e["from"] for e in kit.get("/api/trash").json()["items"]] == ["Users/Kit/old.txt"]
    assert kit.post("/api/trash/restore", json={"paths": ["_to_delete/Users/Bob/old.txt"]}).json()["paths"] == ["Users/Kit/old.txt"]
    assert _finds(kit) == ["Users/Kit/old.txt"] and os.listdir(_full("Users/Kit")) == ["old.txt"] and _rows("SELECT 1 FROM moving") == []


def test_nor_any_new_name_while_the_drive_with_its_folder_is_away(cl, tmp_path_factory, monkeypatch):
    """The private folders are on a second drive, and that's unplugged. The account got its new name all the same, and once the
    drive was back all it had was in the folder of the old name, which was nobody's."""
    from nasby import config, db, storage
    away = tmp_path_factory.mktemp("unplugged") / "Usb"
    monkeypatch.setattr(config, "HOMES_FOLDER", config.HOMES_FOLDER)
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    monkeypatch.setattr(storage, "_only_its_folder", lambda *a: False)
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/mnt/usb", "name": "Usb"}]))
    _write("Usb/here.txt")
    assert cl.put("/api/settings", json={"homes_folder": "Usb/Users"}).status_code == 200
    kid = _account(cl, "Kid")
    uid = _number(cl, "Kid")
    _file("Usb/Users/Kid/diary.txt")
    os.rename(_full("Usb"), away), os.makedirs(_full("Usb"))
    r = cl.put(f"/api/accounts/{uid}", json={"name": "Kim"})
    assert r.status_code == 409 and "isn't connected" in r.json()["detail"], r.text
    assert [a["name"] for a in cl.get("/api/accounts").json()] == ["Kid"] and os.listdir(_full("Usb")) == []
    # what has nothing to do with the folder is changed as ever
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Kid", "display": "Kiddo"}).json()["display"] == "Kiddo"
    os.rmdir(_full("Usb")), os.rename(away, _full("Usb"))
    assert _finds(kid) == ["Usb/Users/Kid/diary.txt"]
    assert cl.put(f"/api/accounts/{uid}", json={"name": "Kim"}).status_code == 200
    assert _finds(_signin("Kim")) == ["Usb/Users/Kim/diary.txt"]


# ---------------------------------------------------------------- a locked folder in one that's put back from the Trash
def _lock(cl, *paths):
    for p in paths:
        assert cl.post("/api/locked", json={"path": p}).status_code == 200, p


def _locked(cl):
    return sorted(cl.get("/api/locked").json()["folders"])


def _whole_into_the_trash(rel):
    """As an Nasby did it that took a folder with a locked one inside, too."""
    from functools import partial
    from nasby import db, organize
    with db.connect() as c:
        return organize.move(c, rel, partial(organize.trash_place, c, rel), "folder_trash")


def _sees(who, path):
    """What Browse has in this folder for this account: the folders, and the files."""
    r = who.get("/api/browse", params={"path": path}).json()
    return [f["name"] for f in r["folders"]], [f["name"] for f in r["files"]]


def _scans_at_once(monkeypatch):
    """A scan comes by right when something has its new place, before that's recorded."""
    from nasby import organize
    real = organize._go
    monkeypatch.setattr(organize, "_go", lambda *a, **k: [real(*a, **k), _scan()][0])


@pytest.mark.parametrize("since", [True, False])
def test_whats_locked_in_a_folder_stays_locked_when_that_comes_back_under_another_name(cl, monkeypatch, since):
    """Its own name was taken when it was put back, so it came back as "Docs (2)", and the folder in it that's locked lay open
    there: the next scan read it, and every account found what's in it. Also when it was locked only `since` it's in the Trash."""
    ed = _account(cl, "Ed")
    _file("Docs/Private/passport.txt"), _file("Docs/note.txt")
    if since:
        assert cl.post("/api/fs/trash", json={"folders": ["Docs"]}).json()["trashed"] == 1
        _write("Docs/Private/later.txt")
        _lock(cl, "Docs/Private")
    else:
        _lock(cl, "Docs/Private")
        assert _whole_into_the_trash("Docs") == "_to_delete/Docs"
        _write("Docs/new.txt")
    _scans_at_once(monkeypatch)
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs"]}).json()["paths"] == ["Docs (2)"]
    assert "Docs (2)/Private/passport.txt" not in _listed()
    _scan()
    assert "Docs (2)/note.txt" in _listed() and not any("Private" in p for p in _listed())
    assert not any("Private" in p for p in _finds(ed)) and _sees(ed, "Docs (2)") == ([], ["note.txt"])
    # the lock where it was is as it was, and each is ended by itself
    assert _locked(cl) == ["Docs (2)/Private", "Docs/Private"]
    assert cl.post("/api/locked/remove", json={"path": "Docs (2)/Private", "password": TEST_PASSWORD}).json()["folders"] == ["Docs/Private"]


def test_so_does_one_that_was_locked_itself_and_what_is_in_a_private_folder(cl):
    ed, ann = _account(cl, "Ed"), _account(cl, "Ann")
    _write("Docs/IDs/passport.txt"), _write("Users/Ann/IDs/visa.txt"), _file("Users/Ann/diary.txt")
    _lock(cl, "Docs/IDs", "Users/Ann/IDs")
    _whole_into_the_trash("Docs/IDs"), _whole_into_the_trash("Users/Ann")
    _write("Docs/IDs/new.txt"), os.makedirs(_full("Users/Ann"))
    back = cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs/IDs", "_to_delete/Users/Ann"]}).json()
    assert back["paths"] == ["Docs/IDs (2)", "Users/Ann/Ann"], back
    _scan()
    assert _listed() == ["Users/Ann/Ann/diary.txt"] == _finds(ann) and _finds(ed) == []
    assert _locked(cl) == ["Docs/IDs", "Docs/IDs (2)", "Users/Ann/Ann/IDs", "Users/Ann/IDs"]


def test_no_more_is_locked_than_what_comes_back(cl, monkeypatch):
    """Under its old name it's locked as it was. Nothing is listed as locked that isn't there: neither what the folder in the
    Trash doesn't have in it, nor what couldn't be put back."""
    import errno
    from nasby import organize
    _write("Docs/Private/passport.txt"), _file("Docs/note.txt"), _write("Docs/Tax/2024.txt")
    _lock(cl, "Docs/Private", "Docs/Tax")
    _whole_into_the_trash("Docs")
    os.rename(_full("_to_delete/Docs/Tax"), _full("Tax"))
    real = organize._transfer

    def full(*a):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    monkeypatch.setattr(organize, "_transfer", full)
    os.makedirs(_full("Docs"))
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs"]}).status_code != 200
    assert _locked(cl) == ["Docs/Private", "Docs/Tax"]
    monkeypatch.setattr(organize, "_transfer", real)
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs"]}).json()["paths"] == ["Docs (2)"]
    assert _locked(cl) == ["Docs (2)/Private", "Docs/Private", "Docs/Tax"]
    _whole_into_the_trash("Docs (2)")
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs (2)"]}).json()["paths"] == ["Docs (2)"]
    _scan()
    # "Tax" was taken out of the Trash by hand: it's the locked folder still, so the scan that comes by it locks it where it is now
    assert _locked(cl) == ["Docs (2)/Private", "Docs/Private", "Docs/Tax", "Tax"] and not {"Docs (2)/Private/passport.txt", "Tax/2024.txt"} & set(_listed())


@pytest.mark.parametrize("way", ["the Trash", "History"])
def test_nor_is_it_open_when_the_folder_around_has_another_name_since(cl, way):
    """It comes back to where it was, and the lock had gone along with the folder around it to that one's new name."""
    _write("Work/Docs/Private/passport.txt"), _file("Work/Docs/note.txt"), _file("Work/plan.txt")
    _lock(cl, "Work/Docs/Private")
    _whole_into_the_trash("Work/Docs")
    undo = cl.get("/api/moves").json()[0]["id"]
    assert cl.post("/api/fs/rename", json={"path": "Work", "name": "Old work"}).json() == {"path": "Old work"}
    if way == "History":
        assert cl.post(f"/api/moves/{undo}/undo").status_code == 200
    else:
        assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Work/Docs"]}).json()["paths"] == ["Work/Docs"]
    _scan()
    assert _listed() == ["Old work/plan.txt", "Work/Docs/note.txt"]
    assert "Work/Docs/Private" in _locked(cl)


def test_nor_when_nasby_is_stopped_right_after_it_came_back(cl, monkeypatch):
    """The lock is there from before the folder is, so a scan that comes by first at the next start has nothing to read there."""
    from nasby import db, organize
    _write("Docs/Private/passport.txt"), _file("Docs/note.txt")
    _lock(cl, "Docs/Private")
    _whole_into_the_trash("Docs")
    os.makedirs(_full("Docs"))
    with monkeypatch.context() as stopped, pytest.raises(RuntimeError):
        stopped.setattr(organize, "_record_surely", lambda *a: exec("raise RuntimeError('stopped')"))
        cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs"]})
    assert os.path.exists(_full("Docs (2)/Private/passport.txt")) and _rows("SELECT 1 FROM moving")
    _scan()
    assert not any("Private" in p for p in _listed())
    with db.connect() as c:
        assert organize.recover(c) == 1 and organize.put_back(c) == 1
    _scan()
    assert _listed() == ["Docs (2)/note.txt"] and _locked(cl) == ["Docs (2)/Private", "Docs/Private"]


# ---------------------------------------------------------------- sensitive documents on the add-ons' pages
@pytest.fixture()
def papers(cl, tmp_path_factory, monkeypatch):
    """Two documents that the owner marked sensitive, one that says nothing private, and the add-ons that open documents by number."""
    from conftest import add_addons
    monkeypatch.setenv("STATE_DIR", str(tmp_path_factory.mktemp("state")))
    add_addons(("docedit", "resumes", "business", "family"))
    known = {"title": "Diagnosis of Ann", "correspondent": "Dr. Gray", "amount": 420, "text_content": "Diagnosis\nof Ann\n"}
    doc, old = _file("Papers/diagnosis.docx", b"PK a letter", **known), _file("Papers/diagnosis.doc", b"an old letter", **known)
    for i in (doc, old):
        assert _say(cl, i, True).status_code == 200
    return doc, old, _file("Papers/plain.docx", b"PK another", text_content="Nothing\nto hide\n")


def test_the_document_editor_opens_no_document_that_the_account_is_made_not_to_see(cl, papers):
    """It opened one by its number, to read and to change, where every other page says that it isn't there."""
    doc, old, plain = papers
    hid, ed = _account(cl, "Hid"), _account(cl, "Ed")
    _hides(cl, "Hid")
    pages = [f"/api/items/{doc}", f"/api/file/{doc}", f"/api/docedit/config/{doc}", f"/api/docedit/config/{old}?mode=view"]
    assert [hid.get(u).status_code for u in pages] == [404] * 4
    assert hid.post(f"/api/docedit/convert/{old}").status_code == 404
    # the owner and an account that isn't made to hide any go on as ever, and so does this one with every other document
    for who in (cl, ed):
        assert [who.get(u).status_code for u in pages] == [200] * 4 and who.get(pages[2]).json()["editable"] is True
    assert hid.get(f"/api/docedit/config/{plain}").json()["editable"] is True
    # who hides them by choice gets such a file's page, but not the file, and so not in the editor either
    assert ed.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert [ed.get(u).status_code for u in pages] == [200, 404, 404, 404]


def test_nor_do_resumes_business_and_family_tell_what_is_in_one(cl, papers):
    """These are for whoever runs Nasby. An Admin whom the owner made hide such files was told by a document's number what it
    says, line by line, the amount in it and who it's from, or its title."""
    doc, _, plain = papers
    adm = _account(cl, "Adm", level="admin", everything=True)
    _hides(cl, "Adm")
    bob = cl.post("/api/family", json={"name": "Bob"}).json()["id"]
    posting = "We look for a nurse with a good hand for people, and an eye for what they do not say, who writes it all down in time"

    def answers(who):
        return [who.get("/api/resumes/compare", params={"a": plain, "b": doc}).status_code,
                who.post("/api/resumes/check", json={"item_id": doc, "posting": posting}).status_code,
                who.put(f"/api/resumes/{doc}", json={"added": True}).status_code,
                who.get(f"/api/business/invoices/from/{doc}").status_code,
                who.post(f"/api/family/{bob}/records", json={"item_id": doc}).status_code]
    assert answers(adm) == [404] * 5 and _rows("SELECT 1 FROM family_records UNION ALL SELECT 1 FROM resume_marks") == []
    assert answers(cl) == [200] * 5
    assert adm.get(f"/api/business/invoices/from/{plain}").status_code == 200


# ---------------------------------------------------------------- what an account had shared, when it may no longer share it
def test_a_folder_stays_open_to_others_only_while_its_sharer_may_share_it(cl):
    """Ann had shared folders with Kid. Kept to other folders by the owner, made a viewer or turned off, she couldn't open or
    share them any more, and Kid went on seeing all that's in them."""
    _write("Kids/drawing.txt"), _write("Work/plan.txt")
    trip, letter, ours = _file("Trips/Rome/a.jpg"), _file("Users/Ann/Letters/to Kid.txt"), _file("Ours/list.txt")
    ann, kid = _account(cl, "Ann"), _account(cl, "Kid", folders=["Kids"])
    a, k = _number(cl, "Ann"), _number(cl, "Kid")
    for who, path in ((ann, "Trips/Rome"), (ann, "Users/Ann/Letters"), (cl, "Ours")):
        assert who.post("/api/shared/folders", json={"path": path, "users": [k]}).json()["shared_with"] == [k]
    kept = _rows("SELECT * FROM folder_shares ORDER BY id")

    def open_to_kid():
        """What Kid may open of the three, and what's named as shared with him: the two are the same."""
        got = {p for p, i in (("Trips/Rome", trip), ("Users/Ann/Letters", letter), ("Ours", ours)) if kid.get(f"/api/items/{i}").status_code == 200}
        assert got == {f["path"] for f in kid.get("/api/shared").json()["folders"]}
        assert got == {posixpath.dirname(p) for p in _finds(kid)}
        return sorted(got)
    everything = ["Ours", "Trips/Rome", "Users/Ann/Letters"]
    assert open_to_kid() == everything
    for change, still, back in (
            ({"folders": ["Work"]}, ["Ours", "Users/Ann/Letters"], {"folders": [], "everything": True}),
            # in her private folder an account needs no switch to share something
            ({"level": "viewer"}, ["Ours", "Users/Ann/Letters"], {"level": "editor"}),
            ({"rights": ["add", "organize"]}, ["Ours", "Users/Ann/Letters"], {"level": "editor"}),
            ({"disabled": True}, ["Ours"], {"disabled": False}),
            ({"ends_on": "2020-01-31"}, ["Ours"], {"ends_on": None})):
        assert cl.put(f"/api/accounts/{a}", json=change).status_code == 200
        assert open_to_kid() == still, change
        assert cl.put(f"/api/accounts/{a}", json=back).status_code == 200
        assert open_to_kid() == everything, back
    assert _rows("SELECT * FROM folder_shares ORDER BY id") == kept                 # nothing was ended by it

    # shared by the owner as well, it's open whatever becomes of her account
    assert cl.post("/api/shared/folders", json={"path": "Trips/Rome", "users": [k]}).status_code == 200
    assert cl.put(f"/api/accounts/{a}", json={"disabled": True}).status_code == 200
    assert open_to_kid() == ["Ours", "Trips/Rome"]


# ---------------------------------------------------------------- a new folder where there was one of that name
def _gone(rel):
    """Deleted over the network, with all that's in it, and noticed by a scan."""
    import shutil
    shutil.rmtree(_full(rel))
    _scan()


def _shared(cl, rel, *who):
    """A folder that's shared with these accounts, and by a link."""
    assert cl.post("/api/shared/folders", json={"path": rel, "users": [_number(cl, w) for w in who]}).status_code == 200
    assert cl.post("/api/shares", json={"path": rel}).status_code == 200


def _still_shared():
    return sorted({r["path"] for r in _rows("SELECT path FROM folder_shares UNION ALL SELECT path FROM shares WHERE revoked_at IS NULL")})


@pytest.mark.parametrize("way, name", [("Photos/Family", "Rome"), ("Docs/Family", "Rome"), ("Docs/Again", "day 1"), ("photos/family", "Rome")],
                         ids=["by its own path", "by way of a link", "a link to one that's gone", "in other capitals"])
def test_a_folder_made_anew_isnt_shared_as_the_earlier_one_was(cl, way, name):
    """Kid was shown the photos of Rome. That folder is gone, and a new one got its name. Made by way of a link to the folder
    it's in, it was open to him at once, and to whoever has the link."""
    kid = _account(cl, "Kid", folders=["Kids"])
    _file("Photos/Family/Rome/a.jpg"), _file("Photos/Family/Oslo/b.jpg"), _write("Docs/x.txt")
    if way == "photos/family" and not os.path.isdir(_full(way)):
        pytest.skip("this disk tells capitals from small letters")
    os.symlink("../Photos/Family", _full("Docs/Family"))
    os.symlink("../Photos/Family/Rome", _full("Docs/Again"))
    _shared(cl, "Photos/Family/Rome", "Kid"), _shared(cl, "Photos/Family/Oslo", "Kid")
    _gone("Photos/Family/Rome")
    assert _still_shared() == ["Photos/Family/Oslo", "Photos/Family/Rome"]          # it may come back
    r = cl.post("/api/fs/folder", json={"path": way, "name": name, "parents": True})
    assert r.status_code == 200 and os.path.isdir(_full("Photos/Family/Rome")), r.text
    new = _file("Photos/Family/Rome/a surprise for Kid.jpg")
    assert _finds(kid) == ["Photos/Family/Oslo/b.jpg"] and kid.get(f"/api/items/{new}").status_code == 404
    assert _still_shared() == ["Photos/Family/Oslo"]


# ---------------------------------------------------------------- a name of which only the capitals change
def test_many_files_may_get_a_name_that_only_differs_in_its_capitals(cl):
    """On a disk that takes capitals and small letters for the same (a TrueNAS share made for Windows, an exFAT or NTFS drive), the
    file itself was in the way of its new name: will.pdf became "WILL (2).pdf"."""
    from psycopg.types.json import Jsonb
    will = _file("Docs/will.pdf", b"the will", tags=["keep"])
    if not os.path.isdir(_full("DOCS")):
        pytest.skip("this disk tells capitals from small letters")
    photo, clip = _file("Docs/img_7.heic", b"the still"), _file("Docs/img_7.mov", b"three seconds", meta=Jsonb({"Length": "0:03"}))
    for ids, pattern, new in (([will], "WILL", ["Docs/WILL.pdf"]), ([photo, clip], "IMG_7", ["Docs/IMG_7.heic", "Docs/IMG_7.mov"])):
        asked = {"ids": ids, "pattern": pattern}
        assert [(r["to"], r["same"], r["error"]) for r in cl.post("/api/rename/preview", json=asked).json()["rows"]] == [(to, False, None) for to in new]
        done = cl.post("/api/rename/apply", json=asked).json()
        assert (done["done"], done["skipped"]) == (len(ids), [])
        assert [_rows("SELECT path FROM items WHERE id = %s", i)[0]["path"] for i in ids] == new
    assert sorted(os.listdir(_full("Docs"))) == ["IMG_7.heic", "IMG_7.mov", "WILL.pdf"]
    _scan()
    assert _rows("SELECT path, tags FROM items WHERE id = %s", will) == [{"path": "Docs/WILL.pdf", "tags": ["keep"]}] and len(_listed()) == 3
    # the name of another file, by whatever capitals, is still taken
    _file("Docs/other.pdf", b"another one")
    done = cl.post("/api/rename/apply", json={"ids": [will], "pattern": "OTHER"}).json()
    assert done["done"] == 1 and sorted(os.listdir(_full("Docs"))) == ["IMG_7.heic", "IMG_7.mov", "OTHER (2).pdf", "other.pdf"]
    assert [open(_full(f"Docs/{n}"), "rb").read() for n in ("other.pdf", "OTHER (2).pdf")] == [b"another one", b"the will"]
    # and it's undone like any other
    assert cl.post(f"/api/moves/batch/{done['batch']}/undo").json() == {"done": 1, "skipped": []}
    first = _rows("SELECT batch FROM moves WHERE item_id = %s ORDER BY id LIMIT 1", will)[0]["batch"]
    assert cl.post(f"/api/moves/batch/{first}/undo").json() == {"done": 1, "skipped": []}
    assert sorted(os.listdir(_full("Docs"))) == ["IMG_7.heic", "IMG_7.mov", "other.pdf", "will.pdf"]


def test_browse_gives_a_file_a_name_that_only_differs_in_its_capitals(cl):
    will = _file("Docs/will.pdf", b"the will", tags=["keep"])
    r = cl.post("/api/fs/rename", json={"item_id": will, "name": "Will.pdf"})
    assert (r.status_code, r.json()) == (200, {"path": "Docs/Will.pdf"}), r.text
    assert os.listdir(_full("Docs")) == ["Will.pdf"] and _rows("SELECT path, tags FROM items") == [{"path": "Docs/Will.pdf", "tags": ["keep"]}]


# ---------------------------------------------------------------- what goes by the path of an account's folder, when that has a new name
def test_what_looks_in_an_accounts_folder_finds_it_by_its_new_name(cl, tmp_path_factory, monkeypatch):
    """Ann became Bea, and her folder with her. A property whose documents are in there, and the expenses of the business, had
    the old path still, and found nothing. Nothing said so."""
    from conftest import add_addons
    monkeypatch.setenv("STATE_DIR", str(tmp_path_factory.mktemp("state")))
    add_addons(("rentals", "business"))
    ann = _account(cl, "Ann")
    bill = _file("Users/Ann/Clinic/bill.pdf", amount=120, doc_type="invoice", correspondent="Dr. Gray", doc_date="2026-05-04")
    _file("Users/Annabel/Clinic/x.pdf"), _file("Trips/Ann/y.pdf")
    # three that go by a path and three that go by words. The last has the name in it, and nothing to do with the folder
    for field, pattern in (("path", "Users/Ann/Clinic"), ("any", "users/ann/"), ("path", "Users/Annabel/Clinic"), ("path", "Trips/Ann"), ("any", "Ann"), ("name", "Ann/")):
        r = cl.post("/api/rules", json={"name": pattern, "field": field, "match_type": "contains", "pattern": pattern, "add_tags": ["found"]})
        assert r.status_code == 200, r.text
    assert cl.post("/api/saved", json={"name": "Bills", "params": {"folder": "Users/Ann/Clinic"}}).status_code == 200
    hers = ann.post("/api/albums", json={"name": "Clinic", "smart": {"folder": "Users/Ann/Clinic"}}).json()["id"]
    flat = cl.post("/api/properties", json={"name": "Flat", "folders": ["Users/Ann/Clinic", "Users/Annabel", "Trips/Ann"], "keywords": []}).json()["id"]
    assert cl.put("/api/business/settings", json={"folders": ["Trips/Ann", "Users/Ann"], "tag": "shop", "rate": 0.5, "name": "Shop"}).status_code == 200

    def by(folder):
        """What each has for her folder now, when that is `folder`, and that it finds the bill in there."""
        rules = {r["name"]: r["pattern"] for r in cl.get("/api/rules").json()}
        assert rules == {"Users/Ann/Clinic": f"{folder}/Clinic", "users/ann/": f"{folder}/" if folder != "Users/Ann" else "users/ann/",
                         "Users/Annabel/Clinic": "Users/Annabel/Clinic", "Trips/Ann": "Trips/Ann", "Ann": "Ann", "Ann/": "Ann/"}
        assert cl.get("/api/saved").json()[0]["params"] == {"folder": f"{folder}/Clinic"}
        page = cl.get(f"/api/properties/{flat}").json()
        assert page["property"]["folders"] == [f"{folder}/Clinic", "Users/Annabel", "Trips/Ann"] and page["total"] == 3
        shop = cl.get("/api/business", params={"year": 2026}).json()
        assert shop["settings"] == {"folders": ["Trips/Ann", folder], "tag": "shop", "rate": 0.5, "name": "Shop"} and shop["expenses"] == 120
    by("Users/Ann")
    assert cl.put(f"/api/accounts/{_number(cl, 'Ann')}", json={"name": "Bea"}).status_code == 200
    assert _rows("SELECT path FROM items WHERE id = %s", bill)[0]["path"] == "Users/Bea/Clinic/bill.pdf"
    by("Users/Bea")
    album = _signin("Bea").get(f"/api/albums/{hers}").json()
    assert album["album"]["smart"]["folder"] == "Users/Bea/Clinic" and [i["id"] for i in album["items"]] == [bill]


def test_so_do_a_property_and_the_business_when_any_folder_gets_another_name(cl, tmp_path_factory, monkeypatch):
    """What they have is kept when the add-on is taken off, and it follows meanwhile. One that was never added has nothing."""
    from conftest import add_addons
    from nasby import db
    _file("Homes/Main St/lease.pdf"), _file("Homes/Oak St/lease.pdf")
    if _rows("SELECT to_regclass('properties') AS t")[0]["t"] is None:
        assert cl.post("/api/fs/rename", json={"path": "Homes/Oak St", "name": "Elm St"}).status_code == 200
        assert cl.post("/api/fs/rename", json={"path": "Homes/Elm St", "name": "Oak St"}).status_code == 200
    monkeypatch.setenv("STATE_DIR", str(tmp_path_factory.mktemp("state")))
    add_addons(("rentals", "business"))
    pid = cl.post("/api/properties", json={"name": "Main", "folders": ["Homes/Main St", "Homes/Oak St"], "keywords": []}).json()["id"]
    assert cl.put("/api/business/settings", json={"folders": ["Homes/Main St"], "tag": "shop", "rate": 0.5, "name": ""}).status_code == 200
    assert cl.post("/api/fs/rename", json={"path": "Homes/Main St", "name": "1 Main St"}).status_code == 200
    kept = lambda: (_rows("SELECT folders FROM properties WHERE id = %s", pid)[0]["folders"], json.loads(_rows("SELECT value FROM state WHERE key = 'business'")[0]["value"])["folders"])
    assert kept() == (["Homes/1 Main St", "Homes/Oak St"], ["Homes/1 Main St"])
    with db.connect() as c:
        db.set_state(c, "addons", "{}")                                                 # as "Remove" leaves it
    assert cl.post("/api/fs/rename", json={"path": "Homes", "name": "Houses"}).status_code == 200
    assert kept() == (["Houses/1 Main St", "Houses/Oak St"], ["Houses/1 Main St"])


# ---------------------------------------------------------------- Undo, while the account gets another name
def _right_then(monkeypatch, does):
    """Somebody does something right when all has been looked at for a move, and before that has its turn."""
    from nasby import organize
    real, did = organize.move, []

    def move(*a, **k):
        if not did:
            did.append(1)
            assert does()
        return real(*a, **k)
    monkeypatch.setattr(organize, "move", move)
    return did


def _as_ann_gets_her_name(cl, monkeypatch, when, press):
    """The owner is just giving Ann's account the name Bea, and right then somebody presses something. What that says."""
    from nasby import accounts
    uid = _number(cl, "Ann")
    named = lambda: cl.put(f"/api/accounts/{uid}", json={"name": "Bea"}).status_code == 200
    if when == "while it waits":
        did = _right_then(monkeypatch, named)
        r = press()
        assert did
        return r
    # The account and its folder have the new name, and what's written down of its moves doesn't yet
    real, came, on = accounts._home_renamed, threading.Event(), threading.Event()

    def held(*a):
        came.set()
        assert on.wait(20)
        return real(*a)
    monkeypatch.setattr(accounts, "_home_renamed", held)
    with ThreadPoolExecutor(1) as pool:
        owner = pool.submit(named)
        assert came.wait(20)
        threading.Timer(0.5, on.set).start()
        r = press()
        assert owner.result()
    return r


UNDONE = {          # what was done, where Undo takes it, and whether Ann has her letter then
    "put in the Trash": ([("/api/fs/trash", {"item_ids": ["letter"]})], "Users/Bea/letter.txt", True),
    "a folder put in the Trash": ([("/api/fs/trash", {"folders": ["Users/Ann/Box"]})], "Users/Bea/Box", True),
    "put back": ([("/api/fs/trash", {"item_ids": ["letter"]}), ("/api/trash/restore", {"paths": ["_to_delete/Users/Ann/letter.txt"]})], "_to_delete/Users/Bea/letter.txt", False),
    "moved out": ([("/api/fs/move", {"item_ids": ["letter"], "to": "Family"})], "Users/Bea/letter.txt", True),
    "moved in": ([("/api/fs/move", {"item_ids": ["recipe"], "to": "Users/Ann"})], "Family/recipe.txt", True),
    "renamed": ([("/api/fs/rename", {"item_id": "letter", "name": "to Mom.txt"})], "Users/Bea/letter.txt", True)}


@pytest.mark.parametrize("when", ["while it waits", "in the middle of it", "in the middle of it, by the owner"])
@pytest.mark.parametrize("what", UNDONE)
def test_an_undo_goes_to_the_accounts_folder_by_its_new_name(cl, monkeypatch, what, when):
    """The owner was just giving Ann another name. Undo said "it isn't in the Trash any more", or that there's no such move, and worked
    when it was pressed again. What had been moved out went into a new folder of her old name, where she doesn't see it."""
    ann = _account(cl, "Ann")
    ids = {"letter": _file("Users/Ann/letter.txt", b"Dear Mom", tags=["keep"]), "recipe": _file("Family/recipe.txt", b"an apple pie", tags=["keep"])}
    _file("Users/Ann/Box/deep.txt", b"deep down", tags=["keep"])
    known = {r["path"].split("/")[-1]: r["id"] for r in _rows("SELECT id, path FROM items")}
    steps, there, hers = UNDONE[what]
    for url, body in steps:
        r = ann.post(url, json={k: [ids[i] for i in v] if k == "item_ids" else ids[v] if k == "item_id" else v for k, v in body.items()})
        assert r.status_code == 200 and not r.json().get("errors"), r.text
    move = _rows("SELECT max(id) AS id FROM moves")[0]["id"]
    r = _as_ann_gets_her_name(cl, monkeypatch, when, lambda: (cl if when.endswith("owner") else ann).post(f"/api/moves/{move}/undo"))
    assert (r.status_code, r.json()) == (200, {"path": there}), r.text
    assert os.listdir(_full("Users")) == ["Bea"]
    assert _finds(_signin("Bea")) == ["Family/recipe.txt", "Users/Bea/Box/deep.txt", *(["Users/Bea/letter.txt"] if hers else [])]
    rows = {r["path"].split("/")[-1]: (r["id"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items")}
    assert rows == {n: (i, ["keep"]) for n, i in known.items() if n != "letter.txt" or hers}
    assert [m["id"] for m in _rows("SELECT id FROM moves WHERE undone_at IS NOT NULL")] == [move] and _rows("SELECT 1 FROM moving") == []


@pytest.mark.parametrize("when", ["while it waits", "in the middle of it"])
def test_so_does_the_undo_of_many(cl, monkeypatch, when):
    ann = _account(cl, "Ann")
    ids = [_file(f"Users/Ann/{n}.txt", n.encode()) for n in ("a", "b", "c")]
    batch = ann.post("/api/rename/apply", json={"ids": ids, "pattern": "letter {name}"}).json()["batch"]
    r = _as_ann_gets_her_name(cl, monkeypatch, when, lambda: ann.post(f"/api/moves/batch/{batch}/undo"))
    assert r.json() == {"done": 3, "skipped": []}
    assert _finds(_signin("Bea")) == ["Users/Bea/a.txt", "Users/Bea/b.txt", "Users/Bea/c.txt"] and os.listdir(_full("Users")) == ["Bea"]


@pytest.mark.parametrize("when", ["while it waits", "in the middle of it"])
@pytest.mark.parametrize("what", ["a file", "a folder"])
def test_so_does_what_the_account_puts_back(cl, monkeypatch, what, when):
    """On the Trash page it was the same: "It's not in the Trash any more"."""
    ann = _account(cl, "Ann")
    letter = _file("Users/Ann/Box/letter.txt", b"Dear Mom", tags=["keep"])
    _write("Users/Ann/x.txt")
    body, was = ({"item_ids": [letter]}, "Users/Ann/Box/letter.txt") if what == "a file" else ({"folders": ["Users/Ann/Box"]}, "Users/Ann/Box")
    assert ann.post("/api/fs/trash", json=body).json()["trashed"] == 1
    r = _as_ann_gets_her_name(cl, monkeypatch, when, lambda: ann.post("/api/trash/restore", json={"paths": [f"_to_delete/{was}"]}))
    assert (r.status_code, r.json()) == (200, {"restored": 1, "paths": [was.replace("Ann", "Bea")], "errors": []}), r.text
    assert _rows("SELECT id, path, tags FROM items") == [{"id": letter, "path": "Users/Bea/Box/letter.txt", "tags": ["keep"]}]
    assert os.listdir(_full("Users")) == ["Bea"]


def test_nothing_waits_for_a_new_name_that_nobody_is_at(cl, monkeypatch):
    """The folder of Ann's account couldn't get its new name yet, and can't now. Every file that was put back, and every Undo, waited
    half a minute for that, one after another."""
    from nasby import db, organize
    monkeypatch.setattr(organize, "TURN", 5)
    ids = [_file(f"Users/Ann/{n}.txt", n.encode()) for n in ("a", "b", "c", "d", "e")]
    _account(cl, "Ann")
    assert cl.post("/api/fs/trash", json={"item_ids": ids}).json()["trashed"] == 5
    note = _rows("INSERT INTO moving (what, from_path, to_path) VALUES ('home', 'Users/Ann', 'Users/Bea') RETURNING id")
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")            # the NAS was just restored: what was cut short is left alone for now
    began = time.monotonic()
    assert cl.post("/api/trash/restore", json={"paths": [f"_to_delete/Users/Ann/{n}.txt" for n in ("a", "b", "c")]}).json()["restored"] == 3
    last = _rows("SELECT max(id) AS id FROM moves WHERE item_id = %s", ids[3])[0]["id"]
    assert cl.post(f"/api/moves/{last}/undo").json() == {"path": "Users/Ann/d.txt"}
    assert time.monotonic() - began < 5
    assert _rows("SELECT id FROM moving") == note           # it's still to be done
    # when it can be, it's finished first, and the file goes to where that folder is by then
    with db.connect() as c:
        db.set_state(c, "move_waiting", "")
    _rows("UPDATE users SET name = 'Bea' WHERE name = 'Ann' RETURNING id")
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Users/Ann/e.txt"]}).json()["paths"] == ["Users/Bea/e.txt"]
    assert _rows("SELECT id FROM moving") == [] and os.listdir(_full("Users")) == ["Bea"]


def test_nor_is_one_undone_twice(cl, monkeypatch):
    """Somebody else had undone it by the time it was its turn, and put the file in the Trash again since: that's another move, with
    an Undo of its own."""
    i = _file("Docs/a.txt", b"a letter")
    trashes = lambda: cl.post("/api/fs/trash", json={"item_ids": [i]}).json()["trashed"] == 1
    assert trashes()
    move = _rows("SELECT max(id) AS id FROM moves")[0]["id"]
    did = _right_then(monkeypatch, lambda: cl.post(f"/api/moves/{move}/undo").json() == {"path": "Docs/a.txt"} and trashes())
    from nasby import rename
    # Two Undos of one move take turns (test_fixes7_b1), so the other one can't get in here any more. Without the turns, what's
    # looked at right before the move still says no
    monkeypatch.setattr(rename, "_one_at_a_time", lambda conn, batch: contextlib.nullcontext(True))
    r = cl.post(f"/api/moves/{move}/undo")
    assert did and (r.status_code, r.json()["detail"]) == (409, "move not found or already undone"), r.text
    assert os.listdir(_full("_to_delete/Docs")) == ["a.txt"] and not os.path.exists(_full("Docs/a.txt"))


# ---------------------------------------------------------------- a drive's own folder, by way of a link
@pytest.mark.parametrize("way", ["Usb", "Docs/top/Usb", "usb"], ids=["by its own path", "by way of a link", "in other capitals"])
def test_a_drive_isnt_renamed_moved_or_deleted_by_any_road_to_it(cl, way):
    """Browse says that it's a drive of its own, and that it's changed in Settings. By way of a link that leads to the top of the NAS
    it got another name, and what's on it was lost from sight."""
    from nasby import db
    _write("Usb/film.txt"), _write("Docs/x.txt")
    if way == "usb" and not os.path.isdir(_full(way)):
        pytest.skip("this disk tells capitals from small letters")
    os.symlink("..", _full("Docs/top")), os.symlink("../Usb", _full("Docs/films"))
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/mnt/usb", "name": "Usb"}]))
    said = "That's a drive of its own. The owner can change or remove it in Settings → Drives & folders"
    r = cl.post("/api/fs/rename", json={"path": way, "name": "Stick"})
    assert (r.status_code, r.json()["detail"]) == (400, said), r.text
    r = cl.post("/api/fs/move", json={"folders": [way], "to": "Docs"}).json()
    assert r == {"moved": 0, "errors": [f"{way}: {said}"]}
    r = cl.post("/api/fs/trash", json={"folders": [way]}).json()
    assert r == {"trashed": 0, "errors": [f"{way}: {said}"]}
    assert os.listdir(_full("Usb")) == ["film.txt"] and sorted(os.listdir(_full(""))) == ["Docs", "Usb"]
    # a folder on it, and a link to it, are a folder and a link like any other
    _write("Usb/Films/a.txt")
    assert cl.post("/api/fs/rename", json={"path": f"{way}/Films", "name": "Movies"}).status_code == 200
    assert cl.post("/api/fs/rename", json={"path": "Docs/films", "name": "movies"}).status_code == 200
    assert sorted(os.listdir(_full("Usb"))) == ["Movies", "film.txt"] and os.readlink(_full("Docs/movies")) == "../Usb"


@pytest.mark.parametrize("change", [{"everything": False, "folders": []}, {"level": "editor", "folders": []}, {"rights": ["add"], "folders": []},
                                    {"level": "viewer", "everything": False, "folders": []}, {"name": "Mira", "role": "viewer", "everything": False, "folders": []}])
def test_a_change_that_names_no_folder_doesnt_open_every_folder(cl, change):
    _write("Docs/a.txt")
    uid = _number_of(cl, level="editor", folders=["Docs"], everything=False)
    r = cl.put(f"/api/accounts/{uid}", json=change)
    assert (r.status_code, r.json().get("detail")) == (400, "Say what the account may see: everything, or some folders"), r.text
    assert cl.get("/api/accounts").json()[0]["folders"] == ["Docs"]
    # said outright, everything is still everything, and an Admin has it whatever is sent
    assert cl.put(f"/api/accounts/{uid}", json={"level": "editor", "folders": [], "everything": True}).json()["folders"] == []
    assert cl.put(f"/api/accounts/{uid}", json={"level": "admin", "folders": [], "everything": False}).json()["folders"] == []


def test_nor_is_a_new_account_made_that_way(cl):
    r = cl.post("/api/accounts", json={"name": "Mira", "password": SECRET, "role": "viewer", "folders": [], "everything": False})
    assert r.status_code == 400 and cl.get("/api/accounts").json() == [], r.text


def _number_of(cl, **more):
    r = cl.post("/api/accounts", json={"name": "Mira", "password": SECRET, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ---------------------------------------------------------------- the name of an account that was removed
def _add(cl, name, **more):
    return cl.post("/api/accounts", json={"name": name, "password": SECRET, "level": "editor", "everything": True, **more})


def _removed(cl, name, leaves=lambda: None):
    uid = _add(cl, name).json()["id"]
    leaves()
    assert cl.delete(f"/api/accounts/{uid}").status_code == 200


def _link(table, by, token):
    from nasby import db
    with db.connect() as c:
        if table == "shares":
            c.execute("INSERT INTO shares (token, path, is_dir, created_by) VALUES (%s, 'Docs', true, %s)", (token, by))
        else:
            c.execute("INSERT INTO upload_links (token, folder, title, max_bytes, expires_at, created_by) VALUES (%s, 'Docs', '', 1, now(), %s)", (token, by))


def _refused(cl, name, why):
    """Neither a new account nor one that's there gets the name, and nothing is changed by asking."""
    other = _add(cl, "Kim").json()["id"]
    for r in (_add(cl, name), cl.put(f"/api/accounts/{other}", json={"name": name})):
        assert r.status_code == 409 and why in r.json()["detail"] and r.json()["detail"].endswith("."), r.text
    assert [u["name"] for u in cl.get("/api/accounts").json()] == ["Kim"]


@pytest.mark.parametrize("name", ["Mira", "Mira."])              # a dot at the end: the same private folder
def test_a_removed_accounts_private_folder_isnt_handed_on(cl, name):
    _removed(cl, "Mira", lambda: _write("Users/Mira/diary.txt"))
    _refused(cl, name, "its private folder (Users/Mira) is still on the NAS")
    assert cl.post("/api/fs/rename", json={"path": "Users/Mira", "name": "Mira before"}).status_code == 200
    assert _add(cl, name).status_code == 200
    assert os.listdir(_full("Users/Mira before")) == ["diary.txt"]


def test_nor_what_was_deleted_from_it(cl):
    made = []
    _removed(cl, "Mira", lambda: made.append(_file("Users/Mira/diary.txt")))
    assert cl.post("/api/fs/trash", json={"item_ids": made}).json()["trashed"] == 1
    _refused(cl, "Mira", "still in the Trash")


@pytest.mark.parametrize("table", ["shares", "upload_links"])
def test_nor_the_links_it_made(cl, table):
    _removed(cl, "Mira", lambda: _link(table, "Mira", "t1"))
    _refused(cl, "Mira", "the links it made")


def test_an_account_removed_before_names_were_noted_is_known_by_history(cl):
    from nasby import db
    _removed(cl, "Mira", lambda: _write("Users/Mira/diary.txt"))
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'removed_accounts'")
    _refused(cl, "Mira", "its private folder")


def test_nor_is_a_name_free_before_the_folder_has_followed_the_new_one(cl):
    """Kid became Kim, and Nasby stopped before the folder had the new name too. An account made as Kid right then had Kim's files."""
    from nasby import db, organize
    uid = _add(cl, "Kid").json()["id"]
    _file("Users/Kid/diary.txt")
    _rows("UPDATE users SET name = 'Kim' WHERE id = %s RETURNING id", uid)
    _rows("INSERT INTO moving (what, from_path, to_path) VALUES ('home', 'Users/Kid', 'Users/Kim') RETURNING id")
    r = _add(cl, "Kid")
    assert (r.status_code, r.json()["detail"]) == (409, organize.BUSY)
    with db.connect() as c:
        assert organize.recover(c) == 1
    assert _add(cl, "Kid").status_code == 200
    assert _finds(_signin("Kid")) == [] and _finds(_signin("Kim")) == ["Users/Kim/diary.txt"]


def test_nor_while_nobody_can_look_into_the_folder(cl, tmp_path_factory, monkeypatch):
    """The private folders are on a second drive, and that's unplugged. What a removed account had put there last, no scan had met."""
    from nasby import config, db, storage
    away = tmp_path_factory.mktemp("unplugged") / "Usb"
    monkeypatch.setattr(config, "HOMES_FOLDER", config.HOMES_FOLDER)
    monkeypatch.setattr(storage, "_is_mounted", lambda full: os.path.exists(os.path.join(full, "here.txt")))
    monkeypatch.setattr(storage, "_only_its_folder", lambda *a: False)
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/mnt/usb", "name": "Usb"}]))
    _write("Usb/here.txt")
    assert cl.put("/api/settings", json={"homes_folder": "Usb/Users"}).status_code == 200
    _removed(cl, "Mira", lambda: _write("Usb/Users/Mira/diary.txt"))
    os.rename(_full("Usb"), away), os.makedirs(_full("Usb"))
    _refused(cl, "Mira", "isn't connected")
    assert _add(cl, "Lee").status_code == 200                       # any other name is as free as ever
    os.rename(_full("Usb"), _full("Usb before")), os.rename(away, _full("Usb"))
    r = _add(cl, "Mira")
    assert r.status_code == 409 and "is still on the NAS" in r.json()["detail"], r.text


def test_a_name_with_nothing_left_under_it_is_free(cl):
    _removed(cl, "Mira")                                          # its empty folder stays
    assert _add(cl, "Mira").status_code == 200
    _write("Users/Lee/from-the-old-nas.txt")                      # no account of that name was ever removed here
    assert _add(cl, "Lee").status_code == 200
