"""Installing Nasby, and bringing an install up to date.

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
    got = compose(dict(env, APPDATA="/a", NAS_ROOT="/n", DB_PASSWORD="p"))
    assert got["project"] == "nasby" and got["db"] == ["nasby"] and got["port"] == "0.0.0.0:8484"
    assert got["database"] == ["postgresql://nasby:p@db:5432/nasby"]
    assert "/a/nasby/postgres:/var/lib/postgresql/data" in got["mounts"] and "/a/nasby/backups:/backups" in got["mounts"]


def test_an_envs_own_folder_port_and_address_are_used():
    got = compose({"APPDATA": "/a", "NAS_ROOT": "/n", "DB_PASSWORD": "p", "NASBY_FOLDER": "x", "NASBY_PORT": "2", "NASBY_BIND": "127.0.0.1"})
    assert got["port"] == "127.0.0.1:2" and "/a/x/state:/state" in got["mounts"]


def test_add_ons_keep_their_data_in_the_installs_own_folder():
    found = []
    for f in glob.glob(os.path.join(ROOT, "addons", "*", "compose*.json")):
        for s in json.load(open(f))["services"].values():
            found += [v for v in s.get("volumes", []) if "APPDATA" in v]
    assert len(found) >= 4
    for v in found:
        assert interpolate(v, {"APPDATA": "/a"}).startswith("/a/nasby/")
        assert interpolate(v, {"APPDATA": "/a", "NASBY_FOLDER": "x"}).startswith("/a/x/")


def test_the_yaml_to_paste_installs_nasby():
    y = read("nasby-install.yml")
    assert "name: nasby-install\n" in y and "APPDATA/nasby" in y and "NASBY_PORT:" in y


# ---------------------------------------------------------------- upgrade-env.sh

def upgrade(folder, script=os.path.join(ROOT, "scripts", "upgrade-env.sh")):
    subprocess.run(["sh", str(script), str(folder)], check=True)
    return env_of(folder)


def install_of(tmp_path, env_text, folder="nasby"):
    d = tmp_path / folder
    (d / "postgres").mkdir(parents=True)
    (d / "postgres" / "PG_VERSION").write_text("16\n")
    (d / ".env").write_text(env_text)
    return d


def env_of_an_install(appdata):
    """An .env as an install that's running has it: everything is named."""
    return (f"NAS_ROOT=/n\nAPPDATA={appdata}\nNASBY_FOLDER=nasby\nCOMPOSE_PROJECT_NAME=nasby\nNASBY_PORT=8499\nNASBY_BIND=127.0.0.1\n"
            f"NASBY_URL=http://nas:8499\nDB_PASSWORD=p\nDB_USER=nasby\nDB_NAME=nasby\nBACKUP_DIR={appdata}/nasby/backups\nVOLUME_ROOT=/n\n")


def test_an_env_that_names_everything_keeps_every_line(tmp_path):
    d = install_of(tmp_path, env_of_an_install(tmp_path))
    before, inode = env_of(d), (d / ".env").stat().st_ino
    env = upgrade(d)
    assert {k: env[k] for k in before} == before and (d / ".env").stat().st_ino == inode
    text = (d / ".env").read_text()
    upgrade(d)
    assert (d / ".env").read_text() == text                                    # nothing changes the second time
    assert compose(env) == {
        "project": "nasby",
        "database": ["postgresql://nasby:p@db:5432/nasby"],
        "db": ["nasby"],
        "port": "127.0.0.1:8499",
        "mounts": sorted({f"{tmp_path}/nasby/{p}" for p in (
            "postgres:/var/lib/postgresql/data", "tika/tika-config.json:/tika-config.json:ro", "state:/state:ro", "state:/state", "cache:/cache",
            "backups:/backups:ro", "backups:/backups", "backup/backup.sh:/backup.sh:ro", ".env:/app.env:ro")}
            | {f"{tmp_path}/nasby:/app", "/n:/data:ro", "/n:/data", "/n:/volume:ro", "/var/run/docker.sock:/var/run/docker.sock", "/dev/dri:/dev/dri"})}


