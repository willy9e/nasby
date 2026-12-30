"""Zip, rar, 7z and other compressed files: look inside, save one file out of one, and unpack, with a password if need be.

The `7z` program does the reading. A password is given to it on its standard input, only when it asks: it's never on a
command line, in a log or in a file, and a job forgets it once 7z has it. The archive itself is never changed or removed.

Unpacking goes into a hidden folder beside the archive that only Nasby can look into (.nasby-unpack-…). What's in it is
checked, and only then given its own name, never one that's taken. Whatever goes wrong, that hidden folder is removed.
"""
from __future__ import annotations

import contextlib
import contextvars
import errno
import logging
import os
import posixpath
import re
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import accounts, activity, appfiles, before, db, files, memo, organize, scanner, tasks
from .routes.items import _nas_file

log = logging.getLogger("nasby.archives")
router = APIRouter()

ARCHIVE_EXTS = [".zip", ".zipx", ".rar", ".7z", ".tar", ".tgz", ".tbz", ".tbz2", ".txz", ".tzst", ".gz", ".bz2", ".xz", ".lzma", ".zst",
                ".z", ".cab", ".arj", ".lzh", ".lha", ".cpio", ".001"]
COMPRESSED_TAR = re.compile(r"\.(tar\.(gz|bz2|xz|zst|lzma|z)|tgz|tbz2?|txz|tzst)$", re.I)
STREAMS = ("gzip", "bzip2", "xz", "lzma", "lzma86", "zstd", "z")       # one file, squeezed: it may have no name of its own in there
LOOK_SECONDS = 60
CHECK_SECONDS = 300
QUICK_CHECK = 15                # for a password that comes along to look inside: past it the names are shown without
SENDING_SECONDS = 1800          # one file on its way to a browser that may have gone
MOST_ENTRIES = 200_000
SHOWN = 2000
MOST_ONE_FILE = 500 * 1024 * 1024
CHECK_PASSWORD_UP_TO = 200 * 1024 * 1024
SPARE = 1 << 30                 # this much stays free on the drive
OVER = 64 << 20                 # an archive may be this much (and a tenth) bigger than it says
MEMORY_KB = 1_572_864           # a hostile archive must not take the web container (2 GB) down with it
WATCH = 1.0                     # how often an unpacking is looked at, in seconds
AT_ONCE = 2
MOST_JOBS = 50
FORGOTTEN_AFTER = 3600

NO_7Z = "This Nasby can't open compressed files yet: update it"
NEEDS = "This one needs a password"
WRONG = "That password doesn't open it"
MEMORY = "It needs more memory to unpack than Nasby may use"
DAMAGED = "It couldn't be opened. It may be damaged, or a part of it may be missing"
SLOW = "It takes too long to look inside this one. You can still unpack it"
CROWDED = "It has too many files in it"
AWAY = "That folder isn't there any more. It may have been moved or renamed just now."


class Refused(Exception):
    """7z couldn't do it. In words for the person; `password` when it's about one."""

    def __init__(self, said: str, password: bool = False) -> None:
        super().__init__(said)
        self.said, self.password = said, password


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- running 7z
def _start(command: str, *switches: str, archive: str = "", password: str = "", stdin: Any = None, stdout: Any = subprocess.PIPE,
           cwd: str | None = None) -> tuple[subprocess.Popen[bytes], Any]:
    """7z, in a process group of its own, with a limit on its memory. The process, and the file its complaints go to.
    With no `stdin` given it's handed the password (or an empty line), which it reads only if the archive asks."""
    if not shutil.which("7z"):
        raise HTTPException(501, NO_7Z)
    argv = ["sh", "-c", f'ulimit -v {MEMORY_KB}; exec nice -n 10 7z "$@"', "7z", command, "-bd", "-y", "-spd", "-mmt=2", *switches]
    if archive:
        argv += ["--", archive]
    errors = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is None else stdin, stdout=stdout, stderr=errors, cwd=cwd,
                                env={**os.environ, "LC_ALL": "C.UTF-8"}, start_new_session=True)
    except BaseException:
        errors.close()
        raise
    if stdin is None and proc.stdin:
        with contextlib.suppress(OSError):
            proc.stdin.write((password + "\n").encode())
        with contextlib.suppress(OSError):
            proc.stdin.close()
    return proc, errors


