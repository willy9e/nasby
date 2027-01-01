"""A photo's files stay one photo, whichever way it moves: approved in Review or by an automation, or put back from the
Trash. And around them: what a phone announces takes no room from others until it sends, a RAW that arrives beside a
marked photo has the mark at once, and a move says where a file really went."""
import json
import os

from conftest import reset_db  # noqa: F401
from test_accounts_files import nas  # noqa: F401  (a fixture)
from test_one_photo import ALL, PW, _line, _photo, _put, _rows, _signin, _there, cl  # noqa: F401
from test_photo_backup import LIVE, ask, bytes_, photo, put, rows, send, small  # noqa: F401  (small: a fixture)


def _suggest(item_id, to, frm=None):
    frm = frm or _rows("SELECT path FROM items WHERE id = %s", item_id)[0]["path"]
    return _rows("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, 'x', 1) RETURNING id", item_id, frm, to)[0]["id"]


def _approve(cl, sid, **body):
    r = cl.post(f"/api/suggestions/{sid}/approve", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _whole(cl, main, names=len(ALL) - 1):
    return len(cl.get(f"/api/items/{main}").json()["parts"]) == names


# ---------------------------------------------------------------- approving
def test_approving_takes_the_photos_files_along_and_one_undo_brings_them_back(cl):
    got = _photo()
    main = got["IMG_0001.HEIC"]
    assert "errors" not in _approve(cl, _suggest(main, "Other/IMG_0001.HEIC"))
    assert _there("Pics") == [] and _there("Other") == sorted(ALL) and len(_line(cl)) == 1 and _whole(cl, main)
    [batch] = {m["batch"] for m in _rows("SELECT batch FROM moves")}
    assert batch and cl.post(f"/api/moves/batch/{batch}/undo").status_code == 200
    assert _there("Pics") == sorted(ALL) and _there("Other") == [] and _whole(cl, main)


def test_review_s_own_undo_brings_all_of_them_back(cl):
    got = _photo()
    sid = _suggest(got["IMG_0001.HEIC"], "Other/IMG_0001.HEIC")
    _approve(cl, sid)
    assert _there("Other") == sorted(ALL)
    r = cl.post(f"/api/suggestions/{sid}/undo")
    assert r.json()["result"] == "moved back and back in Review", r.text
    assert _there("Pics") == sorted(ALL) and _there("Other") == []


def test_a_new_name_goes_to_all_of_them(cl):
    got = _photo()
    _approve(cl, _suggest(got["IMG_0001.HEIC"], "Other/Beach.HEIC"))
    assert _there("Other") == sorted(["Beach.HEIC", "Beach.MOV", "Beach.DNG", "Beach-edited.HEIC", "Beach-edited.MOV"])
    assert _whole(cl, got["IMG_0001.HEIC"])


def test_a_taken_name_of_one_of_them_numbers_them_all(cl):
    got = _photo()
    _put("Other/IMG_0001.DNG", "2020-01-01T00:00:00")           # another camera's
    _approve(cl, _suggest(got["IMG_0001.HEIC"], "Other/IMG_0001.HEIC"))
    assert _there("Other") == sorted(["IMG_0001.DNG", *(n.replace("0001", "0001 (2)") for n in ALL)])
    assert _whole(cl, got["IMG_0001.HEIC"])


def test_one_that_cannot_move_is_said(cl, monkeypatch):
    from nasby import organize
    got = _photo(names=("IMG_0001.HEIC", "IMG_0001.DNG"))
    real = organize.move

    def move(conn, src, *a, **k):
        if src.endswith(".DNG"):
            raise organize.MoveError("the disk said no")
        return real(conn, src, *a, **k)
    monkeypatch.setattr(organize, "move", move)
    said = _approve(cl, _suggest(got["IMG_0001.HEIC"], "Other/IMG_0001.HEIC"))
    assert said["errors"] == ["IMG_0001.HEIC was moved, but IMG_0001.DNG, which belongs to it, stayed: the disk said no"]
    assert _there("Other") == ["IMG_0001.HEIC"] and _there("Pics") == ["IMG_0001.DNG"]


def test_in_bulk_the_raw_s_own_suggestion_goes_with_its_photo(cl):
    got = _photo(names=("IMG_0001.HEIC", "IMG_0001.DNG"))
    _put("Other/IMG_0001.HEIC", "2020-01-01T00:00:00")          # so both get a number, the same one
    ids = [_suggest(got["IMG_0001.DNG"], "Other/IMG_0001.DNG"), _suggest(got["IMG_0001.HEIC"], "Other/IMG_0001.HEIC")]
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "ids": ids}).json()
    assert sorted(r["done"]) == sorted(ids) and r["failed"] == [], r
    assert _there("Other") == ["IMG_0001 (2).DNG", "IMG_0001 (2).HEIC", "IMG_0001.HEIC"] and _there("Pics") == []


