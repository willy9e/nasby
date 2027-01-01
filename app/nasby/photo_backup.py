"""A phone's photo backup: every photo arrives whole, once, and checked.

The phone says what it has (content, size, date), and Nasby says what's missing, where it goes and what it's called. Big files
come in pieces, in any order. A photo can be several files (its `parts`), and they get their names together, when all of
them are there and are what the phone said. Until then they wait under hidden names in the folder they're for.

What a phone is told of a file that its account may not see is what it's told of one that isn't there (_counts)."""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import hashlib
import logging
import os
import posixpath
import re
import secrets
import shutil
import stat
import tempfile
import threading
import unicodedata
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from datetime import date, datetime, timedelta, timezone
from functools import partial
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from . import accounts, activity, config, db, extract, files, formats, integrity, locked, memo, organize, scanner, sensitive, storage, tasks, versions
from .albums import me
from .routes.common import edit_name, photo_name

log = logging.getLogger("nasby.photo_backup")
router = APIRouter()

PIECE = 64 * 1024 * 1024
MOST = 50                       # photos in one question
KINDS = ("photo", "video", "motion", "raw", "edit", "edit_motion")
MAIN, EDITS = ("photo", "video"), ("edit", "edit_motion")
PATTERN = "{year}/{year}-{month}"
DEEP, LONG = 6, 200             # how many folders a pattern may make in each other, and its letters
WAIT = 20                       # seconds the last piece waits for the photo to get its name; the phone asks again after that
TRIES = 3                       # as often as this a photo may arrive as something else than the phone said
KEEP_DAYS = 7
IMPORT = "Import from Immich"   # the "phone" of what immich_import.py brings
GONE = (404, "Nobody is waiting for that. Ask again what's missing")
MOVED = (409, "The photo it belongs to was moved or changed meanwhile. Ask again what's missing")
WRONG = "What arrives of it isn't what the phone said it would be. It may have changed on the phone"


# ---------------------------------------------------------------- names
def _numbered(stem: str) -> tuple[str, int]:
    """A name and the number behind it: ("IMG_7", 2) of "IMG_7 (2)"."""
    m = re.fullmatch(r"(.+) \(([1-9][0-9]{0,5})\)", stem, re.S)
    return (m[1], int(m[2])) if m else (stem, 1)


def _with(base: str, n: int) -> str:
    return base if n == 1 else f"{base} ({n})"


def _edit_of(stem: str) -> str | None:
    """What this name would be taken for the edit of (routes/common.py says so)."""
    photo, is_edit = photo_name(stem + ".x")
    return photo if is_edit and photo else None


def _names(stem: str, parts: list[dict[str, Any]]) -> dict[str, str]:
    return {p["kind"]: (edit_name(stem) if p["kind"] in EDITS else stem) + p["ending"] for p in parts}


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _sort(ending: str) -> str:
    ending = ending.lower()
    return "clip" if ending in formats.VIDEO_EXT else "raw" if ending in config.RAW_EXT else "still" if ending in config.IMAGE_EXT else ""


def _plain(name: str) -> str:
    """A name from the phone, with a dash for what no name may have: a photo isn't left behind for a colon."""
    return "".join("-" if ch in files.BAD_NAME else ch for ch in name.translate(organize.UNSEEN)).strip()


def _split(name: str) -> tuple[str, str]:
    stem, ending = os.path.splitext(_plain(name))
    if not ending:
        raise HTTPException(400, "Its name doesn't say what kind of file it is")
    stem = organize.cut(stem, 180).strip()          # a long one isn't left behind either, and there's room for "-edited" and a number
    files._name(stem + ending)
    return stem, ending


def _folders(pattern: Any, day: date, device: str) -> str:
    """The folder in the backup folder that a photo of this day goes into."""
    if not isinstance(pattern, str) or len(pattern) > LONG:
        raise HTTPException(400, f"The folders for photos can take {LONG} letters")
    if not pattern.strip("/ "):
        return ""
    parts = pattern.strip("/").split("/")
    if len(parts) > DEEP:
        raise HTTPException(400, f"The folders for photos can be {DEEP} deep")
    its = {"{year}": f"{day.year:04d}", "{month}": f"{day.month:02d}", "{day}": f"{day.day:02d}", "{device}": _plain(device).strip(" .") or "Phone"}
    out = []
    for part in parts:
        plain = re.sub(r"\{(year|month|day|device)\}", "", part)
        name = re.sub(r"\{(year|month|day|device)\}", lambda m: its[m[0]], part).strip()
        if "{" in plain or "}" in plain:
            raise HTTPException(400, "The folders for photos can use {year}, {month}, {day}, {device} and plain words")
        if name.startswith(".") or name.endswith(".") or scanner.excluded(name) or name in scanner.ALWAYS_SKIP:
            raise HTTPException(400, f"A folder for photos can't be called “{name}”")
        out.append(files._name(name))
    return "/".join(out)


# ---------------------------------------------------------------- what the phone says
def _bad(what: str) -> HTTPException:
    return HTTPException(400, what)


def _read(photo: Any) -> dict[str, Any]:
    """One photo out of the question. What can't be made sense of is the app's mistake, and refuses all of it."""
    if not isinstance(photo, dict) or not isinstance(photo.get("id"), str) or not 0 < len(photo["id"]) <= 200:
        raise _bad("Every photo needs its id")
    parts = photo.get("parts")
    if not isinstance(parts, list) or not parts or not all(isinstance(p, dict) for p in parts):
        raise _bad("Every photo needs its parts")
    kinds = [p.get("kind") for p in parts]
    if any(k not in KINDS for k in kinds) or len(set(kinds)) != len(kinds) or sum(k in MAIN for k in kinds) != 1:
        raise _bad("A photo is one photo or video, and at most one of each other part")
    for p in parts:
        if not isinstance(p.get("name"), str) or not isinstance(p.get("size"), int) or isinstance(p["size"], bool) or not 0 <= p["size"] < 1 << 62:
            raise _bad("Every part needs its name and size")
        if not all(isinstance(p.get(k), str) and re.fullmatch(rf"[0-9a-f]{{{n}}}", p[k]) for k, n in (("hash", 40), ("sha256", 64))):
            raise _bad("Every part needs its hash and sha256")
    taken = photo.get("taken")
    try:
        when = datetime.fromisoformat(taken) if taken else None
        if when and not when.tzinfo:
            when = when.replace(tzinfo=timezone.utc)
        if when:
            when.timestamp(), when.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        raise _bad("That isn't a date a photo can be from") from None
    return {"id": photo["id"], "taken": when, "parts": [{k: p[k] for k in ("kind", "name", "size", "hash", "sha256")} for p in sorted(parts, key=lambda p: KINDS.index(p["kind"]))]}


