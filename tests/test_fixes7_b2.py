"""The settings file and what's locked, the password that's asked again, alerts, settings with values nothing can keep,
the folders in Settings, and what a phone sends. Each test here failed before its fix."""
import io
import json
import os
import re

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: nothing of what other tests left is in it."""
    from nasby import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    memo.forget()
    yield t
    memo.forget()


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _full(rel):
    from nasby import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _file(rel, body=b"x"):
    """A file on the disk that Nasby knows, as after a scan a minute ago. Its number."""
    from nasby import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done', seen_at = now() - interval '1 minute' WHERE id = %s", (i,))
    return i


def _rows(sql, *a):
    from nasby import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _scan():
    from nasby import db, scanner
    with db.connect() as c:
        return scanner.scan(c)


def _listed():
    return sorted(r["path"] for r in _rows("SELECT path FROM items"))


def _account(cl, name, **more):
    """Another account, signed in."""
    from fastapi.testclient import TestClient
    from nasby import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, **more}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _signin(name):
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _lock(cl, *paths):
    for p in paths:
        r = cl.post("/api/locked", json={"path": p})
        assert r.status_code == 200, r.text
    return r.json()


def _locked(cl):
    return cl.get("/api/locked").json()["folders"]


def _made(**parts):
    """A settings file with these parts only, as if written by hand."""
    return {"format": "nasby-settings", "version": 1, **parts}


def _export(cl, **body):
    r = cl.post("/api/config-backup/export", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _preview(cl, f, **more):
    r = cl.post("/api/config-backup/preview", json={"file": json.dumps(f), **more})
    assert r.status_code == 200, r.text
    return r.json()


def _load(cl, f, **more):
    r = cl.post("/api/config-backup/restore", json={"file": json.dumps(f), "password": TEST_PASSWORD, **more})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- the settings file and the locked folders
def test_a_settings_file_says_which_folders_are_locked_and_locks_them_where_its_loaded(cl):
    """The file said nothing of locked folders. On a Nasby set up anew from it, with the files copied over, what's in them
    was read in like everything else: into search, Home and alerts, for every account."""
    _file("Papers/Private/passport.pdf")
    _file("Papers/bill.pdf")
    _write("Taxes/2025/return.pdf")
    _lock(cl, "Papers/Private", "Taxes")
    f = _export(cl)
    assert f["locked_folders"] == ["Papers/Private", "Taxes"]
    # a new Nasby: nothing is locked on it, and its first scan has read in all that was copied to it
    _rows("DELETE FROM state WHERE key = 'locked_folders' RETURNING key")
    _scan()
    assert _listed() == ["Papers/Private/passport.pdf", "Papers/bill.pdf", "Taxes/2025/return.pdf"]
    before = _rows("SELECT coalesce(max(id), 0) AS n FROM activity")[0]["n"]
    assert _preview(cl, f)["locked_folders"] == {"in_file": 2, "add": 2}
    assert _locked(cl) == []                                           # asking changes nothing
    assert _load(cl, f)["done"]["locked_folders"] == 2
    assert _locked(cl) == ["Papers/Private", "Taxes"]
    # what was read in is forgotten, as when Lock folder is picked in Browse, and no scan reads it again. The files stay
    assert _listed() == ["Papers/bill.pdf"]
    _scan()
    assert _listed() == ["Papers/bill.pdf"]
    assert os.path.exists(_full("Papers/Private/passport.pdf")) and os.path.exists(_full("Taxes/2025/return.pdf"))
    # What happened says it the way Browse does, which an Admin isn't shown. The line about the file is as it was
    said = [r["detail"] for r in _rows("SELECT detail FROM activity WHERE id > %s ORDER BY id", before)]
    assert {"Locked Papers/Private (forgot 1 indexed file)", "Locked Taxes (forgot 1 indexed file)"} <= set(said)
    loaded, = (s for s in said if s.startswith("Loaded a settings file"))
    assert "locked" not in loaded and loaded.endswith("0 places in long audio)")
    # loaded once more, nothing is left to lock
    assert _preview(cl, f)["locked_folders"] == {"in_file": 2, "add": 0}
    assert _load(cl, f)["done"]["locked_folders"] == 0 and _locked(cl) == ["Papers/Private", "Taxes"]


def test_a_folder_the_file_says_is_locked_is_locked_before_its_files_come(cl):
    """On a new Nasby the settings file may be loaded first, and the files copied to it afterwards. The lock is there by
    then, under the folder's name: the first scan leaves it out."""
    _write("Papers/Private/Old/x.pdf")
    f = _made(locked_folders=["Papers", "Papers/Private", "Later/Vault"])
    assert _preview(cl, f)["locked_folders"] == {"in_file": 3, "add": 3}
    assert _load(cl, f)["done"]["locked_folders"] == 3
    assert _locked(cl) == ["Later/Vault", "Papers", "Papers/Private"]   # the one inside another keeps its own lock, as it had it
    _write("Later/Vault/id.pdf")
    _write("Later/list.txt")
    _scan()
    assert _listed() == ["Later/list.txt"]


def test_a_folder_behind_a_link_to_a_drive_that_isnt_there_is_locked_all_the_same(cl):
    """The folder's place on the new NAS is a link to a drive that isn't connected yet. It was taken for something that's no
    folder and passed over without a word, and read in as soon as the drive was there."""
    os.symlink("Drive/Vault", _full("Vault"))
    f = _made(locked_folders=["Vault"])
    assert _preview(cl, f)["locked_folders"] == {"in_file": 1, "add": 1}
    assert _load(cl, f)["done"]["locked_folders"] == 1 and _locked(cl) == ["Vault"]
    _write("Drive/Vault/id.pdf")
    _write("Drive/list.txt")
    _scan()
    assert _listed() == ["Drive/list.txt"] and _locked(cl) == ["Drive/Vault"]


