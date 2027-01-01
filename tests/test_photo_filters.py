"""Photos by rating, camera and lens (routes/photos.py, build_where in routes/common.py, what a file's are called in schema.sql):
the months, the timeline, the search by what's in a picture and the list of what can be chosen say the same."""
import json

import pytest
from test_photo_months import PW, _agree, _month, _months, _shot, _signin, cl          # noqa: F401 (cl is a fixture)

R6 = {"tiff:Make": "Canon", "tiff:Model": "Canon EOS R6", "Exif SubIFD:Lens Model": "RF24-105mm F4 L IS USM"}
PHONE = {"Make": "Apple", "Model": "iPhone 15 Pro"}
EVERY = ("2025-06",)


def _filters(who, **p):
    r = who.get("/api/photos/filters", params=p)
    assert r.status_code == 200, r.text
    return r.json()


def _named(rows):
    return {r["name"]: r["count"] for r in rows}


def _ids(who, **p):
    return sorted(r["id"] for rows in _agree(who, **p).values() for r in rows)


def _shot6(rel, **meta):
    return _shot(rel, "2025-06-01T10:00:00", meta=meta)


def _offers_what_it_lists(who, **p):
    """Every number beside a choice is the number of photos that choosing it lists."""
    got = _filters(who, **p)
    for s, n in got["ratings"].items():
        assert sum(_months(who, **{**p, "rating": int(s)}).values()) == n, ("rating", s, p)
    for key, param in (("cameras", "camera"), ("lenses", "lens")):
        for row in got[key]:
            assert sum(_months(who, **{**p, param: row["name"]}).values()) == row["count"], (param, row, p)
    return got


@pytest.mark.parametrize("meta,camera,lens", [
    (R6, "Canon EOS R6", "RF24-105mm F4 L IS USM"),                                      # the document reader's names
    ({"Make": "Canon", "Model": "EOS R6", "Lens": "RF50mm"}, "Canon EOS R6", "RF50mm"),     # a RAW's
    (PHONE, "Apple iPhone 15 Pro", None),                                                # a video's
    ({"Exif IFD0:Make": "NIKON CORPORATION", "Exif IFD0:Model": "NIKON Z 6", "Lens Model": "Z 24-70"}, "NIKON Z 6", "Z 24-70"),
    ({"tiff:Make": "  SONY \t", "tiff:Model": "ILCE-7M3   \n", "aux:Lens": " FE  35mm "}, "SONY ILCE-7M3", "FE 35mm"),
    ({"Model": "DMC-GH4"}, "DMC-GH4", None),
    ({"Make": "Leica"}, "Leica", None),
    ({"Make": "  ", "tiff:Make": "Fujifilm", "Model": "X100V"}, "Fujifilm X100V", None),
    ({"Model": "Cam,2, mk II,", "Lens": ",,, "}, "Cam, 2, mk II", None),                  # no bare comma: it would part two names
    ({"Make": "M" * 600, "Model": "N" * 600, "Lens": "é" * 5000}, ("M" * 100), "é" * 100),
    ({"Make": 5, "Model": ["a"], "Lens": {"x": 1}}, '5 ["a"]', '{"x": 1}'),
    ({}, None, None),
])
def test_one_name_for_a_camera_and_a_lens(cl, meta, camera, lens):
    from nasby import db
    i = _shot6("Pics/a.jpg", **meta)
    with db.connect() as c:
        r = c.execute("SELECT camera_name(meta) AS c, lens_name(meta) AS l FROM items WHERE id = %s", (i,)).fetchone()
    assert (r["c"], r["l"]) == (camera, lens)
    got = _offers_what_it_lists(cl)
    assert _named(got["cameras"]) == ({camera: 1} if camera else {}) and _named(got["lenses"]) == ({lens: 1} if lens else {})


