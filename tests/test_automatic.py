"""Automatic: Nasby sizes itself to the NAS (sizing.py): how much of the processor background work may use, how many files
are read at once, how long photo models stay loaded and how much memory each container may take."""
import json
import os
import subprocess
import sys
import time

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db
from test_nasby_install import interpolate


def nas(monkeypatch, cores, gb):
    """A NAS with this processor and this much memory as Linux counts it (None: it can't be read, as on a Mac)."""
    from nasby import tasks
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    monkeypatch.setattr(tasks, "_mem_total", lambda: None if gb is None else int(gb * 1024 ** 3))


@pytest.fixture()
def cl():
    from nasby import tasks
    reset_db()
    tasks._control = dict(tasks.CONTROL)
    yield client(addons=())
    tasks._control = dict(tasks.CONTROL)
    reset_db()


def stored(key):
    from nasby import db
    with db.connect() as c:
        r = c.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    return r and r["value"]


def control_state():
    from nasby import db
    with db.connect() as c:
        return json.loads(db.get_state(c, "task_control") or "{}")


# ---------------------------------------------------------------- what fits a NAS
@pytest.mark.parametrize("cores, gb, cpu, files, rest", [
    (2, 3.7, 50, 1, 120), (2, 3.9, 50, 1, 120),          # "2 cores, 4 GB"
    (4, 7.6, 75, 3, 600), (4, 7.8, 75, 3, 600),          # "4 cores, 8 GB"
    (16, 62.7, 100, 8, 600),                             # "16 cores, 64 GB"
    (1, 1.8, 50, 1, 120), (8, 15.5, 100, 6, 600), (4, 3.8, 75, 1, 120), (2, 62.7, 50, 1, 600),
    (4, None, 75, 3, 600), (16, None, 100, 3, 600),      # unknown memory counts as 8 GB
])
def test_what_fits_a_nas(monkeypatch, cores, gb, cpu, files, rest):
    from nasby import sizing
    nas(monkeypatch, cores, gb)
    assert (sizing.cpu(), sizing.files(), sizing.model_rest()) == (cpu, files, rest)


@pytest.mark.parametrize("gb, gone", [(3.8, True), (7.8, False)])
def test_photo_models_are_let_go_sooner_with_little_memory(monkeypatch, gb, gone):
    from nasby import faces, meaning, pictures
    nas(monkeypatch, 4, gb)
    used = time.time() - 300
    monkeypatch.setattr(faces, "_models", object())
    monkeypatch.setattr(meaning, "_session", object())
    monkeypatch.setattr(pictures, "_sessions", {"image": object()})
    for m in (faces, meaning, pictures):
        monkeypatch.setattr(m, "_used", used)
        m.rest()
    assert (faces._models is None, meaning._session is None, not pictures._sessions) == (gone, gone, gone)


# ---------------------------------------------------------------- the processor share
def test_an_old_100_is_automatic_and_a_choice_stays(cl, monkeypatch):
    from nasby import db, tasks
    nas(monkeypatch, 4, 7.8)

    def told():
        return cl.get("/api/tasks").json()["control"]
    c = told()
    assert (c["cpu"], c["cpu_auto"], c["cpu_fit"], c["files"]) == (75, True, 75, 3) and "cpu_chosen" not in c
    with db.connect() as conn:                          # what an older version stored with any change on Tasks
        db.set_state(conn, "task_control", json.dumps({**tasks.CONTROL, "night_all": True}))
    assert (told()["cpu"], told()["cpu_auto"]) == (75, True)
    with db.connect() as conn:
        db.set_state(conn, "task_control", json.dumps({**tasks.CONTROL, "cpu": 50}))
    assert (told()["cpu"], told()["cpu_auto"]) == (50, False)
    assert cl.put("/api/tasks/control", json={"cpu": 100}).status_code == 200
    assert (told()["cpu"], told()["cpu_auto"], told()["cpu_fit"]) == (100, False, 75)
    assert cl.put("/api/tasks/control", json={"pause": 0}).status_code == 200
    assert (told()["cpu"], told()["cpu_auto"]) == (100, False)              # other changes leave the choice be
    assert cl.put("/api/tasks/control", json={"cpu": "auto"}).status_code == 200
    assert (told()["cpu"], told()["cpu_auto"]) == (75, True)
    assert control_state()["cpu"] == 100 and control_state()["cpu_chosen"] is False
    with db.connect() as conn:
        said = [r["detail"] for r in conn.execute("SELECT detail FROM activity WHERE kind = 'settings' ORDER BY id")]
    assert said[-1] == "Background work may use 75% of the processor (automatic)"
    assert "Background work may use 100% of the processor" in said


