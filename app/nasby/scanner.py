"""Walks the NAS and keeps the items table in step with what's on disk."""
import contextlib
import fnmatch
import hashlib
import json
import logging
import os
import posixpath
import re
import stat
import time
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from . import appfiles, config, own, tasks

log = logging.getLogger("nasby.scanner")


# Nasby's own, at the top of the main folder: the Trash, and the originals of scans made searchable. Only there: a
# folder of that name further down, or at the top of an added drive, is somebody's own, like any other.
ALWAYS_SKIP = {"_to_delete", "_originals"}

# Where a NAS keeps its own things inside a volume (Docker's storage, installed apps, snapshots, recycle
# bins, thumbnail caches): never your files, and Docker's holds whole system images, a million files of them.
# Left out wherever they are, whatever the "leave out" settings say.
# The recycle bins: what was deleted over the network from a private or a locked folder lies in its share's bin,
# outside that folder. .recycle is the name Samba gives it (OpenMediaVault, TrueNAS), .Recycle.Bin is Unraid's.
SYSTEM_DIRS = {"@docker", "@appstore", "@appdata", "@apphome", "@appconf", "@apptemp", "@appshare", "@database", "@tmp", "@eaDir", "@sharesnap", "@S2S",
               "@synologydrive", "@SynoDrive", "@img_bkp_cache", "@Recycle", "#recycle", ".recycle", ".Recycle.Bin", "#snapshot", ".snapshots", ".@__thumb",
               ".qpkg", ".@qsys", "lost+found", "$RECYCLE.BIN", "System Volume Information", ".zfs", "overlay2", ".fscrypt"}
AT_KEPT = {"@home", "@homes"}             # at the top of a volume every other "@…" folder is the system's too
# Not files at all: the kernel's and containers' own views, which can show up inside a volume through Docker's storage
PSEUDO_FS = {"proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "ramfs", "cgroup", "cgroup2", "overlay", "squashfs", "mqueue", "debugfs", "tracefs", "securityfs",
             "pstore", "bpf", "fusectl", "configfs", "hugetlbfs", "autofs", "binfmt_misc", "nsfs", "efivarfs", "rpc_pipefs", "selinuxfs"}
_pseudo: tuple[float, frozenset[str]] = (0.0, frozenset())
# What Nasby writes under a hidden name until all of it is there: an upload, an email's attachment, a version that's put back,
# a document from the editor (with eight letters of tempfile's own), a copy from another drive (with the number of its note:
# organize.TMP), the folder a scan is made searchable in, and the one an archive is unpacked in. Stopped in the middle, it leaves that behind, where no list has it.
HIDDEN = ".nasby-"              # what Nasby writes under a hidden name: left out of scans, lists, copies and archives
# Up to 0.26.0 an attachment was called what it was going to be called, with .part after it
UNFINISHED = re.compile(re.escape(HIDDEN) + r"(?:(upload|mail|restore|edit|binder|unpack)-[a-z0-9_]{8}|\d{4}-\d\d-\d\d .+\.(part)|moving-\d+|(?!versions)[a-z0-9_]{8})")


_excluded_for: tuple[tuple[str, ...], re.Pattern[str] | None] = ((), None)


def _excluded_pattern(patterns: Iterable[str]) -> re.Pattern[str] | None:
    """The exclude list as one compiled pattern, made again only when the list changes. None for an empty list: joined
    up, nothing at all would be a pattern that matches every name."""
    global _excluded_for
    key = tuple(patterns)
    made = _excluded_for
    if made[0] != key:
        made = _excluded_for = (key, re.compile("|".join(fnmatch.translate(p) for p in key)) if key else None)
    return made[1]


def excluded(name):
    """Is it left out for its name, wherever it is? (What's Nasby's own only at the top: system_here.)"""
    rx = _excluded_pattern(config.EXCLUDE)
    return name in SYSTEM_DIRS or name.startswith(HIDDEN) or (rx is not None and rx.match(name) is not None)


def is_text(name: str) -> bool:
    """A name on the disk can be any bytes: an old computer's "café" isn't text today, and neither the database nor an answer to a
    browser takes it. So a scan passes such a file or folder by, and says so (odd_names), and the lists made from the disk leave it out."""
    try:
        name.encode()
    except UnicodeEncodeError:
        return False
    return True


def system_top(name: str) -> bool:
    """A folder at the top of a volume that's the NAS's own."""
    return name.startswith("@") and name not in AT_KEPT


def system_here(parent: str, name: str, volumes) -> bool:
    """Is the folder `name` inside `parent` (relative to the files; "" is the top) the NAS's own, or Nasby's? For the
    places that list folders from disk (Browse, the folders offered for filing), so they agree with scans."""
    top = parent in ("", ".")
    return name in SYSTEM_DIRS or (top and name in ALWAYS_SKIP) or (system_top(name) and (top or parent in volumes))


def pseudo_mounts() -> frozenset[str]:
    """Places under the files that aren't a disk's files (this container's /proc/self/mountinfo)."""
    global _pseudo
    if time.time() - _pseudo[0] < 60:
        return _pseudo[1]
    out, base = set(), config.DATA_ROOT.rstrip("/") + "/"
    try:
        with open("/proc/self/mountinfo", errors="surrogateescape") as f:           # a disk's name can be any bytes too (is_text)
            for ln in f:
                left, _, right = ln.partition(" - ")
                mp = left.split(" ")[4].replace("\\040", " ") if len(left.split(" ")) > 4 else ""
                if mp.startswith(base) and right.split(" ")[0] in PSEUDO_FS:
                    out.add(mp)
    except OSError:
        pass
    _pseudo = (time.time(), frozenset(out))
    return _pseudo[1]


def walk(root, skip_paths=(), volumes=(), twice=None, unread=None, locks: "Locks | None" = None, left=None,
         sorter: appfiles.Sorter | None = None):
    """Files under root. skip_paths: folders (relative to DATA_ROOT) to leave out entirely, like
    locked folders. volumes: the names of the volumes added beside the main folder, in their order.
    twice: a set that is given the places where a folder that's indexed already turns up again: the main
    folder inside one of those volumes (on a UGREEN /home is a part of /volume2, on a Synology
    /volume1/homes), a volume inside another, or one that's in under two names. It's the same folder
    by another road, so it isn't walked, or everything in it would be indexed twice.
    locks: the locked folders (skip_paths has them too). One of them can turn up again as well, also in the main folder,
    and is as shut there as where it was locked: that place is given in twice too, and isn't walked. Nor is one that was
    renamed or moved over the network: it's locked where it is now, before anything in it is read.
    unread: a dict that is given what couldn't be read, each with why: a folder that couldn't be listed (its
    rights were changed, a share or a failing disk didn't answer), a file that couldn't be looked at. Passed
    over without a word, all that's in there would look deleted to whoever asked for the files. And what has a
    name that isn't text (NO_TEXT), which is passed by.
    left: a set that is given where something of Nasby's own is that isn't finished (UNFINISHED). Nor is that among the files.
    sorter: takes out programs' own folders and files (appfiles.py)."""
    base = config.DATA_ROOT
    if own.within(root):
        return
    pseudo, ours = pseudo_mounts(), {"state", posixpath.basename(os.path.normpath(config.env("BACKUP_DIR", "backups")))}
    first, looks = _firsts(volumes, skip_paths), bool(locks and (locks.at or locks.marks))

    def again(rel: str) -> bool:
        """Is this folder a locked one at a second place? Or, a volume or one inside a volume, indexed already under another name?"""
        full, top = os.path.join(base, rel), rel.split("/")[0]
        try:
            st = os.stat(full)
        except OSError:
            return False
        # by a link nobody goes in there anyway, so the folder that it's in isn't shut for it. One from a drive to a locked drive counts as ever
        if locks and (f := locks.leads(rel, st)) and (top in volumes and f in volumes or not os.path.islink(full)):
            locks.met[rel] = f
        elif locks and locks.moved(rel, st):
            return True
        # not when it's only like the top of its own volume: some drivers give all folders of a drive one number
        elif top not in volumes or first.get((st.st_dev, st.st_ino), top) == top:
            return False
        if twice is not None:
            twice.add(rel)
        return True

    def unreadable(at: str, why: str) -> None:
        if unread is not None:
            rel = os.path.relpath(at, base).replace(os.sep, "/")
            unread["" if rel == "." else rel] = why

    def missed(e: OSError) -> None:
        """A folder that couldn't be listed, or a file that couldn't be looked at. Not one that isn't there any more:
        that was deleted while the walk was on its way."""
        if not isinstance(e, (FileNotFoundError, NotADirectoryError)):
            unreadable(e.filename if isinstance(e.filename, str) else root, e.strerror or str(e))  # no telling where: nothing under root is sure then
    start = os.path.relpath(root, base).replace(os.sep, "/").split("/")
    way = [] if start == ["."] else ["/".join(start[:n + 1]) for n in range(len(start))]
    if any(p in skip_paths or (looks or start[0] in volumes) and again(p) for p in way):
        return
    for dirpath, dirnames, filenames in os.walk(root, onerror=missed):
        tasks.beat()                        # a long first scan is still work getting done
        there = set(dirnames)
        # Nasby's own folder, whatever is left out in Settings (own.py). Asked of the few that can be it, by a folder it has
        if not ours.isdisjoint(there):
            if "state" in there and own.within(os.path.join(dirpath, "state")):
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in ours or not own.within(os.path.join(dirpath, d))]
        if skip_paths:                      # first of all: a volume that's locked or unplugged is left out for that, not for being met again
            rel = os.path.relpath(dirpath, base)
            dirnames[:] = [d for d in dirnames if os.path.normpath(os.path.join(rel, d)).replace(os.sep, "/") not in skip_paths]
        if left is not None:
            left.update(os.path.relpath(os.path.join(dirpath, n), base) for n in (*dirnames, *filenames) if UNFINISHED.fullmatch(n))
        dirnames[:] = [d for d in dirnames if not excluded(d) and not config.library_dir(d)]
        if dirpath == base or (os.path.dirname(dirpath) == base and os.path.basename(dirpath) in volumes):
            dirnames[:] = [d for d in dirnames if not system_top(d)]
        if dirpath == base:                 # a file of such a name too: it's in the way of the Trash, or of the originals
            dirnames[:] = [d for d in dirnames if d not in ALWAYS_SKIP]
            filenames = [f for f in filenames if f not in ALWAYS_SKIP]
        if pseudo:
            dirnames[:] = [d for d in dirnames if os.path.join(dirpath, d) not in pseudo]
        if volumes or looks:                # after what's left out by its name: this asks the disk, which costs nothing of a folder that's gone into next
            here = "" if dirpath == base else os.path.relpath(dirpath, base).replace(os.sep, "/") + "/"
            beside = here.split("/")[0] in volumes
            if looks or beside or not here:
                dirnames[:] = [d for d in dirnames if not ((looks or beside or d in volumes) and is_text(d) and again(here + d))]
        if sorter:
            rel = os.path.relpath(dirpath, base).replace(os.sep, "/")
            dirnames[:], filenames = sorter.sort("" if rel == "." else rel, dirnames, filenames, there)
        for d in [d for d in dirnames if not is_text(d)]:           # after what's left out for another reason: nobody needs to hear of that
            dirnames.remove(d)
            unreadable(os.path.join(dirpath, d), NO_TEXT)
        for f in filenames:
            if excluded(f):
                continue
            full = os.path.join(dirpath, f)
            if not is_text(f):
                unreadable(full, NO_TEXT)
                continue
            try:
                st = os.stat(full, follow_symlinks=False)
            except OSError as e:
                missed(e)
                continue
            if stat.S_ISREG(st.st_mode):
                yield full, st
            elif stat.S_ISDIR(st.st_mode):  # a folder among the files: the disk couldn't say what it was when it was listed, so nothing went into it
                unreadable(full, "the disk couldn't say whether it's a folder")


