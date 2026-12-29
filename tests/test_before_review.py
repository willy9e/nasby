"""What the review of the new names turned up. Each of these failed before it was repaired."""
import json
import os
import subprocess

import pytest

from conftest import ROOT  # noqa: F401
from test_assistants_extension import _runner
from conftest import TEST_PASSWORD
from test_before_names import MAIL, OLD_APP, S3, SFTP, _put_rows, cookies, nas, row, with_cookies  # noqa: F401  (nas: a fixture)
from test_nasby_install import FIXTURES, compose, env_of, install_of, upgrade

OLD_COMPOSE = os.path.join(FIXTURES, "docker-compose-0.39.0.yml")


# ---------------------------------------------------------------- .env: an install from before is never taken for a new one
def by_hand(tmp_path, *leave_out):
    """An .env as 0.39.0's README had it made: .env.example with a few lines filled in. No DB_USER: only upgrade-env.sh writes that."""
    lines = {"NAS_ROOT": "/n", "APPDATA": tmp_path, "ONENAS_FOLDER": "onenas", "COMPOSE_PROJECT_NAME": "onenas", "ONENAS_PORT": "8484", "DB_PASSWORD": "p"}
    return "".join(f"{k}={v}\n" for k, v in lines.items() if k not in leave_out)


@pytest.mark.parametrize("leave_out", [(), ("ONENAS_FOLDER",), ("ONENAS_FOLDER", "COMPOSE_PROJECT_NAME")])
@pytest.mark.parametrize("line", ["NASBY_TRUSTED_PROXIES=172.18.0.1", "NASBY_BIND=0.0.0.0", "NASBY_PORT=8484"])
def test_a_setting_under_its_new_name_doesnt_make_an_old_install_a_new_one(tmp_path, line, leave_out):
    """Somebody reads today's README and adds a line from it to .env before updating."""
    d = install_of(tmp_path, by_hand(tmp_path, *leave_out) + line + "\n")
    was = compose(env_of(d), OLD_COMPOSE)
    env = upgrade(d)
    now = compose(env)
    for k in ("project", "database", "db"):
        assert now[k] == was[k], k
    assert f"{tmp_path}/onenas/postgres:/var/lib/postgresql/data" in now["mounts"]
    assert compose(env, OLD_COMPOSE)["database"] == was["database"]              # and 0.39.0 still finds it, if the update fails


@pytest.mark.parametrize("leave_out", [(), ("ONENAS_FOLDER",), ("ONENAS_FOLDER", "COMPOSE_PROJECT_NAME")])
def test_cut_off_anywhere_it_goes_on_with_the_same_install(tmp_path, leave_out):
    """The power goes, or the disk is full, between two lines that upgrade-env.sh writes."""
    d = install_of(tmp_path, by_hand(tmp_path, *leave_out))
    start = (d / ".env").read_text()
    was = compose(env_of(d), OLD_COMPOSE)
    upgrade(d)
    whole = (d / ".env").read_text()
    assert whole.startswith(start)
    lines = whole[len(start):].splitlines(keepends=True)
    for n in range(len(lines)):
        (d / ".env").write_text(start + "".join(lines[:n]))
        now = compose(upgrade(d))
        assert {k: now[k] for k in ("project", "database", "db")} == {k: was[k] for k in ("project", "database", "db")}, (n, lines[:n])
        assert f"{tmp_path}/onenas/postgres:/var/lib/postgresql/data" in now["mounts"], (n, lines[:n])


def test_its_lines_renamed_by_hand_it_is_still_the_same_install(tmp_path):
    d = install_of(tmp_path, by_hand(tmp_path).replace("ONENAS_", "NASBY_"))
    env = upgrade(d)
    assert env["DB_USER"] == env["DB_NAME"] == "onenas" and env["COMPOSE_PROJECT_NAME"] == env["NASBY_FOLDER"] == "onenas"


@pytest.mark.parametrize("project", [{"COMPOSE_PROJECT_NAME": "onenas"}, {}], ids=["example", "no-project-name"])
def test_updated_by_hand_without_the_script_it_finds_its_database(project):
    """git pull and docker compose up, as anyone who set it up by hand may do. Under another project name a second database would start on
    the same files."""
    was = {"NAS_ROOT": "/n", "APPDATA": "/a", "ONENAS_FOLDER": "onenas", "ONENAS_PORT": "8484", "DB_PASSWORD": "p", **project}
    assert {k: v for k, v in compose(was).items() if k != "mounts"} == {k: v for k, v in compose(was, OLD_COMPOSE).items() if k != "mounts"}
    assert "/a/onenas/postgres:/var/lib/postgresql/data" in compose(was)["mounts"]


