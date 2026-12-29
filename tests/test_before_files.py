"""What an install made while Nasby was called OneNAS (up to 0.39.0) is found, read and looked after like what's made today:
backups, here and off-site, kept versions of documents, unfinished files, and a move that the update cut in two."""
import json
import os
import subprocess

import pytest
from conftest import TEST_PASSWORD, client, reset_db
from test_backups import SCRIPT, _env, _run
from test_fixes_t1 import _full, _known, _rows, _run as _sql, _scan, _write, cl  # noqa: F401 (cl is a fixture)
from test_moves_cut_short import _places, nas, other, stops  # noqa: F401 (two are fixtures)

# ---------------------------------------------------------------- backups
# The three newest by date are the new name's; by name alone every old one sorts after them
OLD = ("2026-01-01_0300", "2026-01-02_0300", "2026-01-05_0300")
NEW = ("2026-01-03_0300", "2026-01-04_0300", "2026-01-06_0300")
# and here the old name's are the newest, so that the date decides and no name does
OLD_LATE, NEW_EARLY = ("2026-01-04_0300", "2026-01-05_0300", "2026-01-06_0300"), ("2026-01-01_0300", "2026-01-02_0300", "2026-01-03_0300")


def _backups(out, old=OLD, new=NEW, exts=("dump", "env", "settings.json")):
    out.mkdir(exist_ok=True)
    for prefix, stamps in (("onenas", old), ("nasby", new)):
        for d in stamps:
            for ext in exts:
                (out / f"{prefix}-{d}.{ext}").write_text("PGDMP" if ext == "dump" else "x")


def _dumps(out):
    return sorted(p.name for p in out.glob("*.dump") if "2026-01" in p.name)


@pytest.mark.parametrize("old,new,keep", [
    (OLD, NEW, ["nasby-2026-01-04_0300.dump", "nasby-2026-01-06_0300.dump", "onenas-2026-01-05_0300.dump"]),
    (OLD_LATE, NEW_EARLY, ["onenas-2026-01-04_0300.dump", "onenas-2026-01-05_0300.dump", "onenas-2026-01-06_0300.dump"]),
], ids=["new-name-newest", "old-name-newest"])
def test_the_nas_keeps_the_newest_by_date_of_both_names(tmp_path, old, new, keep):
    out = tmp_path / "a folder with spaces"
    env = _env(tmp_path, BACKUP_KEEP="4")                  # the one made now, and the three newest there
    env["OUT"] = str(out)
    _backups(out, old, new)
    (out / "onenas-before-the-move.dump").write_text("x")     # somebody's own copy: not Nasby's to clear
    assert _run(env)["state"] == "done"
    assert _dumps(out) == keep
    assert (out / "onenas-before-the-move.dump").exists()
    for name in keep:
        assert (out / name.replace(".dump", ".env")).exists() and (out / name.replace(".dump", ".settings.json")).exists()
    assert not (out / "onenas-2026-01-02_0300.env").exists() and not (out / "nasby-2026-01-01_0300.settings.json").exists()


def test_two_backups_of_the_same_minute_are_two_backups(tmp_path):
    env = _env(tmp_path, BACKUP_KEEP="2")
    out = tmp_path / "out"
    _backups(out, ("2026-01-05_0300",), ("2026-01-05_0300",))
    assert _run(env)["state"] == "done"
    assert _dumps(out) == ["nasby-2026-01-05_0300.dump"]        # of the two, the new name's is the later one
    assert not (out / "onenas-2026-01-05_0300.env").exists()


def test_a_backup_has_the_new_name_and_whichever_settings_file_there_is(tmp_path):
    env = _env(tmp_path)
    st, out = tmp_path / "st", tmp_path / "out"
    st.mkdir()
    (st / "onenas-settings.json").write_text("old")
    name = _run(env)["file"]
    assert name.startswith("nasby-") and (out / name.replace(".dump", ".settings.json")).read_text() == "old"
    assert not list(out.glob("onenas-*"))
    (st / "nasby-settings.json").write_text("new")
    (st / "backup-request").write_text("now")
    name = _run(env)["file"]
    assert (out / name.replace(".dump", ".settings.json")).read_text() == "new"


