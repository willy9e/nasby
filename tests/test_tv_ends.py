"""Access on an Apple TV ends when it ends anywhere else: at the next request, and for good."""
import os
import shutil
import subprocess
import threading
import time
from datetime import date, timedelta
from itertools import count

import pytest
from conftest import TEST_PASSWORD, client, reset_db
from test_tv_accounts import IDS, PEOPLE, PW, _add, _anyone, _listed, _log, _run, _signed_in, _tv, _tvs, _while_being_removed
from test_tv_open import _history, _open, _watching

NEW_PW = "Quiet-Orchard-91-Lantern"
NUMBERS = count(1)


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


@pytest.fixture()
def temp(owner):
    """An account of this test's own, as it'll be turned off, deleted or given another password: (its number, its name)."""
    name = f"Temp{next(NUMBERS)}"
    r = owner.post("/api/accounts", json={"name": name, "password": PW, "level": "viewer", "everything": True})
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    yield uid, name
    owner.delete(f"/api/accounts/{uid}")


def _on(owner, uid, tv_name="Living room"):
    """Signed in on a new TV as this account (None: the owner): (the TV's number, its key, the account's number there, the sign-in)."""
    tid, key = _tv(owner, tv_name)
    _add(owner, key, account="owner" if uid is None else uid)
    ta = _run("SELECT id FROM tv_accounts WHERE tv_id = %s AND user_id IS NOT DISTINCT FROM %s", tid, uid)[0]["id"]
    cl = _watching(key, ta)
    assert cl.get("/api/library").status_code == 200
    return tid, key, ta, cl


def _rows(uid):
    """What's kept of an account's place on TVs, looked at before any TV has asked again."""
    return _run("SELECT tv_id FROM tv_accounts WHERE user_id IS NOT DISTINCT FROM %s ORDER BY tv_id", uid)


def _over(key, cl, uid):
    assert _rows(uid) == []
    assert cl.get("/api/library").status_code == 401
    assert _listed(key).json() == []


def test_removing_the_tv(owner, temp):
    tid, key, _, cl = _on(owner, temp[0])
    assert owner.delete(f"/api/tvs/{tid}").status_code == 204
    assert cl.get("/api/library").status_code == 401 and _listed(key).status_code == 401


def test_removing_the_account_from_the_tv(owner, temp):
    tid, key, ta, cl = _on(owner, temp[0])
    assert owner.delete(f"/api/tvs/{tid}/accounts/{ta}").status_code == 204
    _over(key, cl, temp[0])


def test_turning_the_account_off(owner, temp):
    (_, key, _, cl), (_, other, _, second) = _on(owner, temp[0]), _on(owner, temp[0], "Bedroom")
    assert owner.put(f"/api/accounts/{temp[0]}", json={"disabled": True}).status_code == 200
    _over(key, cl, temp[0])
    _over(other, second, temp[0])
    assert owner.put(f"/api/accounts/{temp[0]}", json={"disabled": False}).status_code == 200
    assert _listed(key).json() == [] and cl.get("/api/library").status_code == 401          # on again isn't on the TV again