def test_loading_a_settings_file_never_ends_a_lock(cl):
    """Not with Replace either, and not when the file has an empty list, or none: one from before locked folders were in
    it, or an Admin's. That it has none is said, so that somebody locks them again."""
    _write("Mine/id.pdf")
    _write("Other/x.pdf")
    _lock(cl, "Mine")
    for f in (_made(locked_folders=[]), _made(rules=[]), _made(locked_folders=["Other"])):
        _load(cl, f, replace=True)
        assert "Mine" in _locked(cl), f
    assert _locked(cl) == ["Mine", "Other"]
    assert _preview(cl, _made(locked_folders=[]), replace=True)["locked_folders"] == {"in_file": 0, "add": 0}
    assert _preview(cl, _made(rules=[]))["locked_folders"] is None and "locked_folders" not in _load(cl, _made(rules=[]))["done"]
    assert _preview(cl, _made(locked_folders="Mine"))["locked_folders"] is None           # by hand: not a list
    assert _load(cl, _made(locked_folders=["Else"]), parts=["rules"])["done"] == {"rules": 0} and _locked(cl) == ["Mine", "Other"]
    page = _src("security.ts").split("export async function cfgPreview()", 1)[1].split("\n}\n", 1)[0]
    assert "p.locked_folders === null" in page and "lock them again" in page and "will be locked" in page


def test_an_admins_settings_file_has_no_list_of_locked_folders(cl, tmp_path_factory, monkeypatch):
    """An Admin isn't told that there are locked folders. The copy that's kept beside each backup is the owner's."""
    from nasby import configbackup
    _write("Mine/id.pdf")
    _lock(cl, "Mine")
    f = _account(cl, "Boss", level="admin", everything=True).post("/api/config-backup/export", json={}).json()
    assert f["made_by"] == "admin" and "locked_folders" not in f and "Mine" not in str(f)
    assert _preview(cl, f)["locked_folders"] is None
    kept = tmp_path_factory.mktemp("state") / "nasby-settings.json"
    monkeypatch.setattr(configbackup, "SNAPSHOT", str(kept))
    configbackup.write_snapshot()
    assert json.loads(kept.read_text())["locked_folders"] == ["Mine"]


def test_only_a_folder_of_this_nasby_is_locked_by_a_file(cl):
    """A file written by hand can name anything. A place outside Nasby, a file, or what isn't a name is passed over."""
    _write("Notes.txt")
    _write("Papers/x.pdf")
    f = _made(locked_folders=["../outside", "Papers/../../outside", 5, None, "", "/", ["Papers"], {"path": "Papers"}, "Notes.txt", "Papers", "Papers/"])
    assert _preview(cl, f)["locked_folders"] == {"in_file": 1, "add": 1}
    assert _load(cl, f)["done"]["locked_folders"] == 1 and _locked(cl) == ["Papers"]
    r = cl.post("/api/config-backup/restore", json={"file": json.dumps(_made(locked_folders=["a\x00b"])), "password": TEST_PASSWORD})
    assert (r.status_code, r.json()["detail"]) == (400, "That file can't be loaded: there is a zero byte in its locked folders, and Nasby can't keep one.")


# ---------------------------------------------------------------- alerts for things that end on one day
@pytest.fixture()
def things():
    """The owner with the Family and Vehicles add-ons, and nothing in them yet."""
    reset_db()
    return client(addons=("family", "vehicles"))


def _in_days(n):
    from datetime import date, timedelta
    return date.today() + timedelta(days=n)


def _person(name, *records, day):
    """Somebody in Family, with records that end on that day."""
    pid = _rows("INSERT INTO family_people (name) VALUES (%s) RETURNING id", name)[0]["id"]
    for title in records:
        _rows("INSERT INTO family_records (person_id, kind, title, expires) VALUES (%s, 'id', %s, %s) RETURNING id", pid, title, day)
    return pid


def _car(name, **dates):
    return _rows(f"INSERT INTO vehicles (name, {', '.join(dates)}) VALUES (%s{', %s' * len(dates)}) RETURNING id", name, *dates.values())[0]["id"]


def _due():
    """One look, as the worker takes every five minutes: what's told of things that end soon, by what they are."""
    from nasby import db, expiry
    with db.connect() as c:
        return sorted(m[1].rsplit(": ", 1)[0] for m in expiry.alerts(c))


def test_things_that_end_on_one_day_are_each_told(things):
    """Two children's passports, or a car's registration, insurance and inspection, often end on one day. An alert was
    remembered by where it came from and the day, which is the same for all of them: the first was told, the others never."""
    day = _in_days(20)
    _person("Anna", "Passport", day=day)
    _person("Ben", "Passport", "School ID", day=day)
    _car("Family car", reg_expires=day, insurance_expires=day, inspection_expires=day)
    _car("Camper", reg_expires=day)
    assert _due() == ["Anna: Passport", "Ben: Passport", "Ben: School ID", "Camper: registration ends", "Family car: inspection due",
                      "Family car: insurance ends", "Family car: registration ends"]
    assert _due() == []                                                # and each of them once


def test_what_was_told_before_the_update_isnt_told_again(things):
    """An older Nasby remembered an alert by words that don't say which thing it was about. Where only one thing can have
    been meant, that one counts as told: nothing comes a second time because Nasby was updated."""
    day = _in_days(20)
    _person("Anna", "Passport", day=day)
    car = _car("Family car", reg_expires=day)
    doc = _rows("INSERT INTO items (path, name, ext, status, size, title, expires) VALUES ('Papers/lease.pdf', 'lease.pdf', '.pdf', 'done', 1, 'Lease', %s) RETURNING id", day)[0]["id"]
    _rows("INSERT INTO notify_log (key) VALUES (%s), (%s), (%s) RETURNING key",
          f"expiry:family:None:{day}:lead", f"expiry:vehicle:None:{day}:lead", f"expiry:document:{doc}:{day}:lead")
    assert _due() == []
    # something else that ends on that day is told when it comes, and the one from before stays told
    _person("Ben", "Passport", day=day)
    _rows("UPDATE vehicles SET insurance_expires = %s WHERE id = %s RETURNING id", day, car)
    assert _due() == ["Ben: Passport", "Family car: insurance ends"]
    assert _due() == []


