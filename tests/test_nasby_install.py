"""A new install is called nasby throughout; one that's there under the old name, onenas, updates in place.

install.sh and upgrade-env.sh are run for real, with stand-ins for Docker, the download and being root. What
docker-compose.yml does with the .env they leave is worked out by compose() below, the way Docker Compose does it."""
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import tarfile

import pytest

from conftest import ROOT

FIXTURES = os.path.join(ROOT, "tests", "fixtures")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- what Docker Compose makes of a file and an .env

def interpolate(text, env):
    """${A}, ${A:-default} and defaults that are themselves variables, as Compose 2.3 and newer read them."""
    out, i = [], 0
    while i < len(text):
        if text.startswith("$$", i):
            out.append("$"); i += 2
        elif text.startswith("${", i):
            depth, j = 0, i
            while True:
                if text.startswith("${", j):
                    depth += 1; j += 2
                    continue
                if text[j] == "}":
                    depth -= 1
                    if not depth:
                        break
                j += 1
            name, op, default = re.fullmatch(r"(\w+)(:-)?(.*)", text[i + 2:j], re.S).groups()
            value = env.get(name, "")
            out.append(value if value or not op else interpolate(default, env))
            i = j + 1
        else:
            out.append(text[i]); i += 1
    return "".join(out)


def env_of(folder):
    with open(os.path.join(folder, ".env"), encoding="utf-8") as f:
        return dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line and not line.startswith("#"))


def compose(env, path=os.path.join(ROOT, "docker-compose.yml")):
    """What matters of the result: the project, where things are mounted from, the database and the port."""
    with open(path, encoding="utf-8") as f:
        lines = [ln for ln in f.read().splitlines() if not ln.lstrip().startswith("#")]
    y = interpolate("\n".join(lines), env)
    return {
        "project": re.search(r"^name: (.*)$", y, re.M).group(1),
        "mounts": sorted(set(re.findall(r"^\s*- (/\S+?:/\S+)$", y, re.M))),
        "database": sorted(set(re.findall(r"postgresql://\S+", y))),
        "db": sorted(set(re.findall(r"(?:POSTGRES_USER|POSTGRES_DB|PGUSER|PGDATABASE): (\S+)", y))),
        "port": re.search(r'^\s*- "(.*):8080"$', y, re.M).group(1),
    }


# ---------------------------------------------------------------- docker-compose.yml, .env.example, the YAML to paste

def test_a_new_installs_env_names_everything_nasby():
    env = dict(line.split("=", 1) for line in read(".env.example").splitlines() if "=" in line and not line.startswith("#"))
    assert env["NASBY_FOLDER"] == env["COMPOSE_PROJECT_NAME"] == "nasby" and env["NASBY_PORT"] == "8484"
    assert not [k for k in env if k.startswith("ONENAS_")]
    got = compose(dict(env, APPDATA="/a", NAS_ROOT="/n", DB_PASSWORD="p"))
    assert got["project"] == "nasby" and got["db"] == ["nasby"] and got["port"] == "0.0.0.0:8484"
    assert got["database"] == ["postgresql://nasby:p@db:5432/nasby"]
    assert "/a/nasby/postgres:/var/lib/postgresql/data" in got["mounts"] and "/a/nasby/backups:/backups" in got["mounts"]
    assert not [m for m in got["mounts"] if "onenas" in m]


