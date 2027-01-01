"""Place names for photos with a position (places.py): looked up on the NAS, in files that are made up here."""
import io
import json
import shutil
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import client, reset_db
from test_photo_months import PW, _shot, _signin


def _city(name, lat, lon, country="PT", admin="14", pop=1000, code="PPL", ascii_="", other=""):
    return "\t".join(["1", name, ascii_ or name, other, str(lat), str(lon), "P", code, country, "", admin, "", "", "", str(pop), "", "5", "Europe/Lisbon", "2026-01-01"])


CITIES = [
    _city("Lisbon", 38.7167, -9.1333, pop=517802, code="PPLC"),
    _city("Alvalade", 38.7500, -9.1440, pop=9000),                          # a district in all but name
    _city("Alfama", 38.7120, -9.1300, pop=30000, code="PPLX"),              # a part of a town
    _city("Almada", 38.6790, -9.1570, pop=100000),                          # a town of its own, across the water
    _city("Zürich", 47.3667, 8.5500, "CH", "ZH", 341730, ascii_="Zurich"),
    _city("West", -16.5, 179.98, "FJ", "01"),
    _city("East", -16.5, -179.70, "FJ", "01"),
    _city("Polar", 89.9, 0.0, "GL", "01"),
]
ADMIN = ["PT.14\tLisbon District\tLisbon District\t1", "CH.ZH\tZurich\tZurich\t2", "FJ.01\tNorthern\tNorthern\t3", "GL.01\tAvannaata\tAvannaata\t4"]
COUNTRIES = ["#ISO\tISO3\tnum\tfips\tCountry", "PT\tPRT\t620\tPO\tPortugal", "CH\tCHE\t756\tSZ\tSwitzerland", "FJ\tFJI\t242\tFJ\tFiji", "GL\tGRL\t304\tGL\tGreenland"]


def _files(cities=CITIES) -> dict[str, bytes]:
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("cities500.txt", "".join(c + "\n" for c in cities))
    return {"cities500.zip": z.getvalue(), "admin1CodesASCII.txt": "".join(x + "\n" for x in ADMIN).encode(),
            "countryInfo.txt": "".join(x + "\n" for x in COUNTRIES).encode()}


@pytest.fixture()
def server(monkeypatch):
    """GeoNames, made up: `served` is what it hands out, `cut` the names of which only half arrives."""
    from nasby import places
    served, cut = _files(), set()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = served.get(self.path.lstrip("/"))
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:len(body) // 2] if self.path.lstrip("/") in cut else body)

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(places, "BASE", f"http://127.0.0.1:{s.server_address[1]}/")
    yield served, cut
    s.shutdown()


@pytest.fixture()
def cl(monkeypatch, tmp_path):
    reset_db()
    from nasby import config, places
    monkeypatch.setattr(places, "folder", lambda: tmp_path / "places")
    monkeypatch.setattr(places, "_index", None)
    monkeypatch.setattr(config, "PLACE_NAMES", False)
    yield client(addons=())
    for top in ("Pics", "Vault", "Mine"):
        shutil.rmtree(f"{config.DATA_ROOT}/{top}", ignore_errors=True)


def _on():
    from nasby import config
    config.PLACE_NAMES = True


def _run():
    """The worker's turn, until nothing is left: also through the download, which goes on beside it."""
    from nasby import db, places
    conn = db.reconnect()
    try:
        places.name_batch(conn)
        if places._thread:
            places._thread.join(30)
        while places.name_batch(conn):
            pass
    finally:
        conn.close()


def _at(rel, lat, lon, **more):
    return _shot(rel, "2025-06-01T10:00:00", meta={"geo:lat": str(lat), "geo:long": str(lon)}, **more)


def _sql(sql, *p):
    from nasby import db
    with db.connect() as c:
        cur = c.execute(sql, p or None)
        return cur.fetchall() if cur.description else []


def _found(who, q, **p):
    return sorted(r["name"] for r in who.get("/api/search", params={"q": q, "mode": "keyword", **p}).json()["results"])


def _places(who):
    return {p["name"]: p["n"] for p in who.get("/api/places").json()}