def test_the_account_ran_out(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    _run("UPDATE users SET ends_on = %s WHERE id = %s", date.today() - timedelta(days=1), temp[0])          # the day passed: nothing else is called
    assert cl.get("/api/library").status_code == 401
    assert _rows(temp[0]) == [] and _listed(key).json() == []


def test_a_last_day_that_is_past_ends_it_at_once(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    assert owner.put(f"/api/accounts/{temp[0]}", json={"ends_on": str(date.today() - timedelta(days=1))}).status_code == 200
    _over(key, cl, temp[0])


def test_a_later_last_day_doesnt_bring_back_one_that_ran_out(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    _run("UPDATE users SET ends_on = %s WHERE id = %s", date.today() - timedelta(days=1), temp[0])          # no TV asked meanwhile
    assert owner.put(f"/api/accounts/{temp[0]}", json={"ends_on": str(date.today() + timedelta(days=30))}).status_code == 200
    _over(key, cl, temp[0])


def test_other_changes_leave_it_on_the_tv(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    for body in ({"display": "Somebody"}, {"level": "editor"}, {"ends_on": str(date.today() + timedelta(days=30))}, {"disabled": False}):
        assert owner.put(f"/api/accounts/{temp[0]}", json=body).status_code == 200, body
    assert cl.get("/api/library").status_code == 200 and len(_listed(key).json()) == 1


def test_deleting_the_account(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    assert owner.delete(f"/api/accounts/{temp[0]}").status_code == 200
    _over(key, cl, temp[0])


def test_changing_its_password(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    assert owner.put(f"/api/accounts/{temp[0]}", json={"password": NEW_PW}).status_code == 200
    _over(key, cl, temp[0])


def test_changing_its_own_password(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    r = _signed_in(temp[1]).post("/api/me/password", json={"current_password": PW, "password": NEW_PW})
    assert r.status_code == 200, r.text
    _over(key, cl, temp[0])


def test_sign_out_everywhere(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    _, vkey, _, vera = _on(owner, IDS["Vera"], "Bedroom")
    assert owner.post(f"/api/accounts/{temp[0]}/signout").status_code == 200
    _over(key, cl, temp[0])
    assert vera.get("/api/library").status_code == 200 and len(_listed(vkey).json()) == 1          # nobody else's


def test_sign_out_all_others(owner, temp):
    _, key, _, cl = _on(owner, temp[0])
    _, vkey, _, vera = _on(owner, IDS["Vera"], "Bedroom")
    phone = _signed_in(temp[1])
    one = phone.get("/api/me/sessions").json()[0]["id"]
    assert phone.post(f"/api/me/sessions/{one}/end").status_code == 200          # one browser isn't everywhere
    assert cl.get("/api/library").status_code == 200
    assert phone.post("/api/me/sessions/others/end").status_code == 200
    _over(key, cl, temp[0])
    assert vera.get("/api/library").status_code == 200 and len(_listed(vkey).json()) == 1


def test_the_owner_signs_out_their_other_browsers(owner):
    _, key, _, cl = _on(owner, None)
    _, vkey, _, vera = _on(owner, IDS["Vera"], "Bedroom")
    assert owner.post("/api/me/sessions/others/end").status_code == 200
    _over(key, cl, None)
    assert vera.get("/api/library").status_code == 200 and len(_listed(vkey).json()) == 1          # their own, not the others'


def test_sign_out_every_other_browser_of_everybody(owner):
    """Security's own button signs every account out, so no TV keeps any of them."""
    _, key, _, cl = _on(owner, None)
    _, vkey, _, vera = _on(owner, IDS["Vera"], "Bedroom")
    assert owner.post("/api/security/sessions/others/end").status_code == 200
    _over(key, cl, None)
    _over(vkey, vera, IDS["Vera"])
    assert len(_tvs(owner)) == 2          # the TVs themselves stay


def _change_owners_password(owner, was, now):
    r = owner.post("/api/settings/password", json={"current_password": was, "password": now})
    assert r.status_code == 200, r.text


def test_the_owners_new_password_takes_everybody_off_every_tv(owner):
    tid, key, _, cl = _on(owner, None)
    _add(owner, key, account=IDS["Eddie"])
    eddie = _watching(key, _rows_of(IDS["Eddie"]))
    assert eddie.get("/api/library").status_code == 200
    _change_owners_password(owner, TEST_PASSWORD, NEW_PW)
    try:
        assert _run("SELECT 1 FROM tv_accounts") == []
        assert cl.get("/api/library").status_code == eddie.get("/api/library").status_code == 401
        assert _listed(key).json() == []
        assert [(t["id"], t["accounts"]) for t in _tvs(owner)] == [(tid, [])]          # the TV itself stays approved
    finally:
        _change_owners_password(owner, NEW_PW, TEST_PASSWORD)


def _rows_of(uid):
    """An account's number on the one TV it's on."""
    return _run("SELECT id FROM tv_accounts WHERE user_id = %s", uid)[0]["id"]


# ---------------------------------------------------------------- the log, after a sign-out or a new password
def _two_tvs(owner, temp):
    """The owner on both, Vera and this test's own account on the first, Vera on the second too; nothing written down yet."""
    _, key, _, _ = _on(owner, None)
    _, other, _, _ = _on(owner, None, "Bedroom")
    for k, uid in ((key, IDS["Vera"]), (key, temp), (other, IDS["Vera"])):
        _add(owner, k, account=uid)
    _run("DELETE FROM activity")
    _run("DELETE FROM tv_activity")


def _tv_lines(who):
    return sorted(r["detail"] for r in _history(who)["rows"] if "Apple TV" in r["detail"])


OWNERS = sorted(f'The owner\'s account was removed from Apple TV "{name}"' for name in ("Living room", "Bedroom"))
EVERYBODY = ["2 accounts left 2 Apple TVs"]


@pytest.mark.parametrize("how, others, owners", [
    ("sign out every browser", EVERYBODY, OWNERS),
    ("owner's new password", EVERYBODY, OWNERS),
    ("owner's own others", [], OWNERS),
    ("sign an account out", ["1 account left 2 Apple TVs"], []),
    ("account's new password", ["1 account left 2 Apple TVs"], []),
    ("its own new password", ["1 account left 2 Apple TVs"], []),
    ("its own others", ["1 account left 2 Apple TVs"], []),
])
def test_the_log_says_who_left_by_a_sign_out_or_a_new_password(owner, temp, how, others, owners):
    """With no other browser open: the TVs lose the accounts, and that's written all the same. An Admin reads nothing of the owner."""
    _two_tvs(owner, temp[0])
    vera, ada = IDS["Vera"], _signed_in("Ada")
    _run("DELETE FROM sessions WHERE user_id IS NOT DISTINCT FROM %s", vera)
    phone = _signed_in("Vera") if how.startswith("its own") else None
    if how == "sign out every browser":
        assert owner.post("/api/security/sessions/others/end").status_code == 200
        ada = _signed_in("Ada")          # everybody was signed out
    elif how == "owner's new password":
        _change_owners_password(owner, TEST_PASSWORD, NEW_PW)
        ada = _signed_in("Ada")          # everybody was signed out
    elif how == "owner's own others":
        assert owner.post("/api/me/sessions/others/end").status_code == 200
    elif how == "sign an account out":
        assert owner.post(f"/api/accounts/{vera}/signout").status_code == 200
    elif how == "account's new password":
        assert owner.put(f"/api/accounts/{vera}", json={"password": NEW_PW}).status_code == 200
    elif how == "its own new password":
        assert phone.post("/api/me/password", json={"current_password": PW, "password": NEW_PW}).status_code == 200
    else:
        assert phone.post("/api/me/sessions/others/end").status_code == 200
    try:
        assert _tv_lines(owner) == sorted(others + owners)
        assert _tv_lines(ada) == others
        assert _history(ada, "Apple TV")["total"] == len(others) and _history(ada, "owner's")["total"] == 0
    finally:
        if how == "owner's new password":
            _change_owners_password(owner, NEW_PW, TEST_PASSWORD)
        _run("UPDATE users SET pw_hash = (SELECT pw_hash FROM users WHERE id = %s) WHERE id = %s", IDS["Eddie"], vera)          # PW again


def test_no_line_when_nobody_was_on_a_tv(owner, temp):
    _tv(owner)
    _run("DELETE FROM activity")
    _run("DELETE FROM tv_activity")
    assert owner.post("/api/security/sessions/others/end").status_code == 200
    assert owner.post(f"/api/accounts/{temp[0]}/signout").status_code == 200
    assert _log() == []


def test_approving_again_ends_the_sign_ins_from_before(owner, temp):
    """A new password with no TV asking in between, then approved again: the old cookie would be in, without a PIN."""
    _, key, ta, cl = _on(owner, temp[0])
    assert cl.put("/api/tv/pin", json={"pin": "4071"}).status_code == 204
    _run("UPDATE users SET pw_hash = pw_hash || '0' WHERE id = %s", temp[0])
    _add(owner, key, account=temp[0])
    assert _run("SELECT count(*) AS n FROM tv_sessions")[0]["n"] == 0
    assert cl.get("/api/library").status_code == 401
    assert _open(key, ta)[1].status_code == 200


def test_the_list_of_tvs_has_no_account_that_ended(owner, temp):
    _on(owner, temp[0])
    assert [a["display"] for a in _tvs(owner)[0]["accounts"]] == [temp[1]]
    _run("UPDATE users SET turned_off = true WHERE id = %s", temp[0])          # behind its back
    assert _tvs(owner)[0]["accounts"] == []


def test_a_password_changed_behind_its_back(owner, temp):
    from nasby import auth
    _, key, _, cl = _on(owner, temp[0])
    _run("UPDATE users SET pw_hash = %s WHERE id = %s", auth.hash_password(NEW_PW), temp[0])          # as an older version would
    assert cl.get("/api/library").status_code == 401
    assert _rows(temp[0]) == [] and _listed(key).json() == []


def test_a_playing_movie_stops_at_the_next_piece(owner):
    from nasby import config, db, player, scanner
    folder = f"{config.DATA_ROOT}/Movies"
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x120:r=10:d=30", "-c:v", "mpeg4", f"{folder}/Film.mkv"], check=True, timeout=120)
    try:
        with db.connect() as c:
            film = scanner.index_one(c, "Movies/Film.mkv")
            c.execute("UPDATE items SET status = 'done' WHERE id = %s", (film,))
        tid, _, ta, cl = _on(owner, IDS["Vera"])
        r = cl.post(f"/api/play/{film}/start", json={})
        assert r.status_code == 200, r.text
        url = r.json()["url"]
        assert cl.get(url).status_code == 200
        piece = url.rsplit("/", 1)[0] + "/00000.ts"
        ranged = [(piece, "bytes=0-99"), (f"/api/file/{film}", "bytes=5-9")]
        for address, part in ranged:
            assert cl.get(address, headers={"Range": part}).status_code == 206, address
        assert owner.delete(f"/api/tvs/{tid}/accounts/{ta}").status_code == 204
        for address, part in ranged:
            assert cl.get(address, headers={"Range": part}).status_code == 401, address
    finally:
        with player._lock:
            for sid in list(player._sessions):
                player._stop(sid)
        _run("DELETE FROM items WHERE path = 'Movies/Film.mkv'")
        shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------- at the same moment
@pytest.mark.parametrize("how", ["turned off", "deleted", "signed out"])
def test_ending_an_account_while_its_tv_is_removed(owner, temp, how):
    tid = _on(owner, temp[0])[0]
    url = f"/api/accounts/{temp[0]}"
    ask = {"turned off": lambda: owner.put(url, json={"disabled": True}), "deleted": lambda: owner.delete(url), "signed out": lambda: owner.post(url + "/signout")}[how]
    assert _while_being_removed(tid, ask).status_code == 200
    assert _run("SELECT 1 FROM tvs") == _rows(temp[0]) == []


def test_an_account_turned_off_while_its_approval_waits(owner, temp):
    """The approval looked at the account, then had to wait for the TV: by then it was turned off."""
    from nasby import db
    tid, key = _tv(owner)
    code = _anyone().post("/api/tv/accounts/code", json={}, headers={"X-Nasby-TV-Key": key}).json()["code"]
    said, errors = [], []

    def go():
        try:
            said.append(owner.post("/api/tvs/accounts/approve", json={"code": code, "account": temp[0]}))
        except Exception as e:
            errors.append(e)

    with db.connect() as other:
        thread = threading.Thread(target=go)
        with other.transaction():
            other.execute("SELECT 1 FROM tvs WHERE id = %s FOR UPDATE", (tid,))
            thread.start()
            until = time.monotonic() + 10
            while not _run("SELECT 1 FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"):
                assert time.monotonic() < until and thread.is_alive(), "the approval never waited"
                time.sleep(0.02)
            _run("UPDATE users SET turned_off = true WHERE id = %s", temp[0])
        thread.join(10)
    assert not errors, errors
    assert (said[0].status_code, said[0].json()["detail"]) == (404, "No such account")
    assert _rows(temp[0]) == []


def test_a_rename_that_fails_says_that_the_tvs_lost_the_account(owner, temp, monkeypatch):
    from nasby import organize
    _, key, _, cl = _on(owner, temp[0])

    def refuse(*a, **k):
        k["along"]()          # as a move does that gets as far as noting it
        raise OSError(13, "Permission denied")

    with monkeypatch.context() as m:
        m.setattr(organize, "move", refuse)
        r = owner.put(f"/api/accounts/{temp[0]}", json={"name": temp[1] + "b", "password": NEW_PW})
    assert r.status_code == 409
    assert r.json()["detail"] == (f"The folder Users/{temp[1]} couldn't be renamed on the NAS (Permission denied), so the account wasn't changed. "
                                  "It was taken off its Apple TVs, though: approve it there again.")
    _over(key, cl, temp[0])


# ---------------------------------------------------------------- what's written down
def test_the_log_says_so(owner, temp):
    tid, _, ta, _ = _on(owner, temp[0])
    assert owner.delete(f"/api/tvs/{tid}/accounts/{ta}").status_code == 204
    assert owner.delete(f"/api/tvs/{tid}").status_code == 204
    assert _log() == ['Apple TV "Living room" approved', 'An account was added to Apple TV "Living room"',
                      'An account was removed from Apple TV "Living room"', 'Apple TV "Living room" removed']
    seen = [r["detail"] for r in _history(_signed_in("Ada"))["rows"] if "Apple TV" in r["detail"]]
    assert sorted(seen) == sorted(_log()) and temp[1] not in str(seen)
    assert _signed_in(temp[1]).get("/api/activity").status_code == 403


@pytest.mark.parametrize("name", ["Vera", "Owner"])
def test_a_shut_line_is_about_the_account_it_shut(owner, name):
    _, key, ta, cl = _on(owner, None if name == "Owner" else IDS[name])
    assert cl.put("/api/tv/pin", json={"pin": "4071"}).status_code == 204
    for _ in range(5):
        _open(key, ta, "0000")
    kept = "tv_activity" if name == "Owner" else "activity"
    assert _run(f"SELECT who FROM {kept} WHERE detail LIKE '%%wrong PINs'") == [{"who": "" if name == "Owner" else name}]


def test_an_admin_reads_nothing_of_the_owner_on_a_tv(owner):
    tid, key, ta, cl = _on(owner, None)          # added
    assert owner.delete(f"/api/tvs/{tid}/accounts/{ta}").status_code == 204          # removed
    _add(owner, key)
    ta = _run("SELECT id FROM tv_accounts")[0]["id"]
    assert _watching(key, ta).delete("/api/tv/me").status_code == 204          # left
    _add(owner, key, account="owner")
    ta = _run("SELECT id FROM tv_accounts")[0]["id"]
    assert _watching(key, ta).put("/api/tv/pin", json={"pin": "4071"}).status_code == 204
    for _ in range(5):
        _open(key, ta, "0000")          # shut
    added, removed = 'The owner\'s account was added to Apple TV "Living room"', 'The owner\'s account was removed from Apple TV "Living room"'
    shut = 'The owner\'s account on Apple TV "Living room" was shut after five wrong PINs'
    mine = [r["detail"] for r in _history(owner)["rows"] if "Apple TV" in r["detail"]]
    assert mine == [shut, added, removed, added, removed, added, 'Apple TV "Living room" approved']
    ada = _signed_in("Ada")
    assert [r["detail"] for r in _history(ada)["rows"] if "Apple TV" in r["detail"]] == ['Apple TV "Living room" approved']
    for q, n in (("Apple TV", 1), ("added", 0), ("removed", 0), ("wrong PIN", 0), ("owner's", 0)):
        assert _history(ada, q)["total"] == n, q