@pytest.mark.parametrize("empty", ["COMPOSE_PROJECT_NAME", "DB_USER", "DB_NAME", "NASBY_FOLDER", "ONENAS_FOLDER"])
def test_a_line_left_empty_means_what_it_meant_before(tmp_path, empty):
    """Compose takes the default for an empty line too, and the default was onenas."""
    folder = "onenas" if empty == "ONENAS_FOLDER" else "docs"
    d = install_of(tmp_path, by_hand(tmp_path, empty).replace("ONENAS_FOLDER=onenas", f"ONENAS_FOLDER={folder}") + f"{empty}=\n", folder=folder)
    was = compose(env_of(d), OLD_COMPOSE)
    now = compose(upgrade(d))
    assert {k: now[k] for k in ("project", "database", "db")} == {k: was[k] for k in ("project", "database", "db")}
    assert f"{tmp_path}/{folder}/postgres:/var/lib/postgresql/data" in now["mounts"]
    text = (d / ".env").read_text()
    upgrade(d)
    assert (d / ".env").read_text() == text


# ---------------------------------------------------------------- settings
def test_a_proxy_taken_out_of_env_isnt_trusted_by_its_old_line(monkeypatch):
    """The note in .env says that NASBY_* counts. So who empties that line trusts nobody any more."""
    from nasby import clients, config
    monkeypatch.setenv("ONENAS_TRUSTED_PROXIES", "10.0.0.0/8")
    monkeypatch.setenv("NASBY_TRUSTED_PROXIES", "")
    assert not clients.networks(config.env("NASBY_TRUSTED_PROXIES"))
    monkeypatch.delenv("NASBY_TRUSTED_PROXIES")
    assert clients.networks(config.env("NASBY_TRUSTED_PROXIES"))


def _updating(monkeypatch, tmp_path, state):
    from nasby import updates
    monkeypatch.setattr(updates, "STATE_DIR", str(tmp_path))
    (tmp_path / "update-status.json").write_text(json.dumps({"state": state, "tag": "v0.40.0"}))


def _settings():
    return {r["key"]: r["value"] for r in row("settings")}


def _put(key, value, ago="0 minutes"):
    from nasby import db
    from psycopg.types.json import Jsonb
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value, updated_at) VALUES (%s, %s, now() - %s::interval) "
                  "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at", (key, Jsonb(value), ago))


def test_an_update_that_goes_back_leaves_0_39_0_its_address(nas, monkeypatch, tmp_path):  # noqa: F811
    """The new version's pages have started, another part of it doesn't, and the updater goes back to 0.39.0."""
    from nasby import db
    _put("onenas_url", "http://nas.local:8484", "1 day")
    _updating(monkeypatch, tmp_path, "running")
    for _ in range(2):                                             # the pages and the worker both do this
        db.init()
        assert _settings()["nasby_url"] == _settings()["onenas_url"] == "http://nas.local:8484"
    _put("onenas_url", "http://since.local", "1 hour")             # changed on 0.39.0, before the next update
    db.init()
    assert _settings()["nasby_url"] == "http://since.local"
    _put("nasby_url", "http://chosen.local")                       # changed on this one, while the old row is still there
    db.init()
    assert _settings()["nasby_url"] == "http://chosen.local"
    _updating(monkeypatch, tmp_path, "done")                       # and once it's through, the old one goes
    db.init()
    assert _settings()["nasby_url"] == "http://chosen.local" and "onenas_url" not in _settings()


def test_an_update_that_goes_back_signs_nobody_out(nas, monkeypatch, tmp_path):  # noqa: F811
    """0.39.0 knows the old cookie only. So a browser keeps that one until the update is through."""
    old = nas.token("Ed")
    _updating(monkeypatch, tmp_path, "running")
    for path in ("/", "/api/me"):
        r = with_cookies(nas, onenas_session=old).get(path)
        assert r.status_code == 200 and not cookies(r), path
    _updating(monkeypatch, tmp_path, "done")
    assert set(cookies(with_cookies(nas, onenas_session=old).get("/api/me"))) == {"nasby_session", "onenas_session"}


