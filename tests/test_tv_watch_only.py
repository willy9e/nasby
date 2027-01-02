"""A sign-in on an Apple TV can only watch, the owner's too, and what's locked or marked sensitive isn't there on any."""
import contextlib
import io
import os
import re
import shutil
import subprocess

import pytest
from conftest import LIVE, PIC, VID, client, reset_db
from test_accounts_apart import ADDONS
from test_accounts_table import _routes
from test_tv_accounts import PW, _add, _anyone, _run, _tv

ONLY = {"detail": "An Apple TV can only watch"}
NOBODYS = 987654321
# Everything an Apple TV may call, written out: whoever opens one more in rights.TABLE has to say so here too
OPEN = {
    ("GET", r"/api/(me|search|prefs|people|albums)"),
    ("GET", r"/api/(file|thumb)/\d+"),
    ("GET", r"/api/items/\d+"),
    ("GET", r"/api/people/\d+"),
    ("GET", r"/api/faces/\d+/thumb"),
    ("GET", r"/api/albums/\d+(/(thumb|file)/\d+)?"),
    ("GET", r"/api/library(/(movies|shows|books|audiobooks)/(list|one)|/cover/\d+)?"),
    ("GET", r"/api/play/(\d+(/subs/\w+)?|s/[^/]+/[^/]+)"),
    ("GET", r"/api/pictures/search"),
    ("GET", r"/api/places"),
    ("GET", r"/api/photos/(nas(/months)?|filters)"),
    ("GET", r"/api/music/(albums|artists|continue|recent|tracks|playlists(/\d+)?|position/\d+)"),
    ("POST", r"/api/library/seen"),
    ("POST", r"/api/play/(\d+/start|s/[^/]+)"),
    ("PUT", r"/api/library/progress/\d+"),
    ("PUT", r"/api/music/position/\d+"),
    ("POST", r"/api/tv/close"),
    ("PUT", r"/api/tv/pin"),
    ("DELETE", r"/api/tv/(pin|me)"),
}
# What a TV reads its screens from
LISTS = ("/api/library", "/api/library/movies/list", "/api/library/movies/list?q=film", "/api/library/shows/list", "/api/albums", "/api/albums/{album}", "/api/albums/{smart}", "/api/albums/{all}",
         "/api/people", "/api/people?all=1&hidden=1", "/api/places", "/api/places?lately=true", "/api/photos/nas", "/api/photos/nas?month=undated", "/api/photos/nas/months",
         "/api/photos/filters", "/api/photos/nas?place=Zaros", "/api/search", "/api/search?q=quokka", "/api/search?q=.jpg",
         "/api/search?folder=Vault", "/api/search?folder=Mirror", "/api/search?sensitive=only", "/api/search?place=Zaros", "/api/search?person={anna}", "/api/pictures/search?q=Zaros",
         "/api/pictures/search?q=.jpg", "/api/music/albums", "/api/music/artists", "/api/music/tracks", "/api/music/recent", "/api/music/playlists", "/api/music/playlists/{playlist}",
         "/api/music/continue", "/api/me", "/api/prefs", "/api/items/{beach}", "/api/library/movies/one?id={film}")
ID: dict[str, int] = {}


def _full(rel):
    from nasby import config
    return os.path.join(config.DATA_ROOT, rel)


def _index(name, rel, **cols):
    from nasby import db, scanner
    with db.connect() as c:
        ID[name] = scanner.index_one(c, rel)
        cols = {"status": "done", **cols}
        c.execute(f"UPDATE items SET {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s", (*cols.values(), ID[name]))


def _picture(rel, color):
    from PIL import Image
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    Image.new("RGB", (80, 60), color).save(_full(rel))


