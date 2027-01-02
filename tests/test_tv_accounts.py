"""Accounts on an Apple TV: each is approved by a code of its own, and each person sees only what's theirs to see."""
import threading
import time
from datetime import date, timedelta

import pytest
from conftest import client, reset_db

PW = "Another-Horse-42-Battery"
NOT_APPROVED = {"detail": "This Apple TV isn't approved"}
PEOPLE = (("Ada", "admin"), ("Eddie", "editor"), ("Vera", "viewer"), ("Streaming", "viewer"))
IDS: dict[str, int] = {}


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
    _run("UPDATE users SET turned_off = false, disabled = false, ends_on = NULL")


def _anyone():
    from fastapi.testclient import TestClient
    from nasby import api
    return TestClient(api.app)


def _signed_in(name):
    cl = _anyone()
    assert cl.post("/api/login", json={"name": name, "password": PW}).status_code == 200
    return cl


def _run(sql, *args):
    from nasby import db
    with db.connect() as c:
        cur = c.execute(sql, args or None)
        return cur.fetchall() if cur.description else []


def _tv(owner, name="Living room"):
    """An approved TV that has fetched its key: (its number, its key)."""
    got = _anyone().post("/api/tv/hello", json={}).json()
    a = owner.post("/api/tvs/approve", json={"code": got["code"], "name": name})
    assert a.status_code == 200, a.text
    key = _anyone().get("/api/tv/wait", headers={"X-Nasby-TV-Wait": got["wait"]}).json()["key"]
    _run("DELETE FROM tv_codes")          # or a test with several would run into the five waiting codes
    return a.json()["id"], key


def _code(key):
    r = _anyone().post("/api/tv/accounts/code", json={}, headers={"X-Nasby-TV-Key": key})
    assert r.status_code == 200, r.text
    return r.json()["code"]


def _approve(who, code, **body):
    return who.post("/api/tvs/accounts/approve", json={"code": code, **body})


def _add(who, key, **body):
    r = _approve(who, _code(key), **body)
    assert r.status_code == 200, r.text
    _run("DELETE FROM tv_codes")
    return r.json()


def _listed(key):
    return _anyone().get("/api/tv/accounts", headers={"X-Nasby-TV-Key": key})


def _tvs(who):
    r = who.get("/api/tvs")
    assert r.status_code == 200, r.text
    return r.json()


def _log():
    return [r["detail"] for r in _run("SELECT detail FROM activity WHERE kind = 'security' AND detail LIKE '%%Apple TV%%' ORDER BY id")]


def test_without_a_key_nothing_is_listed(owner):
    tid, key = _tv(owner)
    _add(_signed_in("Eddie"), key)
    assert owner.delete(f"/api/tvs/{tid}").status_code == 204
    said = [_anyone().get("/api/tv/accounts"), _listed("nonsense"), _listed(key), owner.get("/api/tv/accounts"),
            _anyone().post("/api/tv/accounts/code", json={}), _anyone().post("/api/tv/accounts/code", json={}, headers={"X-Nasby-TV-Key": key})]
    assert [(r.status_code, r.json()) for r in said] == [(401, NOT_APPROVED)] * len(said)
    assert not _run("SELECT 1 FROM tv_codes")


def test_a_code_for_an_account(owner):
    tid, key = _tv(owner)
    r = _anyone().post("/api/tv/accounts/code", json={}, headers={"X-Nasby-TV-Key": key})
    assert set(r.json()) == {"code", "expires_in"} and r.json()["expires_in"] == 600
    row = _run("SELECT * FROM tv_codes")[0]
    assert (row["kind"], row["tv_id"], row["wait_hash"]) == ("account", tid, None) and r.json()["code"] not in str(row)


def test_an_account_adds_itself(owner):
    tid, key = _tv(owner)
    assert _add(_signed_in("Eddie"), key) == {"tv": {"id": tid, "name": "Living room"}, "account": {"display": "Eddie"}}
    got = _listed(key).json()
    assert len(got) == 1 and set(got[0]) == {"id", "display", "color", "pin", "shut"}
    assert (got[0]["display"], got[0]["pin"], got[0]["shut"]) == ("Eddie", False, False)
    assert got[0]["id"] == _run("SELECT id FROM tv_accounts")[0]["id"] and got[0]["color"] == _listed(key).json()[0]["color"]
    assert got[0]["color"].startswith("#") and len(got[0]["color"]) == 7
    assert _log()[-1] == 'An account was added to Apple TV "Living room"'


def test_the_list_names_no_one_else(owner):
    _, key = _tv(owner)
    _add(_signed_in("Eddie"), key)
    text = _listed(key).text
    assert "Eddie" in text
    for other in ("Ada", "Vera", "Streaming", "Owner"):
        assert other not in text


