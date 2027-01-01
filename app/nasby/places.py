"""Place names for photos that carry a position ("Lisbon, Portugal"), worked out on the NAS.

The names are GeoNames' (geonames.org, CC BY 4.0): towns of 500 people and more, with their regions and
countries. The worker downloads them once into its cache when someone turns this on, and boils them down
to a small index there; then each photo's position is looked up in it (name_batch). No position is ever
sent anywhere.

What's found is kept beside the file (photo_places), with the position it was found for: a position that
changes is looked up again, and until then the old name isn't shown or found.
"""
from __future__ import annotations

import bisect
import io
import json
import logging
import math
import os
import re
import shutil
import threading
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Collection, Iterable

import requests
from fastapi import APIRouter, HTTPException, Query

from . import accounts, config, db, sensitive, sizing

log = logging.getLogger("nasby.places")
router = APIRouter()

BASE = "https://download.geonames.org/export/dump/"
FILES = ("cities500.zip", "admin1CodesASCII.txt", "countryInfo.txt")
BYTES = 14_200_000           # about what the three files are, for the button and the percentage
RETRY = 3600                 # a download that failed is tried again after this long
FAR_KM = 50.0                # further than this from any town, a photo has no place
EARTH_KM = 6371.0
# What GeoNames lists as populated but no photo should be named after: parts of towns, and places that are no more
NOT_TOWNS = {"PPLX", "PPLH", "PPLQ", "PPLW"}
DISTRICT = re.compile(r"(.+?) \d\d(?: .+)?")      # "Paris 01 Louvre", "Marseille 08": listed as towns, and nobody calls them so
KNOWN = 15_000               # towns of this size are also found by their other names: Wien, München, Cologne


def folder() -> Path:
    return Path(config.env("CACHE_DIR", "/cache")) / "places"


def index_file() -> Path:
    return folder() / "index.npz"


def ready() -> bool:
    return index_file().is_file()


# ---------------------------------------------------------------- the download and the index made of it
class Damaged(Exception):
    pass


def _fetch(name: str, dest: Path, note) -> None:
    # Not compressed on the way: the length the server says is then the file's own, and a cut-off one shows
    with requests.get(BASE + name, stream=True, timeout=(15, 120), headers={"Accept-Encoding": "identity"}) as r:
        r.raise_for_status()
        got = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                got += len(chunk)
                note(len(chunk))
        said = r.headers.get("Content-Length")
        if not got or (said and got != int(said)):
            raise Damaged()


def _lines(f) -> Iterable[list[str]]:
    for line in f:
        if not line.endswith("\n"):
            raise Damaged()              # every line of theirs ends: one that doesn't was cut off
        if not line.startswith("#") and line.strip():
            yield line.rstrip("\r\n").split("\t")


def fold(text: str) -> str:
    """A name as a town is looked up by its start: whatever its capitals, accents and spaces."""
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)).split())


def _pack(texts: list):
    """Many short texts as one block of bytes and where each ends: a tenth of the memory of as many strings."""
    import numpy as np
    raw = [t if isinstance(t, bytes) else t.encode() for t in texts]
    return np.frombuffer(b"".join(raw), dtype=np.uint8), np.cumsum([0, *map(len, raw)], dtype=np.int64)