def test_stars_and_up_and_whatever_else_a_file_says_there(cl):
    ids = {v: _shot6(f"Pics/{n}.jpg", Rating=v) for n, v in enumerate((1, 3, "5", "4.0", " 2 ", 2.5))}
    for n, odd in enumerate(("Rejected", -1, 0, 6, 99, "", "five", "3 stars", True, None, [3], {"a": 1}, "9" * 400, 1e300)):
        _shot6(f"Pics/odd{n}.jpg", Rating=odd)
    assert _filters(cl)["ratings"] == {"1": 6, "2": 5, "3": 3, "4": 2, "5": 1}
    assert _ids(cl, rating=3) == sorted([ids[3], ids["5"], ids["4.0"]])
    assert _ids(cl, rating=0) == _ids(cl) and len(_ids(cl)) == 20
    _offers_what_it_lists(cl)
    for bad in ("6", "-1", "x"):
        for url in ("/api/photos/nas", "/api/photos/nas/months", "/api/photos/filters", "/api/pictures/search?q=a"):
            assert cl.get(url, params={"rating": bad}).status_code == 422, (url, bad)


def test_stars_set_by_hand_count(cl):
    a = _shot6("Pics/a.jpg")
    b = _shot6("Pics/b.jpg", Rating=5)
    assert cl.post("/api/photos/details", json={"ids": [a], "rating": 4}).status_code == 200
    assert cl.post("/api/photos/details", json={"ids": [b], "rating": 0}).status_code == 200
    assert _ids(cl, rating=4) == [a] and _filters(cl)["ratings"]["5"] == 0


def test_months_and_timeline_agree_with_every_combination(cl):
    rows = [("Pics/a.jpg", "2025-06-01T10:00:00", {**R6, "Rating": 5}), ("Pics/b.jpg", "2025-05-01T10:00:00", {**R6, "Rating": 2}),
            ("Pics/c.mov", "2025-05-02T10:00:00", {**PHONE, "Rating": 4, "Length": "0:40"}), ("Pics/Screenshot 1.png", "2025-04-01T10:00:00", {"Rating": 5}),
            ("Pics/Out/d.jpg", "2025-04-02T10:00:00", {**PHONE, "Lens": "wide, back", "Rating": 5}), ("Pics/e.jpg", None, {**PHONE, "Rating": 3}),
            ("Pics/paper.pdf", None, {**R6, "Rating": 5})]
    ids = [_shot(rel, taken, meta=meta, **({"mtime": None} if rel.endswith("e.jpg") else {})) for rel, taken, meta in rows]
    assert cl.post("/api/photos/marks", json={"ids": [ids[0], ids[4]], "favorite": True}).status_code == 200
    assert cl.post("/api/photos/marks", json={"ids": [ids[1]], "archived": True}).status_code == 200
    for base in ({}, {"kind": "photos"}, {"kind": "videos"}, {"favorites": 1}, {"archived": 1}, {"screenshots": 0}, {"exclude": "Pics/Out"}):
        for gear in ({}, {"rating": 3}, {"camera": "Canon EOS R6"}, {"camera": "Canon EOS R6,Apple iPhone 15 Pro", "rating": 4},
                     {"lens": "wide, back"}, {"lens": "RF24-105mm F4 L IS USM", "camera": "Canon EOS R6", "rating": 5}, {"camera": "Nobody's"}):
            _agree(cl, **base, **gear)
        _offers_what_it_lists(cl, **base)
        _offers_what_it_lists(cl, **base, rating=4)
        _offers_what_it_lists(cl, **base, camera="Apple iPhone 15 Pro")
    assert _ids(cl, camera="Apple iPhone 15 Pro", rating=4) == sorted([ids[2], ids[4]])
    assert _months(cl, rating=3)["undated"] == 1
    # A list leaves out its own filter, and the others keep to it. Most first.
    got = _filters(cl, camera="Canon EOS R6")
    assert got["cameras"] == [{"name": "Apple iPhone 15 Pro", "count": 3}, {"name": "Canon EOS R6", "count": 1}]
    assert got["lenses"] == [{"name": "RF24-105mm F4 L IS USM", "count": 1}] and got["ratings"]["1"] == 1
    assert _filters(cl, camera=",,")["ratings"] == _filters(cl)["ratings"] and _ids(cl, camera=",,") == _ids(cl)