def test_the_owner_adds_streaming_for_it(owner):
    _, key = _tv(owner)
    assert _add(owner, key, account=IDS["Streaming"])["account"] == {"display": "Streaming"}
    assert [a["display"] for a in _listed(key).json()] == ["Streaming"]


def test_the_owner_adds_itself(owner):
    _, key = _tv(owner)
    assert _add(owner, key)["account"] == {"display": "Owner"}
    _add(owner, key, account="owner")
    assert _run("SELECT user_id FROM tv_accounts") == [{"user_id": None}]


def test_an_editor_cant_add_somebody_else(owner):
    _, key = _tv(owner)
    code, eddie = _code(key), _signed_in("Eddie")
    for account in (IDS["Streaming"], "owner", 999999):
        assert _approve(eddie, code, account=account).status_code == 403
    assert not _run("SELECT 1 FROM tv_accounts")
    assert _approve(eddie, code).status_code == 200          # the refusals didn't use the code up


def test_an_admin_cant_add_the_owner(owner):
    _, key = _tv(owner)
    code, ada = _code(key), _signed_in("Ada")
    assert _approve(ada, code, account="owner").status_code == 403
    assert not _run("SELECT 1 FROM tv_accounts")
    assert _approve(ada, code, account=IDS["Streaming"]).status_code == 200


def test_an_account_that_cant_be_used_isnt_added(owner):
    _, key = _tv(owner)
    code = _code(key)
    _run("UPDATE users SET turned_off = true WHERE id = %s", IDS["Vera"])
    for account, status in ((IDS["Vera"], 404), (999999, 404), (10 ** 30, 404), (True, 422), ("Vera", 422), (1.5, 422)):
        assert _approve(owner, code, account=account).status_code == status, account
    assert not _run("SELECT 1 FROM tv_accounts")


def test_a_wrong_code_is_counted(owner):
    _, key = _tv(owner)
    code = _code(key)
    for _ in range(5):
        r = _approve(owner, "222222")
        assert (r.status_code, r.json()["detail"]) == (404, "No such code")
    assert _approve(owner, code).status_code == 429


OF_AN_ACCOUNT = {"detail": "That code adds an account to an Apple TV", "kind": "account"}
OF_A_NEW_TV = {"detail": "That code is for a new Apple TV", "kind": "tv"}


def test_an_account_code_typed_for_a_new_tv_is_said_to_be_one_and_stays_good(owner):
    _, key = _tv(owner)
    code = _code(key)
    for _ in range(6):          # more than the tries there are: none of these is one
        r = owner.post("/api/tvs/approve", json={"code": code})
        assert (r.status_code, r.json()) == (409, OF_AN_ACCOUNT)
    assert len(_tvs(owner)) == 1
    assert _approve(owner, code).status_code == 200


def test_a_new_tvs_code_typed_for_an_account_is_said_to_be_one_and_stays_good(owner):
    tv_code = _anyone().post("/api/tv/hello", json={}).json()["code"]
    for who in (owner, _signed_in("Eddie")):
        for _ in range(6):
            r = _approve(who, tv_code)
            assert (r.status_code, r.json()) == (409, OF_A_NEW_TV)
    assert not _run("SELECT 1 FROM tv_accounts")
    assert owner.post("/api/tvs/approve", json={"code": tv_code}).status_code == 200


@pytest.mark.parametrize("gone", ["used_at = now()", "expires_at = now() - interval '1 second'"])
def test_a_used_or_ended_code_of_the_other_kind_is_no_code_and_counts(owner, gone):
    _, key = _tv(owner)
    code = _code(key)
    _run(f"UPDATE tv_codes SET {gone}")
    for _ in range(5):
        r = owner.post("/api/tvs/approve", json={"code": code})
        assert (r.status_code, r.json()["detail"]) == (404, "No such code")
    assert owner.post("/api/tvs/approve", json={"code": code}).status_code == 429


@pytest.mark.parametrize("address", ["/api/tvs/approve", "/api/tvs/accounts/approve"])
def test_a_wrong_code_still_counts_after_one_of_the_other_kind(owner, address):
    _, key = _tv(owner)
    codes = {"/api/tvs/approve": _code(key), "/api/tvs/accounts/approve": _anyone().post("/api/tv/hello", json={}).json()["code"]}
    for n in range(5):
        assert owner.post(address, json={"code": codes[address]}).status_code == 409, n
        assert owner.post(address, json={"code": "222222"}).status_code == 404, n
    assert owner.post(address, json={"code": "222222"}).status_code == 429


def test_an_account_code_works_once(owner):
    _, key = _tv(owner)
    code = _code(key)
    assert _approve(owner, code).status_code == 200
    assert _approve(_signed_in("Eddie"), code).status_code == 404
    assert len(_run("SELECT 1 FROM tv_accounts")) == 1


