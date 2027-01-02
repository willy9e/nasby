"""A file marked sensitive is named and counted in no music list, and not among the PDFs waiting for a password,
for an account that hides such files."""
import pytest
from conftest import client, reset_db

PW = "Probe-Horse-77-Long"
ALL = ["add", "organize", "delete", "share", "ask", "addons"]


@pytest.fixture(params=["made to", "chose to"])
def nas(request):
    """An account that hides sensitive files (the owner made it, or it chose to), with a song that's marked and one that isn't."""
    from fastapi.testclient import TestClient
    from psycopg.types.json import Jsonb
    from nasby import api, auth, db
    reset_db()
    owner = client(addons=())
    ids = {}
    with db.connect() as c:
        uid = c.execute("INSERT INTO users (name, pw_hash, level, rights, folders, role, disabled) VALUES ('Eve', %s, 'editor', %s, '{}', 'editor', false) RETURNING id",
                        (auth.hash_password(PW), ALL)).fetchone()["id"]
        for name, marked, lock in (("open.mp3", False, None), ("quokka.mp3", True, None), ("quokka.pdf", True, "ask")):
            ids[name] = c.execute("""INSERT INTO items (path, name, ext, size, mtime, status, sensitive, meta, pdf_lock) VALUES (%s, %s, %s, 1, now(), 'done', %s, %s, %s)
                                     RETURNING id""", (f"Music/{name}", name, name[-4:], marked,
                                                       Jsonb({"Artist": name[:-4], "Album": f"{name[:-4]} album"}), lock)).fetchone()["id"]
        for who in ("owner", f"user:{uid}"):
            for name in ("open.mp3", "quokka.mp3"):
                c.execute("INSERT INTO listen_progress (who, item_id, position) VALUES (%s, %s, 60)", (who, ids[name]))
    auth.reset_limits()
    eve = TestClient(api.app)
    assert eve.post("/api/login", json={"name": "Eve", "password": PW}).status_code == 200
    ids["list"] = owner.post("/api/music/playlists", json={"name": "Mix", "ids": [ids["quokka.mp3"], ids["open.mp3"]]}).json()["id"]
    if request.param == "made to":
        r = owner.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}})
    else:
        r = eve.put("/api/prefs", json={"photos.sensitive": "hide"})
    assert r.status_code == 200, r.text
    return owner, eve, ids


def test_no_music_list_names_or_counts_it(nas):
    owner, eve, ids = nas
    lists = ["/api/music/albums", "/api/music/albums?q=quokka", "/api/music/artists", "/api/music/tracks", "/api/music/recent", "/api/music/continue",
             f"/api/music/playlists/{ids['list']}"]
    for url in lists:
        assert "quokka" in owner.get(url).text, url
        assert "quokka" not in eve.get(url).text, url
    albums = eve.get("/api/music/albums").json()
    assert (albums["tracks"], albums["artists"]) == (1, 1)
    assert [(p["n"], p["cover"]) for p in eve.get("/api/music/playlists").json()] == [(1, ids["open.mp3"])]
    assert eve.get(f"/api/music/position/{ids['quokka.mp3']}").json() == eve.get("/api/music/position/987654321").json()


def test_by_its_number_nothing_is_added_or_saved(nas):
    owner, eve, ids = nas
    mine = eve.post("/api/music/playlists", json={"name": "Mine"}).json()["id"]
    assert eve.post(f"/api/music/playlists/{mine}/add", json={"ids": [ids["quokka.mp3"]]}).json() == {"added": 0}
    assert eve.put(f"/api/music/position/{ids['quokka.mp3']}", json={"position": 99, "duration": 900}).status_code == 200
    from nasby import db
    with db.connect() as c:
        assert {r["position"] for r in c.execute("SELECT position FROM listen_progress WHERE item_id = %s", (ids["quokka.mp3"],))} == {60}


def test_it_stays_on_a_list_that_is_put_in_order(nas):
    owner, eve, ids = nas
    url = f"/api/music/playlists/{ids['list']}"
    assert eve.put(url, json={"ids": [ids["open.mp3"]]}).status_code == 200
    assert {t["id"] for t in owner.get(url).json()["tracks"]} == {ids["quokka.mp3"], ids["open.mp3"]}


def test_its_not_among_the_pdfs_that_wait_for_a_password(nas):
    owner, eve, ids = nas
    assert [f["id"] for f in owner.get("/api/locked-pdfs").json()["files"]] == [ids["quokka.pdf"]]
    assert eve.get("/api/locked-pdfs").json() == {"files": []}
    assert eve.post("/api/locked-pdfs/skip").json() == {"skipped": 0}
    assert [f["id"] for f in owner.get("/api/locked-pdfs").json()["files"]] == [ids["quokka.pdf"]]