def _number(rel: str) -> tuple[int, int] | None:
    """A folder's number on the disk, by which it's known at whatever place it's shown ("" is the main one). None when it isn't there."""
    try:
        st = os.stat(os.path.join(config.DATA_ROOT, rel) if rel else config.DATA_ROOT)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _firsts(volumes, skip_paths) -> dict[tuple[int, int], str]:
    """The folders indexed as what they are, by their numbers on the disk: the main one (""), and the volumes (see walk)."""
    first: dict[tuple[int, int], str] = {}
    for name in ("", *volumes):
        if name and (name in skip_paths or excluded(name) or config.library_dir(name)):
            continue                                # left out itself: another road to it is the only one then
        if at := _number(name):
            first.setdefault(at, name)
    return first


class Locks:
    """The locked folders by their numbers on the disk, to know one of them where the NAS shows it at a second place: a drive that's in
    under two names, or is a folder of another drive too, or a folder that's mounted once more (home folders, say). What's locked at the
    one is as shut at the other."""

    def __init__(self, conn, look: bool = True) -> None:
        """Without `look`, the disks aren't asked where the locked folders are now: one that sleeps would be woken by that."""
        from . import locked, storage
        self.conn, self.folders = conn, locked.folders(conn)
        self.volumes = [d["name"] for d in storage.configured(conn)]
        self.noted = _noted_roads(conn) if self.folders else {}
        self.met: dict[str, str] = {}           # the second places that a walk came by, each with the locked folder it is
        # The folders that were locked, by their numbers (locked.mark): each with its lock, its device, when it was made and what was in it
        self.marks: dict[int, list[tuple[str, int, int, set[str]]]] = {}
        noted = locked.marks(conn)
        self.scanned = noted["at"]              # the end of the last full scan
        for f in self.folders:
            for dev, n, at, has in noted["of"].get(f, []):
                self.marks.setdefault(n, []).append((f, dev, at, set(has)))
        self.at: dict[tuple[int, int], str] = {}
        main = _number("") if look and self.folders else None
        for f in dict.fromkeys([*(v for v in self.volumes if locked.is_locked(None, v, self.folders)), *self.folders]) if look else ():
            here = _number(f)
            # Some drivers give all folders of a drive one number: then it says nothing about any of them. And a link that's in its place
            # by now leads to some other folder, which nobody locked: else its lock would have gone along (locked.follow)
            if here and here != main and (f in self.volumes or here != _number(posixpath.dirname(f)) and not os.path.islink(os.path.join(config.DATA_ROOT, f))):
                self.at.setdefault(here, f)

    def leads(self, rel: str, st: os.stat_result | None = None) -> str | None:
        """The locked folder that the one at this path is, too. None as a rule, and for the locked one itself and what's in it. Of two drives
        the number says so. Of folders the same things have to be in both as well: some drivers give out a number more than once.
        And "" for a road from before that was written down with the locked drive it leads to (_noted_roads)."""
        at = (st.st_dev, st.st_ino) if st else _number(rel)
        f = self.at.get(at) if at else None
        if f and not f"{rel}/".startswith(f + "/") and (f in self.volumes and rel.split("/")[0] in self.volumes or _same_things(rel, f)):
            return f
        # What was a road stays one while there's nothing to compare. The locked drive may be off the list in Settings by now, and have left
        # an empty folder: its lock is still on, and holds for the drive's other road until the owner takes it off
        was = self.noted.get(rel)
        if was is not None and any(map(self._bare, (rel, *([was] if was in self.folders else [] if was else self.folders)))):
            return was
        return None

    def moved(self, rel: str, st: os.stat_result) -> bool:
        """Is this a locked folder that was renamed, or moved to another place on its disk, over the network? Then it's locked here
        too from now on (locked.along). The number says so, and when it was made: a number is given out again once its folder is
        deleted. But no folder that Nasby listed files in by the end of the last full scan, which are still there: that one was looked at."""
        from . import locked

        def it(at: str, now: os.stat_result) -> bool:
            """Is the one at this place, which has the number, the one that was locked? Where the disk doesn't say when it was made, by something in
            it that was in that one. By half of it when the disk itself has another number since the NAS was started."""
            if born and (here := locked.made(at, now)):
                return here == born
            same = len(had.intersection(locked.things(at, now.st_ino)))
            return same > 0 if dev == now.st_dev else 0 < len(had) <= 2 * same
        for f, dev, born, had in self.marks.get(st.st_ino, ()):
            if rel in self.volumes or os.path.islink(os.path.join(config.DATA_ROOT, rel)):
                continue
            with contextlib.suppress(OSError):
                own = os.lstat(os.path.join(config.DATA_ROOT, f))
                if (own.st_dev, own.st_ino) == (st.st_dev, st.st_ino) or own.st_ino == st.st_ino and it(f, own):
                    continue                    # that one is where it was locked
            if it(rel, st) and not self._listed(rel) and locked.along(self.conn, f, rel):
                self.folders, self.at[(st.st_dev, st.st_ino)] = locked.folders(self.conn), rel
                return True
        return False

    def _listed(self, rel: str) -> bool:
        """Did the last full scan know files in this folder that are there, as they were?"""
        from . import locked
        rows = self.conn.execute("SELECT path, size, mtime FROM items WHERE path LIKE %s AND seen_at <= %s LIMIT 200", (locked._like(rel), self.scanned)).fetchall()
        for r in rows:
            with contextlib.suppress(OSError):
                st = os.lstat(os.path.join(config.DATA_ROOT, r["path"]))
                if st.st_size == r["size"] and r["mtime"] and abs(st.st_mtime - r["mtime"].timestamp()) < 2:
                    return True
        return False

    def _bare(self, rel: str) -> bool:
        """Is nothing at this place that could be told from another folder? It's gone, or empty, or on a drive that isn't connected."""
        from . import accounts, storage
        try:
            there = any(not excluded(name) for name in os.listdir(os.path.join(config.DATA_ROOT, rel)))
        except OSError:
            return True
        return not there or accounts._in(rel, storage.offline(self.conn))


def _same_things(a: str, b: str) -> bool:
    """Do these two folders have the same things in them, and anything at all? Looked at again when not: a file may have come or gone
    between the two looks."""
    here, there = (os.path.join(config.DATA_ROOT, rel) for rel in (a, b))
    try:
        for _ in range(3):
            names = set(os.listdir(here))
            if names == set(os.listdir(there)):
                return bool(names)
            if names == set(os.listdir(here)):
                break
    except OSError:
        pass
    return False


def known_as(conn, rel: str) -> str:
    """The path that a place is indexed by ("" for the main folder itself). By way of an added volume that has the main folder
    inside it, or another volume, it's the same place, and somebody's private one, locked or Nasby's own there as well: asked
    for as Volume2/@home/me/Users/Dad it's Users/Dad. The disk is asked, and not what the last scan met (main_twice): the
    volume may have been added since. And a locked folder that the NAS shows at a second place is the one that was locked: in the main
    folder the disk is asked about those places only that a scan came by (locked_roads), not about every folder on the way."""
    from . import accounts, locked, storage
    volumes, roads = [d["name"] for d in storage.configured(conn)], locked_roads(conn)
    if rel.split("/")[0] not in volumes and not accounts._in(rel, roads):
        return accounts.among_homes(rel)
    locks = Locks(conn)
    first = _firsts(volumes, {*locks.folders, *config.EXCLUDE_FOLDERS})
    while not locked.is_locked(None, rel, locks.folders):
        parts = rel.split("/")
        for n in range(len(parts), 0, -1):          # the last one on the way that's indexed as something else (as again() in walk tells)
            here = "/".join(parts[:n])
            if parts[0] not in volumes and here not in roads:
                continue
            try:
                st = os.stat(os.path.join(config.DATA_ROOT, here))
            except OSError:
                continue                            # not there, or not yet: it may be about to be made
            own = locks.leads(here, st) or (first.get((st.st_dev, st.st_ino)) if parts[0] in volumes else None)
            if own is not None and own != parts[0]:
                rel = "/".join([own, *parts[n:]]).strip("/")
                break
        else:
            break
    return accounts.among_homes(rel)


