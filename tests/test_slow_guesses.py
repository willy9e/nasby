"""Wrong passwords that come slowly, a few in each of the worker's rounds, raise an alert too: one for a whole run of them.
A run ends after a day without a try."""
import pytest

from conftest import client, reset_db


@pytest.fixture()
def c():
    from nasby import db
    reset_db()
    client(addons=())
    with db.connect() as conn:
        conn.execute("INSERT INTO activity (kind) VALUES ('system')")
        from nasby import notify
        notify.signin_alerts(conn)              # both begin from here
        notify.account_signins(conn)
        yield conn


def _account(conn, name="Robin"):
    """Another account with a device of its own, made a month ago."""
    uid = conn.execute("INSERT INTO users (name, pw_hash, created_at) VALUES (%s, 'x', now() - interval '30 days') RETURNING id",
                       (name,)).fetchone()["id"]
    conn.execute("INSERT INTO sessions (token_hash, expires_at) VALUES (%s, now() + interval '1 day')", (name,))
    conn.execute("INSERT INTO push_devices (who, kind, endpoint, session) VALUES (%s, 'web', %s, %s)", (f"user:{uid}", name, name))
    return f"user:{uid}"


def _tries(conn, *names, kind="signin_failed", ip="10.0.0.9"):
    for name in names:
        conn.execute("INSERT INTO activity (kind, who, ip) VALUES (%s, %s, %s)", (kind, name, ip))


def _later(conn, hours):
    """That much time goes by."""
    for table in ("activity", "notify_log"):
        conn.execute(f"UPDATE {table} SET at = at - make_interval(hours => %s)", (hours,))


def _owner(conn):
    from nasby import notify
    return [m[0] for m in notify.signin_alerts(conn) if "wrong" in m[0]]


def _theirs(conn):
    from nasby import notify
    return [(who, title) for who, title, _ in notify.account_signins(conn) if "wrong" in title]


def test_one_try_a_round_is_told_at_the_third(c):
    told = []
    for _ in range(4):
        _tries(c, "")
        told.append(_owner(c))
        _later(c, 1)
    assert told == [[], [], ["3 wrong sign-in attempts"], []]


def test_an_account_hears_of_slow_tries_and_so_does_the_owner(c):
    who = _account(c)
    owner, theirs = [], []
    for _ in range(4):
        _tries(c, "Robin")
        owner += _owner(c)
        theirs += _theirs(c)
        _later(c, 23)                                   # less than a day each time: still one run
    assert owner == ["3 wrong sign-in attempts"]
    assert theirs == [(who, "3 wrong passwords were tried on your account")]


@pytest.mark.parametrize("typos", [1, 2])
def test_a_typo_or_two_is_nothing(c, typos):
    _account(c)
    _tries(c, *["Robin"] * typos)
    assert _owner(c) == [] and _theirs(c) == []


def test_a_run_is_told_of_once_and_a_new_one_after_a_quiet_day_again(c):
    _account(c)
    _tries(c, *["Robin"] * 3)
    assert len(_owner(c)) == 1 and len(_theirs(c)) == 1
    for hours in (0, 7, 23):
        _later(c, hours)
        _tries(c, *["Robin"] * 5)
        assert _owner(c) == [] and _theirs(c) == []
    _later(c, 25)
    _tries(c, "Robin")
    assert _owner(c) == [] and _theirs(c) == []         # a new run, counted afresh
    _tries(c, "Robin", "Robin")
    assert _owner(c) == ["3 wrong sign-in attempts"]
    assert [t for _, t in _theirs(c)] == ["3 wrong passwords were tried on your account"]


def test_names_tried_once_each_are_one_alert(c):
    _tries(c, "Ann", "Ben", "Cas")
    assert _owner(c) == ["3 wrong sign-in attempts"]
    _later(c, 7)
    assert _owner(c) == []


def test_a_run_and_other_names_in_one_round_are_one_message(c):
    _tries(c, "", "")
    assert _owner(c) == []
    _tries(c, "", "Ann", "Ben")
    assert _owner(c) == ["5 wrong sign-in attempts"]    # the run's 3 and the 2 others
    _tries(c, "", "", "", "Cas")                        # the run is told of: its tries count towards nothing
    _later(c, 7)
    assert _owner(c) == []


def test_a_sign_in_between_them_hides_nothing(c):
    _account(c)
    for _ in range(3):
        _tries(c, "Robin")
        owner, theirs = _owner(c), _theirs(c)
        _tries(c, "Robin", kind="signin")
    assert len(owner) == 1 and len(theirs) == 1


def test_other_capitals_are_the_same_name(c):
    _account(c)
    for name in ("robin", "ROBIN", "Robin"):
        _tries(c, name)
        owner, theirs = _owner(c), _theirs(c)
    assert len(owner) == 1 and len(theirs) == 1


def test_many_made_up_names_hide_no_try(c):
    _account(c)
    _tries(c, "Robin", "Robin")
    _owner(c), _theirs(c)
    _tries(c, *[f"nobody{n}" for n in range(600)], "Robin")
    assert len(_owner(c)) == 1 and len(_theirs(c)) == 1


def test_old_notes_of_runs_are_cleared(c):
    c.execute("INSERT INTO notify_log (key, at) VALUES ('signin:run:gone', now() - interval '40 days'), "
              "('update:1.0.0', now() - interval '40 days')")
    _tries(c, "Ann", "Ann", "Ann")
    _owner(c)
    keys = {r["key"] for r in c.execute("SELECT key FROM notify_log").fetchall()}
    assert keys == {"signin:run:ann", "update:1.0.0"}