def test_adding_again_clears_the_pin_and_opens_a_shut_one(owner):
    from nasby import db, tv
    _, key = _tv(owner)
    eddie = _signed_in("Eddie")
    _add(eddie, key)
    first = _listed(key).json()[0]["id"]
    _run("UPDATE tv_accounts SET pin_hash = 'x', pin_fails = 5, shut = true")
    assert (_listed(key).json()[0]["pin"], _listed(key).json()[0]["shut"]) == (True, True)
    _add(eddie, key)
    row = _run("SELECT * FROM tv_accounts")
    assert len(row) == 1 and (row[0]["id"], row[0]["pin_hash"], row[0]["pin_fails"], row[0]["shut"]) == (first, None, 0, False)
    with db.connect() as c:
        assert row[0]["pw_mark"] == tv.pw_mark(c, IDS["Eddie"]) != tv.pw_mark(c, None)


@pytest.mark.parametrize("change", ["turned_off = true", "ends_on = %s", "pw_hash = pw_hash || '0'", "gone"])
def test_an_account_that_ended_leaves_the_tv(owner, change):
    _, key = _tv(owner)
    _add(owner, key, account=IDS["Vera"])
    before = _run("SELECT pw_hash FROM users WHERE id = %s", IDS["Vera"])[0]["pw_hash"]
    if change == "gone":
        _run("UPDATE tv_accounts SET user_id = 999999")
    else:
        args = [date.today() - timedelta(days=1)] if "%s" in change else []
        _run(f"UPDATE users SET {change} WHERE id = %s", *args, IDS["Vera"])
    try:
        assert _listed(key).json() == []
        assert not _run("SELECT 1 FROM tv_accounts")
    finally:
        _run("UPDATE users SET pw_hash = %s WHERE id = %s", before, IDS["Vera"])


def test_what_each_sees_in_tvs(owner):
    (a, akey), (b, bkey) = _tv(owner, "Living room"), _tv(owner, "Bedroom")
    _add(owner, akey)
    _add(_signed_in("Eddie"), akey)
    _add(owner, bkey, account=IDS["Streaming"])
    got = _tvs(owner)
    assert [(t["id"], t["name"]) for t in got] == [(b, "Bedroom"), (a, "Living room")]
    assert set(got[0]) == {"id", "name", "last_seen", "accounts"} and set(got[0]["accounts"][0]) == {"id", "display", "mine"}
    assert [(x["display"], x["mine"]) for x in got[1]["accounts"]] == [("Owner", True), ("Eddie", False)]
    ada = _tvs(_signed_in("Ada"))
    assert [(t["id"], [x["display"] for x in t["accounts"]]) for t in ada] == [(b, ["Streaming"]), (a, ["Eddie"])]
    assert "Owner" not in str(ada)
    eddie = _tvs(_signed_in("Eddie"))
    assert [(t["id"], [(x["display"], x["mine"]) for x in t["accounts"]]) for t in eddie] == [(a, [("Eddie", True)])]
    assert _tvs(_signed_in("Vera")) == []
    assert _anyone().get("/api/tvs").status_code == 401


def test_a_tv_that_hasnt_fetched_its_key_isnt_listed(owner):
    got = _anyone().post("/api/tv/hello", json={}).json()
    tid = owner.post("/api/tvs/approve", json={"code": got["code"]}).json()["id"]
    assert _tvs(owner) == []
    assert owner.delete(f"/api/tvs/{tid}").status_code == 404


