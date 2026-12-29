"""Settings → Updates → Rename Nasby's folder: an install called onenas gets the name nasby, or stays exactly what it was.

updater/rename.sh is run for real, on real folders and with a real Postgres in them. Docker is a stand-in (stand_in_docker.py),
which also counts the steps, so that the power can go at every one of them."""
import concurrent.futures
import itertools
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

import pytest

import stand_in_docker
from conftest import ROOT, client, reset_db

NEEDS = [p for p in ("initdb", "pg_ctl", "psql", "jq") if not shutil.which(p)]
real = pytest.mark.skipif(bool(NEEDS), reason=f"needs {', '.join(NEEDS)}")
SHELL = shutil.which("dash") or "sh"            # what the updater's own image has is closest to this one
OWN = ["backup", "db", "health", "intake", "tika", "updater", "web", "worker"]
PASSWORD = "p4$$w:rd"                           # an .env can have one like it

ENV = """# My NAS
NAS_ROOT=@IN@/../files
APPDATA=@IN@
# The folder inside APPDATA, and the Docker project name. Leave both as onenas.
ONENAS_FOLDER=onenas
COMPOSE_PROJECT_NAME=onenas
ONENAS_PORT=8499
DB_PASSWORD='p4$$w:rd'
VOLUME_ROOT=@IN@/../files
TZ=UTC
# NASBY_* is the name that counts. The ONENAS_* line with the same ending is only for going back to a version before 0.40.0.
NASBY_FOLDER=onenas
NASBY_PORT=8499
ONENAS_URL=http://nas:8499
NASBY_URL=http://nas:8499
DB_USER=onenas
DB_NAME=onenas
BACKUP_DIR=@IN@/onenas/backups
READER_CONFIG=tika-config.json
COMPOSE_FILE=docker-compose.yml:state/drives.compose.yml:state/addons.compose.yml
"""
MOVED = """# My NAS
NAS_ROOT=@IN@/../files
APPDATA=@IN@
# The folder inside APPDATA, and the Docker project name. Leave both as nasby.
COMPOSE_PROJECT_NAME=nasby
DB_PASSWORD='p4$$w:rd'
VOLUME_ROOT=@IN@/../files
TZ=UTC
NASBY_FOLDER=nasby
NASBY_PORT=8499
NASBY_URL=http://nas:8499
DB_USER=nasby
DB_NAME=nasby
BACKUP_DIR=@IN@/nasby/backups
READER_CONFIG=tika-config.json
COMPOSE_FILE=docker-compose.yml:state/drives.compose.yml:state/addons.compose.yml
"""
ADDONS = {"services": {"ai": {"image": "ollama/ollama:1", "restart": "unless-stopped", "volumes": ["${APPDATA}/${NASBY_FOLDER:-${ONENAS_FOLDER:-nasby}}/ai:/root/.ollama"]}}}
DRIVES = {"services": {s: {"volumes": [{"type": "bind", "source": "@IN@/../usb", "target": "/data/T7", "read_only": s == "worker"}]} for s in ("web", "worker")}}


# ---------------------------------------------------------------- a NAS with Nasby on it
@pytest.fixture(scope="module")
def clusters():
    """Postgres's folder as it is under a user and a database of some name, made once for each and copied for every case."""
    top, made, lock = tempfile.mkdtemp(prefix="nt-", dir="/tmp"), {}, threading.Lock()

    def of(user, name, more=(), md5=False):
        key = (user, name, *more, md5)
        with lock:
            if key in made:
                return made[key]
            at = os.path.join(top, f"c{len(made)}")
            with open(at + ".pw", "w") as f:
                f.write(PASSWORD)
            how = "md5" if md5 else "scram-sha-256"
            subprocess.run(["initdb", "-D", at, "-U", user, "--auth-local=trust", f"--auth-host={how}", f"--pwfile={at}.pw", "--no-sync", "--no-locale", "-E", "UTF8",
                            "-c", f"password_encryption={how}"], check=True, stdout=subprocess.DEVNULL)
            run = ["-D", at, "-w", "-l", at + ".log", "-o", f"-k {top} -c listen_addresses='' -c fsync=off -c shared_buffers=1MB"]
            subprocess.run(["pg_ctl", *run, "start"], check=True, stdout=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C"))       # (on a Mac it doesn't start without one)
            try:
                for d in (name, *more):
                    if d != "postgres":
                        subprocess.run(["createdb", "-h", top, "-U", user, d], check=True)
                    subprocess.run(["psql", "-qX", "-h", top, "-U", user, "-d", d, "-c", "CREATE TABLE items (id int, name text)", "-c", f"INSERT INTO items VALUES (1, 'in {d}')"], check=True)
            finally:
                subprocess.run(["pg_ctl", *run, "stop"], check=True, stdout=subprocess.DEVNULL)
            made[key] = at
            return at
    yield of
    shutil.rmtree(top, ignore_errors=True)


def tree(src, dst):
    if sys.platform != "darwin" or subprocess.run(["cp", "-cR", src, dst], stderr=subprocess.DEVNULL).returncode:        # -c: a copy that takes no room yet
        shutil.copytree(src, dst, symlinks=True)


PORTS = itertools.count(29100 + os.getpid() % 500 * 4)


def free_port():
    while True:
        port = next(PORTS)
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)):
                return port


