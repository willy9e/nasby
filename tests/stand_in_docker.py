"""A stand-in for Docker, for updater/rename.sh (test_rename.py). Not a test itself.

It's put on the PATH as `docker`, keeps its containers, images and networks in a file ($STAND/docker.json), reads the real
docker-compose.yml with the .env beside it as Compose does, and has a real Postgres for the database's container, on the very
folder that container has mounted. What must never happen it writes down as a "fault", which the tests look for after every case:
two databases on one folder, or one that's started on an empty folder.

`mv`, `rm`, `cp`, `mkdir` and `sync` are this file too, under those names: they do what they always do. That way each step that
changes something is counted, and a test can have the script killed at any of them ($KILL_AT: "12:before", "12:mid", "12:after")."""
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

STAND = os.environ.get("STAND", "")
LABEL = "com.docker.compose."


# ---------------------------------------------------------------- what's counted, and being killed there
def step(what):
    """The number of this one among all that change something. The list of them is what a test goes through."""
    top = os.path.join(STAND, "steps")
    while True:                 # an empty file for each: where rename.sh has mv write not a byte, a line couldn't be added to one
        n = len(os.listdir(top)) + 1
        try:
            os.close(os.open(os.path.join(top, f"{n:03} {what}".replace("/", "|").replace("\n", " ")[:120]), os.O_CREAT | os.O_EXCL))
            return n
        except FileExistsError:
            pass


def maybe_die(n, when):
    if os.environ.get("KILL_AT") == f"{n}:{when}":
        os.killpg(os.getpgrp(), signal.SIGKILL)
        time.sleep(5)


# ---------------------------------------------------------------- Docker's own memory
class Docker:
    def __init__(self, stand):
        self.stand, self.path = stand, os.path.join(stand, "docker.json")
        self.lock = open(os.path.join(stand, "lock"), "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        with open(self.path) as f:
            self.s = json.load(f)

    def save(self):
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.s, f, indent=1)
        os.replace(self.path + ".tmp", self.path)

    def fault(self, text):
        self.s["faults"].append(text)
        self.save()

    def find(self, ref):
        for c in self.s["containers"]:
            if ref in (c["Id"], c["Name"].lstrip("/")) or len(ref) >= 12 and c["Id"].startswith(ref):
                return c
        return None

    # -------------------------------- the database's container is a real Postgres
    def data(self, c):
        for m in c["Mounts"]:
            if m["Destination"] == "/var/lib/postgresql/data":
                return m["Source"]
        return None

    def pg(self, *args, **kw):
        return subprocess.run(["pg_ctl", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True, env=dict(os.environ, LC_ALL="C"), **kw)

    def start(self, c):
        if c["State"]["Running"]:
            return
        for m in c["Mounts"]:
            if m["Type"] == "bind" and m["Source"].startswith(self.s["in"] + "/") and not os.path.exists(m["Source"]):
                os.makedirs(m["Source"])                 # as Docker does for a folder that isn't there
                self.s["made"].append(m["Source"])
        for o in self.s["containers"]:
            if o is not c and o["State"]["Running"] and set(o["_ports"]) & set(c["_ports"]):
                raise Refused(f"Error response from daemon: failed to set up container networking: Bind for 0.0.0.0:{c['_ports'][0]} failed: port is already allocated")
        data = self.data(c)
        if data:
            ino = os.stat(data).st_ino
            for o in self.s["containers"]:
                if o is not c and o["State"]["Running"] and o.get("_ino") == ino:
                    self.fault(f"two databases on one folder: {o['Name']} and {c['Name']}")
            if not os.path.exists(os.path.join(data, "PG_VERSION")):
                self.fault(f"{c['Name']} was started on an empty folder, {data}")
            elif self.pg("-D", data, "-w", "-t", "30", "-l", os.path.join(self.stand, "pg.log"), "-o", self.s["pg"], "start").returncode:
                raise Refused("dependency failed to start: container db is unhealthy")
            c["_ino"] = ino
        c["State"] = {"Running": True, "Health": {"Status": "healthy"}}
        c["_stopped"] = False

    def stop(self, c, asked=True, how="fast"):
        if c["State"]["Running"] and self.data(c):
            # by its process, as the folder may have another name by now
            with open(os.path.join(self.folder(c["_ino"]) or self.data(c), "postmaster.pid")) as f:
                pid = int(f.readline())
            os.kill(pid, signal.SIGINT if how == "fast" else signal.SIGQUIT)
            for _ in range(1000):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.01)
            else:
                self.fault("the database didn't stop")
        c["State"] = {"Running": False}
        c["_stopped"] = asked or c.get("_stopped", False)

    def folder(self, ino):
        for top in (self.s["in"] + "/onenas", self.s["in"] + "/nasby", self.s["in"] + "/nasby/onenas"):
            p = os.path.join(top, "postgres")
            if os.path.isdir(p) and os.stat(p).st_ino == ino:
                return p
        return None

    def create(self, name, image, **more):
        if self.find(name):
            raise Refused(f'Error response from daemon: Conflict. The container name "/{name}" is already in use')
        self.s["n"] += 1
        c = {"Id": hashlib.sha256(f"{name} {self.s['n']}".encode()).hexdigest(), "Name": "/" + name, "Image": self.s["images"].get(image, image),
             "Config": {"Image": image, "Labels": {}, "Env": []}, "State": {"Running": False}, "Mounts": [], "NetworkSettings": {"Networks": {}},
             "_ports": [], "_stopped": False, "_restart": "no"}
        c["Config"].update(more.pop("Config", {}))
        c.update(more)
        self.s["containers"].append(c)
        return c

    def remove(self, c):
        self.s["containers"].remove(c)


