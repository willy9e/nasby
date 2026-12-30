"""Small server edits: the folder-pairs count runs one query, the scanner's exclude list is one compiled
pattern that follows the list when it changes, and a first walk after a start waits for a day since the last one."""
import contextlib
import fnmatch
import json
import os
import shutil
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"
DEFAULT_EXCLUDE = "@eaDir,#recycle,.Trash*,.DS_Store,._*,.git,node_modules,__pycache__,.cache,docker".split(",")

NAMES = ["", "Photos", "photos", "PHOTOS", "IMG 1.JPG", "a.b", "file.tar.gz", "x.", ".hidden", "..", "Trash", ".Trash",
         ".Trash-1000", ".trash", "._photo.jpg", "._", "._.", ".DS_Store", "DS_Store", "@eaDir", "@eadir", "#recycle", "#Recycle",
         ".git", "git", ".gitignore", "node_modules", "node_modules2", "__pycache__", "pycache", ".cache", "cache", "docker",
         "dockerfile", "Docker", "[draft]", "x[1].txt", "a*", "a?c", "tmp.[ab]", "x{1,2}", "100%", "$RECYCLE.BIN", "a|b", "(x)",
         "^start", "end$", "tab\tname", "CR\rname", "line\nbreak.txt", "caf\u00e9.txt", "cafe\u0301.txt", "\u00fc", "\u65e5\u672c",
         "Thumbs.db", "~$doc.docx", "x y", "x  y", "a\\b", "dir/sub", "Scans 2", "Scans"]
PATHS = ["Music/.DS_Store", "Music/._x", "a/b/._x", "node_modules/x.js", "a/node_modules", "lib/.cache/x", "x/__pycache__/y.pyc",
         "Photos/Trash/a.jpg", "Photos/.Trash-1000/a.jpg", "dir/with space/Caf\u00e9", "docs/line\nbreak", "one/two/three.tar.gz"]


def _old_excluded(name, patterns):
    """The loop the scanner had before: one fnmatch per pattern, and nothing for an empty list."""
    from nasby import before, scanner
    return name in scanner.SYSTEM_DIRS or name.startswith(before.HIDDEN) or any(fnmatch.fnmatch(name, p) for p in patterns)


# ---------------------------------------------------------------- scanner: the exclude list
@pytest.mark.parametrize("patterns", [DEFAULT_EXCLUDE, [], ["Scans*"], ["*.TXT"]], ids=["default", "empty", "one", "caps"])
def test_the_exclude_pattern_answers_as_the_old_loop_for_every_name_and_path(monkeypatch, patterns):
    from nasby import config, scanner
    monkeypatch.setattr(config, "EXCLUDE", list(patterns))
    names = NAMES + [p.split("/")[-1] for p in PATHS] + [p for p in PATHS]
    assert len(names) >= 40
    for name in names:
        assert scanner.excluded(name) == _old_excluded(name, patterns), (name, patterns)


def test_an_empty_exclude_list_matches_nothing(monkeypatch):
    from nasby import config, scanner
    monkeypatch.setattr(config, "EXCLUDE", [])
    assert scanner._excluded_pattern(()) is None
    assert not any(scanner.excluded(n) for n in NAMES if n not in scanner.SYSTEM_DIRS and not n.startswith((".nasby-", ".onenas-")))


def test_one_compiled_pattern_is_kept_while_the_list_stays_the_same():
    from nasby import scanner
    key = tuple(DEFAULT_EXCLUDE)
    first = scanner._excluded_pattern(key)
    assert first is not None and scanner._excluded_pattern(tuple(DEFAULT_EXCLUDE)) is first


def test_a_changed_exclude_list_counts_at_once(monkeypatch):
    from nasby import config, scanner
    monkeypatch.setattr(config, "EXCLUDE", ["abc*"])
    assert scanner.excluded("abcdef") and not scanner.excluded("bcdef")
    monkeypatch.setattr(config, "EXCLUDE", ["bcd*"])
    assert not scanner.excluded("abcdef") and scanner.excluded("bcdef")
    monkeypatch.setattr(config, "EXCLUDE", [])
    assert not scanner.excluded("bcdef")


