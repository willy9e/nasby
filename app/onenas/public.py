"""Which address shared links get, and whether it works from outside.

A link somebody is sent opens only when they can reach its address. The one the owner opens OneNAS at is often
Tailscale's or the home network's, which nobody else can open: so links have an address of their own when there is one,
the typed one or one a way in from outside has (the Remote access add-on). Alerts, phones and the calendar keep theirs."""
import ipaddress
import json
import secrets
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests
from fastapi import APIRouter, HTTPException, Request

from . import accounts, addons, config, db, shares

router = APIRouter()

_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")        # also what a phone company puts its own customers behind
_HOME = (".ts.net", ".local", ".lan", ".home.arpa")
KEPT = 8                                                  # results of the test, one an address

# What each result of the test means for whoever set the address up, and what to do about it
SAID = {
    "links": "It works, and opens only shared links.",
    "all": "It works, but it opens all of OneNAS, with its sign-in page. To open only shared links, point the tunnel at http://web:8090 instead of http://web:8080.",
    "signin": "A sign-in page is in the way. Turn that sign-in off for this address, so whoever has a link can open it.",
    "other": "Something else answers there, not OneNAS. Check that the tunnel points at http://web:8090.",
    "away": "It can't be reached. A new address can take a few minutes. After that, check how it's spelled and that the tunnel is on.",
}
# Cloudflare lets only browsers by, then: OneNAS can't see what's behind it, and somebody with a link may well get there
CHALLENGE = "Cloudflare checks visitors there before it lets them in (\"Just a moment…\"), so OneNAS can't test it. Open a shared link on a phone that's not on your Wi-Fi to see that it works."


def reach(url: str) -> str:
    """"private": only your own network (or your Tailscale) can open it. "public": anyone can."""
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "private" if "." not in host or host.endswith(_HOME) else "public"
    near = ip.is_private or ip.is_loopback or ip.is_link_local or (ip.version == 4 and ip in _TAILSCALE)
    return "private" if near else "public"


def address(conn) -> dict[str, str]:
    """The public address links get, and where it's from. It reads what's saved and asks nobody: it runs every time
    links are listed."""
    if config.SHARE_URL:
        return {"url": config.SHARE_URL, "by": "typed"}
    for found in addons.call_all("share_address", conn):
        if found:
            return found
    return {"url": "", "by": ""}


def base(request: Request) -> str:
    """What a shared link or an upload link starts with."""
    with db.connect() as c:
        return address(c)["url"] or shares._base(request)


def _kept(conn) -> dict[str, Any]:
    try:
        v = json.loads(db.get_state(conn, "share_checks") or "{}")
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


def last(conn, url: str) -> dict[str, str] | None:
    """What the latest test of this address found."""
    return _kept(conn).get(url)


def keep(conn, url: str, state: str, said: str = "") -> dict[str, str]:
    result = {"state": state, "said": said or SAID[state], "at": datetime.now(timezone.utc).isoformat()}
    all_of = {**_kept(conn), url: result}
    newest = sorted(all_of, key=lambda u: all_of[u]["at"], reverse=True)[:KEPT]
    db.set_state(conn, "share_checks", json.dumps({u: all_of[u] for u in newest}))
    return result


def _asked(url: str, code: str) -> tuple[str, str]:
    """(what was found, what to say of it when that isn't the usual)"""
    try:
        # Not followed: a redirect is how a sign-in in front of the address shows itself
        with requests.get(f"{url}/s/check/{code}", timeout=10, allow_redirects=False, stream=True) as r:
            body = r.raw.read(4096, decode_content=True)
            status, kind, held = r.status_code, r.headers.get("content-type", ""), r.headers.get("cf-mitigated") == "challenge"
    except (requests.RequestException, OSError, ValueError):
        return "away", ""
    except Exception as e:                                     # urllib3's own, from reading the body
        if type(e).__module__.startswith("urllib3"):
            return "away", ""
        raise
    if held:
        return "signin", CHALLENGE
    if status == 200:
        try:
            d = json.loads(body)
        except ValueError:
            d = None
        if isinstance(d, dict) and d.get("code") == code:
            return "links" if d.get("links_only") is True else "all", ""
    if 300 <= status < 400 or status in (401, 403) or (status == 200 and "text/html" in kind):
        return "signin", ""
    # 502, 530: Cloudflare or Pangolin itself, saying there's nothing behind it just now
    return ("away" if status >= 500 else "other"), ""


def check(conn, url: str) -> dict[str, str]:
    """Ask for a code just made up, through the address, the way somebody with a link would get there."""
    code = secrets.token_urlsafe(16)
    db.set_state(conn, "share_check", code)          # the web server reads it from there (door.py), maybe in another process
    try:
        state, said = _asked(url, code)
    finally:
        db.set_state(conn, "share_check", "")
    return keep(conn, url, state, said)


@router.get("/api/shares/address")
def shown(request: Request):
    """For the Share box: who will be able to open a link."""
    with db.connect() as c:
        at = address(c)
        found = last(c, at["url"]) if at["url"] and accounts.runs_it() else None
    return {**at, "reach": reach(at["url"] or shares._base(request)), "can_set": accounts.runs_it(), "check": found}


@router.post("/api/shares/address/check")
def check_now():
    with db.connect() as c:
        url = address(c)["url"]
        if not url:
            raise HTTPException(409, "There's no public address to test yet. Set one up in Remote access, or type yours in Settings → Sharing.")
        return check(c, url)
