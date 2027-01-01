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


# ---------------------------------------------------------------- the worker's idle checks, and "missing details"
def test_the_checks_that_find_nothing_read_their_own_small_index(cl, monkeypatch):
    """Each read every file's row, each time. The real statements have to fit the indexes: one that doesn't reads the
    whole table again and says nothing. (So a change to tidy.KINDS or similar.EXTS without the index fails here.)"""
    import psycopg
    from nasby import db, expiry, similar, tidy
    db.init()                   # as an update does, over a database that has them already
    _rows("""INSERT INTO items (path, name, ext, status, phash, tidy_checked, expiry_checked, text_content, doc_type)
             SELECT 'Speed/' || g || e, g || e, e, 'done', CASE WHEN e = '.jpg' THEN g END, e <> '.zip', true, 'words', CASE WHEN e = '.pdf' THEN 'bill' END
             FROM generate_series(1, 3000) g, unnest(ARRAY['.jpg', '.pdf', '.zip', '.arw']) e""")
    _rows("INSERT INTO state (key, value) VALUES ('expiry_after_reading', '1'), ('similar_follows_edits', '1') ON CONFLICT (key) DO UPDATE SET value = '1'")
    _rows("VACUUM ANALYZE items")
    seen = _asked(monkeypatch)
    with db.connect() as c:
        assert (expiry.backfill(c), tidy.backfill(c), similar.compute_batch(c)) == (0, 0, 0)
    assert cl.get("/api/stats").json()["missing_details"] == 0
    monkeypatch.undo()
    for index, words in (("items_expiry_todo_idx", "AND NOT expiry_checked"), ("items_tidy_todo_idx", "AND NOT tidy_checked"),
                         ("items_phash_todo_idx", "AND phash IS NULL"), ("items_no_doc_type_idx", "doc_type IS NULL")):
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


# ---------------------------------------------------------------- search
def _library():
    """Documents that mostly hold one word, some in Lee's private folder and some sensitive."""
    for n in range(40):
        folder = "Users/Lee" if n % 4 == 0 else "Speed/Other"
        _file(f"{folder}/paper {n}.pdf", text_content="the invoice total" if n % 5 else "a letter", category="Home" if n % 2 else "Work",
              tags=[f"t{n % 3}"], doc_type="bill" if n % 3 else None, correspondent=f"Sender {n % 4}", sensitive=n % 7 == 0,
              mtime=f"{2020 + n % 3}-05-01T10:00:00+00:00")


def _expected(where, *args):
    sql = f"SELECT id FROM items WHERE (tsv @@ websearch_to_tsquery('english', 'invoice')) AND {where}"
    return {r["id"] for r in _rows(sql, *args)}


def test_search_finds_and_counts_the_same(cl):
    _account(cl, "Ann")                                # not into Lee's folder
    _account(cl, "Kim", folders=["Speed/Other"])       # one folder: search is all of these it has
    _library()
    for who, may, filters in ((cl, "true", True), (_signin("Ann"), "path NOT LIKE 'Users/Lee/%%'", True),
                              (_signin("Kim"), "path LIKE 'Speed/Other/%%'", False)):
        want = _expected(may)
        got = who.get("/api/search?q=invoice&exact=1&mode=keyword&limit=300").json()
        assert got["total"] == len(want) and {r["id"] for r in got["results"]} == want
        # page by page the same files, and a word too short for the index of names
        pages = [who.get(f"/api/search?q=invoice&exact=1&sort=name&limit=5&offset={o}").json() for o in range(0, len(want), 5)]
        assert {r["id"] for p in pages for r in p["results"]} == want and {p["total"] for p in pages} == {len(want)}
        assert who.get("/api/search?q=in+a&exact=1").json()["total"] >= 0
        for picked, sql, args in (("", "true", ()), ("&kind=pdf&category=Home", "category = 'Home'", ()),
                                  ("&folder=Speed/Other&tag=t1", "path LIKE 'Speed/Other/%%' AND 't1' = ANY(tags)", ()),
                                  ("&date_from=2021-01-01&date_to=2021-12-31&doc_type=bill", "extract(year FROM mtime) = 2021 AND doc_type = 'bill'", ())) if filters else ():
            f = who.get(f"/api/facets?q=invoice&exact=1{picked}").json()
            assert "category" in f, (picked, f)
            # each list leaves out its own filter, and no other
            for facet, col in (("category", "category"), ("doc_type", "doc_type"), ("correspondent", "correspondent"), ("year", "extract(year FROM mtime)::int")):
                but = sql
                if facet == "category":
                    but = but.replace("category = 'Home'", "true")
                if facet == "doc_type":
                    but = but.replace("doc_type = 'bill'", "true")
                ids = _expected(f"{may} AND {but}")
                counted = _rows(f"SELECT {col} AS v, count(*) AS n FROM items WHERE id = ANY(%s) AND {col} IS NOT NULL GROUP BY 1", list(ids))
                assert {(int(x["v"]) if facet == "year" else x["v"]): x["n"] for x in f[facet]} == {r["v"]: r["n"] for r in counted}, (picked, facet)


