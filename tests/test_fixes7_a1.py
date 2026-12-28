"""Moving in and restoring a backup, drives and volumes, the updater and drive health: faults found in 0.29.1."""
import errno
import io
import json
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from contextlib import suppress
from types import SimpleNamespace

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db  # noqa: F401
from test_drive_details import HDD, drives  # noqa: F401  (drives is a fixture: a hard drive and an SSD in the latest check, and the owner)
from test_fixes_s6b import _until
from test_fixes_x12 import FILMS, ONENAS, REFUSED, T7, _choose, _runs, box, nas, volumes  # noqa: F401  (the last three are fixtures)


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own, and a folder of its own for what Nasby and its services tell each other."""
    reset_db()
    t = client(addons=())
    from onenas import backups, config, storage
    (tmp_path / "nas").mkdir()
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "nas"))
    for m in (backups, storage):
        monkeypatch.setattr(m, "STATE_DIR", str(tmp_path / "state"))
    return t


def _write(rel, body=b"x"):
    from onenas import config
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    return full


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else []


def _scan():
    from onenas import db, scanner
    with db.connect() as c:
        scanner.scan(c)


def _tags():
    return {r["path"]: r["tags"] for r in _rows("SELECT path, tags FROM items")}


def _restored(*paths):
    """A backup has just been put in place (backup/backup.sh): it knows these files, each with a tag, and waits to hear that they're here."""
    from onenas import db
    with db.connect() as c:
        for p in paths:
            c.execute("INSERT INTO items (path, name, ext, size, status, tags) VALUES (%s, %s, %s, 1, 'done', '{mine}')", (p, os.path.basename(p), os.path.splitext(p)[1]))
        db.set_state(c, "move_waiting", "1")


# ---------------------------------------------------------------- after a restore: where a folder is now (movein.py)
# Folders that scans don't go into for anybody's files, each with what makes it one (appfiles.py, own.py)
NOT_LOOKED_INTO = {
    "ugos-pro": [],                                             # the NAS's own system, at the top of a drive
    "__MACOSX": [],
    "Python": ["Python/pyvenv.cfg"],
    "iPhone": ["iPhone/Manifest.db", "iPhone/Info.plist"],
    "Laptop/Library": [f"Laptop/Library/{d}/x" for d in ("Application Support", "Caches", "Preferences")],
    "Laptop/AppData/Photos": ["Laptop/AppData/Roaming/x"],
    "Laptop/.settings": [],
    "onenas": [],                                               # Nasby's own folder
    "onenas/state": [],
}


@pytest.mark.parametrize("place", sorted(NOT_LOOKED_INTO))
def test_a_folder_isnt_said_to_be_where_no_scan_goes(cl, tmp_path, monkeypatch, place):
    """After a restore, a folder of the old NAS's can be said to be another one here. The list to choose from had folders in it that
    scans never go into, as a program's or as Nasby's own, and one of those was taken at its word: the next scan forgot the files that
    were said to be there, with their tags."""
    if place.startswith("onenas"):                              # where the pages and the services find what they tell each other is what says so
        monkeypatch.setenv("STATE_DIR", str(tmp_path / "nas" / "onenas" / "state"))
        os.makedirs(tmp_path / "nas" / "onenas" / "state")
    old = [f"Photos/{n}.jpg" for n in range(3)]
    for f in (*NOT_LOOKED_INTO[place], *(f"{place}/{n}.jpg" for n in range(3)), "Letters/a.txt"):
        _write(f)
    _restored(*old)
    # the folders to choose from are the ones at the top: a laptop's backup is one that scans go into, for what's beside its programs' folders
    assert cl.get("/api/move").json()["here"] == ["Laptop", "Letters"][not place.startswith("Laptop/"):]
    for body in ({"from": "Photos", "to": place}, {"pairs": [{"from": "Photos", "to": place}]}):
        r = cl.post("/api/move/folder", json=body)
        assert r.status_code == 400 and f"Nasby doesn't look in {place}, so it would forget the files there, with their tags." in r.json()["detail"], r.text
    assert _tags() == dict.fromkeys(old, ["mine"])
    # in a folder that scans do go into, they're taken to be there, and stay what they were
    for n in range(3):
        _write(f"Pictures/{n}.jpg")
    assert cl.post("/api/move/folder", json={"from": "Photos", "to": "Pictures"}).status_code == 200
    assert cl.post("/api/move/ready", json={}).status_code == 200
    _scan()
    assert {p: t for p, t in _tags().items() if t} == {f"Pictures/{n}.jpg": ["mine"] for n in range(3)}


def test_an_apps_folder_is_where_the_files_are_that_scans_take_there(cl):
    """Of an app's folder on the NAS, scans take what people keep (photos, films, papers) and leave the rest to the app. Files of the
    second kind that were said to be in one now were forgotten by the next scan, with their tags."""
    from onenas import db
    for f in ("paperless/docker-compose.yml", *(f"paperless/{n}.csv" for n in range(3)), *(f"paperless/{n}.pdf" for n in range(3))):
        _write(f)
    _restored(*(f"Tables/{n}.csv" for n in range(3)), *(f"Papers/{n}.pdf" for n in range(3)))
    assert "paperless" in cl.get("/api/move").json()["here"]
    r = cl.post("/api/move/folder", json={"from": "Tables", "to": "paperless"})
    assert r.status_code == 400 and "would forget" in r.json()["detail"] and "paperless" in r.json()["detail"], r.text
    assert cl.post("/api/move/folder", json={"pairs": [{"from": "Papers", "to": "paperless"}, {"from": "Tables", "to": "paperless"}]}).status_code == 400
    assert _tags() == {**{f"Tables/{n}.csv": ["mine"] for n in range(3)}, **{f"Papers/{n}.pdf": ["mine"] for n in range(3)}}
    assert cl.post("/api/move/folder", json={"from": "Papers", "to": "paperless"}).status_code == 200
    # named in Settings as one to index all the same, it's a folder like any other
    assert cl.put("/api/settings", json={"app_files_keep": ["paperless"]}).status_code == 200
    assert cl.post("/api/move/folder", json={"from": "Tables", "to": "paperless"}).status_code == 200
    assert cl.post("/api/move/ready", json={}).status_code == 200
    _scan()
    assert {p: t for p, t in _tags().items() if t} == {**{f"paperless/{n}.csv": ["mine"] for n in range(3)}, **{f"paperless/{n}.pdf": ["mine"] for n in range(3)}}
    with db.connect() as c:
        assert not c.execute("SELECT 1 FROM items WHERE path LIKE 'Tables/%' OR path LIKE 'Papers/%'").fetchone()