def test_what_waits_in_review_for_one_of_them_elsewhere_goes_on_waiting(cl):
    got = _photo(names=("IMG_0001.HEIC", "IMG_0001.DNG"))
    raw = _suggest(got["IMG_0001.DNG"], "Raw/IMG_0001.DNG")
    _approve(cl, _suggest(got["IMG_0001.HEIC"], "Other/IMG_0001.HEIC"))
    [s] = _rows("SELECT from_path, to_path, status FROM suggestions WHERE id = %s", raw)
    assert (s["from_path"], s["to_path"], s["status"]) == ("Other/IMG_0001.DNG", "Raw/IMG_0001.DNG", "pending")


def test_an_automation_takes_them_along(cl):
    from nasby import automations, db
    r = cl.post("/api/automations", json={"name": "HEIC", "match": {"field": "name", "pattern": ".heic", "folder": "Pics"}, "actions": {"folder": "Other"}})
    assert r.status_code == 200, r.text
    os.makedirs(os.path.join(__import__("nasby").config.DATA_ROOT, "Other"), exist_ok=True)
    got = _photo(names=("IMG_0001.HEIC", "IMG_0001.DNG", "IMG_0001.MOV"))
    with db.connect() as c:
        automations.next_batch(c)
    assert _there("Pics") == [] and _there("Other") == ["IMG_0001.DNG", "IMG_0001.HEIC", "IMG_0001.MOV"]
    assert _whole(cl, got["IMG_0001.HEIC"], 2)


