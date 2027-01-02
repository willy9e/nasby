"""Import from Immich (immich_import.py), against a made-up Immich that is a real little server: it's only read, every photo comes whole
and once, nobody learns what's not for them, and it can be stopped at any moment."""
import base64
import hashlib
import io
import json
import os
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from test_accounts_files import ALL, nas  # noqa: F401  (nas: a fixture)

KEY = "Made-Up-Immich-Key-0123456789abcdefghij"
ME, OTHER = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
EVERYTHING = ["user.read", "asset.read", "asset.download", "album.read", "person.read", "face.read", "tag.read", "sharedLink.read"]


def picture(n=1, size=(64, 48)):
    from PIL import Image
    out = io.BytesIO()
    Image.effect_noise(size, 40 + n % 50).convert("RGB").save(out, "JPEG", quality=80)
    return out.getvalue() + f"photo {n}".encode()


def clip(n=1):
    return b"\x00\x00\x00\x14ftypqt  " + hashlib.shake_128(f"clip {n}".encode()).digest(3000)


class Library:
    """What's in the made-up Immich, and how it behaves."""

    def __init__(self):
        self.assets, self.albums, self.people, self.faces, self.tags, self.links = {}, {}, {}, {}, [], []
        self.data, self.edited = {}, {}
        self.asked, self.keys, self.sent = [], set(), []
        self.may = list(EVERYTHING)
        self.old = False                    # before "visibility" and cursors
        self.on = {}                        # path → what happens in place of the answer: called with the handler
        self.before = lambda path: None

    def add(self, name="IMG_1.jpg", data=None, taken="2024-05-01T10:20:00", owner=ME, kind="IMAGE", visibility="timeline", library=None, path=None, exif=None, live=None, **more):
        i = str(uuid.uuid4())
        data = picture(len(self.assets) + 1) if data is None else data
        ext = os.path.splitext(name)[1] or ".jpg"
        self.data[i] = data
        self.assets[i] = {
            "id": i, "ownerId": owner, "type": kind, "originalFileName": name, "visibility": visibility, "isArchived": visibility == "archive",
            "originalPath": path or f"/usr/src/app/upload/upload/{owner}/{i[:2]}/{i[2:4]}/{i}{ext}", "libraryId": library,
            "checksum": base64.b64encode(hashlib.sha1(f"path:{path}".encode() if library else data).digest()).decode(),
            "localDateTime": f"{taken}.000Z", "fileCreatedAt": f"{taken}.000Z", "isFavorite": False, "isTrashed": False, "isOffline": False, "isEdited": False,
            "livePhotoVideoId": live, "originalMimeType": "image/jpeg" if kind == "IMAGE" else "video/mp4", "stack": None,
            "exifInfo": {"fileSizeInByte": len(data), "dateTimeOriginal": f"{taken}.000+00:00", "latitude": None, "longitude": None, "description": "", "rating": None, **(exif or {})}, **more}
        return i

    def live(self, name="IMG_7.HEIC", n=7, **more):
        """A Live Photo: its two halves."""
        v = self.add(os.path.splitext(name)[0] + ".MOV", clip(n), kind="VIDEO", visibility="hidden", owner=more.get("owner", ME), taken=more.get("taken", "2024-05-01T10:20:00"))
        return self.add(name, picture(n), live=v, **more), v


LIB = Library()