def test_a_programs_folder_thats_indexed_all_the_same_can_have_another_name_here(cl):
    """Settings names the programs' folders that are indexed all the same, and what's named there follows the folder to its new name: so
    such a folder is still where its files can be said to be, and no other folder's."""
    for f in ("Python/pyvenv.cfg", *(f"Python/{n}.py" for n in range(3)), "Letters/a.txt"):
        _write(f)
    _restored(*(f"Code/{n}.py" for n in range(3)), *(f"Photos/{n}.jpg" for n in range(3)))
    assert cl.put("/api/settings", json={"app_files_keep": ["Code"]}).status_code == 200
    assert cl.get("/api/move").json()["here"] == ["Letters", "Python"]
    r = cl.post("/api/move/folder", json={"from": "Photos", "to": "Python"})
    assert r.status_code == 400 and "Nasby doesn't look in Python," in r.json()["detail"], r.text
    assert cl.post("/api/move/folder", json={"from": "Code", "to": "Python"}).status_code == 200
    assert cl.get("/api/settings").json()["values"]["app_files_keep"] == ["Python"]
    assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
    _scan()
    assert {p: t for p, t in _tags().items() if t} == {f"Python/{n}.py": ["mine"] for n in range(3)}


def test_where_programs_files_are_indexed_too_their_folders_are_where_files_can_be(cl):
    """It goes by what the scans of this NAS do: with "leave programs' own files out" turned off in Settings, they go into those folders."""
    for f in ("Python/pyvenv.cfg", *(f"Python/{n}.jpg" for n in range(3))):
        _write(f)
    _restored(*(f"Photos/{n}.jpg" for n in range(3)))
    assert cl.put("/api/settings", json={"app_files": False}).status_code == 200
    assert "Python" in cl.get("/api/move").json()["here"]
    assert cl.post("/api/move/folder", json={"from": "Photos", "to": "Python"}).status_code == 200
    assert cl.post("/api/move/ready", json={}).status_code == 200
    _scan()
    assert {p: t for p, t in _tags().items() if t} == {f"Python/{n}.jpg": ["mine"] for n in range(3)}


def test_a_folder_like_any_other_isnt_taken_for_a_programs_for_the_files_no_folder_keeps(cl):
    """Half-finished downloads and databases' dumps are left out of the index wherever they lie. A backup from before Nasby did
    that knows them, and a folder with mostly such files couldn't be said to be anywhere on this NAS: "Nasby takes Old dumps for a
    program's folder", of a folder like any other, with the advice to put them in another one, which got the same answer."""
    for f in (*(f"Old dumps/{n}.dump" for n in range(3)), "Old dumps/readme.txt", "Old dumps/.cache/x.txt",
              "paperless/docker-compose.yml", *(f"paperless/{n}.dump" for n in range(3)), "paperless/readme.txt"):
        _write(f)
    old = [*(f"Dumps/{n}.dump" for n in range(3)), "Dumps/readme.txt", "Dumps/.cache/x.txt"]
    _restored(*old)
    # in an app's folder it still goes by the one file that another folder would keep, and this one doesn't
    r = cl.post("/api/move/folder", json={"from": "Dumps", "to": "paperless"})
    assert r.status_code == 400 and "Nasby takes paperless for a program's folder" in r.json()["detail"], r.text
    assert _tags() == dict.fromkeys(old, ["mine"])
    r = cl.post("/api/move/folder", json={"from": "Dumps", "to": "Old dumps"})
    assert r.status_code == 200, r.text
    assert cl.post("/api/move/ready", json={}).status_code == 200
    _scan()
    assert {p: t for p, t in _tags().items() if t} == {"Old dumps/readme.txt": ["mine"]}


# ---------------------------------------------------------------- a restore that can't be finished (movein.py)
class _Enough(BaseException):
    """Ends a loop that goes on for ever, as it should."""


def test_a_restore_that_cant_be_finished_doesnt_fill_the_log(monkeypatch, caplog):
    """A backup that's in place and can't be brought up to this version is tried again every four seconds, for as long as that
    takes. Each try wrote the same line to the log: 900 in an hour, and within a week they had pushed out all the rest."""
    from onenas import movein
    HOUR = 3600
    clock, tries = [0], []
    # three hours of one reason, a minute of another, an hour in which it works, and the first one again
    whys = lambda t: "division by zero" if t < 3 * HOUR else "no such table" if t < 3 * HOUR + 60 else None if t < 4 * HOUR + 60 else "division by zero"

    def finish():
        tries.append(clock[0])
        if why := whys(clock[0]):
            raise RuntimeError(why)

    def sleep(seconds):
        clock[0] += seconds
        if clock[0] >= 4 * HOUR + 120:
            raise _Enough
    monkeypatch.setattr(movein, "_finish", finish)
    monkeypatch.setattr(movein, "time", SimpleNamespace(**{**vars(time), "sleep": sleep, "monotonic": lambda: float(clock[0])}))
    monkeypatch.setattr(movein, "threading", SimpleNamespace(**{**vars(threading), "Thread": lambda target, **how: SimpleNamespace(start=target)}))
    with caplog.at_level(logging.WARNING, logger="onenas.movein"), pytest.raises(_Enough):
        movein.start()
    said = [r.getMessage() for r in caplog.records if r.name == "onenas.movein"]
    assert tries == list(range(0, 4 * HOUR + 120, 4))               # tried every four seconds, all the time
    # the first time and once an hour; when the reason is another one; and when it has worked in between
    assert said == ["finishing the restore: division by zero"] * 3 + ["finishing the restore: no such table", "finishing the restore: division by zero"]


# ---------------------------------------------------------------- a restore that's asked for while the disk is full (movein.py)
class _Full(io.FileIO):
    """A file on a disk with no room left: it's there, and nothing gets into it."""
    def write(self, data):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


@pytest.fixture()
def said(cl, tmp_path):
    """The folder in which the pages and the backup service tell each other things. The service is there."""
    (tmp_path / "state" / "backup-alive").write_text(str(int(time.time())))
    return tmp_path / "state"


def _quiet(cl):
    """As a browser: what goes wrong in Nasby is an answer, whatever there is in it."""
    from fastapi.testclient import TestClient
    from onenas import api
    return TestClient(api.app, raise_server_exceptions=False, cookies=cl.cookies)


def _names(folder):
    return sorted(f.name for f in folder.iterdir())


FAILED = {"state": "failed", "message": "The backup file isn't there.", "items": 0, "at": "2026-12-01T03:00:00Z"}
UNDO = {"file": "undo", "password": TEST_PASSWORD}


