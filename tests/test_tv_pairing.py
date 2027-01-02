"""How an Apple TV gets in: it shows a code, the owner or an Admin approves it, and it gets its own key, once."""
import re
import threading

import pytest
from conftest import client, reset_db

PW = "Another-Horse-42-Battery"
ENDED = {"detail": "This code has ended"}


@pytest.fixture(scope="module")
def owner():
    reset_db()
    cl = client(())
    for name, level in (("Ada", "admin"), ("Eddie", "editor")):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, "level": level, "everything": True})
        assert r.status_code == 200, r.text
    return cl


@pytest.fixture(autouse=True)
def afresh(owner):
    from nasby import auth
    auth.reset_limits()
    _run("DELETE FROM tv_codes")
    _run("DELETE FROM tvs")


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


def _hello(tv=None):
    r = (tv or _anyone()).post("/api/tv/hello", json={})
    assert r.status_code == 200, r.text
    return r.json()


def _wait(token, tv=None):
    return (tv or _anyone()).get("/api/tv/wait", headers={"X-Nasby-TV-Wait": token})


def _approve(who, code, name="Living room"):
    return who.post("/api/tvs/approve", json={"code": code, "name": name})


def test_hello_gives_a_code_and_nothing_else():
    got = _hello()
    assert set(got) == {"code", "wait", "expires_in"}
    assert re.fullmatch(r"[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{6}", got["code"])
    assert got["expires_in"] == 600


def test_wait_is_202_until_approved_then_gives_the_key_once(owner):
    got = _hello()
    r = _wait(got["wait"])
    assert (r.status_code, r.json()) == (202, {"waiting": True})
    a = _approve(owner, got["code"])
    assert a.status_code == 200, a.text
    assert a.json()["name"] == "Living room" and set(a.json()) == {"id", "name"}
    r = _wait(got["wait"])
    assert r.status_code == 200 and set(r.json()) == {"key", "name"} and r.json()["name"] == "Living room"
    from nasby import db, tv
    with db.connect() as c:
        assert tv.tv_by_key(c, r.json()["key"])["id"] == a.json()["id"]          # seen with it
        assert tv.tv_by_key(c, got["wait"]) is None and tv.tv_by_key(c, "") is None
    r2 = _wait(got["wait"])
    assert (r2.status_code, r2.json()) == (410, ENDED)


def _listed(key):
    return _anyone().get("/api/tv/accounts", headers={"X-Nasby-TV-Key": key})


def test_a_tv_that_never_got_its_key_fetches_another(owner):
    got = _hello()
    assert _approve(owner, got["code"]).status_code == 200
    first = _wait(got["wait"]).json()["key"]          # the reply the TV never got
    r = _wait(got["wait"])
    assert r.status_code == 200 and set(r.json()) == {"key", "name"} and r.json()["key"] != first
    old = _listed(first)
    assert (old.status_code, old.json()) == (401, {"detail": "This Apple TV isn't approved"})
    assert _listed(r.json()["key"]).status_code == 200          # the TV has been seen now
    again = _wait(got["wait"])
    assert (again.status_code, again.json()) == (410, ENDED)
    assert _listed(r.json()["key"]).status_code == 200 and len(_run("SELECT 1 FROM tvs")) == 1


def test_a_wait_nobody_gave_out_has_ended():
    for token in ("", "nonsense", "x" * 500):
        r = _wait(token)
        assert (r.status_code, r.json()) == (410, ENDED)


def test_only_hashes_are_kept(owner):
    got = _hello()
    def kept():
        return str(_run("SELECT * FROM tv_codes")) + str(_run("SELECT * FROM tvs"))
    assert got["code"] not in kept() and got["wait"] not in kept()
    assert _approve(owner, got["code"]).status_code == 200
    assert got["code"] not in kept() and got["wait"] not in kept()
    key = _wait(got["wait"]).json()["key"]
    assert all(secret not in kept() for secret in (got["code"], got["wait"], key))


def test_an_editor_cant_approve():
    got = _hello()
    assert _approve(_signed_in("Eddie"), got["code"]).status_code == 403
    assert _approve(_anyone(), got["code"]).status_code == 401
    assert not _run("SELECT 1 FROM tvs")


def test_an_admin_can():
    got = _hello()
    assert _approve(_signed_in("Ada"), got["code"]).status_code == 200
    assert _run("SELECT approved_by FROM tvs")[0]["approved_by"] == _run("SELECT id FROM users WHERE name = 'Ada'")[0]["id"]


def test_the_log_says_which_tv(owner):
    assert _approve(owner, _hello()["code"]).status_code == 200
    line = _run("SELECT kind, detail FROM activity WHERE detail LIKE 'Apple TV%%' ORDER BY id DESC LIMIT 1")[0]
    assert (line["kind"], line["detail"]) == ("security", 'Apple TV "Living room" approved')


def test_a_tv_without_a_name_is_called_apple_tv(owner):
    assert _approve(owner, _hello()["code"], "   ").json()["name"] == "Apple TV"


def test_a_code_typed_in_small_letters_counts(owner):
    got = _hello()
    assert _approve(owner, f" {got['code'].lower()} ").status_code == 200


