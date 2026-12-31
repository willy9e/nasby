"""Update check, update request, and the updater script (against a local git repo, fake docker)."""
import json, os, shutil, stat, subprocess, sys
from conftest import ROOT, reset_db, client


def test_update_check_and_request():
    shutil.rmtree("/tmp/nasby-state", ignore_errors=True)
    reset_db()
    from nasby import api, config, db
    from fastapi.testclient import TestClient
    db.init(); config.AUTH["hash"] = None; config.invalidate()
    cl = client()
    u = cl.post("/api/updates/check").json()
    assert u["latest"] == "v9.9.9" and u["available"] and "**Big** new thing" in u["notes"] and "0.1.0" not in u["notes"], u
    assert cl.get("/api/config").json()["update_available"] is True
    r = cl.post("/api/updates/apply")
    assert r.status_code == 409 and "updater" in r.json()["detail"]          # updater not running
    os.makedirs("/tmp/nasby-state", exist_ok=True)
    import time; open("/tmp/nasby-state/updater-alive", "w").write(str(int(time.time())))
    assert cl.post("/api/updates/apply").json() == {"ok": True, "tag": "v9.9.9"}
    req = "/tmp/nasby-state/update-request.json"
    assert stat.S_IMODE(os.stat(req).st_mode) == 0o600
    d = json.load(open(req))
    assert d["sha"] == "a" * 40 and d["repo"] == "willy9e/nasby" and d["branch"] == "main"
    assert "token" not in d
    assert cl.get("/api/updates").json()["status"]["state"] == "queued"
    # a finished update for another version (left from an older install) isn't shown
    from nasby import __version__
    done = lambda tag: json.dump({"state": "done", "tag": tag, "message": "Updated"}, open("/tmp/nasby-state/update-status.json", "w"))
    done("v0.0.1"); assert cl.get("/api/updates").json()["status"] is None
    done("v" + __version__); assert cl.get("/api/updates").json()["status"]["state"] == "done"
    json.dump({"state": "failed", "tag": "v9.9.9", "message": "x"}, open("/tmp/nasby-state/update-status.json", "w"))
    assert cl.get("/api/updates").json()["status"]["state"] == "failed"     # failures still show
    # GitHub can't be reached -> friendly error
    old = config.GITHUB_API; config.GITHUB_API = "http://127.0.0.1:9"   # nothing listening
    assert cl.post("/api/updates/check").json()["check"]["ok"] is False
    config.GITHUB_API = old


def _run(cmd, cwd=None, env=None):
    return subprocess.run(cmd, cwd=cwd, env=env, shell=True, check=True, capture_output=True, text=True).stdout.strip()