@pytest.mark.parametrize("before", [None, FAILED], ids=["the first one", "after one that failed"])
@pytest.mark.parametrize("full", [("restore-status", "restore-request"), ("restore-status",), ("restore-request",)], ids=["for neither file", "for the status", "for the request"])
def test_a_restore_asked_for_on_a_full_disk_says_so_and_can_be_asked_for_again(cl, said, monkeypatch, full, before):
    """It takes two small files, the status and the request. Without room for them the answer was "Internal Server Error". Worse with
    room for the first alone: the page said "Waiting for the backup service" for good, and each new try was refused, as a
    restore was running already."""
    from onenas import movein
    if before:
        (said / "restore-status.json").write_text(json.dumps(before))
    there = _names(said)

    def opened(path, mode="r", *a, **k):
        return io.TextIOWrapper(io.BufferedWriter(_Full(path, mode))) if "w" in mode and os.path.basename(path).startswith(full) else open(path, mode, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(movein, "open", opened, raising=False)
        r = _quiet(cl).post("/api/move/restore", json=UNDO)
    assert r.status_code == 507 and "is full" in r.json()["detail"], (r.status_code, r.text)
    # none was asked for, so none is said to be running, and nothing of the writing is left lying there
    assert cl.get("/api/move").json()["status"] == before and _names(said) == there
    r = _quiet(cl).post("/api/move/restore", json=UNDO)                       # somebody has made room
    assert (r.status_code, r.json()) == (200, {"ok": True}), r.text
    assert cl.get("/api/move").json()["status"]["state"] == "running" and (said / "restore-request").read_text() == "undo"


@pytest.mark.parametrize("before", [None, FAILED, {**FAILED, "state": "swapped", "message": "Restored"}], ids=["the first one", "after one that failed", "after one that's in place"])
def test_a_restore_that_couldnt_be_asked_for_after_all_isnt_said_to_be_running(cl, said, monkeypatch, before):
    """The request is put there last, when the status says that a restore is on its way. When that can't be done, what was said is
    taken back, to the word: a backup that's in place and can't be brought up to this version is only tried again for as long
    as the status says that it's in place."""
    from onenas import db
    if before:
        (said / "restore-status.json").write_text(json.dumps(before))
    there, real = _names(said), os.replace

    def refused(src, dst, **k):
        if os.path.basename(dst) == "restore-request":
            raise OSError(errno.EROFS, os.strerror(errno.EROFS))
        return real(src, dst, **k)
    monkeypatch.setattr(db, "init", lambda: 1 / 0)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", refused)
        r = _quiet(cl).post("/api/move/restore", json=UNDO)
    assert r.status_code == 500 and "Read-only file system" in r.json()["detail"], (r.status_code, r.text)
    assert cl.get("/api/move").json()["status"] == before and _names(said) == there
    assert _quiet(cl).post("/api/move/restore", json=UNDO).json() == {"ok": True}


@pytest.mark.parametrize("what", ["the folder it goes into", "the file", "what's in it"])
def test_a_backup_file_that_doesnt_fit_on_the_disk_says_so(cl, said, monkeypatch, what):
    """How much room there is is looked at when it begins to come. A disk that was full to the last, that filled up on the way, or
    that lets Nasby have no more, was "Internal Server Error" as well."""
    from onenas import movein
    real = os.makedirs
    for code, status, words in ((errno.ENOSPC, 413, "There isn't enough free space on this NAS for that file"),
                                (errno.EDQUOT, 413, "There isn't enough free space on this NAS for that file"),
                                (errno.EACCES, 500, "Nasby couldn't write that file into its own folder on the NAS (Permission denied).")):
        def no(*a, _code=code, **k):
            raise OSError(_code, os.strerror(_code))
        with monkeypatch.context() as m:
            if what == "the folder it goes into":
                m.setattr(os, "makedirs", lambda path, *a, **k: no() if str(path).startswith(str(said)) else real(path, *a, **k))
            elif what == "the file":
                m.setattr(movein.tempfile, "mkstemp", no)
            else:
                m.setattr(os, "fdopen", lambda fd, mode: io.BufferedWriter(type("Refuses", (io.FileIO,), {"write": no})(fd, mode)))
            r = _quiet(cl).put("/api/move/upload", content=b"PGDMP all of it")
        assert r.status_code == status and r.json() == {"detail": words}, (r.status_code, r.text)
        assert not (said / "restore").exists() or not _names(said / "restore")
    assert cl.put("/api/move/upload", content=b"PGDMP all of it").json() == {"ok": True, "bytes": 15}


# ---------------------------------------------------------------- a volume of the old NAS's that is a folder on this one (storage.py)
X15 = {"path": "/volumeUSB1/usbshare", "name": "X15Disk", "uuid": "AAAA-1111"}
STICK = {"path": "/volumeUSB2/usbshare", "name": "Stick", "uuid": "BBBB-2222"}


def _volumes(*drives):
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps(list(drives)))


def _on_the_list():
    from onenas import db, storage
    with db.connect() as c:
        return [d["name"] for d in storage.configured(c)], storage.removed(c)


@pytest.mark.parametrize("when", ["before the files are said to be here", "after it"])
def test_a_volume_thats_a_folder_on_this_nas_keeps_its_tags_when_its_taken_off_the_list(cl, monkeypatch, when):
    """The old NAS had a second volume, and on the new one its files were copied into a folder of that name, as the page says. Until
    they're said to be here, and after it when fewer than half were there by then, it's a volume that isn't connected, and the one
    thing to do about that in Drives & folders is to untick it: Nasby forgot every file in it at once, with its tags."""
    from onenas import storage
    monkeypatch.setattr(storage, "SCAN_WAIT", 0)                # no health service here to say which disks there are
    old = ["X15Disk/Film/a.mkv", "X15Disk/Photos/b.jpg", "X15Disk/Photos/c.jpg"]
    _write(old[0])
    _restored(*old, "Stick/d.jpg", "Other/e.jpg")
    _volumes(X15, STICK, {"path": "/volume3", "name": "Other"})
    os.mkdir(os.path.dirname(_write("Other/somebody's own.txt")) + "/../Stick")
    if when == "after it":                                      # one file in three is there: it stays a volume, as one that's only unplugged does
        assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
        assert _on_the_list() == (["X15Disk", "Stick", "Other"], [])
    for f in old[1:]:
        _write(f)
    st = cl.get("/api/storage").json()
    assert [d["name"] for d in st["drives"]] == ["X15Disk", "Stick", "Other"]
    # Stick is only unplugged: it stays ticked. Other's files aren't in the folder of its name, which has something else in it
    assert cl.post("/api/storage/drives", json={"drives": [{"path": STICK["path"], "name": "Stick"}]}).status_code == 200
    assert _tags() == {**dict.fromkeys(old, ["mine"]), "Stick/d.jpg": ["mine"]}
    assert _on_the_list() == (["Stick"], ["Other"])
    # and the page said so, with what to do, and didn't ask whether its files are to be forgotten (storage.ts)
    with open(os.path.join(ROOT, "app", "web", "src", "storage.ts"), encoding="utf-8") as f:
        page = f.read()
    assert st["in_main"] == ["X15Disk"] and "Nasby goes on with that folder, and forgets nothing." in page and ".filter(n => !folders.includes(n))" in page
    _write("X15Disk/Photos/new.jpg")
    if when != "after it":
        assert cl.post("/api/move/ready", json={"anyway": True}).status_code == 200
    _scan()
    assert _tags() == {**dict.fromkeys(old, ["mine"]), "Stick/d.jpg": ["mine"], "X15Disk/Photos/new.jpg": []}


