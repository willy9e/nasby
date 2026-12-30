"""Photos by month: the counts a page of them is laid out by, and a month's photos by position (routes/photos.py). The two say
the same for every account, and a photo stands under the day it was taken in albums, People and search too."""
import json
import os
import shutil

import pytest
from conftest import SEARCHES, TEST_PASSWORD, client, reset_db

PW = "Another-Strong-Pass-88"
COPIED = "2026-12-01T09:00:00+00:00"        # the date of every file here: the day it was copied to the NAS


@pytest.fixture()
def cl():
    reset_db()
    yield client(addons=())
    from nasby import config
    for top in ("Pics", "Pics 2", "Vault", "Users"):
        shutil.rmtree(os.path.join(config.DATA_ROOT, top), ignore_errors=True)


def _shot(rel, taken=None, mtime=COPIED, **more):
    from nasby import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(b"x")
    meta = {"exif:DateTimeOriginal": taken, **more.pop("meta", {})} if taken else more.pop("meta", {})
    row = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": 1, "mtime": mtime, "meta": json.dumps(meta), **more}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))}) RETURNING id", list(row.values())).fetchone()["id"]


def _months(who, **p):
    return {m["month"]: m["n"] for m in who.get("/api/photos/nas/months", params=p).json()["months"]}


def _month(who, month, **p):
    out, after = [], ""
    while after is not None:
        r = who.get("/api/photos/nas", params={**p, "month": month, "after": after}).json()
        assert r["next"] is None
        out += r["items"]
        after = r["after"]
    return out


def _agree(who, **p):
    """Each month brings as many as its count says, all of its own month, and all of them are the timeline, in its order."""
    months = _months(who, **p)
    got = {m: _month(who, m, **p) for m in months}
    assert {m: len(rows) for m, rows in got.items()} == months
    assert all(m == "undated" or r["taken"].startswith(m) for m, rows in got.items() for r in rows)
    line, page = [], 1
    while page:
        r = who.get("/api/photos/nas", params={**p, "page": page}).json()
        line, page = line + r["items"], r["next"]
    assert [r["id"] for rows in got.values() for r in rows] == [r["id"] for r in line]
    assert len({r["id"] for r in line}) == len(line)
    return got


def _signin(name, pw=PW):
    from fastapi.testclient import TestClient
    from nasby import api
    c = TestClient(api.app)
    assert c.post("/api/login", json={"name": name, "password": pw}).status_code == 200
    return c


def test_months_and_the_timeline_say_the_same(cl):
    _shot("Pics/a.jpg", "2025-06-01T10:00:00")
    _shot("Pics/b.jpg", "2025-06-30T23:59:59")
    _shot("Pics/c.mov", "2025-05-01T00:00:00", meta={"Length": "0:34"})
    _shot("Pics/IMG_1.HEIC", "2024-02-29T10:00:00")
    _shot("Pics/IMG_1.MOV", meta={"Length": "0:03"})                       # its motion, dated by the copy: not one of December's
    _shot("Pics/Screenshot 1.png", "2025-05-02T10:00:00")
    _shot("Pics/Out/d.jpg", "2025-04-02T10:00:00")
    _shot("Pics/paper.pdf")
    assert _months(cl) == {"2025-06": 2, "2025-05": 2, "2025-04": 1, "2024-02": 1}
    assert list(_months(cl)) == ["2025-06", "2025-05", "2025-04", "2024-02"]
    _agree(cl)
    assert _months(cl, kind="videos") == {"2025-05": 1} and _agree(cl, kind="videos")["2025-05"][0]["length"] == "0:34"
    assert _months(cl, kind="photos", screenshots=0, exclude="Pics/Out") == {"2025-06": 2, "2024-02": 1}
    _agree(cl, kind="photos", screenshots=0, exclude="Pics/Out")


def test_a_date_that_cant_be_goes_by_the_files_own(cl):
    """A clock that was never set, a 30th of February, words: the file's date, and the page is there. No date at all: at the end."""
    for i, bad in enumerate(("0000:00:00 00:00:00", "2024-02-30T10:00:00", "2023-02-29T10:00:00", "0001-01-01T00:00:00", "yesterday", "2024-05-01T25:00:00")):
        _shot(f"Pics/{i}.jpg", bad)
    _shot("Pics/old.jpg", "1904-01-01T00:00:00")
    _shot("Pics/none.jpg", mtime=None)
    _shot("Pics/none 2.jpg", mtime=None)
    assert _months(cl) == {"2026-12": 6, "1904-01": 1, "undated": 2}
    _agree(cl)


