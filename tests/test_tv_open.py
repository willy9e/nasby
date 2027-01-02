"""Opening an account on an Apple TV, and its PIN: the sign-in a person watches with, which is never a session."""
import threading
from datetime import date, timedelta

import pytest
from conftest import client, reset_db
from test_tv_accounts import IDS, NOT_APPROVED, PEOPLE, PW, _add, _anyone, _listed, _run, _signed_in, _tv, _while_being_removed

GONE = {"detail": "This account was turned off"}
SHUT = {"detail": "Approve this account from your iPhone or the web page"}
SIGN_IN = (("POST", "/api/tv/close"), ("DELETE", "/api/tv/pin"), ("DELETE", "/api/tv/me"))


@pytest.fixture(scope="module")
def owner():
    reset_db()
    cl = client(())
    for name, level in PEOPLE:
        r = cl.post("/api/accounts", json={"name": name, "password": PW, "level": level, "everything": True})
        assert r.status_code == 200, r.text
    IDS.update({r["name"]: r["id"] for r in _run("SELECT id, name FROM users")})
    return cl


@pytest.fixture(autouse=True)
def afresh(owner):
    from nasby import auth
    auth.reset_limits()
    _run("DELETE FROM tv_codes")
    _run("DELETE FROM tvs")
    _run("DELETE FROM activity")
    _run("DELETE FROM tv_activity")
    _run("UPDATE users SET turned_off = false, disabled = false, ends_on = NULL, display = name")


def _on_tv(owner, name="Eddie", tv_name="Living room"):
    """A TV with one account on it: (the TV's number, its key, the account's number there)."""
    tid, key = _tv(owner, tv_name)
    _add(owner, key, account="owner" if name == "Owner" else IDS[name])
    return tid, key, _run("SELECT id FROM tv_accounts WHERE tv_id = %s", tid)[0]["id"]


def _open(key, ta, pin=None, cl=None):
    cl = cl or _anyone()
    body = {"id": ta} if pin is None else {"id": ta, "pin": pin}
    return cl, cl.post("/api/tv/open", json=body, headers={"X-Nasby-TV-Key": key})


def _watching(key, ta, pin=None):
    cl, r = _open(key, ta, pin)
    assert r.status_code == 200, r.text
    return cl


def _status(token):
    cl = _anyone()
    cl.cookies.set("nasby_tv", token)
    return cl.get("/api/library").status_code


def test_open_without_a_pin_signs_in(owner):
    from nasby import auth, db
    tid, key, ta = _on_tv(owner)
    before = _run("SELECT count(*) AS n FROM sessions")[0]["n"]
    cl, r = _open(key, ta)
    assert r.status_code == 200, r.text
    said = r.headers["set-cookie"]
    assert said.startswith("nasby_tv=") and "HttpOnly" in said and "samesite=lax" in said.lower() and "Max-Age=2592000" in said
    assert "secure" not in said.lower()
    assert cl.get("/api/library").status_code == 200
    token = cl.cookies["nasby_tv"]
    row = _run("SELECT * FROM tv_sessions")[0]
    assert row["ta_id"] == ta and token not in str(row)
    # never a session
    assert _run("SELECT count(*) AS n FROM sessions")[0]["n"] == before
    with db.connect() as c:
        assert auth.session_user(c, token) is None
    other = _anyone()
    other.cookies.set("nasby_session", token)
    assert other.get("/api/library").status_code == 401


def test_over_https_the_cookie_is_for_https_only(owner):
    _, key, ta = _on_tv(owner)
    r = _anyone().post("/api/tv/open", json={"id": ta}, headers={"X-Nasby-TV-Key": key, "x-forwarded-proto": "https"})
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()


def test_the_sign_in_is_the_account_with_the_tv_on_it(owner):
    from nasby import accounts, db, tv
    for name, role in (("Eddie", "editor"), ("Owner", "owner")):
        tid, key, ta = _on_tv(owner, name, name)
        cl = _watching(key, ta)
        with db.connect() as c:
            u = tv.watcher(c, cl.cookies["nasby_tv"])
        assert (u["role"], u["tv"], u["ta"]) == (role, tid, ta)
    assert "tv" not in accounts.OWNER and "ta" not in accounts.OWNER


