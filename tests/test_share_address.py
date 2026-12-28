"""Which address shared links get (public.py), and whether one can be reached from outside and what opens there."""
import http.server
import json
import os
import socket
import tempfile
import threading

import pytest
from conftest import client, reset_db
from fastapi.testclient import TestClient

ADDRESS = "https://share.example.com"
PW = "correct horse battery"


def account(name, level):
    """Another person's browser, signed in to an account made at this level."""
    from onenas import api, auth, db, rights
    on = rights.LEVELS[level]
    role, disabled = rights.legacy(level, on, [], None, False)
    with db.connect() as c:
        c.execute("INSERT INTO users (name, pw_hash, level, rights, role, disabled) VALUES (%s, %s, %s, %s, %s, %s)",
                  (name, auth.hash_password(PW), level, list(on), role, disabled))
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": PW}).status_code == 200
    return t


class Outside:
    """A web server standing in for the public address, answering the way `how` says."""

    def __init__(self):
        self.how, self.asked, self.seen = "links", [], []
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                from onenas import db
                code = self.path.rsplit("/", 1)[1]
                me.asked.append(self.path)
                with db.connect() as c:
                    me.seen.append(db.get_state(c, "share_check") == code)     # it is there before the request goes out
                status, head, body = {
                    "links": (200, {}, json.dumps({"code": code, "links_only": True})),
                    "all": (200, {}, json.dumps({"code": code, "links_only": False})),
                    "redirect": (302, {"Location": "/elsewhere"}, ""),
                    "401": (401, {}, ""),
                    "403": (403, {}, ""),
                    "page": (200, {"Content-Type": "text/html"}, "<!doctype html><title>Sign in</title>"),
                    "502": (502, {"Content-Type": "text/html"}, "<p>Bad gateway"),
                    "530": (530, {"Content-Type": "text/html"}, "<p>Tunnel error"),
                    "moment": (403, {"Content-Type": "text/html", "cf-mitigated": "challenge"}, "<title>Just a moment...</title>"),
                    "404": (404, {"Content-Type": "text/html"}, "<p>no"),
                    "wrong": (200, {"Content-Type": "application/json"}, json.dumps({"code": "another", "links_only": True})),
                }[me.how]
                self.send_response(status)
                for k, v in head.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body.encode())))
                self.end_headers()
                self.wfile.write(body.encode())

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture()
def nas(monkeypatch):
    d = tempfile.mkdtemp(prefix="ra")
    reset_db()
    import onenas.api  # noqa: F401
    monkeypatch.setenv("STATE_DIR", d)
    c = client(addons=("remote",))
    from addon_remote import remote
    from onenas import config, db, scanner
    monkeypatch.setitem(config.AUTH, "totp", None)
    monkeypatch.setattr(config, "ONENAS_URL", "")
    monkeypatch.setattr(config, "SHARE_URL", "")
    os.makedirs(os.path.join(config.DATA_ROOT, "Pub/In"), exist_ok=True)
    with open(os.path.join(config.DATA_ROOT, "Pub/a.txt"), "w") as f:
        f.write("hello")
    with db.connect() as conn:
        scanner.scan(conn)
    c.remote = remote

    def ways(seen, on=("cloudflare", "pangolin"), pick=None):
        with db.connect() as conn:
            remote._write(conn, {"on": {k: {} for k in on}, "before": None, "seen": seen, "pick": pick})
    c.ways = ways

    def address():
        from onenas import public
        with db.connect() as conn:
            return public.address(conn)
    c.address = address
    return c


@pytest.mark.parametrize("url", ["http://192.168.1.10:8484", "http://10.0.0.2", "http://172.20.0.9:8080", "http://127.0.0.1", "http://169.254.3.4",
                                 "http://100.64.0.1", "http://100.127.255.254", "http://[fd7a:115c::1]:8080", "http://[::1]", "http://[fe80::1]",
                                 "https://onenas.tail1234.ts.net", "http://nas.local", "http://nas.lan:8080", "http://nas.home.arpa",
                                 "http://localhost:8080", "http://tower", "https://NAS.Tail1.TS.NET.", ""])
def test_addresses_only_your_own_network_opens(url):
    from onenas import public
    assert public.reach(url) == "private", url


@pytest.mark.parametrize("url", ["https://share.example.com", "http://8.8.8.8", "http://100.128.0.1", "https://lan.example.com", "https://[2606:4700::1111]"])
def test_addresses_anyone_opens(url):
    from onenas import public
    assert public.reach(url) == "public", url


@pytest.mark.parametrize("how, state", [("links", "links"), ("all", "all"), ("redirect", "signin"), ("401", "signin"), ("403", "signin"),
                                        ("page", "signin"), ("404", "other"), ("wrong", "other"), ("502", "away"), ("530", "away"), ("moment", "signin")])
def test_what_answers_at_an_address(nas, how, state):
    from onenas import db, public
    out = Outside()
    out.how = how
    with db.connect() as c:
        r = public.check(c, out.url)
        assert r["state"] == state and r["said"] and r["at"] and set(r) == {"state", "said", "at"}
        assert len(out.asked) == 1 and out.asked[0].startswith("/s/check/") and out.seen == [True]     # not followed
        assert ("Just a moment" in r["said"]) == (how == "moment")                                    # that isn't a sign-in
        assert db.get_state(c, "share_check") == ""                                                   # used once
        assert public.last(c, out.url) == r and public.last(c, out.url + "/else") is None
    out.srv.shutdown()


