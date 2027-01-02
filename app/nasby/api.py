"""Web UI + JSON API. Started by serve.py."""
import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as AnyHTTPException

from . import (
    __version__,
    accounts,
    activity,
    addons,
    albums,
    apps,
    archives,
    ask_actions,
    auth,
    automations,
    background,
    backups,
    capture,
    changes,
    cleanup,
    recycle,
    clients,
    compact,
    config,
    configbackup,
    connections,
    countries,
    db,
    deadlines,
    delivery,
    diagnostics,
    door,
    faces,
    files,
    health,
    immich_import,
    importer,
    integrity,
    keeplog,
    library,
    locked,
    marks,
    meaning,
    memo,
    movein,
    music,
    offsite,
    offsite_files,
    oidc,
    passkeys,
    pdf_forms,
    pdf_password,
    pdf_tools,
    phone,
    photo_backup,
    photo_details,
    pictures,
    places,
    player,
    prefs,
    public,
    push,
    reader,
    rename,
    reset,
    responses,
    rights,
    selfcheck,
    sensitive,
    setup,
    shares,
    similar,
    storage,
    tasks,
    traffic,
    tv,
    updates,
    uploads,
    upload_pieces,
    versions,
    visits,
)
from .routes import duplicates, filing_rules, items, photos, review, search, status

log = logging.getLogger("nasby.api")

WRITE_EVERY = 30        # seconds between writing what went over the network (traffic.py); a crash loses that much of it at most


async def _keep_counting() -> None:
    while True:
        await asyncio.sleep(WRITE_EVERY)
        try:
            await run_in_threadpool(traffic.flush)
        except Exception as e:
            log.warning("writing what went over the network: %s", e)


@asynccontextmanager
async def lifespan(app):
    try:
        db.init()      # create or update the schema (safe to run every start)
    except Exception as e:
        # A backup that has been put back and can't be brought up to this version: the way back from it is on the pages, so
        # they're there all the same after a restart. It's tried again all the time (movein.start)
        if not movein.unfinished():
            raise
        log.warning("starting on a restored backup that couldn't be brought up to this version: %s", e)
    with db.connect() as c:
        await run_in_threadpool(addons.start, c)    # the add-ons added here, fetched if needed and turned on
    writer = None
    if not config.env("NASBY_TESTS"):
        writer = asyncio.create_task(_keep_counting())
        configbackup.start_snapshots()       # a settings file for each database backup
        offsite.start()                      # copy each new backup off-site, if set up
        keeplog.start("web")
        tasks.start("web")                   # what's being worked on, for the Tasks page
        tasks.OFTEN.append(_mind_reader)
        tasks.OFTEN.append(storage.pass_on)      # the worker wants to know which disks are in the drives' places
        tasks.RESTS.append(addons.catch_up)      # an add-on that couldn't be fetched at start: again, until it's here
        tasks.RESTS.append(pictures.chip_model)  # the graphics chip's model, when the chip is on and it isn't here
        tasks.RESTS.append(places.rest)          # the list of towns, once nobody's looking one up
        tasks.RESTS.append(countries.rest)       # the list of countries, once nobody's opening a link
        files.start()                        # empty the Trash of old things
        accounts.ensure_homes()              # a private folder for each account
        storage.start()                      # empty folders where a removed drive was mounted
        importer.at_start()                  # an import that was cut off when Nasby last stopped
        immich_import.at_start()
        versions.start()                     # keep earlier versions of documents
        movein.start()                       # finish a restore: bring its database up to date
    try:
        yield
    finally:
        if writer:
            writer.cancel()
        await run_in_threadpool(traffic.flush)      # what was counted since the last time


