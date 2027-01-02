"""The door for shared links: a second port that opens shared links and upload pages, and nothing else.

A tunnel (the Remote access add-on's Cloudflare or Pangolin) is pointed at web:8090. So anyone can open what they were sent
a link to, and nobody out there can reach the sign-in page, a file or a setting: for them Nasby isn't there. It goes by the
port a connection came in on, which the socket says itself. A header can be made up, and a container's address changes.

The port isn't published on the NAS (docker-compose.yml): only the containers beside this one reach it."""
import hmac
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import db

LINKS_PORT = 8090
router = APIRouter()

# Whole addresses, one for each page behind a link, never "starts with": that would let through what's added under it later
_ID, _TOKEN, _SEND = r"[0-9]{1,18}", r"[A-Za-z0-9_-]{16,80}", r"[A-Za-z0-9_-]{24}"       # _SEND: a file in pieces
OPENS = {
    "GET": re.compile(rf"/s/{_TOKEN}(?:/[ft]/{_ID})?|/s/check/{_TOKEN}|/u/{_TOKEN}|/static/drop\.js"),       # drop.js: the upload page's own
    "PUT": re.compile(rf"/u/{_TOKEN}/file|/u/{_TOKEN}/pieces/{_SEND}/{_ID}"),
    "POST": re.compile(rf"/u/{_TOKEN}/pieces"),
    "DELETE": re.compile(rf"/u/{_TOKEN}/pieces/{_SEND}"),
}
SHUT = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>Nothing here</title></head><body style="font:16px/1.5 system-ui,sans-serif;margin:15vh auto;max-width:420px;padding:0 20px">
<h1 style="font-size:22px">Nothing here</h1><p>Check that you have the whole link you were sent.</p></body></html>"""


def links_only(scope: Scope) -> bool:
    """Whether this came in by the door."""
    return (scope.get("server") or (None, None))[1] == LINKS_PORT


def may(method: str, path: str) -> bool:
    return bool((rx := OPENS.get(method)) and rx.fullmatch(path))


class Door:
    """In front of everything else, also of the Guard: that lets WebSockets by, and the Document editor has one."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or not links_only(scope):
            await self.app(scope, receive, send)
        elif scope["type"] == "http" and may(scope["method"], scope["path"]):
            await self.app(scope, receive, send)
        elif scope["type"] == "http":
            await HTMLResponse(SHUT, 404, {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"})(scope, receive, send)
        elif scope["type"] == "websocket":
            await receive()                          # it asks to connect first
            await send({"type": "websocket.close", "code": 1008})


@router.get("/s/check/{code}")
def check(code: str, request: Request):
    """What Nasby asks itself through the public address (public.py), to see whether one gets here and what else would open.
    It answers to the code it has just made up and to nothing else, so it tells nobody that this is a Nasby."""
    with db.connect() as c:
        want = db.get_state(c, "share_check") or ""
    if not want or not hmac.compare_digest(want.encode(), code.encode()):
        raise HTTPException(404)
    return JSONResponse({"code": code, "links_only": links_only(request.scope)}, headers={"Cache-Control": "no-store"})