def test_an_account_takes_along_only_what_it_may_see(cl):
    """An Editor made to hide sensitive pictures. (Review is not for an account that is kept to some folders.)"""
    got = _photo(names=("IMG_0001.HEIC", "IMG_0001.DNG", "IMG_0001.MOV"))
    assert cl.post("/api/accounts", json={"name": "Kit", "password": PW, "level": "editor", "everything": True}).status_code == 200
    kit_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kit")
    assert cl.post(f"/api/items/{got['IMG_0001.DNG']}/sensitive", json={"on": True}).status_code == 200
    assert cl.put(f"/api/accounts/{kit_id}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    sid = _suggest(got["IMG_0001.HEIC"], "Other/IMG_0001.HEIC")
    r = _signin("Kit").post(f"/api/suggestions/{sid}/approve", json={})
    assert r.status_code == 200 and "DNG" not in r.text, r.text
    assert _there("Other") == ["IMG_0001.HEIC", "IMG_0001.MOV"] and _there("Pics") == ["IMG_0001.DNG"]


# ---------------------------------------------------------------- out of the Trash
def test_put_back_keeps_the_raw_with_its_photo_when_the_raws_name_is_taken(cl):
    got = _photo(names=("IMG_0001.HEIC", "IMG_0001.DNG"))
    main = got["IMG_0001.HEIC"]
    assert cl.post("/api/fs/trash", json={"item_ids": [main]}).json()["trashed"] == 1
    _put("Pics/IMG_0001.DNG", "2020-01-01T00:00:00")         # another camera's, arrived meanwhile
    trash = cl.get("/api/trash").json()["items"]
    r = cl.post("/api/trash/restore", json={"paths": [e["path"] for e in trash if e["from"].endswith("HEIC")]})
    assert r.status_code == 200, r.text
    assert _there("Pics") == ["IMG_0001 (2).DNG", "IMG_0001 (2).HEIC", "IMG_0001.DNG"]
    assert [p["id"] for p in cl.get(f"/api/items/{main}").json()["parts"]] == [got["IMG_0001.DNG"]]


# ---------------------------------------------------------------- room on the disk
def test_what_another_account_only_announces_takes_no_room(nas, monkeypatch):  # noqa: F811
    from collections import namedtuple

    from nasby import db, photo_backup
    use = namedtuple("use", "total used free")
    monkeypatch.setattr(photo_backup.shutil, "disk_usage", lambda p: use(0, 0, 4000))
    big = {"photo": ("big.jpg", bytes_(3500, 9))}
    a, = ask(nas.api, photo(big, id="big"))
    assert a["state"] == "send"

    def others(need):
        with db.connect() as c:
            room = photo_backup.Room(c)
            room.take(str(nas.root), need)
    tok = photo_backup.accounts.CURRENT.set({**photo_backup.accounts.OWNER, "id": 4242, "role": "editor"})
    try:
        others(3700)                                            # announced, and nothing sent
        put(nas.api, a["send"], "photo", 0, big["photo"][1])
        try:
            others(3700)
            raise AssertionError("room that's being filled right now was given away")
        except photo_backup.HTTPException as e:
            assert e.status_code == 507
        rows("UPDATE photo_sends SET at = now() - interval '2 hours'")
        others(3700)                                            # stopped sending
    finally:
        photo_backup.accounts.CURRENT.reset(tok)
    b, = ask(nas.api, photo({"photo": ("more.jpg", bytes_(3000, 10))}, id="more"))
    assert b["state"] == "no" and "room" in b["why"]            # its own still counts against itself


# ---------------------------------------------------------------- the sensitive mark
def test_a_raw_backed_up_beside_a_marked_photo_has_the_mark_at_once(nas):  # noqa: F811
    heic = {"photo": LIVE["photo"]}
    out = send(nas.api, heic)
    assert nas.api.post(f"/api/items/{out['items'][0]}/sensitive", json={"on": True}).status_code == 200
    send(nas.api, {**heic, "raw": ("IMG_0001.DNG", bytes_(900, 3)), "motion": LIVE["motion"]})
    assert {r["name"]: r["sensitive"] for r in rows("SELECT name, sensitive FROM items WHERE path LIKE 'Photos/%%'")} == {
        "IMG_0001.HEIC": True, "IMG_0001.DNG": True, "IMG_0001.MOV": True}


def test_a_raw_that_an_upload_or_a_scan_finds_has_the_mark_at_once(cl):
    from nasby import config, db, scanner
    main = _put("Pics/IMG_0001.HEIC", sensitive=True)
    _put("Pics/IMG_0002.HEIC", sensitive=True)
    for name in ("IMG_0001.DNG", "IMG_0002.DNG"):
        open(os.path.join(config.DATA_ROOT, "Pics", name), "wb").write(b"raw")
    with db.connect() as c:
        scanner.index_one(c, "Pics/IMG_0001.DNG")
    assert _rows("SELECT sensitive FROM items WHERE path = 'Pics/IMG_0001.DNG'")[0]["sensitive"] is True and main
    with db.connect() as c:
        scanner.scan(c, "Pics")
    assert _rows("SELECT sensitive FROM items WHERE path = 'Pics/IMG_0002.DNG'")[0]["sensitive"] is True


def test_a_clip_that_a_scan_finds_has_the_mark_at_once_and_a_film_does_not(cl, monkeypatch):
    from nasby import config, db, formats, scanner
    _put("Pics/IMG_0001.HEIC", sensitive=True)
    _put("Pics/Wedding.jpg", sensitive=True)
    for name in ("IMG_0001.MOV", "Wedding.mp4"):
        open(os.path.join(config.DATA_ROOT, "Pics", name), "wb").write(b"video")
    monkeypatch.setattr(formats, "_video_seconds", lambda full, *a, **k: 3.0 if "IMG" in full else 4000.0)
    with db.connect() as c:
        scanner.scan(c, "Pics")
    assert {r["name"]: r["sensitive"] for r in _rows("SELECT name, sensitive FROM items WHERE ext IN ('.mov', '.mp4')")} == {
        "IMG_0001.MOV": True, "Wedding.mp4": None}


# ---------------------------------------------------------------- where a move put it
def test_a_move_says_the_path_a_file_got(cl):
    one, two = _put("Pics/scan.jpg"), _put("Pics/free.jpg")
    _put("Other/scan.jpg")
    r = cl.post("/api/fs/move", json={"item_ids": [one, two], "to": "Other", "places": True}).json()
    assert r == {"moved": 2, "errors": [], "places": {str(one): "Other/scan (2).jpg"}}, json.dumps(r)