def test_the_nearest_town(server, cl, tmp_path):
    from nasby import places
    places.download()
    ix = places.Index(places.index_file())
    town = lambda a, b: (ix.find(a, b) or {}).get("town")
    assert town(38.7169, -9.1399) == "Lisbon"
    assert town(38.7510, -9.1440) == "Lisbon"           # beside the district's own point: the city names it
    assert town(38.7120, -9.1300) == "Lisbon"           # and a part of a town never does
    assert town(38.6800, -9.1570) == "Almada"           # a real town next door keeps its name
    assert town(-16.5, -179.99) == "West"               # across the 180° line, which is nearer than what's on this side
    assert town(-16.5, 179.75) == "West" and town(-16.5, -179.75) == "East"
    assert town(89.95, 170.0) == "Polar"                # over the pole, where longitudes say little
    assert town(35.0, -40.0) is None                    # far out at sea
    assert town(38.7, -10.2) is None                    # some 90 km off Lisbon
    assert ix.find(47.37, 8.54) == {"town": "Zürich", "town_ascii": "Zurich", "region": "Zurich", "region_ascii": "Zurich", "country": "Switzerland",
                                    "lat": 47.3667, "lon": 8.55}
    assert not (places.folder() / "download").exists()  # what was downloaded is gone: the index is all that's kept


@pytest.mark.parametrize("how", ["cut off on the way", "a zip that's broken", "a text cut mid-line", "not the format"])
def test_a_damaged_download_is_never_used(server, cl, how):
    from nasby import places
    served, cut = server
    if how == "cut off on the way":
        cut.add("countryInfo.txt")
    elif how == "a zip that's broken":
        served["cities500.zip"] = served["cities500.zip"][:-40]
    elif how == "a text cut mid-line":
        served["admin1CodesASCII.txt"] = served["admin1CodesASCII.txt"][:-7]
    else:
        served.update(_files(["<html>Sorry, we're down</html>"]))
    _at("Pics/a.jpg", 38.7169, -9.1399)
    assert cl.post("/api/places/setup").status_code == 200
    _run()
    st = cl.get("/api/places/setup").json()
    assert st["on"] and not st["ready"] and not st["downloading"] and "Couldn't get the place names" in st["error"]
    assert not places.ready() and not list(places.folder().rglob("*.part"))
    # Not asked again at once, and Turn on again asks at once
    served.update(_files())
    cut.clear()
    _run()
    assert not places.ready()
    cl.post("/api/places/setup")
    _run()
    st = cl.get("/api/places/setup").json()
    assert st["ready"] and st["error"] is None and st["left"] == 0 and places.ready()


def test_offline_says_so(cl, monkeypatch):
    from nasby import places
    monkeypatch.setattr(places, "BASE", "http://127.0.0.1:1/")
    cl.post("/api/places/setup")
    _run()
    assert "can't be reached" in cl.get("/api/places/setup").json()["error"]


def test_without_the_files_or_turned_off_all_is_as_before(server, cl):
    from nasby import places
    iid = _at("Pics/a.jpg", 38.7169, -9.1399)
    _run()                                              # off: nothing is fetched
    assert not places.ready() and not cl.get("/api/places/setup").json()["on"]
    assert _found(cl, "Lisbon") == [] and _places(cl) == {}
    assert cl.get("/api/items/%s" % iid).json()["place"] is None
    assert cl.get("/api/photos/nas").json()["items"][0]["place"] is None
    assert cl.get("/api/pictures/search", params={"q": "Lisbon"}).json() == {"on": False, "items": []}


