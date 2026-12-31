"""Photos and videos from Immich, and the map."""
import json
import logging
import os
import re
import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from PIL import Image

from .. import accounts, extract, marks, media_text, memo, prefs, thumbs
from ..connectors import immich
from .common import LIVE_STILL, MEDIA, _csv, _endings, _like_prefix, _live_halves, _live_pairs, _taken_said, _taken_sql, conn

log = logging.getLogger("nasby.api")

router = APIRouter()

UNDATED = "undated"
MONTH = r"^([1-9]\d{3}-(0[1-9]|1[0-2])|undated)$"

# ---------------------------------------------------------------- photos & videos (Immich)
@router.get("/api/immich/video/{asset_id}")
def immich_video(asset_id: str, request: Request):
    """Streams Immich's playable version of a video, with seeking (Range) passed through."""
    if not immich.enabled() or not immich.valid_id(asset_id):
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

    def body():
        try:
            yield from up.iter_content(256 * 1024)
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
    if immich.enabled():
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
        files, text = memo.get(c, ("map", hide, immich.enabled(), sensitive.sql()), lambda: _map_files(c), stale=300, own=True)
    if not accounts.is_owner():                     # an account with its own folders sees only what's in them
        text = json.dumps([{k: v for k, v in f.items() if k != "path"} for f in accounts.visible(files)], separators=(",", ":"))
    return Response(f'{{"immich": {marks}, "files": {text}, "immich_error": {json.dumps(error)}}}', media_type="application/json")


def _map_files(c) -> tuple[list[dict[str, Any]], str]:
    from .. import sensitive
    hide = sensitive.hiding()                # they're left out at the end: a picture that's hidden still has its video
    rows = c.execute("SELECT id, name, kind, path, sensitive, meta->>'geo:lat' AS lat, meta->>'geo:long' AS lon, CASE WHEN kind = 'track' THEN meta->'track' END AS track "
                     "FROM items WHERE meta ? 'geo:lat' AND meta ? 'geo:long' LIMIT 50000").fetchall()
    skip_photos = immich.enabled()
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
    # A Live Photo is one pin, the photo's, as it's one picture in Photos: the few seconds of video that a photo with
    # a pin plays have none of their own, also when the photo is one the account hides. A video whose photo has no
    # place keeps its pin: it's the one there is. (A few thousand at a time: each is looked for on the NAS by its name.)
    halves: set[int] = set()
    for at in range(0, len(pins), 5000):
        halves |= {r["live_id"] for r in _live_pairs(c, [r for r, _ in pins[at:at + 5000]]) if "live_id" in r}
    files = [f for r, f in pins if f["id"] not in halves and not (hide and r["sensitive"])]
    return files, json.dumps([{k: v for k, v in f.items() if k != "path"} for f in files], separators=(",", ":"))


# ---------------------------------------------------------------- photos (Immich)
def _kind(kind):
    return {"photos": "IMAGE", "videos": "VIDEO"}.get(kind)


@router.get("/api/photos")
def photos(q: str = "", kind: str = ""):
    if not immich.enabled():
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
    if not immich.enabled():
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
    if not immich.enabled():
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


def _nas_where(kind: str, screenshots: int, exclude: str, favorites: int = 0, archived: int = 0) -> tuple[str, list[Any]]:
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
    none, as with an iPhone's HEIC, if that has been made. Else nothing: the page finds out as it shows it."""
    more = {r["id"]: r for r in c.execute(f"""
        SELECT id, {_taken_said()} AS taken, meta->>'Length' AS length, meta->>'Resolution' AS resolution, meta->>'tiff:ImageWidth' AS w,
               meta->>'tiff:ImageLength' AS h, meta->>'tiff:Orientation' AS turned FROM items WHERE id = ANY(%s)""", ([r["id"] for r in rows],))}
    for r in rows:
        d = more[r["id"]]
        w, h, turned, size = d["w"], d["h"], d["turned"], d["resolution"]
        r.update(taken=d["taken"], length=d["length"] if r["kind"] == "video" else None, ratio=None)
        if size and (m := re.match(r"(\d{1,6})×(\d{1,6})", size)):
            w, h, turned = m[1], m[2], None
        if w and h and w.isdecimal() and h.isdecimal() and int(w) and int(h):
            r["ratio"] = round(int(h) / int(w) if turned in ("5", "6", "7", "8") else int(w) / int(h), 3)
        elif small := thumbs.cached(r):
            try:
                with Image.open(small) as im:
                    r["ratio"] = round(im.width / im.height, 3)
            except (OSError, ValueError, ZeroDivisionError):
                pass
        del r["mtime"], r["ext"]


