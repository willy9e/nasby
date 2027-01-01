"""Five slow spots made faster: the worker's idle checks, search, Similar photos, the Status counts, and drives that
sleep. Each test is of what that could have broken."""
import json
import os
import shutil
import subprocess
import time
from datetime import datetime

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _sweep():
    from nasby import config, library, memo
    for n in os.listdir(config.DATA_ROOT) if os.path.isdir(config.DATA_ROOT) else []:
        if n.startswith(("Speed", "Users", "_to_delete")):
            shutil.rmtree(os.path.join(config.DATA_ROOT, n), ignore_errors=True)
    library._idle = library._swept_by = None
    memo.forget()


@pytest.fixture()
def cl():
    reset_db()
    _sweep()
    yield client(addons=())
    _sweep()


def _rows(sql, *args):
    from nasby import db
    with db.connect() as c:
        cur = c.execute(sql, args or None)
        return [dict(r) for r in cur] if cur.description else []


def _file(rel, **cols):
    """A file on the NAS and in the index, as if it had been read."""
    from nasby import config, extract
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(rel.encode())
    if mtime := cols.pop("mtime", None):               # the disk says the same, or the file counts as changed
        at = datetime.fromisoformat(mtime).timestamp()
        os.utime(full, (at, at))
    st = os.stat(full)
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": st.st_size,
            "hash": extract.file_hash(full, st.st_size), **cols}
    names, marks = ", ".join(cols), ", ".join(["%s"] * len(cols))
    return _rows(f"INSERT INTO items ({names}, mtime) VALUES ({marks}, to_timestamp(%s)) RETURNING id", *cols.values(), st.st_mtime)[0]["id"]


def _account(cl, name, role="editor", **more):
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": role, **more}).status_code == 200


def _signin(name):
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _asked(monkeypatch):
    """Every statement the database is handed from now on, with its values."""
    import psycopg
    seen, real = [], psycopg.Connection.execute

    def execute(self, query, params=None, **kw):
        seen.append((str(query), params))
        return real(self, query, params, **kw)
    monkeypatch.setattr(psycopg.Connection, "execute", execute)
    return seen


# ---------------------------------------------------------------- the worker's idle checks
def test_the_checks_that_find_nothing_read_their_own_small_index(cl, monkeypatch):
    """Each read every file's row, each time. The real statements have to fit the indexes: one that doesn't reads the
    whole table again and says nothing. (So a change to tidy.KINDS or similar.EXTS without the index fails here.)"""
    import psycopg
    from nasby import db, expiry, similar, tidy
    db.init()                   # as an update does, over a database that has them already
    _rows("""INSERT INTO items (path, name, ext, status, phash, tidy_checked, expiry_checked, text_content, doc_type)
             SELECT 'Speed/' || g || e, g || e, e, 'done', CASE WHEN e = '.jpg' THEN g END, e <> '.zip', true, 'words', 'bill'
             FROM generate_series(1, 3000) g, unnest(ARRAY['.jpg', '.pdf', '.zip', '.arw']) e""")
    _rows("INSERT INTO state (key, value) VALUES ('expiry_after_reading', '1'), ('similar_follows_edits', '1') ON CONFLICT (key) DO UPDATE SET value = '1'")
    _rows("VACUUM ANALYZE items")
    seen = _asked(monkeypatch)
    with db.connect() as c:
        assert (expiry.backfill(c), tidy.backfill(c), similar.compute_batch(c)) == (0, 0, 0)
    monkeypatch.undo()
    for index, words in (("items_expiry_todo_idx", "AND NOT expiry_checked"), ("items_tidy_todo_idx", "AND NOT tidy_checked"),
                         ("items_phash_todo_idx", "AND phash IS NULL")):
        query, params = next((q, p) for q, p in seen if words in q and q.lstrip().startswith("SELECT"))
        with psycopg.connect(os.environ["DATABASE_URL"]) as pc:
            plan = "\n".join(r[0] for r in pc.execute("EXPLAIN " + query, params))
        assert index in plan, plan


def test_what_waits_is_still_found(cl):
    from nasby import db, similar, tidy
    odd = _file("Speed/photo.jpg", status="done")                  # (no picture in it: it's marked as one that can't be read)
    _file("Speed/camera.arw")                                      # never fingerprinted
    scan = _file("Speed/scan0001.pdf", title="Lease", doc_type="lease", doc_date="2026-01-02", correspondent="Smith")
    _file("Speed/backup.zip")                                      # never renamed
    with db.connect() as c:
        assert similar.compute_batch(c) == 1 and similar.compute_batch(c) == 0
        assert tidy.backfill(c) == 3 and tidy.backfill(c) == 0     # the photos and the scan; not the zip
    assert _rows("SELECT phash FROM items WHERE id = %s", odd)[0]["phash"] == 0
    assert _rows("SELECT tidy_checked FROM items WHERE id = %s", scan)[0]["tidy_checked"]


# ---------------------------------------------------------------- the Library's idle look
def test_the_library_looks_again_only_when_something_changed(cl, monkeypatch):
    from nasby import config, db, library
    monkeypatch.setenv("NASBY_MEMO", "1")          # as on a NAS
    monkeypatch.setattr(config, "TMDB_KEY", "")
    monkeypatch.setattr(config, "MOVIE_FOLDERS", [])
    _file("Speed/Movies/Heat (1995).mp4")
    seen = _asked(monkeypatch)
    looks = lambda: sum("i.want IS NOT NULL" in q and q.startswith("SELECT i.*") for q, _ in seen)

    def turn():
        before = looks()
        with db.connect() as c:
            n = library.next_batch(c)
        return n, looks() - before

    assert turn() == (1, 1)
    assert turn() == (0, 1)                        # found nothing
    assert turn() == (0, 0) and turn() == (0, 0)   # nothing changed since
    _file("Speed/Movies/Up (2009).mp4")
    assert turn() == (1, 1)                        # a new file
    assert turn() == (0, 1) and turn() == (0, 0)
    _file("Speed/Clips/Home.mp4")
    assert turn() == (0, 1) and turn() == (0, 0)
    monkeypatch.setattr(config, "MOVIE_FOLDERS", ["Speed/Clips"])          # Settings
    assert turn() == (1, 1)
    assert turn() == (0, 1) and turn() == (0, 0)
    for key, value in (("volumes_away", '["Disk"]'), ("scan_unread", '{"some": {"Speed/Movies": "no"}, "n": 1}')):
        _rows("INSERT INTO state (key, value) VALUES (%s, %s)", key, value)
        assert turn()[1] == 1 and turn() == (0, 0), key
        _rows("DELETE FROM state WHERE key = %s", key)                   # ...and it's back
        assert turn()[1] == 1 and turn() == (0, 0), key
    library._idle = None                           # a new version: the worker starts over
    assert turn() == (0, 1)


def test_a_change_that_is_still_being_made_is_looked_for_again(cl, monkeypatch):
    """The counter moves before what was changed can be seen. A look taken then mustn't count for that number."""
    import psycopg
    from nasby import config, db, library
    monkeypatch.setenv("NASBY_MEMO", "1")
    monkeypatch.setattr(config, "TMDB_KEY", "")
    with psycopg.connect(os.environ["DATABASE_URL"]) as writer:
        writer.execute("INSERT INTO items (path, name, ext, status) VALUES ('Speed/Movies/Ran (1985).mp4', 'Ran (1985).mp4', '.mp4', 'done')")
        with db.connect() as c:
            assert library.next_batch(c) == 0
        writer.commit()
    with db.connect() as c:
        assert library.next_batch(c) == 1
