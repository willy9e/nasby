"""Settings → Updates → Rename Nasby's folder, as the pages, the scanner and install.sh have to do with it. What does the
renaming is in test_rename.py."""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import pytest
from conftest import ROOT, TEST_PASSWORD
from test_accounts_admin import nas  # noqa: F401  (a fixture)
from test_nasby_install import code, env_of, old_install  # noqa: F401  (a fixture too)
from test_nasby_install import nas as installer  # noqa: F401

OFFER = {"folder": "onenas", "override": True, "apps": ["proxy"]}
URL = "/api/updates/rename"


@pytest.fixture
def old(nas, tmp_path_factory, monkeypatch):  # noqa: F811
    """A NAS whose folder has its old name still, and an updater that can change that."""
    from nasby import backups, updates
    nas.state = tmp_path_factory.mktemp("state")
    for m in (updates, backups):
        monkeypatch.setattr(m, "STATE_DIR", str(nas.state))
    nas.put = lambda name, what: (nas.state / name).write_text(what if isinstance(what, str) else json.dumps(what))
    nas.put("updater-alive", str(int(time.time())))
    nas.put("backup-alive", str(int(time.time())))
    nas.put("rename-offer.json", OFFER)
    nas.shown = lambda who=nas.api: who.get("/api/updates").json()["rename"]
    return nas


def ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat()


def test_the_owner_is_offered_it_while_its_true(old):
    assert old.shown() == {**OFFER, "state": "", "message": ""}
    assert old.api.post(URL).json() == {"ok": True}
    assert abs(int((old.state / "rename-request").read_text()) - time.time()) < 60
    assert old.shown() == {**OFFER, "state": "queued", "message": "Waiting for the updater"}
    r = old.api.post(URL)
    assert r.status_code == 409 and r.json()["detail"] == "It's being renamed already."
    old.put("rename-status.json", {"state": "failed", "message": "There isn't enough room.", "at": ago(minutes=1)})
    assert old.shown() == {**OFFER, "state": "failed", "message": "There isn't enough room."}
    assert old.api.post(URL).status_code == 200                              # again
    # it's done: there's nothing to offer any more, whatever is written down of it
    os.unlink(old.state / "rename-offer.json")
    old.put("rename-status.json", {"state": "done", "message": "x", "at": ago(minutes=1)})
    assert old.shown() is None
    r = old.api.post(URL)
    assert r.status_code == 409 and r.json()["detail"] == "There's nothing to rename here."


def test_nobody_else_hears_of_it(old):
    """An Admin gets this page too. That there's something to rename, that it's being done, and that it was asked for is the owner's."""
    from nasby import db, rights
    old.api.post(URL)
    old.put("rename-status.json", {"state": "running", "message": "Making a backup first", "at": ago(minutes=1)})
    r = old.admin.get("/api/updates")
    assert r.status_code == 200 and "rename" not in r.text and "onenas" not in r.text.replace("willy9e/onenas", "")
    assert old.admin.post(URL).status_code == 403 and old.admin.post(URL).json() == old.admin.post("/api/move/ready").json()
    assert old.api.get("/api/activity", params={"q": "Renaming Nasby's folder"}).json()["total"] == 1
    assert old.admin.get("/api/activity", params={"q": "Renaming"}).json()["total"] == 0
    for path in ("/api/updates/restart", "/api/backups/run", "/api/updates/system"):
        r = old.admin.post(path, json={"now": True})
        assert r.status_code == 409 and "busy with something else" in r.text, r.text
    old.account("Ed")
    old.account("One")
    with db.connect() as c:
        role, _ = rights.legacy("editor", ["add"], ["Shared"], None, False)
        c.execute("UPDATE users SET folders = '{Shared}', role = %s WHERE name = 'One'", (role,))
    for who in (old.signin("Ed"), old.signin("One")):
        assert who.post(URL).status_code == 403 and who.get("/api/updates").status_code == 403
    assert json.loads((old.state / "rename-status.json").read_text())["state"] == "running"


@pytest.mark.parametrize("name, what, why", [
    ("updater-alive", "1", "The updater isn't running"),
    ("update-status.json", {"state": "running"}, "The updater is busy with an update of Nasby."),
    ("system-refresh-now", "", "The updater is busy with the refresh of the system tools."),
    ("chip-status", "building", "The updater is busy with building the worker"),
    ("addons-pulling", "docedit", "The updater is busy with downloading an add-on's server."),
    ("restore-status.json", {"state": "running"}, "A backup is being restored."),
    ("restore-status.json", {"state": "swapped"}, "A backup is being restored."),
    ("backup-status.json", {"state": "running"}, "A backup is being made."),
])
def test_not_while_something_else_is_under_way(old, name, what, why):
    old.put(name, what)
    r = old.api.post(URL)
    assert r.status_code == 409 and r.json()["detail"].startswith(why), r.text
    assert not (old.state / "rename-request").exists() and not (old.state / "rename-status.json").exists()