def test_an_address_that_cannot_be_reached(nas):
    from onenas import db, public
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with db.connect() as c:
        assert public.check(c, f"http://127.0.0.1:{port}")["state"] == "away"
        assert db.get_state(c, "share_check") == ""


def test_typed_then_picked_then_the_one_on_then_as_before(nas):
    from onenas import config
    assert nas.address() == {"url": "", "by": ""}
    nas.ways({"cloudflare": {"url": "https://c.example.com", "step": "on"}, "pangolin": {"url": "https://p.example.com", "step": "on"}})
    assert nas.address() == {"url": "https://c.example.com", "by": "cloudflare"}
    nas.ways({"cloudflare": {"url": "https://c.example.com"}, "pangolin": {"url": "https://p.example.com"}}, pick="pangolin")
    assert nas.address() == {"url": "https://p.example.com", "by": "pangolin"}
    config.SHARE_URL = "https://mine.example.com"
    assert nas.address() == {"url": "https://mine.example.com", "by": "typed"}
    config.SHARE_URL = ""
    # turned off: falls back, though it was the pick
    nas.ways({"cloudflare": {"url": "https://c.example.com"}, "pangolin": {"url": "https://p.example.com"}}, on=("cloudflare",), pick="pangolin")
    assert nas.address()["by"] == "cloudflare"
    # away for a moment: the address stays. Its route gone: it isn't an address now
    nas.ways({"cloudflare": {"url": "https://c.example.com", "step": "starting"}})
    assert nas.address()["by"] == "cloudflare"
    nas.ways({"cloudflare": {"url": "https://c.example.com", "step": "route"}})
    assert nas.address()["by"] == ""
    nas.ways({"tailscale": {"url": "https://onenas.tail1.ts.net"}}, on=("tailscale",))
    assert nas.address() == {"url": "", "by": ""}


def test_links_get_the_public_address_and_phones_do_not(nas):
    from onenas import config
    made = nas.post("/api/shares", json={"path": "Pub"}).json()
    assert made["url"].startswith("http://testserver/s/") and made["reach"] == "private"
    config.SHARE_URL, config.ONENAS_URL = ADDRESS, "http://192.168.1.10:8484"
    made = nas.post("/api/shares", json={"path": "Pub"}).json()
    drop = nas.post("/api/upload-links", json={"folder": "Pub/In"}).json()
    assert made["url"].startswith(ADDRESS + "/s/") and drop["url"].startswith(ADDRESS + "/u/") and (made["reach"], drop["reach"]) == ("public", "public")
    for path, part in (("/api/shares", "/s/"), ("/api/upload-links", "/u/")):
        rows = nas.get(path).json()
        assert rows and all(r["url"].startswith(ADDRESS + part) and r["reach"] == "public" for r in rows)      # also those made before
    assert nas.get("/api/phone").json()["url"] == "http://192.168.1.10:8484/api/send"


def test_the_share_box_and_the_owners_test(nas):
    from onenas import config
    r = nas.get("/api/shares/address").json()
    assert r == {"url": "", "by": "", "reach": "private", "can_set": True, "check": None}
    assert nas.post("/api/shares/address/check").status_code == 409
    out = Outside()
    config.SHARE_URL = out.url
    assert nas.post("/api/shares/address/check").json()["state"] == "links"
    r = nas.get("/api/shares/address").json()
    assert (r["by"], r["check"]["state"]) == ("typed", "links")
    editor = account("Ed", "editor")
    r = editor.get("/api/shares/address").json()
    assert (r["url"], r["can_set"], r["check"]) == (out.url, False, None)
    assert editor.post("/api/shares/address/check").status_code == 403
    assert account("Vi", "viewer").get("/api/shares/address").status_code == 403
    admin = account("Ada", "admin")
    r = admin.get("/api/shares/address").json()
    assert (r["can_set"], r["check"]["state"]) == (True, "links")
    assert admin.post("/api/shares/address/check").json()["state"] == "links"          # who may type the address may test it
    out.srv.shutdown()


def test_the_address_is_a_setting(nas):
    from onenas import config, setup
    assert setup.ADDRESSES["share_url"] == ("The address for shared links", "https://share.example.com")
    r = nas.put("/api/settings", json={"share_url": "https://share.example.com/"})
    assert r.status_code == 200 and config.SHARE_URL == ADDRESS and r.json()["values"]["share_url"] == ADDRESS
    assert nas.put("/api/settings", json={"share_url": "http://192.168.1..20"}).status_code == 400
    nas.put("/api/settings", json={"share_url": ""})


def test_an_address_that_fails_is_tried_again_soon(nas, monkeypatch):
    """A new address often takes a few minutes to work: whoever is looking at the page sees it when it does."""
    from datetime import datetime, timedelta, timezone
    from onenas import accounts, db, public
    out = Outside()
    out.how = "404"

    def aged(**by):
        with db.connect() as c:
            kept = public._kept(c)
            kept[out.url]["at"] = (datetime.now(timezone.utc) - timedelta(**by)).isoformat()
            db.set_state(c, "share_checks", json.dumps(kept))
    from addon_remote import remote
    with db.connect() as c:
        for how, by, asked in (("404", None, 1), ("404", {"seconds": 30}, 1), ("links", {"seconds": 61}, 2), ("links", {"hours": 23}, 2), ("links", {"hours": 25}, 3)):
            out.how = how
            if by:
                aged(**by)
            remote._try(c, out.url, timedelta(minutes=1))
            assert len(out.asked) == asked, (how, by)
    assert accounts.allowed({"id": 5, "role": "admin", "folders": []}, "GET", "/api/remote")          # where the Share box sends an Admin
    out.srv.shutdown()