db.want_pool()                         # reuse database connections across requests (db.py)
app = FastAPI(title="Nasby", version=__version__, lifespan=lifespan)
if responses.ON:                       # tests only: check each reply against schemas.py
    app.add_middleware(responses.CheckResponses)
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.include_router(setup.router)
app.include_router(door.router)
app.include_router(ask_actions.router)
app.include_router(deadlines.router)
app.include_router(changes.router)
app.include_router(cleanup.router)
app.include_router(recycle.router)
app.include_router(updates.router)
app.include_router(backups.router)
app.include_router(connections.router)
app.include_router(push.router)
app.include_router(health.router)
app.include_router(rename.router)
app.include_router(music.router)
app.include_router(activity.router)
app.include_router(configbackup.router)
app.include_router(accounts.router)
app.include_router(apps.router)
app.include_router(importer.router)
app.include_router(immich_import.router)
app.include_router(storage.router)
app.include_router(passkeys.router)
app.include_router(oidc.router)
app.include_router(prefs.router)
app.include_router(sensitive.router)
app.include_router(shares.router)
app.include_router(public.router)
app.include_router(capture.router)
app.include_router(offsite.router)
app.include_router(offsite_files.router)
app.include_router(reset.router)
app.include_router(files.router)
app.include_router(locked.router)
app.include_router(similar.router)
app.include_router(integrity.router)
app.include_router(versions.router)
app.include_router(addons.router)
app.include_router(status.router)
app.include_router(search.router)
app.include_router(items.router)
app.include_router(photos.router)
app.include_router(review.router)
app.include_router(duplicates.router)
app.include_router(filing_rules.router)
app.include_router(faces.router)
app.include_router(albums.router)
app.include_router(marks.router)
app.include_router(photo_details.router)
app.include_router(photo_backup.router)
app.include_router(tasks.router)
app.include_router(tv.router)
for _m in (selfcheck, diagnostics, compact, pictures, places, meaning, uploads, upload_pieces, phone, automations, movein, pdf_tools, pdf_forms, pdf_password, archives, library, player):      # 0.20
    app.include_router(_m.router)
addons.attach(app)          # add-ons' routes join as they're loaded


# Reachable without signing in. The calendar feed and Home Assistant check their own token.
OPEN_EXACT = {"/login", "/sw.js", "/api/login", "/api/health", "/api/auth/state", "/api/passkeys/login/start",
              "/api/passkeys/login/finish", "/api/signin/go", "/api/signin/back", "/api/signin/code", "/api/signin/app", "/api/signin/confirm", "/api/reset/request", "/api/reset/finish", "/api/send",    # /api/send: a phone's own key (phone.py)
              "/api/tv/hello", "/api/tv/wait",          # an Apple TV that has nothing yet: a code, and the token it got with it (tv.py)
              "/api/tv/accounts", "/api/tv/accounts/code", "/api/tv/open",          # an approved one, with its own key (tv.py)
              "/mcp"}                                                       # an assistant's own key (the Assistants add-on)
