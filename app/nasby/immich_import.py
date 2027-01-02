"""Import from Immich: somebody's library there becomes photos on this NAS, in Nasby.

One of Immich's keys is one person, and their library goes to one account here. First it can be counted, which changes nothing:
what's there, how much of it is on the NAS already, and what won't come. Then it's copied: each photo with its moving half and its edit, checked
against Immich's checksum, under a hidden name until all of it is there. It gets its names the way a phone's photo does (photo_backup._place), which
also carries on what a power cut stops. It can stop at any moment; the next time only what isn't here yet is asked for.

What Immich knows of a photo is laid once, when it first comes: what somebody changes here afterwards stays. Favorites, the archive and albums at
once; the date, the place, stars, tags and what was written about it once Nasby has read the file (lay_known), and who is in it once Nasby has
looked for faces (lay_names).

Immich is only ever read (Immich._ask lets nothing else through), and its key goes nowhere but to the address it was given for.
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import errno
import hashlib
import json
import logging
import os
import posixpath
import re
import secrets
import shutil
import socket
import threading
import time
import weakref
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from typing import Any

import psycopg
import requests
import requests.adapters
import urllib3
from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, albums, config, db, extract, faces, files, formats, importer, locked, memo, organize, photo_backup, photo_details, scanner, sensitive, storage, targets, tasks
from .albums import me
from .connectors.immich import valid_id
from .routes.common import MEDIA, _all_files, _camera_sql

log = logging.getLogger("nasby.immich_import")
router = APIRouter()

STATUS = "immich_import"                    # the key in `state` for how it's going
FOLDER = "Photos/Imported/Immich"
STATE_DIR = os.environ.get("STATE_DIR", "/state")
KEPT = "immich-import.json"
PAGE = 500                                  # assets asked for at once
TRIES, PAUSE = 3, 2.0                       # how often something is asked when Immich doesn't answer, and the seconds between, more each time
WAIT = (10, 60)                             # seconds: to reach Immich, and without a single byte from it
LONGEST = 300                               # seconds for a whole answer that isn't a file
HEADERS = 120                               # seconds until an answer has begun
BIGGEST = 32 << 20                          # bytes of an answer that isn't a file. A page of the list has some two
PATIENCE = 600                              # seconds that an import which goes on by itself waits for Immich and the drive: the whole NAS can have been restarted
DULL = 3                                    # pages with nothing new in them, one after the other: the list goes round in a circle
SPARE = 1 << 30                             # what stays free on the disk
SHOWN = 50                                  # problems that are listed
SLOW = (120, 64 << 10)                      # in so many seconds at least so many bytes of a file have to come
IN_A_ROW = 10                               # so many that Immich can't give, one after the other: it's not about those photos
DEVICE = photo_backup.IMPORT               # in photo_sends, where a phone's photos have the phone's name
# What a key has to be allowed, and what's missing without it. The first three: nothing at all can come
NEEDS = {"user.read": "to know whose key it is", "asset.read": "to see the photos", "asset.download": "to copy them",
         "album.read": "for the albums", "person.read": "for the people", "face.read": "for the people's faces", "tag.read": "to count the tags"}
MUST = ("user.read", "asset.read", "asset.download")
# Immich's own folders, side by side in its storage. Its photos are in the first two
OWN = ("upload", "library", "thumbs", "encoded-video", "profile", "backups")
UPLOADED = re.compile(r"(?:^|/)upload/[0-9a-f-]{36}/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f-]{36}[^/]*$", re.I)
FULL = "The NAS is full. What came stays. Go on once there's room"
BAD_KEY = "The API key has a character in it that can't be in a key. Copy it again, all of it"


class Halt(Exception):
    """The import stops here, and can go on later. `reason`: you, restart, away (Immich), refused (the key), full, drive, folder, account, immich."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason, self.message = reason, message


class Away(Halt):
    """Immich doesn't answer."""


class Odd(Exception):
    """This one thing couldn't be had from Immich. The rest goes on."""

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class Denied(Odd):
    """The key isn't allowed that. `may`: the permission it lacks, "" when Immich doesn't say."""

    def __init__(self, may: str = "") -> None:
        super().__init__(f"The key isn't allowed {may or 'that'}", 403)
        self.may = may


def _text(v: Any, most: int = 400) -> str:
    """What Immich calls something, as the database and a page can take it."""
    return str(v or "").encode("utf-8", "replace").decode().replace("\0", "")[:most]


def _dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _dicts(v: Any) -> list[dict[str, Any]]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


ODD = (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError, psycopg.DataError)     # what an answer leads to that isn't as Immich gives them


# ---------------------------------------------------------------- asking Immich
class _Line(urllib3.connection.HTTPConnection):
    """A connection that can be cut from outside, while somebody waits for an answer on it."""
    lines: weakref.WeakSet[Any]

    def connect(self) -> None:
        self.lines.add(self)
        super().connect()


class _SafeLine(urllib3.connection.HTTPSConnection):
    lines: weakref.WeakSet[Any]

    def connect(self) -> None:
        self.lines.add(self)
        super().connect()


class _Lines(requests.adapters.HTTPAdapter):
    def __init__(self) -> None:
        self.lines: weakref.WeakSet[Any] = weakref.WeakSet()
        super().__init__()

    def get_connection_with_tls_context(self, *a: Any, **k: Any) -> Any:
        pool = super().get_connection_with_tls_context(*a, **k)
        if "lines" not in vars(pool.ConnectionCls):
            base = _SafeLine if pool.scheme == "https" else _Line
            pool.ConnectionCls = type(base.__name__, (base,), {"lines": self.lines})
        return pool

    def cut(self) -> None:
        for line in list(self.lines):
            sock = getattr(line, "sock", None)
            if sock is not None:
                with contextlib.suppress(OSError, ValueError):
                    socket.socket.shutdown(sock, socket.SHUT_RDWR)      # whoever reads from it hears that at once. (Not the one of TLS: that isn't for two at a time)


class Immich:
    """One of Immich's servers, read with one key. None of what it says in words is passed on: it could say anything."""

    def __init__(self, url: str, key: str, stopped: Callable[[], bool] = lambda: False) -> None:
        self.url, self._key, self._stopped = url, key, stopped
        self._s, self._lines = requests.Session(), _Lines()
        for scheme in ("http://", "https://"):
            self._s.mount(scheme, self._lines)
        self.old = False                    # one that doesn't know "visibility"
        self._until: float | None = None    # when what it's waiting for now has to have come
        self._over = threading.Event()

    def __enter__(self) -> Immich:
        threading.Thread(target=self._watch, name="immich-watch", daemon=True).start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._over.set()
        self._s.close()

    def _watch(self) -> None:
        """Somebody presses Stop while Immich says nothing, or it sends a byte now and then and never gets anywhere: the line is cut."""
        while not self._over.wait(0.2):
            until = self._until
            if until is not None and (self._stopped() or time.monotonic() > until):
                with contextlib.suppress(RuntimeError):         # (a new one was being opened at that very moment: the next time round)
                    self._lines.cut()

    def __repr__(self) -> str:
        return f"Immich({self.url})"

    @property
    def away(self) -> Halt:
        return Away("away", f"Immich doesn't answer at {self.url}. What came stays. Go on once it's back")

    def stop(self) -> None:
        if self._stopped():
            raise Halt("you", "Stopped. What came stays")

    def rest(self, n: int) -> None:
        end = time.monotonic() + PAUSE * n
        while time.monotonic() < end:
            self.stop()
            time.sleep(min(0.2, PAUSE))

    def _ask(self, method: str, path: str, json_: Any = None, **more: Any) -> requests.Response:
        """The one place where anything is sent there. Nothing that could change something: only GET, and searches, which are a POST."""
        if method != "GET" and not (method == "POST" and re.fullmatch(r"/api/search/[a-z]+", path)):
            raise AssertionError(f"Immich is only read, and {method} {path} isn't reading")
        self.stop()
        self._until = time.monotonic() + HEADERS
        try:
            r = self._s.request(method, self.url + path, json=json_, timeout=WAIT, allow_redirects=False, stream=True,
                                headers={"x-api-key": self._key, "Accept-Encoding": "identity", **more.pop("headers", {})}, **more)
        except (UnicodeError, requests.exceptions.InvalidHeader):           # its words have the key in them
            raise Halt("refused", BAD_KEY) from None
        except (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema):
            raise Halt("away", "That isn't an address Nasby can use. It should look like http://192.168.1.20:2283") from None
        finally:
            self._until = None
        try:
            if 300 <= r.status_code < 400:
                raise Halt("away", f"{self.url} sends Nasby on to another address. The key only goes to the one you gave: enter the address where Immich itself answers")
            if r.status_code == 401:
                raise Halt("refused", "Immich refused the key. It may have been deleted there: make a new one and enter it")
            if r.status_code == 403:
                self._until = time.monotonic() + WAIT[1]
                try:
                    words = r.raw.read(4000, decode_content=True).decode("utf-8", "replace")
                except (urllib3.exceptions.HTTPError, OSError):
                    words = ""
                finally:
                    self._until = None
                m = re.search(r"permissions?: *([a-zA-Z.]{3,40})", words)
                raise Denied(m[1] if m and m[1] in NEEDS else "")
            if r.status_code >= 400:
                raise Odd("Immich doesn't have it any more" if r.status_code in (400, 404) else f"Immich had an error with it ({r.status_code})", r.status_code)
        except BaseException:
            r.close()
            raise
        return r

    def _comes(self, r: requests.Response) -> Iterator[bytes]:
        """What an answer has in it, as it comes: so that Stop is heard, and one that only trickles isn't waited for for ever."""
        since, n = time.monotonic(), 0
        self._until = since + 2 * SLOW[0]
        try:
            while chunk := r.raw.read1(1 << 18, decode_content=True):
                self.stop()
                n += len(chunk)
                if time.monotonic() - since > SLOW[0]:
                    if n < SLOW[1]:
                        raise requests.Timeout()
                    since, n = time.monotonic(), 0
                    self._until = since + 2 * SLOW[0]
                yield chunk
        except (urllib3.exceptions.HTTPError, OSError) as e:
            if isinstance(e, requests.RequestException):
                raise
            raise requests.ConnectionError() from None
        finally:
            self._until = None

    def tried(self, go: Callable[[], Any]) -> Any:
        """Asks again when the line breaks or Immich has an error, a few times. Then: it's away, or can't do this one."""
        for n in range(1, TRIES + 1):
            try:
                return go()
            except requests.RequestException as e:
                self.stop()                     # (that's what cut it)
                log.info("Immich: %s", type(e).__name__)
                if n == TRIES:
                    raise self.away from None
            except Odd as e:
                if e.code < 500 and e.code != 429 or n == TRIES:
                    raise
            self.rest(n)

    def read(self, method: str, path: str, json_: Any = None, params: dict[str, Any] | None = None) -> Any:
        def go() -> Any:
            end = time.monotonic() + LONGEST
            with self._ask(method, path, json_, params=params) as r:
                out = bytearray()
                for chunk in self._comes(r):
                    out += chunk
                    if len(out) > BIGGEST:
                        raise Odd("Immich's answer about it is far too big", 520)
                    if time.monotonic() > end:
                        raise requests.Timeout()
            try:
                return json.loads(out)
            except (ValueError, RecursionError):
                raise Odd("What came as an answer about it isn't one of Immich's", 520) from None
        return self.tried(go)

    def get(self, path: str, **params: Any) -> Any:
        return self.read("GET", path, params=params or None)

    def fetch(self, asset: str, to: str, edited: bool | None = None) -> bool:
        """Copies a file there. Whether Immich said how long it is: that much came then, to the byte."""
        def go() -> bool:
            with self._ask("GET", f"/api/assets/{asset}/original", params=None if edited is None else {"edited": str(edited).lower()}) as r, open(to, "wb") as f:
                said = r.headers.get("Content-Length", "")
                n, looked = 0, 0
                for chunk in self._comes(r):
                    f.write(chunk)
                    n += len(chunk)
                    if n - looked > 64 << 20:
                        looked = n
                        if shutil.disk_usage(os.path.dirname(to)).free < SPARE:
                            raise Halt("full", FULL)
                sized = said.isdigit() and not r.headers.get("Content-Encoding")
                if sized and n != int(said):
                    raise requests.ConnectionError()
                f.flush()
                os.fsync(f.fileno())
                return sized
        try:
            return self.tried(go)
        except Away:
            self.get("/api/users/me")           # it's there: then it's this file
            raise Odd("It broke off each time it was fetched", 599) from None

    def pages(self, ask: dict[str, Any]) -> Iterator[list[dict[str, Any]]]:
        """Everything a search finds, a page at a time. Immich 4 says where the next one begins, those before by its number."""
        more: dict[str, Any] = {}
        also: dict[str, Any] = {}
        been: set[str] = set()
        ids: set[int] = set()
        dull = 0
        while True:
            try:
                out = self.read("POST", "/api/search/metadata", {**ask, **more, "size": PAGE})
            except Odd as e:
                if e.code != 400 or "cursor" not in more or "page" not in also:       # one that gives a cursor, and doesn't take it beside the rest
                    raise
                more, also = {"page": also["page"]}, {}
                continue
            its = out.get("assets") if isinstance(out, dict) else None
            if not isinstance(its, dict) or not isinstance(its.get("items"), list):
                raise Halt("away", f"What answers at {self.url} isn't Immich, or one that Nasby doesn't know")
            page = [a for a in its["items"] if isinstance(a, dict) and isinstance(a.get("id"), str) and valid_id(a["id"])]
            new = {hash(a["id"]) for a in page} - ids
            ids |= new
            dull = 0 if new else dull + 1
            yield page
            also = {"page": int(its["nextPage"])} if str(its.get("nextPage") or "").isdigit() else {}
            more = {"cursor": its["nextCursor"]} if its.get("nextCursor") else also
            if not more:
                return
            if (at := json.dumps(more)) in been or dull >= DULL:
                raise Halt("immich", "Immich gives the same photos again and again, so the list of them can't be read to its end")
            been.add(at)

    def listed(self, more: dict[str, Any], of: tuple[str, ...]) -> Iterator[tuple[str, list[dict[str, Any]]]]:
        """A search in each of these parts of the library ("timeline", "archive", "hidden", "locked"): without one named, Immich only
        looks in the timeline. One from before there were any is asked for all of it at once."""
        for v in of if not self.old else ():
            try:
                for page in self.pages({**more, "visibility": v}):
                    yield v, page
            except Odd as e:
                if v == "locked":
                    yield v, []                     # not for a key: nobody can say how many there are
                elif e.code == 400 and v == of[0]:
                    self.old = True
                    break
                else:
                    raise
            except Halt as e:
                if v != "locked" or e.reason != "refused":      # (it says 401 for those, and has just taken this key)
                    raise
                yield v, []
        if self.old:
            try:
                for page in self.pages({**more, "withArchived": True}):
                    yield "", page
            except Odd as e:
                if e.code != 400:
                    raise
                for page in self.pages({}):
                    yield "", page