def test_search_leaves_the_connection_as_it_was(cl):
    """The connections are shared: what's set for one search mustn't stay for whoever gets it next."""
    from nasby import db
    from nasby.routes import search
    with db.connect() as c:
        was = c.execute("SHOW enable_seqscan").fetchone()["enable_seqscan"]
        with c.transaction():
            search._by_index(c, "invoice")
            assert c.execute("SHOW enable_seqscan").fetchone()["enable_seqscan"] == "off"
        assert c.execute("SHOW enable_seqscan").fetchone()["enable_seqscan"] == was
        with c.transaction():
            search._by_index(c, "a b")
            assert c.execute("SHOW enable_seqscan").fetchone()["enable_seqscan"] == was


# ---------------------------------------------------------------- Similar photos
def _burst(folder, look, **cols):
    """Two takes of one shot."""
    return [_file(f"Speed/{folder}/shot {n}.jpg", phash=look + n * 16, sharp=2.0 - n, px=1000, mtime=f"2025-05-01T10:00:0{n}+00:00", **cols) for n in (0, 1)]


def _shown(who):
    return sorted(sorted(p["id"] for p in g["photos"]) for g in who.get("/api/similar").json()["groups"])


def test_similar_photos_are_kept_and_right_at_once(cl, monkeypatch):
    from nasby import similar
    monkeypatch.setenv("NASBY_MEMO", "1")          # answers are kept, as on a NAS
    _account(cl, "Kim")
    _account(cl, "Lee")
    home, kim = _burst("Home", 0x0F0F0F0F0F0F0F0F), _burst("Kim", 0x3333333333333333)
    lee, vault = _burst("Lee", 0x0123456789ABCDEF), _burst("Vault", 0x5555555555555555)
    for who, ids in (("Kim", kim), ("Lee", lee)):           # into their private folders
        os.makedirs(os.path.join(os.environ["DATA_ROOT"], "Users", who), exist_ok=True)
        for n, i in enumerate(ids):
            was = os.path.join(os.environ["DATA_ROOT"], f"Speed/{who}/shot {n}.jpg")
            os.replace(was, os.path.join(os.environ["DATA_ROOT"], f"Users/{who}/shot {n}.jpg"))
            _rows("UPDATE items SET path = %s WHERE id = %s", f"Users/{who}/shot {n}.jpg", i)
    grouped = []
    real = similar.groups
    monkeypatch.setattr(similar, "groups", lambda *a, **k: grouped.append(1) or real(*a, **k))
    every = sorted([home, kim, lee, vault])
    kims, lees = _signin("Kim"), _signin("Lee")
    assert _shown(cl) == every and _shown(kims) == sorted([home, kim, vault]) and _shown(lees) == sorted([home, lee, vault])
    n = len(grouped)
    assert _shown(cl) == every and _shown(kims) == sorted([home, kim, vault]) and len(grouped) == n            # kept
    one = cl.get("/api/similar?limit=1").json()
    assert (one["total"], len(one["groups"]), len(grouped)) == (4, 1, n)
    # marked sensitive, for an account that hides those
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert _shown(cl) == every
    assert cl.post(f"/api/items/{home[1]}/sensitive", json={"on": True}).status_code == 200
    assert _shown(cl) == sorted([kim, lee, vault])
    assert cl.put("/api/prefs", json={"photos.sensitive": "show"}).status_code == 200
    assert _shown(cl) == every
    # the options
    assert cl.put("/api/prefs", json={"dupes.exclude": ["Speed/Home"]}).status_code == 200
    assert _shown(cl) == sorted([kim, lee, vault]) and _shown(kims) == sorted([home, kim, vault])
    assert cl.put("/api/prefs", json={"dupes.exclude": []}).status_code == 200
    assert _shown(cl) == every
    # what the bit-rot check found, which changes no file
    _rows("INSERT INTO integrity_issues (item_id, path, expected, found) VALUES (%s, 'x', 'a', 'b')", home[0])
    assert _shown(cl) == sorted([kim, lee, vault])
    _rows("UPDATE integrity_issues SET resolved = 'sound'")
    assert _shown(cl) == every
    # a folder that's locked
    assert cl.post("/api/locked", json={"path": "Speed/Vault"}).status_code == 200
    assert _shown(cl) == sorted([home, kim, lee]) and _shown(lees) == sorted([home, lee])
    # one kept and the other gone
    got = cl.post("/api/similar/keep", json={"keep": home[0], "remove": [home[1]]}).json()
    assert got.get("trashed") == 1, got
    assert _shown(cl) == sorted([kim, lee]) and _shown(lees) == [lee]
    # moved out of somebody's sight
    got = cl.post("/api/fs/move", json={"item_ids": [lee[1]], "to": "Users/Kim"}).json()
    assert got.get("moved") == 1, got
    assert _shown(cl) == sorted([kim, lee]) and _shown(lees) == []
    # trashed elsewhere
    got = cl.post("/api/fs/trash", json={"item_ids": [kim[1]]}).json()
    assert got.get("trashed") == 1, got
    assert _shown(cl) == [lee] and _shown(kims) == []