def test_a_big_month_is_read_on_without_twice_or_missing(cl, monkeypatch):
    """Many of the same second, and files that come and go between two reads: what was there all along is there once."""
    from nasby import db
    from nasby.routes import photos
    monkeypatch.setattr(photos, "IN_A_MONTH", 7)
    ids = [_shot(f"Pics/{i:02}.jpg", "2025-06-01T10:00:00" if i < 25 else f"2025-06-{i - 20:02}T10:00:00.5") for i in range(40)]
    for i in range(30):
        _shot(f"Pics/L{i:02}.HEIC", "2025-05-01T10:00:00")
        _shot(f"Pics/L{i:02}.MOV", "2025-06-01T10:00:00", meta={"Length": "0:02"})
    assert _months(cl) == {"2025-06": 40, "2025-05": 30}
    _agree(cl)
    first = cl.get("/api/photos/nas?month=2025-06").json()
    _shot("Pics/new.jpg", "2025-06-30T10:00:00")
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id = %s", (first["items"][-1]["id"],))
    rest, after = [], first["after"]
    while after:
        r = cl.get("/api/photos/nas", params={"month": "2025-06", "after": after}).json()
        rest, after = rest + r["items"], r["after"]
    got = [r["id"] for r in first["items"] + rest]
    assert sorted(got) == sorted(ids) and len(set(got)) == len(got)


@pytest.mark.parametrize("ask", ["month=2025-13", "month=2025", "month=x'", "month=2025-06&after=x", "month=2025-06&after=-~4", "month=undated&after=2025-06-01T10:00:00~4",
                                 "month=2025-06&after=2025-02-31T10:00:00~4"])
def test_a_month_or_a_place_that_isnt_one_is_refused(cl, ask):
    assert cl.get("/api/photos/nas?" + ask).status_code in (400, 422)


def test_the_first_and_the_last_month_there_can_be(cl):
    _shot("Pics/a.jpg", "9999-12-31T23:59:59")
    _shot("Pics/b.jpg", "1000-01-01T00:00:00")
    assert _months(cl) == {"9999-12": 1, "1000-01": 1}
    _agree(cl)


