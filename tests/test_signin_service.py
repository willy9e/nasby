"""Signing in with another service (oidc.py). The service here is made up, with keys of its own, and can lie in every way."""
import base64
import contextlib
import hashlib
import itertools
import json
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, unquote, urlsplit

import pytest
from cryptography.hazmat.primitives import hashes, hmac
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from conftest import TEST_PASSWORD, client, reset_db

PW = "Another-Good-Pass-77"
HOME = "http://testserver"
CLIENT, SECRET = "nasby-test", "made up: +/%"
PROOF = "p" * 50
CODE_BACK = "nasby://signin?code="


def b64(b):
    return base64.urlsafe_b64encode(b if isinstance(b, bytes) else json.dumps(b).encode()).rstrip(b"=").decode()


def num(n, size=None):
    return b64(n.to_bytes(size or (n.bit_length() + 7) // 8, "big"))


def s256(v):
    return b64(hashlib.sha256(v.encode()).digest())


class Service:
    """Speaks OpenID Connect the way it should, until a test changes something."""

    def __init__(self):
        self.rsa, self.ec, self.stranger = (rsa.generate_private_key(65537, 2048), ec.generate_private_key(ec.SECP256R1()), rsa.generate_private_key(65537, 2048))
        self.count = itertools.count()
        srv = self
        self.reset()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def answer(self, form=None):
                srv.asked.append((self.command, self.path, dict(self.headers), form))
                name = {"/.well-known/openid-configuration": "about", "/keys": "keys", "/token": "token"}.get(self.path)
                if srv.hold:
                    srv.held.set()
                    srv.hold.wait(10)
                time.sleep(srv.slow)
                code, body, head = srv.special.get(name) or (200, None, {})
                if body is None:
                    if name == "token":
                        code, body = srv.token(form, self.headers)
                    else:
                        body = {"about": srv.about, "keys": srv.keys}.get(name, lambda: {})()
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                if srv.drip:                                       # one header after another, and never an end
                    with contextlib.suppress(OSError):
                        self.wfile.write(b"HTTP/1.1 200 OK\r\n")
                        for i in range(60):
                            self.wfile.write(b"X-%d: a\r\n" % i)
                            time.sleep(srv.drip)
                    return
                with contextlib.suppress(OSError):
                    self.send_response(code)
                    for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **head}.items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(raw)

            def do_GET(self):
                self.answer()

            def do_POST(self):
                self.answer(dict(parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode())))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self):
        self.asked, self.codes, self.special = [], {}, {}
        self.more, self.claims, self.head = {}, {}, {}             # changes to what it says of itself, and to its tokens
        self.alg, self.key, self.secret, self.published = "RS256", None, SECRET, None
        self.sign, self.slow, self.drip, self.hold, self.held = None, 0, 0, None, threading.Event()

    def about(self):
        return {"issuer": self.url, "authorization_endpoint": self.url + "/authorize", "token_endpoint": self.url + "/token", "jwks_uri": self.url + "/keys",
                "id_token_signing_alg_values_supported": ["RS256"], **self.more}

    def keys(self):
        if self.published is not None:
            return self.published
        n, e = self.rsa.public_key().public_numbers(), self.ec.public_key().public_numbers()
        return {"keys": [{"kty": "RSA", "kid": "r1", "use": "sig", "alg": "RS256", "n": num(n.n), "e": num(n.e)},
                         {"kty": "EC", "kid": "e1", "crv": "P-256", "x": num(e.x, 32), "y": num(e.y, 32)}]}

    def allow(self, url, sub, **claims):
        """Somebody signs in there and is sent back: the address the browser goes to."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert url.startswith(self.url + "/authorize?") and q["code_challenge_method"] == "S256" and q["response_type"] == "code"
        code = f"code-{next(self.count)}"          # never the same again: a late question from the test before would use up this one's
        self.codes[code] = (q, {"iss": self.url, "sub": sub, "aud": q["client_id"], "nonce": q["nonce"], **claims})
        return f"{q['redirect_uri']}?code={code}&state={q['state']}"

    def token(self, form, headers):
        kind, _, given = headers.get("Authorization", "").partition(" ")
        who = [unquote(x) for x in base64.b64decode(given).decode().split(":", 1)] if kind == "Basic" else [form.get("client_id"), form.get("client_secret")]
        q, claims = self.codes.pop(form["code"], (None, None))
        if who != [CLIENT, self.secret]:
            return 401, {"error": "invalid_client"}
        if not q or form["redirect_uri"] != q["redirect_uri"] or s256(form["code_verifier"]) != q["code_challenge"]:
            return 400, {"error": "invalid_grant", "error_description": "<b>secret words</b>"}
        now = int(time.time())
        said = {k: v for k, v in {"iat": now, "exp": now + 300, **claims, **self.claims}.items() if v is not ...}
        return 200, {"access_token": "x", "token_type": "Bearer", "id_token": self.made(said)}

    def made(self, said):
        head = {k: v for k, v in {"alg": self.alg, "kid": "r1" if self.alg == "RS256" else "e1", "typ": "JWT", **self.head}.items() if v is not ...}
        what = f"{b64(head)}.{b64(said)}"
        if self.sign:
            return f"{what}.{b64(self.sign(what.encode()))}"
        if self.alg == "ES256":
            r, s = decode_dss_signature((self.key or self.ec).sign(what.encode(), ec.ECDSA(hashes.SHA256())))
            return f"{what}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        return f"{what}.{b64((self.key or self.rsa).sign(what.encode(), padding.PKCS1v15(), hashes.SHA256()))}"


@pytest.fixture(scope="module")
def _service():
    s = Service()
    yield s
    s.server.shutdown()
    s.server.server_close()


@pytest.fixture()
def there(_service):
    from nasby import oidc
    from nasby import activity
    _service.reset()
    oidc.forget()
    oidc._begun.clear()
    activity._recent.clear()
    yield _service
    oidc.forget()


@pytest.fixture()
def owner(there):
    from nasby import auth, config
    reset_db()
    cl = client(addons=())
    yield cl
    auth.reset_limits()
    config.invalidate()


def browser(base=HOME):
    from fastapi.testclient import TestClient
    from nasby import api
    return TestClient(api.app, base_url=base, follow_redirects=False)


def rows(sql, *args):
    from nasby import db
    with db.connect() as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else []


def form(there, **more):
    return {"kind": "own", "name": "Our door", "issuer": there.url, "client_id": CLIENT, "secret": SECRET, "address": HOME, **more}


def where(r):
    assert r.status_code == 303, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.headers["location"]


def set_up(owner, there, base=HOME, **more):
    """The owner sets it up, tests it and turns it on."""
    r = owner.put("/api/signin/service", json=form(there, **more))
    assert r.status_code == 200, r.text
    r = owner.post("/api/signin/service/test")
    assert r.status_code == 200, r.text
    assert where(owner.get(there.allow(r.json()["url"], "whoever"), follow_redirects=False)) == "/login#/settings/accounts?signin=tested"
    r = owner.put("/api/signin/service", json={"on": True})
    assert r.status_code == 200, r.text
    return r.json()


def make(owner, name, level="editor", **more):
    r = owner.post("/api/accounts", json={"name": name, "password": PW, "level": level, **({"everything": True} if level != "admin" and "folders" not in more else {}), **more})
    assert r.status_code == 200, r.text
    return r.json()


def password(name, pw=PW, **more):
    from nasby import auth
    auth.reset_limits()
    b = browser()
    r = b.post("/api/login", json={"name": name, "password": pw, **more})
    assert r.status_code == 200, r.text
    return b


def connect(b, there, sub, pw=PW, **claims):
    r = b.post("/api/me/signin/start", json={"password": pw})
    assert r.status_code == 200, r.text
    return where(b.get(there.allow(r.json()["url"], sub, **claims), follow_redirects=False)).rpartition("signin=")[2]


def come_in(there, sub, b=None, **claims):
    b = b or browser()
    r = b.get(there.allow(where(b.get("/api/signin/go")), sub, **claims))
    return b, where(r)


def me(b):
    r = b.get("/api/me")
    return r.json()["login"] if r.status_code == 200 else None


@pytest.fixture()
def on(owner, there):
    """It's on, and Ann has connected number 7 there."""
    set_up(owner, there)
    make(owner, "Ann")
    ann = password("Ann")
    assert connect(ann, there, "7", email="ann@example.com") == "connected"
    return owner


# ---------------------------------------------------------------- the way it should go
@pytest.mark.parametrize("kind", ["owner", "admin", "editor", "one folder"])
def test_everybody_who_connected_gets_into_their_own_account(owner, there, kind):
    set_up(owner, there)
    if kind == "owner":
        who, b, page = "", owner, "settings/accounts"
        assert owner.post("/api/me/signin/start", json={"password": PW}).status_code == 403
        pw = TEST_PASSWORD
    else:
        make(owner, "Ann", "admin" if kind == "admin" else "editor", **({"folders": ["Docs"]} if kind == "one folder" else {}))
        who, b, pw, page = "Ann", password("Ann"), PW, "settings/accounts" if kind == "admin" else "me"
    assert b.get("/api/me/signin").json() == {"name": "Our door", "connected": False, "label": "", "came_by_it": False}
    url = b.post("/api/me/signin/start", json={"password": pw}).json()["url"]
    assert where(b.get(there.allow(url, "42", email="ann@example.com"), follow_redirects=False)) == f"/login#/{page}?signin=connected"
    assert b.get("/api/me/signin").json() == {"name": "Our door", "connected": True, "label": "ann@example.com", "came_by_it": False}
    new, to = come_in(there, "42")
    assert to == "/login?signin=in" and me(new) == who
    assert new.get("/api/me/signin").json()["came_by_it"] is True and b.get("/api/me/signin").json()["came_by_it"] is False
    assert new.get("/api/me").json()["level"] == {"owner": "owner", "admin": "admin"}.get(kind, "editor")
    assert new.get("/api/me").json()["folders"] == (["Docs"] if kind == "one folder" else [])
    [s] = rows("SELECT via, user_id FROM sessions WHERE via IS NOT NULL")
    assert (s["user_id"] is None) == (kind == "owner")
    log = owner.get("/api/activity?kind=signin").json()["rows"][0]
    assert (log["detail"], log["who"]) == ("Signed in with Our door", who)
    assert "nasby_signin" not in new.cookies                      # what was begun is over


def test_the_button_is_there_only_while_its_on(owner, there):
    assert browser().get("/api/auth/state").json()["service"] is None
    assert where(browser().get("/api/signin/go")) == "/login?signin=off"
    owner.put("/api/signin/service", json=form(there))
    assert browser().get("/api/auth/state").json()["service"] is None          # not before the test
    assert owner.put("/api/signin/service", json={"on": True}).status_code == 409
    set_up(owner, there)
    assert browser().get("/api/auth/state").json()["service"] == "Our door"
    make(owner, "Ann")
    ann = password("Ann")
    connect(ann, there, "7")
    phone, _ = come_in(there, "7")
    begun = browser()
    url = there.allow(where(begun.get("/api/signin/go")), "7")
    assert owner.delete("/api/signin/service").json() == {"ok": True}
    assert browser().get("/api/auth/state").json()["service"] is None and where(browser().get("/api/signin/go")) == "/login?signin=off"
    assert me(phone) is None and me(ann) == "Ann"                              # who came in by it is out, who typed a password isn't
    assert where(begun.get(url)) == "/login?signin=off" and me(begun) is None    # nor does one get in who was on the way
    assert owner.get("/api/signin/service").json()["people"] == 0
    assert me(password("Ann")) == "Ann"


def test_what_the_service_is_asked(on, there):
    b = browser()
    r = b.get("/api/signin/go")
    q = parse_qs(urlsplit(where(r)).query)
    assert q["redirect_uri"] == [HOME + "/api/signin/back"] and q["scope"] == ["openid email"]
    ck = r.headers["set-cookie"].lower()
    assert "httponly" in ck and "samesite=lax" in ck and "path=/" in ck and "max-age=300" in ck
    there.asked.clear()
    b.get(there.allow(where(b.get("/api/signin/go")), "7"))
    [(_, _, head, sent)] = [a for a in there.asked if a[1] == "/token"]
    assert "client_secret" not in sent and sent["grant_type"] == "authorization_code" and head["Authorization"].startswith("Basic ")


