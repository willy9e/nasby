"""The bit-rot check: re-read stored files on a slow schedule and compare them with the checksum
taken when Nasby first read them.

A file whose size and date are unchanged but whose contents differ was changed without anyone
saving it: a failing disk, a bad cable or memory, or silent corruption. So was one that's there
and that the disk doesn't give back any more. Those are reported on Status and as an alert, with
the good copy offered back when an earlier version has it. A drive that gives nothing back at all
is one problem, its own, and not one for each of its files.

Runs in the worker (which only reads files). Each file is checked every INTEGRITY_DAYS days,
reading at most about READ_MB_S MB a second so it never slows the NAS down. Files over 64 MB are
checksummed in three places (the start, the middle and the end), as when they were first read.
"""
import errno
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

from fastapi import APIRouter, HTTPException, Request

from . import activity, config, db, extract, sensitive

log = logging.getLogger("nasby.integrity")
router = APIRouter()

READ_MB_S = 30
BATCH = 200
UNREAD = ""             # what a problem says was `found` in a file that couldn't be read at all: nobody knows what it holds
LAST_WORD = 30          # so many files of a drive are tried before it's said that nothing on it can be read (_gives_back)
_silent: dict[tuple[str, str], float] = {}      # the drives that didn't answer, and when that was (_drive_answers)


def _due(conn) -> tuple[str, list[Any]]:
    """For a query on items: is due a check, and the values that takes. Never checked, or not for INTEGRITY_DAYS; files
    from before this check existed count from when Nasby first saw them. One that couldn't be checked at its last try
    (it's gone, it was saved since, it can't be read), or didn't match, waits a day for the next: it isn't checked, so
    it stays due, and would be first in line each round, ahead of all that can be. The files of a drive that isn't
    there right now aren't tried at all until it's back: the scan keeps them too."""
    from . import locked, storage
    away = storage.offline(conn)
    return ("""status = 'done' AND hash IS NOT NULL AND size > 0
               AND coalesce(verified_at, added_at, '2000-01-01') < now() - make_interval(days => %s)
               AND coalesce(verify_tried, '2000-01-01') < now() - interval '1 day'""" + "".join(" AND path NOT LIKE %s" for _ in away),
            [max(1, config.INTEGRITY_DAYS), *(locked._like(a) for a in away)])


def due(conn, limit=BATCH) -> list[dict[str, Any]]:
    """Files due a check, the longest unchecked first."""
    which, values = _due(conn)
    return conn.execute(f"""SELECT id, path, size, mtime, hash FROM items WHERE {which}
                            ORDER BY coalesce(verified_at, added_at, '2000-01-01'), id LIMIT %s""", (*values, limit)).fetchall()


def left(conn) -> int:
    """How many files are due a check (for Tasks)."""
    which, values = _due(conn)
    return conn.execute(f"SELECT count(*) AS n FROM items WHERE {which}", values).fetchone()["n"]


def _same_stat(it, st) -> bool:
    if st.st_size != it["size"] or it["mtime"] is None:
        return False
    return abs(datetime.fromtimestamp(st.st_mtime, timezone.utc).timestamp() - it["mtime"].timestamp()) < 1.0


def _from_disk(f, n: int) -> bytes:
    """A file's first bytes, read from the disk and not from the NAS's memory, as far as that can be asked for."""
    drop = getattr(os, "posix_fadvise", None)                   # Linux has it, and not for every kind of drive
    try:
        if drop:
            drop(f.fileno(), 0, n, getattr(os, "POSIX_FADV_DONTNEED", 4))
    except OSError:
        pass
    return f.read(n)


class Drive(NamedTuple):
    fs: str             # tells it from the other drives
    name: str           # the folder it shows as, "" for the drive that the main folder is on
    disk: bool          # not a share on another computer
    number: str         # the kernel's number for it, which the NAS's own list of what's mounted has too; "" when that isn't known