class Run:
    """One 7z, or two with a pipe between them for a compressed tar (.tar.gz): the first takes off the compression, the
    second reads the tar. Whatever happens, `close` leaves no process behind."""

    def __init__(self, command: str, full: str, *switches: str, password: str = "", stdout: Any = subprocess.PIPE, cwd: str | None = None) -> None:
        self.procs: list[tuple[subprocess.Popen[bytes], Any]] = []
        self.late = False
        try:
            if COMPRESSED_TAR.search(full):
                first = _start("x", "-so", archive=full)
                self.procs.append(first)
                self.procs.append(_start(command, "-si", "-ttar", *switches, stdin=first[0].stdout, stdout=stdout, cwd=cwd))
                assert first[0].stdout
                first[0].stdout.close()
            else:
                self.procs.append(_start(command, *switches, archive=full, password=password, stdout=stdout, cwd=cwd))
        except BaseException:
            self.close()
            raise
        self.last = self.procs[-1][0]
        self.timer: threading.Timer | None = None

    def within(self, seconds: float) -> None:
        """It's stopped when it takes longer."""
        self.timer = threading.Timer(seconds, self._over)
        self.timer.daemon = True
        self.timer.start()

    def _over(self) -> None:
        self.late = True
        self.kill()

    def kill(self) -> None:
        for proc, _ in self.procs:
            if proc.poll() is None:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)

    def result(self) -> tuple[int, str]:
        """Waits for the end: how it went (7z's number; 0 and 1 are fine) and what it complained about."""
        code, said = 0, []
        for proc, errors in reversed(self.procs):
            this = proc.wait()
            errors.seek(0)
            said.append(errors.read(1 << 20).decode(errors="replace"))
            if this == -signal.SIGPIPE and proc is not self.last:
                this = 0        # the tar was over before its padding was: whether it was whole, the second one tells
            if this not in (0, 1) and code in (0, 1):
                code = this
        return code, "\n".join(said)

    def close(self) -> None:
        if timer := getattr(self, "timer", None):
            timer.cancel()
        self.kill()
        for proc, errors in self.procs:
            proc.wait()
            for f in (proc.stdout, errors):
                if f:
                    f.close()


def _why(code: int, said: str, password: str) -> Refused:
    """What 7z's complaint means, in words."""
    if "Cannot open encrypted archive" in said or "Wrong password" in said:
        return Refused(WRONG if password else NEEDS, True)
    if m := re.search(r"Missing volume : (.+)", said):
        return Refused(f"A part of it is missing: {os.path.basename(m[1].strip())}")
    if code in (8, -9, -11) or re.search(r"allocate (required )?memory|bad_alloc|E_OUTOFMEMORY", said):
        return Refused(MEMORY)
    if "No space left" in said:
        return Refused("The NAS is full")
    if "Unsupported Method" in said:
        return Refused("It's packed in a way Nasby can't unpack")
    return Refused(DAMAGED)


def _only_links(said: str) -> bool:
    """Did nothing go wrong but links that were left out?"""
    errors = [line for line in said.splitlines() if line.startswith("ERROR")]
    ours = r"Dangerous link path|Cannot create (hard|symbolic) link|Temporary link file is not empty|Cannot set file attribute"
    return bool(errors) and all(re.search(ours, e) for e in errors) and any(" link" in e for e in errors)


