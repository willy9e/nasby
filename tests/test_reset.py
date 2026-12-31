"""Resetting a forgotten password with a code emailed to a confirmed recovery address."""
import base64
import json
import os
import re
import time

import pytest
from conftest import ROOT, reset_db

GOOD = "Correct-Horse-42-Battery"
NEW = "Lantern-Orchard-Velvet-58"


@pytest.fixture()
def env(monkeypatch):
    reset_db()
    from nasby import auth, config, db, mailer
    db.init(); auth.reset_limits()
    config.AUTH.update({"hash": None, "totp": None, "recovery": []})
    config.SETUP_DONE = False; config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append({"to": to, "subject": subject, "body": body}))
    cl = _tc()
    cl.post("/api/setup/password", json={"password": GOOD})
    cl.put("/api/settings", json={"smtp_host": "smtp.example.com", "smtp_user": "nas@example.com", "smtp_password": "app-pass"})
    config.invalidate()
    with db.connect() as c:
        config.refresh(c, max_age=0)
    yield cl, sent
    auth.reset_limits()
    config.AUTH.update({"totp": None, "recovery": []})


def _tc(**kw):
    from fastapi.testclient import TestClient
    from nasby import api
    return TestClient(api.app, **kw)


def _code(mail):
    return re.search(r"(\d{4}) (\d{4})", mail["body"]).group(0).replace(" ", "")


def _confirm(cl, sent, addr="me@example.org"):
    assert cl.post("/api/reset/email", json={"email": addr, "password": GOOD}).status_code == 200
    assert cl.post("/api/reset/email/confirm", json={"code": _code(sent[-1])}).json()["email"] == addr


def test_reset_by_email(env):
    from nasby import auth, db
    cl, sent = env
    anon = _tc()
    # not set up: says the same as when it is, and sends nothing
    assert anon.post("/api/reset/request").json()["ok"] and sent == []
    # setting the address needs the password, and a code from that inbox
    assert cl.post("/api/reset/email", json={"email": "me@example.org", "password": "nope"}).status_code == 403
    assert cl.post("/api/reset/email", json={"email": "not an email", "password": GOOD}).status_code == 400
    auth.reset_limits()
    cl.post("/api/reset/email", json={"email": "me@example.org", "password": GOOD})
    assert sent[-1]["to"] == "me@example.org"
    assert cl.post("/api/reset/email/confirm", json={"code": "00000000"}).status_code == 400
    assert cl.post("/api/reset/email/confirm", json={"code": _code(sent[-1])}).status_code == 200
    assert cl.get("/api/reset/setup").json()["email"] == "me@example.org"
    assert _tc().get("/api/reset/setup").status_code == 401                   # signed out can't see it

    # forgot it
    r = anon.post("/api/reset/request").json()
    assert r["sent_to"] == "m•••@e•••.org" and sent[-1]["to"] == "me@example.org"
    code = _code(sent[-1])
    assert anon.post("/api/reset/request").status_code == 429                 # once a minute
    with db.connect() as c:
        stored = db.get_state(c, "reset_code")
    assert code not in stored                                                 # only a hash is kept
    assert anon.post("/api/reset/finish", json={"code": code, "password": "weak"}).status_code == 400
    assert anon.post("/api/reset/finish", json={"code": "12345678", "password": NEW}).status_code == 400
    old = _tc(cookies={"nasby_session": cl.cookies.get("nasby_session")})
    auth.reset_limits()
    r = anon.post("/api/reset/finish", json={"code": code[:4] + " " + code[4:], "password": NEW, "confirm": NEW})
    assert r.status_code == 200, r.text
    assert anon.get("/api/stats").status_code == 200   # signed in
    assert old.get("/api/stats").status_code == 401                            # everyone else signed out
    assert sent[-1]["subject"] == "Your Nasby password was reset"
    auth.reset_limits()
    assert anon.post("/api/reset/finish", json={"code": code, "password": "Another-New-One-2028"}).status_code == 400   # used up
    assert _tc().post("/api/login", json={"password": GOOD}).status_code == 401
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": NEW}).status_code == 200
    acts = [a["detail"] for a in anon.get("/api/activity").json()["rows"]]
    assert any(a.startswith("Reset the password with an emailed code") for a in acts)


