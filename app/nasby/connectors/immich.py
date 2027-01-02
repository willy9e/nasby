"""Immich: photo/video timeline, smart (CLIP) search, thumbnails, video playback and map markers.
Read-only.

Immich's API changes between releases; if something stops working after an Immich update,
check these endpoints in your version's API docs: /api/search/smart, /api/search/metadata,
/api/assets/{id}/thumbnail, /api/assets/{id}/video/playback, /api/map/markers.
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

import requests

from .. import config

ASSET_ID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
TYPES = {"IMAGE", "VIDEO"}


def enabled():
    return bool(config.IMMICH_URL and config.IMMICH_API_KEY)


def allowed(who=None):
    """Whether an account (this request's, or `who`) may be told anything of Immich's photos: every address that does asks
    here. They're the owner's alone until Settings opens them, as Immich knows nothing of the folders that are locked in
    Nasby, and its paths can't be matched to them. Never an account kept to folders, nor a sign-in on an Apple TV."""
    from .. import accounts
    u = who or accounts.current()
    if accounts.on_tv(u):
        return False
    return u["role"] == "owner" or bool(config.IMMICH_OTHERS and not u["folders"])


def shown(who=None):
    """Whether there's an Immich for this account. The worker, which works for nobody, asks enabled()."""
    return enabled() and allowed(who)


def valid_id(asset_id):
    return bool(ASSET_ID.match(asset_id or ""))


def _headers():
    return {"x-api-key": config.IMMICH_API_KEY, "Accept": "application/json"}


def _duration(d):
    """Video length as "1:05" (or "1:02:03"). Immich v3+ sends milliseconds as a number;
    older versions sent text like "0:01:05.123000". Anything else gives None."""
    if isinstance(d, bool) or d is None:
        return None
    if isinstance(d, (int, float)):
        total = int(round(d / 1000))
    else:
        m = re.match(r"^(\d+):(\d+):(\d+)", str(d))
        if not m:
            return None
        h, mi, s = (int(x) for x in m.groups())
        total = h * 3600 + mi * 60 + s
    if total <= 0:
        return None
    h, rem = divmod(total, 3600)
    mi, s = divmod(rem, 60)
    return f"{h}:{mi:02d}:{s:02d}" if h else f"{mi}:{s:02d}"


def _shutter(t):
    """Exposure time as people write it: 1/250, 0.5s, 2s."""
    try:
        v = float(str(t).split("/")[0]) / float(str(t).split("/")[1]) if "/" in str(t) else float(t)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if v <= 0:
        return None
    return f"1/{round(1 / v)}" if v < 0.5 else f"{v:g}s"


def _details(a):
    """What a photo's hover card shows: place, camera, settings, size. Only what Immich has."""
    x = a.get("exifInfo") or {}
    place = ", ".join(p for p in (x.get("city"), x.get("state"), x.get("country")) if p)
    make, model = (x.get("make") or "").strip(), (x.get("model") or "").strip()
    camera = model if make and model.lower().startswith(make.lower().split(" ")[0]) else " ".join(p for p in (make, model) if p)
    bits = []
    if x.get("fNumber"):
        bits.append(f"f/{float(x['fNumber']):g}")
    if _shutter(x.get("exposureTime")):
        bits.append(_shutter(x.get("exposureTime")))
    if x.get("iso"):
        bits.append(f"ISO {x['iso']}")
    if x.get("focalLength"):
        bits.append(f"{float(x['focalLength']):g}mm")
    w, h = x.get("exifImageWidth"), x.get("exifImageHeight")
    people = [p.get("name") for p in (a.get("people") or []) if p.get("name")]
    return {k: v for k, v in {
        "place": place or None, "camera": camera or None, "lens": (x.get("lensModel") or "").strip() or None,
        "settings": " · ".join(bits) or None,
        "dims": f"{w}×{h}" if w and h else None, "bytes": x.get("fileSizeInByte"),
        "people": people[:6] or None,
    }.items() if v}


def _ratio(a):
    """Width ÷ height as the photo is shown. The numbers in its details are the camera's, before it was turned upright."""
    x = a.get("exifInfo") or {}
    w, h = x.get("exifImageWidth"), x.get("exifImageHeight")
    if not (isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0):
        return None
    return round(h / w if str(x.get("orientation") or "") in ("5", "6", "7", "8", "90", "-90", "270") else w / h, 3)


def _asset(a):
    return {
        "id": a["id"],
        "name": a.get("originalFileName"),
        "type": a.get("type"),
        "taken": a.get("localDateTime") or a.get("fileCreatedAt"),
        "duration": _duration(a.get("duration")) if a.get("type") == "VIDEO" else None,
        # A Live Photo: the id of its short video clip, played on hover or press-and-hold.
        "live": a.get("livePhotoVideoId") if a.get("type") == "IMAGE" and valid_id(a.get("livePhotoVideoId")) else None,
        "url": f"{config.IMMICH_PUBLIC_URL}/photos/{a['id']}",
        "ratio": _ratio(a),
        "checksum": a.get("checksum"),          # the same photo uploaded twice has the same one
        **_details(a),
    }


def _search(kind, body):
    """POST /api/search/{kind}, asking only for what Immich's own timeline shows. That leaves out
    the hidden video half of each Live Photo, which has no thumbnail of its own. Immich versions
    before "visibility" existed may refuse the field, so ask again without it."""
    url = f"{config.IMMICH_URL}/api/search/{kind}"
    r = requests.post(url, json={**body, "visibility": "timeline", "withExif": True}, headers=_headers(), timeout=30)
    if r.status_code == 400:
        r = requests.post(url, json=body, headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json().get("assets") or {}


def _shown(items):
    """Drop assets Immich keeps out of its timeline: Live Photo motion clips (hidden, or linked
    from a photo's livePhotoVideoId), archived and locked ones. Covers older and newer Immich."""
    linked = {a.get("livePhotoVideoId") for a in items if a.get("livePhotoVideoId")}
    out = []
    for a in items:
        if a.get("id") in linked or a.get("isVisible") is False or a.get("isArchived") is True:
            continue
        if a.get("visibility") not in (None, "timeline"):
            continue
        out.append(a)
    return out


def smart_search(query, limit=60, kind=None):
    if not enabled() or not query:
        return []
    body = {"query": query, "size": limit}
    if kind in TYPES:
        body["type"] = kind
    assets = _search("smart", body)
    return [_asset(a) for a in _shown(assets.get("items") or [])]


def ending_in(endings, limit=60, kind=None):
    """Photos and videos whose file names end so (".heic"), newest first. Immich finds a part of a name anywhere in it."""
    if not enabled():
        return []
    out = {}
    for e in endings:
        body = {"originalFileName": e, "size": limit, "order": "desc"}
        if kind in TYPES:
            body["type"] = kind
        for a in _shown(_search("metadata", body).get("items") or []):
            if (a.get("originalFileName") or "").lower().endswith(tuple(endings)):
                out[a["id"]] = _asset(a)
    return sorted(out.values(), key=lambda a: a["taken"] or "", reverse=True)[:limit]


def timeline(page=1, size=120, kind=None):
    """Newest-first photos and/or videos via metadata search (works across recent Immich versions)."""
    if not enabled():
        return {"items": [], "next": None}
    body = {"page": page, "size": size, "order": "desc"}
    if kind in TYPES:
        body["type"] = kind
    assets = _search("metadata", body)
    nxt = assets.get("nextPage")
    return {"items": [_asset(a) for a in _shown(assets.get("items") or [])], "next": int(nxt) if nxt else None}


# ---- by month: the timeline can be jumped through
MONTHS_FOR = 120.0                          # seconds that the counts are kept: Immich isn't asked for them on each visit
_months: dict[str, tuple[float, dict[str, int]]] = {}
_where: dict[str, tuple[float, tuple[str, str] | None]] = {}      # when it was asked, and for a photo that's left out of a count: its month and its type


def _buckets() -> dict[str, int]:
    url, ask = f"{config.IMMICH_URL}/api/timeline/buckets", {"visibility": "timeline"}
    r = requests.get(url, params=ask, headers=_headers(), timeout=30)
    if r.status_code == 400:                # before 2.0 the size of a bucket had to be said, and "visibility" is from 1.133
        r = requests.get(url, params={**ask, "size": "MONTH"}, headers=_headers(), timeout=30)
    if r.status_code == 400:
        r = requests.get(url, params={"size": "MONTH", "isArchived": "false", "isTrashed": "false"}, headers=_headers(), timeout=30)
    r.raise_for_status()
    return {str(b["timeBucket"])[:7]: int(b["count"]) for b in r.json() or []}


def _videos() -> dict[str, int]:
    """The videos in each month. Immich counts only everything together, so they're read through, a thousand at a time."""
    out: dict[str, int] = {}
    page: int | None = 1
    while page and page <= 200:
        res = timeline(page, 1000, "VIDEO")
        for a in res["items"]:
            m = (a["taken"] or "")[:7]
            out[m] = out.get(m, 0) + 1
        page = res["next"]
    return out


def _counted(what: str, count) -> dict[str, int]:
    had = _months.get(what)
    if had and time.time() - had[0] < MONTHS_FOR:
        return had[1]
    n = count()
    _months[what] = (time.time(), n)
    return n


def _stands(asset_id: str) -> tuple[str, str] | None:
    """The month and the type of a photo in the timeline, or None for one that isn't in it."""
    known = _where.get(asset_id)
    if known and time.time() - known[0] < 3600:
        return known[1]
    try:
        a = asset(asset_id)
    except requests.HTTPError as e:
        if e.response is None or e.response.status_code not in (400, 404):
            raise
        a = {"hidden": True}                # Immich hasn't got it any more
    at = None if a.get("hidden") else ((a["taken"] or "")[:7], a["type"])
    _where[asset_id] = (time.time(), at)
    return at


def months(kind=None, without=()):
    """How many photos and videos are in each month, newest first: [{"month": "2026-12", "n": 214}]. `without` those with these
    ids, which this account isn't to know of."""
    key = f"{config.IMMICH_URL} "
    n = dict(_counted(key + "VIDEO", _videos) if kind == "VIDEO" else _counted(key + "all", _buckets))
    if kind == "IMAGE":
        for m, k in _counted(key + "VIDEO", _videos).items():
            n[m] = n.get(m, 0) - k
    with ThreadPoolExecutor(8) as pool:
        for at in pool.map(_stands, without):
            if at and kind in (None, at[1]):
                n[at[0]] = n.get(at[0], 0) - 1
    return [{"month": m, "n": k} for m, k in sorted(n.items(), reverse=True) if k > 0 and re.fullmatch(r"\d{4}-\d\d", m)]


def in_month(month, page=1, size=250, kind=None):
    """That month's photos and videos, newest first, and `after`: the page to ask for next. Immich looks for them by the moment
    they were taken and counts them by the day on the camera's clock. So it's asked for a day more at both ends, and what the
    camera says is of another month is left out here."""
    if not enabled() or month == "undated":
        return {"items": [], "next": None, "after": None}
    first = datetime(int(month[:4]), int(month[5:]), 1)
    body = {"page": page, "size": size, "order": "desc", "takenAfter": f"{(first - timedelta(days=1)).isoformat()}.000Z",
            "takenBefore": f"{((first + timedelta(days=32)).replace(day=1) + timedelta(days=1)).isoformat()}.000Z"}
    if kind in TYPES:
        body["type"] = kind
    assets = _search("metadata", body)
    items = [_asset(a) for a in _shown(assets.get("items") or [])]
    nxt = assets.get("nextPage")
    return {"items": [a for a in items if (a["taken"] or "")[:7] == month], "next": None, "after": str(int(nxt)) if nxt else None}


def asset(asset_id):
    """One asset's details (type, length, and its Live Photo clip if it has one). "hidden" is there only for one that
    isn't in the timeline any more: archived, locked or in Immich's trash since."""
    r = requests.get(f"{config.IMMICH_URL}/api/assets/{asset_id}", headers=_headers(), timeout=15)
    r.raise_for_status()
    a = r.json()
    out = _asset(a)
    if a.get("isTrashed") or not _shown([a]):
        out["hidden"] = True
    return out


def thumbnail_sized(asset_id, size="thumbnail"):
    """Immich's thumbnail. If the small one hasn't been made yet (common for videos while Immich
    is still processing), fall back to the larger preview."""
    last = None
    for s in ([size, "preview"] if size == "thumbnail" else [size]):
        r = requests.get(f"{config.IMMICH_URL}/api/assets/{asset_id}/thumbnail", params={"size": s},
                         headers={"x-api-key": config.IMMICH_API_KEY}, timeout=30)
        if r.ok and r.content:
            return r.content, r.headers.get("Content-Type", "image/jpeg")
        last = r
    if last is not None:
        last.raise_for_status()
    raise requests.HTTPError("empty thumbnail")


def original_url(asset_id):
    """The original file, with the header ffmpeg needs to read it (it seeks, so only a little is read)."""
    return f"{config.IMMICH_URL}/api/assets/{asset_id}/original", f"x-api-key: {config.IMMICH_API_KEY}\r\n"


def video_stream(asset_id, range_header=None):
    """Immich's browser-playable version of a video. Passes Range through so seeking works."""
    headers = {"x-api-key": config.IMMICH_API_KEY}
    if range_header:
        headers["Range"] = range_header
    return requests.get(f"{config.IMMICH_URL}/api/assets/{asset_id}/video/playback", headers=headers,
                        stream=True, timeout=(10, 120))


_markers: dict[str, Any] = {"at": 0.0, "data": None}


def map_markers(max_age=600):
    """Every geotagged photo/video in Immich: [{id, lat, lon, city}]. Cached for 10 minutes."""
    if not enabled():
        return []
    if _markers["data"] is not None and time.time() - _markers["at"] < max_age:
        return _markers["data"]
    r = requests.get(f"{config.IMMICH_URL}/api/map/markers", headers=_headers(), timeout=60)
    r.raise_for_status()
    out = []
    for m in r.json() or []:
        lat, lon = m.get("lat"), m.get("lon")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (lat or lon):
            out.append({"id": m["id"], "lat": round(lat, 6), "lon": round(lon, 6),
                        "place": ", ".join(p for p in (m.get("city"), m.get("state"), m.get("country")) if p)})
    _markers.update(at=time.time(), data=out)
    return out
