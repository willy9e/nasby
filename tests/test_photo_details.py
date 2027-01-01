"""When and where a photo was taken, and its stars, set by hand (photo_details.py): everything goes by it, it outlasts what the worker
reads and wherever the file goes, and the file itself isn't touched."""
import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from conftest import ROOT, client, reset_db
from test_one_photo import ALL, _photo, _put, _rows
from test_photo_marks import _line, _people
from test_photo_months import _agree, _months, _shot, _signin

CAMERA = {"geo:lat": "35.1", "geo:long": "-78.9", "GPS:GPS Latitude": "35° 6' 0\"", "Rating": 2, "Make": "Canon"}


@pytest.fixture()
def cl():
    reset_db()
    yield client(addons=())
    from nasby import config
    for top in ("Pics", "Other", "Vault", "Docs", "Users", "_to_delete"):
        shutil.rmtree(os.path.join(config.DATA_ROOT, top), ignore_errors=True)


def _set(who, *ids, **change):
    return who.post("/api/photos/details", json={"ids": list(ids), **change})


def _did(who, *ids, **change):
    r = _set(who, *ids, **change)
    assert r.status_code == 200, r.text
    return r.json()


def _undo(who, undo):
    return who.post("/api/photos/details/undo", json={"undo": undo})


def _row(i):
    return _rows("SELECT path, meta, photo_set FROM items WHERE id = %s", i)[0]


def _state():
    return _rows("SELECT id, meta, photo_set FROM items ORDER BY id")


def _taken(i):
    return _rows("SELECT photo_taken(meta, mtime) AS t FROM items WHERE id = %s", i)[0]["t"].isoformat()


def _pins(who):
    return {f["id"]: (f["lat"], f["lon"]) for f in who.get("/api/map/points").json()["files"]}


def _read(monkeypatch, i, meta, done=True):
    """The worker reads this file again, and finds this in it."""
    from nasby import db, extract
    monkeypatch.setattr(extract, "_work", lambda row: {**extract._base("h"), "meta": dict(meta), "done": done})
    _rows("UPDATE items SET status = 'new' WHERE id = %s", i)
    with db.connect() as c:
        assert extract.process_batch(c) == 1
    assert _rows("SELECT status FROM items WHERE id = %s", i)[0]["status"] == "done"


# ---------------------------------------------------------------- what it does
def test_everything_goes_by_what_was_set(cl):
    from nasby import config
    a, b = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA), _shot("Pics/b.jpg", "2025-05-01T10:00:00")
    before = os.stat(os.path.join(config.DATA_ROOT, "Pics/a.jpg"))
    assert cl.get("/api/config").json()["photo_details"] is True
    assert cl.get(f"/api/items/{a}").json()["photo_details"] == {"set": [], "file": {"taken": "2025-06-01T10:00:00", "place": {"lat": 35.1, "lon": -78.9}, "rating": 2}}
    r = _did(cl, a, taken="2019-02-03T04:05", place={"lat": 48.85, "lon": 2.35}, rating=5)
    assert r == {"ok": True, "ids": [a], "undo": [{"id": a, "taken": None, "place": None, "rating": None}]}
    assert _line(cl) == [b, a] and _months(cl) == {"2025-05": 1, "2019-02": 1}
    _agree(cl)
    assert [i["id"] for i in cl.get("/api/search", params={"date_to": "2019-12-31"}).json()["results"]] == [a]
    assert _pins(cl) == {a: (48.85, 2.35)}
    d = cl.get(f"/api/items/{a}").json()
    assert d["photo_details"] == {"set": ["taken", "place", "rating"], "file": {"taken": "2025-06-01T10:00:00", "place": {"lat": 35.1, "lon": -78.9}, "rating": 2}}
    assert d["meta"] == {"exif:DateTimeOriginal": "2019-02-03T04:05:00", "geo:lat": "48.85", "geo:long": "2.35", "Rating": 5, "Make": "Canon"}
    assert "photo_set" not in d and "taken_file" not in d
    after = os.stat(os.path.join(config.DATA_ROOT, "Pics/a.jpg"))
    assert (before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size) and sorted(os.listdir(os.path.join(config.DATA_ROOT, "Pics"))) == ["a.jpg", "b.jpg"]