# ---------------------------------------------------------------- worker: when the first walk after a start is due
def _at(seconds_before_now, now):
    return json.dumps({"at": datetime.fromtimestamp(now - seconds_before_now, timezone.utc).isoformat(), "seconds": 3})


def test_the_last_measure_is_read_from_the_state_and_missing_or_odd_state_means_never():
    from nasby import worker
    now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc).timestamp()
    assert worker.last_measured(None, now) == 0.0
    assert worker.last_measured("", now) == 0.0
    assert worker.last_measured("{not json", now) == 0.0
    assert worker.last_measured("[1, 2]", now) == 0.0
    assert worker.last_measured('{"seconds": 3}', now) == 0.0
    assert worker.last_measured('{"at": "last tuesday"}', now) == 0.0
    assert worker.last_measured('{"at": 12}', now) == 0.0
    assert worker.last_measured(_at(-3600, now), now) == 0.0                      # a time still to come


def test_a_day_or_less_since_the_last_measure_is_not_due_and_longer_is():
    from nasby import worker
    now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc).timestamp()
    assert now - worker.last_measured(_at(23 * 3600, now), now) < 24 * 3600
    assert now - worker.last_measured(_at(25 * 3600, now), now) > 24 * 3600
    assert now - worker.last_measured(_at(0, now), now) < 24 * 3600


@pytest.mark.parametrize("since, change, walks", [(3600, None, 0), (25 * 3600, None, 1), (3600, "drive", 1), (3600, "main folder", 1), (3600, "asked", 1)])
def test_a_restart_measures_again_only_when_a_day_went_by_or_the_nas_is_set_up_otherwise(monkeypatch, since, change, walks):
    """The loop itself, up to its first pause after a start."""
    import time

    from nasby import analytics, db, worker
    reset_db()
    client(addons=())
    with db.connect() as c:
        db.set_state(c, "analytics_volume", _at(since, time.time()))
        db.set_state(c, "analytics_places", analytics.places(c))
        if change == "drive":
            db.set_state(c, "drives", json.dumps([{"path": "/mnt/usb1", "name": "Usb1"}]))
        if change == "asked":
            db.set_state(c, "analytics_requested", "1")
    if change == "main folder":
        monkeypatch.setenv("NAS_ROOT", "/volume1/another")

    class Stop(BaseException):
        pass

    def sleep(seconds):
        if seconds == 30:
            raise Stop

    walked = []
    monkeypatch.setattr(worker.config, "VOLUME_SCAN", True)
    monkeypatch.setattr(worker.tasks, "why_not", lambda *a: None)
    monkeypatch.setattr(analytics, "scan_volume", lambda c: walked.append(1))
    monkeypatch.setattr(worker.time, "sleep", sleep)
    with pytest.raises(Stop):
        worker.analytics_loop()
    assert len(walked) == walks


def test_a_measurement_notes_what_it_took_in(monkeypatch, tmp_path):
    from nasby import analytics, db
    reset_db()
    client(addons=())
    monkeypatch.setattr(analytics, "VOLUME", str(tmp_path / "none"))
    with db.connect() as c:
        analytics.scan_volume(c)
        assert db.get_state(c, "analytics_places") == analytics.places(c)


# ---------------------------------------------------------------- duplicate folders: one count for all folders
def _tidy():
    from nasby import config
    for base in (config.DATA_ROOT, os.path.join(config.DATA_ROOT, "_to_delete")):
        for n in os.listdir(base) if os.path.isdir(base) else []:
            if n.startswith("T8"):
                shutil.rmtree(os.path.join(base, n), ignore_errors=True)


@pytest.fixture()
def cl():
    reset_db()
    _tidy()
    yield client(addons=())
    _tidy()


def _full(rel):
    from nasby import config
    return os.path.join(config.DATA_ROOT, rel)