def test_half_made_backups_of_both_names_are_cleared_away(tmp_path):
    env = _env(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    for n in (".onenas-2026-01-05_0300.dump.part", ".nasby-2026-01-05_0300.env.part"):
        (out / n).write_text("half")
    _run(env)
    assert not list(out.glob(".*.part"))


def _stub(tmp_path, name, does):
    p = tmp_path / "bin" / name
    p.write_text(f"#!/bin/sh\n{does}\n")
    p.chmod(0o755)


def test_the_check_takes_the_newest_by_date_and_clears_both_scratch_databases(tmp_path):
    env = _env(tmp_path, BACKUP_VERIFY_DAYS="0", PGDATABASE="onenas")
    st, out = tmp_path / "st", tmp_path / "out"
    st.mkdir()
    _backups(out, OLD_LATE, NEW_EARLY, ("dump",))
    for tool in ("createdb", "psql"):
        _stub(tmp_path, tool, "cat > /dev/null 2>&1; echo 0")
    _stub(tmp_path, "dropdb", f'for last; do :; done; echo "$last" >> "{tmp_path}/dropped"')
    _stub(tmp_path, "pg_restore", f'for last; do :; done; echo "$last" >> "{tmp_path}/restored"')
    (st / "backup-last-day").write_text(subprocess.run(["date", "+%F"], capture_output=True, text=True).stdout.strip())
    (st / "verify-request").write_text("now")
    subprocess.run(["sh", SCRIPT], env=env, check=True, timeout=30)
    assert (tmp_path / "restored").read_text().split() == [str(out / "onenas-2026-01-06_0300.dump")]
    dropped = (tmp_path / "dropped").read_text().split()
    assert {"nasby_restore_check", "onenas_restore_check"} <= set(dropped)         # also one a cut-short check left before the update
    assert set(dropped) == {"nasby_restore_check", "onenas_restore_check"}


@pytest.mark.parametrize("name", ["onenas-2026-01-05_0300.dump", "nasby-2026-01-05_0300.dump"])
def test_a_backup_of_either_name_can_be_restored(tmp_path, name):
    env = _env(tmp_path, BACKUP_VERIFY_DAYS="0", PGDATABASE="onenas")
    st, out = tmp_path / "st", tmp_path / "out"
    st.mkdir()
    out.mkdir()
    (out / name).write_text("PGDMP")
    for tool in ("createdb", "psql", "dropdb"):
        _stub(tmp_path, tool, "cat > /dev/null 2>&1; echo 0")
    _stub(tmp_path, "pg_restore", f'for last; do :; done; echo "$last" >> "{tmp_path}/restored"; exit 1')
    (st / "backup-last-day").write_text(subprocess.run(["date", "+%F"], capture_output=True, text=True).stdout.strip())
    (st / "restore-request").write_text(name)
    subprocess.run(["sh", SCRIPT], env=env, check=True, timeout=30)
    assert (tmp_path / "restored").read_text().split() == [str(out / name)]
    assert "didn't restore" in json.loads((st / "restore-status.json").read_text())["message"]


def test_the_pages_list_both_newest_first_and_hand_both_out(tmp_path, monkeypatch):
    from nasby import backups, offsite
    reset_db()
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path / "st"))
    for m in (backups, offsite):
        monkeypatch.setattr(m, "BACKUP_DIR", str(tmp_path / "out"))
    _backups(tmp_path / "out", (*OLD, "2026-01-06_0300"))
    want = ["nasby-2026-01-06_0300.dump", "onenas-2026-01-06_0300.dump", "onenas-2026-01-05_0300.dump",
            "nasby-2026-01-04_0300.dump", "nasby-2026-01-03_0300.dump", "onenas-2026-01-02_0300.dump", "onenas-2026-01-01_0300.dump"]
    t = client()
    files = t.get("/api/backups").json()["files"]
    assert [f["file"] for f in files] == want
    assert all(f["env"] and f["settings"] for f in files) and files[1]["day"] == "2026-01-06" and files[1]["time"] == "03:00"
    assert offsite.local_backups() == want
    for name in want[:2]:
        r = t.post("/api/move/ticket", json={"password": TEST_PASSWORD, "file": name})
        assert r.status_code == 200, r.text
        assert t.get(r.json()["url"]).content == b"PGDMP"