def _hello(im: Immich) -> tuple[str, dict[str, str]]:
    """Whose key it is, and what it isn't allowed (NEEDS)."""
    try:
        may = _dict(im.get("/api/api-keys/me")).get("permissions")
    except Odd:                             # one that doesn't know that, or where keys can do everything
        may = None
    missing = {} if not isinstance(may, list) or "all" in may else {p: why for p, why in NEEDS.items() if p not in may}
    try:
        who = im.get("/api/users/me")
    except Denied:
        raise Halt("refused", _lacks({"user.read": NEEDS["user.read"], **missing})) from None
    except Odd:
        raise Halt("away", f"What answers at {im.url} isn't Immich, or one that's too old for this (before 1.106)") from None
    if not isinstance(who, dict) or not valid_id(str(who.get("id") or "")):
        raise Halt("away", f"What answers at {im.url} isn't Immich")
    return who["id"], missing


def _lacks(missing: dict[str, str]) -> str:
    must = [p for p in NEEDS if p in missing and p in MUST]
    return f"The key isn't allowed enough. In Immich, under Account settings → API keys, give it: {', '.join(must)}"


# ---------------------------------------------------------------- what's there, as rows
def _sum(v: Any) -> str | None:
    """Immich's checksum, as SHA-1 is usually written."""
    try:
        raw = base64.b64decode(str(v or ""), validate=True)
    except (ValueError, binascii.Error):
        return None
    return raw.hex() if len(raw) == 20 else None


def _tails(path: Any) -> list[str]:
    """What the path of a file in Immich's own storage ends with. Above that it's called otherwise in its container than on the NAS."""
    parts = [p for p in str(path or "").replace("\\", "/").split("/") if p]
    # (each with its first folder, which is the person's: their name, or a number)
    return ["/".join(parts[n + 1:]) for n, p in enumerate(parts) if p in OWN[:2] and len(parts) > n + 2]


def _number(v: Any) -> float | None:
    """A number that can be one of bytes, pixels or degrees."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and -1e15 < v < 1e15 else None


def _row(a: dict[str, Any], part: str, mine: str) -> dict[str, Any] | None:
    """One asset as a row of immich_assets. None for somebody else's: a partner's, or one in an album they shared."""
    if a.get("ownerId") != mine:
        return None
    x = _dict(a.get("exifInfo"))
    why = ("locked" if part == "locked" or a.get("visibility") == "locked" else "missing" if a.get("isOffline") is True
           else "trash" if a.get("isTrashed") is True else None)
    hidden = part == "hidden" or a.get("visibility") == "hidden" or a.get("isVisible") is False
    clip, size = a.get("livePhotoVideoId"), _number(x.get("fileSizeInByte"))
    return {"asset": a["id"].lower(), "kind": "clip" if hidden else "video" if a.get("type") == "VIDEO" else "photo",
            "state": "out" if why else "new", "why": why, "name": _text(a.get("originalFileName")),
            "size": int(size) if size and size > 0 else None, "sha1": _sum(a.get("checksum")), "library": bool(a.get("libraryId")),
            "clip": clip.lower() if isinstance(clip, str) and valid_id(clip) else None, "edited": a.get("isEdited") is True,
            "lies": [] if a.get("libraryId") else _tails(_text(a.get("originalPath"), 4000))}


KEYS = ("asset", "kind", "state", "why", "name", "size", "sha1", "library", "clip", "edited", "lies")
HALF = ("came", "part")                     # it's here, and not all of it was seen to: it was cut off right after it came, or part of it is missing
DONE = ("done", "there", *HALF)             # what was here once: it isn't brought again


def _list(c, im: Immich, who: str, mine: str, turn: str, say: Callable[[int], None]) -> dict[str, int]:
    """Goes through the library and writes it down, a page at a time. What it has of each kind."""
    n = dict.fromkeys(("photos", "videos", "archived", "favorites", "dates", "places", "stars", "descriptions", "edits", "stacks", "others", "blind"), 0)
    everything = {"withExif": True, "withDeleted": True, "withStacked": True, "order": "asc"}
    seen = 0
    for part, page in im.listed(everything, ("timeline", "archive", "hidden", "locked")):
        if part == "locked" and not page:
            n["blind"] = 1
        rows = {r["asset"]: (r, a) for a in page if (r := _row(a, part, mine))}
        n["others"] += len(page) - len(rows)
        if rows:
            vals = [[r[k] if k != "lies" else json.dumps(r[k]) for r, _ in rows.values()] for k in KEYS]
            new = c.execute("""
                INSERT INTO immich_assets AS t (who, round, asset, kind, state, why, name, size, sha1, library, clip, edited, lies)
                SELECT %s, %s, n.asset, n.kind, n.state, n.why, n.name, n.size, n.sha1, n.library, n.clip, n.edited, ARRAY(SELECT jsonb_array_elements_text(n.lies::jsonb))
                FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::bigint[], %s::text[], %s::boolean[], %s::text[], %s::boolean[], %s::text[])
                     AS n(asset, kind, state, why, name, size, sha1, library, clip, edited, lies)
                ON CONFLICT (who, asset) DO UPDATE SET round = excluded.round, kind = excluded.kind, size = excluded.size, sha1 = excluded.sha1,
                    library = excluded.library, clip = excluded.clip, edited = excluded.edited, lies = excluded.lies, at = now(),
                    state = CASE WHEN t.state IN ('done', 'there', 'part', 'came') OR t.state = 'failed' AND excluded.state = 'new' THEN t.state ELSE excluded.state END,
                    why = CASE WHEN t.state IN ('done', 'there', 'part', 'came') THEN t.why ELSE excluded.why END,
                    name = CASE WHEN t.state IN ('done', 'there') THEN NULL ELSE excluded.name END
                WHERE t.round <> excluded.round RETURNING t.asset""", (who, turn, *vals)).fetchall()
            for r, a in (rows[x["asset"]] for x in new):            # each once, also when it comes up twice
                if r["kind"] == "clip" or r["state"] == "out":
                    continue
                x = _dict(a.get("exifInfo"))
                n["videos" if r["kind"] == "video" else "photos"] += 1
                n["archived"] += a.get("isArchived") is True or a.get("visibility") == "archive"
                n["favorites"] += a.get("isFavorite") is True
                n["dates"] += bool(x.get("dateTimeOriginal"))
                n["places"] += bool(x.get("latitude") or x.get("longitude"))
                n["stars"] += bool(_number(x.get("rating")) or 0)
                n["descriptions"] += bool(str(x.get("description") or "").strip())
                n["edits"] += r["edited"]
                n["stacks"] += isinstance(s := a.get("stack"), dict) and str(s.get("primaryAssetId") or "").lower() == r["asset"]
        seen += len(rows)
        say(seen)
    # The moving half of a Live Photo is one wherever it was listed. One that Immich didn't list is asked for by its number
    c.execute("""UPDATE immich_assets v SET kind = 'clip' FROM immich_assets p WHERE p.who = %s AND p.round = %s AND v.who = p.who AND v.asset = p.clip
                 AND v.kind <> 'clip' AND p.kind = 'photo'""", (who, turn))
    for r in c.execute("""SELECT p.clip FROM immich_assets p WHERE p.who = %s AND p.round = %s AND p.clip IS NOT NULL AND p.state NOT IN ('out', 'done', 'there')
                          AND NOT EXISTS (SELECT 1 FROM immich_assets v WHERE v.who = p.who AND v.asset = p.clip AND v.round = p.round)""", (who, turn)).fetchall():
        with contextlib.suppress(Odd):              # said when its photo's turn comes
            a = im.get(f"/api/assets/{r['clip']}")
            if isinstance(a, dict) and (v := _row({**a, "id": r["clip"]}, "hidden", mine)):
                c.execute("""INSERT INTO immich_assets (who, round, asset, kind, state, why, name, size, sha1, library, lies) VALUES (%s, %s, %s, 'clip', %s, %s, %s, %s, %s, %s, %s)
                             ON CONFLICT (who, asset) DO UPDATE SET round = excluded.round, size = excluded.size, sha1 = excluded.sha1, name = excluded.name, kind = 'clip'""",
                          (who, turn, *(v[k] for k in ("asset", "state", "why", "name", "size", "sha1", "library", "lies"))))
    c.execute("ANALYZE immich_assets")              # it has just got all its rows: the questions that follow would be answered as for an empty one
    return n


# ---------------------------------------------------------------- is it on the NAS already?
def _sums(path: str) -> tuple[str, str]:
    """SHA-1 and SHA-256 of a file."""
    one, other = hashlib.sha1(usedforsecurity=False), hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            one.update(chunk)
            other.update(chunk)
    return one.hexdigest(), other.hexdigest()


# Files on the NAS whose path ends as that of one of Immich's own does
LIES = r"""FROM immich_assets a CROSS JOIN LATERAL unnest(a.lies) AS t(tail)
           JOIN items i ON i.name = regexp_replace(t.tail, '^.*/', '') AND (i.path = {tail} OR right(i.path, length({tail}) + 1) = '/' || {tail})"""


def _undated(folder: str) -> str:
    """The folder that the ones by year, month and day are in."""
    parts = folder.split("/") if folder else []
    while parts and DATED.fullmatch(parts[-1]):
        parts.pop()
    return "/".join(parts)


DATED = re.compile(r"(?:18|19|20)\d\d(?:-\d\d){0,2}|\d\d(?:-\d\d)?")


class Here:
    """What's on the NAS, for the account that asks. Somebody else's private photos aren't told of, nor what's locked: of those it gets
    a copy of its own. And what lies in Immich's own storage doesn't count, as it goes when Immich does."""

    def __init__(self, c, who: str, turn: str, usual: str, mine: Iterable[str]) -> None:
        """`usual`: the import's usual folder, which nobody but Nasby makes. `mine`: what the person said is theirs, of the folders that are in doubt."""
        self.c = c
        self.shut = [*locked.folders(c), *scanner.locked_roads(c)]
        self.own: list[str] = []
        for r in self._lying(rf"""
                SELECT DISTINCT left(i.path, length(i.path) - length(t.tail)) AS top, split_part(t.tail, '/', 1) AS label
                {LIES.format(tail="t.tail")} WHERE a.who = %s AND a.round = %s""", [who, turn]):
            top = r["top"].strip("/")
            if posixpath.basename(top).lower() in OWN[:2]:
                self.own += [posixpath.join(posixpath.dirname(top), x) for x in OWN]
            else:                           # only that person's folder in it: what it lies in can be anything, also all of Photos
                self.own.append(posixpath.join(top, r["label"]))
        self.own = sorted(set(self.own))
        # That person's folder can have another name here ("anns:/data/library/ann"). Then nothing tells it from a folder of their own with
        # the same in it, as that's how many people, and Nasby too, lay photos out. doubt() says what can be told all the same
        self.maybe: dict[int, set[str]] = {}
        for r in self._lying(rf"""
                SELECT DISTINCT i.id, regexp_replace(t.tail, '^[^/]+/', '') AS tail {LIES.format(tail="regexp_replace(t.tail, '^[^/]+/', '')")} AND i.size = a.size
                WHERE a.who = %s AND a.round = %s""", [who, turn]):
            self.maybe.setdefault(r["id"], set()).add(r["tail"])
        self.named: dict[str, list[str]] = {}               # what lies in a folder called library or upload
        for r in self._lying(rf"""
                SELECT DISTINCT i.path, regexp_replace(t.tail, '^[^/]+/', '') AS tail {LIES.format(tail="t.tail")} AND i.size = a.size
                WHERE a.who = %s AND a.round = %s AND lower(left(i.path, length(i.path) - length(t.tail))) ~ '(^|/)(library|upload)/$'""", [who, turn]) if self.maybe else []:
            self.named.setdefault(r["tail"], []).append(r["path"])
        self.brought = {r["item_id"] for r in c.execute("SELECT item_id FROM immich_assets WHERE brought AND item_id = ANY(%s)", (list(self.maybe),))}
        self.ours = {usual, *(r["folder"] for r in c.execute("SELECT folder FROM photo_backup_folders UNION SELECT folder FROM immich_folders WHERE what = 'brought'"))}
        self.usual, self.mine = usual, set(mine)
        self._told: dict[int, tuple[str, str]] = {}

    def doubt(self, row: dict[str, Any]) -> tuple[str, str]:
        """Is this file the person's own, or the very one that Immich has? "own", "immich", or "unsure" with the folder that it depends on."""
        if row["id"] not in self._told:
            self._told[row["id"]] = self._doubt(row)
        return self._told[row["id"]]

    def _doubt(self, row: dict[str, Any]) -> tuple[str, str]:
        path, out = row["path"], ("own", "")
        for tail in self.maybe.get(row["id"], ()):
            seen = False
            for other in self.named.get(tail, ()):
                with contextlib.suppress(OSError):
                    a, b = (os.stat(os.path.join(config.DATA_ROOT, p)) for p in (path, other))
                    if os.path.samestat(a, b):
                        return "immich", ""
                    seen = seen or b.st_size == row["size"]         # Immich's own is that one, so this is another
            if seen or row["id"] in self.brought or accounts._in(path, [self.usual]):
                continue
            top = _undated(path[:len(path) - len(tail)].strip("/"))
            if not any(_undated(posixpath.dirname(path)) == _undated(f) and accounts._in(path, [f]) for f in self.ours):
                out = "unsure", top
        return out

    def _lying(self, sql: str, params: list[Any]) -> list[dict[str, Any]]:
        """Both lists are long, and are gone through once: without this the database went through one of them for each row of the other."""
        with self.c.transaction():
            self.c.execute("SET LOCAL enable_nestloop = off")
            return self.c.execute(sql, params).fetchall()

    def immichs(self, path: str) -> bool:
        return bool(UPLOADED.search(path)) or accounts._in(path, self.own)

    def stored(self, who: str, turn: str) -> int:
        """How many of these photos lie in Immich's storage where Nasby sees them."""
        sc, sp = accounts.scope_sql("i.path")
        return self._lying(rf"""
            SELECT count(DISTINCT a.asset) AS n {LIES.format(tail="t.tail")}
            WHERE a.who = %s AND a.round = %s AND a.kind <> 'clip' AND a.state <> 'out'{sc}""", [who, turn, *sp])[0]["n"]

    def find(self, size: int | None, sha1: str | None, unsure: list[str] | None = None) -> dict[str, Any] | None:
        """A file with this in it, all the way through: a real one, where it was when Nasby last looked, and not a damaged one. One in doubt is none,
        unless the person said that its folder is theirs. With `unsure`, for the count, that's not asked, and the folder of such a one is put in there."""
        if not size or not sha1:
            return None
        sc, sp = accounts.scope_sql("i.path")
        for r in self.c.execute(f"""
                SELECT i.id, i.path, i.size, i.mtime, s.sha1 FROM items i
                LEFT JOIN immich_sums s ON s.item_id = i.id AND s.size = i.size AND s.mtime = i.mtime
                WHERE i.size = %s{sc}{sensitive.sql('i.')}
                  AND NOT EXISTS (SELECT 1 FROM integrity_issues d WHERE d.item_id = i.id AND d.resolved IS NULL) ORDER BY i.id""", (size, *sp)).fetchall():
            if r["sha1"] not in (None, sha1) or self.immichs(r["path"]) or locked.is_locked(self.c, r["path"], self.shut) \
                    or not photo_backup._counts(self.c, r, self.shut):
                continue
            whose, folder = self.doubt(r)
            if whose == "immich" or whose == "unsure" and unsure is None and folder not in self.mine:
                continue
            if r["sha1"] is None:
                try:
                    r["sha1"] = _sums(os.path.join(config.DATA_ROOT, r["path"]))[0]
                except OSError:
                    r["sha1"] = ""
                if not photo_backup._counts(self.c, r, self.shut):          # it was changed while it was read
                    continue
                self.c.execute("""INSERT INTO immich_sums (item_id, size, mtime, sha1) VALUES (%s, %s, %s, %s)
                                  ON CONFLICT (item_id) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, sha1 = excluded.sha1""",
                               (r["id"], r["size"], r["mtime"], r["sha1"]))
            if r["sha1"] == sha1:
                if whose != "unsure" or unsure is None:
                    return r
                unsure.append(folder)
        return None