# ---------------------------------------------------------------- after a restore: the volumes this NAS runs with (storage.py)
HERE = {"path": "/volume2", "name": "X15Disk"}
THERE = {"path": "/volumeUSB1/usbshare", "name": "Stick", "uuid": "BBBB-2222"}


class _Nas:
    """A NAS with its main folder on /volume1 and a second volume, /volume2, as its health service tells it (health/health.sh),
    and an updater that starts Nasby with the volumes it's asked for (updater/updater.sh, drives_apply). What's on a volume is in
    its folder for as long as Nasby runs with it."""

    def __init__(self, tmp_path, monkeypatch):
        from onenas import storage
        self.state, self.disks, self.mounted, real = tmp_path / "state", tmp_path / "disks", {}, os.path.ismount
        monkeypatch.setenv("NAS_ROOT", "/volume1/data")
        monkeypatch.setattr(storage, "SCAN_WAIT", 0)
        monkeypatch.setattr(os.path, "ismount", lambda p: str(p) in self.mounted or real(p))
        (self.state / "storage").mkdir()
        self.disks.mkdir()
        (self.state / "storage" / "checked").write_text("2026-12-27T09:00:00Z")
        (self.state / "storage" / "mountinfo").write_text("22 1 179:1 / / rw - ext4 /dev/mmcblk0p1 rw\n30 22 8:1 / /volume1 rw - ext4 /dev/sda1 rw\n"
                                                          "31 22 8:17 / /volume2 rw - ext4 /dev/sdb1 rw\n")
        (self.state / "storage" / "lsblk.json").write_text('{"blockdevices": []}')
        (self.state / "updater-alive").write_text("")

    def applies(self):
        """The updater's turn. Gives back whether it was asked for a list, and Nasby has started again with that."""
        from onenas import config
        if not (self.state / "drives-request").exists():
            return False
        (self.state / "drives-request").unlink()
        asked = json.loads((self.state / "drives.json").read_text())
        of = lambda service: [{"type": "bind", "source": d["path"], "target": "/data/" + d["name"], "read_only": service == "worker"} for d in asked["drives"]]
        (self.state / "drives.compose.yml").write_text(json.dumps({"services": {s: {"volumes": of(s)} for s in ("web", "worker", "intake")}}))
        now = {os.path.join(config.DATA_ROOT, d["name"]): d["path"] for d in asked["drives"]}
        disk = lambda path: self.disks / path.strip("/").replace("/", " ")
        for top, path in self.mounted.items():                  # the folder it was mounted on is what's left
            if now.get(top) != path:
                shutil.move(top, disk(path))
                os.mkdir(top)
        for top, path in now.items():
            if self.mounted.get(top) != path and disk(path).exists():
                os.rmdir(top)
                shutil.move(disk(path), top)
        self.mounted = now
        (self.state / "drives-applied").write_text(asked["digest"])
        return True

    def restored(self, *volumes):
        """A backup that was made on a NAS with these volumes on its list has just changed places with what was here (backup/backup.sh)."""
        from onenas import movein
        _volumes(*volumes)
        (self.state / "restore-status.json").write_text(json.dumps({"state": "swapped", "message": "Restored", "items": 1}))
        movein._finish()
        assert movein.status()["state"] == "done"


def _deleted():
    return [r["path"] for r in _rows("SELECT path FROM file_events WHERE kind = 'deleted' ORDER BY path")]