# ---------------------------------------------------------------- drives that sleep
ATA = {"device": {"name": "/dev/sda", "type": "sat", "protocol": "ATA"}, "serial_number": "ATA1", "model_name": "Disk", "smart_status": {"passed": True},
       "temperature": {"current": 30}}
NVME = {"device": {"name": "/dev/nvme0", "type": "nvme", "protocol": "NVMe"}, "serial_number": "NV1", "model_name": "Stick", "smart_status": {"passed": True}}
USB = {"device": {"name": "/dev/sdb", "type": "scsi", "protocol": "SCSI"}, "serial_number": "USB1", "model_name": "Box"}


class _Nas:
    """health.sh with a smartctl of our own. A drive is asleep while a file says so: then, asked with -n standby, it
    ends with the status it was given and prints no data, as smartctl does."""

    def __init__(self, st):
        self.st, self.bin, self.sys = st, st / "bin", st / "sys"
        self.bin.mkdir()
        (st / "smart").mkdir()
        (st / "storage").mkdir()
        for name, r in (("sda", ATA), ("nvme0", NVME), ("sdb", USB)):
            (st / f"{name}.report").write_text(json.dumps(r, indent=2))
            self.disk(name, f"id of {name}")
        (self.bin / "smartctl").write_text(f"""#!/bin/sh
case "$*" in
  "--scan-open -j") echo '{{}}'; exit 0 ;;
  "--scan-open") printf '/dev/sda -d sat # /dev/sda [SAT], ATA device\\n/dev/nvme0 -d nvme # NVMe device\\n/dev/sdb # no type\\n'; exit 0 ;;
esac
echo "$*" >> {st}/asked
for dev; do :; done
n=${{dev#/dev/}}
case "$*" in *"-n standby,"*) if [ -f {st}/$n.asleep ]; then
  echo '{{"smartctl": {{"messages": [{{"string": "Device is in STANDBY mode, exit(3)"}}]}}, "device": {{"name": "'$dev'"}}}}'; exit 3; fi ;; esac
cat {st}/$n.report
exit $(cat {st}/$n.status 2>/dev/null || echo 0)
""")
        (self.bin / "smartctl").chmod(0o755)

    def disk(self, name, wwid):
        d = self.sys / "class" / "block" / name / "device"
        d.mkdir(parents=True, exist_ok=True)
        (d / "wwid").write_text(wwid + "\n")

    def round(self, request=None):
        """One look at the drives. What smartctl was asked of each."""
        (self.st / "asked").unlink(missing_ok=True)
        (self.st / "smart" / "checked-at").unlink(missing_ok=True)
        (self.st / "storage" / "at").write_text(str(int(time.time())))
        if request is not None:
            (self.st / "health-request").write_text(request)
        subprocess.run(["sh", os.path.join(ROOT, "health", "health.sh")], check=True, timeout=60, capture_output=True,
                       env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "ST": str(self.st), "SYS": str(self.sys), "ONCE": "1"})
        return {line.split()[-1]: line for line in (self.st / "asked").read_text().splitlines()}

    def reports(self):
        return {json.loads(p.read_text())["device"]["name"]: p for p in sorted((self.st / "smart").glob("[0-9]*.json"))}


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    reset_db()
    from nasby import health
    monkeypatch.setattr(health, "STATE_DIR", str(tmp_path))
    return _Nas(tmp_path)