# ---------------------------------------------------------------- the count
LEFT_OUT = {"trash": "In Immich's trash", "locked": "In Immich's locked folder", "missing": "Immich can't find the file itself",
            "others": "Somebody else's: a partner's, or in an album that was shared with you", "hidden": "Hidden in Immich, without a photo they belong to",
            "stacks": "Stacks: their photos come, each by itself", "links": "Shared links", "comments": "Comments and likes"}


def _out(what: str, n: int | None, why: str = "") -> dict[str, Any]:
    return {"what": what, "n": n, "why": why or LEFT_OUT[what]}


def _soft(im: Immich, missing: dict[str, str], may: str, go: Callable[[], Any]) -> Any:
    """Something without which the photos come all the same. None when the key isn't allowed it, or this Immich doesn't know it."""
    if may in missing:
        return None
    try:
        return go()
    except Denied:
        if may in NEEDS:
            missing[may] = NEEDS[may]
        return None
    except (Odd, *ODD):
        return None


def _people(im: Immich) -> int:
    n, page = 0, 1
    while True:
        out = _dict(im.get("/api/people", withHidden="true", page=page, size=500))
        its = _dicts(out.get("people"))
        n += sum(bool(str(p.get("name") or "").strip()) for p in its)
        if not its or not out.get("hasNextPage") or page >= 200:          # a hundred thousand people: a list that never ends, not a family's
            return n
        page += 1


def _owns(album: dict[str, Any], mine: str) -> bool:
    """Is it this person's album? Immich 4 says so in the list of who's in it, those before by the owner's number."""
    its = album.get("ownerId") or _dict(album.get("owner")).get("id") or next(
        (_dict(u.get("user")).get("id") for u in _dicts(album.get("albumUsers")) if u.get("role") == "owner"), None)
    return its == mine


def _albums(im: Immich, mine: str) -> tuple[list[dict[str, Any]], int]:
    """This person's albums, and how many of other people's they're in."""
    every = {a["id"]: a for a in im.get("/api/albums") if isinstance(a, dict) and valid_id(str(a.get("id") or ""))}
    with contextlib.suppress(Odd):          # (before Immich 4 the shared ones are only told of when they're asked for)
        every |= {a["id"]: a for a in im.get("/api/albums", shared="true") if isinstance(a, dict) and valid_id(str(a.get("id") or ""))}
    own = [a for a in every.values() if _owns(a, mine)]
    return own, len(every) - len(own)


def _count(c, im: Immich, st: dict[str, Any], kept: dict[str, Any], turn: str, into: str, say: Callable[..., None]) -> tuple[Here, str]:
    """What's there, what's here already and what it takes. Nothing but rows of this import's own is written."""
    who = kept["who"]
    mine, missing = _hello(im)
    if must := [p for p in MUST if p in missing]:
        st["missing"] = _said(missing)
        raise Halt("refused", _lacks(dict.fromkeys(must, "")))
    try:
        n = _list(c, im, who, mine, turn, lambda k: say(f"Reading the list of photos: {k:,} so far"))
    except Denied:
        st["missing"] = _said({**missing, "asset.read": NEEDS["asset.read"]})
        raise Halt("refused", _lacks({"asset.read": ""})) from None
    except Odd as e:
        raise Halt("immich", f"Immich couldn't give the list of photos ({e}). Try again, and look at Immich's own log if it stays so") from None
    if "asset.download" not in missing and (one := c.execute("SELECT asset FROM immich_assets WHERE who = %s AND round = %s AND state IN ('new', 'failed') ORDER BY state DESC LIMIT 1", (who, turn)).fetchone()):
        try:                                # an older Immich doesn't say what a key may do, so it's tried. Nothing of it is read
            im.tried(lambda: im._ask("GET", f"/api/assets/{one['asset']}/original")).close()
        except Denied:
            st["missing"] = _said({**missing, "asset.download": NEEDS["asset.download"]})
            raise Halt("refused", _lacks({"asset.download": ""})) from None
        except Odd:
            pass
    own = _soft(im, missing, "album.read", lambda: _albums(im, mine))
    people = _soft(im, missing, "person.read", lambda: _people(im))
    tags = _soft(im, missing, "tag.read", lambda: len(im.get("/api/tags")))
    links = _soft(im, {}, "", lambda: len(im.get("/api/shared-links")))
    st["missing"] = _said(missing)
    here = Here(c, who, turn, _usual(accounts.current()), kept.get("mine") or [])
    if kept.get("used") == into:            # photos came into it already, also when the database doesn't know that: an earlier one was put back
        here.ours.add(into)
    out = {r["why"]: r["n"] for r in c.execute("SELECT why, count(*) AS n FROM immich_assets WHERE who = %s AND round = %s AND state = 'out' AND kind <> 'clip' GROUP BY why", (who, turn))}
    lone = c.execute("""SELECT count(*) AS n FROM immich_assets v WHERE who = %s AND round = %s AND kind = 'clip' AND state <> 'out'
                        AND NOT EXISTS (SELECT 1 FROM immich_assets p WHERE p.who = v.who AND p.round = v.round AND p.clip = v.asset)""", (who, turn)).fetchone()["n"]
    left = [_out(k, out[k]) for k in ("trash", "locked", "missing") if out.get(k)]
    if n["blind"]:
        left.append(_out("locked", None, "In Immich's locked folder: a key can't see those, so Nasby can't say how many there are. Take them out of it in Immich first, if you want them"))
    left += [_out(k, v) for k, v in (("others", n["others"]), ("hidden", lone), ("stacks", n["stacks"]), ("links", links or 0)) if v]
    if own and own[1]:
        left.append(_out("others", own[1], "Albums of somebody else's that were shared with you"))
    left.append(_out("comments", None))
    counts: dict[str, Any] = {k: n[k] for k in ("photos", "videos", "archived", "favorites", "dates", "places", "stars", "descriptions", "edits")}
    counts |= {"albums": len(own[0]) if own else None, "people": people, "tags": tags, "in_immich": here.stored(who, turn)}
    st["counts"], st["left_out"] = {**counts, **_weigh(c, here, who, turn, into, say)}, left
    return here, mine


def _said(missing: dict[str, str]) -> list[dict[str, Any]]:
    return [{"permission": p, "why": NEEDS[p], "needed": p in MUST} for p in NEEDS if p in missing]


# A photo or video with its moving half
WITH_CLIP = """SELECT a.*, v.size AS clip_size, v.sha1 AS clip_sha1, v.library AS clip_library, v.name AS clip_name, v.state AS clip_state
               FROM immich_assets a LEFT JOIN immich_assets v ON v.who = a.who AND v.asset = a.clip"""


def _todo(c, who: str, turn: str, states: tuple[str, ...], many: int = 200) -> Iterator[dict[str, Any]]:
    """The photos and videos of this round that are in these states, those in the first one first. Some at a time: a library can have hundreds of
    thousands. One that gets a later one of these states meanwhile comes up again. (By no clock: that of the NAS can be put back.)"""
    for state in states:
        last = ""
        while rows := c.execute(f"""{WITH_CLIP} WHERE a.who = %s AND a.round = %s AND a.kind <> 'clip' AND a.state = %s AND a.asset > %s
                                    ORDER BY a.asset LIMIT %s""", (who, turn, state, last, many)).fetchall():
            last = rows[-1]["asset"]
            yield from rows


def _weigh(c, here: Here, who: str, turn: str, into: str, say: Callable[..., None]) -> dict[str, Any]:
    """How much of it is on the NAS by its contents, and how much is to come. In a folder that Immich only looks at, its checksum needn't be
    one of the contents: those not found by it are compared when they're copied, and count as to come until then."""
    w = dict.fromkeys(("bytes", "here", "compare", "new", "need"), 0)
    unsure: dict[str, dict[str, Any]] = {}
    total = c.execute("SELECT count(*) AS n FROM immich_assets WHERE who = %s AND round = %s AND kind <> 'clip' AND state <> 'out'", (who, turn)).fetchone()["n"]
    for k, a in enumerate(_todo(c, who, turn, ("new", "failed", *DONE))):
        w["bytes"] += (a["size"] or 0) + (a["clip_size"] or 0)
        if a["state"] in DONE:
            continue
        say(f"Looking for them on the NAS: {k:,} of {total:,}")
        maybe: list[str] = []
        main = here.find(a["size"], a["sha1"], maybe)
        known = bool(main or maybe)
        half: list[str] = []
        clip = a["clip"] and here.find(a["clip_size"], a["clip_sha1"], half)
        if main and (clip or not a["clip"]):
            w["here"] += 1
            continue
        w["new"] += 1
        w["compare"] += a["library"] and not main
        need = (0 if main else a["size"] or 0) + (0 if clip or not a["clip"] else a["clip_size"] or 0)
        w["need"] += need
        if known and (clip or half or not a["clip"]):           # all of it is here, if the folder is theirs
            folder = (half if main else maybe)[0]
            u = unsure.setdefault(folder, {"folder": folder, "n": 0, "bytes": 0})
            u["n"] += 1
            u["bytes"] += need
    came = c.execute("""SELECT count(*) AS n, count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM items i WHERE i.id = a.item_id)) AS gone FROM immich_assets a
                        WHERE who = %s AND round = %s AND kind <> 'clip' AND state = ANY(%s)""", (who, turn, list(DONE))).fetchone()
    free = shutil.disk_usage(photo_backup._near(os.path.join(files._root(), into))).free
    return {**w, "came": came["n"], "gone": came["gone"], "free": free, "unsure": sorted(unsure.values(), key=lambda u: (-u["n"], u["folder"]))}