def test_no_more_than_fifty_of_each(cl):
    for n in range(53):
        _shot6(f"Pics/{n}.jpg", Model=f"Cam {n:02}", Lens=f"Lens {n:02}")
    _shot6("Pics/x.jpg", Model="Cam 52", Lens="Lens 52")
    got = _filters(cl)
    assert len(got["cameras"]) == len(got["lenses"]) == 50 and got["cameras"][0] == {"name": "Cam 52", "count": 2}


def test_a_photo_of_several_files_is_found_by_any_of_them(cl):
    """An iPhone's photo with its clip, RAW, edit and the edit's clip: one photo, whichever file says it."""
    photo = _shot6("Pics/IMG_1.HEIC", **PHONE)
    _shot6("Pics/IMG_1.MOV", Length="0:02", **PHONE)
    _shot6("Pics/IMG_1.DNG", Make="Apple", Model="iPhone 15 Pro", Lens="tele", Rating=5)
    _shot6("Pics/IMG_E1.HEIC", Rating=3, Lens="edited")
    _shot6("Pics/IMG_E1.MOV", Length="0:02", Model="Clip cam")
    other = _shot6("Pics/other.jpg", Lens="tele", Rating=1)
    assert _ids(cl) == sorted([photo, other])
    assert _ids(cl, rating=5) == [photo] and _ids(cl, lens="tele") == sorted([photo, other]) and _ids(cl, camera="Clip cam") == [photo]
    assert _ids(cl, lens="edited", rating=5, camera="Clip cam") == [photo]           # each by whichever file has it
    assert _ids(cl, camera="Apple iPhone 15 Pro", lens="tele", rating=2) == [photo]
    got = _offers_what_it_lists(cl)
    assert got["ratings"] == {"1": 2, "2": 1, "3": 1, "4": 1, "5": 1}
    assert _named(got["cameras"]) == {"Apple iPhone 15 Pro": 1, "Clip cam": 1} and _named(got["lenses"]) == {"tele": 2, "edited": 1}
    for p in ({"rating": 5}, {"camera": "Clip cam"}, {"lens": "tele"}, {"kind": "photos"}):
        _offers_what_it_lists(cl, **p)
    assert _ids(cl, kind="videos", rating=1) == []          # a photo's clip is no video


def test_the_memory_of_parts_is_not_kept_past_a_change(cl, monkeypatch):
    monkeypatch.setenv("NASBY_MEMO", "1")
    a = _shot6("Pics/IMG_1.HEIC")
    _shot6("Pics/IMG_1.DNG", Rating=2)
    assert _ids(cl, rating=2) == [a]
    assert cl.post("/api/photos/details", json={"ids": [a], "rating": 0}).status_code == 200
    assert _months(cl, rating=2) == {} and _filters(cl)["ratings"]["2"] == 0


def _pictures(cl, monkeypatch, who, q, **p):
    from nasby import config, pictures
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(pictures, "text_vector", lambda q: [1.0] + [0.0] * 511)
    r = who.get("/api/pictures/search", params={"q": q, **p})
    assert r.status_code == 200 and r.json()["on"], r.text
    return sorted(i["id"] for i in r.json()["items"])


def _vectors():
    from nasby import db
    with db.connect() as c:
        c.execute("INSERT INTO image_vectors (item_id, embedding) SELECT id, %s::vector FROM items ON CONFLICT DO NOTHING", (str([1.0] + [0.0] * 511),))