def _drive(rel: str) -> Drive:
    """The drive a file is on. By its device number, but for a NAS with btrfs or ZFS: there each shared folder has a number of
    its own, and Nasby's list of what's mounted says which of them are on one drive."""
    from . import storage
    root = os.path.realpath(config.DATA_ROOT)
    try:
        with open(storage.MOUNTS, errors="replace") as f:
            mounts = {m["mp"]: m for m in storage.parse_mountinfo(f.read())}
    except OSError:
        mounts = {}

    def on(path: str) -> tuple[str, dict[str, str] | None]:
        at = path
        while at not in mounts and at != "/":
            at = os.path.dirname(at)
        m = mounts.get(at)
        if m and m["fstype"] in ("btrfs", "zfs"):
            return m["majmin"] if m["fstype"] == "btrfs" else m["source"].split("/")[0], m
        while True:                                 # a failing drive doesn't tell of each file any more, but its own folder still shows
            try:
                return str(os.stat(path).st_dev), m
            except OSError:
                if path == "/":
                    return "", m
                path = os.path.dirname(path)
    (main, over), (fs, m) = on(root), on(os.path.join(root, rel))
    name = "" if fs == main else os.path.relpath(m["mp"], root) if m and m is not over else rel.split("/", 1)[0]
    return Drive(fs, name, not m or m["fstype"] in storage.DISK_FS or m["source"].startswith("/dev/"), m["majmin"] if m else "")


def _gives_back(conn, drive: Drive, top: str, but: int = 0, tries: int = 3) -> bool | None:
    """Does this drive give a file back? A few are read, up to `tries` that fail (and not the file `but`). First of the folder
    `top`, which can be a drive by itself ("": all of the main folder); then, as all of a small folder can be damaged, one of
    each other folder on the same drive. Those that read today come first, then any: by a fixed order it would be the same few
    each time, and they can all be of the one folder that's damaged. Those that gave trouble themselves come last, but they do
    count: the day after, that's all of a drive that's gone. None when there's none to try."""
    from . import locked, storage
    order = "verify_tried NULLS FIRST, (coalesce(verified_at, '2000-01-01') > now() - interval '1 day') DESC, random()"
    volumes = [locked._like(d["name"]) for d in storage.configured(conn) if d["name"] != top.split("/", 1)[0]]
    own = f"""SELECT path FROM items WHERE id <> %s AND size > 0 AND path LIKE %s AND NOT path LIKE ANY(%s)
              ORDER BY {order} LIMIT {LAST_WORD}"""
    each = f"""SELECT path FROM (SELECT DISTINCT ON (split_part(path, '/', 1)) path, verify_tried, verified_at FROM items
                                 WHERE id <> %s AND size > 0 AND path NOT LIKE %s ORDER BY split_part(path, '/', 1), {order}) one
               ORDER BY {order}"""
    silent = False
    for others, which in ((own, [locked._like(top) if top else "%", volumes]), (each, [locked._like(top) if top else ""])):
        tried = 0
        for r in conn.execute(others, (but, *which)).fetchall():
            full = os.path.join(config.DATA_ROOT, r["path"])
            try:
                if _drive(r["path"]).fs != drive.fs:
                    continue                    # on another drive
                with open(full, "rb", buffering=0) as f:
                    if _from_disk(f, 64 * 1024):
                        return True
                continue                        # empty by now, which says nothing
            except (FileNotFoundError, PermissionError):
                continue                        # deleted since the last scan, or not Nasby's to read: nor does that
            except OSError:
                pass
            tried += 1
            if tried >= tries:
                break
        silent = silent or tried > 0
    return False if silent else None


def _drive_answers(conn, it) -> bool:
    """After a file couldn't be read: does the drive it's on still give other files back? A drive that's pulled out
    while Nasby runs, or a share that goes away, can look for days as if all its folders and files were there, and
    reading any of them fails, just as with a damaged file. So a few others are read again. False when none can be read:
    then it isn't this file, and it's written down of the drive (_drives). True too when there's no other to try."""
    drive, top = _drive(it["path"]), it["path"].split("/", 1)[0] if "/" in it["path"] else ""
    if time.time() - _silent.get((drive.fs, top), 0) < 600:     # found out for the file before this one
        return False
    if _gives_back(conn, drive, top, it["id"]) is not False:
        return True
    _silent[(drive.fs, top)] = time.time()
    if drive.name not in _silences(conn):
        now = datetime.now(timezone.utc)
        _write_down(conn, drive.name, (now, now))
    return False


