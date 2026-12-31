"""Signing in with another service: Google, or one of your own that speaks OpenID Connect (Authentik, Authelia, Pocket ID).
A second way in beside the password and passkeys, for somebody who has an account here: nobody gets one by it. Everybody
connects their own, after typing their Nasby password, and what counts from then on is the service's own number for that
person (iss and sub). Never the email address, which can be given to somebody else.

How it stays safe:
  - What's begun (signing in, connecting, the owner's test) belongs to the browser that began it, by a cookie of its own:
    nobody is signed in to another's account by being sent a finished address. It's good for five minutes, and once.
  - The service's answer is fetched by the NAS and checked whole: signed with a key the service publishes, meant for this
    Nasby and for this one attempt (check_token).
  - Where people are sent back to is the address the owner set up, never what a request says its address is.
  - Two-step sign-in, where it's on, is asked for as well. A passkey stands in for it because the device checked who holds
    it; of a service that isn't known.
  - Turning the service off, changing to another, or disconnecting ends the sessions that came in by it (sessions.via). The
    keys with which a phone sends files (phone.py) go on, as they do after a new password: they're ended one by one.
  - A new password ends that person's connection, and what has begun or waits (end_connection): it may be new because somebody
    else connected an account of theirs.
  - An app gets a code, never the session: good once, for a minute, and only for the app that began (PKCE). Any app on the
    device can begin, and catch nasby://, so there's no code before somebody said yes on a page of Nasby's (question).
  - Nothing here counts as a wrong password but a wrong two-step code. Another website can send a browser here, and a service
    can be badly set up: neither may shut people out of their passwords.

What the service says is somebody else's text: none of it goes into an error, the activity log or an address. The reasons
given here are Nasby's own words."""
import base64
import contextvars
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import threading
import time
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import requests
import urllib3
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from psycopg.types.json import Jsonb
from requests.adapters import HTTPAdapter

from . import accounts, activity, auth, config, db, public, targets, twofa

router = APIRouter()
TTL = 300                          # what was begun, and the wait for the second step
APP_TTL = 60                       # an app's code
TRIES = 5                          # wrong two-step codes after one answer of the service
LEEWAY = 60                        # seconds that the service's clock may be off
KEYS_FOR, KEYS_GAP = 600, 30       # how long its keys are kept, and how soon they're asked for again for one that isn't among them
ABOUT_FOR, AWAY_FOR = 3600, 15     # how long what it says of itself is kept, and that it doesn't answer
MOST, PATIENCE = 256 * 1024, 10    # bytes and seconds for one answer of the service
WHOLE = 20                         # seconds for all that's asked of it on the way back
BEGINS, BEGINS_FOR = 30, 300       # how often one address may set out for the service, in so many seconds
GOOGLE = "https://accounts.google.com"
WELL_KNOWN = "/.well-known/openid-configuration"
APP = "nasby://signin"             # the apps' own address (ASWebAuthenticationSession)
LIVE, DRAFT = "signin_service", "signin_draft"       # in settings: the one that's on, and the one being set up
VIA = "signin"                     # sessions.via

# What each word that a browser or an app comes back with means, where Nasby says it itself
SAID = {
    "off": "Signing in with another service is off. Your password works as always.",
    "old": "That took too long, or was begun in another browser. Start again.",
    "unknown": "This account isn't connected to anybody here. Sign in with your password, then connect it under Your account.",
}


class Stop(Exception):
    """It ends here. `word` goes along to the page or the app; `why` is a sentence for whoever set the service up."""

    def __init__(self, word: str, why: str = "") -> None:
        super().__init__(word)
        self.word, self.why = word, why or SAID.get(word, word)


# ---------------------------------------------------------------- asking the service
ASKS = "asks the service"                        # the threads' name
_asking = threading.BoundedSemaphore(8)          # a service that hangs may hold up this many requests, not all of Nasby
_until: contextvars.ContextVar[float] = contextvars.ContextVar("until", default=float("inf"))       # when all of this has to be over (WHOLE)
_about: dict[str, tuple[float, dict[str, Any] | Stop]] = {}
_keys: dict[str, tuple[float, list[Any]]] = {}


def forget() -> None:
    """What's kept of the service's answers."""
    _about.clear()
    _keys.clear()


def _near(url: str) -> bool:
    """Whether an address is one of the home network's own, where http will do. By how it's written: where a name leads is
    looked at as it's asked (_leads)."""
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    try:
        return _at_home(ipaddress.ip_address(socket.inet_aton(host)))           # 127.1, 0x7f.1 and 2130706433 are addresses too
    except OSError:
        pass
    try:
        return _at_home(ipaddress.ip_address(host))
    except ValueError:
        return public.reach(url) == "private" or host.endswith(config.HOME_NAMES)


def _at_home(ip: Any) -> bool:
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return public.reach(f"https://[{ip}]" if ip.version == 6 else f"https://{ip}") == "private"


def _leads(url: str) -> list[Any]:
    """The IP addresses that an address leads to. Raises targets.BadTarget for one that nothing may contact."""
    p = urlsplit(url)
    return [targets.number(i[4][0]) for i in socket.getaddrinfo(p.hostname, p.port or {"http": 80, "https": 443}[p.scheme], type=socket.SOCK_STREAM)]


def _plain(url: Any) -> bool:
    """An address with nothing in it that hides where it leads."""
    if not isinstance(url, str) or len(url) > 1000 or not url.isascii() or not url.isprintable() or "\\" in url or not targets.can_be(url):
        return False
    p = urlsplit(url)
    return not (p.username or p.password or p.fragment or "@" in p.netloc)


def _fits(url: Any, issuer: str) -> bool:
    """Whether an address that the service names may be used. http only from a service that is itself at one at home; and one
    out on the internet doesn't get to send Nasby around the home network."""
    if not _plain(url):
        return False
    if urlsplit(url).scheme != "https" and not (urlsplit(issuer).scheme == "http" and _near(url)):
        return False
    return _near(issuer) or not _near(url)


def _json(raw: bytes) -> dict[str, Any]:
    def no(what: str) -> None:
        raise ValueError(what)                   # NaN and Infinity, which every comparison lets by
    try:
        d = json.loads(raw, parse_constant=no)
    except (ValueError, RecursionError):
        d = None
    if not isinstance(d, dict):
        raise Stop("refused", "Its answer isn't one Nasby can read")
    return d


