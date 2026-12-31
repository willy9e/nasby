"""Backups of Nasby itself: the backup container's script (with a fake pg_dump) and the page's API."""
import json, os, stat, subprocess, time
from conftest import ROOT, TEST_PASSWORD, reset_db, client

SCRIPT = os.path.join(ROOT, "backup", "backup.sh")


def _env(tmp_path, **kw):
    bin_ = tmp_path / "bin"; bin_.mkdir(exist_ok=True)
    # fake pg_dump: writes a file to -f, or fails when FAIL is set
    (bin_ / "pg_dump").write_text('#!/bin/sh\n[ -n "$FAIL" ] && { echo "connection refused" >&2; exit 1; }\n'
                                  'while [ $# -gt 0 ]; do [ "$1" = -f ] && { echo dump > "$2"; }; shift; done\n')
    (bin_ / "pg_dump").chmod(0o755)
    envf = tmp_path / "app.env"; envf.write_text("DB_PASSWORD=secret\n")
    return dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", OUT=str(tmp_path / "out"), ST=str(tmp_path / "st"),
                ENVF=str(envf), ONCE="1", BACKUP_HOUR="0", **kw)


def _run(env):
    subprocess.run(["sh", SCRIPT], env=env, check=True, timeout=30)
    return json.load(open(os.path.join(env["ST"], "backup-status.json")))


def test_backup_script_saves_keeps_and_reports(tmp_path):
    env = _env(tmp_path, BACKUP_KEEP="2")
    st = _run(env)
    assert st["state"] == "done" and st["bytes"] > 0
    out = tmp_path / "out"
    dumps = sorted(p.name for p in out.glob("nasby-*.dump"))
    assert len(dumps) == 1 and (out / dumps[0].replace(".dump", ".env")).read_text() == "DB_PASSWORD=secret\n"
    assert stat.S_IMODE(os.stat(out / dumps[0]).st_mode) == 0o600            # holds saved keys
    _run(env)                                                                  # same day: not again
    assert len(list(out.glob("nasby-*.dump"))) == 1
    # older backups beyond BACKUP_KEEP are removed, with their .env
    for d in ("2026-01-01_0300", "2026-01-02_0300", "2026-01-03_0300"):
        (out / f"nasby-{d}.dump").write_text("x"); (out / f"nasby-{d}.env").write_text("x")
    (tmp_path / "st" / "backup-request").write_text("now")                    # "Back up now"
    _run(env)
    left = sorted(p.name for p in out.glob("nasby-*.dump"))
    assert len(left) == 2 and "nasby-2026-01-01_0300.dump" not in left
    assert not (out / "nasby-2026-01-01_0300.env").exists()
    assert not (tmp_path / "st" / "backup-request").exists()


def test_backup_script_reports_failure(tmp_path):
    env = _env(tmp_path, FAIL="1")
    st = _run(env)
    assert st["state"] == "failed" and "connection refused" in st["message"]
    assert not list((tmp_path / "out").glob("*.part"))


def _backups(out, stamps, exts=("dump", "env", "settings.json")):
    out.mkdir(exist_ok=True)
    for d in stamps:
        for ext in exts:
            (out / f"nasby-{d}.{ext}").write_text("PGDMP" if ext == "dump" else "x")


def _stub(tmp_path, name, does):
    p = tmp_path / "bin" / name
    p.write_text(f"#!/bin/sh\n{does}\n")
    p.chmod(0o755)


def test_the_newest_by_date_stay_and_a_copy_under_another_name_is_left(tmp_path):
    env = _env(tmp_path, BACKUP_KEEP="3")                  # the one made now, and the two newest there
    out = tmp_path / "a folder with spaces"
    env["OUT"] = str(out)
    _backups(out, ("2026-01-03_0300", "2026-01-01_0300", "2026-01-02_0300"))
    (out / "nasby-before-the-move.dump").write_text("x")      # somebody's own copy: not Nasby's to clear
    assert _run(env)["state"] == "done"
    assert sorted(p.name for p in out.glob("nasby-2026-01-*.dump")) == ["nasby-2026-01-02_0300.dump", "nasby-2026-01-03_0300.dump"]
    assert (out / "nasby-before-the-move.dump").exists()
    assert (out / "nasby-2026-01-02_0300.env").exists() and (out / "nasby-2026-01-02_0300.settings.json").exists()
    assert not (out / "nasby-2026-01-01_0300.env").exists() and not (out / "nasby-2026-01-01_0300.settings.json").exists()