def test_each_account_is_counted_only_what_it_sees(cl):
    """A count tells of a photo as much as its picture does. A locked folder and
    sensitive photos are in nobody's month who isn't shown them."""
    _shot("Pics/a.jpg", "2025-06-01T10:00:00")
    _shot("Pics/nude.jpg", "2025-05-01T10:00:00", sensitive=True)
    _shot("Pics 2/c.jpg", "2025-04-01T10:00:00")
    _shot("Users/Ada/own.jpg", "2025-02-01T10:00:00")
    _shot("Vault/v.jpg", "2025-03-01T10:00:00")
    _shot("Vault/IMG_9.MOV", "2025-03-01T10:00:00", meta={"Length": "0:02"})
    for name, more in (("Ada", {"level": "admin"}), ("Ed", {"level": "editor", "everything": True}), ("Kit", {"level": "viewer", "folders": ["Pics"]})):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, **more})
        assert r.status_code == 200, r.text
    ids = {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    everything = {"2025-06": 1, "2025-05": 1, "2025-04": 1}
    for name in ("Ada", "Ed"):
        who = _signin(name)
        # An Admin sees the home folders too, an Editor not another person's; nobody but the owner the locked one
        assert _months(who) == ({**everything, "2025-02": 1} if name == "Ada" else everything), name
        _agree(who)
    kit = _signin("Kit")                    # kept to a folder: it has no Photos, and so no counts either
    assert kit.get("/api/photos/nas/months").status_code == kit.get("/api/photos/nas?month=2025-06").status_code == 403
    assert kit.get("/api/photos/timeline/months").status_code == 403
    assert cl.put(f"/api/accounts/{ids['Ed']}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    ed = _signin("Ed")
    assert _months(ed) == {"2025-06": 1, "2025-04": 1} and _month(ed, "2025-05") == []
    _agree(ed)
    assert client().get("/api/photos/nas/months").status_code == 200
    from fastapi.testclient import TestClient
    from nasby import api
    for url in ("/api/photos/nas/months", "/api/photos/timeline/months", "/api/photos/nas?month=2025-06"):
        assert TestClient(api.app).get(url).status_code == 401


def test_a_shape_is_the_one_its_shown_in(cl):
    _shot("Pics/a.jpg", "2025-06-04T10:00:00", meta={"tiff:ImageWidth": "4032", "tiff:ImageLength": "3024", "tiff:Orientation": "1"})
    _shot("Pics/b.jpg", "2025-06-03T10:00:00", meta={"tiff:ImageWidth": "4032", "tiff:ImageLength": "3024", "tiff:Orientation": "6"})
    _shot("Pics/c.mp4", "2025-06-02T10:00:00", meta={"Resolution": "1080×1920 (HD)", "Length": "1:02"})
    _shot("Pics/d.jpg", "2025-06-01T10:00:00", meta={"tiff:ImageWidth": "0", "tiff:ImageLength": "wide"})
    assert [(p["ratio"], p["length"]) for p in _month(cl, "2025-06")] == [(1.333, None), (0.75, None), (0.562, "1:02"), (None, None)]


def test_a_files_own_date_says_that_its_a_moment_and_a_cameras_doesnt(cl):
    """A screenshot has no camera's date. Its file's was told like one, without a zone, and shown hours off."""
    shot = _shot("Pics/camera.jpg", "2026-12-30 18:48:08")
    plain = _shot("Pics/chat.jpg", mtime="2026-12-30T18:48:08-05:00")
    want = {shot: "2026-12-30T18:48:08", plain: "2026-12-30T23:48:08Z"}
    assert {i["id"]: i["taken"] for i in _month(cl, "2026-12")} == want
    aid = cl.post("/api/albums", json={"name": "Both", "items": [shot, plain]}).json()["id"]
    got = cl.get(f"/api/albums/{aid}").json()["items"]
    assert {i["id"]: i["taken"] for i in got} == want and [i["id"] for i in got] == [plain, shot]


def test_albums_people_and_search_go_by_the_day_it_was_taken(cl):
    """Copied to the NAS in one go, all photos have that day as their file's date. A paper goes by its own date still."""
    old = _shot("Pics/old.jpg", "2019-07-01T10:00:00", mtime="2026-12-03T09:00:00+00:00")
    new = _shot("Pics/new.jpg", "2025-06-01T10:00:00")
    paper = _shot("Pics/paper.pdf", mtime="2019-07-02T10:00:00+00:00")
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [old, new, paper]}).json()["id"]
    assert [i["id"] for i in cl.get(f"/api/albums/{aid}").json()["items"]] == [new, paper, old]
    smart = cl.post("/api/albums", json={"name": "All", "smart": {"folder": "Pics", "kind": "image"}}).json()["id"]
    got = cl.get(f"/api/albums/{smart}").json()["items"]
    assert [(i["id"], i["taken"][:10]) for i in got] == [(new, "2025-06-01"), (old, "2019-07-01")]
    from nasby import db
    with db.connect() as c:
        pid = c.execute("INSERT INTO people (name) VALUES ('Ann') RETURNING id").fetchone()["id"]
        for i in (old, new):
            c.execute("INSERT INTO faces (item_id, person_id, box, embedding) VALUES (%s, %s, '{0,0,1,1}', array_fill(0.1, ARRAY[(SELECT atttypmod FROM pg_attribute WHERE attrelid = 'faces'::regclass AND attname = 'embedding')])::vector)", (i, pid))
    assert [p["id"] for p in cl.get(f"/api/people/{pid}").json()["photos"]] == [new, old]
    found = lambda **p: {r["id"] for r in cl.get("/api/search", params=p).json()["results"]}
    assert found(date_from="2019-01-01", date_to="2019-12-31") == {old, paper}
    assert found(date_from="2025-06-01", date_to="2025-06-01") == {new} and found(date_from="2026-01-01") == set()
    assert {y["v"]: y["n"] for y in cl.get("/api/facets").json()["year"]} == {2025: 1, 2019: 2}
    assert {y["v"]: y["n"] for y in cl.get("/api/facets?q=paper").json()["year"]} == {2019: 1}
    years = lambda q: {y["v"]: y["n"] for y in cl.get("/api/facets?" + q).json()["year"]}
    assert years("date_from=2019-07-02&date_to=2025-05-31") == {2019: 1} and years("date_to=2019-07-01") == {2019: 1}
    assert years("date_from=2019-07-01&kind=image") == {2025: 1, 2019: 1} and years("kind=pdf") == {2019: 1} and years("date_from=2026-01-01") == {}