def test_open_asks_for_the_tvs_key(owner):
    tid, key, ta = _on_tv(owner)
    _, other, _ = _on_tv(owner, "Vera", "Bedroom")
    for k in ("", "nonsense"):
        r = _open(k, ta)[1]
        assert (r.status_code, r.json()) == (401, NOT_APPROVED)
    # another TV's key, and a number that's nobody's: both just aren't there
    for k, n in ((other, ta), (key, 999999), (key, 10 ** 30), (key, "7"), (key, True), (key, None)):
        r = _open(k, n)[1]
        assert (r.status_code, r.json()) == (410, GONE), n
    assert not _run("SELECT 1 FROM tv_sessions")


@pytest.mark.parametrize("pin", ["123", "1234567", "12a4", "1234\n", " 1234", "١٢٣٤", "", 1234, None])
def test_pin_rules_refused(owner, pin):
    _, key, ta = _on_tv(owner)
    r = _watching(key, ta).put("/api/tv/pin", json={"pin": pin})
    assert (r.status_code, r.json()["detail"]) == (422, "A PIN is 4 to 6 digits")
    assert _run("SELECT pin_hash FROM tv_accounts") == [{"pin_hash": None}]


@pytest.mark.parametrize("pin", ["1234", "123456"])
def test_pin_rules_taken_and_removed(owner, pin):
    _, key, ta = _on_tv(owner)
    cl = _watching(key, ta)
    assert cl.put("/api/tv/pin", json={"pin": pin}).status_code == 204
    assert _listed(key).json()[0]["pin"] is True
    assert _open(key, ta, pin)[1].status_code == 200
    assert cl.delete("/api/tv/pin").status_code == 204
    assert _listed(key).json()[0]["pin"] is False and _open(key, ta)[1].status_code == 200


def _with_pin(owner, name="Eddie", pin="4071"):
    tid, key, ta = _on_tv(owner, name)
    assert _watching(key, ta).put("/api/tv/pin", json={"pin": pin}).status_code == 204
    _run("DELETE FROM tv_sessions")
    return tid, key, ta


def test_with_a_pin_open_needs_it(owner):
    _, key, ta = _with_pin(owner)
    for pin in (None, ""):
        cl, r = _open(key, ta, pin)
        assert (r.status_code, r.json()) == (401, {"needs_pin": True}) and "set-cookie" not in r.headers
    r = _open(key, ta, "0000")[1]
    assert (r.status_code, r.json()) == (403, {"detail": "Wrong PIN", "left": 4}) and "set-cookie" not in r.headers
    assert _open(key, ta, 4071)[1].json()["left"] == 3          # not a string: not the PIN
    assert not _run("SELECT 1 FROM tv_sessions")
    assert _open(key, ta, "4071")[1].status_code == 200
    assert _run("SELECT pin_fails FROM tv_accounts") == [{"pin_fails": 0}]


def test_five_wrong_pins_shut_it(owner):
    _, key, ta = _with_pin(owner)
    signed_in = _watching(key, ta, "4071")
    for left in (4, 3, 2, 1):
        assert _open(key, ta, "0000")[1].json() == {"detail": "Wrong PIN", "left": left}
    assert not _run("SELECT 1 FROM activity WHERE detail LIKE '%%wrong PIN%%'")
    for pin in ("0000", "4071", None):
        r = _open(key, ta, pin)[1]
        assert (r.status_code, r.json()) == (423, SHUT), pin
    assert _listed(key).json()[0]["shut"] is True
    assert signed_in.get("/api/library").status_code == 401          # shut is shut: also who was let in before
    said = _run("SELECT kind, detail FROM activity WHERE detail LIKE '%%wrong PIN%%'")
    assert said == [{"kind": "security", "detail": 'An account on Apple TV "Living room" was shut after five wrong PINs'}]
    assert said[0]["detail"] in [r["detail"] for r in _signed_in("Ada").get("/api/activity").json()["rows"]]
    from nasby import auth
    auth.reset_limits()
    # one person's wrong PINs don't lock the address: signing in still works, and approving again opens it
    _add(_signed_in("Eddie"), key)
    assert _open(key, ta)[1].status_code == 200 and _listed(key).json()[0]["pin"] is False


