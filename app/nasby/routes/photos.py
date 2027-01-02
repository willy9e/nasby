"""Photos and videos from Immich, and the map."""
import json
import logging
import os
import re
import time
from datetime import datetime
from typing import Any, NamedTuple

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from PIL import Image

from .. import accounts, extract, marks, media_text, memo, places, prefs, thumbs
from ..connectors import immich
from .common import MEDIA, _csv, _endings, _every_part, _gear, _like_prefix, _no_nul, _live_halves, _live_pairs, _Parts, _edit_versions, _photo_map, _short, _taken_said, _taken_sql, conn, photo_filters

log = logging.getLogger("nasby.api")

router = APIRouter()

UNDATED = "undated"
MONTH = r"^([1-9]\d{3}-(0[1-9]|1[0-2])|undated)$"

# ---------------------------------------------------------------- photos & videos (Immich)
@router.get("/api/immich/video/{asset_id}")
def immich_video(asset_id: str, request: Request):
    """Streams Immich's playable version of a video, with seeking (Range) passed through."""
    if not immich.shown() or not immich.valid_id(asset_id):
        raise HTTPException(404)
    _hidden(asset_id)
    try:
        up = immich.video_stream(asset_id, request.headers.get("range"))
    except Exception:
        raise HTTPException(502, "Couldn't reach Immich")
    if up.status_code not in (200, 206):
        up.close()
        raise HTTPException(404 if up.status_code == 404 else 502)
    headers = {k: up.headers[k] for k in ("Content-Length", "Content-Range", "Accept-Ranges") if k in up.headers}
    headers.setdefault("Accept-Ranges", "bytes")
    headers["Cache-Control"] = "private, no-cache"

    who = accounts.current()

    def body():
        try:
            for piece in up.iter_content(256 * 1024):
                if not immich.allowed(who):         # closed to the others while it was playing
                    return
                yield piece
        finally:
            up.close()
    return StreamingResponse(body(), status_code=up.status_code, headers=headers,
                             media_type=up.headers.get("Content-Type", "video/mp4"))


def _hidden(asset_id: str) -> None:
    """A sensitive photo, for an account that hides them, isn't there."""
    from .. import sensitive
    if sensitive.hiding():
        with conn() as c:
            sensitive.check_asset(c, asset_id)


# ---------------------------------------------------------------- map
def _coord(v, lim):
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return round(f, 6) if -lim <= f <= lim else None


# Immich's pins as last written out: the list they were written from, which of them were marked, the text
_immich_json: tuple[Any, frozenset[str], str] = (None, frozenset(), "[]")


@router.get("/api/map/points")
def map_points():
    """Geotagged things: Immich photos/videos, plus NAS files whose metadata has GPS
    (files in your photo folders are left to Immich so they don't show twice). A sensitive one
    carries "sensitive": true, so a page that blurs them knows which; the others don't have the key."""
    global _immich_json
    from .. import memo, sensitive
    hide = bool(sensitive.hiding())
    marks, error = "[]", None
    if immich.shown():
        try:
            got = immich.map_markers()
            with conn() as c:
                bad = frozenset(r["asset_id"] for r in c.execute("SELECT asset_id FROM immich_sensitive WHERE sensitive"))
            if hide:
                marks = json.dumps([m for m in got if m["id"] not in bad], separators=(",", ":"))
            else:                                   # the same list for ten minutes: written out once, and again when a mark changes
                if _immich_json[0] is not got or _immich_json[1] != bad:
                    _immich_json = (got, bad, json.dumps([{**m, "sensitive": True} if m["id"] in bad else m for m in got], separators=(",", ":")))
                marks = _immich_json[2]
        except Exception as e:
            error = f"Couldn't get map data from Immich ({type(e).__name__})"
    with conn() as c:
        # Worked out once and kept until files change (or five minutes after), already written out: with
        # tens of thousands of photos, finding them and writing them out is the slow part of opening the Map.
        # The five minutes are for what the worker files meanwhile. A photo someone has just trashed, moved or
        # marked through the web is not to show where it was (own).
        files, text = memo.get(c, ("map", hide, immich.shown(), sensitive.sql()), lambda: _map_files(c), stale=300, own=True)
    if not accounts.is_owner():                     # an account with its own folders sees only what's in them
        text = json.dumps([{k: v for k, v in f.items() if k != "path"} for f in accounts.visible(files)], separators=(",", ":"))
    return Response(f'{{"immich": {marks}, "files": {text}, "immich_error": {json.dumps(error)}}}', media_type="application/json")