def test_not_before_the_files_are_said_to_be_here(old):
    from nasby import db
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
    try:
        assert "say first that your files are here" in old.api.post(URL).json()["detail"]
    finally:
        with db.connect() as c:
            db.set_state(c, "move_waiting", None)


def test_and_nothing_else_begins_meanwhile(old, monkeypatch):
    from nasby import db, pictures
    monkeypatch.setattr(pictures, "STATE_DIR", str(old.state))
    monkeypatch.setattr(pictures, "_chip_there", lambda: True)
    with db.connect() as c:
        for k, v in (("update_latest", "v9.9.9"), ("update_sha", "a" * 40)):
            db.set_state(c, k, v)
    old.put("nothing", "")
    for state in ("queued", "running"):
        old.put("rename-status.json", {"state": state, "message": "x", "at": ago(minutes=5)})
        there = sorted(os.listdir(old.state))
        for path, body in (("/api/updates/apply", {}), ("/api/updates/restart", {}), ("/api/updates/system", {"now": True}), ("/api/backups/run", {}),
                           ("/api/pictures/chip", {"on": True}), ("/api/move/restore", {"file": "undo", "password": TEST_PASSWORD})):
            r = old.api.post(path, json=body)
            assert r.status_code == 409 and ("something else" in r.text or "being renamed" in r.text), (path, r.text)
        assert sorted(os.listdir(old.state)) == there
    with db.connect() as c:
        for k in ("update_latest", "update_sha"):
            db.set_state(c, k, None)


def test_it_isnt_waited_for_until_the_end_of_time(old):
    old.put("rename-status.json", {"state": "queued", "message": "x", "at": ago(minutes=11)})
    assert old.shown()["state"] == "failed" and old.shown()["message"] == "The updater didn't answer, so nothing was changed."
    old.put("rename-status.json", {"state": "running", "message": "x", "at": ago(hours=5)})
    assert old.shown()["state"] == "running"                                    # a backup of a big database
    old.put("rename-status.json", {"state": "running", "message": "x", "at": ago(hours=7)})
    assert old.shown()["state"] == "failed" and "Restart the NAS" in old.shown()["message"]
    assert old.api.post("/api/backups/run").status_code == 200
    for broken in ("", "[]", "{", '{"state": "running"}', '{"state": "running", "at": "x"}'):
        old.put("rename-status.json", broken)
        assert old.shown()["state"] == ""
    old.put("rename-offer.json", "{")
    assert old.shown() is None


def test_with_its_new_name_nasbys_folder_is_still_left_alone(nas, monkeypatch):  # noqa: F811
    """The folder that's organized can have it inside. It's known by what it is, so under another name none of it gets onto the lists, and
    nothing counts as deleted. While it's under way the journal beside it isn't anybody's file either."""
    from nasby import changes, config, db, own, scanner
    monkeypatch.setattr(config, "EXCLUDE", [])
    monkeypatch.setattr(config, "MASS_CHANGE", 1)
    inside = nas.root / "docker/onenas"
    for f in ("state/x.json", "backups/nasby-1.dump", "postgres/base/1", "cache/a.jpg", "app/main.py", ".env"):
        (inside / f).parent.mkdir(parents=True, exist_ok=True)
        (inside / f).write_text("ours")
    (nas.root / "docker/other").mkdir()
    for f in ("docker/other/theirs.txt", "mine.txt"):
        (nas.root / f).write_text("x")

    def scan(folder):
        for k, v in (("STATE_DIR", nas.root / "docker" / folder / "state"), ("BACKUPS_MOUNT", nas.root / "docker" / folder / "backups"), ("NAS_ROOT", "/vol"), ("APPDATA", "/vol/docker"),
                     ("NASBY_FOLDER", folder), ("BACKUP_DIR", f"/vol/docker/{folder}/backups")):
            monkeypatch.setenv(k, str(v))
        with db.connect() as c:
            scanner.scan(c)
            assert own.holds(c, "docker") and own.has(f"docker/{folder}") and own.has(f"docker/{folder}/backups")
            return [r["path"] for r in c.execute("SELECT path FROM items ORDER BY path")], changes.watch(c), c.execute("SELECT count(*) AS n FROM file_events WHERE kind <> 'added'").fetchone()["n"]
    before = scan("onenas")
    assert before == (["docker/other/theirs.txt", "mine.txt"], None, 0)
    (nas.root / "docker/.nasby-rename").mkdir()
    (nas.root / "docker/.nasby-rename/journal").write_text("x")
    assert scan("onenas") == before
    os.rename(inside, nas.root / "docker/nasby")
    assert scan("nasby") == before