def _named(photo: dict[str, Any]) -> str:
    """Its name without the ending. Each part gets its own ending. Refuses what can't be stored."""
    name = ""
    for p in photo["parts"]:
        if not p["size"]:
            raise _bad("It's empty")
        if p["size"] > files.MAX_UPLOAD:
            raise HTTPException(413, "It's bigger than 20 GB")
        stem, p["ending"] = _split(p["name"])
        if p["kind"] in MAIN:
            name = stem
    if len({_fold(n) for n in _names(name, photo["parts"]).values()}) < len(photo["parts"]):
        raise _bad("Two of its parts would have the same name")
    return name


# ---------------------------------------------------------------- what's there
def _anothers(c, at: str) -> bool:
    """In somebody else's private folder? For the owner and an Admin too, who may look in there: what's in it isn't theirs to count on."""
    home = accounts.home_of()
    if home and accounts._in(at, [home]) or not accounts._in(at, [config.HOMES_FOLDER]):
        return False
    top = "/".join(at.split("/")[:config.HOMES_FOLDER.count("/") + 2])
    return not accounts.runs_it() or accounts.whose_home(c, top) is not None


def _counts(c, row: dict[str, Any], shut: list[str]) -> bool:
    """Whether a file that the index has is one the phone may count on: a real one, as the index knows it, where this account
    may open it. Not in the Trash, a locked folder, somebody else's private one, nor among what was put back from off-site."""
    try:
        rel, full = files._abs(row["path"])
    except HTTPException:
        return False
    for at in (rel, os.path.relpath(full, files._root())):
        if accounts._in(at, [accounts.RESTORED, *scanner.ALWAYS_SKIP]) or locked.is_locked(c, at, shut) or _anothers(c, at):
            return False
    try:
        st = os.lstat(os.path.join(files._root(), rel))
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and integrity._same_stat(row, st)


class Look:
    """Which of these parts are on the NAS for this account. Asked of the index first, with all that the account may not see left
    out there: of a file that's somebody else's, neither the answer nor the time it takes says a thing."""

    def __init__(self, c, parts: list[dict[str, Any]]) -> None:
        self.c, self.sure = c, dict[Any, bool]()
        self.shut = [*locked.folders(c), *scanner.locked_roads(c)]
        sc, sp = accounts.scope_sql("i.path")
        hashes, sizes = [p["hash"] for p in parts], [p["size"] for p in parts]
        # One that hasn't been read yet has no hash: of the same size, it's compared too. Nor one that the bit-rot check found damaged
        self.rows = c.execute(f"""
            SELECT i.id, i.path, i.name, i.size, i.mtime, i.hash, s.sha256 FROM items i
            LEFT JOIN photo_sums s ON s.item_id = i.id AND s.size = i.size AND s.mtime = i.mtime
            WHERE (i.hash = ANY(%s) OR i.hash IS NULL) AND i.size = ANY(%s){sc}{sensitive.sql('i.')}
              AND NOT EXISTS (SELECT 1 FROM integrity_issues d WHERE d.item_id = i.id AND d.resolved IS NULL) ORDER BY i.id""",
                              (hashes, sizes, *sp)).fetchall()
        # What came this way into a folder that the index leaves out is known here alone
        self.rows += c.execute("""
            SELECT NULL AS id, p.path, NULL AS name, p.size, p.mtime, p.hash, p.sha256 FROM photo_send_parts p JOIN photo_sends s ON s.id = p.send
            WHERE p.path IS NOT NULL AND p.item_id IS NULL AND s.state = 'done' AND s.who = %s AND p.hash = ANY(%s)""", (me(), hashes)).fetchall()
        # What's locked leaves the index, but for a moment, or on another road there. Before the disk is asked anything about it
        self.rows = [r for r in self.rows if not locked.is_locked(c, r["path"], self.shut)]

    def _is(self, row: dict[str, Any]) -> bool:
        if row["path"] not in self.sure:
            self.sure[row["path"]] = _counts(self.c, row, self.shut)
        return self.sure[row["path"]]

    def of(self, p: dict[str, Any]) -> tuple[list[dict[str, Any]], list[int]]:
        """The files that are this part, and those of which it isn't known yet."""
        alike, open_ = [], []
        for r in self.rows:
            if r["size"] != p["size"] or r["hash"] not in (None, p["hash"]):
                continue
            whole = r["hash"] and r["size"] <= extract.FULL_HASH_LIMIT          # the hash of a bigger one is only of samples
            if not whole and r["sha256"] not in (None, p["sha256"]) or not self._is(r):
                continue
            if whole or r["sha256"]:
                alike.append(r)
            else:
                open_.append(r["id"])
        return alike, open_


_to_compare: dict[int, None] = {}
_comparing = threading.Lock()
_compares = False


def _compare(ids: list[int]) -> None:
    """Works out the SHA-256 of these files, one after the other, and remembers it. Nobody waits for it."""
    global _compares
    with _comparing:
        _to_compare.update(dict.fromkeys(ids))
        if _compares or not _to_compare:
            return
        _compares = True
    threading.Thread(target=_compare_all, name="photo-compare", daemon=True).start()


def _compare_all() -> None:
    global _compares
    while True:
        with _comparing:
            if not _to_compare:
                _compares = False
                return
            iid = next(iter(_to_compare))
        try:
            _compare_one(iid)
        except Exception as e:
            log.warning("couldn't compare a file with a phone's: %s", e)
        with _comparing:
            _to_compare.pop(iid, None)


def _compare_one(iid: int) -> None:
    with db.connect() as c:
        row = c.execute("SELECT id, path, size, mtime FROM items WHERE id = %s", (iid,)).fetchone()
    if not row:
        return
    full = os.path.join(files._root(), row["path"])
    try:
        if not integrity._same_stat(row, os.lstat(full)):
            return
        try:
            sha = organize._digest(full)
        except OSError:
            sha = ""
        if not integrity._same_stat(row, os.lstat(full)):
            return
    except OSError:                             # it's gone, or its drive is
        return
    with db.connect() as c:
        _remember(c, iid, row["size"], row["mtime"], sha)


def _remember(c, iid: int, size: int, mtime: datetime, sha: str) -> None:
    c.execute("""INSERT INTO photo_sums (item_id, size, mtime, sha256) VALUES (%s, %s, %s, %s)
                 ON CONFLICT (item_id) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, sha256 = excluded.sha256""", (iid, size, mtime, sha))