def test_updater_script_installs_and_rolls_back(tmp_path):
    # "GitHub": a local bare repo with two releases
    origin = tmp_path / "gh" / "willy9e" / "nasby.git"; origin.parent.mkdir(parents=True)
    work = tmp_path / "work"; work.mkdir()
    g = "git -c user.name=t -c user.email=t@t"
    _run(f"git init -q -b main && echo v1 > VERSION && {g} add . && {g} commit -qm one", cwd=work)
    _run(f"git clone -q --bare {work} {origin}")
    _run(f"echo v2 > VERSION && echo ok > docker-ok && {g} add . && {g} commit -qm two && git push -q {origin} main", cwd=work)
    sha2 = _run("git rev-parse HEAD", cwd=work)
    # The NAS folder: plain files (not yet a git repo) plus untracked data that must survive
    app = tmp_path / "app"; app.mkdir(); (app / "VERSION").write_text("v1\n"); (app / ".env").write_text("SECRET=1\n")
    (app / "postgres").mkdir(); (app / "postgres" / "data").write_text("db")
    st = tmp_path / "state"; st.mkdir()
    # fake docker: succeeds only if the checkout has docker-ok
    bin_ = tmp_path / "bin"; bin_.mkdir()
    (bin_ / "docker").write_text('#!/bin/sh\necho "docker $*"\n[ -f docker-ok ] || exit 1\n'); (bin_ / "docker").chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", APP=str(app), ST=str(st), ONCE="1",
               GIT_BASE=str(tmp_path / "gh"), HOME=str(tmp_path))
    script = os.path.join(ROOT, "updater", "updater.sh")
    # git, noting how it was asked to fetch
    (bin_ / "git").write_text(f'#!/bin/sh\ncase " $* " in *" fetch "*) echo "prompt=$GIT_TERMINAL_PROMPT $*" >> "{tmp_path}/git.log" ;; esac\n'
                              f'exec "{shutil.which("git")}" "$@"\n'); (bin_ / "git").chmod(0o755)

    # the version before this one puts a "token" in its request: it still installs, and the token isn't used
    (st / "update-request.json").write_text(json.dumps({"tag": "v2", "sha": sha2, "repo": "willy9e/nasby", "branch": "main", "token": "old"}))
    _run(f"sh {script}", env=env)
    status = json.load(open(st / "update-status.json"))
    assert status["state"] == "done", (status, (st / "update.log").read_text())
    assert (app / "VERSION").read_text() == "v2\n" and (app / ".env").read_text() == "SECRET=1\n"
    assert (app / "postgres" / "data").read_text() == "db" and (st / "deployed-version").read_text().strip() == "v2"
    assert "up -d --build --no-deps web worker intake" in (st / "update.log").read_text()
    fetched = (tmp_path / "git.log").read_text()
    assert fetched.startswith("prompt=0 fetch ") and "Authorization" not in fetched, fetched

    # a broken release rolls back
    _run(f"git rm -q docker-ok && echo v3 > VERSION && {g} commit -qam three && git push -q {origin} main", cwd=work)
    sha3 = _run("git rev-parse HEAD", cwd=work)
    (st / "update-request.json").write_text(json.dumps({"tag": "v3", "sha": sha3, "repo": "willy9e/nasby", "branch": "main"}))
    _run(f"sh {script}", env=env)
    status = json.load(open(st / "update-status.json"))
    assert status["state"] == "failed" and "previous one" in status["message"]
    assert (app / "VERSION").read_text() == "v2\n"

    # junk requests are refused
    (st / "update-request.json").write_text(json.dumps({"tag": "x", "sha": "; rm -rf /", "repo": "a/b"}))
    _run(f"sh {script}", env=env)
    assert json.load(open(st / "update-status.json"))["state"] == "failed"

    # only the repo and branch from .env: a request for any other is refused, and nothing changes
    evil = tmp_path / "gh" / "evil" / "nasby.git"; evil.parent.mkdir(parents=True)
    _run(f"git clone -q --bare {origin} {evil}")
    for repo, branch in (("evil/nasby", "main"), ("willy9e/nasby", "other"), ("willy9e/nasby", "--upload-pack=x")):
        (st / "update-request.json").write_text(json.dumps({"tag": "v2", "sha": sha2, "repo": repo, "branch": branch}))
        _run(f"sh {script}", env=env)
        s = json.load(open(st / "update-status.json"))
        assert s["state"] == "failed" and "Refused" in s["message"], (repo, branch, s)
        assert (app / "VERSION").read_text() == "v2\n"
    env2 = dict(env, UPDATE_REPO="evil/nasby")                           # set in .env = allowed
    (st / "update-request.json").write_text(json.dumps({"tag": "v2", "sha": sha2, "repo": "evil/nasby", "branch": "main"}))
    _run(f"sh {script}", env=env2)
    assert json.load(open(st / "update-status.json"))["state"] == "done"


def test_update_source_cant_be_set_from_the_page():
    import psycopg
    from psycopg.types.json import Jsonb
    from nasby import config, db
    cl = client()
    r = cl.put("/api/settings", json={"update_repo": "evil/repo"})
    assert r.status_code == 400 and "update_repo" in r.json()["detail"]
    assert cl.put("/api/settings", json={"update_branch": "evil"}).status_code == 400
    assert "update_repo" not in cl.get("/api/settings").json()["values"]
    # a value saved by an older version is dropped on start, and never used
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('update_repo', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                  (Jsonb("evil/repo"),))
    db.init()
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
        assert c.execute("SELECT 1 FROM settings WHERE key = 'update_repo'").fetchone() is None
    config.apply([("update_repo", "evil/repo")])
    assert config.UPDATE_REPO == "willy9e/nasby"
    assert cl.get("/api/updates").json()["repo"] == "willy9e/nasby"


def test_a_saved_github_token_is_dropped():
    import psycopg
    from psycopg.types.json import Jsonb
    from nasby import config, db
    cl = client()
    assert cl.put("/api/settings", json={"github_token": "x"}).status_code == 400
    assert "github_token" not in cl.get("/api/settings").json()["values"]
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('github_token', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                  (Jsonb("x"),))
    db.init()
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
        assert c.execute("SELECT 1 FROM settings WHERE key = 'github_token'").fetchone() is None


def test_no_request_to_github_carries_a_token():
    """A GITHUB_TOKEN line can still be in .env: started with it, Nasby sends it nowhere."""
    client()
    code = """
import requests
seen, get = [], requests.get
requests.get = lambda *a, **k: (seen.append(k["headers"]), get(*a, **k))[1]
from nasby import db, updates
with db.connect() as c:
    assert updates.check(c)["ok"]
assert len(seen) >= 4 and not any("Authorization" in h for h in seen), seen
"""
    env = dict(os.environ, GITHUB_TOKEN="x", PYTHONPATH=os.path.join(ROOT, "app"))
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_a_refusal_from_github_is_said_as_it_is(monkeypatch):
    from types import SimpleNamespace
    from nasby import db, updates
    cl = client()
    wait = "GitHub is turning away requests from this network for now. Try again in an hour."
    gone = "GitHub has no public repository willy9e/nasby with a branch main."
    for code, said in ((403, wait), (429, wait), (401, gone), (404, gone), (422, gone)):
        monkeypatch.setattr(updates.requests, "get", lambda *a, **k: SimpleNamespace(status_code=code))
        with db.connect() as c:
            assert updates.check(c) == {"ok": False, "message": said}, code
        monkeypatch.undo()
        assert cl.get("/api/updates").json()["error"] == said