def test_a_name_goes_with_its_position(server, cl):
    iid = _at("Pics/a.jpg", 38.7169, -9.1399)
    cl.post("/api/places/setup")
    _run()
    assert cl.get(f"/api/items/{iid}").json()["place"] == "Lisbon, Portugal"
    assert _found(cl, "Lisbon") == ["a.jpg"]
    # Another position, set by hand or read again: the old name neither shows nor finds, even before the worker has looked
    _sql("UPDATE items SET meta = meta || %s::jsonb WHERE id = %s", json.dumps({"geo:lat": "47.37", "geo:long": "8.54"}), iid)
    assert cl.get(f"/api/items/{iid}").json()["place"] is None and _found(cl, "Lisbon") == [] and _places(cl) == {}
    _run()
    assert cl.get(f"/api/items/{iid}").json()["place"] == "Zürich, Switzerland" and _found(cl, "Zurich") == ["a.jpg"]
    # A re-read that finds the same keeps it; far from everything there's none, and it isn't looked up over and over
    _sql("UPDATE items SET meta = meta || %s::jsonb WHERE id = %s", json.dumps({"geo:lat": "35.0", "geo:long": "-40.0"}), iid)
    _run()
    assert cl.get(f"/api/items/{iid}").json()["place"] is None and cl.get("/api/places/setup").json()["left"] == 0
    # No fix (0,0), no number: no place, and no endless round
    _at("Pics/zero.jpg", 0, 0)
    _at("Pics/odd.jpg", "north", "west")
    _run()
    assert cl.get("/api/places/setup").json()["left"] == 0


def test_search_by_town_region_and_country(server, cl):
    _at("Pics/a.jpg", 38.7169, -9.1399)
    _at("Pics/b.mov", 38.7169, -9.1399)
    _at("Pics/c.jpg", 47.37, 8.54)
    _shot("Pics/nowhere.jpg")
    cl.post("/api/places/setup")
    _run()
    both = ["a.jpg", "b.mov"]
    for q in ("Lisbon", "lisbon", "Lisbon, Portugal", "lisbon district", "Portugal"):
        assert _found(cl, q, exact="1") == both, q
    assert _found(cl, "Zürich") == _found(cl, "zurich") == _found(cl, "Switzerland") == ["c.jpg"]
    # Not by what only resembles it
    for q in ("Lisbo", "Lisbons", "Portuguese", "District"):
        assert _found(cl, q, exact="1") == [], q
    assert cl.get("/api/search", params={"q": "Portugal"}).json()["total"] == 2
    assert sum(k["n"] for k in cl.get("/api/facets", params={"q": "Portugal"}).json()["kind"]) == 2
    # The filter, which also takes the list's own value
    assert _found(cl, "", place="Switzerland") == ["c.jpg"]
    value = next(p["value"] for p in cl.get("/api/places").json() if p["town"] == "Lisbon")
    assert value == "Lisbon, Lisbon District, Portugal" and _found(cl, "", place=value) == both
    assert _places(cl) == {"Lisbon, Portugal": 2, "Zürich, Switzerland": 1}
    # Photos' search box, with no model for what's in pictures
    r = cl.get("/api/pictures/search", params={"q": "Lisbon"}).json()
    assert r["on"] and sorted((i["name"], i["place"]) for i in r["items"]) == [(n, "Lisbon, Portugal") for n in both]
    assert [i["name"] for i in cl.get("/api/pictures/search", params={"q": "Lisbon", "kind": "videos"}).json()["items"]] == ["b.mov"]
    assert {i["place"] for i in cl.get("/api/photos/nas").json()["items"]} == {"Lisbon, Portugal", "Zürich, Switzerland", None}


def test_a_photos_parts_are_one(server, cl):
    _at("Pics/IMG_1.HEIC", 38.7169, -9.1399)
    _at("Pics/IMG_1.MOV", 38.7169, -9.1399)
    _at("Pics/IMG_1.DNG", 38.7169, -9.1399)
    cl.post("/api/places/setup")
    _run()
    assert _places(cl) == {"Lisbon, Portugal": 1}
    assert [i["name"] for i in cl.get("/api/pictures/search", params={"q": "Lisbon"}).json()["items"]] == ["IMG_1.HEIC"]


