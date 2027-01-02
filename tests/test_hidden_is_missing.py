"""Asked for by its number, a file that's hidden from an account answers to the letter as a number that's nobody's does:
it doesn't say that there is something."""
import re

import pytest
from conftest import client, reset_db
from test_accounts_apart import ADDONS

PW = "Probe-Horse-77-Long"
ALL = ["add", "organize", "delete", "share", "ask", "addons"]
NOBODYS = 987654321
ENDINGS = ("mp4", "jpg", "pdf", "mp3", "epub", "cbz", "zip")
# Which hidden files each account is asked about
HIDDEN = {"Kim": ("road", "outside", "private"),          # an editor kept to one folder
          "Ed": ("road", "private"),                      # an editor who sees everything else
          "Boss": ("road",),                              # an Admin, to whom a locked drive isn't there
          "Hid": ("road", "marked", "private")}           # made to hide sensitive files
# By its number in what's sent, not in the address
SENT = [("POST", "/api/shares", lambda i: {"item_id": i}), ("POST", "/api/fs/rename", lambda i: {"item_id": i, "name": "z"})]


@pytest.fixture(scope="module")
def nas(tmp_path_factory):
    from fastapi.testclient import TestClient
    from nasby import api, auth, config, db
    reset_db()
    owner = client((*ADDONS, "remote", "docedit"))
    root = tmp_path_factory.mktemp("nas")
    was, config.DATA_ROOT = config.DATA_ROOT, str(root)
    pw = auth.hash_password(PW)
    ids = {}

    def file(path, marked=False):
        full = root / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(b"x")
        with db.connect() as c:
            return c.execute("INSERT INTO items (path, name, ext, size, mtime, status, sensitive) VALUES (%s, %s, %s, 1, now(), 'done', %s) RETURNING id",
                             (path, full.name, full.suffix, marked)).fetchone()["id"]

    for e in ENDINGS:
        ids[e] = {"marked": file(f"Kids/m.{e}", True), "road": file(f"Mirror/r.{e}"), "outside": file(f"Other/o.{e}"), "private": file(f"Users/Sam/p.{e}")}
    who = {}
    for name, level, folders in (("Sam", "viewer", []), ("Kim", "editor", ["Kids"]), ("Ed", "editor", []), ("Boss", "admin", []), ("Hid", "editor", [])):
        with db.connect() as c:
            uid = c.execute("INSERT INTO users (name, pw_hash, level, rights, folders, role, disabled) VALUES (%s, %s, %s, %s, %s, %s, false) RETURNING id",
                            (name, pw, level, ALL, folders, level)).fetchone()["id"]
        auth.reset_limits()
        who[name] = TestClient(api.app)
        assert who[name].post("/api/login", json={"name": name, "password": PW}).status_code == 200
        if name == "Hid":
            r = owner.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}})
            assert r.status_code == 200, r.text
    with db.connect() as c:
        c.execute("INSERT INTO state (key, value) VALUES ('locked_roads', '[\"Mirror\"]') ON CONFLICT (key) DO UPDATE SET value = excluded.value")
    yield who, ids
    config.DATA_ROOT = was


def _by_number():
    """Every address with a file's number in it, and what else takes one."""
    from nasby import api
    asks = [(m.upper(), path, None) for path, methods in api.app.openapi()["paths"].items() for m in methods
            if re.search(r"\{item_id\}|\{item\}|/(file|thumb)/\{", path)]
    asks += [("GET", "/api/file/{item_id}", None), ("GET", "/api/library/movies/one?id={item_id}", None), *SENT]
    return asks


def _ask(cl, method, path, sent, i):
    url = re.sub(r"\{(item_id|item|i)\}", str(i), path)
    url = re.sub(r"\{name[^}]*\}", "a.txt", url)
    url = re.sub(r"\{[^}]*\}", "7", url)
    r = cl.request(method, url, **({"json": sent(i) if sent else {}} if method in ("POST", "PUT", "PATCH") else {}))
    return r.status_code, r.content.replace(str(i).encode(), b"#"), {k: v for k, v in r.headers.items() if k != "date"}


@pytest.mark.parametrize("name", HIDDEN)
def test_a_hidden_file_answers_as_none(nas, name):
    who, ids = nas
    cl, asks = who[name], _by_number()
    assert len(asks) > 40
    told = []
    for method, path, sent in asks:
        nobodys = _ask(cl, method, path, sent, NOBODYS)
        told += [(method, path, kind, e, nobodys[:2], found[:2]) for e in ENDINGS for kind in HIDDEN[name]
                 if (found := _ask(cl, method, path, sent, ids[e][kind])) != nobodys]
    assert not told, told[:5]


@pytest.mark.parametrize("name", HIDDEN)
def test_not_found_is_spelled_one_way(nas, name):
    cl = nas[0][name]
    for url in (f"/api/items/{NOBODYS}", f"/api/file/{NOBODYS}", f"/api/thumb/{NOBODYS}", f"/api/items/{NOBODYS}/versions", f"/api/pdf/{NOBODYS}"):
        r = cl.get(url)
        assert (r.status_code, r.text) == (404, '{"detail":"not found"}'), url


def test_the_owner_sees_them(nas):
    from nasby import auth
    _, ids = nas
    auth.reset_limits()
    owner = client(addons=())
    for kind, i in ids["jpg"].items():
        assert owner.get(f"/api/items/{i}").status_code == 200, kind
