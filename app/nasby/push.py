"""Notifications in the browser (Web Push) and in the iPhone and iPad app (through a relay to Apple).

A device belongs to whoever registered it, "owner" or "user:<id>", and to the session it was registered with: it gets
nothing once that session has ended or the account may not be used, and no hook of its own is needed for that (devices()).
What's sent is encrypted for the device, so neither the push service, the relay nor Apple can read it. Endpoints, tokens
and keys never go into a reply, a log or an error."""
import base64
import json
import logging
import os
import re
import time
from typing import Any
from urllib.parse import urlsplit

import psycopg
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, Body, HTTPException, Request
from psycopg.types.json import Jsonb

from . import accounts, activity, auth, before, config, db

log = logging.getLogger("nasby.push")
router = APIRouter()

# The push services of the browser makers: a NAS posts to these and nowhere else, whatever an account says its browser is
HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "push.services.mozilla.com", "web.push.apple.com",
         "notify.windows.com")
MOST = 20                       # devices for each account; the oldest goes
BIGGEST = 2500                  # bytes of what's inside: the relay takes 3500 letters of base64, Apple 4 kB in all
TIMEOUT = 15
GONE = "It doesn't take notifications any more, so it was removed"


# ---------------------------------------------------------------- keys
def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", text):
        raise ValueError("not base64url")
    text = text.rstrip("=")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def new_vapid() -> str:
    """This NAS's own key pair for Web Push, as PEM (the public half is worked out from it)."""
    return ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


def keep_vapid(conn) -> None:
    """Makes the pair once. Several processes start at once: the first to write wins, and all read that one."""
    conn.execute("INSERT INTO settings (key, value) VALUES ('vapid_private', %s) ON CONFLICT DO NOTHING", (Jsonb(new_vapid()),))


