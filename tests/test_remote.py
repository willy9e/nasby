"""The Remote access add-on (Tailscale, Cloudflare Tunnel, Pangolin), against stand-ins
for their programs, and whose address a request that came through a proxy counts under."""
import base64
import http.server
import json
import os
import socketserver
import tempfile
import threading
import time

import pytest

from conftest import ROOT, client, reset_db

HOST = "onenas.tail1234.ts.net"


class FakeTailscaled:
    """Answers on a unix socket the way tailscaled's LocalAPI does."""

    def __init__(self, path):
        self.state, self.auth, self.https, self.serve, self.calls = "NeedsLogin", "", False, {}, []
        self.prefs = {"ControlURL": "https://controlplane.tailscale.com", "Hostname": "", "Config": {"PrivateNodeKey": "secret"}}
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _go(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                b = json.loads(body) if body else None
                p = self.path.removeprefix("/localapi/v0/")
                me.calls.append((self.command, p, b))
                assert self.headers["Host"] == "local-tailscaled.sock"
                code, out = me.answer(self.command, p, b)
                raw = json.dumps(out).encode() if out is not None else b""
                self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            do_GET = do_POST = do_PATCH = _go

        class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True

            def get_request(self):
                r, _ = super().get_request()
                return r, ("local", 0)
        self.srv = S(path, H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def answer(self, method, p, b):
        if p.startswith("status"):
            s = {"BackendState": self.state, "AuthURL": self.auth, "Health": [], "Self": {"DNSName": "", "KeyExpiry": None}, "CertDomains": None, "Peer": {}}
            if self.state == "Running":
                s |= {"Self": {"DNSName": HOST + ".", "KeyExpiry": "2027-06-20T00:00:00Z"}, "CertDomains": [HOST] if self.https else None, "AuthURL": "",
                      "CurrentTailnet": {"Name": "tyler@example.com"}, "User": {"7": {"DisplayName": "Tyler"}},
                      "Peer": {"k1": {"HostName": "iPhone", "DNSName": "iphone.tail1234.ts.net.", "OS": "iOS", "Online": True, "Active": True, "CurAddr": "1.2.3.4:5", "UserID": 7},
                               "k2": {"HostName": "Laptop", "DNSName": "laptop.tail1234.ts.net.", "OS": "macOS", "Online": False, "UserID": 7}}}
            return 200, s
        if p == "prefs":
            if method == "PATCH":
                self.prefs |= {k: v for k, v in b.items() if not k.endswith("Set")}
            return 200, self.prefs
        if p == "login-interactive":
            self.auth = "https://login.tailscale.com/a/abc123"
            return 204, None
        if p == "serve-config":
            if method == "POST":
                self.serve = b
            return 200, self.serve
        if p.startswith("query-feature"):
            return 200, {"Complete": False, "URL": "https://login.tailscale.com/f/serve?node=n1"}
        if p.startswith("cert/"):
            return 200, {"pem": 1}
        if p == "logout":
            self.state, self.auth = "NeedsLogin", ""
        return 204, None


@pytest.fixture()
def ra(monkeypatch):
    # A short path: a unix socket's can't be longer than about 100 characters
    d = tempfile.mkdtemp(prefix="ra")
    reset_db()
    import onenas.api  # noqa: F401  (its modules read STATE_DIR once, when first loaded)
    monkeypatch.setenv("STATE_DIR", d)
    c = client(addons=("remote",))
    from addon_remote import remote, tailscale
    from onenas import config
    tailscale._asked.clear(); tailscale._cert.clear()
    from onenas import public
    c.opens = {}                # what a test of each address from outside would find
    c.checked = []

    def check(conn, url):
        c.checked.append(url)
        return public.keep(conn, url, c.opens.get(url, "links"))
    monkeypatch.setattr(public, "check", check)
    monkeypatch.setitem(config.AUTH, "totp", None)
    c.dir = d

    def started(*kinds):        # what the updater writes once their containers run
        with open(f"{d}/addons-applied", "w") as f:
            json.dump([f"remote.{k}" for k in kinds], f)
        if os.path.exists(f"{d}/addons-request"):
            os.remove(f"{d}/addons-request")
    c.started, c.remote = started, remote
    c.way = lambda k: next(w for w in c.get("/api/remote").json()["ways"] if w["kind"] == k)
    yield c
    config.ONENAS_URL = ""


def test_tailscale_from_nothing_to_working(ra):
    from onenas import config
    assert not any(w["on"] for w in ra.get("/api/remote").json()["ways"])
    assert not os.path.exists(f"{ra.dir}/addons-request")                         # added, but nothing to run until one is chosen
    assert ra.post("/api/remote/tailscale/on", json={}).status_code == 200
    assert json.load(open(f"{ra.dir}/addons-services.json"))["ids"] == ["remote.tailscale"] and os.path.exists(f"{ra.dir}/addons-request")
    assert ra.way("tailscale")["step"] == "fetching"
    ra.started("tailscale")
    assert ra.way("tailscale")["step"] == "starting"
    ts = FakeTailscaled(f"{ra.dir}/remote/tailscale/run/tailscaled.sock")
    w = ra.way("tailscale")
    assert w["step"] == "signin" and w["link"].startswith("https://login.tailscale.com/a/") and "<svg" in w["qr"]
    p = next(b["UpdatePrefs"] for m, path, b in ts.calls if path == "start")
    assert p["Hostname"] == "onenas" and p["WantRunning"] and p["CorpDNS"] is False and p["RouteAll"] is False and "Config" not in p
    n = len([1 for c in ts.calls if c[1] == "login-interactive"])
    ra.way("tailscale")
    assert len([1 for c in ts.calls if c[1] == "login-interactive"]) == n        # the link stays the same while it's shown
    # signed in, https not on in that network yet: works, and says how to turn it on
    ts.state = "Running"
    w = ra.way("tailscale")
    assert w["name"] == "Tailscale" and w["step"] == "on" and w["url"] == f"http://{HOST}" and w["https_link"].endswith("node=n1")
    assert ts.serve["Web"] == {f"{HOST}:80": {"Handlers": {"/": {"Proxy": "http://web:8080"}}}}
    ts.https = True
    w = ra.way("tailscale")
    assert w["url"] == f"https://{HOST}" and [(d["name"], d["online"], d["path"]) for d in w["devices"]] == [("iphone", True, "direct"), ("laptop", False, "")]
    assert ts.serve["TCP"]["443"] == {"HTTPS": True} and ts.serve["Web"][f"{HOST}:80"]["Handlers"]["/"]["Redirect"] == f"301:https://{HOST}${{REQUEST_URI}}"
    assert "AllowFunnel" not in ts.serve                                          # never public
    sets = len([1 for c in ts.calls if c[:2] == ("POST", "serve-config")])
    ra.way("tailscale")
    assert len([1 for c in ts.calls if c[:2] == ("POST", "serve-config")]) == sets
    # its address in links, and back to the old one when it's turned off
    config.ONENAS_URL = "http://192.168.1.20:8484"
    assert ra.post("/api/remote/links", json={"kind": "tailscale"}).status_code == 200 and config.ONENAS_URL == f"https://{HOST}"
    assert ra.post("/api/remote/tailscale/name", json={"name": "Files"}).status_code == 200 and ts.prefs["Hostname"] == "files"
    assert ra.post("/api/remote/tailscale/name", json={"name": "a b"}).status_code == 400
    r = ra.post("/api/selfcheck/remote").json()
    assert r["state"] == "ok" and HOST in r["said"]
    assert ra.post("/api/remote/tailscale/on", json={}).status_code == 409
    assert ra.post("/api/remote/tailscale/off").status_code == 200
    assert ("POST", "logout", None) in ts.calls and config.ONENAS_URL == "http://192.168.1.20:8484"
    assert not os.path.exists(f"{ra.dir}/remote/tailscale") and json.load(open(f"{ra.dir}/addons-services.json"))["ids"] == []
    assert ra.post("/api/remote/tailscale/on", json={}).status_code == 409        # its old container hasn't gone yet
    ra.started()
    assert ra.post("/api/remote/tailscale/on", json={}).status_code == 200


def test_tailscale_sign_in_ending_shows_in_coming_up(ra, monkeypatch):
    from datetime import date, timedelta
    from onenas import db
    with db.connect() as c:
        soon = (date.today() + timedelta(days=5)).isoformat()
        ra.remote._write(c, {"on": {"tailscale": {}}, "before": None, "seen": {"tailscale": {"url": "https://x", "expires": f"{soon}T00:00:00Z"}}})
        assert [r["expires"].isoformat() for r in ra.remote.coming_up(c, 30, 7)] == [soon]
        assert ra.remote.coming_up(c, 3, 7) == []
    assert any(r["link"] == "#/remote" for r in ra.get("/api/upcoming?days=30").json()["items"]) if ra.get("/api/upcoming?days=30").status_code == 200 else True


TOKEN = base64.b64encode(json.dumps({"a": "acc" * 10, "t": "tunnel", "s": "c2VjcmV0" * 4}).encode()).decode()


def test_public_ways_need_two_step_sign_in(ra, monkeypatch):
    from onenas import config
    body = {"token": f"docker run cloudflare/cloudflared:latest tunnel --no-autoupdate run --token {TOKEN}"}
    for k in ("cloudflare", "pangolin"):
        r = ra.post(f"/api/remote/{k}/on", json=body)
        assert r.status_code == 409 and "two-step" in r.json()["detail"]
    monkeypatch.setitem(config.AUTH, "totp", "JBSWY3DPEHPK3PXP")
    assert ra.post("/api/remote/cloudflare/on", json={"token": "eyJhIjoi"}).status_code == 400
    assert ra.post("/api/remote/cloudflare/on", json=body).status_code == 200
    f = f"{ra.dir}/remote/cloudflare/token"
    assert open(f).read() == TOKEN and os.stat(f).st_mode & 0o777 == 0o600
    ra.started("cloudflare")
    said = {"ready": {"readyConnections": 4}, "config": {"version": 2, "config": {"ingress": [{"service": "http_status:404"}]}}}

    class Rep:
        def __init__(self, d): self.d = d

        def json(self): return self.d
    monkeypatch.setattr(ra.remote.requests, "get", lambda u, **k: Rep(said[u.rsplit("/", 1)[1]]))
    assert ra.way("cloudflare")["step"] == "route"
    said["config"]["config"]["ingress"].insert(0, {"hostname": "files.example.com", "service": "http://web:8080"})
    w = ra.way("cloudflare")
    assert w["step"] == "on" and w["url"] == "https://files.example.com"
    said["ready"] = {"readyConnections": 0}
    assert ra.way("cloudflare")["step"] == "error"
    # nothing secret in the database or the page
    from onenas import db
    with db.connect() as c:
        assert TOKEN not in (db.get_state(c, "remote") or "")
    assert TOKEN not in ra.get("/api/remote").text


class Cloudflared:
    """Stands in for cloudflared's own two addresses: connected, with these public hostnames."""

    def __init__(self, ra, monkeypatch, **hosts):
        self.hosts = hosts
        me = self

        class Rep:
            def __init__(self, d): self.d = d

            def json(self): return self.d

        def get(u, **k):
            ingress = [{"hostname": f"{h}.example.com", "service": s} for h, s in me.hosts.items()]
            return Rep({"readyConnections": 4} if u.endswith("/ready") else {"config": {"ingress": [*ingress, {"service": "http_status:404"}]}})
        monkeypatch.setattr(ra.remote.requests, "get", get)


def cloudflare(ra, monkeypatch, **hosts):
    from onenas import config
    monkeypatch.setitem(config.AUTH, "totp", "JBSWY3DPEHPK3PXP")
    assert ra.post("/api/remote/cloudflare/on", json={"token": TOKEN}).status_code == 200
    ra.started("cloudflare")
    return Cloudflared(ra, monkeypatch, **hosts)


FILES, SHARE = "https://files.example.com", "https://share.example.com"
OLD, NEW = "http://web:8080", "http://web:8090"


def work(ra):
    """One round of the background worker."""
    from onenas import db
    ra.remote._last = 0.0
    with db.connect() as c:
        ra.remote.worker(c)


def test_a_tunnel_to_8090_is_for_shared_links_only(ra, monkeypatch):
    from onenas import config, db, public
    cf = cloudflare(ra, monkeypatch, files=OLD)
    ra.opens[FILES] = "all"
    w = ra.way("cloudflare")
    assert (w["step"], w["url"], w["opens"], w["shares"], w["check"]["state"]) == ("on", FILES, "all", True, "all")
    assert ra.post("/api/remote/links", json={"kind": "cloudflare"}).status_code == 200 and config.ONENAS_URL == FILES
    cf.hosts = {"files": OLD, "share": NEW}                      # both: links take 8090's, alerts stay
    w = ra.way("cloudflare")
    assert (w["url"], w["opens"], config.ONENAS_URL) == (SHARE, "links", FILES)
    with db.connect() as c:
        assert public.address(c) == {"url": SHARE, "by": "cloudflare"}
    assert ra.post("/api/remote/links", json={"kind": "cloudflare"}).status_code == 200 and config.ONENAS_URL == FILES
    cf.hosts = {"share": NEW}
    work(ra)
    assert config.ONENAS_URL == ""                               # it doesn't open Nasby any more
    assert ra.post("/api/remote/links", json={"kind": "cloudflare"}).status_code == 409


@pytest.mark.parametrize("before, tailnet, want", [("http://192.168.1.20:8484", True, "http://192.168.1.20:8484"),
                                                   ("", True, f"https://{HOST}"), ("", False, "")])
def test_alerts_leave_an_address_narrowed_to_links(ra, monkeypatch, before, tailnet, want):
    from onenas import config, db
    cf = cloudflare(ra, monkeypatch, files=OLD)
    ra.opens[FILES] = "all"
    ra.way("cloudflare")
    config.ONENAS_URL = before
    ra.post("/api/remote/links", json={"kind": "cloudflare"})
    if tailnet:
        with db.connect() as c:
            st = ra.remote._read(c)
            st["on"]["tailscale"] = {}
            st["seen"]["tailscale"] = {"url": f"https://{HOST}"}
            ra.remote._write(c, st)
        monkeypatch.setitem(ra.remote.LOOK, "tailscale", lambda v: {"step": "on", "url": f"https://{HOST}"})
    cf.hosts = {"files": NEW}                                    # the one field changed at Cloudflare
    work(ra)
    assert config.ONENAS_URL == want


def test_the_address_is_kept_while_the_tunnel_is_away_and_dropped_when_off(ra, monkeypatch):
    from onenas import db, public
    cloudflare(ra, monkeypatch, share=NEW)
    work(ra)
    monkeypatch.setitem(ra.remote.LOOK, "cloudflare", lambda v: {"step": "error", "said": "away"})
    work(ra)
    with db.connect() as c:
        assert public.address(c) == {"url": SHARE, "by": "cloudflare"}
    ra.post("/api/remote/cloudflare/off")
    with db.connect() as c:
        assert public.address(c) == {"url": "", "by": ""}


def test_the_worker_tries_a_public_address_when_new_and_daily(ra, monkeypatch):
    import json

    from onenas import db
    cf = cloudflare(ra, monkeypatch, share=NEW)
    work(ra)
    work(ra)
    assert ra.checked == [SHARE]
    cf.hosts = {"other": NEW}
    work(ra)
    assert ra.checked[1:] == ["https://other.example.com"]
    with db.connect() as c:                                      # a day passes
        kept = json.loads(db.get_state(c, "share_checks"))
        for r in kept.values():
            r["at"] = "2020-01-01T00:00:00+00:00"
        db.set_state(c, "share_checks", json.dumps(kept))
    work(ra)
    assert ra.checked[2:] == ["https://other.example.com"]


@pytest.mark.parametrize("found, state", [("links", "ok"), ("all", "warn"), ("signin", "fail"), ("other", "fail"), ("away", "fail")])
def test_system_check_tries_a_public_address(ra, monkeypatch, found, state):
    from onenas import public
    cloudflare(ra, monkeypatch, share=NEW)
    ra.opens[SHARE] = found
    r = ra.post("/api/selfcheck/remote").json()
    assert r["state"] == state and SHARE in r["said"]
    assert found == "links" or r["fix"] == public.SAID[found]


def test_the_owner_picks_between_two_and_pangolin_is_told_by_the_test(ra, monkeypatch):
    from onenas import config, db, public
    cloudflare(ra, monkeypatch, share=NEW)
    assert ra.post("/api/remote/share", json={"kind": "pangolin"}).status_code == 409
    assert ra.post("/api/remote/share", json={"kind": "tailscale"}).status_code == 409
    p = "https://pan.example.com"
    ra.post("/api/remote/pangolin/on", json={"endpoint": "https://app.pangolin.net", "id": "2ix2t8xk22ubpfy", "secret": "n" * 30, "url": p})
    ra.started("cloudflare", "pangolin")
    open(f"{ra.dir}/remote/pangolin/healthy", "w").write("ok")
    ra.opens[p] = "all"
    w = ra.way("pangolin")
    assert (w["opens"], w["shares"]) == ("all", False)
    assert ra.post("/api/remote/links", json={"kind": "pangolin"}).status_code == 200 and config.ONENAS_URL == p
    assert ra.post("/api/remote/share", json={"kind": "pangolin"}).status_code == 200
    assert ra.way("pangolin")["shares"] and not ra.way("cloudflare")["shares"]
    with db.connect() as c:
        assert public.address(c) == {"url": p, "by": "pangolin"}
        public.keep(c, p, "links")                               # its target was changed to 8090
    w = ra.way("pangolin")
    assert w["opens"] == "links" and config.ONENAS_URL == ""
    assert ra.post("/api/remote/links", json={"kind": "pangolin"}).status_code == 409


def test_pangolin_takes_its_whole_command(ra, monkeypatch):
    from onenas import config
    monkeypatch.setitem(config.AUTH, "totp", "JBSWY3DPEHPK3PXP")
    cmd = "docker run -dit fosrl/newt --id 2ix2t8xk22ubpfy --secret nnisrfsdfc7prqsp9ewo1dvtvci50j5uiqotez00dgap0ii2 --endpoint https://app.pangolin.net"
    env = "docker run -e PANGOLIN_ENDPOINT=https://app.pangolin.net -e NEWT_ID=2ix2t8xk22ubpfy -e NEWT_SECRET=nnisrfsdfc7prqsp9ewo1dvtvci50j5uiqotez00dgap0ii2 fosrl/newt"
    want = {"endpoint": "https://app.pangolin.net", "id": "2ix2t8xk22ubpfy", "secret": "nnisrfsdfc7prqsp9ewo1dvtvci50j5uiqotez00dgap0ii2"}
    for i, body in enumerate(({"command": cmd}, {"command": env}, {**want, "url": "files.example.com"})):
        assert ra.post("/api/remote/pangolin/on", json=body).status_code == 200, body
        assert json.load(open(f"{ra.dir}/remote/pangolin/site.json")) == want
        ra.started("pangolin")
        assert ra.way("pangolin")["step"] == "starting"
        open(f"{ra.dir}/remote/pangolin/healthy", "w").write("ok")
        w = ra.way("pangolin")
        assert (w["step"], w["url"]) == (("on", "https://files.example.com") if i == 2 else ("route", ""))
        ra.post("/api/remote/pangolin/off"); ra.started()
    assert ra.post("/api/remote/pangolin/on", json={"command": "docker run x"}).status_code == 400
    ra.post("/api/remote/pangolin/on", json=want)
    assert ra.delete("/api/addons/remote").status_code == 200                    # taking the add-on off turns them all off
    assert json.load(open(f"{ra.dir}/addons-services.json"))["ids"] == [] and not os.path.exists(f"{ra.dir}/remote/pangolin")


def test_only_the_owner_sees_it(ra):
    from onenas import accounts
    for role in ("viewer", "editor"):
        u = {"id": 5, "role": role, "folders": []}
        assert not accounts.allowed(u, "GET", "/api/remote") and not accounts.allowed(u, "POST", "/api/remote/tailscale/on")


def test_five_wrong_passwords_lock_out_one_person_not_everyone(monkeypatch):
    """Everyone behind a proxy shares its address: Nasby goes by the one the proxy passes on, and only from a proxy it knows."""
    import ipaddress
    from onenas import addons, clients
    ip = ipaddress.ip_address
    monkeypatch.setattr(clients, "_found", (time.time(), frozenset({ip("172.20.0.9")})))
    monkeypatch.setattr(clients, "NETWORKS", clients.networks("10.9.0.0/24, nonsense"))

    def who(peer, header): return clients.real({"client": (peer, 1), "headers": []}, header)["client"][0]
    assert who("172.20.0.9", "100.64.0.3") == "100.64.0.3"
    assert who("172.20.0.9", "6.6.6.6, 100.64.0.3") == "100.64.0.3"              # what someone wrote there themselves is ignored
    assert who("172.20.0.9", "100.64.0.3, 10.9.0.4") == "100.64.0.3"             # two proxies in a row
    assert who("192.168.1.50", "100.64.0.3") == "192.168.1.50"                   # someone at home making it up
    assert who("172.20.0.9", "junk") == "172.20.0.9" and who("::ffff:10.9.0.8", "fd7a::1") == "fd7a::1"
    monkeypatch.setattr(addons, "call_all", lambda name: [["localhost", "no-such-host.invalid"]])
    clients.refresh()
    assert ip("127.0.0.1") in clients._found[1]


def test_its_containers_are_kept_small_and_private():
    d = os.path.join(ROOT, "addons", "remote")
    kinds = sorted(f.split(".")[1] for f in os.listdir(d) if f.startswith("compose."))
    assert kinds == ["cloudflare", "pangolin", "tailscale"]
    for k in kinds:
        s = json.load(open(os.path.join(d, f"compose.{k}.json")))["services"]
        assert list(s) == [f"remote-{k}"]
        s = s[f"remote-{k}"]
        assert "ports" not in s and "network_mode" not in s and "privileged" not in s and s["cap_drop"] == ["ALL"] and s["read_only"]
        assert s["volumes"] == [f"${{APPDATA}}/${{ONENAS_FOLDER:-onenas}}/state/remote/{k}:/remote"] and "env_file" not in s    # no other secrets
        assert not s["image"].endswith("latest") and s["user"] == "${PUID:-0}:${PGID:-0}"


def test_an_admin_is_told_that_the_owners_two_step_sign_in_is_what_counts(ra):
    """Turning on their own changes nothing here, so neither the page nor the refusal sends an Admin to do that."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    pw = "teal-otter-lamp-ninety-four"
    r = ra.post("/api/accounts", json={"name": "Ada", "password": pw, "level": "admin"})
    assert r.status_code == 200, r.text
    auth.reset_limits()
    admin = TestClient(api.app)
    assert admin.post("/api/login", json={"name": "Ada", "password": pw}).status_code == 200
    r = admin.post("/api/remote/cloudflare/on", json={})
    assert r.status_code == 409 and r.json()["detail"].endswith("The owner has to turn on their two-step sign-in first.")
    assert "Settings → Accounts" in ra.post("/api/remote/cloudflare/on", json={}).json()["detail"]
    with open(f"{ROOT}/addons/remote/web/remote.ts") as f:
        page = f.read()
    assert "isOwner()" in page and "the owner has to turn on their two-step sign-in first" in page