# /docedit/: the Document editor's server fetching and saving a file; each link carries a signature
# only Nasby can make (addons/docedit), checked there
OPEN_PREFIX = ("/static/", "/calendar/", "/api/ha/", "/s/", "/u/", "/docedit/")
SETUP_EXACT = {"/api/setup/password"}          # only while no password exists yet
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",                          # can't be shown inside another site (clickjacking)
    "Content-Security-Policy": "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def _cross_site(request: Request):
    """True for a change (POST, PUT, ...) sent by another website (CSRF)."""
    if request.method in SAFE_METHODS:
        return False
    site = request.headers.get("sec-fetch-site")
    if site and site not in ("same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False                    # not a browser form or script (curl, Home Assistant, tests)
    from urllib.parse import urlsplit
    return origin == "null" or urlsplit(origin).netloc.lower() != (request.headers.get("host") or "").lower()


# What goes in the activity log, by request: (method, path pattern, kind, description). Sign-ins,
# password and two-step changes, and settings are logged where they happen (setup.py). So is what's done to many
# files at once (Review in bulk, Tidy names, Duplicates): that answers also when it could be done to none of them.
import re as _re

ACTIVITY = [(m, _re.compile(p), k, d) for m, p, k, d in (
    ("POST", r"^/api/suggestions/(\d+)/approve$", "move", "Approved a filing suggestion (#{0})"),
    ("POST", r"^/api/suggestions/(\d+)/undo$", "move", "Undid a Review decision (#{0})"),
    ("POST", r"^/api/moves/(\d+)/undo$", "move", "Undid a move (#{0})"),
    ("POST", r"^/api/rules$", "settings", "Made a filing rule"),
    ("PUT", r"^/api/rules/(\d+)$", "settings", "Changed a filing rule (#{0})"),
    ("DELETE", r"^/api/rules/(\d+)$", "settings", "Deleted a filing rule (#{0})"),
    ("POST", r"^/api/suggestions/(\d+)/rule$", "settings", "Made a filing rule from Review"),
    ("POST", r"^/api/updates/apply$", "system", "Started an update"),
    ("POST", r"^/api/updates/system$", "system", "Changed or started the system tools' refresh"),
    ("POST", r"^/api/backups/run$", "system", "Started a backup"),
    ("POST", r"^/api/backups/verify$", "system", "Started a restore check"),
    ("POST", r"^/api/music/organize$", "system", "Looked for where music belongs"),
    ("POST", r"^/api/push$", "settings", "Turned on notifications on a device"),
    ("DELETE", r"^/api/push/\d+$", "settings", "Removed a device from notifications"),
)]


def add_activity(rows):
    """An add-on's changes worth a line in History (addons.py)."""
    ACTIVITY.extend((m, _re.compile(p), k, d) for m, p, k, d in rows)


# Where a person's files are sent from, for their line in the activity log. The routes themselves take a number in plain figures and
# nothing else ({item_id:int}), so that every file they send is one that's known here
FILE_PATH = _re.compile(r"^/api/file/(\d+)$")
ALBUM_FILE = _re.compile(r"^/api/albums/\d+/file/(\d+)$")          # in an album that somebody else shared
SHARE_FILE = _re.compile(r"^/s/[\w-]+/f/(\d+)$")
ARCHIVE_FILE = _re.compile(r"^/api/items/(\d+)/archive/file$")   # one file out of a compressed one (archives.py): that one is opened
# A film is asked for in parts for as long as it plays, and a big file that's fetched in pieces is too. A part from further in is
# no line of its own in the activity log for this long after the line that says who opened the file
A_SITTING = 4 * 3600


def _mind_reader() -> None:
    """The document reader rests while there's nothing to read (reader.py)."""
    with db.connect() as c:
        reader.mind(c, updates.info(c)["updater_online"])


# What a page sends by itself while you watch or listen: no reason for the background loops to look again
NO_WAKE = ("/api/login", "/api/logout", "/api/play/", "/api/library/progress", "/api/library/seen", "/api/music/position", "/api/prefs", "/api/ask", "/api/selfcheck", "/api/push", "/api/tv/")
# What an open tab asks on its own. Not somebody using Nasby: Settings watching how far search by meaning or
# photo search has got, or place names (the last four) would hold off the very work it's watching.
QUIET = ("/api/tasks", "/api/tasks/now", "/api/stats", "/api/health", "/api/sidebar", "/api/updates/status",
         "/api/meaning", "/api/pictures", "/api/pictures/chip", "/api/places/setup", "/api/analytics/network/now")
# The same for the pages that ask again by themselves for as long as they're open: Status as often as you've set it (the
# iPhone app's asks for the checks and for updates too), Remote access, and while something is under way Import, Move in,
# Analytics, off-site copies, Apps, Updates, AI, System check (it compacts the database) and a document whose editor is
# still starting. Only the asking (GET): pressing a button on one of them is using Nasby.
WATCHED = ("/api/ai", "/api/ai/pull", "/api/analytics", "/api/analytics/network", "/api/apps", "/api/backups", "/api/database", "/api/docedit/status",
           "/api/drives", "/api/import", "/api/intake", "/api/integrity", "/api/move", "/api/offsite", "/api/offsite/files",
           "/api/remote", "/api/selfcheck", "/api/storage", "/api/updates")
# Some of what a page asks again is also what somebody asks who opens another one: the iPhone app's Cloud drives reads the
# settings every few seconds while a copy runs. That can't go by the address, so an app says it with this header: 1.
BY_ITSELF = "x-nasby-by-itself"
# Of what a page sends by itself, what moves, removes or marks no file: the Map's kept list stays good
# through these (memo.touched). Ask isn't among them: what it's asked to do can move files.
NO_TOUCH = ("/api/play/", "/api/library/progress", "/api/library/seen", "/api/music/position", "/api/prefs", "/api/push")


def _asked_by_itself(request, path):
    """Whether this comes from a page that's open, and not from somebody who's using Nasby."""
    return path in QUIET or (request.method == "GET" and (path in WATCHED or request.headers.get(BY_ITSELF) == "1"))


def _sent(request, reply):
    """What a reply sends of a file, for the activity log: "all" (the file, or a part that begins where the file does), "part" (one from
    further in) or None (nothing that's a line). By the reply, and not by what was asked for: a part can be asked for in many ways, and
    the whole file is the answer to some of them."""
    if reply["status"] == 304:                  # the browser has it, and shows that: a line when it asked for the file, as it always was
        rng = request.headers.get("range") or ""
        return "all" if not rng or rng.startswith("bytes=0-") else None
    at = _re.match(r"bytes (\d+)-(\d+)/", Headers(raw=reply["headers"]).get("content-range", "")) if reply["status"] == 206 else None
    if not at or not int(at[1]):                # (several parts in one reply have no place of their own to go by)
        return "all"
    # The second byte by itself is what the iPhone app asks for to hear whether a file is still as it was (its size and its tag are
    # in the reply): nobody opened the file, and that's no line. Only that byte: any other part of a file is somebody reading it
    return None if int(at[1]) == int(at[2]) == 1 else "part"


def _to_record(request, path, sent="all"):
    """The line in the activity log a request is worth, as a function to run, or None (most requests). `sent`: what its reply sends
    of a file (_sent)."""
    if path.startswith("/api/") and not _asked_by_itself(request, path):
        background.seen()                    # someone is using the page: background work holds off
    if request.method == "GET":
        shared = SHARE_FILE.match(path)
        if sent and (m := FILE_PATH.match(path) or ALBUM_FILE.match(path) or shared):
            return lambda: _record_open(int(m.group(1)), request, sent == "part", bool(shared))
        return None
    if request.method == "POST" and (m := ARCHIVE_FILE.match(path)):
        return lambda: _record_open(int(m.group(1)), request)
    for meth, rx, kind, desc in ACTIVITY:
        if meth == request.method and (mm := rx.match(path)):
            return lambda: activity.log(kind, desc.format(*mm.groups()), request)
    return None


def _record_open(item_id, request, part=False, shared=False):
    """A file was sent: to an account, or to whoever has a share link for it. Once in ten minutes is enough, and a `part` from
    further in only says it when the line isn't there already: the rest of a film that's playing (A_SITTING)."""
    with db.connect() as c:
        row = c.execute("SELECT path FROM items WHERE id=%s", (item_id,)).fetchone()
    if not row:
        return
    if shared:
        activity.log("download", f"Opened {row['path']} through a share link", request, dedupe=A_SITTING if part else 600, who="(share link)")
        return
    # a picture that plays under the mouse asks for the file too, and says so (livePlay in photos.ts): nobody opened it
    activity.log("download", f"{'Played a preview of' if request.query_params.get('preview') else 'Opened'} {row['path']}", request,
                 dedupe=A_SITTING if part else 600)


def _refresh_settings(max_age):
    try:
        with db.connect() as c:
            config.refresh(c, max_age=max_age)
    except Exception:
        pass


class Guard:
    """Every request: who's asking and whether they may, the security headers, and the activity log.
    Plain ASGI, not @app.middleware("http"): that copies each piece of a reply through a queue, which
    slows big files and adds to every thumbnail."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if via := clients.forwarded(scope):           # came through a proxy: whose request is it?
            if clients.stale():
                await run_in_threadpool(clients.refresh)
            scope = clients.real(scope, via)
        request = Request(scope, receive)
        # The path routing uses. (request.url is rebuilt from the Host header, which a client can fake.)
        path = scope.get("path") or "/"
        no, user = await self.check(request, path)
        if no is None and scope["method"] not in SAFE_METHODS and path.startswith("/api/") and not path.startswith(NO_WAKE):
            await run_in_threadpool(tasks.wake)      # something's being changed: the background loops look again now

        async def out(msg):
            if msg["type"] == "http.response.start":
                if user is not None and scope["method"] not in SAFE_METHODS and path.startswith("/api/") and not path.startswith(NO_TOUCH):
                    memo.touched()                   # ...and now it has been changed: the Map's list from before isn't shown again
                h = MutableHeaders(raw=msg["headers"])
                if FILE_PATH.match(path) or SHARE_FILE.match(path) or path == "/api/locked/file" or path.startswith("/office/"):
                    # The preview drawer shows PDFs in a frame on Nasby's own page. Other sites still can't.
                    h.setdefault("X-Frame-Options", "SAMEORIGIN")
                    h.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
                for k, v in SECURITY_HEADERS.items():
                    h.setdefault(k, v)
                if path.startswith("/api/") and (kind := h.get("content-type", "")) and not kind.startswith(("image/", "video/", "audio/")):
                    # An answer is for now. The page somebody goes Back to takes the ones the browser still has, without
                    # asking: "nobody is signed in" from before they signed in, or a list of whoever was before them.
                    # So is what's made when it's asked for: a year's papers for the taxes, a list for the insurance.
                    h.setdefault("Cache-Control", "no-store")
                if user is not None and "no-store" not in h.get("cache-control", ""):
                    # A small picture, say, that the browser may keep for days, or a file, which it asks about each time
                    # but not when somebody goes Back to it or opens a closed tab again: it's kept for the cookie it came
                    # with. Signed out, or signed in as somebody else, the browser asks again, and is told no.
                    h.add_vary_header("Cookie")
                # (a share link's file is sent to nobody who's signed in, and is a line all the same)
                if (user is not None or SHARE_FILE.match(path)) and msg["status"] < 400:
                    note = _to_record(request, path, _sent(request, msg))
                    if note:
                        try:
                            await run_in_threadpool(note)
                        except Exception:
                            pass
            await send(msg)
            if shared and msg["type"] == "http.response.body":
                went[0] += len(msg.get("body") or b"")          # what was handed over, and not what was asked for

        # What a share link's file sends is added up for the link (visits.py), also when whoever fetches it breaks off
        shared, went = no is None and scope["method"] == "GET" and bool(SHARE_FILE.match(path)), [0]
        if user is not None:
            accounts.CURRENT.set(user)
        try:
            await (no or self.app)(scope, receive, out)
        finally:
            if shared and went[0]:
                asyncio.get_running_loop().run_in_executor(None, visits.sent, path.split("/")[2], went[0])

    async def check(self, request, path):
        """(the reply that says no, or None; the signed-in account, or None)"""
        if time.time() - config._refreshed > 10:      # pick up settings saved by the other container
            await run_in_threadpool(_refresh_settings, 10)
        if _cross_site(request):
            return JSONResponse({"detail": "Request blocked: it came from another website"}, status_code=403), None
        if path in OPEN_EXACT or path.startswith(OPEN_PREFIX):
            return None, None
        if not auth.has_password():                   # double-check before treating this as a new install
            await run_in_threadpool(_refresh_settings, 0)
            if not auth.has_password() and path in SETUP_EXACT:
                return None, None
        user = await run_in_threadpool(setup.who, request)
        if user is None:
            if path.startswith("/api/") or auth.TV_COOKIE in request.cookies:          # a TV has no page to be sent to
                msg = "Please sign in" if auth.has_password() else "Create a password first"
                return JSONResponse({"detail": msg, "needs_password": not auth.has_password()}, status_code=401), None
            return RedirectResponse("/login"), None
        on_tv = accounts.on_tv(user)
        if on_tv and not rights.open_to_tvs(request.method, path):         # any address: the pages and the Document editor's too
            return JSONResponse({"detail": accounts.TV_ONLY}, status_code=403), None
        if path.startswith("/api/") and not accounts.allowed(user, request.method, path):
            return JSONResponse({"detail": "Your account can't do that. Ask the owner."}, status_code=403), None
        if (user["role"] != "owner" or on_tv) and path.startswith("/api/items/") and not await run_in_threadpool(accounts.item_open, user, path):
            return JSONResponse({"detail": "not found"}, status_code=404), None
        return None, user


class Count:
    """Adds up the size of every request's and reply's body as it passes (traffic.py), and changes nothing. Outermost, so a
    reply is counted as it leaves, compressed. Plain ASGI as Guard is, and for the same reason. Piece by piece, not at the
    end: a film shows while it plays, and of a download that's cut off only what went is counted. (The server sends files
    in pieces like any reply; it has no way of sending one that would pass by here.)"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # /docedit/: the Document editor's own server, beside this one on the NAS, fetching and saving. Nothing of that
        # goes over the network
        if scope["type"] != "http" or scope["path"].startswith("/docedit/"):
            await self.app(scope, receive, send)
            return
        method, path = scope["method"], scope["path"]
        try:
            why, where = traffic.reason(method, path), await self.whose(scope)
        except Exception as e:                          # no counting is ever worth a request
            log.warning("not counted: %s", e)
            await self.app(scope, receive, send)
            return
        live = path not in QUIET                        # what a page asks by itself: counted, but no part of "now"
        gone = False

        def count(**size):
            try:
                traffic.add(why, where, live=live, **size)
            except Exception as e:
                log.warning("not counted: %s", e)

        async def came():
            nonlocal gone
            msg = await receive()
            if msg["type"] == "http.request":
                count(received=len(msg.get("body", b"")))
            elif msg["type"] == "http.disconnect":
                gone = True                             # what's "sent" after this the server throws away
            return msg

        async def out(msg):
            nonlocal why
            await send(msg)
            if msg["type"] == "http.response.start":
                # The players ask for the file itself, as somebody who saves it does: what's sent says that it's played
                if (why == "download" and b"download=true" not in scope.get("query_string", b"")
                        and Headers(raw=msg.get("headers", [])).get("content-type", "").startswith(("audio/", "video/"))):
                    why = "stream"
            elif msg["type"] == "http.response.body" and not gone and method != "HEAD":
                count(sent=len(msg.get("body", b"")))

        await self.app(scope, came, out)

    async def whose(self, scope):
        """"home" or "outside": by the address of whoever asked, behind a proxy Nasby knows too."""
        known = scope
        if via := clients.forwarded(scope):
            if clients.stale():
                await run_in_threadpool(clients.refresh)
            known = clients.real(scope, via)
        # The door for shared links is there for a tunnel: what comes by it is from outside, also when the tunnel isn't
        # one Nasby knows and so looks like a neighbour
        if known is scope and door.links_only(scope):
            return "outside"
        return traffic.place((known.get("client") or (None,))[0])