def _page(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _its_own_volume(cl, nas):
    """The owner has added /volume2 as X15Disk on this NAS, and Nasby runs with it: a film and a photo are on it."""
    assert cl.post("/api/storage/drives", json={"drives": [HERE]}).status_code == 200 and nas.applies()
    _write("X15Disk/Film/a.mkv")
    _write("X15Disk/Photos/b.jpg")
    _write("Letters/a.txt")


HOLIDAY = {"X15Disk/Film/a.mkv": ["holiday"], "X15Disk/Photos/b.jpg": ["holiday"], "Letters/a.txt": ["mine"]}


def test_after_a_restore_the_volumes_this_nas_runs_with_stay_on_the_list(cl, tmp_path, monkeypatch):
    """A backup brings the list of volumes of the NAS it was made on. A volume that this NAS runs with wasn't on that one: Drives &
    folders said "Applying your choice of drives" for good, with the advice to press the button, which sent the backup's list.
    Nasby started again without the volume, and the files a scan had read in on it counted as deleted, with their tags gone."""
    nas = _Nas(tmp_path, monkeypatch)
    _its_own_volume(cl, nas)
    _restored("Letters/a.txt")
    nas.restored()                                              # the other NAS had no volume besides its main folder
    st = cl.get("/api/storage").json()
    assert st["drives"] == [HERE] and (st["pending"], st["restored"], st["offline"]) == (False, False, [])
    assert cl.post("/api/move/ready", json={}).status_code == 200
    _scan()
    _rows("UPDATE items SET tags = '{holiday}', status = 'done' WHERE path LIKE 'X15Disk/%%'")
    # the button sends the list as the page has it
    assert cl.post("/api/storage/drives", json={"drives": cl.get("/api/storage").json()["drives"]}).status_code == 200 and nas.applies()
    _scan()
    assert _tags() == HOLIDAY and _deleted() == [] and cl.get("/api/storage").json()["pending"] is False


def test_a_list_of_volumes_out_of_a_backup_isnt_said_to_be_applied(cl, tmp_path, monkeypatch):
    """With a volume on it that only the other NAS had, the list isn't the one Nasby runs with here, and nothing is applying
    it: the page says where it's from and what to do, and doesn't wait for a restart. A choice that is sent is applied as ever."""
    nas = _Nas(tmp_path, monkeypatch)
    _its_own_volume(cl, nas)
    _restored("Letters/a.txt", "Stick/d.jpg")
    nas.restored(THERE)
    st = cl.get("/api/storage").json()
    assert st["drives"] == [{"path": THERE["path"], "name": "Stick"}, HERE]
    assert (st["pending"], st["restored"], st["error"], st["offline"]) == (True, True, None, ["Stick"])
    page = _page("storage.ts")
    assert "This list of volumes came with what you restored" in page and "S.stor?.pending && !S.stor.restored &&" in page
    assert not nas.applies()                                    # nobody has asked the updater for it
    assert cl.post("/api/storage/drives", json={"drives": st["drives"]}).status_code == 200
    st = cl.get("/api/storage").json()
    assert (st["pending"], st["restored"]) == (True, False) and nas.applies()
    st = cl.get("/api/storage").json()
    assert (st["pending"], st["restored"], st["offline"]) == (False, False, ["Stick"]) and _tags() == {"Letters/a.txt": ["mine"], "Stick/d.jpg": ["mine"]}


def test_a_volume_of_the_same_name_in_the_backup_is_the_one_thats_mounted_here(cl, tmp_path, monkeypatch):
    """The backup knows files on X15Disk, which was at another place on the NAS it was made on. Here a volume is mounted by that
    name: it's the one the list means, and the files on it keep what Nasby knows about them."""
    nas = _Nas(tmp_path, monkeypatch)
    _its_own_volume(cl, nas)
    _restored("Letters/a.txt", "X15Disk/Film/a.mkv", "X15Disk/Photos/b.jpg")
    nas.restored({"path": "/volumeUSB1/usbshare", "name": "X15Disk"}, {"path": "/volume2", "name": "Films"})
    # (Films is where this NAS has X15Disk: which of the two names that volume is to have is for whoever chooses)
    assert cl.get("/api/storage").json()["drives"] == [{"path": "/volumeUSB1/usbshare", "name": "X15Disk"}, {"path": "/volume2", "name": "Films"}]
    nas.restored({"path": "/volumeUSB1/usbshare", "name": "X15Disk"})
    st = cl.get("/api/storage").json()
    assert st["drives"] == [HERE] and (st["pending"], st["restored"]) == (False, False)
    assert cl.post("/api/move/ready", json={}).status_code == 200
    _scan()
    assert _tags() == dict.fromkeys(["Letters/a.txt", "X15Disk/Film/a.mkv", "X15Disk/Photos/b.jpg"], ["mine"]) and _deleted() == []


def test_a_volume_that_onenas_runs_with_and_isnt_on_its_list_isnt_taken_away_unasked(cl, tmp_path, monkeypatch):
    """A NAS where a backup was put in place by an earlier version: the list is without the volume that Nasby runs with, a scan
    has read that one's files in, and the page shows it unticked. Sent as it is, the list took it away. And ticked again under
    the name it's mounted by, it was refused: "The main folder already has a folder called “X15Disk”"."""
    nas = _Nas(tmp_path, monkeypatch)
    _its_own_volume(cl, nas)
    _restored("Letters/a.txt")
    _volumes()
    _scan()
    _rows("UPDATE items SET tags = '{holiday}', status = 'done' WHERE path LIKE 'X15Disk/%%'")
    st = cl.get("/api/storage").json()
    # the name that the page puts into its box is the one it's mounted by
    assert [(v["indexed"], v["name"]) for v in st["volumes"] if v["path"] == "/volume2"] == [("no", "X15Disk")] and st["drives"] == []
    assert cl.post("/api/storage/drives", json={"drives": []}).status_code == 200 and nas.applies()
    _scan()
    assert _tags() == HOLIDAY and _deleted() == [] and cl.get("/api/storage").json()["drives"] == [HERE]
    # ticked by hand
    _volumes()
    assert cl.post("/api/storage/drives", json={"drives": [HERE]}).status_code == 200 and nas.applies()
    _scan()
    assert _tags() == HOLIDAY and _deleted() == []
    # one that Nasby knows no files on goes when it's left off: nothing is lost with it
    _volumes()
    _rows("DELETE FROM items WHERE path LIKE 'X15Disk/%%'")
    assert cl.post("/api/storage/drives", json={"drives": []}).status_code == 200 and nas.applies()
    assert cl.get("/api/storage").json()["drives"] == [] and sorted(os.listdir(nas.disks / "volume2")) == ["Film", "Photos"]


# ---------------------------------------------------------------- a volume whose folder gets another name (storage.py)
def test_whats_left_out_on_a_volume_is_left_out_under_its_folders_new_name(cl, tmp_path, monkeypatch):
    """Folders to leave out, and app folders to index anyway, are written down in Settings by their paths. When a volume's
    folder got another name in Drives & folders they kept the old one: what was left out on it was read in under the new name,
    for everybody to find."""
    from onenas import config
    nas = _Nas(tmp_path, monkeypatch)
    _its_own_volume(cl, nas)
    for f in ("X15Disk/Private/diary.txt", "X15Disk/Python/pyvenv.cfg", "X15Disk/Python/notes.txt", "Private/mine.txt"):
        _write(f)
    left_out, anyway = ["Private", "X15Disk/Private", "Films"], ["X15Disk/Python"]
    assert cl.put("/api/settings", json={"exclude_folders": left_out, "app_files_keep": anyway}).status_code == 200
    _scan()
    on_it = {"Film/a.mkv", "Photos/b.jpg", "Python/notes.txt", "Python/pyvenv.cfg"}
    assert set(_tags()) == {"Letters/a.txt", *(f"X15Disk/{f}" for f in on_it)}
    assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Disk 2"}]}).status_code == 200
    # by both names from now on: the volume is there by the old one until Nasby has started again. Each once, and the rest as it was
    assert config.EXCLUDE_FOLDERS == [*left_out, "Disk 2/Private"] and config.APP_FILES_KEEP == [*anyway, "Disk 2/Python"]
    assert cl.get("/api/storage").json()["exclude_folders"] == [*left_out, "Disk 2/Private"]
    assert nas.applies()
    _scan()
    assert set(_tags()) == {"Letters/a.txt", *(f"Disk 2/{f}" for f in on_it)}
    # the name it had is one that's left out as a whole: so is the volume then, as it was said of that name
    assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Films"}]}).status_code == 200 and nas.applies()
    assert config.EXCLUDE_FOLDERS == [*left_out, "Disk 2/Private", "Films/Private"] and config.APP_FILES_KEEP == [*anyway, "Disk 2/Python", "Films/Python"]


# ---------------------------------------------------------------- the health service's look at the storage (health/health.sh)
def _program(folder, name, does):
    """Something that stands in for a program of that name, for a script that's run with this folder first in its PATH."""
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\n{does}\n")
    (folder / name).chmod(0o755)


def test_a_share_that_doesnt_answer_doesnt_keep_the_health_service_waiting(tmp_path):
    """How full a place is, is asked of the place itself. A share on another computer that had stopped answering kept the health
    service waiting at that question for good: Drives & folders went stale, no drive was read any more, and no self-test started."""
    st, bin_ = tmp_path / "st", tmp_path / "bin"
    st.mkdir()
    (tmp_path / "mountinfo").write_text("30 22 8:1 / /volume1 rw - ext4 /dev/sda1 rw\n41 22 0:55 / /mnt/films rw - nfs4 192.168.1.5:/export/films rw\n"
                                        "42 22 0:56 / /mnt/music rw - nfs4 192.168.1.6:/export/music rw\n43 22 8:17 / /volume2 rw - ext4 /dev/sdb1 rw\n")
    real = shutil.which("cat")
    _program(bin_, "cat", f'[ "$1" = /proc/1/mountinfo ] && exec {real} "{tmp_path}/mountinfo"; exec {real} "$@"')
    # the computer with the films is off: whoever asks about that share waits (ten minutes, here). The others say how much room there is
    _program(bin_, "stat", 'for mp; do :; done; [ "$mp" = /proc/1/root/mnt/films ] && exec sleep 600; echo "4096 1000 ${#mp}"')
    for name in ("lsblk", "nsenter", "smartctl"):
        _program(bin_, name, "exit 1")
    p = subprocess.Popen(["sh", os.path.join(ROOT, "health", "health.sh")], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "ST": str(st), "ONCE": "1", "DRIVE_HEALTH": "off"})
    try:
        p.wait(40)
    except subprocess.TimeoutExpired:
        pytest.fail("the health service is still waiting for the share that doesn't answer")
    finally:
        with suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    usage = dict(ln.split("\t") for ln in (st / "storage" / "usage").read_text().splitlines())
    assert usage == {mp: f"4096 1000 {len('/proc/1/root' + mp)}" for mp in ("/volume1", "/mnt/music", "/volume2")}