def test_a_service_that_takes_the_secret_in_the_form(on, there):
    from nasby import oidc
    there.more = {"token_endpoint_auth_methods_supported": ["client_secret_post"]}
    oidc.forget()
    assert come_in(there, "7")[1] == "/login?signin=in"


def test_both_kinds_of_key(on, there):
    there.alg = "ES256"
    assert come_in(there, "7")[1] == "/login?signin=in"


# ---------------------------------------------------------------- who doesn't get in
def test_an_account_there_that_nobody_connected(on, there):
    b, to = come_in(there, "8")
    assert to == "/login?signin=unknown" and me(b) is None
    b, to = come_in(there, "8", email="ann@example.com", preferred_username="Ann", name="Ann")       # the same address, another number
    assert to == "/login?signin=unknown" and me(b) is None
    assert not rows("SELECT 1 FROM users WHERE name <> 'Ann'")                  # and nobody gets an account by it
    assert rows("SELECT count(*) AS n FROM activity WHERE kind = 'signin_failed'")[0]["n"] == 1        # written down, once


@pytest.mark.parametrize("how", ["off", "ended", "gone"])
def test_an_account_that_may_not_be_used_is_told_what_a_stranger_is(on, there, how):
    uid = on.get("/api/accounts").json()[0]["id"]
    inside, _ = come_in(there, "7")
    if how == "gone":
        on.delete(f"/api/accounts/{uid}")
    elif how == "off":
        assert on.put(f"/api/accounts/{uid}", json={"disabled": True}).status_code == 200
    else:                                         # its last day was yesterday
        rows("UPDATE users SET ends_on = %s WHERE id = %s", date.today() - timedelta(days=1), uid)
    assert me(inside) is None
    b, to = come_in(there, "7")
    stranger, other = come_in(there, "8")
    assert to == other == "/login?signin=unknown" and me(b) is None
    assert len(rows("SELECT 1 FROM sessions WHERE via IS NOT NULL")) == (how == "ended")       # only the one from before that day, which opens nothing


def test_turned_off_while_an_app_or_a_code_waits(on, there):
    b = browser()
    where(b.get(there.allow(where(b.get(f"/api/signin/go?app={s256(PROOF)}")), "7")))
    code = _yes(b).json()["app"].removeprefix(CODE_BACK)
    uid = on.get("/api/accounts").json()[0]["id"]
    on.put(f"/api/accounts/{uid}", json={"disabled": True})
    r = b.post("/api/signin/app", json={"code": code, "verifier": PROOF})
    assert r.status_code == 401 and r.json()["signin"] in ("old", "unknown") and "set-cookie" not in r.headers


def test_an_account_there_that_nobody_connected_shuts_nobody_out(on, there):
    """Another website can send a browser off to the service, which sends it back at once as whoever is signed in there. It
    must not be able to shut the household out of their passwords with that."""
    from nasby import auth
    auth.reset_limits()
    b = browser()
    for _ in range(auth.FAIL_LIMIT * 2):
        assert come_in(there, "8", b)[1] == "/login?signin=unknown"
    assert b.post("/api/login", json={"name": "Ann", "password": PW}).status_code == 200
    assert rows("SELECT count(*) AS n FROM activity WHERE kind = 'signin_failed'")[0]["n"] == 1        # and doesn't fill the log


def test_who_is_locked_out_doesnt_come_in_this_way_either(on, there):
    from nasby import auth
    auth.reset_limits()
    b = browser()
    url = there.allow(where(b.get("/api/signin/go")), "7")                       # begun before it was locked
    for _ in range(auth.FAIL_LIMIT):
        auth.failed("testclient")
    assert where(b.get("/api/signin/go")) == "/login?signin=wait"
    assert where(b.get(url)) == "/login?signin=wait" and me(b) is None


def test_one_address_begins_only_so_often_and_the_password_goes_on(on, there):
    from nasby import auth, oidc
    auth.reset_limits()
    b = browser()
    said = [where(b.get("/api/signin/go")) for _ in range(oidc.BEGINS + 5)]
    assert said[oidc.BEGINS:] == ["/login?signin=wait"] * 5 and "/login?signin=wait" not in said[:oidc.BEGINS]
    assert not auth.locked_for("testclient") and b.post("/api/login", json={"name": "Ann", "password": PW}).status_code == 200


def test_while_the_service_takes_its_time_the_password_still_works(on, there):
    """As many as may try at once are waiting for the service: they aren't tries of a password."""
    from nasby import auth
    auth.reset_limits()
    began = [(b, there.allow(where(b.get("/api/signin/go")), "7")) for b in (browser() for _ in range(auth.FAIL_LIMIT))]
    there.hold = threading.Event()
    ts = [threading.Thread(target=b.get, args=(url,)) for b, url in began]
    for t in ts:
        t.start()
    try:
        assert there.held.wait(5)
        time.sleep(0.3)
        assert browser().post("/api/login", json={"name": "Ann", "password": PW}).status_code == 200
    finally:
        there.hold.set()
        for t in ts:
            t.join(10)


def test_a_service_that_fails_shuts_nobody_out_of_their_password(on, there):
    """Somebody presses the button ten times while the service is away or badly set up. The password still works."""
    from nasby import auth, oidc
    auth.reset_limits()
    for special in ((500, {}, {}), (401, {"error": "invalid_client"}, {}), (200, b"<html>", {}), (404, {}, {}), (403, {}, {}), (302, b"", {"Location": "/x"}),
                    (400, {"error": "invalid_grant"}, {}), (400, b"no", {})):
        there.special = {"token": special}
        for _ in range(3):
            assert come_in(there, "7")[1] in ("/login?signin=refused", "/login?signin=away")
    there.special, there.alg = {}, "HS256"
    there.sign = lambda what: b"x"
    for _ in range(4):
        come_in(there, "7")
    there.special = {"about": (503, {}, {})}
    oidc.forget()
    assert where(browser().get("/api/signin/go")) == "/login?signin=away"
    b = browser()
    assert b.post("/api/login", json={"name": "Ann", "password": PW}).status_code == 200


# ---------------------------------------------------------------- answers that aren't right
def _hs256(key):
    def sign(what):
        h = hmac.HMAC(key, hashes.SHA256())
        h.update(what)
        return h.finalize()
    return sign


def _pem(s):
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return s.rsa.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)


HOUR = 3600
LIES = {
    "no signature": lambda s: vars(s).update(head={"alg": "none"}, sign=lambda w: b""),
    "none, in other letters": lambda s: vars(s).update(head={"alg": "nOnE"}),
    "the client secret as the key": lambda s: vars(s).update(head={"alg": "HS256"}, sign=_hs256(SECRET.encode())),
    "the published key as a secret": lambda s: vars(s).update(head={"alg": "HS256"}, sign=_hs256(_pem(s))),
    "a published secret": lambda s: vars(s).update(head={"alg": "HS256", "kid": "o"}, sign=_hs256(b"k"), published={"keys": [{"kty": "oct", "kid": "o", "k": b64(b"k")}]}),
    "a published secret, called RS256": lambda s: vars(s).update(head={"kid": "o"}, sign=_hs256(b"k"), published={"keys": [{"kty": "oct", "kid": "o", "k": b64(b"k"), "alg": "RS256"}]}),
    "another key": lambda s: vars(s).update(key=s.stranger),
    "a key it doesn't publish": lambda s: vars(s).update(key=s.stranger, head={"kid": "zz"}),
    "its own key along in the token": lambda s: vars(s).update(key=s.stranger, head={"kid": "zz", "jwk": {"kty": "RSA", "kid": "zz", "n": num(s.stranger.public_key().public_numbers().n), "e": "AQAB"}, "jku": s.url + "/keys"}),
    "no key named": lambda s: vars(s).update(head={"kid": ...}),
    "a key's name that isn't one": lambda s: vars(s).update(head={"kid": ["r1"]}),
    "RS256 by an EC key": lambda s: vars(s).update(head={"kid": "e1"}),
    "ES256 by an RSA key": lambda s: vars(s).update(head={"alg": "ES256"}),
    "ES256 with an empty signature": lambda s: vars(s).update(alg="ES256", sign=lambda w: bytes(64)),
    "ES256 with a short one": lambda s: vars(s).update(alg="ES256", sign=lambda w: b"\x01"),
    "PS256": lambda s: vars(s).update(head={"alg": "PS256"}),
    "an extension it insists on": lambda s: vars(s).update(head={"crit": ["b64"], "b64": False}),
    "a key for something else": lambda s: vars(s).update(published={"keys": [{**s.keys()["keys"][0], "use": "enc"}]}),
    "two keys of one name": lambda s: vars(s).update(published={"keys": [s.keys()["keys"][0]] * 2}),
    "a weak key": lambda s: _weak(s),
    "a point that's on no curve": lambda s: vars(s).update(alg="ES256", published={"keys": [{**s.keys()["keys"][1], "x": num(5, 32)}]}),
    "keys that aren't any": lambda s: vars(s).update(published={"keys": [None, 5, "x", {"kid": "r1", "kty": "RSA", "n": 5, "e": None}]}),
    "no keys": lambda s: vars(s).update(published={"keys": "r1"}),
    "another service": lambda s: s.claims.update(iss="https://accounts.google.com"),
    "this service, with a slash": lambda s: s.claims.update(iss=s.url + "/"),
    "no service": lambda s: s.claims.update(iss=...),
    "another program": lambda s: s.claims.update(aud="somebody-else"),
    "nobody": lambda s: s.claims.update(aud=...),
    "a program that begins the same": lambda s: s.claims.update(aud=CLIENT + "x"),
    "several, and who asked isn't said": lambda s: s.claims.update(aud=[CLIENT, "x"]),
    "several, asked by another": lambda s: s.claims.update(aud=[CLIENT, "x"], azp="x"),
    "one, asked by another": lambda s: s.claims.update(azp="x"),
    "one that's over": lambda s: s.claims.update(iat=int(time.time()) - 100, exp=int(time.time()) - 90),
    "one without an end": lambda s: s.claims.update(exp=...),
    "an end that isn't a time": lambda s: s.claims.update(exp="9999999999"),
    "an end that's true": lambda s: s.claims.update(exp=True),
    "one from last hour": lambda s: s.claims.update(iat=int(time.time()) - HOUR),
    "one from the next hour": lambda s: s.claims.update(iat=int(time.time()) + HOUR, exp=int(time.time()) + 2 * HOUR),
    "one that isn't good yet": lambda s: s.claims.update(nbf=int(time.time()) + HOUR),
    "one without a beginning": lambda s: s.claims.update(iat=...),
    "another attempt": lambda s: s.claims.update(nonce="n" * 43),
    "no attempt": lambda s: s.claims.update(nonce=...),
    "an attempt that isn't text": lambda s: s.claims.update(nonce=[1]),
    "nobody's number": lambda s: s.claims.update(sub=...),
    "an empty number": lambda s: s.claims.update(sub=""),
    "a number that isn't text": lambda s: s.claims.update(sub=7),
    "a number with a zero byte": lambda s: s.claims.update(sub="7\x00"),
    "a very long number": lambda s: s.claims.update(sub="7" * 5000),
}


def _weak(s):
    key = rsa.generate_private_key(65537, 1024)
    n = key.public_key().public_numbers()
    vars(s).update(key=key, published={"keys": [{"kty": "RSA", "kid": "r1", "n": num(n.n), "e": num(n.e)}]})


@pytest.mark.parametrize("lie", LIES)
def test_an_answer_that_isnt_right_lets_nobody_in(on, there, lie):
    from nasby import oidc
    LIES[lie](there)
    oidc.forget()                                 # its keys, from when Ann connected
    b, to = come_in(there, "7")
    assert to == "/login?signin=refused" and me(b) is None and not rows("SELECT 1 FROM sessions WHERE via IS NOT NULL")