@pytest.mark.parametrize("old,new,left", [
    (OLD, NEW, {"onenas-2026-01-05_0300", "nasby-2026-01-04_0300", "nasby-2026-01-06_0300"}),
    (OLD_LATE, NEW_EARLY, {f"onenas-{d}" for d in OLD_LATE}),
], ids=["new-name-newest", "old-name-newest"])
def test_off_site_the_newest_by_date_of_both_names_stay(monkeypatch, old, new, left):
    from nasby import config, offsite
    there = {f"{p}-{d}.{ext}" for p, stamps in (("onenas", old), ("nasby", new)) for d in stamps for ext in ("dump", "env", "settings.json")}
    there.add("notes.txt")

    def rclone(args, timeout=0):
        if args[0] == "lsf":
            return "\n".join(sorted(there))
        there.discard(args[1].removeprefix("safe:"))
        return ""
    monkeypatch.setattr(offsite, "_rclone", rclone)
    monkeypatch.setattr(config, "OFFSITE_KEEP", 3)
    assert offsite.prune() == 3
    assert there == {f"{s}.{ext}" for s in left for ext in ("dump", "env", "settings.json")} | {"notes.txt"}


# ---------------------------------------------------------------- kept versions of documents
def _kept_old(root, body=b"as it was", ext=".txt", under=".onenas-versions"):
    """A copy that an older Nasby kept: its checksum, and where it is."""
    from nasby import extract
    p = os.path.join(root, "x")
    with open(p, "wb") as f:
        f.write(body)
    h = extract.file_hash(p, len(body))
    os.unlink(p)
    at = os.path.join(root, under, "objects", h[:2], h + ext)
    os.makedirs(os.path.dirname(at), exist_ok=True)
    with open(at, "wb") as f:
        f.write(body)
    return h, at


@pytest.fixture()
def root(tmp_path, monkeypatch):
    from nasby import before, config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(before, "_said", set())
    return str(tmp_path)


def test_the_versions_folder_is_renamed_and_its_copies_open(root):
    from nasby import before, versions
    h, _ = _kept_old(root)
    assert versions._kept(h, ".txt").startswith(os.path.join(root, ".onenas-versions"))       # before the rename
    assert before.rename_versions(root) is True
    assert os.listdir(root) == [".nasby-versions"]
    with open(versions._kept(h, ".txt"), "rb") as f:
        assert f.read() == b"as it was"
    assert before.rename_versions(root) is False                 # done already, or by the other process


def test_the_versions_folder_keeps_its_name_while_an_update_may_still_go_back(root, tmp_path, monkeypatch):
    from nasby import updates, versions
    state = tmp_path.parent / (tmp_path.name + "-state")
    state.mkdir()
    monkeypatch.setattr(updates, "STATE_DIR", str(state))
    _kept_old(root)
    said = state / "update-status.json"
    said.write_text('{"state": "running", "tag": "v0.40.0"}')
    assert versions.rename_folder() is False and os.listdir(root) == [".onenas-versions"]
    said.write_text('{"state": "done", "tag": "v0.40.0"}')
    assert versions.rename_folder() is True and os.listdir(root) == [".nasby-versions"]