def build(zip_path: Path, admin_path: Path, countries_path: Path, dest: Path) -> int:
    """The three files as one index, sorted by latitude. It gets its name only when all of it is written."""
    import numpy as np
    try:
        with open(countries_path, encoding="utf-8", newline="") as f:
            countries = {p[0]: p[4] for p in _lines(f)}
        with open(admin_path, encoding="utf-8", newline="") as f:
            regions = {p[0]: f"{p[1]}\t{p[2]}" for p in _lines(f)}
        region_at = {k: i for i, k in enumerate(regions)}
        codes = list(countries)
        country_at = {k: i for i, k in enumerate(codes)}
        lat, lon, pop, reg, cty, names, others = [], [], [], [], [], [], []
        with zipfile.ZipFile(zip_path) as z, z.open("cities500.txt") as raw:
            # Read to its end, which is where the zip's own checksum is looked at
            for p in _lines(io.TextIOWrapper(raw, encoding="utf-8", newline="")):
                if len(p) != 19:
                    raise Damaged()
                if p[7] in NOT_TOWNS:
                    continue
                lat.append(float(p[4]))
                lon.append(float(p[5]))
                pop.append(min(int(p[14] or 0), 2**31 - 1))
                reg.append(region_at.get(f"{p[8]}.{p[10]}", -1))
                cty.append(country_at.get(p[8], -1))
                names.append(f"{p[1]}\t{p[2]}")
                # (short ones in plain capitals are codes: VIE, MUC)
                others.append({x for x in p[3].split(",") if x and not (len(x) <= 3 and x.isascii() and x.isupper())} if pop[-1] >= KNOWN else ())
        if not (names and regions and countries):
            raise Damaged()
    except (zipfile.BadZipFile, KeyError, IndexError, ValueError, EOFError, UnicodeError) as e:
        raise Damaged() from e
    order = np.argsort(np.array(lat, dtype=np.float32), kind="stable")
    la, lo = np.radians(np.array(lat)[order]), np.radians(np.array(lon)[order])
    xyz = np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], axis=1).astype(np.float32)
    names_b, names_at = _pack([names[i] for i in order])
    # A district stands for its city: a photo there is named after it, and only the city can be chosen
    city = {(names[i].split("\t")[0], reg[i], cty[i]): row for row, i in enumerate(order) if pop[i] >= 100_000}
    stands = np.arange(len(names), dtype=np.int32)
    for row, i in enumerate(order):
        if m := DISTRICT.fullmatch(names[i].split("\t")[0]):
            stands[row] = city.get((m[1], reg[i], cty[i]), row)
    # Each town under its name, its name without accents and its other names, in order: a start typed is then one stretch of the list
    starts = []
    for row, i in enumerate(order):
        if stands[row] == row:
            own = {fold(x).encode() for x in names[i].split("\t")}
            starts += [(k, row, False) for k in own] + [(k, row, True) for k in {fold(x).encode() for x in others[i]} - own if k]
    starts.sort()
    find_b, find_at = _pack([k for k, _, _ in starts])
    regions_b, regions_at = _pack(list(regions.values()))
    countries_b, countries_at = _pack([countries[c] for c in codes])
    tmp = dest.with_name(dest.name + ".part")
    try:
        with open(tmp, "wb") as f:
            np.savez(f, lat=np.array(lat, dtype=np.float32)[order], xyz=xyz, pop=np.array(pop, dtype=np.int32)[order],
                     region=np.array(reg, dtype=np.int32)[order], country=np.array(cty, dtype=np.int16)[order],
                     find_b=find_b, find_at=find_at, find_row=np.array([row for _, row, _ in starts], dtype=np.int32),
                     find_other=np.array([other for _, _, other in starts], dtype=bool), stands=stands,
                     names_b=names_b, names_at=names_at, regions_b=regions_b, regions_at=regions_at,
                     countries_b=countries_b, countries_at=countries_at)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return len(names)


