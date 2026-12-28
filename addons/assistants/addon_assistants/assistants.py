"""The assistants themselves: their keys, when their access ends, and the owner's page about them (/api/assistants).
Only the owner: what an assistant sees and has read is not an Admin's to know, or to widen."""
import hashlib
import secrets
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

from onenas import accounts, activity, config, db, locked, organize

from . import tools

router = APIRouter()
APPS = ("claude", "code", "ollama", "lm", "other")
MOST = 20                  # that are on at one time
KEEP_DAYS = 90             # what was read, and assistants that are off


def digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()


# ---------------------------------------------------------------- when access ends
def end_old(conn) -> None:
    """Turns off what was connected before the owner's password was last changed or reset (auth.end_all_sessions writes
    the moment down, also in a program that runs without add-ons)."""
    conn.execute("UPDATE assistants SET off_at = now(), key_hash = NULL WHERE off_at IS NULL "
                 "AND created_at <= (SELECT value::timestamptz FROM state WHERE key = 'access_ended_at')")


def turn_off_all(conn) -> None:
    if conn.execute("SELECT to_regclass('assistants') AS t").fetchone()["t"]:     # not after "remove and delete its data"
        conn.execute("UPDATE assistants SET off_at = now(), key_hash = NULL WHERE off_at IS NULL")


def of_key(conn, key: str) -> dict[str, Any] | None:
    """The assistant whose key this is, while it may be used."""
    if not key.startswith("as_") or len(key) > 100:
        return None
    end_old(conn)
    return conn.execute("SELECT * FROM assistants WHERE key_hash = %s AND off_at IS NULL", (digest(key),)).fetchone()


def tidy(conn) -> int:
    end_old(conn)
    n = conn.execute("DELETE FROM assistant_reads WHERE at < now() - make_interval(days => %s)", (KEEP_DAYS,)).rowcount
    return n + conn.execute("DELETE FROM assistants WHERE off_at < now() - make_interval(days => %s)", (KEEP_DAYS,)).rowcount


def worker(conn) -> int:
    return tidy(conn)


# ---------------------------------------------------------------- the owner's page
def _owner() -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")


def _url(request: Request) -> str:
    # The address the page was opened at, which the assistant's computer gets to as well. Not the one that's used in
    # links (shares._base): that can be the public one, which opens nothing but shared links
    return str(request.base_url).rstrip("/") + "/mcp"


def _name(conn, v: Any, but: int = 0) -> str:
    if not isinstance(v, str):
        raise HTTPException(400, "Give it a name")
    # No brackets: Review's reason says "Assistant (name): …", and the name ends at the bracket
    name = " ".join("".join(c if c.isprintable() else " " for c in v).replace("(", " ").replace(")", " ").split())
    if not 1 <= len(name) <= 60:
        raise HTTPException(400, "Use a name of 1 to 60 characters")
    if conn.execute("SELECT 1 FROM assistants WHERE lower(name) = lower(%s) AND off_at IS NULL AND id <> %s", (name, but)).fetchone():
        raise HTTPException(409, "An assistant has that name already")
    return name


def _folders(conn, v: Any) -> list[str]:
    """The folders an assistant is to be kept to, each as it's indexed. None at all means all files, so nothing that
    was meant as a folder may drop out of the list unnoticed."""
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > 100 or not all(isinstance(f, str) and f.strip(" /") for f in v):
        raise HTTPException(400, "Pick folders from the list")
    out: list[str] = []
    homes = [f"{config.HOMES_FOLDER}/{accounts.home_name(r['name'])}" for r in conn.execute("SELECT name FROM users").fetchall()]
    for typed in v:
        folder = organize.picked(typed.strip("/"))
        if folder and locked.is_locked(conn, folder):
            raise HTTPException(400, f"{folder} is locked, and no assistant sees what's locked")
        if folder and accounts._in(folder, homes):
            raise HTTPException(400, f"{folder} is in somebody's private folder")
        with tools.as_assistant({"id": 0, "folders": []}):
            ok = tools.folder_for(conn, typed)
        if not ok:
            raise HTTPException(400, f"There's no folder “{typed.strip('/')}” that an assistant can be kept to")
        out.append(ok)
    return list(dict.fromkeys(out))


def _one(conn, aid: int, lock: bool = False) -> dict[str, Any]:
    r = conn.execute("SELECT * FROM assistants WHERE id = %s" + (" FOR UPDATE" if lock else ""), (aid,)).fetchone()
    if not r:
        raise HTTPException(404, "No such assistant")
    return r