@contextlib.contextmanager
def _list_file(paths: list[str]) -> Iterator[str]:
    """The names for 7z to take or leave, in a file of their own outside the NAS's folders: never on its command line."""
    with tempfile.TemporaryDirectory(prefix="nasby-list-") as folder:
        name = os.path.join(folder, "names")
        with open(name, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write("".join(p + "\n" for p in paths))
        yield name


# ---------------------------------------------------------------- what's inside
def _junk(path: str) -> bool:
    parts = path.split("/")
    return "__MACOSX" in parts or parts[-1].startswith("._") or parts[-1] == ".DS_Store"


def _entry(block: dict[str, str], kind: str, name: str) -> dict[str, Any] | None:
    path = block.get("Path")
    if not path:
        if kind.lower() not in STREAMS or "Size" not in block:
            return None
        path = os.path.splitext(name)[0]
    attrs = block.get("Attributes", "").split()
    size = block.get("Size", "")
    when = block.get("Modified", "")[:19]
    return {"path": path, "size": int(size) if size.isdigit() else None, "modified": when.replace(" ", "T") if len(when) == 19 else None,
            "locked": block.get("Encrypted") == "+", "folder": block.get("Folder") == "+" or any(a.startswith("D") for a in attrs[:1]),
            "link": bool(block.get("Symbolic Link")) or any(len(a) == 10 and a[0] == "l" for a in attrs)}


def _listing(full: str, name: str, password: str) -> tuple[str, list[dict[str, Any]]]:
    """Its format, and everything in it. Refused when 7z can't tell."""
    run = Run("l", full, "-slt", password=password)
    run.within(LOOK_SECONDS)
    kind, inside = "", False
    entries: list[dict[str, Any]] = []
    block: dict[str, str] = {}
    heard: list[str] = []
    try:
        assert run.last.stdout
        for raw in run.last.stdout:
            line = raw.decode(errors="replace").rstrip("\r\n")
            if not inside:
                inside = line == "----------"
                if line.startswith("Type = "):
                    kind = line[7:]
                elif line.startswith("ERROR = "):        # what's wrong with it as a whole: a part that's missing
                    heard.append(line)
                continue
            if line:
                key, eq, value = line.partition(" =")
                if eq:
                    block.setdefault(key, value[1:])
                continue
            if block and (e := _entry(block, kind, name)):
                entries.append(e)
                if len(entries) > MOST_ENTRIES:
                    raise Refused(CROWDED)
            block = {}
        if block and (e := _entry(block, kind, name)):
            entries.append(e)
        code, said = run.result()
    finally:
        run.close()
    if run.late:
        raise Refused(SLOW)
    if code not in (0, 1):
        raise _why(code, "\n".join([said, *heard]), password)
    return kind, entries


def _files(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in entries if not (e["folder"] or e["link"] or _junk(e["path"]))]


def _total(shown: list[dict[str, Any]]) -> int | None:
    sizes = [e["size"] for e in shown]
    return None if None in sizes else sum(sizes)


def _check_password(full: str, path: str, password: str, seconds: float) -> None:
    """Does the password open this file in it? Nothing is written anywhere."""
    with _list_file([path]) as names:
        run = Run("t", full, f"-i@{names}", password=password, stdout=subprocess.DEVNULL)
        run.within(seconds)
        try:
            code, said = run.result()
        finally:
            run.close()
    if run.late:
        raise Refused(SLOW)
    if code not in (0, 1):
        raise _why(code, said, password)


# ---------------------------------------------------------------- the request
def _password(body: dict[str, Any]) -> str:
    pw = body.get("password")
    if pw is None:
        return ""
    if not isinstance(pw, str) or len(pw) > 1024 or any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) < 0xE000 for c in pw):
        raise HTTPException(400, "That password has something in it that can't be used (it may be too long, or have a line break)")
    return pw