# ---------------------------------------------------------------- where it goes
def _may_go(c, folder: str) -> tuple[str, str]:
    """A folder that this account may add photos to now: its path, and where it is on the disk. Asked again with every piece."""
    rel, full = files._abs(folder)
    at = posixpath.join(rel, "x")
    files._not_ours(at)
    files._guard(c, at)
    files._not_the_nas(c, at)
    accounts.need("add", at)
    if any(_anothers(c, p) for p in (at, posixpath.join(os.path.relpath(full, files._root()), "x"))):
        raise _bad("That's in somebody's private folder. Pick another one")
    files._its_there(c, full)
    if os.path.lexists(full) and not os.path.isdir(full):
        raise _bad(f"{rel} is a file, and photos can only go into a folder")
    return rel, full


def _was_sent_to(c, root: str) -> bool:
    return bool(c.execute("SELECT 1 FROM photo_backup_folders WHERE who = %s AND folder = %s", (me(), root)).fetchone())


def _goes_to(c, root: str) -> None:
    """This account's photos are in there, so it's to be there from now on."""
    c.execute("INSERT INTO photo_backup_folders (who, folder) VALUES (%s, %s) ON CONFLICT DO NOTHING", (me(), root))


def _bare(full: str) -> bool:
    """Nothing in it, but for what a NAS or a computer puts there by itself. (A photo that's on its way counts.)"""
    with files._disk():
        return all(scanner.excluded(n) and not n.startswith(scanner.HIDDEN) for n in os.listdir(full))


class _Gone(HTTPException):
    """The backup folder that photos were sent to isn't there any more, or is empty. The app offers to choose another
    or to send everything again, and for any other 409 it waits: so the reply says which it is (`gone`), beside why."""


def _root(c, body: dict[str, Any]) -> str:
    """The backup folder, when photos may go there now. One that photos were sent to, and that's gone or empty since, may be on
    a drive that isn't there, or was moved: nothing is sent again until somebody says so."""
    folder = body.get("folder")
    if not isinstance(folder, str) or not folder.strip("/ "):
        raise _bad("Pick a folder for the photos")
    rel, full = _may_go(c, folder)
    if body.get("again") is True:
        c.execute("DELETE FROM photo_backup_folders WHERE who = %s AND folder = %s", (me(), rel))
    elif _was_sent_to(c, rel) and (not os.path.isdir(full) or _bare(full)):
        files._rescan(c)                        # until it's looked, the index has them at the old place, and nobody can go on at the new one
        raise _Gone(409, f"The photos that were sent to {rel} aren't there any more. The folder may have been moved or emptied, or its drive isn't connected.")
    if not os.path.isdir(full):
        files._no_lock_left(c, rel)
    return rel


def _beside(c, rel: str, full: str, main: str, parts: list[dict[str, Any]]) -> dict[str, tuple[str, int | None]] | None:
    """The names that parts get beside their photo, which is there already as `main`, each with the earlier edit it goes over. None
    when one can't have its name: something else has it."""
    stem = os.path.splitext(main)[0]
    there: dict[tuple[str, str], list[str]] = {}
    for n in os.listdir(full):
        s, e = os.path.splitext(n)
        if _sort(e):
            there.setdefault((_fold(s), _sort(e)), []).append(n)
    out: dict[str, tuple[str, int | None]] = {}
    for p in parts:
        name = _names(stem, [p])[p["kind"]]
        files._fits(full, name)
        had, old = there.get((_fold(os.path.splitext(name)[0]), _sort(p["ending"])), []), None
        if had:
            if p["kind"] not in EDITS or len(had) > 1:
                return None
            row = c.execute("SELECT id FROM items WHERE path = %s", (posixpath.join(rel, had[0]),)).fetchone()
            try:
                old = row and files._changeable(c, row["id"])[0]["id"]          # its account may add files here: may it change this one?
            except HTTPException:
                return None
            if not old:
                return None
        elif os.path.lexists(os.path.join(full, name)):
            return None
        out[p["kind"]] = name, old
    return out


def _new_names(c, rel: str, full: str, stem: str, parts: list[dict[str, Any]]) -> dict[str, tuple[str, int | None]]:
    """The names for a whole new photo: one number for all its parts, the first under which nothing there would be taken for
    another part of it, nor this for a part of a photo that's there."""
    names = os.listdir(full)
    taken = {_fold(os.path.splitext(n)[0]) for n in names if _sort(os.path.splitext(n)[1])}
    every = {_fold(n) for n in names}
    base, n = _numbered(stem)
    while True:
        at = _with(base, n)
        its = _names(at, parts)
        n += 1
        if any(_fold(s) in taken for s in (at, edit_name(at), _edit_of(at)) if s) or any(_fold(x) in every for x in its.values()):
            continue
        # A file that's gone, and that the index still has, would give this one its tags and albums
        if c.execute("SELECT 1 FROM items WHERE path = ANY(%s) LIMIT 1", ([posixpath.join(rel, x) for x in its.values()],)).fetchone():
            continue
        for x in its.values():
            files._fits(full, x)
        return {k: (x, None) for k, x in its.items()}


def _near(full: str) -> str:
    """This folder, or the nearest above it that's there."""
    while not os.path.isdir(full):
        full = os.path.dirname(full)
    return full


class Room:
    """What's free on each disk, less what photos that are on their way still need. This account's own count for as long
    as they're open. Another's counts while it's really being sent, a piece of it in the last hour: any account could
    stop everybody's backup by announcing huge files and sending nothing. `phones`: only those, for the import from Immich."""

    def __init__(self, c, phones: bool = False) -> None:
        self.free: dict[int, int] = {}
        self.open: dict[int, int] = {}
        for r in c.execute("""SELECT s.folder, sum(greatest(p.size - cardinality(p.got)::bigint * %s, 0))::bigint AS n
                              FROM photo_sends s JOIN photo_send_parts p ON p.send = s.id WHERE s.state = 'open' AND s.device <> %s
                              AND (s.who = %s OR s.at > now() - interval '1 hour'
                                   AND EXISTS (SELECT 1 FROM photo_send_parts q WHERE q.send = s.id AND cardinality(q.got) > 0))
                              GROUP BY s.folder""", (PIECE, IMPORT, me())):
            self._add(r["folder"], r["n"])
        # The import has no pieces: what has come of its one photo is what's in its files
        for r in [] if phones else c.execute("""SELECT s.folder, p.tmp, p.size FROM photo_sends s JOIN photo_send_parts p ON p.send = s.id
                                                WHERE s.state = 'open' AND s.device = %s AND s.at > now() - interval '1 day'""", (IMPORT,)):
            there = 0
            with contextlib.suppress(OSError):
                there = os.stat(os.path.join(files._root(), r["folder"], r["tmp"] or "")).st_size if r["tmp"] else 0
            self._add(r["folder"], max(r["size"] - there, 0))

    def _add(self, folder: str, n: int) -> None:
        with contextlib.suppress(OSError):
            dev = os.stat(_near(os.path.join(files._root(), folder))).st_dev
            self.open[dev] = self.open.get(dev, 0) + n

    def needed(self, full: str) -> int:
        """What those that are on their way still need on the disk of this folder."""
        return self.open.get(os.stat(_near(full)).st_dev, 0)

    def take(self, full: str, need: int, counted: int = 0) -> None:
        """`counted`: as much of it is among what's open already."""
        near = _near(full)
        dev = os.stat(near).st_dev
        if dev not in self.free:
            self.free[dev] = shutil.disk_usage(near).free
        others = self.open.get(dev, 0) - counted
        if need > self.free[dev] - others:
            raise HTTPException(507, "There's no room for it on the NAS")
        self.open[dev] = others + need