# One file, added or looked at again outside a scan. seen_at is the database's own time, as for everything
# else that touches a file while a scan may be running: the scan tells by it what to leave alone (see scan).
# What was known of a file's contents goes when it changed: its checksum, and what a photo looked like (phash).
# Another picture may have been saved under a photo's name, so its faces are looked for again, and whether it's
# sensitive is asked again (AGAIN): what a person said of it by hand stays, and so does the AI's mark until the
# picture has been looked at ('changed'). Not known counts as not sensitive, and a marked photo that was only
# turned or cropped would be shown meanwhile to the accounts that are to be spared it.
AGAIN = ("CASE WHEN {t}.sensitive_by = 'you' OR {t}.sensitive THEN {t}.sensitive END",
         "CASE WHEN {t}.sensitive_by = 'you' THEN 'you' WHEN {t}.sensitive THEN 'changed' END")
UPSERT = """
INSERT INTO items (path, name, ext, size, mtime, seen_at)
VALUES (%s, %s, %s, %s, %s, now())
ON CONFLICT (path) DO UPDATE SET
    seen_at = EXCLUDED.seen_at,
    status = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                    OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                  THEN 'new' ELSE items.status END,
    hash   = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                    OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                  THEN NULL ELSE items.hash END,
    phash  = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                    OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                  THEN NULL ELSE items.phash END,
    changed_at = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                        OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                      THEN now() ELSE items.changed_at END,
    sensitive = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                       OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                     THEN """ + AGAIN[0].format(t="items") + """ ELSE items.sensitive END,
    sensitive_by = CASE WHEN items.size IS DISTINCT FROM EXCLUDED.size
                          OR items.mtime IS DISTINCT FROM EXCLUDED.mtime
                        THEN """ + AGAIN[1].format(t="items") + """ ELSE items.sensitive_by END,
    faces_checked = items.faces_checked AND items.size IS NOT DISTINCT FROM EXCLUDED.size
                                        AND items.mtime IS NOT DISTINCT FROM EXCLUDED.mtime,
    size = EXCLUDED.size,
    mtime = EXCLUDED.mtime,
    updated_at = now()
"""

# A scan only writes what's new or changed. It used to touch every row on every pass (to mark it seen),
# which on a library of 200,000 files meant rewriting all of them, and about 800 MB of the database's log,
# each time, to say nothing had happened. What it saw is kept in a scratch table for the length of the
# scan instead, and what's missing from that is what's gone.
CHANGED = """
UPDATE items i SET seen_at = %s, status = 'new', hash = NULL, phash = NULL, changed_at = now(), size = s.size, mtime = s.mtime, updated_at = now(),
                   faces_checked = false, sensitive = """ + AGAIN[0].format(t="i") + ", sensitive_by = " + AGAIN[1].format(t="i") + """
FROM unnest(%s::text[], %s::bigint[], %s::timestamptz[]) AS s(path, size, mtime)
WHERE i.path = s.path AND (i.size IS DISTINCT FROM s.size OR i.mtime IS DISTINCT FROM s.mtime)
"""
# (A file that's only just back from the Trash is added by organize.put_back, as it was: not here as a new one,
# without the mark that says it's sensitive. And one that's just being moved has a row, which follows it. Nor is a part of a
# phone's photo whose other parts are only now getting their names: photo_backup.py adds them together.)
ADDED = """
INSERT INTO items (path, name, ext, size, mtime, seen_at)
SELECT s.path, s.name, s.ext, s.size, s.mtime, %s
FROM unnest(%s::text[], %s::text[], %s::text[], %s::bigint[], %s::timestamptz[]) AS s(path, name, ext, size, mtime)
WHERE NOT EXISTS (SELECT 1 FROM items i WHERE i.path = s.path)
  AND NOT EXISTS (SELECT 1 FROM trash_kept k WHERE k.path = s.path)
  AND NOT EXISTS (SELECT 1 FROM moving m WHERE s.path IN (m.to_path, m.target) OR starts_with(s.path, m.to_path || '/'))
  AND NOT EXISTS (SELECT 1 FROM photo_sends b JOIN photo_send_parts p ON p.send = b.id WHERE b.state = 'placing' AND p.path = s.path)
ON CONFLICT (path) DO NOTHING
RETURNING id, path
"""
# Those of them that turn out to have left their place, untouched since: one that's being moved right now has a row that follows it.
LEFT = """
DELETE FROM items i WHERE i.id = ANY(%s) AND i.seen_at = %s
  AND NOT EXISTS (SELECT 1 FROM moving m WHERE i.path IN (m.from_path, m.target) OR starts_with(i.path, m.from_path || '/'))
"""


BATCH = 2000                # a scan writes down what it met this many files at a time


def _write(cur, start, batch) -> None:
    paths = [b[0] for b in batch]
    sizes, mtimes = [b[3] for b in batch], [b[4] for b in batch]
    cur.execute(CHANGED, (start, paths, sizes, mtimes))
    from . import sensitive
    with cur.connection.transaction():      # as in index_one: what's new beside a marked photo is listed with the mark
        cur.execute(ADDED, (start, paths, [b[1] for b in batch], [b[2] for b in batch], sizes, mtimes))
        added = [(r["id"], r["path"]) if isinstance(r, dict) else r for r in cur.fetchall()]
        if added:                           # only those: a walk meets every file there is, each time
            sensitive.pass_on(cur.connection, [path for _, path in added])
    # The walk met them up to 2,000 files ago. What was renamed, moved or trashed since has left its old place, with its row: a new one
    # there would open to nothing, and count as deleted at the next scan. Looked at after it's written, not before, so nothing slips in between
    if left := [i for i, path in added if not os.path.lexists(os.path.join(config.DATA_ROOT, path))]:
        cur.execute(LEFT, (left, start))
    cur.execute("INSERT INTO scan_seen SELECT unnest(%s::text[])", (paths,))



NEW_IMAGES_017 = (".avif", ".avifs", ".jxl", ".jfif", ".jpe", ".apng", ".hif", ".heics", ".dib", ".ico", ".tga", ".qoi", ".jp2", ".j2k")


def reread_new_images(conn):
    """Once (0.17): pictures in formats Nasby used to file as "other" (AVIF, JPEG XL...) are read
    again as photos, so they get their date, place, thumbnail and a proper description."""
    from . import db
    if db.get_state(conn, "reread_images_017"):
        return 0
    n = conn.execute("UPDATE items SET status = 'new', summary = NULL, tags = '{}', category = NULL WHERE lower(ext) = ANY(%s) AND NOT locked",
                     (list(NEW_IMAGES_017),)).rowcount
    db.set_state(conn, "reread_images_017", "1")
    if n:
        log.info("reading %d pictures again in formats newly treated as images", n)
    return n


def forget_excluded(conn):
    """Drop what's indexed inside folders now left out (Settings → Drives & folders). Not counted as
    deletions in What changed: the files are still there."""
    from . import db, locked
    n = 0
    for p in config.EXCLUDE_FOLDERS:
        n += db.delete_many(conn, "items", "path = %s OR path LIKE %s", (p, locked._like(p)))
    if n:
        log.info("left out %d files in excluded folders", n)
    return n


def forget_system(conn) -> int:
    """Once per list of system folders: drop what was indexed inside them before they were left out (a volume
    added in 0.23.1 brought Docker's storage with it). Not deletions: nothing is recorded in What changed,
    and what was recorded for them is taken back, so they don't count toward the mass-change alarm."""
    from . import db, storage
    vols = sorted(d["name"] for d in storage.configured(conn))
    sig = hashlib.sha256(json.dumps([sorted(SYSTEM_DIRS), sorted(AT_KEPT), vols]).encode()).hexdigest()[:16]
    if db.get_state(conn, "system_dirs") == sig:
        return 0
    esc = re.escape
    named = "(^|/)(" + "|".join(esc(x) for x in sorted(SYSTEM_DIRS)) + ")(/|$)"
    tops = "^(" + "|".join(["@[^/]*"] + [esc(v) + "/@[^/]*" for v in vols]) + ")(/|$)"
    kept = "^(" + "|".join(["@homes?"] + [esc(v) + "/@homes?" for v in vols]) + ")(/|$)"
    where = "(path ~ %s OR (path ~ %s AND path !~ %s))"
    n = db.delete_many(conn, "items", where, (named, tops, kept))
    db.delete_many(conn, "file_events", where, (named, tops, kept))
    db.set_state(conn, "system_dirs", sig)
    if n:
        log.info("forgot %d files inside the NAS's own system folders (Docker's storage, app data, snapshots)", n)
    return n


def forget_libraries(conn):
    """Drop what an older version indexed inside app libraries, with the filing suggestions for those
    files (pending and rejected; approved ones were moved out, so they stay). Runs at every start."""
    from . import db
    n = db.delete_many(conn, "items", "path ~* %s", (config.library_sql_regex(),))
    if n:
        log.info("forgot %d files inside app libraries (Lightroom catalogs, Photos libraries, ...)", n)
    return n