# ---------------------------------------------------------------- install.sh
def renaming(at, journal, names=""):
    (at.app / ".nasby-rename").mkdir()
    (at.app / ".nasby-rename/journal").write_text(journal)
    if names:
        (at.app / ".nasby-rename/names").write_text(names.replace("@", str(at.app)))


@pytest.mark.parametrize("folder", ["onenas", "nasby"])
def test_install_sh_leaves_an_install_alone_thats_being_renamed(installer, folder):  # noqa: F811
    d = old_install(installer.app, folder)
    renaming(installer, "2026-12-29T00:00:00Z asked\n2026-12-29T00:00:01Z stop\n2026-12-29T00:00:02Z folder\n")
    text = (d / ".env").read_text()
    rc, out = installer()
    assert rc and "is just being renamed" in out and "Nothing was changed" in out, out
    log = (installer.stub / "docker.log").read_text()
    assert "start nasby-rename" in log and "compose up" not in log and " run " not in log
    assert (d / ".env").read_text() == text and sorted(os.listdir(installer.app)) == [".nasby-rename", folder]


def test_install_sh_has_it_finished_when_its_container_was_removed(installer):  # noqa: F811
    """Nothing else would: the updater is among what was stopped."""
    old_install(installer.app, "nasby")
    renaming(installer, "2026-12-29T00:00:00Z stop\n", "@\nonenas\nnasby\nx\nx\nx\nx\nx\n")
    (installer.stub / "docker").write_text((installer.stub / "docker").read_text().replace('case "$*" in', 'case "$*" in\n  "start "*|"image inspect nasby-updater") exit 1 ;;', 1))
    rc, out = installer()
    assert rc and "is just being renamed" in out
    ran = [line for line in (installer.stub / "docker.log").read_text().splitlines() if " run " in line]
    at = installer.app
    assert len(ran) == 1 and ran[0].endswith(
        "run -d --pull never --name nasby-rename --restart always --network none --label com.docker.compose.project= --label com.docker.compose.service= "
        f"-e RENAME_IN={at} -e RENAME_AGAIN=again -v /var/run/docker.sock:/var/run/docker.sock -v {at}:{at} onenas-updater sh /rename.sh"), ran


def test_install_sh_finds_the_moved_install_and_makes_no_second_one(installer):  # noqa: F811
    d = old_install(installer.app, "nasby", "nasby")
    env = (d / ".env").read_text().replace("ONENAS_FOLDER=nasby", "NASBY_FOLDER=nasby").replace("ONENAS_PORT", "NASBY_PORT")
    (d / ".env").write_text(env)
    renaming(installer, "2026-12-29T00:00:00Z moved\n2026-12-29T00:00:00Z end\n")            # (it ended, and only its folder was left)
    rc, out = installer(ONENAS_PORT="8499")                       # the YAML from back then says it that way
    assert rc == 0 and f"Existing install found at {d}" in out, out
    assert "onenas" not in os.listdir(installer.app) and env_of(d)["COMPOSE_PROJECT_NAME"] == env_of(d)["DB_NAME"] == "nasby"


# ---------------------------------------------------------------- what's said
def test_the_page_says_what_happens_and_the_words_are_the_scripts():
    with open(os.path.join(ROOT, "app/web/src/updates.ts"), encoding="utf-8") as f:
        ts = f.read()
    row = ts[ts.index("export function renameHTML"):ts.index("let renPoll")]
    assert "Rename Nasby's folder" in row and "Nasby's folder, containers and database on your NAS are still called ${esc(r.folder)}. This gives them the name nasby." in row
    assert re.search(r"askAnyway\(\"Rename Nasby's folder now\? A backup is made first, .*it all goes back to how it was\.\"\)", ts)
    with open(os.path.join(ROOT, "updater/Dockerfile"), encoding="utf-8") as f:
        copied = f.read()
    for name in ("updater.sh", "start_up.sh", "rename.sh"):
        assert re.search(rf"^COPY .*\b{re.escape(name)}\b", copied, re.M), name