def _reads(conn, aid: int, limit: int, offset: int = 0) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT r.item_id AS id, i.path, r.at FROM assistant_reads r LEFT JOIN items i ON i.id = r.item_id "
                        "WHERE r.assistant_id = %s ORDER BY r.at DESC, r.id DESC LIMIT %s OFFSET %s", (aid, limit, offset)).fetchall()
    shut = locked.folders(conn)                  # a moment after a lock the file may still be indexed
    return [{**r, "path": None, "id": None} if r["path"] is not None and locked.is_locked(conn, r["path"], shut) else r for r in rows]


@router.get("/api/assistants")
def listing(request: Request):
    _owner()
    with db.connect() as c:
        tidy(c)
        rows = c.execute("SELECT id, name, app, folders, created_at, last_used, off_at FROM assistants ORDER BY off_at IS NOT NULL, created_at, id").fetchall()
        for r in rows:
            r["read_today"] = c.execute("SELECT count(*) AS n FROM assistant_reads WHERE assistant_id = %s AND day = %s", (r["id"], date.today())).fetchone()["n"]
            r["waiting"] = c.execute("SELECT count(*) AS n FROM assistant_suggestions a JOIN suggestions s ON s.id = a.suggestion_id "
                                     "WHERE a.assistant_id = %s AND s.status = 'pending'", (r["id"],)).fetchone()["n"]
            r["reads"] = _reads(c, r["id"], 3)
    return {"url": _url(request), "assistants": rows}


@router.post("/api/assistants")
def connect(request: Request, body: dict = Body(...)):
    _owner()
    app = body.get("app")
    if app not in APPS:
        raise HTTPException(400, "Pick the app")
    key = "as_" + secrets.token_urlsafe(32)
    with db.connect() as c, c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(hashtext('assistants'))")            # two at once: one name, and twenty
        end_old(c)
        if c.execute("SELECT count(*) AS n FROM assistants WHERE off_at IS NULL").fetchone()["n"] >= MOST:
            raise HTTPException(409, f"{MOST} assistants are on already. Turn one off first")
        name, folders = _name(c, body.get("name")), _folders(c, body.get("folders"))
        aid = c.execute("INSERT INTO assistants (name, app, key_hash, folders) VALUES (%s, %s, %s, %s) RETURNING id",
                        (name, app, digest(key), folders)).fetchone()["id"]
    activity.log("security", f"Connected the assistant {name}", request)
    return {"id": aid, "key": key, "url": _url(request)}


@router.put("/api/assistants/{aid:int}")
def change(aid: int, request: Request, body: dict = Body(...)):
    _owner()
    with db.connect() as c, c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(hashtext('assistants'))")
        r = _one(c, aid, lock=True)
        if r["off_at"]:
            raise HTTPException(409, "That assistant is turned off")
        name = _name(c, body["name"], but=aid) if "name" in body else r["name"]
        folders = _folders(c, body["folders"]) if "folders" in body else r["folders"]
        c.execute("UPDATE assistants SET name = %s, folders = %s WHERE id = %s", (name, folders, aid))
    if sorted(folders) != sorted(r["folders"]):
        activity.log("security", f"Changed what the assistant {name} sees", request)
    return {"ok": True}


@router.post("/api/assistants/{aid:int}/off")
def turn_off(aid: int, request: Request):
    _owner()
    with db.connect() as c:
        r = _one(c, aid)
        done = c.execute("UPDATE assistants SET off_at = now(), key_hash = NULL WHERE id = %s AND off_at IS NULL", (aid,)).rowcount
    if done:
        activity.log("security", f"Turned off the assistant {r['name']}", request)
    return {"ok": True}


@router.delete("/api/assistants/{aid:int}")
def forget(aid: int):
    _owner()
    with db.connect() as c:
        _one(c, aid)
        if not c.execute("DELETE FROM assistants WHERE id = %s AND off_at IS NOT NULL", (aid,)).rowcount:
            raise HTTPException(409, "Turn it off first")
    return {"ok": True}


@router.get("/api/assistants/{aid:int}/reads")
def reads(aid: int, offset: int = Query(0, ge=0, le=1_000_000)):
    _owner()
    with db.connect() as c:
        tidy(c)
        _one(c, aid)
        total = c.execute("SELECT count(*) AS n FROM assistant_reads WHERE assistant_id = %s", (aid,)).fetchone()["n"]
        return {"reads": _reads(c, aid, 100, offset), "total": total}


@router.get("/api/assistants/extension")
def download_extension(request: Request):
    _owner()
    from . import extension
    return Response(extension.build(_url(request)), media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="nasby.mcpb"'})