def test_no_place_no_stars_and_back_to_the_files_own(cl):
    a = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA)
    was = _row(a)
    _did(cl, a, place=False, rating=0)
    assert _row(a)["meta"] == {"exif:DateTimeOriginal": "2025-06-01T10:00:00", "Make": "Canon"} and _pins(cl) == {}      # nor what else said where
    assert cl.get(f"/api/items/{a}").json()["photo_details"]["set"] == ["place", "rating"]
    _did(cl, a, taken="2020-01-01T00:00:00")
    _did(cl, a, place=None)
    assert _row(a)["photo_set"]["set"] == {"taken": "2020-01-01T00:00:00", "rating": 0} and _pins(cl) == {a: (35.1, -78.9)}
    _did(cl, a, taken=None, rating=None)
    assert _row(a) == was


def test_the_set_date_wins_in_every_kind_of_file(cl):
    raw = _shot("Pics/r.dng", meta={"DateTimeOriginal": "2024-01-01T00:00:00"})
    both = _shot("Pics/b.jpg", "2024-01-01T00:00:00", meta={"DateTimeOriginal": "2024-01-02T00:00:00"})
    zeros = _shot("Pics/z.jpg", "0000:00:00 00:00:00")
    none = _shot("Pics/n.jpg")
    unread = _rows("INSERT INTO items (path, name, ext, mtime) VALUES ('Pics/u.jpg', 'u.jpg', '.jpg', now()) RETURNING id")[0]["id"]
    ids = [raw, both, zeros, none, unread]
    _did(cl, *ids, taken="1899-12-31T23:59:59")
    for i in ids:
        assert _taken(i) == "1899-12-31T23:59:59" and "2024" not in json.dumps(_row(i)["meta"])
    assert cl.get(f"/api/items/{none}").json()["photo_details"]["file"]["taken"] == "2026-12-01T09:00:00Z"       # the file's date, as elsewhere
    _did(cl, *ids, taken=None)
    assert [_taken(i) for i in (raw, both, none)] == ["2024-01-01T00:00:00", "2024-01-01T00:00:00", "2026-12-01T09:00:00"]


def test_each_ones_own_time_is_moved(cl):
    a, b = _shot("Pics/a.jpg", "2025-12-31T23:30:00"), _shot("Pics/b.jpg", "2024-02-29 10:00:00.5+02:00")
    nodate, never = _shot("Pics/n.jpg"), _shot("Pics/x.jpg", mtime=None)
    r = _did(cl, a, b, nodate, never, shift=60)
    assert r["ids"] == [a, b, nodate]                                     # nothing says when that last one was
    assert _taken(a) == "2026-01-01T00:30:00" and _taken(b) == "2024-02-29T11:00:00"
    clock = datetime.fromisoformat("2026-12-01T10:00:00+00:00").astimezone().replace(tzinfo=None)
    assert _taken(nodate) == clock.isoformat()
    second = _did(cl, a, shift=-90)
    assert _taken(a) == "2025-12-31T23:00:00" and second["undo"] == [{"id": a, "taken": "2026-01-01T00:30:00"}]
    old = _shot("Pics/old.jpg", "1800-01-01T00:00:00")
    was = _state()
    r = _set(cl, a, old, shift=-1)
    assert r.status_code == 400 and "1800" in r.json()["detail"] and _state() == was       # none of them