# ---------------------------------------------------------------- the question
def _left(p: dict[str, Any]) -> list[int]:
    """The pieces of a part that aren't there yet."""
    return sorted(set(range(-(-p["size"] // PIECE))) - set(p["got"]))


def _todo(p: dict[str, Any]) -> int:
    return max(p["size"] - len(p["got"]) * PIECE, 0)


def _load(c, send: str, lock: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A photo on its way, of this account's, with its parts. Somebody else's isn't there."""
    s = c.execute(f"SELECT * FROM photo_sends WHERE id = %s AND who = %s{' FOR UPDATE' if lock else ''}", (send, me())).fetchone()
    if not s:
        raise HTTPException(*GONE)
    return s, _parts(c, send)


def _parts(c, send: str) -> list[dict[str, Any]]:
    return sorted(c.execute("SELECT * FROM photo_send_parts WHERE send = %s", (send,)).fetchall(), key=lambda p: KINDS.index(p["kind"]))


def _hidden(c, s: dict[str, Any], names: list[str]) -> None:
    """Takes away what had arrived of a photo that isn't waited for any more. It's Nasby's own, and nobody's file yet."""
    for n in names:
        if scanner.UNFINISHED.fullmatch(n):
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(files._root(), files._leads(s["folder"], conn=c), n))


@router.post("/api/photos/backup")
def ask(body: dict = Body(...)):
    """Which of these photos does the NAS have, and what's to be sent of the others? (schemas.PhotoBackup; the plan for it is in
    docs/superpowers/plans/2026-12-31-phone-backup.md.) Asked again about one that's on its way, it says what's still missing."""
    photos = body.get("photos")
    if not isinstance(photos, list) or len(photos) > MOST:
        raise _bad(f"Ask about at most {MOST} photos at a time")
    device = body.get("device")
    if not isinstance(device, str) or len(device) > 100:
        raise _bad("Say which phone it is")
    its = [_read(p) for p in photos]
    pattern = PATTERN if body.get("pattern") is None else body["pattern"]
    _folders(pattern, date(2000, 1, 1), device)             # wrong for one is wrong for all
    out: list[dict[str, Any]] = []
    with db.connect() as c:
        try:
            root = _root(c, body)
        except HTTPException as e:
            if e.status_code != 409:
                raise
            return JSONResponse({"detail": e.detail, "gone": isinstance(e, _Gone)}, status_code=409)
        look, room = Look(c, [p for x in its for p in x["parts"]]), Room(c)
        for x in its:
            try:
                with files._disk():
                    out.append({"id": x["id"], **_answer(c, x, root, pattern, device, look, room)})
            except HTTPException as e:
                out.append({"id": x["id"], "state": "no", "why": str(e.detail)})
    return {"piece": PIECE, "photos": out}


def _answer(c, x: dict[str, Any], root: str, pattern: str, device: str, look: Look, room: Room) -> dict[str, Any]:
    alike, unsure = {}, list[int]()
    for p in x["parts"]:
        alike[p["kind"]], maybe = look.of(p)
        if not alike[p["kind"]]:
            unsure += maybe
    if all(alike.values()):
        _forget(c, device, x["id"])
        if any(accounts._in(r["path"], [root]) for r in alike[x["parts"][0]["kind"]]):
            _goes_to(c, root)                   # a folder that was renamed and chosen again: when it goes once more, that's noticed too
        return {"state": "there"}
    if unsure:
        _compare(unsure)
        return {"state": "later"}
    name = _named(x)
    day = (x["taken"] or datetime.now().astimezone()).date()
    want = {"root": root, "name": name, "main_id": None, "taken": x["taken"], "parts": x["parts"],
            "folder": posixpath.join(root, _folders(pattern, day, device)).rstrip("/")}
    missing = [p for p in x["parts"] if not alike[p["kind"]]]
    mains = [r for r in alike[x["parts"][0]["kind"]] if r["id"] is not None]
    for r in sorted(mains, key=lambda r: not accounts._in(r["path"], [root])):
        folder = posixpath.dirname(r["path"])
        with contextlib.suppress(HTTPException, OSError):
            rel, full = _may_go(c, folder)
            if _beside(c, rel, full, posixpath.basename(r["path"]), missing) is not None:
                want |= {"folder": folder, "main_id": r["id"], "parts": missing}
                break
    return _open(c, x["id"], device, want, room)


def _forget(c, device: str, photo: str) -> None:
    """All of it is there by another way: what had arrived isn't needed."""
    for s in c.execute("SELECT * FROM photo_sends WHERE who = %s AND device = %s AND photo = %s AND state = 'open'", (me(), device, photo)).fetchall():
        _drop(c, s)


def _drop(c, s: dict[str, Any]) -> bool:
    with c.transaction():
        if not c.execute("SELECT 1 FROM photo_sends WHERE id = %s AND state = 'open' FOR UPDATE", (s["id"],)).fetchone():
            return False
        names = [p["tmp"] for p in _parts(c, s["id"]) if p["tmp"]]
        c.execute("DELETE FROM photo_sends WHERE id = %s", (s["id"],))
    _hidden(c, s, names)
    return True


def _open(c, photo: str, device: str, want: dict[str, Any], room: Room) -> dict[str, Any]:
    """The photo's place among those on their way: the one it had, when it's to come as before, or a new one. An edit made while
    a photo is being sent makes it another one, which takes over what had arrived: a piece of the earlier edit that's still
    coming in finds nobody waiting for it."""
    rel, full = _may_go(c, want["folder"])
    # said now, not after all of it has been sent. (The number that it may get needs room too)
    for n in _names(_with(want["name"], 99), want["parts"]).values():
        files._fits(_near(full), n)
    key = lambda s: tuple(s[k] for k in ("root", "folder", "name", "main_id", "taken"))
    same = lambda p: (p["kind"], p["ending"], p["size"], p["hash"], p["sha256"])
    stale: list[tuple[dict[str, Any], list[str]]] = []
    with c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(770245, hashtext(%s))", (me(),))         # the same question twice at once
        known = [(old, _parts(c, old["id"])) for old in c.execute(
            "SELECT * FROM photo_sends WHERE who = %s AND device = %s AND photo = %s AND state <> 'done' ORDER BY at DESC FOR UPDATE", (me(), device, photo)).fetchall()]
        if placing := next((old for old, _ in known if old["state"] == "placing"), None):
            _finishing(placing["id"])
            return {"state": "later"}
        s, had = next(((old, parts) for old, parts in known if key(old) == key(want) and {same(p) for p in parts} == {same(p) for p in want["parts"]}), (None, []))
        if s is None and c.execute("SELECT 1 FROM photo_sends WHERE who = %s AND device = %s AND photo = %s AND state = 'done' LIMIT 1", (me(), device, photo)).fetchone():
            look = Look(c, want["parts"])       # it can have got its place since it was looked for: then it isn't sent a second time
            if all(look.of(p)[0] for p in want["parts"]):
                return {"state": "later"}
        if s and s["tries"] >= TRIES:
            return {"state": "no", "why": WRONG}
        if s and (why := _failed.pop(s["id"], None)):
            return {"state": "no", "why": why}
        for old, parts in known:
            if old is s:
                continue
            c.execute("DELETE FROM photo_sends WHERE id = %s", (old["id"],))
            if s is None and old["folder"] == want["folder"]:
                had += parts
            else:
                stale.append((old, [p["tmp"] for p in parts if p["tmp"]]))
        for p in had:                           # a hidden file that's gone, with the folder it was in, is sent again
            if p["tmp"] and not os.path.isfile(os.path.join(full, p["tmp"])):
                p.update(tmp=None, got=[], checked=False)
                c.execute("UPDATE photo_send_parts SET tmp = NULL, got = '{}', checked = false WHERE send = %s AND kind = %s", (p["send"], p["kind"]))
        if s:
            parts = had
        else:
            came: dict[Any, dict[str, Any]] = {}
            for p in (p for p in had if p["tmp"]):
                if came.setdefault((p["size"], p["hash"], p["sha256"]), p) is not p:
                    stale.append(({"folder": want["folder"]}, [p["tmp"]]))
            parts = []
            for p in want["parts"]:
                old = came.pop((p["size"], p["hash"], p["sha256"]), None) or {"tmp": None, "got": [], "checked": False}
                parts.append({**p, **{k: old[k] for k in ("tmp", "got", "checked")}})
            stale += [({"folder": want["folder"]}, [p["tmp"]]) for p in came.values()]
        need = sum(map(_todo, parts))
        room.take(full, need, need if s else 0)
        if not s:
            sid = secrets.token_urlsafe(18)
            c.execute("""INSERT INTO photo_sends (id, who, device, photo, root, folder, name, main_id, taken) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                      (sid, me(), device, photo, *key(want)))
            for p in parts:
                c.execute("""INSERT INTO photo_send_parts (send, kind, ending, size, hash, sha256, tmp, got, checked) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                          (sid, *same(p), p["tmp"], p["got"], p["checked"]))
        else:
            sid = s["id"]
    for old, names in stale:
        _hidden(c, old, names)
    missing = [{"kind": p["kind"], "missing": m} for p in parts if (m := _left(p))]
    if not missing:                             # all of it is here: it was being checked when the phone, or Nasby, went away
        _finishing(sid)
        return {"state": "later"}
    return {"state": "send", "send": sid, "parts": missing}


# ---------------------------------------------------------------- a piece
class _Writer:
    """Whoever writes a piece now. The same piece can come a second time while the first is still on its way, or hangs: the last
    one that came is the one that writes. After the piece is written down as there nobody writes it any more: what was
    checked is what gets the photo's name."""

    def __init__(self, tmp: str, n: int) -> None:
        self.key, self.lock, self.off = (tmp, n), threading.Lock(), False
        with _writing:
            before, _writers[self.key] = _writers.get(self.key), self
        if before:
            with before.lock:
                before.off = True

    def mine(self) -> None:
        if self.off:
            raise HTTPException(409, "That piece is being sent a second time, so this one was left")

    def write(self, fd: int, data: bytes, at: int) -> None:
        with self.lock:
            self.mine()
            view = memoryview(data)
            while view:
                n = os.pwrite(fd, view, at)
                view, at = view[n:], at + n

    def done(self) -> None:
        with _writing:
            if _writers.get(self.key) is self:
                del _writers[self.key]


_writers: dict[tuple[str, int], _Writer] = {}
_writing = threading.Lock()


def _part(parts: list[dict[str, Any]], kind: str, n: int) -> dict[str, Any]:
    p = next((p for p in parts if p["kind"] == kind), None)
    if not p or not 0 <= n < -(-p["size"] // PIECE):
        raise HTTPException(404, "That photo has no such piece")
    return p


def _begin(send: str, kind: str, n: int) -> tuple[_Writer, str, int, int] | None:
    """Where a piece goes, and how long it is. None when it's there already."""
    with db.connect() as c:
        s, parts = _load(c, send)
        p = _part(parts, kind, n)
        if s["state"] != "open" or n in p["got"]:
            return None
        rel, full = _may_go(c, s["folder"])
        if not os.path.isdir(full):
            # Gone with what had arrived, or with the photo it's for, or with all that was sent before: that's for the phone to ask about
            if s["main_id"] or any(q["tmp"] for q in parts) or _was_sent_to(c, s["root"]) and not os.path.isdir(_may_go(c, s["root"])[1]):
                raise HTTPException(*files.AWAY)
            files._no_lock_left(c, rel)
            made: list[str] = []
            organize.make_dirs(full, made=made)
            if made:
                accounts.folder_made(c, os.path.relpath(made[0], files._root()))
        if accounts._in(s["folder"], [s["root"]]):          # not when it joins its photo somewhere else
            _goes_to(c, s["root"])
        with c.transaction():
            tmp = c.execute("SELECT tmp FROM photo_send_parts WHERE send = %s AND kind = %s FOR UPDATE", (send, kind)).fetchone()
            if not tmp:
                raise HTTPException(*GONE)
            if not (name := tmp["tmp"]):
                fd, at = tempfile.mkstemp(dir=full, prefix=scanner.HIDDEN + "upload-")
                os.close(fd)
                name = os.path.basename(at)
                c.execute("UPDATE photo_send_parts SET tmp = %s WHERE send = %s AND kind = %s", (name, send, kind))
        writer = _Writer(name, n)
        # Asked again now that nobody else can be writing it: it may have been finished just before
        now = c.execute("SELECT got FROM photo_send_parts WHERE send = %s AND kind = %s AND tmp = %s", (send, kind, name)).fetchone()
        if not now or n in now["got"]:
            writer.done()
            return None
    return writer, os.path.join(full, name), n * PIECE, min(PIECE, p["size"] - n * PIECE)


def _written(writer: _Writer, fd: int, send: str, kind: str, n: int) -> None:
    """The piece is on the disk, and only then it's written down as there."""
    with writer.lock:
        writer.mine()
        os.fsync(fd)
        with db.connect() as c, c.transaction():
            if not c.execute("SELECT 1 FROM photo_sends WHERE id = %s AND state = 'open' FOR UPDATE", (send,)).fetchone() or not c.execute(
                    """UPDATE photo_send_parts SET got = CASE WHEN %s = ANY(got) THEN got ELSE array_append(got, %s) END
                       WHERE send = %s AND kind = %s AND tmp = %s RETURNING 1 AS ok""", (n, n, send, kind, writer.key[0])).fetchone():
                raise HTTPException(*GONE)
            c.execute("UPDATE photo_sends SET at = now() WHERE id = %s", (send,))


def _missing(send: str) -> int:
    with db.connect() as c:
        s, parts = _load(c, send)
    return 0 if s["state"] != "open" else sum(len(_left(p)) for p in parts)


@router.put("/api/photos/backup/{send}/{kind}/{n}")
async def piece(request: Request, send: str, kind: str, n: int):
    """One piece of a part, as the request body. With the last one the photo is put in its place, and the answer says where."""
    from starlette.concurrency import run_in_threadpool as pool
    with files._disk():
        to = await pool(_begin, send, kind, n)
        if to is None:
            size = 0
            async for chunk in files._unless_silent(request).stream():          # heard out, as in files.upload
                size += len(chunk)
                if size > PIECE:
                    raise HTTPException(413, "That's more than a piece")
        else:
            writer, path, at, size = to
            odd = _bad(f"That piece has to be {size} bytes")
            fd = -1
            try:
                if (request.headers.get("content-length") or str(size)) != str(size):
                    raise odd
                fd = await pool(os.open, path, os.O_WRONLY | os.O_NOFOLLOW)
                came = 0
                async for chunk in files._unless_silent(request).stream():
                    if came + len(chunk) > size:
                        raise odd
                    if chunk:
                        await pool(writer.write, fd, chunk, at + came)
                    came += len(chunk)
                if came != size:
                    raise odd
                await pool(_written, writer, fd, send, kind, n)
            finally:
                writer.done()
                if fd >= 0:
                    await pool(os.close, fd)
    if left := await pool(_missing, send):
        return {"left": left, "done": False}
    job = asyncio.wrap_future(await pool(_finishing, send, request))
    await asyncio.wait({job}, timeout=WAIT)
    if not job.done():
        job.add_done_callback(lambda j: j.cancelled() or j.exception())         # (nobody hears of it here any more: _failed)
        # a film of many gigabytes is still being checked: asked again, it's "later" and then "there"
        return {"left": 0, "done": False}
    _failed.pop(send, None)                     # it's said here
    return job.result() or {"left": await pool(_missing, send), "done": False}


@router.delete("/api/photos/backup/{send}")
def give_up(send: str):
    """The phone doesn't send this one any more: what had arrived of it goes."""
    with db.connect() as c:
        s, _ = _load(c, send)
        if s["state"] == "open" and not _drop(c, s) or s["state"] == "placing":
            raise HTTPException(409, "All of it has arrived, and it's being put in its place")
    return {"ok": True}


# ---------------------------------------------------------------- all of it is here
_jobs: dict[str, Future] = {}
_jobs_lock = threading.Lock()
_at_once = threading.BoundedSemaphore(4)
_failed: dict[str, str] = {}                    # why one couldn't get its place, for when the phone asks again


def _finishing(send: str, request: Request | None = None) -> Future:
    """Checks a photo that has all its pieces and gives it its place, on a thread of its own: once, however many ask for it. As the account
    that asks."""
    with _jobs_lock:
        if send in _jobs:
            return _jobs[send]
        job = _jobs[send] = Future()
    job.set_running_or_notify_cancel()          # whoever stops waiting for it doesn't stop it
    ctx = contextvars.copy_context()

    def run() -> None:
        result: dict[str, Any] | None = None
        error: BaseException | None = None
        with _at_once:
            try:
                with files._disk():
                    result = _finish(send, request)
            except HTTPException as e:
                error = e
                if e.status_code != 404:
                    if len(_failed) > 1000:
                        _failed.clear()
                    _failed[send] = str(e.detail)
            except BaseException as e:
                log.exception("a phone's photo couldn't be put in its place")
                error = e
                _failed[send] = "The NAS couldn't put it in its place"
        with _jobs_lock:
            del _jobs[send]
        if error:
            job.set_exception(error)
        else:
            job.set_result(result)
    threading.Thread(target=lambda: ctx.run(run), name="photo-finish", daemon=True).start()
    return job


@contextlib.contextmanager
def _turn(c, number: int, key: str) -> Iterator[None]:
    """One at a time for this key, whichever process it's in. It ends with the connection, also when that breaks."""
    c.execute("SELECT pg_advisory_lock(%s, hashtext(%s))", (number, key))
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            c.execute("SELECT pg_advisory_unlock(%s, hashtext(%s))", (number, key))


def _is_it(path: str, p: dict[str, Any]) -> bool:
    """Is this file the part, to the last byte?"""
    st = os.lstat(path)
    return stat.S_ISREG(st.st_mode) and st.st_size == p["size"] and organize._digest(path) == p["sha256"] and extract.file_hash(path, p["size"]) == p["hash"]


def _finish(send: str, request: Request | None = None) -> dict[str, Any] | None:
    """The answer to the last piece, or None when a part has to come again."""
    with db.connect() as c:
        s, parts = _load(c, send)
        if s["state"] == "open":
            full = _may_go(c, s["folder"])[1]
    if s["state"] == "open":
        if any(_left(p) for p in parts):
            return None
        wrong = [p for p in parts if not p["checked"] and not _is_it(os.path.join(full, p["tmp"]), p)]           # reading a film takes a while: no connection is held
        with db.connect() as c:
            for p in parts:
                if p in wrong:
                    if c.execute("UPDATE photo_send_parts SET tmp = NULL, got = '{}' WHERE send = %s AND kind = %s AND tmp = %s RETURNING 1 AS ok",
                                 (send, p["kind"], p["tmp"])).fetchone():
                        _hidden(c, s, [p["tmp"]])
                elif not p["checked"]:
                    c.execute("UPDATE photo_send_parts SET checked = true WHERE send = %s AND kind = %s AND tmp = %s", (send, p["kind"], p["tmp"]))
            if wrong:
                c.execute("UPDATE photo_sends SET tries = tries + 1 WHERE id = %s", (send,))
                return None
    main = f"item {s['main_id']}" if s["main_id"] else parts[0]["sha256"]
    with db.connect() as c, _turn(c, 770243, main), _turn(c, 770244, s["folder"]):
        out = _place(c, send, request)
    memo.touched()
    tasks.wake()
    return out


def _said(c, s: dict[str, Any]) -> dict[str, Any]:
    """Where a photo that came is now, as far as this account sees it."""
    sc, sp = accounts.scope_sql()
    rows = {r["id"]: r["path"] for r in c.execute(f"SELECT id, path FROM items WHERE id = ANY(%s){sc}{sensitive.sql()}", (s["items"], *sp))}
    items = [i for i in s["items"] if i in rows]
    return {"left": 0, "done": True, "items": items, "path": rows.get(s["items"][0], "") if s["items"] else s["path"] or ""}


def _place(c, send: str, request: Request | None, imported: bool = False) -> dict[str, Any]:
    """The parts get their names. First it's written down which, so that what a power cut stops in the middle is carried on
    (settle), and scans pass by those names until all of it is there (scanner.ADDED). `imported`: it's from immich_import.py, which has
    looked for it here itself, by other rules, and tells of all of them in one line. And never over an edit that's there."""
    s, parts = _load(c, send)
    if s["state"] == "done":
        return _said(c, s)
    files._its_there(c, os.path.join(files._root(), files._leads(s["folder"], conn=c)))
    if s["state"] == "placing":
        try:
            rel, full = _may_go(c, s["folder"])
        except HTTPException:
            _take_back(c, s, parts)
            raise
    else:
        rel, full = _may_go(c, s["folder"])
        if not imported and (came := _came_already(c, s, parts, full)):
            return came
        names = _choose(c, s, parts, rel, full)
        if imported and any(old for _, old in names.values()):
            raise HTTPException(*MOVED)
        with c.transaction():
            if not c.execute("""UPDATE photo_sends SET state = 'placing' WHERE id = %s AND state = 'open'
                                AND NOT EXISTS (SELECT 1 FROM photo_send_parts WHERE send = %s AND NOT checked) RETURNING 1 AS ok""", (send, send)).fetchone():
                raise HTTPException(*GONE)
            for p in parts:
                name, p["replaces"] = names[p["kind"]]
                p["path"] = posixpath.join(rel, name)
                c.execute("UPDATE photo_send_parts SET path = %s, replaces = %s WHERE send = %s AND kind = %s", (p["path"], p["replaces"], send, p["kind"]))
    try:
        for p in sorted(parts, key=lambda p: (p["replaces"] is not None, p["kind"] in MAIN)):       # what can't be taken back comes last
            if p["replaces"] is None:
                _name_new(s, p, full)
            elif p["item_id"] is None:
                _go_over(c, s, p, full)
        organize._sync_dir(full)
        out = _record(c, s, parts, full)
    except BaseException:
        _take_back(c, s, parts)
        raise
    if not imported:
        activity.log("move", f"Uploaded {out['path'] or s['folder']}", request, dedupe=60)
    return out


def _came_already(c, s: dict[str, Any], parts: list[dict[str, Any]], full: str) -> dict[str, Any] | None:
    """The same photo came meanwhile from another phone, or was copied here: it isn't stored twice."""
    look = Look(c, parts)
    alike = [look.of(p)[0] for p in parts]
    if not all(alike):
        return None
    items = [i for i in (s["main_id"], *(rows[0]["id"] for rows in alike)) if i is not None]
    s = c.execute("UPDATE photo_sends SET state = 'done', items = %s, path = %s, at = now() WHERE id = %s AND state = 'open' RETURNING *",
                  (items, alike[0][0]["path"], s["id"])).fetchone()
    if not s:
        raise HTTPException(*GONE)
    _hidden(c, s, [p["tmp"] for p in parts])
    return _said(c, s)


def _choose(c, s: dict[str, Any], parts: list[dict[str, Any]], rel: str, full: str) -> dict[str, tuple[str, int | None]]:
    if not s["main_id"]:
        return _new_names(c, rel, full, s["name"], parts)
    # The photo that's there can have been moved, renamed, locked or thrown away since
    sc, sp = accounts.scope_sql()
    main = c.execute(f"SELECT id, path, size, mtime FROM items WHERE id = %s{sc}{sensitive.sql()}", (s["main_id"], *sp)).fetchone()
    names = None
    if main and posixpath.dirname(main["path"]) == s["folder"] and _counts(c, main, [*locked.folders(c), *scanner.locked_roads(c)]):
        names = _beside(c, rel, full, posixpath.basename(main["path"]), parts)
    if names is None:
        _drop(c, s)
        raise HTTPException(*MOVED)
    return names


def _ready(s: dict[str, Any], tmp: str, like: str, after: float | None = None) -> None:
    """The hidden file gets the owner of its folder, or of the edit it goes over, and the date the photo was taken."""
    organize.match_owner(tmp, like)
    if s["taken"]:
        at = s["taken"].timestamp()
        if after is not None and int(at) <= int(after):
            at = int(after) + 1                 # its picture is kept by the file's date: with the same one, the earlier edit's would go on being shown
        with contextlib.suppress(OSError, OverflowError):
            os.utime(tmp, (at, at))


def _name_new(s: dict[str, Any], p: dict[str, Any], full: str) -> None:
    src, dst = os.path.join(full, p["tmp"]), os.path.join(full, posixpath.basename(p["path"]))
    if os.path.lexists(src):
        if not (os.path.lexists(dst) and os.path.samefile(src, dst)):           # stopped between its two names
            _ready(s, src, full)
            organize._give(src, dst)
        with contextlib.suppress(OSError):
            os.unlink(src)
    elif not (os.path.lexists(dst) and _is_it(dst, p)):
        raise HTTPException(*files.AWAY)


def _go_over(c, s: dict[str, Any], p: dict[str, Any], full: str) -> None:
    """A later edit takes the place of the earlier one, which is kept as an earlier version of it (as in files.replace)."""
    src, dst, iid = os.path.join(full, p["tmp"]), os.path.join(full, posixpath.basename(p["path"])), p["replaces"]
    if os.path.lexists(src):
        it, now = files._changeable(c, iid)
        with c.transaction():
            kept = versions._keep_now(c, it)
        if not kept:
            raise HTTPException(409, "The earlier edit couldn't be kept as an earlier version, so it wasn't changed")
        if it["path"] != p["path"]:             # it was a JPEG, and is a HEIC now
            files._renamed(c, it["path"], p["path"], "The earlier edit isn't there any more", item_id=iid)
        with c.transaction():
            c.execute("SELECT pg_advisory_xact_lock(770240, %s)", (iid,))               # one save of a file at a time
            it, now = files._changeable(c, iid)
            if now != dst or not integrity._same_stat(it, os.stat(dst)) and not versions._keep_now(c, it):
                raise HTTPException(*MOVED)
            _ready(s, src, dst, os.stat(dst).st_mtime)
            os.replace(src, dst)
    elif not (os.path.lexists(dst) and _is_it(dst, p)):
        raise HTTPException(*files.AWAY)
    with c.transaction():
        c.execute("UPDATE items SET mtime = NULL WHERE id = %s", (iid,))                # it's another picture, whatever its size and date say
        _list(c, s, p, full)


def _list(c, s: dict[str, Any], p: dict[str, Any], full: str) -> None:
    """A part that has its place goes into the index, with what's known of it already."""
    dst = os.path.join(full, posixpath.basename(p["path"]))
    rel = os.path.relpath(dst, files._root())
    p["mtime"] = datetime.fromtimestamp(os.stat(dst).st_mtime, timezone.utc)
    new = p["replaces"] is None
    p["item_id"] = scanner.index_one(c, rel) if files._scans_keep(c, rel, yours=not new) else None
    if p["item_id"] is not None:
        c.execute("UPDATE items SET hash = %s WHERE id = %s", (p["hash"], p["item_id"]))
        _remember(c, p["item_id"], p["size"], p["mtime"], p["sha256"])
        if p["kind"] in ("motion", "edit_motion"):          # the phone says whose it is: no need to tell by its length (index_one)
            sensitive.pass_on(c, [rel], clips=True)
        if new:                                 # What changed hears of new files from scans, and no scan will meet this one as new
            c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, %s)", (rel, p["size"]))
    c.execute("UPDATE photo_send_parts SET path = %s, item_id = %s, mtime = %s WHERE send = %s AND kind = %s", (rel, p["item_id"], p["mtime"], s["id"], p["kind"]))
    p["path"] = rel


def _record(c, s: dict[str, Any], parts: list[dict[str, Any]], full: str) -> dict[str, Any]:
    """All of it is in its place: it's in the index at once, all of it or nothing."""
    with c.transaction():
        for p in parts:
            if p["replaces"] is None:
                _list(c, s, p, full)
        items = [i for i in (s["main_id"], *(p["item_id"] for p in parts)) if i is not None]
        return _said(c, c.execute("UPDATE photo_sends SET state = 'done', items = %s, path = %s, at = now() WHERE id = %s RETURNING *",
                                  (items, parts[0]["path"], s["id"])).fetchone())


def _take_back(c, s: dict[str, Any], parts: list[dict[str, Any]]) -> None:
    """Not all of it could get its place: what has one is hidden again, and it's as it was before. What went over an earlier edit
    stays: that one is an earlier version now. When this fails too (the drive has gone), settle sees to it later."""
    try:
        full = os.path.join(files._root(), files._leads(s["folder"], conn=c))
        for p in parts:
            if p["replaces"] is not None or not p["path"]:
                continue
            src, dst = os.path.join(full, p["tmp"]), os.path.join(full, posixpath.basename(p["path"]))
            if os.path.lexists(src):
                if os.path.lexists(dst) and os.path.samefile(src, dst):
                    os.unlink(dst)
            elif os.path.lexists(dst) and _is_it(dst, p):
                organize._rename(dst, src)
        with c.transaction():
            c.execute("UPDATE photo_send_parts SET path = NULL, replaces = NULL WHERE send = %s AND item_id IS NULL", (s["id"],))
            c.execute("UPDATE photo_sends SET state = 'open' WHERE id = %s AND state = 'placing'", (s["id"],))
    except Exception as e:
        log.warning("a phone's photo that couldn't get its place is still half there, and is looked at again: %s", e)


# ---------------------------------------------------------------- by itself (files.start)
def settle(conn) -> None:
    """Photos that were getting their names when Nasby was stopped: they get the rest of them, or none."""
    for s in conn.execute("SELECT * FROM photo_sends WHERE state = 'placing'").fetchall():
        tok = accounts.CURRENT.set(accounts.by_key(conn, s["who"]) or accounts.OWNER)
        try:
            if me() == s["who"]:
                _finishing(s["id"]).result()
            elif not storage.not_there(conn, s["folder"]):                       # its account is gone, or turned off
                _take_back(conn, s, _parts(conn, s["id"]))
        except Exception as e:
            log.info("a phone's photo still waits for its place: %s", getattr(e, "detail", e))
        finally:
            accounts.CURRENT.reset(tok)


def clear(conn) -> int:
    """Forgets photos that nobody sent a piece of for a week, with what had arrived. Not on a drive that's away, nor in a locked folder: both
    may be back. And those that came, which the index knows by now."""
    from . import changes
    if changes.held(conn):
        return 0
    n, old = 0, datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    for s in conn.execute("SELECT * FROM photo_sends WHERE state = 'open' AND at < %s", (old,)).fetchall():
        try:
            if storage.not_there(conn, s["folder"]):
                continue
            files._guard(conn, posixpath.join(s["folder"], "x"))
            n += _drop(conn, s)
        except (HTTPException, OSError) as e:
            log.info("a phone's unfinished photo stays for now: %s", getattr(e, "detail", e))
    conn.execute("""DELETE FROM photo_sends s WHERE state = 'done' AND at < %s
                    AND NOT EXISTS (SELECT 1 FROM photo_send_parts p WHERE p.send = s.id AND p.path IS NOT NULL AND p.item_id IS NULL)
                    AND NOT EXISTS (SELECT 1 FROM immich_assets a WHERE a.who = s.who AND a.asset = s.photo AND a.item_id IS NULL)""", (old,))
    conn.execute("DELETE FROM photo_sums s WHERE NOT EXISTS (SELECT 1 FROM items i WHERE i.id = s.item_id)")
    return n


def waiting(conn) -> set[str]:
    """The names of the hidden files that photos on their way wait in."""
    return {r["tmp"] for r in conn.execute("SELECT p.tmp FROM photo_send_parts p JOIN photo_sends s ON s.id = p.send WHERE s.state <> 'done' AND p.tmp IS NOT NULL")}