def test_compose_reads_the_new_name_first_and_the_old_one_after():
    y = re.sub(r"\$\{(?:DB_\w+|COMPOSE_PROJECT_NAME):-\$\{ONENAS_FOLDER:-nasby\}\}", "", read("docker-compose.yml"))        # what's called like the folder: test_before_review.py
    for name in ("FOLDER", "BIND", "PORT"):
        uses = re.findall(r"\$\{(?:NASBY|ONENAS)_%s\b" % name, y)
        assert uses and y.count("${NASBY_%s:-${ONENAS_%s:-" % (name, name)) * 2 == len(uses), name
    base = {"APPDATA": "/a", "NAS_ROOT": "/n", "DB_PASSWORD": "p"}
    old = compose(dict(base, ONENAS_FOLDER="hub", ONENAS_PORT="1", ONENAS_BIND="127.0.0.1"))
    assert old["port"] == "127.0.0.1:1" and "/a/hub/state:/state" in old["mounts"]
    both = compose(dict(base, ONENAS_FOLDER="hub", ONENAS_PORT="1", NASBY_FOLDER="x", NASBY_PORT="2"))
    assert both["port"] == "0.0.0.0:2" and "/a/x/state:/state" in both["mounts"]
    web = y.split("\n  web:")[1].split("\n  intake:")[0]
    assert "NASBY_FOLDER: ${NASBY_FOLDER:-${ONENAS_FOLDER:-nasby}}" in web


def test_add_ons_keep_their_data_in_the_installs_own_folder():
    found = []
    for f in glob.glob(os.path.join(ROOT, "addons", "*", "compose*.json")):
        for s in json.load(open(f))["services"].values():
            found += [v for v in s.get("volumes", []) if "APPDATA" in v]
    assert len(found) >= 4
    for v in found:
        assert interpolate(v, {"APPDATA": "/a"}).startswith("/a/nasby/")
        assert interpolate(v, {"APPDATA": "/a", "ONENAS_FOLDER": "onenas"}).startswith("/a/onenas/")
        assert interpolate(v, {"APPDATA": "/a", "ONENAS_FOLDER": "onenas", "NASBY_FOLDER": "nasby"}).startswith("/a/nasby/")


def test_the_yaml_to_paste_installs_nasby():
    y = read("nasby-install.yml")
    assert "name: nasby-install\n" in y and "APPDATA/nasby" in y and "NASBY_PORT:" in y
    assert not os.path.exists(os.path.join(ROOT, "onenas-install.yml"))


# ---------------------------------------------------------------- upgrade-env.sh

def upgrade(folder):
    subprocess.run(["sh", os.path.join(ROOT, "scripts", "upgrade-env.sh"), str(folder)], check=True)
    return env_of(folder)


def install_of(tmp_path, env_text, database=True, folder="onenas"):
    d = tmp_path / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / ".env").write_text(env_text)
    if database:
        (d / "postgres").mkdir(exist_ok=True)
        (d / "postgres" / "PG_VERSION").write_text("16\n")
    return d


def old_env(tmp_path, more="", user="onenas"):
    """An .env as 0.39.0's install.sh and upgrade-env.sh left it."""
    db = f"DB_USER={user}\nDB_NAME={user}\n" if user else ""
    return (f"NAS_ROOT=/n\nAPPDATA={tmp_path}\nONENAS_FOLDER=onenas\nCOMPOSE_PROJECT_NAME=onenas\nONENAS_PORT=8499\n"
            f"DB_PASSWORD=p\n{db}BACKUP_DIR={tmp_path}/onenas/backups\nCOMPOSE_FILE=docker-compose.yml\n{more}")


@pytest.mark.parametrize("user", ["onenas", "hub"])
def test_an_older_env_gets_the_new_names_beside_the_old_ones(tmp_path, user):
    d = install_of(tmp_path, old_env(tmp_path, "ONENAS_BIND=127.0.0.1\nONENAS_URL=http://nas:8499\nONENAS_TRUSTED_PROXIES=10.0.0.1", user))
    before, inode = env_of(d), (d / ".env").stat().st_ino
    env = upgrade(d)
    for k in ("FOLDER", "PORT", "BIND", "URL", "TRUSTED_PROXIES"):
        assert env[f"NASBY_{k}"] == env[f"ONENAS_{k}"] == before[f"ONENAS_{k}"], k
    assert env["DB_USER"] == env["DB_NAME"] == user and env["COMPOSE_PROJECT_NAME"] == "onenas"
    assert env["BACKUP_DIR"] == f"{tmp_path}/onenas/backups" and (d / ".env").stat().st_ino == inode
    text = (d / ".env").read_text()
    assert re.search(r"^# .*NASBY_.*counts", text, re.M)
    upgrade(d)
    assert (d / ".env").read_text() == text                                    # nothing changes the second time