def index_one(conn, rel: str) -> int | None:
    """Add (or refresh) one file in the index right away, without waiting for the next scan;
    the worker reads and files it as usual. Its id, or None if it isn't there."""
    full = os.path.join(config.DATA_ROOT, rel)
    if own.within(full):
        return None
    try:
        st = os.stat(full)
    except OSError:
        return None
    name = os.path.basename(rel)
    ext = os.path.splitext(name)[1].lower() or None
    from . import sensitive
    with conn.transaction():        # a RAW or a clip beside a marked photo is never listed without the mark
        conn.execute(UPSERT, (rel, name, ext, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc)))
        sensitive.pass_on(conn, [rel])
    row = conn.execute("SELECT id FROM items WHERE path = %s", (rel,)).fetchone()
    return row["id"] if row else None


def _keep_yours(cur, where: str, args: list, skip, volumes) -> None:
    """Files the sorter took for a program's stay when you've done something with them: edited their
    details, put them in an album or playlist, marked them in Photos, or said when they were taken. (`where`: what this scan is about to forget.)"""
    cur.execute(f"""SELECT i.path FROM items i WHERE (i.locked OR EXISTS (SELECT 1 FROM album_items a WHERE a.item_id = i.id)
                      OR EXISTS (SELECT 1 FROM playlist_items p WHERE p.item_id = i.id)
                      OR EXISTS (SELECT 1 FROM photo_marks m WHERE m.item_id = i.id) OR i.photo_set IS NOT NULL) AND {where}""", args)
    keep = []
    for r in cur.fetchall():
        p = r["path"] if isinstance(r, dict) else r[0]
        parts = p.split("/")
        if any(excluded(x) for x in parts) or config.in_library(p) or any(p.startswith(s + "/") for s in skip) \
                or any(system_here("/".join(parts[:i]), parts[i], volumes) for i in range(len(parts) - 1)):
            continue                    # left out for another reason
        if os.path.lexists(os.path.join(config.DATA_ROOT, p)):
            keep.append(p)
    if keep:
        cur.execute("INSERT INTO scan_seen SELECT unnest(%s::text[])", (keep,))


def _on_disk(cur, where: str, args: list) -> tuple[list[str], list[str]]:
    """Of what this scan is about to forget (`where`), what's on the disk all the same. It's only left out now: programs'
    files, or what's left out in Settings. It leaves the index, but it isn't deleted: it's not in What changed, no part of
    the mass-change alarm, and no sign that the main folder isn't there (main_empty), which the first scan that leaves out
    a big backup would take it for. (But see _back_since.) And the rest, which isn't on the disk."""
    cur.execute(f"SELECT i.path FROM items i WHERE {where}", args)
    there: list[str] = []
    gone: list[str] = []
    for r in cur.fetchall():
        p = r["path"] if isinstance(r, dict) else r[0]
        (there if os.path.lexists(os.path.join(config.DATA_ROOT, p)) else gone).append(p)
    return there, gone


def _back_since(paths: list[str], skip: set[str], vols: list[str], locks: Locks | None = None) -> set[str]:
    """Of these (_on_disk), the files that nothing leaves out. They weren't there when the walk passed, and are back by now: a drive
    was slow to come up or gave back some of its folders and not the others, or folders were put aside for a moment. That can be
    all of the main folder, one folder in it, or one on a volume beside it. Only a second look tells them from what's passed by on
    purpose: at the folders at the top that such files are in, and no others, so it costs nothing when a scan left nothing out.
    What can't be read there this time isn't told apart, nor what's away again: that stays as well."""
    ours = set(paths)
    if not ours:
        return ours
    try:
        beside = {e.name for e in os.scandir(config.DATA_ROOT)} - {p.split("/")[0] for p in ours}
    except OSError:
        beside = set()
    unread: dict[str, str] = {}
    again = walk(config.DATA_ROOT, skip | beside, vols, set(), unread, locks, sorter=appfiles.Sorter(vols) if config.APP_FILES else None)
    met = {p for full, _ in again if (p := os.path.relpath(full, config.DATA_ROOT)) in ours}
    return {p for p in ours if p in met or _in_one(p, unread) or not os.path.lexists(os.path.join(config.DATA_ROOT, p))}


# Why what's known of a folder is kept though a scan found nothing in it (beside what a disk says of one that it won't list)
AWAY = "a drive or an encrypted folder of its own that isn't connected or unlocked"
EMPTY = "it came up empty"
NO_TEXT = "its name isn't text"             # and why a scan passed something by: nothing is known of that, nor can be (is_text)
EMPTY_SCANS = 2             # a folder at the top that came up empty keeps what's known of it for as many scan intervals


def mounted_inside(vols: Iterable[str]) -> set[str] | None:
    """The folders among the files that a drive of its own is mounted on right now, or an encrypted folder: by this
    container's own list of mounts. None where there's no such list. Not the volumes added beside the main folder
    (storage.offline says whether those are there), nor what isn't a disk's files (pseudo_mounts), nor what's in a folder
    that scans pass by for its name: Docker mounts one for every container that runs."""
    from . import storage
    bases = {config.DATA_ROOT.rstrip("/") + "/", os.path.realpath(config.DATA_ROOT).rstrip("/") + "/"}
    try:
        with open(storage.MOUNTS, errors="replace") as f:
            mounts = storage.parse_mountinfo(f.read())
    except OSError:
        return None
    out = set()
    for m in mounts:
        rel = next((m["mp"][len(b):].strip("/") for b in bases if m["mp"].startswith(b)), "")
        parts = rel.split("/")
        if rel and rel not in vols and m["fstype"] not in PSEUDO_FS \
                and not any(excluded(name) or system_here("/".join(parts[:n]), name, vols) for n, name in enumerate(parts)):
            out.add(rel)
    return out


def _mounts(conn) -> dict[str, str]:
    """The folders inside the files that are drives or encrypted folders of their own (note_mounts), each with the
    end of the last full scan that found it mounted."""
    from . import db
    try:
        return {str(f): str(at) for f, at in json.loads(db.get_state(conn, "mounts_inside") or "{}").items()}
    except (ValueError, AttributeError):
        return {}


def _moment(at: str | None, or_else: datetime) -> datetime:
    """A moment as it was written down, or `or_else` where there's none."""
    try:
        t = datetime.fromisoformat(at or "")
    except ValueError:
        return or_else
    return t if t.tzinfo else or_else


def _met(cur, folder: str, before: datetime) -> int:
    """How many of the files that Nasby knew in this folder `before` did the scan meet that's on? Not what has arrived
    since: with the drive away, that lands in the empty folder underneath, and says nothing about the drive's files."""
    from . import locked
    cur.execute("""SELECT count(*) AS n FROM items i WHERE i.path LIKE %s AND (i.added_at IS NULL OR i.added_at < %s)
                     AND EXISTS (SELECT 1 FROM scan_seen s WHERE s.path = i.path)""", (locked._like(folder), before))
    row = cur.fetchone()
    return row["n"] if isinstance(row, dict) else row[0]


def _elsewhere(cur, paths: list[str], began: datetime) -> bool:
    """Did the scan that began at `began` find most of these files, which aren't at their places, under other paths? As new
    ones, with the same name, size and date. A folder that was renamed or moved over the network looks like that: its
    files aren't away, and what was known at the old places goes as it always has."""
    cur.execute("""SELECT count(*) AS n FROM items o WHERE o.path = ANY(%s) AND EXISTS
                     (SELECT 1 FROM items n WHERE n.added_at >= %s AND n.name = o.name AND n.size = o.size AND n.mtime = o.mtime AND n.path <> o.path)""",
                (paths, began))
    row = cur.fetchone()
    return 2 * (row["n"] if isinstance(row, dict) else row[0]) >= len(paths)


def _seen(cur, paths: list[str]) -> None:
    """These count as met by the scan that's on."""
    for n in range(0, len(paths), 2000):
        cur.execute("INSERT INTO scan_seen SELECT unnest(%s::text[])", (paths[n:n + 2000],))


def _mounts_away(conn, cur, gone: list[str], mounted: set[str] | None, vols: list[str], began: datetime) -> dict[str, str]:
    """The drives and encrypted folders inside the files (_mounts) that aren't mounted now, of those that have files
    among `gone`: what this scan is about to forget because it isn't on the disk. An encrypted shared folder that isn't
    unlocked after a restart is an empty folder, or none, and so is a drive that's mounted inside the main folder and
    isn't connected: nothing in it is gone. It's kept until the folder is mounted again, however long that takes, and Status
    says so, with the way to have it forgotten (not_read). Unless the files that were known when it was last mounted are
    there, or one for each ten that are missing (as main_empty has it): then it's a folder like any other now, and what's
    missing was deleted. Or the files are under another path now (_elsewhere).
    `mounted`: what was when the walk began. One that came or went meanwhile wasn't there for all of it."""
    now = mounted_inside(vols)
    if mounted is None or now is None:
        return {}
    noted, out = _mounts(conn), {}
    for f in sorted(({*noted} | mounted) - (mounted & now)):
        inside = [p for p in gone if p.startswith(f + "/")]
        if inside and _met(cur, f, _moment(noted.get(f), began)) * MAIN_PART < len(inside) and not _elsewhere(cur, inside, began):
            out[f] = AWAY
    return out


def note_mounts(conn, vols: list[str], began: datetime, away: dict[str, str] | None, kept: Iterable[str], main_kept: bool = False) -> None:
    """After a full scan that began at `began`: writes down which folders inside the files are drives or encrypted
    folders of their own (_mounts). Those mounted now, and those that aren't and whose files are kept for it (`away`,
    from _mounts_away), with the scan that last found them mounted. One that isn't mounted and has nothing missing is an
    ordinary folder now, or was left out in Settings, and goes off the list: what's deleted from it later is gone. Not
    when this scan didn't say what's gone (None), or of one where it didn't: in a folder that it couldn't go into (`kept`:
    a volume that's away itself, a folder that couldn't be read), or in the main folder while that's asked about as a
    whole (`main_kept`)."""
    from . import db
    mounted = mounted_inside(vols)
    if mounted is None:
        return
    was = _mounts(conn)
    row = conn.execute("SELECT now() AS t").fetchone()          # the database's clock, the one a file's added_at is from
    now = {f: (row["t"] if isinstance(row, dict) else row[0]).isoformat() for f in mounted}
    for f in {*was, *(away or ())} - mounted:
        if away is None or f in away or (main_kept and f.split("/")[0] not in vols) or any(f == k or f.startswith(k + "/") for k in kept):
            now[f] = was.get(f) or began.isoformat()
    if now != was:
        db.set_state(conn, "mounts_inside", json.dumps(now, sort_keys=True) if now else None)