def test_nobody_finds_what_they_may_not_see(server, cl):
    for rel, lat, lon, more in (("Pics/shared.jpg", 38.7169, -9.1399, {}), ("Pics/nude.jpg", 47.37, 8.54, {"sensitive": True}),
                                ("Mine/own.jpg", -16.5, 179.98, {}), ("Vault/locked.jpg", 89.9, 0.0, {}),
                                ("_to_delete/gone.jpg", 38.679, -9.157, {})):
        _at(rel, lat, lon, **more)
    cl.post("/api/places/setup")
    _run()
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    for name, more in (("ed", {"level": "editor", "everything": True}), ("kid", {"level": "viewer", "folders": ["Mine"]})):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, **more})
        assert r.status_code == 200, r.text
    ed, kid = _signin("ed"), _signin("kid")
    everything = {"Lisbon, Portugal": 1, "Zürich, Switzerland": 1, "West, Fiji": 1}
    assert _places(cl) == everything and _places(ed) == everything
    assert _places(kid) == {"West, Fiji": 1}
    assert _found(kid, "Portugal", exact="1") == [] and _found(kid, "Fiji") == ["own.jpg"]
    assert _found(kid, "", place="Portugal") == []
    assert kid.get("/api/pictures/search", params={"q": "Portugal"}).json()["items"] == []
    for who in (cl, ed, kid):                           # what's locked away is nowhere, also not as a word that would be fixed
        assert _found(who, "Greenland") == []
    # The Trash's files aren't places one has been to
    assert "Almada, Portugal" not in _places(cl)
    # An account that hides sensitive pictures doesn't count or find them
    assert cl.put(f"/api/accounts/{_sql('SELECT id FROM users WHERE name = %s', 'ed')[0]['id']}/prefs",
                  json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    ed = _signin("ed")
    assert _places(ed) == {"Lisbon, Portugal": 1, "West, Fiji": 1}
    assert _found(ed, "Switzerland", exact="1") == [] and ed.get("/api/pictures/search", params={"q": "Zurich"}).json()["items"] == []
    # Only the owner turns it on
    assert ed.post("/api/places/setup").status_code == 403 and kid.post("/api/places/setup").status_code == 403


def test_a_file_that_goes_takes_its_name_along(server, cl):
    iid = _at("Pics/a.jpg", 38.7169, -9.1399)
    cl.post("/api/places/setup")
    _run()
    assert _sql("SELECT count(*) AS n FROM photo_places")[0]["n"] == 1
    _sql("DELETE FROM items WHERE id = %s", iid)
    assert _sql("SELECT count(*) AS n FROM photo_places")[0]["n"] == 0


def test_towns_by_the_start_of_their_name(server, cl):
    assert cl.get("/api/places/towns", params={"q": "lis"}).json() == {"ready": False, "towns": []}
    assert cl.get("/api/places/at", params={"lat": 38.7169, "lon": -9.1399}).json() == {"ready": False, "name": None}
    from nasby import places
    places.download()
    towns = lambda q: [t["name"] for t in cl.get("/api/places/towns", params={"q": q}).json()["towns"]]
    assert cl.get("/api/places/towns", params={"q": "lis"}).json()["towns"] == [
        {"name": "Lisbon", "region": "Lisbon District", "country": "Portugal", "lat": 38.7167, "lon": -9.1333}]
    assert towns("zur") == towns("ZÜR") == towns("  züri") == ["Zürich"]
    assert towns("al") == ["Almada", "Alvalade"]        # the biggest first, and a part of a town isn't offered
    assert towns("isbon") == towns("%") == towns("  ") == []
    at = lambda a, b: cl.get("/api/places/at", params={"lat": a, "lon": b}).json()
    assert at(38.7169, -9.1399) == {"ready": True, "name": "Lisbon, Portugal"}
    assert at(35, -40)["name"] is None and at(0, 0)["name"] is None
    for bad in ({"lat": 91, "lon": 0}, {"lat": 0, "lon": 181}, {"lat": "nan", "lon": 0}, {"lat": "x", "lon": 0}, {"lat": 1}):
        assert cl.get("/api/places/at", params=bad).status_code == 422, bad
    assert cl.get("/api/places/towns", params={"q": ""}).json() == {"ready": True, "towns": []}          # is the list there?
    assert cl.get("/api/places/towns", params={"q": "a" * 101}).status_code == 422
    # Every account may ask: it's the public list
    assert cl.post("/api/accounts", json={"name": "kid", "password": PW, "level": "viewer", "folders": ["Mine"]}).status_code == 200
    kid = _signin("kid")
    assert kid.get("/api/places/towns", params={"q": "lis"}).json()["towns"] and kid.get("/api/places/at", params={"lat": 38.7, "lon": -9.13}).json()["name"]


def test_the_places_used_lately(server, cl):
    spots = [(38.7169, -9.1399), (47.37, 8.54), (-16.5, 179.98), (-16.5, -179.7), (89.9, 0.0), (38.679, -9.157)]
    for i, (lat, lon) in enumerate(spots):
        _shot(f"Pics/{i}.jpg", f"202{i}-06-01T10:00:00", meta={"geo:lat": str(lat), "geo:long": str(lon)})
    _shot("Mine/own.jpg", "2019-06-01T10:00:00", meta={"geo:lat": "47.37", "geo:long": "8.54"})
    cl.post("/api/places/setup")
    _run()
    lately = lambda who: [p["town"] for p in who.get("/api/places", params={"lately": "true"}).json()]
    assert lately(cl) == ["Almada", "Polar", "East", "West", "Zürich"]
    zurich = cl.get("/api/places", params={"lately": "true"}).json()[-1]
    assert (zurich["lat"], zurich["lon"], zurich["n"]) == (47.3667, 8.55, 2)
    assert cl.post("/api/accounts", json={"name": "kid", "password": PW, "level": "viewer", "folders": ["Mine"]}).status_code == 200
    assert lately(_signin("kid")) == ["Zürich"]


@pytest.mark.parametrize("on", [True, False])
def test_a_place_taken_away_takes_its_stored_name(server, cl, on):
    from nasby import config
    iid = _at("Pics/a.jpg", 38.7169, -9.1399)
    cl.post("/api/places/setup")
    _run()
    config.PLACE_NAMES = on
    _sql("UPDATE items SET meta = meta - 'geo:lat' - 'geo:long' WHERE id = %s", iid)
    assert cl.get(f"/api/items/{iid}").json()["place"] is None and _found(cl, "Lisbon") == []
    _run()
    assert _sql("SELECT count(*) AS n FROM photo_places")[0]["n"] == 0


def test_a_numbered_district_is_its_city(server, cl):
    """Their list has Paris's and Marseille's districts as towns of their own: a photo of the Louvre was taken in Paris."""
    served, _ = server
    served.update(_files([_city("Marseille", 43.2970, 5.3811, "FR", "93", 877215), _city("Marseille 08", 43.2500, 5.3900, "FR", "93", 82000),
                          _city("Duck Run 02", 43.6000, 5.3900, "FR", "93", 900)]))
    _on()
    _run()
    assert cl.get("/api/places/at?lat=43.2501&lon=5.3901").json()["name"] == "Marseille"
    assert cl.get("/api/places/at?lat=43.6001&lon=5.3901").json()["name"] == "Duck Run 02"      # no city that it's a part of
    assert [(t["name"], t["lat"]) for t in cl.get("/api/places/towns?q=marseille").json()["towns"]] == [("Marseille", 43.297)]


def test_a_town_is_found_by_its_other_names(server, cl):
    """Vienna is Wien to those who live there. Chosen and searched by either; a code or a village's other name finds nothing."""
    served, _ = server
    served.update(_files([_city("Vienna", 48.2085, 16.3721, "CH", "ZH", 1691468, other="VIE,Vienne,Wien"),
                          _city("Wiener Neudorf", 48.0800, 16.3100, "CH", "ZH", 9000, other="Neudorf"), _city("Zürich", 47.3667, 8.5500, "CH", "ZH", 341730)]))
    _at("Pics/v.jpg", 48.2086, 16.3722)
    _at("Pics/z.jpg", 47.3667, 8.5500)
    _on()
    _run()
    towns = lambda q: [t["name"] for t in cl.get(f"/api/places/towns?q={q}").json()["towns"]]
    assert towns("wien") == ["Vienna", "Wiener Neudorf"]         # the one that's called just so
    assert towns("wie") == ["Vienna", "Wiener Neudorf"]          # and a big one before a village
    assert towns("vienn") == ["Vienna"]
    assert towns("vie") == ["Vienna"] and towns("neud") == []
    assert _found(cl, "Wien") == ["v.jpg"]
    assert _found(cl, "VIE") == _found(cl, "Neudorf") == []