@pytest.mark.parametrize("bad", [33, 0, "50", "Auto", None, [50], 1000])
def test_a_share_that_cant_be_is_refused(cl, bad):
    assert cl.put("/api/tasks/control", json={"cpu": bad}).status_code == 400
    assert "cpu_chosen" not in control_state()


def test_the_share_is_still_for_who_runs_nasby(cl):
    from fastapi.testclient import TestClient
    from nasby.api import app
    r = cl.post("/api/accounts", json={"name": "Ed", "password": TEST_PASSWORD, "level": "editor", "everything": True})
    assert r.status_code == 200, r.text
    other = TestClient(app)
    assert other.post("/api/login", json={"name": "Ed", "password": TEST_PASSWORD}).status_code == 200
    assert other.put("/api/tasks/control", json={"cpu": "auto"}).status_code == 403


def test_the_worker_uses_the_share_in_force(monkeypatch):
    from nasby import tasks
    nas(monkeypatch, 2, 3.8)
    share = lambda **state: tasks.cpu_in_force({**tasks.CONTROL, **state})
    assert [share(), share(cpu=25), share(cpu=100, cpu_chosen=True), share(cpu=100, cpu_chosen=False)] == [50, 25, 100, 50]
    src = open(os.path.join(ROOT, "app", "nasby", "tasks.py"), encoding="utf-8").read()
    assert "limit_cpu(cpu_in_force(ctl))" in src


def test_an_older_version_reads_the_new_state(cl):
    """After a failed update the version before reads {**its CONTROL, **state} and takes int(cpu)."""
    for sent, then in (("auto", 100), (50, 50), (100, 100)):
        cl.put("/api/tasks/control", json={"cpu": sent})
        assert type(control_state()["cpu"]) is int and int(control_state()["cpu"] or 100) == then


# ---------------------------------------------------------------- files read at once
@pytest.mark.parametrize("line, chosen", [(None, None), ("", None), ("4", None), (" 4 ", None), ("lots", None), ("0", None), ("-2", None),
                                          ("6", 6), ("1", 1), ("16", 16), ("40", 16)])
def test_what_an_env_says(line, chosen):
    env = {k: v for k, v in os.environ.items() if k != "EXTRACT_WORKERS"}
    if line is not None:
        env["EXTRACT_WORKERS"] = line
    out = subprocess.check_output([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from nasby import config; print(config.EXTRACT_WORKERS)",
                                   os.path.join(ROOT, "app")], env=env, text=True)
    assert out.strip() == str(chosen)


def test_a_4_from_before_is_automatic_and_one_chosen_now_stays(cl, monkeypatch):
    from psycopg.types.json import Jsonb
    from nasby import db
    nas(monkeypatch, 2, 3.8)
    for was, then in ((4, None), ("4", None), (6, 6)):
        with db.connect() as c:                         # as before this version
            c.execute("DELETE FROM state WHERE key = 'migrated_workers_auto'")
            c.execute("INSERT INTO settings (key, value) VALUES ('extract_workers', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (Jsonb(was),))
        db.init()
        db.init()
        assert stored("extract_workers") == then
    s = cl.put("/api/settings", json={"extract_workers": 4}).json()
    db.init()
    assert stored("extract_workers") == 4 and s["values"]["extract_workers"] == 4 and s["extract_workers_fit"] == 1


@pytest.mark.parametrize("sent", ["", None, 0])
def test_automatic_is_stored_as_nothing(cl, monkeypatch, sent):
    from nasby import config
    nas(monkeypatch, 4, 7.8)
    assert cl.put("/api/settings", json={"extract_workers": 6}).json()["values"]["extract_workers"] == 6
    s = cl.put("/api/settings", json={"extract_workers": sent}).json()
    assert s["values"]["extract_workers"] is None and s["extract_workers_fit"] == 3 and config.EXTRACT_WORKERS is None
    assert stored("extract_workers") == ""
    # The version before takes this from the table with max(1, min(16, int(v))): it can't, and keeps its own usual
    with pytest.raises(ValueError):
        int(stored("extract_workers"))
    assert cl.get("/api/tasks").json()["control"]["files"] == 3


def test_other_numbers_of_files_are_as_they_were(cl):
    for sent, then in ((16, 16), (99, 16), ("7", 7), (-3, 1)):
        assert cl.put("/api/settings", json={"extract_workers": sent}).json()["values"]["extract_workers"] == then
    assert cl.put("/api/settings", json={"extract_workers": "many"}).status_code == 400


def test_reading_takes_the_number_in_force(cl, monkeypatch):
    from nasby import config, db, extract
    nas(monkeypatch, 4, 7.8)
    took = []
    monkeypatch.setattr(extract, "_batch", lambda conn, rows, workers: took.append(workers) or len(rows))
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, ext, size, status) VALUES ('a.txt', 'a.txt', '.txt', 1, 'new')")
        for chosen in (None, 7):
            monkeypatch.setattr(config, "EXTRACT_WORKERS", chosen)
            assert extract.process_batch(c) == 1
    assert took == [3, 7]