def _came_up_empty(conn, cur, gone: list[str], vols: list[str], began: datetime, first: bool, whole: bool = True) -> dict[str, str]:
    """Folders at the top of the main folder, or of a volume, that came up empty at once when Nasby had just started (`first`:
    this is its first full scan since). Of the files it's about to forget because they aren't on the disk (`gone`), MAIN_FEW
    or more are in one, and it met none that Nasby knew there. A drive mounted on that folder which isn't up yet looks
    like this, and Nasby can't always tell that it's one (_mounts_away); so does a folder that somebody emptied or
    deleted. What's known is kept for EMPTY_SCANS scan intervals from the scan that found it so, and forgotten by the
    first one after that: then it's in What changed, as ever. Fewer files than that may well have been cleared out by
    hand, and go at once. So does a folder whose files are under another path now (_elsewhere), and one that's found
    empty at any later scan: Nasby's containers see what was mounted when they started, and a folder that loses its
    files after that was emptied by somebody. Holding on to those would only keep the news of files deleted in bulk
    from the alarm that goes by it (changes.watch).
    Without `whole`, for a look at one folder: that finds no folder empty, and forgets nothing in one that a full scan
    is waiting for."""
    from . import db
    inside: dict[str, list[str]] = {}
    for p in gone:
        parts = p.split("/")
        depth = 2 if parts[0] in vols else 1
        if len(parts) > depth:
            inside.setdefault("/".join(parts[:depth]), []).append(p)
    try:
        was = {str(f): str(at) for f, at in json.loads(db.get_state(conn, "folders_empty") or "{}").items()}
    except (ValueError, AttributeError):
        was = {}
    now = {}
    for f, paths in sorted(inside.items()):
        since = _moment(was.get(f), began)
        if not (first and whole or f in was) or began - since >= timedelta(minutes=EMPTY_SCANS * config.SCAN_INTERVAL_MIN):
            continue
        if not whole or len(paths) >= MAIN_FEW and not _met(cur, f, since) and not _elsewhere(cur, paths, began):
            now[f] = since.isoformat()
    if whole and now != was:
        db.set_state(conn, "folders_empty", json.dumps(now, sort_keys=True) if now else None)
    return {f: EMPTY for f in now}


def scan(conn, sub=None, forget=True):
    """Pass over DATA_ROOT, or just the folder `sub` inside it. Returns number of files seen. Without `forget`, what isn't there stays in
    the index all the same."""
    start = datetime.now(timezone.utc)
    row = conn.execute("SELECT now() AS t").fetchone()        # the database's clock: the one seen_at is compared with below
    began = row["t"] if isinstance(row, dict) else row[0]
    root = config.DATA_ROOT
    top = os.path.join(root, sub) if sub else root
    batch: list[tuple[str, str, str | None, int, datetime]] = []
    count = 0
    from . import changes, db, locked, organize, storage
    storage.wait_for_look(conn)          # which disk is in each volume's place: asked when Nasby has just started
    early = storage.unsure(storage.configured(conn))
    away = storage.offline(conn)
    note_away(conn, away)
    vols = [d["name"] for d in storage.configured(conn)]            # in their order: walk goes by it
    mounted = mounted_inside(vols)
    from . import accounts
    accounts.follow_homes(conn)          # before anything's listed that is somebody's own
    storage.follow_renamed(conn)
    left_out = set(config.EXCLUDE_FOLDERS)
    forget_excluded(conn)
    forget_system(conn)
    from . import music
    music.leave_audiobooks(conn)
    locked.follow(conn)
    skip = set(locked.folders(conn)) | left_out | set(away) | set(storage.removed(conn))
    if sub and (locked.is_locked(conn, sub, skip) or any(sub == p or sub.startswith(p + "/") for p in left_out | set(away))):
        return 0
    sorter = appfiles.Sorter(vols) if config.APP_FILES else None
    if sub and sorter and not sorter.start(sub):
        return 0
    with conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE IF NOT EXISTS scan_seen (path text)")
        cur.execute("TRUNCATE scan_seen")
        twice: set[str] = set()
        try:           # where the NAS's own list of mounts says the main folder is, besides what the walk meets
            twice |= {f"{v['name']}/{v['main_inside']}" for v in storage.overview(conn)["volumes"] if v.get("main_inside") and v.get("indexed") == "added"}
        except Exception as e:
            log.info("couldn't ask where the main folder is among the volumes: %s", e)
        roads = still_shut(conn)
        twice |= roads
        skip |= twice

        unread: dict[str, str] = {}
        left: set[str] = set()
        inside = 0                  # files met in the main folder itself, not on a volume added beside it

        shut: set[str] = set()      # folders locked since this began

        def lately() -> set[str]:
            """The folders locked since this was last asked. The walk leaves them out from here on."""
            new = set(locked.folders(conn)) - skip
            skip.update(new)
            shut.update(new)
            return new

        def put() -> None:
            """Write down what the walk met since the last time. Meanwhile a volume can have been taken off the list, or a
            folder locked: their files just left the index, and stay out. Asked for each lot, not for each file, and for
            locked folders once more when the lot is written: a lock that came in that very moment has forgotten what was
            there before it, not what this added."""
            off = set(vols) - {d["name"] for d in storage.configured(conn)}
            lately()
            _write(cur, start, [b for b in batch if b[0].split(os.sep)[0] not in off
                                and not (shut and locked.is_locked(None, b[0].replace(os.sep, "/"), shut))])
            batch.clear()
            for f in lately():
                locked.forget(conn, f)
        locks = Locks(conn)
        for full, st in walk(top, skip, vols, twice, unread, locks, left, sorter):
            rel = os.path.relpath(full, root)
            name = os.path.basename(rel)
            ext = os.path.splitext(name)[1].lower() or None
            mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
            batch.append((rel, name, ext, st.st_size, mtime))
            count += 1
            inside += rel.split(os.sep)[0] not in vols
            if len(batch) >= BATCH:
                put()
        if batch:
            put()
        cur.execute("ANALYZE scan_seen")
        # With those from before the walk, and those it met: one that was taken away since is a road until the next scan, or what's known of it would go
        roads = {*roads, *locks.met, *still_shut(conn, twice)}
        note_locked_roads(conn, roads)
        forget_twice(conn, twice, bool(sub), roads)
        for name in storage.removed(conn):          # and what got in all the same goes, without counting as deleted
            storage.forget(conn, name)
        for f in locked.folders(conn):              # so does what's still here of a locked folder: forgetting a big one takes the lock a while
            locked.forget(conn, f)
        # Anything not seen this pass is gone from disk. Unless it was touched since the pass began: a file
        # renamed or moved in Browse, filed from Review or added by an upload after the walk had passed its
        # folder is at a path the walk never met. Forgetting it would lose its tags, albums, people and earlier
        # versions, and bring it back at the next scan as a new file. Everything that changes a path or adds
        # a file sets seen_at = now(); if such a file is really gone, the next scan finds that out.
        # Nor is what's just being moved gone, wherever it goes: its row, with its tags, follows it (organize.py).
        unseen = ("NOT EXISTS (SELECT 1 FROM scan_seen s WHERE s.path = i.path) AND i.seen_at < %s AND NOT EXISTS "
                  "(SELECT 1 FROM moving m WHERE i.path IN (m.from_path, m.target) OR starts_with(i.path, m.from_path || '/'))")
        # A volume that isn't there right now keeps its files in the index until it's back. Asked again, for one that was
        # pulled out in the middle of this: the walk met only some of its files, and all of them are still on it.
        away = sorted({*away, *storage.offline(conn)})
        note_away(conn, away)
        # Nor is what was known by another road to a locked folder gone: it isn't walked any more. Unless there's no such place now
        stay = [*away, *(p for p in sorted(roads) if away or os.path.isdir(os.path.join(root, p)))]
        keep = " ".join("AND i.path NOT LIKE %s" for _ in stay)
        likes = [locked._like(a) for a in stay]
        where, args = f"{unseen} {keep}", [began, *likes]
        if sub:
            where, args = f"{where} AND (i.path = %s OR i.path LIKE %s)", [*args, sub, locked._like(sub)]
        emptied = None
        gone: list = []
        away_in: dict[str, str] | None = None       # the drives inside the files that aren't there, once this gets as far as saying what's gone
        asked = False               # the main folder is asked about as a whole: nothing in it is said to be gone
        fresh = False               # this is the first full scan since Nasby started (look_first)

        def number(which: str, vals: list) -> int:
            cur.execute(f"SELECT count(*) AS n FROM items i WHERE {which}", vals)
            row = cur.fetchone()
            return row["n"] if isinstance(row, dict) else row[0]
        # Nothing is known to be gone when the top folder itself couldn't be listed. Nor does a look at one folder say so
        # while it's an open question whether the main folder is there at all (main_empty), or when it doesn't look like it.
        if forget and "" not in unread and not (sub and sub.split("/")[0] not in vols and (main_away(conn) or not main_there(conn))):
            if unread:
                _spare(cur, where, args, unread)
            note, met = None if sub else main_away(conn), inside
            if note and not note.get("look"):
                # What arrives while it's away (a phone's photos, a scan, a mail's attachment) lands in the empty folder
                # underneath. Files are there, but not the main folder's: it's back when those that were known before are
                met = number(f"EXISTS (SELECT 1 FROM scan_seen s WHERE s.path = i.path) AND {ON_MAIN} AND (i.added_at IS NULL OR i.added_at < %s)",
                             [vols, note.get("at")])
            if sorter:
                _keep_yours(cur, where, args, skip, vols)
            passed, lost = _on_disk(cur, where, args)   # the walk passed these by, but they're there: no part of what's missing
            # This goes by what the walk met, before anything leaves the index: by now the main folder can be back, with all its files on the disk
            missing = 0 if sub else number(f"{where} AND {ON_MAIN}", [*args, vols])
            # Whatever the walk met beside them: one folder can have been away while it passed, in the main folder or on a volume
            back = _back_since(passed, skip, vols, locks)
            passed = [p for p in passed if p not in back]
            if not sub:             # a main folder with next to nothing in it, where Nasby knows many files, may not be there: the volumes are read as ever
                kept, emptied = main_empty(conn, met, missing - sum(p.split("/")[0] not in vols for p in passed), began)
                if kept:
                    where, args = f"{where} AND NOT {ON_MAIN}", [*args, vols]
                asked = kept
                if kept or emptied:             # all of it is kept anyway, or the owner has just said that it was emptied: that holds for every folder in it
                    lost = [p for p in lost if p.split("/")[0] in vols]
            if back:                # also while the main folder is asked about: some of them can be a volume's
                cur.execute("INSERT INTO scan_seen SELECT unnest(%s::text[])", (list(back),))
            # Nor is anything gone from a drive or an encrypted folder inside the files that isn't mounted
            if away_in := _mounts_away(conn, cur, lost, mounted, vols, began):
                _seen(cur, [p for p in lost if _in_one(p, away_in)])
                unread.update(away_in)
                lost = [p for p in lost if not _in_one(p, away_in)]
            # And a folder at the top that had lost all its files when Nasby started is kept for a scan or two
            fresh = not sub and db.get_state(conn, "first_scan") == "1"
            if empty := _came_up_empty(conn, cur, lost, vols, began, fresh, not sub):
                _seen(cur, [p for p in lost if _in_one(p, empty)])
                unread.update(empty)
            if passed:
                db.delete_many(conn, "items", "path = ANY(%s)", (passed,))
                db.delete_many(conn, "file_events", "path = ANY(%s)", (passed,))
                log.info("left %d files out of the index that are still on the disk (programs' files, or left out in Settings)", len(passed))
            cur.execute(f"DELETE FROM items i WHERE {where} RETURNING i.path, i.size", args)
            gone = cur.fetchall()
        removed = len(gone)
        cur.execute("TRUNCATE scan_seen")
        changes.record_scan(conn, start, gone, storage.swapped_in(conn))
        if emptied:                 # gone since the main folder was first found empty, and the owner has said so since: no news for the alarm
            cur.execute(f"UPDATE file_events i SET at = %s WHERE i.kind = 'deleted' AND i.at >= %s AND {ON_MAIN}", (emptied, began, vols))
    note_unread(conn, {p: w for p, w in unread.items() if w != NO_TEXT}, sub)
    took = time.time() - start.timestamp()
    log.info("scan done: %d files, %d removed, %.0f s", count, removed, took)
    if early:                # they were passed by, and may well be there: again as soon as that's known, not in an hour
        db.set_state(conn, "scan_requested", "1")
    if not sub:
        storage.read_in(conn, away)
        note_scan(conn, count, removed, took)
        note_unfinished(conn, left)
        note_odd_names(conn, [p for p, w in unread.items() if w == NO_TEXT])
        note_mounts(conn, vols, began, away_in, [*stay, *unread], asked)
        if locks.folders or db.get_state(conn, "locked_marks"):         # with nothing locked there's nothing to write down, nor to ask for
            locked.mark(conn, scanned=True)
        if fresh:
            db.set_state(conn, "first_scan", None)
        db.set_state(conn, "app_files", json.dumps(sorter.report()) if sorter else None)
    return count