@pytest.fixture(scope="module")
def owner():
    """A NAS with films, photos and songs: some open, some in a locked folder (Vault) or where a locked one is met again (Mirror),
    and a photo marked sensitive. What's locked is listed still, as after a lock that was carried over: the worst there can be."""
    from psycopg.types.json import Jsonb
    from nasby import config, memo
    reset_db()
    cl = client((*ADDONS, "remote", "docedit"))
    shutil.rmtree(config.DATA_ROOT, ignore_errors=True)
    os.makedirs(_full("Movies"))
    _run("ALTER SEQUENCE items_id_seq RESTART WITH 5000001")           # numbers that are nothing else's, to look for in the replies
    _run("ALTER SEQUENCE faces_id_seq RESTART WITH 7000001")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x120:r=10:d=30", "-c:v", "mpeg4", _full("Movies/Openfilm.mkv")], check=True, timeout=120)
    with open(_full("Movies/Openfilm.en.srt"), "w") as f:
        f.write("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    for name, rel in (("film", "Movies/Openfilm.mkv"), ("locked_film", "Vault/Quokkafilm.mkv"), ("road_film", "Mirror/Quokkaroad.mkv"), ("kids_film", "Stream/Kidsfilm.mkv")):
        os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
        if name != "film":
            shutil.copy(_full("Movies/Openfilm.mkv"), _full(rel))
        _index(name, rel)
        _run("INSERT INTO library (item_id, kind, path, title, grp) VALUES (%s, 'movie', %s, %s, %s)", ID[name], rel, os.path.basename(rel)[:-4], rel)
    at = Jsonb({"geo:lat": "35.05", "geo:long": "24.5"})
    for name, rel, more in (("beach", "Photos/beach.jpg", {}), ("marked", "Photos/quokkaplum.jpg", {"sensitive": True, "sensitive_by": "you"}),
                            ("locked_photo", "Vault/quokkapaper.jpg", {}), ("road_photo", "Mirror/quokkamirror.jpg", {}), ("kids_photo", "Stream/swing.jpg", {})):
        _picture(rel, (len(rel) * 7 % 255, 90, 40))
        _index(name, rel, meta=at, **more)
        _run("INSERT INTO photo_places (item_id, lat, lon, town, country, keys) VALUES (%s, '35.05', '24.5', 'Zaros', 'Greece', '{zaros,greece}')", ID[name])
    for name, rel in (("song", "Music/song.mp3"), ("locked_song", "Vault/quokkasong.mp3"), ("road_song", "Mirror/quokkatune.mp3")):
        os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
        with open(_full(rel), "wb") as f:
            f.write(b"not much of a song " + name.encode())
        _index(name, rel, meta=Jsonb({"Artist": name.replace("locked_", "Quokka ").replace("road_", "Quokka ")}))
        _run("INSERT INTO listen_progress (who, item_id, position) VALUES ('owner', %s, 60)", ID[name])
    ID["anna"] = _run("INSERT INTO people (name) VALUES ('Anna') RETURNING id")[0]["id"]
    ID["quokka"] = _run("INSERT INTO people (name) VALUES ('Quokkaman') RETURNING id")[0]["id"]          # only in what a TV isn't shown
    for photo, who in (("beach", "anna"), ("marked", "anna"), ("marked", "quokka"), ("locked_photo", "quokka"), ("road_photo", "quokka"), ("kids_photo", "anna")):
        ID[f"face_{photo}"] = _run("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, '{0.2,0.2,0.4,0.4}', 0.9, %s::vector, %s) RETURNING id",
                                   ID[photo], str([0.1] * 128), ID[who])[0]["id"]
    ID["album"] = cl.post("/api/albums", json={"name": "Summer", "items": [ID[k] for k in ("beach", "marked", "locked_photo", "road_photo")]}).json()["id"]
    ID["smart"] = cl.post("/api/albums", json={"name": "By folder", "smart": {"folder": "Vault/Quokkas"}}).json()["id"]
    ID["all"] = cl.post("/api/albums", json={"name": "Pictures", "smart": {"kind": "image"}}).json()["id"]
    ID["playlist"] = cl.post("/api/music/playlists", json={"name": "Loud", "ids": [ID[k] for k in ("song", "locked_song", "road_song")]}).json()["id"]
    _run("INSERT INTO immich_sensitive (asset_id, sensitive, by) VALUES (%s, true, 'you')", PIC)
    assert cl.put("/api/prefs", json={"photos.sensitive": "show", "photos.exclude": ["Vault/Quokkas", "Old, things"], "me.street": "1 Quokka Lane"}).status_code == 200
    for name, level, folders in (("Ada", "admin", []), ("Streaming", "viewer", ["Stream"])):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, "level": level, **({"folders": folders} if folders else {"everything": True})})
        assert r.status_code == 200, r.text
        ID[name] = r.json()["id"]
    _run("INSERT INTO state (key, value) VALUES ('locked_folders', '[\"Vault\"]'), ('locked_roads', '[\"Mirror\"]') "
         "ON CONFLICT (key) DO UPDATE SET value = excluded.value")
    memo.forget()
    yield cl
    shutil.rmtree(config.DATA_ROOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def afresh(owner):
    from nasby import auth, player
    auth.reset_limits()
    _run("DELETE FROM tv_codes")
    _run("DELETE FROM tvs")
    _run("DELETE FROM library_progress")
    _run("UPDATE items SET sensitive = (id = %s)", ID["marked"])
    yield
    with player._lock:
        for sid in list(player._sessions):
            player._stop(sid)


def _watch(owner, name="Owner", tv="Living room"):
    """Signed in on a TV as this account."""
    _, key = _tv(owner, tv)
    _add(owner, key, account="owner" if name == "Owner" else ID[name])
    ta = _run("SELECT max(id) AS id FROM tv_accounts")[0]["id"]
    cl = _anyone()
    r = cl.post("/api/tv/open", json={"id": ta}, headers={"X-Nasby-TV-Key": key})
    assert r.status_code == 200, r.text
    return cl


def _signed_in(name):
    cl = _anyone()
    assert cl.post("/api/login", json={"name": name, "password": PW}).status_code == 200
    return cl


def _at(url):
    return re.sub(r"\{(\w+)\}", lambda m: str(ID[m[1]]), url)


def _names(cl, urls=LISTS):
    """Which of these addresses say anything of what a TV isn't shown, by a name or by its number."""
    hidden = re.compile(r"quokka|vault|mirror|" + PIC + "|" + "|".join(str(ID[k]) for k in ("locked_film", "road_film", "marked", "locked_photo", "road_photo", "locked_song", "road_song",
                                                                                                "face_marked", "face_locked_photo", "face_road_photo")), re.I)
    out = {}
    for url in urls:
        r = cl.get(_at(url))
        assert r.status_code == 200, (url, r.text)
        if found := hidden.search(r.text):
            out[url] = found[0]
    return out


# ---------------------------------------------------------------- what may be called
def test_exactly_these_are_open_to_a_tv():
    from nasby import rights
    assert {(m, p) for m, p, need in rights.TABLE if need.tv} == OPEN
    for m, p in OPEN:          # and each is the address of something
        assert any(m == method and re.fullmatch(p, url) for method, _, url in _routes()), (m, p)


def test_an_address_made_later_isnt_open_by_itself():
    """One below an address that's open is closed until it's written down, for everybody but the owner."""
    from nasby import rights
    for method, url in (("GET", "/api/play/s/x"), ("GET", "/api/play/s/x/list.m3u8/more"), ("GET", "/api/play/1/more"), ("POST", "/api/play/s/x/more"), ("GET", "/api/items/1/more"),
                        ("GET", "/api/albums/1/more"), ("GET", "/api/library/more"), ("GET", "/api/photos/more"), ("GET", "/api/music/more"), ("GET", "/api/people/1/more")):
        assert rights.need_for(method, url) is None, url
    for method, url in (("GET", "/api/play/s/x/list.m3u8"), ("GET", "/api/play/s/x/00001.ts"), ("POST", "/api/play/s/x")):
        assert rights.need_for(method, url) == rights.tv(rights._ALL), url


def _is_open(method, url):
    return any(m == method and re.fullmatch(p, url) for m, p in OPEN)


@pytest.mark.parametrize("name", ["Owner", "Ada"])
def test_everything_else_is_refused_for_the_owner_too(owner, name):
    from nasby import api
    cl, n = _watch(owner, name), 0
    for method, path, url in _routes():
        if _is_open(method, url) or url in api.OPEN_EXACT or url.startswith(api.OPEN_PREFIX):
            continue
        r = cl.request(method, url, json={} if method in ("POST", "PUT", "PATCH") else None, follow_redirects=False)
        assert (r.status_code, r.json()) == (403, ONLY), (method, path)
        n += 1
    assert n > 300
    # and what's in no list: the pages, the Document editor behind them, what isn't there, other ways of asking
    for method, url in (("GET", "/"), ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/office/web-apps/x"), ("POST", "/office/x"), ("GET", "/api/some-new-thing"), ("GET", "/nothing"),
                        ("GET", "/api/me/"), ("GET", "//api/me"), ("OPTIONS", "/api/me"), ("DELETE", "/api/prefs"), ("GET", "/api/items/1/"), ("GET", "/api/library/movies/list/")):
        r = cl.request(method, url, follow_redirects=False)
        assert (r.status_code, r.json()) == (403, ONLY), (method, url)
    r = cl.head("/api/settings")
    assert r.status_code == 403


def test_what_is_open_answers(owner):
    cl = _watch(owner)
    for url in (*LISTS, "/api/file/{film}", "/api/thumb/{beach}", "/api/play/{film}", "/api/play/{film}/subs/f0", "/api/library/cover/{beach}", "/api/albums/{album}/thumb/{beach}",
                "/api/albums/{album}/file/{beach}", "/api/people/{anna}", "/api/faces/{face_beach}/thumb", "/api/music/position/{song}"):
        assert cl.get(_at(url)).status_code == 200, url


def test_a_tv_cant_trash_move_share_upload_or_change_settings(owner):
    def now():
        disk = sorted(os.path.join(d, f) for d, _, files in os.walk(_full("")) for f in files)
        return disk, [_run(f"SELECT count(*) AS n FROM {t}") for t in ("items", "moves", "shares", "trash_kept", "activity")], _run("SELECT key, value FROM settings ORDER BY key")
    for name in ("Owner", "Ada"):
        cl = _watch(owner, name)
        before = now()
        for method, url, sent in (("POST", "/api/fs/trash", {"json": {"item_id": ID["film"]}}), ("POST", "/api/fs/move", {"json": {"item_id": ID["film"], "folder": "Photos"}}),
                                  ("POST", "/api/shares", {"json": {"item_id": ID["film"], "days": 1}}), ("PUT", "/api/settings", {"json": {"scan_interval_min": 7}}),
                                  ("POST", "/api/fs/upload", {"data": {"folder": "Photos"}, "files": {"file": ("new.txt", io.BytesIO(b"x"))}})):
            r = cl.request(method, url, **sent)
            assert (r.status_code, r.json()) == (403, ONLY), url
        assert now() == before


def test_the_document_editors_live_connection_is_shut(owner):
    """WebSockets don't pass the Guard. With an ordinary session beside it too: on a TV the TV's sign-in alone counts."""
    from starlette.websockets import WebSocketDisconnect
    tv = _watch(owner)
    both = _watch(owner)
    both.cookies.set("nasby_session", owner.cookies["nasby_session"])
    as_session = _anyone()
    as_session.cookies.set("nasby_session", tv.cookies["nasby_tv"])
    for cl in (tv, both, as_session):
        with pytest.raises(WebSocketDisconnect) as e, cl.websocket_connect("/office/doc/x/c/"):
            pass
        assert e.value.code == 4401


# ---------------------------------------------------------------- locked, and marked sensitive
def test_an_ordinary_session_of_the_owner_sees_them(owner):
    """So that the tests after this one prove something: what a TV isn't told is there to be told."""
    told = _names(owner)
    for url in ("/api/library", "/api/library/movies/list", "/api/albums/{album}", "/api/albums/{smart}", "/api/people", "/api/photos/nas", "/api/search?q=quokka",
                "/api/search?q=.jpg", "/api/search?sensitive=only", "/api/search?place=Zaros", "/api/pictures/search?q=Zaros", "/api/music/tracks", "/api/music/continue", "/api/prefs"):
        assert url in told, url


@pytest.mark.parametrize("name", ["Owner", "Ada"])
def test_no_list_names_what_is_locked_or_sensitive(owner, name):
    if name == "Ada":          # the album and its photos are the owner's: seen as one that's shared
        _run("INSERT INTO album_shares (album_id, user_id) SELECT id, %s FROM albums ON CONFLICT DO NOTHING", ID["Ada"])
    assert _names(_watch(owner, name)) == {}


@pytest.mark.parametrize("name", ["Owner", "Ada"])
def test_they_arent_counted(owner, name):
    cl = _watch(owner, name)
    get = lambda url: cl.get(_at(url)).json()         # noqa: E731
    front = get("/api/library")
    assert front["counts"]["movies"] == 2 and (front["waiting"], front["found"]) == (0, 0) and "tmdb_said" not in front
    assert get("/api/albums/{album}")["total"] == 1 and get("/api/albums/{all}")["total"] == 2
    assert sum(m["n"] for m in get("/api/photos/nas/months")["months"]) == 4          # two photos, two films
    assert [p["n"] for p in get("/api/places")] == [2]
    assert [(p["name"], p["photos"]) for p in get("/api/people?all=1")["people"]] == [("Anna", 2)] and get("/api/people")["faces"] == 2
    assert get("/api/search?q=quokka")["total"] == get("/api/search?sensitive=only")["total"] == 0
    assert get("/api/music/albums")["tracks"] == 1 and get("/api/music/playlists")[0]["n"] == 1


def _by_number(cl, i, fid=None):
    """Every way of asking for a file by its number, and the whole of what comes back."""
    asked = [("GET", f"/api/items/{i}", {}), ("GET", f"/api/file/{i}", {}), ("HEAD", f"/api/file/{i}", {}), ("GET", f"/api/file/{i}?download=true", {}),
             ("GET", f"/api/file/{i}", {"headers": {"Range": "bytes=0-10"}}), ("GET", f"/api/thumb/{i}", {}), ("GET", f"/api/thumb/{i}?size=large&why=1", {}),
             ("GET", f"/api/play/{i}", {}), ("POST", f"/api/play/{i}/start", {"json": {}}), ("GET", f"/api/play/{i}/subs/f0", {}), ("GET", f"/api/library/cover/{i}", {}),
             ("GET", f"/api/library/movies/one?id={i}", {}), ("PUT", f"/api/library/progress/{i}", {"json": {"position": 5, "duration": 30}}), ("POST", "/api/library/seen", {"json": {"ids": [i], "done": True}}),
             *(("GET", f"/api/albums/{ID[a]}/{what}/{i}", {}) for a in ("album", "all") for what in ("thumb", "file")),
             ("GET", f"/api/faces/{fid or NOBODYS}/thumb", {})]
    out = []
    for method, url, more in asked:
        r = cl.request(method, url, **more)
        out.append((method, re.sub(r"\d+", "#", url), r.status_code, r.content, {k: v for k, v in r.headers.items() if k != "date"}))
    return out


@pytest.mark.parametrize("name, hidden", [(n, k) for n in ("Owner", "Ada") for k in ("marked", "locked_film", "locked_photo", "road_film", "road_photo")] +
                         [("Streaming", k) for k in ("marked", "locked_film", "film", "beach")])
def test_by_its_number_it_is_like_one_that_doesnt_exist(owner, name, hidden):
    cl = _watch(owner, name)
    nobodys = _by_number(cl, NOBODYS)
    assert {s for m, url, s, *_ in nobodys if m != "HEAD" and url != "/api/library/seen"} == {404}          # (HEAD: 405, whatever the number)
    assert _by_number(cl, ID[hidden], ID.get(f"face_{hidden}")) == nobodys
    assert not _run("SELECT 1 FROM library_progress")


@pytest.mark.parametrize("name", ["Owner", "Ada"])
def test_what_is_there_doesnt_tell_of_its_hidden_copies(owner, name):
    photos, films = ([ID[k] for k in ks] for ks in (("beach", "marked", "locked_photo", "road_photo"), ("film", "locked_film", "road_film")))
    was = _run("SELECT id, hash FROM items WHERE id = ANY(%s)", photos + films)
    _run("UPDATE items SET hash = 'one photo' WHERE id = ANY(%s)", photos)
    _run("UPDATE items SET hash = 'one film' WHERE id = ANY(%s)", films)
    _run("UPDATE library SET grp = 'one film' WHERE item_id = ANY(%s)", films)
    try:
        assert _names(owner, ("/api/items/{beach}", "/api/library/movies/one?id={film}")).keys() == {"/api/items/{beach}", "/api/library/movies/one?id={film}"}
        assert _names(_watch(owner, name), (*LISTS, "/api/items/{film}", "/api/play/{film}", "/api/people/{anna}")) == {}
    finally:
        for r in was:
            _run("UPDATE items SET hash = %s WHERE id = %s", r["hash"], r["id"])
        _run("UPDATE library SET grp = path")


def test_music_by_its_number(owner):
    cl = _watch(owner)
    nobodys = cl.get(f"/api/music/position/{NOBODYS}").json()
    for k in ("locked_song", "road_song"):
        assert cl.get(f"/api/music/position/{ID[k]}").json() == nobodys
        assert cl.put(f"/api/music/position/{ID[k]}", json={"position": 99, "duration": 900}).status_code == 200
        assert _run("SELECT position FROM listen_progress WHERE item_id = %s", ID[k]) == [{"position": 60}]
    assert cl.get(f"/api/music/position/{ID['song']}").json()["position"] == 60


def test_people_who_are_only_there(owner):
    cl = _watch(owner)
    gone, never = cl.get(f"/api/people/{ID['quokka']}"), cl.get(f"/api/people/{NOBODYS}")
    assert (gone.status_code, gone.content) == (never.status_code, never.content) and never.status_code == 404
    assert [p["id"] for p in cl.get(f"/api/people/{ID['anna']}").json()["photos"]] == [ID["kids_photo"], ID["beach"]]


@pytest.mark.parametrize("name", ["Owner", "Ada"])
def test_immichs_own_photos_arent_there(owner, name):
    """Immich knows nothing of the folders that are locked here, so a photo of one could be among its own. The same account has
    them in an ordinary session, as ever, once the owner has opened Immich to the others."""
    assert owner.put("/api/settings", json={"immich_others": True}).status_code == 200
    _run("INSERT INTO photo_captions (asset_id, caption, type) VALUES (%s, 'a wombat', 'VIDEO') ON CONFLICT DO NOTHING", VID)
    cl, phone = _watch(owner, name), owner if name == "Owner" else _signed_in(name)
    lists = ("/api/photos/timeline", "/api/photos/timeline/months", "/api/photos?q=wombat")
    for url in lists:
        assert phone.get(url).json()["enabled"] is True, url
    for url in (lists[0], lists[2]):
        assert VID in phone.get(url).text, url
    assert phone.get(lists[1]).json()["months"]
    files = [f"/api/immich/{what}/{i}" for i in (PIC, VID, LIVE) for what in ("thumb", "video", "asset")]
    assert [phone.get(f"/api/immich/{what}/{VID}").status_code for what in ("thumb", "video")] == [200, 200]
    for url in (*lists, *files, f"{files[0]}?size=preview", "/api/photos/timeline?month=2026-07", f"/api/immich/thumb/{NOBODYS}"):
        r = cl.get(url)
        assert (r.status_code, r.json()) == (403, ONLY), url
    for url in (*LISTS, "/api/search?q=wombat", "/api/pictures/search?q=wombat", "/api/photos/nas?kind=videos"):          # nor in what it may ask for
        r = cl.get(_at(url))
        assert r.status_code == 200 and not re.search("|".join((PIC, VID, LIVE, "wombat")), r.text.replace('"q":"wombat"', "")), url
    for i in (PIC, VID, LIVE):
        assert cl.get(f"/api/thumb/{i}").status_code == cl.get(f"/api/file/{i}").status_code == 403
    assert owner.put("/api/settings", json={"immich_others": False}).status_code == 200


def test_locked_folders_cant_be_opened_from_a_tv(owner):
    from conftest import TEST_PASSWORD
    cl = _watch(owner)
    # beside a session in which they're open: the TV has none of it
    assert owner.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    cl.cookies.set("nasby_session", owner.cookies["nasby_session"])
    for method, url in (("GET", "/api/locked"), ("GET", "/api/locked/list?path=Vault"), ("GET", "/api/locked/file?path=Vault/quokkapaper.jpg"), ("POST", "/api/locked/open"),
                        ("POST", "/api/locked/unlock"), ("POST", "/api/locked/remove"), ("GET", "/api/browse?path=Vault")):
        r = cl.request(method, url, json={"password": TEST_PASSWORD, "path": "Vault"} if method == "POST" else None)
        assert (r.status_code, r.json()) == (403, ONLY), url
    assert _names(cl) == {}
    assert owner.get("/api/locked").json() == {"folders": ["Vault"], "open": True}
    assert owner.post("/api/locked/close").status_code == 200


def test_the_owners_lock_is_not_what_decides(owner):
    """Blurred, shown or hidden by choice: on a TV they're gone, and elsewhere it stays as it was chosen."""
    cl = _watch(owner)
    for how in ("show", "blur", "hide"):
        assert owner.put("/api/prefs", json={"photos.sensitive": how}).status_code == 200
        assert cl.get(f"/api/items/{ID['marked']}").status_code == cl.get(f"/api/file/{ID['marked']}").status_code == 404
        assert cl.get("/api/prefs").json()["prefs"]["photos.sensitive"] == "hide"
        assert owner.get("/api/prefs").json()["prefs"]["photos.sensitive"] == how
    owner.put("/api/prefs", json={"photos.sensitive": "show"})
    assert owner.get(f"/api/file/{ID['marked']}").status_code == 200


# ---------------------------------------------------------------- who's watching
def test_who_is_watching_and_no_more(owner):
    _run("INSERT INTO state (key, value) VALUES ('owner_name', 'Olive'), ('owner_login', 'olive'), ('owner_email', 'olive@example.com') ON CONFLICT (key) DO UPDATE SET value = excluded.value")
    try:
        for who, name in (("Owner", "Olive"), ("Ada", "Ada"), ("Streaming", "Streaming")):
            me = _watch(owner, who).get("/api/me").json()
            assert me["name"] == name
            assert (me["login"], me["email"], me["home"], me["rights"], me["owner"], me["admin"], me["twofa"]) == ("", "", None, [], False, False, False)
    finally:
        _run("DELETE FROM state WHERE key LIKE 'owner_%%'")
    got = _watch(owner).get("/api/prefs").json()
    assert {k.split(".")[0] for k in (*got["prefs"], *got["defaults"])} == {"photos", "music", "library", "ui"} and got["locked"] == {}
    assert got["prefs"]["photos.exclude"] == ["Old, things"]


@pytest.fixture
def kept(owner):
    """An account kept to these folders, and one that's open."""
    made = []

    def make(*folders):
        r = owner.post("/api/accounts", json={"name": f"Kim{len(made)}", "password": PW, "level": "viewer", "folders": ["Stream"]})
        assert r.status_code == 200, r.text
        made.append(r.json()["id"])
        _run("UPDATE users SET folders = %s WHERE id = %s", list(folders), made[-1])
        ID[f"Kim{len(made) - 1}"] = made[-1]
        return f"Kim{len(made) - 1}"
    yield make
    for uid in made:
        assert owner.delete(f"/api/accounts/{uid}").status_code == 200


def _said(cl, *ids):
    """All that a TV is told anywhere: every list, and every file by its number, with what's refused."""
    out = [cl.get(_at(url)) for url in (*LISTS, "/api/albums/{album}?limit=500")]
    for i in ids:
        out += [cl.get(f"/api/{what}/{i}") for what in ("items", "file", "thumb", "play", "library/cover", "music/position")]
        out += [cl.post(f"/api/play/{i}/start", json={}), cl.put(f"/api/library/progress/{i}", json={"position": 1}), cl.post("/api/library/seen", json={"ids": [i], "done": True})]
    out += [cl.get("/api/search", params={"folder": "Stream"}), cl.put("/api/tv/pin", json={"pin": "nonsense"}), cl.get("/api/browse")]
    return "\n".join(f"{r.request.method} {r.request.url.path} {dict(r.headers)} {r.text}" for r in out)


def test_an_account_kept_to_a_locked_folder(owner, kept):
    """Locking a folder leaves it in the list of an account that was kept to it. On a TV it isn't named."""
    cl = _watch(owner, kept("Vault", "Vault/Quokkas", "Mirror", "Stream"))
    me = cl.get("/api/me")
    assert me.status_code == 200 and me.json()["folders"] == ["Stream"]
    assert not re.search("quokka|vault|mirror", _said(cl, ID["locked_film"], ID["kids_film"]).replace("q=quokka", ""), re.I)
    only = _watch(owner, kept("Vault"))
    assert only.get("/api/me").json()["folders"] == [] and only.get("/api/library").json()["counts"]["movies"] == only.get("/api/search").json()["total"] == 0


def test_a_folder_inside_one_that_is_locked_later(owner, kept):
    from conftest import TEST_PASSWORD
    os.makedirs(_full("Later/Wallabies"))
    shutil.copy(_full("Movies/Openfilm.mkv"), _full("Later/Wallabies/Hopfilm.mkv"))
    _index("later", "Later/Wallabies/Hopfilm.mkv")
    cl = _watch(owner, kept("Later/Wallabies", "Stream"))
    assert cl.get("/api/me").json()["folders"] == ["Later/Wallabies", "Stream"] and cl.get(f"/api/file/{ID['later']}").status_code == 200
    r = owner.post("/api/locked", json={"path": "Later"})
    assert r.status_code == 200, r.text
    try:
        assert cl.get("/api/me").json()["folders"] == ["Stream"]
        assert not re.search("wallab|hopfilm|later", _said(cl, ID["later"]), re.I)
    finally:
        assert owner.post("/api/locked/remove", json={"path": "Later", "password": TEST_PASSWORD}).status_code == 200
        shutil.rmtree(_full("Later"))
        _run("DELETE FROM items WHERE path LIKE 'Later/%%'")
    assert cl.get("/api/me").json()["folders"] == ["Later/Wallabies", "Stream"]          # the account's own list was never touched


def test_an_album_names_no_other_account(owner):
    """Who it's shared with, or whose it is, is no business of a TV's. The reply keeps its shape."""
    for who in ("Ada", "Streaming"):
        _run("INSERT INTO album_shares (album_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", ID["album"], ID[who])
    ada = _signed_in("Ada")
    hers = ada.post("/api/albums", json={"name": "Hers", "items": [ID["beach"]]}).json()["id"]
    _run("INSERT INTO album_shares (album_id, user_id) VALUES (%s, %s)", hers, ID["Streaming"])
    _run("INSERT INTO state (key, value) VALUES ('owner_name', 'Olive') ON CONFLICT (key) DO UPDATE SET value = excluded.value")
    people = {"Owner": "Olive", "Ada": "Ada", "Streaming": "Streaming"}
    try:
        for who, phone in (("Owner", owner), ("Ada", ada), ("Streaming", _signed_in("Streaming"))):
            cl, others = _watch(owner, who), "|".join(n for w, n in people.items() if w != who)
            listed, told = cl.get("/api/albums").json(), phone.get("/api/albums").json()
            assert [a.keys() for a in listed] == [a.keys() for a in told] and [a["id"] for a in listed] == [a["id"] for a in told]
            for a, b in zip(listed, told, strict=True):
                assert a["shared_with"] == [] and a["mine"] == b["mine"] and a["owner"] == (b["owner"] if a["mine"] else "")
                one, there = cl.get(f"/api/albums/{a['id']}").json(), phone.get(f"/api/albums/{a['id']}").json()
                assert one["shared_with"] == [] and one.keys() == there.keys() and one["album"].keys() == there["album"].keys()
                assert a["shared_by"] == one["album"]["shared_by"] == (None if a["mine"] else "Someone")
            assert any(b["shared_with"] for b in told) and re.search(others, str(told)), who          # elsewhere it's said as ever
            assert not re.search(others, str(listed)), who
    finally:
        _run("DELETE FROM albums WHERE id = %s", hers)
        _run("DELETE FROM album_shares")
        _run("DELETE FROM state WHERE key = 'owner_name'")


def test_a_viewer_kept_to_one_folder(owner):
    cl, phone = _watch(owner, "Streaming"), _signed_in("Streaming")
    assert [m["title"] for m in cl.get("/api/library/movies/list").json()["items"]] == ["Kidsfilm"]
    assert cl.get(f"/api/file/{ID['kids_film']}").status_code == 200
    for q in ("Openfilm", "beach", "quokka"):
        assert cl.get("/api/search", params={"q": q}).json()["total"] == 0
    assert [p["name"] for p in cl.get("/api/people?all=1").json()["people"]] == ["Anna"]
    for url in ("/api/photos/nas", "/api/photos/nas/months", "/api/photos/filters", "/api/music/albums", "/api/music/tracks"):
        a, b = cl.get(url), phone.get(url)
        assert (a.status_code, a.content) == (b.status_code, b.content) and a.status_code == 403 and a.json() != ONLY, url
    for url in ("/api/photos/timeline", f"/api/immich/thumb/{VID}"):
        assert cl.get(url).json() == ONLY and phone.get(url).status_code == 403


def test_a_shared_album_lends_nothing_hidden(owner):
    _run("INSERT INTO album_shares (album_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", ID["album"], ID["Streaming"])
    try:
        cl = _watch(owner, "Streaming")
        got = cl.get(f"/api/albums/{ID['album']}").json()
        assert [i["id"] for i in got["items"]] == [ID["beach"]] and got["total"] == 1
        assert cl.get(f"/api/albums/{ID['album']}/thumb/{ID['beach']}").status_code == 200          # the album is the permission, as elsewhere
        for k in ("marked", "locked_photo", "road_photo"):
            a, b = (cl.get(f"/api/albums/{ID['album']}/file/{i}") for i in (ID[k], NOBODYS))
            assert (a.status_code, a.content) == (b.status_code, b.content) and a.status_code == 404, k
    finally:
        _run("DELETE FROM album_shares WHERE user_id = %s", ID["Streaming"])


# ---------------------------------------------------------------- keeping one's place, and playing
def test_saving_its_place_is_the_accounts_own(owner):
    for name, phone in (("Owner", owner), ("Ada", _signed_in("Ada"))):
        cl = _watch(owner, name)
        assert cl.put(f"/api/library/progress/{ID['film']}", json={"position": 12, "duration": 30}).status_code == 200
        assert [(g["id"], g["position"]) for g in phone.get("/api/library").json()["going"]] == [(ID["film"], 12)]
        assert cl.post("/api/library/seen", json={"ids": [ID["kids_film"]], "done": True}).status_code == 200
        assert phone.get(f"/api/library/movies/one?id={ID['kids_film']}").json()["files"][0]["done"] is True
        assert cl.put(f"/api/music/position/{ID['song']}", json={"position": 77, "duration": 900}).status_code == 200
        assert phone.get(f"/api/music/position/{ID['song']}").json()["position"] == 77
    assert _run("SELECT count(DISTINCT who) AS n FROM library_progress")[0]["n"] == 2
    _run("UPDATE listen_progress SET position = 60")
    _run("DELETE FROM listen_progress WHERE who <> 'owner'")


def _play(cl):
    r = cl.post(f"/api/play/{ID['film']}/start", json={})
    assert r.status_code == 200, r.text
    return r.json()["url"]


def test_two_tvs_play_the_same_movie(owner):
    a, b = _watch(owner, tv="Living room"), _watch(owner, tv="Bedroom")
    on_a = _play(a)
    on_b, on_phone = _play(b), _play(owner)
    assert [cl.get(url).status_code for cl, url in ((a, on_a), (b, on_b), (owner, on_phone))] == [200, 200, 200]
    # none of them has the other's
    for cl, url in ((a, on_b), (b, on_a), (a, on_phone), (owner, on_a)):
        assert cl.get(url).status_code == 404
        assert cl.post(url.rsplit("/", 1)[0], json={"stop": True}).status_code == 404
    # skipping on one TV ends that one's own earlier one, as ever
    again = _play(a)
    assert a.get(on_a).status_code == 404 and a.get(again).status_code == b.get(on_b).status_code == 200


def test_a_film_that_is_marked_while_it_plays_stops(owner):
    cl = _watch(owner)
    url = _play(cl)
    assert cl.get(url).status_code == 200
    _run("UPDATE items SET sensitive = true WHERE id = %s", ID["film"])
    assert cl.get(url).status_code == 404 and cl.get(f"/api/file/{ID['film']}", headers={"Range": "bytes=5-9"}).status_code == 404


# ---------------------------------------------------------------- inside: whoever asks for the account again, or asks the switches
@contextlib.contextmanager
def _as(cl):
    from nasby import accounts, db, tv
    with db.connect() as c:
        u = tv.watcher(c, cl.cookies["nasby_tv"])
        tok = accounts.CURRENT.set(u)
        try:
            yield c, u
        finally:
            accounts.CURRENT.reset(tok)


@pytest.mark.parametrize("name", ["Owner", "Ada", "Streaming"])
def test_by_now_it_is_still_on_the_tv(owner, name):
    from nasby import accounts
    with _as(_watch(owner, name)) as (c, u):
        with accounts.by_now(c):
            now = accounts.current()
            assert (now["tv"], now["ta"], now["shut"]) == (u["tv"], u["ta"], ["Mirror", "Vault"])
            assert not accounts.allowed(now, "POST", "/api/fs/trash")
    assert not accounts.on_tv() and "tv" not in accounts.OWNER and "shut" not in accounts.OWNER


@pytest.mark.parametrize("name", ["Owner", "Ada"])
def test_no_switch_is_on_there(owner, name):
    from fastapi import HTTPException
    from nasby import accounts, locked, rights, sensitive
    with _as(_watch(owner, name)) as (c, u):
        for right in rights.RIGHTS:
            assert not accounts.may(right, "Movies/Openfilm.mkv")
            with pytest.raises(HTTPException) as e:
                accounts.need(right, "Movies/Openfilm.mkv")
            assert (e.value.status_code, e.value.detail) == (403, ONLY["detail"])
        assert not accounts.is_owner() and sensitive.hiding() and sensitive.made_to_hide(c)
        assert locked.unsaid(c, ["Vault/x", "Movies"]) == ["Movies"]
        assert accounts.seen(c, [ID[k] for k in ("film", "marked", "locked_film", "road_film")]) == [ID["film"]]
        assert not accounts.item_open(u, f"/api/items/{ID['locked_film']}") and accounts.item_open(u, f"/api/items/{ID['film']}")


# ---------------------------------------------------------------- the log: what the owner did on a TV is the owner's to read
# The list an Admin gets from the release before this one, v0.61.0 (app/nasby/activity.py, list_activity): the same
# database is its own after going back, and it knows no table of this release
V061_ADMIN = ("SELECT detail FROM activity WHERE true AND NOT detail ~* ANY(%s::text[]) "
              "AND NOT (who = '' AND detail ~ '^(Connected|Disconnected) .* (for|from) signing in$')")
V061_HIDES = ["^Locked .* [(]forgot", "^Stopped locking ", "locked folder", "that folder is locked", "[(]locked[)]$",
              "^(Connected|Turned off|Changed what) the assistant "]


def _log_of(who, q=""):
    r = who.get("/api/activity", params={"q": q, "limit": 500})
    assert r.status_code == 200, r.text
    return r.json()


def _fresh_log():
    from nasby import activity
    _run("DELETE FROM activity")
    _run("DELETE FROM tv_activity")
    activity._recent.clear()


def test_an_admin_doesnt_find_what_the_owner_opened_on_a_tv(owner):
    _fresh_log()
    mine, theirs, ada = _watch(owner), _watch(owner, "Streaming", "Bedroom"), _signed_in("Ada")
    assert mine.get(f"/api/file/{ID['beach']}").status_code == 200
    assert theirs.get(f"/api/file/{ID['kids_photo']}").status_code == 200
    rows = {r["detail"]: r for r in _log_of(owner)["rows"]}
    assert rows["Opened Photos/beach.jpg"]["agent"] == rows["Opened Stream/swing.jpg"]["agent"] == "Apple TV"
    seen = _log_of(ada)
    said = [r["detail"] for r in seen["rows"]]
    assert "Opened Photos/beach.jpg" not in said and "Opened Stream/swing.jpg" in said
    assert seen["total"] == len(said)
    assert _log_of(ada, "beach") == {**seen, "rows": [], "total": 0}
    assert [r["detail"] for r in _log_of(ada, "Apple TV")["rows"] if r["detail"].startswith("Opened")] == ["Opened Stream/swing.jpg"]
    assert _log_of(ada, "Apple TV")["total"] == len(_log_of(ada, "Apple TV")["rows"])
    assert _log_of(owner, "beach")["total"] == 1


def test_the_release_before_shows_an_admin_nothing_of_the_owner_on_a_tv(owner):
    _fresh_log()
    _, key = _tv(owner)
    _add(owner, key, account="owner")          # added
    ta = _run("SELECT max(id) AS id FROM tv_accounts")[0]["id"]
    assert owner.delete(f"/api/tvs/{_run('SELECT tv_id FROM tv_accounts')[0]['tv_id']}/accounts/{ta}").status_code == 204          # removed
    _add(owner, key, account="owner")
    ta = _run("SELECT max(id) AS id FROM tv_accounts")[0]["id"]
    cl = _anyone()
    assert cl.post("/api/tv/open", json={"id": ta}, headers={"X-Nasby-TV-Key": key}).status_code == 200
    assert cl.get(f"/api/file/{ID['beach']}").status_code == 200          # opened a file
    assert cl.put("/api/tv/pin", json={"pin": "4071"}).status_code == 204
    for _ in range(5):          # shut
        _anyone().post("/api/tv/open", json={"id": ta, "pin": "0000"}, headers={"X-Nasby-TV-Key": key})
    old = [r["detail"] for r in _run(V061_ADMIN, ["(?<!\\w)Vault(?!\\w)", *V061_HIDES])]
    assert 'Apple TV "Living room" approved' in old          # it's the list, not an empty one
    assert not [d for d in old if d.startswith("The owner") or "beach" in d], old
    mine = [r["detail"] for r in _log_of(owner)["rows"]]
    for line in ('The owner\'s account was added to Apple TV "Living room"', 'The owner\'s account was removed from Apple TV "Living room"',
                 'The owner\'s account on Apple TV "Living room" was shut after five wrong PINs', "Opened Photos/beach.jpg"):
        assert line in mine, line
    assert _log_of(owner)["total"] == len(mine)
    ada = [r["detail"] for r in _log_of(_signed_in("Ada"))["rows"]]
    assert not [d for d in ada if d.startswith("The owner") or "beach" in d], ada


def test_the_owners_lines_from_a_tv_are_filtered_and_aged_like_any(owner, monkeypatch):
    from nasby import activity
    _fresh_log()
    assert _watch(owner).get(f"/api/file/{ID['beach']}").status_code == 200
    line = lambda: [r["detail"] for r in _log_of(owner)["rows"] if r["agent"] == "Apple TV"]
    assert line() == ["Opened Photos/beach.jpg"]
    assert owner.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    try:
        _run("UPDATE items SET sensitive = true WHERE id = %s", ID["beach"])
        assert line() == [activity.IN_SENSITIVE]
    finally:
        assert owner.put("/api/prefs", json={"photos.sensitive": "show"}).status_code == 200
    _run("UPDATE state SET value = '[\"Vault\", \"Photos\"]' WHERE key = 'locked_folders'")
    try:
        assert line() == [activity.IN_LOCKED] and _log_of(owner, "beach")["total"] == 0
    finally:
        _run("UPDATE state SET value = '[\"Vault\"]' WHERE key = 'locked_folders'")
    _run("UPDATE tv_activity SET at = now() - make_interval(days => %s)", activity.KEEP_DAYS + 1)
    monkeypatch.setattr(activity.random, "random", lambda: 0.0)
    activity.log("security", "Something else", None, who="")
    assert line() == []


def test_the_database_tells_an_admin_nothing_of_the_owners_lines(owner):
    """What the Admin may call that measures the database: diagnostics (with its biggest tables and their rows), Settings'
    Database and System check. With enough of the owner's lines to be seen in any of them, none names or counts them."""
    _fresh_log()
    ada = _signed_in("Ada")

    def measured():
        report = ada.get("/api/diagnostics").text
        size, unit = re.search(r"^size: (\d+) (\w+)$", report, re.M).groups()
        check = ada.post("/api/selfcheck/database").json()["said"]
        return report, {"diagnostics": int(size) * {"kB": 1e3, "MB": 1e6}[unit], "database": ada.get("/api/database").json()["size"],
                        "system check": int(re.search(r"index, ([\d,]+) MB", check)[1].replace(",", "")) * 1e6}

    _, before = measured()
    _run("INSERT INTO tv_activity (kind, detail) SELECT 'download', 'Opened ' || g || repeat(md5(g::text), 10) FROM generate_series(1, 20000) g")
    try:
        _run("ANALYZE tv_activity")
        report, after = measured()
        assert "tv_" not in report and "tvs:" not in report, report
        for what, size in after.items():
            assert abs(size - before[what]) < 2_000_000, (what, before[what], size)          # they take over 8 MB
    finally:
        _run("TRUNCATE tv_activity")