# ---------------------------------------------------------------- the copy
KNOWN = {*config.IMAGE_EXT, *config.RAW_EXT, *formats.VIDEO_EXT}
BY_TYPE = {"image/jpeg": ".jpg", "image/png": ".png", "image/heic": ".heic", "image/heif": ".heif", "image/webp": ".webp", "image/avif": ".avif", "image/gif": ".gif",
           "image/tiff": ".tif", "image/x-adobe-dng": ".dng", "image/jxl": ".jxl", "video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm"}
PICTURE = {"JPEG": ".jpg", "MPO": ".jpg", "PNG": ".png", "WEBP": ".webp", "HEIF": ".heic", "AVIF": ".avif", "TIFF": ".tif", "GIF": ".gif", "JXL": ".jxl"}


class _Found(Exception):
    """It's on the NAS already, as was seen once it was copied. None: the one it was to go beside is no longer there."""

    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row


def _named(name: Any, d: dict[str, Any], kind: str) -> tuple[str, str]:
    """The file's own name, as a file here can have it, and its ending."""
    plain = photo_backup._plain(_text(name)).strip(" .")
    stem, ending = os.path.splitext(plain)
    if ending.lower() not in KNOWN:
        stem, ending = plain, os.path.splitext(_text(d.get("originalPath"), 4000))[1]
    if ending.lower() not in KNOWN:
        ending = BY_TYPE.get(str(d.get("originalMimeType")), {"photo": ".jpg", "video": ".mp4", "motion": ".mov"}.get(kind, ".jpg"))
    return organize.cut(stem, 180).strip(" .") or "Photo", ending