def _archive(item_id: int) -> tuple[str, str, str]:
    """The item, if this account may read it and it's an archive: where it is, its name, and its path as the index has it."""
    full, name = _nas_file(item_id)
    with db.connect() as c:
        row = c.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    low = name.lower()
    if m := re.search(r"^(.*)\.part(\d+)\.rar$", low):
        if int(m[2]) != 1:
            raise HTTPException(400, f"This is a later part. Open the first one: {name[:len(m[1])]}.part{'1'.zfill(len(m[2]))}.rar")
    elif m := re.search(r"^(.*)\.([rz])\d\d$", low):
        raise HTTPException(400, f"This is a later part. Open the first one: {name[:len(m[1])]}.{'rar' if m[2] == 'r' else 'zip'}")
    elif m := re.search(r"^(.*\.(zip|7z|rar))\.(\d{3})$", low):
        if m[3] != "001":
            raise HTTPException(400, f"This is a later part. Open the first one: {name[:len(m[1])]}.001")
    elif low.endswith(".001") or not low.endswith(tuple(ARCHIVE_EXTS)):
        raise HTTPException(400, "That isn't a compressed file Nasby can open")
    return full, name, row["path"]


@router.post("/api/items/{item_id}/archive")
def look_inside(item_id: int, body: dict = Body(default={})):
    """The files in it (schemas.ArchiveInside)."""
    full, name, _ = _archive(item_id)
    password = _password(body)
    try:
        kind, entries = _listing(full, name, password)
        shown = _files(entries)
        locked = [e for e in shown if e["locked"]]
        if password and locked:
            smallest = min(locked, key=lambda e: e["size"] or 0)
            if (smallest["size"] or 0) <= CHECK_PASSWORD_UP_TO:
                try:
                    _check_password(full, smallest["path"], password, QUICK_CHECK)
                except Refused as e:
                    if e.said != SLOW:          # deep in a big one: whether it's right shows when something is taken out
                        raise
    except Refused as e:
        if e.password and not password:
            return {"format": os.path.splitext(name)[1].lstrip(".").lower(), "files": [], "count": 0, "size": None, "locked": True,
                    "needs_password": True, "cut": False}
        raise HTTPException(400, e.said) from None
    return {"format": "tar" if COMPRESSED_TAR.search(full) else kind.lower(), "count": len(shown), "size": _total(shown),
            "files": [{k: e[k] for k in ("path", "size", "modified", "locked")} for e in shown[:SHOWN]],
            "locked": bool(locked), "needs_password": False, "cut": len(shown) > SHOWN}


def _one(item_id: int, body: dict[str, Any]) -> tuple[Run, bytes, str]:
    """7z started on one file in it, its first bytes, and the name to save it by. Every "no" is said here."""
    full, name, _ = _archive(item_id)
    password = _password(body)
    path = body.get("path")
    if not isinstance(path, str):
        raise HTTPException(400, "Say which file")
    try:
        entry = next((e for e in _files(_listing(full, name, password)[1]) if e["path"] == path), None)
        if entry is None or "\n" in path or "\r" in path:
            raise HTTPException(404, "That isn't in it")
        if (entry["size"] or 0) > MOST_ONE_FILE:
            raise HTTPException(413, "That one is too big to show from here. Unpack it instead")
        if entry["locked"]:
            if not password:
                raise Refused(NEEDS, True)
            _check_password(full, path, password, CHECK_SECONDS)    # all of it, before a single byte is sent
        with _list_file([path]) as names:
            run = Run("x", full, "-so", f"-i@{names}", password=password)
            run.within(SENDING_SECONDS)     # a browser that's gone before the first byte never gets to stream()'s end
            try:
                assert run.last.stdout
                first = run.last.stdout.read(1 << 20)   # 7z has read the list by the time it says anything, or ends
                if not first:
                    code, said = run.result()
                    if code not in (0, 1):
                        raise _why(code, said, password)
            except BaseException:
                run.close()
                raise
    except Refused as e:
        raise HTTPException(400, e.said) from None
    return run, first, posixpath.basename(path) or "file"


