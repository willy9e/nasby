"""Settings, setup wizard helpers and the optional login."""
import json
import logging
import os
import time

import requests
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb

from . import __version__, activity, auth, config, db, mail, scanner, sizing, targets, twofa

router = APIRouter()
log = logging.getLogger("nasby.setup")


# ---------------------------------------------------------------- password + sessions
def _client(request: Request):
    return request.client.host if request.client else "unknown"


def _secure(request: Request):
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def who(request: Request):
    """The signed-in account (accounts.OWNER or a user), or None. Needs a password set and a
    valid, unexpired session cookie, or an Apple TV's sign-in, which then counts alone, good or not."""
    if not auth.has_password():
        return None
    if auth.TV_COOKIE in request.cookies:
        from . import tv
        with db.connect() as c:
            return tv.watcher(c, request.cookies[auth.TV_COOKIE])
    token = auth.token(request)
    if not token:
        return None
    with db.connect() as c:
        return auth.session_user(c, token)


def is_authed(request: Request):
    return who(request) is not None


def local_host(host):
    """First-run setup is allowed only at addresses that can only be this NAS: an IP, a LAN or
    VPN name, or NASBY_URL. This stops a web page you visit from setting the password through a
    DNS trick (DNS rebinding) before you do."""
    import ipaddress
    from urllib.parse import urlsplit
    h = (host or "").strip().lower()
    h = h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h
    if not h:
        return False
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    if config.NASBY_URL and h == (urlsplit(config.NASBY_URL).hostname or "").lower():
        return True
    return "." not in h or h.endswith((".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".ts.net"))


@router.get("/api/auth/state")
def auth_state(request: Request):
    from . import accounts, oidc, passkeys
    with db.connect() as c:
        many = accounts.has_accounts(c)
        pk = passkeys.any_for(c)
        named = bool(accounts.owner_profile(c)["login"])
        service = oidc.button(c)
    return {"needs_password": not auth.has_password(), "signed_in": is_authed(request),
            "min_length": auth.MIN_LEN, "accounts": many, "named": named, "passkeys": pk and passkeys.usable(request),
            "service": service if auth.has_password() else None, "arrived": oidc.arrived(request)}


@router.post("/api/setup/password")
def create_password(request: Request, response: Response, body: dict = Body(...)):
    """Step 1 of setup on a new install: create the password. Works only while none is set."""
    pw = body.get("password")
    if body.get("confirm") is not None and body.get("confirm") != pw:
        raise HTTPException(400, "The passwords don't match")
    try:
        auth.check_strength(pw)
    except auth.PasswordError as e:
        raise HTTPException(400, str(e))
    from . import accounts
    # An app from before the owner had a name sends the password alone: it's asked for at the next sign-in (needs_profile)
    who = accounts.clean_profile(body, {"email": ""} | {k: "" for k in accounts.PROFILE}) if any(k in body for k in accounts.PROFILE) else None
    if not local_host(request.headers.get("host")):
        raise HTTPException(403, "Open Nasby at its IP address (for example http://192.168.1.10:8484) to create the password")
    with db.connect() as c:
        with c.transaction():
            # Only the first one wins, even if two browsers try at the same moment
            made = c.execute("INSERT INTO settings (key, value, updated_at) VALUES ('password_hash', %s, now()) "
                             "ON CONFLICT (key) DO NOTHING", (Jsonb(auth.hash_password(pw)),)).rowcount
            if made and who:
                accounts.save_profile(c, who)
        _reload(c)
        if not made:
            raise HTTPException(409, "A password is already set. Sign in instead.")
        auth.end_all_sessions(c)
        ip, ag = activity.client(request)
        token = auth.new_session(c, ip, ag)
    activity.log("security", "Created the Nasby password", request)
    auth.set_cookie(response, token, _secure(request))
    return {"ok": True}


@router.post("/api/login", dependencies=[Depends(auth.one_try)])
def login(request: Request, response: Response, body: dict = Body(...)):
    addr = _client(request)
    wait = auth.locked_for(addr)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {auth.in_minutes(wait)}.")
    time.sleep(0.3)   # slow down guessing
    pw = body.get("password")
    name = str(body.get("name") or "").strip()
    owners = not name or name.lower() == "owner"
    if not owners:
        from . import accounts
        with db.connect() as c:
            owners = accounts.is_owners(c, name)
    if not owners:
        return _login_user(request, response, addr, name, pw, str(body.get("code") or "").strip())
    with db.connect() as c:
        stored = auth.owners_hash(c)
    # (with a name, in the words an account gets, or they'd tell which name is the owner's)
    no = HTTPException(401, "Wrong name or password" if name and name.lower() != "owner" else "Wrong password")
    if not auth.has_password() or not auth.check_password(pw, stored):
        auth.failed(addr)
        activity.log("signin_failed", "wrong password", request)
        raise no
    how = "password"
    with db.connect() as c:
        code = str(body.get("code") or "").strip()
        coded, wrong = owners_code(c, code, request)
        if wrong:
            if code:
                auth.failed(addr)
                activity.log("signin_failed", "wrong two-step code", request, conn=c)
            return JSONResponse({"detail": wrong, "needs_code": True}, status_code=401)
        how += coded
        ip, ag = activity.client(request)
        with c.transaction():
            if auth.hold(c, None) != stored:     # a new one was set since it was typed
                raise no
            token = auth.new_session(c, ip, ag)
        auth.succeeded(addr)
        activity.log("signin", f"Signed in with {how}", request, conn=c, who="")
    auth.set_cookie(response, token, _secure(request))
    return {"ok": True}


def owners_code(conn, code, request) -> tuple[str, str]:
    """The second step of the owner's sign-in, where it's on: what it was done with, or what's wrong."""
    if not twofa.enabled():
        return "", ""
    if not code:
        return "", "Enter the code from your authenticator app"
    used = twofa.use_up(conn, code, _save)
    if used == "app":
        return " and code", ""
    if used is not None:
        _reload(conn)
        left = used
        activity.log("security", f"Recovery code used; {left} left", request, conn=conn)
        return f" and a recovery code ({left} left)", ""
    return "", "That code isn't right. Check your authenticator app's time is correct, or use a recovery code."


def _login_user(request, response, addr, name, pw, code):
    from . import accounts
    with db.connect() as c:
        u = accounts.find_user(c, name)
        ok = bool(u) and u["live"] and auth.check_password(pw, u["pw_hash"])
        if not u:
            auth.check_password(pw, config.AUTH["hash"] or "")       # same time whether or not the name exists
        if not ok:
            auth.failed(addr)
            activity.log("signin_failed", "wrong name or password", request, conn=c, who=name[:40])
            raise HTTPException(401, "Wrong name or password")
        if wrong := accounts.second_step(c, u["id"], code):
            if code:
                auth.failed(addr)
                activity.log("signin_failed", "wrong two-step code", request, conn=c, who=u["name"])
            return JSONResponse({"detail": wrong, "needs_code": True}, status_code=401)
        ip, ag = activity.client(request)
        with c.transaction():
            if auth.hold(c, u["id"]) != u["pw_hash"]:         # a new one was set since it was typed
                raise HTTPException(401, "Wrong name or password")
            token = auth.new_session(c, ip, ag, u["id"])
            c.execute("UPDATE users SET last_login = now() WHERE id = %s", (u["id"],))
        auth.succeeded(addr)
        activity.log("signin", "Signed in with password", request, conn=c, who=u["name"])
    auth.set_cookie(response, token, _secure(request))
    return {"ok": True}


@router.post("/api/logout")
def logout(request: Request, response: Response):
    with db.connect() as c:
        auth.end_session(c, auth.token(request))
        activity.log("signout", "Signed out", request, conn=c)
    auth.drop_cookie(response)
    return {"ok": True}


# ---------------------------------------------------------------- settings
def _save(conn, key, value):
    if key == "extract_workers":       # automatic is kept as "": the version before can't make a number of it, and takes its own usual
        value = config.SETTINGS[key][1](value) or ""
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (%s, %s, now()) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                 (key, Jsonb(value)))


def _reload(conn):
    config.invalidate()
    config.refresh(conn, max_age=0)


# Through these accounts go the owner's password reset codes, and what is sent there is everybody's: they're the owner's to set.
# So is the relay, through which everybody's app notifications go. And who else sees Immich's photos, which no lock holds back
# So is where Immich is: Nasby sends its key there, and with the key go the photos
OWNER_KEYS = frozenset(k for k in config.SETTINGS if k == "push_relay" or k.startswith(("mail_", "smtp_", "offsite_", "immich_")))


def effective():
    out = {}
    for key, (attr, _, secret) in config.SETTINGS.items():
        v = getattr(config, attr)
        out[key] = {"set": bool(v)} if secret else v
    return out


# The settings that are a text and in which somebody names a folder, with what an Admin is told when it's a locked one: nothing of "About your
# files", and of a folder the usual one. That's the same on every NAS, so it's told as well when the locked folder is called that. The last five
# are about a mailbox and the place off-site, where people use the same names. All other texts are a choice, a model, an address or a login
USUAL = {"about": "", "inbox_folder": "Inbox", "music_folder": "Music", "recordings_folder": "Audio/Recordings", "homes_folder": "Users",
         "mail_folder": "INBOX", "mail_move_to": "Nasby", "offsite_path": "nasby", "offsite_bucket": "", "smtp_from": ""}


def instead(conn, admin=False):
    """What an Admin is told in place of the settings that name a locked folder (locked.unsaid), by their keys: a list without it, and
    of a text the usual one. The others are told as they are: "scans" and "audio" are choices, whatever a folder is called here."""
    from . import locked
    can = {k: v for k, v in effective().items() if (k in USUAL and v != USUAL[k]) or (isinstance(v, list) and k != "notify_events")}
    return {k: v if isinstance(v, list) else USUAL[k] for k, v in locked.unsaid(conn, can, admin=admin).items() if v != can[k]}


@router.get("/api/settings")
def get_settings():
    from . import locked
    with db.connect() as c:
        _reload(c)
        values = {**effective(), **instead(c)}
        tops = locked.unsaid(c, scanner.list_folders(depth=1, limit=200))
    return {
        "values": values, "setup_done": config.SETUP_DONE, "has_password": bool(config.AUTH["hash"]),
        "version": __version__, "data_root": config.DATA_ROOT, "embed_dim": config.EMBED_DIM,
        "doc_types": config.DOC_TYPES, "top_folders": tops, "extract_workers_fit": sizing.files(),
    }


# The settings that are another computer's address: what the pages call each, and how one looks
ADDRESSES = {
    "ollama_url": ("The AI's address", "http://192.168.1.20:11434"),
    "immich_url": ("Immich's address", "http://192.168.1.20:2283"),
    "immich_public_url": ("The address you open Immich at", "http://192.168.1.20:2283"),
    "transcribe_url": ("The speech-to-text server's address", "http://192.168.1.20:8000/v1"),
    "nasby_url": ("The address you open Nasby at", "http://192.168.1.10:8484"),
    "share_url": ("The address for shared links", "https://share.example.com"),
    "push_relay": ("The relay for app notifications", "https://push.nasby.app"),
    "notify_url": ("The topic or webhook address for alerts", "https://ntfy.sh/my-nas-8f3k2"),
    "ntfy_url": ("The ntfy topic's address", "https://ntfy.sh/my-nas-8f3k2"),
}


def cant_be(key, new):
    """Whether what a setting is to be now is an address that can't be one on any network (http://192.168.1..20:11434, a slip
    of the finger). It was saved without a word, and what was asked there only failed later, or stood still. One that is
    saved already is let be: a page sends all of its fields, and that one isn't in the way of saving the rest."""
    return bool(key in ADDRESSES and new and new != config.current(key) and not targets.can_be(new))


# The lists of folders that people typed on one line of the web's form, with commas between the folders, until it had a line
# for each. A page that was opened before that still sends them so, and somebody may go on typing them so
FOLDER_LINES = ("photo_folders", "movie_folders", "tv_folders", "book_folders", "audiobook_folders")
# and every setting that names folders, or one
FOLDERS = (*FOLDER_LINES, "exclude_folders", "app_files_keep", "files_offsite", "inbox_folder", "music_folder", "recordings_folder", "homes_folder")


def to_the_letter(rel):
    """How a folder's name is saved for config to read it as it is. White space at the ends of a setting comes off each time it's
    read, and a backslash is taken for a slash, but a name can have both: between slashes they stay."""
    return f"/{rel}/" if rel != rel.strip() or "\\" in rel else rel


def as_named(key, v):
    """How what a setting is now is saved: a folder that it names, or each of them, to the letter."""
    if key not in FOLDERS:
        return v
    return [to_the_letter(x) for x in v] if isinstance(v, list) else to_the_letter(v)


def _there(conn, key, name, anywhere):
    """Whether a folder is called that. The Library's are paths from the top of the main folder. A photo folder is a
    name, which counts wherever the folder is: with `anywhere` it's also looked for among the folders of the files
    that are known."""
    from . import organize
    rel = organize.safe_rel(name, exact=True)
    if rel and os.path.isdir(os.path.join(config.DATA_ROOT, rel)):
        return True
    if key != "photo_folders" or not anywhere:
        return False
    like = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return conn.execute("SELECT 1 FROM items WHERE path ILIKE %s OR path ILIKE %s LIMIT 1", (like + "/%", "%/" + like + "/%")).fetchone() is not None


def _on_line(conn, key, line, now):
    """The folders on the web's one line. A comma can be in a folder's own name, too: "Smith, John" was saved as "Smith"
    and "John", neither of which is the folder that was meant, and the page sends its line again with every Save. So
    what stands between commas stays together where that is one of the folders saved already (`now`; the iPhone app sends
    a list, which is kept as it is; the folder may be away just now), or a folder that's there under that very name."""
    conv = config.SETTINGS[key][1]
    parts, saved = line.split(","), set(now)

    def text(i, j):                                   # what's written there. The space after a comma is no part of a name
        return ",".join(parts[i:j + 1]).removeprefix(" " if i else "")

    def name(i, j):                                   # what parts i to j are called when they're one folder
        return text(i, j) if text(i, j) in saved else (conv([text(i, j)]) or [""])[0]

    def apart(one):
        out, i = [], 0
        while i < len(parts):
            j = next((j for j in range(len(parts) - 1, i, -1) if one(i, j)), i)       # the longest first
            out.append(to_the_letter(text(i, j)) if text(i, j) in saved else text(i, j))
            i = j + 1
        return [x for x in out if x.strip()]

    as_saved = apart(lambda i, j: name(i, j) in saved)
    row = conn.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    # Nothing on the line but what is saved: nothing to look for, Save after Save. Unless it was saved as a line, by an
    # older Nasby, which split it there: that is put right by looking once
    if (conv(as_saved) == now and not (row and isinstance(row["value"], str))) or len(parts) > 20:
        return as_saved
    typed = [name(n, n) not in saved for n in range(len(parts))]          # not a folder that's saved: typed just now

    def one(i, j):                    # the files that are known are asked only about what was typed just now: there can be many
        n = name(i, j)
        return n in saved or bool(n) and _there(conn, key, n, anywhere=any(typed[i:j + 1]))
    return apart(one)


def _on_lines(conn, key, lines, now):
    """The folders where each has a line of its own, as the web's form and the iPhone app send them: a comma is part of the
    name there, also of a folder that isn't there yet, unless it's the last thing on the line. Only a line that names several
    folders which are all there, and that no folder is called as a whole, is several: some go on typing them as they did on
    the one line."""
    saved = set(now)
    out: list[str] = []
    for line in lines:
        apart = _on_line(conn, key, line, now) if isinstance(line, str) and "," in line else [line]
        if len(apart) > 1 and not all(name in saved or _there(conn, key, name, True) for name in config.SETTINGS[key][1](apart)):
            apart = [line.strip(" ,")]
        out += apart
    return out


def _as_called(conn, key, value, now):
    """What's saved for a setting that names folders. "Old " was tidied, as anything typed is: leaving it out left out "Old"
    beside it, and the index forgot that folder's files, with their tags. One that's there under the very name that was
    sent is that one, and so is one of `now`, those the page was told of: it sends its fields again with every Save, and by
    then the folder may be away (its drive unplugged)."""
    from . import organize
    kept = now if isinstance(now, list) else [now]
    if key in FOLDER_LINES and isinstance(value, str) and "," in value:
        value = _on_line(conn, key, value, now)
    elif key in FOLDER_LINES and isinstance(value, list):
        value = _on_lines(conn, key, value, now)

    def one(x):
        if key == "photo_folders":                    # a name, which counts wherever the folder is
            name = x.strip("/")
            there = name in kept or name != name.strip() and _there(conn, key, name, anywhere=True)
            return to_the_letter(name if there else x.strip(organize.ENDS))
        rel, typed = organize.picked(x, kept), x.strip(organize.ENDS)
        if not rel or ".." in x.replace("\\", "/").split("/"):
            return x                                  # there's none, as far as the settings go
        # The off-site page has a folder the way it was typed, "./Docs" too, and knows which one that is (offsite_files._name)
        return typed if key == "files_offsite" and os.path.normpath(typed) == rel else to_the_letter(rel)

    if not isinstance(now, list):
        return one(str(value or ""))
    return [one(x) for x in map(str, value if isinstance(value, list) else str(value or "").split(",")) if x.strip()]


def _as_told(key, new, told):
    """Whether a setting comes back as an Admin was told it. The page has one line for some lists, commas and all."""
    return new == told or key not in FOLDERS and isinstance(told, list) and new == config.SETTINGS[key][1](", ".join(told))


def _with_unsaid(key, value, said):
    """A list as an Admin saves it, with what of it they weren't told (instead): it goes on being there, and where it was."""
    new = config.SETTINGS[key][1](value)
    for at, x in [(at, x) for at, x in enumerate(config.current(key)) if x not in said and x not in new]:
        new.insert(at, x)
    return as_named(key, new)


@router.put("/api/settings")
def put_settings(request: Request, body: dict = Body(...)):
    from . import accounts
    # Every field is checked before any is saved, and then they're saved together. A page sends its
    # fields in one request, and when one of them was refused the ones before it were saved already
    # (and in force) while the page showed an error, and the ones after it weren't.
    changes, said, told, called = [], {}, {}, {}
    names = {key: value for key, value in body.items() if key in FOLDERS}
    if names or not accounts.is_owner():
        with db.connect() as c:
            _reload(c)                    # by what is saved now
            if not accounts.is_owner():
                said = instead(c)
                told = {**effective(), **said}
            called = {key: _as_called(c, key, value, said.get(key, config.current(key))) for key, value in names.items()}
    for key, value in {**body, **called}.items():
        if key not in config.SETTINGS:
            raise HTTPException(400, f"unknown setting {key}")
        secret = config.SETTINGS[key][2]
        if secret and value in (None, ""):
            continue                      # blank secret = keep the current one
        if secret and value == "__clear__":
            value = ""
        try:
            new = config.checked(key, value)
        except (TypeError, ValueError):
            raise HTTPException(400, f"bad value for {key}")
        if key in told and not secret and _as_told(key, new, told[key]):
            continue                      # a page sends all of its fields: this is no change, and what the owner wrote there may not have been on it
        if cant_be(key, new):
            raise HTTPException(400, "%s isn't one Nasby can use. It should look like %s" % ADDRESSES[key])
        if key == "homes_folder":
            if (there := accounts.spelled(new)) != new:
                value = to_the_letter(there)    # the disk takes USERS for Users, and that's what the folder is called
            if name := accounts.left_open(there):
                homes = said.get(key, config.HOMES_FOLDER)
                raise HTTPException(409, f"{name} has files in {homes}, and the other accounts could open them there. "
                                         f"Give {homes} its new name or place in Browse instead: everything in it goes along and stays private.")
        if key in OWNER_KEYS and not accounts.is_owner():
            if secret or new != config.current(key):
                raise HTTPException(403, "Only the owner can change the relay for app notifications" if key == "push_relay"
                                    else "Only the owner can say who sees Immich's photos" if key == "immich_others"
                                    else "Only the owner can change where Immich is and its key" if key.startswith("immich_")
                                    else "Only the owner can change the email accounts Nasby uses, and where off-site copies go")
            continue                      # a page sends all of its fields
        changes.append((key, value))
    with db.connect() as c:
        changes = [(key, _with_unsaid(key, value, said[key]) if isinstance(said.get(key), list) else value) for key, value in changes]
        with c.transaction():
            for key, value in changes:
                if key == "homes_folder":
                    accounts.homes_elsewhere(c, config.SETTINGS[key][1](value))
                _save(c, key, value)
        _reload(c)
        activity.log("settings", "Changed " + ", ".join(sorted(body))[:300], request, conn=c)
    if "homes_folder" in body:
        accounts.ensure_homes()           # everybody's is there right away, and what accounts share of that folder ends
    return get_settings()


@router.post("/api/settings/password", dependencies=[Depends(auth.one_try)])
def change_password(request: Request, response: Response, body: dict = Body(...)):
    """Change the password (needs the current one). Signs out every other browser."""
    addr = _client(request)
    wait = auth.locked_for(addr)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {auth.in_minutes(wait)}.")
    if not auth.check_password(body.get("current_password"), config.AUTH["hash"]):
        auth.failed(addr)
        raise HTTPException(403, "Your current password isn't right")
    pw = body.get("password")
    if body.get("confirm") is not None and body.get("confirm") != pw:
        raise HTTPException(400, "The new passwords don't match")
    try:
        auth.check_strength(pw)
    except auth.PasswordError as e:
        raise HTTPException(400, str(e))
    with db.connect() as c:
        with c.transaction():
            _save(c, "password_hash", auth.hash_password(pw))
            was = auth.end_all_sessions(c, request)
            ip, ag = activity.client(request)
            token = auth.new_session(c, ip, ag)
        _reload(c)                               # not before the database has it: it may yet refuse
        activity.log("security", "Password changed; every other browser signed out" + (f", {was} disconnected" if was else ""), request, conn=c)
    auth.set_cookie(response, token, _secure(request))   # stay signed in on this browser
    return {"ok": True, "has_password": True, "disconnected": was}


# ---------------------------------------------------------------- Settings → Accounts and Activity
def _need_password(request, pw):
    addr = _client(request)
    wait = auth.locked_for(addr)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {auth.in_minutes(wait)}.")
    if not auth.check_password(pw, config.AUTH["hash"]):
        auth.failed(addr)
        activity.log("signin_failed", "wrong password when asked for it again", request)
        raise HTTPException(403, "Your password isn't right")


@router.get("/api/security")
def security(request: Request):
    me = auth._digest(auth.token(request))
    with db.connect() as c:
        _reload(c)
        # Every account's sign-ins are in this list, so each says whose it is ("" is the owner's own, as in
        # the activity log): a family member's phone has to be told from a stranger's.
        rows = c.execute("SELECT s.token_hash, s.created_at, s.last_seen, s.ip, s.agent, u.name AS who FROM sessions s "
                         "LEFT JOIN users u ON u.id = s.user_id WHERE s.expires_at > now() ORDER BY s.last_seen DESC").fetchall()
    return {"twofa": twofa.enabled(), "recovery_left": len(config.AUTH.get("recovery") or []),
            "sessions": [{"id": r["token_hash"][:16], "created": r["created_at"], "last_seen": r["last_seen"], "ip": r["ip"],
                          "agent": r["agent"], "current": r["token_hash"] == me, "who": r["who"] or ""} for r in rows]}


# Before the route for one session: the first route that fits a path takes it, and below that one
# "others" was read as a session's id and refused as a bad one, so nobody was ever signed out.
@router.post("/api/security/sessions/others/end")
def end_others(request: Request):
    from . import oidc, tv
    with db.connect() as c:
        with c.transaction():
            oidc.end_waiting(c, everybody=True)
            tv.end_everybody(c, request)
            gone = c.execute("DELETE FROM sessions WHERE token_hash <> %s RETURNING expires_at > now() AS live",
                             (auth._digest(auth.token(request)),)).fetchall()
        n = sum(r["live"] for r in gone)       # one that had run out wasn't signed in any more, nor on the list
        activity.log("security", f"Signed out {n} other browser{'s' if n != 1 else ''}", request, conn=c)
    return {"ended": n}


@router.post("/api/security/sessions/{sid}/end")
def end_one(sid: str, request: Request):
    if not sid.isalnum() or len(sid) != 16:
        raise HTTPException(400, "bad session")
    with db.connect() as c:
        n = c.execute("DELETE FROM sessions WHERE left(token_hash, 16) = %s AND token_hash <> %s",
                      (sid, auth._digest(auth.token(request)))).rowcount
        if n:
            activity.log("security", "Signed out another browser", request, conn=c)
    return {"ended": n}


@router.post("/api/security/2fa/start", dependencies=[Depends(auth.one_try)])
def twofa_start(request: Request, body: dict = Body(...)):
    """Step 1 of turning on two-step sign-in: a new secret to scan (not active until confirmed)."""
    _need_password(request, body.get("password"))
    secret = twofa.new_secret()
    with db.connect() as c:
        db.set_state(c, "totp_pending", json.dumps({"secret": secret, "at": time.time()}))
    u = twofa.uri(secret, request.headers.get("host", "Nasby").split(":")[0] or "Nasby")
    return {"secret": secret, "uri": u, "qr": twofa.qr_svg(u)}


@router.post("/api/security/2fa/confirm")
def twofa_confirm(request: Request, body: dict = Body(...)):
    """Step 2: a code from the app proves it's set up. Returns the recovery codes, shown once."""
    with db.connect() as c:
        try:
            p = json.loads(db.get_state(c, "totp_pending") or "null")
        except ValueError:
            p = None
        if not p or time.time() - p.get("at", 0) > 900:
            raise HTTPException(409, "Start again: that setup expired")
        db.set_state(c, "totp_last_step", "0")
        if not twofa.check_code(p["secret"], body.get("code"), c):
            raise HTTPException(400, "That code isn't right. Check the time on your phone is set automatically, and try the newest code")
        codes, hashes = twofa.new_recovery_codes()
        _save(c, "totp_secret", p["secret"])
        _save(c, "totp_recovery", hashes)
        db.set_state(c, "totp_pending", "")
        _reload(c)
        activity.log("security", "Two-step sign-in turned on", request, conn=c)
    return {"ok": True, "recovery_codes": codes}


@router.post("/api/security/2fa/recovery", dependencies=[Depends(auth.one_try)])
def twofa_new_recovery(request: Request, body: dict = Body(...)):
    _need_password(request, body.get("password"))
    if not twofa.enabled():
        raise HTTPException(409, "Two-step sign-in is off")
    codes, hashes = twofa.new_recovery_codes()
    with db.connect() as c:
        _save(c, "totp_recovery", hashes)
        _reload(c)
        activity.log("security", "New recovery codes made; the old ones stopped working", request, conn=c)
    return {"recovery_codes": codes}


@router.post("/api/security/2fa/disable", dependencies=[Depends(auth.one_try)])
def twofa_disable(request: Request, body: dict = Body(...)):
    _need_password(request, body.get("password"))
    with db.connect() as c:
        _save(c, "totp_secret", "")
        _save(c, "totp_recovery", [])
        _reload(c)
        activity.log("security", "Two-step sign-in turned off", request, conn=c)
    return {"ok": True}


def settled(conn) -> bool:
    """Is first-time set-up over? It is once its last step was pressed, and also for an install that's
    plainly in use: files indexed, and settings from more than a day ago. Without that, someone who left
    the set-up steps half way (everything in them is in Settings too) was sent back to them at every
    refresh, for good. Written down when found, so it's asked once."""
    if config.SETUP_DONE:
        return True
    r = conn.execute("SELECT (SELECT min(updated_at) FROM settings) < now() - interval '1 day' AS old, EXISTS (SELECT 1 FROM items) AS used").fetchone()
    if r["old"] and r["used"]:
        _save(conn, "setup_done", True)
        _reload(conn)
        return True
    return False


@router.post("/api/setup/complete")
def complete():
    with db.connect() as c:
        _save(c, "setup_done", True)
        db.set_state(c, "scan_requested", "1")
        _reload(c)
    return {"ok": True}


# ---------------------------------------------------------------- connection tests
def _get(url, **kw):
    return requests.get(url, timeout=kw.pop("timeout", 6), allow_redirects=False, **kw)


@router.post("/api/setup/test")
def test(body: dict = Body(...)):
    from . import accounts
    svc = body.get("service")
    if svc == "mail" and not accounts.is_owner():
        raise HTTPException(403, "Only the owner can change the email accounts Nasby uses")
    url = config._url(body.get("url"))
    try:
        targets.check(body.get("host") if svc == "mail" else url)
    except targets.BadTarget as e:
        return {"ok": False, "message": str(e)}
    try:
        if svc == "immich":
            # The saved key only goes to the saved address; a new address needs its key typed in.
            key = body.get("token") or (config.IMMICH_API_KEY if targets.same(url, config.IMMICH_URL) else None)
            if not key:
                return {"ok": False, "message": "Enter the API key to test this address"}
            try:
                r = requests.post(f"{url}/api/search/metadata", json={"page": 1, "size": 1},
                                  headers={"x-api-key": key}, timeout=6, allow_redirects=False)
            except (UnicodeError, requests.exceptions.InvalidHeader):       # a header takes plain letters only
                return {"ok": False, "message": "The API key has a character in it that can't be in a key. Copy it again, all of it"}
            if r.status_code in (401, 403):
                return {"ok": False, "message": "Immich answered, but the API key was refused"}
            r.raise_for_status()
            return {"ok": True, "message": "Connected to Immich"}
        if svc == "mail":
            # The saved password only goes to the saved server and account
            saved = (str(body.get("host") or "").strip().lower() == config.MAIL_HOST.strip().lower()
                     and str(body.get("user") or "").strip() == config.MAIL_USER.strip())
            pw = body.get("token") or (config.MAIL_PASSWORD if saved else None)
            if not pw:
                return {"ok": False, "message": "Enter the password to test this server or account"}
            try:
                n = mail.test(body.get("host"), body.get("port") or 993, body.get("user"), pw, body.get("folder"))
            except mail.MailError as e:
                return {"ok": False, "message": str(e)}
            return {"ok": True, "message": f"Connected: {n:,} message{'' if n == 1 else 's'} in {body.get('folder') or 'INBOX'}"}
    except requests.RequestException as e:
        return {"ok": False, "message": f"Couldn't reach {url or 'that address'}: {type(e).__name__}"}
    raise HTTPException(400, "unknown service")


@router.post("/api/setup/detect")
def detect():
    """Look for Immich on this NAS."""
    found = {}
    host = "http://host.docker.internal"
    for port in (2283, 2284, 3001):
        try:
            r = requests.get(f"{host}:{port}/api/server/ping", timeout=1.5)
            if r.ok and "pong" in r.text:
                found["immich"] = {"url": f"{host}:{port}", "port": port}
                break
        except requests.RequestException:
            pass
    return found