# ---------------------------------------------------------------- a whole drive that gives nothing back
def _silences(conn) -> dict[str, tuple[datetime, datetime]]:
    """The drives that gave nothing back when they were last asked: since when, and when that was."""
    try:
        v = json.loads(db.get_state(conn, "integrity_silent") or "{}")
        return {str(name): (datetime.fromisoformat(since), datetime.fromisoformat(last)) for name, (since, last) in v.items()}
    except (ValueError, TypeError, AttributeError):
        return {}


def _write_down(conn, name: str, when: tuple[datetime, datetime] | None) -> None:
    all_ = {k: v for k, v in _silences(conn).items() if k != name} | ({name: when} if when else {})
    db.set_state(conn, "integrity_silent", json.dumps({k: [t.isoformat() for t in v] for k, v in all_.items()}) if all_ else None)


def _named(name: str) -> str:
    return f"“{name}”" if name else "the main folder's drive"


def _ask(conn, name: str, tries: int = 3) -> bool | None:
    """Does this drive give files back? None when it isn't for Nasby to say that it's failing if it doesn't. A share can be away
    for a while: the other computer is off. A drive that was pulled out can still show its folders here, since Nasby keeps what
    it was started with, but the NAS itself has let go of it. And one that was taken off the list has no files any more."""
    from . import storage
    drive = _drive(os.path.join(name, "."))
    if drive.name != name or not drive.disk or name.split("/", 1)[0] in storage.offline(conn):
        return None
    has = {m["majmin"] for m in storage.parse_mountinfo(storage._file("mountinfo") or "")}
    if has and drive.number and drive.number not in has:
        return None
    return _gives_back(conn, drive, name, tries=tries)


def _over(conn, name: str, reads: bool | None) -> None:
    """There's nothing to say of this drive any more: it gives its files back, or it isn't there."""
    _write_down(conn, name, None)
    was = conn.execute("UPDATE integrity_issues SET resolved = %s, resolved_at = now() WHERE item_id IS NULL AND path = %s AND resolved IS NULL RETURNING id",
                       ("sound" if reads else "gone", name)).fetchall()
    if was and reads:
        activity.log("system", f"The bit-rot check can read what's on {_named(name)} again", conn=conn, who="")


def _drives(conn) -> None:
    """The drives that gave nothing back are asked again every hour: their files have another turn only after a day. When
    one gave nothing back on two days running, that's a problem of the drive itself. It has no file (item_id), and is open
    until a file on it can be read, or the drive isn't there any more."""
    from . import storage
    now, was = datetime.now(timezone.utc), _silences(conn)
    told = {r["path"] for r in conn.execute("SELECT path FROM integrity_issues WHERE item_id IS NULL AND resolved IS NULL").fetchall()}
    if storage.unsure(storage.configured(conn)):
        return                                      # Nasby has just started: for a moment, all added drives count as not there
    for name in sorted({*was, *told}):
        since, last = was.get(name, (now, now - timedelta(days=1)))
        if now - last < timedelta(hours=1):
            continue
        if now - last > timedelta(days=2):          # nobody asked in between: the NAS was off, say
            since = now
        tell = name not in told and now - since >= timedelta(days=1)
        reads = _ask(conn, name, LAST_WORD if tell else 1)
        if reads is not False:
            _over(conn, name, reads)
            continue
        _write_down(conn, name, (since, now))
        if tell:
            conn.execute("INSERT INTO integrity_issues (path, expected, found, found_at) VALUES (%s, '', %s, %s)", (name, UNREAD, since))
            log.warning("bit-rot check: nothing on %s can be read, though its folders still show", _named(name))


# ---------------------------------------------------------------- one file
def _read(conn, it, full, st) -> str | None:
    """The file's checksum now. UNREAD when it's there and the disk doesn't give it back, at two tries: a cable that
    sits loose makes one fail. None when it couldn't be read and that says nothing about the file itself: its drive
    was pulled out in the middle of this, Nasby may not read it any more, or it's on a share and in use there."""
    for _ in range(2):
        try:
            return extract.file_hash(full, st.st_size)
        except OSError as e:
            log.info("couldn't read %s for the bit-rot check: %s", it["path"], e)
            try:
                there = _same_stat(it, os.stat(full))
            except OSError:
                there = False
            if not there or isinstance(e, PermissionError) or e.errno in (errno.EBUSY, errno.ETXTBSY) or not _drive_answers(conn, it):
                return None
    return UNREAD