def test_infinity_is_no_time(on, there):
    real = there.made
    there.made = lambda said: real({**said, "exp": float("inf")})
    try:
        assert come_in(there, "7")[1] == "/login?signin=refused"
    finally:
        del there.made


@pytest.mark.parametrize("change", ["number", "signature", "cut", "more"])
def test_a_changed_token(on, there, change):
    real = there.made

    def made(said):
        head, body, sig = real(said).split(".")
        if change == "number":
            body = b64({**said, "sub": "7"})
        return {"signature": f"{head}.{body}.{sig[:-6]}AAAAAA", "cut": f"{head}.{body}", "more": f"{head}.{body}.{sig}.{sig}"}.get(change, f"{head}.{body}.{sig}")
    there.made = made
    try:
        assert come_in(there, "8" if change == "number" else "7")[1] == "/login?signin=refused"
    finally:
        del there.made


@pytest.mark.parametrize("claims", [{"aud": [CLIENT]}, {"aud": [CLIENT, "x"], "azp": CLIENT}, {"azp": CLIENT}, {"exp": time.time() + 9999.5}])
def test_right_ones_of_other_shapes(on, there, claims):
    there.claims = claims
    assert come_in(there, "7")[1] == "/login?signin=in"


@pytest.mark.parametrize("off", [-40, 40])
def test_a_clock_thats_a_little_off(on, there, off):
    now = int(time.time())
    there.claims = {"iat": now + off, "exp": now + off + 10}
    assert come_in(there, "7")[1] == "/login?signin=in"


def test_a_new_key_is_asked_for_once(on, there, monkeypatch):
    from nasby import oidc
    assert come_in(there, "7")[1] == "/login?signin=in"
    there.rsa, old = there.stranger, there.rsa
    there.head = {"kid": "r2"}
    try:
        there.published = {"keys": [{**there.keys()["keys"][0], "kid": "r2"}]}
        there.asked.clear()
        assert come_in(there, "7")[1] == "/login?signin=refused"                 # asked a moment ago: not again
        assert not [a for a in there.asked if a[1] == "/keys"]
        monkeypatch.setattr(oidc, "KEYS_GAP", 0)
        assert come_in(there, "7")[1] == "/login?signin=in"
        assert len([a for a in there.asked if a[1] == "/keys"]) == 1
        there.head = {"kid": "never"}
        there.asked.clear()
        monkeypatch.setattr(oidc, "KEYS_GAP", 30)
        for _ in range(3):
            come_in(there, "7")
        assert not [a for a in there.asked if a[1] == "/keys"]
    finally:
        there.rsa = old


# ---------------------------------------------------------------- used again, late, and by somebody else
def test_an_answer_is_good_once(on, there):
    b = browser()
    url = there.allow(where(b.get("/api/signin/go")), "7")
    kept = dict(b.cookies)
    assert where(b.get(url)) == "/login?signin=in"
    again = browser()
    again.cookies.update(kept)
    n = len(there.asked)
    assert where(again.get(url)) == "/login?signin=old" and me(again) is None and len(there.asked) == n       # the service isn't even asked


def test_twice_in_one_moment_is_once(on, there):
    from concurrent.futures import ThreadPoolExecutor
    b = browser()
    url = there.allow(where(b.get("/api/signin/go")), "7")
    kept = dict(b.cookies)

    def one(_):
        x = browser()
        x.cookies.update(kept)
        return where(x.get(url))
    with ThreadPoolExecutor(6) as ex:
        said = sorted(ex.map(one, range(6)))
    assert said == ["/login?signin=in"] + ["/login?signin=old"] * 5


def test_another_browser_cant_finish_what_this_one_began(on, there):
    """Being sent a finished address would sign one in to somebody else's account, where one then puts one's files."""
    b = browser()
    url = there.allow(where(b.get("/api/signin/go")), "7")
    other = browser()
    assert where(other.get(url)) == "/login?signin=old" and me(other) is None
    other.get("/api/signin/go")                                                  # one that began something itself has a cookie, but not this one
    url = there.allow(where(b.get("/api/signin/go")), "7")
    assert where(other.get(url)) == "/login?signin=old" and me(other) is None
    assert where(b.get(url)) == "/login?signin=old"                              # and it's used up