def test_with_both_folders_nothing_is_overwritten_and_copies_of_both_open(root, caplog):
    from nasby import before, versions
    a, _ = _kept_old(root, b"old copy")
    b, _ = _kept_old(root, b"new copy", under=".nasby-versions")
    assert before.rename_versions(root) is False and before.rename_versions(root) is False
    assert len([r for r in caplog.records if ".onenas-versions" in r.getMessage()]) == 1         # said once
    for h, body in ((a, b"old copy"), (b, b"new copy")):
        with open(versions._kept(h, ".md"), "rb") as f:                        # renamed to another ending since, too
            assert f.read() == body
    _write("note.txt", b"the next one")
    from nasby import extract
    h = extract.file_hash(_full("note.txt"), 12)
    assert versions._save_object(_full("note.txt"), h, ".txt")
    assert versions._kept(h, ".txt").startswith(os.path.join(root, ".nasby-versions"))


def test_an_empty_new_folder_is_not_written_over(root):
    from nasby import before
    _kept_old(root)
    os.mkdir(os.path.join(root, ".nasby-versions"))
    assert before.rename_versions(root) is False
    assert sorted(os.listdir(root)) == [".nasby-versions", ".onenas-versions"]


def test_a_rename_that_is_refused_leaves_the_old_folder_in_use(root, monkeypatch, caplog):
    from nasby import before, extract, versions
    h, at = _kept_old(root)

    def no(*a):
        raise PermissionError(13, "Permission denied")
    with monkeypatch.context() as m:
        m.setattr(os, "rename", no)
        assert before.rename_versions(root) is False and before.rename_versions(root) is False
    assert len([r for r in caplog.records if ".onenas-versions" in r.getMessage()]) == 1
    assert versions._kept(h, ".txt") == at
    _write("note.txt", b"the next one")
    h2 = extract.file_hash(_full("note.txt"), 12)
    assert versions._save_object(_full("note.txt"), h2, ".txt")
    assert os.listdir(root).count(".nasby-versions") == 0       # one folder, so that it can still be renamed
    assert versions._kept(h2, ".txt").startswith(os.path.join(root, ".onenas-versions"))
    assert before.rename_versions(root) is True


@pytest.mark.parametrize("there", [False, True], ids=["missing", "empty"])
def test_with_the_drive_away_nothing_is_made(tmp_path, there):
    from nasby import before
    at = tmp_path / "main"
    if there:
        at.mkdir()
    assert before.rename_versions(str(at)) is False
    assert at.exists() is there and (not there or os.listdir(at) == [])


def test_old_copies_no_version_points_to_are_cleared_and_the_others_stay(cl):  # noqa: F811
    from nasby import db, versions
    from nasby import config
    kept, a = _kept_old(config.DATA_ROOT, b"wanted")
    _, b = _kept_old(config.DATA_ROOT, b"not wanted")
    new, c = _kept_old(config.DATA_ROOT, b"wanted too", under=".nasby-versions")
    _, d = _kept_old(config.DATA_ROOT, b"not wanted either", under=".nasby-versions")
    i = _known("T1/a.jpg")
    _sql("DELETE FROM file_versions")
    for h in (kept, new):
        _sql("INSERT INTO file_versions (item_id, hash, size, mtime) VALUES (%s, %s, 1, now())", i, h)
    for f in (b, d):
        os.utime(f)
    with db.connect() as conn:
        versions.collect(conn)
    assert [os.path.exists(p) for p in (a, b, c, d)] == [True, False, True, False]


def test_a_copy_that_could_not_be_put_back_goes_to_the_store(tmp_path):
    from nasby import versions
    store = tmp_path / "store"
    store.mkdir()
    half = tmp_path / ".nasby-restore-abcd1234"
    half.write_text("half")
    assert versions._set_aside(str(half), str(store)) == ""
    assert os.listdir(store) == [".tmp-restore-abcd1234"]        # collect() clears those