app.add_middleware(Guard)
FileResponse.chunk_size = 1 << 20          # big files in 1 MB pieces (Starlette's 64 KB costs a thread hop each)


@app.exception_handler(psycopg.DataError)
async def zero_byte(request: Request, e: psycopg.DataError) -> JSONResponse:
    """A zero byte (NUL) in what was sent, in a name or a search, say: no text in the database can hold one. psycopg refuses it
    in a text, the database in JSON, and here that's said in words, whatever was asked for. Anything else the database finds
    wrong with a value is still a server error."""
    if not isinstance(e, psycopg.errors.UntranslatableCharacter) and (e.sqlstate or "NUL (0x00)" not in str(e)):
        raise e
    # should it ever have come from somewhere else (a file, a model's answer), this is what's left to find that by
    log.warning("%s %s: %s", request.method, getattr(request.scope.get("route"), "path", ""), str(e).split("\n")[0])
    return JSONResponse({"detail": "There's a character in it that no text can hold (NUL)"}, status_code=400)


# What routes (and FastAPI itself) say of a file that isn't there. A file that's hidden from whoever asks is "not found".
NO_SUCH = {"not found", "no such file", "no such document"}


@app.exception_handler(AnyHTTPException)
async def refused(request: Request, e: AnyHTTPException) -> Response:
    """As ever, but that "not found" is always the same, to the letter. Some routes write it another way for a file that there
    is than for a number that's nobody's, and that alone would say that something is hidden."""
    if e.status_code == 404 and str(e.detail).lower() in NO_SUCH:
        e = HTTPException(404, "not found")
    return await http_exception_handler(request, e)


@app.get("/api/health")
def liveness():
    return {"ok": True, "version": __version__}


# For the sign-in page and the app: not to be kept. A browser that keeps a page shows it again just as it was when somebody
# goes Back, after signing out too: with the password still in it, or the pictures of whoever was signed in. (Safari keeps
# it all the same over plain http: signed-out.ts in the web app sees to that.)
NOT_KEPT = {"Cache-Control": "no-store"}


@app.get("/login")
def login_page():
    return HTMLResponse(delivery.page(STATIC / "login.html"), headers=NOT_KEPT)


@app.get("/sw.js")
def service_worker():
    """Offline mode's service worker (static/sw.js), served from the top so it covers every page."""
    return FileResponse(STATIC / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/")
def index():
    return HTMLResponse(delivery.page(STATIC / "index.html"), headers=NOT_KEPT)


# Outermost: compress text replies and set how long the browser keeps static files (delivery.py)
app.add_middleware(delivery.Compress)
# In front of that too: what came in by the door for shared links gets those, and nothing else (door.py)
app.add_middleware(door.Door)
# And outermost of all, what counts the bytes that come and go
app.add_middleware(Count)