@router.get("/api/photos/nas/months")
def nas_months(kind: str = "", screenshots: int = 1, exclude: str = "", favorites: int = 0, archived: int = 0):
    """How many photos and videos the NAS's own Photos has in each month, newest first: what a page of them is laid out by
    before they're there, and jumps through. A Live Photo is one. `favorites` and `archived` as in nas_timeline."""
    where, params = _nas_where(kind, screenshots, exclude, favorites, archived)

    def count(c) -> list[dict[str, Any]]:
        # From one month there are photos in to the next, each found through the index by date. To work out every photo's month
        # took seconds, but favorites and the archive are few: from month to month everything between them was passed over. Those short videos of Live Photos that the timeline leaves out are found in one go (as _live_halves
        # finds them, for a page), and counted off.
        taken = _taken_sql()
        # A file name's own ending is cut off by its length: both have one, of four letters and the dot
        rows = c.execute(f"""SELECT date_trunc('month', {taken}) AS m, count(*) AS n FROM items WHERE {where} AND {taken} IS NOT NULL
                             GROUP BY 1 ORDER BY 1 DESC""", params).fetchall() if favorites or archived else c.execute(f"""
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
        if kind != "photos":
            # The database takes these videos for one or two, and then compares each with every photo: seconds, with some
            # thousands of files. Until this transaction ends it may only match them all in one pass
            c.execute("SET LOCAL enable_nestloop = off")
            for r in c.execute(f"""
                    WITH half AS (
                        SELECT DISTINCT ON (s.id) v.id FROM items s JOIN items v ON left(v.path, -4) = left(s.path, -length(s.ext))
                        WHERE s.kind = 'image' AND s.ext = ANY(%s) AND right(s.path, length(s.ext)) IN (s.ext, upper(s.ext))
                          AND v.kind = 'video' AND right(v.path, 4) IN ('.mov', '.MOV', '.mp4', '.MP4') AND (v.size IS NULL OR v.size < 50000000)
                          AND coalesce(v.meta->>'Length', '0:00') LIKE '0:0%%' AND (coalesce(s.sensitive, false) OR NOT coalesce(v.sensitive, false))
                        ORDER BY s.id, lower(v.path), v.path)
                    SELECT date_trunc('month', {taken}) AS m, count(*) AS n FROM items
                    WHERE id IN (SELECT id FROM half) AND {where} GROUP BY 1""", [sorted(LIVE_STILL), *params]):
                n[f"{r['m']:%Y-%m}".zfill(7) if r["m"] else UNDATED] -= r["n"]
        return [{"month": m, "n": k} for m, k in n.items() if k > 0]

    with conn() as c, c.transaction():
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return {"months": memo.get(c, ("photo-months", where, tuple(map(str, params)), marks.version(c)), lambda: count(c), stale=20, own=True)}


@router.get("/api/photos/nas")
def nas_timeline(page: int = Query(1, ge=1, le=10_000), kind: str = "", screenshots: int = 1, exclude: str = "", favorites: int = 0, archived: int = 0,
                 month: str = Query("", pattern=f"{MONTH}|^$"), after: str = Query("", max_length=60)):
    """Photos and videos on the NAS itself, newest first by when they were taken: for Photos without
    Immich, or when its options say to show the NAS's own. A Live Photo is one thing here, as in Immich:
    the photo, which carries its short video's id. What this account archived is left out, or with `archived` it's all there
    is; `favorites` keeps to those.

    Asked for by month, it answers with that month's alone, up to IN_A_MONTH of them, and `after`: what to send along for the
    rest. That says where the last one stood and not how many came before, so what's added or goes meanwhile moves nothing."""
    size, (ahead, far) = (IN_A_MONTH, (IN_A_MONTH * 2, IN_A_MONTH * 48)) if month else (120, NAS_READS)
    where, params = _nas_where(kind, screenshots, exclude, favorites, archived)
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
        # Without the Live Photos' videos a page can be left with little or nothing: nearly every video from a phone is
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
        _live_pairs(c, items)
        rest = None
        if month and more and last:
            stood = c.execute(f"SELECT {taken} AS t FROM items WHERE id = %s", (last["id"],)).fetchone()["t"]
            rest = f"{stood.isoformat() if stood else '-'}~{last['id']}"
        _details(c, items)
        marks.put(c, items)
    if month:
        return {"items": items, "next": None, "after": rest}
    return {"items": items, "next": page if more else None}


@router.get("/api/immich/asset/{asset_id}")
def immich_asset(asset_id: str):
    if not immich.enabled() or not immich.valid_id(asset_id):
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
    if not immich.enabled() or size not in ("thumbnail", "preview") or not immich.valid_id(asset_id):
        raise HTTPException(404)
    _hidden(asset_id)
    try:
        data, ctype = immich.thumbnail_sized(asset_id, size)
    except Exception:
        # No thumbnail from Immich. For a video, make one from its original (any format ffmpeg reads)
        out = thumbs.immich_video_frame(asset_id) if kind == "video" else None
        if not out:
            raise HTTPException(404)
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})
