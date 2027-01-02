"""The door for shared links (door.py): what a tunnel to port 8090 opens, and that it's nothing else.
What the internet can reach is decided there, so every route Nasby has is tried."""
import io
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from conftest import ROOT, client, reset_db

OPENS = {("GET", "/s/{token}"), ("GET", "/s/{token}/f/{item_id:int}"), ("GET", "/s/{token}/t/{item_id}"), ("GET", "/s/check/{code}"),
         ("GET", "/u/{token}"), ("PUT", "/u/{token}/file"),
         ("POST", "/u/{token}/pieces"), ("PUT", "/u/{token}/pieces/{send}/{n}"), ("DELETE", "/u/{token}/pieces/{send}")}


@pytest.fixture(scope="module")
def nas():
    reset_db()
    cl = client(addons=sorted(x for x in os.listdir(os.path.join(ROOT, "addons")) if os.path.isdir(os.path.join(ROOT, "addons", x))))      # all of them
    from nasby import api, config
    os.makedirs(os.path.join(config.DATA_ROOT, "Door/In"), exist_ok=True)
    with open(os.path.join(config.DATA_ROOT, "Door/a.txt"), "w") as f:
        f.write("hello from the NAS")
    from nasby import db, scanner
    with db.connect() as c:
        scanner.scan(c)
        item = c.execute("SELECT id FROM items WHERE path = 'Door/a.txt'").fetchone()["id"]
    cl.item = item
    cl.share = cl.post("/api/shares", json={"path": "Door"}).json()["url"].split("/s/")[1]
    cl.drop = cl.post("/api/upload-links", json={"folder": "Door/In", "title": "Send"}).json()["url"].split("/u/")[1]
    # Somebody from outside, and the owner's own browser there: the door is the same for both
    cl.out = TestClient(api.app, base_url="http://share.example.com:8090", follow_redirects=False)
    cl.owner = TestClient(api.app, base_url="http://share.example.com:8090", follow_redirects=False, cookies=dict(cl.cookies))
    return cl


def shut(r):
    return r.status_code == 404 and "Nothing here" in r.text and "Nasby" not in r.text


def test_shared_links_and_upload_pages_open(nas):
    s, u = nas.share, nas.drop
    for path in (f"/s/{s}", f"/s/{s}?i={nas.item}", f"/s/{s}/f/{nas.item}", f"/s/{s}/t/{nas.item}", f"/u/{u}", "/static/drop.js"):
        there, here = nas.out.get(path), nas.get(path)
        assert (there.status_code, there.content) == (here.status_code, here.content) and here.status_code == 200, path
    assert nas.out.get(f"/s/{s}/f/{nas.item}").text == "hello from the NAS"
    assert nas.out.put(f"/u/{u}/file", params={"name": "sent.txt", "who": "Ann"}, content=io.BytesIO(b"for you")).status_code == 200
    assert nas.out.get("/s/" + "x" * 43).status_code == 404 and "ended" in nas.out.get("/s/" + "x" * 43).text      # an ended link says so


def test_nothing_else_opens_not_even_for_the_owner(nas):
    from nasby import api, responses
    assert nas.get("/api/me").status_code == 200                      # the cookie is good, on the other port
    tried, seen = 0, set()
    for r in responses._all_routes(api.app.routes):                   # the add-ons' too
        path = getattr(r, "path", "")
        for m in getattr(r, "methods", None) or ():
            seen.add((m, path))
            if (m, path) in OPENS or m in ("HEAD", "OPTIONS"):
                continue
            at = re.sub(r"\{[^}]*\}", "1", path)
            for who in (nas.out, nas.owner):
                assert shut(who.request(m, at)), (m, at)
            tried += 1
    assert tried > 300 and OPENS <= seen and {"/api/properties", "/api/remote", "/api/ai"} <= {p for _, p in seen}
    for m in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        assert shut(nas.owner.request(m, f"/s/{nas.share}")), m