def _later(conn, it, said: str) -> str:
    """It couldn't be checked now, or isn't what it should be: it's looked at again in a day (_due)."""
    conn.execute("UPDATE items SET verify_tried = now() WHERE id = %s", (it["id"],))
    return said


def check_one(conn, it) -> str:
    """'ok', 'changed' (an ordinary edit: the scanner reads it again), 'gone', 'bad' (it changed without its date
    changing) or 'unreadable' (it's there, and the disk doesn't give it back)."""
    full = os.path.join(config.DATA_ROOT, it["path"])
    try:
        st = os.stat(full)
    except OSError as e:
        if not isinstance(e, (FileNotFoundError, NotADirectoryError, PermissionError)):
            _drive_answers(conn, it)        # a drive that fails can give an error for that already
        return _later(conn, it, "gone")
    if not _same_stat(it, st):
        return _later(conn, it, "changed")
    now = _read(conn, it, full, st)
    was = conn.execute("SELECT id, expected, found FROM integrity_issues WHERE item_id = %s AND resolved IS NULL", (it["id"],)).fetchone()
    if not now:
        # It isn't checked, and is tried again in a day. One that's there and can't be read is a problem like one that
        # changed: reported once, and open until it reads again or its good copy is put back.
        if now == UNREAD and not was:
            conn.execute("INSERT INTO integrity_issues (item_id, path, expected, found, size) VALUES (%s, %s, %s, %s, %s)",
                         (it["id"], it["path"], it["hash"], UNREAD, it["size"]))
            log.warning("bit-rot check: %s is there and the disk doesn't give it back", it["path"])
        return _later(conn, it, "gone" if now is None else "unreadable")        # its row last, as in accept
    if now == it["hash"]:
        # A problem is over when the file is what it was again: put right from a backup with its date kept, or the disk
        # gives it back. Not when it was only saved anew since, so that the index has what's in it now: that can be the
        # damage under another date, and whether it's fine is for a person to say.
        if was and (was["found"] == UNREAD or was["expected"] == now):
            conn.execute("UPDATE integrity_issues SET resolved = 'sound', resolved_at = now() WHERE id = %s", (was["id"],))
            activity.log("system", f"The bit-rot check found {it['path']} as it should be again", conn=conn, who="")
        conn.execute("UPDATE items SET verified_at = now(), verify_tried = NULL WHERE id = %s", (it["id"],))      # its row last, as in accept
        return "ok"
    # Same size and date, different contents. Report it once (it stays open until you say).
    if not was:
        conn.execute("INSERT INTO integrity_issues (item_id, path, expected, found, size) VALUES (%s, %s, %s, %s, %s)",
                     (it["id"], it["path"], it["hash"], now, it["size"]))
        log.warning("bit-rot check: %s changed without its date changing", it["path"])
    elif was["found"] == UNREAD:                # it reads again, and isn't what it was
        conn.execute("UPDATE integrity_issues SET found = %s WHERE id = %s", (now, was["id"]))
    return _later(conn, it, "bad")              # it isn't checked while it's damaged: looked at again tomorrow, it may have been put right


def run_batch(conn, budget_s=60.0) -> int:
    """Check due files for up to budget_s seconds, pausing so reading stays near READ_MB_S."""
    if config.INTEGRITY_DAYS <= 0:
        return 0
    from . import tasks
    _drives(conn)
    start, read, n = time.time(), 0, 0
    for it in due(conn):
        if time.time() - start > budget_s:
            break
        tasks.note(it["path"])
        check_one(conn, it)
        n += 1
        read += min(it["size"], extract.FULL_HASH_LIMIT if it["size"] <= extract.FULL_HASH_LIMIT else 3 * extract.CHUNK)
        ahead = read / (READ_MB_S * 1024 * 1024) - (time.time() - start)
        if ahead > 0:
            time.sleep(min(ahead, 5))
    if n:
        db.set_state(conn, "integrity_last", datetime.now(timezone.utc).isoformat())
    return n