def test_diagnostics_says_how_many_and_that_its_automatic(cl, monkeypatch):
    nas(monkeypatch, 4, 7.8)
    assert "extract_workers: 3 (automatic)" in cl.get("/api/diagnostics").text
    cl.put("/api/settings", json={"extract_workers": 5})
    assert "extract_workers: 5\n" in cl.get("/api/diagnostics").text


# ---------------------------------------------------------------- the containers' memory
def limits(tmp_path, gb, more=""):
    """scripts/upgrade-env.sh on a NAS with this much memory, and what Compose then makes of each container's ceiling."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    for tool, body in (("nproc", "echo 4"), ("awk", f'case "$1" in *MemTotal*) echo {int(gb * 1024)};; *) exec /usr/bin/awk "$@";; esac')):
        f = tmp_path / "bin" / tool
        f.write_text(f"#!/bin/sh\n{body}\n")
        f.chmod(0o755)
    envf = tmp_path / ".env"
    if not envf.exists():
        envf.write_text("APPDATA=/a\nDB_USER=o\nDB_NAME=o\n" + more)
    subprocess.run(["sh", os.path.join(ROOT, "scripts", "upgrade-env.sh"), str(tmp_path)], check=True,
                   env={**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"})
    env = dict(ln.split("=", 1) for ln in envf.read_text().splitlines() if "=" in ln and not ln.startswith("#"))
    compose = open(os.path.join(ROOT, "docker-compose.yml"), encoding="utf-8").read()
    got = {}
    for service in ("web", "worker", "intake"):
        part = compose.split(f"\n  {service}:\n")[1].split("\n\n  ")[0]
        got[service] = interpolate(part.split("mem_limit: ")[1].split("\n")[0], env)
    return got, envf.read_text()


@pytest.mark.parametrize("gb, web, worker", [(1.8, "1024m", "1536m"), (3.8, "1024m", "1536m"), (7.6, "1945m", "2918m"), (62.7, "2048m", "6144m")])
def test_the_containers_memory_goes_by_the_nas(tmp_path, gb, web, worker):
    got, text = limits(tmp_path, gb)
    assert got == {"web": web, "worker": worker, "intake": web}
    assert limits(tmp_path, gb)[1] == text                                  # a second run changes nothing
    assert limits(tmp_path, 32)[0]["worker"] == "6144m"                     # and more memory is followed


def test_your_own_ceilings_win(tmp_path):
    got, _ = limits(tmp_path, 62.7, "WEB_MEMORY=3g\nWORKER_MEMORY=8g\nINTAKE_MEMORY=700m\n")
    assert got == {"web": "3g", "worker": "8g", "intake": "700m"}


def test_a_new_env_leaves_the_number_of_files_to_nasby():
    lines = open(os.path.join(ROOT, ".env.example"), encoding="utf-8").read().splitlines()
    assert "#EXTRACT_WORKERS=6" in lines and not any(x.startswith("EXTRACT_WORKERS=") for x in lines)