class _Line(HTTPAdapter):
    """Connects as usual, but to the IP addresses that were judged (at), and can be cut off from outside while it listens."""
    over = False
    conn: Any = None
    at: list[Any] = []

    def get_connection_with_tls_context(self, *a: Any, **kw: Any) -> Any:
        pool, line = super().get_connection_with_tls_context(*a, **kw), self

        class Held(pool.ConnectionCls):          # type: ignore[name-defined]
            def _new_conn(self) -> Any:
                if self.proxy:                   # then the proxy looks the name up
                    return super()._new_conn()
                name = self._dns_host            # type: ignore[has-type]  # only for this moment: the certificate goes by the name
                try:
                    for i, ip in enumerate(line.at):
                        self._dns_host = str(ip)
                        try:
                            return super()._new_conn()
                        except (urllib3.exceptions.HTTPError, OSError):
                            if i == len(line.at) - 1:
                                raise
                    raise OSError("it leads nowhere")
                finally:
                    self._dns_host = name

            def connect(self) -> None:
                if line.over:
                    raise OSError("too late")
                super().connect()
                line.conn = self
                if line.over:                    # cut off while it connected
                    line.cut()
        pool.ConnectionCls = Held
        return pool

    def cut(self) -> None:
        self.over = True
        if sock := getattr(self.conn, "sock", None):
            try:
                socket.socket.shutdown(sock, socket.SHUT_RDWR)       # what waits for the next byte wakes up. (Not TLS's own, which waits for an answer)
            except OSError:
                pass


def _ask(url: str, issuer: str, **kw: Any) -> tuple[int, bytes]:
    """One request, with a limit on how long and how much. The time is for all of it, from the name to the last byte: the limits
    that requests knows begin anew with every line, so it's asked on a thread of its own, which is cut off."""
    if not _fits(url, issuer):
        raise Stop("refused", "It names an address that Nasby doesn't use for signing in")
    end, places, line = min(time.monotonic() + PATIENCE, _until.get()), _asking, _Line()
    if end <= time.monotonic() or not places.acquire(timeout=1):
        raise Stop("away", "It isn't answering")
    got: list[tuple[int, bytes] | Exception] = []

    def ask() -> None:
        try:
            got.append(_fetched(url, issuer, line, **kw))
        except Exception as e:
            got.append(e)
        finally:
            places.release()                     # only now: while it still hangs, it takes up a place
    t = threading.Thread(target=ask, name=ASKS, daemon=True)
    try:
        t.start()
    except RuntimeError:                         # no more threads to be had
        places.release()
        raise Stop("away", "It isn't answering") from None
    t.join(max(0, end - time.monotonic()))
    if not got:
        line.cut()
        raise Stop("away", "It takes too long to answer")
    if isinstance(got[0], Exception):
        raise got[0]
    return got[0]


def _fetched(url: str, issuer: str, line: _Line, **kw: Any) -> tuple[int, bytes]:
    """A redirect isn't followed: it could lead anywhere. And a name could: a service out on the internet doesn't get to send
    Nasby around the home network by one either. A service of one's own is often at a name out there that leads home, and
    may do so."""
    try:
        if urlsplit(url).hostname in targets.METADATA_HOSTS:
            raise targets.BadTarget
        line.at = _leads(url)
        if any(_at_home(ip) for ip in line.at) and not _near(issuer) and not any(_at_home(ip) for ip in _leads(issuer)):
            raise targets.BadTarget
        body = b""
        with requests.Session() as s:
            s.mount("http://", line)
            s.mount("https://", line)
            with s.request("POST" if "data" in kw else "GET", url, timeout=(5, 5), allow_redirects=False, stream=True, **kw,
                           headers={"Accept": "application/json", "Accept-Encoding": "identity"}) as r:
                while part := r.raw.read1(65536, decode_content=False):
                    body += part
                    if len(body) > MOST:
                        raise Stop("refused", "Its answer is far too long")
                return r.status_code, body
    except targets.BadTarget:
        raise Stop("refused", "It names an address that Nasby doesn't use for signing in") from None
    except requests.exceptions.SSLError:
        raise Stop("away", "Its certificate isn't one that Nasby can trust") from None
    except (requests.RequestException, urllib3.exceptions.HTTPError, OSError, ValueError):
        raise Stop("away", "It isn't answering") from None


def _get(url: str, issuer: str) -> dict[str, Any]:
    status, body = _ask(url, issuer)
    if status == 200:
        return _json(body)
    if status >= 500 or status == 429:
        raise Stop("away", "It isn't answering")
    if 300 <= status < 400:
        raise Stop("refused", "It sends Nasby on to another address. Type the one it's really at")
    raise Stop("refused", "There's no such service at that address")