def test_of_two_things_told_as_one_before_the_update_each_is_told_once(things):
    """Both ended on one day, and the older Nasby told of one. Which one, nobody can say: the other was never told, so
    each is told now, once."""
    day = _in_days(20)
    _person("Anna", "Passport", day=day)
    _person("Ben", "Passport", day=day)
    _rows("INSERT INTO notify_log (key) VALUES (%s) RETURNING key", f"expiry:family:None:{day}:lead")
    assert _due() == ["Anna: Passport", "Ben: Passport"]
    assert _due() == []


# ---------------------------------------------------------------- the settings file and filing rules
def _rule(name, folder=None, **more):
    return {"name": name, "pattern": name.lower(), **({"target_folder": folder} if folder else {}), **more}


def test_a_settings_file_brings_no_rule_that_rules_wouldnt_take(cl):
    """Typed in Rules, a folder in the Trash, a locked one or a place outside Nasby is refused, each with its reason. A
    settings file brought in a rule for any of them without a word. Such a rule is left out now and named, before loading
    and after it, and the other rules load."""
    _write("N8/Vault/id.pdf")
    _write("Bills/x.pdf")
    _lock(cl, "N8/Vault")
    bad, why = {"Trash": ".nasby-trash/2026", "Vault": "N8/Vault", "Outside": "../outside"}, {}
    for name, folder in bad.items():
        r = cl.post("/api/rules", json=_rule(name, folder))
        assert r.status_code == 400, (name, r.text)
        why[name] = r.json()["detail"]
    assert why == {"Trash": "Nasby keeps that folder for itself", "Vault": "That's in a locked folder", "Outside": "The folder must be inside Nasby"}
    left = [{"name": name, "why": why[name]} for name in bad]
    f = _made(rules=[_rule("Bills", "Bills"), *(_rule(name, folder) for name, folder in bad.items()), _rule("Tags only", add_tags=["x"]), _rule("Later", "Not/There yet")])
    assert _preview(cl, f)["rules"] == {"in_file": 6, "add": 3, "left_out": left}
    r = _load(cl, f)
    assert r["done"]["rules"] == 3 and r["rules_left_out"] == left
    assert {x["name"]: x["target_folder"] for x in cl.get("/api/rules").json()} == {"Bills": "Bills", "Tags only": None, "Later": "Not/There yet"}
    assert _rows("SELECT detail FROM activity WHERE kind = 'settings' ORDER BY id DESC LIMIT 1")[0]["detail"].endswith(
        "; 3 of its filing rules left out, because of the folder")
    # With Replace the file's take the place of those here, all but the ones that are left out again
    assert _preview(cl, f, replace=True)["rules"] == {"in_file": 6, "add": 3, "left_out": left, "here": 3}
    assert _load(cl, f, replace=True)["rules_left_out"] == left and len(cl.get("/api/rules").json()) == 3
    # nothing is said where nothing is left out
    good = _made(rules=[_rule("Bills", "Bills"), _rule("More", "Bills/More")])
    assert _preview(cl, good)["rules"] == {"in_file": 2, "add": 1} and "rules_left_out" not in _load(cl, good)
    page = _src("security.ts")
    assert "left out" in page.split("export async function cfgPreview()", 1)[1].split("\n}\n", 1)[0]
    assert "rules_left_out" in page.split("  cfgLoad: () => ", 1)[1].split("\n  }),", 1)[0]


def test_the_page_says_beforehand_which_rules_a_file_with_locked_folders_leaves_out(cl):
    """Loading a file locks its folders first, so a rule of its own into one of them is left out as well: one that was made
    before the folder was locked. The page says so before anything is loaded, when nothing is locked here yet."""
    f = _made(rules=[_rule("Into", "Vault/2026"), _rule("Beside", "Vaults")], locked_folders=["Vault"])
    left = [{"name": "Into", "why": "That's in a locked folder"}]
    assert _preview(cl, f)["rules"] == {"in_file": 2, "add": 1, "left_out": left}
    r = _load(cl, f)
    assert r["done"]["rules"] == 1 and r["rules_left_out"] == left and _locked(cl) == ["Vault"]
    # asked for the rules alone, a file locks nothing, and nothing stands in their way
    _rows("DELETE FROM state WHERE key = 'locked_folders' RETURNING key")
    assert "rules_left_out" not in _load(cl, f, parts=["rules"])


def test_a_rule_from_a_settings_file_keeps_its_folder_to_the_letter(cl):
    """A folder's name can end with a space. On a new Nasby the settings file may be loaded before the files are copied to
    it: the rule was given the neighbour "Taxes" then, and would have filed there. One written by hand with the slashes of
    Windows still names the folder it means."""
    assert _load(cl, _made(rules=[_rule("Tax", "Taxes "), _rule("Bills", "Bills\\2026\\")]))["done"]["rules"] == 2
    assert [r["target_folder"] for r in cl.get("/api/rules").json()] == ["Taxes ", "Bills/2026"]