def test_codes_run_out_and_lock_out(env):
    from nasby import auth, db, reset
    cl, sent = env
    _confirm(cl, sent)
    anon = _tc()
    anon.post("/api/reset/request")
    code = _code(sent[-1])
    for _ in range(reset.MAX_TRIES):
        auth.reset_limits()
        anon.post("/api/reset/finish", json={"code": "11111111", "password": NEW})
    auth.reset_limits()
    assert anon.post("/api/reset/finish", json={"code": code, "password": NEW}).status_code == 400   # void after 5 wrong
    # and expiry
    with db.connect() as c:
        db.set_state(c, "reset_sent", "")
    anon.post("/api/reset/request")
    code = _code(sent[-1])
    with db.connect() as c:
        rec = json.loads(db.get_state(c, "reset_code")); rec["exp"] = time.time() - 1
        db.set_state(c, "reset_code", json.dumps(rec))
    assert anon.post("/api/reset/finish", json={"code": code, "password": NEW}).status_code == 400
    # wrong codes lock the address out like wrong passwords
    auth.reset_limits()
    for _ in range(auth.FAIL_LIMIT):
        anon.post("/api/reset/finish", json={"code": "22222222", "password": NEW})
    assert anon.post("/api/reset/finish", json={"code": "22222222", "password": NEW}).status_code == 429


def test_two_step_still_needed(env):
    from nasby import auth, twofa
    cl, sent = env
    _confirm(cl, sent)
    st = cl.post("/api/security/2fa/start", json={"password": GOOD}).json()
    step = int(time.time()) // twofa.STEP
    rc = cl.post("/api/security/2fa/confirm", json={"code": twofa.code_at(st["secret"], step)}).json()["recovery_codes"]
    anon = _tc()
    assert anon.post("/api/reset/request").json()["needs_twofa"] is True
    code = _code(sent[-1])
    r = anon.post("/api/reset/finish", json={"code": code, "password": NEW})
    assert r.status_code == 401 and r.json()["needs_twofa"] is True              # email alone isn't enough
    r = anon.post("/api/reset/finish", json={"code": code, "password": NEW, "second": "000000" if twofa.code_at(st["secret"], step + 1) != "000000" else "111111"})
    assert r.status_code == 401
    auth.reset_limits()
    assert anon.post("/api/reset/finish", json={"code": code, "password": NEW, "second": rc[0]}).status_code == 200


def test_other_accounts_and_turning_off(env):
    cl, sent = env
    _confirm(cl, sent)
    cl.post("/api/accounts", json={"name": "Sam", "password": "Another-Good-Pass-77", "role": "editor"})
    from nasby import auth
    auth.reset_limits()
    sam = _tc(); sam.post("/api/login", json={"name": "Sam", "password": "Another-Good-Pass-77"})
    for path in ("/api/reset/email", "/api/reset/email/remove", "/api/reset/email/confirm"):
        assert sam.post(path, json={}).status_code == 403
    assert sam.get("/api/reset/setup").status_code == 403
    assert cl.post("/api/reset/email/remove", json={"password": GOOD}).status_code == 200
    n = len(sent)
    _tc().post("/api/reset/request")
    assert len(sent) == n                                                         # off: nothing goes out


def test_reset_on_the_nas(env, monkeypatch):
    from nasby import auth, config, reset_password
    cl, _ = env
    answers = iter(["short", "short", NEW, NEW])
    monkeypatch.setattr(reset_password.getpass, "getpass", lambda prompt="": next(answers))
    reset_password.main()
    assert cl.get("/api/stats").status_code == 401
    auth.reset_limits()
    assert _tc().post("/api/login", json={"password": NEW}).status_code == 200


def test_mailer_uses_tls_and_the_import_account(monkeypatch):
    from nasby import config, mailer
    monkeypatch.setattr(config, "SMTP_HOST", ""); monkeypatch.setattr(config, "SMTP_USER", ""); monkeypatch.setattr(config, "SMTP_PASSWORD", "")
    monkeypatch.setattr(config, "SMTP_FROM", ""); monkeypatch.setattr(config, "SMTP_PORT", 587)
    monkeypatch.setattr(config, "MAIL_HOST", "imap.gmail.com"); monkeypatch.setattr(config, "MAIL_USER", "me@gmail.com")
    monkeypatch.setattr(config, "MAIL_PASSWORD", "app-pass")
    assert mailer.account() == ("smtp.gmail.com", 587, "me@gmail.com", "app-pass", "me@gmail.com") and mailer.ready()
    seen = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=0): seen.append(("connect", host, port))
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context=None): seen.append("starttls")
        def login(self, u, p): seen.append(("login", u))
        def send_message(self, m): seen.append(("send", m["To"], m["Subject"]))
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    mailer.send("x@example.org", "Hi", "body")
    assert seen == [("connect", "smtp.gmail.com", 587), "starttls", ("login", "me@gmail.com"), ("send", "x@example.org", "Hi")]