def _map_files(c) -> tuple[list[dict[str, Any]], str]:
    from .. import sensitive
    hide = sensitive.hiding()                # they're left out at the end: a picture that's hidden still has its video
    rows = c.execute("SELECT id, name, kind, path, sensitive, meta->>'geo:lat' AS lat, meta->>'geo:long' AS lon, CASE WHEN kind = 'track' THEN meta->'track' END AS track "
                     "FROM items WHERE meta ? 'geo:lat' AND meta ? 'geo:long' LIMIT 50000").fetchall()
    skip_photos = immich.shown()
    pins = []
    for r in rows:
        lat, lon = _coord(r["lat"], 90), _coord(r["lon"], 180)
        if lat is None or lon is None or (lat == 0 and lon == 0):
            continue
        if skip_photos and r["kind"] in ("image", "video") and extract.in_photo_folder(r["path"]):
            continue
        f = {"id": r["id"], "lat": lat, "lon": lon, "name": r["name"], "kind": r["kind"], "folder": os.path.dirname(r["path"]), "path": r["path"]}
        if isinstance(r.get("track"), list) and len(r["track"]) > 1:
            f["track"] = r["track"]
        if r["sensitive"]:                          # said only of the marked ones: see map_points
            f["sensitive"] = True
        pins.append((r, f))
    # A photo is one pin, as it's one picture in Photos: the parts of a photo with a pin (its few seconds of video, its RAW, its
    # edit) have none of their own, also when the photo is one the account hides. A video whose photo has no
    # place keeps its pin: it's the one there is. (A few hundred at a time: the database compares each
    # of them with each, and with five thousand that took ten times as long in all.)
    halves: set[int] = set()
    for at in range(0, len(pins), 250):
        parts = _Parts(c, [r for r, _ in pins[at:at + 250] if r["kind"] in ("image", "video")])
        for r, f in pins[at:at + 250]:
            for kind, i in parts.of(r["path"]):
                halves.add(i)
                if kind == "edit":
                    f["edit_id"] = i
    _edit_versions(c, [f for _, f in pins])
    files = [f for r, f in pins if f["id"] not in halves and not (hide and r["sensitive"])]
    return files, json.dumps([{k: v for k, v in f.items() if k != "path"} for f in files], separators=(",", ":"))


# ---------------------------------------------------------------- photos (Immich)
def _kind(kind):
    return {"photos": "IMAGE", "videos": "VIDEO"}.get(kind)


@router.get("/api/photos")
def photos(q: str = "", kind: str = ""):
    if not immich.shown():
        return {"enabled": False, "results": []}
    try:
        with conn() as c:
            ending = _endings(c, q.strip())                  # ".heic": by the name. What it looks like, or a caption says, isn't asked
            caps = media_text.caption_search(c, q) if kind != "videos" and not ending else []
        smart = immich.ending_in(ending, kind=_kind(kind)) if ending else immich.smart_search(q, kind=_kind(kind))
        seen = {p["id"] for p in caps}
        from .. import sensitive
        with conn() as c:
            res = sensitive.mark_immich(c, caps + [p for p in smart if p["id"] not in seen])
        return {"enabled": True, "results": res}
    except Exception as e:
        log.warning("photo search failed: %s", e)
        return {"enabled": True, "results": [], "error": f"Couldn't search Immich ({type(e).__name__})"}


@router.get("/api/photos/timeline/months")
def photo_months(kind: str = ""):
    """How many photos and videos Immich's timeline has in each month, newest first."""
    if not immich.shown():
        return {"enabled": False, "months": []}
    from .. import sensitive
    try:
        gone: list[str] = []
        if sensitive.hiding():                      # what this account isn't shown isn't counted for it either
            with conn() as c:
                gone = [r["asset_id"] for r in c.execute("SELECT asset_id FROM immich_sensitive WHERE sensitive")]
        return {"enabled": True, "months": immich.months(_kind(kind), without=gone)}
    except Exception as e:
        log.warning("photo months failed: %s", e)
        return {"enabled": True, "months": [], "error": f"Couldn't reach Immich ({type(e).__name__})"}