def test_a_half_made_backup_is_cleared_away(tmp_path):
    env = _env(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    for n in (".nasby-2026-01-05_0300.dump.part", ".nasby-2026-01-05_0300.env.part"):
        (out / n).write_text("half")
    _run(env)
    assert not list(out.glob(".*.part"))


def test_the_check_takes_the_newest_backup(tmp_path):
    env = _env(tmp_path, BACKUP_VERIFY_DAYS="0")
    st, out = tmp_path / "st", tmp_path / "out"
    st.mkdir()
    _backups(out, ("2026-01-06_0300", "2026-01-04_0300", "2026-01-05_0300"), ("dump",))
    for tool in ("createdb", "psql", "dropdb"):
        _stub(tmp_path, tool, "cat > /dev/null 2>&1; echo 0")
    _stub(tmp_path, "pg_restore", f'for last; do :; done; echo "$last" >> "{tmp_path}/restored"')
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))          # no backup is due
    (st / "verify-request").write_text("now")
    subprocess.run(["sh", SCRIPT], env=env, check=True, timeout=30)
    assert (tmp_path / "restored").read_text().split() == [str(out / "nasby-2026-01-06_0300.dump")]


def test_the_page_lists_the_newest_first_and_hands_out_the_one_asked_for(tmp_path, monkeypatch):
    reset_db()
    from nasby import backups
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path / "st"))
    monkeypatch.setattr(backups, "BACKUP_DIR", str(tmp_path / "out"))
    _backups(tmp_path / "out", ("2026-01-02_0300", "2026-01-03_0300", "2026-01-01_0300"))
    want = [f"nasby-2026-01-0{d}_0300.dump" for d in (3, 2, 1)]
    cl = client()
    assert [f["file"] for f in cl.get("/api/backups").json()["files"]] == want
    r = cl.post("/api/move/ticket", json={"password": TEST_PASSWORD, "file": want[1]})
    assert r.status_code == 200, r.text
    assert cl.get(r.json()["url"]).content == b"PGDMP"


def test_backups_api(tmp_path, monkeypatch):
    reset_db()
    from nasby import backups
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path / "st"))
    monkeypatch.setattr(backups, "BACKUP_DIR", str(tmp_path / "out"))
    cl = client()
    b = cl.get("/api/backups").json()
    assert b["online"] is False and b["files"] == []
    assert cl.post("/api/backups/run").status_code == 409                      # service not running
    (tmp_path / "st").mkdir(); (tmp_path / "out").mkdir()
    (tmp_path / "st" / "backup-alive").write_text(str(int(time.time())))
    (tmp_path / "out" / "nasby-2026-12-20_0300.dump").write_text("x" * 10)
    (tmp_path / "out" / "nasby-2026-12-20_0300.env").write_text("x")
    (tmp_path / "out" / "nasby-2026-12-20_0300.settings.json").write_text("{}")
    (tmp_path / "out" / "notes.txt").write_text("ignored")
    b = cl.get("/api/backups").json()
    assert b["online"] and b["files"] == [{"file": "nasby-2026-12-20_0300.dump", "day": "2026-12-20", "time": "03:00",
                                            "bytes": 10, "env": True, "settings": True}]
    assert cl.post("/api/backups/run").json() == {"ok": True}
    assert (tmp_path / "st" / "backup-request").exists()
    json.dump({"state": "running"}, open(tmp_path / "st" / "backup-status.json", "w"))
    assert cl.post("/api/backups/run").status_code == 409                      # one at a time


def test_sidebar_summary(tmp_path, monkeypatch):
    reset_db()
    from nasby import backups, db
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path / "st"))
    monkeypatch.setattr(backups, "BACKUP_DIR", str(tmp_path / "out"))
    cl = client()
    s = cl.get("/api/sidebar").json()
    assert s["disk"] is None and s["backup"]["state"] == "off" and s["ai_ok"] is True and s["version"]
    with db.connect() as c:
        db.set_state(c, "analytics_volume", json.dumps({"disk": {"total": 10_000, "used": 2_800, "free": 7_200}}))
        db.set_state(c, "ai_ok", "0")
    (tmp_path / "out").mkdir(); (tmp_path / "out" / "nasby-2026-12-20_0300.dump").write_text("x")
    s = cl.get("/api/sidebar").json()
    assert s["disk"] == {"used": 2800, "total": 10000} and s["ai_ok"] is False
    assert s["backup"] == {"state": "ok", "label": "Backed up", "day": "2026-12-20", "time": "03:00"}
    (tmp_path / "st").mkdir(); json.dump({"state": "failed"}, open(tmp_path / "st" / "backup-status.json", "w"))
    assert cl.get("/api/sidebar").json()["backup"]["state"] == "failed"
