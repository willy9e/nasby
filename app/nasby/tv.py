"""An Apple TV: how it gets in.

It shows a short code, the owner or an Admin types it into Nasby, and the TV, which has been asking
meanwhile, gets a key of its own. Codes, the token a TV waits with and keys are kept only as hashes.
All of it is in tables of its own that an older Nasby doesn't know, and nothing here is ever a session:
after going back to an older version a TV simply can't get in."""
from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from . import accounts, activity, auth, db

router = APIRouter()
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"          # none that reads as another from across a room
CODE_LENGTH = 6
CODE_SECONDS = 600
MAX_OPEN_CODES = 5          # waiting at once from one address: anybody here can ask for one


def new_code(conn, kind: str, ip: str | None, tv_id: int | None = None) -> tuple[str, str | None]:
    """A code for a person to type in, good once. For a TV ('tv') also the token it waits with."""
    wait = secrets.token_urlsafe(32) if kind == "tv" else None
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('tv_codes'))")        # or two at once would both be the fifth
        conn.execute("DELETE FROM tv_codes WHERE expires_at < now()")
        # Approved, and the TV never came for its key: nothing could ever use it
        conn.execute("DELETE FROM tvs WHERE key_hash IS NULL AND created_at < now() - %s * interval '1 second'", (CODE_SECONDS,))
        if conn.execute("SELECT count(*) AS n FROM tv_codes WHERE ip IS NOT DISTINCT FROM %s AND used_at IS NULL", (ip,)).fetchone()["n"] >= MAX_OPEN_CODES:
            raise HTTPException(429, "Too many codes are waiting. Try again in a few minutes.")
        while True:
            code = "".join(secrets.choice(LETTERS) for _ in range(CODE_LENGTH))
            if conn.execute("INSERT INTO tv_codes (code_hash, kind, tv_id, wait_hash, expires_at, ip) VALUES (%s, %s, %s, %s, now() + %s * interval '1 second', %s) "
                            "ON CONFLICT (code_hash) DO NOTHING RETURNING code_hash",
                            (auth._digest(code), kind, tv_id, auth._digest(wait) if wait else None, CODE_SECONDS, ip)).fetchone():
                return code, wait


def use_code(conn, code: str, kind: str) -> dict[str, Any] | None:
    """The code's row, now used up, or None. Found and marked in one statement: of two at once, one gets it."""
    return conn.execute("UPDATE tv_codes SET used_at = now() WHERE code_hash = %s AND kind = %s AND used_at IS NULL AND expires_at > now() RETURNING *",
                        (auth._digest(code.strip().upper()), kind)).fetchone()


def tv_by_key(conn, key: str) -> dict[str, Any] | None:
    """The TV a key belongs to, or None."""
    if not key or len(key) > 200:
        return None
    row = conn.execute("SELECT *, last_seen IS NULL OR last_seen < now() - interval '5 minutes' AS stale FROM tvs WHERE key_hash = %s",
                       (auth._digest(key),)).fetchone()
    if not row:
        return None
    if row.pop("stale"):      # a write at most every 5 minutes, not on every request
        conn.execute("UPDATE tvs SET last_seen = now() WHERE id = %s", (row["id"],))
    return row


def _address(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/api/tv/hello")
def hello(request: Request):
    """Without signing in: the TV has nothing yet. It answers with a code and nothing about the NAS."""
    with db.connect() as c:
        code, wait = new_code(c, "tv", _address(request))
    return {"code": code, "wait": wait, "expires_in": CODE_SECONDS}


@router.get("/api/tv/wait")
def wait_for_approval(request: Request):
    """Asked every few seconds by the TV that shows the code. Its key is made now, when it's fetched, so it's
    never kept readable, and it's handed out once."""
    token = request.headers.get("x-nasby-tv-wait", "")
    if token and len(token) <= 200:
        with db.connect() as c:
            row = c.execute("SELECT tv_id, used_at FROM tv_codes WHERE wait_hash = %s AND kind = 'tv' AND expires_at > now()", (auth._digest(token),)).fetchone()
            if row and row["used_at"] is None:
                return JSONResponse({"waiting": True}, status_code=202)
            if row:
                key = secrets.token_urlsafe(32)
                got = c.execute("UPDATE tvs SET key_hash = %s WHERE id = %s AND key_hash IS NULL RETURNING name", (auth._digest(key), row["tv_id"])).fetchone()
                if got:
                    return {"key": key, "name": got["name"]}
    raise HTTPException(410, "This code has ended")


@router.post("/api/tvs/approve", dependencies=[Depends(auth.one_try)])
def approve(request: Request, body: dict = Body(...)):
    """The owner or an Admin types in the code a TV shows and gives it a name."""
    name = str(body.get("name") or "").strip()[:60] or "Apple TV"
    u = accounts.current()
    with db.connect() as c, c.transaction():
        row = use_code(c, str(body.get("code") or ""), "tv")
        if row:
            tid = c.execute("INSERT INTO tvs (name, approved_by) VALUES (%s, %s) RETURNING id", (name, u["id"])).fetchone()["id"]
            # The TV gets the whole time again to come for its key, also when the code was typed in the last second
            c.execute("UPDATE tv_codes SET tv_id = %s, expires_at = now() + %s * interval '1 second' WHERE code_hash = %s", (tid, CODE_SECONDS, row["code_hash"]))
    if not row:
        # Counted like a wrong password. A right one doesn't wipe the count: whoever may approve could otherwise
        # clear their own tries at a password with a code they made themselves
        auth.failed(_address(request) or "?")
        raise HTTPException(404, "No such code")
    activity.log("security", f'Apple TV "{name}" approved', request)
    return {"id": tid, "name": name}