class Server(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True          # or Linux holds back each answer for a twenty-fifth of a second

    def log_message(self, *a): pass

    def reply(self, obj, code=200):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/octet-stream" if isinstance(obj, bytes) else "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        LIB.sent.append(len(b))
        self.wfile.write(b)

    def no(self, code, message="no"):
        self.reply({"message": message, "statusCode": code}, code)

    def needs(self, may):
        if may in LIB.may or "all" in LIB.may:
            return True
        self.no(403, f"Missing required permission: {may}")
        return False

    def go(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        LIB.asked.append((self.command, u.path))
        LIB.keys.add(self.headers.get("x-api-key"))
        LIB.before(u.path)
        if (what := LIB.on.get(u.path)) and what(self) is not True:
            return
        if self.headers.get("x-api-key") != KEY:
            return self.no(401, f"Invalid API key {self.headers.get('x-api-key')}")
        m = re.fullmatch(r"/api/(?:assets|albums)/([0-9a-f-]{36})(/original)?", u.path)
        if u.path == "/api/search/metadata":
            return self.needs("asset.read") and self.search(json.loads(body))
        if u.path == "/api/api-keys/me":
            return self.no(404) if LIB.old else self.reply({"id": "x", "name": "nasby", "permissions": LIB.may})
        if u.path == "/api/users/me":
            return self.needs("user.read") and self.reply({"id": ME, "name": "Somebody", "email": "x@example.com"})
        if m and "/assets/" in u.path:
            a = LIB.assets.get(m[1])
            if not a:
                return self.no(400, "Not found or no asset.read access")
            if m[2]:
                return self.needs("asset.download") and self.reply(LIB.edited[m[1]] if q.get("edited") == "true" else LIB.data[m[1]])
            return self.needs("asset.read") and self.reply({k: v for k, v in a.items() if not k.startswith("_")})
        if u.path == "/api/albums":
            return self.needs("album.read") and self.reply([{k: v for k, v in a.items() if k != "_assets"} for a in LIB.albums.values()])
        if m:
            a = LIB.albums[m[1]]
            return self.needs("album.read") and self.reply({**{k: v for k, v in a.items() if k != "_assets"}, **({"assets": [LIB.assets[i] for i in a["_assets"]]} if LIB.old else {})})
        if u.path == "/api/people":
            return self.needs("person.read") and self.reply({"people": list(LIB.people.values()), "total": len(LIB.people), "hidden": 0, "hasNextPage": False})
        if u.path == "/api/faces":
            return self.needs("face.read") and self.reply(LIB.faces.get(q["id"], []))
        if u.path == "/api/tags":
            return self.needs("tag.read") and self.reply(LIB.tags)
        if u.path == "/api/shared-links":
            return self.needs("sharedLink.read") and self.reply(LIB.links)
        self.no(404)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = go

    def search(self, ask):
        if LIB.old and ("visibility" in ask or "cursor" in ask):
            return self.no(400, "property visibility should not exist")
        v = ask.get("visibility", None if LIB.old else "timeline")
        if v == "locked":
            return self.no(401, "Elevated permission is required")
        its = [a for a in LIB.assets.values() if (v is None or a["visibility"] == v) and (ask.get("withDeleted") or not a["isTrashed"])
               and ("albumIds" not in ask or any(a["id"] in LIB.albums[x]["_assets"] for x in ask["albumIds"]))]
        its.sort(key=lambda a: a["localDateTime"], reverse=ask.get("order") != "asc")
        size = min(ask["size"], LIB.page)
        at = int(ask["cursor"][2:]) if "cursor" in ask else (ask.get("page", 1) - 1) * size
        more = at + size < len(its)
        self.reply({"assets": {"items": its[at:at + size], "count": size, "nextPage": str(at // size + 2) if more else None,
                               **({} if LIB.old else {"nextCursor": f"c-{at + size}" if more else None})}})


Library.page = 1000


@pytest.fixture(scope="module")
def server():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


@pytest.fixture
def lib(server, nas, monkeypatch, tmp_path_factory):  # noqa: F811
    """A fresh Immich beside a fresh NAS. Afterwards: nothing but reading may have reached it, and the key is nowhere to be found."""
    global LIB
    from nasby import config, immich_import, importer
    LIB = Library()
    LIB.url = server
    LIB.state = tmp_path_factory.mktemp("state")
    monkeypatch.setattr(immich_import, "STATE_DIR", str(LIB.state))
    monkeypatch.setattr(immich_import, "_mine", None)
    monkeypatch.setattr(immich_import, "PAUSE", 0.01)
    monkeypatch.setattr(config, "IMMICH_URL", "")
    monkeypatch.setattr(config, "IMMICH_API_KEY", "")
    yield LIB
    immich_import._stop.set()
    assert importer._lock.acquire(timeout=20)
    importer._lock.release()
    assert all(m == "GET" or m == "POST" and p.startswith("/api/search/") for m, p in LIB.asked), [x for x in LIB.asked if x[0] != "GET"]
    nowhere(nas)


def nowhere(nas):  # noqa: F811
    """The key isn't in the database (which every backup has all of), nor in a reply, a log, the diagnostics or a settings file."""
    from nasby import configbackup, db
    with db.connect() as c:
        for t in c.execute("SELECT tablename AS t FROM pg_tables WHERE schemaname = 'public'").fetchall():
            n = c.execute(f'SELECT count(*) AS n FROM "{t["t"]}" x WHERE x::text LIKE %s', (f"%{KEY}%",)).fetchone()["n"]
            assert not n, t["t"]
        assert KEY not in json.dumps(configbackup.build(c), default=str)
    for url in ("/api/import/immich", "/api/import", "/api/diagnostics", "/api/activity", "/api/tasks", "/api/settings"):
        r = nas.api.get(url)
        assert r.status_code == 200 and KEY not in r.text, url


def rows(sql, *a):
    from nasby import db
    with db.connect() as c:
        r = c.execute(sql, a)
        return r.fetchall() if r.description else []


def get(t):
    r = t.get("/api/import/immich")
    assert r.status_code == 200, r.text
    return r.json()


def ended(t, seconds=60):
    """The status, once nothing is running any more."""
    from nasby import importer
    end = time.time() + seconds
    while time.time() < end:
        st = get(t)["status"]
        if st["state"] not in ("counting", "running") and not importer._lock.locked():
            return st
        time.sleep(0.02)
    raise AssertionError(st)


def count(t, status=200, **body):
    r = t.post("/api/import/immich/count", json={"url": LIB.url, "key": KEY, **body})
    assert r.status_code == status, r.text
    return ended(t) if status == 200 else r.json()["detail"]


def tree(nas, sub=""):  # noqa: F811
    top = nas.root / sub
    return {str(p.relative_to(top)): p.read_bytes() for p in top.rglob("*") if p.is_file()} if top.exists() else {}


def lock(*folders):
    from nasby import db
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(list(folders)))


# ---------------------------------------------------------------- the count
@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("page", [1000, 2])
def test_the_count_says_what_would_come_and_changes_nothing(nas, lib, old, page):  # noqa: F811
    lib.old, lib.page = old, page
    a = lib.add("A.jpg", exif={"latitude": 1.5, "longitude": 2.5, "rating": 4, "description": "At the lake"}, isFavorite=True)
    lib.add("B.mp4", clip(50), kind="VIDEO", visibility="archive")
    photo, moving = lib.live()
    lib.add("gone.jpg", isTrashed=True)
    lib.add("lost.jpg", isTrashed=True, isOffline=True)
    lib.add("theirs.jpg", owner=OTHER)
    nas.file("Photos/2024/A-copy.jpg", lib.data[a])
    lib.albums = {x: {"id": x, "albumName": n, "assetCount": 0, "albumUsers": [{"role": "owner", "user": {"id": o}}], "_assets": []}
                  for x, n, o in ((str(uuid.uuid4()), "Mine", ME), (str(uuid.uuid4()), "Theirs", OTHER))}
    lib.people = {"p": {"id": str(uuid.uuid4()), "name": "Emma"}, "q": {"id": str(uuid.uuid4()), "name": ""}}
    lib.tags, lib.links = [{"id": "t"}], [{"id": "l"}]
    before = tree(nas), rows("SELECT * FROM items ORDER BY id")
    st = count(nas.api)
    assert (tree(nas), rows("SELECT * FROM items ORDER BY id")) == before
    assert st["state"] == "counted", st
    n = st["counts"]
    size = {k: len(v) for k, v in lib.data.items()}
    assert {k: n[k] for k in ("photos", "videos", "archived", "favorites", "places", "stars", "descriptions", "albums", "people", "tags", "here", "new", "gone", "came")} == {
        "photos": 2, "videos": 1, "archived": 1, "favorites": 1, "places": 1, "stars": 1, "descriptions": 1, "albums": 1, "people": 1, "tags": 1, "here": 1, "new": 2, "gone": 0, "came": 0}
    b = next(i for i, x in lib.assets.items() if x["originalFileName"] == "B.mp4")
    assert n["need"] == size[b] + size[photo] + size[moving] and n["bytes"] == n["need"] + size[a] and n["free"] > 0
    left = {(x["what"], x["n"]) for x in st["left_out"]}
    assert {("trash", 1), ("missing", 1), ("others", 1), ("links", 1), ("comments", None)} <= left
    assert old or ("locked", None) in left
    assert st["missing"] == [] and st["key_kept"] and not st["can_go_on"]


def test_photos_in_immichs_own_storage_arent_here_already(nas, lib):  # noqa: F811
    """They go when Immich does. In a folder that it only looks at they stay, and count."""
    a, b = lib.add("A.jpg"), lib.add("B.jpg", path="/usr/src/app/upload/library/admin/2024/2024-05-01/B.jpg")
    c = lib.add("C.jpg", library=str(uuid.uuid4()), path="/mnt/photos/C.jpg")
    lib.assets[c]["checksum"] = base64.b64encode(hashlib.sha1(lib.data[c]).digest()).decode()
    d = lib.add("D.jpg")
    nas.file("docker/immich/" + lib.assets[a]["originalPath"].removeprefix("/usr/src/app/upload/"), lib.data[a])
    nas.file("docker/immich/library/admin/2024/2024-05-01/B.jpg", lib.data[b])
    nas.file("Pictures/C.jpg", lib.data[c])
    nas.file("docker/immich/library/other/2024/x.jpg", lib.data[d])         # somebody else's there has the same photo
    n = count(nas.api)["counts"]
    assert (n["in_immich"], n["here"], n["new"]) == (2, 1, 3)


def test_a_checksum_of_the_path_is_no_proof(nas, lib):  # noqa: F811
    c = lib.add("C.jpg", library=str(uuid.uuid4()), path="/mnt/photos/C.jpg")
    nas.file("Pictures/C.jpg", lib.data[c])
    n = count(nas.api)["counts"]
    assert (n["here"], n["new"], n["compare"]) == (0, 1, 1)


def test_only_a_real_whole_file_with_the_same_in_it_counts_as_here(nas, lib):  # noqa: F811
    a, b, c, d = (lib.add(f"{x}.jpg", picture(k) + b"=" * k) for k, x in enumerate("ABCD", 10))
    nas.file("P/other.jpg", lib.data[a][:-1] + b"!")                        # as big, and another
    (nas.root / "P/real.bin").write_bytes(lib.data[b])
    nas.file("P/link.jpg", lib.data[b])
    (nas.root / "P/link.jpg").unlink()
    os.symlink(nas.root / "P/real.bin", nas.root / "P/link.jpg")
    nas.file("P/away.jpg", lib.data[c])
    (nas.root / "P/away.jpg").unlink()
    i = nas.file("P/rotten.jpg", lib.data[d])
    rows("INSERT INTO integrity_issues (item_id, path, expected, found) VALUES (%s, 'P/rotten.jpg', 'a', 'b')", i)
    n = count(nas.api)["counts"]
    assert (n["here"], n["new"]) == (0, 4)


def test_what_an_account_may_not_see_isnt_told_and_doesnt_count(nas, lib):  # noqa: F811
    admin = nas.account("Dan", ALL, level="admin")
    names = ("Vault", "Users/Ann", "Users/Dan", "Photos")
    for k, where in enumerate(names):
        nas.file(f"{where}/x{k}.jpg", lib.data[lib.add(f"x{k}.jpg")])
    lock("Vault")
    st = count(nas.signin("Dan"))
    assert (st["counts"]["here"], st["counts"]["new"]) == (2, 2) and st["into"] == "Users/Dan/Photos/Imported/Immich" and st["who"] == f"user:{admin}"
    assert "Vault" not in json.dumps(get(nas.signin("Dan")))
    mine = count(nas.api)
    assert (mine["counts"]["here"], mine["counts"]["new"]) == (1, 3)            # in Photos: the others' private folders aren't the owner's to count on
    ann = count(nas.api, who=f"user:{nas.ann}")
    assert (ann["counts"]["here"], ann["counts"]["new"]) == (2, 2)              # hers, and Photos


def test_who_may_import_and_for_whom(nas, lib, monkeypatch):  # noqa: F811
    from nasby import config
    lib.add()
    dan = nas.account("Dan", ALL, level="admin")
    nas.account("Kim", ALL, folders=("Shared",))
    for name in ("Ann", "Bob", "Kim"):
        t = nas.signin(name)
        assert t.get("/api/import/immich").status_code == 403
        for what in ("count", "start", "cancel", "forget"):
            assert t.post(f"/api/import/immich/{what}", json={"url": lib.url, "key": KEY}).status_code == 403
    assert not lib.asked
    t = nas.signin("Dan")
    assert [a["who"] for a in get(t)["accounts"]] == [f"user:{dan}"]
    assert {a["who"] for a in get(nas.api)["accounts"]} >= {"owner", f"user:{nas.ann}", f"user:{dan}"}
    count(t, 403, who="owner")
    count(t, 403, who=f"user:{nas.ann}")
    count(nas.api, 404, who="user:999999")
    count(nas.api, 400, who="user:1; DROP")
    assert not lib.asked
    # the key in Settings is the owner's, and so are the photos behind it
    monkeypatch.setattr(config, "IMMICH_URL", lib.url)
    monkeypatch.setattr(config, "IMMICH_API_KEY", KEY)
    monkeypatch.setattr(config, "refresh", lambda *a, **k: None)
    assert get(t)["connected"] is None and get(nas.api)["connected"] == lib.url
    assert t.post("/api/import/immich/count", json={"url": lib.url}).status_code == 400 and not lib.asked
    assert nas.api.post("/api/import/immich/count", json={}).status_code == 200
    st = ended(nas.api)
    assert st["state"] == "counted" and not st["key_kept"]
    # and an Admin isn't told how the owner's goes, can't stop it, forget it or go on with it
    seen = get(t)
    assert seen["status"] is None
    assert t.post("/api/import/immich/forget").status_code == 200 and get(nas.api)["status"]["state"] == "counted"        # only what's theirs
    go = threading.Event()
    lib.before = lambda p: go.wait(20)
    try:
        assert nas.api.post("/api/import/immich/count", json={}).status_code == 200
        assert t.post("/api/import/immich/cancel").status_code == 409 and get(t)["status"] is None and get(t)["busy"]
    finally:
        go.set()
    assert ended(nas.api)["state"] == "counted"
    # but the owner sees an Admin's while it runs, and can stop it
    go.clear()
    try:
        assert t.post("/api/import/immich/count", json={"url": lib.url, "key": KEY}).status_code == 200
        st = get(nas.api)["status"]
        assert st["state"] == "counting" and st["who"] == f"user:{dan}" and not st["key_kept"]
        assert nas.api.post("/api/import/immich/cancel").status_code == 200
    finally:
        go.set()
    assert ended(t)["reason"] == "you" and get(nas.api)["status"]["state"] == "counted"


def test_a_kept_key_is_only_for_its_address_its_account_and_who_gave_it(nas, lib):  # noqa: F811
    nas.account("Dan", ALL, level="admin")
    dan = nas.signin("Dan")
    lib.add()
    count(nas.api)
    lib.keys.clear()
    for body in ({"url": "http://127.0.0.1:9"}, {"url": lib.url, "who": f"user:{nas.ann}"}):
        assert nas.api.post("/api/import/immich/count", json=body).status_code == 400
    assert dan.post("/api/import/immich/count", json={"url": lib.url}).status_code == 400 and not lib.keys
    assert nas.api.post("/api/import/immich/count", json={}).status_code == 200
    assert ended(nas.api)["state"] == "counted" and lib.keys == {KEY}
    f = lib.state / "immich-import.json"
    assert f.stat().st_mode & 0o777 == 0o600
    assert nas.api.post("/api/import/immich/forget").status_code == 200
    assert not list(lib.state.iterdir()) and not rows("SELECT 1 FROM immich_assets") and get(nas.api)["status"] is None
    assert nas.api.post("/api/import/immich/count", json={"url": lib.url}).status_code == 400


def test_the_key_doesnt_follow_to_another_address(nas, lib):  # noqa: F811
    hits = []

    class Else(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            hits.append(self.headers.get("x-api-key"))
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")
        do_POST = do_GET
    s = ThreadingHTTPServer(("127.0.0.1", 0), Else)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def on(h):
        h.send_response(307); h.send_header("Location", f"http://127.0.0.1:{s.server_address[1]}{h.path}"); h.send_header("Content-Length", "0"); h.end_headers()
    for path in ("/api/api-keys/me", "/api/search/metadata"):
        lib.on = {path: on}
        st = count(nas.api)
        assert st["state"] == "failed" and st["reason"] == "away" and "another address" in st["message"]
    s.shutdown()
    assert hits == []


@pytest.mark.parametrize("url", ["http://169.254.169.254", "ftp://nas", "http://name:secret@nas", "http://nas:abc", "http://my nas"])
def test_addresses_nobody_may_ask(nas, lib, url):  # noqa: F811
    count(nas.api, 400, url=url)


@pytest.mark.parametrize("key", ["with a space", "clé", "a\nb"])
def test_a_key_that_cant_be_one(nas, lib, key):  # noqa: F811
    assert key not in count(nas.api, 400, key=key)


def test_a_refused_key_and_missing_permissions_are_said_by_name(nas, lib):  # noqa: F811
    lib.add()
    st = count(nas.api, key="Another-Key")
    assert st["state"] == "failed" and st["reason"] == "refused" and "Another-Key" not in json.dumps(st)
    for old in (False, True):                   # one that says what a key may do, and one where it's only found out
        for p in ("user.read", "asset.read", "asset.download"):
            lib.old, lib.may = old, [x for x in EVERYTHING if x != p]
            st = count(nas.api)
            assert st["state"] == "failed" and st["reason"] == "refused" and p in st["message"], (old, p, st)
        lib.may = [x for x in EVERYTHING if x not in ("album.read", "person.read")]
        st = count(nas.api)
        assert st["state"] == "counted" and st["counts"]["albums"] is None and st["counts"]["people"] is None
        assert {(m["permission"], m["needed"]) for m in st["missing"]} == {("album.read", False), ("person.read", False)}


def test_immich_isnt_there_or_isnt_immich(nas, lib, monkeypatch):  # noqa: F811
    from nasby import immich_import
    monkeypatch.setattr(immich_import, "WAIT", (1, 0.3))
    st = count(nas.api, url="http://127.0.0.1:9")
    assert st["state"] == "failed" and st["reason"] == "away"
    lib.on = {"/api/users/me": lambda h: h.reply(b"<html>Welcome</html>")}
    assert "isn't Immich" in count(nas.api)["message"]
    lib.on = {"/api/search/metadata": lambda h: h.no(500)}
    assert count(nas.api)["state"] == "failed"
    lib.on = {"/api/search/metadata": lambda h: time.sleep(1.5)}               # takes the question, and says nothing
    began = time.time()
    assert count(nas.api)["reason"] == "away" and time.time() - began < 15


def test_a_list_that_goes_round_in_a_circle_ends(nas, lib):  # noqa: F811
    i = lib.add()
    lib.on = {"/api/search/metadata": lambda h: h.reply({"assets": {"items": [lib.assets[i]], "nextCursor": "same", "nextPage": None}})}
    st = count(nas.api)
    assert st["state"] == "failed" and st["reason"] == "immich"


def test_one_import_at_a_time_and_stop(nas, lib):  # noqa: F811
    from nasby import importer
    lib.add()
    go = threading.Event()
    lib.on = {"/api/search/metadata": lambda h: go.wait(10)}
    assert nas.api.post("/api/import/immich/count", json={"url": lib.url, "key": KEY}).status_code == 200
    while not any(p == "/api/search/metadata" for _, p in lib.asked):
        time.sleep(0.01)
    assert get(nas.api)["busy"] and get(nas.api)["status"]["state"] == "counting"
    count(nas.api, 409)
    (nas.root / "Takeout.zip").write_bytes(b"x")
    assert nas.api.post("/api/import", json={"paths": ["Takeout.zip"]}).status_code == 409
    assert nas.api.post("/api/import/immich/forget").status_code == 409
    assert nas.api.post("/api/import/immich/cancel").status_code == 200
    go.set()
    st = ended(nas.api)
    assert st["state"] == "failed" and st["reason"] == "you" and not importer._lock.locked()


def test_cut_off_by_a_restart(nas, lib):  # noqa: F811
    from nasby import db, immich_import, importer
    count(nas.api)
    with db.connect() as c:
        st = immich_import.status(c)
        immich_import._save(c, {**st, "state": "counting"})
        importer.at_start()
        immich_import.at_start()
        assert immich_import.status(c)["reason"] == "restart" and immich_import.status(c)["state"] == "failed"
    immich_import._mine = None                  # a new process reads the key from its file
    assert nas.api.post("/api/import/immich/count", json={}).status_code == 200
    assert ended(nas.api)["state"] == "counted"


# ---------------------------------------------------------------- the copy
INTO = "Photos/Imported/Immich"


def start(t, status=200, **body):
    r = t.post("/api/import/immich/start", json={"url": LIB.url, "key": KEY, **body})
    assert r.status_code == status, r.text
    return ended(t) if status == 200 else r.json()["detail"]


def on(t, **body):
    """Goes on, or runs again, with nothing but what's kept."""
    r = t.post("/api/import/immich/start", json=body)
    assert r.status_code == 200, r.text
    return ended(t)


def came(nas, sub=INTO):  # noqa: F811
    return tree(nas, sub)


def whole(nas):  # noqa: F811
    """Nothing half done is left: no hidden file, nobody on the way, and the index has what's on the disk."""
    left = [str(p) for p in nas.root.rglob(".nasby-*")]
    assert not left and not rows("SELECT * FROM photo_sends"), left


def states():
    return {r["asset"]: r["state"] for r in rows("SELECT asset, state FROM immich_assets WHERE kind <> 'clip'")}


def test_everything_comes_whole_and_once(nas, lib):  # noqa: F811
    a = lib.add("A.jpg", taken="2023-07-04T22:30:00", exif={"timeZone": "Asia/Tokyo"})
    b = lib.add("film.mp4", clip(50), kind="VIDEO", taken="2021-01-15T00:00:10")
    here = lib.add("here.jpg")
    nas.file("Mine/there.jpg", lib.data[here])
    before = tree(nas)
    st = start(nas.api)
    assert st["state"] == "done" and (st["copied"], st["found"], st["problem_total"]) == (2, 1, 0), st
    assert "Nothing in Immich was changed" in st["message"]
    assert came(nas) == {"2023/07/A.jpg": lib.data[a], "2021/01/film.mp4": lib.data[b]}
    assert {k: v for k, v in tree(nas).items() if k in before} == before
    f = nas.root / INTO / "2023/07/A.jpg"
    assert time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(f.stat().st_mtime)) == "2023-07-04T22:30:00"      # by the clock where it was taken
    assert {r["path"] for r in rows("SELECT path FROM items WHERE path LIKE %s", INTO + "%")} == {f"{INTO}/2023/07/A.jpg", f"{INTO}/2021/01/film.mp4"}
    assert states() == {a: "done", b: "done", here: "there"}
    whole(nas)
    # everything came, so the key is gone; and it's in the activity, once for all of them
    assert not list(lib.state.iterdir()) and not st["key_kept"]
    acts = json.dumps(nas.api.get("/api/activity").json())
    assert acts.count("Import from Immich") == 1 and "Uploaded" not in acts
    # again: nothing new, and nothing is even asked for
    lib.asked.clear()
    new = lib.add("B.jpg")
    everything = tree(nas)
    st = start(nas.api)
    assert (st["copied"], st["found"], st["counts"]["new"], st["counts"]["came"]) == (1, 0, 1, 3)
    assert {k: v for k, v in tree(nas).items() if k in everything} == everything and len(tree(nas)) == len(everything) + 1
    assert {p for _, p in lib.asked if "/original" in p} == {f"/api/assets/{new}/original"}


def test_a_live_photo_and_an_edit_come_together(nas, lib):  # noqa: F811
    photo, moving = lib.live("IMG_7.HEIC")
    e = lib.add("E.jpg", isEdited=True)
    lib.edited[e] = picture(99, (30, 30))
    st = start(nas.api)
    assert st["state"] == "done" and st["copied"] == 2, st
    assert came(nas, INTO + "/2024/05") == {"IMG_7.HEIC": lib.data[photo], "IMG_7.MOV": lib.data[moving], "E.jpg": lib.data[e], "E-edited.jpg": lib.edited[e]}


def test_half_a_live_photo_here_gets_its_other_half(nas, lib):  # noqa: F811
    lib.live("IMG_7.HEIC")
    p = lib.add("x")        # only so that the numbers of the pictures differ
    del lib.assets[p]
    photo = next(i for i, a in lib.assets.items() if a["livePhotoVideoId"])
    nas.file("Mine/renamed.HEIC", lib.data[photo])
    st = start(nas.api)
    assert st["state"] == "done" and came(nas) == {}
    assert set(tree(nas, "Mine")) == {"renamed.HEIC", "renamed.MOV"}


def test_a_moving_half_that_immich_lost_is_said_and_tried_again(nas, lib):  # noqa: F811
    photo, moving = lib.live("IMG_7.HEIC")
    e = lib.add("E.jpg", isEdited=True)
    lib.edited[e] = b"not a picture"
    lib.on = {f"/api/assets/{moving}/original": lambda h: h.no(404)}
    st = start(nas.api)
    assert st["problem_total"] == 2 and {p["name"] for p in st["problems"]} == {"IMG_7.HEIC", "E.jpg"} and st["key_kept"]
    assert set(states().values()) == {"part"} and set(came(nas, INTO + "/2024/05")) == {"IMG_7.HEIC", "E.jpg"}
    st = on(nas.api)                            # still not there: nothing comes twice
    assert st["problem_total"] == 2 and set(came(nas, INTO + "/2024/05")) == {"IMG_7.HEIC", "E.jpg"}
    lib.on, lib.edited[e] = {}, picture(98)
    st = on(nas.api)
    assert st["problem_total"] == 0 and set(states().values()) == {"done"}
    assert set(came(nas, INTO + "/2024/05")) == {"IMG_7.HEIC", "IMG_7.MOV", "E.jpg", "E-edited.jpg"}
    whole(nas)


def test_an_edit_survives_a_lost_moving_half(nas, lib):  # noqa: F811
    photo, moving = lib.live("IMG_7.HEIC", isEdited=True)
    lib.edited[photo] = picture(97)
    lib.on = {f"/api/assets/{moving}/original": lambda h: h.no(404)}
    start(nas.api)
    assert set(came(nas, INTO + "/2024/05")) == {"IMG_7.HEIC", "IMG_E7.jpg"}         # (as an iPhone calls them)


def test_two_photos_of_one_name_both_come(nas, lib):  # noqa: F811
    a, b = lib.add("IMG_1.jpg"), lib.add("IMG_1.jpg")
    c = lib.add("img_1.JPG")
    mine = nas.file(f"{INTO}/2024/05/IMG_1.jpg", b"another one of the same name")
    assert start(nas.api)["copied"] == 3
    out = came(nas, INTO + "/2024/05")
    assert out.pop("IMG_1.jpg") == b"another one of the same name" and mine
    assert sorted(out.values()) == sorted(lib.data[i] for i in (a, b, c)) and len({k.lower() for k in out}) == 3


@pytest.mark.parametrize("name", ["../../evil.jpg", "/etc/evil.jpg", "..", ".hidden.jpg", "a\nb\x00\x1b.jpg", "x" * 300 + ".jpg", "é" * 200 + ".jpg", "..\\..\\evil.jpg", "no ending", "", "evil.html",
                                  ".nasby-upload-abcdefgh", "Thumbs.db", "CON.jpg "])
def test_names_that_try_something(nas, lib, name):  # noqa: F811
    i = lib.add(name)
    before = tree(nas)
    outside = set(os.listdir(nas.root.parent))
    st = start(nas.api)
    assert st["state"] == "done" and st["copied"] == 1, st
    new = {k: v for k, v in tree(nas).items() if k not in before}
    assert set(os.listdir(nas.root.parent)) == outside
    (where, data), = new.items()
    assert data == lib.data[i] and os.path.dirname(where) == f"{INTO}/2024/05"
    leaf = os.path.basename(where)
    assert not leaf.startswith(".") and leaf.lower().endswith(".jpg") and len(leaf.encode()) <= 255 and not re.search(r"[\x00-\x1f\\/]", leaf)
    assert rows("SELECT 1 FROM items WHERE path = %s", where)


def test_dates_nobody_can_mean(nas, lib):  # noqa: F811
    for n, d in enumerate(("0001-01-01T00:00:00", "9999-12-31T23:59:59", "garbage")):
        i = lib.add(f"{n}.jpg")
        lib.assets[i]["localDateTime"] = lib.assets[i]["fileCreatedAt"] = d
    assert start(nas.api)["copied"] == 3 and set(came(nas)) == {"Undated/0.jpg", "Undated/1.jpg", "Undated/2.jpg"}


def cut(n):
    """Answers with a file that breaks off after n bytes."""
    def go(h):
        i = h.path.split("/")[3]
        d = LIB.data[i]
        h.send_response(200); h.send_header("Content-Length", str(len(d))); h.end_headers()
        h.wfile.write(d[:n]); h.wfile.flush(); h.close_connection = True
        h.connection.shutdown(2)
    return go


@pytest.mark.parametrize("what, why", [
    (lambda h: h.reply(LIB.data[h.path.split("/")[3]][:-1] + b"?"), "checksum"), (cut(500), "broke off"), (lambda h: h.no(404), "any more"), (lambda h: h.no(500), "error"),
    (lambda h: h.reply(b""), "empty")])
def test_one_that_cant_come_doesnt_stop_the_rest(nas, lib, what, why):  # noqa: F811
    bad, good = lib.add("bad.jpg"), lib.add("good.jpg")
    lib.on = {f"/api/assets/{bad}/original": what}
    st = start(nas.api)
    assert st["state"] == "done" and st["copied"] == 1 and st["problem_total"] == 1 and st["problems"][0]["name"] == "bad.jpg" and why in st["problems"][0]["why"], st
    assert list(came(nas).values()) == [lib.data[good]] and st["key_kept"]
    whole(nas)
    lib.on = {}
    st = on(nas.api)
    assert st["copied"] == 1 and st["problem_total"] == 0 and sorted(came(nas).values()) == sorted([lib.data[bad], lib.data[good]])


def test_broken_off_once_is_simply_fetched_again(nas, lib):  # noqa: F811
    i, n = lib.add("a.jpg"), []

    def once(h):
        n.append(1)
        return True if len(n) > 1 + 1 else cut(100)(h)          # (the first is only to see whether the key may)
    lib.on = {f"/api/assets/{i}/original": once}
    assert start(nas.api)["problem_total"] == 0 and list(came(nas).values()) == [lib.data[i]]


@pytest.mark.parametrize("code, reason", [(401, "refused"), (403, "refused"), (307, "away"), (None, "away"), (500, "immich")])
def test_it_stops_says_why_and_goes_on(nas, lib, code, reason, monkeypatch):  # noqa: F811
    from nasby import immich_import
    monkeypatch.setattr(immich_import, "IN_A_ROW", 2)
    monkeypatch.setattr(immich_import, "WAIT", (1, 0.3))
    for n in range(5):
        lib.add(f"{n}.jpg")
    got = []

    def before(path):
        if path.endswith("/original"):
            got.append(path)
        if len(got) > 3:
            lib.on = dict.fromkeys([*(f"/api/assets/{i}/original" for i in lib.assets), *(["/api/users/me"] if code is None else [])], trouble)

    def trouble(h):
        if code is None:
            return time.sleep(0.8)
        if code == 307:
            h.send_response(307); h.send_header("Location", "http://127.0.0.1:9/"); h.send_header("Content-Length", "0"); h.end_headers()
            return None
        h.no(code, "Missing required permission: asset.download")
    lib.before = before
    st = start(nas.api)
    assert st["state"] == "stopped" and st["reason"] == reason and 0 < st["done"] < 5, st
    assert len(came(nas)) == 2
    whole(nas)
    lib.before, lib.on = lambda p: None, {}
    st = on(nas.api)
    assert st["state"] == "done" and st["copied"] == 3 and sorted(came(nas).values()) == sorted(lib.data.values())
    whole(nas)


class Cut(BaseException):
    """The power goes out."""


@pytest.mark.parametrize("where", ["fetching", "checked", "naming", "named", "indexed"])
def test_cut_off_at_any_moment(nas, lib, where, monkeypatch):  # noqa: F811
    """Nothing tidies up then. The next run leaves no half a photo and none twice."""
    from nasby import db, immich_import, photo_backup
    photo, moving = lib.live("IMG_7.HEIC")
    lib.add("x.jpg")

    def boom(*a, **k):
        raise Cut()

    def after(f, n=1):
        seen = []

        def go(*a, **k):
            seen.append(1)
            out = f(*a, **k)
            if len(seen) == n:
                raise Cut()
            return out
        return go
    with monkeypatch.context() as m:
        m.setattr(immich_import, "_drop", boom)
        m.setattr(photo_backup, "_take_back", lambda *a: None)
        if where == "fetching":
            m.setattr(immich_import, "_sums", boom)
        elif where == "checked":
            m.setattr(immich_import.Copy, "place", boom)
        elif where == "naming":
            m.setattr(photo_backup, "_name_new", after(photo_backup._name_new))
        elif where == "named":
            m.setattr(photo_backup, "_record", boom)
        else:
            m.setattr(immich_import, "_came", boom)
        kept = {"url": lib.url, "key": KEY, "who": "owner", "into": None, "by": "owner"}
        immich_import._keep(kept)
        immich_import._stop.clear()
        st = immich_import._begun("running", kept, "Owner", INTO, "")
        with db.connect() as c, pytest.raises(Cut):
            immich_import._save(c, st)
            immich_import._work(c, st, kept, False)
    assert rows("SELECT * FROM photo_sends")
    with db.connect() as c:
        immich_import.settle(c)
        assert immich_import.status(c)["state"] == "stopped" and immich_import.status(c)["reason"] == "restart"
        if where in ("naming", "named"):
            photo_backup.settle(c)
    immich_import._mine = None
    assert get(nas.api)["status"]["can_go_on"]
    st = on(nas.api)
    assert st["state"] == "done" and st["problem_total"] == 0, st
    assert came(nas, INTO + "/2024/05") == {"IMG_7.HEIC": lib.data[photo], "IMG_7.MOV": lib.data[moving], "x.jpg": next(v for k, v in lib.data.items() if k not in (photo, moving))}
    whole(nas)


class Gone(BaseException):
    """Nasby is gone: nothing that comes after is done."""


def crash(monkeypatch, body=None, by="owner", n=0, t=None, press=False):
    """An import by this account that ends after n photos as if the power had gone, and then a new Nasby."""
    from nasby import db, immich_import, importer
    real, left = immich_import.Copy.one, [n]

    def one(self, a):
        if not left[0]:
            if press:
                assert t.post("/api/import/immich/cancel").status_code == 200
            raise Gone()
        left[0] -= 1
        return real(self, a)
    save = immich_import._save
    with monkeypatch.context() as m:
        m.setattr(immich_import.Copy, "one", one)
        m.setattr(threading, "excepthook", lambda a: None)
        if body is None:
            immich_import.at_start()
        else:
            assert t.post("/api/import/immich/start", json=body).status_code == 200
        end = time.time() + 60
        while any(x.name == "immich-import" for x in threading.enumerate()):
            assert time.time() < end
            time.sleep(0.01)
    assert not importer._lock.locked() and immich_import._save is save
    immich_import._mine = None
    immich_import._stop.clear()
    with db.connect() as c:
        return immich_import.status(c, by)


def restart(t):
    from nasby import immich_import
    immich_import.at_start()
    while any(x.name == "immich-import" for x in threading.enumerate()):
        time.sleep(0.01)
    return get(t)["status"]


def test_it_goes_on_by_itself_after_a_restart(nas, lib, monkeypatch):  # noqa: F811
    ids = [lib.add(f"{n}.jpg") for n in range(4)]
    st = crash(monkeypatch, {"url": lib.url, "key": KEY}, t=nas.api, n=2)
    assert st["state"] == "running" and sorted(states().values()) == ["done", "done", "new", "new"]
    st = restart(nas.api)
    assert st["state"] == "done" and st["copied"] == 2 and not {"far", "tries", "by"} & set(st)
    assert sorted(came(nas).values()) == sorted(lib.data[i] for i in ids)
    assert restart(nas.api) == st                               # and then it's over


def test_a_photo_that_nasby_goes_down_over_isnt_tried_for_ever(nas, lib, monkeypatch):  # noqa: F811
    for n in range(4):
        lib.add(f"{n}.jpg")
    crash(monkeypatch, {"url": lib.url, "key": KEY}, t=nas.api, n=1)
    assert crash(monkeypatch, n=0)["tries"] == 0                # one had come since the start
    assert crash(monkeypatch, n=1)["tries"] == 1                # none since
    assert crash(monkeypatch, n=0)["tries"] == 0                # one more, so it counts anew
    assert crash(monkeypatch, n=0)["tries"] == 1
    lib.asked.clear()
    st = restart(nas.api)
    assert (st["state"], st["reason"], st["can_go_on"]) == ("stopped", "restart", True) and "twice" in st["message"] and not lib.asked
    assert restart(nas.api)["state"] == "stopped" and not lib.asked         # nor the time after that
    assert on(nas.api)["state"] == "done" and len(came(nas)) == 4           # but for the person it goes on


def test_a_stop_by_the_person_stays_one_after_a_restart(nas, lib, monkeypatch):  # noqa: F811
    for n in range(3):
        lib.add(f"{n}.jpg")
    # Stop was pressed, and Nasby was gone before that was heard
    assert crash(monkeypatch, {"url": lib.url, "key": KEY}, t=nas.api, n=1, press=True)["state"] == "running"
    lib.asked.clear()
    for _ in range(2):
        st = restart(nas.api)
        assert (st["state"], st["reason"], st["can_go_on"]) == ("stopped", "you", True) and not lib.asked
    assert on(nas.api)["state"] == "done"


@pytest.mark.parametrize("what", ["forgotten", "no admin", "a count", "the folder is locked"])
def test_when_it_doesnt_go_on_by_itself(nas, lib, monkeypatch, what):  # noqa: F811
    from nasby import db, immich_import
    dan = nas.account("Dan", ALL, level="admin")
    t = nas.signin("Dan")
    for n in range(3):
        lib.add(f"{n}.jpg")
    crash(monkeypatch, {"url": lib.url, "key": KEY, "into": "Photos/New"}, by=f"user:{dan}", t=t, n=1)
    if what == "forgotten":
        immich_import._forget(f"user:{dan}")
    elif what == "no admin":
        rows("UPDATE users SET level = 'editor' WHERE id = %s", dan)
    elif what == "a count":
        with db.connect() as c:
            immich_import._save(c, {**immich_import.status(c, f"user:{dan}"), "state": "counting"})
    else:
        lock("Photos/New")
    lib.asked.clear()
    immich_import.at_start()
    while any(x.name == "immich-import" for x in threading.enumerate()):
        time.sleep(0.01)
    with db.connect() as c:
        st = immich_import.status(c, f"user:{dan}")
    assert not [p for _, p in lib.asked if p.endswith("/original")][1:] and len([s for s in states().values() if s == "done"]) == 1      # (one is asked for to see that the key may)
    assert (st["state"], st["reason"]) == (("failed", "restart") if what == "a count" else ("stopped", "folder") if "locked" in what else ("stopped", "restart"))


def test_two_that_were_cut_off_go_on_one_after_the_other(nas, lib, monkeypatch):  # noqa: F811
    from nasby import db, immich_import
    dan = nas.account("Dan", ALL, level="admin")
    t = nas.signin("Dan")
    for n in range(3):
        lib.add(f"{n}.jpg")
    crash(monkeypatch, {"url": lib.url, "key": KEY}, t=nas.api, n=1)
    with db.connect() as c:
        immich_import.settle(c)
    crash(monkeypatch, {"url": lib.url, "key": KEY}, by=f"user:{dan}", t=t, n=1)
    assert restart(nas.api)["state"] == "done" and get(t)["status"]["state"] == "done"
    assert {r["who"] for r in rows("SELECT DISTINCT who FROM immich_assets WHERE state IN ('done', 'there')")} == {"owner", f"user:{dan}"}


def test_after_a_restart_it_waits_for_immich(nas, lib, monkeypatch):  # noqa: F811
    """The whole NAS was restarted, and Immich takes longer than Nasby."""
    from nasby import immich_import
    for n in range(3):
        lib.add(f"{n}.jpg")
    crash(monkeypatch, {"url": lib.url, "key": KEY}, t=nas.api, n=1)
    lib.on = {"/api/users/me": lambda h: h.no(502)}
    immich_import.at_start()
    end = time.time() + 30
    while "Waiting to go on" not in get(nas.api)["status"]["message"]:
        assert time.time() < end
        time.sleep(0.05)
    lib.on = {}
    assert ended(nas.api)["state"] == "done"


# ---------------------------------------------------------------- whose key
def test_the_key_in_settings_is_only_for_the_owners_own_photos(nas, lib, monkeypatch):  # noqa: F811
    from nasby import config
    monkeypatch.setattr(config, "IMMICH_URL", lib.url)
    monkeypatch.setattr(config, "IMMICH_API_KEY", KEY)
    monkeypatch.setattr(config, "refresh", lambda *a, **k: None)
    lib.add()
    for body in ({}, {"url": lib.url}, {"connected": True}):
        r = nas.api.post("/api/import/immich/start", json={"who": f"user:{nas.ann}", **body})
        assert r.status_code == 400 and "your own photos" in r.json()["detail"], (body, r.text)
    assert not lib.asked and not rows("SELECT 1 FROM immich_assets")
    assert count(nas.api, who=f"user:{nas.ann}", key=KEY)["state"] == "counted"
    assert on(nas.api)["who"] == f"user:{nas.ann}"               # with the key that was typed for her, that's as it was


def test_the_one_in_settings_is_used_when_its_said(nas, lib, monkeypatch):  # noqa: F811
    """A key that was typed before for the same address can be somebody else's."""
    from nasby import config, immich_import
    lib.add()
    lib.on = {"/api/search/metadata": lambda h: h.no(500)}
    assert start(nas.api, key="typed", status=200)["state"] == "stopped"
    lib.on = {}
    monkeypatch.setattr(config, "IMMICH_URL", lib.url)
    monkeypatch.setattr(config, "IMMICH_API_KEY", KEY)
    monkeypatch.setattr(config, "refresh", lambda *a, **k: None)
    lib.keys.clear()
    on(nas.api)
    assert lib.keys == {"typed"}                                  # nothing said: it goes on with what it had
    lib.keys.clear()
    assert nas.api.post("/api/import/immich/count", json={"connected": True}).status_code == 200
    assert ended(nas.api)["state"] == "counted" and lib.keys == {KEY} and immich_import._kept("owner")["key"] is None
    lib.keys.clear()
    assert on(nas.api)["state"] == "done" and lib.keys == {KEY}   # and so does what follows that count
    monkeypatch.setattr(config, "IMMICH_API_KEY", "")
    assert nas.api.post("/api/import/immich/count", json={"connected": True}).status_code == 400


def test_a_count_doesnt_speak_of_what_came(nas, lib, monkeypatch):  # noqa: F811
    from nasby import immich_import
    st = count(nas.api, url="http://127.0.0.1:9")
    assert st["reason"] == "away" and "Count again once it's back" in st["message"] and "came" not in st["message"] and "Go on" not in st["message"]
    for m in (immich_import.FULL, "Stopped. What came stays"):
        assert "came" not in immich_import._for_a_count(m)


def test_what_is_waiting_is_counted_by_photos_that_are_there(nas, lib, monkeypatch):  # noqa: F811
    """Each photo once, whatever number it has in Immich, and none that's gone."""
    for n in range(3):
        lib.add(f"{n}.jpg")
    st = start(nas.api)
    assert st["waiting_details"] == 3
    rows("""INSERT INTO immich_assets (who, round, asset, kind, state, size, library, edited, lies, item_id, known)
            SELECT who, 'old', gen_random_uuid()::text, kind, state, size, library, edited, lies, item_id, known FROM immich_assets, generate_series(1, 5)""")
    assert get(nas.api)["status"]["waiting_details"] == 3
    rows("DELETE FROM items WHERE name = '0.jpg'")
    assert get(nas.api)["status"]["waiting_details"] == 2
    read_by_the_worker(nas)
    assert get(nas.api)["status"]["waiting_details"] == 0


def test_how_many_people_have_their_name_here(nas, lib, monkeypatch):  # noqa: F811
    L, R = (0.1, 0.2, 0.1, 0.2), (0.6, 0.2, 0.1, 0.2)
    emma, otto, mia = (str(uuid.uuid4()) for _ in range(3))
    lib.people = {i: {"id": i, "name": n} for i, n in ((emma, "Emma"), (otto, "Otto"), (mia, "Mia"))}
    a = lib.add("a.jpg")
    lib.faces[a] = [face("Emma", L, emma), face("Otto", R, otto)]
    st = start(nas.api)
    assert (st["people_here"], st["counts"]["people"]) == (0, 3)
    f = found(f"{INTO}/2024/05/a.jpg", L)
    names_laid(monkeypatch)
    assert get(nas.api)["status"]["people_here"] == 1
    nas.api.put(f"/api/people/{who_is(f)['id']}", json={"name": ""})
    assert get(nas.api)["status"]["people_here"] == 0


def test_stop_in_the_middle_of_a_file(nas, lib):  # noqa: F811
    i = lib.add("big.mp4", clip(1) * 2000, kind="VIDEO")
    there, go = threading.Event(), threading.Event()

    def slow(h):
        d = LIB.data[i]
        h.send_response(200); h.send_header("Content-Length", str(len(d))); h.end_headers()
        h.wfile.write(d[:1 << 20]); h.wfile.flush(); there.set(); go.wait(10)
        try:
            h.wfile.write(d[1 << 20:])
        except OSError:
            pass
    n = []
    lib.on = {f"/api/assets/{i}/original": lambda h: n.append(1) or (True if len(n) == 1 else slow(h))}
    assert nas.api.post("/api/import/immich/start", json={"url": lib.url, "key": KEY}).status_code == 200
    assert there.wait(20)
    there.clear()
    now = get(nas.api)["status"]
    assert now["state"] == "running" and now["total"] == 1
    assert nas.api.post("/api/import/immich/cancel").status_code == 200
    go.set()
    st = ended(nas.api)
    assert st["state"] == "stopped" and st["reason"] == "you" and st["can_go_on"] and came(nas) == {}
    whole(nas)
    lib.on = {}
    assert on(nas.api)["copied"] == 1 and list(came(nas).values()) == [lib.data[i]]


def test_one_that_only_trickles_isnt_waited_for_for_ever(nas, lib, monkeypatch):  # noqa: F811
    from nasby import immich_import
    monkeypatch.setattr(immich_import, "SLOW", (0.3, 1000))
    i = lib.add("slow.jpg")

    def drip(h):
        d = LIB.data[i]
        h.send_response(200); h.send_header("Content-Length", str(len(d))); h.end_headers()
        try:
            for k in range(300):
                h.wfile.write(d[k:k + 1]); h.wfile.flush(); time.sleep(0.05)
        except OSError:
            pass
        h.close_connection = True
    lib.on = {f"/api/assets/{i}/original": drip}
    began = time.time()
    st = start(nas.api)
    assert st["problem_total"] == 1 and time.time() - began < 12


def test_a_full_disk(nas, lib, monkeypatch):  # noqa: F811
    from nasby import immich_import
    real = immich_import.shutil.disk_usage
    for n in range(3):
        lib.add(f"{n}.jpg")
    monkeypatch.setattr(immich_import.shutil, "disk_usage", lambda p: real(p)._replace(free=(1 << 30) + 100))
    st = start(nas.api)
    assert st["state"] == "stopped" and st["reason"] == "full" and came(nas) == {} and st["message"].startswith("It needs") and st["done"] == 0
    monkeypatch.setattr(immich_import.shutil, "disk_usage", real)
    # it fills up while it runs
    sums, n = immich_import._sums, []

    def full(path):
        n.append(1)
        if len(n) > 1:
            raise OSError(28, "No space left on device")
        return sums(path)
    monkeypatch.setattr(immich_import, "_sums", full)
    st = on(nas.api)
    assert st["state"] == "stopped" and st["reason"] == "full" and len(came(nas)) == 1 and "No space" not in st["message"]
    whole(nas)
    monkeypatch.setattr(immich_import, "_sums", sums)
    assert on(nas.api)["copied"] == 2 and sorted(came(nas).values()) == sorted(lib.data.values())


def test_the_drive_goes_away(nas, lib, monkeypatch):  # noqa: F811
    from nasby import files, storage
    for n in range(3):
        lib.add(f"{n}.jpg")
    gone = []
    monkeypatch.setattr(storage, "not_there", lambda c, p: "The drive isn't there" if gone else None)
    its_there = files._its_there

    def there(c, full):
        if gone:
            raise files.HTTPException(*files.AWAY)
        return its_there(c, full)
    monkeypatch.setattr(files, "_its_there", there)
    n = []
    lib.before = lambda p: p.endswith("/original") and (n.append(1) or len(n) == 3 and gone.append(1))
    st = start(nas.api)
    assert st["state"] == "stopped" and st["reason"] == "drive", st
    hidden = [os.path.basename(p) for p in came(nas) if "/.nasby-" in p]
    assert len(came(nas)) - len(hidden) == 1 and hidden == [r["tmp"] for r in rows("SELECT tmp FROM photo_send_parts")]       # what's left on the drive is known
    before = states()
    assert "failed" not in before.values()
    gone.clear()
    assert on(nas.api)["copied"] == 2 and sorted(came(nas).values()) == sorted(lib.data.values())
    whole(nas)


def test_deleted_or_moved_here_isnt_brought_again(nas, lib):  # noqa: F811
    from nasby import accounts, db, organize
    a, b, c_, d = (lib.add(f"{x}.jpg") for x in "abcd")
    nas.file("Mine/d.jpg", lib.data[d])
    start(nas.api)
    at = {r["name"]: r["id"] for r in rows("SELECT id, name FROM items WHERE path LIKE %s OR path = 'Mine/d.jpg'", INTO + "%")}
    (nas.root / INTO / "2024/05/a.jpg").unlink()
    (nas.root / "Mine/d.jpg").unlink()
    rows("DELETE FROM items WHERE id = ANY(%s)", [at["a.jpg"], at["d.jpg"]])
    assert nas.api.post("/api/fs/trash", json={"paths": [f"{INTO}/2024/05/c.jpg"]}).status_code in (200, 404, 405)
    with db.connect() as c:
        tok = accounts.CURRENT.set(accounts.OWNER)
        try:
            organize.move(c, f"{INTO}/2024/05/b.jpg", "Mine/other.jpg")
        finally:
            accounts.CURRENT.reset(tok)
    before = tree(nas)
    lib.asked.clear()
    st = start(nas.api)
    assert st["state"] == "done" and (st["copied"], st["found"]) == (0, 0) and st["counts"]["gone"] >= 2 and "deleted here since" in st["message"], st
    assert tree(nas) == before and not any("/original" in p for _, p in lib.asked) and "Mine/other.jpg" in before


def test_what_lies_in_immichs_storage_is_copied_out_of_it(nas, lib):  # noqa: F811
    a = lib.add("A.jpg")
    its = "Server/immich/" + lib.assets[a]["originalPath"].removeprefix("/usr/src/app/upload/")
    i = nas.file(its, lib.data[a])
    from nasby import extract
    rows("UPDATE items SET hash = %s WHERE id = %s", extract.file_hash(str(nas.root / its), len(lib.data[a])), i)       # as the worker notes: a phone's photo would count as here
    assert start(nas.api)["copied"] == 1 and list(came(nas).values()) == [lib.data[a]] and (nas.root / its).read_bytes() == lib.data[a]
    lib.add("B.jpg")
    for bad in ("Server/immich/library", "Server/immich/upload/new"):
        st = start(nas.api, into=bad)
        assert st["state"] == "stopped" and st["reason"] == "folder" and "Immich's own storage" in st["message"] and not (nas.root / bad).exists()


def test_a_folder_that_immich_only_looks_at(nas, lib):  # noqa: F811
    """Its checksum is one of the path there, so what's here is compared once it's copied."""
    a, b, short = (lib.add(f"{x}.jpg", library=str(uuid.uuid4()), path=f"/mnt/photos/{x}.jpg") for x in "abc")
    nas.file("Pictures/a.jpg", lib.data[a])
    lib.assets[short]["exifInfo"]["fileSizeInByte"] += 1
    st = start(nas.api)
    assert (st["copied"], st["found"], st["problem_total"]) == (1, 1, 1) and "isn't as big" in st["problems"][0]["why"]
    assert list(came(nas).values()) == [lib.data[b]] and states() == {a: "there", b: "done", short: "failed"}


def test_each_account_gets_its_own_and_only_where_it_may(nas, lib):  # noqa: F811
    dan = nas.account("Dan", ALL, level="admin")
    i, j = lib.add("x.jpg"), lib.add("y.jpg")
    nas.file("Vault/x.jpg", lib.data[i])
    nas.file("Users/Ann/y.jpg", lib.data[j])
    lock("Vault")
    t = nas.signin("Dan")
    for bad in ("Vault", "Vault/in", "Users/Ann", "../x", "_to_delete/x", "Users/Ann/Trip"):
        why = start(t, into=bad, status=(r := t.post("/api/import/immich/start", json={"url": lib.url, "key": KEY, "into": bad})).status_code)
        assert r.status_code in (400, 403, 404, 409, 423) and "lock" not in str(why).lower(), (bad, r.text)
    assert not lib.asked
    st = start(t)
    assert st["copied"] == 2 and sorted(came(nas, f"Users/Dan/{INTO}").values()) == sorted(lib.data.values())
    assert "Vault" not in json.dumps([get(t), t.get("/api/activity").text, t.get("/api/tasks").text])
    # for somebody else, by the owner: into their own folder, and one of theirs that's here counts
    st = start(nas.api, who=f"user:{nas.ann}")
    assert (st["copied"], st["found"]) == (1, 1) and list(came(nas, f"Users/Ann/{INTO}").values()) == [lib.data[i]]
    assert {r["who"] for r in rows("SELECT DISTINCT who FROM immich_assets")} == {f"user:{dan}", f"user:{nas.ann}"}
    # an account that goes takes its rows along
    assert nas.api.delete(f"/api/accounts/{dan}").status_code == 200
    assert {r["who"] for r in rows("SELECT DISTINCT who FROM immich_assets")} == {f"user:{nas.ann}"}


def test_an_account_kept_to_one_folder(nas, lib):  # noqa: F811
    kim = nas.account("Kim", ALL, folders=("Shared",), level="editor")
    i = lib.add("x.jpg")
    nas.file("Photos/x.jpg", lib.data[i])               # which Kim can't see
    st = start(nas.api, who=f"user:{kim}", into="Shared/Kim")
    assert st["copied"] == 1 and list(came(nas, "Shared/Kim").values()) == [lib.data[i]]
    assert nas.api.post("/api/import/immich/start", json={"url": lib.url, "key": KEY, "who": f"user:{kim}", "into": "Photos"}).status_code in (403, 404)


def test_a_viewer_gets_photos_only_if_they_may_add_them(nas, lib):  # noqa: F811
    lib.add("x.jpg")
    assert nas.api.post("/api/import/immich/start", json={"url": lib.url, "key": KEY, "who": f"user:{nas.bob}", "into": "Photos"}).status_code == 403
    assert not lib.asked


def test_it_ends_when_the_account_may_no_longer(nas, lib):  # noqa: F811
    dan = nas.account("Dan", ALL, level="admin")
    for n in range(45):
        lib.add(f"{n}.jpg", b"\xff\xd8" + bytes([n]) * 50)
    n = []

    def before(p):
        if p.endswith("/original"):
            n.append(1)
            if len(n) == 5:
                rows("UPDATE users SET level = 'editor' WHERE id = %s", dan)
    lib.before = before
    t = nas.signin("Dan")
    assert t.post("/api/import/immich/start", json={"url": lib.url, "key": KEY}).status_code == 200
    from nasby import db, immich_import, importer
    assert importer._lock.acquire(timeout=60)
    importer._lock.release()
    with db.connect() as c:
        st = immich_import.status(c, f"user:{dan}")
    assert st["state"] == "stopped" and st["reason"] == "account" and st["done"] == 20


def test_a_folder_locked_while_it_runs_gets_nothing_more(nas, lib):  # noqa: F811
    for n in range(4):
        lib.add(f"{n}.jpg")
    n = []
    lib.before = lambda p: p.endswith("/original") and (n.append(1) or len(n) == 3 and lock("Photos"))
    st = start(nas.api)
    assert st["state"] in ("stopped",) and len(came(nas)) <= 1, st
    lock()
    assert on(nas.api)["problem_total"] == 0 and sorted(came(nas).values()) == sorted(lib.data.values())
    whole(nas)


def test_tasks_shows_it_while_it_runs(nas, lib):  # noqa: F811
    lib.add("a.jpg"), lib.add("b.jpg")
    go, n = threading.Event(), []
    lib.before = lambda p: p.endswith("/original") and (n.append(1) or len(n) == 3 and go.wait(10))
    assert nas.api.post("/api/import/immich/start", json={"url": lib.url, "key": KEY}).status_code == 200
    while len(n) < 3:
        time.sleep(0.01)
    time.sleep(0.2)
    from nasby import tasks
    t = next(x for x in nas.api.get("/api/tasks").json()["tasks"] if x["key"] == "import")
    job = dict(tasks._now.get("import") or {})
    go.set()
    assert job["detail"] == "Photos from Immich" and t["progress"] == [0, 2], t
    assert ended(nas.api)["state"] == "done"


# ---------------------------------------------------------------- what's known of them
def read_by_the_worker(nas, **said):  # noqa: F811
    """The worker has read every photo: what the files say of themselves, by their name ("A.jpg": {...})."""
    from nasby import db, immich_import
    for r in rows("SELECT id, name FROM items WHERE status = 'new'"):
        rows("UPDATE items SET status = 'done', meta = %s WHERE id = %s", json.dumps(said.get(r["name"].split(".")[0], {})), r["id"])
    with db.connect() as c:
        while immich_import.lay_known(c):
            pass


def item(where):
    r, = rows("SELECT * FROM items WHERE path = %s", where)
    return r


def marks(who="owner"):
    return {r["name"]: (r["favorite"], r["archived"]) for r in rows("SELECT i.name, m.favorite, m.archived FROM photo_marks m JOIN items i ON i.id = m.item_id WHERE m.who = %s", who)}


def test_date_place_stars_words_and_tags_come_along_and_can_be_undone(nas, lib):  # noqa: F811
    lib.add("A.jpg", taken="2020-02-03T04:05:06", exif={"latitude": 12.5, "longitude": -3.25, "rating": 4, "description": "At the lake"},
            tags=[{"id": str(uuid.uuid4()), "name": "Lake", "value": "Places/Lake"}])
    lib.add("same.jpg", taken="2021-01-01T10:00:00", exif={"latitude": 1.00001, "longitude": 2, "rating": 3, "description": "CAMERA"})
    st = start(nas.api)
    assert st["waiting_details"] == 2
    read_by_the_worker(nas, A={"DateTimeOriginal": "2019-02-03 04:05:06", "geo:lat": "1", "geo:long": "2"},
                       same={"DateTimeOriginal": "2021-01-01 10:00:00", "geo:lat": "1.0", "geo:long": "2.0", "Rating": 3, "ImageDescription": "CAMERA"})
    a = item(f"{INTO}/2020/02/A.jpg")
    assert a["photo_set"]["set"] == {"taken": "2020-02-03T04:05:06", "place": {"lat": 12.5, "lon": -3.25}, "rating": 4}
    assert (a["summary"], a["tags"], a["by_hand"]) == ("At the lake", ["lake"], ["summary"])
    b = item(f"{INTO}/2021/01/same.jpg")
    assert b["photo_set"] is None and not b["summary"]          # nothing that the file doesn't say itself
    assert get(nas.api)["status"]["waiting_details"] == 0
    r = nas.api.post("/api/photos/details", json={"ids": [a["id"]], "taken": None, "place": None, "rating": None})         # Back to the camera's
    assert r.status_code == 200
    assert item(a["path"])["photo_set"] is None and item(a["path"])["meta"]["DateTimeOriginal"] == "2019-02-03 04:05:06"


def test_what_somebody_changed_here_stays(nas, lib):  # noqa: F811
    i = lib.add("A.jpg", isFavorite=True, exif={"rating": 4, "description": "theirs"})
    start(nas.api)
    a = item(f"{INTO}/2024/05/A.jpg")
    # before Nasby had read it, and after
    assert nas.api.post("/api/photos/details", json={"ids": [a["id"]], "rating": 1}).status_code == 200
    read_by_the_worker(nas)
    assert item(a["path"])["photo_set"]["set"]["rating"] == 1
    assert nas.api.post("/api/photos/marks", json={"ids": [a["id"]], "favorite": False}).status_code == 200
    rows("UPDATE items SET summary = 'mine' WHERE id = %s", a["id"])
    lib.assets[i]["exifInfo"]["rating"] = 5
    assert start(nas.api)["state"] == "done"
    read_by_the_worker(nas)
    now = item(a["path"])
    assert now["photo_set"]["set"]["rating"] == 1 and now["summary"] == "mine" and not any(marks().get("A.jpg", ()))


def test_favorites_and_the_archive_are_of_the_account(nas, lib):  # noqa: F811
    lib.add("fav.jpg", isFavorite=True)
    lib.add("arch.jpg", visibility="archive")
    lib.add("plain.jpg")
    k = lib.add("kept.jpg", isFavorite=True, visibility="archive")
    i = nas.file("Photos/kept.jpg", lib.data[k])
    rows("INSERT INTO photo_marks (item_id, who, favorite, archived) VALUES (%s, %s, true, false)", i, f"user:{nas.ann}")
    st = start(nas.api, who=f"user:{nas.ann}")
    assert marks(f"user:{nas.ann}") == {"fav.jpg": (True, False), "arch.jpg": (False, True), "kept.jpg": (True, False)} and marks() == {}
    assert (st["laid"]["favorites"], st["laid"]["archived"]) == (1, 1)


def test_a_photo_thats_here_already_only_gets_what_it_lacks(nas, lib):  # noqa: F811
    a, b, c = (lib.add(f"{x}.jpg", exif={"rating": 5, "description": "theirs"}, tags=[{"id": "1", "name": "new", "value": "new"}]) for x in "abc")
    nas.file("Photos/a.jpg", lib.data[a])
    nas.file("Photos/b.jpg", lib.data[b], summary="mine", tags=["old"])
    nas.file("Only/c.jpg", lib.data[c])
    kim = nas.account("Kim", [x for x in ALL if x != "organize"], folders=("Only",), level="editor")
    assert start(nas.api)["found"] == 3
    read_by_the_worker(nas)
    x, y = item("Photos/a.jpg"), item("Photos/b.jpg")
    assert (x["summary"], x["tags"]) == ("theirs", ["new"]) and (y["summary"], y["tags"]) == ("mine", ["old"])
    assert x["photo_set"]["set"]["rating"] == 5
    rows("UPDATE items SET photo_set = NULL, meta = '{}', summary = NULL, tags = '{}' WHERE path = 'Only/c.jpg'")
    st = start(nas.api, who=f"user:{kim}", into="Only/new")
    assert st["found"] == 1, st
    read_by_the_worker(nas)
    z = item("Only/c.jpg")                      # Kim may not change what's there
    assert z["photo_set"] is None and not z["summary"] and not z["tags"]


def test_all_files_of_a_live_photo_get_the_date(nas, lib):  # noqa: F811
    photo, _ = lib.live("IMG_7.HEIC", taken="2020-02-03T04:05:06")
    start(nas.api)
    d = {"DateTimeOriginal": "2019-02-03 04:05:06"}
    read_by_the_worker(nas, IMG_7=d)
    got = {r["name"]: r["photo_set"]["set"]["taken"] for r in rows("SELECT name, photo_set FROM items WHERE photo_set IS NOT NULL")}
    assert got == dict.fromkeys(("IMG_7.HEIC", "IMG_7.MOV"), "2020-02-03T04:05:06")


def album(lib, name, *assets, owner=ME, cover=None):
    i = str(uuid.uuid4())
    lib.albums[i] = {"id": i, "albumName": name, "assetCount": len(assets), "albumThumbnailAssetId": cover, "albumUsers": [{"role": "owner", "user": {"id": owner}}],
                     "_assets": list(assets), **({"ownerId": owner, "assets": []} if lib.old else {})}
    return i


def in_albums(who="owner"):
    return {(r["name"], r["id"]): r["its"] for r in rows("""SELECT a.id, a.name, array_remove(array_agg(i.name ORDER BY x.added_at), NULL) AS its FROM albums a
        LEFT JOIN album_items x ON x.album_id = a.id LEFT JOIN items i ON i.id = x.item_id WHERE a.owner = %s GROUP BY a.id""", who)}


@pytest.mark.parametrize("old", [False, True])
def test_albums_come_once_and_grow(nas, lib, old):  # noqa: F811
    lib.old = old
    a, b, c = (lib.add(f"{x}.jpg", taken=f"2024-05-0{n}T00:00:00") for n, x in enumerate("abc", 1))
    nas.file("Mine/c.jpg", lib.data[c])
    mine = nas.api.post("/api/albums", json={"name": "Trip"}).json()["id"]
    trip, theirs, gone = album(lib, "Trip", a, c, cover=c), album(lib, "Theirs", a, owner=OTHER), album(lib, "Gone", b)
    st = start(nas.api)
    assert st["laid"]["albums"] == 2 and st["problem_total"] == 0, st
    its = in_albums()
    assert its[("Trip", mine)] == [] and sorted((n, v) for (n, i), v in its.items() if i != mine) == [("Gone", ["b.jpg"]), ("Trip", ["a.jpg", "c.jpg"])]
    new = next(i for n, i in its if n == "Trip" and i != mine)
    assert rows("SELECT cover FROM albums WHERE id = %s", new)[0]["cover"] == item("Mine/c.jpg")["id"]
    # changed here: one photo taken out, the other album deleted, the cover taken off
    rows("DELETE FROM album_items WHERE album_id = %s AND item_id = %s", new, item("Mine/c.jpg")["id"])
    rows("UPDATE albums SET cover = NULL, name = 'My trip' WHERE id = %s", new)
    rows("DELETE FROM albums WHERE name = 'Gone'")
    d = lib.add("d.jpg")
    for x in (trip, gone):
        lib.albums[x]["_assets"].append(d)
        lib.albums[x]["assetCount"] += 1
    st = start(nas.api)
    assert st["state"] == "done" and st["problem_total"] == 0 and st["laid"]["albums"] == 0
    assert in_albums() == {("Trip", mine): [], ("My trip", new): ["a.jpg", "d.jpg"]} and rows("SELECT cover FROM albums WHERE id = %s", new)[0]["cover"] is None
    assert theirs


def test_an_album_immich_wont_tell_of_is_said(nas, lib):  # noqa: F811
    a, _ = lib.add("a.jpg"), lib.add("b.jpg")
    x = album(lib, "Odd", a)
    lib.albums[x]["_assets"] = list(lib.assets)         # it gives more than are in it
    st = start(nas.api)
    assert st["problem_total"] == 1 and st["problems"][0]["name"] == "Album Odd" and in_albums() == {}


def face(name, box, person=None, **more):
    """Somebody's face, as Immich has it: in a picture of 1000 by 500."""
    x, y, w, h = box
    return {"id": str(uuid.uuid4()), "boundingBoxX1": int(x * 1000), "boundingBoxY1": int(y * 500), "boundingBoxX2": int((x + w) * 1000), "boundingBoxY2": int((y + h) * 500),
            "imageWidth": 1000, "imageHeight": 500, "person": {"id": person or str(uuid.uuid4()), "name": name, "birthDate": None, "isHidden": False, **more}}


def found(where, box, person=None, **cols):
    """Nasby has looked, and found a face."""
    v = {"item_id": item(where)["id"], "box": list(box), "score": 0.9, "embedding": str([0.1] * 128), "person_id": person, **cols}
    rows("UPDATE items SET faces_checked = true WHERE path = %s", where)
    return rows(f"INSERT INTO faces ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING id", *v.values())[0]["id"]


def who_is(fid):
    r = rows("SELECT p.* FROM faces f JOIN people p ON p.id = f.person_id WHERE f.id = %s", fid)
    return r[0] if r else None


def names_laid(monkeypatch):
    from nasby import db, faces, immich_import
    monkeypatch.setattr(faces, "available", lambda: True)
    with db.connect() as c:
        while immich_import.lay_names(c):
            pass


@pytest.mark.parametrize("first", ["a", "b"])
def test_people_get_their_names_once_nasby_found_the_faces(nas, lib, monkeypatch, first):  # noqa: F811
    L, R, M = (0.1, 0.2, 0.1, 0.2), (0.6, 0.2, 0.1, 0.2), (0.35, 0.6, 0.1, 0.2)
    a, b, c, e = (lib.add(f"{x}.jpg") for x in "abce")
    if (a < b) != (first == "a"):               # the one with the lower number comes first
        a, b = b, a
        lib.assets[a]["originalFileName"], lib.assets[b]["originalFileName"] = "a.jpg", "b.jpg"
    lib.assets[e]["isEdited"], lib.edited[e] = True, picture(77)
    emma, tom, kim = (str(uuid.uuid4()) for _ in range(3))
    lib.people = {p: {"id": p, "name": n} for p, n in ((emma, "Emma"), (tom, "Tom"), (kim, "Kim"))}
    lib.faces = {a: [face("Emma", L, emma, birthDate="2015-06-07"), face("Tom", R, tom, isHidden=True), face("", M)],
                 b: [face("Emma", L, emma, birthDate="2015-06-07"), face("Kim", R, kim)], c: [face("Emma", L, emma), face("Tom", R, tom)], e: [face("Emma", L, emma)]}
    st = start(nas.api)
    assert st["waiting_faces"] == 3             # (not in the one that was edited there)
    names_laid(monkeypatch)                     # Nasby hasn't looked yet
    assert get(nas.api)["status"]["waiting_faces"] == 3 and not rows("SELECT 1 FROM people")
    at = f"{INTO}/2024/05/"
    group = rows("INSERT INTO people DEFAULT VALUES RETURNING id")[0]["id"]
    nasbys_kim = rows("INSERT INTO people (name, birthday) VALUES ('kim', '2001-01-01') RETURNING id")[0]["id"]
    anna = rows("INSERT INTO people (name) VALUES ('Anna') RETURNING id")[0]["id"]
    ea, ta, nobody = found(at + "a.jpg", (0.11, 0.21, 0.1, 0.2), group), found(at + "a.jpg", R), found(at + "a.jpg", M)
    nas.file("Mine/old.jpg")                    # which Immich doesn't have: Nasby saw that it's the same face as in a
    old = found("Mine/old.jpg", L, group)
    eb, kb = found(at + "b.jpg", L), found(at + "b.jpg", R)
    named, byhand = found(at + "c.jpg", L, anna), found(at + "c.jpg", R, None, manual=True)
    names_laid(monkeypatch)
    hers = who_is(ea)["id"]
    assert (hers == group or first == "b") and who_is(old)["id"] == hers and who_is(ea)["name"] == "Emma" and str(who_is(ea)["birthday"]) == "2015-06-07"
    assert who_is(ta)["name"] == "Tom" and who_is(ta)["hidden"] and not who_is(ea)["hidden"]
    assert who_is(eb)["id"] == hers and who_is(kb)["id"] == nasbys_kim and who_is(kb)["name"] == "kim" and str(who_is(kb)["birthday"]) == "2001-01-01"
    assert who_is(nobody) is None and who_is(named)["name"] == "Anna" and who_is(byhand) is None
    assert get(nas.api)["status"]["waiting_faces"] == 0
    # one that somebody renames here keeps that name
    rows("UPDATE people SET name = 'Emma S' WHERE id = %s", hers)
    d = lib.add("d.jpg")
    lib.faces[d] = [face("Emma", L, emma)]
    start(nas.api)
    ed = found(at + "d.jpg", L)
    names_laid(monkeypatch)
    assert who_is(ed)["id"] == hers and who_is(ed)["name"] == "Emma S"


def test_without_the_right_to_the_rest_the_photos_come(nas, lib):  # noqa: F811
    a = lib.add("a.jpg")
    lib.people = {"p": {"id": str(uuid.uuid4()), "name": "Emma"}}
    lib.faces = {a: [face("Emma", (0.1, 0.1, 0.1, 0.1))]}
    album(lib, "Trip", a)
    lib.may = ["user.read", "asset.read", "asset.download", "person.read"]
    st = start(nas.api)
    assert st["state"] == "done" and st["copied"] == 1 and {m["permission"] for m in st["missing"]} == {"album.read", "face.read", "tag.read"} and in_albums() == {}


def test_what_waits_for_an_account_thats_turned_off_waits_and_the_others_go_on(nas, lib):  # noqa: F811
    from nasby import db, immich_import
    lib.add("a.jpg", exif={"rating": 4})
    start(nas.api, who=f"user:{nas.ann}")
    start(nas.api)
    rows("UPDATE users SET turned_off = true, disabled = true WHERE id = %s", nas.ann)
    rows("UPDATE items SET status = 'done', meta = '{}' WHERE status = 'new'")
    with db.connect() as c:
        assert [immich_import.lay_known(c, 1) for _ in range(3)] == [1, 0, 0]
        assert item(f"{INTO}/2024/05/a.jpg")["photo_set"]["set"]["rating"] == 4 and not item(f"Users/Ann/{INTO}/2024/05/a.jpg")["photo_set"]
        rows("UPDATE users SET turned_off = false, disabled = false WHERE id = %s", nas.ann)
        assert immich_import.lay_known(c, 1) == 1
    assert item(f"Users/Ann/{INTO}/2024/05/a.jpg")["photo_set"]["set"]["rating"] == 4


def test_what_was_for_a_photo_thats_gone_is_forgotten(nas, lib):  # noqa: F811
    lib.add("a.jpg", exif={"rating": 4})
    start(nas.api)
    rows("DELETE FROM items WHERE path LIKE %s", INTO + "%")
    read_by_the_worker(nas)
    assert not rows("SELECT 1 FROM immich_assets WHERE known IS NOT NULL")


def test_an_edit_that_breaks_off_isnt_taken_for_whole(nas, lib):  # noqa: F811
    """Immich has no checksum of those, and half a JPEG still opens."""
    e = lib.add("E.jpg", isEdited=True)
    lib.edited[e] = picture(99, (400, 300))

    def half(h):
        if "edited=true" not in h.path:
            return True
        h.send_response(200); h.send_header("Content-Length", str(len(lib.edited[e]))); h.end_headers()
        h.wfile.write(lib.edited[e][:-900]); h.wfile.flush(); h.close_connection = True
        h.connection.shutdown(2)
    lib.on = {f"/api/assets/{e}/original": half}
    st = start(nas.api)
    assert st["problem_total"] == 1 and came(nas) == {}, st
    whole(nas)
    lib.on = {}
    assert on(nas.api)["problem_total"] == 0 and came(nas, INTO + "/2024/05") == {"E.jpg": lib.data[e], "E-edited.jpg": lib.edited[e]}