def test_edited_by_hand_the_new_name_counts_and_neither_line_is_overwritten(tmp_path):
    d = install_of(tmp_path, old_env(tmp_path))
    upgrade(d)
    (d / ".env").write_text((d / ".env").read_text().replace("\nNASBY_PORT=8499", "\nNASBY_PORT=9000"))
    env = upgrade(d)
    assert env["NASBY_PORT"] == "9000" and env["ONENAS_PORT"] == "8499" and compose(env)["port"] == "0.0.0.0:9000"


@pytest.mark.parametrize("user", ["onenas", "hub"])
def test_0_39_0_starts_again_with_the_env_an_update_left(tmp_path, user):
    d = install_of(tmp_path, old_env(tmp_path, user=user))
    old = os.path.join(FIXTURES, "docker-compose-0.39.0.yml")
    was = compose(env_of(d), old)
    env = upgrade(d)
    assert compose(env, old) == was
    now = compose(env)
    assert now == was                                                          # and this version starts the same things
    assert was["project"] == "onenas" and was["db"] == [user] and was["port"] == "0.0.0.0:8499"


def test_an_env_that_left_everything_to_the_defaults_has_them_written_down(tmp_path):
    """Set up by hand: what 0.39.0's docker-compose.yml took for granted must not become nasby's."""
    d = install_of(tmp_path, f"NAS_ROOT=/n\nAPPDATA={tmp_path}\nDB_PASSWORD=p\nONENAS_PORT=8499\n")
    old = os.path.join(FIXTURES, "docker-compose-0.39.0.yml")
    was = compose(env_of(d), old)
    env = upgrade(d)
    assert env["NASBY_FOLDER"] == env["COMPOSE_PROJECT_NAME"] == "onenas" and env["DB_USER"] == env["DB_NAME"] == "onenas"
    assert env["BACKUP_DIR"] == f"{tmp_path}/onenas/backups"
    now = compose(env)
    assert now["project"] == was["project"] and now["database"] == was["database"]
    assert f"{tmp_path}/onenas/postgres:/var/lib/postgresql/data" in now["mounts"]


def test_the_name_of_the_database(tmp_path):
    def names(env_text, database, folder):
        d = install_of(tmp_path / folder, env_text, database, "app")
        e = upgrade(d)
        return e.get("DB_USER"), e.get("DB_NAME")
    a = f"APPDATA={tmp_path}/none\nDB_PASSWORD=p\n"
    assert names(a + "HUB_FOLDER=onenas\nHUB_PORT=1\n", True, "a") == ("hub", "hub")            # from before 0.1.0
    assert names(a, True, "b") == ("hub", "hub")                                               # the same, written by hand
    assert names(a + "ONENAS_FOLDER=onenas\n", True, "c") == ("onenas", "onenas")              # by hand, never updated
    assert names(a + "ONENAS_FOLDER=onenas\n", False, "d") == ("onenas", "onenas")
    assert names(a + "NASBY_FOLDER=nasby\n", True, "e") == ("nasby", "nasby")                  # a new one, set up by hand
    assert names(a + "NASBY_FOLDER=nasby\n", False, "f") == ("nasby", "nasby")
    assert names(a + "ONENAS_FOLDER=onenas\nDB_NAME=mine\n", True, "g") == ("onenas", "mine")  # the one that was left out


def test_a_new_env_without_backup_dir_or_old_names(tmp_path):
    d = install_of(tmp_path, f"APPDATA={tmp_path}\nNASBY_FOLDER=nasby\nDB_PASSWORD=p\n", False, "nasby")
    env = upgrade(d)
    assert env["BACKUP_DIR"] == f"{tmp_path}/nasby/backups" and env["COMPOSE_PROJECT_NAME"] == "nasby"
    assert not [k for k in env if k.startswith("ONENAS_")]
    text = (d / ".env").read_text()
    upgrade(d)
    assert (d / ".env").read_text() == text