def test_five_minutes(on, there):
    b = browser()
    url = there.allow(where(b.get("/api/signin/go")), "7")
    rows("UPDATE state SET value = jsonb_set(value::jsonb, '{exp}', to_jsonb(extract(epoch FROM now()) - 1))::text WHERE key LIKE 'signin:%%'")
    assert where(b.get(url)) == "/login?signin=old" and me(b) is None
    b.get("/api/signin/go")
    assert len(rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%'")) == 1       # and what ran out is swept


@pytest.mark.parametrize("q", ["", "?state=", "?code=x", "?state=x&code=x", "?state=" + "a" * 43 + "&code=x", "?state=%00&code=%00", "?error=<script>alert(1)</script>&state=x"])
def test_made_up_addresses(on, there, q):
    b = browser()
    b.get("/api/signin/go")
    r = b.get("/api/signin/back" + q)
    assert where(r) == "/login?signin=old" and "script" not in r.text


def test_an_answer_for_one_thing_doesnt_do_for_another(on, there):
    """What was begun says what for: a sign-in connects nobody, and connecting signs nobody in."""
    b = password("Ann")
    b.delete("/api/me/signin")
    url = b.post("/api/me/signin/start", json={"password": PW}).json()["url"]
    n = rows("SELECT count(*) AS n FROM sessions")[0]["n"]
    b.get(there.allow(url, "9"))
    assert rows("SELECT count(*) AS n FROM sessions")[0]["n"] == n
    come_in(there, "10", b)
    assert [r["sub"] for r in rows("SELECT sub FROM signin_links")] == ["9"]


def test_what_the_service_says_went_wrong_is_never_repeated(on, there):
    from nasby import auth
    b = browser()
    q = parse_qs(urlsplit(where(b.get("/api/signin/go"))).query)
    r = b.get(f"/api/signin/back?state={q['state'][0]}&error=access_denied&error_description=<b>secret words</b>")
    assert where(r) == "/login?signin=cancelled"
    q = parse_qs(urlsplit(where(b.get("/api/signin/go"))).query)
    r = b.get(f"/api/signin/back?state={q['state'][0]}&error=<b>secret words</b>")
    assert where(r) == "/login?signin=refused"
    q = parse_qs(urlsplit(where(b.get("/api/signin/go"))).query)
    assert where(b.get(f"/api/signin/back?state={q['state'][0]}&code=made-up")) == "/login?signin=refused"
    q = parse_qs(urlsplit(where(b.get("/api/signin/go"))).query)
    assert where(b.get(f"/api/signin/back?state={q['state'][0]}&code=x&iss=https://other.example.com")) == "/login?signin=refused"
    assert "secret words" not in json.dumps(rows("SELECT detail FROM activity")) and not auth._fails.get("testclient")


# ---------------------------------------------------------------- connecting
def test_connecting_needs_the_password(on, there):
    make(on, "Bob")
    bob = password("Bob")
    for body in ({}, {"password": ""}, {"password": TEST_PASSWORD}, {"password": None}):
        r = bob.post("/api/me/signin/start", json=body)
        assert r.status_code == 403 and "set-cookie" not in r.headers
    assert browser().post("/api/me/signin/start", json={"password": PW}).status_code == 401


def test_one_account_there_is_one_persons_here(on, there):
    make(on, "Bob")
    bob = password("Bob")
    assert connect(bob, there, "7") == "taken"
    assert bob.get("/api/me/signin").json()["connected"] is False
    assert me(come_in(there, "7")[0]) == "Ann"
    assert connect(bob, there, "8") == "connected"
    r = bob.post("/api/me/signin/start", json={"password": PW})
    assert r.status_code == 409 and "already" in r.json()["detail"]
    assert {a["name"]: a["signin"] for a in on.get("/api/accounts").json()} == {"Ann": True, "Bob": True}
    assert on.get("/api/signin/service").json()["people"] == 2


def test_two_begun_at_once_connect_one(on, there):
    make(on, "Bob")
    bob, two = password("Bob"), password("Bob")
    a, b = (x.post("/api/me/signin/start", json={"password": PW}).json()["url"] for x in (bob, two))
    assert where(bob.get(there.allow(a, "8"))).endswith("=connected")
    assert where(two.get(there.allow(b, "9"))).endswith("=old")
    assert come_in(there, "9")[1] == "/login?signin=unknown"


def test_connecting_belongs_to_the_browser_and_the_sign_in_that_began_it(on, there):
    """Else somebody sends Bob the address where his account there is connected to theirs, and he signs in to it from then on."""
    make(on, "Bob")
    bad, bob = password("Ann"), password("Bob")
    bad.delete("/api/me/signin")
    url = there.allow(bad.post("/api/me/signin/start", json={"password": PW}).json()["url"], "bobs")
    assert where(bob.get(url)) == "/login?signin=old"
    assert not rows("SELECT 1 FROM signin_links")
    # and somebody who was signed out since connects nothing
    url = there.allow(bad.post("/api/me/signin/start", json={"password": PW}).json()["url"], "8")
    uid = next(a["id"] for a in on.get("/api/accounts").json() if a["name"] == "Ann")
    on.post(f"/api/accounts/{uid}/signout")
    assert where(bad.get(url)).endswith("signin=old") and not rows("SELECT 1 FROM signin_links")


def test_disconnecting_signs_out_what_came_in_by_it(on, there):
    make(on, "Bob")
    assert connect(password("Bob"), there, "8") == "connected"
    ann, (one, _), (two, _), (bob, _) = password("Ann"), come_in(there, "7"), come_in(there, "7"), come_in(there, "8")
    rows("INSERT INTO push_devices (who, kind, endpoint, session) SELECT 'user:1', 'web', 'https://push.invalid/x', token_hash FROM sessions WHERE via IS NOT NULL LIMIT 1")
    assert ann.delete("/api/me/signin").json() == {"ok": True}
    assert (me(ann), me(one), me(two), me(bob)) == ("Ann", None, None, "Bob") and not rows("SELECT 1 FROM push_devices")
    assert come_in(there, "7")[1] == "/login?signin=unknown"
    assert connect(ann, there, "7") == "connected" and me(come_in(there, "7")[0]) == "Ann"


def test_what_its_called_there_is_only_text(on, there):
    make(on, "Bob")
    bob = password("Bob")
    connect(bob, there, "8", email="<img src=x onerror=alert(1)>\u202e\x00\n" + "a" * 500)
    label = bob.get("/api/me/signin").json()["label"]
    assert len(label) == 100 and label.startswith("<img") and label.isprintable()          # as it is: the page escapes it, as all that's typed
    assert "onerror" not in json.dumps(rows("SELECT detail FROM activity"))
    carl = make(on, "Carl") and password("Carl")
    connect(carl, there, "11", email={"a": 1}, name="Carl")
    assert carl.get("/api/me/signin").json()["label"] == "Carl"


# ---------------------------------------------------------------- two-step sign-in
def _two_steps(who):
    """Turns it on for the owner (None) or an account: the secret, and one recovery code."""
    from nasby import config, db, setup, twofa
    secret, (codes, hashed) = twofa.new_secret(), twofa.new_recovery_codes()
    with db.connect() as c:
        if who is None:
            setup._save(c, "totp_secret", secret)
            setup._save(c, "totp_recovery", hashed)
            db.set_state(c, "totp_last_step", "0")
            config.invalidate()
            config.refresh(c, max_age=0)
        else:
            c.execute("UPDATE users SET totp_secret = %s, totp_recovery = %s WHERE name = %s", (secret, hashed, who))
    return lambda: twofa.code_at(secret, int(time.time() // 30)), codes[0]


@pytest.fixture()
def no_two_steps_left():
    yield
    from nasby import config
    config.AUTH.update({"totp": None, "recovery": []})


@pytest.mark.parametrize("who", [None, "Ann"])
def test_the_code_is_asked_for_after_the_service_said_yes(on, there, who, no_two_steps_left):
    if who is None:
        assert connect(on, there, "1", TEST_PASSWORD) == "connected"
    now, spare = _two_steps(who)
    sub, b = "7" if who else "1", browser()
    r = b.get(there.allow(where(b.get("/api/signin/go")), sub))
    assert where(r) == "/login?signin=code" and me(b) is None and "nasby_session" not in r.headers["set-cookie"]
    ask = b.post("/api/signin/code", json={})
    assert ask.status_code == 401 and ask.json() == {"detail": "Enter the code from your authenticator app", "needs_code": True}
    bad = b.post("/api/signin/code", json={"code": "000000"})
    assert bad.status_code == 401 and bad.json()["needs_code"] is True and me(b) is None
    assert browser().post("/api/signin/code", json={"code": now()}).json()["signin"] == "old"      # another browser has nothing to add a code to
    code = now()
    good = b.post("/api/signin/code", json={"code": code})
    assert good.status_code == 200 and good.json() == {"ok": True, "confirm": False} and me(b) == (who or "")
    assert b.post("/api/signin/code", json={"code": now()}).json()["signin"] == "old"               # once
    # the same code again, and then a recovery code instead
    b, to = come_in(there, sub)
    assert b.post("/api/signin/code", json={"code": code}).status_code == 401
    assert b.post("/api/signin/code", json={"code": spare}).status_code == 200 and me(b) == (who or "")
    assert rows("SELECT count(*) AS n FROM sessions WHERE via IS NOT NULL")[0]["n"] == 2


def test_only_so_many_wrong_codes_from_wherever(on, there, monkeypatch, no_two_steps_left):
    from nasby import auth, oidc
    now, _ = _two_steps("Ann")
    b, _ = come_in(there, "7")
    for _ in range(oidc.TRIES):
        auth.reset_limits()                       # as from other addresses
        assert "needs_code" in b.post("/api/signin/code", json={"code": "000000"}).json()
    auth.reset_limits()
    assert b.post("/api/signin/code", json={"code": now()}).json()["signin"] == "old" and me(b) is None
    b, _ = come_in(there, "7")
    for _ in range(auth.FAIL_LIMIT):
        auth.failed("testclient")
    assert b.post("/api/signin/code", json={"code": now()}).status_code == 429


def test_disconnected_or_off_while_the_code_is_waited_for(on, there, no_two_steps_left):
    ann = password("Ann")
    now, _ = _two_steps("Ann")
    b, _ = come_in(there, "7")
    ann.delete("/api/me/signin")
    assert b.post("/api/signin/code", json={"code": now()}).json()["signin"] == "unknown" and me(b) is None
    b, _ = come_in(there, "7")
    on.delete("/api/signin/service")
    assert b.post("/api/signin/code", json={"code": now()}).status_code == 401 and me(b) is None


def _at_once(n, one):
    from concurrent.futures import ThreadPoolExecutor
    gate = threading.Barrier(n)

    def go(i):
        gate.wait(10)
        return one(i)
    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(go, range(n)))


@pytest.mark.parametrize("which", ["app", "recovery"])
@pytest.mark.parametrize("way", ["password", "service"])
@pytest.mark.parametrize("who", [None, "Ann"])
def test_one_two_step_code_lets_one_in(on, there, no_two_steps_left, who, way, which):
    """However many ask with it at the same moment."""
    from nasby import auth
    if who is None:
        assert connect(on, there, "1", TEST_PASSWORD) == "connected"
    now, spare = _two_steps(who)
    code, bs = now() if which == "app" else spare, [browser() for _ in range(4)]
    auth.reset_limits()
    if way == "service":
        for b in bs:
            assert come_in(there, "7" if who else "1", b)[1] == "/login?signin=code"
        said = _at_once(4, lambda i: bs[i].post("/api/signin/code", json={"code": code}).status_code)
    else:
        said = _at_once(4, lambda i: bs[i].post("/api/login", json={"name": who or "", "password": PW if who else TEST_PASSWORD, "code": code}).status_code)
    assert sorted(said) == [200, 401, 401, 401] and sum(me(b) is not None for b in bs) == 1
    if who is None and which == "recovery":
        assert on.get("/api/security").json()["recovery_left"] == 9


def test_two_recovery_codes_at_once_are_both_gone(on, there, no_two_steps_left):
    from nasby import auth, config, db, setup, twofa
    codes, hashed = twofa.new_recovery_codes()
    _two_steps(None)
    with db.connect() as c:
        setup._save(c, "totp_recovery", hashed)
        setup._reload(c)
    auth.reset_limits()
    for a in range(0, 8, 2):
        auth.reset_limits()
        assert _at_once(2, lambda i: browser().post("/api/login", json={"password": TEST_PASSWORD, "code": codes[a + i]}).status_code) == [200, 200]
    assert len(config.AUTH["recovery"]) == len(rows("SELECT value FROM settings WHERE key = 'totp_recovery'")[0]["value"]) == 2


def test_what_the_database_says_of_the_codes_counts(on, there, no_two_steps_left):
    """What this process keeps in mind can be seconds old: the reset on the NAS, say, is another one."""
    from nasby import auth, config
    _, spare = _two_steps(None)
    was = list(config.AUTH["recovery"])
    assert browser().post("/api/login", json={"password": TEST_PASSWORD, "code": spare}).status_code == 200
    config.AUTH["recovery"] = was
    auth.reset_limits()
    assert browser().post("/api/login", json={"password": TEST_PASSWORD, "code": spare}).status_code == 401


# ---------------------------------------------------------------- a new password
def _reset_by_mail(new="New-Good-Pass-88"):
    from nasby import db, reset
    code, rec = reset._new_code()
    with db.connect() as c:
        db.set_state(c, "reset_code", json.dumps(rec))
    return browser().post("/api/reset/finish", json={"code": code, "password": new})


def _reset_on_the_nas(monkeypatch):
    from nasby import reset_password
    monkeypatch.setattr(reset_password.getpass, "getpass", lambda *_: "New-Good-Pass-88")
    reset_password.main()


NEW_PW = {
    "the owner's": lambda own, _: own.post("/api/settings/password", json={"current_password": TEST_PASSWORD, "password": "New-Good-Pass-88"}),
    "the owner's, by email": lambda own, _: _reset_by_mail(),
    "the owner's, on the NAS": lambda own, m: _reset_on_the_nas(m),
}


@pytest.mark.parametrize("how", NEW_PW)
def test_the_owners_new_password_ends_what_was_connected(on, there, monkeypatch, no_two_steps_left, how, capsys):
    from nasby import auth
    connect(on, there, "1", TEST_PASSWORD)
    begun, waiting = browser(), browser()
    url = there.allow(where(begun.get("/api/signin/go")), "1")
    code = _to_app(there, "1")[1].removeprefix(CODE_BACK)
    _two_steps(None)
    assert come_in(there, "1", waiting)[1] == "/login?signin=code"
    from nasby import config
    config.AUTH.update({"totp": None, "recovery": []})
    rows("DELETE FROM settings WHERE key IN ('totp_secret', 'totp_recovery')")
    auth.reset_limits()
    r = NEW_PW[how](on, monkeypatch)
    assert r is None or r.status_code == 200, r.text
    assert [x["user_id"] is None for x in rows("SELECT user_id FROM signin_links")] == [False]            # Ann's own stays: her password is the same
    assert not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%'")
    assert come_in(there, "1")[1] == "/login?signin=unknown"
    assert where(begun.get(url)) == "/login?signin=old" and me(begun) is None
    assert browser().post("/api/signin/app", json={"code": code, "verifier": PROOF}).status_code == 401
    assert waiting.post("/api/signin/code", json={"code": "1"}).status_code == 401
    # and it's said
    said = (r.json() if r is not None else {"disconnected": "Our door" if "Our door" in capsys.readouterr().out else ""})
    assert said["disconnected"] == "Our door"
    assert "Our door" in json.dumps(rows("SELECT detail FROM activity WHERE kind = 'security' AND detail ILIKE '%%password%%' ORDER BY id DESC LIMIT 1"))


@pytest.mark.parametrize("how", ["the owner", "an Admin", "her own", "her own, where she came in by it"])
def test_an_accounts_new_password_ends_what_was_connected(on, there, how, no_two_steps_left):
    make(on, "Boss", "admin")
    make(on, "Bob")
    bob = password("Bob")
    connect(bob, there, "8")
    uid = next(a["id"] for a in on.get("/api/accounts").json() if a["name"] == "Ann")
    inside, _ = come_in(there, "7")
    ann = come_in(there, "7")[0] if "came in" in how else password("Ann")
    code, bobs = (_to_app(there, n)[1].removeprefix(CODE_BACK) for n in "78")
    question, _ = _asked(there, "7")
    if how.startswith("her own"):
        r = ann.post("/api/me/password", json={"current_password": PW, "password": "New-Good-Pass-88"})
        assert r.json() == {"ok": True, "disconnected": "Our door"}
    else:
        r = (on if how == "the owner" else password("Boss")).put(f"/api/accounts/{uid}", json={"password": "New-Good-Pass-88"})
        assert r.json()["signin"] is False
    assert r.status_code == 200, r.text
    assert me(ann) == ("Ann" if how.startswith("her own") else None) and me(inside) is None
    assert come_in(there, "7")[1] == "/login?signin=unknown"
    assert browser().post("/api/signin/app", json={"code": code, "verifier": PROOF}).status_code == 401 and _yes(question).status_code == 401
    assert "disconnected" in rows("SELECT detail FROM activity WHERE detail ILIKE '%%password%%' ORDER BY id DESC LIMIT 1")[0]["detail"]
    assert not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%' AND (value::jsonb->>'user')::int = %s", uid)
    # Bob has nothing to do with it
    phone = browser()
    assert me(bob) == "Bob" and phone.post("/api/signin/app", json={"code": bobs, "verifier": PROOF}).status_code == 200 and me(phone) == "Bob"
    assert connect(password("Ann", "New-Good-Pass-88"), there, "7", "New-Good-Pass-88") == "connected" and me(come_in(there, "7")[0]) == "Ann"


def test_a_change_without_a_new_password_leaves_the_connection(on, there):
    uid = on.get("/api/accounts").json()[0]["id"]
    assert on.put(f"/api/accounts/{uid}", json={"display": "Annie"}).json()["signin"] is True
    assert come_in(there, "7")[1] == "/login?signin=in"
    r = password("Ann").post("/api/me/password", json={"current_password": "wrong", "password": "New-Good-Pass-88"})
    assert r.status_code == 403 and come_in(there, "7")[1] == "/login?signin=in"


@pytest.mark.parametrize("how", ["the account, everywhere", "one's others", "everybody's others", "what it may do"])
def test_signing_out_everywhere_ends_what_waits_and_leaves_the_connection(on, there, how):
    uid = on.get("/api/accounts").json()[0]["id"]
    code, (question, _) = _to_app(there)[1].removeprefix(CODE_BACK), _asked(there)
    ann = password("Ann")
    r = {"the account, everywhere": lambda: on.post(f"/api/accounts/{uid}/signout"), "one's others": lambda: ann.post("/api/me/sessions/others/end"),
         "everybody's others": lambda: on.post("/api/security/sessions/others/end"), "what it may do": lambda: on.put(f"/api/accounts/{uid}", json={"level": "viewer"})}[how]()
    assert r.status_code == 200, r.text
    phone = browser()
    assert phone.post("/api/signin/app", json={"code": code, "verifier": PROOF}).status_code == 401 and _yes(question).status_code == 401 and me(phone) is None
    assert come_in(there, "7")[1] == "/login?signin=in"


@pytest.mark.parametrize("what", ["connects", "comes in", "comes in, to a question"])
@pytest.mark.parametrize("who", ["Ann", None])
def test_a_new_password_while_somebody_connects_or_comes_in(on, there, monkeypatch, who, what):
    """In the middle of it, with the old password still good when it began: it ends with that."""
    from nasby import oidc
    uid, sub, old = on.get("/api/accounts").json()[0]["id"], "7" if who else "1", PW if who else TEST_PASSWORD
    if who is None and what != "connects":
        connect(on, there, "1", TEST_PASSWORD)
    b = browser()
    if what == "connects":
        b = password(who or "", old)
        b.delete("/api/me/signin")
        url = there.allow(b.post("/api/me/signin/start", json={"password": old}).json()["url"], sub)
    else:
        url = there.allow(where(b.get("/api/signin/go" + (f"?app={s256(PROOF)}" if "question" in what else ""))), sub)
    inside, name = threading.Event(), {"connects": "_label", "comes in": "_let_in"}.get(what, "_remember")
    real = getattr(oidc, name)

    def slowly(*a, **k):
        inside.set()
        time.sleep(1)                             # everything's been looked at, and nothing is written yet
        return real(*a, **k)
    monkeypatch.setattr(oidc, name, slowly)
    t = threading.Thread(target=b.get, args=(url,))
    t.start()
    assert inside.wait(5)
    r = on.put(f"/api/accounts/{uid}", json={"password": "New-Good-Pass-88"}) if who else on.post(
        "/api/settings/password", json={"current_password": old, "password": "New-Good-Pass-88"})
    t.join(20)
    monkeypatch.undo()
    assert r.status_code == 200, r.text
    assert not rows("SELECT 1 FROM signin_links WHERE user_id IS NOT DISTINCT FROM %s", uid if who else None)
    assert not rows("SELECT 1 FROM sessions WHERE via IS NOT NULL") and me(b) is None
    assert not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%'") and come_in(there, sub)[1] == "/login?signin=unknown"


# ---------------------------------------------------------------- the apps
def _asked(there, sub="7", app=None):
    """An app's sheet, back from the service: where it is now."""
    b = browser()
    return b, where(b.get(there.allow(where(b.get(f"/api/signin/go?app={app or s256(PROOF)}")), sub)))


def _shown(sheet):
    """The number of the question that this browser's page shows."""
    return sheet.get("/api/signin/confirm").json().get("id", "")


def _yes(sheet, allow=True, shown=None):
    return sheet.post("/api/signin/confirm", json={"allow": allow, "id": _shown(sheet) if shown is None else shown}, headers={"origin": HOME, "sec-fetch-site": "same-origin"})


def _to_app(there, sub="7"):
    sheet, to = _asked(there, sub)
    assert to == "/login?signin=app"
    r = _yes(sheet)
    assert r.status_code == 200, r.text
    return sheet, r.json()["app"]


def test_the_app_gets_nothing_before_somebody_says_yes(on, there):
    """Any app on the device can begin with a proof of its own and catch nasby://. So Nasby asks, by name."""
    sheet, to = _asked(there)
    assert to == "/login?signin=app" and me(sheet) is None
    assert not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%' AND value::jsonb->>'kind' = 'app'")
    for _ in range(2):                            # looking changes nothing
        q = sheet.get("/api/signin/confirm").json()
        assert q.pop("id") and q == {"name": "Ann", "service": "Our door"}
    assert browser().get("/api/signin/confirm").json()["signin"] == "old"               # another browser hears nothing
    assert _yes(browser()).json()["signin"] == "old"
    shown = _shown(sheet)
    r = _yes(sheet)
    assert r.status_code == 200 and r.json()["app"].startswith(CODE_BACK) and me(sheet) is None
    assert _yes(sheet, shown=shown).json()["signin"] == "old" and sheet.get("/api/signin/confirm").status_code == 401          # once


def test_yes_is_only_said_on_nasbys_own_page(on, there):
    sheet, _ = _asked(there)
    for headers in ({}, {"origin": "https://evil.example.com"}, {"origin": "null"}, {"sec-fetch-site": "same-site", "origin": HOME}, {"sec-fetch-site": "cross-site"},
                    {"sec-fetch-site": "none"}, {"origin": "http://testserver.evil.example.com"}):
        assert sheet.post("/api/signin/confirm", json={"allow": True}, headers=headers).status_code == 403, headers
    shown = _shown(sheet)
    for body in ({}, {"allow": "true"}, {"allow": 1, "id": shown}, {"allow": None}):
        assert sheet.post("/api/signin/confirm", json=body, headers={"origin": HOME}).status_code == 400, body
    assert sheet.get("/api/signin/confirm").status_code == 200                          # and nothing was used up by it
    assert sheet.post("/api/signin/confirm", json={"allow": True, "id": shown}, headers={"origin": HOME}).status_code == 200    # plain http sends no Sec-Fetch-Site


def test_no_is_no(on, there):
    sheet, _ = _asked(there)
    assert _yes(sheet, False).json() == {"app": "nasby://signin?error=cancelled"}
    assert _yes(sheet).json()["signin"] == "old" and not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%'")


def test_another_website_cant_begin_for_an_app(on, there):
    for site in ("cross-site", "same-site"):
        r = browser().get(f"/api/signin/go?app={s256(PROOF)}", headers={"sec-fetch-site": site})
        assert r.status_code == 403 and "location" not in r.headers
        assert browser().get(f"/api/signin/go?here=1&app={s256(PROOF)}", headers={"sec-fetch-site": site}).status_code == 403
    assert where(browser().get(f"/api/signin/go?app={s256(PROOF)}", headers={"sec-fetch-site": "none"})).startswith(there.url)


def test_disconnected_or_off_while_the_question_stands(on, there):
    sheet, _ = _asked(there)
    password("Ann").delete("/api/me/signin")
    assert sheet.get("/api/signin/confirm").json()["signin"] in ("old", "unknown") and _yes(sheet).status_code == 401
    connect(password("Ann"), there, "7")
    sheet, _ = _asked(there)
    on.delete("/api/signin/service")
    assert sheet.get("/api/signin/confirm").json()["signin"] == "off" and _yes(sheet).status_code == 401


def test_an_app_gets_a_code_and_never_the_session(on, there):
    sheet, to = _to_app(there)
    assert to.startswith(CODE_BACK) and me(sheet) is None and not rows("SELECT 1 FROM sessions WHERE via IS NOT NULL")
    code, phone = to.removeprefix(CODE_BACK), browser()
    r = phone.post("/api/signin/app", json={"code": code, "verifier": PROOF})
    assert r.status_code == 200 and r.json() == {"ok": True} and me(phone) == "Ann"
    assert rows("SELECT via FROM sessions WHERE via IS NOT NULL")
    assert browser().post("/api/signin/app", json={"code": code, "verifier": PROOF}).status_code == 401      # once
    password("Ann").delete("/api/me/signin")
    assert me(phone) is None


@pytest.mark.parametrize("proof", [None, "", "q" * 50, 5, s256(PROOF), "p" * 5000])
def test_a_code_that_another_app_caught_is_no_use_to_it(on, there, proof):
    code = _to_app(there)[1].removeprefix(CODE_BACK)
    thief = browser()
    broken = {"Content-Type": "application/json"}          # half a character, which JSON can spell and nothing can store
    assert thief.post("/api/signin/app", content=b'{"code": "\\ud800", "verifier": "x"}', headers=broken).status_code == 401
    r = thief.post("/api/signin/app", json={"code": code, "verifier": proof})
    assert r.status_code == 401 and me(thief) is None
    assert browser().post("/api/signin/app", json={"code": code, "verifier": PROOF}).status_code == 401       # and the code is burnt


def test_a_code_runs_out_after_a_minute(on, there, monkeypatch):
    from nasby import oidc
    code = _to_app(there)[1].removeprefix(CODE_BACK)
    exp = json.loads(rows("SELECT value FROM state WHERE key LIKE 'signin:%%'")[0]["value"])["exp"]
    assert exp - time.time() <= 60
    real = time.time
    monkeypatch.setattr(oidc, "time", type("T", (), {"time": staticmethod(lambda: real() + 61), "monotonic": time.monotonic}))
    assert browser().post("/api/signin/app", json={"code": code, "verifier": PROOF}).status_code == 401


def test_nor_does_a_code_do_after_disconnecting_or_turning_off(on, there):
    code = _to_app(there)[1].removeprefix(CODE_BACK)
    password("Ann").delete("/api/me/signin")
    assert browser().post("/api/signin/app", json={"code": code, "verifier": PROOF}).json()["signin"] == "unknown"
    connect(password("Ann"), there, "7")
    code = _to_app(there)[1].removeprefix(CODE_BACK)
    on.delete("/api/signin/service")
    assert browser().post("/api/signin/app", json={"code": code, "verifier": PROOF}).json()["signin"] == "off"


def test_the_app_hears_what_went_wrong_and_takes_the_second_step_in_the_sheet(on, there, no_two_steps_left):
    assert _asked(there, "8")[1] == "nasby://signin?error=unknown"
    assert browser().get("/api/signin/go?app=short").status_code == 400
    now, _ = _two_steps("Ann")
    sheet, to = _asked(there)
    assert to == "/login?signin=code"
    assert sheet.get("/api/signin/confirm").status_code == 401 and _yes(sheet).status_code == 401        # not before the code
    r = sheet.post("/api/signin/code", json={"code": now()})
    assert r.json() == {"ok": True, "confirm": True} and me(sheet) is None and "nasby_session" not in r.headers.get("set-cookie", "")
    assert sheet.get("/api/signin/confirm").json()["name"] == "Ann"
    r = _yes(sheet)
    phone = browser()
    assert phone.post("/api/signin/app", json={"code": r.json()["app"].removeprefix(CODE_BACK), "verifier": PROOF}).status_code == 200 and me(phone) == "Ann"
    on.delete("/api/signin/service")
    assert where(browser().get(f"/api/signin/go?app={s256(PROOF)}")) == "nasby://signin?error=off"


def test_yes_answers_the_question_that_was_shown(on, there):
    """Another app begins while the first one's question stands: the browser waits for the second one's then."""
    sheet, _ = _asked(there)
    shown = _shown(sheet)
    second = s256("q" * 50)
    assert where(sheet.get(there.allow(where(sheet.get(f"/api/signin/go?app={second}")), "7"))) == "/login?signin=app"
    for old in (shown, "", None, 5, [], "x" * 5000):
        r = sheet.post("/api/signin/confirm", json={"allow": True, "id": old}, headers={"origin": HOME})
        assert r.status_code == 401 and r.json()["signin"] == "old", old
        assert sheet.post("/api/signin/confirm", json={"allow": False, "id": old}, headers={"origin": HOME}).status_code == 401
    assert _shown(sheet) != shown and _yes(sheet).status_code == 200              # the second one's own still can


def test_two_that_look_at_once_both_see_it(on, there):
    sheet, _ = _asked(there)
    for _ in range(5):
        assert _at_once(4, lambda i: sheet.get("/api/signin/confirm").status_code) == [200] * 4


# ---------------------------------------------------------------- somebody waits, and looks again and again
@contextlib.contextmanager
def _looking(there, sub, n=8):
    """So many ask again and again what their question is, and answer or type a code now and then."""
    from nasby import auth, oidc
    oidc._begun.clear()
    asked, over, bad = [_asked(there, sub)[0] for _ in range(n)], threading.Event(), []

    def look(i):
        b = asked[i]
        while not over.is_set():
            r = b.get("/api/signin/confirm")
            bad.extend([r.status_code] if r.status_code not in (200, 401) else [])
            if i % 4 == 3:
                auth.reset_limits()
                bad.extend(x for x in [b.post("/api/signin/code", json={"code": "000000"}).status_code] if x not in (401, 429))
    ts = [threading.Thread(target=look, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    time.sleep(0.2)
    try:
        yield bad
    finally:
        over.set()
        for t in ts:
            t.join(20)


ENDS = ["her new password", "her new password, by an Admin", "turned off", "what it may do", "signed out everywhere", "disconnected", "one's others", "everybody's others",
        "the owner's new password", "the owner's, by email", "the owner's, on the NAS", "the service off"]


@pytest.mark.parametrize("how", ENDS)
def test_who_waits_never_makes_a_change_fail(on, there, monkeypatch, how):
    """What ends somebody's access goes through at once, however many of theirs are looking at a question, and ends them all."""
    from nasby import auth, reset_password
    whole = how.startswith("the owner's") or how == "everybody's others"
    make(on, "Boss", "admin")
    boss = password("Boss")
    uid, pw, own = next(a["id"] for a in on.get("/api/accounts").json() if a["name"] == "Ann"), PW, TEST_PASSWORD
    for i in range(4):
        new = f"New-Good-Pass-{i}{i}"
        if not on.get("/api/signin/service").json()["service"]:
            set_up(on, there)
        ann = password("Ann", pw)
        if not ann.get("/api/me/signin").json()["connected"]:
            assert connect(ann, there, "7", pw) == "connected"
        with _looking(there, "7") as bad:
            auth.reset_limits()
            began = time.monotonic()
            if how == "the owner's, on the NAS":
                monkeypatch.setattr(reset_password.getpass, "getpass", lambda *_, new=new: new)
                reset_password.main()
            else:
                r = {"her new password": lambda: ann.post("/api/me/password", json={"current_password": pw, "password": new}),
                     "her new password, by an Admin": lambda: boss.put(f"/api/accounts/{uid}", json={"password": new}),
                     "turned off": lambda: on.put(f"/api/accounts/{uid}", json={"disabled": True}),
                     "what it may do": lambda: on.put(f"/api/accounts/{uid}", json={"level": ("viewer", "editor")[i % 2]}),
                     "signed out everywhere": lambda: on.post(f"/api/accounts/{uid}/signout"), "disconnected": lambda: ann.delete("/api/me/signin"),
                     "one's others": lambda: ann.post("/api/me/sessions/others/end"), "everybody's others": lambda: on.post("/api/security/sessions/others/end"),
                     "the owner's new password": lambda: on.post("/api/settings/password", json={"current_password": own, "password": new}),
                     "the owner's, by email": lambda: _reset_by_mail(new), "the service off": lambda: on.delete("/api/signin/service")}[how]()
                assert r.status_code == 200, r.text
            assert time.monotonic() - began < 5
            if how not in ("disconnected", "the service off"):
                assert not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%'")              # nor does one of them come back while they go on looking
                time.sleep(0.1)
                assert not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%'")
        assert not bad
        if how == "turned off":
            assert on.put(f"/api/accounts/{uid}", json={"disabled": False}).status_code == 200
        if how.startswith("her new"):
            pw = new
        if how.startswith("the owner's"):
            own, on.cookies = new, password("owner", new).cookies
    assert whole or me(on) is not None


@pytest.mark.parametrize("what", ["looks", "types the code", "says yes", "says no", "hands in the app's code", "comes back from the service", "disconnects"])
def test_whoever_comes_during_a_change_waits_and_holds_nothing_up(on, there, no_two_steps_left, what):
    """The change has the person already, and goes on to what waits: whoever has that by then would be waiting for the person."""
    from nasby import auth, db, oidc
    uid, ann, b, said = on.get("/api/accounts").json()[0]["id"], password("Ann"), browser(), []
    if what == "types the code":
        now, _ = _two_steps("Ann")
        assert come_in(there, "7", b)[1] == "/login?signin=code"
        do = lambda: b.post("/api/signin/code", json={"code": now()})  # noqa: E731
    elif what == "comes back from the service":
        url = there.allow(where(b.get("/api/signin/go")), "7")
        do = lambda: b.get(url)  # noqa: E731
    elif what == "hands in the app's code":
        code = _to_app(there)[1].removeprefix(CODE_BACK)
        do = lambda: b.post("/api/signin/app", json={"code": code, "verifier": PROOF})  # noqa: E731
    elif what == "disconnects":
        do = lambda: ann.delete("/api/me/signin")  # noqa: E731
    else:
        b, _ = _asked(there)
        shown = _shown(b)
        do = {"looks": lambda: b.get("/api/signin/confirm"), "says yes": lambda: _yes(b, shown=shown), "says no": lambda: _yes(b, False, shown)}[what]
    t = threading.Thread(target=lambda: said.append(do()))
    with db.connect() as c, c.transaction():
        c.execute("SET LOCAL lock_timeout = '3s'")
        c.execute("UPDATE users SET pw_hash = %s WHERE id = %s", (auth.hash_password("New-Good-Pass-88"), uid))
        t.start()
        t.join(1)
        assert bool(said) == (what in ("looks", "says no"))                       # these two wait for nobody
        oidc.end_connection(c, uid)
        c.execute("DELETE FROM sessions WHERE user_id = %s", (uid,))
    t.join(20)
    assert said[0].status_code == {"looks": 200, "says no": 200, "disconnects": 200, "comes back from the service": 303}.get(what, 401), said[0].text
    assert me(b) is None and not rows("SELECT 1 FROM sessions WHERE via IS NOT NULL")


@pytest.mark.parametrize("how", ["the account, everywhere", "one's others", "everybody's others"])
def test_signing_out_everywhere_finds_who_is_between_two_steps(on, there, how):
    """The code was right and the question isn't there yet: it's waited for, and ended with the rest."""
    from nasby import auth, db, oidc
    uid, ann, said = on.get("/api/accounts").json()[0]["id"], password("Ann"), []
    do = {"the account, everywhere": lambda: on.post(f"/api/accounts/{uid}/signout"), "one's others": lambda: ann.post("/api/me/sessions/others/end"),
          "everybody's others": lambda: on.post("/api/security/sessions/others/end")}[how]
    t = threading.Thread(target=lambda: said.append(do()))
    with db.connect() as c, c.transaction():
        auth.hold(c, uid)
        t.start()
        t.join(1)
        assert not said
        oidc._remember(c, "question", {"user": uid})
    t.join(20)
    assert said[0].status_code == 200, said[0].text
    assert not rows("SELECT 1 FROM state WHERE starts_with(key, 'signin:')")


def test_what_ran_out_is_swept_without_waiting(on, there):
    """Whoever sweeps would otherwise wait for a change that waits for them."""
    from nasby import auth, db, oidc
    rows("INSERT INTO state (key, value) VALUES ('signin:x', '{\"kind\": \"signin\", \"exp\": 1}')")
    rows("INSERT INTO sessions (token_hash, expires_at) VALUES ('x', now() - interval '1 day')")
    with db.connect() as a, a.transaction():
        a.execute("SELECT 1 FROM state WHERE key = 'signin:x' FOR UPDATE")
        a.execute("SELECT 1 FROM sessions WHERE token_hash = 'x' FOR UPDATE")
        with db.connect() as b:
            b.execute("SET lock_timeout = '1s'")
            try:
                oidc._remember(b, "signin", {})
                auth.new_session(b)
            finally:
                b.execute("RESET lock_timeout")
    with db.connect() as b:
        oidc._remember(b, "signin", {})
        auth.new_session(b)
    assert not rows("SELECT 1 FROM state WHERE key = 'signin:x'") and not rows("SELECT 1 FROM sessions WHERE token_hash = 'x'")


@pytest.mark.parametrize("how", ["changed", "by email", "on the NAS"])
def test_a_change_that_fails_leaves_the_old_password(on, there, monkeypatch, how):
    """What this process keeps in mind changes only once the database has it."""
    from nasby import auth, reset_password

    def no(*_):
        raise RuntimeError("the database went away")
    monkeypatch.setattr(auth, "end_all_sessions", no)
    monkeypatch.setattr(reset_password.getpass, "getpass", lambda *_: "New-Good-Pass-88")
    with pytest.raises(RuntimeError):
        {"changed": lambda: on.post("/api/settings/password", json={"current_password": TEST_PASSWORD, "password": "New-Good-Pass-88"}),
         "by email": _reset_by_mail, "on the NAS": reset_password.main}[how]()
    auth.reset_limits()
    from nasby import config
    assert auth.check_password(TEST_PASSWORD, config.AUTH["hash"])
    assert browser().post("/api/login", json={"password": "New-Good-Pass-88"}).status_code == 401
    assert browser().post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200


def test_after_a_reset_on_the_nas_the_old_password_is_over_at_once(on, there, no_two_steps_left):
    """The reset is another process: what this one keeps in mind can be ten seconds old."""
    from nasby import auth, config
    now, _ = _two_steps(None)
    rows("UPDATE settings SET value = to_jsonb(%s::text) WHERE key = 'password_hash'", auth.hash_password("New-Good-Pass-88"))
    rows("DELETE FROM settings WHERE key IN ('totp_secret', 'totp_recovery')")
    config._refreshed = time.time()
    assert browser().post("/api/login", json={"password": TEST_PASSWORD, "code": now()}).status_code == 401
    assert browser().post("/api/login", json={"password": "New-Good-Pass-88"}).status_code == 200


@pytest.mark.parametrize("who", ["Ann", None])
def test_a_new_password_while_the_old_one_is_being_looked_at(on, there, monkeypatch, who):
    """It was right as it was typed, and isn't any more as the session would be made."""
    from nasby import auth
    real, new, old = auth.check_password, auth.hash_password("New-Good-Pass-88"), PW if who else TEST_PASSWORD

    def then_changed(pw, stored):
        ok = real(pw, stored)
        if who:
            rows("UPDATE users SET pw_hash = %s WHERE name = 'Ann'", new)
        else:
            rows("UPDATE settings SET value = to_jsonb(%s::text) WHERE key = 'password_hash'", new)
        return ok
    monkeypatch.setattr(auth, "check_password", then_changed)
    n, b = len(rows("SELECT 1 FROM sessions")), browser()
    assert b.post("/api/login", json={"name": who or "", "password": old}).status_code == 401 and len(rows("SELECT 1 FROM sessions")) == n


# ---------------------------------------------------------------- a password that the version before changed
@pytest.mark.parametrize("who", ["Ann", None])
def test_a_password_changed_by_the_version_before_ends_the_connection(on, there, who):
    """It doesn't know of connections, so it leaves them."""
    from nasby import auth, config, db
    sub, b = ("7", password("Ann")) if who else ("1", on)
    if who is None:
        assert connect(on, there, "1", TEST_PASSWORD) == "connected"
    make(on, "Bob")
    assert connect(password("Bob"), there, "8") == "connected"
    sheet, _ = _asked(there, sub)
    new = auth.hash_password("New-Good-Pass-88")
    if who:
        rows("UPDATE users SET pw_hash = %s WHERE name = 'Ann'", new)
    else:
        rows("UPDATE settings SET value = to_jsonb(%s::text) WHERE key = 'password_hash'", new)
        config.invalidate()
    db.init()
    assert come_in(there, sub)[1] == "/login?signin=unknown" and sheet.get("/api/signin/confirm").status_code == 401
    assert b.get("/api/me/signin").json()["connected"] is False and me(come_in(there, "8")[0]) == "Bob"
    assert {a["name"]: a["signin"] for a in on.get("/api/accounts").json()} == {"Ann": who is None, "Bob": True}
    assert on.get("/api/signin/service").json()["people"] == (1 if who else 2)
    # and it's no obstacle: the same account there can be connected again, by whoever it is
    assert connect(b, there, sub, "New-Good-Pass-88") == "connected" and me(come_in(there, sub)[0]) == (who or "")
    assert new not in json.dumps(rows("SELECT pw FROM signin_links"))


# ---------------------------------------------------------------- the browser starts clean only for somebody who just came in
def test_only_who_just_came_in_starts_the_browser_clean(on, there):
    """Any website can lead somebody to /login?signin=in. What tells the page is of this one session, which nobody else knows."""
    def arrived(b, **cookies):
        b.cookies.update(cookies)
        return b.get("/api/auth/state").json()["arrived"]
    ann, (b, _), (other, _) = password("Ann"), come_in(there, "7"), come_in(there, "7")
    assert not arrived(browser()) and not arrived(ann) and arrived(b)
    mark = b.cookies["nasby_in"]
    assert mark not in (b.cookies["nasby_session"],) and not arrived(ann, nasby_in=mark) and not arrived(browser(), nasby_in=mark)      # planted
    assert arrived(other) and other.cookies["nasby_in"] != mark and not arrived(password("Ann"), nasby_in="1")
    del b.cookies["nasby_in"]                     # as the page does
    assert not arrived(b) and me(b) == "Ann"


def test_the_marks_cookie(on, there, no_two_steps_left):
    b = browser()
    [ck] = [x for x in b.get(there.allow(where(b.get("/api/signin/go")), "7")).headers.get_list("set-cookie") if x.startswith("nasby_in=")]
    assert "SameSite=strict" in ck and "Max-Age=300" in ck and "Path=/" in ck and "httponly" not in ck.lower() and "Domain" not in ck
    now, _ = _two_steps("Ann")
    b, _ = come_in(there, "7")
    assert "nasby_in" not in b.post("/api/signin/code", json={"code": now()}).headers["set-cookie"]        # that page has asked itself, and knows
    nas = "https://nas.example.com"
    own = browser(nas)
    own.post("/api/login", json={"password": TEST_PASSWORD})
    rows("UPDATE users SET totp_secret = '' WHERE name = 'Ann'")
    set_up(own, there, address=nas)
    x = browser(nas)
    [ck] = [k for k in x.get(there.allow(where(x.get("/api/signin/go")), "7")).headers.get_list("set-cookie") if "nasby_in=" in k]
    assert ck.startswith("__Host-nasby_in=") and "Secure" in ck and x.get("/api/auth/state").json()["arrived"] is True


# ---------------------------------------------------------------- what another website can't use up
def test_pictures_and_frames_of_another_site_dont_use_up_the_starts(on, there):
    from nasby import oidc
    for head in ({"sec-fetch-mode": "no-cors", "sec-fetch-dest": "image"}, {"sec-fetch-mode": "cors", "sec-fetch-dest": "empty"}, {"sec-fetch-mode": "navigate", "sec-fetch-dest": "iframe"}):
        for _ in range(oidc.BEGINS):
            assert browser().get("/api/signin/go", headers=head).status_code == 403
    assert not oidc._begun and not rows("SELECT 1 FROM state WHERE key LIKE 'signin:%%'")
    assert where(browser().get("/api/signin/go", headers={"sec-fetch-mode": "navigate", "sec-fetch-dest": "document"})).startswith(there.url)


# ---------------------------------------------------------------- what an Admin sees of the owner
def test_an_admin_isnt_told_that_the_owner_connected(on, there):
    make(on, "Boss", "admin")
    connect(on, there, "1", TEST_PASSWORD)
    on.delete("/api/me/signin")
    connect(on, there, "1", TEST_PASSWORD)
    on.post("/api/settings/password", json={"current_password": TEST_PASSWORD, "password": "New-Good-Pass-88"})
    password("Ann").delete("/api/me/signin")
    boss = password("Boss")

    def lines(b, q=""):
        return [(r["who"], r["detail"]) for r in b.get("/api/activity", params={"kind": "security", "q": q, "limit": 500}).json()["rows"]]
    full, seen = lines(on), lines(boss)
    assert ("", "Connected Our door for signing in") in full and ("", "Disconnected Our door from signing in") in full
    assert not [d for w, d in seen if w == "" and "onnected" in d] and ("", "Password changed; every other browser signed out") in seen
    assert {d for w, d in seen if w == "Ann"} >= {"Connected Our door for signing in", "Disconnected Our door from signing in"}
    assert not [1 for w, _ in lines(boss, "connected") if w == ""]                         # nor by a search


# ---------------------------------------------------------------- where people are sent back to
def test_the_address_set_up_is_the_one_and_no_header_changes_it(on, there):
    evil = {"host": "evil.example.com", "x-forwarded-host": "evil.example.com", "x-forwarded-proto": "https"}
    assert where(browser().get("/api/signin/go", headers=evil)) == HOME + "/api/signin/go?here=1"
    q = parse_qs(urlsplit(where(browser().get("/api/signin/go?here=1", headers=evil))).query)
    assert q["redirect_uri"] == [HOME + "/api/signin/back"]
    b = browser()
    for more in ("&next=https://evil.example.com", "&redirect_uri=https://evil.example.com"):
        r = b.get(there.allow(where(b.get("/api/signin/go?x=1" + more)), "7") + more)
        assert where(r) == "/login?signin=in"
    at_ip = browser("http://192.0.2.7:8484")
    assert where(at_ip.get(f"/api/signin/go?app={s256(PROOF)}")) == f"{HOME}/api/signin/go?here=1&app={s256(PROOF)}"


def test_connecting_and_testing_go_only_from_that_address(on, there):
    make(on, "Bob")
    ip = browser("http://192.0.2.7:8484")
    ip.post("/api/login", json={"name": "Bob", "password": PW})
    r = ip.post("/api/me/signin/start", json={"password": PW})
    assert r.status_code == 409 and HOME in r.json()["detail"]


def test_over_https_the_cookie_cant_be_planted(on, there):
    nas = "https://nas.example.com"
    own = browser(nas)
    own.post("/api/login", json={"password": TEST_PASSWORD})
    assert own.put("/api/signin/service", json=form(there, address=nas + ":443/")).json()["draft"]["back"] == nas + "/api/signin/back"
    r = own.post("/api/signin/service/test")
    ck = r.headers["set-cookie"]
    assert ck.startswith("__Host-nasby_signin=") and "Secure" in ck and "Path=/" in ck and "Domain" not in ck
    url = there.allow(r.json()["url"], "x")
    other = browser(nas)
    other.cookies.set("nasby_signin", own.cookies["__Host-nasby_signin"])         # as a page beside it on the domain could
    assert where(other.get(url)) == "/login?signin=old"


@pytest.mark.parametrize("body, says", [
    ({"kind": "google", "address": "http://nas.example.com"}, "https address that has a domain"),
    ({"kind": "google", "address": "https://192.168.1.10"}, "https address that has a domain"),
    ({"kind": "google", "address": "https://nas.local"}, "https address that has a domain"),
    ({"address": "http://nas.example.com"}, "https"), ({"address": "nas"}, "should look like"), ({"address": "https://nas.example.com/x"}, "should look like"),
    ({"address": "https://a@nas.example.com"}, "should look like"), ({"address": "javascript:alert(1)"}, "should look like"), ({"address": ""}, "should look like"),
    ({"issuer": "http://auth.example.com"}, "https"), ({"issuer": "https://a:b@auth.example.com"}, "should look like"), ({"issuer": "ftp://auth.example.com"}, "should look like"),
    ({"issuer": ""}, "should look like"), ({"issuer": "https://auth.example.com?x=1"}, "should look like"), ({"issuer": "http://169.254.169.254"}, "doesn't use"),
    ({"name": "<b>x</b>"}, "name"), ({"name": ""}, "name"), ({"client_id": ""}, "client ID"), ({"secret": ""}, "client secret"), ({"client_id": "a\nb"}, "client ID")])
def test_what_cant_be_set_up_is_said_in_a_sentence(owner, there, body, says):
    r = owner.put("/api/signin/service", json=form(there, **body))
    assert r.status_code == 400 and says in r.json()["detail"], r.text
    assert owner.get("/api/signin/service").json()["draft"] is None


# ---------------------------------------------------------------- setting it up
@pytest.mark.parametrize("who", ["admin", "editor", "one folder", "nobody"])
def test_only_the_owner_sets_it_up(on, there, who):
    b = browser()
    if who != "nobody":
        make(on, "Bob", "admin" if who == "admin" else "editor", **({"folders": ["Docs"]} if who == "one folder" else {}))
        b = password("Bob")
    no = 401 if who == "nobody" else 403
    assert b.get("/api/signin/service").status_code == b.delete("/api/signin/service").status_code == no
    assert b.put("/api/signin/service", json=form(there)).status_code == b.post("/api/signin/service/test").status_code == no
    assert b.put("/api/settings", json={"signin_service": {}}).status_code in (400, 401, 403)
    assert browser().get("/api/auth/state").json()["service"] == "Our door"


def test_the_secret_is_never_told(on, there, tmp_path, monkeypatch):
    from nasby import configbackup, db, diagnostics
    on.put("/api/signin/service", json=form(there, secret="Another-Secret-99"))
    said = [on.get("/api/signin/service").text, on.get("/api/settings").text, on.get("/api/config").text, on.get("/api/activity").text, diagnostics.build()]
    with db.connect() as c:
        file = configbackup.build(c, "a long passphrase")
        plain, sealed = configbackup.gather(c)
    said += [json.dumps(file, default=str), json.dumps(plain, default=str), json.dumps(sealed)]
    for text in said:
        assert SECRET not in text and "Another-Secret-99" not in text and "signin_service" not in text
    # nor does a settings file bring one in
    assert configbackup._clean_settings({"signin_service": {"id": "x"}}, allow_secret=True)[0] == {}


def test_a_blank_secret_stays_but_goes_to_nobody_else(on, there):
    assert on.put("/api/signin/service", json=form(there, secret="")).status_code == 200
    r = on.put("/api/signin/service", json=form(there, secret="", client_id="another"))
    assert r.status_code == 400 and "secret" in r.json()["detail"]


def test_while_another_is_tried_the_one_thats_on_goes_on(on, there):
    inside, _ = come_in(there, "7")
    assert on.put("/api/signin/service", json=form(there, name="New door", secret="wrong")).json()["service"]["name"] == "Our door"
    url = on.post("/api/signin/service/test").json()["url"]
    assert where(on.get(there.allow(url, "x"), follow_redirects=False)) == "/login#/settings/accounts?signin=refused"
    draft = on.get("/api/signin/service").json()["draft"]
    assert draft["tested"] is False and draft["said"] == "It doesn't take the client ID or the client secret"
    assert on.put("/api/signin/service", json={"on": True}).status_code == 409
    assert me(inside) == "Ann" and come_in(there, "7")[1] == "/login?signin=in"
    set_up(on, there, name="New door")                    # the same service by another name: everybody stays connected
    assert me(inside) == "Ann" and come_in(there, "7")[1] == "/login?signin=in"


def test_changing_to_another_service_ends_what_came_in_by_the_one_before(on, there):
    inside, _ = come_in(there, "7")
    begun = browser()
    url = there.allow(where(begun.get("/api/signin/go")), "7")
    other = Service()
    try:
        set_up(on, other, name="Other door")
        assert me(inside) is None and not rows("SELECT 1 FROM signin_links")
        assert where(begun.get(url)) == "/login?signin=off"
        assert come_in(other, "7")[1] == "/login?signin=unknown"                 # number 7 there is somebody else
    finally:
        other.server.shutdown()
        other.server.server_close()


def test_a_test_belongs_to_what_was_tested(owner, there):
    owner.put("/api/signin/service", json=form(there))
    url = owner.post("/api/signin/service/test").json()["url"]
    owner.put("/api/signin/service", json=form(there, name="Changed since"))
    assert where(owner.get(there.allow(url, "x"), follow_redirects=False)).endswith("signin=old")
    assert owner.get("/api/signin/service").json()["draft"]["tested"] is False


ABOUT = {
    "calls itself another": ({"issuer": "https://accounts.google.com"}, "another address"),
    "has no name": ({"issuer": None}, "another address"),
    "leads to a script": ({"authorization_endpoint": "javascript:alert(1)"}, "doesn't use"),
    "leads out over http": ({"token_endpoint": "http://evil.example.com/token"}, "doesn't use"),
    "has keys in a file": ({"jwks_uri": "file:///etc/passwd"}, "doesn't use"),
    "has a password in it": ({"token_endpoint": "https://a:b@evil.example.com"}, "doesn't use"),
    "says less": ({"token_endpoint": None}, "doesn't use"),
    "signs with the secret": ({"id_token_signing_alg_values_supported": ["HS256"]}, "signing key"),
}


@pytest.mark.parametrize("how", ABOUT)
def test_a_service_that_describes_itself_wrongly(owner, there, how):
    there.more, says = ABOUT[how]
    r = owner.put("/api/signin/service", json=form(there))
    assert r.status_code == 400 and says in r.json()["detail"]


def test_one_out_there_doesnt_send_nasby_around_at_home():
    from nasby import oidc
    out, at_home = "https://auth.example.com", "http://192.168.1.5:9000"
    assert oidc._fits("https://auth.example.com/token", out) and oidc._fits("https://keys.example.net/k", out)
    for url in ("https://192.168.1.1/x", "https://localhost/x", "https://nas.local/x", "https://127.0.0.1:8080/", "http://auth.example.com/token", "https://auth.example.com\\@evil/", "https://x/\n"):
        assert not oidc._fits(url, out), url
    assert oidc._fits("http://192.168.1.5:9000/token", at_home) and not oidc._fits("http://evil.example.com/token", at_home)


@pytest.mark.parametrize("host", ["127.1", "0x7f.1", "2130706433", "0177.0.0.1", "[::ffff:127.0.0.1]", "[::ffff:192.168.1.1]", "10.1", "[fd00::1]"])
def test_an_address_at_home_in_another_spelling(host):
    from nasby import oidc
    assert not oidc._fits(f"https://{host}/x", "https://auth.example.com"), host


def test_a_name_that_leads_into_the_home_network(there, monkeypatch):
    """Judged by where it leads, and what was judged is what's connected to: another answer a moment later changes nothing."""
    import socket

    from nasby import oidc
    leads, asked = {}, []
    real = socket.getaddrinfo

    def look(host, port, *a, **k):
        host = host.decode() if isinstance(host, bytes) else host
        if host not in leads:
            return real(host, port, *a, **k)
        asked.append(host)
        ip = leads[host].pop(0) if len(leads[host]) > 1 else leads[host][0]
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]
    monkeypatch.setattr(socket, "getaddrinfo", look)
    tried = []
    monkeypatch.setattr("urllib3.util.connection.create_connection", lambda at, *a, **k: tried.append(at) or (_ for _ in ()).throw(OSError("not in a test")))
    out = "https://auth.example.com"
    for ip in ("192.168.1.1", "127.0.0.1", "::1", "fd00::1", "::ffff:10.0.0.1", "100.64.0.1"):
        leads.update({"auth.example.com": ["93.184.216.34"], "keys.example.net": [ip]})
        with pytest.raises(oidc.Stop) as e:
            oidc._ask("https://keys.example.net/k", out)
        assert e.value.word == "refused" and not tried, ip
    leads["keys.example.net"] = ["169.254.169.254"]
    with pytest.raises(oidc.Stop, match="refused"):
        oidc._ask("https://keys.example.net/k", "http://192.168.1.5")
    # good as it's judged, at home as it's asked again
    leads["keys.example.net"], asked[:] = ["93.184.216.35", "192.168.1.1"], []
    with pytest.raises(oidc.Stop, match="away"):
        oidc._ask("https://keys.example.net/k", out)
    assert tried == [("93.184.216.35", 443)] and asked.count("keys.example.net") == 1
    # a service of one's own that a name out there leads to is at home, and may name others there
    tried.clear()
    leads.update({"auth.example.com": ["192.168.1.5"], "keys.example.net": ["192.168.1.5"]})
    with pytest.raises(oidc.Stop, match="away"):
        oidc._ask("https://keys.example.net/k", out)
    assert tried == [("192.168.1.5", 443)]


@pytest.mark.parametrize("special, word", [
    ((302, b"", {"Location": "http://127.0.0.1:1/x"}), "sends Nasby on"), ((404, {}, {}), "no such service"), ((500, {}, {}), "isn't answering"),
    ((200, b"<html>hello", {}), "can read"), ((200, b"[1]", {}), "can read"), ((200, b"[" * 100000, {}), "can read"), ((200, b"x" * 300000, {}), "too long"),
    ((200, b"\xff\xfe", {}), "can read")])
def test_nonsense_from_the_service(owner, there, special, word):
    there.special = {"about": special}
    r = owner.put("/api/signin/service", json=form(there))
    assert r.status_code == 400 and word in r.json()["detail"], r.text
    assert "hello" not in r.text


@pytest.mark.parametrize("part", ["about", "keys", "token"])
@pytest.mark.parametrize("special, word", [((302, b"", {"Location": "/token"}), "refused"), ((503, {}, {}), "away"), ((200, b"nonsense", {}), "refused"), ((200, b"{}", {}), "refused")])
def test_the_service_fails_at_any_moment(on, there, part, special, word):
    from nasby import auth, oidc
    oidc.forget()
    there.special = {part: special}
    b = browser()
    to = where(b.get("/api/signin/go"))
    if part != "about":
        to = where(b.get(there.allow(to, "7")))
    assert to == f"/login?signin={word}" and me(b) is None
    auth.reset_limits()
    assert me(password("Ann")) == "Ann"


def test_a_service_thats_gone_or_never_ends(on, there, monkeypatch):
    from nasby import oidc
    monkeypatch.setattr(oidc, "PATIENCE", -1)
    oidc.forget()
    assert where(browser().get("/api/signin/go")) == "/login?signin=away"
    n = len(there.asked)
    assert where(browser().get("/api/signin/go")) == "/login?signin=away" and len(there.asked) == n       # not asked again by everybody who presses
    r = on.put("/api/signin/service", json=form(there, issuer="http://127.0.0.1:9"))
    assert r.status_code == 400 and "isn't answering" in r.json()["detail"]


@pytest.mark.parametrize("part", ["about", "token"])
def test_a_service_that_answers_a_line_at_a_time_is_cut_off(on, there, monkeypatch, part):
    """Every line comes in time, and the last one never."""
    from nasby import oidc
    monkeypatch.setattr(oidc, "PATIENCE", 1)
    b = browser()
    to = b.get("/api/signin/go") if part == "token" else None
    there.drip = 0.4
    began = time.monotonic()
    if to is not None:
        r = b.get(there.allow(where(to), "7"))
    else:
        oidc.forget()
        r = b.get("/api/signin/go")
    assert where(r) == "/login?signin=away" and time.monotonic() - began < 3
    until = time.monotonic() + 3
    while any(t.name == oidc.ASKS for t in threading.enumerate()) and time.monotonic() < until:
        time.sleep(0.05)
    assert not any(t.name == oidc.ASKS for t in threading.enumerate())            # and nothing goes on listening to it


@pytest.fixture()
def over_tls(there, tmp_path, monkeypatch):
    """The same service over https, with a certificate of its own that's made here."""
    import datetime
    import ipaddress
    import ssl

    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
    key, name, now = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "made up")]), datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=1)).add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .add_extension(x509.BasicConstraints(True, None), True).sign(key, hashes.SHA256()))
    pem = tmp_path / "made-up.pem"
    pem.write_bytes(cert.public_bytes(Encoding.PEM) + key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)
    server = ThreadingHTTPServer(("127.0.0.1", 0), there.server.RequestHandlerClass)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    was, there.url = there.url, f"https://127.0.0.1:{server.server_port}"
    yield lambda: monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(pem))
    there.url = was
    server.shutdown()
    server.server_close()