# ---------------- Sending from your own domain through Cloudflare

CF = "smtp.mx.cloudflare.net"


def test_cloudflares_values_save_and_send_over_tls(env, monkeypatch):
    """What the "Cloudflare" choice saves (its server, port 465 and the user name api_token) is an account like any other."""
    from nasby import config, db, mailer
    cl, _ = env
    monkeypatch.undo()                                                        # the fixture's fake send: here the real one runs
    for name in ("MAIL_HOST", "MAIL_USER", "MAIL_PASSWORD"):
        monkeypatch.setattr(config, name, "")

    def save(sender):
        r = cl.put("/api/settings", json={"smtp_host": CF, "smtp_port": "465", "smtp_user": "api_token",
                                          "smtp_password": "made-up-token", "smtp_from": sender})
        assert r.status_code == 200, r.text
        config.invalidate()
        with db.connect() as c:
            config.refresh(c, max_age=0)

    save("")
    assert not mailer.ready()                                                 # api_token is no address to send from
    save("nasby@example.com")
    assert mailer.account() == (CF, 465, "api_token", "made-up-token", "nasby@example.com") and mailer.ready()
    seen = []

    class FakeSSL:
        esmtp_features = {"auth": " PLAIN LOGIN"}

        def __init__(self, host, port, context=None, timeout=0): seen.append(("connect", host, port))
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def ehlo_or_helo_if_needed(self): pass
        def login(self, u, p): seen.append(("login", u, p))
        def send_message(self, m): seen.append(("send", m["From"], m["To"]))
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSSL)
    mailer.send("x@example.org", "Hi", "body")
    assert seen == [("connect", CF, 465), ("login", "api_token", "made-up-token"), ("send", "Nasby <nasby@example.com>", "x@example.org")]