@router.get("/api/photos/timeline")
def photo_timeline(page: int = Query(1, ge=1, le=10_000), kind: str = "", month: str = Query("", pattern=f"{MONTH}|^$"),
                   after: str = Query("", pattern=r"^\d{0,5}$")):
    """Immich's timeline, newest first. By month: that month's alone, and `after` is what to send along for the rest of it."""
    if not immich.shown():
        return {"enabled": False, "items": [], "next": None}
    try:
        res = immich.in_month(month, int(after or 1), kind=_kind(kind)) if month else immich.timeline(page, kind=_kind(kind))
        ids = [a["id"] for a in res["items"]]
        if ids:
            with conn() as c:
                caps = {r["asset_id"]: r["caption"] for r in c.execute(
                    "SELECT asset_id, caption FROM photo_captions WHERE asset_id = ANY(%s)", (ids,))}
            for a in res["items"]:
                a["caption"] = caps.get(a["id"])
            from .. import sensitive
            with conn() as c:
                res["items"] = sensitive.mark_immich(c, res["items"])
        return {"enabled": True, **res}
    except Exception as e:
        log.warning("photo timeline failed: %s", e)
        return {"enabled": True, "items": [], "next": None, "error": f"Couldn't reach Immich ({type(e).__name__})"}


# How many rows the NAS's own Photos reads at a time to fill one page of 120: a few pages ahead, then further. Whole
# pages, both of them. And for how many seconds it reads on: a request can't go on for as long as a slow NAS needs for
# a hundred thousand rows, as the iPhone app takes half a minute's silence for a NAS that's off.
NAS_READS, NAS_SECONDS = (2400, 24_000), 5.0


def _left_out(sent: str) -> list[str]:
    """The folders Photos is to leave out. Both apps send the account's own list of them (its option photos.exclude) as
    one text, with commas between them, and a folder can have a comma in its name. Sent just as that list is, it's taken
    from there. Otherwise it was changed on another device since, and is read the way the apps join such names (_csv)."""
    mine = prefs.mine("photos.exclude") if "," in sent else []
    return mine if sent == ",".join(mine) else _csv(sent, names=True)


def _nas_where(kind: str, screenshots: int, exclude: str, favorites: int = 0, archived: int = 0,
               wanted: dict[str, Any] | None = None) -> tuple[str, list[Any]]:
    """Which of the NAS's photos and videos this account's Photos shows. The months count with the same."""
    from .. import sensitive
    where = [{"videos": "kind = 'video'", "photos": "kind = 'image'"}.get(kind, MEDIA), "path NOT LIKE '\\_to\\_delete/%%'"]
    params: list[Any] = []
    if not screenshots:
        where.append("NOT (lower(name) ~ %s OR lower(path) ~ '(^|/)screen ?shots?/')")
        params.append(r"^(screenshot|screen shot|scr_)")
    for f in _left_out(exclude)[:50]:
        where.append("path NOT LIKE %s")
        params.append(_like_prefix(f.strip("/")))
    gear, gp = _gear(wanted or {})
    where, params = where + gear, params + gp
    mine, mp = marks.where(bool(favorites), bool(archived))
    sc, sp = accounts.scope_sql()
    return " AND ".join([*where, mine]) + sc + sensitive.sql(), [*params, *mp, *sp]


AFTER = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?|-)~(\d{1,18})")
IN_A_MONTH = 500            # photos in one reply, asked for by month