def test_the_search_box_keeps_to_them(cl, monkeypatch):
    a = _shot6("Pics/IMG_1.HEIC", **PHONE)
    _shot6("Pics/IMG_1.DNG", Rating=4, Lens="tele")
    b = _shot6("Pics/b.jpg", **R6)
    _vectors()
    for q in ("beach", ".heic,.jpg"):
        found = lambda **p: _pictures(cl, monkeypatch, cl, q, **p)
        assert found(camera="Canon EOS R6") == [b], q
        assert found(rating=4) == [a], q
        assert found(lens="nothing") == []
    assert _pictures(cl, monkeypatch, cl, ".heic", rating=4, lens="tele") == [a]
    assert a in _pictures(cl, monkeypatch, cl, "beach", rating=4, lens="tele")


def test_names_leak_too(cl, monkeypatch):
    """A camera only a locked, sensitive or unshared photo has is named to nobody who isn't shown it, nor is it confirmed."""
    plain = _shot6("Pics/a.jpg", Model="Common", Lens="common", Rating=1)
    _shot6("Vault/v.jpg", Model="Vault cam", Lens="vault lens", Rating=5)
    _shot6("Pics/nude.jpg", Model="Shy cam", Lens="shy lens", Rating=4)
    _shot6("Users/Ada/own.jpg", Model="Ada cam", Rating=3)
    _shot6("Pics 2/c.jpg", Model="Other cam")
    # a sensitive photo with its RAW: what the RAW says is of the photo, and as hidden
    half = _shot6("Pics/IMG_1.HEIC")
    _shot6("Pics/IMG_1.DNG", Model="Shy raw", Rating=5)
    from nasby import db
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE path IN ('Pics/nude.jpg', 'Pics/IMG_1.DNG', 'Pics/IMG_1.HEIC')")
    for name, more in (("Ada", {"level": "admin"}), ("Ed", {"level": "editor", "everything": True}), ("Kit", {"level": "viewer", "folders": ["Pics"]})):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, **more})
        assert r.status_code == 200, r.text
    ids = {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    for name in ("Ed", "Kit"):
        assert cl.put(f"/api/accounts/{ids[name]}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    _vectors()
    assert {"Shy cam", "Shy raw"} <= set(_named(_filters(cl)["cameras"])) and "Vault cam" not in _named(_filters(cl)["cameras"])
    _offers_what_it_lists(cl)
    ada, ed, kit = _signin("Ada"), _signin("Ed"), _signin("Kit")
    for who, cams in ((ada, {"Common", "Shy cam", "Shy raw", "Ada cam", "Other cam"}), (ed, {"Common", "Other cam"})):
        got = _offers_what_it_lists(who)
        assert set(_named(got["cameras"])) == cams
        assert "Vault" not in json.dumps(got) and "vault" not in json.dumps(got)
        assert _months(who, camera="Vault cam") == _months(who, lens="vault lens") == {}
    for p in ({"camera": "Shy cam"}, {"lens": "shy lens"}, {"camera": "Shy raw"}, {"rating": 2}):
        assert _months(ed, **p) == {} and _month(ed, "2025-06", **p) == [], p
    assert half not in _pictures(cl, monkeypatch, ed, "beach", camera="Shy raw")
    assert kit.get("/api/photos/filters").status_code == 403          # kept to a folder: no Photos
    assert _pictures(cl, monkeypatch, kit, "beach") == [plain]
    for camera in ("Vault cam", "Shy cam", "Shy raw", "Other cam", "Ada cam"):
        assert _pictures(cl, monkeypatch, kit, "beach", camera=camera) == _pictures(cl, monkeypatch, kit, ".jpg,.heic", camera=camera) == [], camera
    from fastapi.testclient import TestClient
    from nasby import api
    assert TestClient(api.app).get("/api/photos/filters").status_code == 401
    assert cl.get("/api/config").json()["photo_filters"] is True


def test_the_indexes_are_the_ones_used(cl):
    from nasby import db
    from nasby.routes.photos import _nas_where
    for wanted, index in (({"camera": ["x"]}, "items_camera_idx"), ({"lens": ["x"]}, "items_lens_idx"), ({"rating": 3}, "items_rating_idx")):
        wanted = {k: v if k == "rating" else ",".join(v) for k, v in wanted.items()}
        with db.connect() as c, c.transaction():
            c.execute("SET LOCAL enable_seqscan = off")
            where, params = _nas_where("", 1, "", wanted=wanted)
            c.execute("SET LOCAL enable_indexscan = off")          # leaves the bitmap, which can't go through another index's order
            plan = str(c.execute(f"EXPLAIN SELECT count(*) FROM items WHERE {where}", params).fetchall())
        assert index in plan, plan


LISBON, SINTRA, PORTO = ("Lisbon", "Lisbon District", "Portugal"), ("Sintra", "Lisbon District", "Portugal"), ("Porto", None, "Portugal")
ZURICH, OTHER_PORTO = ("Zurich", "Zurich", "Switzerland"), ("Porto", "Faro", "Portugal")
FULL = "Lisbon, Lisbon District, Portugal"


def _at(rel, place, taken="2025-06-01T10:00:00", **meta):
    """A file with a position, named as the worker names it."""
    from nasby import db, places
    i = _shot(rel, taken, meta={"geo:lat": "38.7", "geo:long": "-9.1", **meta})
    p = dict(zip(("town", "region", "country"), place))
    p.update(town_ascii=p["town"], region_ascii=p["region"])
    with db.connect() as c:
        c.execute("INSERT INTO photo_places (item_id, lat, lon, town, region, country, town_lat, town_lon, keys) VALUES (%s, '38.7', '-9.1', %s, %s, %s, 1, 2, %s)",
                  (i, *place, places.keys(p)))
    return i


def _offers_places(who, **p):
    got = _offers_what_it_lists(who, **p)
    for row in got["places"]:
        assert sum(_months(who, **{**p, "place": row["value"]}).values()) == row["count"], (row, p)
    return got


def _places(got):
    return [(r["value"], r["count"]) for r in got["places"]]


def test_places_go_with_the_other_filters(cl, monkeypatch):
    a = _at("Pics/a.jpg", LISBON, Rating=5, **R6)
    b = _at("Pics/b.jpg", LISBON, "2025-05-01T10:00:00", Rating=2, **PHONE)
    c = _at("Pics/c.jpg", SINTRA, **PHONE)
    d = _at("Pics/d.jpg", ZURICH, Rating=4, **R6)
    e = _shot6("Pics/e.jpg", Rating=5, **R6)
    got = _offers_places(cl)
    assert got["places"][0] == {"name": "Lisbon, Portugal", "value": FULL, "count": 2}
    assert _places(got)[1:] == [("Sintra, Lisbon District, Portugal", 1), ("Zurich, Zurich, Switzerland", 1)]
    # what the search takes, whole or a country, one or several
    assert _ids(cl, place=FULL) == [a, b] and _ids(cl, place="Portugal") == [a, b, c] and _ids(cl, place="Lisbon,Zurich") == [a, b, d]
    assert _ids(cl, place=FULL, rating=3) == [a] and _ids(cl, place=FULL, camera="Apple iPhone 15 Pro") == [b]
    assert _ids(cl, place="Atlantis") == [] and _ids(cl, place=",,") == _ids(cl) == sorted([a, b, c, d, e])
    for p in ({}, {"rating": 4}, {"camera": "Canon EOS R6"}, {"lens": "RF24-105mm F4 L IS USM"}, {"place": FULL},
              {"place": "Switzerland", "rating": 4}, {"place": "Portugal", "camera": "Apple iPhone 15 Pro"}, {"place": "Atlantis"}):
        _agree(cl, **p)
        _offers_places(cl, **p)
    # its own filter doesn't narrow the list of places, and does the others
    got = _filters(cl, place="Zurich")
    assert len(got["places"]) == 3 and got["cameras"] == [{"name": "Canon EOS R6", "count": 1}] and got["ratings"]["1"] == 1
    assert _places(_filters(cl, camera="Canon EOS R6")) == [(FULL, 1), ("Zurich, Zurich, Switzerland", 1)]
    _vectors()
    assert _pictures(cl, monkeypatch, cl, "beach", place=FULL, rating=3) == [a]
    assert _pictures(cl, monkeypatch, cl, ".jpg", place="Portugal", camera="Apple iPhone 15 Pro") == sorted([b, c])
    assert _pictures(cl, monkeypatch, cl, "Lisbon", rating=5) == sorted([a, e])          # by what it looks like, too
    assert _pictures(cl, monkeypatch, cl, "Lisbon", place="Zurich") == [d]


def test_a_place_with_no_region_is_counted_as_its_found(cl):
    _at("Pics/a.jpg", PORTO)
    _at("Pics/b.jpg", OTHER_PORTO)
    assert _places(_offers_places(cl)) == [("Porto, Portugal", 2), ("Porto, Faro, Portugal", 1)]


def test_no_names_no_places(cl):
    _shot6("Pics/a.jpg", **{"geo:lat": "1", "geo:long": "2"})
    assert _filters(cl)["places"] == []


def test_a_photo_is_found_by_where_any_of_its_files_was_taken(cl):
    photo = _shot6("Pics/IMG_1.HEIC")
    _at("Pics/IMG_1.DNG", LISBON, Rating=3)
    _at("Pics/IMG_1.MOV", ZURICH, Length="0:02")
    twice = _at("Pics/IMG_2.HEIC", LISBON)
    _at("Pics/IMG_2.MOV", LISBON, Length="0:02")
    assert _ids(cl, place="Zurich") == [photo] and _ids(cl, place=FULL) == sorted([photo, twice])
    assert _ids(cl, place="Zurich", rating=3) == [photo]
    assert _places(_offers_places(cl)) == [(FULL, 2), ("Zurich, Zurich, Switzerland", 1)]
    _offers_places(cl, rating=3)
    _offers_places(cl, place="Zurich")


def test_the_only_photo_from_a_place_is_named_to_nobody_who_may_not_see_it(cl, monkeypatch):
    _at("Pics/a.jpg", SINTRA)
    _at("Vault/v.jpg", ZURICH)
    _at("Pics/nude.jpg", LISBON)
    _at("Users/Ada/own.jpg", PORTO)
    from nasby import db
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE path = 'Pics/nude.jpg'")
    for name, more in (("Ed", {"level": "editor", "everything": True}), ("Kit", {"level": "viewer", "folders": ["Pics"]})):
        assert cl.post("/api/accounts", json={"name": name, "password": PW, **more}).status_code == 200
    ids = {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    for name in ids:
        if name in ("Ed", "Kit"):
            assert cl.put(f"/api/accounts/{ids[name]}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    _vectors()
    assert {r["name"] for r in _offers_places(cl)["places"]} == {"Sintra, Portugal", "Lisbon, Portugal", "Porto, Portugal"}
    ed = _signin("Ed")
    got = _offers_places(ed)
    assert [r["name"] for r in got["places"]] == ["Sintra, Portugal"]
    for hidden in ("Lisbon", "Zurich", "Porto", "Switzerland"):
        assert _months(ed, place=hidden) == {} and _filters(ed, place=hidden)["ratings"]["1"] == 0
        assert _month(ed, "2025-06", place=hidden) == []
    kit = _signin("Kit")
    for q in ("Zurich", "Porto", "Lisbon"):
        assert _pictures(cl, monkeypatch, kit, ".jpg", place=q) == []
        monkeypatch.setattr("nasby.config.PICTURE_SEARCH", False)
        assert kit.get("/api/pictures/search", params={"q": q}).json() == {"on": False, "items": []}