MAIN_FEW = 20               # a main folder that held fewer files than this may well have been emptied by hand: an inbox that was cleared out
# A few files in it don't say that it's there: what was sent to it while it was away once lies in the empty folder underneath,
# and turns up again the next time. It takes one for each ten that are missing. Somebody who clears out a small folder isn't to
# be asked about it, though: that's for as many missing as put Nasby on hold anyway (config.MASS_CHANGE, as it comes).
MAIN_PART, MAIN_MANY = 10, 200
ON_MAIN = "split_part(i.path, '/', 1) <> ALL(%s::text[])"           # items i in the main folder itself; the names of the volumes added beside it


def main_away(conn) -> dict | None:
    """Set while it's an open question whether the main folder is there: the last full scan found it empty, or as good as
    (main_empty), or the look at the worker's start did ("look"), and no scan has been through it yet."""
    from . import db
    try:
        v = json.loads(db.get_state(conn, "main_empty") or "null")
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def main_there(conn) -> bool:
    """A quick look, without a scan: is any of the files there that Nasby knows in the main folder? It goes by the 200 it has
    known longest, and none from the last hour: what has just arrived is there also when the main folder isn't. Nor any that's
    being moved, or was when Nasby was stopped: the biggest folder of all can have another name by now."""
    from . import storage
    rows = conn.execute(f"""SELECT i.path FROM items i WHERE {ON_MAIN} AND (i.added_at IS NULL OR i.added_at < now() - interval '1 hour')
                              AND NOT EXISTS (SELECT 1 FROM moving m WHERE i.path = m.from_path OR starts_with(i.path, m.from_path || '/'))
                            ORDER BY i.id LIMIT 200""", ([d["name"] for d in storage.configured(conn)],)).fetchall()
    return len(rows) < MAIN_FEW or any(os.path.lexists(os.path.join(config.DATA_ROOT, r["path"])) for r in rows)


def main_gone(conn) -> bool:
    """Is Nasby on hold with the question whether the main folder is there, and isn't it there now either? What goes to it then would be
    out of sight as soon as it's back (storage.not_there). The files it has known longest may all be in one folder that somebody has
    renamed on the NAS, and nothing is refused for that: of what it knew before, any that's in its place will do."""
    from . import changes, storage
    note = main_away(conn)
    if not note or (changes.held(conn) or {}).get("by") != "main" or main_there(conn):
        return False
    rows = conn.execute(f"SELECT i.path FROM items i WHERE {ON_MAIN} AND (i.added_at IS NULL OR i.added_at < %s) ORDER BY random() LIMIT 200",
                        ([d["name"] for d in storage.configured(conn)], note.get("at"))).fetchall()
    return not any(os.path.lexists(os.path.join(config.DATA_ROOT, r["path"])) for r in rows)


def look_first(conn, hold: bool = True) -> None:
    """At the worker's start, before its jobs begin: what isn't there? They leave that alone (reachable_sql). The first scan
    says for sure, but with a big drive to go through it takes longer than the jobs wait, and longer than an off-site copy
    does that's due at night: so the hold comes now too, and that scan takes it off again if it was wrong (main_empty).
    Without `hold`: a job didn't find a file just now (moved_on). It may be that somebody has renamed a big folder on the NAS, and
    that's nothing to ask about: the scan that tells the two apart is the next thing the worker does. Only a scan says that a volume
    is back: a container may not be able to see whether it's another disk that's in its place (storage.cant_tell)."""
    from . import changes, db, storage
    if hold:                    # for the scan that comes first: a folder that's empty then may be a drive that isn't up yet (_came_up_empty)
        db.set_state(conn, "first_scan", "1")
    note_away(conn, {*storage.offline(conn), *(() if hold else _noted(conn, "volumes_away"))})
    if not main_away(conn) and not main_there(conn):
        at = conn.execute("SELECT now() AS t").fetchone()["t"]          # the database's clock, the one a file's added_at is from
        if hold:
            changes.hold(conn, "When Nasby started, the files it has known longest in the main folder weren't there. " + MAIN_ASKS, by="main")
        else:
            db.set_state(conn, "scan_requested", "1")
        asked = (changes.held(conn) or {}).get("by") == "main"
        db.set_state(conn, "main_empty", json.dumps({"at": at.isoformat(), "asked": asked, "look": True}))
        log.warning("the files Nasby has known longest in the main folder aren't there: nothing looks for them until a scan has been through it")


MAIN_ASKS = ("Nothing was forgotten: a folder that's encrypted and not unlocked yet, or a drive that isn't connected, looks like this. When the files are "
             "back, this goes away by itself. If you took them out yourself, carry on, and the next scan takes them off Nasby's lists.")