def test_the_index_by_date_is_the_one_used(cl):
    """The timeline sorted the whole library for each page. Without this index in use, it does so again and only a big NAS shows it."""
    from nasby import db
    from nasby.routes.photos import _nas_where, _taken_sql
    with db.connect() as c, c.transaction():
        c.execute("SET LOCAL enable_seqscan = off")
        c.execute("SET LOCAL enable_bitmapscan = off")
        where, params = _nas_where("", 1, "")
        plan = str(c.execute(f"EXPLAIN SELECT id FROM items WHERE {where} ORDER BY {_taken_sql()} DESC NULLS LAST, id DESC LIMIT 120", params).fetchall())
    assert "items_taken_idx" in plan and "Sort" not in plan


def test_immichs_months_and_a_month_of_it(cl, monkeypatch):
    import conftest
    from nasby.connectors import immich
    monkeypatch.setattr(immich, "_months", {})
    get = lambda q="": cl.get("/api/photos/timeline/months" + q).json()
    both = [{"month": "2025-06", "n": 1}, {"month": "2025-05", "n": 1}]
    assert get() == {"enabled": True, "months": both}
    assert get("?kind=videos")["months"] == both[1:] and get("?kind=photos")["months"] == both[:1]
    r = cl.get("/api/photos/timeline?month=2025-06").json()
    assert [p["id"] for p in r["items"]] == [conftest.PIC] and r["after"] is None and r["items"][0]["ratio"] == 1.333
    asked = SEARCHES[-1]
    assert asked["takenAfter"] == "2025-05-31T00:00:00.000Z" and asked["takenBefore"] == "2025-07-02T00:00:00.000Z"
    monkeypatch.setattr(immich, "_months", {})
    monkeypatch.setattr(conftest, "IMMICH_OLD", True)              # one that wants to be told how long a bucket is
    assert get()["months"] == both
    monkeypatch.setattr(immich, "_months", {})
    monkeypatch.setattr(immich.config, "IMMICH_URL", "http://127.0.0.1:9")
    assert get()["months"] == [] and "Couldn't reach Immich" in get()["error"]


def test_immichs_months_leave_out_what_this_account_isnt_shown(cl, monkeypatch):
    import conftest
    from nasby import db
    from nasby.connectors import immich
    monkeypatch.setattr(immich, "_months", {})
    monkeypatch.setattr(immich, "_where", {})
    monkeypatch.setattr(immich, "asset", lambda i: {"id": i, "taken": "2025-06-01T10:00:00", "type": "IMAGE"})
    with db.connect() as c:
        c.execute("INSERT INTO immich_sensitive (asset_id, sensitive) VALUES (%s, true)", (conftest.PIC,))
    assert len(cl.get("/api/photos/timeline/months").json()["months"]) == 2
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert cl.get("/api/photos/timeline/months").json()["months"] == [{"month": "2025-05", "n": 1}]


def test_a_backup_with_the_index_by_date_can_be_put_back(cl):
    """pg_restore looks in no schema by itself: a function that names another one without its own isn't found then, and the
    index would be missing from every restored NAS."""
    from nasby import db
    _shot("Pics/a.jpg", "2025-06-01T10:00:00")
    with db.connect() as c, c.transaction():
        c.execute("SET LOCAL search_path = ''")
        c.execute("DROP INDEX public.items_taken_idx")
        c.execute("CREATE INDEX items_taken_idx ON public.items (public.photo_taken(meta, mtime) DESC NULLS LAST, id DESC) WHERE kind IN ('image', 'video')")
