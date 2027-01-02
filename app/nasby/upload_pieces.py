"""A file that comes in pieces: too big for one request through a tunnel, or to start over when a connection breaks.

Whoever sends says what the file is (its folder, name, size and own date) and is told which pieces to send. Each is written
at its place into one hidden file in the folder the file is for, and with the last one it gets its name, as in files.upload
(signed in) and uploads.receive (through an upload link). Every request is judged afresh: who may add what, and where, can
change while a film is on its way."""
from __future__ import annotations

import logging
import os
import posixpath
import secrets
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, changes, db, files, livephoto, movein, organize, photo_backup, scanner, storage, tasks, uploads

log = logging.getLogger("nasby.upload_pieces")
router = APIRouter()
PIECE = photo_backup.PIECE              # bytes: each piece of a file but its last has this many
KEEP_DAYS = 7                           # a file that nobody sent a piece of for this long is forgotten
GONE = (404, "There's no upload like that. Send the file again")
LOST = (409, "What had arrived of that file isn't there any more. Send it again")
NO_LINK_ROOM = (413, "That's more than this link has room for")


def _count(size: int) -> int:
    return -(-size // PIECE)


def _length(size: int, n: int) -> int:
    return min(PIECE, size - n * PIECE)


def _arrived(s: dict[str, Any]) -> int:
    return sum(_length(s["size"], n) for n in s["got"])


def _left(s: dict[str, Any]) -> list[int]:
    return sorted(set(range(_count(s["size"]))) - set(s["got"]))


def _who() -> str:
    u = accounts.current()
    return "owner" if u["id"] is None else f"user:{u['id']}"


def _load(c, send: str, who: str, lock: bool = False) -> dict[str, Any]:
    """An upload of this account's, or of this link's. Anybody else's isn't there."""
    s = c.execute(f"SELECT * FROM upload_sends WHERE id = %s AND who = %s{' FOR UPDATE' if lock else ''}", (send, who)).fetchone()
    if not s:
        raise HTTPException(*GONE)
    return s


def _said(s: dict[str, Any]) -> dict[str, Any]:
    """What a file that's there is answered. Through a link only that it came: where it is says what else is in the folder."""
    if s["link_id"] is not None:
        return {"done": True, "bytes": s["size"]}
    return {"done": True, "path": s["path"], "bytes": s["size"], "id": s["item_id"]}


def _what(body: dict) -> tuple[str, int, int]:
    """The name, size and date of the file that's to come."""
    name, size, modified = body.get("name"), body.get("size"), body.get("modified")
    if not isinstance(name, str):
        raise HTTPException(400, "Say what the file is called")
    if type(size) is not int or type(modified) is not int or not -2 ** 62 < modified < 2 ** 62:
        raise HTTPException(400, "Say how big the file is, and its date")
    if size > files.MAX_UPLOAD:
        raise HTTPException(413, "That file is bigger than 20 GB")
    if size < 1:
        raise HTTPException(400, "An empty file is sent in one request")
    return name, size, modified


def _here(full: str, s: dict[str, Any]) -> bool:
    """What had arrived is still in its hidden file."""
    return os.path.isfile(os.path.join(full, s["tmp"]))


def _anew(c, s: dict[str, Any]) -> None:
    c.execute("UPDATE upload_sends SET tmp = NULL, got = '{}' WHERE id = %s", (s["id"],))
    s.update(tmp=None, got=[])


# ---------------------------------------------------------------- asked again with every request
def _account(c, s: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """May this account still put that file there? Where that is on the disk."""
    rel, full, fname = files._to_upload(s["folder"], s["name"])
    files._upload_folder(rel, full, fname)
    return None, full


def _link(c, token: str, s: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The same for a link: all of uploads.receive's questions. The folder is looked up again, as the link's can have
    been renamed since, with what had arrived in it."""
    link, rel, full, there = uploads._way_in(c, token, s["sender"])
    files._fits(there, s["name"])
    with files._disk():
        organize.make_dirs(full)
    if rel != s["folder"]:
        c.execute("UPDATE upload_sends SET folder = %s WHERE id = %s", (rel, s["id"]))
        s["folder"] = rel
    return link, full


def _link_room(c, link: dict[str, Any], s: dict[str, Any], full: str, new: int) -> None:
    """`new` bytes are about to be taken. The file has to fit in what the link has room for and the disk can spare. And what
    waits of files that aren't all there doesn't come to more than the link takes: or whoever has it could fill the disk with
    halves, as they count for nothing until a file gets its name."""
    held = c.execute("""SELECT coalesce(sum(cardinality(got)::bigint * %(p)s - CASE WHEN ((size - 1) / %(p)s)::int = ANY(got)
                                        THEN %(p)s - 1 - (size - 1) %% %(p)s ELSE 0 END), 0)::bigint AS n
                        FROM upload_sends WHERE who = %(who)s AND state = 'open'""", {"p": PIECE, "who": s["who"]}).fetchone()["n"]
    if (s["size"] > link["max_bytes"] - link["bytes"] or held + new > link["max_bytes"]
            or s["size"] - _arrived(s) > max(0, shutil.disk_usage(full).free - uploads.KEEP_FREE)):
        raise HTTPException(*NO_LINK_ROOM)


# ---------------------------------------------------------------- the question
def _open(c, who: str, link_id: int | None, sender: str, folder: str, name: str, size: int, modified: int, full: str,
          room) -> dict[str, Any]:
    """The upload of this file: the one that's waiting for the rest, or a new one. `room(s, new)` refuses it."""
    with c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(770250, hashtext(%s))", (who,))         # the same question twice at once
        s = c.execute("""SELECT * FROM upload_sends WHERE who = %s AND sender = %s AND folder = %s AND name = %s AND size = %s
                         AND modified = %s AND state = 'open' ORDER BY at DESC LIMIT 1 FOR UPDATE""",
                      (who, sender, folder, name, size, modified)).fetchone()
        if s and s["tmp"] and not _here(full, s):
            _anew(c, s)
        new = s or {"id": secrets.token_urlsafe(18), "who": who, "link_id": link_id, "size": size, "got": []}
        room(new, size - _arrived(new))
        if s:
            c.execute("UPDATE upload_sends SET at = now() WHERE id = %s", (s["id"],))
        else:
            c.execute("""INSERT INTO upload_sends (id, who, link_id, sender, folder, name, size, modified)
                         VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""", (new["id"], who, link_id, sender, folder, name, size, modified))
    # All of it can be here and have no name yet (Nasby stopped, or couldn't place it): the last piece once more does that
    return {"id": new["id"], "piece": PIECE, "left": _left({**new, "size": size}) or [_count(size) - 1]}


@router.post("/api/fs/upload/pieces")
def start(body: dict = Body(...)):
    """A file is to come in pieces: which are to be sent? Asked again for the same file, it says what's still missing."""
    path = body.get("path") or ""
    if not isinstance(path, str):
        raise HTTPException(400, "That isn't a place inside Nasby")
    name, size, modified = _what(body)
    rel, full, fname = files._to_upload(path, name)
    files._upload_folder(rel, full, fname)

    def room(s: dict[str, Any], new: int) -> None:
        if new > shutil.disk_usage(full).free:
            raise HTTPException(*movein.NO_ROOM)
    with files._disk(), db.connect() as c:
        return _open(c, _who(), None, "", rel, fname, size, modified, full, room)


@router.post("/u/{token}/pieces")
def start_by_link(token: str, body: dict = Body(...)):
    who = body.get("who") or ""
    if not isinstance(who, str) or len(who) > 60:
        raise HTTPException(400, files.TOO_LONG)
    with db.connect() as c:
        link, rel, full, there = uploads._way_in(c, token, who)
        name, size, modified = _what(body)
        fname = files._name(name.translate(organize.UNSEEN))
        files._fits(there, fname)
        if c.execute("SELECT count(*) AS n FROM upload_sends WHERE who = %s AND state = 'open'",
                     (f"link:{link['id']}",)).fetchone()["n"] + link["files"] >= uploads.MAX_FILES:
            raise HTTPException(413, "This link has taken as many files as it can")
        with files._disk():
            organize.make_dirs(full)
            return _open(c, f"link:{link['id']}", link["id"], who.strip(), rel, fname, size, modified, full,
                         lambda s, new: _link_room(c, link, s, full, new))


# ---------------------------------------------------------------- a piece
def _begin(send: str, who: str, n: int, token: str | None) -> tuple[photo_backup._Writer, str, int, int] | None:
    """Where a piece goes, and how long it is. None when it's there already."""
    with db.connect() as c:
        s = _load(c, send, who)
        if s["state"] != "open":
            return None
        link, full = _account(c, s) if token is None else _link(c, token, s)
        if not 0 <= n < _count(s["size"]):
            raise HTTPException(404, "That file has no such piece")
        lost = False
        with c.transaction():
            s = _load(c, send, who, lock=True)
            if s["state"] != "open":
                return None
            if s["tmp"] and not _here(full, s):
                _anew(c, s)
                lost = True             # said after this is written down
            elif n in s["got"]:
                return None
            else:
                if link:
                    _link_room(c, link, s, full, _length(s["size"], n))
                if not (tmp := s["tmp"]):
                    fd, at = tempfile.mkstemp(dir=full, prefix=scanner.HIDDEN + "upload-")
                    os.close(fd)
                    tmp = os.path.basename(at)
                    c.execute("UPDATE upload_sends SET tmp = %s WHERE id = %s", (tmp, send))
        if lost:
            raise HTTPException(*LOST)
        writer = photo_backup._Writer(tmp, n)
        # Asked again now that nobody else can be writing it: it may have been finished just before
        now = c.execute("SELECT got FROM upload_sends WHERE id = %s AND tmp = %s AND state = 'open'", (send, tmp)).fetchone()
        if not now or n in now["got"]:
            writer.done()
            return None
    return writer, os.path.join(full, tmp), n * PIECE, _length(s["size"], n)


def _written(writer: photo_backup._Writer, fd: int, send: str, n: int) -> None:
    """The piece is on the disk, and only then it's written down as there."""
    with writer.lock:
        writer.mine()
        os.fsync(fd)
        with db.connect() as c:
            if not c.execute("""UPDATE upload_sends SET got = CASE WHEN %s = ANY(got) THEN got ELSE array_append(got, %s) END, at = now()
                                WHERE id = %s AND state = 'open' AND tmp = %s RETURNING 1 AS ok""", (n, n, send, writer.key[0])).fetchone():
                raise HTTPException(*GONE)


def _missing(send: str, who: str) -> int:
    with db.connect() as c:
        s = _load(c, send, who)
    return 0 if s["state"] != "open" else len(_left(s))


async def _piece(request: Request, send: str, who: str, n: int, token: str | None = None) -> dict[str, Any]:
    # What waits for the disk or the database is done on a thread, as in files.upload
    from starlette.concurrency import run_in_threadpool as pool
    with files._disk():
        to = await pool(_begin, send, who, n, token)
        if to is None:
            size = 0
            async for chunk in files._unless_silent(request).stream():          # heard out, as in files.upload
                size += len(chunk)
                if size > PIECE:
                    raise HTTPException(413, "That's more than a piece")
        else:
            writer, path, at, size = to
            odd = HTTPException(400, f"That piece has to be {size} bytes")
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
                await pool(_written, writer, fd, send, n)
            finally:
                writer.done()
                if fd >= 0:
                    await pool(os.close, fd)
        if left := await pool(_missing, send, who):
            return {"done": False, "left": left}
        return await pool(_finish, request, send, who, token)


@router.put("/api/fs/upload/pieces/{send}/{n}")
async def piece(request: Request, send: str, n: int):
    """One piece, as the request body. With the last one the file gets its name, and the answer says where."""
    return await _piece(request, send, _who(), n)


@router.put("/u/{token}/pieces/{send}/{n}")
async def piece_by_link(request: Request, token: str, send: str, n: int):
    from starlette.concurrency import run_in_threadpool as pool
    if not uploads._slots.acquire(blocking=False):
        raise HTTPException(503, "Too many files at once; try again in a moment")
    try:
        who = await pool(_linked, token)
        return await _piece(request, send, who, n, token)
    finally:
        uploads._slots.release()


def _linked(token: str) -> str:
    """Whose the uploads through this link are."""
    with db.connect() as c:
        link = uploads._live(c, token)
    if not link:
        raise HTTPException(404, "This link has ended")
    return f"link:{link['id']}"


# ---------------------------------------------------------------- all of it is here
def _finish(request: Request, send: str, who: str, token: str | None) -> dict[str, Any]:
    """The file gets its name: once, however many send the last piece at the same time."""
    with db.connect() as c, photo_backup._turn(c, 770251, send):
        s = _load(c, send, who)
        if s["state"] == "done":
            return _said(s)
        link, full = _account(c, s) if token is None else _link(c, token, s)
        if not s["tmp"] or not _here(full, s):
            _anew(c, s)
            raise HTTPException(*LOST)
        if left := _left(s):
            return {"done": False, "left": len(left)}
        tmp = os.path.join(full, s["tmp"])
        try:
            with c.transaction():
                s = _load(c, send, who, lock=True)          # it isn't given up in the middle of this
                if link and not c.execute(
                        # counted before it's put in place, in one step, so uploads side by side can't go over the limit
                        """UPDATE upload_links SET files = files + 1, bytes = bytes + %s, last_used = now()
                           WHERE id = %s AND revoked_at IS NULL AND files < %s AND bytes + %s <= max_bytes RETURNING id""",
                        (s["size"], link["id"], uploads.MAX_FILES, s["size"])).fetchone():
                    raise HTTPException(*NO_LINK_ROOM)
                organize.match_owner(tmp, full)
                dest = organize.place(tmp, livephoto.spot(tmp, os.path.join(full, s["name"])))
                rel = os.path.relpath(dest, files._root())
                c.execute("UPDATE upload_sends SET state = 'done', path = %s, at = now() WHERE id = %s", (rel, send))
        except HTTPException as e:
            if (e.status_code, e.detail) == NO_LINK_ROOM:       # the room doesn't come back: nothing to keep it for
                _drop(c, s)
            raise
        # In the index straight away, as a file that came in one request is (files.upload, uploads.receive)
        iid = scanner.index_one(c, rel) if files._scans_keep(c, rel) else None
        c.execute("UPDATE upload_sends SET item_id = %s WHERE id = %s", (iid, send))
        # What changed hears of new files from scans, and no scan will meet this one as new. Through a link not of a name
        # that ransomware uses: whoever has it could put the off-site copies on hold with five of them
        if iid is not None and not (link and changes.RANSOM.search(rel)):
            c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, %s)", (rel, s["size"]))
        if link:
            uploads._tell(c, link, s["sender"])
        s.update(path=rel, item_id=iid)
    tasks.wake()
    if link:
        activity.log("move", f"Received {rel} through an upload link", request, dedupe=60, who=s["sender"] or "(upload link)")
    else:
        activity.log("move", f"Uploaded {rel}", request, dedupe=60)
    return _said(s)


# ---------------------------------------------------------------- giving up
def _drop(c, s: dict[str, Any]) -> bool:
    """Forgets one that isn't all there, with what had arrived. That's Nasby's own, and nobody's file yet. In a folder
    that's locked by now nothing is changed: the hidden half stays until it's unlocked, and then goes to the Trash as
    unfinished (files.clear_unfinished)."""
    with c.transaction():
        s = c.execute("DELETE FROM upload_sends WHERE id = %s AND state = 'open' RETURNING folder, tmp", (s["id"],)).fetchone()
    if not s:
        return False
    if s["tmp"] and scanner.UNFINISHED.fullmatch(s["tmp"]):
        try:
            files._guard(c, posixpath.join(s["folder"], "x"))
            os.unlink(os.path.join(files._root(), files._leads(s["folder"], conn=c), s["tmp"]))
        except (HTTPException, OSError):
            pass
    return True


def _give_up(c, send: str, who: str) -> dict[str, Any]:
    s = _load(c, send, who)
    if s["state"] != "open" or not _drop(c, s):
        raise HTTPException(409, "All of it has arrived, and it's in its place")
    return {"ok": True}


@router.delete("/api/fs/upload/pieces/{send}")
def give_up(send: str):
    """This one isn't sent any more: what had arrived of it goes."""
    with db.connect() as c:
        return _give_up(c, send, _who())


@router.delete("/u/{token}/pieces/{send}")
def give_up_by_link(token: str, send: str):
    who = _linked(token)
    with db.connect() as c:
        return _give_up(c, send, who)


# ---------------------------------------------------------------- by itself (files.start)
def clear(conn) -> int:
    """Forgets uploads that nobody sent a piece of for a week, with what had arrived. Not on a drive that's away, nor in a
    locked folder: both may be back. And the rows of those that came."""
    if changes.held(conn):
        return 0
    n, old = 0, datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    for s in conn.execute("SELECT * FROM upload_sends WHERE state = 'open' AND at < %s", (old,)).fetchall():
        try:
            if storage.not_there(conn, s["folder"]):
                continue
            files._guard(conn, posixpath.join(s["folder"], "x"))
            n += _drop(conn, s)
        except (HTTPException, OSError) as e:
            log.info("an unfinished upload stays for now: %s", getattr(e, "detail", e))
    conn.execute("DELETE FROM upload_sends WHERE state = 'done' AND at < %s", (old,))
    return n


def waiting(conn) -> set[str]:
    """The names of the hidden files that uploads on their way wait in."""
    return {r["tmp"] for r in conn.execute("SELECT tmp FROM upload_sends WHERE state = 'open' AND tmp IS NOT NULL")}