def test_removing(owner):
    (a, akey), (b, bkey) = _tv(owner, "Living room"), _tv(owner, "Bedroom")
    eddie, ada = _signed_in("Eddie"), _signed_in("Ada")
    _add(owner, akey)
    _add(eddie, akey)
    _add(owner, akey, account=IDS["Vera"])
    _add(owner, bkey, account=IDS["Vera"])
    on = {(x["tv_id"], x["user_id"]): x["id"] for x in _run("SELECT * FROM tv_accounts")}
    mine, owners, veras, away = on[a, IDS["Eddie"]], on[a, None], on[a, IDS["Vera"]], on[b, IDS["Vera"]]

    assert eddie.delete(f"/api/tvs/{a}").status_code == 403
    # another's on a TV it's on, and also a number that's nobody's: the same answer
    for ta in (owners, veras, away, 999999):
        assert eddie.delete(f"/api/tvs/{a}/accounts/{ta}").status_code == 403, ta
    # a TV it isn't on and one that doesn't exist: the same answer
    said = [eddie.delete(f"/api/tvs/{t}/accounts/{ta}") for t, ta in ((b, away), (999999, mine), (10 ** 30, 10 ** 30))]
    assert {(r.status_code, r.text) for r in said} == {(404, said[0].text)}
    assert len(_run("SELECT 1 FROM tv_accounts")) == 4

    # an Admin isn't the owner: the owner's is, to an Admin, not there
    assert ada.delete(f"/api/tvs/{a}/accounts/{owners}").status_code == 404
    assert ada.delete(f"/api/tvs/{a}/accounts/{away}").status_code == 404

    assert eddie.delete(f"/api/tvs/{a}/accounts/{mine}").status_code == 204
    assert _log()[-1] == 'An account was removed from Apple TV "Living room"'
    assert eddie.delete(f"/api/tvs/{a}/accounts/{mine}").status_code == 404      # it isn't on that TV any more
    assert ada.delete(f"/api/tvs/{a}/accounts/{veras}").status_code == 204
    assert owner.delete(f"/api/tvs/{a}/accounts/{owners}").status_code == 204
    assert _listed(akey).json() == []

    _run("INSERT INTO tv_sessions (token_hash, ta_id, expires_at) VALUES ('h', %s, now() + interval '1 day')", away)
    assert ada.delete(f"/api/tvs/{b}").status_code == 204
    assert _log()[-1] == 'Apple TV "Bedroom" removed'
    assert _listed(bkey).status_code == 401 and _listed(akey).status_code == 200
    assert not _run("SELECT 1 FROM tv_accounts") and not _run("SELECT 1 FROM tv_sessions")
    assert ada.delete(f"/api/tvs/{b}").status_code == 404


def test_a_new_code_takes_the_place_of_the_one_before(owner):
    (_, akey), (_, bkey) = _tv(owner, "Living room"), _tv(owner, "Bedroom")
    other = _code(bkey)
    codes = [_code(akey) for _ in range(6)]                  # _code asserts 200: never "too many" for a TV's own
    assert len(_run("SELECT 1 FROM tv_codes")) == 2          # one each, and another TV's is left alone
    r = _approve(owner, codes[0])
    assert (r.status_code, r.json()["detail"]) == (404, "No such code")
    assert _approve(owner, codes[-1]).status_code == 200
    assert _approve(owner, other).status_code == 200


def test_account_codes_and_codes_for_new_tvs_dont_count_against_each_other(owner):
    from nasby import db, tv
    _, key = _tv(owner)
    _code(key)
    for _ in range(5):                                       # all from the address the TV asked from too
        assert _anyone().post("/api/tv/hello", json={}).status_code == 200
    assert _anyone().post("/api/tv/hello", json={}).status_code == 429
    _run("DELETE FROM tv_codes")
    with db.connect() as c:
        for i in range(50):
            tv.new_code(c, "tv", f"192.0.2.{i}")
    assert _approve(owner, _code(key)).status_code == 200    # a flood of the anonymous ones doesn't reach an approved TV


def _while_being_removed(tid, ask):
    """What `ask` answers when it arrives while the TV is being removed: the removal has the TV's row, the call has to
    wait for it, and then the removal goes on to what hangs on the TV. Taken in another order, the two lock each other."""
    import psycopg

    from nasby import db
    said, errors = [], []

    def go():
        try:
            said.append(ask())
        except Exception as e:                               # the test client passes on what the server raised
            errors.append(e)

    with db.connect() as removal:
        thread = threading.Thread(target=go)
        with removal.transaction():
            removal.execute("SELECT 1 FROM tvs WHERE id = %s FOR UPDATE", (tid,))
            thread.start()
            until = time.monotonic() + 10
            while not _run("SELECT 1 FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"):
                assert time.monotonic() < until and thread.is_alive(), "the call never waited for the removal"
                time.sleep(0.02)
            try:
                removal.execute("DELETE FROM tvs WHERE id = %s", (tid,))
            except psycopg.errors.DeadlockDetected as e:
                errors.append(e)
                raise
        thread.join(10)
    assert not errors, errors
    return said[0]


def test_adding_an_account_while_the_tv_is_removed(owner):
    tid, key = _tv(owner)
    code = _code(key)
    r = _while_being_removed(tid, lambda: _approve(owner, code))
    assert (r.status_code, r.json()["detail"]) == (404, "No such code")
    assert not _run("SELECT 1 FROM tv_accounts") and not _run("SELECT 1 FROM tvs")


def test_asking_for_a_code_while_the_tv_is_removed(owner):
    tid, key = _tv(owner)
    _code(key)
    r = _while_being_removed(tid, lambda: _anyone().post("/api/tv/accounts/code", json={}, headers={"X-Nasby-TV-Key": key}))
    assert (r.status_code, r.json()) == (401, NOT_APPROVED)
    assert not _run("SELECT 1 FROM tv_codes")
