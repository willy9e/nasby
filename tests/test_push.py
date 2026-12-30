"""Notifications in the browser and the app (push.py): what goes on the wire, who may register what, when a device
stops hearing anything, and that nobody hears what isn't theirs."""
import base64
import json
import logging
import os
import threading
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from conftest import HOOKS, TEST_PASSWORD, client, reset_db
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PW = "Probe-Horse-77-Long"
FAKE = "http://127.0.0.1:8777"
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15"
AUTH_SECRET = b"0123456789abcdef"
APP_KEY = base64.b64encode(bytes(range(32))).decode()


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def private(text):
    return ec.derive_private_key(int.from_bytes(unb64(text), "big"), ec.SECP256R1())


BROWSER = ec.generate_private_key(ec.SECP256R1())          # the browser's half: what's sent can be read here, as it can there


def web(name):
    return {"kind": "web", "endpoint": f"{FAKE}/push/{name}", "p256dh": b64(point(BROWSER)), "auth": b64(AUTH_SECRET)}


def app(token="ab" * 32, **k):
    return {"kind": "apns", "token": token, "key": APP_KEY, "env": "sandbox", **k}


def read(body):
    """What a browser does with what it's sent (RFC 8291)."""
    salt, mine, sealed = body[:16], body[21:21 + body[20]], body[21 + body[20]:]
    shared = BROWSER.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), mine))
    ikm = HKDF(hashes.SHA256(), 32, AUTH_SECRET, b"WebPush: info\0" + point(BROWSER) + mine).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(ikm)
    plain = AESGCM(cek).decrypt(nonce, sealed, None)
    assert plain.endswith(b"\x02")
    return json.loads(plain[:-1])


def heard(name=None):
    """What arrived at the push service, for one device or all: (device, message)."""
    return [(p.rsplit("/", 1)[1], read(raw)) for p, _, raw in HOOKS if p.startswith("/push/") and (name is None or p == f"/push/{name}")]


class Now(threading.Thread):
    """A thread that's done when it has been started, so a test can look at once."""
    def start(self):
        self.run()


@pytest.fixture
def nas(monkeypatch, tmp_path):
    from nasby import config, db, uploads
    reset_db()
    monkeypatch.setenv("NASBY_TESTS", "1")
    for k, v in {"NOTIFY_PROVIDER": "off", "NTFY_URL": "", "PUSHOVER_TOKEN": "", "NOTIFY_EMAIL": "", "NASBY_URL": "", "PUSH_RELAY": FAKE,
                 "NOTIFY_EVENTS": ["due", "backup", "disk", "review", "update", "signin"], "NOTIFY_DIGEST_HOUR": 8}.items():
        monkeypatch.setattr(config, k, v)
    owner = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(uploads, "threading", SimpleNamespace(Thread=Now))
    HOOKS.clear()
    c = db.connect()
    yield type("Nas", (), {"owner": owner, "c": c, "path": tmp_path})
    c.close()


def account(nas, name, level="editor", folders=(), ua=MAC):
    """Makes an account and signs it in: (its client, "user:<id>")."""
    r = nas.owner.post("/api/accounts", json={"name": name, "password": PW, "level": level, "folders": list(folders), "everything": not folders})
    assert r.status_code == 200, r.text
    return sign_in(name, ua), f"user:{r.json()['id']}"


def sign_in(name, ua=MAC):
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    cl = TestClient(api.app, headers={"User-Agent": ua})
    assert cl.post("/api/login", json={"name": name, "password": PW}).status_code == 200
    return cl