def _vapid(conn) -> ec.EllipticCurvePrivateKey:
    row = conn.execute("SELECT value FROM settings WHERE key = 'vapid_private'").fetchone()
    if not row:
        keep_vapid(conn)
        row = conn.execute("SELECT value FROM settings WHERE key = 'vapid_private'").fetchone()
    key = serialization.load_pem_private_key(row["value"].encode(), None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    return key


# ---------------------------------------------------------------- where a NAS may post
def web_endpoint(url: object) -> str | None:
    """The endpoint as it's kept, if it's on one of the push services, else None. Strict on purpose: anything that two
    programs could read two ways (a backslash, a space, a user name, a port, a dot at the end) is refused."""
    if not isinstance(url, str) or len(url) > 2000 or "\\" in url or any(not "!" <= ch <= "~" for ch in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    netloc = parts.netloc.lower()
    if config.env("NASBY_TESTS") == "1" and parts.scheme == "http" and re.fullmatch(r"127\.0\.0\.1:\d{1,5}", netloc):
        pass                    # the tests' own push service
    elif parts.scheme != "https" or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", netloc) \
            or not any(netloc == h or netloc.endswith("." + h) for h in HOSTS):
        return None
    return parts._replace(netloc=netloc).geturl()


# ---------------------------------------------------------------- what's sent
def _message(title: str, body: str, path: str, event: str) -> bytes:
    """The JSON a device gets, short enough for every road to it."""
    title, path = title[:200], path if len(path.encode("utf-8", "replace")) <= 1000 else ""
    while True:
        raw = json.dumps({"title": title, "body": body, "path": path, "event": event}, ensure_ascii=False).encode("utf-8", "replace")
        if len(raw) <= BIGGEST or not body:
            return raw
        body = body[:max(0, len(body) - (len(raw) - BIGGEST) - 1)].rstrip() + "…" if len(body) > 1 else ""


def encrypt(payload: bytes, p256dh: str, auth_secret: str, sender: ec.EllipticCurvePrivateKey | None = None,
            salt: bytes | None = None) -> bytes:
    """RFC 8291, one record of aes128gcm: only the browser that has the other half of p256dh can read it."""
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    theirs = _unb64(p256dh)
    shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    mine = _point(sender)

    def derive(ikm: bytes, with_salt: bytes, info: bytes, n: int) -> bytes:
        return HKDF(hashes.SHA256(), n, with_salt, info).derive(ikm)

    ikm = derive(shared, _unb64(auth_secret), b"WebPush: info\0" + theirs + mine, 32)
    cek = derive(ikm, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = derive(ikm, salt, b"Content-Encoding: nonce\0", 12)
    return salt + (4096).to_bytes(4, "big") + bytes([len(mine)]) + mine + AESGCM(cek).encrypt(nonce, payload + b"\x02", None)


def _vapid_header(conn, endpoint: str) -> str:
    """RFC 8292: says which NAS sends, signed with its own key, for this push service only."""
    key = _vapid(conn)
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600,
              "sub": "https://nasby.app"}       # never a person's address: the push service would get it
    head = _b64(b'{"typ":"JWT","alg":"ES256"}') + "." + _b64(json.dumps(claims, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(head.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={head}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={_b64(_point(key))}"


def _post(url: str, **kw: Any) -> tuple[int, bytes]:
    """A post that doesn't follow a redirect (it could lead anywhere), waits so long and reads so much."""
    with requests.post(url, timeout=TIMEOUT, allow_redirects=False, stream=True, **kw) as r:
        return r.status_code, r.raw.read(2000, decode_content=True) or b""


def webpush(conn, device: dict[str, Any], payload: bytes, high: bool) -> str:
    """"" when the push service took it, GONE when the browser doesn't want any more, else why not."""
    url = web_endpoint(device["endpoint"])      # again: what's in the database isn't taken on trust
    if not url:
        return "Its address isn't one of a push service"
    try:
        status, _ = _post(url, data=encrypt(payload, device["p256dh"], device["auth"]), headers={
            "Authorization": _vapid_header(conn, url), "TTL": "86400", "Urgency": "high" if high else "normal",
            "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream"})
    except requests.RequestException as e:          # its text has the address in it
        return f"Couldn't reach the push service ({type(e).__name__})"
    if status in (404, 410):
        return GONE
    return "" if 200 <= status < 300 else f"The push service said no ({status})"


def seal(payload: bytes, key: str) -> str:
    """For the app: AES-256-GCM with the key it made, as base64 of nonce, ciphertext and tag."""
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(base64.b64decode(key)).encrypt(nonce, payload, None)).decode()


def relay(device: dict[str, Any], payload: bytes, high: bool) -> str:
    """The same as webpush(), through the relay that holds the app's key for Apple."""
    if not config.PUSH_RELAY:
        return "App notifications are turned off on this NAS"
    data = seal(payload, device["key"])
    try:
        status, said = _post(f"{config.PUSH_RELAY}/v1/send",
                             json={"token": device["endpoint"], "env": device["env"], "data": data, "high": high})
    except (requests.RequestException, ValueError) as e:
        return f"Couldn't reach the relay ({type(e).__name__})"
    try:
        answer = json.loads(said)
    except ValueError:
        answer = None
    if status == 200 and isinstance(answer, dict):
        if answer.get("gone"):
            return GONE
        if answer.get("ok"):
            return ""
    if status >= 400:
        if isinstance(answer, dict) and isinstance(answer.get("error"), str):
            said = answer["error"].encode()         # its sentence, not the brackets and quotes around it
        why = said.decode("utf-8", "replace").replace(device["endpoint"], "…").replace(data, "…")
        return f"The relay said no ({status}): {why[:120]}"
    return f"The relay didn't answer as it should ({status})"


# ---------------------------------------------------------------- whose devices, and which of them may hear anything
_LIVE = """FROM push_devices d JOIN sessions s ON s.token_hash = d.session
           WHERE d.who = %s AND s.expires_at > now() AND d.who = CASE WHEN s.user_id IS NULL THEN 'owner' ELSE 'user:' || s.user_id END"""


def devices(conn, who: str) -> list[dict[str, Any]]:
    """Those that get notifications now: their session is alive, their account may be used (accounts.by_key), and for the
    app there is a relay to send through."""
    rows = conn.execute(f"SELECT d.* {_LIVE} ORDER BY d.id", (who,)).fetchall()
    if not rows or accounts.by_key(conn, who) is None:
        return []
    return [r for r in rows if r["kind"] == "web" or config.PUSH_RELAY]


def to(conn, who: str, title: str, body: str, path: str, event: str, priority: str = "default") -> list[tuple[str, str]]:
    """Sends to every device of `who`. Hands back (name, why it didn't get it or "") for each. Never raises for one."""
    payload, out = _message(title, body, path, event), []
    for d in devices(conn, who):
        same = (d["id"], d["session"], d["endpoint"])       # only this row: it may be registered anew meanwhile
        # the ones before it took their time: signed out, turned off or handed on since, it hears nothing
        if not conn.execute(f"SELECT 1 {_LIVE} AND d.id = %s AND d.session = %s AND d.endpoint = %s", (who, *same)).fetchone() \
                or accounts.by_key(conn, who) is None:
            continue
        try:
            why = (webpush(conn, d, payload, priority == "high") if d["kind"] == "web" else relay(d, payload, priority == "high"))
        except Exception as e:                      # its text may have the address or the key in it
            why = f"Couldn't make the message for it ({type(e).__name__})"
        name = d["name"] or "a device"
        if why == GONE:
            conn.execute("DELETE FROM push_devices WHERE id = %s AND session = %s AND endpoint = %s", same)
        elif why:
            conn.execute("UPDATE push_devices SET last_error = %s WHERE id = %s AND session = %s AND endpoint = %s", (why[:200], *same))
        else:
            conn.execute("UPDATE push_devices SET last_ok = now(), last_error = NULL WHERE id = %s AND session = %s AND endpoint = %s", same)
        if why:
            log.warning("notification not sent to device %s (%s): %s", d["id"], d["kind"], why)
        out.append((name, why))
    return out


# ---------------------------------------------------------------- an account's own devices
def device_name(ua: str) -> str:
    """"iPad" for the app, "Safari on Mac" for a browser."""
    if re.search(rf"(?:^|\s)(?:Nasby-iOS|{before.USER_AGENT})/", ua):
        return "iPad" if "(iPad)" in ua else "iPhone"
    return activity.agent(ua)[:80]


def mine(conn, who: str, session: str) -> list[dict[str, Any]]:
    rows = conn.execute(f"SELECT d.id, d.kind, d.name, d.created_at, d.last_ok, d.last_error, d.session = %s AS here {_LIVE} "
                        "ORDER BY d.created_at DESC, d.id DESC", (session, who)).fetchall()
    return [dict(r) for r in rows]


def _no(why: str) -> HTTPException:
    return HTTPException(400, why)


def register(conn, who: str, session: str, ua: str, body: dict[str, Any]) -> int:
    kind = body.get("kind")
    p256dh = auth_secret = key = env = None
    if kind == "web":
        endpoint = web_endpoint(body.get("endpoint"))
        if not endpoint:
            raise _no("That isn't the address of a push service Nasby knows, so it can't send notifications there.")
        p256dh, auth_secret = str(body.get("p256dh") or ""), str(body.get("auth") or "")
        try:
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(p256dh))
            if len(_unb64(p256dh)) != 65 or len(_unb64(auth_secret)) != 16:
                raise ValueError("length")
        except ValueError:
            raise _no("The browser's keys aren't complete. Turn notifications off and on again.") from None
    elif kind == "apns":
        endpoint = str(body.get("token") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64,200}", endpoint):
            raise _no("That isn't a token Apple gave this app.")
        key, env = str(body.get("key") or ""), str(body.get("env") or "")
        try:
            if len(base64.b64decode(key, validate=True)) != 32:
                raise ValueError("length")
        except ValueError:
            raise _no("The app's key has the wrong length.") from None
        if env not in ("production", "sandbox"):
            raise _no("The app didn't say which of Apple's services it uses.")
    else:
        raise _no("Nasby doesn't know that kind of device.")
    signed_in = "Sign in again to get notifications on this device."
    r = conn.execute("SELECT CASE WHEN user_id IS NULL THEN 'owner' ELSE 'user:' || user_id END AS who FROM sessions "
                     "WHERE token_hash = %s AND expires_at > now()", (session,)).fetchone()
    if not r or r["who"] != who:
        raise _no(signed_in)
    try:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(770232, hashtext(%s))", (who,))       # the 20 are counted one at a time
            # one that's there already changes hands: a browser handed to another account mustn't keep the old one's alerts
            new = conn.execute(
                """INSERT INTO push_devices (who, kind, name, endpoint, p256dh, auth, key, env, session)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (endpoint) DO UPDATE SET who = EXCLUDED.who, kind = EXCLUDED.kind, name = EXCLUDED.name,
                       p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth, key = EXCLUDED.key, env = EXCLUDED.env,
                       session = EXCLUDED.session, created_at = now(), last_ok = NULL, last_error = NULL
                   RETURNING id""",
                (who, kind, device_name(ua)[:80], endpoint, p256dh, auth_secret, key, env, session)).fetchone()["id"]
            conn.execute("""DELETE FROM push_devices WHERE who = %s AND id <> %s AND id NOT IN
                            (SELECT id FROM push_devices WHERE who = %s AND id <> %s ORDER BY created_at DESC, id DESC LIMIT %s)""",
                         (who, new, who, new, MOST - 1))
    except psycopg.errors.ForeignKeyViolation:          # signed out just now
        raise _no(signed_in) from None
    return new


def remove(conn, who: str, did: int) -> None:
    """Another account's is answered like one that isn't there."""
    if not (0 < did < 2 ** 62 and conn.execute("DELETE FROM push_devices WHERE id = %s AND who = %s RETURNING id", (did, who)).fetchone()):
        raise HTTPException(404, "not found")


# ---------------------------------------------------------------- routes
def _me() -> str:
    u = accounts.current()
    return "owner" if u["id"] is None else f"user:{u['id']}"


@router.get("/api/push")
def state(request: Request):
    with db.connect() as c:
        return {"key": _b64(_point(_vapid(c))), "relay": bool(config.PUSH_RELAY),
                "devices": mine(c, _me(), auth._digest(auth.token(request)))}


@router.post("/api/push")
def add(request: Request, body: dict = Body(...)):
    with db.connect() as c:
        return {"id": register(c, _me(), auth._digest(auth.token(request)), request.headers.get("user-agent", ""), body)}


@router.delete("/api/push/{did}")
def delete(did: int):
    with db.connect() as c:
        remove(c, _me(), did)
    return {"ok": True}


@router.post("/api/push/test")
def test():
    with db.connect() as c:
        config.invalidate()
        config.refresh(c)                   # use what was just saved
        who = _me()
        went = to(c, who, "Nasby test", "Notifications are working on this device.", "", "test")
        off = not config.PUSH_RELAY and c.execute("SELECT 1 FROM push_devices WHERE who = %s AND kind = 'apns'", (who,)).fetchone()
    said = []
    if got := [n for n, why in went if not why]:
        said.append(f"Sent to {', '.join(got)}.")
    said += [f"Not sent to {n}: {why.rstrip('.')}." for n, why in went if why]
    if off:
        said.append("App notifications are turned off on this NAS.")
    return {"ok": bool(got), "message": " ".join(said) or "No device of yours gets notifications yet."}