def main_empty(conn, met: int, known: int, began: datetime) -> tuple[bool, str | None]:
    """After the walk of a full scan that began at `began`. `met`: how many files it met in the main folder. `known`: how
    many Nasby knows in it that weren't met, and would be forgotten now.
    A main folder with no file in it, or next to none, where many are known, may not be there: an encrypted share that
    isn't unlocked after a restart looks like this from inside, and a drive that isn't mounted yet. Forgetting every file
    for it would lose all their tags, albums, people and earlier versions. So nothing in the main folder is forgotten
    (True), and Nasby goes on hold with the question, the same hold as for a lot that changed at once. When the files
    are back it's lifted. When the owner carries on from it (Home, What changed), the folder really was emptied, and
    the next scan takes it as it is: False, with the moment it was first found empty."""
    from . import changes, db, notify
    note, held = main_away(conn), changes.held(conn)
    asked = (held or {}).get("by") == "main"
    first = not note or bool(note.get("look"))          # no scan has found it like this before
    there = met > 0 and (met * MAIN_PART >= known or (first and known < MAIN_MANY))
    if there or known < MAIN_FEW:
        if note:
            db.set_state(conn, "main_empty", None)
            if asked:
                changes.lift(conn, "main", "the main folder's files are there again" if there else "nothing is left to ask about the main folder")
        return False, None
    if note and note.get("asked") and not asked:
        db.set_state(conn, "main_empty", None)
        log.info("the main folder is empty, and the owner has carried on from the hold for it: its %d files are forgotten", known)
        return False, str(note.get("at") or "") or None
    text = (f"The main folder came up empty at the last scan: none of the {known:,} files Nasby knows in it were there. " if not met else
            f"The main folder came up nearly empty at the last scan: there {'was 1 file' if met == 1 else f'were {met:,} files'} in it, and {known:,} that "
            "Nasby knows weren't there. ") + MAIN_ASKS
    if not held:
        changes.hold(conn, text, by="main")
        asked = True
    if first or bool((note or {}).get("asked")) != asked:   # "at": by the database's clock, the one a file's added_at is from
        db.set_state(conn, "main_empty", json.dumps({"at": (note or {}).get("at") or began.isoformat(), "asked": asked}))
    if first:
        log.warning("the main folder came up with %d files in it, and %d that are known there weren't: none of them is forgotten", met, known)
        try:
            if notify.enabled() and "disk" in config.NOTIFY_EVENTS and notify._once(conn, "scan:main-empty", 24):
                notify.tell("The main folder looks empty", text, "#/changes", "disk", "high")
        except Exception as e:
            log.warning("the alert about the empty main folder wasn't sent: %s", e)
    return True, None


def _spare(cur, where: str, args: list, unread: dict[str, str]) -> None:
    """What couldn't be read isn't gone. The files Nasby knows in a folder that couldn't be listed this time, and
    those it couldn't look at, count as seen: they keep their tags, albums, people and earlier versions, and nothing
    says they were deleted. (`where`: what this scan is about to forget.)"""
    cur.execute(f"SELECT i.path FROM items i WHERE {where}", args)
    kept = []
    for r in cur.fetchall():
        path = r["path"] if isinstance(r, dict) else r[0]
        if _in_one(path, unread):
            kept.append(path)
    for n in range(0, len(kept), 2000):
        cur.execute("INSERT INTO scan_seen SELECT unnest(%s::text[])", (kept[n:n + 2000],))


def _in_one(path: str, unread: dict[str, str]) -> bool:
    parts = path.split("/")
    return any("/".join(parts[:n]) in unread for n in range(len(parts) + 1))       # itself, or any folder above it


def note_unread(conn, unread: dict[str, str], sub: str | None = None) -> None:
    """Writes down what a scan couldn't read, for Status (not_read) and for the jobs (reachable_sql). A look at one folder
    says nothing about the rest: what was written down outside it stays."""
    from . import db
    was, had = _unread(conn)
    n = len(unread)
    if sub:
        try:
            all_of_it = json.loads(db.get_state(conn, "scan_unread_all") or "null") or was
        except ValueError:
            all_of_it = was
        unread = {**{p: w for p, w in all_of_it.items() if not (p == sub or p.startswith(sub + "/"))}, **unread}
        n = len(unread) + had - len(all_of_it)
    # A name that isn't text (an old computer's "café") can't be written down as it is, and no page could be sent with it
    unread = {p.encode("utf-8", "replace").decode(): w for p, w in sorted(unread.items())}
    some = dict(list(unread.items())[:UNREAD_NAMED])
    if (some, n) != (was, had):
        db.set_state(conn, "scan_unread", json.dumps({"n": n, "some": some}) if n else None)
    # All of them for the jobs, which know by it what to leave alone. Status names some
    db.set_state(conn, "scan_unread_all", json.dumps(unread) if len(unread) > len(some) else None)
    if set(some) - set(was):
        log.warning("couldn't read %s%s: what's known of the files in there is kept, not forgotten",
                    ", ".join(f"{p or 'the main folder'} ({w})" for p, w in list(some.items())[:5]), f" and {len(unread) - 5} more" if len(unread) > 5 else "")


UNREAD_NAMED = 20           # as many are named by Status: a failing disk can refuse thousands of folders


def _unread(conn) -> tuple[dict[str, str], int]:
    """What the last scan couldn't read, each with why, and how many there were in all."""
    from . import db
    try:
        v = json.loads(db.get_state(conn, "scan_unread") or "{}")
        some = {str(p): str(w) for p, w in v["some"].items()}
        return some, max(len(some), int(v["n"]))
    except (ValueError, LookupError, TypeError, AttributeError):
        return {}, 0


def not_read(conn) -> list[dict[str, str]]:
    """The folders and files the last scan couldn't read, in the words of Status' list of what couldn't be read. With them
    the drives and encrypted folders inside the files that weren't there (_mounts_away), and the folders that were empty
    when Nasby started (_came_up_empty): what's known of those is kept too. Then what it passed by for its name (odd_names). And the
    other roads to a locked drive or folder, which scans don't go by, as long as something is listed there from before. An Admin
    isn't told of what's locked: neither of those roads, nor of a path that has a locked folder's name in it (locked.unsaid)."""
    from . import accounts, locked, storage
    some, n = _unread(conn)
    told = set(locked.unsaid(conn, list(some)))
    # shut to Nasby on purpose, it would stay in search for good: the way to have it forgotten is said with it
    kept = "What Nasby knows about it is kept. To have it forgotten instead, leave it out in Settings → Drives & folders."

    def said(w: str) -> str:
        # Nasby sees what was mounted when it started (as storage.py says of a volume that was connected later)
        if w == AWAY:
            return ("This is a drive or an encrypted folder of its own, and it wasn't connected or unlocked at the last scan. If it is by now, restart "
                    f"Nasby so that it sees the files again: Settings → Updates → Restart Nasby. {kept}")
        if w == EMPTY:
            mins = EMPTY_SCANS * config.SCAN_INTERVAL_MIN
            return ("Came up empty when Nasby started: none of the files it knows in it were there. A drive that isn't connected yet looks like this, "
                    "and an encrypted folder that isn't unlocked, so what Nasby knows about them is kept for "
                    f"{f'{mins // 60} hours' if mins >= 120 and not mins % 60 else f'{mins} minutes'}. If the files are there by now, restart Nasby so "
                    "that it sees them (Settings → Updates → Restart Nasby). If the folder is still empty after that time, they're taken off Nasby's lists.")
        return f"Couldn't be read at the last scan ({w}). {kept}"
    out = [{"path": p or "The main folder", "error": said(w)} for p, w in some.items() if p in told]
    if n > len(some):
        out.append({"path": f"{n - len(some):,} more folders or files", "error": f"Couldn't be read at the last scan either. {kept}"})
    odd, n = odd_names(conn)
    shown = set(locked.unsaid(conn, odd))
    why = "written by an old computer, and Nasby can't read all of its letters"
    out += [{"path": p, "error": f"This isn't listed, nor what's in it if it's a folder: its name was {why} (they're shown here as \\x and two signs). Give it a "
                                 "new name, on the NAS or over the network, and the next scan lists it."} for p in odd if p in shown]
    if n > len(odd):
        out.append({"path": f"{n - len(odd):,} more folders or files", "error": f"These aren't listed either: each has a name that was {why}."})
    drives = {d["name"] for d in storage.configured(conn)}
    for p, f in sorted(_noted_roads(conn).items()) if accounts.is_owner() else ():
        k = conn.execute("SELECT count(*) AS n FROM items WHERE path LIKE %s", (locked._like(p),)).fetchone()["n"]
        if k:
            what = "a drive you locked, reached in another way" if not f or f in drives else "a folder you locked, shown at a second place"
            out.append({"path": p, "error": f"This is {what}. Nothing new in it is listed any more. What Nasby knew here "
                                            f"before ({k:,} file{'s' if k != 1 else ''}) is still in your own search, and no other account sees it. To have it "
                                            "forgotten too, leave this folder out in Settings → Drives & folders."})
    return out


def note_odd_names(conn, odd: list[str]) -> None:
    """Writes down what a full scan passed by for a name that isn't text (is_text): as many by name as of what couldn't be read, and how
    many there were. What isn't text in a name is written out, as in the Trash (files._shown), so that no two look the same."""
    from . import db
    some = [os.fsencode(p).decode("utf-8", "backslashreplace") for p in sorted(odd)[:UNREAD_NAMED]]
    db.set_state(conn, "scan_odd_names", json.dumps({"n": len(odd), "some": some}) if odd else None)


def odd_names(conn) -> tuple[list[str], int]:
    """What the last full scan passed by for its name (note_odd_names): some of it, and how many there were in all."""
    from . import db
    try:
        v = json.loads(db.get_state(conn, "scan_odd_names") or "{}")
        return [str(p) for p in v["some"]], int(v["n"])
    except (ValueError, LookupError, TypeError):
        return [], 0


def main_twice(conn) -> set[str]:
    """Where the last full scan met a folder again that's indexed already: the main folder inside a volume
    ("Volume2/@home/me"), or a volume by another road, or one that's locked at another place (see walk)."""
    return _noted(conn, "main_twice")


def locked_roads(conn) -> set[str]:
    """Those of them that lead to a drive or a folder that's locked. Scans don't go by them. What was indexed there before
    Nasby knew them for that is kept, and is the owner's alone, as all is that's locked: no other account sees it
    (accounts.in_scope), nor does a link or an album show it (unlocked_sql)."""
    return _noted(conn, "locked_roads")


def _noted(conn, key: str) -> set[str]:
    from . import db
    try:
        return set(json.loads(db.get_state(conn, key) or "[]"))
    except ValueError:
        return set()