def _when(d: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
    """When it was taken: what the clock showed there, and the moment. Where nothing in the file tells the zone, Immich takes the clock for UTC's (so
    does a phone that writes its videos in UTC, and a picture with no date in it that goes by its file's): then only the second is to be relied on, if
    the file itself doesn't say the same as the first."""
    def at(k: str) -> datetime | None:
        with contextlib.suppress(ValueError, OverflowError, OSError):
            t = datetime.fromisoformat(str(d.get(k) or "")[:19])
            if 1800 <= t.year <= datetime.now().year + 1:
                return t.replace(tzinfo=None)
        return None
    moment = at("fileCreatedAt")
    return at("localDateTime") or moment, moment.replace(tzinfo=timezone.utc) if moment else None


def _zoned(d: dict[str, Any]) -> bool:
    """Does Immich know in which zone it was taken? UTC is what's written where nobody knows, too."""
    zone = _dict(d.get("exifInfo")).get("timeZone")
    return isinstance(zone, str) and not re.fullmatch(r"(?:|Z|(?:Etc/)?(?:UTC|GMT|Zulu|Universal)(?:[+-]0+(?::?00)?)?)", zone.strip(), re.I)


def _date(d: dict[str, Any], clock: bool) -> datetime | None:
    """The date for its file. By the clock where it was taken (as importer.exif_date has it), or else by the moment."""
    digits, moment = _when(d)
    with contextlib.suppress(ValueError, OverflowError, OSError):
        return digits.astimezone() if digits and (clock or not moment) else moment.astimezone() if moment else None
    return None


def _disks(c, folder: str, e: OSError) -> Halt | Odd:
    """What the disk refused: nothing more can be written, or only this one file."""
    if e.errno in (errno.ENOSPC, errno.EDQUOT):
        return Halt("full", FULL)
    if (why := storage.not_there(c, folder)) or e.errno in (errno.EIO, errno.ENODEV, errno.ENXIO, errno.EROFS, errno.ESTALE, errno.ENOTCONN):
        return Halt("drive", f"{why or 'The drive it goes to can\'t be written to'}. What came stays. Go on once it's back")
    if e.errno in (errno.EACCES, errno.EPERM):
        return Halt("folder", f"Nasby may not write in {folder}. What came stays")
    return Odd(f"The NAS couldn't write it ({e.strerror or 'an error'})")


def _may(c, folder: str) -> tuple[str, str]:
    try:
        return photo_backup._may_go(c, folder)
    except HTTPException as e:
        if why := storage.not_there(c, folder):
            raise Halt("drive", f"{why}. What came stays. Go on once it's back") from None
        raise Halt("folder", f"Photos can't go to {folder} any more: {e.detail}") from None


@contextlib.contextmanager
def _alone(c, say: Callable[..., None]) -> Iterator[None]:
    """A Nasby that was killed can have asked the database for one thing more, and that's still on its way when the next one starts: what it says then
    of the photos on their way is soon untrue. This lock is held until the database is through with the one before."""
    end = time.monotonic() + 60
    while not c.execute("SELECT pg_try_advisory_lock(770246) AS ok").fetchone()["ok"]:
        if time.monotonic() > end:
            raise Halt("restart", "What ran before Nasby restarted hasn't quite ended yet. Go on in a minute")
        say()
        time.sleep(0.2)
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            c.execute("SELECT pg_advisory_unlock(770246)")


def _drop(c, s: dict[str, Any]) -> bool:
    """What had arrived of a photo goes, when it has no names yet. The files first and then what's known of them, or a power cut in between leaves
    some that nobody knows of. Where they can't be reached they stay known (photo_backup.clear sees to them after a week)."""
    with c.transaction():
        if not c.execute("SELECT 1 FROM photo_sends WHERE id = %s AND state = 'open' FOR UPDATE", (s["id"],)).fetchone():
            return True
        names = [p["tmp"] for p in photo_backup._parts(c, s["id"]) if p["tmp"]]
        try:
            full = os.path.join(files._root(), files._leads(s["folder"], conn=c))
            if storage.not_there(c, s["folder"]) or names and not os.path.isdir(full):
                return False
            photo_backup._hidden(c, s, names)
            if any(os.path.lexists(os.path.join(full, n)) for n in names):
                return False
        except (HTTPException, OSError):
            return False
        c.execute("DELETE FROM photo_sends WHERE id = %s", (s["id"],))
    return True


def _cut_off(c) -> None:
    """Photos that were on their way when it ended the last time: one that was getting its names gets the rest of them, and what had only arrived in part goes."""
    left: list[str] = []
    for _ in range(3):                          # one that can't get its names is taken back, and goes the next time round
        its = c.execute("SELECT * FROM photo_sends WHERE who = %s AND device = %s AND id <> ALL(%s)", (me(), DEVICE, left)).fetchall()
        for s in its:
            if s["state"] == "done":
                _came(c, s)
            elif s["state"] == "open":
                if not _drop(c, s):
                    left.append(s["id"])
            else:
                try:
                    photo_backup._finishing(s["id"]).result()
                except HTTPException as e:
                    log.info("a photo from Immich couldn't get its place: %s", e.detail)
        if not its:
            return
    raise Halt("drive", "A photo from the last time is still half in its place, as its folder can't be reached. Go on once it's back")


def _came(c, s: dict[str, Any]) -> None:
    """A photo that has its place: written down as brought, and then it's no longer on its way."""
    with c.transaction():
        c.execute("""UPDATE immich_assets SET item_id = coalesce(%s, item_id), brought = brought OR %s, at = clock_timestamp(),
                            state = CASE WHEN state IN ('new', 'failed') THEN 'came' ELSE state END WHERE who = %s AND asset = %s""",
                  (s["items"][0] if s["items"] else None, s["main_id"] is None, s["who"], s["photo"]))
        c.execute("DELETE FROM photo_sends WHERE id = %s", (s["id"],))


def _check(im: Immich, p: dict[str, Any], path: str) -> None:
    """Fetches one part, and makes sure that it's what Immich has. What's on the disk is read for that, not what came in."""
    for n in (1, 2):
        sized = im.fetch(p["asset"], path, p["edit"])
        size = os.path.getsize(path)
        sha1, sha256 = _sums(path)
        if not size:
            raise Odd("It's empty in Immich")
        if p["kind"] == "edit":                 # Immich has no checksum of those
            try:
                from PIL import Image
                with Image.open(path) as pic:
                    p["ending"] = PICTURE.get(pic.format or "", ".jpg")
                    pic.verify()
            except Exception:
                raise Odd("What Immich gives as its edit isn't a picture") from None
            break
        if sha1 == p["sha1"]:
            break
        # In a folder that Immich only looks at the checksum can be one of the path, and then its size is all there is to go by
        if p["library"] or not p["sha1"]:
            if p["size"] == size or not p["size"] and sized:
                break
            raise Odd("It isn't as big as Immich says. It may have been changed since: let Immich look through that folder again")
        if n == 2:
            raise Odd("What arrives isn't what Immich says it has: the checksum is another. The file may be damaged there")
    p.update(size=size, sha1=sha1, sha256=sha256, hash=extract.file_hash(path, size))


class Copy:
    """One run of the import."""

    def __init__(self, c, im: Immich, st: dict[str, Any], here: Here, into: str, kept: dict[str, Any]) -> None:
        self.c, self.im, self.st, self.here, self.into, self.kept = c, im, st, here, into, kept
        self.made: list[str] = []               # folders it made
        self.laid: dict[str, int] = st["laid"]
        self.tried: set[str] = set()            # what didn't come, or not all of it: once in each run is enough

    # ---- one photo
    def one(self, a: dict[str, Any]) -> None:
        d = self.im.get(f"/api/assets/{a['asset']}")
        if not isinstance(d, dict):
            raise Odd("Immich doesn't have it any more")
        if d.get("isTrashed") is True or d.get("visibility") == "locked":
            raise Odd("It went to Immich's trash, or its locked folder, a moment ago")
        who = self.faces(a) if a["state"] != "part" else []
        lacks, copied = "", False
        if a["state"] in HALF:                  # the photo that came, whatever has become of it
            main = self.c.execute("SELECT id, path FROM items WHERE id = %s", (a["item_id"],)).fetchone()
            if not main or not accounts.seen(self.c, [main["id"]]):
                raise Odd("What was still missing of it didn't come: the photo isn't where this account may put something beside it")
        else:
            main = self.here.find(a["size"], a["sha1"])
        if a["clip"] and not a["clip_state"]:
            raise Odd("It's a Live Photo, and Immich says nothing of its moving half")
        for _ in range(3):                      # again when it turns out to be here, or what it was to go beside has moved
            parts = self.parts(a, d, main)
            if not parts:
                break
            try:
                main, lacks, copied = self.bring(a, d, parts, main)
                break
            except _Found as f:
                main = f.row
                if a["state"] in HALF:
                    raise Odd("What was still missing of it can't go beside the photo: there's something of that name") from None
        else:
            raise Odd("The photo on the NAS that it belongs to was moved again and again")
        self.seen_to(a, d, main, lacks, copied, who)

    def parts(self, a: dict[str, Any], d: dict[str, Any], main: dict[str, Any] | None) -> list[dict[str, Any]]:
        """Which files of it are to come: none when all are here. With the photo here, what's missing goes beside it. Where it can't, all of it comes
        once more: a photo without its moving half isn't the whole of it."""
        kind = a["kind"]
        stem, ending = _named(a["name"], d, kind)
        out = [{"kind": kind, "asset": a["asset"], "size": a["size"], "sha1": a["sha1"], "library": a["library"], "ending": ending, "stem": stem,
                "edit": False if a["edited"] else None, "found": main}]
        if a["clip"]:
            out.append({"kind": "motion", "asset": a["clip"], "size": a["clip_size"], "sha1": a["clip_sha1"], "library": bool(a["clip_library"]), "edit": None,
                        "ending": _named(a["clip_name"], {}, "motion")[1], "stem": stem, "found": self.here.find(a["clip_size"], a["clip_sha1"])})
        if a["edited"] and kind == "photo":
            out.append({"kind": "edit", "asset": a["asset"], "size": None, "sha1": None, "library": False, "ending": ".jpg", "stem": stem, "edit": True, "found": None})
        if not main:
            return out
        less = [p for p in out if not p["found"] and p["kind"] not in photo_backup.MAIN]
        if (edit := next((p for p in less if p["kind"] == "edit"), None)) and self.room_beside(main, [edit]) == "taken":
            less.remove(edit)                   # it has an edit here: that one stays
        if not less or self.room_beside(main, less) == "free":
            return less
        if a["state"] in HALF:                  # never the photo itself a second time
            raise Odd("What was still missing of it can't go beside the photo: there's something of that name, or this account may not add to that folder")
        return out

    def room_beside(self, main: dict[str, Any], parts: list[dict[str, Any]]) -> str:
        """Can these parts go beside the photo that's here? "free", "taken" (an earlier edit has the place), or "no"."""
        try:
            rel, full = photo_backup._may_go(self.c, posixpath.dirname(main["path"]))
            names = photo_backup._beside(self.c, rel, full, posixpath.basename(main["path"]), parts)
        except (HTTPException, OSError):
            return "no"
        return "no" if names is None else "taken" if any(old for _, old in names.values()) else "free"

    def folder(self, rel: str, full: str) -> None:
        if os.path.isdir(full):
            return
        files._no_lock_left(self.c, rel)
        made: list[str] = []
        organize.make_dirs(full, made=made)
        self.made += made
        if made:
            accounts.folder_made(self.c, os.path.relpath(made[0], files._root()))

    def bring(self, a: dict[str, Any], d: dict[str, Any], parts: list[dict[str, Any]], main: dict[str, Any] | None) -> tuple[dict[str, Any], str, bool]:
        """Copies these files and gives them their names, all at once. The photo's row, what of it couldn't come, and whether anything did."""
        c, beside = self.c, main is not None and parts[0]["kind"] not in photo_backup.MAIN
        clock = _zoned(d)
        when = _date(d, clock or a["kind"] == "photo")      # (for the month: nearly every photo has a clock of its own, and no zone)
        folder = posixpath.dirname(main["path"]) if beside and main else posixpath.join(self.into, importer._month(when.timestamp() if when else None))
        rel, full = _may(c, folder)
        sid = secrets.token_urlsafe(18)
        s: dict[str, Any] = {"id": sid, "folder": rel}
        try:
            self.folder(rel, full)
            stem = parts[0]["stem"]
            if not all(files._scans_keep(c, posixpath.join(rel, n)) for n in photo_backup._names(stem, parts).values()):
                stem = f"Photo {stem}"          # a name that lists leave out (Thumbs, one of those in Settings): nobody would ever see it
                if not all(files._scans_keep(c, posixpath.join(rel, n)) for n in photo_backup._names(stem, parts).values()):
                    raise Odd("Nasby leaves files of that name out of its lists (Settings has which), so it would never be seen")
            with c.transaction():
                c.execute("INSERT INTO photo_sends (id, who, device, photo, root, folder, name, main_id, taken) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                          (sid, me(), DEVICE, a["asset"], self.into, rel, stem, main["id"] if beside and main else None, _date(d, clock)))
                for p in parts:                 # the hidden names first: what a power cut leaves of them is found by that
                    p["tmp"] = f"{scanner.HIDDEN}upload-{secrets.token_hex(4)}"
                    c.execute("INSERT INTO photo_send_parts (send, kind, ending, size, hash, sha256, tmp) VALUES (%s, %s, %s, %s, '', '', %s)",
                              (sid, p["kind"], p["ending"], p["size"] or 0, p["tmp"]))
            lacks: list[str] = []
            its = next((p for p in parts if p["kind"] in photo_backup.MAIN), None)
            for p in list(parts):
                if shutil.disk_usage(full).free < (p["size"] or 0) + SPARE + photo_backup.Room(c, phones=True).needed(full):
                    raise Halt("full", FULL)
                path = os.path.join(full, p["tmp"])
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
                found = None
                try:
                    _check(self.im, p, path)
                    if p["kind"] == "edit" and p["sha1"] == (its["sha1"] if its else a["sha1"]):
                        raise Odd("Immich gave the photo without its edit")
                    found = self.here.find(p["size"], p["sha1"])
                    if found and p is its and not main:
                        raise _Found(found)
                    drop = bool(found and beside)
                except Odd as e:
                    if p is its or e.code >= 500:       # (Immich has trouble: all of it is asked for again, the next time)
                        raise
                    lacks.append(f"{'Its moving half' if p['kind'] == 'motion' else 'Its edit'} didn't come: {e}")
                    drop = True
                if drop:
                    parts.remove(p)
                    os.unlink(path)
                    c.execute("DELETE FROM photo_send_parts WHERE send = %s AND kind = %s", (sid, p["kind"]))
                    continue
                if p is its and p["kind"] == "photo" and not clock and importer.exif_date(path) is not None:
                    c.execute("UPDATE photo_sends SET taken = %s WHERE id = %s", (_date(d, True), sid))
                c.execute("UPDATE photo_send_parts SET ending = %s, size = %s, hash = %s, sha256 = %s, got = %s, checked = true WHERE send = %s AND kind = %s",
                          (p["ending"], p["size"], p["hash"], p["sha256"], list(range(-(-p["size"] // photo_backup.PIECE))), sid, p["kind"]))
            if main and not [p for p in parts if p is not its]:         # nothing came that isn't here
                return main, ". ".join(lacks), False
            row = self.place(a, sid, rel, parts, main if beside else None, not main)
            self.st["bytes"] += sum(p["size"] for p in parts)
            return row, ". ".join(lacks), True
        except OSError as e:
            raise _disks(c, rel, e) from None
        except HTTPException as e:
            if e.status_code == 507:
                raise Halt("full", FULL) from None
            _may(c, rel)                        # the drive has gone, or the folder was locked just now: that's not about this photo
            if beside and main and e.status_code == 409:
                raise _Found(self.here.find(a["size"], a["sha1"])) from None
            raise Odd(str(e.detail)) from None
        finally:
            with contextlib.suppress(Exception):        # the database or the drive is away: looked at the next time (_cut_off)
                _drop(c, s)

    def place(self, a: dict[str, Any], sid: str, rel: str, parts: list[dict[str, Any]], main: dict[str, Any] | None, alone: bool) -> dict[str, Any]:
        """They get their names. `alone`: it wasn't on the NAS a moment ago. Asked again now that no phone can bring the same one at the same time."""
        c = self.c
        with photo_backup._turn(c, 770243, f"item {main['id']}" if main else parts[0]["sha256"]), photo_backup._turn(c, 770244, rel):
            if alone and (found := self.here.find(parts[0]["size"], parts[0]["sha1"])):
                raise _Found(found)
            if self.kept.get("used") != self.into:          # before it's there: from now on what lies in there is ours
                self.kept["used"] = self.into
                _renew(self.kept)
                c.execute("INSERT INTO immich_folders (who, folder, what) VALUES (%s, %s, 'brought') ON CONFLICT DO NOTHING", (me(), self.into))
            photo_backup._place(c, sid, None, imported=True)
        s = c.execute("SELECT * FROM photo_sends WHERE id = %s", (sid,)).fetchone()
        for p in parts:                         # so that the next one with the same in it needn't read it again
            c.execute("""INSERT INTO immich_sums (item_id, size, mtime, sha1) SELECT item_id, size, mtime, %s FROM photo_send_parts
                         WHERE send = %s AND kind = %s AND item_id IS NOT NULL AND mtime IS NOT NULL
                         ON CONFLICT (item_id) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, sha1 = excluded.sha1""", (p["sha1"], sid, p["kind"]))
        _came(c, s)
        row = c.execute("SELECT id, path FROM items WHERE id = %s", (s["items"][0],)).fetchone() if s["items"] else None
        if not row:
            raise Odd("It was copied, but the folder is one that Nasby doesn't list")
        return dict(row)

    def seen_to(self, a: dict[str, Any], d: dict[str, Any], main: dict[str, Any] | None, lacks: str, copied: bool, who: list[dict[str, Any]]) -> None:
        c = self.c
        if not main:
            raise Odd("It couldn't be found again")
        state = "part" if lacks else "done" if copied else "there"
        known = _known(d) if a["state"] != "part" else {}           # (the rest of one that came earlier: it was laid then)
        fav, arch = d.get("isFavorite") is True, d.get("isArchived") is True or d.get("visibility") == "archive"
        with c.transaction():
            c.execute("""UPDATE immich_assets SET state = CASE WHEN brought AND %s = 'there' THEN 'done' ELSE %s END, why = %s, item_id = %s, at = clock_timestamp(),
                         name = CASE WHEN %s = 'part' THEN name END, known = coalesce(%s, known), faces = coalesce(%s, faces) WHERE who = %s AND asset = %s""",
                      (state, state, lacks or None, main["id"], state, json.dumps(known) if known else None, json.dumps(who) if who else None, me(), a["asset"]))
            if (fav or arch) and a["state"] != "part":
                c.execute("SELECT pg_advisory_xact_lock(770242, hashtext(%s))", (me(),))            # as marks.mark does
                new = c.execute(f"""INSERT INTO photo_marks (item_id, who, favorite, archived) SELECT id, %s, %s, %s FROM items WHERE id = %s AND {MEDIA} FOR KEY SHARE
                                    ON CONFLICT DO NOTHING""", (me(), fav, arch, main["id"])).rowcount
                self.laid["favorites"] += new * fav
                self.laid["archived"] += new * arch
        self.st["copied" if copied else "found"] += 1
        if lacks:
            self.problem(a, lacks)

    def faces(self, a: dict[str, Any]) -> list[dict[str, Any]]:
        """Who is where in a photo, of those with a name. Not in one that was edited there: it isn't the original that the frames are of."""
        if a["kind"] != "photo" or a["edited"] or not self.st["counts"]["people"] or any(m["permission"] == "face.read" for m in self.st["missing"]):
            return []
        try:
            its = self.im.get("/api/faces", id=a["asset"])
        except Denied:
            self.st["missing"].append({"permission": "face.read", "why": NEEDS["face.read"], "needed": False})
            return []
        except Odd:
            return []
        out = []
        for f in its if isinstance(its, list) else []:
            p = f.get("person") if isinstance(f, dict) else None
            n = [_number(f.get(k)) for k in ("boundingBoxX1", "boundingBoxY1", "boundingBoxX2", "boundingBoxY2", "imageWidth", "imageHeight")] if p else []
            name = _text(p.get("name"), 60).strip() if isinstance(p, dict) else ""
            if not p or not name or not valid_id(str(p.get("id") or "")) or None in n or not n[4] or not n[5] or n[2] <= n[0] or n[3] <= n[1]:       # type: ignore[operator]
                continue
            x1, y1, x2, y2, w, h = (v or 0.0 for v in n)
            out.append({"person": p["id"].lower(), "name": name, "born": _text(p.get("birthDate"), 10) or None, "hidden": p.get("isHidden") is True,
                        "box": [x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h]})
        return out

    # ---- albums
    def album(self, al: dict[str, Any]) -> None:
        """One album: what came of it is put in, in the order that Immich gives (it doesn't tell in which they were added)."""
        c, who, aid, name = self.c, me(), al["id"].lower(), _text(al.get("albumName"), 80).strip() or "Album"
        its = c.execute("SELECT album_id, covered FROM immich_albums WHERE who = %s AND album = %s", (who, aid)).fetchone()
        if its and not c.execute("SELECT 1 FROM albums WHERE id = %s", (its["album_id"],)).fetchone():
            return                              # deleted here
        ids = self.in_album(al)
        most = al.get("assetCount")
        if isinstance(most, int) and len(ids) > most:          # a search that didn't understand what it was asked
            raise Odd("Immich didn't say which photos are in it")
        for at in range(0, len(ids), 500):
            new = {r["asset"]: r["item_id"] for r in c.execute("""
                SELECT a.asset, a.item_id FROM immich_assets a JOIN items i ON i.id = a.item_id WHERE a.who = %s AND a.asset = ANY(%s) AND NOT %s = ANY(a.albums)""",
                (who, ids[at:at + 500], aid))}
            ok = set(accounts.seen(c, list(new.values())))
            new = {a: new[a] for a in ids[at:at + 500] if a in new and new[a] in ok}
            if not new:
                continue
            if not its:
                with c.transaction():
                    n = c.execute("INSERT INTO albums (name, owner) VALUES (%s, %s) RETURNING id", (name, who)).fetchone()["id"]
                    c.execute("INSERT INTO immich_albums (who, album, album_id) VALUES (%s, %s, %s)", (who, aid, n))
                its = {"album_id": n, "covered": False}
                self.laid["albums"] += 1
            albums._add(c, its["album_id"], list(new.values()))
            c.execute("UPDATE immich_assets SET albums = array_append(albums, %s) WHERE who = %s AND asset = ANY(%s) AND NOT %s = ANY(albums)", (aid, who, list(new), aid))
        if its and not its["covered"]:
            cover = c.execute("""SELECT x.item_id FROM immich_assets a JOIN album_items x ON x.item_id = a.item_id AND x.album_id = %s WHERE a.who = %s AND a.asset = %s""",
                              (its["album_id"], who, str(al.get("albumThumbnailAssetId") or "").lower())).fetchone()
            if cover:
                with c.transaction():
                    c.execute("UPDATE albums SET cover = %s WHERE id = %s AND cover IS NULL", (cover["item_id"], its["album_id"]))
                    c.execute("UPDATE immich_albums SET covered = true WHERE who = %s AND album = %s", (who, aid))

    def in_album(self, al: dict[str, Any]) -> list[str]:
        try:
            one = self.im.get(f"/api/albums/{al['id']}") if self.im.old or "assets" in al else {}
        except Denied:
            raise
        except Odd:                             # one with tens of thousands in it is too big for one answer: then it's searched for
            one = {}
        if isinstance(one, dict) and isinstance(one.get("assets"), list):          # before Immich 4 the album itself says so
            return list(dict.fromkeys(str(a.get("id")).lower() for a in one["assets"] if isinstance(a, dict)))
        try:
            return list(dict.fromkeys(a["id"].lower() for _, page in self.im.listed({"albumIds": [al["id"]], "order": "asc"}, ("timeline", "archive")) for a in page))
        except Halt as e:
            if e.reason != "immich":
                raise
            raise Odd("Immich gives the same photos again and again when it's asked what's in it") from None

    def albums(self, mine: str, say: Callable[..., None]) -> None:
        if any(m["permission"] == "album.read" for m in self.st["missing"]):
            return
        its = _soft(self.im, {}, "album.read", lambda: _albums(self.im, mine))
        for k, al in enumerate(its[0] if its else []):
            say(f"Albums: {k:,} of {len(its[0]):,}")
            try:
                self.album(al)
            except (Odd, HTTPException, *ODD) as e:
                self.problem({"name": f"Album {_text(al.get('albumName'), 80)}"}, str(e.detail if isinstance(e, HTTPException) else e if isinstance(e, Odd) else "Immich says something about it that Nasby doesn't understand"))

    def problem(self, a: dict[str, Any], why: str) -> None:
        self.st["problem_total"] += 1
        self.tried.add(a.get("asset", ""))
        if len(self.st["problems"]) < SHOWN:
            self.st["problems"].append({"name": a["name"] or "A photo", "why": why})

    def gives(self, asset: str) -> bool:
        """Does Immich still give a photo that it gave before?"""
        try:
            self.im._ask("GET", f"/api/assets/{asset}/original").close()
            return True
        except (Odd, requests.RequestException):
            return False

    # ---- all of them
    def all(self, kept: dict[str, Any], turn: str, say: Callable[..., None]) -> None:
        c, st, who = self.c, self.st, me()
        todo = ("new", *HALF, "failed")         # what never had a turn first: those that fail each time aren't in its way
        st["total"] = c.execute("SELECT count(*) AS n FROM immich_assets WHERE who = %s AND round = %s AND kind <> 'clip' AND state = ANY(%s)", (who, turn, list(todo))).fetchone()["n"]
        say("Copying from Immich", now=True)
        row, good = 0, (c.execute("SELECT asset FROM immich_assets WHERE who = %s AND round = %s AND state IN ('done', 'there') ORDER BY brought DESC LIMIT 1", (who, turn)).fetchone() or {}).get("asset")
        try:
            for a in _todo(c, who, turn, todo):
                if a["asset"] in self.tried:
                    continue
                say(f"Copying from Immich: {st['done']:,} of {st['total']:,}")
                if st["done"] % 20 == 0:
                    accounts.CURRENT.set(_account(c, kept))         # what it may do can have changed, and what's locked
                    self.here.shut = [*locked.folders(c), *scanner.locked_roads(c)]
                    memo.touched()
                    tasks.wake()
                # Part of it came, and was deleted here since: it isn't brought again
                if a["state"] not in HALF or c.execute("SELECT 1 FROM items WHERE id = %s", (a["item_id"],)).fetchone():
                    had = st["copied"]
                    try:
                        try:
                            self.one(a)
                        except ODD as e:
                            log.warning("a photo from Immich: %s", type(e).__name__, exc_info=True)
                            raise Odd("Immich says something about it that Nasby doesn't understand") from None
                        row, good = 0, a["asset"] if st["copied"] > had else good
                    except Odd as e:
                        if isinstance(e, Denied):
                            st["missing"] = _said({p: w for p, w in NEEDS.items() if p == (e.may or "asset.download")})
                            raise Halt("refused", _lacks({e.may or "asset.download": ""})) from None
                        c.execute("UPDATE immich_assets SET state = CASE WHEN state IN ('part', 'came') THEN state ELSE 'failed' END, why = %s, at = clock_timestamp() WHERE who = %s AND asset = %s", (str(e), who, a["asset"]))
                        self.problem(a, str(e))
                        row = row + 1 if e.code >= 500 else 0
                        if row >= IN_A_ROW and good and self.gives(good):
                            row = 0             # it's about those photos after all
                        if row >= IN_A_ROW:
                            raise Halt("immich", f"Immich had an error with {row} photos one after the other. Look at its log, and go on once it's well again") from None
                st["done"] += 1
            if st["done"] < st["total"]:
                _account(c, kept)
                raise Halt("nasby", f"{_many(st['total'] - st['done'])} had no turn. What came stays. Go on once more")
        finally:
            for p in sorted(self.made, key=len, reverse=True):          # those with nothing in them: what was to go there was here already
                with contextlib.suppress(OSError):
                    os.rmdir(p)
            memo.touched()
            tasks.wake()


# ---------------------------------------------------------------- what Immich knows of a photo
def _known(d: dict[str, Any]) -> dict[str, Any]:
    """Its date, place, stars, tags and what was written about it, those that Nasby can have."""
    x = _dict(d.get("exifInfo"))
    out: dict[str, Any] = {}
    digits, moment = _when(d)
    if digits:
        out["taken"] = digits.isoformat()
        out["zoned"] = _zoned(d)
        if moment:
            out["moment"] = moment.isoformat()
    with contextlib.suppress(HTTPException):
        if x.get("latitude") is not None and x.get("longitude") is not None:
            out["place"] = photo_details._place({"lat": x["latitude"], "lon": x["longitude"]})
    if (n := _number(x.get("rating"))) and n in (1, 2, 3, 4, 5):
        out["rating"] = int(n)
    if text := _text(x.get("description"), 1000).strip():
        out["text"] = text
    tags = [_text(t.get("name") or str(t.get("value") or "").rpartition("/")[2], 40).strip().lower() for t in _dicts(d.get("tags"))]
    if tags := list(dict.fromkeys(t for t in tags if t)):
        out["tags"] = tags
    return out


def _gone(conn, col: str) -> None:
    """What was to be laid on a photo that isn't there any more."""
    conn.execute(f"UPDATE immich_assets a SET {col} = NULL WHERE {col} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = a.item_id)")


def _live(conn) -> list[str]:
    """The accounts that are there. What's for one that's turned off waits until it's on again, and isn't in the others' way."""
    return ["owner", *(f"user:{u['id']}" for u in conn.execute(f"SELECT id FROM users WHERE {accounts.live_sql()}"))]


def _theirs(conn, rows: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Each of these rows, as the account it's for."""
    for r in rows:
        if u := accounts.by_key(conn, r["who"]):
            with _as(u):
                yield r


def lay_known(conn, n: int = 100) -> int:
    """The worker's: lays what Immich knows over what the files say, where that differs, once they're read. Through photo_details, so that it can be
    undone and taken back to the camera's. What somebody set here stays, also since. Tags wait until Nasby has thought of its own, which would go over them."""
    rows = conn.execute("""
        SELECT a.who, a.asset FROM immich_assets a JOIN items i ON i.id = a.item_id
        WHERE a.known IS NOT NULL AND a.who = ANY(%s) AND (i.status IN ('done', 'error') OR i.status <> 'new' AND a.known ?| '{taken,place,rating,text}') ORDER BY a.item_id LIMIT %s""", (_live(conn), n)).fetchall()
    if not rows:
        _gone(conn, "known")
    for r in _theirs(conn, rows):
        with conn.transaction():
            a = conn.execute("SELECT * FROM immich_assets WHERE who = %s AND asset = %s AND known IS NOT NULL FOR UPDATE", (r["who"], r["asset"])).fetchone()
            ids = _all_files(conn, [a["item_id"]]) if a else []
            its = {i["id"]: i for i in conn.execute(f"""SELECT id, path, kind, mtime, meta, photo_set, status, tags, summary, by_hand, {_camera_sql()} AS camera, star_rating(meta) AS stars
                                                        FROM items WHERE id = ANY(%s) AND {MEDIA} ORDER BY id FOR NO KEY UPDATE""", (ids,)).fetchall()}
            i = its.get(a["item_id"]) if a else None
            left = {k: v for k, v in a["known"].items() if k == "tags"} if a and i and i["status"] not in ("done", "error") else {}
            if a and i and (a["brought"] or accounts.seen(conn, [i["id"]]) and accounts.may("organize", i["path"])):
                _lay(conn, a, i, [x for x in its.values() if a["brought"] or accounts.may("organize", x["path"])], tags=not left)
            conn.execute("UPDATE immich_assets SET known = %s WHERE who = %s AND asset = %s", (json.dumps(left) if left else None, r["who"], r["asset"]))
    return len(rows)


def _taken(known: dict[str, Any], i: dict[str, Any]) -> str | None:
    """The date to set, when Immich has another one than the file: neither by the clock nor by the moment is it the same."""
    digits, moment = datetime.fromisoformat(known["taken"]), datetime.fromisoformat(known["moment"]) if known.get("moment") else None
    try:
        here = moment.astimezone().replace(tzinfo=None) if moment else digits           # on this NAS's clock
        if i["camera"]:
            now = datetime.fromisoformat(i["camera"])
            same = any(abs((t - now).total_seconds()) < 1 for t in (digits, here))
        else:
            same = bool(i["mtime"]) and any(abs((t - i["mtime"]).total_seconds()) < 60 for t in (digits.astimezone(), moment or digits.astimezone()))
    except (ValueError, OverflowError, OSError):
        return None
    if same:
        return None
    return (digits if known.get("zoned") or i["camera"] and i["kind"] == "image" else here).isoformat()


def _lay(conn, a: dict[str, Any], i: dict[str, Any], parts: list[dict[str, Any]], tags: bool) -> None:
    known, meta, had = a["known"], i["meta"] or {}, (i["photo_set"] or {}).get("set", {})
    put: dict[str, Any] = {}
    if "taken" in known and "taken" not in had and (taken := _taken(known, i)):
        put["taken"] = taken
    if "place" in known and "place" not in had:
        try:
            far = max(abs(float(meta[k]) - known["place"][w]) for k, w in zip(photo_details.PLACE, ("lat", "lon")))
        except (KeyError, TypeError, ValueError):
            far = 1.0
        if far > 0.0005:                        # some fifty metres: less is only how it was rounded
            put["place"] = known["place"]
    if "rating" in known and "rating" not in had and known["rating"] != i["stars"]:
        put["rating"] = known["rating"]
    if put:
        photo_details._save(conn, [(p, {**(p["photo_set"] or {}).get("set", {}), **put}) for p in parts])
    text = known.get("text")
    if text and "summary" not in i["by_hand"] and (a["brought"] or not i["summary"]) and not any(text == str(v).strip() for v in meta.values()):
        conn.execute("UPDATE items SET summary = %s, by_hand = array_append(by_hand, 'summary'), updated_at = now() WHERE id = %s", (text, i["id"]))
    if tags and known.get("tags") and (a["brought"] or not i["tags"]):
        conn.execute("UPDATE items SET tags = ARRAY(SELECT DISTINCT t FROM unnest(coalesce(tags, '{}') || %s::text[]) t ORDER BY t), updated_at = now() WHERE id = %s", (known["tags"], i["id"]))


def lay_names(conn, n: int = 100) -> int:
    """The worker's: names the faces that Nasby found itself where Immich has somebody. Nobody that was named here is called otherwise, and no face that
    somebody saw to is touched. One that Nasby doesn't find has no name either: it couldn't tell it from others."""
    if not config.FACES or not faces.available():
        return 0
    rows = conn.execute("""SELECT a.who, a.asset FROM immich_assets a JOIN items i ON i.id = a.item_id
                           WHERE a.faces IS NOT NULL AND i.faces_checked AND a.who = ANY(%s) ORDER BY a.item_id LIMIT %s""", (_live(conn), n)).fetchall()
    if not rows:
        _gone(conn, "faces")
    for r in _theirs(conn, rows):
        with conn.transaction():
            a = conn.execute("SELECT * FROM immich_assets WHERE who = %s AND asset = %s AND faces IS NOT NULL FOR UPDATE", (r["who"], r["asset"])).fetchone()
            i = a and conn.execute("SELECT id, path FROM items WHERE id = %s FOR NO KEY UPDATE", (a["item_id"],)).fetchone()          # as for a face marked by hand
            if i and (a["brought"] or accounts.may("organize", i["path"])) and accounts.seen(conn, [i["id"]]):
                _name_them(conn, a, i["id"])
            conn.execute("UPDATE immich_assets SET faces = NULL WHERE who = %s AND asset = %s", (r["who"], r["asset"]))
    return len(rows)


def _name_them(conn, a: dict[str, Any], item_id: int) -> None:
    there = conn.execute("""SELECT f.id, f.box, f.person_id, f.manual OR f.by_hand OR f.rejected AS seen_to, p.name FROM faces f LEFT JOIN people p ON p.id = f.person_id
                            WHERE f.item_id = %s""", (item_id,)).fetchall()
    pairs = sorted(((-faces._overlap(w["box"], f["box"]), k, f["id"]) for k, w in enumerate(a["faces"]) for f in there if faces._same_spot(w["box"], f["box"])))
    used: set[int] = set()
    done: set[int] = set()
    for _, k, fid in pairs:                     # the closest first, and each but once
        if k in done or fid in used:
            continue
        done.add(k)
        used.add(fid)
        w, f = a["faces"][k], next(x for x in there if x["id"] == fid)
        if f["seen_to"]:
            continue
        m = conn.execute("SELECT p.id, p.name, m.made FROM immich_people m LEFT JOIN people p ON p.id = m.person_id WHERE m.who = %s AND m.person = %s",
                         (a["who"], w["person"])).fetchone()
        if m and not m["name"]:
            continue                            # their name was taken away here
        f["person_id"] = conn.execute("SELECT person_id FROM faces WHERE id = %s", (fid,)).fetchone()["person_id"]         # (two in one photo can have been of one group)
        now = conn.execute("""SELECT p.name, EXISTS (SELECT 1 FROM immich_people m WHERE m.person_id = p.id) AS known,
                                     EXISTS (SELECT 1 FROM immich_people m WHERE m.person_id = p.id AND m.made) AS made FROM people p WHERE p.id = %s""", (f["person_id"],)).fetchone()
        if now and (not now["made"] if now["name"] else now["known"]):
            continue                            # somebody named them here, or took the name away
        made = bool(m and m["made"])
        pid = m["id"] if m else None
        if pid is None and (who := faces._called(conn, w["name"])):
            pid = who["id"]
        if pid is None:
            made = True
            if now and not now["name"]:         # the group that Nasby had put it in gets the name
                pid = f["person_id"]
                conn.execute("UPDATE people SET name = %s WHERE id = %s", (w["name"], pid))
            else:
                pid = conn.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (w["name"],)).fetchone()["id"]
            if w["hidden"]:
                conn.execute("UPDATE people SET hidden = true WHERE id = %s", (pid,))
        if not m:
            conn.execute("INSERT INTO immich_people (who, person, person_id, made) VALUES (%s, %s, %s, %s)", (a["who"], w["person"], pid, made))
            with contextlib.suppress(HTTPException):
                if born := faces._birthday(w["born"]):
                    conn.execute("UPDATE people SET birthday = %s WHERE id = %s AND birthday IS NULL", (born, pid))
        if now and not now["name"] and pid != f["person_id"]:       # the group without a name that it was in is them: all of it
            faces._join(conn, {"id": f["person_id"], "name": None}, {"id": pid, "name": w["name"]})
        elif pid != f["person_id"]:
            conn.execute("UPDATE faces SET person_id = %s WHERE id = %s", (pid, fid))
        faces._confirmed(conn, pid)
    conn.execute(f"DELETE FROM people p WHERE p.name IS NULL AND {faces.NOBODYS}")


def _many(n: int) -> str:
    return f"{n:,} photo or video" if n == 1 else f"{n:,} photos and videos"


def _ending(st: dict[str, Any]) -> str:
    n = st["counts"]
    out = [f"Copied {_many(st['copied'])}"]
    if st["found"]:
        out.append(f"{_many(st['found'])} {'was' if st['found'] == 1 else 'were'} on the NAS already")
    if n["gone"]:
        out.append(f"{_many(n['gone'])} that came before {'was' if n['gone'] == 1 else 'were'} deleted here since, and {'wasn\'t' if n['gone'] == 1 else 'weren\'t'} brought again")
    if st["problem_total"]:
        out.append(f"{st['problem_total']:,} didn't come, or not all of it: run it again to try once more")
    return ". ".join([*out, "Nothing in Immich was changed"])


# ---------------------------------------------------------------- the key, while it's needed
# {who started it: {"url", "key": None for the one in Settings, "who": whose the photos become, "into": None for the usual folder, "by": who started it}}
_mine: dict[str, dict[str, Any]] | None = None
_mine_lock = threading.RLock()


def _all_kept() -> dict[str, dict[str, Any]]:
    global _mine
    with _mine_lock:
        if _mine is None:
            _mine = {}
            with contextlib.suppress(OSError, ValueError), open(os.path.join(STATE_DIR, KEPT)) as f:
                _mine = {k: v for k, v in _dict(json.load(f)).items() if isinstance(v, dict) and v.get("by") == k}
        return _mine


def _kept(by: str) -> dict[str, Any] | None:
    return _all_kept().get(by)


def _keep(kept: dict[str, Any]) -> None:
    """Keeps the address and its key for going on after a restart, for whoever starts it. In a file of its own that only Nasby can read, and not in
    the database: each nightly backup has all of that. Where no file can be written, it's asked for again after a restart."""
    with _mine_lock:
        _all_kept()[kept["by"]] = kept
        _write_kept()


def _renew(kept: dict[str, Any]) -> None:
    """More is known of it. Not when it was forgotten meanwhile, with its account: the key mustn't come back."""
    with _mine_lock:
        if kept["by"] in _all_kept():
            _keep(kept)


def _forget(by: str) -> None:
    with _mine_lock:
        if _all_kept().pop(by, None):
            _write_kept()


def _write_kept() -> None:
    at, tmp = os.path.join(STATE_DIR, KEPT), os.path.join(STATE_DIR, KEPT + ".tmp")
    try:
        if _mine:
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(_mine, f)
            os.replace(tmp, at)
            return
    except OSError as e:
        log.info("the address for the import from Immich is only kept until Nasby restarts: %s", e.strerror)
    for path in (at, tmp):                      # the one before mustn't stay either: it can have a key that was just forgotten
        with contextlib.suppress(OSError):
            os.unlink(path)


def ended(conn) -> None:
    """Keys of accounts that are gone, turned off or no Admin any more go, and those for such an account. Asked whenever one is changed or deleted, and
    at the start: a backup that was put back can have other accounts."""
    for by, kept in list(_all_kept().items()):
        u, who = accounts.by_key(conn, by), accounts.by_key(conn, kept["who"])
        if not u or not accounts.runs_it(u) or not who:
            _forget(by)
    conn.execute("DELETE FROM state WHERE key LIKE %s AND NOT EXISTS (SELECT 1 FROM users WHERE %s || id = key)", (STATUS + ":user:%", STATUS + ":user:"))


_stop = threading.Event()
NEXT = "Goes on after the one that's running"
STOP = "immich_import_stop"                 # in the state: whose run is to stop, for when Nasby restarts before it has


# ---------------------------------------------------------------- how it's going
def status(conn, by: str = "owner") -> dict[str, Any] | None:
    """How the last one went that this account started."""
    try:
        return json.loads(db.get_state(conn, f"{STATUS}:{by}") or "null")
    except ValueError:
        return None


def running(conn) -> dict[str, Any] | None:
    """The one that says it's running now, whoever started it."""
    for r in conn.execute("SELECT key FROM state WHERE key LIKE %s", (STATUS + ":%",)).fetchall():
        if (st := status(conn, r["key"][len(STATUS) + 1:])) and st["state"] in ("counting", "running"):
            return st
    return None


def _save(conn, st: dict[str, Any]) -> None:
    st["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.set_state(conn, f"{STATUS}:{st['by']}", json.dumps(st))


def _begun(state: str, kept: dict[str, Any], name: str, into: str, message: str) -> dict[str, Any]:
    return {"state": state, "by": kept["by"], "who": kept["who"], "name": name, "into": into, "url": kept["url"], "message": message, "reason": None,
            "done": 0, "total": 0, "bytes": 0, "copied": 0, "found": 0, "laid": {"favorites": 0, "archived": 0, "albums": 0}, "mine": kept.get("mine") or [], "counts": None, "left_out": [], "missing": [], "problems": [], "problem_total": 0}


def settle(conn) -> dict[str, Any] | None:
    """The one that's running. One that says so while nobody has the turn was cut off by a restart (importer.settle)."""
    st = running(conn)
    if not st or not importer._lock.acquire(blocking=False):
        return st
    try:
        _settled(conn)              # again, now that none can be: one that has just ended wrote how
        return None
    finally:
        importer._lock.release()


def _settled(conn) -> None:
    while st := running(conn):
        if db.get_state(conn, STOP) == st["by"]:            # Stop was pressed, and then it restarted before that was heard
            st.update(state="stopped" if st["state"] == "running" else "failed", reason="you",
                      message="Stopped. What came stays" if st["state"] == "running" else "Stopped. Nothing was copied")
        else:
            st.update(state="stopped" if st["state"] == "running" else "failed", reason="restart",
                      message="Stopped when Nasby restarted. What came stays" if st["state"] == "running" else "Stopped when Nasby restarted. Count again")
        _save(conn, st)


def _far(conn, who: str) -> int:
    """How far the photos for this account are. It's more with each that came, or that was tried for the first time."""
    return conn.execute("""SELECT coalesce(sum(CASE WHEN state IN ('done', 'there') THEN 3 WHEN state IN ('part', 'came') THEN 2 WHEN state = 'failed' THEN 1 ELSE 0 END), 0)::bigint AS n
                           FROM immich_assets WHERE who = %s""", (who,)).fetchone()["n"]


def at_start() -> None:
    """An import that a restart cut off goes on by itself. (Not a count: it's quickly asked for again.)"""
    try:
        with db.connect() as c:
            settle(c)
            ended(c)
            its = [by for by in _all_kept() if (st := status(c, by)) and (st["state"] == "running" or _waits(st))]
        if its:
            _queue[:] = its
            threading.Thread(target=_go_on, args=(its,), name="immich-import", daemon=True).start()
    except Exception as e:          # the disk is full, say: Nasby starts all the same
        log.warning("couldn't tidy up after an import from Immich that was cut off: %s", e)


def _waits(st: dict[str, Any]) -> bool:
    """Is it one that goes on by itself? It was cut off, or Immich or the drive went first and then Nasby, as when the whole NAS goes down."""
    return st["state"] == "stopped" and (st["reason"] == "restart" or st["reason"] in ("away", "drive") and not st.get("stays"))


def _stays(by: str, at: str) -> None:
    """Nasby is still there a good while after Immich or the drive had gone: then that's what was wrong, and the person goes on with it."""
    with contextlib.suppress(Exception), db.connect() as c:
        st = status(c, by)
        if st and st["state"] == "stopped" and st["at"] == at:
            db.set_state(c, f"{STATUS}:{by}", json.dumps({**st, "stays": True}))


_queue: list[str] = []                          # whose goes on once it's their turn


def _go_on(its: list[str]) -> None:
    """One after the other, each as it is when its turn comes: somebody can have stopped or forgotten it meanwhile, or gone on with it."""
    for by in its:
        with importer._lock:
            try:
                with db.connect() as c:
                    _settled(c)
                    with _mine_lock:            # (or a Stop at this very moment would be for nobody)
                        st, kept = status(c, by), _kept(by)
                        if by not in _queue:
                            continue
                        _queue.remove(by)
                        if not st or not kept or not _waits(st):
                            continue
                        far = _far(c, kept["who"])
                        tries = 0 if far > st.get("far", -1) else st.get("tries", 0) + 1
                        if tries >= 2:          # a photo that Nasby goes down over would make it start over for ever
                            st.update(tries=tries, reason="restart", message="Nasby restarted twice without another photo having come, so it doesn't go on by itself. What came stays")
                            _save(c, st)
                            continue
                        _stop.clear()
                        db.set_state(c, STOP, None)
                        st = {**_begun("running", kept, st["name"], st["into"], "Going on after the restart"), "far": far, "tries": tries}
                        _save(c, st)
                    _run(c, st, kept, False, (accounts.by_key(c, by) or accounts.OWNER)["name"], again=True)
            except Exception as e:
                log.warning("couldn't go on with an import from Immich: %s", type(e).__name__, exc_info=True)


# ---------------------------------------------------------------- the job
def _account(c, kept: dict[str, Any]) -> dict[str, Any]:
    """Whose the photos become, as the account is now: one that's gone, turned off, or no Admin any more, ends the import it started."""
    u, by = accounts.by_key(c, kept["who"]), accounts.by_key(c, kept["by"])
    if not u or not by or not accounts.runs_it(by) or kept["by"] not in ("owner", kept["who"]):
        raise Halt("account", "The account it was for, or the one that started it, may not do this any more")
    return u


def _usual(u: dict[str, Any]) -> str:
    home = accounts.home_of(u)
    return f"{home}/{FOLDER}" if home else FOLDER


@contextlib.contextmanager
def _as(u: dict[str, Any]) -> Iterator[None]:
    tok = accounts.CURRENT.set(u)
    try:
        yield
    finally:
        accounts.CURRENT.reset(tok)


def _goes(c, into: str) -> str:
    """The folder, when the account may add photos there and Nasby lists them."""
    if not into.strip("/ "):
        raise HTTPException(400, "Pick a folder for the photos")
    rel, full = photo_backup._may_go(c, into)
    if not rel:
        raise HTTPException(400, "Pick a folder for the photos")
    if not os.path.isdir(full):
        files._no_lock_left(c, rel)
    if not files._scans_keep(c, posixpath.join(rel, "x.jpg")):
        raise HTTPException(400, "Nasby leaves that folder out of its lists, so the photos wouldn't be seen. Pick another one")
    return rel


def _wait_for(c, im: Immich, into: str, say: Callable[..., None]) -> None:
    """Until both are there, or for long enough: what's wrong then is said by the import itself."""
    end = time.monotonic() + PATIENCE
    while time.monotonic() < end:
        why = storage.not_there(c, into)
        if not why:
            try:
                im._ask("GET", "/api/users/me").close()
                return
            except Odd as e:
                if e.code < 500:
                    return
            except requests.RequestException:
                pass
        say(f"Waiting to go on. {why or 'Immich doesn\'t answer yet'}", now=True)
        for _ in range(25):
            say()
            time.sleep(0.2)


def _folders(c, who: str, what: str, folders: list[str]) -> None:
    with c.transaction():
        c.execute("DELETE FROM immich_folders WHERE who = %s AND what = %s", (who, what))
        for f in dict.fromkeys(folders):
            c.execute("INSERT INTO immich_folders (who, folder, what) VALUES (%s, %s, %s)", (who, f, what))


def _for_a_count(message: str) -> str:
    """A count copies nothing, so nothing came and nothing goes on."""
    return message.replace("What came stays. Go on once", "Count again once").replace(". What came stays", ". Nothing was copied")


def _run(c, st: dict[str, Any], kept: dict[str, Any], count: bool, by: str, again: bool = False) -> None:
    with tasks.running("import", "Counting what's in Immich" if count else "Photos from Immich"):
        _work(c, st, kept, count, again)
    if not count:
        if st["reason"] in ("away", "drive"):
            t = threading.Timer(PATIENCE, _stays, (st["by"], st["at"]))
            t.daemon = True
            t.start()
        tasks.done("import", 1)
        activity.log("system", f"Import from Immich for {st['name']}: {st['message']}", conn=c, who=by)


def _work(c, st: dict[str, Any], kept: dict[str, Any], count: bool, again: bool = False) -> None:
    """One count or one import, from its beginning to how it ended. `again`: by itself, after a restart."""
    last = 0.0

    def say(message: str = "", now: bool = False) -> None:
        nonlocal last
        if _stop.is_set():
            raise Halt("you", "Stopped. What came stays")
        if message:
            st["message"] = message
        if now or time.monotonic() - last > 1:
            last = time.monotonic()
            _save(c, st)
    try:
        u = _account(c, kept)
        with _as(u), contextlib.ExitStack() as lines:
            try:
                targets.check(kept["url"])
            except targets.BadTarget as e:
                raise Halt("away", str(e)) from None
            key = kept["key"]
            if key is None:         # the one in Settings, for as long as that's for the same address
                config.refresh(c)
                key = config.IMMICH_API_KEY if kept["who"] == "owner" and targets.same(kept["url"], config.IMMICH_URL) else ""
            if not key:
                raise Halt("refused", "There's no key for that address any more. Enter it again")
            into = kept["into"] or _usual(u)
            st["into"] = into
            im = lines.enter_context(Immich(kept["url"], key, _stop.is_set))
            turn = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S.%f}"
            if again:
                _wait_for(c, im, into, say)
            if not count:
                lines.enter_context(_alone(c, say))
                _cut_off(c)
            here, mine = _count(c, im, st, kept, turn, into, say)
            n = st["counts"]
            kept["unsure"] = [x["folder"] for x in n["unsure"]]
            _renew(kept)
            _folders(c, kept["who"], "unsure", kept["unsure"])
            if count:
                unsure = sum(x["n"] for x in n["unsure"])
                st.update(state="counted", message=f"{n['photos']:,} photos and {n['videos']:,} videos in Immich. To come: {n['new']:,}. Here already: "
                                                   f"{n['here'] + n['came']:,}. " + (f"Of those to come, {unsure:,} may be here already, in a folder that could also be Immich's own. " if unsure else "")
                                                   + "Nothing was copied or changed")
            else:
                if here.immichs(posixpath.join(into, "x.jpg")):
                    raise Halt("folder", f"{into} is in Immich's own storage, which goes when Immich does. Pick another folder")
                need = n["need"] - sum(x["bytes"] for x in n["unsure"] if x["folder"] in here.mine)
                if need + SPARE > n["free"] - photo_backup.Room(c, phones=True).needed(os.path.join(files._root(), into)):
                    raise Halt("full", f"It needs {need / 1e9:.1f} GB and the NAS has {n['free'] / 1e9:.1f} GB free, of which 1 GB is to stay so, and what phones are sending needs room too. Nothing was copied")
                job = Copy(c, im, st, here, into, kept)
                job.all(kept, turn, say)
                job.albums(mine, say)
                st.update(state="done", message=_ending(st))
                if not st["problem_total"]:             # it has done what it was given for
                    _forget(kept["by"])
    except Halt as e:
        st.update(state="failed" if count else "stopped", reason=e.reason, message=_for_a_count(e.message) if count else e.message)
    except HTTPException as e:
        st.update(state="failed" if count else "stopped", reason="folder", message=str(e.detail))
    except Exception as e:
        log.exception("the import from Immich ended: %s", type(e).__name__)
        st.update(state="failed" if count else "stopped", reason="nasby", message="Something went wrong in Nasby, and its log says what. " + ("Nothing was copied" if count else "What came stays"))
    _save(c, st)
    if st["reason"] == "account":
        ended(c)


def _begin(c, request: Request, body: dict[str, Any], count: bool) -> dict[str, Any]:
    kept, u = _asked(c, body)
    with _as(u):
        into = _goes(c, kept["into"] or _usual(u))
    by = accounts.current()["name"]
    importer.take_turn()
    try:
        _stop.clear()
        db.set_state(c, STOP, None)
        _keep(kept)
        _folders(c, kept["who"], "mine", kept["mine"])
        st = _begun("counting" if count else "running", kept, _name(c, u), into, "Asking Immich what's there")
        st["far"] = _far(c, kept["who"])
        _save(c, st)

        def go() -> None:
            try:
                with db.connect() as conn:
                    _run(conn, st, kept, count, by)
            finally:
                importer._lock.release()
        threading.Thread(target=go, name="immich-import", daemon=True).start()
    except Exception:
        importer._lock.release()
        raise
    if not count:
        activity.log("system", f"Started importing photos from Immich for {st['name']}", request)
    return {"ok": True}


# ---------------------------------------------------------------- API
def _admin() -> None:
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner and Admins can import")


def _name(c, u: dict[str, Any]) -> str:
    if u["role"] == "owner":
        return accounts.owner_profile(c)["name"] or "Owner"
    return u.get("display") or u["name"]


def _asked(c, body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Which Immich, whose key, and for whom. What isn't said is as it was for the last count or import that this account started, as long as that's
    kept, or else as in Settings. "connected": true is the one in Settings, whatever was typed before."""
    last, connected = _kept(me()), body.get("connected") is True
    who = body.get("who") or (last["who"] if last and not connected else me())
    if not isinstance(who, str) or not re.fullmatch(r"owner|user:[0-9]{1,18}", who):
        raise HTTPException(400, "Pick whose photos they become")
    if who != me() and not accounts.is_owner():
        raise HTTPException(403, "You can import for yourself. For somebody else, the owner does it")
    u = accounts.by_key(c, who)
    if not u:
        raise HTTPException(404, "That account isn't there any more, or it's turned off")
    url, key = config._url(body.get("url")), body.get("key")
    for v in (body.get("url"), key, body.get("into")):
        if v is not None and (not isinstance(v, str) or len(v) > 2000):
            raise HTTPException(400, "That isn't an address, a key or a folder")
    if last and last["who"] != who:
        last = None
    into = body.get("into") if "into" in body else last["into"] if last else None
    used = last.get("used") if last else None
    said: dict[str, list[str]] = {"unsure": list(last.get("unsure") or []) if last else [], "mine": [], "brought": []}
    for r in c.execute("SELECT folder, what FROM immich_folders WHERE who = %s ORDER BY folder", (who,)):
        said[r["what"]].append(r["folder"])
    theirs = list(last["mine"]) if last and "mine" in last else said["mine"]
    if (mine := body.get("mine")) is not None:
        if not isinstance(mine, list) or not all(isinstance(f, str) for f in mine):
            raise HTTPException(400, "That isn't a list of folders")
        if not {*mine} <= {*said["unsure"], *said["mine"], *theirs}:
            raise HTTPException(400, "Only folders that the count named can be said to be yours. Count again")
        theirs = list(dict.fromkeys(mine))
    saved = config.IMMICH_URL if accounts.is_owner() and who == "owner" and config.IMMICH_API_KEY else ""        # the key in Settings is the owner's: their photos, and nobody else's to have
    if who != me() and accounts.is_owner() and config.IMMICH_API_KEY and not key and (connected or not (last and last["key"])):
        raise HTTPException(400, "Enter the address and a key of theirs: the key in Settings is for your own photos")
    if connected:
        if not saved:
            raise HTTPException(400, "There's no Immich in Settings that you could use. Enter its address and a key")
        url, key, last = saved, None, None
    url = url or (last["url"] if last else saved)
    if not url:
        raise HTTPException(400, "Enter the address of Immich")
    try:
        targets.check(url)
        if not targets.can_be(url):
            raise targets.BadTarget("That isn't an address Nasby can use. It should look like http://192.168.1.20:2283")
    except targets.BadTarget as e:
        raise HTTPException(400, str(e)) from None
    key = (key or "").strip() or None
    if key and not re.fullmatch(r"[\x21-\x7e]+", key):
        raise HTTPException(400, BAD_KEY)
    if not key:
        if last and last["key"] and targets.same(url, last["url"]):
            key = last["key"]
        elif not (saved and targets.same(url, saved)):
            raise HTTPException(400, "Enter the API key for this address")
    return {"url": url, "key": key, "who": who, "into": (into or "").strip("/ ") or None, "by": me(), "mine": theirs, "unsure": said["unsure"], "used": used}, u


@router.get("/api/import/immich")
def get_immich():
    _admin()
    with db.connect() as c:
        now, owner = settle(c), accounts.is_owner()
        whose = [accounts.OWNER, *(u for r in c.execute("SELECT id FROM users ORDER BY name").fetchall() if (u := accounts.by_key(c, f"user:{r['id']}")))] \
            if owner else [accounts.current()]
        # Each sees what they started themselves. The owner also an Admin's, while it runs: they can stop it
        st, shown = now if now and (owner or now["by"] == me()) and me() not in _queue else status(c, me()), None
        if st and st["by"] in _queue and _waits(st):
            st = {**_begun("running", _kept(me()) or {**st, "url": st["url"]}, st["name"], st["into"], NEXT), "at": st["at"]}
        if st:
            kept = _kept(me()) if st["by"] == me() else None
            shown = {**{k: v for k, v in st.items() if k not in ("by", "far", "tries", "stays")}, "key_kept": bool(kept and kept["key"]),
                     "can_go_on": st["state"] == "stopped" and bool(kept) and (st["reason"] != "refused" or bool(st["missing"])),
                     # (photos that are still there, each once. What's for one that's gone is cleared away when the worker gets to it)
                     **c.execute("""SELECT count(DISTINCT i.id) FILTER (WHERE a.known IS NOT NULL) AS waiting_details,
                                           count(DISTINCT i.id) FILTER (WHERE a.faces IS NOT NULL AND i.kind = 'image') AS waiting_faces
                                    FROM immich_assets a JOIN items i ON i.id = a.item_id WHERE a.who = %s AND (a.known IS NOT NULL OR a.faces IS NOT NULL)""", (st["who"],)).fetchone(),
                     **c.execute("""SELECT count(DISTINCT m.person) AS people_here FROM immich_people m JOIN people p ON p.id = m.person_id AND p.name IS NOT NULL
                                    WHERE m.who = %s AND EXISTS (SELECT 1 FROM faces f WHERE f.person_id = p.id)""", (st["who"],)).fetchone(),
                     "faces_off": not config.FACES or not faces.available()}
            shut = locked.folders(c)            # one that was locked since the count isn't named any more, to nobody
            shown["mine"] = [f for f in st["mine"] if not locked.is_locked(c, f, shut)]
            if st["counts"]:
                shown["counts"] = {**st["counts"], "unsure": [x for x in st["counts"]["unsure"] if not locked.is_locked(c, x["folder"], shut)]}
        return {"connected": config.IMMICH_URL if owner and config.IMMICH_URL and config.IMMICH_API_KEY else None,
                "accounts": [{"who": "owner" if u["role"] == "owner" else f"user:{u['id']}", "name": _name(c, u), "into": _usual(u)} for u in whose],
                "busy": importer._lock.locked(), "status": locked.unsaid(c, shown)}


@router.post("/api/import/immich/count")
def count(request: Request, body: dict = Body(...)):
    """What an import would bring, and what not: {"url", "key", "who", "into"}, each of which can be left out (_asked). Copies nothing."""
    _admin()
    with db.connect() as c:
        return _begin(c, request, body, True)


@router.post("/api/import/immich/start")
def start(request: Request, body: dict = Body(...)):
    """Copies what isn't here yet. With nothing said it's the one that was counted, or goes on with the one that stopped."""
    _admin()
    with db.connect() as c:
        return _begin(c, request, body, False)


@router.post("/api/import/immich/cancel")
def cancel():
    _admin()
    with db.connect() as c:
        with _mine_lock:
            st = status(c, me()) if me() in _queue else None
            if st and _waits(st):               # it hasn't begun yet
                _queue.remove(me())
                st.update(reason="you", message="Stopped. What came stays")
                _save(c, st)
                return {"ok": True}
        if now := settle(c):
            if not accounts.is_owner() and now["by"] != me():
                raise HTTPException(409, "Somebody else started that import")
            db.set_state(c, STOP, now["by"])
            _stop.set()
    return {"ok": True}


@router.post("/api/import/immich/forget")
def forget():
    """This account's key goes, and the list of what hasn't come. What came is still known, so it doesn't come a second time."""
    _admin()
    with db.connect() as c:
        now, st = settle(c), status(c, me())
        with _mine_lock:
            waiting = me() in _queue
            if now and (now["by"] == me() or st and st["who"] == now["who"] and not waiting):
                raise HTTPException(409, "Stop it first")
            if waiting:
                _queue.remove(me())
            _forget(me())
        if st:
            if not now or st["who"] != now["who"]:          # (or they are on the list of the one that's running)
                c.execute("DELETE FROM immich_assets WHERE who = %s AND state NOT IN ('done', 'there', 'part', 'came')", (st["who"],))
            db.set_state(c, f"{STATUS}:{me()}", None)
    return {"ok": True}