def _described(issuer: str) -> dict[str, Any]:
    """What a service says of itself: its name for itself has to be the one it's asked by, but for a slash at the end."""
    d = _get(issuer.rstrip("/") + WELL_KNOWN, issuer)
    said = d.get("issuer")
    if not isinstance(said, str) or said.rstrip("/") != issuer.rstrip("/"):
        raise Stop("refused", "It calls itself by another address than the one that was typed")
    if not all(_fits(d.get(k), issuer) for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")):
        raise Stop("refused", "It names an address that Nasby doesn't use for signing in")
    algs = d.get("id_token_signing_alg_values_supported")
    if isinstance(algs, list) and not {"RS256", "ES256"} & {a for a in algs if isinstance(a, str)}:
        raise Stop("refused", "It doesn't sign its answers with a key that Nasby can check. Choose a signing key there (RS256 or ES256)")
    return d


def about(issuer: str) -> dict[str, Any]:
    """The same as it's kept, for signing in. That it's away is kept for a moment too: anybody can press the button."""
    had = _about.get(issuer)
    if not had or had[0] < time.monotonic():
        try:
            d = _described(issuer)
            had = time.monotonic() + ABOUT_FOR, d if d["issuer"] == issuer else Stop("refused", "It calls itself by another address now")
        except Stop as e:
            had = time.monotonic() + AWAY_FOR, e
        _about[issuer] = had
    if isinstance(had[1], Stop):
        raise Stop(had[1].word, had[1].why)
    return had[1]


# ---------------------------------------------------------------- the token
def _unb64(s: Any) -> bytes:
    if not isinstance(s, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", s):
        raise ValueError("not base64url")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _public(k: Any, kid: str, alg: str) -> rsa.RSAPublicKey | ec.EllipticCurvePublicKey | None:
    """One of the keys the service publishes, when it's the one that's named and of the kind this signature needs."""
    if not isinstance(k, dict) or k.get("kid") != kid or k.get("use", "sig") != "sig" or k.get("alg", alg) != alg:
        return None
    try:
        if alg == "RS256" and k.get("kty") == "RSA":
            n, e = (int.from_bytes(_unb64(k.get(x)), "big") for x in "ne")
            return rsa.RSAPublicNumbers(e, n).public_key() if 2048 <= n.bit_length() <= 8192 and 3 <= e < 2 ** 32 else None
        if alg == "ES256" and k.get("kty") == "EC" and k.get("crv") == "P-256":
            x, y = (int.from_bytes(_unb64(k.get(c)), "big") for c in "xy")
            return ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
    except ValueError:
        pass
    return None


def _key(uri: str, issuer: str, kid: str, alg: str) -> rsa.RSAPublicKey | ec.EllipticCurvePublicKey:
    had = _keys.get(uri)
    for _ in range(2):
        now = time.monotonic()
        if had and now - had[0] < KEYS_FOR:
            fit = [key for k in had[1] if (key := _public(k, kid, alg))]
            if len(fit) == 1:
                return fit[0]
            if fit or now - had[0] < KEYS_GAP:        # two of one name; or they're fresh, and it isn't there
                break
        keys = _get(uri, issuer).get("keys")
        had = _keys[uri] = time.monotonic(), keys[:100] if isinstance(keys, list) else []
    raise Stop("refused", "Its answer isn't signed with a key that it publishes")


def _signed(key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey, sig: bytes, what: bytes) -> bool:
    try:
        if isinstance(key, rsa.RSAPublicKey):
            key.verify(sig, what, padding.PKCS1v15(), hashes.SHA256())
        elif len(sig) == 64:
            r, s = (int.from_bytes(x, "big") for x in (sig[:32], sig[32:]))
            key.verify(encode_dss_signature(r, s), what, ec.ECDSA(hashes.SHA256()))
        else:
            return False
        return True
    except InvalidSignature:
        return False


def check_token(token: Any, issuer: str, client_id: str, nonce: str, keys_at: str) -> dict[str, Any]:
    """What a token says, once all of it holds: whose it is, whom it's for, when, and that it's the answer to this one attempt.
    Only the two kinds of signature that are made with a key nobody else has: with HS256 the client secret would be the key."""
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 3:
        raise Stop("refused", "Its answer isn't one Nasby can read")
    try:
        head, said, sig = _json(_unb64(parts[0])), _json(_unb64(parts[1])), _unb64(parts[2])
    except ValueError:
        raise Stop("refused", "Its answer isn't one Nasby can read") from None
    alg, kid = head.get("alg"), head.get("kid")
    if alg not in ("RS256", "ES256") or "crit" in head:
        raise Stop("refused", "It doesn't sign its answers with a key that Nasby can check. Choose a signing key there (RS256 or ES256)")
    if not isinstance(kid, str) or not kid or not _signed(_key(keys_at, issuer, kid, alg), sig, f"{parts[0]}.{parts[1]}".encode()):
        raise Stop("refused", "Its answer isn't signed with a key that it publishes")
    if said.get("iss") != issuer:
        raise Stop("refused", "Its answer is from another service")
    aud = said.get("aud")
    meant = [aud] if isinstance(aud, str) else aud if isinstance(aud, list) else []
    if client_id not in meant or said.get("azp", None if len(meant) > 1 else client_id) != client_id:
        raise Stop("refused", "Its answer is meant for another program")
    now = time.time()
    exp, iat, nbf = (v if isinstance(v, (int, float)) and not isinstance(v, bool) else None for v in (said.get("exp"), said.get("iat"), said.get("nbf", 0)))
    if exp is None or iat is None or nbf is None or exp < now - LEEWAY or nbf > now + LEEWAY or not now - TTL - LEEWAY <= iat <= now + LEEWAY:
        raise Stop("refused", "The time in its answer is wrong. Check that the clocks of the NAS and of the service are right")
    got = said.get("nonce")
    if not isinstance(got, str) or not hmac.compare_digest(got.encode(errors="replace"), nonce.encode()):
        raise Stop("refused", "Its answer belongs to another attempt")
    sub = said.get("sub")
    if not isinstance(sub, str) or not 0 < len(sub) <= 255 or not sub.isprintable():
        raise Stop("refused", "Its answer doesn't say who it is")
    return said


def _label(said: dict[str, Any]) -> str:
    """What to show as the account that's connected. To look at only: nothing goes by it."""
    for k in ("email", "preferred_username", "name"):
        if isinstance(v := said.get(k), str) and (v := "".join(ch for ch in v if ch.isprintable()).strip()):
            return v[:100]
    return ""


def _answer(service: dict[str, Any], begun: dict[str, Any], code: Any) -> dict[str, Any]:
    """Hands in the code the browser brought and gets what it stands for, checked."""
    if not isinstance(code, str) or not 0 < len(code) <= 4000:
        raise Stop("refused", "It sent no code")
    d = about(service["issuer"])
    how = d.get("token_endpoint_auth_methods_supported")
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": _back(service), "code_verifier": begun["verifier"]}
    if isinstance(how, list) and "client_secret_basic" not in how and "client_secret_post" in how:
        status, body = _ask(d["token_endpoint"], service["issuer"], data={**form, "client_id": service["client_id"], "client_secret": service["secret"]})
    else:                                        # what goes by default (RFC 6749, 2.3.1: each written as in a form first)
        status, body = _ask(d["token_endpoint"], service["issuer"], data=form, auth=(quote(service["client_id"], safe=""), quote(service["secret"], safe="")))
    if status >= 500 or status == 429:
        raise Stop("away", "It isn't answering")
    if status != 200:
        if status == 401 or status == 400 and _json(body).get("error") in ("invalid_client", "unauthorized_client"):
            raise Stop("refused", "It doesn't take the client ID or the client secret")
        raise Stop("refused", "It didn't take the code that the browser brought")
    return check_token(_json(body).get("id_token"), service["issuer"], service["client_id"], begun["nonce"], d["jwks_uri"])


# ---------------------------------------------------------------- the service that's set up
def _kept(conn, key: str, lock: str = "") -> dict[str, Any] | None:
    row = conn.execute(f"SELECT value FROM settings WHERE key = %s {lock}", (key,)).fetchone()
    return row["value"] if row and isinstance(row["value"], dict) else None


def button(conn) -> str | None:
    """What the button on the sign-in page is called; None without one."""
    s = _kept(conn, LIVE)
    return s["name"] if s else None


def _back(service: dict[str, Any]) -> str:
    return f"{service['address']}/api/signin/back"


def _home(typed: Any, kind: str) -> str:
    """The address people open Nasby at, and are sent back to."""
    url = str(typed or "").strip().rstrip("/")
    p = urlsplit(url) if _plain(url) else None
    if not p or p.path or p.query:
        raise HTTPException(400, "The address you open Nasby at should look like https://nas.example.com")
    host = p.hostname or ""
    if kind == "google":
        try:
            named = not ipaddress.ip_address(host)
        except ValueError:
            named = "." in host and not host.endswith((".local", *config.HOME_NAMES))
        if p.scheme != "https" or not named:
            raise HTTPException(400, "Google only works with an https address that has a domain, like https://nas.example.com. Open Nasby at such an address, then set this up there.")
    elif p.scheme != "https" and not _near(url):
        raise HTTPException(400, "Out on the internet this only works over https. Open Nasby at an https address, then set this up there.")
    port = f":{p.port}" if p.port and p.port != {"http": 80, "https": 443}[p.scheme] else ""
    return f"{p.scheme}://{f'[{host}]' if ':' in host else host}{port}"


def _shown(s: dict[str, Any] | None) -> dict[str, Any] | None:
    """The service as the owner's page gets it: whether there's a secret, and never which."""
    return s and {**{k: s[k] for k in ("kind", "name", "issuer", "client_id", "address", "tested", "said")}, "back": _back(s), "plain": s["issuer"].startswith("http:")}


def _drop(conn, uid: int | None = None, everybody: bool = False) -> None:
    """Ends the connections, and at once what came in by them: also phones, whose notifications go with their session."""
    conn.execute("DELETE FROM signin_links WHERE %s OR user_id IS NOT DISTINCT FROM %s", (everybody, uid))
    conn.execute("DELETE FROM sessions WHERE via IS NOT NULL AND (%s OR user_id IS NOT DISTINCT FROM %s)", (everybody, uid))


def end_waiting(conn, uid: int | None = None, everybody: bool = False) -> None:
    """For signing out everywhere: what has begun or waits for this person and isn't a session yet (a two-step code, a yes, an app
    on its way with its code). Who has only set out for the service isn't known yet, and has to come through there first.
    In one transaction with ending the sessions, and before them (auth.hold)."""
    with conn.transaction():
        if everybody:
            auth.hold_everybody(conn)
        else:
            auth.hold(conn, uid)
        conn.execute("DELETE FROM state WHERE key LIKE 'signin:%%' AND (%s OR value::jsonb->'user' = %s)", (everybody, Jsonb(uid)))


def end_connection(conn, uid: int | None) -> str:
    """For a password that's new or reset: whoever connected an account there got in with the old one. Returns what the
    service is called when there was a connection, for saying so."""
    with conn.transaction():
        auth.hold(conn, uid)
        had = conn.execute("DELETE FROM signin_links WHERE user_id IS NOT DISTINCT FROM %s", (uid,)).rowcount
        end_waiting(conn, uid)                   # after the connection: what comes through by it at this moment is there by then
        return (button(conn) or "the other service") if had else ""


@router.get("/api/signin/service")
def service():
    with db.connect() as c:
        live, draft = _kept(c, LIVE), _kept(c, DRAFT)
        n = c.execute(f"SELECT count(*) AS n FROM signin_links l WHERE {accounts.connected_sql()}").fetchone()["n"]
    return {"service": _shown(live), "draft": _shown(draft), "address": (draft or live or {}).get("address") or config.NASBY_URL, "people": n}


@router.put("/api/signin/service")
def set_up(request: Request, body: dict = Body(...)):
    """Sets one up to be tested, and with {"on": true} turns on the one that was. Until then the one before goes on."""
    if body.get("on") is True:
        return _turn_on(request)
    kind = "google" if body.get("kind") == "google" else "own"
    address = _home(body.get("address") or config.NASBY_URL, kind)
    name = "Google" if kind == "google" else " ".join(str(body.get("name") or "").split())
    if not re.fullmatch(r"[\w .'()-]{1,40}", name):
        raise HTTPException(400, "Give the button a name of 1 to 40 letters, numbers, spaces, dots or dashes")
    issuer = GOOGLE if kind == "google" else config._whole(body.get("issuer")).removesuffix(WELL_KNOWN)
    if not _plain(issuer) or urlsplit(issuer).query:
        raise HTTPException(400, "The service's address should look like https://auth.example.com")
    if urlsplit(issuer).scheme != "https" and not _near(issuer):
        raise HTTPException(400, "Out on the internet the service has to be at an https address")
    client_id, secret = (str(body.get(k) or "").strip() for k in ("client_id", "secret"))
    if not re.fullmatch(r"[!-~]{1,300}", client_id):
        raise HTTPException(400, "Fill in the client ID that the service gave you")
    try:
        issuer = _described(issuer)["issuer"]
    except Stop as e:
        raise HTTPException(400, f"{name}: {e.why}.") from None
    with db.connect() as c:
        if not secret:                           # it stays, but only for the service that it was typed for
            secret = next((s["secret"] for s in (_kept(c, DRAFT), _kept(c, LIVE)) if s and (s["issuer"], s["client_id"]) == (issuer, client_id)), "")
        if not re.fullmatch(r"[ -~]{1,500}", secret):
            raise HTTPException(400, "Fill in the client secret that the service gave you")
        from .setup import _save
        _save(c, DRAFT, {"id": secrets.token_hex(8), "kind": kind, "name": name, "issuer": issuer, "client_id": client_id, "secret": secret,
                         "address": address, "tested": False, "said": ""})
    forget()
    return service()


def _turn_on(request: Request) -> dict[str, Any]:
    from .setup import _save
    with db.connect() as c:
        with c.transaction():
            was, new = _kept(c, LIVE, "FOR UPDATE"), _kept(c, DRAFT, "FOR UPDATE")
            if not new or not new["tested"]:
                raise HTTPException(409, "Test it first")
            _save(c, LIVE, new)
            c.execute("DELETE FROM settings WHERE key = %s", (DRAFT,))
            auth.hold_everybody(c)
            if not was or was["issuer"] != new["issuer"]:             # another service's numbers are other people
                _drop(c, everybody=True)
        activity.log("security", f"Turned on signing in with {new['name']}", request, conn=c)
    return service()


@router.delete("/api/signin/service")
def turn_off(request: Request):
    """The button is gone, nobody is connected any more, and who came in by it is signed out. Password and passkeys stay."""
    with db.connect() as c:
        with c.transaction():
            was = _kept(c, LIVE, "FOR UPDATE")
            c.execute("DELETE FROM settings WHERE key = ANY(%s)", ([LIVE, DRAFT],))
            auth.hold_everybody(c)
            _drop(c, everybody=True)
        if was:
            activity.log("security", f"Turned off signing in with {was['name']}", request, conn=c)
    forget()
    return {"ok": True}


# ---------------------------------------------------------------- what was begun, and by which browser
def _cookie(secure: bool) -> str:
    """The cookie's name. A browser takes one that begins with __Host- only from this very address over https: another page
    on the same domain can't plant one of its own."""
    return "__Host-nasby_signin" if secure else "nasby_signin"


def _set(response: Response, value: str, secure: bool) -> None:
    # Lax: it has to come along when the service sends the browser back, which the session's own (Strict) doesn't
    response.set_cookie(_cookie(secure), value, max_age=TTL, httponly=True, samesite="lax", secure=secure, path="/")


def _unset(response: Response, secure: bool) -> None:
    response.delete_cookie(_cookie(secure), path="/", secure=secure, httponly=True, samesite="lax")


def _remember(conn, kind: str, data: dict[str, Any], ttl: int = TTL) -> str:
    key = secrets.token_urlsafe(32)
    _put(conn, key, {**data, "kind": kind, "exp": time.time() + ttl})
    # What ran out, but for what somebody else is just ending: that may be waiting for this in turn
    conn.execute("""DELETE FROM state WHERE key IN (SELECT key FROM state WHERE key LIKE 'signin:%%' AND (value::jsonb->>'exp')::float < %s
                                                    FOR UPDATE SKIP LOCKED)""", (time.time(),))
    return key


def _put(conn, key: str, data: dict[str, Any]) -> None:
    conn.execute("INSERT INTO state (key, value) VALUES (%s, %s)", (f"signin:{auth._digest(key)}", json.dumps(data)))


def _take(conn, key: Any, *kinds: str) -> dict[str, Any] | None:
    """What was begun under this key. It's gone with that, whatever comes of it."""
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", key):
        return None
    row = conn.execute("DELETE FROM state WHERE key = %s AND value::jsonb->>'kind' = ANY(%s) RETURNING value", (f"signin:{auth._digest(key)}", list(kinds))).fetchone()
    d = json.loads(row["value"]) if row else None
    return d if d and d["exp"] >= time.time() else None


def _look(conn, key: Any, kind: str) -> dict[str, Any] | None:
    """The same, left as it is, and for nobody to wait for. To know whose it is: only then may it be taken (auth.hold)."""
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", key):
        return None
    row = conn.execute("SELECT value FROM state WHERE key = %s", (f"signin:{auth._digest(key)}",)).fetchone()
    d = json.loads(row["value"]) if row else None
    return d if d and d["kind"] == kind and d["exp"] >= time.time() else None


def _waiting(conn, request: Request, kind: str) -> tuple[dict[str, Any], str]:
    """What waits in this browser, by its cookie, and the key it's under."""
    for secure in (True, False):
        key = request.cookies.get(_cookie(secure), "")
        if (d := _look(conn, key, kind)) and d["secure"] == secure:
            return d, key
    raise Stop("old")


def _taken(conn, key: Any, kind: str) -> dict[str, Any]:
    """Uses it up, once it's known whose it is and nobody ends it any more: two at once wait for each other there, and the
    second finds it gone. So does who waited for a new password."""
    if not (d := _take(conn, key, kind)):
        raise Stop("old")
    return d


def _s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def _begin(service: dict[str, Any], kind: str, **more: Any) -> tuple[str, str]:
    """Where to send the browser, and the cookie that says it was this one. The service may be slow, so it's asked before
    anything is borrowed from the database."""
    d = about(service["issuer"])
    browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    with db.connect() as c:
        state = _remember(c, kind, {"service": service["id"], "browser": auth._digest(browser), "nonce": nonce, "verifier": verifier,
                                    "secure": service["address"].startswith("https:"), **more})
    to = d["authorization_endpoint"]
    return to + ("&" if "?" in to else "?") + urlencode({
        "response_type": "code", "client_id": service["client_id"], "redirect_uri": _back(service), "scope": "openid email", "state": state,
        "nonce": nonce, "code_challenge": _s256(verifier), "code_challenge_method": "S256"}), browser


def _is_at(request: Request, address: str) -> bool:
    """Whether the browser is at the address that was set up: the cookie is only kept there."""
    from .setup import _secure
    here = request.headers.get("origin") or f"{'https' if _secure(request) else 'http'}://{request.headers.get('host') or ''}"
    return here.lower() == address


def _signed_in_begin(request: Request, response: Response, service: dict[str, Any], kind: str) -> dict[str, str]:
    """For connecting and the test, which go on as whoever is signed in here now."""
    if not _is_at(request, service["address"]):
        raise HTTPException(409, f"{service['name']} only sends you back to {service['address']}. Open Nasby there, then try again.")
    try:
        url, browser = _begin(service, kind, user=accounts.current()["id"], session=auth._digest(auth.token(request)))
    except Stop as e:
        raise HTTPException(502, f"{service['name']}: {e.why}.") from None
    _set(response, browser, service["address"].startswith("https:"))
    return {"url": url}


@router.post("/api/signin/service/test")
def test(request: Request, response: Response):
    with db.connect() as c:
        draft = _kept(c, DRAFT)
        if not draft:
            raise HTTPException(409, "Set up a service first")
    return _signed_in_begin(request, response, draft, "test")


# ---------------------------------------------------------------- one's own connection
@router.get("/api/me/signin")
def mine(request: Request):
    with db.connect() as c:
        row = c.execute(f"SELECT label FROM signin_links l WHERE user_id IS NOT DISTINCT FROM %s AND {accounts.connected_sql()}", (accounts.current()["id"],)).fetchone()
        return {"name": button(c), "connected": bool(row), "label": row["label"] if row else "",
                "came_by_it": auth.came_by(c, auth.token(request)) == VIA}


@router.post("/api/me/signin/start", dependencies=[Depends(auth.one_try)])
def connect(request: Request, response: Response, body: dict = Body(...)):
    accounts.confirm_password(request, body.get("password"))
    with db.connect() as c:
        live = _kept(c, LIVE)
        if not live:
            raise HTTPException(409, "Signing in with another service is off")
        if c.execute(f"SELECT 1 FROM signin_links l WHERE user_id IS NOT DISTINCT FROM %s AND {accounts.connected_sql()}", (accounts.current()["id"],)).fetchone():
            raise HTTPException(409, f"You're connected already. Disconnect {live['name']} first to use another account there.")
    return _signed_in_begin(request, response, live, "connect")


@router.delete("/api/me/signin")
def disconnect(request: Request):
    """Also who's signed in here now, when they came in by it: the password lets them in again."""
    uid = accounts.current()["id"]
    with db.connect() as c:
        name = button(c)
        with c.transaction():
            auth.hold(c, uid)
            had = c.execute("SELECT 1 FROM signin_links WHERE user_id IS NOT DISTINCT FROM %s", (uid,)).fetchone()
            _drop(c, uid)
        if had:
            activity.log("security", f"Disconnected {name or 'the other service'} from signing in", request, conn=c)
    return {"ok": True}


def _still_there(conn, d: dict[str, Any]) -> dict[str, Any]:
    """The account that began it, if the browser that began it is still signed in to it. The session's cookie isn't sent when
    another site leads here, so it's asked by what was kept of it."""
    user = accounts.by_key(conn, "owner" if d["user"] is None else f"user:{d['user']}")
    if not user or not conn.execute("SELECT 1 FROM sessions WHERE token_hash = %s AND user_id IS NOT DISTINCT FROM %s AND expires_at > now()",
                                    (d["session"], d["user"])).fetchone():
        raise Stop("old")
    return user


def _connected(conn, request: Request, d: dict[str, Any], service: dict[str, Any], said: dict[str, Any]) -> str:
    with conn.transaction():
        if (_kept(conn, LIVE, "FOR SHARE") or {}).get("id") != d["service"]:
            raise Stop("off")
        auth.hold(conn, d["user"])
        user = _still_there(conn, d)
        one = {"user": d["user"], "iss": said["iss"], "sub": said["sub"], "label": _label(said)}
        conn.execute(f"""DELETE FROM signin_links l WHERE (user_id IS NOT DISTINCT FROM %(user)s OR (iss, sub) = (%(iss)s, %(sub)s))
                                                          AND NOT {accounts.connected_sql()}""", one)              # from before a new password: over
        conn.execute(f"""INSERT INTO signin_links (user_id, iss, sub, label, pw) VALUES (%(user)s, %(iss)s, %(sub)s, %(label)s, {accounts.print_sql('%(user)s::bigint')})
                         ON CONFLICT DO NOTHING""", one)
        row = conn.execute("SELECT user_id FROM signin_links WHERE iss = %s AND sub = %s", (said["iss"], said["sub"])).fetchone()
        if not row:                              # this person connected another one in the meantime
            raise Stop("old")
        if row["user_id"] != d["user"]:
            raise Stop("taken")
    activity.log("security", f"Connected {service['name']} for signing in", request, conn=conn, who=user["name"])
    return "connected"


def _tested(conn, d: dict[str, Any], ok: bool, why: str = "") -> str:
    from .setup import _save
    with conn.transaction():
        draft = _kept(conn, DRAFT, "FOR UPDATE")
        if not draft or draft["id"] != d["service"]:
            raise Stop("old")
        _still_there(conn, d)
        _save(conn, DRAFT, {**draft, "tested": ok, "said": why})
    return "tested"


# ---------------------------------------------------------------- signing in (no session yet)
def _whose(conn, d: dict[str, Any], hold: bool = True) -> tuple[dict[str, Any], dict[str, Any]]:
    """The service that's on and the account that's connected, both held as they are until the session is there: turning off or
    disconnecting at this very moment waits, and ends it. So does a new password (auth.hold). Without `hold` it's only looked at.
    An account that's off or has ended is told what one nobody has is, and so is a connection from before a new password."""
    live = _kept(conn, LIVE, "FOR SHARE" if hold else "")
    if not live or live["id"] != d["service"]:
        raise Stop("off")
    if whose := conn.execute("SELECT user_id FROM signin_links WHERE iss = %s AND sub = %s", (live["issuer"], d["sub"])).fetchone():
        if hold:
            auth.hold(conn, whose["user_id"])
    row = conn.execute(f"""SELECT l.user_id, coalesce(u.name, '') AS name, coalesce(nullif(u.display, ''), u.name, '') AS shown, u.id IS NOT NULL AND NOT {accounts.live_sql('u')} AS shut,
                                  coalesce(u.totp_secret, '') <> '' AS totp FROM signin_links l LEFT JOIN users u ON u.id = l.user_id
                           WHERE l.iss = %s AND l.sub = %s AND {accounts.connected_sql()} {'FOR SHARE OF l' if hold else ''}""", (live["issuer"], d["sub"])).fetchone()
    if not whose or not row or row["user_id"] != whose["user_id"] or row["shut"] or (row["user_id"] is None and not auth.has_password()):
        raise Stop("unknown", "an account that's turned off" if row else "an account there that nobody here has connected")
    return live, row


def _let_in(conn, request: Request, response: Response, service: dict[str, Any], row: dict[str, Any], coded: str = "") -> str:
    from .setup import _secure
    ip, agent = activity.client(request)
    token = auth.new_session(conn, ip, agent, row["user_id"], via=VIA)
    if row["user_id"]:
        conn.execute("UPDATE users SET last_login = now() WHERE id = %s", (row["user_id"],))
    activity.log("signin", f"Signed in with {service['name']}{coded}", request, conn=conn, who=row["name"])
    auth.succeeded(_client(request))
    auth.set_cookie(response, token, _secure(request))
    return token


def _arrival(secure: bool) -> str:
    return "__Host-nasby_in" if secure else "nasby_in"


def _mark(token: str) -> str:
    return auth._digest(f"arrived:{token}")


def arrived(request: Request) -> bool:
    """Whether this browser has just come in by the service, for the sign-in page, which starts it clean then and takes the mark
    away. Any website can lead somebody to /login?signin=in, so the page doesn't go by that word; and over plain http another
    page of the same machine can plant cookies, so the mark is of this one session, which nobody else can name."""
    mark = _mark(auth.token(request))
    return bool(auth.token(request)) and any(hmac.compare_digest(request.cookies.get(_arrival(s), "").encode(), mark.encode()) for s in (True, False))


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


def _to(where: str) -> RedirectResponse:
    return RedirectResponse(where, 303, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _out(d: dict[str, Any], word: str) -> RedirectResponse:
    """Back to where it was begun, with a word for what came of it. Never with a text: anybody can make up an address, and the
    page would show it. (By way of the sign-in page: the browser holds the session's cookie back until a page of Nasby asks.)"""
    if d["kind"] in ("connect", "test"):
        return _to(f"/login#/{'settings/accounts' if d['page'] else 'me'}?signin={word}")
    return _to(f"{APP}?error={word}" if d.get("app") else f"/login?signin={word}")


_begun: dict[str, list[float]] = {}
_begun_lock = threading.Lock()


def _too_often(addr: str) -> bool:
    """A limit of its own, which the password sign-in knows nothing of: another website can send browsers here."""
    now = time.monotonic()
    with _begun_lock:
        if len(_begun) > 10000:                  # don't grow forever under a flood of addresses
            _begun.clear()
        _begun[addr] = [t for t in _begun.get(addr, []) if now - t < BEGINS_FOR]
        if len(_begun[addr]) >= BEGINS:
            return True
        _begun[addr].append(now)
    return False


@router.get("/api/signin/go")
def go(request: Request):
    """Off to the service. `app`: an app's PKCE challenge, for one that goes on with a code (from_app)."""
    app = request.query_params.get("app") or ""
    if app and not re.fullmatch(r"[A-Za-z0-9_-]{43}", app):
        raise HTTPException(400, "That isn't a challenge")
    if request.headers.get("sec-fetch-mode", "navigate") != "navigate" or request.headers.get("sec-fetch-dest", "document") != "document":
        # Another site's pictures and frames, which would use up what this address may begin (BEGINS)
        raise HTTPException(403, "Open this as a page of its own")
    if app and request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):       # an app opens its sheet itself: "none"
        raise HTTPException(403, "Request blocked: it came from another website")
    d = {"kind": "signin", "app": app}
    with db.connect() as c:
        live = _kept(c, LIVE)
        if not live or not auth.has_password():
            return _out(d, "off")
    if auth.locked_for(_client(request)):
        return _out(d, "wait")
    if not _is_at(request, live["address"]) and "here" not in request.query_params:          # once: a proxy may not say how it was reached
        return _to(f"{live['address']}/api/signin/go?here=1" + (f"&app={app}" if app else ""))
    if _too_often(_client(request)):
        return _out(d, "wait")
    try:
        url, browser = _begin(live, "signin", app=app)
    except Stop as e:
        return _out(d, e.word)
    r = _to(url)
    _set(r, browser, live["address"].startswith("https:"))
    return r


@router.get("/api/signin/back")
def back(request: Request):
    """Back from the service. What was begun says what for; the browser has to be the one that began it."""
    q = request.query_params
    with db.connect() as c:
        d = _take(c, q.get("state"), "signin", "connect", "test")
        if not d or not hmac.compare_digest(auth._digest(request.cookies.get(_cookie(d["secure"]), "")), d["browser"]):
            return _to("/login?signin=old")
        service = _kept(c, DRAFT if d["kind"] == "test" else LIVE)
        d["page"] = d["kind"] == "test" or d["kind"] == "connect" and accounts.runs_it(
            accounts.by_key(c, "owner" if d["user"] is None else f"user:{d['user']}") or {"role": ""})
    try:
        if not service or service["id"] != d["service"]:
            raise Stop("old" if d["kind"] == "test" else "off")
        if d["kind"] == "signin":
            if auth.locked_for(_client(request)):
                raise Stop("wait")
            r = _sign_in(request, d, service, q)
        else:
            said = _read(service, d, q)
            with db.connect() as c:
                r = _out(d, _tested(c, d, True) if d["kind"] == "test" else _connected(c, request, d, service, said))
    except Stop as e:
        if d["kind"] == "test":
            try:
                with db.connect() as c:
                    _tested(c, d, False, e.why)
            except Stop:
                pass
        r = _out(d, e.word)
    if "waits" not in d:
        _unset(r, d["secure"])
    return r


def _read(service: dict[str, Any], d: dict[str, Any], q: Any) -> dict[str, Any]:
    if q.get("error"):
        raise Stop(*(("cancelled", "It was cancelled there") if q["error"] == "access_denied" else ("refused", "It refused, and showed why on its own page")))
    if q.get("iss", service["issuer"]) != service["issuer"]:          # RFC 9207
        raise Stop("refused", "Its answer is from another service")
    was = _until.set(time.monotonic() + WHOLE)
    try:
        return _answer(service, d, q.get("code"))
    finally:
        _until.reset(was)


KEEP = ("service", "sub", "app", "secure")       # what goes along from one wait to the next, beside whose it is


def _sign_in(request: Request, d: dict[str, Any], service: dict[str, Any], q: Any) -> RedirectResponse:
    try:
        d["sub"] = _read(service, d, q)["sub"]
        with db.connect() as c, c.transaction():
            live, row = _whose(c, d)
            keep = {**{k: d[k] for k in KEEP}, "user": row["user_id"]}
            if row["totp"] if row["user_id"] else twofa.enabled():
                r = _to("/login?signin=code")
                _set(r, _remember(c, "code", {**keep, "tries": 0}), d["secure"])
                d["waits"] = True
            elif d["app"]:
                r = _to("/login?signin=app")
                _set(r, _question(c, keep, ""), d["secure"])
                d["waits"] = True
            else:
                r = _out(d, "in")
                token = _let_in(c, request, r, live, row)
                # The page takes it away itself, so it's no HttpOnly one. There's no way back from it to the session
                r.set_cookie(_arrival(d["secure"]), _mark(token), max_age=TTL, samesite="strict", secure=d["secure"], path="/")
            return r
    except Stop as e:
        if e.word in ("refused", "unknown"):
            activity.log("signin_failed", f"{service['name']}: {e.why}", request, who="", dedupe=600)
        raise


def _question(conn, keep: dict[str, Any], coded: str) -> str:
    return _remember(conn, "question", {**keep, "coded": coded, "id": secrets.token_urlsafe(16)})


def _no(word: str, status: int = 401) -> JSONResponse:
    return JSONResponse({"detail": SAID[word], "signin": word}, status_code=status)


@router.post("/api/signin/code", dependencies=[Depends(auth.one_try)])
def second_step(request: Request, body: dict = Body(...)):
    """The two-step code, after the service said who it is. Only in the browser that came back from there."""
    from . import setup
    typed, addr = str(body.get("code") or "").strip()[:100], _client(request)
    with db.connect() as c:
        try:
            with c.transaction():
                d, key = _waiting(c, request, "code")
                r = JSONResponse({"ok": True, "confirm": bool(d["app"])})
                live, row = _whose(c, d)
                d = _taken(c, key, "code")
                coded, wrong = (" and code", accounts.second_step(c, row["user_id"], typed)) if row["user_id"] else setup.owners_code(c, typed, request)
                if not wrong and d["app"]:
                    _set(r, _question(c, {**{k: d[k] for k in KEEP}, "user": row["user_id"]}, coded), d["secure"])
                elif not wrong:
                    _let_in(c, request, r, live, row, coded)
                    _unset(r, d["secure"])
                else:
                    d["tries"] += bool(typed)
                    if d["tries"] < TRIES:
                        _put(c, key, d)
        except Stop as e:
            return _no(e.word)
        if wrong:
            if typed:
                auth.failed(addr)
                activity.log("signin_failed", "wrong two-step code", request, conn=c, who=row["name"])
            return JSONResponse({"detail": wrong, "needs_code": True}, status_code=401)
    return r


@router.get("/api/signin/confirm")
def question(request: Request):
    """What the page asks before an app gets its code: "Let the app on this device sign in as Ann?" Only in the browser that
    came back from the service, and after the two-step code where it's on. It only reads: a page that's left open, or asks again
    and again, stands in nobody's way."""
    with db.connect() as c:
        try:
            d, _ = _waiting(c, request, "question")
            live, row = _whose(c, d, hold=False)
        except Stop as e:
            return _no(e.word)
        return {"id": d["id"], "name": row["shown"] if row["user_id"] else accounts.owner_profile(c)["name"] or "Owner", "service": live["name"]}


def _own_page(request: Request) -> bool:
    """Whether a page of Nasby's sends this, as the browser says it. Stricter than for the rest (api._cross_site): who says
    nothing is refused too. Over plain http only Origin is sent."""
    site, origin = request.headers.get("sec-fetch-site"), request.headers.get("origin")
    if site and site != "same-origin":
        return False
    return urlsplit(origin).netloc.lower() == (request.headers.get("host") or "").lower() if origin else bool(site)


@router.post("/api/signin/confirm")
def answer(request: Request, body: dict = Body(...)):
    """Yes or no to that: the address that takes the browser back to the app, with its code or without. `id` is the question's
    that was shown: another app may have begun in this browser since, and its question would be answered unseen."""
    if not _own_page(request):
        raise HTTPException(403, "Request blocked: it came from another website")
    if not isinstance(body.get("allow"), bool):
        raise HTTPException(400, "Say yes or no")
    with db.connect() as c:
        try:
            with c.transaction():
                d, key = _waiting(c, request, "question")
                if not hmac.compare_digest(str(body.get("id")).encode(errors="replace"), d["id"].encode()):
                    raise Stop("old")
                to = "error=cancelled"
                if body["allow"]:
                    _whose(c, d)
                _taken(c, key, "question")
                if body["allow"]:
                    to = f"code={_remember(c, 'app', {k: d[k] for k in (*KEEP, 'user', 'coded')}, APP_TTL)}"
        except Stop as e:
            return _no(e.word)
    r = JSONResponse({"app": f"{APP}?{to}"})
    _unset(r, d["secure"])
    return r


@router.post("/api/signin/app", dependencies=[Depends(auth.one_try)])
def from_app(request: Request, body: dict = Body(...)):
    """An app hands in its code, with the proof that it's the one that began: whoever caught the code can't use it."""
    proof, r = body.get("verifier"), JSONResponse({"ok": True})
    with db.connect() as c:
        d = _look(c, body.get("code"), "app")
        try:
            if not d or not isinstance(proof, str) or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", proof) or not hmac.compare_digest(_s256(proof), d["app"]):
                _take(c, body.get("code"), "app")            # who has the code without the proof has caught it: it's no use to anybody now
                raise Stop("old")
            with c.transaction():
                live, row = _whose(c, d)
                _taken(c, body.get("code"), "app")
                _let_in(c, request, r, live, row, d["coded"])
        except Stop as e:
            activity.log("signin_failed", "an app's code that wasn't good", request, conn=c, who="", dedupe=600)
            return _no(e.word)
    return r