# ---------------------------------------------------------------- install.sh

STUBS = {
    "id": '[ "$1" = -u ] && { echo 0; exit 0; }; exec /usr/bin/id "$@"',
    "docker": '''echo "$PWD: $*" >> "$STUB/docker.log"
case "$*" in
  *"-f - config"*) cat >/dev/null; [ -f "$STUB/oldcompose" ] && echo 'image: a$${NASBY_PROBE2:-b}c' || echo "image: abc" ;;
  "ps "*) cat "$STUB/running" 2>/dev/null ;;
  "inspect "*) cat "$STUB/mounts" 2>/dev/null ;;
esac
exit 0''',
    "curl": '''case "$*" in *codeload*) cat "$STUB/code.tar.gz" ;; *api/health*) echo "$*" >> "$STUB/health.log" ;; esac''',
}


@pytest.fixture(scope="module")
def code(tmp_path_factory):
    """This checkout, as GitHub would hand it out."""
    out = tmp_path_factory.mktemp("code") / "code.tar.gz"
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z", "app/nasby", "scripts", "tika", "backup", "updater", "docker-compose.yml",
                            ".env.example"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0")
    with tarfile.open(out, "w:gz") as t:
        for f in filter(None, files):
            if os.path.isfile(os.path.join(ROOT, f)):
                t.add(os.path.join(ROOT, f), arcname=f"onenas-main/{f}")
    return out