def loop():
    """The worker's thread for it."""
    time.sleep(120)
    conn = db.reconnect()
    while True:
        try:
            config.refresh(conn)
            from . import tasks
            n = tasks.run("verify", run_batch, conn)
        except Exception as e:
            log.exception("bit-rot check: %s", e)
            n = 0
            conn = db.reconnect(conn)
        time.sleep(30 if n else 600)


def new_issues(conn, since_id: int) -> list[dict[str, Any]]:
    return conn.execute("SELECT id, item_id, path, found FROM integrity_issues WHERE resolved IS NULL AND id > %s ORDER BY id", (since_id,)).fetchall()


def alerts(new: list[dict[str, Any]]) -> list[tuple[str, str, str, str, str]]:
    """What's told of these new problems (new_issues): of a whole drive, of the files that changed, and of those that can't be read."""
    out = [("A drive can't be read", f"Nothing on {_named(g['path'])} could be read, yesterday or today, though its folders still show. "
            "If it wasn't unplugged, the drive or its cable is failing. See Status.", "#/status", "disk", "high") for g in new if g["item_id"] is None]
    for unread in (False, True):
        rows = [g for g in new if g["item_id"] is not None and (g["found"] == UNREAD) == unread]
        if not rows:
            continue
        what = rows[0]["path"] if len(rows) == 1 else f"{len(rows)} files, starting with {rows[0]['path']}"
        if unread:
            out.append(("A file can't be read", f"{what}{' is' if len(rows) == 1 else ', are'} there but can't be read: the disk gives an error "
                        "instead. That's a sign of a failing disk. See Status.", "#/status", "disk", "high"))
        else:
            out.append(("A file changed by itself", f"{what} changed without being saved (same size and date). "
                        "That's a sign of a failing disk or memory. See Status.", "#/status", "disk", "high"))
    return out


# ---------------------------------------------------------------- the API
@router.get("/api/integrity")
def status():
    """How far the check has got, and what it found."""
    with db.connect() as c:
        which, values = _due(c)
        s = c.execute(f"""SELECT count(*) AS files,
                                  count(*) FILTER (WHERE verified_at > now() - make_interval(days => %s)) AS checked,
                                  count(*) FILTER (WHERE {which}) AS due
                           FROM items WHERE status = 'done' AND hash IS NOT NULL AND size > 0""",
                      (max(1, config.INTEGRITY_DAYS), *values)).fetchone()
        # unreadable: the file is there and the disk doesn't give it back (the others changed without their date changing).
        # drive: it's a whole drive. One that was locked or taken off the list since, so that none of its files is known, isn't named
        issues = c.execute("""SELECT g.id, g.item_id, g.path, g.size, g.found_at, g.found = %s AS unreadable, g.item_id IS NULL AS drive,
                                     EXISTS (SELECT 1 FROM file_versions v WHERE v.item_id = g.item_id AND v.hash = g.expected) AS has_good_copy
                              FROM integrity_issues g WHERE g.resolved IS NULL
                                AND (g.item_id IS NOT NULL OR g.path = '' OR EXISTS (SELECT 1 FROM items i WHERE starts_with(i.path, g.path || '/')))
                              ORDER BY g.found_at DESC LIMIT 500""", (UNREAD,)).fetchall()
        marked = sensitive.places(c)            # a damaged one is still told of, without its name to an account that hides it
        for g in issues:
            if g["drive"]:
                g["path"] = f"Everything on {_named(g['path'])}"
            elif g["path"] in marked:
                g["path"] = sensitive.A_MARKED_ONE.capitalize()
        last = db.get_state(c, "integrity_last")
        fixed = c.execute("SELECT count(*) AS n FROM integrity_issues WHERE resolved IS NOT NULL").fetchone()["n"]
    return {"on": config.INTEGRITY_DAYS > 0, "days": config.INTEGRITY_DAYS, "files": s["files"], "checked": s["checked"],
            "due": s["due"], "last": last, "issues": issues, "resolved": fixed}