def test_over_tls_its_checked_and_cut_off_as_well(there, over_tls, monkeypatch):
    from nasby import oidc
    with pytest.raises(oidc.Stop, match="away") as e:
        oidc._described(there.url)
    assert "certificate" in e.value.why
    over_tls()
    assert oidc._described(there.url)["issuer"] == there.url
    monkeypatch.setattr(oidc, "PATIENCE", 1)
    there.drip, began = 0.4, time.monotonic()
    with pytest.raises(oidc.Stop, match="away"):
        oidc._described(there.url)
    assert time.monotonic() - began < 3
    until = time.monotonic() + 3
    while any(t.name == oidc.ASKS for t in threading.enumerate()) and time.monotonic() < until:
        time.sleep(0.05)
    assert not any(t.name == oidc.ASKS for t in threading.enumerate())


def test_the_whole_way_back_has_an_end_too(on, there, monkeypatch):
    from nasby import oidc
    monkeypatch.setattr(oidc, "WHOLE", 1)
    b = browser()
    url = there.allow(where(b.get("/api/signin/go")), "7")
    oidc.forget()
    there.slow = 0.7                              # each of its three answers comes in time
    assert where(b.get(url)) == "/login?signin=away"


def test_nothing_is_borrowed_from_the_database_while_the_service_is_asked(on, there, monkeypatch):
    from nasby import db, oidc
    lent, asked, real, ask = [], [], db.connect, oidc._ask

    @contextlib.contextmanager
    def connect_(*a, **k):
        me_ = threading.get_ident()
        with real(*a, **k) as c:
            lent.append(me_)
            try:
                yield c
            finally:
                lent.remove(me_)

    def ask_(*a, **k):
        asked.append(threading.get_ident() in lent)
        oidc.forget()
        return ask(*a, **k)
    monkeypatch.setattr(oidc, "db", type("D", (), {"connect": staticmethod(connect_), "get_state": db.get_state, "set_state": db.set_state}))
    monkeypatch.setattr(oidc, "_ask", ask_)
    oidc.forget()
    assert come_in(there, "7")[1] == "/login?signin=in"
    make(on, "Bob")
    assert connect(password("Bob"), there, "8") == "connected"
    set_up(on, there)
    assert len(asked) > 6 and not any(asked)