def download(note=lambda n: None) -> None:
    """Fetch the three files and make the index. What was fetched goes again either way."""
    work = folder() / "download"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        for name in FILES:
            _fetch(name, work / name, note)
        build(work / FILES[0], work / FILES[1], work / FILES[2], index_file())
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- looking a position up
class Index:
    def __init__(self, path: Path):
        import numpy as np
        with np.load(path, allow_pickle=False) as z:
            self.a = {k: z[k] for k in z.files}

    def _text(self, what: str, i: int) -> str:
        at = self.a[what + "_at"]
        return self.a[what + "_b"][at[i]:at[i + 1]].tobytes().decode()

    def find(self, lat: float, lon: float) -> dict[str, Any] | None:
        """The town this position is in or near, or None when there's none within FAR_KM."""
        import numpy as np
        # No two places are closer than their latitudes are apart, so only this band of the sorted list can be near
        band = math.degrees(FAR_KM / EARTH_KM)
        lo, hi = np.searchsorted(self.a["lat"], [lat - band, lat + band])
        if lo == hi:
            return None
        la, ln = math.radians(lat), math.radians(lon)
        here = np.array([math.cos(la) * math.cos(ln), math.cos(la) * math.sin(ln), math.sin(la)], dtype=np.float32)
        # Straight through the earth, which orders places as the way over it does, and knows no 180° line and no poles
        d = self.a["xyz"][lo:hi] - here
        chord = np.sqrt((d * d).sum(axis=1))
        n = int(chord.argmin())
        km = 2 * EARTH_KM * np.arcsin(np.minimum(chord / 2, 1))
        if km[n] > FAR_KM:
            return None
        # A village that's a district in all but name: a city twenty times its size, close enough to reach here, names the photo
        pop = self.a["pop"][lo:hi]
        bigger = (pop >= 20 * max(int(pop[n]), 1)) & (km <= np.minimum(20.0, np.sqrt(pop) / 100))
        if bigger.any():
            n = int(np.flatnonzero(bigger)[pop[bigger].argmax()])
        return self.town(int(self.a["stands"][int(lo) + n]))

    def town(self, i: int) -> dict[str, Any]:
        town, town_ascii = self._text("names", i).split("\t")
        r, c = int(self.a["region"][i]), int(self.a["country"][i])
        region, region_ascii = self._text("regions", r).split("\t") if r >= 0 else ("", "")
        x, y = float(self.a["xyz"][i][0]), float(self.a["xyz"][i][1])
        return {"town": town, "town_ascii": town_ascii, "region": region or None, "region_ascii": region_ascii or None,
                "country": self._text("countries", c) if c >= 0 else None,
                "lat": round(float(self.a["lat"][i]), 5), "lon": round(math.degrees(math.atan2(y, x)), 5)}

    def _under(self, start: bytes, end: bytes) -> slice:
        """Where the names from `start` up to `end` stand in the list."""
        at, blob = self.a["find_at"], self.a["find_b"]
        name = lambda i: blob[at[i]:at[i + 1]].tobytes()
        every = range(len(at) - 1)
        lo = bisect.bisect_left(every, start, key=name)
        return slice(lo, bisect.bisect_left(every, end, lo, key=name))

    def starting(self, typed: str, most: int = 8) -> list[dict[str, Any]]:
        """The towns whose name starts so, the biggest first. One whose whole name it is counts for twenty ("wien": Vienna, not
        Wiener Neustadt), one that only has an other name like it for a hundredth ("lis": Lisbon, not Alexandria)."""
        import numpy as np
        start = fold(typed).encode()
        if not start:
            return []
        found = self._under(start, start + b"\xff")                              # (a byte that no text has)
        rows, whole = self.a["find_row"][found], np.diff(self.a["find_at"])[found] == len(start)
        size = self.a["pop"][rows] * np.where(whole, 20, np.where(self.a["find_other"][found], 0.01, 1))
        best = rows[np.argsort(-size, kind="stable")]
        return [self.town(int(i)) for i in dict.fromkeys(best.tolist())][:most]

    def otherwise(self, name: str) -> list[dict[str, Any]]:
        """The towns that have this as an other name: Vienna for "Wien"."""
        k = fold(name).encode()
        found = self._under(k, k + b"\0")
        return [self.town(int(i)) for i in self.a["find_row"][found][self.a["find_other"][found]]]


def key(text: str) -> str:
    """A name as it's compared: whatever its capitals, commas and spaces."""
    return " ".join(text.casefold().replace("\x00", "").replace(",", " ").replace('"', " ").split())


def keys(p: dict[str, str | None]) -> list[str]:
    """All that finds a photo of this place: its town, region or country, whole, alone or one after the other."""
    towns, regions, country = [p["town"], p["town_ascii"]], [p["region"], p["region_ascii"]], p["country"]
    out = {x for x in (*towns, *regions, country) if x}
    for t in filter(None, towns):
        for r in [None, *regions]:
            out.add(" ".join(filter(None, (t, r))))
            out.add(" ".join(filter(None, (t, r, country))))
    out |= {f"{r} {country}" for r in regions if r and country}
    return sorted({key(x) for x in out})


def position(lat: Any, lon: Any) -> tuple[float, float] | None:
    try:
        a, b = float(str(lat).strip()), float(str(lon).strip())
    except (TypeError, ValueError):
        return None
    return (a, b) if -90 <= a <= 90 and -180 <= b <= 180 and (a, b) != (0, 0) else None          # 0,0 is a camera with no fix


# ---------------------------------------------------------------- the worker's part
_thread: threading.Thread | None = None
_index: tuple[float, Index] | None = None
_used = 0.0


def _loaded() -> Index | None:
    """The index, read when it's first wanted and again when it's another file. None while there isn't one that can be read."""
    global _index, _used
    try:
        stamp = index_file().stat().st_mtime
        have = _index
        if not have or have[0] != stamp:
            have = _index = (stamp, Index(index_file()))
    except FileNotFoundError:
        return None
    except Exception as e:
        log.warning("place names: the index can't be read: %s", e)
        return None
    _used = time.time()
    return have[1]


def rest() -> None:
    """In the pages: the list's memory goes back when nobody has asked for a town for a while."""
    global _index
    if _index and time.time() - _used > sizing.model_rest():
        _index = None


