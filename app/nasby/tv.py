"""An Apple TV: how it gets in.

It shows a short code, the owner or an Admin types it into Nasby, and the TV, which has been asking
meanwhile, gets a key of its own. Codes, the token a TV waits with and keys are kept only as hashes.
Accounts are then approved onto the TV one by one. Opening one of them there, with its PIN if it has one,
gives a sign-in with a cookie of its own.
All of it is in tables of its own that an older Nasby doesn't know, and nothing here is ever a session:
after going back to an older version a TV simply can't get in."""
from __future__ import annotations

import re
import secrets
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from . import accounts, activity, auth, db

router = APIRouter()
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"          # none that reads as another from across a room
CODE_LENGTH = 6
CODE_SECONDS = 600
MAX_OPEN_CODES = 5          # waiting at once for new TVs from one address: anybody here can ask for one
MAX_CODES = 50              # ...and in all: there are more addresses than one
COLORS = ("#4f7cff", "#1fa971", "#d9822b", "#c2508f", "#7a63d2", "#1c9bb0")          # of an account on "who's watching"
NOT_APPROVED = "This Apple TV isn't approved"
GONE = "This account was turned off"
SHUT = "Approve this account from your iPhone or the web page"
PIN_TRIES = 5          # wrong ones in a row, and the account on that TV is shut until it's approved again


def new_code(conn, kind: str, ip: str | None, tv_id: int | None = None) -> tuple[str, str | None]:
    """A code for a person to type in, good once. For a TV ('tv') also the token it waits with. A TV has one open code
    for adding an account ('account'): a new one takes its place."""
    wait = secrets.token_urlsafe(32) if kind == "tv" else None
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('tv_codes'))")        # or two at once would both be the fifth
        conn.execute("DELETE FROM tv_codes WHERE expires_at < now()")
        # Approved, and the TV never came for its key: nothing could ever use it
        conn.execute("DELETE FROM tvs WHERE key_hash IS NULL AND created_at < now() - %s * interval '1 second'", (CODE_SECONDS,))
        if kind == "account":          # asked with the TV's key: no limit to run into, and none for anybody's flood to fill
            conn.execute("DELETE FROM tv_codes WHERE kind = 'account' AND tv_id = %s AND used_at IS NULL", (tv_id,))
        else:
            open_now = conn.execute("SELECT count(*) AS n, count(*) FILTER (WHERE ip IS NOT DISTINCT FROM %s) AS here FROM tv_codes "
                                    "WHERE kind = 'tv' AND used_at IS NULL", (ip,)).fetchone()
            if open_now["here"] >= MAX_OPEN_CODES or open_now["n"] >= MAX_CODES:
                raise HTTPException(429, "Too many codes are waiting. Try again in a few minutes.")
        while True:
            code = "".join(secrets.choice(LETTERS) for _ in range(CODE_LENGTH))
            if conn.execute("INSERT INTO tv_codes (code_hash, kind, tv_id, wait_hash, expires_at, ip) VALUES (%s, %s, %s, %s, now() + %s * interval '1 second', %s) "
                            "ON CONFLICT (code_hash) DO NOTHING RETURNING code_hash",
                            (auth._digest(code), kind, tv_id, auth._digest(wait) if wait else None, CODE_SECONDS, ip)).fetchone():
                return code, wait


def _code_hash(code: str) -> str:
    """Of a code as a person typed it."""
    return auth._digest(code.strip().upper())


def use_code(conn, code: str, kind: str) -> dict[str, Any] | None:
    """The code's row, now used up, or None. Found and marked in one statement: of two at once, one gets it."""
    return conn.execute("UPDATE tv_codes SET used_at = now() WHERE code_hash = %s AND kind = %s AND used_at IS NULL AND expires_at > now() RETURNING *",
                        (_code_hash(code), kind)).fetchone()


# A code typed where the other kind goes
OTHER_KIND = {"account": "That code adds an account to an Apple TV", "tv": "That code is for a new Apple TV"}