# ---------------------------------------------------------------- the updater: a choice of volumes that's cut short (updater/updater.sh)
# Docker takes its time to start Nasby, for as long as $HOME/slow is there
SLOW = 'case "$*" in "compose up "*) while [ -f "$HOME/slow" ]; do sleep 0.1; done ;; esac\n'


def _turned_off(box):
    """The updater runs as it does on a NAS. While Docker is starting Nasby with the list that was asked for, the NAS is turned off."""
    (box.at / "slow").write_text("")
    box.asked()
    p = box.runs()
    try:
        _until(lambda: any(x.startswith("compose up ") for x in box.asked()))
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        (box.at / "slow").unlink()


def _applying(cl):
    """What Drives & folders says of the choice: whether it's still to be applied, and what went wrong."""
    st = cl.get("/api/storage").json()
    return st["pending"], st["error"]


def test_a_choice_of_volumes_thats_cut_short_is_taken_up_again(volumes, nas):
    """The updater took the request away before it began. When the NAS was turned off in those seconds, or the updater itself was
    started again, nothing was left to say that there had been one: the page said "Applying your choice of drives" until
    somebody pressed the button once more."""
    volumes.docker(SLOW + ONENAS)
    assert _choose(nas, (FILMS, "Films")).status_code == 200                # T7 is taken off the list
    _turned_off(volumes)
    assert _runs(volumes) == ["v1", T7, FILMS] and _applying(nas) == (True, None)
    volumes.turn()                                                          # the NAS is on again
    assert _runs(volumes) == ["v1", FILMS] and _applying(nas) == (False, None)
    assert [x for x in volumes.asked() if x.startswith("compose up ")] == ["compose up -d --no-deps web worker intake"]
    volumes.turn()                                                          # and that was it
    assert not [x for x in volumes.asked() if x.startswith("compose up ")] and _runs(volumes) == ["v1", FILMS]


def test_a_choice_of_volumes_that_takes_the_nas_down_isnt_tried_for_ever(volumes, nas):
    """Cut short a second time, it's left at that, and the page says what happened: the button asks once more."""
    volumes.docker(SLOW + ONENAS)
    assert _choose(nas, (FILMS, "Films")).status_code == 200
    _turned_off(volumes)
    _turned_off(volumes)
    volumes.turn()
    assert not [x for x in volumes.asked() if x.startswith("compose up ")] and _runs(volumes) == ["v1", T7, FILMS]
    pending, error = _applying(nas)
    assert pending and error == "Applying the choice of volumes was interrupted twice: the NAS or the updater restarted in the middle of it."
    assert _choose(nas, (FILMS, "Films")).status_code == 200
    volumes.turn()
    assert _runs(volumes) == ["v1", FILMS] and _applying(nas) == (False, None)


def test_a_choice_made_while_the_one_before_is_applied_has_its_turn(volumes, nas):
    """The request for it comes while Docker is starting Nasby with the list before: it mustn't go when that one is through.
    Nor is the one that was cut short taken up again when another has been asked for since."""
    volumes.docker(SLOW + ONENAS)
    (volumes.at / "slow").write_text("")
    assert _choose(nas, (FILMS, "Films")).status_code == 200
    p = volumes.runs()
    try:
        _until(lambda: any(x.startswith("compose up ") for x in volumes.asked()))
        assert _choose(nas, (T7, "T7")).status_code == 200                  # the other way round after all
        (volumes.at / "slow").unlink()
        _until(lambda: _runs(volumes) == ["v1", T7] and _applying(nas) == (False, None))
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    assert _choose(nas, (FILMS, "Films")).status_code == 200
    _turned_off(volumes)
    assert _choose(nas, (T7, "T7"), (FILMS, "Films")).status_code == 200
    volumes.turn()
    assert _runs(volumes) == ["v1", T7, FILMS] and _applying(nas) == (False, None)
    assert [x for x in volumes.asked() if x.startswith("compose up ")] == ["compose up -d --no-deps web worker intake"]