# The name belongs to the position it was found for: another one in the file's details, and this one no longer counts
SAME = "{i}.id = p.item_id AND {i}.meta->>'geo:lat' = p.lat AND {i}.meta->>'geo:long' = p.lon"
TODO = f"""FROM items i LEFT JOIN photo_places p ON {SAME.format(i="i")}
           WHERE i.meta ? 'geo:lat' AND i.meta ? 'geo:long' AND i.kind IN ('image', 'video') AND p.item_id IS NULL
             AND i.meta->>'geo:lat' IS NOT NULL AND i.meta->>'geo:long' IS NOT NULL"""


def _said(conn) -> dict[str, Any]:
    """How the download stands, as the worker wrote it down for the pages."""
    try:
        return json.loads(db.get_state(conn, "places_get") or "{}")
    except ValueError:
        return {}


def _say(conn, **now: Any) -> None:
    if now != _said(conn):                       # every write wakes the disk
        db.set_state(conn, "places_get", json.dumps(now))


def _download_in_background() -> None:
    def go():
        conn = db.reconnect()
        done, told = 0, 0.0

        def note(n: int) -> None:
            nonlocal done, told
            if not config.PLACE_NAMES:
                raise RuntimeError("it was turned off meanwhile")
            done += n
            if time.time() - told > 1:
                told = time.time()
                _say(conn, ready=False, done=done)
        try:
            _say(conn, ready=False, done=0)
            download(note)
            _say(conn, ready=True)
        except Exception as e:
            log.warning("place names: %s", e)
            why = ("the download was incomplete or damaged, so it wasn't used" if isinstance(e, Damaged)
                   else "download.geonames.org can't be reached" if isinstance(e, (requests.ConnectionError, requests.Timeout)) else str(e))
            _say(conn, ready=False, error=f"Couldn't get the place names: {why}. Nasby tries again in an hour."[:300], at=time.time())
        finally:
            conn.close()
    global _thread
    _thread = threading.Thread(target=go, name="places-download", daemon=True)
    _thread.start()


def name_batch(conn, n: int = 2000) -> int:
    """Name the places of photos that have a position and no name for it yet. Returns how many."""
    global _index
    # A position that was taken away or changed takes its name with it, also while naming is off
    conn.execute("""DELETE FROM photo_places p USING items i WHERE i.id = p.item_id
                    AND (i.meta->>'geo:lat' IS DISTINCT FROM p.lat OR i.meta->>'geo:long' IS DISTINCT FROM p.lon)""")
    if _thread and _thread.is_alive():
        return 0
    said = _said(conn)
    if not ready():
        if said.get("ready"):
            _say(conn, ready=False)              # the cache was emptied, or this database came from another NAS
        if config.PLACE_NAMES and time.time() - said.get("at", 0) >= RETRY:
            _download_in_background()
        return 0
    if not said.get("ready"):
        _say(conn, ready=True)
    if not config.PLACE_NAMES:
        return 0
    rows = conn.execute(f"SELECT i.id, i.meta->>'geo:lat' AS lat, i.meta->>'geo:long' AS lon {TODO} LIMIT %s", (n,)).fetchall()
    if not rows:
        _index = None                            # its memory goes back until there's work again
        return 0
    index = _loaded()
    if not index:
        index_file().unlink(missing_ok=True)     # there, and not readable: fetched again
        return 0
    found = []
    for r in rows:
        at = position(r["lat"], r["lon"])
        p = index.find(*at) if at else None
        found.append((r["lat"], r["lon"], p and p["town"], p and p["region"], p and p["country"], p and p["lat"], p and p["lon"],
                      keys(p) if p else [], r["id"]))
    with conn.transaction(), conn.cursor() as cur:
        # From items, so that a file that has gone meanwhile is passed over
        cur.executemany("""INSERT INTO photo_places (item_id, lat, lon, town, region, country, town_lat, town_lon, keys)
                           SELECT id, %s, %s, %s, %s, %s, %s, %s, %s::text[] FROM items WHERE id = %s FOR KEY SHARE
                           ON CONFLICT (item_id) DO UPDATE SET lat = EXCLUDED.lat, lon = EXCLUDED.lon, town = EXCLUDED.town,
                               region = EXCLUDED.region, country = EXCLUDED.country, town_lat = EXCLUDED.town_lat,
                               town_lon = EXCLUDED.town_lon, keys = EXCLUDED.keys""", found)
    return len(rows)