def test_a_service_that_hangs_holds_up_only_so_many(on, there, monkeypatch):
    from nasby import oidc
    monkeypatch.setattr(oidc, "_asking", threading.BoundedSemaphore(1))
    oidc.forget()
    there.hold = threading.Event()
    first = threading.Thread(target=lambda: browser().get("/api/signin/go"))
    first.start()
    assert there.held.wait(5)
    began = time.monotonic()
    assert where(browser().get("/api/signin/go")) == "/login?signin=away" and time.monotonic() - began < 4
    there.hold.set()
    first.join(10)


def test_the_owner_hears_that_a_service_at_home_goes_over_plain_http(owner, there):
    from nasby import oidc
    assert owner.put("/api/signin/service", json=form(there)).json()["draft"]["plain"] is True
    assert oidc._shown({"kind": "own", "name": "x", "issuer": "https://auth.example.com", "client_id": "x", "address": HOME, "tested": True, "said": ""})["plain"] is False


# ---------------------------------------------------------------- at the same moment, and with the version before
def test_disconnected_while_somebody_is_let_in(on, there):
    """Either the session is there first, and ends with the connection, or it never comes."""
    ann = password("Ann")
    for _ in range(6):
        b = browser()
        url = there.allow(where(b.get("/api/signin/go")), "7")
        t = threading.Thread(target=lambda: b.get(url))
        t.start()
        ann.delete("/api/me/signin")
        t.join(20)
        assert me(b) is None and not rows("SELECT 1 FROM sessions WHERE via IS NOT NULL")
        from nasby import auth
        auth.reset_limits()
        assert connect(ann, there, "7") == "connected"