def unlocked_sql(col: str, folders: bool = False) -> str:
    """SQL, without parameters, that leaves out what's known by another road to a locked drive or folder (locked_roads). With
    `folders` also what's still listed in a locked folder itself."""
    keys = "'locked_roads', 'locked_folders'" if folders else "'locked_roads'"
    return f""" AND NOT EXISTS (SELECT 1 FROM unnest(ARRAY(SELECT jsonb_array_elements_text(value::jsonb) FROM state WHERE key IN ({keys}))) r
                                WHERE starts_with({col}, r || '/'))"""


def note_away(conn, away: Iterable[str]) -> None:
    """Writes down which volumes aren't there, for the jobs (reachable_sql). They look for something to do every half minute,
    and asking the drives themselves each time would wake those that sleep."""
    from . import db
    if set(away) != _noted(conn, "volumes_away"):
        db.set_state(conn, "volumes_away", json.dumps(sorted(away)) if away else None)


def reachable_sql(conn, at: str = "") -> str:
    """SQL, without parameters, for the jobs that open files and write down what they find. It leaves out the files Nasby
    goes on knowing though the last scan couldn't get at them: on a volume that isn't there, in a main folder that came up
    empty (main_away), in a folder that couldn't be read. Nor can the jobs at what a backup knew that was only just restored, whose
    files may not be here yet (movein.py), and at what's just being moved, or was when Nasby was stopped (organize.py). Looked at now,
    a photo like that would have nobody in it, no words, and nothing that some accounts are to be spared, and none is looked at twice.
    A new one would even be taken for deleted (extract). They're looked at when they're back. "" as a rule: everything is there.
    `at`: the table's name in the query, with its dot."""
    from . import changes, db, storage

    def named(names: Iterable[str]) -> str:                 # a volume's name is letters, digits, spaces and ._- (storage.NAME)
        return "'{" + ",".join(f'"{n}"' for n in names if storage.NAME.match(n)) + "}'::text[]"
    out, top = "", f"split_part({at}path, '/', 1)"
    if away := _noted(conn, "volumes_away"):
        out += f" AND {top} <> ALL({named(sorted(away))})"
    if note := main_away(conn):         # what has arrived since is there (scan)
        since = datetime.fromisoformat(str(note.get("at"))).isoformat()
        out += f" AND ({top} = ANY({named(d['name'] for d in storage.configured(conn))}) OR {at}added_at >= '{since}'::timestamptz)"
    if _unread(conn)[0]:
        # The file itself, and each folder it's in up to the top (""), looked up in the list: that can be long, and going through
        # all of it for each file would take the database minutes
        parts = f"(string_to_array({at}path, '/'))"
        out += f""" AND NOT (SELECT coalesce((SELECT value::jsonb FROM state WHERE key = 'scan_unread_all'), value::jsonb -> 'some')
                             FROM state WHERE key = 'scan_unread')
                            ?| ARRAY(SELECT array_to_string({parts}[:n], '/') FROM generate_series(0, cardinality({parts})) n)"""
    if db.get_state(conn, "move_waiting") == "1":
        when = (changes.held(conn) or {}).get("at")                 # it was put in place (backup.sh), and what has arrived since is there
        out += f" AND {at}added_at >= '{datetime.fromisoformat(when).isoformat()}'::timestamptz" if when else " AND false"
    if conn.execute("SELECT 1 FROM moving LIMIT 1").fetchone():
        out += f" AND NOT EXISTS (SELECT 1 FROM moving m WHERE {at}path IN (m.from_path, m.target) OR starts_with({at}path, m.from_path || '/'))"
    return out


def moved_on(conn, row) -> bool:
    """A job took up the file `row` a while ago and has looked at what's at its place. Has it been moved since, or is it out of reach by now?
    Then there was nothing, or the next scan.jpg, and that isn't written down about this one: it has its turn again, where it is by then."""
    if not os.path.lexists(os.path.join(config.DATA_ROOT, row["path"])):
        look_first(conn, hold=False)            # it may be the drive that's gone, and the last scan was an hour ago
    return not conn.execute(f"SELECT 1 FROM items WHERE id = %s AND path = %s{reachable_sql(conn)}", (row["id"], row["path"])).fetchone()


def still_shut(conn, met=()) -> set[str]:
    """The other roads to a folder or a drive that's locked now: those among `met`, which a walk just came by, and those that
    were left out until then (main_twice). What's locked isn't walked itself any more, but that's no reason to go by one of
    those: all that's to be kept out would be in the index again within the hour."""
    return {*_roads_to(conn, {*main_twice(conn), *locked_roads(conn), *met})}


def _roads_to(conn, places: set[str]) -> dict[str, str]:
    """Those of these places that are another road to something that's locked now, each with what it leads to (Locks.leads)."""
    locks = Locks(conn) if places else None
    return {p: f for p in places if locks and (f := locks.leads(p)) is not None}


def _noted_roads(conn) -> dict[str, str]:
    """The other roads to what's locked (locked_roads) as they were written down, each with the locked folder it led to. "" for one
    from before that was written down with it: they all led to a locked drive then."""
    from . import db
    try:
        to = {str(p): str(f) for p, f in json.loads(db.get_state(conn, "locked_roads_to") or "{}").items()}
    except (ValueError, AttributeError):
        to = {}
    return {p: to.get(p, "") for p in locked_roads(conn)}


def note_locked_roads(conn, roads: set[str]) -> None:
    """Writes down the other roads to what's locked (locked_roads). Nothing there waits for the AI any more, which never
    gets to see what's locked: no file that wasn't read yet, or only by the rules (reading.process_batch), and no picture
    it hasn't been asked about (sensitive.next_batch). Nor does a recording wait for the server that puts them into words
    (media_text.transcribe_next)."""
    from . import db, locked, sensitive
    to = {p: f for p, f in _roads_to(conn, set(roads)).items() if f}
    db.set_state(conn, "locked_roads", json.dumps(sorted(roads)) if roads else None)
    db.set_state(conn, "locked_roads_to", json.dumps(to, sort_keys=True) if to else None)
    for p in roads:
        conn.execute("UPDATE items SET status = 'done', error = NULL, read_by = NULL WHERE path LIKE %s AND (status <> 'done' OR read_by = 'rules')",
                     (locked._like(p),))
        conn.execute(f"""UPDATE items SET sensitive = coalesce(sensitive, false), sensitive_by = 'unreadable'
                         WHERE path LIKE %s AND kind IN ('image', 'video') AND {sensitive.TODO}""", (locked._like(p),))
        conn.execute("UPDATE items SET transcript_state = 'skipped' WHERE path LIKE %s AND kind IN ('audio', 'video') AND transcript_state IS NULL",
                     (locked._like(p),))


def forget_twice(conn, twice: set[str], part: bool = False, roads: Iterable[str] = ()) -> None:
    """What was indexed there before Nasby noticed is forgotten, not recorded as deleted: the files are all
    still there, and indexed by their other road. Thousands of "deletions" would set off the mass-change alarm.
    Not by the roads to something that's locked (`roads`): there it's all that's known of those files."""
    from . import db, locked
    n = 0
    for p in sorted(twice.difference(roads)):
        args = (p, locked._like(p))
        n += db.delete_many(conn, "items", "path = %s OR path LIKE %s", args)
        db.delete_many(conn, "file_events", "path = %s OR path LIKE %s", args)
    if n:
        log.info("forgot %d files that were indexed twice: %s is a folder that's indexed already, reached in another way", n, ", ".join(sorted(twice)))
    known = main_twice(conn)
    if (twice - known) if part else (twice != known):
        db.set_state(conn, "main_twice", json.dumps(sorted(twice | known if part else twice)))


def note_unfinished(conn, left: set[str]) -> None:
    """Writes down where a full scan passed by something of Nasby's own that isn't finished. Most is being written at this
    moment. What isn't any more is for the web container to put away (files.clear_unfinished): the worker may only read."""
    from . import db
    db.set_state(conn, "unfinished", json.dumps(sorted(left)[:1000]) if left else None)


def unfinished(conn) -> list[str]:
    return sorted(_noted(conn, "unfinished"))


def note_scan(conn, files: int, removed: int, seconds: float) -> None:
    """The last few full scans, for Download diagnostics: how many files and how long each took."""
    from . import db
    try:
        last = json.loads(db.get_state(conn, "scan_stats") or "[]")
    except ValueError:
        last = []
    new = conn.execute("SELECT count(*) AS n FROM items WHERE status = 'new'").fetchone()
    last.append({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": files, "removed": removed,
                 "seconds": round(seconds, 1), "to_read": new["n"] if isinstance(new, dict) else new[0]})
    db.set_state(conn, "scan_stats", json.dumps(last[-8:]))


def filing_folders(conn) -> list[str]:
    """The folders the AI chooses from when it files something. A locked one isn't named to it, nor where the main folder
    turns up again inside a volume, with its locked and private folders. (The private ones: reading._places.) Nor one
    that's left out in Settings: a file that's filed there drops out of every list at the next scan."""
    from . import locked, storage
    return list_folders(volumes={d["name"] for d in storage.configured(conn)}, skip={*locked.folders(conn), *main_twice(conn), *config.EXCLUDE_FOLDERS})


def list_folders(root=None, depth=2, limit=300, volumes=(), skip=()):
    """Existing folders (relative paths) up to `depth` levels, for the LLM to choose from. Those in `skip` are left
    out with all that's in them."""
    root = root or config.DATA_ROOT
    out = []
    for dirpath, dirnames, _ in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        dirnames[:] = sorted(d for d in dirnames if not excluded(d) and not d.startswith(".") and not config.library_dir(d) and is_text(d)
                             and not system_here(rel, d, volumes) and os.path.normpath(os.path.join(rel, d)) not in skip)
        level = 0 if rel == "." else rel.count(os.sep) + 1
        if level >= depth:
            dirnames[:] = []
        if rel != ".":
            out.append(rel)
        if len(out) >= limit:
            break
    return out