def test_what_cant_be_is_refused(cl):
    a, pdf = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA), _shot("Pics/p.pdf")
    was = _state()
    for bad in ({}, {"taken": ""}, {"taken": "2025-02-30T10:00"}, {"taken": "2025-06-01"}, {"taken": "1799-12-31T10:00"}, {"taken": "9999-01-01T10:00"}, {"taken": 5},
                {"taken": "2025-06-01T10:00:00Z"}, {"taken": "2025-06-01T10:00\n"}, {"taken": "٢٠٢٥-06-01T10:00"}, {"taken": None, "shift": 5}, {"shift": 0}, {"shift": True}, {"shift": 1.5},
                {"shift": None}, {"shift": 10 ** 30}, {"place": {}}, {"place": True}, {"place": 0}, {"place": [1, 2]}, {"place": {"lat": 91, "lon": 0}}, {"place": {"lat": 1, "lon": 181}},
                {"place": {"lat": "1", "lon": 2}}, {"place": {"lat": 0, "lon": 0}}, {"place": {"lat": 10 ** 400, "lon": 0}}, {"rating": 6}, {"rating": -1}, {"rating": True}, {"rating": 2.5}, {"rating": "3"},
                {"rating": 3, "place": {"lat": 99, "lon": 0}}):
        r = _set(cl, a, **bad)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str), (bad, r.text)
    for n in ("NaN", "Infinity", "-Infinity"):
        r = cl.post("/api/photos/details", content=f'{{"ids": [{a}], "place": {{"lat": {n}, "lon": 1}}}}', headers={"Content-Type": "application/json"})
        assert r.status_code == 400, n
    assert cl.post("/api/photos/details", json={"ids": ["x"], "rating": 1}).status_code == 400
    assert _state() == was
    assert _did(cl, pdf, 999999, rating=1) == {"ok": True, "ids": [], "undo": []} and _state() == was


# ---------------------------------------------------------------- undo
def test_undo_puts_each_back_as_it_was(cl):
    a, b = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA), _shot("Pics/b.jpg", "2025-05-01T10:00:00")
    _did(cl, a, taken="2001-01-01T01:01:01", place=False)
    was = _state()
    r = _did(cl, a, b, taken="2010-01-01T00:00", place={"lat": 1, "lon": 2}, rating=3)
    assert r["undo"] == [{"id": a, "taken": "2001-01-01T01:01:01", "place": False, "rating": None}, {"id": b, "taken": None, "place": None, "rating": None}]
    now = _state()
    back = _undo(cl, r["undo"])
    assert back.status_code == 200 and back.json()["ids"] == [a, b] and _state() == was
    assert _undo(cl, back.json()["undo"]).status_code == 200 and _state() == now          # and that can be undone too


def test_what_undo_is_sent_isnt_trusted(cl):
    _people(cl)
    a, home, pdf = _shot("Pics/a.jpg", "2025-06-01T10:00:00"), _shot("Users/Ada/h.jpg", "2025-06-01T10:00:00"), _shot("Pics/p.pdf")
    was = _state()
    for bad in (None, {}, "x", [1], [{"taken": None}], [{"id": "x"}], [{"id": a, "taken": "soon"}], [{"id": a, "rating": 9}], [{"id": a, "place": {"lat": 1}}], [{"id": a}] * 50_001):
        assert _undo(cl, bad).status_code == 400
    ed, vi = _signin("Ed"), _signin("Vi")
    assert _undo(ed, [{"id": home, "rating": 1}, {"id": pdf, "rating": 1}, {"id": a}]).json() == {"ok": True, "ids": [], "undo": []}
    assert _undo(vi, [{"id": a, "rating": 1}]).status_code == 403
    assert _undo(cl, [{"id": a, "meta": {"x": 1}, "path": "Docs/x.jpg"}]).json()["ids"] == []
    assert _state() == was


# ---------------------------------------------------------------- it stays
def test_the_worker_reads_it_again(cl, monkeypatch):
    a = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA)
    _did(cl, a, taken="2001-01-01T01:01:01", place=False, rating=4)
    _read(monkeypatch, a, {"exif:DateTimeOriginal": "2025-07-07T07:07:07", "geo:lat": "1.5", "geo:long": "2.5", "gps:altitude": "9", "Rating": 1, "Make": "Nikon"})
    assert _row(a)["meta"] == {"exif:DateTimeOriginal": "2001-01-01T01:01:01", "Rating": 4, "Make": "Nikon"} and _pins(cl) == {}
    assert cl.get(f"/api/items/{a}").json()["photo_details"]["file"] == {"taken": "2025-07-07T07:07:07", "place": {"lat": 1.5, "lon": 2.5}, "rating": 1}
    _did(cl, a, taken=None, place=None, rating=None)                # what the file says now, not what it said then
    assert _row(a)["meta"] == {"exif:DateTimeOriginal": "2025-07-07T07:07:07", "geo:lat": "1.5", "geo:long": "2.5", "gps:altitude": "9", "Rating": 1, "Make": "Nikon"}
    assert _row(a)["photo_set"] is None
    _read(monkeypatch, a, {"Make": "Nikon"})
    assert _row(a)["meta"] == {"Make": "Nikon"}