class Refused(Exception):
    pass


# ---------------------------------------------------------------- Compose: .env, ${...}, and several files made one
def dotenv(path):
    env = {}
    with open(path, encoding="utf-8", newline="") as f:
        for line in f.read().replace("\r\n", "\n").split("\n"):
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=[ \t]*(.*)$", line)
            if not m:
                continue
            value = m[2]
            if value[:1] in "'\"" and value[:1] and value.find(value[0], 1) > 0:
                value = value[1:value.find(value[0], 1)]
            else:
                value = re.sub(r"\s+#.*$", "", value).rstrip()
            env[m[1]] = value
    return env


def interpolate(text, env):
    out, i = [], 0
    while i < len(text):
        if text.startswith("$$", i):
            out.append("$")
            i += 2
            continue
        plain = re.compile(r"\$([A-Za-z_]\w*)").match(text, i)
        if plain:
            out.append(env.get(plain[1], ""))
            i = plain.end()
            continue
        if text.startswith("${", i):
            depth, j = 0, i
            while True:
                if text.startswith("${", j):
                    depth += 1
                    j += 2
                    continue
                if text[j] == "}":
                    depth -= 1
                    if not depth:
                        break
                j += 1
            name, op, default = re.fullmatch(r"(\w+)(:?-)?(.*)", text[i + 2:j], re.S).groups()
            value = env.get(name)
            out.append(value if value or op == "-" and value is not None else interpolate(default, env) if op else "")
            i = j + 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def deep(x, env):
    if isinstance(x, dict):
        return {k: deep(v, env) for k, v in x.items()}
    if isinstance(x, list):
        return [deep(v, env) for v in x]
    return interpolate(x, env) if isinstance(x, str) else x