@pytest.mark.parametrize("path", ["/", "/login", "/api/health", "/static/", "/static/app.js", "/static/index.html", "/sw.js", "/s/", "/u/", "//api/me", "/s/../api/me",
                                  "/s/%2e%2e/api/me", "/static/../api/me", "/static/drop.js/../app.js", "/s/x/../../api/me", "/api/me?/s/", "/API/me", "/s/{s}/../../api/me",
                                  "/s/{s}%2F..%2F..%2Fapi%2Fme", "/s/{s}/f/1/../../../api/me", "/s/{s}/f/x", "/s/{s}%0a", "/u/{u}/file/..", "/s/short", "/s/{s};/api/me", "/docedit/x"])
def test_odd_addresses(nas, path):
    import asyncio

    from urllib.parse import unquote
    from nasby import api
    path = path.replace("{s}", nas.share).replace("{u}", nas.drop)
    raw, _, q = path.partition("?")
    sent = []

    async def go():          # as uvicorn hands it on: the test client would tidy the path up first
        told = iter([{"type": "http.request", "body": b"", "more_body": False}])

        async def receive(): return next(told, {"type": "http.disconnect"})

        async def send(m): sent.append(m)
        cookie = "; ".join(f"{k}={v}" for k, v in nas.cookies.items()).encode()
        await api.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": unquote(raw), "raw_path": raw.encode(),
                       "query_string": q.encode(), "root_path": "", "headers": [(b"host", b"localhost:8080"), (b"cookie", cookie)], "client": ("172.20.0.9", 5), "server": ("172.20.0.2", 8090)}, receive, send)
    asyncio.run(go())
    assert sent[0]["status"] == 404 and b"Nothing here" in b"".join(m.get("body", b"") for m in sent)


def test_the_editors_live_connection_is_shut_too(nas):
    """WebSockets don't pass the Guard: the Document editor's (addons/docedit) would have been open."""
    for who in (nas.out, nas.owner):
        with pytest.raises(WebSocketDisconnect), who.websocket_connect("ws://share.example.com:8090/office/doc/x/c/"):
            pass


def test_the_check_answers_only_to_its_own_code(nas):
    from nasby import db
    code = secrets.token_urlsafe(16)
    assert nas.out.get(f"/s/check/{code}").status_code == 404
    with db.connect() as c:
        db.set_state(c, "share_check", code)
    r = nas.out.get(f"/s/check/{code}")
    assert r.json() == {"code": code, "links_only": True} and r.headers["cache-control"] == "no-store"
    assert nas.get(f"/s/check/{code}").json() == {"code": code, "links_only": False}
    assert nas.out.get("/s/check/" + "y" * 22).status_code == 404
    with db.connect() as c:
        db.set_state(c, "share_check", "")
    assert nas.out.get(f"/s/check/{code}").status_code == 404


def _free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_both_ports_are_served_and_told_apart(nas):
    """The real server: which port a request came in on is the socket's word, whatever the request says."""
    a, b = _free(), _free()
    env = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "app"), "NASBY_TESTS": "1"}
    p = subprocess.Popen([sys.executable, "-c", f"from nasby import door, serve; door.LINKS_PORT = {b}; serve.main('127.0.0.1', {a})"], env=env, cwd=os.path.join(ROOT, "app"))

    def ask(port, path, host=None):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Host": host} if host else {}), timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    try:
        for _ in range(120):
            try:
                assert ask(a, "/api/health")[0] == 200
                break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail("it didn't start")
        assert ask(b, f"/s/{nas.share}")[0] == 200
        for host in (None, f"127.0.0.1:{a}", "localhost:8080"):
            code, text = ask(b, "/api/health", host)
            assert code == 404 and "Nothing here" in text
    finally:
        p.terminate(); p.wait(20)


def test_a_taken_port_doesnt_keep_nasby_from_starting():
    from nasby import door, serve
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); s.listen()
        old, door.LINKS_PORT = door.LINKS_PORT, s.getsockname()[1]
        try:
            got = serve.listen("127.0.0.1", 0)
            assert len(got) == 1
            [x.close() for x in got]
        finally:
            door.LINKS_PORT = old


def test_the_image_starts_both():
    with open(os.path.join(ROOT, "app/Dockerfile")) as f:
        assert 'CMD ["python", "-m", "nasby.serve"]' in f.read()
    with open(os.path.join(ROOT, "docker-compose.yml")) as f:
        assert "8090" not in f.read()                                  # never published on the NAS