def test_a_code_ends_after_ten_minutes(owner):
    got = _hello()
    _run("UPDATE tv_codes SET expires_at = now() - interval '1 second'")
    r = _approve(owner, got["code"])
    assert (r.status_code, r.json()["detail"]) == (404, "No such code")
    assert _wait(got["wait"]).status_code == 410
    assert not _run("SELECT 1 FROM tvs")


def test_an_approval_in_the_last_second_still_reaches_the_tv(owner):
    got = _hello()
    _run("UPDATE tv_codes SET expires_at = now() + interval '2 seconds'")
    assert _approve(owner, got["code"]).status_code == 200
    assert _run("SELECT expires_at > now() + interval '9 minutes' AS later FROM tv_codes")[0]["later"]


def test_a_code_works_once(owner):
    got = _hello()
    assert _approve(owner, got["code"]).status_code == 200
    r = _approve(owner, got["code"])
    assert (r.status_code, r.json()["detail"]) == (404, "No such code")
    assert len(_run("SELECT 1 FROM tvs")) == 1


def test_two_approvals_at_once_make_one_tv(owner):
    got, both, said = _hello(), [owner, _signed_in("Ada")], []
    together = threading.Barrier(2)
    def go(who):
        together.wait()
        said.append(_approve(who, got["code"]).status_code)
    threads = [threading.Thread(target=go, args=(w,)) for w in both]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(said) == [200, 404]
    assert len(_run("SELECT 1 FROM tvs")) == 1


def test_five_wrong_codes_lock_the_address(owner):
    from nasby import auth
    got = _hello()
    for _ in range(5):
        assert _approve(owner, "222222").status_code == 404
    assert _approve(owner, got["code"]).status_code == 429
    auth.reset_limits()


def test_a_code_survives_a_restart():
    got = _hello()
    assert _approve(client(()), got["code"]).status_code == 200


def test_at_most_five_open_codes_from_one_address():
    for _ in range(5):
        _hello()
    assert _anyone().post("/api/tv/hello", json={}).status_code == 429
    _run("UPDATE tv_codes SET expires_at = now() - interval '1 second'")
    _hello()                                             # ended ones make room, and are gone
    assert len(_run("SELECT 1 FROM tv_codes")) == 1


def test_at_most_fifty_open_codes_in_all():
    from nasby import db, tv
    with db.connect() as c:
        for i in range(50):
            tv.new_code(c, "tv", f"192.0.2.{i}")
    assert _anyone().post("/api/tv/hello", json={}).status_code == 429
    assert len(_run("SELECT 1 FROM tv_codes")) == 50
    _run("UPDATE tv_codes SET used_at = now() WHERE ip = '192.0.2.0'")      # a used one isn't waiting any more
    _hello()


def test_last_seen_is_written_at_most_every_five_minutes(owner):
    from nasby import db, tv
    got = _hello()
    assert _approve(owner, got["code"]).status_code == 200
    key = _wait(got["wait"]).json()["key"]

    def seen_after(ago):
        _run("UPDATE tvs SET last_seen = now() - %s * interval '1 minute'", ago)
        before = _run("SELECT last_seen FROM tvs")[0]["last_seen"]
        with db.connect() as c:
            assert tv.tv_by_key(c, key)
        return _run("SELECT last_seen FROM tvs")[0]["last_seen"] != before

    assert not seen_after(4) and seen_after(6)
    _run("UPDATE tvs SET last_seen = NULL")
    with db.connect() as c:
        tv.tv_by_key(c, key)
    assert _run("SELECT last_seen FROM tvs")[0]["last_seen"]


def test_of_two_fetches_at_once_one_key_is_good(owner):
    for _ in range(5):                                   # the two don't meet every time
        _run("DELETE FROM tv_codes")
        got, said = _hello(), []
        assert _approve(owner, got["code"]).status_code == 200
        together, tvs = threading.Barrier(2), [_anyone(), _anyone()]

        def go(cl):
            together.wait()
            r = _wait(got["wait"], cl)
            said.append((r.status_code, r.json().get("key")))

        threads = [threading.Thread(target=go, args=(cl,)) for cl in tvs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert [s for s, _ in said] == [200, 200]
        assert sorted(_listed(k).status_code for _, k in said) == [200, 401]


def test_a_tv_nobody_came_for_is_cleared_away(owner):
    assert _approve(owner, _hello()["code"]).status_code == 200
    _run("UPDATE tv_codes SET expires_at = now() - interval '1 second'")
    _run("UPDATE tvs SET created_at = now() - interval '11 minutes'")
    _hello()
    assert not _run("SELECT 1 FROM tvs")


def test_a_tv_token_is_no_session(owner):
    from nasby import auth, db
    before = len(_run("SELECT 1 FROM sessions"))
    got = _hello()
    assert _approve(owner, got["code"]).status_code == 200
    key = _wait(got["wait"]).json()["key"]
    with db.connect() as c:
        assert auth.session_user(c, key) is None
    assert len(_run("SELECT 1 FROM sessions")) == before
    cl = _anyone()
    cl.cookies.set(auth.COOKIE, key)
    assert cl.get("/api/me").status_code == 401