def _load_settings():
    from nasby import config, db
    with db.connect() as c:
        config.invalidate()
        config.refresh(c, max_age=0)


@pytest.mark.parametrize("offsite", [S3, SFTP, [*SFTP, ("offsite_path", "")]], ids=["s3", "sftp", "sftp-emptied"])
def test_a_settings_file_an_older_app_saved_doesnt_move_the_copies(nas, offsite):  # noqa: F811
    """It's in the old format, where no folder means the old default. This NAS never had that one."""
    from nasby import config
    _put_rows([*MAIL, *offsite])
    _load_settings()
    f = nas.login(agent=OLD_APP)[0].post("/api/config-backup/export", json={"passphrase": "a long passphrase", "password": TEST_PASSWORD})
    r = nas.api.post("/api/config-backup/restore", json={"file": f.text, "passphrase": "a long passphrase", "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    assert (config.OFFSITE_PATH or "nasby-backups", config.MAIL_MOVE_TO) == ("nasby" if len(offsite) == len(SFTP) or offsite is S3 else "nasby-backups", "Nasby")


def test_the_sftp_folder_written_down_by_its_name_is_still_the_same_place(nas):  # noqa: F811
    """Else none of the copies there would be known to be this NAS's own, and nothing would be cleared out of them until somebody said so."""
    from nasby import before, config, db, offsite_files
    _put_rows([*SFTP, ("offsite_path", "")])
    _load_settings()
    was = offsite_files._address()
    with db.connect() as c:
        c.execute("DELETE FROM state WHERE key = 'kept_names'")
        before.keep_names(c)
    _load_settings()
    assert config.OFFSITE_PATH == "onenas-backups" and offsite_files._address() == was


def test_an_app_with_an_endless_version_is_answered(nas):  # noqa: F811
    assert nas.login("Ed", "Nasby-iOS/" + "9" * 5000)[0].get("/api/me").status_code == 200


# ---------------------------------------------------------------- the browser
FULL = """
import { readFileSync } from "node:fs";
import * as module from "node:module";
if (!module.stripTypeScriptTypes) { console.log('"old"'); process.exit(); }
class Store {
  constructor() { this.m = new Map(); this.room = Infinity; }
  get length() { return this.m.size; }
  key(i) { return [...this.m.keys()][i] ?? null; }
  getItem(k) { return this.m.get(k) ?? null; }
  removeItem(k) { this.m.delete(k); }
  setItem(k, v) { const m = new Map(this.m).set(k, v); if ([...m].flat().join("").length > this.room) throw new Error("full"); this.m = m; }
}
globalThis.localStorage = new Store(); globalThis.sessionStorage = new Store();
for (const [k, v] of [["hub.layout", "wide"], ["onenas.sign", "x".repeat(900)], ["onenas.mode", "dark"]]) localStorage.setItem(k, v);
localStorage.room = [...localStorage.m].flat().join("").length;
const { carryStorage } = await import("data:text/javascript," + encodeURIComponent(module.stripTypeScriptTypes(readFileSync(process.env.BEFORE_TS, "utf8"))));
carryStorage();
const kept = Object.fromEntries(localStorage.m);
localStorage.room += 60; carryStorage(); localStorage.setItem("onenas-signed-out", String(Date.now())); localStorage.room = [...localStorage.m].flat().join("").length;
carryStorage();                 // somebody has signed out on a page from before, still open
console.log(JSON.stringify({ kept, forget: localStorage.getItem("nasby-forget") }));
"""


def test_a_browser_with_no_room_left_keeps_its_choices_and_forgets_who_signed_out(tmp_path):
    node, env = _runner()
    (tmp_path / "full.mjs").write_text(FULL)
    r = subprocess.run([*node, "--no-warnings", str(tmp_path / "full.mjs")], capture_output=True, text=True, timeout=60,
                       env={**os.environ, **env, "BEFORE_TS": os.path.join(ROOT, "app", "web", "src", "before.ts")})
    assert r.returncode == 0, r.stderr
    if r.stdout.strip() == '"old"':
        pytest.skip("this node can't read TypeScript")
    kept, forget = json.loads(r.stdout).values()
    assert kept["nasby.mode"] == "dark" and len(kept["nasby.sign"]) == 900 and kept["nasby.layout"] == "wide", kept
    assert not [k for k in kept if k.startswith(("onenas.", "hub."))]
    assert forget == "1"