def add(cl, body):
    r = cl.post("/api/push", json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def devices(cl):
    return cl.get("/api/push").json()["devices"]


def send(nas, who, title="Hello"):
    from nasby import push
    return push.to(nas.c, who, title, "body", "#/status", "test")


# ---------------------------------------------------------------- what goes on the wire
def test_web_push_is_the_worked_example_of_rfc_8291():
    from nasby import push
    body = push.encrypt(b"When I grow up, I want to be a watermelon",
                        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                        "BTBZMqHH6r4Tts7J_aSIgg", sender=private("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), salt=unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert b64(body) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A"
                         "_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_the_browser_gets_the_message_signed_by_this_nas(nas):
    add(nas.owner, web("one"))
    assert [why for _, why in send(nas, "owner")] == [""]
    path, headers, raw = HOOKS[0]
    assert read(raw) == {"title": "Hello", "body": "body", "path": "#/status", "event": "test"}
    assert headers["TTL"] == "86400" and headers["Urgency"] == "normal" and headers["Content-Encoding"] == "aes128gcm"
    t, k = (x.split("=", 1)[1] for x in headers["Authorization"].removeprefix("vapid ").split(", "))
    head, claims, sig = t.split(".")
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(k))
    r, s = int.from_bytes(unb64(sig)[:32], "big"), int.from_bytes(unb64(sig)[32:], "big")
    pub.verify(encode_dss_signature(r, s), f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))       # raises when it isn't
    said = json.loads(unb64(claims))
    assert said["aud"] == FAKE and said["sub"] == "https://nasby.app" and said["exp"] > datetime.now().timestamp()
    assert k == nas.owner.get("/api/push").json()["key"]
    assert devices(nas.owner)[0]["last_ok"]


def test_the_relay_is_posted_what_the_app_alone_can_read(nas):
    from nasby import push
    add(nas.owner, app())
    assert [why for _, why in push.to(nas.c, "owner", "Disk", "Full", "#/status", "disk", "high")] == [""]
    [(path, _, raw)] = HOOKS
    said = json.loads(raw)
    assert path == "/v1/send" and sorted(said) == ["data", "env", "high", "token"]
    assert said["token"] == "ab" * 32 and said["env"] == "sandbox" and said["high"] is True
    box = base64.b64decode(said["data"])
    plain = AESGCM(base64.b64decode(APP_KEY)).decrypt(box[:12], box[12:], None)
    assert json.loads(plain) == {"title": "Disk", "body": "Full", "path": "#/status", "event": "disk"}
    assert b"Full" not in raw


def test_a_long_message_still_fits_the_relay(nas):
    from nasby import push
    add(nas.owner, app())
    push.to(nas.c, "owner", "é" * 900, "é" * 9000, "#/search?q=" + "x" * 3000, "watch")
    said = json.loads(HOOKS[0][2])
    assert len(said["data"]) <= 3500


def test_what_the_push_service_and_the_relay_answer(nas):
    add(nas.owner, web("gone"))
    add(nas.owner, web("fail"))
    add(nas.owner, web("redirect"))
    went = send(nas, "owner")
    assert [p for p, _, _ in HOOKS] == ["/push/gone", "/push/fail", "/push/redirect"]      # no redirect is followed
    assert ["removed" in went[0][1], "500" in went[1][1], "302" in went[2][1]] == [True, True, True]
    left = devices(nas.owner)
    assert len(left) == 2 and all(d["last_error"] and "127.0.0.1" not in d["last_error"] for d in left)


@pytest.mark.parametrize("road, gone, why", [("/gone", True, "removed"), ("/fail", False, "502"), ("/redirect", False, "302")])
def test_the_relay_answers(nas, monkeypatch, road, gone, why):
    from nasby import config
    add(nas.owner, app())
    monkeypatch.setattr(config, "PUSH_RELAY", FAKE + road)
    [(_, said)] = send(nas, "owner")
    assert why in said and "ab" * 32 not in said
    assert len(devices(nas.owner)) == (0 if gone else 1) and len(HOOKS) == 1


def test_an_address_that_cant_be_reached_is_not_written_down(nas, caplog):
    body = web("x") | {"endpoint": "http://127.0.0.1:1/push/very-private-address"}
    add(nas.owner, body)
    with caplog.at_level(logging.DEBUG):
        [(_, why)] = send(nas, "owner")
    assert "reach" in why and "very-private-address" not in why + devices(nas.owner)[0]["last_error"]
    assert not [r for r in caplog.records if r.name.startswith("nasby") and "very-private-address" in r.getMessage()]


# ---------------------------------------------------------------- what can be registered
BAD = ["http://fcm.googleapis.com/x", "https://example.com/x", "https://evil-fcm.googleapis.com/x", "https://fcm.googleapis.com.evil.com/x",
       "https://fcm.googleapis.com:443/x", "https://me@fcm.googleapis.com/x", "https://fcm.googleapis.com./x", "https://evil.com\\@fcm.googleapis.com/x",
       "https://evil.com#@fcm.googleapis.com", "https://evil.com?@fcm.googleapis.com", " https://fcm.googleapis.com/x", "https://fcm.googleapis.com/x y",
       "https://fcm.googleapis.com\t.evil.com/x", "https://127.0.0.1/x", "https://[::1]/x", "https://[fcm.googleapis.com/x", "//fcm.googleapis.com/x",
       "https://fcm%2egoogleapis.com/x", "", None, 5]


def test_only_a_push_services_address_is_taken(nas, monkeypatch):
    from nasby import push
    for bad in BAD:
        r = nas.owner.post("/api/push", json=web("x") | {"endpoint": bad})
        assert r.status_code == 400 and r.json()["detail"].endswith("."), bad
    assert push.web_endpoint("https://FCM.googleapis.com/fcm/send/AbC") == "https://fcm.googleapis.com/fcm/send/AbC"
    for good in ("https://updates.push.services.mozilla.com/wpush/v2/a", "https://web.push.apple.com/a", "https://db5p.notify.windows.com/w/?token=a"):
        assert push.web_endpoint(good) == good
    monkeypatch.delenv("NASBY_TESTS")                       # the tests' own address is for the tests
    assert push.web_endpoint(f"{FAKE}/push/one") is None


def test_the_address_is_looked_at_again_when_sending(nas):
    add(nas.owner, web("one"))
    nas.c.execute("UPDATE push_devices SET endpoint = 'https://fcm.googleapis.com.evil.example/x'")
    [(_, why)] = send(nas, "owner")
    assert "push service" in why and not HOOKS


def test_half_a_device_is_refused(nas):
    for body in ({}, {"kind": "fax"}, web("x") | {"p256dh": b64(b"short")}, web("x") | {"p256dh": b64(b"\x04" + bytes(64))},
                 web("x") | {"auth": b64(b"short")}, app(token="zz" * 32), app(token="ab"), app(key=base64.b64encode(b"short").decode()),
                 app(key="!!"), app(env="test")):
        assert nas.owner.post("/api/push", json=body).status_code == 400, body
    assert devices(nas.owner) == []


def test_a_session_that_has_gone_is_told_so(nas):
    from fastapi import HTTPException
    from nasby import push
    with pytest.raises(HTTPException) as e:
        push.register(nas.c, "owner", "no-such-session", MAC, web("x"))
    assert e.value.status_code == 400 and "Sign in" in e.value.detail


def test_names_come_from_the_browser_or_app(nas):
    from nasby import push
    assert push.device_name("Nasby-iOS/0.30 (iPad)") == "iPad" and push.device_name("Nasby-iOS/0.30") == "iPhone"
    assert push.device_name(MAC) == "Safari on Mac"


def test_an_account_sees_and_removes_only_its_own(nas):
    bob, _ = account(nas, "Bob", "viewer", ["Shared"])
    mine, theirs = add(nas.owner, web("owner")), add(bob, web("bob"))
    assert [d["id"] for d in devices(bob)] == [theirs] and devices(bob)[0]["here"]
    assert not devices(sign_in("Bob"))[0]["here"]
    assert [d["id"] for d in devices(nas.owner)] == [mine]
    for cl, did in ((bob, mine), (nas.owner, theirs)):
        r, none = cl.delete(f"/api/push/{did}"), cl.delete("/api/push/999999")
        assert (r.status_code, r.json()) == (none.status_code, none.json()) == (404, {"detail": "not found"})
    assert bob.delete(f"/api/push/{2 ** 70}").status_code == 404
    assert bob.delete(f"/api/push/{theirs}").json() == {"ok": True} and devices(bob) == []


def test_a_browser_handed_on_changes_hands(nas):
    bob, who = account(nas, "Bob")
    add(nas.owner, web("shared"))
    add(bob, web("shared"))
    assert devices(nas.owner) == [] and len(devices(bob)) == 1
    assert send(nas, "owner") == [] and len(send(nas, who)) == 1


def test_at_most_twenty_and_the_oldest_goes(nas):
    first = add(nas.owner, web("d0"))
    for i in range(1, 22):
        add(nas.owner, web(f"d{i}"))
    ids = [d["id"] for d in devices(nas.owner)]
    assert len(ids) == 20 and first not in ids


def test_both_writes_are_in_the_activity_log(nas):
    did = add(nas.owner, web("x"))
    nas.owner.delete(f"/api/push/{did}")
    said = [r["detail"] for r in nas.c.execute("SELECT detail FROM activity").fetchall()]
    assert "Turned on notifications on a device" in said and "Removed a device from notifications" in said


def test_the_test_button(nas):
    assert nas.owner.post("/api/push/test").json() == {"ok": False, "message": "No device of yours gets notifications yet."}
    add(nas.owner, web("one"))
    add(nas.owner, web("fail"))
    r = nas.owner.post("/api/push/test").json()
    assert r["ok"] and r["message"].startswith("Sent to ") and "Not sent to " in r["message"]
    assert heard("one")[0][1]["title"] == "Nasby test"


def test_no_relay_means_nothing_to_the_app(nas, monkeypatch):
    from nasby import config, notify
    add(nas.owner, app())
    assert nas.owner.get("/api/push").json()["relay"] is True
    monkeypatch.setattr(config, "PUSH_RELAY", "")
    assert nas.owner.get("/api/push").json()["relay"] is False and len(devices(nas.owner)) == 1
    assert send(nas, "owner") == [] and not notify.enabled() and not HOOKS


def test_the_relay_is_a_setting(nas):
    assert nas.owner.put("/api/settings", json={"push_relay": "http://relay..example"}).status_code == 400
    r = nas.owner.put("/api/settings", json={"push_relay": "relay.example.com/"})
    assert r.json()["values"]["push_relay"] == "https://relay.example.com"
    assert nas.owner.put("/api/settings", json={"push_relay": ""}).json()["values"]["push_relay"] == ""
    assert nas.owner.get("/api/config").json()["push"] is True


def test_a_saved_blank_relay_stays_blank(nas, monkeypatch):
    from nasby import config, notify
    add(nas.owner, app())
    assert nas.owner.put("/api/settings", json={"push_relay": ""}).status_code == 200
    # as at a restart: the default is what stands until the table is read again
    monkeypatch.setattr(config, "PUSH_RELAY", "https://push.nasby.app")
    config.invalidate()
    config.refresh(nas.c, max_age=0)
    assert config.PUSH_RELAY == "" and nas.owner.get("/api/push").json()["relay"] is False
    assert send(nas, "owner") == [] and not notify.enabled() and not HOOKS


def test_only_the_owner_sets_the_relay(nas):
    from nasby import config
    admin, _ = account(nas, "Al", "admin")
    was = config.PUSH_RELAY
    r = admin.put("/api/settings", json={"push_relay": ""})
    assert r.status_code == 403 and "relay" in r.json()["detail"] and config.PUSH_RELAY == was
    assert admin.put("/api/settings", json={"push_relay": was, "notify_digest_hour": 9}).status_code == 200      # sent along, unchanged


# ---------------------------------------------------------------- the secrets
def test_keys_and_addresses_are_in_no_reply_file_or_report(nas):
    bob, _ = account(nas, "Bob")
    add(bob, web("secret-address"))
    add(nas.owner, app(token="cd" * 32))
    nas.c.execute("UPDATE push_devices SET last_error = 'no'")
    pem = nas.c.execute("SELECT value FROM settings WHERE key = 'vapid_private'").fetchone()["value"]
    assert "PRIVATE KEY" in pem
    told = [nas.owner.get("/api/settings").text, nas.owner.get("/api/push").text, bob.get("/api/push").text, nas.owner.get("/api/diagnostics").text,
            nas.owner.get("/api/activity").text]
    for phrase in ("", "a long passphrase here"):
        r = nas.owner.post("/api/config-backup/export", json={"password": TEST_PASSWORD, "passphrase": phrase})
        assert r.status_code == 200, r.text
        told.append(r.text)
    from nasby import configbackup
    told.append(json.dumps(configbackup.gather(nas.c), default=str))
    for text in told:
        for secret in ("PRIVATE KEY", "vapid_private", "secret-address", "cd" * 32, APP_KEY, b64(AUTH_SECRET)):
            assert secret not in text


def test_all_processes_end_with_the_same_pair(nas):
    from nasby import db
    nas.c.execute("DELETE FROM settings WHERE key = 'vapid_private'")
    started = [threading.Thread(target=db.init) for _ in range(4)]
    for t in started:
        t.start()
    for t in started:
        t.join()
    first = nas.c.execute("SELECT value FROM settings WHERE key = 'vapid_private'").fetchone()["value"]
    db.init()
    assert nas.c.execute("SELECT value FROM settings WHERE key = 'vapid_private'").fetchone()["value"] == first


# ---------------------------------------------------------------- when a device stops hearing anything
def _sql(nas, sql):
    nas.c.execute(sql)


ENDINGS = {
    "sign out": lambda nas, bob, uid: bob.post("/api/logout"),
    "sign out the other browsers": lambda nas, bob, uid: sign_in("Bob").post("/api/me/sessions/others/end"),
    "signed out everywhere": lambda nas, bob, uid: nas.owner.post(f"/api/accounts/{uid}/signout"),
    "another level": lambda nas, bob, uid: nas.owner.put(f"/api/accounts/{uid}", json={"level": "viewer"}),
    "account removed": lambda nas, bob, uid: nas.owner.delete(f"/api/accounts/{uid}"),
    "turned off": lambda nas, bob, uid: nas.owner.put(f"/api/accounts/{uid}", json={"disabled": True}),
    "turned off behind its back": lambda nas, bob, uid: _sql(nas, "UPDATE users SET turned_off = true, disabled = true"),
    "past its last day": lambda nas, bob, uid: _sql(nas, f"UPDATE users SET ends_on = '{date.today() - timedelta(days=1)}'"),
    "session expired": lambda nas, bob, uid: _sql(nas, "UPDATE sessions SET expires_at = now() - interval '1 second'"),
}


@pytest.mark.parametrize("way", ENDINGS)
def test_a_device_goes_with_its_session_and_account(nas, way):
    bob, who = account(nas, "Bob")
    add(bob, web("bob"))
    assert len(send(nas, who)) == 1
    HOOKS.clear()
    r = ENDINGS[way](nas, bob, int(who.split(":")[1]))
    assert r is None or r.status_code == 200, r.text
    assert send(nas, who) == [] and not HOOKS


# ---------------------------------------------------------------- who hears what
def test_the_owners_device_is_a_place_for_every_alert(nas, monkeypatch):
    from nasby import db, notify
    monkeypatch.setattr(notify.analytics, "forecast", lambda c: {"days_left": None})
    db.set_state(nas.c, "update_latest", "99.0.0")
    assert notify.run(nas.c) == 0 and not notify.enabled()                  # nothing at all
    add(nas.owner, web("owner"))
    assert notify.enabled() and [ch[0] for ch in notify.channels()] == ["push"]
    assert notify.run(nas.c, datetime(2027, 1, 5, 12)) >= 1
    assert "Nasby 99.0.0 is available" in [m["title"] for _, m in heard("owner")]
    r = nas.owner.post("/api/notify/test").json()
    assert r["ok"] and heard("owner")[-1][1]["title"] == "Nasby test"


def test_system_check_tries_the_devices(nas):
    from nasby import selfcheck
    add(nas.owner, web("owner"))
    r = selfcheck.alerts()
    assert r["state"] == "ok" and "link back" not in r["said"] and heard("owner")[0][1]["title"] == "Nasby test"


def test_an_alert_no_device_takes_is_kept(nas):
    from nasby import notify
    add(nas.owner, web("fail"))
    assert notify.tell("Backup failed", "It didn't.", "#/status", "backup")
    assert "notify_late" in [r["key"] for r in nas.c.execute("SELECT key FROM state").fetchall()]


def test_nobody_else_gets_the_owners_alerts(nas, monkeypatch):
    from nasby import db, notify
    monkeypatch.setattr(notify.analytics, "forecast", lambda c: {"days_left": None})
    for name, level, folders in (("Ed", "editor", ()), ("Lim", "viewer", ("Shared",)), ("Ada", "admin", ())):
        cl, _ = account(nas, name, level, folders)
        add(cl, web(name.lower()))
    add(nas.owner, web("owner"))
    notify.run(nas.c, datetime(2027, 1, 5, 7))              # sign-ins up to here are old news
    HOOKS.clear()
    db.set_state(nas.c, "update_latest", "99.0.0")
    nas.c.execute("INSERT INTO saved_searches (name, params, watch, watch_last_id) VALUES ('Bills', '{}', true, 0)")
    nas.c.execute("INSERT INTO items (path, name, status, expires) VALUES ('Vault/will.pdf', 'will.pdf', 'done', current_date + 3)")
    notify.run(nas.c, datetime.now().replace(hour=8))
    notify.tell("A backup didn't restore", "See Status.", "#/status", "backup")
    notify.tell("A file changed by itself", "Vault/will.pdf", "#/browse/Vault", "integrity")
    titles = [m["title"] for _, m in heard("owner")]
    assert {"Nasby daily summary", "A backup didn't restore", "A file changed by itself", "Nasby 99.0.0 is available"} <= set(titles)
    assert any("Bills" in t for t in titles)
    assert {d for d, _ in heard()} == {"owner"}


def test_an_account_hears_of_sign_ins_to_its_own(nas):
    from nasby import auth, notify
    from fastapi.testclient import TestClient
    from nasby import api
    bob, _ = account(nas, "Bob")
    cat, _ = account(nas, "Cat")
    add(bob, web("bob"))
    add(cat, web("cat"))
    assert notify.run(nas.c) == 0                       # from now on; the owner has set up nothing
    sign_in("Bob", "curl/8.0")
    notify.run(nas.c)
    [(who, said)] = heard()
    assert who == "bob" and said["title"] == "New sign-in to your account from curl" and said["path"] == "#/settings/security"
    notify.run(nas.c)
    sign_in("Bob", "curl/8.0")                          # seen before
    notify.run(nas.c)
    assert len(heard()) == 1
    auth.reset_limits()
    anyone = TestClient(api.app)
    for _ in range(3):
        assert anyone.post("/api/login", json={"name": "cat", "password": "nope"}).status_code == 401
    notify.run(nas.c)
    notify.run(nas.c)
    assert [(w, m["title"]) for w, m in heard()][1:] == [("cat", "3 wrong passwords were tried on your account")]
    auth.reset_limits()


def test_an_account_cant_test_a_guess_at_a_locked_folders_name(nas):
    from nasby import db, notify, uploads
    lim, who = account(nas, "Lim", "editor", ["Shared"])
    add(lim, web("lim"))
    db.set_state(nas.c, "locked_folders", json.dumps(["Vault"]))
    notify.run(nas.c)
    sign_in("Lim", "Vault")                             # what a program calls itself ends up in the alert
    notify.run(nas.c)
    assert heard("lim")[0][1]["title"] == "New sign-in to your account from Vault"
    uploads._tell(nas.c, _link(nas, who, "Shared/Vault") | {"title": "Vault"}, "Vault")      # another folder, their own words
    said = heard("lim")[-1][1]
    assert said["body"] == "Vault is sending files through “Vault”. They're in Shared/Vault." and said["path"] == "#/browse/Shared/Vault"


def test_the_owner_hears_first_and_neither_round_stops_the_other(nas, monkeypatch):
    from nasby import db, notify
    monkeypatch.setattr(notify.analytics, "forecast", lambda c: {"days_left": None})
    bob, _ = account(nas, "Bob")
    add(bob, web("bob"))
    add(nas.owner, web("owner"))
    notify.run(nas.c, datetime(2027, 1, 5, 12))
    HOOKS.clear()
    db.set_state(nas.c, "update_latest", "99.0.0")
    sign_in("Bob", "curl/8.0")
    notify.run(nas.c, datetime(2027, 1, 5, 12))
    order = [d for d, _ in heard()]
    assert order[0] == "owner" and order[-1] == "bob" and order.count("bob") == 1
    HOOKS.clear()

    def broken(*a):
        raise RuntimeError("no")
    with monkeypatch.context() as m:
        m.setattr(notify, "alerts", broken)
        sign_in("Bob", "Firefox/1")
        with pytest.raises(RuntimeError):
            notify.run(nas.c, datetime(2027, 1, 5, 12))
    assert [d for d, _ in heard()] == ["bob"]
    HOOKS.clear()
    monkeypatch.setattr(notify, "account_signins", broken)
    db.set_state(nas.c, "update_latest", "99.1.0")
    assert notify.run(nas.c, datetime(2027, 1, 5, 12)) >= 1 and "owner" in [d for d, _ in heard()]


def test_a_new_account_with_a_removed_ones_name_has_no_history(nas):
    from nasby import notify
    _, who = account(nas, "Bob")
    sign_in("Bob", "curl/8.0")
    assert nas.owner.delete(f"/api/accounts/{who.split(':')[1]}").status_code == 200
    bob, _ = account(nas, "Bob")
    add(bob, web("bob"))
    notify.run(nas.c)
    sign_in("Bob", "curl/8.0")                          # the old Bob used it; this one never has
    notify.run(nas.c)
    assert [m["title"] for _, m in heard("bob")] == ["New sign-in to your account from curl"]


def test_nor_is_it_told_of_the_old_ones_sign_ins(nas):
    from nasby import notify
    notify.run(nas.c)
    _, who = account(nas, "Bob")
    sign_in("Bob", "curl/8.0")
    assert nas.owner.delete(f"/api/accounts/{who.split(':')[1]}").status_code == 200
    bob, _ = account(nas, "Bob")
    add(bob, web("bob"))
    notify.run(nas.c)
    assert "curl" not in json.dumps([m for _, m in heard("bob")])


@pytest.mark.parametrize("meanwhile", ["DELETE FROM sessions WHERE token_hash = %s", "UPDATE users SET turned_off = true, disabled = true WHERE %s <> ''",
                                       "UPDATE push_devices SET session = (SELECT token_hash FROM sessions WHERE user_id IS NULL LIMIT 1), who = 'owner' "
                                       "WHERE session = %s"])
def test_a_device_that_loses_its_session_while_others_are_sent_to_hears_nothing(nas, monkeypatch, meanwhile):
    from nasby import push
    bob, who = account(nas, "Bob")
    add(bob, web("first"))
    add(sign_in("Bob"), web("second"))
    later = nas.c.execute("SELECT session FROM push_devices ORDER BY id DESC LIMIT 1").fetchone()["session"]
    post = push._post

    def then(*a, **k):
        out = post(*a, **k)
        nas.c.execute(meanwhile, (later,))
        return out
    monkeypatch.setattr(push, "_post", then)
    assert [why for _, why in send(nas, who)] == [""]
    assert [d for d, _ in heard()] == ["first"]


def test_why_no_device_took_it_names_none_of_them(nas):
    from nasby import notify, selfcheck
    add(nas.owner, web("fail-one"))
    add(sign_in_owner(), web("fail-two"))
    said = [notify.tell("x", "y"), nas.owner.post("/api/notify/test").json()["message"], selfcheck.alerts()["said"]]
    for text in said:
        assert "None of them took it: The push service said no (500)" in text and text.count("(500)") == 1
        assert "Safari" not in text and "testclient" not in text


def sign_in_owner():
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    cl = TestClient(api.app, headers={"User-Agent": MAC})
    assert cl.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    return cl


def _link(nas, who, folder, n=1):
    from nasby import accounts
    return {"id": n, "title": "Photos please", "folder": folder, "maker": accounts.by_key(nas.c, who)}


def test_files_arrived_tells_the_links_maker(nas):
    from nasby import uploads
    bob, who = account(nas, "Bob")
    add(bob, web("bob"))
    os.makedirs(nas.path / "Shared/In")
    r = bob.post("/api/upload-links", json={"folder": "Shared/In", "title": "Photos please", "ask_name": False})
    assert r.status_code == 200, r.text
    assert bob.put(r.json()["url"].split("testserver")[1] + "/file?name=a.txt", content=b"hi").status_code == 200
    [(_, said)] = heard("bob")                          # though the owner has set up nothing
    assert said["title"] == "Files arrived" and "Shared/In" in said["body"] and said["path"] == "#/browse/Shared/In"

    add(nas.owner, web("owner"))
    HOOKS.clear()
    uploads._tell(nas.c, _link(nas, who, "Shared/In", 7), "Zed")
    assert [d for d, _ in heard()] == ["owner", "bob"]


@pytest.mark.parametrize("folder, lock", [("Vault/In", ["Vault"]), ("Other/In", [])])
def test_files_arrived_names_only_the_link_when_the_maker_cant_see_the_folder(nas, folder, lock):
    from nasby import db, uploads
    lim, who = account(nas, "Lim", "editor", ["Shared", "Vault"])
    add(lim, web("lim"))
    add(nas.owner, web("owner"))
    db.set_state(nas.c, "locked_folders", json.dumps(lock))
    uploads._tell(nas.c, _link(nas, who, folder), "")
    [(_, said)] = heard("lim")
    assert said["body"] == "Files are arriving through “Photos please”." and said["path"] == ""
    assert folder in heard("owner")[0][1]["body"]           # the owner's is as it was


def test_the_push_service_never_gets_the_recovery_email(monkeypatch):
    """The signature names Nasby's site, not the person: with a recovery address set, it still isn't in what's sent."""
    from nasby import db, push, reset
    reset_db()
    client()
    monkeypatch.setattr(reset, "recovery_email", lambda conn: "someone@example.com")
    with db.connect() as c:
        token = push._vapid_header(c, "https://fcm.googleapis.com/fcm/send/x").split("t=")[1].split(",")[0]
    body = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert claims["sub"] == "https://nasby.app" and "example.com" not in json.dumps(claims)


def test_what_the_relay_says_is_shown_as_a_sentence(nas, monkeypatch):
    """It stood there as the relay sent it: {"error":"Apple refused it: ..."}."""
    from nasby import config
    add(nas.owner, app())
    monkeypatch.setattr(config, "PUSH_RELAY", FAKE + "/fail")
    [(_, said)] = send(nas, "owner")
    assert said.endswith("The relay said no (502): BadCertificate for …") and not set('{}"') & set(said)