@pytest.fixture()
def nas(tmp_path, code):
    stub, appdata, files = tmp_path / "stub", tmp_path / "docker", tmp_path / "files"
    for d in (stub, appdata, files):
        d.mkdir()
    shutil.copy(code, stub / "code.tar.gz")
    for name, body in STUBS.items():
        (stub / name).write_text(f"#!/bin/sh\n{body}\n"); (stub / name).chmod(0o755)

    def run(**more):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("NASBY_", "ONENAS_", "COMPOSE_", "DB_"))
               and k not in ("APPDATA", "NAS_ROOT", "VOLUME_ROOT", "TZ", "BACKUP_DIR")}
        env.update(PATH=f"{stub}:{env['PATH']}", STUB=str(stub), APPDATA=str(appdata), NAS_ROOT=str(files), NONINTERACTIVE="1", **more)
        r = subprocess.run(["bash", os.path.join(ROOT, "install.sh")], env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr
    run.app, run.stub = appdata, stub
    return run


def old_install(appdata, folder="onenas", user="onenas", database=True, code=True, extra=""):
    d = appdata / folder
    d.mkdir(exist_ok=True)
    (d / ".env").write_text(f"NAS_ROOT=/n\nAPPDATA={appdata}\nONENAS_FOLDER={folder}\nCOMPOSE_PROJECT_NAME={folder}\nONENAS_PORT=8499\n"
                            f"DB_PASSWORD=secret\nDB_USER={user}\nDB_NAME={user}\nBACKUP_DIR={d}/backups\n{extra}")
    if code:
        (d / "app").mkdir(exist_ok=True); (d / "docker-compose.yml").write_text("name: x\n")
    if database:
        (d / "postgres").mkdir(exist_ok=True); (d / "postgres" / "PG_VERSION").write_text("16\n")
    return d


def test_a_new_install_is_called_nasby(nas):
    rc, out = nas()
    assert rc == 0, out
    d = nas.app / "nasby"
    env = env_of(d)
    assert env["NASBY_FOLDER"] == env["COMPOSE_PROJECT_NAME"] == env["DB_USER"] == env["DB_NAME"] == "nasby"
    assert env["NASBY_PORT"] == "8484" and env["BACKUP_DIR"] == f"{d}/backups" and env["DB_PASSWORD"] != "change-me"
    assert not [k for k in env if k.startswith("ONENAS_")]
    assert not (nas.app / "onenas").exists() and f"{d}: compose up -d --build" in (nas.stub / "docker.log").read_text()
    text = (d / ".env").read_text()
    rc, out = nas()                                                            # and again: the same one, unchanged
    assert rc == 0 and (d / ".env").read_text() == text and str(d) in out


@pytest.mark.parametrize("user", ["onenas", "hub"])
def test_an_install_from_before_is_updated_where_it_is(nas, user):
    d = old_install(nas.app, user=user)
    (d / "ai").mkdir(); (d / "ai" / "model").write_text("big")
    rc, out = nas()
    assert rc == 0, out
    env = env_of(d)
    assert env["NASBY_FOLDER"] == env["ONENAS_FOLDER"] == env["COMPOSE_PROJECT_NAME"] == "onenas"
    assert env["DB_USER"] == env["DB_NAME"] == user and env["DB_PASSWORD"] == "secret"
    assert env["NASBY_PORT"] == env["ONENAS_PORT"] == "8499" and env["BACKUP_DIR"] == f"{d}/backups"
    assert not (nas.app / "nasby").exists() and str(d) in out and "onenas" in out
    assert f"{d}: compose up -d --build" in (nas.stub / "docker.log").read_text()
    assert (d / "ai" / "model").read_text() == "big"                            # the AI add-on's models stay


@pytest.mark.parametrize("given", ["NASBY_PORT", "ONENAS_PORT"])
def test_a_port_given_ahead_of_time_goes_to_both_names(nas, given):
    d = old_install(nas.app)
    rc, out = nas(**{given: "9001"})
    env = env_of(d)
    assert rc == 0 and env["NASBY_PORT"] == env["ONENAS_PORT"] == "9001", out
    assert "127.0.0.1:9001" in (nas.stub / "health.log").read_text()


def test_both_folders_and_only_one_is_an_install(nas):
    old = old_install(nas.app)
    (nas.app / "nasby").mkdir(); (nas.app / "nasby" / "notes.txt").write_text("mine")
    rc, out = nas()
    assert rc == 0 and env_of(old)["NASBY_PORT"] == "8499" and not (nas.app / "nasby" / ".env").exists(), out


def test_both_folders_with_an_env_take_the_one_with_the_database(nas):
    """A new install that never got as far as its database mustn't take over from the one that has everything."""
    old = old_install(nas.app)
    new = nas.app / "nasby"; new.mkdir(); (new / ".env").write_text("DB_PASSWORD=other\n")
    rc, out = nas()
    assert rc == 0 and "NASBY_FOLDER" in env_of(old) and (new / ".env").read_text() == "DB_PASSWORD=other\n", out


def test_both_folders_are_installs_so_the_new_one_and_it_says_so(nas):
    old = old_install(nas.app)
    new = old_install(nas.app, "nasby", "nasby")
    before = (old / ".env").read_text()
    rc, out = nas()
    assert rc == 0 and (old / ".env").read_text() == before and env_of(new)["NASBY_FOLDER"] == "nasby", out
    assert "both" in out.lower() and str(old) in out and str(new) in out


def test_a_database_without_its_env_is_not_installed_over(nas):
    d = old_install(nas.app); (d / ".env").unlink()
    rc, out = nas()
    assert rc != 0 and str(d) in out and ".env" in out
    assert not (nas.app / "nasby").exists() and not (d / ".env").exists()


@pytest.mark.parametrize("folder", ["onenas", "nasby"])
def test_no_second_empty_install_beside_one_that_runs_elsewhere(nas, folder):
    (nas.stub / "running").write_text("abc123\n")
    (nas.stub / "mounts").write_text(f"/mnt/other/{folder}/postgres\n")
    rc, out = nas()
    assert rc != 0 and f"/mnt/other/{folder}" in out and not (nas.app / "nasby").exists(), out


def test_a_compose_too_old_for_the_new_names_changes_nothing(nas):
    d = old_install(nas.app)
    before = (d / ".env").read_text()
    (nas.stub / "oldcompose").write_text("")
    rc, out = nas()
    assert rc != 0 and "Docker" in out and (d / ".env").read_text() == before and (d / "docker-compose.yml").read_text() == "name: x\n"


# ---------------------------------------------------------------- Nasby's own containers

OURS = [("nasby-web", "nasby", "web"), ("onenas-worker", "onenas", "worker"), ("onenas-updater:latest", "onenas", "updater"),
        ("files-intake", "files", "intake")]
NOT_OURS = [("someone/nasby-theme", "nasby-theme", "web"), ("ghcr.io/x/onenas-web:1", "onenas", "web"), ("nasby-theme", "x", "web"),
            ("nasby-theme-web", "nasby-theme", "web"), ("nasby-theme:latest", "", ""), ("nginx", "nasby", "web")]


def test_nasbys_own_containers_are_known_under_either_name(monkeypatch):
    from nasby import apps
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "files")                        # .env's, which the containers are given
    assert all(apps.ours(*c) for c in OURS), [c for c in OURS if not apps.ours(*c)]
    assert not any(apps.ours(*c) for c in NOT_OURS), [c for c in NOT_OURS if apps.ours(*c)]