def _real_file(rel, body):
    """A file on disk and in the index as the scanner would leave it."""
    from nasby import db, extract
    full = _full(rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    st = os.stat(full)
    mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
    with db.connect() as c:
        return c.execute("""INSERT INTO items (path, name, ext, size, mtime, hash, status) VALUES (%s, %s, %s, %s, %s, %s, 'done')
                            ON CONFLICT (path) DO UPDATE SET size = EXCLUDED.size, mtime = EXCLUDED.mtime, hash = EXCLUDED.hash, status = 'done'
                            RETURNING id""",
                         (rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), st.st_size, mtime, extract.file_hash(full, st.st_size))).fetchone()["id"]


def _pairs(who):
    rows = who.get("/api/duplicates/folders").json()["pairs"]
    return sorted((p["a"], p["b"], p["files"], p["bytes"], p["a_files"], p["b_files"], p["a_inside_b"], p["b_inside_a"]) for p in rows)


def _folders_on_disk():
    """Two copies of a folder, a folder inside another, and a folder whose one file is also in the others. Sizes in bytes:
    X 100, Y 50, Z 30, W 70; Z and W are in one folder only."""
    X, Y, Z, W = b"X" * 100, b"Y" * 50, b"Z" * 30, b"W" * 70
    _real_file("T8/Pics/a.jpg", X)
    _real_file("T8/Pics/b.jpg", Y)
    _real_file("T8/Pics/c.jpg", Z)
    _real_file("T8/Pics/deep/d.jpg", X)
    _real_file("T8/Copy/a.jpg", X)
    _real_file("T8/Copy/b.jpg", Y)
    _real_file("T8/Copy/e.jpg", W)
    _real_file("T8/Other/a.jpg", X)


def test_folder_pairs_count_each_folder_as_the_loop_did(cl):
    _folders_on_disk()
    # nothing hidden: a folder counts the files directly in it, not the ones in the folders below it
    assert _pairs(cl) == sorted([
        ("T8/Copy", "T8/Other", 1, 100, 3, 1, False, True),
        ("T8/Copy", "T8/Pics", 2, 150, 3, 3, False, False),
        ("T8/Copy", "T8/Pics/deep", 1, 100, 3, 1, False, True),
        ("T8/Other", "T8/Pics", 1, 100, 1, 3, True, False),
        ("T8/Other", "T8/Pics/deep", 1, 100, 1, 1, True, True),
        ("T8/Pics", "T8/Pics/deep", 1, 100, 3, 1, False, True),
    ])


def test_folder_pairs_leave_out_what_an_account_hides(cl):
    from nasby import db
    _folders_on_disk()
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE path = 'T8/Pics/a.jpg'")
    assert cl.post("/api/accounts", json={"name": "Kid", "password": OTHER, "role": "editor"}).status_code == 200
    uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kid")
    assert cl.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    kid = TestClient(api.app)
    assert kid.post("/api/login", json={"name": "Kid", "password": OTHER}).status_code == 200
    assert _pairs(kid) == sorted([
        ("T8/Copy", "T8/Other", 1, 100, 3, 1, False, True),
        ("T8/Copy", "T8/Pics", 1, 50, 3, 2, False, False),
        ("T8/Copy", "T8/Pics/deep", 1, 100, 3, 1, False, True),
        ("T8/Other", "T8/Pics/deep", 1, 100, 1, 1, True, True),
    ])


def test_folder_pairs_count_the_folders_in_one_query(cl, monkeypatch):
    from nasby.routes import duplicates
    from nasby import db, memo
    _folders_on_disk()
    seen = []

    class Counting:
        """The connection the route gets, which writes down each statement it runs."""
        def __init__(self, c):
            self._c = c

        def execute(self, sql, *a, **k):
            seen.append(sql)
            return self._c.execute(sql, *a, **k)

        def __getattr__(self, name):
            return getattr(self._c, name)

    @contextlib.contextmanager
    def counting_conn():
        with db.connect() as c:
            yield Counting(c)

    memo.forget()
    monkeypatch.setattr(duplicates, "conn", counting_conn)
    cl.get("/api/duplicates/folders")
    assert sum("count(*) AS n FROM items" in s for s in seen) == 1