def _month(month: str) -> tuple[datetime | None, datetime | None]:
    """When a month begins, and the one after it (None after the last there is)."""
    if month == UNDATED:
        return None, None
    y, m = int(month[:4]), int(month[5:])
    return datetime(y, m, 1), None if (y, m) == (9999, 12) else datetime(y + m // 12, m % 12 + 1, 1)


def _details(c, rows: list[dict[str, Any]]) -> None:
    """When each was taken, and its shape as it's shown (width ÷ height), so that a page can make room for it before the picture
    is there; for a video its length too. The camera's own numbers, turned as it was held; the small picture's where it gave
    none, as with an iPhone's HEIC, if that has been made. Else nothing: the page finds out as it shows it. Of a photo that was
    edited it's the shape of its edit, which is what's shown: that can be cropped."""
    more = {r["id"]: r for r in c.execute(f"""
        SELECT id, path, name, ext, mtime, size, {_taken_said()} AS taken, meta->>'Length' AS length, meta->>'Resolution' AS resolution, meta->>'tiff:ImageWidth' AS w,
               meta->>'tiff:ImageLength' AS h, meta->>'tiff:Orientation' AS turned FROM items WHERE id = ANY(%s)""",
        ([i for r in rows for i in (r["id"], r.get("edit_id")) if i],))}
    for r in rows:
        d = more.get(r.get("edit_id")) or more[r["id"]]
        w, h, turned, size = d["w"], d["h"], d["turned"], d["resolution"]
        r.update(taken=more[r["id"]]["taken"], length=d["length"] if r["kind"] == "video" else None, ratio=None)
        if size and (m := re.match(r"(\d{1,6})×(\d{1,6})", size)):
            w, h, turned = m[1], m[2], None
        if w and h and w.isdecimal() and h.isdecimal() and int(w) and int(h):
            r["ratio"] = round(int(h) / int(w) if turned in ("5", "6", "7", "8") else int(w) / int(h), 3)
        elif small := thumbs.cached(d):
            try:
                with Image.open(small) as im:
                    r["ratio"] = round(im.width / im.height, 3)
            except (OSError, ValueError, ZeroDivisionError):
                pass
        del r["mtime"], r["ext"]


@router.get("/api/photos/nas/months")
def nas_months(kind: str = "", screenshots: int = 1, exclude: str = "", favorites: int = 0, archived: int = 0,
               rating: int = Query(0, ge=0, le=5), camera: str = "", lens: str = "", place: str = ""):
    """How many photos and videos the NAS's own Photos has in each month, newest first: what a page of them is laid out by
    before they're there, and jumps through. A photo with its clip, its RAW and its edit is one. The filters as in nas_timeline."""

    def count(c) -> list[dict[str, Any]]:
        # From one month there are photos in to the next, each found through the index by date. To work out every photo's month
        # took seconds, but favorites and the archive are few: from month to month everything between them was passed over (so too with one camera, lens, place or rating). The files
        # that the timeline leaves out as only a part of a photo are found in one go (as _live_halves finds them, for a page), and counted off.
        taken = _taken_sql()
        rows = c.execute(f"""SELECT date_trunc('month', {taken}) AS m, count(*) AS n FROM items WHERE {where} AND {taken} IS NOT NULL
                             GROUP BY 1 ORDER BY 1 DESC""", params).fetchall() if favorites or archived or wanted else c.execute(f"""
            WITH RECURSIVE months AS (
                (SELECT date_trunc('month', {taken}) AS m FROM items WHERE {where} AND {taken} IS NOT NULL ORDER BY {taken} DESC NULLS LAST, id DESC LIMIT 1)
                UNION ALL
                SELECT (SELECT date_trunc('month', {taken}) FROM items WHERE {where} AND {taken} < months.m ORDER BY {taken} DESC NULLS LAST, id DESC LIMIT 1)
                FROM months WHERE months.m IS NOT NULL)
            SELECT m, (SELECT count(*) FROM items WHERE {where} AND {taken} >= m AND {taken} < m + interval '1 month') AS n
            FROM months WHERE m IS NOT NULL""", [*params, *params, *params]).fetchall()
        n = {f"{r['m']:%Y-%m}".zfill(7): r["n"] for r in rows}
        if none := c.execute(f"SELECT count(*) AS n FROM items WHERE {where} AND {taken} IS NULL", params).fetchone()["n"]:
            n[UNDATED] = none
        for r in c.execute(f"""SELECT date_trunc('month', {taken}) AS m, count(*) AS n FROM items
                               WHERE id = ANY(%s::bigint[]) AND {where} GROUP BY 1""", [_every_part(c), *params]):
            n[f"{r['m']:%Y-%m}".zfill(7) if r["m"] else UNDATED] -= r["n"]
        return [{"month": m, "n": k} for m, k in n.items() if k > 0]

    with conn() as c, c.transaction():
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        wanted = photo_filters(c, rating, camera, lens, place)
        where, params = _nas_where(kind, screenshots, exclude, favorites, archived, wanted)
        return {"months": memo.get(c, ("photo-months", where, _short(params), marks.version(c)), lambda: count(c), stale=20, own=True)}


@router.get("/api/photos/nas")
def nas_timeline(page: int = Query(1, ge=1, le=10_000), kind: str = "", screenshots: int = 1, exclude: str = "", favorites: int = 0, archived: int = 0,
                 month: str = Query("", pattern=f"{MONTH}|^$"), after: str = Query("", max_length=60),
                 rating: int = Query(0, ge=0, le=5), camera: str = "", lens: str = "", place: str = ""):
    """Photos and videos on the NAS itself, newest first by when they were taken: for Photos without
    Immich, or when its options say to show the NAS's own. A photo that lies there as several files is one thing here, as in Immich:
    the photo, which carries the ids of its short video and of its edit. What this account archived is left out, or with `archived` it's all there
    is; `favorites` keeps to those. `rating` keeps to that many stars and up, `camera`, `lens` and `place` to those named (one or several).

    Asked for by month, it answers with that month's alone, up to IN_A_MONTH of them, and `after`: what to send along for the
    rest. That says where the last one stood and not how many came before, so what's added or goes meanwhile moves nothing."""
    size, (ahead, far) = (IN_A_MONTH, (IN_A_MONTH * 2, IN_A_MONTH * 48)) if month else (120, NAS_READS)
    with conn() as c:
        wanted = photo_filters(c, rating, camera, lens, place)
    where, params = _nas_where(kind, screenshots, exclude, favorites, archived, wanted)
    taken = _taken_sql()
    if month:
        since, to = _month(month)
        where += f" AND {taken} IS NULL" if since is None else f" AND {taken} >= %s" + (f" AND {taken} < %s" if to else "")
        params += [x for x in (since, to) if x]
        if after:
            at_ = AFTER.fullmatch(after)
            if not at_ or (at_[1] == "-") != (since is None):
                raise HTTPException(400, "That isn't a place in the timeline: leave `after` out to start the month over")
            try:
                was = datetime.fromisoformat(at_[1]) if since else None
            except ValueError:
                raise HTTPException(400, "That isn't a place in the timeline: leave `after` out to start the month over")
            where += f" AND ({taken}, id) < (%s, %s)" if was else " AND id < %s"
            params += [was, int(at_[2])] if was else [int(at_[2])]
        page = 1                    # of what's left of the month
    # What the camera wrote is read only for the few that are shown in the end (_details): to look at it for all that are
    # passed over took longer than all the rest
    sql = f"""SELECT id, name, kind, path, size, sensitive, mtime, ext FROM items WHERE {where}
              ORDER BY {taken} DESC NULLS LAST, id DESC LIMIT %s OFFSET %s"""
    with conn() as c, c.transaction():
        # Without what's only a part of a photo a page can be left with little or nothing: nearly every video from a phone is
        # one. It goes on into the pages after it until it's full, and `next` is the first one it didn't get to.
        # Right after a big copy from a phone, thousands of those videos stand in a row ahead of every photo, dated by
        # the day of the copy until they're read. Then it reads on, further at a time: a first page with nothing on it
        # is all that Home asks for. The files are still coming in then: read as they were at one moment, or each file
        # that's new since the last read moves the rest along, and a photo is there twice.
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        items: list[dict[str, Any]] = []
        last: dict[str, Any] | None = None
        more, reach, until = True, ahead, time.monotonic() + NAS_SECONDS
        while more and len(items) < size and (reach == ahead or time.monotonic() < until):
            rows = c.execute(sql, [*params, reach + 1, (page - 1) * size]).fetchall()
            for at in range(0, reach, size):
                if at % 600 == 0 or size > 120:     # a few pages' at once: much quicker than one page's at a time
                    if reach != ahead and time.monotonic() >= until:
                        break
                    halves = _live_halves(c, rows[at:at + max(600, size)])
                part = rows[at:at + size]
                items += [r for r in part if r["id"] not in halves]
                last = part[-1] if part else last
                page, more = page + 1, len(rows) > at + size
                if len(items) >= size or not more:
                    break
            reach = far
        _live_pairs(c, items, edits=True)
        rest = None
        if month and more and last:
            stood = c.execute(f"SELECT {taken} AS t FROM items WHERE id = %s", (last["id"],)).fetchone()["t"]
            rest = f"{stood.isoformat() if stood else '-'}~{last['id']}"
        _details(c, items)
        places.put(c, marks.put(c, items))
    if month:
        return {"items": items, "next": None, "after": rest}
    return {"items": items, "next": page if more else None}


MOST_NAMES = 50             # cameras, lenses or places offered as filters


class _Says(NamedTuple):
    """What a photo's files say that it's filtered by."""
    stars: int
    cameras: frozenset[str]
    lenses: frozenset[str]
    places: frozenset[tuple[str, str]]      # (value, name), as places.listing has them
    there: bool                             # it's in the place that's asked for

    def with_(self, other: "_Says") -> "_Says":
        return _Says(max(self.stars, other.stars), self.cameras | other.cameras, self.lenses | other.lenses, self.places | other.places, self.there or other.there)


def _says(r: dict[str, Any], order: dict[str, tuple[str, str, str]]) -> _Says:
    at: frozenset[tuple[str, str]] = frozenset()
    if r["town"]:
        value, name = places._value(r), places._name(r)
        order[value] = places._order(r)
        at = frozenset([(value, name)])
    return _Says(r["r"] or 0, frozenset(filter(None, [r["c"]])), frozenset(filter(None, [r["l"]])), at, r["there"])


def _by_gear(c, where: str, params: list[Any], there: list[int], order: dict[str, tuple[str, str, str]]) -> dict[_Says, int]:
    """How many of these photos there are with each rating, cameras, lenses and places. A photo's other files say some too, those
    that this account may see, and it counts as the filters find it (photo_filters). `there`: the files in the place asked for."""
    from .. import sensitive
    of = _photo_map(c)
    combos: dict[_Says, int] = {}
    # (Joined: asked of each row "is it in this long list", the database went through the list each time, for seconds)
    said = f"""star_rating(i.meta) AS r, camera_name(i.meta) AS c, lens_name(i.meta) AS l, p.town, p.region, p.country, w.id IS NOT NULL AS there"""
    joined = f"""LEFT JOIN photo_places p ON {places.SAME.format(i="i")} AND p.town IS NOT NULL
                 LEFT JOIN unnest(%s::bigint[]) w(id) ON w.id = i.id"""
    more: dict[int, _Says] = {}         # those with more files one by one, to add what their files say; the others counted by the database
    for r in c.execute(f"""SELECT h.id AS one, {said}, count(*) AS n
                           FROM (SELECT id, meta FROM items WHERE {where} AND id <> ALL(%s::bigint[])) i {joined}
                           LEFT JOIN unnest(%s::bigint[]) h(id) ON h.id = i.id GROUP BY 1, 2, 3, 4, 5, 6, 7, 8""",
                       [*params, list(of), there, list(set(of.values()))]):
        says = _says(r, order)
        if r["one"] is None:
            combos[says] = combos.get(says, 0) + r["n"]
        else:
            more[r["one"]] = says
    if more:
        sc, sp = accounts.scope_sql()
        for r in c.execute(f"""SELECT i.id, {said} FROM (SELECT id, meta FROM items WHERE id = ANY(%s::bigint[]) AND {MEDIA}{sc}{sensitive.sql()}) i {joined}""",
                           [list(of), *sp, there]):
            if (photo := of[r["id"]]) in more:
                more[photo] = more[photo].with_(_says(r, order))
        for says in more.values():
            combos[says] = combos.get(says, 0) + 1
    return combos


@router.get("/api/photos/filters")
def nas_filters(kind: str = "", screenshots: int = 1, exclude: str = "", favorites: int = 0, archived: int = 0,
                rating: int = Query(0, ge=0, le=5), camera: str = "", lens: str = "", place: str = ""):
    """What the NAS's own Photos can be filtered by, among the photos the timeline shows with the same parameters: ratings (n and
    up), cameras, lenses and places with how many photos each has, most first. Each list leaves out its own filter."""
    stars, cameras, lenses = rating, set(_csv(camera, names=True)[:50]), set(_csv(lens, names=True)[:50])
    named = _csv(_no_nul("place", place), names=True)[:50]
    where, params = _nas_where(kind, screenshots, exclude, favorites, archived)

    def count(c, there: list[int]) -> dict[str, Any]:
        ratings = dict.fromkeys("12345", 0)
        counted: tuple[dict, dict, dict] = ({}, {}, {})
        order: dict[str, tuple[str, str, str]] = {}
        own: set[str] = set()
        for says, n in _by_gear(c, where, params, there, order).items():
            if not n:
                continue
            fits = (says.stars >= stars, not cameras or bool(cameras & says.cameras), not lenses or bool(lenses & says.lenses), not named or says.there)
            but = lambda k: all(ok for j, ok in enumerate(fits) if j != k)          # noqa: E731
            if but(0):
                for s in range(1, says.stars + 1):
                    ratings[str(s)] += n
            # A town without a region is found by its name and country, and with it every town there that's called so
            at = dict(says.places)
            own.update(at)
            for value, name in says.places:
                at.setdefault(name, name)
            for k, have in enumerate((says.cameras, says.lenses, at), 1):
                if but(k):
                    for one in have:
                        key = (one, at[one]) if k == 3 else one
                        counted[k - 1][key] = counted[k - 1].get(key, 0) + n

        def top(d: dict, key) -> list:
            return sorted(d.items(), key=lambda x: (-x[1], key(x[0])))[:MOST_NAMES]
        return {"ratings": ratings,
                **{f: [{"name": k, "count": n} for k, n in top(d, lambda k: (k.lower(), k))] for f, d in zip(("cameras", "lenses"), counted)},
                "places": [{"name": name, "value": value, "count": n} for (value, name), n in
                           top({k: n for k, n in counted[2].items() if k[0] in own}, lambda k: order[k[0]])]}

    with conn() as c, c.transaction():
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        there = places.taken_in(named)
        key = ("photo-filters", where, _short(params), stars, tuple(sorted(cameras)), tuple(sorted(lenses)), bool(named), _short(there), marks.version(c))
        return memo.get(c, key, lambda: count(c, there), stale=20, own=True)


@router.get("/api/immich/asset/{asset_id}")
def immich_asset(asset_id: str):
    if not immich.shown() or not immich.valid_id(asset_id):
        raise HTTPException(404)
    _hidden(asset_id)
    try:
        a = immich.asset(asset_id)
    except Exception:
        raise HTTPException(502, "Couldn't reach Immich")
    from .. import sensitive
    with conn() as c:                               # as Photos' lists say it of each photo
        a["sensitive"] = bool(sensitive.immich_flags(c, [asset_id]))
    return a


@router.get("/api/immich/thumb/{asset_id}")
def immich_thumb(asset_id: str, size: str = "thumbnail", kind: str = ""):
    if not immich.shown() or size not in ("thumbnail", "preview") or not immich.valid_id(asset_id):
        raise HTTPException(404)
    _hidden(asset_id)
    try:
        data, ctype = immich.thumbnail_sized(asset_id, size)
    except Exception:
        # No thumbnail from Immich. For a video, make one from its original (any format ffmpeg reads)
        out = thumbs.immich_video_frame(asset_id) if kind == "video" else None
        if not out:
            raise HTTPException(404)
        return FileResponse(out, media_type="image/jpeg", headers=_kept_by_browser())
    return Response(content=data, media_type=ctype, headers=_kept_by_browser())


def _kept_by_browser() -> dict[str, str]:
    """The owner's browser keeps a thumbnail for a day. Anybody else's asks each time: they may be closed to it by then."""
    return {"Cache-Control": "private, max-age=86400" if accounts.is_owner() else "private, no-cache"}