def settings(cwd):
    """`docker compose config --format json`, as far as Nasby's files use it."""
    import yaml
    own = dotenv(os.path.join(cwd, ".env"))
    env = dict(own, **os.environ)
    files = (env.get("COMPOSE_FILE") or "docker-compose.yml").split(":")
    services, name = {}, ""
    for f in files:
        try:
            with open(os.path.join(cwd, f), encoding="utf-8") as fh:
                y = deep(yaml.safe_load(fh) or {}, env)
        except FileNotFoundError as e:
            raise Refused(f"open {os.path.join(cwd, f)}: no such file or directory") from e
        name = y.get("name") or name
        for s, d in (y.get("services") or {}).items():
            into = services.setdefault(s, {"environment": {}, "volumes": [], "ports": []})
            for k, v in (d or {}).items():
                if k == "env_file":
                    for ef in [v] if isinstance(v, str) else v:
                        into["environment"] = {**dotenv(os.path.join(cwd, ef)), **into["environment"]}
                elif k == "environment":
                    into[k].update(v if isinstance(v, dict) else dict(e.split("=", 1) for e in v))
                elif k == "volumes":
                    for vol in v:
                        if isinstance(vol, str):
                            src, dst, mode = (vol.split(":") + [""])[:3]
                            here = src.startswith((".", "/", "~"))
                            vol = {"type": "bind" if here else "volume", "source": os.path.normpath(os.path.join(cwd, src)) if src.startswith(".") else src,
                                   "target": dst, **({"read_only": True} if mode == "ro" else {})}
                        into[k] = [o for o in into[k] if o["target"] != vol["target"]] + [vol]
                elif k == "ports":
                    into[k] += v
                elif k == "build":
                    into[k] = dict(v, context=os.path.normpath(os.path.join(cwd, v["context"]))) if isinstance(v, dict) else v
                else:
                    into[k] = v
    return {"name": env.get("COMPOSE_PROJECT_NAME") or name, "services": services}


def compose(d, argv, cwd):
    if argv[0] == "version":
        return print("Docker Compose version v2.40.0")
    conf = settings(cwd)
    p, services = conf["name"], conf["services"]
    mine = [c for c in d.s["containers"] if c["Config"]["Labels"].get(LABEL + "project") == p and c["Config"]["Labels"].get(LABEL + "oneoff") == "False"]
    named = {c["Config"]["Labels"][LABEL + "service"]: c for c in mine}
    if argv[0] == "config":
        if "--services" in argv:
            return print("\n".join(services))
        return print(json.dumps(conf, indent=2).replace("$", "$$"))
    if argv[0] == "ps":
        want = [a for a in argv[1:] if a in services] or list(services)
        for s in want:
            c = named.get(s)
            if c and (c["State"]["Running"] or "-a" in argv):
                print(c["Id"])
        return None
    if argv[0] == "exec":
        c = named.get(argv[2])
        if not c or not c["State"]["Running"]:
            raise Refused(f'service "{argv[2]}" is not running')
        return answers(d, c)
    if argv[0] == "logs":
        return None
    if argv[0] != "up":
        raise Refused(f"the stand-in for Docker doesn't know: compose {' '.join(argv)}")
    n = step(f"docker compose up {p}")
    maybe_die(n, "before")
    injected(f"{p}: up {' '.join(argv[1:])}")
    if "--build" in argv:
        d.s["built"].append(p)
    net = p + "_default"
    d.s["networks"].setdefault(net, {"Id": hashlib.sha256(net.encode()).hexdigest()[:12], "Labels": {LABEL + "project": p}})
    asked = [a for a in argv[1:] if a in services]
    first = lambda s: (s != "db", s)
    for s in sorted(asked or services, key=first):
        v, c = services[s], named.get(s)
        image = v.get("image") or f"{p}-{s}"
        if v.get("build") and image not in d.s["images"]:
            d.s["built"].append(image)                 # a NAS that's offline couldn't
            d.s["images"][image] = "sha256:" + hashlib.sha256((image + str(d.s["n"])).encode()).hexdigest()
        want = hashlib.sha256(json.dumps([v, d.s["images"].get(image, image)], sort_keys=True).encode()).hexdigest()
        if c and c["Config"]["Labels"][LABEL + "config-hash"] != want:
            d.stop(c)
            d.remove(c)
            c = None
        if not c:
            host = v.get("network_mode") == "none"
            c = d.create(v.get("container_name") or f"{p}-{s}-1", image, _restart=v.get("restart", "no"),
                         _ports=[re.sub(r":\d+$", "", str(x)).rsplit(":", 1)[-1] for x in v["ports"]],
                         Mounts=[{"Type": m["type"], "Source": os.path.normpath(m["source"]) if m["type"] == "bind" else "", "Destination": m["target"],
                                  **({"Name": m["source"]} if m["type"] == "volume" else {})} for m in v["volumes"]],
                         NetworkSettings={"Networks": {} if host else {net: {}}},
                         Config={"Labels": {LABEL + "project": p, LABEL + "service": s, LABEL + "oneoff": "False", LABEL + "config-hash": want},
                                 "Env": [f"{k}={x}" for k, x in v["environment"].items()]})
        d.start(c)
        d.save()
        maybe_die(n, "mid")
    d.save()
    injected(f"{p}: after up")
    maybe_die(n, "after")
    return None


