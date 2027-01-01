"""When and where a photo or a video was taken, and its stars, as somebody set them by hand.

The file itself is never written to. What was set is kept with the file's row (items.photo_set), beside what the file says for the
same things, and laid over the file's details (items.meta) under the names every reader goes by: so the timeline, albums, people,
search, Ask and the Map follow without knowing of it. It's the photo's, for everybody, as tags are, and takes the same right. Being a
part of the row, it goes along when the file is moved or renamed, and into the Trash and back (organize.keep).

photo_set is {"set": {"taken": "2024-05-01T10:20:00", "place": {"lat": 1.5, "lon": 2.5} or false for none, "rating": 0 to 5},
"own": {a name in meta: what the file says there, or null for nothing}}, with only what was set in both, or NULL."""
from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from . import accounts, db
from .routes.common import MEDIA, THESE, _all_files, _camera_sql, _could_be_a_part, _ids, _photo_of

router = APIRouter()

FIELDS = ("taken", "place", "rating")
TAKEN = ("exif:DateTimeOriginal", "DateTimeOriginal")       # what camera_moment in schema.sql reads, the first one first
PLACE = ("geo:lat", "geo:long")
# What else a file says of where it was: with the place taken away or changed, that mustn't go on telling the old one
WHERE = re.compile(r"(exif:)?gps|geo:", re.I)
FIRST_YEAR = 1800
MOST_BACK = 50_000                  # photos in one undo: 5,000 of them, with all their parts
BATCH = 500


# ---------------------------------------------------------------- what was set, over what the file says
def _names(field: str, meta: dict[str, Any]) -> list[str]:
    """Under which names of `meta` the file says this, or would."""
    if field == "taken":            # both, if it has both: an app that reads the other one first would show the camera's
        return [k for k in TAKEN if k in meta] or [TAKEN[0]]
    if field == "place":
        return [*PLACE, *(k for k in meta if WHERE.match(k) and k not in PLACE)]
    return ["Rating"]