def test_it_stays_with_the_file(cl):
    """Only its capitals changed, moved, renamed with its folder, in the Trash and back, and each of it undone."""
    a = _put("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA)
    _did(cl, a, taken="2001-01-01T01:01:01", place=False, rating=4)
    was = {k: v for k, v in _row(a).items() if k != "path"}

    def at(path):
        [r] = _rows("SELECT id, path, meta, photo_set FROM items")
        assert r == {"id": a, "path": path, **was}
        assert _months(cl) == {"2001-01": 1}

    def ok(r):
        assert r.status_code == 200 and not r.json().get("errors"), r.text
    ok(cl.post("/api/fs/rename", json={"item_id": a, "name": "A.jpg"}))
    at("Pics/A.jpg")
    ok(cl.post("/api/fs/folder", json={"path": "Pics", "name": "New"}))
    ok(cl.post("/api/fs/move", json={"item_ids": [a], "to": "Pics/New"}))
    at("Pics/New/A.jpg")
    ok(cl.post("/api/fs/rename", json={"path": "Pics/New", "name": "new"}))
    at("Pics/new/A.jpg")
    for how in ("put back", "undo"):
        ok(cl.post("/api/fs/trash", json={"item_ids": [a]}))
        assert _rows("SELECT id FROM items") == [] and _months(cl) == {}
        if how == "put back":
            ok(cl.post("/api/trash/restore", json={"paths": [_rows("SELECT path FROM trash_kept")[0]["path"]]}))
        else:
            ok(cl.post(f"/api/moves/{_rows('SELECT id FROM moves ORDER BY id DESC LIMIT 1')[0]['id']}/undo"))
        at("Pics/new/A.jpg")


def test_a_programs_file_stays_once_somebody_dated_it(cl, monkeypatch):
    """As one does that was marked or tagged: scans would forget it, and what was set with it."""
    from nasby import config, db, scanner
    monkeypatch.setattr(config, "APP_FILES", False)
    full = os.path.join(config.DATA_ROOT, "Pics")
    os.makedirs(full, exist_ok=True)
    for n in ("cache.dump", "said.dump"):
        open(os.path.join(full, n), "wb").write(b"x")
    with db.connect() as c:
        scanner.scan(c)
        c.execute("""UPDATE items SET photo_set = '{"set": {"rating": 4}, "own": {"Rating": null}}', meta = '{"Rating": 4}' WHERE name = 'said.dump'""")
        monkeypatch.setattr(config, "APP_FILES", True)
        scanner.scan(c)
        assert [r["name"] for r in c.execute("SELECT name FROM items WHERE path LIKE 'Pics/%'")] == ["said.dump"]
    i = _rows("SELECT id FROM items WHERE name = 'said.dump'")[0]["id"]
    assert cl.post("/api/fs/trash", json={"item_ids": [i]}).json()["trashed"] == 1
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Pics/said.dump"]}).json()["restored"] == 1
    assert _row(i)["photo_set"]["set"] == {"rating": 4}


# ---------------------------------------------------------------- a photo of several files
@pytest.mark.parametrize("by", ALL)
def test_all_files_of_a_photo_go_along(cl, by):
    got = _photo(meta=CAMERA)
    other = _put("Pics/IMG_0002.HEIC", meta=CAMERA)
    r = _did(cl, got[by], taken="2001-01-01T01:01:01", place=False)
    assert r["ids"] == [got[by]] and {u["id"] for u in r["undo"]} == set(got.values())
    assert {_taken(i) for i in got.values()} == {"2001-01-01T01:01:01"} and list(_pins(cl)) == [other]
    assert _line(cl) == [other, got["IMG_0001.HEIC"]]                          # one photo still
    _agree(cl)
    assert _undo(cl, r["undo"]).status_code == 200
    assert all(x["photo_set"] is None for x in _state()) and _line(cl) == [other, got["IMG_0001.HEIC"]]


def test_a_part_that_comes_later_belongs_to_it_all_the_same(cl, monkeypatch):
    """The camera's own time says which files are of one photo, not the one somebody set. And it gets what was set for the photo."""
    main = _put("Pics/IMG_0001.HEIC", meta=CAMERA)
    _did(cl, main, taken="2001-01-01T01:01:01", place=False)
    day = {"exif:DateTimeOriginal": "2025-06-01T10:00:00", **CAMERA}
    edit, stranger = _put("Pics/IMG_E0001.HEIC", None), _put("Pics/IMG_0001.DNG", None)
    _read(monkeypatch, edit, day)
    _read(monkeypatch, stranger, {**day, "exif:DateTimeOriginal": "2025-06-09T10:00:00"})
    assert _taken(edit) == "2001-01-01T01:01:01" and main not in _pins(cl) and edit not in _pins(cl)
    assert cl.get(f"/api/items/{main}").json()["edit_id"] == edit
    assert _row(stranger)["photo_set"] is None and stranger in _pins(cl)       # another camera's, of the same name


# ---------------------------------------------------------------- who may
def test_who_may_change_it(cl):
    _people(cl)
    a, home = _shot("Pics/a.jpg", "2025-06-01T10:00:00"), _shot("Users/Ada/h.jpg", "2025-06-01T10:00:00")
    docs = _shot("Docs/b.jpg", "2025-06-01T10:00:00")
    assert cl.post("/api/accounts", json={"name": "Pat", "password": "Another-Strong-Pass-88", "level": "editor", "folders": ["Pics"]}).status_code == 200
    ada, ed, vi, kit, pat = (_signin(n) for n in ("Ada", "Ed", "Vi", "Kit", "Pat"))
    for n, who in enumerate((cl, ada, ed)):
        assert _did(who, a, rating=n + 1)["ids"] == [a] and _row(a)["meta"]["Rating"] == n + 1
    was = _state()
    r = _did(ed, home, docs, rating=5)
    assert r["ids"] == [docs] and str(home) not in json.dumps(r)               # somebody's private folder isn't mentioned
    assert _did(pat, a, docs, home, rating=1)["ids"] == [a]                     # kept to one folder
    assert _did(ed, home, rating=5) == {"ok": True, "ids": [], "undo": []}      # as if it weren't there
    for who in (vi, kit):
        r, tags = _set(who, a, rating=5), who.post("/api/items/bulk", json={"ids": [a], "add_tags": ["x"]})
        assert r.status_code == tags.status_code == 403 and r.json() == tags.json()
    assert [x for x in _state() if x["id"] == home] == [x for x in was if x["id"] == home]


def test_what_is_locked_or_sensitive_isnt_there(cl):
    ids = _people(cl)
    a, shut, shy = _shot("Pics/a.jpg", "2025-06-01T10:00:00"), _shot("Vault/s.jpg", "2025-06-01T10:00:00"), _shot("Pics/d.jpg", "2025-06-01T10:00:00", sensitive=True)
    edit = _put("Pics/IMG_E0001.HEIC", sensitive=True)
    main = _put("Pics/IMG_0001.HEIC")
    assert cl.put(f"/api/accounts/{ids['Ed']}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    ed = _signin("Ed")
    r = _did(ed, a, shut, shy, main, rating=3)
    assert r["ids"] == [a, main] and {u["id"] for u in r["undo"]} == {a, main}
    assert _undo(ed, [{"id": shy, "rating": 1}, {"id": shut, "rating": 1}, {"id": edit, "rating": 1}]).json() == {"ok": True, "ids": [], "undo": []}
    assert _row(shy)["photo_set"] is None and _row(edit)["photo_set"] is None
    for who in (cl, _signin("Ada")):
        assert _did(who, shut, shy, rating=3)["ids"] == [shy]


# ---------------------------------------------------------------- at once, and at the same time
def test_it_shows_at_once(cl, monkeypatch):
    """The Map and the months are kept in memory for a while: not past a change somebody made."""
    monkeypatch.setenv("NASBY_MEMO", "1")
    a = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA)
    assert _pins(cl) == {a: (35.1, -78.9)} and _months(cl) == {"2025-06": 1}
    undo = _did(cl, a, place={"lat": 1, "lon": 2}, taken="2001-01-01T01:01")["undo"]
    assert _pins(cl) == {a: (1, 2)} and _months(cl) == {"2001-01": 1}
    _did(cl, a, place=False)
    assert _pins(cl) == {}
    _undo(cl, undo)
    assert _pins(cl) == {a: (35.1, -78.9)} and _months(cl) == {"2025-06": 1}


def test_many_at_the_same_time(cl):
    """Each moves the clock by a minute, in one order and the other: none is refused, and none is lost."""
    ids = [_shot(f"Pics/{i:03}.jpg", "2025-06-01T10:00:00") for i in range(60)]
    with ThreadPoolExecutor(8) as pool:
        assert {r.status_code for r in pool.map(lambda k: _set(cl, *ids[::-1 if k % 2 else 1], shift=1), range(30))} == {200}
    assert {_taken(i) for i in ids} == {"2025-06-01T10:30:00"}


# ---------------------------------------------------------------- the version before
def test_an_older_nasby_reads_it_in_between(cl, monkeypatch):
    """An update that failed goes back: the version before writes what the file says over it, and leaves photo_set as it is."""
    from nasby import db, photo_details
    a, b = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA), _shot("Pics/b.jpg", "2025-05-01T10:00:00", meta=CAMERA)
    _did(cl, a, b, taken="2001-01-01T01:01:01", place=False, rating=5)
    own = {"exif:DateTimeOriginal": "2025-07-07T07:07:07", "geo:lat": "1.5", "geo:long": "2.5"}
    _rows("UPDATE items SET meta = %s WHERE id = %s", json.dumps(own), a)
    untouched = _row(b)
    with db.connect() as c:
        assert photo_details.lay_again(c) == 1 and photo_details.lay_again(c) == 0
    assert _row(a)["meta"] == {"exif:DateTimeOriginal": "2001-01-01T01:01:01", "Rating": 5} and _row(b) == untouched
    _did(cl, a, taken=None, place=None, rating=None)
    assert _row(a)["meta"] == own