def test_a_drive_that_sleeps_is_left_asleep_and_keeps_its_report(nas):
    asked = nas.round()                              # no reports yet: one real look at each
    assert all("-n" not in a.split() for a in asked.values()) and len(asked) == 3
    old = time.time() - 7200
    for p in nas.reports().values():
        os.utime(p, (old, old))
    for name in ("sda", "sdb"):
        (nas.st / f"{name}.asleep").write_text("")
    for _ in range(2):                              # kept round after round, with its own date
        asked = nas.round()
        assert asked["/dev/sda"] == "-n standby,3 -j -a -d sat /dev/sda" and asked["/dev/sdb"] == "-n standby,3 -j -a /dev/sdb"
        assert asked["/dev/nvme0"] == "-j -a -d nvme /dev/nvme0"                          # it has no standby
        kept = nas.reports()["/dev/sda"]
        assert json.loads(kept.read_text()) == ATA and abs(kept.stat().st_mtime - old) < 2 and len(nas.reports()) == 3
    cl = client(addons=())
    (nas.st / "health-alive").write_text(str(int(time.time())))
    drives = {d["key"]: d for d in cl.get("/api/drives").json()["drives"]}
    assert drives["ATA1"]["status"] == "ok" and drives["ATA1"]["asleep"] and "asleep" not in drives["NV1"]
    one, now = cl.get("/api/drives/ATA1").json(), cl.get("/api/drives/NV1").json()
    assert one["checked"] == one["asleep"] < now["checked"]
    from nasby import db, health
    with db.connect() as c:
        assert health.record(c) == 1                 # nothing was read of the sleeping ones today
    # "Check now" is somebody asking: a real look, and the drive wakes
    asked = nas.round(request="1")
    assert all("-n" not in a.split() for a in asked.values()) and "asleep" not in cl.get("/api/drives/ATA1").json()
    # the end of a self-test only makes the file: the others sleep on
    assert "-n standby,3" in nas.round(request="")["/dev/sda"]


def test_a_drive_that_is_awake_is_read_whatever_smartctl_ends_with(nas):
    nas.round()
    (nas.st / "sda.report").write_text(json.dumps({**ATA, "smart_status": {"passed": False}}, indent=2))
    for status in ("2", "8", "64"):                  # a drive it couldn't open, a failing one, one with errors logged
        (nas.st / "sda.status").write_text(status)
        nas.round()
        assert json.loads(nas.reports()["/dev/sda"].read_text())["smart_status"] == {"passed": False}, status
        assert not list((nas.st / "smart").glob("*.asleep"))


def test_another_drive_under_the_same_name_gets_a_real_look(nas):
    nas.round()
    nas.disk("sda", "another drive altogether")
    (nas.st / "sda.asleep").write_text("")
    assert "-n" not in nas.round()["/dev/sda"].split()
    assert "-n standby,3" in nas.round()["/dev/sda"]


def test_a_new_file_that_is_no_part_of_a_photo_asks_nothing_about_marked_photos(cl, monkeypatch):
    """An unpacked archive lists thousands of files one by one: asked for each of them, it took several times as long."""
    from nasby import config, db, scanner
    from nasby.routes import common
    asked = []
    whole = common._belong
    monkeypatch.setattr(common, "_belong", lambda *a: asked.append(1) or whole(*a))
    os.makedirs(os.path.join(config.DATA_ROOT, "Speed"), exist_ok=True)
    for name in ("a.txt", "b.jpg", "c.dng"):
        open(os.path.join(config.DATA_ROOT, "Speed", name), "wb").write(b"x")
    with db.connect() as c:
        for name in ("a.txt", "b.jpg", "c.dng"):            # nothing is marked: not even for the RAW
            assert scanner.index_one(c, f"Speed/{name}")
        assert not asked
        c.execute("UPDATE items SET sensitive = true WHERE path = 'Speed/b.jpg'")
        scanner.index_one(c, "Speed/a.txt")
        assert not asked
        scanner.index_one(c, "Speed/c.dng")
        assert asked