def test_what_the_try_before_went_wrong_with_isnt_said_of_the_next_one(volumes, nas):
    """Docker refused the list, the page says why, and its button asks once more. From the moment the updater takes that
    request up, what went wrong the last time is gone: with those words still there and no request beside them, the page
    would take them for this try's, and stop waiting for it."""
    assert _choose(nas, (T7, "T7"), (FILMS, "Films")).status_code == 200
    volumes.turn(DEAD=f'"{T7}"', SAYS=REFUSED)
    assert _applying(nas) == (True, REFUSED) and _runs(volumes) == ["v1", FILMS]
    volumes.asked()
    volumes.turn()                                                          # refused is through as well: it isn't tried again by itself
    assert not [x for x in volumes.asked() if x.startswith("compose up ")] and _applying(nas) == (True, REFUSED)
    # as it sets the request aside: are they still there?
    (volumes.at / "bin" / "mv").write_text('#!/bin/sh\ncase "$1" in */drives-request) touch "$HOME/set-aside"; [ ! -f "$ST/drives-error" ] || touch "$HOME/still-said" ;; esac\n'
                                           'exec /bin/mv "$@"\n')
    (volumes.at / "bin" / "mv").chmod(0o755)
    assert _choose(nas, (T7, "T7"), (FILMS, "Films")).status_code == 200
    volumes.turn()
    assert (volumes.at / "set-aside").exists() and not (volumes.at / "still-said").exists()
    assert _runs(volumes) == ["v1", T7, FILMS] and _applying(nas) == (False, None)


# ---------------------------------------------------------------- the wish for the graphics chip (pictures.py, updater/updater.sh)
def test_a_wish_for_the_graphics_chip_isnt_lost_when_the_updater_looks_just_then(volumes, nas, monkeypatch):
    """It was written straight into the file that the updater looks for every few seconds. Found between the file being made and
    the word going into it, it was empty: the updater took it away and built nothing, and nobody was told."""
    from onenas import pictures, updates
    monkeypatch.setattr(pictures, "STATE_DIR", str(volumes.st))
    monkeypatch.setattr(pictures, "_chip_there", lambda: True)
    monkeypatch.setattr(pictures, "chip_model", lambda: None)               # nothing is downloaded here
    monkeypatch.setattr(updates, "info", lambda conn: {"updater_online": True, "status": {"state": "done"}, "system": {"state": "idle"}})
    looked = []

    def opened(path, mode="r", *a, **k):
        f = open(path, mode, *a, **k)
        if "w" in mode:
            volumes.turn()                                                  # the updater comes by at this very moment
            looked.append(os.path.basename(path))
        return f
    monkeypatch.setattr(pictures, "open", opened, raising=False)
    built = lambda: [x for x in volumes.asked() if x.startswith("compose up ")]
    built()
    for on, status, env in ((True, "openvino", ["ONENAS_PORT=8484", "PHOTO_CHIP=openvino"]), (False, "off", ["ONENAS_PORT=8484"])):
        assert nas.post("/api/pictures/chip", json={"on": on}).json() == {"ok": True} and looked.pop() and not looked
        assert built() == [] and nas.get("/api/pictures/chip").json()["building"] is True
        volumes.turn()                                                      # and a few seconds later once more
        assert built() == ["compose up -d --build --no-deps worker"]
        assert (volumes.st / "chip-status").read_text().strip() == status and (volumes.app / ".env").read_text().splitlines() == env
        assert not list(volumes.st.glob("chip-request*"))                   # it's through, and nothing of the writing is left


# ---------------------------------------------------------------- a drive's self-test on a RAID controller (health.py, health/health.sh)
BUS = "/dev/bus/0"


def _on_a_controller(cl, st, typ):
    """A SATA drive on a RAID controller, in the latest check and on the page. The drives on one are all reached by the
    controller's device: the type says which of them, and how to talk to it."""
    (st / "smart" / "3.json").write_text(json.dumps({**HDD, "device": {"name": BUS, "type": typ, "protocol": "ATA"}, "serial_number": "RAID8"}))
    assert [d["key"] for d in cl.get("/api/drives").json()["drives"]] == ["Z5ABC167T", "AD1103", "RAID8"] and cl.get("/api/drives/RAID8").status_code == 200


def _health_takes_it(st):
    """One turn of health.sh, the drives and the storage just read. What it asked of smartctl."""
    (st / "bin").mkdir(exist_ok=True)
    (st / "storage").mkdir(exist_ok=True)
    (st / "bin" / "smartctl").write_text(f'#!/bin/sh\necho "$*" >> {st}/asked\n')
    (st / "bin" / "smartctl").chmod(0o755)
    (st / "asked").unlink(missing_ok=True)
    for name in ("smart/checked-at", "storage/at"):
        (st / name).write_text(str(int(time.time())))
    subprocess.run(["sh", os.path.join(ROOT, "health", "health.sh")], env={**os.environ, "PATH": f"{st}/bin:{os.environ['PATH']}", "ST": str(st), "ONCE": "1"},
                   check=True, timeout=30, capture_output=True)
    return (st / "asked").read_text().splitlines() if (st / "asked").exists() else []


@pytest.mark.parametrize("typ", ["sat+megaraid,8", "areca,2/3", "jmb39x,1+sat"])
def test_a_sata_drive_on_a_raid_controller_can_be_self_tested(drives, typ):  # noqa: F811
    """Its type has a "+" in it (an Areca's or a HighPoint's a "/"), which neither Nasby nor the health service took for part
    of one: the drive was on the page, and its button said "That drive isn't in the latest check"."""
    cl, st = drives
    _on_a_controller(cl, st, typ)
    r = cl.post("/api/drives/RAID8/test")
    assert (r.status_code, r.json()) == (200, {"ok": True}), r.text
    assert (st / "health-test").read_text() == f"{BUS} {typ}\n"
    assert _health_takes_it(st) == [f"-t short -d {typ} {BUS}"]                # and the health service asks for that drive's
    assert cl.get("/api/drives/RAID8").json()["test_running"] is True and cl.get("/api/drives/Z5ABC167T").json()["test_running"] is False


@pytest.mark.parametrize("typ", ["sat megaraid,8", "sat;megaraid", "sat$megaraid", "sat`megaraid", "sat\\megaraid", "sat'megaraid", 'sat"megaraid',
                                 "sat*", "sat&megaraid", "sat|megaraid", "sat<megaraid", "sat>megaraid", "sat(megaraid)", "sat\tmegaraid", "sat%megaraid", "sat=megaraid", "sat:megaraid"])