# ---------------------------------------------------------------- unfinished files
def test_a_scan_leaves_both_names_out_and_clears_the_unfinished_of_both(cl, monkeypatch):  # noqa: F811
    from nasby import db, files, scanner
    halves = ["T1/.onenas-upload-abcd1234", "T1/.nasby-upload-abcd1234", "T1/.onenas-mail-abcd1234", "T1/.nasby-edit-abcd1234"]
    for rel in (*halves, "T1/real.txt", ".onenas-versions/objects/ab/abc.txt", ".nasby-versions/objects/ab/abc.txt"):
        _write(rel)
    _scan()
    assert [r["path"] for r in _rows("SELECT path FROM items")] == ["T1/real.txt"]
    with db.connect() as c:
        assert scanner.unfinished(c) == sorted(halves)
    monkeypatch.setattr(files, "UNFINISHED_DAYS", 0)
    with db.connect() as c:
        assert files.clear_unfinished(c) == len(halves)
    assert not [r for r in halves if os.path.exists(_full(r))]
    assert os.path.exists(_full(".onenas-versions/objects/ab/abc.txt")) and os.path.exists(_full(".nasby-versions/objects/ab/abc.txt"))


@pytest.mark.parametrize("name", [".onenas-x", ".nasby-x"])
def test_nothing_new_gets_a_name_of_either_kind(cl, name):  # noqa: F811
    assert cl.post("/api/fs/folder", json={"parent": "T1", "name": name}).status_code == 400


def test_an_import_cut_off_before_the_update_is_cleared_away(tmp_path):
    from nasby import importer
    top = tmp_path / importer.INTO[0]
    for n in (".onenas-import", ".nasby-import", "mine.jpg"):
        top.mkdir(parents=True, exist_ok=True)
        (top / n).write_text("x")
    importer._clear(str(tmp_path))
    assert os.listdir(top) == ["mine.jpg"]


# ---------------------------------------------------------------- a move that the update cut in two
def _as_an_older_one_left_it():
    from nasby import config
    n = 0
    for d, dirs, names in os.walk(config.DATA_ROOT):
        for i, x in enumerate(dirs):
            if x.startswith(".nasby-moving-"):
                os.rename(os.path.join(d, x), os.path.join(d, x.replace(".nasby-", ".onenas-")))
                dirs[i] = x.replace(".nasby-", ".onenas-")
                n += 1
    return n


@pytest.mark.parametrize("at", ["_digest", "_give", "_take_away", "_record"])
def test_a_move_cut_short_before_the_update_is_settled(nas, other, at):  # noqa: F811
    from nasby import db, organize
    os.makedirs(_full("Disk2/To"))
    i = _known("From/a.jpg")
    body = open(_full("From/a.jpg"), "rb").read()
    stops(other, nas, at, f"cl.post('/api/fs/move', json={{'item_ids': [{i}], 'to': 'Disk2/To'}})")
    made = _as_an_older_one_left_it()
    assert made or at == "_record"
    with db.connect() as c:
        organize.recover(c)
    places, ours = _places()
    assert not ours and not _left_over() and _rows("SELECT * FROM moving") == []
    where = _rows("SELECT path FROM items WHERE id = %s", i)[0]["path"]
    assert where in places[body] and (len(places[body]) == 1 or at == "_take_away"), places[body]


def _left_over():
    from nasby import config
    return [x for _, dirs, names in os.walk(config.DATA_ROOT) for x in dirs + names if "-moving-" in x]


def test_a_folder_between_two_spellings_under_the_old_name_gets_its_new_one(cl):  # noqa: F811
    """Only the capitals were to change, and it stopped half way: the only copy has the hidden name."""
    from nasby import db, organize
    _write("T1/Box/a.txt", b"the only one")
    _scan()
    n = _rows("INSERT INTO moving (what, from_path, to_path) VALUES ('folder', 'T1/Box', 'T1/box') RETURNING id")[0]["id"]
    os.rename(_full("T1/Box"), _full(f"T1/.onenas-moving-{n}-name"))
    with db.connect() as c:
        organize.recover(c)
    assert os.listdir(_full("T1")) == ["box"] and open(_full("T1/box/a.txt"), "rb").read() == b"the only one"
    assert [r["path"] for r in _rows("SELECT path FROM items")] == ["T1/box/a.txt"]
    assert _rows("SELECT * FROM moving") == []