def lay(meta: dict[str, Any], put: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The file's own details with what was set over them, and what's kept of both (photo_set)."""
    out, own = dict(meta), {}
    for field, value in put.items():
        names = _names(field, meta)
        for k in names:
            own[k] = meta.get(k)
            out.pop(k, None)
        if field == "taken":
            out.update(dict.fromkeys(names, value))
        elif field == "place" and value:
            out[PLACE[0]], out[PLACE[1]] = str(value["lat"]), str(value["lon"])
        elif field == "rating" and value:
            out["Rating"] = value
    return out, {"set": put, "own": own} if put else None


def files_own(meta: dict[str, Any] | None, kept: dict[str, Any] | None) -> dict[str, Any]:
    """What the file itself says. Where what was set isn't in `meta`, an older Nasby has read the file again meanwhile, which
    knows nothing of this: then all of it is the file's."""
    meta = meta or {}
    if not kept:
        return meta
    own = kept["own"]
    file = {**{k: v for k, v in meta.items() if k not in own}, **{k: v for k, v in own.items() if v is not None}}
    return file if lay(file, kept["set"])[0] == meta else meta


def read_again(conn, item_id: int, meta: dict[str, Any]) -> tuple[str, str | None]:
    """The worker has read the file: its details as they're to be saved, and photo_set. Called in the transaction that saves them,
    as somebody may be setting something at this very moment."""
    said = json.dumps(meta, default=str)
    row = conn.execute("SELECT photo_set FROM items WHERE id = %s FOR NO KEY UPDATE", (item_id,)).fetchone()
    if not row or not row["photo_set"]:
        return said, None
    now, kept = lay(json.loads(said), row["photo_set"]["set"])
    return json.dumps(now), json.dumps(kept)


def as_its_photo(conn, item_id: int, path: str) -> None:
    """A part that came after its photo was changed, as the edit that a phone sends a week later, gets what was set for the photo: the
    place that was taken away would be on the Map again with it."""
    if not _could_be_a_part(path):
        return
    photo = _photo_of(conn, THESE, ([path],)).get(item_id)
    row = conn.execute("SELECT photo_set FROM items WHERE id = %s", (photo,)).fetchone() if photo else None
    if row and row["photo_set"]:
        mine = conn.execute("SELECT id, meta, photo_set FROM items WHERE id = %s", (item_id,)).fetchone()
        _save(conn, [(mine, row["photo_set"]["set"])])


def lay_again(conn) -> int:
    """At the worker's start: files that an older Nasby has read again since, after an update that was taken back, get what was
    set once more. How many."""
    n, last = 0, 0
    while True:
        with conn.transaction():
            rows = conn.execute("SELECT id, meta, photo_set FROM items WHERE photo_set IS NOT NULL AND id > %s ORDER BY id LIMIT %s FOR NO KEY UPDATE",
                                (last, BATCH)).fetchall()
            n += _save(conn, [(r, r["photo_set"]["set"]) for r in rows])
        if not rows:
            return n
        last = rows[-1]["id"]


def _save(c, rows: Iterable[tuple[dict[str, Any], dict[str, Any]]]) -> int:
    """Each of these files (id, meta, photo_set) with what's set for it from now on. How many that changed."""
    new = []
    for r, put in rows:
        meta, kept = lay(files_own(r["meta"], r["photo_set"]), put)
        if meta != (r["meta"] or {}) or kept != r["photo_set"]:
            new.append((r["id"], json.dumps(meta), json.dumps(kept) if kept else None))
    if new:
        c.execute("""UPDATE items i SET meta = n.meta::jsonb, photo_set = n.kept::jsonb, updated_at = now()
                     FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS n(id, meta, kept) WHERE i.id = n.id""", [list(col) for col in zip(*new)])
    return len(new)


def said(meta: dict[str, Any] | None, kept: dict[str, Any] | None, taken: str | None) -> dict[str, Any]:
    """For a photo's details: what was set by hand, and what the file says itself (`taken`: when, worked out by the database)."""
    file = files_own(meta, kept)
    try:
        lat, lon = float(file[PLACE[0]]), float(file[PLACE[1]])
        place = {"lat": lat, "lon": lon} if abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon) else None
    except (KeyError, TypeError, ValueError):
        place = None
    stars = file.get("Rating")
    return {"set": [f for f in FIELDS if f in (kept or {}).get("set", {})],
            "file": {"taken": taken, "place": place, "rating": -1 if stars == "Rejected" else stars if isinstance(stars, int) else None}}


# ---------------------------------------------------------------- what's asked for
def _in_range(t: datetime) -> bool:
    return FIRST_YEAR <= t.year <= datetime.now().year + 1


def _taken(v: Any) -> str | None:
    if v is None:
        return None
    try:
        if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2})?", v):
            raise ValueError
        t = datetime.fromisoformat(v)
    except ValueError:
        raise HTTPException(400, "That isn't a date and time there is. Write it like 2024-05-01T10:20")
    if not _in_range(t):
        raise HTTPException(400, f"The year has to be from {FIRST_YEAR} to {datetime.now().year + 1}")
    return t.isoformat()


def _place(v: Any) -> dict[str, float] | bool | None:
    if v is None or v is False:
        return v
    at = []
    for k, most in (("lat", 90), ("lon", 180)):
        n = v.get(k) if isinstance(v, dict) else None
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not -most <= n <= most or not math.isfinite(n):
            raise HTTPException(400, "A place is a latitude from -90 to 90 and a longitude from -180 to 180")
        at.append(round(float(n), 6) + 0.0)         # (+ 0.0: there's no minus nought)
    if at == [0, 0]:
        raise HTTPException(400, "0, 0 is what a camera writes when it doesn't know the place. Choose no place instead")
    return {"lat": at[0], "lon": at[1]}


def _rating(v: Any) -> int | None:
    if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 5):
        raise HTTPException(400, "Stars go from 0 to 5")
    return v


READ: dict[str, Callable[[Any], Any]] = {"taken": _taken, "place": _place, "rating": _rating}


def _asked(body: dict[str, Any]) -> dict[str, Any]:
    return {f: READ[f](body[f]) for f in FIELDS if f in body}