def test_the_version_before_and_this_one_start_the_same_things(tmp_path):
    """0.44.2's updater installs this version, and starts 0.44.2 again with the .env it left when this one doesn't start."""
    def of(path):
        r = subprocess.run(["git", "show", f"v0.44.2:{path}"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            pytest.skip("the tag v0.44.2 isn't in this checkout (tests/update_smoke.sh does it for real)")
        (tmp_path / os.path.basename(path)).write_text(r.stdout)
        return tmp_path / os.path.basename(path)
    old, script = of("docker-compose.yml"), of("scripts/upgrade-env.sh")
    d = install_of(tmp_path, env_of_an_install(tmp_path))
    upgrade(d, script)                                                          # as 0.44.2 left it
    text = (d / ".env").read_text()
    was = compose(env_of(d), old)
    for _ in range(2):
        env = upgrade(d)
        # only what the database may keep in memory is new, and the containers' ceilings, which 0.44.2 doesn't look at
        assert re.fullmatch(re.escape(text) + "DB_CACHE=128MB\nWEB_LIMIT=\\d+m\nWORKER_LIMIT=\\d+m\nINTAKE_LIMIT=\\d+m\n", (d / ".env").read_text())
    assert compose(env) == was and compose(env, old) == was


def test_names_that_an_env_leaves_out_are_written_down(tmp_path):
    d = install_of(tmp_path, f"NAS_ROOT=/n\nAPPDATA={tmp_path}\nDB_PASSWORD=p")            # no end to the last line
    env = upgrade(d)
    assert env["NASBY_FOLDER"] == env["COMPOSE_PROJECT_NAME"] == env["DB_USER"] == env["DB_NAME"] == "nasby"
    assert env["BACKUP_DIR"] == f"{tmp_path}/nasby/backups" and env["DB_PASSWORD"] == "p"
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
                t.add(os.path.join(ROOT, f), arcname=f"nasby-main/{f}")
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
        env = {k: v for k, v in os.environ.items() if not k.startswith(("NASBY_", "COMPOSE_", "DB_"))
               and k not in ("APPDATA", "NAS_ROOT", "VOLUME_ROOT", "TZ", "BACKUP_DIR")}
        env.update(PATH=f"{stub}:{env['PATH']}", STUB=str(stub), APPDATA=str(appdata), NAS_ROOT=str(files), NONINTERACTIVE="1", **more)
        r = subprocess.run(["bash", os.path.join(ROOT, "install.sh")], env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr
    run.app, run.stub = appdata, stub
    return run


def installed(appdata, extra=""):
    d = appdata / "nasby"
    (d / "app").mkdir(parents=True)
    (d / "docker-compose.yml").write_text("name: x\n")
    (d / "postgres").mkdir(); (d / "postgres" / "PG_VERSION").write_text("16\n")
    (d / ".env").write_text(f"NAS_ROOT=/n\nAPPDATA={appdata}\nNASBY_FOLDER=nasby\nCOMPOSE_PROJECT_NAME=nasby\nNASBY_PORT=8499\n"
                            f"DB_PASSWORD=secret\nDB_USER=nasby\nDB_NAME=nasby\nBACKUP_DIR={d}/backups\n{extra}")
    return d


def test_a_new_install_is_called_nasby(nas):
    rc, out = nas()
    assert rc == 0, out
    d = nas.app / "nasby"
    env = env_of(d)
    assert env["NASBY_FOLDER"] == env["COMPOSE_PROJECT_NAME"] == env["DB_USER"] == env["DB_NAME"] == "nasby"
    assert env["NASBY_PORT"] == "8484" and env["BACKUP_DIR"] == f"{d}/backups" and env["DB_PASSWORD"] != "change-me"
    assert f"{d}: compose up -d --build" in (nas.stub / "docker.log").read_text()
    text = (d / ".env").read_text()
    rc, out = nas()                                                            # and again: the same one, unchanged
    assert rc == 0 and (d / ".env").read_text() == text and str(d) in out


def test_an_install_thats_there_is_updated_and_keeps_what_is_its_own(nas):
    d = installed(nas.app)
    (d / "ai").mkdir(); (d / "ai" / "model").write_text("big")
    rc, out = nas()
    assert rc == 0, out
    env = env_of(d)
    assert env["DB_PASSWORD"] == "secret" and env["NASBY_PORT"] == "8499" and env["BACKUP_DIR"] == f"{d}/backups"
    assert str(d) in out and f"{d}: compose up -d --build" in (nas.stub / "docker.log").read_text()
    assert (d / "ai" / "model").read_text() == "big"                            # the AI add-on's models stay


def test_a_port_given_ahead_of_time_is_used(nas):
    d = installed(nas.app)
    rc, out = nas(NASBY_PORT="9001")
    assert rc == 0 and env_of(d)["NASBY_PORT"] == "9001", out
    assert "127.0.0.1:9001" in (nas.stub / "health.log").read_text()


def test_a_database_without_its_env_is_not_installed_over(nas):
    d = installed(nas.app); (d / ".env").unlink()
    rc, out = nas()
    assert rc != 0 and str(d) in out and ".env" in out
    assert not (d / ".env").exists() and (d / "docker-compose.yml").read_text() == "name: x\n"


def test_no_second_empty_install_beside_one_that_runs_elsewhere(nas):
    (nas.stub / "running").write_text("abc123\n")
    (nas.stub / "mounts").write_text("/mnt/other/nasby/postgres\n")
    rc, out = nas()
    assert rc != 0 and "/mnt/other/nasby" in out and not (nas.app / "nasby").exists(), out


def test_a_compose_thats_too_old_changes_nothing(nas):
    d = installed(nas.app)
    before = (d / ".env").read_text()
    (nas.stub / "oldcompose").write_text("")
    rc, out = nas()
    assert rc != 0 and "Docker" in out and (d / ".env").read_text() == before and (d / "docker-compose.yml").read_text() == "name: x\n"


# ---------------------------------------------------------------- Nasby's own containers

OURS = [("nasby-web", "nasby", "web"), ("nasby-worker", "nasby", "worker"), ("nasby-updater:latest", "nasby", "updater"),
        ("files-intake", "files", "intake")]
NOT_OURS = [("someone/nasby-theme", "nasby-theme", "web"), ("ghcr.io/x/nasby-web:1", "nasby", "web"), ("nasby-theme", "x", "web"),
            ("nasby-theme-web", "nasby-theme", "web"), ("nasby-theme:latest", "", ""), ("nginx", "nasby", "web")]


def test_nasbys_own_containers_are_known(monkeypatch):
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

def test_ollamas_setting_is_written_once(tmp_path):
    bin_, conf = tmp_path / "bin", tmp_path / "conf"
    bin_.mkdir(); conf.mkdir()
    for name, body in {"uname": "echo Linux", "ollama": "", "systemctl": "", "curl": "", "sleep": "", "tailscale": "echo 100.0.0.1", "sudo": 'exec "$@"'}.items():
        (bin_ / name).write_text(f"#!/bin/sh\n{body}\n"); (bin_ / name).chmod(0o755)
    for _ in range(2):
        subprocess.run(["bash", os.path.join(ROOT, "scripts", "setup-ollama.sh")], check=True, capture_output=True, timeout=60,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "OLLAMA_CONF_DIR": str(conf)})
        assert [f.name for f in conf.iterdir()] == ["nasby.conf"]
        assert (conf / "nasby.conf").read_text() == '[Service]\nEnvironment="OLLAMA_HOST=0.0.0.0"\n'


def test_the_updater_that_comes_with_an_update_takes_its_settings_from_the_files(tmp_path):
    """What starts it has the settings of the updater before in its environment, and Compose puts those above .env and the
    defaults in docker-compose.yml: it would go on taking updates only from where the version before did."""
    d = install_of(tmp_path, env_of_an_install(tmp_path))
    (d / "state").mkdir()
    (d / "state" / "update-status.json").write_text('{"state": "running"}')
    script, bin_ = tmp_path / "upgrade-env.sh", tmp_path / "bin"
    text = read("scripts", "upgrade-env.sh")
    assert "[ -S /var/run/docker.sock ]" in text
    script.write_text(text.replace("[ -S /var/run/docker.sock ]", "true").replace('"$DIR" = /app', f'"$DIR" = {d}').replace("cd /app;", f"cd {d};"))
    bin_.mkdir()
    (bin_ / "docker").write_text(f"""#!/bin/sh
case "$*" in
  *" run "*) echo '{{"state": "done"}}' > {d}/state/update-status.json; while [ "$1" != sh ]; do shift; done; exec "$@" ;;
  *" up "*" updater") echo "${{UPDATE_REPO-unset}} ${{UPDATE_BRANCH-unset}} ${{TZ-unset}}" > {tmp_path}/started ;;
esac
""")
    (bin_ / "sleep").write_text("#!/bin/sh\n")
    for f in bin_.iterdir():
        f.chmod(0o755)
    subprocess.run(["sh", str(script), str(d)], check=True,
                   env=dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", UPDATE_REPO="example/before", UPDATE_BRANCH="before", TZ="Europe/Vienna"))
    assert (tmp_path / "started").read_text() == "unset unset unset\n"