def test_nothing_else_is_taken_for_part_of_a_drives_type(drives, typ):  # noqa: F811
    """The type goes onto smartctl's command line. Letters, digits and the five signs its types are written with are all it's
    made of: with anything else in it Nasby doesn't ask, and the health service lets smartctl find the type out itself."""
    cl, st = drives
    _on_a_controller(cl, st, typ)
    r = cl.post("/api/drives/RAID8/test")
    assert r.status_code == 404 and r.json()["detail"] == "That drive isn't in the latest check" and not (st / "health-test").exists()
    (st / "health-test").write_text(f"{BUS} {typ}\n")
    assert _health_takes_it(st) == [f"-t short -d auto {BUS}"]


# ---------------------------------------------------------------- another name for a volume's folder (storage.py)
def _named_on_it():
    """What a few things call folders on the volume."""
    from onenas import config
    return ([r["folders"] for r in _rows("SELECT folders FROM users")], [r["folder"] for r in _rows("SELECT folder FROM device_keys")],
            [r["path"] for r in _rows("SELECT path FROM shares")], [r["params"]["folder"] for r in _rows("SELECT params FROM saved_searches")],
            [r["target_folder"] for r in _rows("SELECT target_folder FROM rules WHERE name = 'films'")], list(config.FILES_OFFSITE))


def _all_called(name):
    return ([[f"{name}/Film"]], [f"{name}/Photos"], [f"{name}/Film/a.mkv"], [f"{name}/Film"], [f"{name}/Film"], [f"{name}/Photos", "Letters"])


def test_what_names_a_folder_on_a_volume_follows_its_new_name(cl, tmp_path, monkeypatch):
    """A phone's folder, filing rules, shares and so on kept the old name, so a phone went on sending to it: a new folder of the
    main folder. They follow once Nasby has started again, and not before, as the volume is there by the old name until then."""
    nas = _Nas(tmp_path, monkeypatch)
    _its_own_volume(cl, nas)
    _rows("INSERT INTO users (name, pw_hash, folders) VALUES ('Kim', 'x', '{X15Disk/Film}')")
    _rows("INSERT INTO device_keys (who, name, folder, key_hash) VALUES ('owner', 'phone', 'X15Disk/Photos', 'h')")
    _rows("INSERT INTO shares (token, path, created_by) VALUES ('t', 'X15Disk/Film/a.mkv', '')")
    _rows("""INSERT INTO saved_searches (name, params) VALUES ('s', '{"folder": "X15Disk/Film"}')""")
    _rows("INSERT INTO rules (name, pattern, target_folder) VALUES ('films', 'mkv', 'X15Disk/Film')")
    assert cl.put("/api/settings", json={"files_offsite": ["X15Disk/Photos", "Letters"]}).status_code == 200
    assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Disk"}]}).status_code == 200
    # renamed once more before Nasby has started again: what's written down still says the first name
    assert cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Disk 2"}]}).status_code == 200
    _scan()
    assert _named_on_it() == _all_called("X15Disk")
    assert nas.applies()
    _scan()
    assert _named_on_it() == _all_called("Disk 2")
    assert _rows("SELECT revoked_at FROM shares") == [{"revoked_at": None}]
    # nothing is left to follow, so a new folder by the old name is a folder like any other
    _rows("UPDATE device_keys SET folder = 'X15Disk'")
    _scan()
    assert _rows("SELECT folder FROM device_keys") == [{"folder": "X15Disk"}]


# ---------------------------------------------------------------- installing an update (updates.py)
@pytest.mark.parametrize("said", ["from before", "none"])
def test_installing_an_update_doesnt_answer_with_an_error_when_the_updater_wrote_the_status_itself(cl, tmp_path, monkeypatch, said):
    """The updater writes how it's going as another user than the pages run as. They couldn't write into that file: the
    update went ahead, and the person was told it had gone wrong."""
    from onenas import db, updates
    monkeypatch.setattr(updates, "STATE_DIR", str(tmp_path / "state"))
    with db.connect() as c:
        db.set_state(c, "update_latest", "v99.0.0")
        db.set_state(c, "update_sha", "a" * 40)
    (tmp_path / "state").mkdir(exist_ok=True)
    (tmp_path / "state" / "updater-alive").write_text(str(int(time.time())))
    status = tmp_path / "state" / "update-status.json"
    if said == "from before":
        status.write_text('{"state": "done"}')
        status.chmod(0o444)
    r = cl.post("/api/updates/apply", json={})
    assert r.status_code == 200 and r.json() == {"ok": True, "tag": "v99.0.0"}, r.text
    assert json.loads(status.read_text())["state"] == "queued" and (tmp_path / "state" / "update-request.json").exists()


def test_the_updater_is_asked_only_after_its_been_noted_as_waiting(cl, tmp_path, monkeypatch):
    """Noted after it, "waiting" could be written over what the updater had just said of the update."""
    from onenas import db, updates
    monkeypatch.setattr(updates, "STATE_DIR", str(tmp_path / "state"))
    with db.connect() as c:
        db.set_state(c, "update_latest", "v99.0.0")
        db.set_state(c, "update_sha", "a" * 40)
    (tmp_path / "state").mkdir(exist_ok=True)
    (tmp_path / "state" / "updater-alive").write_text(str(int(time.time())))
    real, put = os.replace, []
    monkeypatch.setattr(os, "replace", lambda a, b: (put.append(os.path.basename(b)), real(a, b))[1])
    assert cl.post("/api/updates/apply", json={}).status_code == 200
    assert put == ["update-status.json", "update-request.json"]


def test_a_finished_restore_on_a_full_disk_is_done_and_its_last_step_isnt_repeated(cl, said, monkeypatch):
    """Without room to write "done" the page stayed at "Restored…", and the last step was run again every few seconds."""
    from onenas import movein, storage
    (said / "restore-status.json").write_text(json.dumps({"state": "swapped", "message": "Restored", "items": 1}))
    steps = []
    monkeypatch.setattr(storage, "from_a_backup", lambda conn: steps.append(1))

    def opened(path, mode="r", *a, **k):
        return io.TextIOWrapper(io.BufferedWriter(_Full(path, mode))) if "w" in mode else open(path, mode, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(movein, "open", opened, raising=False)
        for _ in range(3):                      # every few seconds: it's still to be written
            with pytest.raises(OSError):
                movein._finish()
        assert steps == [1] and not movein.unfinished()
        assert cl.get("/api/move").json()["status"] == {"state": "done", "message": "Restored", "items": 1}
    movein._finish()                            # somebody has made room
    assert steps == [1] and json.loads((said / "restore-status.json").read_text())["state"] == "done"
    assert "restore-status.json.tmp2" not in _names(said)