def test_the_updater_looks_for_newer_images_of_others_only(tmp_path):
    (tmp_path / "bin").mkdir(); (tmp_path / "app").mkdir(); (tmp_path / "st").mkdir()
    refs = [r for r, _, _ in OURS if r != "files-intake"] + ["nasby-web", "someone/nasby-theme", "nasby-theme", "postgres:16", "sha256:abc"]
    d = tmp_path / "bin" / "docker"
    d.write_text('#!/bin/sh\ncase "$*" in\n  "ps -a --format {{.Image}}") printf "%s\\n" ' + " ".join(refs) + " ;;\n"
                 '  "buildx imagetools inspect "*) echo "$4" >> "$ST/looked"; echo \'"sha256:1"\' ;;\nesac\n')
    d.chmod(0o755)
    s = socket.socket(socket.AF_UNIX); s.bind(str(tmp_path / "sock"))
    subprocess.run(["sh", os.path.join(ROOT, "updater", "updater.sh")], check=True, timeout=60, env={
        **os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "APP": str(tmp_path / "app"), "ST": str(tmp_path / "st"), "HOME": str(tmp_path),
        "ONCE": "1", "DOCKER_SOCK": str(tmp_path / "sock")})
    s.close()
    assert sorted((tmp_path / "st" / "looked").read_text().split()) == ["nasby-theme", "postgres:16", "someone/nasby-theme"]


# ---------------------------------------------------------------- setup-ollama.sh

@pytest.mark.parametrize("old, stays", [('[Service]\nEnvironment="OLLAMA_HOST=0.0.0.0"\n', False), ('[Service]\nEnvironment="OLLAMA_HOST=10.0.0.1"\n', True), (None, False)])
def test_ollamas_setting_is_there_once(tmp_path, old, stays):
    bin_, conf = tmp_path / "bin", tmp_path / "conf"
    bin_.mkdir(); conf.mkdir()
    for name, body in {"uname": "echo Linux", "ollama": "", "systemctl": "", "curl": "", "sleep": "", "tailscale": "echo 100.0.0.1", "sudo": 'exec "$@"'}.items():
        (bin_ / name).write_text(f"#!/bin/sh\n{body}\n"); (bin_ / name).chmod(0o755)
    if old:
        (conf / "onenas.conf").write_text(old)
    subprocess.run(["bash", os.path.join(ROOT, "scripts", "setup-ollama.sh")], check=True, capture_output=True, timeout=60,
                   env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "OLLAMA_CONF_DIR": str(conf)})
    assert (conf / "nasby.conf").read_text() == '[Service]\nEnvironment="OLLAMA_HOST=0.0.0.0"\n'
    assert (conf / "onenas.conf").exists() == stays