def _web(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _card():
    src = _web("security.ts")
    return src[src.index("export function resetHTML() {"):src.index("export async function rsReload()")]


def test_the_card_offers_cloudflare():
    card, sec = _card(), _web("security.ts")
    assert f'const CF_HOST = "{CF}";' in sec
    assert '<label>Send with</label><select id="rsVia" data-act="rsVia">' in card
    assert ">Any email account</option>" in card and ">Cloudflare, from your own domain</option>" in card
    # it starts on what is saved
    assert 'V("smtp_host") === CF_HOST' in sec
    # server, port and user name aren't shown, but Save sends Cloudflare's
    for hidden in ('<input type="hidden" data-k="smtp_host" value="${CF_HOST}">', '<input type="hidden" data-k="smtp_port" value="465">',
                   '<input type="hidden" data-k="smtp_user" value="api_token">'):
        assert hidden in card, hidden
    for text in ("API token", "Send from (an address at your domain)", "nasby@yourdomain.com",
                 "Sends from your own domain. On Cloudflare's free plan, it only sends to addresses you've confirmed there."):
        assert text in card, text
    assert 'saved && savedCF ? "Saved. Leave blank to keep it" : "Paste it here"' in card


def test_the_card_folds_the_guide_away_once_cloudflare_is_saved():
    card = _card()
    assert "How to set it up at Cloudflare</summary>${mailSteps()}</details>" in card
    # open until Cloudflare is the saved account; a redraw keeps what was opened or closed, unless that has changed
    assert 'drawn?.dataset.saved === String(savedCF) ? drawn.open : !savedCF' in card
    # the guide stands above the boxes it speaks of
    assert card.index("mailSteps()") < card.index('data-k="smtp_password"')


def _names(guide):
    block = guide[guide.index("export const CF = {"):guide.index("};", guide.index("export const CF = {"))]
    return dict(re.findall(r'(\w+): "([^"]+)"', block))


def test_the_guide_has_the_four_steps_with_a_drawing_each():
    guide = _web("mail-guide.ts")
    steps = guide[guide.index("export const mailSteps"):]
    assert steps.count("<li>") == 4 and steps.count("picture(") == 4
    names = _names(guide)
    assert names == {"compute": "Compute", "service": "Email Service", "sending": "Email Sending", "onboard": "Onboard Domain", "done": "Done",
                     "domain": "Domain", "routing": "Email Routing", "destinations": "Destination Addresses", "verified": "Verified",
                     "connect": "Connect to Email Service", "workers": "Workers", "rest": "REST API", "smtp": "SMTP",
                     "createSending": "Create Email Sending token", "tokens": "Account API Tokens", "edit": "Edit",
                     "home": "https://dash.cloudflare.com/", "tokenPage": "https://dash.cloudflare.com/?to=/:account/api-tokens"}
    said = " ".join(guide.replace("\n *", " ").split())
    assert "Connect to Email Service page and its button were seen on 28 Dec 2026" in said
    assert "The others are from Cloudflare's documentation, December 2026, and not yet compared with its pages" in said
    # every one of Cloudflare's names comes from the constant, so a renamed button is one change
    for name in names.values():
        assert not re.search(rf"(?<![\w.]){re.escape(name)}(?![\w:])", steps), name
    # Cloudflare's own button makes the token; the custom one is only what's left if it isn't there
    assert ("On Cloudflare's <b>${CF.connect}</b> page, open the <b>${CF.rest}</b> tab, press <b>${CF.createSending}</b> and copy the token. "
            "Cloudflare shows it only once.") in steps
    # the tab marked in the drawing is the one the button was seen on
    assert "${box(CF.rest, true)}" in steps and "${plain(CF.smtp)}" in steps
    assert ("No such button? Make a custom token with the permission <b>${CF.sending}: ${CF.edit}</b> "
            "under <b>${open(CF.tokenPage, CF.tokens)}</b>.") in steps
    for text in ('href="#/settings/alerts"', "that one is for receiving email", "don't activate it",
                 'open("https://developers.cloudflare.com/email-service/api/send-emails/smtp/", "Cloudflare\'s guide")'):
        assert text in steps, text
    # nobody's real domain or address
    assert set(re.findall(r"[\w.+-]+@[\w.-]+\.\w+", steps)) <= {"you@example.com", "nasby@example.com", "nasby@yourdomain.com"}


def test_every_save_is_checked_and_nothing_typed_crosses_over():
    st, sec, ev = _web("settings.ts"), _web("security.ts"), _web("events.ts")
    save = st[st.index("export async function saveSettings("):st.index("export async function doneChecks()")]
    assert save.index("readySending(vals);") < save.index('api<SettingsState>("/api/settings"')
    assert "Type the address to send from, like nasby@yourdomain.com" in sec and "Paste the API token from Cloudflare" in sec
    line = next(l for l in ev.split("\n") if 'act === "rsVia"' in l)
    assert "rsChoose(el.value)" in line
    choose = sec[sec.index("export function rsChoose("):sec.index("export function resetHTML() {")]
    assert choose.index("""settle('[data-k^="smtp_"]');""") < choose.index('drawPart("reset", resetHTML);')


def test_a_saved_cloudflare_token_goes_to_no_other_server():
    """"Any email account" with Cloudflare saved: a blank password would keep the token, and send it to the server typed there."""
    card, sec = _card(), _web("security.ts")
    ready = sec[sec.index("export function readySending("):sec.index("export function resetHTML() {")]
    assert 'if (V("smtp_host") === CF_HOST && !vals.smtp_password) vals.smtp_password = "__clear__";' in ready
    assert 'savedCF ? (V("mail_user") ? "Using the email-import password" : "Paste it here") : saved ? "Saved. Leave blank to keep it"' in card
    assert 'value="${esc(was(V("smtp_from")) || "")}" placeholder="${esc(was(sm.from) || "same as the user name")}"' in card


def test_the_iphone_says_cloudflares_values():
    with open(os.path.join(ROOT, "ios", "Nasby", "Screens", "NASSettingsView.swift")) as f:
        src = f.read()
    assert ("when there is one. To send from your own domain with Cloudflare, use server smtp.mx.cloudflare.net, port 465, "
            "user name api_token, an API token as the password, and fill in Send as.\"") in src


def test_codes_are_kept_by_the_same_salt_from_one_version_to_the_next():
    """A recovery code is written on paper: a change to how its hash is made would end every one of them."""
    import hashlib

    from nasby import reset, twofa
    codes, hashes = twofa.new_recovery_codes(2)
    assert hashes == [hashlib.sha256(("nasby-recovery:" + c.replace("-", "")).encode()).hexdigest() for c in codes]
    assert twofa.without(hashes, codes[0]) == hashes[1:]
    code, rec = reset._new_code()
    assert rec["hash"] == hashlib.sha256(f"nasby-reset:{rec['salt']}:{code}".encode()).hexdigest() and reset._check(rec, code)