def _other_kind(conn, code: str, kind: str) -> Response | None:
    """The answer for a code that's good, only for the other thing than it was typed for: it isn't used up, and it's no
    wrong try. None for any other code."""
    if not conn.execute("SELECT 1 FROM tv_codes WHERE code_hash = %s AND kind = %s AND used_at IS NULL AND expires_at > now()",
                        (_code_hash(code), kind)).fetchone():
        return None
    return JSONResponse({"detail": OTHER_KIND[kind], "kind": kind}, status_code=409)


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


def pw_mark(conn, user_id: int | None) -> str:
    """A print of an account's password as it is now (None: the owner's), by which nobody finds the password. Every
    new password has another one, also the same one set again."""
    if user_id is None:
        stored = auth.owners_hash(conn)
    else:
        stored = (conn.execute("SELECT pw_hash FROM users WHERE id = %s", (user_id,)).fetchone() or {}).get("pw_hash")
    return auth._digest(stored or "")


def usable(conn, user_id: int) -> bool:
    """Whether an account is there and may be used now."""
    return bool(conn.execute(f"SELECT 1 FROM users WHERE id = %s AND {accounts.live_sql()}", (user_id,)).fetchone())


def _hold(conn, tv_id: int) -> dict[str, Any] | None:
    """The TV, held until the transaction ends, or None when it's gone. Taken before anything that hangs on the TV is
    touched, as removing it takes the TV's row first too: the other way round, the two could lock each other."""
    return conn.execute("SELECT id, name FROM tvs WHERE id = %s FOR UPDATE", (tv_id,)).fetchone()


def add_account(conn, tv_id: int, user_id: int | None) -> int:
    """An account approved onto a TV: its number there. One that's on it already starts over, without its PIN and
    without the sign-ins from before."""
    ta = conn.execute("INSERT INTO tv_accounts (tv_id, user_id, pw_mark) VALUES (%s, %s, %s) ON CONFLICT (tv_id, (COALESCE(user_id, 0))) "
                      "DO UPDATE SET pin_hash = NULL, pin_fails = 0, shut = false, pw_mark = excluded.pw_mark RETURNING id",
                      (tv_id, user_id, pw_mark(conn, user_id))).fetchone()["id"]
    conn.execute("DELETE FROM tv_sessions WHERE ta_id = %s", (ta,))
    return ta


def _end(conn, say: bool, request: Request | None, which: str, *args) -> int:
    with conn.transaction():
        # Every TV is held before anybody on it is touched (_hold): an account being added to one right now is waited
        # for, and goes with the rest. Always in one order, and not those still waiting for their key, which nobody is on
        conn.execute("SELECT 1 FROM tvs WHERE key_hash IS NOT NULL ORDER BY id FOR UPDATE")
        gone = conn.execute(f"DELETE FROM tv_accounts a USING tvs t WHERE t.id = a.tv_id AND {which} RETURNING a.tv_id, a.user_id, t.name", args).fetchall()
        if say:
            _say_left(conn, gone, request)
    return len(gone)


def _say_left(conn, gone: list[dict[str, Any]], request: Request | None) -> None:
    """For the activity log, who left which TVs by a sign-out or a new password. The owner's place has lines of its own, which
    an Admin isn't shown, and isn't counted in the line about the others: that would tell an Admin of it."""
    others = [g for g in gone if g["user_id"] is not None]
    if others:
        n, m = len({g["user_id"] for g in others}), len({g["tv_id"] for g in others})
        activity.log("security", f"{n} account{'s' if n != 1 else ''} left {m} Apple TV{'s' if m != 1 else ''}", request, conn=conn)
    for g in sorted(gone, key=lambda g: g["tv_id"]):
        if g["user_id"] is None:
            activity.log("security", f'{_whose(None)} was removed from Apple TV "{g["name"]}"', request, conn=conn, owners_tv=True)


def end_account(conn, user_id: int | None, say: bool = False, request: Request | None = None) -> int:
    """An account (None: the owner) off every TV, with its sign-ins there. Returns the number of places it was taken off.
    `say`: it's by a sign-out or a new password, which the activity log notes. Inside the transaction that ends what else
    it has, after that has taken the account's row (auth.hold)."""
    return _end(conn, say, request, "a.user_id IS NOT DISTINCT FROM %s", user_id)