def _issue(c, iid):
    g = c.execute("SELECT * FROM integrity_issues WHERE id = %s AND resolved IS NULL", (iid,)).fetchone()
    if not g:
        raise HTTPException(404, "no such problem (or it's already sorted out)")
    return g


def _holds(it, found: str) -> str | None:
    """The checksum of what a file holds now, which needn't be what the check `found` in it: it may have been put
    right since, from your own backup. By the old answer the good file would count as a copy of a damaged one.
    None when it was saved again since the index last saw it: then it's read again anyway."""
    full = os.path.join(config.DATA_ROOT, it["path"])
    try:
        st = os.stat(full)
        return extract.file_hash(full, st.st_size) if it["hash"] and _same_stat(it, st) else None
    except OSError:
        return found                    # it can't be read right now


@router.post("/api/integrity/{iid}/accept")
def accept(iid: int, request: Request):
    """It's fine: you changed the file with something that kept its date, or put it right yourself. What it
    holds now is what it's checked against from here on. Not a file that still can't be read: nobody knows what
    that holds, and settled it would be a good copy again for Duplicates. Of a whole drive: it's asked again."""
    from . import scanner, storage
    with db.connect() as c:
        g = _issue(c, iid)
        if g["item_id"] is None:
            if storage.unsure(storage.configured(c)):       # as in _drives
                raise HTTPException(409, "Nasby has just started, and is still finding out which drives are there. Look again in a few minutes.")
            reads = _ask(c, g["path"])
            if reads is False:
                raise HTTPException(409, f"What's on {_named(g['path'])} still can't be read. Check the drive and its cable: the problem goes by itself "
                                         "once a file on it can be read again.")
            _over(c, g["path"], reads)
            return {"ok": True}
        it = c.execute("SELECT path, size, mtime, hash FROM items WHERE id = %s", (g["item_id"],)).fetchone()
        now = _holds(it, g["found"])
        if now == UNREAD:
            raise HTTPException(409, "This file still can't be read, so it can't be taken as it is. Put a good copy in its place, from your "
                                     "own backup if Nasby has none: the problem goes by itself once the file can be read again.")
        # Other contents are read and looked at anew, as after a scan that finds a file changed (scanner.CHANGED):
        # what it says, what it looks like, who is on it and whether it's sensitive. What a person said by hand stays.
        if now and now != it["hash"]:
            c.execute(f"""UPDATE items SET hash = %s, status = 'new', phash = NULL, faces_checked = false, changed_at = now(), updated_at = now(),
                          sensitive = {scanner.AGAIN[0].format(t="items")}, sensitive_by = {scanner.AGAIN[1].format(t="items")}
                          WHERE id = %s""", (now, g["item_id"]))
        c.execute("UPDATE integrity_issues SET resolved = 'accepted', resolved_at = now() WHERE id = %s", (iid,))
        # a file's row last: the lists it was left out of (Duplicates') are kept until one of those changes (memo)
        c.execute("UPDATE items SET verified_at = now(), verify_tried = NULL WHERE id = %s", (g["item_id"],))
    activity.log("system", f"Marked {g['path']} as changed on purpose", request)
    return {"ok": True}


@router.post("/api/integrity/{iid}/restore")
def restore(iid: int, request: Request):
    """Put back the copy Nasby kept of the file as it was (an earlier version with the expected contents)."""
    from . import versions
    with db.connect() as c:
        g = _issue(c, iid)
        v = c.execute("SELECT id FROM file_versions WHERE item_id = %s AND hash = %s", (g["item_id"], g["expected"])).fetchone()
        if not v:
            raise HTTPException(409, "Nasby doesn't have a good copy of this file. Restore it from your own backup.")
        versions.restore_version(c, g["item_id"], v["id"])
        c.execute("UPDATE integrity_issues SET resolved = 'restored', resolved_at = now() WHERE id = %s", (iid,))
        c.execute("UPDATE items SET verified_at = now(), verify_tried = NULL WHERE id = %s", (g["item_id"],))      # last, as in accept
    activity.log("system", f"Restored the good copy of {g['path']}", request)
    return {"ok": True}
