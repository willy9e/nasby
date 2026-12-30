"""The names browsers, phones, settings and .env used before Nasby was called Nasby (up to 0.39.0) still work, and nobody is signed out,
loses a setting or sees somebody else's by the change to the new ones."""
import json

import pytest
from conftest import TEST_PASSWORD, client, reset_db

PW = "Probe-Horse-77-Long"
OLD_APP = "Nasby-iOS/0.2.0"
NEW_APP = "Nasby-iOS/0.3.0"
BROWSER = "Mozilla/5.0"
WHO = ("owner", "Ed", "Kit")          # the owner, an Editor, and an account kept to one folder


@pytest.fixture
def nas(monkeypatch, tmp_path):
    from nasby import auth, config, db, rights
    reset_db()
    owner = client(())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    with db.connect() as c:
        for name, level, folders in (("Ed", "editor", []), ("Kit", "viewer", ["Shared"])):
            on = ["add", "organize"] if level == "editor" else []
            role, disabled = rights.legacy(level, on, folders, None, False)
            c.execute("INSERT INTO users (name, pw_hash, level, rights, folders, role, disabled) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                      (name, auth.hash_password(PW), level, on, folders, role, disabled))
    (tmp_path / "Shared").mkdir()

    class Nas:
        api = owner
        root = tmp_path

        def file(self, path, data):
            full = tmp_path / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_bytes(data)
            from datetime import datetime, timezone
            st = full.stat()
            with db.connect() as c:
                return c.execute("INSERT INTO items (path, name, ext, size, mtime, status) VALUES (%s, %s, %s, %s, %s, 'done') RETURNING id",
                                 (path, full.name, full.suffix, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc))).fetchone()["id"]

        def visitor(self, agent=BROWSER):
            from fastapi.testclient import TestClient
            from nasby import api
            return TestClient(api.app, headers={"user-agent": agent})

        def login(self, who="owner", agent=BROWSER):
            auth.reset_limits()
            t = self.visitor(agent)
            body = {"password": TEST_PASSWORD} if who == "owner" else {"name": who, "password": PW}
            r = t.post("/api/login", json=body)
            assert r.status_code == 200, r.text
            return t, r

        def token(self, who="owner"):
            t, r = self.login(who)
            return t.cookies["nasby_session"]

    return Nas()


def cookies(reply):
    """{name: the whole Set-Cookie line} of a reply."""
    return {line.split("=", 1)[0]: line for line in reply.headers.get_list("set-cookie")}


def deleted(line):
    return "Max-Age=0" in line