def end_everybody(conn, request: Request | None = None) -> None:
    """The same for every account, noted in the activity log: the TVs stay, with nobody on them."""
    _end(conn, True, request, "TRUE")


def live(conn, ta: dict[str, Any]) -> bool:
    """Whether an account on a TV may still be used: it's there, not turned off or past its last day, and has the
    password it was approved with, also when an older Nasby changed that. One that may not is taken off the TV."""
    uid = ta["user_id"]
    if (uid is None or usable(conn, uid)) and pw_mark(conn, uid) == ta["pw_mark"]:
        return True
    conn.execute("DELETE FROM tv_accounts WHERE id = %s AND pw_mark = %s", (ta["id"], ta["pw_mark"]))       # not one approved again meanwhile
    return False


def accounts_on(conn, tv_id: int) -> list[dict[str, Any]]:
    """The accounts on a TV that may be used now."""
    return [ta for ta in conn.execute("SELECT * FROM tv_accounts WHERE tv_id = %s ORDER BY id", (tv_id,)).fetchall() if live(conn, ta)]


def watcher(conn, token: str) -> dict[str, Any] | None:
    """Whose sign-in on a TV a cookie is: the account as accounts.by_key has it, with "tv" (the TV's number) and "ta" (the
    account's number there), or None. Whether the account may still be used is looked at every time."""
    if not token or len(token) > 200:
        return None
    digest = auth._digest(token)
    ta = conn.execute("SELECT a.*, s.last_seen < now() - interval '5 minutes' AS stale FROM tv_sessions s JOIN tv_accounts a ON a.id = s.ta_id "
                      "WHERE s.token_hash = %s AND s.expires_at > now()", (digest,)).fetchone()
    if not ta or not live(conn, ta):
        return None
    u = accounts.by_key(conn, "owner" if ta["user_id"] is None else f"user:{ta['user_id']}")
    if not u:
        return None
    if ta["stale"]:      # a write at most every 5 minutes, not on every request
        conn.execute("UPDATE tv_sessions SET last_seen = now(), expires_at = now() + %s * interval '1 day' WHERE token_hash = %s", (auth.SESSION_DAYS, digest))
        conn.execute("UPDATE tvs SET last_seen = now() WHERE id = %s", (ta["tv_id"],))
    return accounts.put_on_tv(conn, u, ta["tv_id"], ta["id"])


def _display(conn, user_id: int | None) -> str:
    if user_id is None:
        return accounts.owner_profile(conn)["name"] or "Owner"
    r = conn.execute("SELECT name, display FROM users WHERE id = %s", (user_id,)).fetchone()
    return (r["display"] or r["name"]) if r else ""