def test_the_version_before_still_runs_and_gives_nobody_more(on, there):
    b, _ = come_in(there, "7")
    # what it does: make a session, look one up, end an account's, delete the account
    rows("INSERT INTO sessions (token_hash, expires_at, ip, agent, user_id) VALUES ('old', now() + interval '1 day', '', '', NULL)")
    assert rows("SELECT via FROM sessions WHERE token_hash = 'old'")[0]["via"] is None
    rows("DELETE FROM users WHERE name = 'Ann'")
    assert me(b) is None and not rows("SELECT 1 FROM signin_links")


def test_starting_again_changes_nothing(on, there):
    from nasby import db
    was = rows("SELECT * FROM signin_links")
    db.init()
    assert rows("SELECT * FROM signin_links") == was and come_in(there, "7")[1] == "/login?signin=in"


def test_an_admin_sees_that_somebody_is_connected_and_no_more(on, there):
    make(on, "Boss", "admin")
    boss = password("Boss")
    [ann] = [a for a in boss.get("/api/accounts").json() if a["name"] == "Ann"]
    assert ann["signin"] is True and "ann@example.com" not in boss.get("/api/accounts").text


def test_another_website_begins_nothing_as_somebody_here(on, there):
    ann = password("Ann")
    for url, body in (("/api/me/signin/start", {"password": PW}), ("/api/signin/code", {"code": "1"}), ("/api/signin/app", {"code": "1"}), ("/api/signin/confirm", {"allow": True})):
        assert ann.post(url, json=body, headers={"origin": "https://evil.example.com"}).status_code == 403
    assert ann.delete("/api/me/signin", headers={"sec-fetch-site": "cross-site"}).status_code == 403