def with_cookies(nas, agent=BROWSER, **jar):
    t = nas.visitor(agent)
    t.headers["cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
    return t


def row(table, where="true", params=()):
    from nasby import db
    with db.connect() as c:
        return c.execute(f"SELECT * FROM {table} WHERE {where}", params).fetchall()


# ---------------------------------------------------------------- the session cookie
@pytest.mark.parametrize("who", WHO)
def test_a_browser_stays_signed_in_and_gets_the_new_cookie(nas, who):
    old = nas.token(who)
    t = with_cookies(nas, onenas_session=old)
    r = t.get("/api/me")
    assert r.status_code == 200
    got = cookies(r)
    assert got["nasby_session"].startswith(f"nasby_session={old};") and "HttpOnly" in got["nasby_session"]
    assert deleted(got["onenas_session"])
    # once it has the new one, nothing more is set
    assert not cookies(with_cookies(nas, nasby_session=old).get("/api/me"))


@pytest.mark.parametrize("who", WHO)
def test_signing_out_removes_both_and_ends_the_session(nas, who):
    old = nas.token(who)
    r = with_cookies(nas, onenas_session=old).post("/api/logout")
    got = cookies(r)
    assert deleted(got["nasby_session"]) and deleted(got["onenas_session"])
    assert with_cookies(nas, onenas_session=old).get("/api/me").status_code == 401
    assert with_cookies(nas, nasby_session=old).get("/api/me").status_code == 401


def test_signing_in_sets_the_new_name_and_removes_the_old(nas):
    _, r = nas.login()
    got = cookies(r)
    assert not deleted(got["nasby_session"]) and deleted(got["onenas_session"])


@pytest.mark.parametrize("who", WHO)
def test_the_old_cookie_never_brings_back_whoever_the_new_one_lost(nas, who):
    ended, live = nas.token(who), nas.token(who)
    from nasby import auth, db
    with db.connect() as c:
        auth.end_session(c, ended)
    assert with_cookies(nas, nasby_session=ended, onenas_session=live).get("/api/me").status_code == 401
    assert with_cookies(nas, onenas_session=live, nasby_session="").get("/api/me").status_code == 401
    # nor is one who is somebody else: the new one says who is asking
    other = "Kit" if who == "Ed" else "Ed"
    assert with_cookies(nas, nasby_session=nas.token(other), onenas_session=live).get("/api/me").json()["name"] == other


def test_the_old_cookie_alone_cant_be_made_up_and_ends_with_the_rest(nas):
    assert with_cookies(nas, onenas_session="made-up").get("/api/me").status_code == 401
    old = nas.token("Ed")
    assert with_cookies(nas, onenas_session=old).post("/api/me/sessions/others/end").status_code == 200
    assert nas.api.post("/api/security/sessions/others/end").status_code == 200
    assert with_cookies(nas, onenas_session=old).get("/api/me").status_code == 401


def test_a_login_that_answers_while_the_old_cookie_is_sent_keeps_its_new_session(nas):
    old = nas.token("Ed")
    from nasby import auth
    auth.reset_limits()
    r = with_cookies(nas, onenas_session=old).post("/api/login", json={"name": "Kit", "password": PW})
    sets = [v for v in r.headers.get_list("set-cookie") if v.startswith("nasby_session=")]
    assert len(sets) == 1 and old not in sets[0]


def test_a_locked_folders_opening_goes_with_the_session_under_either_name(nas):
    from nasby import db, locked
    nas.file("Vault/n.txt", b"secret")
    with db.connect() as c:
        locked._change(c, lambda held: [*held, "Vault"])
    old = nas.token()
    t = with_cookies(nas, onenas_session=old)
    assert t.post("/api/locked/open", json={"password": TEST_PASSWORD}).status_code == 200
    assert t.get("/api/locked/list", params={"path": "Vault"}).status_code == 200                  # open in this browser, under the old cookie
    assert with_cookies(nas, nasby_session=old).get("/api/locked/list", params={"path": "Vault"}).status_code == 200       # and the new one
    assert with_cookies(nas, onenas_session=nas.token()).get("/api/locked/list", params={"path": "Vault"}).status_code != 200
    assert with_cookies(nas, onenas_session=nas.token("Ed")).get("/api/locked/list", params={"path": "Vault"}).status_code != 200
    with db.connect() as c:
        from nasby import auth
        assert c.execute("SELECT unlocked_until FROM sessions WHERE token_hash = %s", (auth._digest(old),)).fetchone()["unlocked_until"]


# ---------------------------------------------------------------- iPhone apps
@pytest.mark.parametrize("agent", [OLD_APP, "OneNAS-iOS/0.1.0", f"Mozilla/5.0 (iPhone) Mobile/15E148 {OLD_APP}"])
def test_an_old_app_signs_in_renews_and_saves_an_edited_file(nas, agent):
    i = nas.file("Shared/notes.txt", b"old words")
    _, r = nas.login(agent=agent)
    got = cookies(r)
    assert set(got) == {"onenas_session"}
    token = r.cookies["onenas_session"]
    t = with_cookies(nas, agent, onenas_session=token)
    f = t.get(f"/api/file/{i}")
    assert f.status_code == 200 and f.headers["x-onenas-state"] == f.headers["x-nasby-state"]
    assert not cookies(t.get("/api/me")) and not cookies(t.get("/"))
    s = t.post("/api/fs/replace", params={"item_id": i, "state": f.headers["x-onenas-state"]}, content=b"new words")
    assert s.status_code == 200, s.text
    assert (nas.root / "Shared/notes.txt").read_bytes() == b"new words"
    # a new password renews the sign-in: again under the name the app looks for
    n = t.post("/api/settings/password", json={"current_password": TEST_PASSWORD, "password": "Another-Good-Pass-77"})
    assert n.status_code == 200, n.text
    assert set(cookies(n)) == {"onenas_session"}
    assert with_cookies(nas, agent, onenas_session=n.cookies["onenas_session"]).get("/api/me").status_code == 200
    out = with_cookies(nas, agent, onenas_session=n.cookies["onenas_session"]).post("/api/logout")
    assert set(cookies(out)) == {"onenas_session"} and deleted(cookies(out)["onenas_session"])


def test_a_new_app_never_sees_an_old_name(nas):
    i = nas.file("Shared/notes.txt", b"old words")
    _, r = nas.login(agent=NEW_APP)
    token = r.cookies["nasby_session"]
    t = with_cookies(nas, NEW_APP, nasby_session=token, onenas_session=token)        # it sends both
    replies = [r, t.get(f"/api/file/{i}"), t.get("/api/me"), t.get("/"), t.get("/api/settings"), t.get("/api/prefs"), t.get("/api/config"),
               t.put("/api/prefs", json={"ui.density": "compact"}), t.post("/api/logout")]
    for x in replies:
        assert x.status_code == 200, x.text
        said = " ".join(f"{k}: {v}" for k, v in x.headers.multi_items()) + (x.text if "json" in x.headers.get("content-type", "") else "")
        said = said.replace(str(nas.root.resolve()), "").replace(str(nas.root), "")        # (the tests' own folder has the word in it)
        assert "onenas" not in said.lower(), said[max(0, said.lower().find("onenas") - 200):][:400]
    assert replies[1].headers["x-nasby-state"]


def test_which_apps_are_old():
    from starlette.requests import Request

    from nasby import clients

    def old(agent):
        return clients.old_app(Request({"type": "http", "headers": [(b"user-agent", agent.encode())]}))
    assert all(old(a) for a in ("OneNAS-iOS/0.1.0", "OneNAS-iOS/9.0.0", "Nasby-iOS/0.2.0", "Nasby-iOS/0.2.99", "Nasby-iOS/0", "Mobile/15E148 Nasby-iOS/0.2.0"))
    assert not any(old(a) for a in ("Nasby-iOS/0.3.0", "Nasby-iOS/0.10.0", "Nasby-iOS/1.0", "Mozilla/5.0", "", "NotNasby-iOS/0.2.0"))


@pytest.mark.parametrize("header", ["X-Nasby-By-Itself", "X-OneNAS-By-Itself"])
def test_what_a_page_asks_by_itself_is_nobody_using_nasby(nas, monkeypatch, header):
    from nasby import api
    seen = []
    monkeypatch.setattr(api.background, "seen", lambda *a: seen.append(1))
    assert nas.api.get("/api/settings", headers={header: "1"}).status_code == 200
    assert not seen
    assert nas.api.get("/api/settings").status_code == 200
    assert seen


# ---------------------------------------------------------------- codes handed out before
def _old_recovery(code):
    import hashlib
    return hashlib.sha256(("onenas-recovery:" + code.replace("-", "")).encode()).hexdigest()


def test_the_owners_recovery_codes_from_before_work_once(nas):
    from nasby import auth, config, db, setup, twofa
    with db.connect() as c:
        setup._save(c, "totp_secret", twofa.new_secret())
        setup._save(c, "totp_recovery", [_old_recovery("3f9a-0c12-b7e4")])
        setup._reload(c)
    body = {"password": TEST_PASSWORD, "code": "3f9a-0c12-b7e4"}
    auth.reset_limits()
    assert nas.visitor().post("/api/login", json=body).status_code == 200
    auth.reset_limits()
    assert nas.visitor().post("/api/login", json=body).status_code == 401
    assert config.AUTH["recovery"] == []


@pytest.mark.parametrize("who", ["Ed", "Kit"])
def test_an_accounts_recovery_codes_from_before_work_once(nas, who):
    from nasby import auth, db, twofa
    with db.connect() as c:
        c.execute("UPDATE users SET totp_secret = %s, totp_recovery = %s WHERE name = %s", (twofa.new_secret(), [_old_recovery("3f9a-0c12-b7e4")], who))
    body = {"name": who, "password": PW, "code": "3f9a-0c12-b7e4"}
    auth.reset_limits()
    assert nas.visitor().post("/api/login", json=body).status_code == 200
    auth.reset_limits()
    assert nas.visitor().post("/api/login", json=body).status_code == 401


def test_new_recovery_codes_are_kept_under_the_new_salt():
    import hashlib

    from nasby import twofa
    codes, hashes = twofa.new_recovery_codes(2)
    assert hashes == [hashlib.sha256(("nasby-recovery:" + c.replace("-", "")).encode()).hexdigest() for c in codes]
    assert twofa.without(hashes, codes[0]) == hashes[1:]


def test_a_reset_code_sent_before_the_update_still_works(nas):
    import hashlib
    import time

    from nasby import reset
    rec = {"salt": "abcd", "hash": hashlib.sha256(b"onenas-reset:abcd:12345678").hexdigest(), "exp": time.time() + 60, "tries": 0}
    assert reset._check(rec, "1234 5678") and not reset._check(rec, "12345679")
    code, rec = reset._new_code()
    assert rec["hash"] == hashlib.sha256(f"nasby-reset:{rec['salt']}:{code}".encode()).hexdigest() and reset._check(rec, code)


# ---------------------------------------------------------------- the setting and the option
def _put_rows(settings=(), prefs=()):
    from psycopg.types.json import Jsonb

    from nasby import db
    with db.connect() as c:
        for k, v in settings:
            c.execute("INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (k, Jsonb(v)))
        for who, p in prefs:
            c.execute("INSERT INTO ui_prefs (who, prefs) VALUES (%s, %s) ON CONFLICT (who) DO UPDATE SET prefs = EXCLUDED.prefs", (who, Jsonb(p)))


def _prefs():
    return {r["who"]: r["prefs"] for r in row("ui_prefs")}


def test_the_address_and_the_option_are_renamed_once_with_their_values(nas):
    from nasby import db
    _put_rows([("onenas_url", "http://nas.local:8484")],
              [("owner", {"apps.hide_onenas": True, "ui.text": "large"}), ("user:1", {"apps.hide_onenas": False}), ("lock:user:2", {"apps.hide_onenas": True, "menu.hidden": ["map"]})])
    for _ in range(2):
        db.init()
        settings = {r["key"]: r["value"] for r in row("settings")}
        assert settings["nasby_url"] == "http://nas.local:8484" and "onenas_url" not in settings
        assert _prefs() == {"owner": {"apps.hide_nasby": True, "ui.text": "large"}, "user:1": {"apps.hide_nasby": False},
                            "lock:user:2": {"apps.hide_nasby": True, "menu.hidden": ["map"]}}


def test_what_an_older_version_wrote_after_going_back_counts(nas):
    from nasby import db
    _put_rows([("nasby_url", "http://before"), ("onenas_url", "http://since")], [("owner", {"apps.hide_nasby": False, "apps.hide_onenas": True})])
    db.init()
    assert {r["key"]: r["value"] for r in row("settings")}["nasby_url"] == "http://since"
    assert _prefs()["owner"] == {"apps.hide_nasby": True}


def test_the_name_from_before_0_1_0_still_arrives(nas):
    from nasby import db
    _put_rows([("hub_url", "http://hub.local")])
    db.init()
    assert {r["key"]: r["value"] for r in row("settings")}["nasby_url"] == "http://hub.local"


def test_the_old_names_are_accepted_from_outside(nas):
    r = nas.api.put("/api/settings", json={"onenas_url": "http://nas.local:8484"})
    assert r.status_code == 200, r.text
    assert r.json()["values"]["nasby_url"] == "http://nas.local:8484" and "onenas_url" not in r.json()["values"]
    r = nas.api.put("/api/prefs", json={"apps.hide_onenas": True})
    assert r.status_code == 200 and r.json()["prefs"]["apps.hide_nasby"] is True and "apps.hide_onenas" not in r.json()["prefs"]
    ed = row("users", "name = 'Ed'")[0]["id"]
    r = nas.api.put(f"/api/accounts/{ed}/prefs", json={"prefs": {"apps.hide_onenas": True}})
    assert r.status_code == 200 and r.json()["prefs"]["apps.hide_nasby"] is True
    assert _prefs()[f"user:{ed}"] == {"apps.hide_nasby": True}
    # where both are sent, the new one counts
    r = nas.api.put("/api/prefs", json={"apps.hide_onenas": True, "apps.hide_nasby": False})
    assert r.json()["prefs"]["apps.hide_nasby"] is False


def test_a_page_from_before_with_an_empty_field_doesnt_clear_the_address(nas):
    """A web page opened on the old version gets no onenas_url any more, so its field is empty, and Save sends that."""
    nas.api.put("/api/settings", json={"nasby_url": "http://nas.local:8484"})
    r = nas.api.put("/api/settings", json={"onenas_url": ""})
    assert r.json()["values"]["nasby_url"] == "http://nas.local:8484"
    app = nas.login(agent=OLD_APP)[0]                 # the old app has the value, so it may clear it
    assert app.put("/api/settings", json={"onenas_url": ""}).json()["values"]["nasby_url"] == ""


def test_an_old_app_reads_the_old_names_too(nas):
    nas.api.put("/api/settings", json={"nasby_url": "http://nas.local:8484"})
    nas.api.put("/api/prefs", json={"apps.hide_nasby": True})
    app = nas.login(agent=OLD_APP)[0]
    v = app.get("/api/settings").json()["values"]
    assert v["onenas_url"] == v["nasby_url"] == "http://nas.local:8484"
    for body in (app.get("/api/prefs").json(), app.put("/api/prefs", json={"ui.text": "large"}).json()):
        assert body["prefs"]["apps.hide_onenas"] is True and body["defaults"]["apps.hide_onenas"] is False
    assert app.get("/api/config").json()["ui"]["apps.hide_onenas"] is True
    ed = row("users", "name = 'Ed'")[0]["id"]
    assert "apps.hide_onenas" in app.get(f"/api/accounts/{ed}/prefs").json()["prefs"]


# ---------------------------------------------------------------- .env
def test_the_old_env_names_are_read_when_the_new_one_isnt_there(monkeypatch):
    from nasby import config
    for k in ("NASBY_FOLDER", "ONENAS_FOLDER"):
        monkeypatch.delenv(k, raising=False)
    assert config.env("NASBY_FOLDER", "d") == "d"
    monkeypatch.setenv("ONENAS_FOLDER", "old")
    assert config.env("NASBY_FOLDER", "d") == "old"
    monkeypatch.setenv("NASBY_FOLDER", "new")
    assert config.env("NASBY_FOLDER", "d") == "new"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert config.env("DATABASE_URL", "d") == "d"


# ---------------------------------------------------------------- defaults that name a place
MAIL = [("mail_enabled", True), ("mail_host", "imap.example.org"), ("mail_user", "me@example.org"), ("mail_password", "x")]
S3 = [("offsite_kind", "s3"), ("offsite_bucket", "b"), ("offsite_key_id", "k"), ("offsite_secret", "s"), ("offsite_passphrase", "a long passphrase")]
SFTP = [("offsite_kind", "sftp"), ("offsite_host", "h.example.org"), ("offsite_user", "u"), ("offsite_secret", "s"), ("offsite_passphrase", "a long passphrase")]


def _again():
    """As at the first start of this version on an install from before."""
    from nasby import config, db
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'kept_names'")
    db.init()
    with db.connect() as c:
        config.invalidate()
        config.refresh(c, max_age=0)


def _kept():
    rows = {r["key"]: r["value"] for r in row("settings")}
    st = row("state", "key = 'remote'")
    return (rows.get("mail_move_to"), rows.get("offsite_path"), json.loads(st[0]["value"])["on"]["tailscale"].get("name") if st else None)


def _tailscale(**v):
    from nasby import db
    with db.connect() as c:
        db.set_state(c, "remote", json.dumps({"on": {"tailscale": v}}))


@pytest.mark.parametrize("offsite,path", [(S3, "onenas"), (SFTP, "onenas"), ([*SFTP, ("offsite_path", "")], "onenas-backups"),
                                          ([*S3, ("offsite_path", "")], ""), ([*S3, ("offsite_path", "mine")], "mine")])
def test_an_install_that_uses_them_keeps_its_old_names(nas, offsite, path):
    _put_rows([*MAIL, *offsite])
    _tailscale(server="")
    _again()
    assert _kept() == ("OneNAS", path, "onenas")


def test_names_that_were_chosen_stay(nas):
    _put_rows([*MAIL, *S3, ("mail_move_to", "Done"), ("offsite_path", "there")])
    _tailscale(name="shed")
    _again()
    assert _kept() == ("Done", "there", "shed")


def test_names_chosen_in_env_stay_theirs(nas, monkeypatch):
    monkeypatch.setenv("MAIL_MOVE_TO", "Done")
    monkeypatch.setenv("OFFSITE_PATH", "there")
    _put_rows([*MAIL, *S3])
    _again()
    assert _kept() == (None, None, None)


def test_what_isnt_set_up_gets_the_new_names(nas):
    from nasby import config
    _put_rows([("offsite_kind", "s3")])                   # picked, never finished
    _again()
    assert _kept() == (None, None, None)
    assert config.MAIL_MOVE_TO == "Nasby" and config.OFFSITE_PATH == "nasby"


def test_a_new_install_gets_the_new_names(monkeypatch):
    from nasby import config, db
    reset_db()
    db.init()
    _put_rows([*MAIL, *S3])                              # set up after its first start: nothing is written for it
    db.init()
    with db.connect() as c:
        config.invalidate()
        config.refresh(c, max_age=0)
    assert _kept() == (None, None, None) and config.MAIL_MOVE_TO == "Nasby" and config.OFFSITE_PATH == "nasby"


def test_it_is_done_once(nas):
    from nasby import config, db
    _put_rows(MAIL)
    _again()
    assert nas.api.put("/api/settings", json={"mail_move_to": ""}).status_code == 200
    db.init()
    assert _kept()[0] == "" and config.MAIL_MOVE_TO == "Nasby"


def test_when_it_cant_be_done_it_is_tried_again(nas, monkeypatch):
    from nasby import before, db
    _put_rows(MAIL)
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'kept_names'")
    with monkeypatch.context() as m:
        m.setattr(before, "_keep_offsite", lambda *a: (_ for _ in ()).throw(RuntimeError("away")))
        with pytest.raises(RuntimeError):
            db.init()
    assert _kept()[0] is None and not row("state", "key = 'kept_names'")
    db.init()
    assert _kept()[0] == "OneNAS"


def test_the_sftp_folder_when_the_field_is_empty(nas, monkeypatch):
    from nasby import config, offsite
    monkeypatch.setattr(offsite, "_obscure", lambda s: s)
    for attr, v in (("OFFSITE_KIND", "sftp"), ("OFFSITE_PATH", "")):
        monkeypatch.setattr(config, attr, v)
    monkeypatch.delenv("OFFSITE_TEST_DIR", raising=False)
    assert offsite._env()["RCLONE_CONFIG_SAFE_REMOTE"] == "off:nasby-backups"


# ---------------------------------------------------------------- settings files
def _old_file(nas, **settings):
    from nasby import configbackup
    out = {"format": "onenas-settings", "version": 1, "onenas": "0.39.0", "made": "2026-12-01T10:00:00+00:00",
           "settings": {"onenas_url": "http://old.local", **settings}, "rules": [{"name": "Taxes", "pattern": "tax"}],
           "browser": {"onenas.mode": "dark", "onenas.sign": "somebody's"}}
    out["secrets"] = configbackup.seal({"ha_token": "t" * 24, "smtp_password": "hush"}, "a long passphrase", "onenas-settings")
    return json.dumps(out)


def test_a_file_from_before_loads_completely(nas):
    from nasby import config
    text = _old_file(nas)
    p = nas.api.post("/api/config-backup/preview", json={"file": text, "passphrase": "a long passphrase"})
    assert p.status_code == 200, p.text
    assert p.json()["nasby"] == "0.39.0" and "onenas" not in p.json() and p.json()["secrets_opened"] and p.json()["browser"]
    assert "nasby_url" in p.json()["settings"]["change"] and not p.json()["settings"]["skipped"]
    r = nas.api.post("/api/config-backup/restore", json={"file": text, "passphrase": "a long passphrase", "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["browser"] == {"nasby.mode": "dark"}
    assert config.NASBY_URL == "http://old.local" and config.SMTP_PASSWORD == "hush" and nas.api.get("/api/rules").json()[0]["name"] == "Taxes"


def test_a_file_from_before_finds_the_copies_where_they_were(nas):
    from nasby import config
    kept = dict(MAIL[:3] + S3[:2])
    r = nas.api.post("/api/config-backup/restore", json={"file": _old_file(nas, **kept), "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    assert config.OFFSITE_PATH == "onenas" and config.MAIL_MOVE_TO == "OneNAS"


def test_a_file_from_before_leaves_a_folder_chosen_here(nas):
    from nasby import config
    assert nas.api.put("/api/settings", json={"offsite_path": "here"}).status_code == 200
    nas.api.post("/api/config-backup/restore", json={"file": _old_file(nas, offsite_kind="s3"), "password": TEST_PASSWORD})
    assert config.OFFSITE_PATH == "here"


def test_new_files_have_the_new_names_throughout(nas):
    nas.api.put("/api/settings", json={"nasby_url": "http://nas.local"})
    r = nas.api.post("/api/config-backup/export", json={"browser": {"nasby.mode": "dark", "onenas.accent": "#112233", "nasby.sign": "x"},
                                                        "passphrase": "a long passphrase", "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["format"] == "nasby-settings" and f["nasby"] and f["settings"]["nasby_url"] == "http://nas.local"
    assert f["browser"] == {"nasby.mode": "dark", "nasby.accent": "#112233"}
    assert "onenas" not in json.dumps({**f, "secrets": None}).lower()
    p = nas.api.post("/api/config-backup/preview", json={"file": r.text, "passphrase": "a long passphrase"})
    assert p.status_code == 200 and p.json()["secrets_opened"]


def test_an_old_app_gets_a_file_it_knows(nas):
    nas.api.put("/api/settings", json={"nasby_url": "http://nas.local"})
    app = nas.login(agent=OLD_APP)[0]
    r = app.post("/api/config-backup/export", json={"passphrase": "a long passphrase", "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["format"] == "onenas-settings" and f["onenas"] and "nasby" not in f and f["settings"]["onenas_url"] == "http://nas.local"
    p = app.post("/api/config-backup/preview", json={"file": r.text, "passphrase": "a long passphrase"}).json()
    assert p["onenas"] == p["nasby"] and p["secrets_opened"]


def test_the_copy_for_backups_takes_the_old_ones_place(nas, tmp_path, monkeypatch):
    from nasby import configbackup
    new, old = tmp_path / "nasby-settings.json", tmp_path / "onenas-settings.json"
    old.write_text("{}")
    monkeypatch.setattr(configbackup, "SNAPSHOT", str(tmp_path / "gone" / "nasby-settings.json"))
    configbackup.write_snapshot()                        # couldn't be written: the old one stays
    assert old.exists()
    monkeypatch.setattr(configbackup, "SNAPSHOT", str(new))
    configbackup.write_snapshot()
    assert json.loads(new.read_text())["format"] == "nasby-settings" and not old.exists()


# ---------------------------------------------------------------- the rest
def test_calendar_home_assistant_and_passwords(nas):
    from nasby import auth, db
    nas.file("Shared/lease.pdf", b"x")
    with db.connect() as c:
        c.execute("UPDATE items SET expires = current_date + 5")
        tokens = {k: c.execute("SELECT value FROM settings WHERE key = %s", (k,)).fetchone()["value"] for k in ("calendar_token", "ha_token")}
    assert "@nasby" in nas.api.get(f"/calendar/{tokens['calendar_token']}.ics").text
    said = json.dumps(nas.api.get("/api/connections").json())
    assert "unique_id: nasby_update" in said and "onenas" not in said.lower()
    for pw in ("MyOneNAS-2026!", "my nasby at home ok"):
        with pytest.raises(auth.PasswordError):
            auth.check_strength(pw)