def answers(d, c):
    """The pages answer when they can sign in to their database."""
    injected(f"{c['Name']} answers")
    env = dict(e.split("=", 1) for e in c["Config"]["Env"])
    m = re.fullmatch(r"postgresql://([^:]*):(.*)@db:5432/(.*)", env["DATABASE_URL"])
    r = subprocess.run(["psql", "-X", "-h", "127.0.0.1", "-p", str(d.s["port"]), "-U", m[1], "-d", m[3], "-Atc", "SELECT count(*) FROM items"],
                       env=dict(os.environ, PGPASSWORD=m[2]), capture_output=True, text=True)
    if r.returncode or not int(r.stdout):
        raise Refused(f"the pages don't answer: {r.stderr}")


def injected(what):
    """A test asked for this to go wrong, so many times ("times": -1 for every time)."""
    path = os.path.join(STAND, "fail.json")
    if not os.path.exists(path):
        return
    with open(path) as f:
        rules = json.load(f)
    for r in rules:
        if r["times"] and re.search(r["match"], what):
            if r["times"] > 0:
                r["times"] -= 1
                with open(path, "w") as f:
                    json.dump(rules, f)
            raise Refused(r.get("says", "Error response from daemon: something went wrong"))


# ---------------------------------------------------------------- docker
def options(argv, values=()):
    """(the options, with their values; the rest)"""
    opts, rest, i = [], [], 0
    while i < len(argv):
        a = argv[i]
        if a in values:
            opts.append((a, argv[i + 1]))
            i += 2
        elif a.startswith("-") and not rest:
            opts.append(tuple(a.split("=", 1)) if "=" in a else (a, ""))
            i += 1
        else:
            rest.append(a)
            i += 1
    return opts, rest


FORMATS = {
    '{{range .Mounts}}{{if eq .Destination "/app"}}{{.Source}}{{end}}{{end}}': lambda c: "".join(m["Source"] for m in c["Mounts"] if m["Destination"] == "/app"),
    "{{range .Mounts}}{{println .Source}}{{end}}": lambda c: "\n".join(m["Source"] for m in c["Mounts"]),
    "{{.Image}}": lambda c: c["Image"],
}