def test_the_database_is_changed_once_and_stays_as_it_is(cl):
    from nasby import db
    a = _shot("Pics/a.jpg", "2025-06-01T10:00:00", meta=CAMERA)
    _rows("ALTER TABLE items DROP COLUMN photo_set")                    # as the version before made it
    file = "SELECT pg_relation_filenode('items') AS f"
    was, before = _rows(file), _rows("SELECT meta FROM items")
    db.init()
    assert _rows(file) == was and _rows("SELECT meta FROM items") == before              # not written anew, row by row
    _did(cl, a, rating=5)
    now = _state()
    db.init()
    assert _state() == now and _rows(file) == was
    # What the version before writes, which doesn't name the column
    _rows("INSERT INTO items (path, name, ext) VALUES ('Pics/new.jpg', 'new.jpg', '.jpg')")
    assert _rows("SELECT photo_set FROM items WHERE name = 'new.jpg'")[0]["photo_set"] is None


def test_a_photo_in_the_timeline_says_its_new_day_and_place():
    """A row of the timeline is kept while nothing it shows has changed. It didn't look at the date and place, so a photo that was moved
    to another day of the same month, or to another town, went on saying the old one until the page was loaded again."""
    with open(os.path.join(ROOT, "app", "web", "src", "timeline.ts"), encoding="utf-8") as f:
        kept = re.search(r"const r = b\.rows\[i\]!, sig = (.+);", f.read())[1]
    assert [x for x in ("s.taken", "s.place", "s.favorite", "s.archived", "b.items[r.from - 1]?.taken") if x not in kept] == []