def test_update_check_frequency():
    reset_db()
    from datetime import datetime, timedelta, timezone
    from nasby import config, db, updates
    db.init(); config.invalidate()
    f = config._update_freq
    assert [f(v) for v in (True, "true", False, "false", "weekly", "MONTHLY", "off", "junk", None)] == \
        ["daily", "daily", "off", "off", "weekly", "monthly", "off", "daily", "daily"]   # old yes/no still works
    c = db.connect()
    now = datetime.now(timezone.utc)
    ago = lambda **kw: db.set_state(c, "update_checked", (now - timedelta(**kw)).isoformat())
    try:
        config.UPDATE_CHECK = "daily"
        db.set_state(c, "update_checked", ""); assert updates.due(c)          # never checked
        ago(hours=23); assert not updates.due(c)
        ago(hours=25); assert updates.due(c)
        config.UPDATE_CHECK = "weekly"; assert not updates.due(c)
        ago(days=8); assert updates.due(c)
        config.UPDATE_CHECK = "monthly"; assert not updates.due(c)
        ago(days=31); assert updates.due(c)
        config.UPDATE_CHECK = "off"; assert not updates.due(c)
    finally:
        config.UPDATE_CHECK = "daily"


def test_addon_services_come_from_the_repo_not_the_request(tmp_path):
    """The web container names add-ons; their containers come from addons/<id>/compose.json in
    the updater's own copy, and an add-on taken off has its container removed."""
    import socket
    app = tmp_path / "app"; (app / "addons" / "docedit").mkdir(parents=True)
    (app / "addons" / "docedit" / "compose.json").write_text(json.dumps(
        {"services": {"docedit": {"image": "onlyoffice/documentserver:10.0.0.1"}}}))
    st = tmp_path / "state"; st.mkdir()
    sock = tmp_path / "d.sock"; s = socket.socket(socket.AF_UNIX); s.bind(str(sock))
    bin_ = tmp_path / "bin"; bin_.mkdir()
    (bin_ / "docker").write_text('#!/bin/sh\necho "docker $*" >> "$ST/docker.log"\n'); (bin_ / "docker").chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", APP=str(app), ST=str(st), ONCE="1",
               DOCKER_SOCK=str(sock), HOME=str(tmp_path))
    script = os.path.join(ROOT, "updater", "updater.sh")
    # an id that isn't a folder with compose.json, and one that tries to escape, are ignored
    (st / "addons-services.json").write_text(json.dumps({"ids": ["docedit", "../../etc", "nope"]}))
    (st / "addons-request").write_text("1")
    _run(f"sh {script}", env=env)
    comp = json.loads((st / "addons.compose.yml").read_text())
    assert list(comp["services"]) == ["docedit"], comp
    assert json.loads((st / "addons-applied").read_text()) == ["docedit"]
    log = (st / "docker.log").read_text()
    assert "pull -q docedit" in log and "up -d --no-deps --remove-orphans docedit" in log
    assert not (st / "addons-request").exists()
    # one with several to choose from: "id.name" runs compose.<name>.json
    (app / "addons" / "remote").mkdir()
    (app / "addons" / "remote" / "compose.tailscale.json").write_text(json.dumps({"services": {"remote-tailscale": {"image": "x"}}}))
    (st / "addons-services.json").write_text(json.dumps({"ids": ["docedit", "remote.tailscale", "remote.nope", "remote./../x", "remote"], "version": "1"}))
    (st / "addons-request").write_text("1")
    _run(f"sh {script}", env=env)
    assert sorted(json.loads((st / "addons.compose.yml").read_text())["services"]) == ["docedit", "remote-tailscale"]
    assert json.loads((st / "addons-applied").read_text()) == ["docedit", "remote.tailscale"]
    # taken off: nothing left in the file, and the orphan is removed
    (st / "addons-services.json").write_text(json.dumps({"ids": []}))
    (st / "addons-request").write_text("1")
    _run(f"sh {script}", env=env)
    assert json.loads((st / "addons.compose.yml").read_text()) == {"services": {}}
    assert json.loads((st / "addons-applied").read_text()) == []
    assert "up -d --no-deps --remove-orphans web" in (st / "docker.log").read_text()
    s.close()