def _moved(row: dict[str, Any], minutes: int) -> str | None:
    """When it was taken, by so many minutes earlier or later; None when nothing says when that was. A photo whose camera said
    nothing goes by the date of its file, as the clock on this NAS has it."""
    if row["camera"]:
        was = datetime.fromisoformat(row["camera"].replace(" ", "T"))
    elif row["mtime"]:
        was = row["mtime"].astimezone().replace(tzinfo=None, microsecond=0)
    else:
        return None
    try:
        now = was + timedelta(minutes=minutes)
    except OverflowError:
        now = None
    if not now or not _in_range(now):
        raise HTTPException(400, f"That would put a photo before {FIRST_YEAR} or after {datetime.now().year + 1}. Nothing was changed")
    return now.isoformat()


def _change(ids: list[int], new: Callable[[dict[str, Any]], dict[str, Any] | None], whole: bool) -> dict[str, Any]:
    """Sets for each of these photos what `new` says of its row: a value, or None for the file's own. `whole`: for all files of each photo."""
    with db.connect() as c, c.transaction():
        asked = accounts.seen(c, ids)
        every = _all_files(c, asked) if whole else asked
        # Held from here on, in the order of their numbers: of two requests for the same photos one waits for the other
        rows = c.execute(f"""SELECT id, path, mtime, meta, photo_set, {_camera_sql()} AS camera FROM items
                             WHERE id = ANY(%s) AND {MEDIA} ORDER BY id FOR NO KEY UPDATE""", (every,)).fetchall()
        # Asked again, as one may have been moved or marked while this waited
        ok = set(accounts.seen(c, [r["id"] for r in rows]))
        rows = [r for r in rows if r["id"] in ok]
        mine = [r for r in rows if accounts.may("organize", r["path"])]
        if rows and not mine:
            accounts.need("organize", *(r["path"] for r in rows))
        todo, undo = [], []
        for r in mine:
            if (change := new(r)) is None:
                continue
            was = (r["photo_set"] or {}).get("set", {})
            todo.append((r, {f: v for f, v in {**was, **change}.items() if v is not None}))
            undo.append({"id": r["id"], **{f: was.get(f) for f in change}})
        _save(c, todo)
    done = {u["id"] for u in undo}
    return {"ok": True, "ids": [i for i in asked if i in done], "undo": undo}


@router.post("/api/photos/details")
def set_details(body: dict = Body(...)):
    """Says when or where photos and videos were taken, or how many stars they have: {"ids": [...]} and one or more of
    "taken": "2024-05-01T10:20:00", or null for the camera's own; "shift": minutes, to move each one's own time by; "place":
    {"lat": ..., "lon": ...}, null for the file's own or false for none; "rating": 0 to 5, or null for the file's own. All files
    of a photo get it. `ids` in the answer are those it was done to, and `undo` is what takes it back (undo_details)."""
    change, shift = _asked(body), body.get("shift")
    if "shift" in body:
        if "taken" in body:
            raise HTTPException(400, "Either set the time or move it, not both at once")
        if isinstance(shift, bool) or not isinstance(shift, int) or not shift:
            raise HTTPException(400, "Say by how many whole minutes to move the time, like 60 or -60")
    elif not change:
        raise HTTPException(400, "Say what to change: when it was taken, where, or its stars")

    def new(row: dict[str, Any]) -> dict[str, Any] | None:
        if not shift:
            return change
        at = _moved(row, shift)
        return {"taken": at, **change} if at else change or None
    return _change(_ids(body, "ids"), new, whole=True)


@router.post("/api/photos/details/undo")
def undo_details(body: dict = Body(...)):
    """Takes back what set_details did: {"undo": [...]} as it answered. Each photo has again what was set for it before, or nothing."""
    back = body.get("undo")
    if not isinstance(back, list) or len(back) > MOST_BACK or not all(isinstance(b, dict) for b in back):
        raise HTTPException(400, "“undo” is the list that came with the change")
    ids = _ids({"ids": [b.get("id") for b in back]}, "ids", most=MOST_BACK)
    was = {i: _asked(b) for i, b in zip(ids, back)}
    return _change(ids, lambda row: was[row["id"]] or None, whole=False)