@router.post("/api/items/{item_id:int}/archive/file")         # (:int, as /api/file: what is sent has its line in the activity log)
async def one_file(item_id: int, body: dict = Body(...)):
    """The bytes of one file in it, for showing or saving. Nothing is unpacked."""
    run, first, name = await run_in_threadpool(_one, item_id, body)

    async def stream() -> Any:
        try:
            chunk, sent = first, 0
            while chunk:
                sent += len(chunk)
                if sent > MOST_ONE_FILE:
                    raise RuntimeError("a file in an archive is bigger than it says")
                yield chunk
                assert run.last.stdout
                chunk = await run_in_threadpool(run.last.stdout.read, 1 << 20)
            code, _ = await run_in_threadpool(run.result)
            if code not in (0, 1):
                raise RuntimeError("7z stopped in the middle of a file")     # cuts the download off: it isn't all there
        finally:
            run.close()
    return StreamingResponse(stream(), media_type="application/octet-stream",
                             headers={"Content-Disposition": f"attachment; filename*=utf-8''{quote(name, safe='', errors='replace')}",
                                      "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- unpacking
class Job:
    def __init__(self, item_id: int, name: str) -> None:
        u = accounts.current()
        self.who = (u.get("id"), u.get("name"))
        self.id, self.item_id, self.name = secrets.token_hex(12), item_id, name
        self.state, self.written, self.files = "waiting", 0, 0
        self.total: int | None = None
        self.path: str | None = None
        self.error: str | None = None
        self.left_out = 0               # links
        self.is_folder = self.password = False
        self.stop = threading.Event()
        self.ended = 0.0

    def public(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in ("id", "item_id", "name", "state", "written", "total", "files", "path", "is_folder", "left_out", "error", "password")}

    def end(self, state: str, error: str | None = None, password: bool = False) -> None:
        self.error, self.password, self.ended = error, password, time.monotonic()
        self.state = state


JOBS: dict[str, Job] = {}
_jobs_lock = threading.Lock()
_slots = threading.Semaphore(AT_ONCE)


def _forget_old() -> None:
    with _jobs_lock:
        for j in [j for j in JOBS.values() if j.ended and time.monotonic() - j.ended > FORGOTTEN_AFTER]:
            del JOBS[j.id]


def _job(job: str) -> Job:
    _forget_old()
    j = JOBS.get(job)
    u = accounts.current()
    if not j or j.who != (u.get("id"), u.get("name")):
        raise HTTPException(404, "not found")
    return j


def _stem(name: str) -> str:
    """The archive's name without its ending."""
    cut = re.sub(r"(\.tar\.(gz|bz2|xz|zst|lzma|z)|\.part\d+\.rar|\.(zip|7z|rar)\.001)$", "", name, flags=re.I)
    return _clean(cut if cut != name else os.path.splitext(name)[0], "Unpacked")


def _clean(name: str, instead: str = "_") -> str:
    """A name from inside an archive, made into one that a file or folder here may have (files._name)."""
    n = os.fsencode(name).decode("utf-8", "replace").translate(organize.UNSEEN)
    n = "".join("_" if c in files.BAD_NAME or ord(c) < 32 or ord(c) in organize.UNSEEN else c for c in n).strip()
    if n in ("", ".", ".."):
        return instead
    stem, ext = os.path.splitext(n)
    if len(ext.encode()) > 40:
        stem, ext = n, ""
    while len(stem) + len(ext) > 200 or len((stem + ext).encode()) > organize.NAME_BYTES:
        stem = stem[:-1]
    return (stem + ext).strip() or instead


def _amount(n: int) -> str:
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit in ("bytes", "KB") else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _checks(rel_folder: str, name: str, is_folder: bool) -> str:
    """May this account put a thing of this name into the archive's folder? The same questions in the same order as an
    upload's (files.upload). The folder's real path."""
    rel, full = files._abs(rel_folder)
    fname = files._name(name)
    there = posixpath.join(rel, fname)
    files._not_ours(there)
    with db.connect() as c:
        files._no_lock_left(c, there)           # nothing takes the name of a locked folder that's gone, as with a new folder
        if rel:
            def away() -> None:
                accounts.need("add", there)
                raise HTTPException(409, AWAY)
            files._guard(c, rel, missing=away)
        files._guard(c, there)
        files._not_the_nas(c, there, folder=is_folder)
        accounts.need("add", there)
        files._its_there(c, full)
    if not os.path.isdir(full):
        raise HTTPException(409, AWAY)
    files._fits(full, fname)
    return full


@router.post("/api/items/{item_id}/unpack")
def unpack(item_id: int, request: Request, body: dict = Body(default={})):
    """Start unpacking it beside itself (schemas.UnpackJob): everything, or the `paths` given."""
    full, name, rel = _archive(item_id)
    password = _password(body)
    paths = body.get("paths")
    if paths is not None and not (isinstance(paths, list) and all(isinstance(p, str) for p in paths)):
        raise HTTPException(400, "Say which files")
    folder_rel = posixpath.dirname(rel)
    folder = _checks(folder_rel, _stem(name), True)
    if not shutil.which("7z"):
        raise HTTPException(501, NO_7Z)
    _forget_old()
    job = Job(item_id, name)
    pick: list[str] = []
    skip: list[str] = []
    stream = False
    if paths or not COMPRESSED_TAR.search(full):
        listed, kind = True, ""
        entries: list[dict[str, Any]] = []
        try:
            kind, entries = _listing(full, name, password)
        except Refused as e:
            if e.said == SLOW and not paths:
                listed = False          # as a compressed tar: the room on the drive is watched, and links aren't made
            elif not e.password:
                raise HTTPException(400, e.said) from None
            else:
                job.end("failed", e.said, True)
                JOBS[job.id] = job
                return job.public()
        stream = kind.lower() in STREAMS
        shown = _files(entries)
        if paths:
            have = {e["path"]: e for e in shown}
            if not all(p in have and "\n" not in p and "\r" not in p for p in paths):
                raise HTTPException(400, "One of those isn't in it")
            pick = list(dict.fromkeys(paths))
            shown = [have[p] for p in pick]
        job.total = _total(shown) if listed else None
        skip = [e["path"] for e in entries if e["link"]]
        job.left_out = 0 if paths else len(skip)
        free = shutil.disk_usage(folder).free
        if free < (job.total or 0) + SPARE:
            raise HTTPException(507, f"There isn't room for it: it needs {_amount((job.total or 0) + SPARE)} and {_amount(free)} is free")
        if not password and any(e["locked"] for e in shown):
            job.end("failed", NEEDS, True)
            JOBS[job.id] = job
            return job.public()
    with _jobs_lock:
        if sum(not j.ended for j in JOBS.values()) >= MOST_JOBS:
            raise HTTPException(429, "Too many are waiting to be unpacked. Try again when some are done")
        JOBS[job.id] = job
    # A gzip file says its size only up to 4 GB, so what it says isn't held against it (the room on the drive still is)
    limit = None if job.total is None or stream else job.total + job.total // 10 + OVER
    context = contextvars.copy_context()        # the account goes along
    threading.Thread(target=context.run, args=(_work, job, full, folder_rel, folder, [password], pick, skip, limit, request), daemon=True).start()
    return job.public()


@router.get("/api/unpack/{job}")
def unpacking(job: str):
    return _job(job).public()


@router.post("/api/unpack/{job}/cancel")
def cancel(job: str):
    j = _job(job)
    j.stop.set()
    return j.public()


def _measure(top: str) -> tuple[int, int]:
    """How many bytes and files are in there now."""
    size = count = 0
    for folder, _, names in os.walk(top):
        for n in names:
            with contextlib.suppress(OSError):
                size += os.lstat(os.path.join(folder, n)).st_size
                count += 1
    return size, count


def _too_much(job: Job, out: str, limit: int | None) -> None:
    job.written, job.files = _measure(out)
    if limit is not None and job.written > limit:
        raise Refused("It's far bigger than it says it is, so it was stopped")
    if job.files > MOST_ENTRIES:
        raise Refused(CROWDED)
    if shutil.disk_usage(out).free < SPARE:
        raise Refused("It was stopped: there isn't room for it on the drive")


def _extract(job: Job, full: str, out: str, secret: list[str], pick: list[str], skip: list[str], limit: int | None) -> None:
    """7z unpacks into `out`, watched: stopped when cancelled, or when it takes more than it should."""
    with _list_file(pick) as wanted, _list_file(skip) as unwanted:
        switches = ["-snl-", "-o."]       # no symbolic links are made: one could lead what follows it out of the folder
        if pick:
            switches.append(f"-i@{wanted}")
        if skip:
            switches.append(f"-x@{unwanted}")
        password = secret.pop()
        given = bool(password)
        # (Run from inside `out`, so what it writes stays in there even if a folder above is renamed meanwhile)
        run = Run("x", full, *switches, password=password, stdout=subprocess.DEVNULL, cwd=out)
        password = ""
        try:
            wait, looked = WATCH, time.monotonic()
            while run.last.poll() is None:
                if job.stop.wait(min(0.1, WATCH)):
                    raise Cancelled
                if time.monotonic() - looked >= wait:
                    _too_much(job, out, limit)
                    # A folder with very many files takes long to add up: not more than a fifth of the time goes on it
                    wait, looked = max(WATCH, 5 * (time.monotonic() - looked - wait)), time.monotonic()
            code, said = run.result()
        finally:
            run.close()
    _too_much(job, out, limit)                      # a quick one may be done before it was ever looked at
    if code not in (0, 1) and not _only_links(said):
        raise _why(code, said, "x" if given else "")


def _open_up(top: str) -> None:
    """An archive can give a folder rights that keep even Nasby (when it isn't root) from looking in or removing it."""
    for folder, dirs, _ in os.walk(top):
        for d in dirs:
            full = os.path.join(folder, d)
            with contextlib.suppress(OSError):
                if not os.path.islink(full):
                    os.chmod(full, stat.S_IMODE(os.lstat(full).st_mode) | 0o700)


def _tidy(out: str, above: str) -> None:
    """Only plain files and folders stay, with names that can be used and the owner and rights of what's made beside them."""
    _open_up(out)
    here: dict[tuple[int, int], int] = {}
    for folder, _, names in os.walk(out):
        for n in names:
            st = os.lstat(os.path.join(folder, n))
            here[st.st_dev, st.st_ino] = here.get((st.st_dev, st.st_ino), 0) + 1
    for folder, dirs, names in os.walk(out, topdown=False):
        for n in (*names, *dirs):
            full = os.path.join(folder, n)
            st = os.lstat(full)
            is_dir = stat.S_ISDIR(st.st_mode)
            if _junk(n) or n == "__MACOSX" or n.startswith(before.HIDDEN):
                shutil.rmtree(full) if is_dir else os.unlink(full)
                continue
            if not is_dir and (not stat.S_ISREG(st.st_mode) or st.st_nlink > here.get((st.st_dev, st.st_ino), 0)):
                os.unlink(full)
                continue
            if (clean := _clean(n)) != n:
                os.rename(full, full := organize._unique(os.path.join(folder, clean), folder=is_dir))
            (organize._as_above if is_dir else organize.match_owner)(full, above)


def _place(job: Job, out: str, folder_rel: str, folder: str) -> str:
    """What was unpacked gets its name beside the archive: the one thing there is by its own, or a folder called after
    the archive. Never over anything that's there."""
    top = os.listdir(out)
    if not top:
        raise Refused("There's nothing in it")
    if len(top) == 1:
        src, name = os.path.join(out, top[0]), top[0]
    else:
        src, name = out, _stem(job.name)
    job.is_folder = os.path.isdir(src)
    if _checks(folder_rel, name, job.is_folder) != folder:          # asked again: a folder can be locked meanwhile
        raise Refused(AWAY)
    if job.stop.is_set():
        raise Cancelled
    if src == out:
        organize._as_above(out, folder)
    want = os.path.join(folder, name)
    if not job.is_folder:
        return organize.place(src, want)
    while True:
        dst = organize._unique(want, folder=True)
        try:
            organize._give(src, dst)
            return dst
        except OSError:
            if not os.path.lexists(dst):
                raise


def _index(dest: str) -> None:
    """In the index straight away, as an upload is."""
    from . import storage
    new = [dest] if not os.path.isdir(dest) else (os.path.join(d, f) for d, _, fs in os.walk(dest) for f in fs)
    with db.connect() as c:
        sorter = appfiles.Sorter({d["name"] for d in storage.configured(c)})
        for n, full in enumerate(new):
            if n >= SHOWN:
                files._rescan(c)        # the scan finds the rest
                break
            rel = os.path.relpath(full, files._root())
            if files._scans_keep(c, rel, sorter=sorter) and scanner.index_one(c, rel) is not None:
                c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, %s)", (rel, os.path.getsize(full)))


def _work(job: Job, full: str, folder_rel: str, folder: str, secret: list[str], pick: list[str], skip: list[str], limit: int | None,
          request: Request) -> None:
    taken = False
    state, about_password, dest = "failed", False, ""
    error: str | None = "It couldn't be unpacked"
    try:
        while not (taken := _slots.acquire(timeout=0.1)):
            if job.stop.is_set():
                raise Cancelled
        if job.stop.is_set():
            raise Cancelled
        job.state = "running"
        with files._disk():
            # The folder is held open: should it be renamed meanwhile, the hidden folder is still found in it and removed
            held = os.open(folder, os.O_DIRECTORY | getattr(os, "O_PATH", os.O_RDONLY))
            staging = ""
            try:
                staging = tempfile.mkdtemp(prefix=".nasby-unpack-", dir=folder)
                ino = os.stat(staging).st_ino
                out = os.path.join(staging, "out")          # made as any new folder is; the one around it is Nasby's alone
                os.mkdir(out)
                _extract(job, full, out, secret, pick, skip, limit)
                if not os.path.isdir(out) or os.stat(staging).st_ino != ino:
                    raise Refused(AWAY)
                if COMPRESSED_TAR.search(full) and not pick:    # not looked into before, so its links are counted now
                    with contextlib.suppress(Refused):
                        job.left_out = sum(e["link"] for e in _listing(full, job.name, "")[1])
                _tidy(out, folder)
                job.written, job.files = _measure(out)
                dest = _place(job, out, folder_rel, folder)
            finally:
                secret.clear()
                try:
                    if staging:
                        _open_up(staging)
                        shutil.rmtree(os.path.basename(staging), dir_fd=held, ignore_errors=True)
                finally:
                    os.close(held)
        state, error = "done", None
    except Cancelled:
        state, error = "cancelled", None
    except Refused as e:
        error, about_password = e.said, e.password
    except HTTPException as e:
        error = str(e.detail)
    except OSError as e:
        error = "The NAS is full" if e.errno in (errno.ENOSPC, errno.EDQUOT) else f"The NAS couldn't write there ({e.strerror})."
    except Exception as e:
        log.warning("unpacking failed: %s", type(e).__name__)
    finally:
        secret.clear()
        if taken:
            _slots.release()
        try:
            if dest:
                job.path = os.path.relpath(dest, files._root())
                try:
                    _index(dest)
                    tasks.wake()
                    memo.touched()
                    activity.log("move", f"Unpacked {job.name} into {job.path}", request)
                except Exception as e:          # the files are there; a scan will find them
                    log.warning("unpacked, but not put in the index: %s", type(e).__name__)
        finally:
            job.end(state, error, about_password)       # never left "running"