def docker(argv, cwd):
    d = Docker(STAND)
    cmd = argv[0]
    injected("docker " + " ".join(argv[:2]))
    if cmd == "compose":
        return compose(d, argv[1:], cwd)
    if cmd == "ps":
        opts, _ = options(argv[1:], ("--filter", "--format"))
        flags = "".join(o[0].lstrip("-") for o in opts if re.fullmatch(r"-[aq]+", o[0]))
        for c in d.s["containers"]:
            if "a" not in flags and not c["State"]["Running"]:
                continue
            for o, v in opts:
                if o != "--filter":
                    continue
                kind, _, v = v.partition("=")
                if kind == "label":
                    k, eq, x = v.partition("=")
                    if k not in c["Config"]["Labels"] or eq and c["Config"]["Labels"][k] != x:
                        break
                elif kind == "name" and not re.search(v, c["Name"]):
                    break
                elif kind == "status" and v != ("running" if c["State"]["Running"] else "exited"):
                    break
            else:
                print(c["Id"])
        return None
    if cmd == "inspect":
        opts, ids = options(argv[1:], ("--format",))
        found = [c for c in map(d.find, ids) if c]
        form = dict(opts).get("--format")
        if form:
            for c in found:
                print(FORMATS[form](c))
        else:
            print(json.dumps(found))
        if len(found) != len(ids):
            raise Refused("Error: No such object")
        return None
    if cmd in ("stop", "rm", "start"):
        opts, ids = options(argv[1:], ("-t",))
        gone = [i for i in ids if not d.find(i)]
        if cmd == "start":
            for c in filter(None, map(d.find, ids)):
                d.start(c)
            d.save()
        elif len(gone) < len(ids):
            names = " ".join(d.find(i)["Name"].lstrip("/") for i in ids if i not in gone)
            n = step(f"docker {cmd} {names}")
            maybe_die(n, "before")
            for c in filter(None, map(d.find, ids)):
                if cmd == "stop":
                    d.stop(c)
                else:
                    if c["State"]["Running"]:
                        if ("-f", "") not in opts:
                            raise Refused("cannot remove container: container is running")
                        d.stop(c)
                    d.remove(c)
                d.save()
                maybe_die(n, "mid")
            maybe_die(n, "after")
        if gone:
            raise Refused(f"Error response from daemon: No such container: {gone[0]}")
        return None
    if cmd == "run":
        opts, rest = options(argv[1:], ("--pull", "--name", "--restart", "--network", "--label", "-e", "-v"))
        get = lambda k: [v for o, v in opts if o == k]
        if rest[0] not in list(d.s["images"].values()) + list(d.s["images"]):
            raise Refused(f"docker: Error response from daemon: No such image: {rest[0]}")
        # what the image itself has written on it counts, unless it's said otherwise
        own = {LABEL + "project": "onenas", LABEL + "service": "updater"}
        c = d.create(get("--name")[0], rest[0], _restart=get("--restart")[0], _run=rest[1:],
                     Mounts=[{"Type": "bind", "Source": v.split(":")[0], "Destination": v.split(":")[1]} for v in get("-v")],
                     Config={"Labels": {**own, **dict(v.split("=", 1) for v in get("--label"))}, "Env": get("-e")})
        c["State"] = {"Running": True}
        d.save()
        return print(c["Id"])
    if cmd == "exec":
        opts, rest = options(argv[1:], ("-e",))
        c = d.find(rest[0])
        if not c or not c["State"]["Running"]:
            raise Refused(f"Error response from daemon: container {rest[0]} is not running")
        if rest[1] == "df":
            return print("Filesystem 1024-blocks Used Available Capacity Mounted on\n" + d.s["df"]["backups" if rest[-1] == "/backups" else "data"])
        if rest[1] != "psql" or not d.data(c):
            raise Refused(f"the stand-in for Docker doesn't know: exec {rest[1]}")
        said = sys.stdin.read()
        injected("psql " + said)
        changes = re.search(r"RENAME|CREATE ROLE|DROP ROLE", said)
        n = step("docker exec psql") if changes else 0
        maybe_die(n, "before")
        fcntl.flock(d.lock, fcntl.LOCK_UN)
        env = {k: v for k, v in os.environ.items() if k != "PGPASSWORD" or ("-e", "PGPASSWORD") in opts}
        r = subprocess.run(["psql", "-h", d.s["sock"], "-p", str(d.s["port"]), *rest[2:]], input=said, text=True, env=env, capture_output=True)
        maybe_die(n, "after")
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr)
        sys.exit(r.returncode)
    if cmd == "tag":
        n = step(f"docker tag {argv[2]}")
        maybe_die(n, "before")
        got = d.s["images"].get(argv[1]) or (argv[1] if argv[1] in d.s["images"].values() else None)
        if not got:
            raise Refused(f"Error response from daemon: No such image: {argv[1]}")
        d.s["images"][argv[2]] = got
        d.save()
        return maybe_die(n, "after")
    if cmd == "image":
        if argv[1] == "inspect":
            if argv[2] not in d.s["images"] and argv[2] not in d.s["images"].values():
                raise Refused(f"Error response from daemon: No such image: {argv[2]}")
            return None
        n = step(f"docker image rm {argv[2]}")
        maybe_die(n, "before")
        if argv[2] not in d.s["images"]:
            raise Refused(f"Error response from daemon: No such image: {argv[2]}")
        del d.s["images"][argv[2]]
        d.save()
        return maybe_die(n, "after")
    if cmd == "network":
        if argv[1] == "ls":
            want = argv[-1].partition("label=")[2]
            for net in d.s["networks"].values():
                if want in [f"{k}={v}" for k, v in net["Labels"].items()]:
                    print(net["Id"])
            return None
        n = step("docker network rm")
        maybe_die(n, "before")
        for name, net in list(d.s["networks"].items()):
            if net["Id"] == argv[2]:
                if any(name in c["NetworkSettings"]["Networks"] for c in d.s["containers"]):
                    raise Refused(f"Error response from daemon: error while removing network: network {name} has active endpoints")
                del d.s["networks"][name]
        d.save()
        return maybe_die(n, "after")
    raise Refused(f"the stand-in for Docker doesn't know: {' '.join(argv)}")


