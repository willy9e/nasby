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
    for what in ("cancel", "forget"):
        assert t.post(f"/api/import/immich/{what}").status_code == 409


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