def _tv_asking(conn, request: Request) -> dict[str, Any]:
    """The TV whose key came with the request: nobody is signed in on these."""
    tv = tv_by_key(conn, request.headers.get("x-nasby-tv-key", ""))
    if not tv:
        raise HTTPException(401, NOT_APPROVED)
    return tv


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
    never kept readable. Until the TV has been seen with a key it may fetch another, which ends the one before:
    the reply with the first one may never have arrived."""
    token = request.headers.get("x-nasby-tv-wait", "")
    if token and len(token) <= 200:
        with db.connect() as c:
            row = c.execute("SELECT tv_id, used_at FROM tv_codes WHERE wait_hash = %s AND kind = 'tv' AND expires_at > now()", (auth._digest(token),)).fetchone()
            if row and row["used_at"] is None:
                return JSONResponse({"waiting": True}, status_code=202)
            if row:
                key = secrets.token_urlsafe(32)
                got = c.execute("UPDATE tvs SET key_hash = %s WHERE id = %s AND last_seen IS NULL RETURNING name", (auth._digest(key), row["tv_id"])).fetchone()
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
        else:
            other = _other_kind(c, str(body.get("code") or ""), "account")
    if not row:
        if other:
            return other
        # Counted like a wrong password. A right one doesn't wipe the count: whoever may approve could otherwise
        # clear their own tries at a password with a code they made themselves
        auth.failed(_address(request) or "?")
        raise HTTPException(404, "No such code")
    activity.log("security", f'Apple TV "{name}" approved', request)
    return {"id": tid, "name": name}


@router.post("/api/tv/accounts/code")
def account_code(request: Request):
    """The TV shows this code for somebody to add an account with."""
    with db.connect() as c:
        tv = _tv_asking(c, request)
        with c.transaction():
            if not _hold(c, tv["id"]):          # removed since its key was looked at
                raise HTTPException(401, NOT_APPROVED)
            code, _ = new_code(c, "account", _address(request), tv["id"])
    return {"code": code, "expires_in": CODE_SECONDS}


def _whose(user_id: int | None) -> str:
    """How a line of the activity log begins. One about the owner's is logged as the owner's alone (`owners_tv`)."""
    return "The owner's account" if user_id is None else "An account"


def _account_to_add(conn, u: dict[str, Any], body: dict[str, Any]) -> int | None:
    """Whose account an approval adds: one's own, and for who runs Nasby another's too (never the owner's for an Admin)."""
    wanted = body.get("account")
    if wanted is None:
        return u["id"]
    if not accounts.runs_it(u) or wanted == "owner" and not accounts.is_owner():
        raise HTTPException(403, "You can't add that account to an Apple TV")
    if wanted == "owner":
        return None
    if type(wanted) is not int:
        raise HTTPException(422, "Which account?")
    if not 0 < wanted < 2 ** 63 or not usable(conn, wanted):
        raise HTTPException(404, "No such account")
    return wanted


@router.post("/api/tvs/accounts/approve", dependencies=[Depends(auth.one_try)])
def approve_account(request: Request, body: dict = Body(...)):
    """Somebody signed in types in the code a TV shows, and the account is on that TV."""
    u = accounts.current()
    with db.connect() as c, c.transaction():
        uid = _account_to_add(c, u, body)          # before the code is used up
        code = str(body.get("code") or "")
        asked = c.execute("SELECT tv_id FROM tv_codes WHERE code_hash = %s AND kind = 'account'", (_code_hash(code),)).fetchone()
        tv = _hold(c, asked["tv_id"]) if asked else None
        if tv and uid is not None and not usable(c, uid):          # turned off or deleted while this waited for the TV
            raise HTTPException(404, "No such account")
        row = use_code(c, code, "account") if tv else None          # None also when a newer one took its place meanwhile
        if tv and row:
            add_account(c, tv["id"], uid)
            display = _display(c, uid)
        other = None if asked else _other_kind(c, code, "tv")
    if not tv or not row:
        if other:
            return other
        auth.failed(_address(request) or "?")
        raise HTTPException(404, "No such code")
    activity.log("security", f'{_whose(uid)} was added to Apple TV "{tv["name"]}"', request, owners_tv=uid is None)
    return {"tv": tv, "account": {"display": display}}


@router.get("/api/tv/accounts")
def who_is_watching(request: Request):
    """For "who's watching": the accounts on this TV, and nothing about any other."""
    with db.connect() as c:
        tv = _tv_asking(c, request)
        return [{"id": ta["id"], "display": _display(c, ta["user_id"]), "color": COLORS[ta["id"] % len(COLORS)],
                 "pin": ta["pin_hash"] is not None, "shut": ta["shut"]} for ta in accounts_on(c, tv["id"])]


@router.get("/api/tvs")
def list_tvs():
    """The TVs as whoever asks may see them: the owner all of it, an Admin not whether the owner is on one, anyone else
    the TVs their own account is on and only themselves there."""
    u = accounts.current()
    join, who, args = "LEFT JOIN", "ta.user_id IS NOT NULL", []
    if u["role"] == "owner":
        who = "TRUE"
    elif u["role"] != "admin":
        join, who, args = "JOIN", "ta.user_id = %s", [u["id"]]
    out: dict[int, dict[str, Any]] = {}
    with db.connect() as c:
        for t in c.execute("SELECT DISTINCT tv_id FROM tv_accounts").fetchall():
            accounts_on(c, t["tv_id"])          # whatever ended is gone before it's listed
        owner = accounts.owner_profile(c)["name"] or "Owner"
        for r in c.execute(f"SELECT t.id AS tv, t.name, t.last_seen, ta.id, ta.user_id, COALESCE(NULLIF(u.display, ''), u.name) AS display "
                           f"FROM tvs t {join} tv_accounts ta ON ta.tv_id = t.id AND {who} LEFT JOIN users u ON u.id = ta.user_id "
                           "WHERE t.key_hash IS NOT NULL ORDER BY lower(t.name), t.id, ta.id", args).fetchall():
            tv = out.setdefault(r["tv"], {"id": r["tv"], "name": r["name"], "last_seen": r["last_seen"], "accounts": []})
            if r["id"] is not None:
                tv["accounts"].append({"id": r["id"], "display": owner if r["user_id"] is None else r["display"], "mine": r["user_id"] == u["id"]})
    return list(out.values())


@router.delete("/api/tvs/{tid:int}", status_code=204)
def remove_tv(tid: int, request: Request):
    """The TV's key and everybody on it go with it (the owner or an Admin: rights.TABLE)."""
    with db.connect() as c:
        tv = c.execute("DELETE FROM tvs WHERE id = %s AND key_hash IS NOT NULL RETURNING name", (tid,)).fetchone()
    if not tv:
        raise HTTPException(404, "No such Apple TV")
    activity.log("security", f'Apple TV "{tv["name"]}" removed', request)


@router.delete("/api/tvs/{tid:int}/accounts/{ta:int}", status_code=204)
def remove_account(tid: int, ta: int, request: Request):
    """One account off one TV: by who runs Nasby, or by the account itself. Nobody else learns which TVs or numbers there are:
    a TV one isn't on is like one that doesn't exist, and on one's own every other number is refused alike."""
    u = accounts.current()
    with db.connect() as c:
        tv = c.execute("SELECT name FROM tvs WHERE id = %s AND key_hash IS NOT NULL", (tid,)).fetchone()
        if not accounts.runs_it(u):
            mine = c.execute("SELECT id FROM tv_accounts WHERE tv_id = %s AND user_id = %s", (tid, u["id"])).fetchone()
            if not tv or not mine:
                raise HTTPException(404, "No such Apple TV")
            if ta != mine["id"]:
                raise HTTPException(403, "You can only remove your own account")
        # To an Admin the owner's isn't there, as in the list
        gone = tv and c.execute("DELETE FROM tv_accounts WHERE id = %s AND tv_id = %s AND (user_id IS NOT NULL OR %s) RETURNING user_id",
                                (ta, tid, u["role"] != "admin")).fetchone()
    if not gone:
        raise HTTPException(404, "No such account on this Apple TV" if tv else "No such Apple TV")
    activity.log("security", f'{_whose(gone["user_id"])} was removed from Apple TV "{tv["name"]}"', request, owners_tv=gone["user_id"] is None)


def _open(conn, tv_id: int, number: Any, pin: Any, secure: bool) -> tuple[Response, tuple[str, str] | None]:
    """The answer to opening an account on a TV, and for the activity log, if this try shut it: the line, and whom it's
    about (nobody is signed in here to say it of). Inside a transaction that holds the TV, so tries sent at once are
    counted one after another."""
    ta = None
    if type(number) is int and 0 < number < 2 ** 63:
        ta = conn.execute("SELECT * FROM tv_accounts WHERE id = %s AND tv_id = %s", (number, tv_id)).fetchone()
    if not ta or not live(conn, ta):
        return JSONResponse({"detail": GONE}, status_code=410), None
    if ta["shut"]:
        return JSONResponse({"detail": SHUT}, status_code=423), None
    if ta["pin_hash"]:
        if pin is None or pin == "":
            return JSONResponse({"needs_pin": True}, status_code=401), None
        if not auth.check_password(pin, ta["pin_hash"]):
            # Counted on this account alone, not like a wrong password: one person's must not lock the address for all
            fails = conn.execute("UPDATE tv_accounts SET pin_fails = pin_fails + 1, shut = pin_fails + 1 >= %s WHERE id = %s RETURNING pin_fails",
                                 (PIN_TRIES, ta["id"])).fetchone()["pin_fails"]
            if fails < PIN_TRIES:
                return JSONResponse({"detail": "Wrong PIN", "left": PIN_TRIES - fails}, status_code=403), None
            conn.execute("DELETE FROM tv_sessions WHERE ta_id = %s", (ta["id"],))
            uid = ta["user_id"]
            who = "" if uid is None else conn.execute("SELECT name FROM users WHERE id = %s", (uid,)).fetchone()["name"]
            return JSONResponse({"detail": SHUT}, status_code=423), (_whose(uid) + ' on Apple TV "{}" was shut after five wrong PINs', who)
        conn.execute("UPDATE tv_accounts SET pin_fails = 0 WHERE id = %s", (ta["id"],))
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO tv_sessions (token_hash, ta_id, expires_at) VALUES (%s, %s, now() + %s * interval '1 day')",
                 (auth._digest(token), ta["id"], auth.SESSION_DAYS))
    reply = JSONResponse({"ok": True})
    reply.set_cookie(auth.TV_COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=secure, path="/")
    return reply, None


