"""Putting a backup back doesn't bring back access that has ended since it was made (backup/backup.sh): sign-ins and
their notifications, phones' and assistants' keys, and links that were turned off. The same for going back."""
import os
import shutil
import subprocess

import pytest

from conftest import ROOT, client, reset_db
from test_fixes_t3 import nas  # noqa: F401  (nas is a fixture: a small Nasby database, and backup/backup.sh working on it)

SHARES, UPLOADS = ("off", "live"), ("off", "live")


def _schema(nas):
    """The database's real tables, as Nasby and the Assistants add-on make them."""
    nas.sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    for path in ("app/nasby/schema.sql", "addons/assistants/addon_assistants/schema.sql"):
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            sql = f.read().replace("{EMBED_DIM}", "8")
        r = subprocess.run(["psql", "-d", nas.db, "-v", "ON_ERROR_STOP=1", "-q"], input=sql, env=nas.env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, r.stderr


def _session(nas, who):
    """Somebody signs in, and the device asks for notifications."""
    nas.sql(f"INSERT INTO sessions (token_hash, expires_at) VALUES ('{who}', now() + interval '30 days')")
    nas.sql(f"INSERT INTO push_devices (who, kind, endpoint, session) VALUES ('owner', 'web', 'https://push.invalid/{who}', '{who}')")


def _phone(nas, key):
    nas.sql(f"INSERT INTO device_keys (who, name, folder, key_hash) VALUES ('owner', 'Phone', 'Inbox', '{key}')")


def _share(nas, token):
    nas.sql(f"INSERT INTO shares (token, path) VALUES ('{token}', 'Docs/a.txt')")


def _upload(nas, token):
    nas.sql(f"INSERT INTO upload_links (token, folder, title, max_bytes, expires_at) VALUES ('{token}', 'Inbox', 'Send here', 1000, now() + interval '30 days')")


def _tv(nas, n):
    """An Apple TV with an account on it, signed in, and a code waiting."""
    nas.sql(f"INSERT INTO tvs (id, name, key_hash) VALUES ({n}, 'Living room', 'k{n}')")
    nas.sql(f"INSERT INTO tv_accounts (id, tv_id, pw_mark) VALUES ({n}, {n}, 'x')")
    nas.sql(f"INSERT INTO tv_sessions (token_hash, ta_id, expires_at) VALUES ('t{n}', {n}, now() + interval '30 days')")
    nas.sql(f"INSERT INTO tv_codes (code_hash, kind, tv_id, expires_at) VALUES ('c{n}', 'account', {n}, now() + interval '10 minutes')")


def _tvs(nas):
    return tuple(_count(nas, t) for t in ("tvs", "tv_accounts", "tv_sessions", "tv_codes"))


def _turn_off(nas, table, token):
    nas.sql(f"UPDATE {table} SET revoked_at = now() WHERE token = '{token}'")


def _off(nas, table):
    """Which links are turned off."""
    return nas.sql(f"SELECT coalesce(string_agg(token, ',' ORDER BY token), '') FROM {table} WHERE revoked_at IS NOT NULL")


def _count(nas, table):
    return int(nas.sql(f"SELECT count(*) FROM {table}"))


def _ended(nas):
    return nas.sql("SELECT coalesce((SELECT value FROM state WHERE key = 'access_ended_at'), '')")


def _later(nas, moment):
    return nas.sql(f"SELECT '{_ended(nas)}'::timestamptz > '{moment}'::timestamptz") == "t"


def _now(nas):
    return nas.sql("SELECT clock_timestamp()::text")


def _backup(nas, name):
    """A backup of what's there now, under a name of its own: two in one minute would have the same."""
    (nas.st / "backup-request").write_text("1")
    nas.script()
    newest = max((p for p in nas.out.glob("nasby-*.dump")), key=lambda p: p.stat().st_mtime_ns)
    shutil.move(newest, nas.out / name)
    return name


@pytest.fixture()
def full(nas):
    _schema(nas)
    for who in ("gone", "kept"):
        _session(nas, who)
    for token in SHARES:
        _share(nas, f"s-{token}")
    for token in UPLOADS:
        _upload(nas, f"u-{token}")
    _phone(nas, "phone")
    _tv(nas, 1)
    nas.sql("INSERT INTO signin_links (iss, sub) VALUES ('https://auth.invalid', '1')")
    for key in ("signin_service", "signin_draft"):
        nas.sql(f"INSERT INTO settings (key, value) VALUES ('{key}', '{{\"secret\": \"made up\"}}')")
    nas.sql("INSERT INTO settings (key, value) VALUES ('password_hash', '\"x\"')")
    nas.sql("INSERT INTO state (key, value) VALUES ('signin:waits', '{}')")
    nas.sql("INSERT INTO assistants (name, app, key_hash) VALUES ('Helper', 'other', 'k')")
    nas.backup = _backup(nas, "nasby-2026-01-02_0300.dump")
    return nas


def test_what_ended_since_the_backup_stays_ended(full):
    nas = full
    made = _now(nas)
    nas.sql("DELETE FROM sessions WHERE token_hash = 'gone'")          # signed out
    _turn_off(nas, "shares", "s-off")
    _turn_off(nas, "upload_links", "u-off")
    nas.sql("DELETE FROM device_keys")                                   # the phone is removed
    nas.sql("DELETE FROM signin_links")                                  # and the other service turned off
    nas.sql("DELETE FROM tvs")                                           # the Apple TV too
    nas.sql("DELETE FROM settings WHERE key LIKE 'signin%'")
    when = nas.sql("SELECT revoked_at FROM shares WHERE token = 's-off'")
    said, _ = nas.script(nas.backup)
    assert said["state"] == "swapped", said
    assert (_count(nas, "sessions"), _count(nas, "push_devices"), _count(nas, "device_keys")) == (0, 0, 0)
    assert _count(nas, "signin_links") == 0
    assert _tvs(nas) == (0, 0, 0, 0)
    assert nas.sql("SELECT string_agg(key, ',') FROM settings") == "password_hash"         # it doesn't come back with its secret
    assert nas.sql("SELECT count(*) FROM state WHERE key LIKE 'signin:%'") == "0"
    assert _later(nas, made)
    # what the Assistants add-on goes by when it turns their keys off
    assert nas.sql("SELECT count(*) FROM assistants WHERE created_at <= (SELECT value::timestamptz FROM state WHERE key = 'access_ended_at')") == "1"
    assert (_off(nas, "shares"), _off(nas, "upload_links")) == ("s-off", "u-off")
    assert nas.sql("SELECT revoked_at FROM shares WHERE token = 's-off'") == when          # since when, too


def test_going_back_and_back_again_end_access_too(full):
    nas = full
    assert nas.script(nas.backup)[0]["state"] == "swapped"
    _session(nas, "after")
    _phone(nas, "after")
    _tv(nas, 2)
    _turn_off(nas, "shares", "s-live")                  # turned off after the restore
    _turn_off(nas, "upload_links", "u-live")
    for _ in ("undo", "undo of the undo"):
        was = _now(nas)
        said, _log = nas.script("undo")
        assert said["state"] == "swapped", said
        assert (_count(nas, "sessions"), _count(nas, "push_devices"), _count(nas, "device_keys")) == (0, 0, 0)
        assert _later(nas, was)
        assert (_off(nas, "shares"), _off(nas, "upload_links")) == ("s-live", "u-live")
        assert _tvs(nas) == (0, 0, 0, 0)
        _session(nas, "again")
        _phone(nas, "again")
        _tv(nas, 3)


def test_a_link_stays_off_by_way_of_a_backup_that_didnt_have_it_yet(full):
    """One backup is put back, it isn't the one, then another: the link was made between them, and turned off since."""
    nas = full
    _share(nas, "s-new")
    newer = _backup(nas, "nasby-2026-01-03_0300.dump")
    _turn_off(nas, "shares", "s-new")
    assert nas.script(nas.backup)[0]["state"] == "swapped"             # the older one has never heard of it
    assert nas.script(newer)[0]["state"] == "swapped"
    assert _off(nas, "shares") == "s-new"


def test_when_whats_here_cant_be_read_every_link_is_turned_off(full):
    """Which were turned off can't be told then, and a damaged database is why somebody restores."""
    nas = full
    nas.sql(f'ALTER DATABASE "{nas.db}" WITH ALLOW_CONNECTIONS false', "postgres")
    said, logged = nas.script(nas.backup)
    assert said["state"] == "swapped" and "every share and upload link" in logged, (said, logged)
    assert (_off(nas, "shares"), _off(nas, "upload_links")) == ("s-live,s-off", "u-live,u-off")
    assert _count(nas, "sessions") == 0


@pytest.mark.parametrize("ask", ["restore", "undo"])
def test_when_access_cant_be_ended_nothing_changes_places(full, ask):
    nas = full
    refuse = """CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'not these'; END $$;
                CREATE TRIGGER refuse BEFORE DELETE ON sessions FOR EACH STATEMENT EXECUTE FUNCTION refuse()"""
    if ask == "undo":
        assert nas.script(nas.backup)[0]["state"] == "swapped"
        nas.sql(refuse, f"{nas.db}_before_restore")
    else:
        nas.sql(refuse)
        nas.backup = _backup(nas, "nasby-2026-01-03_0300.dump")
        nas.sql("DROP TRIGGER refuse ON sessions")
    nas.sql("INSERT INTO state (key, value) VALUES ('here', '1')")
    said, _ = nas.script(nas.backup if ask == "restore" else "undo")
    assert said["state"] == "failed" and "nothing was changed" in said["message"] and "not these" in said["message"], said
    assert nas.sql("SELECT value FROM state WHERE key = 'here'") == "1"                    # still the same database
    assert not (nas.st / "restore-swap").exists()
    assert nas.sql(f"SELECT count(*) FROM pg_database WHERE datname = '{nas.db}_restoring'", "postgres") == "0"


def test_a_database_without_those_tables_still_restores(nas):
    """A backup from before there were links, phones or notifications."""
    assert nas.script(nas.dump)[0]["state"] == "swapped" and _ended(nas)
    assert nas.script("undo")[0]["state"] == "swapped" and _ended(nas)


def test_the_page_and_the_app_are_told_that_a_restore_ends_access():
    reset_db()
    assert client(addons=()).get("/api/move").json()["ends_access"] is True