# ---------------------------------------------------------------- what search and the lists ask
def taken_in(names: Collection[str]) -> list[int]:
    """The files taken in a place of one of these names. Read first and handed to the search as a list: asked inside it,
    Postgres went through the list anew for every file, seven seconds for a country with 50,000 photos."""
    wanted = [k for k in map(key, names) if k]
    if not wanted:
        return []
    index = _loaded() if config.PLACE_NAMES else None
    if index:
        wanted += [key(_value(t)) for n in names for t in index.otherwise(n)]
    with db.connect() as c:
        return [r["item_id"] for r in c.execute(
            f"SELECT p.item_id FROM photo_places p JOIN items g ON {SAME.format(i='g')} WHERE p.keys && %s::text[]", (wanted,))]


def put(c, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Says of each of these files (rows that this account may see) what place it was taken in."""
    names = {r["item_id"]: _name(r) for r in c.execute(
        f"""SELECT p.item_id, p.town, p.country FROM photo_places p JOIN items i ON {SAME.format(i="i")}
            WHERE p.item_id = ANY(%s) AND p.town IS NOT NULL""", ([r["id"] for r in rows],))} if rows else {}
    for r in rows:
        r["place"] = names.get(r["id"])
    return rows


# ---------------------------------------------------------------- the API
def _name(p) -> str:
    return ", ".join(filter(None, (p["town"], p["country"])))


def _value(p) -> str:
    """What a search's `place` takes: the region too, as towns can share a name."""
    return ", ".join(filter(None, (p["town"], p["region"], p["country"])))


def _order(p) -> tuple[str, str, str]:
    """How two places with as many photos stand."""
    return p["town"].lower(), p["country"] or "", p["region"] or ""


@router.get("/api/places")
def listing(lately: bool = False):
    """The places this account's photos and videos were taken in, most first. `value` is what search's `place` takes, `lat`
    and `lon` are the town's own. With `lately`, the five whose photos are the newest instead: to pick from when setting a place."""
    from .routes.common import MEDIA, _not_a_part, _taken_sql, build_where
    order, most = ("max(i.taken) DESC NULLS LAST,", 5) if lately else ("count(*) DESC,", 2000)
    with db.connect() as c:
        where, params = build_where({})
        parts, pp = _not_a_part(c)
        rows = c.execute(f"""SELECT p.town, p.region, p.country, count(*) AS n, min(p.town_lat) AS lat, min(p.town_lon) AS lon
                             FROM (SELECT id, meta, {_taken_sql()} AS taken FROM items
                                   WHERE {MEDIA} AND path NOT LIKE '\\_to\\_delete/%%' {where}{parts}) i
                                  JOIN photo_places p ON {SAME.format(i="i")}
                             WHERE p.town IS NOT NULL GROUP BY 1, 2, 3 ORDER BY {order} lower(p.town), 3, 2 LIMIT %s""",
                         [*params, *pp, most]).fetchall()
    return [{**r, "name": _name(r), "value": _value(r)} for r in rows]


# These two read only the public list of towns, so every account may ask
@router.get("/api/places/towns")
def towns(q: str = Query("", max_length=100)):
    """Up to eight towns whose name starts as typed, the biggest first. With nothing typed: only whether the list is there."""
    index = _loaded()
    return {"ready": bool(index), "towns": [{"name": t["town"], **{k: t[k] for k in ("region", "country", "lat", "lon")}}
                                           for t in index.starting(q)] if index else []}


@router.get("/api/places/at")
def at(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180)):
    """The name a photo taken there would get, or null: no town anywhere near, 0, 0, or the list isn't there."""
    index, where = _loaded(), position(lat, lon)
    p = index.find(*where) if index and where else None
    return {"ready": bool(index), "name": _name(p) if p else None}


def state(conn) -> dict[str, Any]:
    said, on = _said(conn), bool(config.PLACE_NAMES)
    here = bool(said.get("ready"))
    coming = on and not here and not said.get("error")
    left = None
    if on and here:
        own, op = accounts.scope_items()
        hide = sensitive.sql("i.")
        left = conn.execute(f"{own}SELECT count(*) AS n {TODO}{hide}", op).fetchone()["n"]
    return {"on": on, "ready": here, "downloading": coming, "percent": min(99, round(100 * said.get("done", 0) / BYTES)) if coming else None,
            "error": said.get("error"), "left": left, "bytes": BYTES}


@router.get("/api/places/setup")
def status():
    with db.connect() as c:
        return state(c)


@router.post("/api/places/setup")
def setup():
    """Turn it on: the worker downloads the names (once), then names the places of the photos."""
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can turn this on")
    from . import setup as st
    with db.connect() as c:
        st._save(c, "place_names", True)
        st._reload(c)
        if not _said(c).get("ready"):
            _say(c, ready=False)            # what went wrong last time is done with: the worker tries at once
    return {"ok": True}