@router.post("/api/tv/open")
def open_account(request: Request, body: dict = Body(...)):
    """Somebody picks an account on "who's watching": the sign-in they watch with."""
    from .setup import _secure
    with db.connect() as c:
        tv = _tv_asking(c, request)
        with c.transaction():
            held = _hold(c, tv["id"])
            if not held:          # removed since its key was looked at
                raise HTTPException(401, NOT_APPROVED)
            reply, shut = _open(c, tv["id"], body.get("id"), body.get("pin"), _secure(request))
        # Never waiting for one that somebody else is ending at this moment
        c.execute("DELETE FROM tv_sessions WHERE token_hash IN (SELECT token_hash FROM tv_sessions WHERE expires_at < now() FOR UPDATE SKIP LOCKED)")
    if shut:
        activity.log("security", shut[0].format(held["name"]), request, who=shut[1], owners_tv=not shut[1])          # no name: the owner's
    return reply


def _watching() -> dict[str, Any]:
    """The account signed in on an Apple TV: nobody else has anything to do here."""
    u = accounts.current()
    if not u.get("tv"):
        raise HTTPException(403, "Only an Apple TV can do that")
    return u


def _signed_out() -> Response:
    reply = Response(status_code=204)
    reply.delete_cookie(auth.TV_COOKIE, path="/")
    return reply