def test_wrong_pins_sent_at_once_are_still_five(owner):
    _, key, ta = _with_pin(owner)
    got: list[int] = []
    threads = [threading.Thread(target=lambda: got.append(_open(key, ta, "0000")[1].status_code)) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(got) == [403] * 4 + [423] * 8
    assert _run("SELECT pin_fails, shut FROM tv_accounts") == [{"pin_fails": 5, "shut": True}]
    assert len(_run("SELECT 1 FROM activity WHERE detail LIKE '%%wrong PIN%%'")) == 1


def _history(who, q=""):
    r = who.get("/api/activity", params={"q": q, "limit": 500})
    assert r.status_code == 200, r.text
    return r.json()


def test_an_admin_isnt_told_that_the_owner_is_on_a_tv(owner):
    _, key, ta = _with_pin(owner, "Owner")
    ada = _signed_in("Ada")
    for _ in range(5):
        _open(key, ta, "0000")
    line = 'The owner\'s account on Apple TV "Living room" was shut after five wrong PINs'
    assert line in [r["detail"] for r in _history(owner)["rows"]]
    assert "owner's account" not in str(_history(ada)) and _history(ada, "wrong PIN")["total"] == 0
    # taking itself off the TV says so to the owner alone too
    _add(owner, key)
    assert _watching(key, ta).delete("/api/tv/me").status_code == 204
    line = 'The owner\'s account was removed from Apple TV "Living room"'
    assert line in [r["detail"] for r in _history(owner)["rows"]]
    assert "owner's account" not in str(_history(ada)) and _history(ada, "removed from")["total"] == 0


def test_the_pin_is_kept_only_hashed(owner):
    from nasby import auth
    _, key, ta = _with_pin(owner, pin="907153")
    stored = _run("SELECT pin_hash FROM tv_accounts")[0]["pin_hash"]
    assert "907153" not in stored and auth.check_password("907153", stored)
    for table in ("tv_accounts", "activity", "tv_sessions"):
        assert "907153" not in str(_run(f"SELECT * FROM {table}"))


@pytest.mark.parametrize("change", ["turned_off = true", "ends_on = %s", "pw_hash = pw_hash || '0'"])
def test_a_turned_off_account_cant_be_opened(owner, change):
    _, key, ta = _on_tv(owner, "Vera")
    signed_in = _watching(key, ta)
    before = _run("SELECT pw_hash FROM users WHERE id = %s", IDS["Vera"])[0]["pw_hash"]
    args = [date.today() - timedelta(days=1)] if "%s" in change else []
    _run(f"UPDATE users SET {change} WHERE id = %s", *args, IDS["Vera"])
    try:
        r = _open(key, ta)[1]
        assert (r.status_code, r.json()) == (410, GONE)
        assert _listed(key).json() == [] and not _run("SELECT 1 FROM tv_sessions")
        assert signed_in.get("/api/library").status_code == 401
    finally:
        _run("UPDATE users SET pw_hash = %s WHERE id = %s", before, IDS["Vera"])


@pytest.mark.parametrize("change", ["turned_off = true", "ends_on = %s", "pw_hash = pw_hash || '0'"])
def test_a_sign_in_ends_with_its_account_at_the_next_request(owner, change):
    _, key, ta = _on_tv(owner, "Vera")
    signed_in = _watching(key, ta)
    assert signed_in.get("/api/library").status_code == 200
    before = _run("SELECT pw_hash FROM users WHERE id = %s", IDS["Vera"])[0]["pw_hash"]
    args = [date.today() - timedelta(days=1)] if "%s" in change else []
    _run(f"UPDATE users SET {change} WHERE id = %s", *args, IDS["Vera"])
    try:
        assert signed_in.get("/api/library").status_code == 401
        assert not _run("SELECT 1 FROM tv_accounts") and not _run("SELECT 1 FROM tv_sessions")
    finally:
        _run("UPDATE users SET pw_hash = %s WHERE id = %s", before, IDS["Vera"])


def test_a_renamed_account_opens_under_its_new_name(owner):
    _, key, ta = _on_tv(owner, "Vera")
    _run("UPDATE users SET display = 'Veronica' WHERE id = %s", IDS["Vera"])
    assert _listed(key).json()[0]["display"] == "Veronica"
    assert _watching(key, ta).get("/api/me").json()["name"] == "Veronica"


def test_close_ends_the_sign_in(owner):
    _, key, ta = _on_tv(owner)
    cl, other = _watching(key, ta), _watching(key, ta)
    token = cl.cookies["nasby_tv"]
    r = cl.post("/api/tv/close")
    assert r.status_code == 204 and 'nasby_tv=""' in r.headers["set-cookie"] and "nasby_tv" not in cl.cookies
    assert _status(token) == 401
    assert other.get("/api/library").status_code == 200 and len(_listed(key).json()) == 1          # only that one


def test_leaving_the_tv(owner):
    tid, key, ta = _on_tv(owner)
    _add(owner, key, account=IDS["Vera"])
    cl, other = _watching(key, ta), _watching(key, ta)
    r = cl.delete("/api/tv/me")
    assert r.status_code == 204 and 'nasby_tv=""' in r.headers["set-cookie"]
    assert other.get("/api/library").status_code == 401
    assert [a["display"] for a in _listed(key).json()] == ["Vera"]
    assert _run("SELECT detail, who FROM activity WHERE detail LIKE '%%removed from%%'") == [
        {"detail": 'An account was removed from Apple TV "Living room"', "who": "Eddie"}]


def test_the_cookie_of_one_tv_is_nothing_on_another(owner):
    a, akey, ata = _on_tv(owner, "Eddie", "Living room")
    b, bkey, bta = _on_tv(owner, "Eddie", "Bedroom")
    on_a, on_b = _watching(akey, ata), _watching(bkey, bta)
    assert _open(bkey, ata)[1].status_code == 410
    assert on_a.delete("/api/tv/me").status_code == 204          # takes it off A, whatever B has
    assert on_b.get("/api/library").status_code == 200 and len(_listed(bkey).json()) == 1
    on_a = _watching(bkey, bta)
    assert owner.delete(f"/api/tvs/{b}").status_code == 204
    assert on_a.get("/api/library").status_code == 401 and on_b.get("/api/library").status_code == 401


def test_the_tv_cookie_alone_says_who_it_is(owner):
    _, key, ta = _on_tv(owner, "Vera")
    ada = _signed_in("Ada")
    session = ada.cookies["nasby_session"]
    # a good one beside a session: the TV's account, not the Admin
    _open(key, ta, cl=ada)
    assert ada.get("/api/me").json()["name"] == "Vera"
    assert ada.post("/api/tv/close").status_code == 204 and ada.get("/api/me").json()["name"] == "Ada"
    # a wrong one beside a session: nobody, on any address
    for bad in ("nonsense", "", "x" * 300):
        cl = _anyone()
        cl.cookies.set("nasby_session", session)
        cl.cookies.set("nasby_tv", bad)
        assert cl.get("/api/me").status_code == 401, bad
        assert cl.get("/", follow_redirects=False).status_code == 401
        assert cl.get("/api/auth/state").json()["signed_in"] is False
    # and signing in as usual isn't touched by it
    assert ada.get("/api/library").status_code == 200


def test_the_session_beside_it_isnt_ended_or_used(owner):
    _, key, ta = _on_tv(owner, "Vera")
    ada = _signed_in("Ada")
    _open(key, ta, cl=ada)
    before = _run("SELECT count(*) AS n FROM sessions")[0]["n"]
    ada.post("/api/logout")
    assert _run("SELECT count(*) AS n FROM sessions")[0]["n"] == before


def test_a_sign_in_slides_and_runs_out(owner):
    tid, key, ta = _on_tv(owner)
    cl = _watching(key, ta)
    _run("UPDATE tv_sessions SET last_seen = now() - interval '1 hour', expires_at = now() + interval '1 day'")
    _run("UPDATE tvs SET last_seen = now() - interval '1 hour'")
    assert cl.get("/api/library").status_code == 200
    row = _run("SELECT expires_at > now() + interval '29 days' AS slid FROM tv_sessions")[0]
    assert row["slid"] and _run("SELECT last_seen > now() - interval '1 minute' AS seen FROM tvs")[0]["seen"]
    _run("UPDATE tv_sessions SET expires_at = now() - interval '1 second'")
    assert cl.get("/api/library").status_code == 401
    _watching(key, ta)
    assert len(_run("SELECT 1 FROM tv_sessions")) == 1          # the one that ran out was cleared away


@pytest.mark.parametrize("method, url", SIGN_IN + (("PUT", "/api/tv/pin"),))
def test_only_a_tv_sign_in_can_do_these(owner, method, url):
    body = {"pin": "1234"} if method == "PUT" else None
    r = _signed_in("Eddie").request(method, url, json=body)
    assert (r.status_code, r.json()["detail"]) == (403, "Only an Apple TV can do that")
    assert owner.request(method, url, json=body).status_code == 403
    assert _anyone().request(method, url, json=body).status_code == 401


def test_opening_while_the_tv_is_removed(owner):
    tid, key, ta = _on_tv(owner)
    r = _while_being_removed(tid, lambda: _open(key, ta)[1])
    assert (r.status_code, r.json()) == (401, NOT_APPROVED)
    assert not _run("SELECT 1 FROM tv_sessions")