def power_cut(stand):
    """Everything stops where it is, and the NAS is turned on again: Docker starts what was running, but for what it was told to stop."""
    d = Docker(stand)
    was = [c for c in d.s["containers"] if c["State"]["Running"]]
    for c in was:
        d.stop(c, asked=False, how="now")
    d.save()
    for c in sorted(was + [c for c in d.s["containers"] if c["_restart"] == "always" and c not in was], key=lambda c: not d.data(c)):
        if c["_restart"] == "always" or c["_restart"] == "unless-stopped" and not c["_stopped"]:
            d.start(c)
    d.save()


# ---------------------------------------------------------------- mv, rm, cp, mkdir, sync
def tool(name, argv):
    n = step(" ".join([name, *(a.replace(os.environ.get("RENAME_IN", "\0"), "") for a in argv)]))
    maybe_die(n, "before")
    if name == "sync":
        return maybe_die(n, "after")
    if not (name == "mv" and argv[-1].endswith("/nasby")):
        injected(f"{name} {' '.join(argv)}")
    real = next(p for p in ("/bin/" + name, "/usr/bin/" + name) if os.path.exists(p))
    if name == "mv" and os.path.exists(os.path.join(STAND, "other-disk")) and argv[-1].endswith("/nasby"):       # a disk that can't rename it: mv copies
        if not subprocess.run([shutil.which("cp", path="/bin:/usr/bin"), "-R", argv[-2], argv[-1]], capture_output=True).returncode:
            sys.exit(subprocess.run(["/bin/rm", "-rf", argv[-2]]).returncode)
        maybe_die(n, "mid")
        print("mv: write error: File too large", file=sys.stderr)
        sys.exit(1)
    r = subprocess.run([real, *argv])
    maybe_die(n, "after")
    sys.exit(r.returncode)


if __name__ == "__main__":
    called = os.environ.get("STAND_AS") or os.path.basename(sys.argv[0])
    try:
        if called == "docker":
            with open(os.path.join(STAND, "calls"), "a") as f:
                f.write(" ".join(sys.argv[1:]).replace("\n", " ") + "\n")
            docker(sys.argv[1:], os.getcwd())
        else:
            tool(called, sys.argv[1:])
    except Refused as e:
        print(e, file=sys.stderr)
        sys.exit(1)