class Nas:
    def __init__(self, clusters, env=ENV, user="onenas", name="onenas", project="onenas", more=(), appdata="docker", drives=DRIVES, addons=ADDONS, override="", shell=SHELL, md5=False):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="nt-", dir="/tmp"))
        self.into, self.stand, self.shell = os.path.join(self.top, appdata), os.path.join(self.top, "stand"), shell
        self.old, self.new = self.into + "/onenas", self.into + "/nasby"
        self.user, self.name, self.project, self.more = user, name, project, more
        for d in (self.old + "/state", self.old + "/backups", self.old + "/cache", self.old + "/ai", self.stand + "/steps", self.stand + "/bin", self.stand + "/sock",
                  self.top + "/files", self.top + "/usb"):
            os.makedirs(d)
        for f in ("docker-compose.yml", "backup", "tika", "scripts"):
            (shutil.copytree if os.path.isdir(os.path.join(ROOT, f)) else shutil.copy)(os.path.join(ROOT, f), os.path.join(self.old, f))
        tree(clusters(user, name, more, md5), self.old + "/postgres")
        put = lambda f, text: self.write(f, text.replace("@IN@", self.into))
        put(".env", env)
        os.chmod(self.old + "/.env", 0o600)
        put("state/drives.compose.yml", json.dumps(drives))
        put("state/addons.compose.yml", json.dumps(addons))
        if override:
            put("docker-compose.override.yml", override)
        self.write("cache/a picture.jpg", "a picture")
        os.symlink("a picture.jpg", self.old + "/cache/a link")
        self.write("state/rename-offer.json", "{}")
        self.port = free_port()
        images = {f"{project}-{s}": f"sha256:{i:064}" for i, s in enumerate(("web", "worker", "intake", "updater", "health"), 1)}
        self.docker = {"in": self.into, "containers": [], "networks": {}, "faults": [], "made": [], "built": [], "n": 0, "port": self.port, "sock": self.stand + "/sock",
                       "images": {**images, "pgvector/pgvector:pg16": "sha256:pg", "apache/tika:4.3.0-1-full": "sha256:tika", "ollama/ollama:1": "sha256:ollama"},
                       "pg": f"-k {self.stand}/sock -p {self.port} -c listen_addresses=127.0.0.1 -c fsync=off -c shared_buffers=1MB -c max_connections=20 -c max_worker_processes=2",
                       "df": {"data": "/dev/md1 9000000 1 8000000 1% /var/lib/postgresql/data", "backups": "/dev/md1 9000000 1 8000000 1% /backups"}}
        with open(self.stand + "/docker.json", "w") as f:
            json.dump(self.docker, f)
        with open(self.stand + "/mountinfo", "w") as f:
            f.write(f"36 35 98:0 / {self.into.replace(' ', chr(92) + '040')} rw,noatime master:1 - ext4 /dev/md1 rw\n")
        for t in ("docker", "mv", "rm", "cp", "mkdir", "sync"):
            self.tool(t, f'STAND_AS={t} exec "{sys.executable}" -I {'' if t == 'docker' else '-S'} "{ROOT}/{os.path.basename(os.path.dirname(os.path.abspath(__file__)))}/stand_in_docker.py" "$@"')
        self.tool("sleep", "exec /bin/sleep 0.01")
        self.env = {"PATH": f"{self.stand}/bin:{os.path.dirname(shutil.which('psql'))}:{os.environ['PATH']}", "STAND": self.stand, "HOME": self.top, "LANG": "C.UTF-8"}
        subprocess.run(["docker", "compose", "up", "-d"], cwd=self.old, env=self.env, check=True)
        self.press()
        self.was = {f: self.read(f) for f in self.files()}
        self.inode = os.stat(self.old + "/.env").st_ino

    def tool(self, name, text):
        with open(f"{self.stand}/bin/{name}", "w") as f:
            f.write("#!/bin/sh\n" + text + "\n")
        os.chmod(f"{self.stand}/bin/{name}", 0o755)

    def folder(self):
        return self.new if os.path.exists(self.new + "/postgres/PG_VERSION") else self.old

    def write(self, f, text):
        with open(os.path.join(self.folder(), f), "w", newline="") as fh:
            fh.write(text)

    def read(self, f):
        with open(os.path.join(self.folder(), f), newline="") as fh:
            return fh.read()

    def files(self):
        return [f for f in (".env", "docker-compose.override.yml", "state/drives.compose.yml", "state/addons.compose.yml", "docker-compose.yml") if os.path.exists(os.path.join(self.folder(), f))]

    def json(self, f):
        return json.loads(self.read("state/" + f))

    def state(self):
        with open(self.stand + "/docker.json") as f:
            return json.load(f)

    def change(self, how):
        s = self.state()
        how(s)
        with open(self.stand + "/docker.json", "w") as f:
            json.dump(s, f)

    def press(self):
        """What updater.sh does when the button was pressed: a container of its own does it."""
        if os.path.exists(self.stand + "/began"):
            os.unlink(self.stand + "/began")                   # it's in that container, and this is another one
        self.write("state/rename-status.json", json.dumps({"state": "running", "message": "Starting"}))
        self.change(lambda s: s["containers"].append(
            {"Id": "f" * 64, "Name": "/nasby-rename", "Image": "sha256:x", "Config": {"Image": "x", "Labels": {}, "Env": []}, "State": {"Running": True},
             "Mounts": [], "NetworkSettings": {"Networks": {}}, "_ports": [], "_stopped": False, "_restart": "always"}))

    def fails(self, *rules):
        with open(self.stand + "/fail.json", "w") as f:
            json.dump([{"times": -1, **r} for r in rules], f)

    def steps(self):
        return sorted(os.listdir(self.stand + "/steps"))

    def backups(self, stop):
        """What backup.sh does when it's asked, as far as the pages and rename.sh see it."""
        at = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        state = self.old + "/state/"
        while not stop.wait(0.01):
            for ask, answer, say in (("backup-request", "backup-status.json", self.backup), ("verify-request", "backup-verify.json", self.verify)):
                if os.path.exists(state + ask):
                    os.unlink(state + ask)
                    with open(state + answer + ".tmp", "w") as f:
                        json.dump({**say, "at": at()}, f)
                    os.replace(state + answer + ".tmp", state + answer)

    backup = {"state": "done", "message": "Backed up", "file": "nasby-2026-12-29_0300.dump", "bytes": 5}
    verify = {"ok": True, "message": "Restored into a scratch database and read back", "file": "nasby-2026-12-29_0300.dump", "items": 1}

    def there(self):
        """Docker would start the container that does it (again)."""
        return any(c["Name"] == "/nasby-rename" and c["_restart"] == "always" for c in self.state()["containers"])

    def go(self, kill="", again=""):
        """Runs it once. With kill, up to there."""
        stop = threading.Event()
        t = threading.Thread(target=self.backups, args=(stop,))
        t.start()
        env = dict(self.env, RENAME_IN=self.into, RENAME_MARK=self.stand + "/began", RENAME_MOUNTS=self.stand + "/mountinfo", WEB_TRIES="2", RENAME_AGAIN=again, TMPDIR=self.stand)
        if kill:
            env["KILL_AT"] = kill
        p = subprocess.Popen([self.shell, os.path.join(ROOT, "updater", "rename.sh")], cwd="/", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try:
            self.said = p.communicate(timeout=120)[0]
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            self.said = p.communicate()[0]
            raise AssertionError("it hangs: " + self.said[-3000:]) from None
        finally:
            stop.set()
            t.join()
        return p.returncode

    def to_the_end(self):
        for _ in range(6):
            if not self.there():
                return
            self.go()
        raise AssertionError("it never ends: " + self.said[-3000:])

    def power_cut(self):
        os.environ["PATH"] = self.env["PATH"] if os.path.dirname(shutil.which("pg_ctl")) not in os.environ["PATH"] else os.environ["PATH"]
        stand_in_docker.power_cut(self.stand)

    def journal(self):
        try:
            with open(self.into + "/.nasby-rename/journal") as f:
                return [line.split()[-1] for line in f if line.strip()]
        except FileNotFoundError:
            return []

    def sql(self, q, user, name="postgres"):
        r = subprocess.run(["psql", "-X", "-h", self.stand + "/sock", "-p", str(self.port), "-U", user, "-d", name, "-Atc", q], capture_output=True, text=True)
        return r.stdout.split("\n")[:-1] if not r.returncode else ["ERROR " + r.stderr]

    def close(self):
        d = stand_in_docker.Docker(self.stand)
        for c in d.s["containers"]:
            if c["State"]["Running"] and d.data(c):
                try:
                    d.stop(c, how="now")
                except OSError:
                    pass
        d.lock.close()
        shutil.rmtree(self.top, ignore_errors=True)

    # -------------------------------- how it ended
    def whole(self, project, folder, user, names, addons=("ai",)):
        """Nasby runs as this project, out of this folder, with everything it had, and there's nothing of the other one."""
        s = self.state()
        assert s["faults"] == [] and s["built"] == [] and s["made"] == [], (s["faults"], s["built"], s["made"])
        assert [f for f in os.listdir(self.into) if not f.startswith("Other")] == [folder], os.listdir(self.into)
        at = os.path.join(self.into, folder)
        assert sorted((c["Config"]["Labels"].get("com.docker.compose.project"), c["Config"]["Labels"].get("com.docker.compose.service"), c["State"]["Running"])
                      for c in s["containers"] if c["Name"] != "/a-stranger") == sorted((project, x, True) for x in [*OWN, *addons])
        for c in s["containers"]:
            for m in c["Mounts"]:
                assert not m["Source"].startswith(self.into) or m["Source"].startswith(at + "/") or m["Source"] == at, (c["Name"], m)
        assert sorted(n for n in s["images"] if n.endswith("-web") or n.endswith("-updater")) == sorted([f"{project}-web", f"{project}-updater"])
        assert list(s["networks"]) == [project + "_default"]
        left = [os.path.join(d, f) for d, _, fs in os.walk(at) for f in fs if f.startswith(".nasby-")]
        assert not left, left
        assert self.read("cache/a picture.jpg") == "a picture" and os.readlink(at + "/cache/a link") == "a picture.jpg"
        dbs = self.sql("SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' ORDER BY 1", user)
        assert dbs == sorted(names), dbs
        assert self.sql("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'", user) == [user]
        assert PASSWORD not in "".join(open(f"{at}/state/{f}").read() for f in os.listdir(at + "/state") if f.endswith(".log"))

    def moved(self, env=MOVED, user="nasby", name="nasby", project="nasby", more=(), **kw):
        got = self.json("rename-status.json")
        assert (got["state"], got["message"]) == ("done", "Nasby's folder is called nasby now."), (got, self.said)
        self.whole(project, "nasby", user, [n for n in (name, *more) if n != "postgres"], **kw)
        assert self.read(".env") == env.replace("@IN@", self.into)
        assert os.stat(self.new + "/.env").st_mode & 0o777 == 0o600
        assert self.sql("SELECT name FROM items", user, name) == [f"in {self.name}"]
        assert os.path.exists(self.new + "/state/backup-request")          # so that the newest one's .env has the names that count now
        assert not os.path.exists(self.new + "/state/rename-offer.json")
        assert subprocess.run([self.shell, self.new + "/scripts/upgrade-env.sh", self.new], env=self.env, capture_output=True).returncode == 0
        for line in env.replace("@IN@", self.into).splitlines():        # and the next update changes none of it
            assert line in self.read(".env").splitlines()

    def back(self, why="", **kw):
        got = self.json("rename-status.json")
        assert got["state"] == "failed" and why in got["message"], (got, self.said)
        self.whole(self.project, "onenas", self.user, [n for n in (self.name, *self.more) if n != "postgres"], **kw)
        assert {f: self.read(f) for f in self.files()} == self.was
        assert os.stat(self.old + "/.env").st_ino == self.inode             # the very file: containers have it mounted
        assert self.sql("SELECT name FROM items", self.user, self.name) == [f"in {self.name}"]
        assert not os.path.exists(self.old + "/state/backup-request")
        return got["message"]


@pytest.fixture
def nas_of(clusters):
    made = []

    def of(**kw):
        made.append(Nas(clusters, **kw))
        return made[-1]
    yield of
    for n in made:
        n.close()


STEPS = []


@pytest.fixture
def when(nas_of):
    """The number a step will have on this NAS, by those of one where nothing goes wrong."""
    def of(nas, words):
        if not STEPS:
            other = nas_of()
            other.go()
            STEPS.extend(other.steps())
        return len(nas.steps()) - 1 + next(i for i, s in enumerate(STEPS, 1) if words in s)
    return of


# ---------------------------------------------------------------- it goes well
@real
@pytest.mark.parametrize("shell", sorted({SHELL, "sh"}))
def test_the_folder_the_project_and_the_database_get_the_new_name(nas_of, shell):
    nas = nas_of(shell=shell, more=("onenas_before_restore", "onenas_older"))
    number = nas.sql("SELECT system_identifier FROM pg_control_system()", "onenas")
    assert nas.go() == 0, nas.said
    assert not nas.there()
    nas.moved(more=("nasby_before_restore", "nasby_older"))
    assert nas.sql("SELECT system_identifier FROM pg_control_system()", "nasby") == number
    assert "said" not in nas.said and "not found" not in nas.said and "error" not in nas.said.lower(), nas.said


# ---------------------------------------------------------------- the power goes, or the container is killed
def each(clusters, cases, one):
    """A few at a time, and all that went wrong at once."""
    def safely(case):
        try:
            one(case)
            return None
        except Exception as e:  # noqa: BLE001  (all of them are wanted)
            return f"{case}: {type(e).__name__} {str(e)[:1500]}"
    clusters("onenas", "onenas")
    with concurrent.futures.ThreadPoolExecutor(3 if sys.platform == "darwin" else os.cpu_count() or 1) as pool:        # (a Mac is somebody's desk)
        bad = [b for b in pool.map(safely, cases) if b]
    assert not bad, f"{len(bad)} of {len(cases)}:\n" + "\n\n".join(bad[:6])


def cuts(steps, first=1):
    """Before each step with a power cut; after it, and in the middle of it, with only the container killed (after one is before the next)."""
    for i, s in enumerate(steps, 1):
        if i < first:
            continue
        yield i, "before", s
        if re.match(r"\d+ (docker|mv) ", s):
            yield i, "after", s
        if re.match(r"\d+ docker (stop|rm|compose up) ", s):
            yield i, "mid", s


def after_a_cut(nas, when):
    """The NAS is on again (or only that container is started again), and it does what's left to do."""
    if when == "before":
        nas.power_cut()
    nas.to_the_end()


@real
def test_cut_short_at_any_step_it_ends_moved_or_as_it_was(clusters):
    whole = Nas(clusters)
    try:
        whole.go()
        steps = whole.steps()
        whole.moved()
    finally:
        whole.close()
    begins = next(i for i, s in enumerate(steps, 1) if "docker stop onenas-backup-1" in s)
    assert begins > 5 and len(steps) - begins > 40
    ends = set()

    def one(case):
        i, when, _ = case
        nas = Nas(clusters)
        try:
            assert nas.go(kill=f"{i}:{when}") == -signal.SIGKILL, nas.said
            done = "moved" in nas.journal() or nas.json("rename-status.json")["state"] == "done"
            after_a_cut(nas, when)
            if done:
                nas.moved()
                ends.add("moved")
            else:
                nas.back("The NAS was turned off or restarted in the middle of it.")
                ends.add("as it was")
                if i % 9 == 0:                                  # and it can be asked for again
                    nas.press()
                    nas.go()
                    nas.moved()
        finally:
            nas.close()
    # (up to where the first thing is stopped, all of it only looks: a few of those will do)
    each(clusters, [c for c in cuts(steps) if c[0] >= begins - 1 or c[0] in (2, 5, 9, 13, 20) and c[1] == "before"], one)
    assert ends == {"moved", "as it was"}


@real
def test_cut_short_on_the_way_back_it_still_gets_there(clusters):
    def fresh():
        nas = Nas(clusters)
        nas.fails({"match": "nasby: after up", "says": "Error response from daemon: no space left on device"})
        return nas
    first = fresh()
    try:
        first.go()
        steps = first.steps()
        first.back("Docker didn't start Nasby under its new name: Error response from daemon: no space left on device")
    finally:
        first.close()
    back = next(i for i, s in enumerate(steps, 1) if "docker compose up nasby" in s) + 1

    def one(case):
        i, when, _ = case
        nas = fresh()
        try:
            assert nas.go(kill=f"{i}:{when}") == -signal.SIGKILL, nas.said
            after_a_cut(nas, when)
            nas.back("no space left on device" if i > back + 2 else "")         # the first reason is the one that's told
        finally:
            nas.close()
    each(clusters, list(cuts(steps, back)), one)


# ---------------------------------------------------------------- a step doesn't work
@real
def test_a_step_that_doesnt_work_puts_everything_back(clusters):
    docker = "Error response from daemon: "
    cases = [                                       # (what doesn't work, what the page says of it)
        ({"match": "^docker stop", "times": 1, "says": docker + "timeout"}, None),       # the backup service: the next one stops it as well
        ({"match": "^docker stop"}, "Nasby's containers couldn't be stopped: " + docker),
        ({"match": "RENAME", "says": "ERROR:  database \"onenas\" is being accessed by other users"}, "The database couldn't be renamed: "),
        ({"match": "RENAME", "times": 2, "says": "ERROR:  database \"onenas\" is being accessed by other users"}, None),
        ({"match": "^docker rm", "times": 10, "says": docker + "driver failed"}, "Nasby's containers couldn't be removed: "),
        ({"match": "^docker rm", "times": 2, "says": docker + "driver failed"}, None),
        ({"match": "^docker network"}, None),                                             # somebody else is in it: it stays, that's all
        ({"match": r"^mv .*nasby-new-.env", "says": "mv: no space left"}, ".env couldn't be changed."),
        ({"match": r"^mv .*nasby-was-drives", "says": "mv: no space left"}, "state/drives.compose.yml couldn't be changed."),
        ({"match": "^docker tag", "says": docker + "no"}, "Docker couldn't rename the image onenas-"),
        ({"match": "nasby: up", "says": docker + "Bind for 0.0.0.0:8499 failed: port is already allocated"}, "Docker didn't start Nasby under its new name: "),
        ({"match": "nasby: after up", "says": docker + "it stopped"}, "Docker didn't start Nasby under its new name: "),
        ({"match": "nasby-web-1 answers"}, "Nasby didn't answer under its new name."),
        ({"match": "nasby-web-1 answers", "times": 1}, None),
        ({"match": "nasby: .*up|onenas: up", "times": 3, "says": docker + "busy"}, "Docker didn't start Nasby under its new name: "),       # Docker has had enough for a while
        ({"match": "^docker image"}, "The image that Nasby's "),
    ]

    def one(case):
        rule, why = case
        nas = Nas(clusters)
        try:
            nas.fails(rule)
            nas.go()
            assert not nas.there()
            if why is None:
                s = nas.state()
                if "network" in rule["match"]:
                    assert s["networks"].pop("onenas_default")
                    nas.change(lambda x: x["networks"].pop("onenas_default"))
                nas.moved()
            else:
                said = nas.back(why)
                assert said.endswith("So Nasby went back to its old folder, with everything in it." if "docker stop" in " ".join(nas.steps()) or "containers couldn't be stopped" in why
                                     else "Nothing was changed.")
        finally:
            nas.close()
    each(clusters, cases, one)


@real
def test_on_a_disk_that_would_have_to_copy_the_folder_it_stays_where_it_is(nas_of, when):
    """mv would copy it then, and could be cut short with half a database in each place."""
    nas = nas_of()
    open(nas.stand + "/other-disk", "w").close()
    nas.go()
    nas.back("The folder couldn't be renamed on this disk. So Nasby went back")
    again = nas_of()
    open(again.stand + "/other-disk", "w").close()
    assert again.go(kill=f"{when(again, 'mv |onenas |nasby')}:mid") == -signal.SIGKILL
    assert os.path.isdir(again.new)                          # what there was of the copy
    after_a_cut(again, "before")
    again.back("The NAS was turned off")


@real
def test_an_app_that_makes_the_old_folder_anew_is_in_nobodys_way(nas_of, when):
    """Docker makes the folder a container is to mount. One of another app that has Nasby's old folder does that while it's moved."""
    def stranger(s, at, running):
        s["containers"].append({"Id": "e" * 64, "Name": "/a-stranger", "Image": "x", "Config": {"Image": "x", "Labels": {}, "Env": []}, "State": {"Running": running},
                                "Mounts": [{"Type": "bind", "Source": at + "/cache/pictures", "Destination": "/x"}], "NetworkSettings": {"Networks": {}},
                                "_ports": [], "_stopped": False, "_restart": "always"})
    for put_in in ("", "a file"):
        nas = nas_of()
        nas.change(lambda s: stranger(s, nas.old, False))
        nas.fails({"match": "nasby-web-1 answers"})
        nas.go(kill=f"{when(nas, 'docker compose up nasby')}:after")
        nas.power_cut()
        assert os.listdir(nas.old) == ["cache"] and os.path.isdir(nas.new + "/postgres")
        if put_in:
            with open(nas.old + "/cache/pictures/x", "w") as f:
                f.write(put_in)
        nas.to_the_end()
        assert [m[len(nas.into):] for m in nas.state()["made"]] == ["/onenas/cache/pictures"]
        aside = [f for f in os.listdir(nas.into) if f.startswith("onenas-")]
        assert len(aside) == bool(put_in)
        if aside:                                            # somebody's: it isn't thrown away
            with open(f"{nas.into}/{aside[0]}/cache/pictures/x") as f:
                assert f.read() == put_in
            shutil.rmtree(f"{nas.into}/{aside[0]}")
        nas.change(lambda s: (s["made"].clear(), s["containers"].remove(next(c for c in s["containers"] if c["Name"] == "/a-stranger"))))
        nas.back()


@real
def test_while_its_disk_isnt_there_nothing_is_done(nas_of, when):
    """The disk is locked with a password, say, and the NAS has just been turned on: that isn't "no install"."""
    nas = nas_of()
    nas.go(kill=f"{when(nas, 'docker compose up nasby')}:before")
    os.rename(nas.into, nas.top + "/locked")
    os.mkdir(nas.into)
    assert nas.go() == 1 and nas.there() and os.listdir(nas.into) == [] and "Waiting for its disk" in nas.said
    os.rmdir(nas.into)
    os.rename(nas.top + "/locked", nas.into)
    nas.to_the_end()
    nas.back("The NAS was turned off")


# ---------------------------------------------------------------- it can't be done: nothing is changed
def container(service, project="onenas", running=True, **more):
    return {"Id": f"{service}{project}".encode().hex().ljust(64, "0")[:64], "Name": f"/{project}-{service}-9", "Image": "x", "State": {"Running": running},
            "Config": {"Image": "x", "Env": [], "Labels": {"com.docker.compose.project": project, "com.docker.compose.service": service, "com.docker.compose.oneoff": more.pop("oneoff", "False")}},
            "Mounts": more.pop("mounts", []), "NetworkSettings": {"Networks": {}}, "_ports": [], "_stopped": False, "_restart": "no"}


def in_state(name, what="{}"):
    return lambda nas: nas.write("state/" + name, what)


def mounted(where):
    def add(nas):
        with open(nas.stand + "/mountinfo", "a") as f:
            f.write(f"40 36 98:0 / {(nas.old + where).replace(' ', chr(92) + '040')} rw - ext4 /dev/md2 rw\n")
    return add


REFUSED = {
    "a folder called nasby": (lambda n: os.mkdir(n.new), "There's something called nasby in ", ),
    "a link called nasby": (lambda n: os.symlink("nowhere", n.new), "There's something called nasby in "),
    "a drive in it": (mounted("/ai models"), "/onenas/ai models, and would lose its place."),
    "a disk of its own": (mounted(""), "A drive or a folder is mounted at "),
    "an update asked for": (in_state("update-request.json"), "An update of Nasby is under way."),
    "an update": (in_state("update-status.json", '{"state": "running"}'), "An update of Nasby is under way."),
    "a refresh": (in_state("system-refresh.json", '{"state": "running"}'), "The refresh of the system tools is under way."),
    "a refresh asked for": (in_state("system-refresh-now"), "The refresh of the system tools is under way."),
    "the graphics chip": (in_state("chip-status", "building\n"), "Building the worker for the graphics chip is under way."),
    "the drives": (in_state("drives-request"), "A change of the drives and folders is under way."),
    "an add-on": (in_state("addons-pulling"), "A change of the add-ons' servers is under way."),
    "a restore": (in_state("restore-status.json", '{"state": "running"}'), "Restoring a backup is under way."),
    "a restore changing places": (in_state("restore-swap", "1 restore 2"), "Restoring a backup is under way."),
    "a backup asked for": (lambda n: (setattr(n, "backups", lambda stop: None), in_state("verify-request")(n)), "A backup is under way."),
    "a backup": (lambda n: (in_state("backup-status.json", '{"state":"running","busy":true}')(n), in_state("backup-busy", "")(n)), "A backup is under way."),
    "a helper of an update": (lambda n: n.change(lambda s: s["containers"].append(container("updater", oneoff="True"))), "onenas-updater-9 is still running. Try again in a few minutes."),
    "a container nobody knows": (lambda n: n.change(lambda s: s["containers"].append(container("old", running=False))), "The container onenas-old-9 belongs to Nasby, but docker-compose.yml doesn’t name it any more"),
    "a volume with a name": (lambda n: n.change(lambda s: next(c for c in s["containers"] if c["Name"] == "/onenas-ai-1")["Mounts"].append({"Type": "volume", "Name": "onenas_models", "Destination": "/m"})),
                             "onenas-ai-1 keeps its data in a Docker volume"),
    "another one that's called nasby": (lambda n: n.change(lambda s: s["containers"].append(container("web", "nasby", False))), "There are containers of another project called nasby already."),
    "another one on its database": (lambda n: n.change(lambda s: s["containers"].append(container("pg", "mine", mounts=[{"Type": "bind", "Source": n.old + "/postgres", "Destination": "/d"}]))),
                                    "Another container uses Nasby's database folder."),
    "no backup service": (lambda n: n.change(lambda s: next(c for c in s["containers"] if c["Name"] == "/onenas-backup-1")["State"].update(Running=False)), "The backup service isn’t running"),
    "the pages are ill": (lambda n: n.change(lambda s: next(c for c in s["containers"] if c["Name"] == "/onenas-web-1")["State"].update(Health={"Status": "unhealthy"})), "Nasby’s pages or its database aren’t running"),
    "no room": (lambda n: n.change(lambda s: s["df"].update(backups="/dev/md2 9 1 1000 99% /backups")), "There isn't enough room for the backup that's made first: it takes 0.3 GB, and there are 0.0."),
    "a user nasby": (lambda n: n.sql("CREATE ROLE nasby", "onenas"), "There is a user called nasby in the database already."),
    "a database nasby": (lambda n: n.sql("CREATE DATABASE nasby", "onenas"), "There is a database called nasby already."),
    "a kept database nasby": (lambda n: n.sql("CREATE DATABASE nasby_older", "onenas"), "There is a database called nasby_older already."),
    "no image": (lambda n: n.change(lambda s: s["images"].pop("onenas-web")), "The image that Nasby's web runs with isn't on the NAS any more."),
    "a backup that fails": (lambda n: setattr(n, "backup", {"state": "failed", "message": "The disk is full"}), "The backup that's made first didn't work: The disk is full. Nothing"),
    "a backup that can't be read": (lambda n: setattr(n, "verify", {"ok": False, "file": "nasby-2026-12-29_0300.dump", "message": "The backup didn't restore"}), "can't be read back: The backup didn't restore. Nothing"),
    "another backup was checked": (lambda n: setattr(n, "verify", {"ok": True, "file": "nasby-2020-01-01_0300.dump", "message": "Fine"}), "The backup that's made first can't be read back"),
    "Docker away": (lambda n: n.fails({"match": "^docker ps"}), "Docker doesn't list Nasby's containers."),
    "a file Docker can't read": (lambda n: n.write("state/addons.compose.yml", "{"), "Docker can't read Nasby's settings"),
}


@real
def test_when_it_cant_be_done_nothing_is_changed(clusters):
    def one(what):
        nas = Nas(clusters)
        try:
            do, why = REFUSED[what]
            do(nas)
            nas.was = {f: nas.read(f) for f in nas.files()}
            before = {k: v for k, v in nas.state().items()}
            before["containers"] = [c for c in before["containers"] if c["Name"] != "/nasby-rename"]
            folders, dbs = sorted(os.listdir(nas.into)), nas.sql("SELECT datname, datdba FROM pg_database UNION SELECT rolname, 0 FROM pg_roles ORDER BY 1", "onenas")
            nas.go()
            got = nas.json("rename-status.json")
            assert got["state"] == "failed" and why in got["message"] and got["message"].endswith("Nothing was changed."), (got, nas.said)
            assert nas.state() == before, "Docker's"
            assert sorted(os.listdir(nas.into)) == folders and {f: nas.read(f) for f in nas.files()} == nas.was
            assert nas.sql("SELECT datname, datdba FROM pg_database UNION SELECT rolname, 0 FROM pg_roles ORDER BY 1", "onenas") == dbs
            assert not [f for d, _, fs in os.walk(nas.old) for f in fs if f.startswith(".nasby-")]
        finally:
            nas.close()
    each(clusters, list(REFUSED), one)


def at_the_stop(nas, does):
    """Somebody does this while the first container is being stopped."""
    real_docker = nas.stand + "/bin/docker"
    os.rename(real_docker, real_docker + "-itself")
    nas.tool("docker", f'[ "$1" != stop ] || [ -e "{nas.stand}/once" ] || {{ : > "{nas.stand}/once"; {does}; }}\nexec "{real_docker}-itself" "$@"')


@real
def test_what_somebody_changed_in_the_meantime_is_kept(nas_of):
    """The new .env was made before the backup, which can take an hour. A password for the mail server written into the old one since would be gone."""
    nas = nas_of()
    at_the_stop(nas, f'echo "MINE=since" >> "{nas.old}/.env"')
    nas.was[".env"] += "MINE=since\n"
    nas.go()
    nas.back(".env was changed by somebody in the meantime. So Nasby went back")
    nas.press()                                      # and with that in it, it works
    nas.go()
    nas.moved(env=MOVED + "MINE=since\n")


@real
def test_a_restore_that_began_in_the_meantime_isnt_lost(nas_of):
    """The backup service is stopped first, and what it was doing then is looked at once more."""
    nas = nas_of()
    nas.tool("sleep", f'grep -q " stop$" "{nas.into}/.nasby-rename/journal" 2>/dev/null || exec /bin/sleep 0.01')
    at_the_stop(nas, f'echo "7 restore 1" > "{nas.old}/state/restore-swap"')
    nas.go()
    nas.back("Restoring a backup was started in the meantime. So Nasby went back")
    assert nas.read("state/restore-swap") == "7 restore 1\n"


@real
def test_nobody_says_whether_the_backup_is_made(nas_of):
    """The backup service has stopped answering: it isn't waited for until the end of time."""
    nas = nas_of()
    nas.backups = lambda stop: None
    nas.write("state/backup-alive", str(int(time.time()) - 299))
    nas.go()
    nas.back("The backup that's made first didn't get done. Nothing was changed.")


# ---------------------------------------------------------------- .env, the override, and names of one's own
OVERRIDE = """# mine: @IN@/onenas and @IN@/onenas-2
services:
  web:
    environment:
      SEEN: "@IN@/onenas/x:@IN@/onenas-2/x"
    volumes:
      - @IN@/onenas/extra:/extra          # beside the rest
      - "@IN@/onenas-2/other:/other"
      - ${APPDATA}/onenas/two:/two:ro
      - ${APPDATA:-/x}/onenas/three:/three
      - ${APPDATA}/${ONENAS_FOLDER:-onenas}/four:/four
      - ./five:/five
  dash:
    image: dash:1
    restart: unless-stopped
    volumes: ["$APPDATA/onenas/state:/s:ro"]
"""


@real
def test_the_override_file_is_changed_along(nas_of):
    """It isn't Nasby's file. But left as it is, Docker would make a folder called onenas again, with nothing in it."""
    env = ENV.replace("docker-compose.yml:", "docker-compose.yml:docker-compose.override.yml:")
    nas = nas_of(env=env, override=OVERRIDE)
    nas.change(lambda s: (s["made"].clear(), s["images"].update({"dash:1": "sha256:dash"})))
    for d in ("extra", "two", "three", "four", "five"):
        with open(f"{nas.old}/{d}/f", "w") as f:
            f.write(d)
    os.rename(nas.into + "/onenas-2", nas.into + "/Other-2")
    os.symlink("Other-2", nas.into + "/onenas-2")
    nas.go()
    os.unlink(nas.into + "/onenas-2")
    assert nas.json("rename-status.json")["state"] == "done", nas.said
    want = OVERRIDE.replace("@IN@/onenas/", "@IN@/nasby/").replace("@IN@/onenas and", "@IN@/onenas and").replace("}/onenas/", "}/nasby/").replace("$APPDATA/onenas/", "$APPDATA/nasby/") \
        .replace("${ONENAS_FOLDER:-onenas}", "${NASBY_FOLDER:-nasby}").replace("@IN@", nas.into)
    assert nas.read("docker-compose.override.yml") == want
    web = next(c for c in nas.state()["containers"] if c["Name"] == "/nasby-web-1")
    at = {m["Destination"]: m["Source"] for m in web["Mounts"]}
    assert {k: at[k] for k in ("/extra", "/two", "/three", "/four", "/five")} == {k: f"{nas.new}{k}" for k in ("/extra", "/two", "/three", "/four", "/five")}
    assert at["/other"] == nas.into + "/onenas-2/other" and nas.state()["made"] == []


@real
@pytest.mark.parametrize("line", ["      - ${APPDATA}/${MINE}/x:/x", "      - @IN@/./onenas/x:/x"])
def test_an_override_that_cant_be_carried_over_stops_it(nas_of, line):
    env = ENV.replace("docker-compose.yml:", "docker-compose.yml:docker-compose.override.yml:") + "MINE=onenas\n"
    nas = nas_of(env=env, override="services:\n  web:\n    volumes:\n" + line + "\n")
    nas.change(lambda s: s["made"].clear())
    nas.go()
    assert "There's something in .env or docker-compose.override.yml that can't be carried over (" in nas.json("rename-status.json")["message"], nas.said
    assert "a folder that still goes by the old name" in nas.json("rename-status.json")["message"]
    nas.back("Nothing was changed.")


@real
def test_an_install_from_before_0_1_0_whose_database_is_called_hub(nas_of):
    nas = nas_of(env=ENV.replace("DB_USER=onenas\nDB_NAME=onenas", "HUB_OTHER=1\nDB_USER=hub\nDB_NAME=hub"), user="hub", name="hub", more=("hub_before_restore",))
    nas.go()
    nas.moved(env=MOVED.replace("DB_USER", "HUB_OTHER=1\nDB_USER"), more=("nasby_before_restore",))


@real
@pytest.mark.parametrize("user, name, project", [("willa", "files", "media"), ("onenas", "files", "onenas"), ("postgres", "postgres", "onenas"), ("onenas", 'my "files', "media")])
def test_names_somebody_chose_stay(nas_of, user, name, project):
    """Only onenas and hub were Nasby's own names. Whichever of them it is, going back finds the others as they were."""
    change = lambda env: env.replace("DB_USER=onenas", "DB_USER=" + user).replace("DB_NAME=onenas", "DB_NAME=" + name).replace("COMPOSE_PROJECT_NAME=onenas", "COMPOSE_PROJECT_NAME=" + project)
    then = "nasby" if user == "onenas" else user
    want = MOVED.replace("DB_USER=nasby", "DB_USER=" + then).replace("DB_NAME=nasby", "DB_NAME=" + name)
    if project != "onenas":
        want = want.replace("COMPOSE_PROJECT_NAME=nasby", "COMPOSE_PROJECT_NAME=" + project)
    nas = nas_of(env=change(ENV), user=user, name=name, project=project)
    nas.go()
    nas.moved(env=want, user=then, name=name, project="nasby" if project == "onenas" else project)
    other = nas_of(env=change(ENV), user=user, name=name, project=project)
    other.fails({"match": "-web-1 answers", "times": 1}, {"match": "-web-1 answers", "times": 1})
    other.go()
    other.back("Nasby didn't answer under its new name.")


@real
def test_an_env_with_odd_lines_and_a_password_from_long_ago(nas_of):
    """Written by hand in an editor of Windows, with a space in the path, a / at its end and no last line end. The old names come alone, twice, empty, or
    with a comment behind them. The database has its password as md5, which goes by the user's name and is gone with it."""
    odd = ("# a note about onenas\r\nNAS_ROOT=@IN@/../files\r\nAPPDATA=@IN@/\r\n\r\nexport ONENAS_FOLDER=onenas\r\nNASBY_FOLDER=onenas\r\nCOMPOSE_PROJECT_NAME=onenas\r\nONENAS_PORT=8499\r\n"
           "NASBY_PORT=\r\nONENAS_BIND=\r\nONENAS_SECRET_THING=x # onenas\r\nDB_PASSWORD='p4$$w:rd'\r\nDB_USER=onenas\r\nDB_USER=onenas\r\nDB_NAME=onenas\r\nBACKUP_DIR=@IN@//onenas/backups\r\n"
           "MINE=@IN@/onenas old/x\r\nALSO=\"@IN@/onenas\"\r\n  SPACED = y\r\nnot a setting\r\nTHREE=@IN@/onenas-3/onenas\r\nLAST=onenas")
    nas = nas_of(env=odd, appdata="my docker", drives={"services": {}}, addons={"services": {}}, md5=True)
    nas.go()
    assert nas.json("rename-status.json")["state"] == "done", (nas.json("rename-status.json"), nas.said)
    assert nas.read(".env") == ("# a note about onenas\r\nNAS_ROOT=@IN@/../files\r\nAPPDATA=@IN@/\r\n\r\nNASBY_FOLDER=nasby\r\nCOMPOSE_PROJECT_NAME=nasby\r\nNASBY_PORT=8499\r\n"
                                "NASBY_BIND=\r\nNASBY_SECRET_THING=x # onenas\r\nDB_PASSWORD='p4$$w:rd'\r\nDB_USER=nasby\r\nDB_NAME=nasby\r\nBACKUP_DIR=@IN@//nasby/backups\r\n"
                                "MINE=@IN@/onenas old/x\r\nALSO=\"@IN@/nasby\"\r\n  SPACED = y\r\nnot a setting\r\nTHREE=@IN@/onenas-3/onenas\r\nLAST=onenas\n").replace("@IN@", nas.into)
    back = nas_of(env=odd, appdata="my docker", md5=True)
    back.fails({"match": "nasby: up"})
    back.go()
    back.back("Docker didn't start Nasby", addons=())


@real
def test_the_real_backup_service_understands_what_its_asked(nas_of, tmp_path):
    nas = nas_of()
    (tmp_path / "out").mkdir()

    def really(stop):
        env = dict(nas.env, PATH=os.environ["PATH"], OUT=str(tmp_path / "out"), ST=nas.old + "/state", ENVF=nas.old + "/.env", ONCE="1", BACKUP_HOUR="24", PGHOST=nas.stand + "/sock",
                   PGPORT=str(nas.port), PGUSER="onenas", PGDATABASE="onenas", BACKUP_VERIFY_DAYS="0")
        while not stop.wait(0.05):
            if any(os.path.exists(f"{nas.old}/state/{f}-request") for f in ("backup", "verify")):
                subprocess.run([nas.shell, os.path.join(ROOT, "backup", "backup.sh")], env=env, capture_output=True)
    nas.backups = really
    nas.go()
    nas.moved()
    made = sorted(f for f in os.listdir(tmp_path / "out"))
    assert [f.rsplit(".", 1)[1] for f in made] == ["dump", "env"]
    assert (tmp_path / "out" / made[1]).read_text() == nas.was[".env"]


# ---------------------------------------------------------------- updater.sh: who's asked, and what waits meanwhile
@pytest.fixture
def updater(nas_of):
    nas = nas_of()
    nas.change(lambda s: s["containers"].pop())                      # nobody has pressed anything yet
    for f in ("rename-status.json", "rename-offer.json"):
        os.unlink(f"{nas.old}/state/{f}")
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(nas.stand + "/s")

    def run():
        at = nas.folder()
        p = subprocess.run([nas.shell, os.path.join(ROOT, "updater", "updater.sh")], env=dict(nas.env, APP=at, ST=at + "/state", ONCE="1", DOCKER_SOCK=nas.stand + "/s", HOME=nas.stand),
                           cwd="/", capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        return p.stderr
    nas.updater = run
    nas.mover = lambda: next((c for c in nas.state()["containers"] if c["Name"] == "/nasby-rename"), None)
    yield nas
    sock.close()


@real
def test_the_page_hears_what_else_has_the_old_name(updater):
    nas = updater
    nas.updater()
    assert nas.json("rename-offer.json") == {"folder": "onenas", "override": False, "apps": []}
    other = lambda name, project="", mounts=(), nets=(): {**container("x", project, mounts=[{"Type": "bind", "Source": m, "Destination": "/m"} for m in mounts]), "Name": "/" + name,
                                                           "Id": name.encode().hex().ljust(64, "0"), "NetworkSettings": {"Networks": {n: {} for n in nets}}}
    nas.change(lambda s: s["containers"].extend([other("copies", "tools", [nas.old + "/backups"]), other("proxy", nets=["bridge", "onenas_default"]), other("whole", mounts=[nas.old]),
                                                 other("all-of-it", mounts=[nas.into]), other("neighbor", mounts=[nas.old + "-2/x"], nets=["onenas_default2"])]))
    nas.write("docker-compose.override.yml", "services: {web: {volumes: ['${APPDATA}/onenas/x:/x']}}\n")
    nas.write("state/apps-refresh", "")
    nas.updater()
    assert nas.json("rename-offer.json") == {"folder": "onenas", "override": True, "apps": ["copies", "proxy", "whole"]}
    # and with the new name there's nothing to offer
    os.rename(nas.old, nas.new)
    nas.change(lambda s: [m.update(Source=m["Source"].replace(nas.old, nas.new)) for c in s["containers"] for m in c["Mounts"]])
    nas.write("state/apps-refresh", "")
    nas.updater()
    assert not os.path.exists(nas.new + "/state/rename-offer.json")
    os.rename(nas.new, nas.old)


@real
def test_it_gets_a_container_of_its_own_and_everything_else_waits(updater):
    nas = updater
    nas.write("state/rename-request", str(int(time.time())))
    nas.updater()
    c = nas.mover()
    assert c["Config"]["Labels"] == {"com.docker.compose.project": "", "com.docker.compose.service": ""}          # or it would stop and remove itself
    assert c["_restart"] == "always" and c["_run"] == ["sh", "/rename.sh"] and c["Image"] == nas.state()["images"]["onenas-updater"]
    assert [(m["Source"], m["Destination"]) for m in c["Mounts"]] == [(nas.stand + "/s", "/var/run/docker.sock"), (nas.into, nas.into)]
    assert c["Config"]["Env"] == ["RENAME_IN=" + nas.into, "RENAME_AGAIN="]
    assert nas.json("rename-status.json")["state"] == "running" and not os.path.exists(nas.old + "/state/rename-request")
    # an update, a restart, another click: none of it is begun now
    for f, text in (("update-request.json", '{"tag": "v9.9.9"}'), ("restart-request", str(int(time.time()))), ("drives-request", "1"), ("system-refresh-now", "")):
        nas.write("state/" + f, text)
    nas.write("state/rename-request", str(int(time.time())))
    open(nas.stand + "/calls", "w").close()
    nas.updater()
    assert not os.path.exists(nas.old + "/state/rename-request") and nas.mover()["Id"] == c["Id"]
    assert all(os.path.exists(f"{nas.old}/state/{f}") for f in ("update-request.json", "restart-request", "drives-request", "system-refresh-now"))
    assert time.time() - int(nas.read("state/updater-alive")) < 60
    with open(nas.stand + "/calls") as f:
        assert {line.split()[0] for line in f} == {"ps", "start"}
    # it ran, and looked: those do stand in its way
    nas.go()
    nas.was = {f: nas.read(f) for f in nas.files()}
    assert "An update of Nasby is under way" in nas.json("rename-status.json")["message"]


@real
def test_when_that_container_is_taken_away_or_stands_still(updater, when):
    nas = updater
    nas.write("state/rename-request", str(int(time.time())))
    nas.updater()
    nas.change(lambda s: s["containers"][-1]["State"].update(Running=False))            # the power went before it was started
    nas.updater()
    assert nas.mover()["State"]["Running"] and nas.mover()["Config"]["Env"][1] == "RENAME_AGAIN="
    nas.go(kill=f"{when(nas, 'docker stop onenas-ai-1')}:before")
    nas.change(lambda s: s["containers"].remove(next(c for c in s["containers"] if c["Name"] == "/nasby-rename")))        # somebody removed it
    os.unlink(nas.stand + "/began")
    nas.updater()
    assert nas.mover()["Config"]["Env"][1] == "RENAME_AGAIN=again"
    nas.go(again="again")
    nas.back("in the middle of it. So Nasby went back")


@real
def test_gone_before_it_wrote_anything_down_nothing_was_changed(updater):
    nas = updater
    nas.write("state/rename-status.json", '{"state": "running", "message": "Starting", "at": "2026-12-29T00:00:00Z"}')
    nas.updater()
    assert nas.go(again=nas.mover()["Config"]["Env"][1].split("=")[1]) == 0
    nas.back("The NAS was turned off or restarted in the middle of it. Nothing was changed.")
    # and when it was over already, how it ended stays as it was said
    nas.press()
    nas.write("state/rename-status.json", '{"state": "failed", "message": "Why it was", "at": "2026-12-29T00:00:00Z"}')
    nas.go(again="again")
    nas.back("Why it was")


@real
def test_a_request_the_updater_finds_much_later_isnt_begun(updater):
    nas = updater
    nas.write("state/rename-request", str(int(time.time()) - 700))
    nas.updater()
    assert not nas.mover() and nas.json("rename-status.json")["message"] == "The updater wasn't running when you asked for this, so nothing was changed."


@real
def test_docker_refuses_the_container_or_the_folder_is_the_systems(updater):
    nas = updater
    nas.fails({"match": "docker run", "times": 1, "says": "docker: Error response from daemon: no space left on device."})
    nas.write("state/rename-request", str(int(time.time())))
    nas.updater()
    assert not nas.mover() and nas.json("rename-status.json")["message"] == "It couldn't be started, so nothing was changed: docker: Error response from daemon: no space left on device."
    nas.change(lambda s: next(m for c in s["containers"] if c["Name"] == "/onenas-updater-1" for m in c["Mounts"] if m["Destination"] == "/app").update(Source="/usr/lib/onenas"))
    nas.write("state/rename-request", str(int(time.time())))
    nas.updater()
    assert not nas.mover() and "Nasby's folder is in /usr/lib, which belongs to the NAS's system." in nas.json("rename-status.json")["message"]