@router.post("/api/tv/close", status_code=204)
def close(request: Request):
    """Back to "who's watching"."""
    _watching()
    with db.connect() as c:
        c.execute("DELETE FROM tv_sessions WHERE token_hash = %s", (auth._digest(request.cookies[auth.TV_COOKIE]),))
    return _signed_out()


def _keep_pin(ta: int, hashed: str | None) -> None:
    with db.connect() as c:
        if not c.execute("UPDATE tv_accounts SET pin_hash = %s, pin_fails = 0 WHERE id = %s RETURNING id", (hashed, ta)).fetchone():
            raise HTTPException(410, GONE)


@router.put("/api/tv/pin", status_code=204)
def set_pin(body: dict = Body(...)):
    """A PIN for this account on this TV."""
    u = _watching()
    pin = body.get("pin")
    if not isinstance(pin, str) or not re.fullmatch(r"\d{4,6}", pin, re.ASCII):
        raise HTTPException(422, "A PIN is 4 to 6 digits")
    _keep_pin(u["ta"], auth.hash_password(pin))


@router.delete("/api/tv/pin", status_code=204)
def remove_pin():
    _keep_pin(_watching()["ta"], None)


@router.delete("/api/tv/me", status_code=204)
def leave(request: Request):
    """This account off this TV, by whoever is watching as it."""
    u = _watching()
    with db.connect() as c, c.transaction():
        tv = _hold(c, u["tv"])
        gone = tv and c.execute("DELETE FROM tv_accounts WHERE id = %s AND tv_id = %s RETURNING id", (u["ta"], tv["id"])).fetchone()
    if tv and gone:
        activity.log("security", f'{_whose(u["id"])} was removed from Apple TV "{tv["name"]}"', request)
    return _signed_out()