def test_a_rule_that_has_a_folder_outside_nasby_can_be_switched_off(cl):
    """An older Nasby took such a rule from a settings file written by hand. It files nothing, and it couldn't be switched
    off or changed: every Save was refused for the folder it has. It can be switched off as it is now. Switched on, or
    given another such folder, it's still refused."""
    rid = _rows("INSERT INTO rules (name, pattern, target_folder, add_tags) VALUES ('Outside', 'x', '../outside', '{old}') RETURNING id")[0]["id"]
    rule, = (r for r in cl.get("/api/rules").json() if r["id"] == rid)
    r = cl.put(f"/api/rules/{rid}", json={**rule, "enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False, r.text
    assert _rows("SELECT enabled, target_folder FROM rules WHERE id = %s", rid) == [{"enabled": False, "target_folder": "../outside"}]
    for body in ({**rule, "enabled": True}, {**rule, "enabled": False, "target_folder": "../elsewhere"}):
        r = cl.put(f"/api/rules/{rid}", json=body)
        assert (r.status_code, r.json()["detail"]) == (400, "The folder must be inside Nasby"), body
    assert cl.put(f"/api/rules/{rid}", json={**rule, "enabled": True, "target_folder": ""}).json()["target_folder"] is None       # and without a folder it's a rule like any other


# ---------------------------------------------------------------- the password that's asked again
HTTPS = {"x-forwarded-proto": "https", "x-forwarded-host": "nas.example.ts.net"}         # passkeys need such an address
AGAIN = {"loading a settings file": ("/api/config-backup/restore", {"file": {"format": "nasby-settings", "version": 1}}),
         "passwords in the settings file": ("/api/config-backup/export", {"passphrase": "eight or more"}),
         "changing the password": ("/api/settings/password", {"password": "short"}),
         "two-step sign-in": ("/api/security/2fa/start", {}),
         "new recovery codes": ("/api/security/2fa/recovery", {}),
         "two-step sign-in off": ("/api/security/2fa/disable", {}),
         "the recovery email": ("/api/reset/email", {"email": "no address"}),
         "no recovery email": ("/api/reset/email/remove", {}),
         "a backup to take along": ("/api/move/ticket", {}),
         "restoring a backup": ("/api/move/restore", {"file": "none.dump"}),
         "ending a lock": ("/api/locked/remove", {"path": "Nowhere"}),
         "opening locked folders": ("/api/locked/open", {}),
         "a passkey": ("/api/passkeys/register/start", {}),
         "connecting another service": ("/api/me/signin/start", {})}


def _at_once(cl, n, url, body):
    """The same request n times in one moment. What each was answered."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(n) as ex:
        return [r.status_code for r in ex.map(lambda _: cl.post(url, json=body, headers=HTTPS), range(n))]


def _asked(where, pw):
    url, body = AGAIN[where]
    return url, {**body, "current_password" if url.endswith("settings/password") else "password": pw}


@pytest.mark.parametrize("where", AGAIN)
def test_each_wrong_password_counts_where_its_asked_again(cl, monkeypatch, where):
    """Five wrong ones in a quarter of an hour, and that's it for a while. Everywhere Nasby asks for the password again, a
    try counts from when it starts, as it does at the sign-in."""
    import time
    from nasby import auth
    looked = []
    monkeypatch.setattr(auth, "check_password", lambda pw, stored: (looked.append(pw), time.sleep(0.2))[1])         # as long as a real one takes on a small NAS, and it's wrong
    said = _at_once(cl, 16, *_asked(where, "not this one"))
    assert len(looked) == auth.FAIL_LIMIT and sorted(said) == [403] * 5 + [429] * 11, (len(looked), said)
    # and one more after that isn't looked at either, for a while
    assert _at_once(cl, 1, *_asked(where, "not this one")) == [429] and len(looked) == auth.FAIL_LIMIT and not auth._trying


@pytest.mark.parametrize("where", AGAIN)
def test_the_right_password_sent_twice_in_one_moment_is_right_both_times(cl, monkeypatch, where):
    import threading
    from nasby import auth
    both, real = threading.Barrier(2, timeout=20), auth.check_password
    monkeypatch.setattr(auth, "check_password", lambda pw, stored: both.wait() is not None and real(pw, stored))    # each while the other is looked at
    said = _at_once(cl, 2, *_asked(where, TEST_PASSWORD))
    assert not {401, 403, 429, 500} & set(said), said


def test_each_wrong_code_counts_where_the_recovery_email_is_confirmed(cl, monkeypatch):
    """The code Nasby emails to a new recovery address takes five wrong ones, like the password. Those that came in one
    moment each counted as the first, and once the address had to wait, codes were still looked at."""
    import re
    import time
    from nasby import auth, mailer, reset
    sent, looked, real = [], [], reset._check
    monkeypatch.setattr(mailer, "ready", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append(body))
    monkeypatch.setattr(reset, "_check", lambda rec, code: (looked.append(code), time.sleep(0.2), real(rec, code))[2])
    new = lambda: cl.post("/api/reset/email", json={"email": "me@example.org", "password": TEST_PASSWORD}).status_code
    code = lambda: "".join(re.search(r"(\d{4}) (\d{4})", sent[-1]).groups())
    assert new() == 200
    wrong = "00000000" if code() != "00000000" else "11111111"
    said = _at_once(cl, 16, "/api/reset/email/confirm", {"code": wrong})
    assert len(looked) == auth.FAIL_LIMIT and sorted(said) == [400] * 5 + [429] * 11, (len(looked), said)
    # it has to wait now, for a new code as for another try at this one. After that it goes on as before
    assert new() == 429 and _at_once(cl, 1, "/api/reset/email/confirm", {"code": code()}) == [429] and len(looked) == auth.FAIL_LIMIT
    auth.reset_limits()
    assert new() == 200 and cl.post("/api/reset/email/confirm", json={"code": code()}).json() == {"email": "me@example.org"}


def test_how_long_to_wait_is_said_in_words(cl):
    """After too many wrong passwords Nasby said "Try again in 14 minute(s)." It's "14 minutes", and "1 minute" for one."""
    import time
    from types import SimpleNamespace

    from fastapi import HTTPException
    from nasby import auth, configbackup, setup
    asker = SimpleNamespace(client=SimpleNamespace(host="testclient"))
    # auth.one_try comes before most of these on their routes, and says it first: so each is asked by itself
    places = {"at the sign-in": lambda: setup.login(asker, None, {}), "for a new password": lambda: setup.change_password(asker, None, {}),
              "in Settings": lambda: setup._need_password(asker, "x"), "for a settings file": lambda: configbackup._need_password(asker, "x"),
              "for each try": lambda: next(auth.one_try(asker))}
    for left, said in ((14 * 60 + 30, "14 minutes"), (2 * 60 + 5, "2 minutes"), (70, "1 minute"), (20, "1 minute")):
        auth._fails["testclient"] = [time.time() - auth.FAIL_WINDOW + left] * auth.FAIL_LIMIT
        for where, ask in places.items():
            with pytest.raises(HTTPException) as e:
                ask()
            assert e.value.status_code == 429 and e.value.detail.endswith(f" Try again in {said}."), (where, e.value.detail)
        for url in ("/api/login", "/api/settings/password", "/api/config-backup/restore"):
            r = cl.post(url, json={"password": TEST_PASSWORD})
            assert (r.status_code, r.json()["detail"]) == (429, f"Too many tries. Try again in {said}."), url
    auth.reset_limits()


# ---------------------------------------------------------------- System check, when there's one of something
@pytest.mark.parametrize("n, said", [(1, "1 photo still to learn."), (2, "2 photos still to learn."), (1234, "1,234 photos still to learn."), (0, "")])
def test_the_system_check_calls_one_photo_one_photo(cl, monkeypatch, n, said):
    """With one photo left for photo search it said "1 photos still to learn."."""
    from nasby import config, pictures
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(config, "FACES", False)
    for name, value in (("ready", lambda: True), ("text_vector", lambda words: None), ("state", lambda conn: {"left": n})):       # its model isn't here
        monkeypatch.setattr(pictures, name, value)
    assert cl.post("/api/selfcheck/pictures").json()["said"] == f"Photo search works. {said}".strip()


def test_the_system_check_calls_one_file_one_file(cl):
    """Its line about the database had the same words: "1 files in the index"."""
    said = lambda: cl.post("/api/selfcheck/database").json()["said"].split(",")[0]
    assert said() == "0 files in the index"
    _file("Papers/a.txt")
    assert said() == "1 file in the index"
    _file("Papers/b.txt")
    assert said() == "2 files in the index"


@pytest.mark.parametrize("n, said", [(1, "signs out in 1 day"), (3, "signs out in 3 days")])
def test_and_one_day_one_day(cl, monkeypatch, n, said):
    """The line of the Remote access add-on on that page: "signs out in 1 days"."""
    from datetime import datetime, timedelta, timezone

    from conftest import add_addons
    add_addons(("remote",))
    from addon_remote import remote
    ends = (datetime.now(timezone.utc) + timedelta(days=n, hours=1)).isoformat()
    monkeypatch.setattr(remote, "_read", lambda c: {"on": {"tailscale": {}}})
    monkeypatch.setattr(remote, "look", lambda kind, v: {"step": "on", "url": "https://nas.example.ts.net", "expires": ends})
    assert cl.post("/api/selfcheck/remote").json()["said"] == f"Tailscale: https://nas.example.ts.net, {said}"




# ---------------------------------------------------------------- a round of the alerts that breaks off
def _round(minutes=0, conn=None):
    """One round of the alerts, as the worker makes one every few minutes, at a time of its own (15:00 and so many minutes).
    What went wrong, if something did: the worker writes that in its log, and makes the next round five minutes later."""
    from datetime import datetime, timedelta
    from nasby import db, notify
    try:
        with db.connect() as c:
            notify.run(conn or c, now=datetime(2026, 12, 21, 15, 0) + timedelta(minutes=minutes))
    except Exception as e:
        return e
    return None


@pytest.fixture()
def came(cl, monkeypatch):
    """A place for alerts, and three things worth one: the NAS is 95% full, a lease ends in 3 days, and somebody is to be
    reminded of something today. Hands back what arrives there, by title."""
    from nasby import config, db, notify
    for name, value in (("NOTIFY_PROVIDER", "webhook"), ("NOTIFY_URL", "http://127.0.0.1:9/hook"), ("NTFY_URL", ""), ("NOTIFY_EMAIL", ""),
                        ("NOTIFY_EVENTS", ["due", "backup", "disk", "review", "update", "signin"]), ("NOTIFY_DIGEST_HOUR", 3)):
        monkeypatch.setattr(config, name, value)
    there = []
    monkeypatch.setattr(notify, "_send_one", lambda ch, title, *more: there.append(title))
    assert _round(-5) is None and there == []                          # the first round only notes where the sign-ins begin
    with db.connect() as c:
        db.set_state(c, "analytics_volume", json.dumps({"disk": {"total": 100, "used": 95, "free": 5}, "backups": []}))
    lease = _file("Papers/lease.pdf")
    _rows("UPDATE items SET title = 'Lease: 41 Main St', expires = %s WHERE id = %s RETURNING id", _in_days(3), lease)
    _rows("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'Call the landlord', current_date) RETURNING id", lease)
    return there


THREE = ["Call the landlord", "Lease ends in 3 days", "NAS almost full"]


def _cut(conn):
    """The database ends this connection, as it does with all of them when it's restarted."""
    from nasby import db
    with db.connect() as other:
        assert other.execute("SELECT pg_terminate_backend(%s) AS done", (conn.info.backend_pid,)).fetchone()["done"]


@pytest.mark.parametrize("module, name", [("notify", "watch_alerts"), ("notify", "signin_alerts"), ("analytics", "forecast"), ("storage", "overview"),
                                          ("backups", "info"), ("apps", "listing"), ("integrity", "new_issues")])
def test_a_kind_of_alert_that_fails_doesnt_take_the_others_with_it(came, monkeypatch, module, name):
    """Each alert is written down as told while they're gathered. When one kind couldn't be looked for, the round was over:
    those gathered before it counted as told and were never sent, and those after it had to wait."""
    from importlib import import_module
    from nasby import config, prefs

    def fails(*a, **kw):
        raise RuntimeError("this can't be looked at just now")
    usual = prefs.owner_prefs
    monkeypatch.setattr(prefs, "owner_prefs", lambda c: {**usual(c), "apps.alerts": True})
    assert {"due", "disk", "backup"} <= set(config.NOTIFY_EVENTS)
    with monkeypatch.context() as m:
        m.setattr(import_module(f"nasby.{module}"), name, fails)
        went_wrong = _round()
        now = sorted(came)
    _round(5)
    assert sorted(came) == THREE, f"the round ended with {went_wrong!r}, and the next one brought no more"
    assert now == THREE and went_wrong is None                         # they didn't wait for the next round either
    _round(10)
    assert sorted(came) == THREE                                       # each once


def test_what_a_kind_that_fails_halfway_had_found_comes_with_the_next_round(came, monkeypatch):
    """It isn't written down as told when it couldn't be told: the reminder was marked as sent, and never came."""
    from nasby import automations
    real = automations.alerts

    def halfway(conn):
        assert [m[0] for m in real(conn)] == ["Call the landlord"]
        raise RuntimeError("and there it stopped")
    with monkeypatch.context() as m:
        m.setattr(automations, "alerts", halfway)
        _round()
    assert _round(5) is None and sorted(came) == THREE
    assert _round(10) is None and sorted(came) == THREE


def test_alerts_gathered_when_the_database_goes_away_come_with_the_next_round(came, monkeypatch):
    """The database is restarted in the very second the alerts are gathered: the ones found by then counted as told, and
    were never sent."""
    from nasby import notify
    real = notify.watch_alerts

    def away(conn):
        _cut(conn)
        return real(conn)
    with monkeypatch.context() as m:
        m.setattr(notify, "watch_alerts", away)
        assert _round() is not None and came == []
    assert _rows("SELECT key FROM notify_log") == [] and _rows("SELECT sent_at FROM reminders") == [{"sent_at": None}]
    assert _round(5) is None and sorted(came) == THREE
    assert _round(10) is None and sorted(came) == THREE


@pytest.mark.parametrize("after", [1, 2, 3])
def test_nothing_comes_twice_when_the_database_goes_away_while_theyre_sent(came, monkeypatch, after):
    """Those that had waited for a place to take them were still on the list when the database went away, though they'd gone
    out: they came once more. The ones that hadn't gone out yet come with the next round."""
    from nasby import db, notify

    def nowhere(*a):
        raise notify.NotifyError("Couldn't reach the notification service")
    with monkeypatch.context() as m:
        m.setattr(notify, "_send_one", nowhere)                        # the internet is away for a moment: all three wait
        assert _round() is None and came == []
    usual = notify._send_one
    with db.connect() as c, monkeypatch.context() as m:
        def goes_away(ch, title, *more):
            usual(ch, title, *more)
            if len(came) == after:
                _cut(c)
        m.setattr(notify, "_send_one", goes_away)
        assert _round(5, c) is not None and len(came) == after
    assert _round(10) is None and sorted(came) == THREE
    assert _round(15) is None and sorted(came) == THREE


def test_the_daily_summary_doesnt_take_the_others_with_it(came, monkeypatch):
    """It's made last. When that failed, all the others were lost, and so was the day's summary."""
    from nasby import config, notify
    monkeypatch.setattr(config, "NOTIFY_DIGEST_HOUR", 15)

    def fails(conn):
        raise RuntimeError("no summary just now")
    with monkeypatch.context() as m:
        m.setattr(notify, "digest", fails)
        _round()
        now = sorted(came)
    _round(5)
    assert sorted(came) == sorted([*THREE, "Nasby daily summary"]) and now == THREE
    _round(10)
    assert len(came) == 4                                              # one a day


def test_the_alert_about_an_empty_main_folder_waits_until_a_place_takes_it(came, monkeypatch):
    """A scan sends it by itself, when a drive or an encrypted folder isn't there yet after a restart. The internet may not be
    either: the alert was written down as told, no place took it, and it never came."""
    from datetime import datetime, timezone
    from nasby import db, notify, scanner

    def nowhere(*a):
        raise notify.NotifyError("Couldn't reach the notification service")
    with monkeypatch.context() as m, db.connect() as c:
        m.setattr(notify, "_send_one", nowhere)
        assert scanner.main_empty(c, 0, 5000, datetime.now(timezone.utc)) == (True, None) and came == []
    assert _round() is None and sorted(came) == sorted([*THREE, "The main folder looks empty"])
    assert _round(5) is None and len(came) == 4


def test_an_add_on_that_cant_be_asked_doesnt_hold_back_the_others_alerts(things, monkeypatch):
    """A question of an add-on's that the database refuses is passed over by itself: a car's papers, and a document's end,
    are told all the same, in the round as well as by themselves."""
    from nasby import addons, db, expiry
    day = _in_days(20)
    _car("Family car", reg_expires=day)
    _person("Anna", "Passport", day=day)
    monkeypatch.setitem(addons.LOADED["family"].hooks, "coming_up", lambda conn, days, past: conn.execute("SELECT nothing FROM nowhere").fetchall())
    with db.connect() as c:
        with c.transaction():                                          # as in a round of the alerts
            assert [m[1].split(":")[0] for m in expiry.alerts(c)] == ["Family car"]
            assert c.execute("SELECT 1 AS n").fetchone()["n"] == 1     # and the rest of it goes on




# ---------------------------------------------------------------- settings with values nothing can keep
def _sent(cl, url, body):
    """What the NAS says to a body that's written by hand, as a browser gets it: a mistake of Nasby's own is a bare 500."""
    from fastapi.testclient import TestClient
    from nasby import api
    q = TestClient(api.app, raise_server_exceptions=False)
    q.cookies.update(cl.cookies)
    r = q.put(url, content=body.encode(), headers={"Content-Type": "application/json"})
    return r.status_code, r.json()["detail"] if "json" in r.headers["content-type"] else r.text


HALF = r'"Papers \ud83d"'              # an emoji is written as two halves in JSON: this is the first, as text cut off in the middle of one ends
ODD = {"not a number": "NaN", "beyond all bounds": "1e999", "and below them": "-1e999", "hundreds of digits": "1" + "0" * 400, "half an emoji": HALF,
       "a list with one": f'["Bills", {HALF}]', "a list with NaN": '["Bills", NaN]', "a zero byte": r'"Pa\u0000pers/All"'}


@pytest.mark.parametrize("key, odd", [("about", ("not a number", "beyond all bounds", "half an emoji")),
                                      ("suggest_min_confidence", ("not a number", "beyond all bounds", "and below them", "hundreds of digits")),
                                      ("trash_days", ("not a number", "beyond all bounds", "and below them")),
                                      ("categories", ("a list with one", "a list with NaN", "half an emoji")),
                                      ("faces", ("not a number", "half an emoji")), ("immich_api_key", ("half an emoji", "beyond all bounds")),
                                      ("homes_folder", ("half an emoji", "a zero byte")), ("movie_folders", ("half an emoji", "a list with one"))])
def test_a_setting_nothing_can_keep_is_refused_like_any_other_wrong_one(cl, key, odd):
    """Only a script sends one: a number that isn't any, or an emoji cut in two. It was a bare "Internal Server Error", and
    nothing said which setting it was. Nothing of what is sent along with it is saved, as before."""
    before = cl.get("/api/settings").json()["values"]
    assert {name: _sent(cl, "/api/settings", f'{{"scan_interval_min": 77, "{key}": {ODD[name]}, "media_tabs": "together"}}') for name in odd} == \
        {name: (400, f"bad value for {key}") for name in odd}
    assert cl.get("/api/settings").json()["values"] == before
    assert _rows("SELECT key FROM settings WHERE key = ANY(%s)", [key, "scan_interval_min", "media_tabs"]) == []
    whole = "The family's 😀 papers, and what \\ud83d and \\u0000 stand for"            # what can be kept isn't refused
    assert cl.put("/api/settings", json={"about": whole}).json()["values"]["about"] == whole


def test_so_is_one_on_the_ai_page_and_among_an_accounts_options(cl):
    from conftest import add_addons
    add_addons(("ai",))
    before = [cl.get(url).json() for url in ("/api/ai", "/api/prefs")]
    for key, odd in (("ollama_model", "half an emoji"), ("ai_parallel", "beyond all bounds"), ("vision_model", "not a number")):
        assert _sent(cl, "/api/ai", f'{{"embed_model": "other", "{key}": {ODD[odd]}}}') == (400, f"bad value for {key}")
    # what an account chooses for itself
    for key, odd, said in (("me.name", "half an emoji", "me.name: there's half a character in it (an emoji cut in two, say)"),
                           ("menu.hidden", "a list with one", "menu.hidden: there's half a character in it (an emoji cut in two, say)"),
                           ("ui.toast", "beyond all bounds", "ui.toast: a whole number"), ("ui.toast", "not a number", "ui.toast: a whole number")):
        assert _sent(cl, "/api/prefs", f'{{"ui.clock": "24", "{key}": {ODD[odd]}}}') == (400, said)
    assert [cl.get(url).json() for url in ("/api/ai", "/api/prefs")] == before


# ---------------------------------------------------------------- Settings: a line for each folder
LISTS = ("photo_folders", "movie_folders", "tv_folders", "book_folders", "audiobook_folders")


def _box(key):
    """The box that Settings has for one of these lists: what it is, and all of its tag."""
    s = _src("settings.ts")
    part = s[s.index("  photoset: ()"):s.index("  inbox: ()")] if key == "photo_folders" else s[s.index("  library: ()"):s.index("  uploads: ()")]
    box = re.search(r'<(\w+) data-k="%s"[^>]*>' % ("photo_folders" if key == "photo_folders" else r"\$\{k\}"), part)
    return box[1], box[0]


def _typed(cl, key, *lines):
    """What's saved when these are typed in that box, each on a line where it has more than one. Save sends a box that says so
    (data-list="lines", wzCollect in settings.ts) as a list with a name for each line, and any other as the text in it."""
    kind, tag = _box(key)
    r = cl.put("/api/settings", json={key: list(lines) if kind == "textarea" and 'data-list="lines"' in tag else ", ".join(lines)})
    assert r.status_code == 200, r.text
    return r.json()["values"][key]


@pytest.mark.parametrize("key", LISTS)
def test_a_folder_with_a_comma_that_isnt_there_yet_stays_one(cl, key):
    """The page had one line for all of them, with commas between, and a folder that's still to be made was saved as two:
    "Smith, John" as "Smith" and "John". Each has a line of its own now, as in the iPhone app."""
    assert _typed(cl, key, "Smith, John") == ["Smith, John"]
    more = ["Films", "Smith, John", "Trips, 2019, 2020"]
    assert _typed(cl, key, *more) == more
    _write("Smith/notes.txt")                                          # nor because there's a folder called as one half of it
    assert _typed(cl, key, "Trips, 2019", "Smith, John") == ["Trips, 2019", "Smith, John"]
    assert _typed(cl, key) == []


@pytest.mark.parametrize("key", LISTS)
def test_several_folders_typed_on_one_line_are_still_several(cl, key):
    """As everybody typed them while there was one line for all, where they're all there. In the iPhone app, which always had
    a line for each, they were kept as one folder with commas in its name."""
    for name in ("Films", "Old/Kids", "Mum, Dad", "Mum", "Dad"):
        _write(f"{name}/a.txt")
    said = lambda value: cl.put("/api/settings", json={key: value}).json()["values"][key]
    assert said(["New one", "Films, Old/Kids"]) == ["New one", "Films", "Old/Kids"]
    assert said(["Films,Dad, Mum"]) == ["Films", "Dad", "Mum"]
    assert said(["Films, Mum, Dad"]) == ["Films", "Mum, Dad"] and said(["Mum, Dad"]) == ["Mum, Dad"]         # there's a folder of that very name
    assert said(["Films,", "Not there, yet, ", ","]) == ["Films", "Not there, yet"]                    # a comma at a line's end is no part of a name
    # a page that was opened before the update sends its one line, as it always did
    assert said("Films, Not there yet") == ["Films", "Not there yet"] and said("Mum, Dad, Films") == ["Mum, Dad", "Films"]


def test_the_pages_boxes_for_folders_show_a_line_for_each():
    """What's saved stands in the box the way it's typed there: Save sends it all again, whatever was changed on the page."""
    s = _src("settings.ts")
    for key, value in (("photo_folders", 'V("photo_folders")'), ("movie_folders", "V(k)")):
        kind, tag = _box(key)
        assert (kind, 'data-list="lines"' in tag, "list=\"folderlist\"" in tag) == ("textarea", True, False), tag
        assert tag + '${esc((' + value + ' || []).join("\\n"))}</textarea>' in s
    assert 'else if (el.dataset.list === "lines") v = raw.split("\\n").filter(x => x.trim());' in s
    assert "with commas" not in s[s.index("  library: ()"):s.index("  uploads: ()")]


# ---------------------------------------------------------------- the inbox turned off
def test_with_the_inbox_off_a_phone_adds_into_a_folder_that_takes_it(cl, monkeypatch):
    from PIL import Image

    from nasby import config
    monkeypatch.setattr(config, "INBOX_FOLDER", "")
    _account(cl, "Ed", role="editor")
    for who, folder in ((cl, "Phone uploads"), (_signin("Ed"), f"{config.HOMES_FOLDER}/Ed")):
        cfg = who.get("/api/config").json()
        assert cfg["inbox"] == folder and cfg["inbox_off"] is True
        assert who.get("/api/phone").json()["folder"] == folder
        # what the iPhone app does: the file, into the folder it was told
        r = who.post("/api/fs/upload", params={"path": cfg["inbox"], "name": "F7b2 note.txt"}, content=b"hello")
        assert r.status_code == 200 and os.path.dirname(r.json()["path"]) == folder, r.text
        assert who.post("/api/phone", json={"name": "iPhone"}).json()["folder"] == folder
        # and a scan saved without naming a folder
        photo = io.BytesIO()
        Image.new("RGB", (300, 400), "white").save(photo, "JPEG")
        page = who.post("/api/capture/page", content=photo.getvalue(), headers={"Content-Type": "image/jpeg"}).json()["id"]
        s = who.post("/api/capture/save", json={"pages": [{"id": page, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}], "name": "F7b2 scan"})
        assert s.status_code == 200 and os.path.dirname(s.json()["path"]) == folder and s.json()["inbox"] is False, s.text
        for f in (r.json()["path"], s.json()["path"]):
            os.unlink(_full(f))                                             # the test's own files
    # no other folder that isn't there is made by uploading into it
    r = cl.post("/api/fs/upload", params={"path": "F7b2 nowhere", "name": "x.txt"}, content=b"x")
    assert r.status_code == 400 and not os.path.exists(_full("F7b2 nowhere")), r.text


def test_with_the_inbox_on_nothing_changes_for_a_phone(cl):
    from nasby import config
    cfg = cl.get("/api/config").json()
    assert cfg["inbox"] == config.INBOX_FOLDER and cfg["inbox_off"] is False
    assert cl.get("/api/phone").json()["folder"] == config.INBOX_FOLDER


# ---------------------------------------------------------------- sending keys that were never used
def test_twenty_keys_make_room_by_dropping_the_oldest_never_used(cl):
    from nasby import db

    def add(who=cl):
        return who.post("/api/phone", json={"name": "iPhone"})

    def keys(who=cl):
        return [d["id"] for d in who.get("/api/phone").json()["devices"]]

    def sql(q, *p):
        with db.connect() as c:
            c.execute(q, p)

    _account(cl, "Ed", role="editor")
    ed = _signin("Ed")
    other = add(ed).json()["id"]
    ids = [add().json()["id"] for _ in range(20)]
    # all of them may still be in the middle of being set up
    r = add()
    assert r.status_code == 400 and r.json()["detail"] == "Remove a device you don't use first" and keys() == ids, r.text
    sql("UPDATE device_keys SET created_at = now() - interval '2 hours' + id * interval '1 second'")
    sql("UPDATE device_keys SET last_used = now() - interval '400 days', files = 1 WHERE id = %s", ids[0])       # used, long ago
    new = add()
    assert new.status_code == 200, new.text
    assert keys() == [ids[0], *ids[2:], new.json()["id"]]                   # the oldest of the unused ones, and only it
    assert keys(ed) == [other]                                              # another account's are its own matter
    # keys that have sent something never give way
    sql("UPDATE device_keys SET created_at = now() - interval '2 hours', last_used = now() WHERE id <> %s", other)
    before = keys()
    assert add().status_code == 400 and keys() == before
