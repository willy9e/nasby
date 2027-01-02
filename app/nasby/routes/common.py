"""Helpers the API's route files share: a database connection, item columns, and search filters."""
import hashlib
import logging
import math
import os
import posixpath
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Any

from fastapi import HTTPException

from .. import accounts, config, db, organize, places, spell

log = logging.getLogger("nasby.api")



@contextmanager
def conn():
    c = db.connect()
    try:
        yield c
    finally:
        c.close()


ITEM_COLS = ("id, path, name, ext, kind, size, mtime, summary, category, tags, "
             "status, hash, locked, title, doc_type, correspondent, amount, doc_date, expires, ocr_source, sensitive")
DETAIL_FIELDS = ("title", "doc_type", "correspondent", "amount", "doc_date", "expires")

SORTS = {
    "added": "id DESC",
    "newest": "mtime DESC NULLS LAST",
    "taken": "photo_taken(meta, mtime) DESC NULLS LAST, id DESC",         # photos and videos (albums.py)
    "oldest": "mtime ASC NULLS LAST",
    "largest": "size DESC NULLS LAST",
    "smallest": "size ASC NULLS LAST",
    "name": "lower(name) ASC",
}


def _csv(v, names=False):
    """The values of a list filter, which arrive with commas between them. A sender or a tag can hold a
    comma of its own ("Acme, Inc."), so in a list of those (`names`) a comma with a space after it is
    part of the name and only a bare comma parts two: the way the apps join them and read them back.
    A long name is cut to fit when it's kept, and what's left can end in a space or a comma, so names
    are looked up just as they came, and a comma with nothing after it is part of the one before it.
    A comma with nothing on either side is no name, and a list of those asks for nothing."""
    if names:
        return [x for x in re.split(r",(?![ ,]|$)", v or "") if x.replace(",", " ").strip()]
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def _day(f, k):
    """The day a search asks from or to. One that can't be read is refused by its name: it was a crash. So was a
    time of day sixteen hours or more from Greenwich, or off it by a part of a second (+05:00:00.5), which Python
    reads and the database doesn't."""
    try:
        day = datetime.fromisoformat(str(f[k]).strip())
        off = day.utcoffset() or timedelta()
        if abs(off) >= timedelta(hours=16) or off.microseconds:
            raise ValueError
    except ValueError:
        raise HTTPException(400, f"{k} isn't a date (YYYY-MM-DD)")
    return day


def _mb(f, k):
    """The size a search asks for, which comes in megabytes, as bytes. Refused the same way."""
    try:
        size = float(f[k]) * 1024 * 1024
    except ValueError:
        size = math.nan
    if not math.isfinite(size):
        raise HTTPException(400, f"{k} isn't a number of megabytes (like 0.5)")
    return int(size)


def _whole(v):
    """What a request sent where a row's number belongs, as that number, or None when it can't be one: a word,
    a part of one (1.5), yes or no, or more than a number in the database can be. Digits sent as text count,
    as they always did."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        n = int(v)
    except (ValueError, OverflowError):
        return None
    if not isinstance(v, str) and n != v:
        return None
    return n if -2 ** 63 <= n < 2 ** 63 else None


def _ids(body, k, most=5000, what="file numbers"):
    """The numbers a request lists under `k`: its first `most`, or all of them. Nothing sent is none. Anything
    that isn't a list of numbers is refused by its name: it was a bare "Internal Server Error", and a 1.5 or
    a "true" among them was taken for file 1."""
    v = body.get(k) or []
    out = [_whole(i) for i in v[:most]] if isinstance(v, list) else [None]
    if None in out:
        raise HTTPException(400, f"“{k}” is a list of {what}")
    return out


def _id(body, k, what="a file's number", none=0):
    """The one number a request gives under `k` (`none` when it gives none), refused the same way."""
    n = _whole(body.get(k) or none)
    if n is None:
        raise HTTPException(400, f"“{k}” is {what}")
    return n


def _like_prefix(p):
    return p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"


def _like_within(q):
    """The pattern for a name with what was typed in it, each sign taken as it stands. A % or a _ stood for
    "anything" there, so a search for % found every file by its name, and one for a_b found axb as well."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


_ENDING = re.compile(r"\*?((?:\.[a-z0-9][a-z0-9_-]{0,15}){1,3})", re.I)


@lru_cache(1)
def _known_endings():
    """The endings Nasby knows a kind of file by."""
    from .. import appfiles, archives, config, filetypes, formats, thumbs
    return {*config.IMAGE_EXT, *config.MEDIA_EXT, *appfiles.OWN_EXT, *archives.ARCHIVE_EXTS, *filetypes._EXT, *formats.VIDEO_EXT, *formats.AUDIO_EXT,
            *formats.DESIGN_EXT, *formats.OFFICE_EXT, *formats.TRACK_EXT, *formats.FINANCE_EXT, *formats.MAIL_ARCHIVE_EXT, *formats.THUMB_EXT,
            *thumbs.TEXT_EXT, *thumbs.DOC_TEXT_EXT, *thumbs.PACKAGE_EXT, *thumbs.FONT_EXT, *thumbs.EPS_EXT}


def _typed_endings(q):
    """The file endings in what was typed, when it's nothing else: ".zip", "*.jpg, .png", ".tar.gz". With their dot,
    in small letters. Without a dot it's a word like any other: "zip" finds zip codes too."""
    found = [_ENDING.fullmatch(w) for w in re.split(r"[\s,;]+", q) if w]
    return [m[1].lower() for m in found if m] if all(found) else []


def _endings(c, q):
    """The endings a search asks for, which then lists the files that end so and nothing else. [] for one that's to be
    looked for as words: also ".NET", which is no kind of file, unless a file this account may see ends so."""
    ends = _typed_endings(q)
    if not ends or any("." + e.rpartition(".")[2] in _known_endings() for e in ends):
        return ends
    where, params = build_where({"ending": ends})
    return ends if c.execute(f"SELECT EXISTS (SELECT 1 FROM items WHERE true {where}) AS hit", params).fetchone()["hit"] else []


def _span(f: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
    """The days a search keeps to: from the first one, and up to the one after the last."""
    since = _day(f, "date_from") if f.get("date_from") else None
    to = _day(f, "date_to") if f.get("date_to") else None
    return since, to + timedelta(days=1) if to and to.date() < date.max else None          # nothing is later than the last day there is


def _dated(since: datetime | None, to: datetime | None) -> tuple[str, list[Any]]:
    """The files from one day up to another: a photo or video by when it was taken, any other by its own date. As a list of
    their ids, which the two indexes by date have. Asked of each file as it comes by, the camera's details of every photo in the
    library were read again for each filter there is beside a search: two seconds of it with 200,000 photos."""
    ends = [(than, day) for than, day in ((">=", since), ("<", to)) if day]
    media = "".join(f" AND {_taken_sql()} {than} %s::timestamp" for than, _ in ends)
    other = "".join(f" AND mtime {than} %s" for than, _ in ends)
    return (f"id IN (SELECT id FROM items WHERE {MEDIA}{media} UNION ALL SELECT id FROM items WHERE ({MEDIA}) IS NOT TRUE{other})",
            [day.replace(tzinfo=None).isoformat() for _, day in ends] + [day.isoformat() for _, day in ends])


# What Photos is filtered by besides: stars (that many and up), camera, lens and place (schema.sql and places.py say what a file's are called)
GEAR = {"rating": "star_rating({}meta) >= %s", "camera": "camera_name({}meta) = ANY(%s)", "lens": "lens_name({}meta) = ANY(%s)",
        "place": "{}id = ANY(%s::bigint[])"}


def _asked(k: str, v: Any) -> Any:
    """What's asked of one of these: the stars as a number, or the names."""
    if k != "rating":
        return (v if isinstance(v, list) else _csv(_no_nul(k, v), names=True))[:50]
    if str(v) not in ("0", "1", "2", "3", "4", "5"):
        raise HTTPException(400, "rating is a number of stars, 1 to 5")
    return int(v)


def _gear(f: dict[str, Any], skip: tuple[str, ...] = (), alias: str = "") -> tuple[list[str], list[Any]]:
    """The conditions for these. With `_parts` (photo_filters) a photo is found by what one of its other files says, too."""
    sql: list[str] = []
    params: list[Any] = []
    for k, cond in GEAR.items():
        if k in skip or not f.get(k) or not (value := _asked(k, f[k])):
            continue
        cond = cond.format(alias)
        params.append(places.taken_in(value) if k == "place" else value)
        if through := f.get("_parts", {}).get(k):
            cond = f"({cond} OR {alias}id = ANY(%s::bigint[]))"
            params.append(through)
        sql.append(cond)
    return sql, params


def _short(params: Any) -> str:
    """A question's parameters as a key to keep its answer by: a place can be fifty thousand ids long."""
    return hashlib.sha1(str(params).encode()).hexdigest()


def photo_filters(c, rating: int, camera: str, lens: str, place: str = "") -> dict[str, Any]:
    """These as build_where takes them for lists that show a photo once (Photos): with the photos that don't say it themselves
    but have a file that does, among those this account may see: the RAW, the edit or the clip."""
    from .. import memo, sensitive
    f: dict[str, Any] = {k: v for k, v in (("rating", rating), ("camera", camera), ("lens", lens), ("place", place)) if v and _asked(k, v)}
    if not f or not (of := _photo_map(c)):
        return f
    sc, sp = accounts.scope_sql()
    hidden = sensitive.sql()
    through = {}
    for k, v in f.items():
        (cond,), value = _gear({k: v})

        def find(cond=cond, value=value) -> list[int]:
            # All that match come from the index, without reading what each file says again: by id alone it took a second
            matched = {r["id"] for r in c.execute(f"SELECT id FROM items WHERE {MEDIA} AND {cond}", value)}
            parts = [i for i in matched if i in of and of[i] not in matched]          # those whose photo doesn't say it itself
            if parts and (sc or hidden):
                parts = [r["id"] for r in c.execute(f"SELECT id FROM items WHERE id = ANY(%s){sc}{hidden}", [parts, *sp])]
            return sorted({of[i] for i in parts})
        through[k] = memo.get(c, ("photo-filter", k, _short(value), sc, tuple(map(str, sp)), hidden), find, stale=20, own=True)
    return {**f, "_parts": through}


def _by_words(q):
    """SQL for the files that what was typed finds: in what they say, in their details, in their name, or by where they were taken."""
    ids = places.taken_in([q])
    at = " OR id = ANY(%s::bigint[])" if ids else ""            # nothing said of places: a search that names none runs as it did
    return (f"(tsv @@ websearch_to_tsquery('english', %s) OR meta_tsv @@ websearch_to_tsquery('english', %s) OR name ILIKE %s{at})",
            [q, q, _like_within(q), *([ids] if ids else [])])


def build_where(f, skip=()):
    """Filters -> (sql, params). `skip` leaves out one facet's own filter."""
    sql, params = [], []
    if f.get("kind") and "kind" not in skip:
        sql.append("kind = ANY(%s)"); params.append(_csv(f["kind"]))
    if f.get("category") and "category" not in skip:
        cats = _csv(f["category"])
        if "__none__" in cats:
            sql.append("(category IS NULL OR category = ANY(%s))")
        else:
            sql.append("category = ANY(%s)")
        params.append([c for c in cats if c != "__none__"])
    if f.get("tag") and "tag" not in skip:
        sql.append("tags @> %s::text[]"); params.append(_csv(f["tag"], names=True))
    if f.get("doc_type") and "doc_type" not in skip:
        sql.append("doc_type = ANY(%s)"); params.append(_csv(f["doc_type"]))
    if f.get("correspondent") and "correspondent" not in skip:
        sql.append("correspondent = ANY(%s)"); params.append(_csv(f["correspondent"], names=True))
    if f.get("folder"):
        folder = organize.picked(f["folder"])
        if not folder and posixpath.normpath(f["folder"].replace("\\", "/").strip().lstrip("/")) != ".":
            sql.append("false")          # "..", "../x": not a place on the NAS, so nothing is in it ("/" and "." are all of it)
        if folder:
            sql.append("path LIKE %s"); params.append(_like_prefix(folder))
    if f.get("ext"):                # one ending or several, with the dot or without: "pdf", ".dmg,.iso"
        sql.append("ext = ANY(%s)"); params.append(["." + e.strip().lstrip(".").lower() for e in _csv(f["ext"])])
    if f.get("ending"):             # typed into the search itself (_endings): by the name, so ".tar.gz" and ".env" are found as well
        sql.append("name ILIKE ANY(%s)"); params.append([_like_within(e)[:-1] for e in f["ending"]])
    since, to = _span(f) if "date" not in skip else (None, None)
    if since or to:
        dated, days = _dated(since, to)
        sql.append(dated); params += days
    if f.get("size_min"):
        sql.append("size >= %s"); params.append(_mb(f, "size_min"))
    if f.get("size_max"):
        sql.append("size <= %s"); params.append(_mb(f, "size_max"))
    if f.get("not_kind") and "not_kind" not in skip and not f.get("ending"):          # an ending says the kind as well: asked for, it's shown
        sql.append("NOT (kind = ANY(%s))"); params.append(_csv(f["not_kind"]))
    if f.get("not_category") and "not_category" not in skip:
        sql.append("NOT (coalesce(category, '') = ANY(%s))"); params.append(_csv(f["not_category"]))
    if f.get("person"):          # photos with these people in them (faces.py)
        sql.append("id IN (SELECT item_id FROM faces WHERE person_id = ANY(%s) AND NOT rejected)")
        params.append([int(x) for x in _csv(f["person"]) if x.isdecimal()])          # not isdigit(): to that a ² is a digit, and int() can't read it
    if f.get("sensitive") == "only":
        sql.append("sensitive")
    gear, gp = _gear(f, skip)
    sql += gear
    params += gp
    if f.get("q") and f.get("_kw_filter"):
        words, wp = _by_words(f["q"])
        sql.append(words); params += wp
    sc, sp = accounts.scope_sql()          # an account limited to some folders sees only those
    from .. import sensitive
    return ("".join(" AND " + s for s in sql)) + sc + sensitive.sql(), params + sp


def _no_nul(k, v):
    """What a search asks for under `k`, refused by that name with a NUL character in it: no text in the database
    can hold one, and asking it for one was a crash."""
    if isinstance(v, str) and "\x00" in v:
        raise HTTPException(400, f"{k} has a character in it that no text can hold (NUL)")
    return v


def _filters(**kw):
    return {k: _no_nul(k, v) for k, v in kw.items() if v not in (None, "")}


def _spellfix(c, q):
    """When nothing this account may see matches the words as typed, the query with typos fixed (or None). The words it's
    fixed with are everybody's: one that no file it may see has isn't offered, as that would tell what's in the others'."""
    seen, sp = build_where({})

    def hit(qq):
        ids = places.taken_in([qq])
        # Three separate checks, each able to use its own index. (One "… OR … LIMIT 1" made the
        # planner read the whole table when nothing matched.) The name and details checks count
        # instead of stopping at the first: told it may stop at one, the planner guesses a table
        # scan finds one fast, and reads the whole table when there's none. Of the words there can be
        # very many: that check does stop at the first, but is planned as if it had to find them all.
        return c.execute(f"SELECT EXISTS (WITH m AS MATERIALIZED (SELECT 1 FROM items WHERE tsv @@ websearch_to_tsquery('english', %s){seen}) SELECT 1 FROM m) "
                         f"OR (SELECT count(*) > 0 FROM items WHERE name ILIKE %s{seen}) "
                         f"OR (SELECT count(*) > 0 FROM items WHERE meta_tsv @@ websearch_to_tsquery('english', %s){seen}) "
                         f"OR (SELECT count(*) > 0 FROM items WHERE id = ANY(%s::bigint[]){seen}) AS hit",
                         (qq, *sp, _like_within(qq), *sp, qq, *sp, ids, *sp)).fetchone()["hit"]
    if hit(q):
        return None
    try:
        fixed = spell.correct(c, q)
    except Exception as e:   # never let spelling help break search
        log.info("spelling fix failed for %r: %s", q, e)
        return None
    return fixed if fixed and hit(fixed) else None   # the word list can hold words from deleted files


# When a photo or a video was taken is worked out in the database (camera_moment and photo_taken in schema.sql, where it says how),
# which keeps an index by it: Photos, albums, People, search, Ask, Similar photos and renaming many at once all ask here.
def _camera_sql(alias: str = "", own: bool = False) -> str:
    """SQL for the moment a photo's or a video's camera wrote down, as text, or NULL when it says none that there is. What somebody
    set by hand counts as that (photo_details.py); with `own` it's the camera's all the same: two files are of one photo by that."""
    meta = f"CASE WHEN {alias}photo_set IS NULL THEN {alias}meta ELSE coalesce({alias}meta, '{{}}') || ({alias}photo_set->'own') END" if own else f"{alias}meta"
    return f"camera_moment({meta})"


def _taken_sql(alias: str = "") -> str:
    """SQL for when a photo or video was taken: as the camera wrote it down, or else the date of its file."""
    return f"photo_taken({alias}meta, {alias}mtime)"


def _taken_said(alias: str = "", own: bool = False) -> str:
    """The same as a reply tells it. A camera writes down the time on the clock where it was, and no zone; the date of a file is a
    moment, and says so with its Z: shown as it stands, a screenshot's was hours off anywhere but in Greenwich."""
    return f"""coalesce(replace({_camera_sql(alias, own)}, ' ', 'T'), to_char({alias}mtime AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))"""


# Spelled out in each question about them: the index by date taken is of these alone, and is used only where that's plain to see
MEDIA = "kind IN ('image', 'video')"


LIVE_STILL = {".heic", ".heif", ".jpg", ".jpeg", ".avif"}


# ---------------------------------------------------------------- a photo and its parts
# One photo can lie on the NAS as several files: IMG_0001.HEIC, its clip IMG_0001.MOV (a Live Photo's few seconds), its RAW
# IMG_0001.DNG, its edit IMG_E0001.HEIC and the clip of that, IMG_E0001.MOV. What belongs to what is told here (_belong) and
# nowhere else, by the names, which photo_name in schema.sql reads. Everything that shows photos asks: the photo's own row is
# the one that's listed, with the edit's picture, and the others are named in its details alone. Browse lists every file.
# A library copied out of iCloud has the clip as IMG_0001_HEVC.MOV, with a taken name's number behind that mark: IMG_0001_HEVC-2.MOV
# is the clip of IMG_0001-2.HEIC. The mark is only read in a clip's name, and is no part of the photo's.
_HEVC = re.compile(r"_HEVC((?:-[0-9]+)?(?: \([0-9]+\))?)(\.(?:[Mm][Oo][Vv]|[Mm][Pp]4))\Z")
_IMG_E, _EDITED = re.compile(r"(^|/)IMG_E([0-9]+(?: \([0-9]+\))?)\Z"), re.compile(r"-edited((?: \([0-9]+\))?)\Z")


def photo_name(path: str) -> tuple[str, bool]:
    """What the database's photo_name says of a file, for one that isn't listed there (yet), and whether by its name it's an edit."""
    stem = re.sub(r"\.[^./]*\Z", "", _HEVC.sub(r"\1\2", path))
    photo = _EDITED.sub(r"\1", _IMG_E.sub(r"\1IMG_\2", stem))
    return photo, photo != stem


def edit_name(photo: str) -> str:
    """The other way round: what the edit of the photo with this name (its path without the ending) is called."""
    own = re.sub(r"(^|/)IMG_([0-9]+(?: \([0-9]+\))?)\Z", r"\1IMG_E\2", photo)
    return own if own != photo else re.sub(r"((?: \([0-9]+\))?)\Z", r"-edited\1", photo, count=1)


def part_name(photo: str, edited: bool, ending: str) -> str:
    """And what a part of it is called."""
    return (edit_name(photo) if edited else photo) + ending


def _any(*endings: str) -> str:
    return "(" + ", ".join(f"'{e}'" for e in endings) + ")"


def _role(alias: str) -> str:
    """SQL for what a file can be in a photo. A clip runs for some three seconds: one that's known to go on for ten or more is
    a film, maybe beside its poster. A PNG has no clip, as no phone makes one, but it can have a RAW or an edit."""
    return f"""CASE WHEN {alias}ext IN {_any(*sorted(LIVE_STILL))} THEN 'live' WHEN {alias}ext = '.png' THEN 'still'
                    WHEN {alias}ext IN {_any(*sorted(config.RAW_EXT))} THEN 'raw' WHEN {alias}ext IN ('.mov', '.mp4') THEN
                    CASE WHEN ({alias}size IS NULL OR {alias}size < 50000000) AND coalesce({alias}meta->>'Length', '0:00') LIKE '0:0%%' THEN 'clip' ELSE 'film' END END"""


# What can be an edit by its name: photo_name has the last word. For the others it only takes the ending off, which is quicker done here
EDITED = "(i.path LIKE '%%IMG\\_E%%' OR i.path LIKE '%%-edited%%')"
# And what can be a clip with its mark in the name (_HEVC above): `plain` is its name without the mark, which an edit's name is told from
MARKED = "i.path LIKE '%%\\_HEVC%%'"
PLAIN = r"regexp_replace(regexp_replace(i.path, '_HEVC((?:-[0-9]+)?(?: \([0-9]+\))?)(\.(?:[Mm][Oo][Vv]|[Mm][Pp]4))$', '\1\2'), '\.[^./]*$', '')"


def _belong(which: str = "true") -> str:
    """SQL for which file belongs to which photo, among the photos and videos (items i) that `which` picks. It has to pick all
    of one photo's files or none, so by their photo_name. Each row has `photo`, `part`, and what the part is to it: its motion,
    raw or edit. An edit's own clip and RAW belong to the edit. Run it with parameters, as its percent signs are doubled; the
    first two are paths, and whether to take the file there as marked sensitive, whatever its row says.

    A wrong pair is worse than one that's missed. So a RAW or an edit that says it was taken at another moment is another
    phone's, whose photo had the same name. (Two videos can tell the time by different clocks: whole quarters of an hour are
    nothing.) And what's marked sensitive belongs to no photo that isn't: it would be shown, or named, by that one."""
    # (Looked up for each pair. Joined, the database reads the whole table for the few photos of a page)
    at = lambda f: f"(SELECT {_camera_sql('a.', own=True)}::timestamp FROM items a WHERE a.id = {f}.id)"        # noqa: E731
    off = f"abs(extract(epoch FROM {at('s')} - {at('p')}))"
    first = "lower(p.path), p.path"            # of two that would do, everywhere the same: the phone's own .mov before an .mp4
    return f"""
        WITH f AS MATERIALIZED (
            SELECT i.id, i.path, n.photo COLLATE "C" AS photo, n.photo <> n.plain AS edited, {_role('i.')} AS role,
                   coalesce(g.marked, i.sensitive, false) AS marked
            FROM items i CROSS JOIN LATERAL (SELECT CASE WHEN {EDITED} OR {MARKED} THEN photo_name(i.path) ELSE left(i.path, -length(i.ext)) END AS photo,
                                             CASE WHEN {MARKED} THEN {PLAIN} ELSE left(i.path, -length(i.ext)) END AS plain OFFSET 0) n
                 LEFT JOIN unnest(%s::text[], %s::bool[]) AS g(path, marked) ON g.path = i.path WHERE i.{MEDIA} AND {which}),
        e AS MATERIALIZED (SELECT * FROM f WHERE edited AND role <> 'raw'),
        stills AS MATERIALIZED (SELECT photo, bool_or(NOT edited) AS own FROM f WHERE role IN ('live', 'still') AND photo IN (SELECT photo FROM e) GROUP BY 1)
        (SELECT DISTINCT ON (s.id) s.id AS photo, s.path AS at, p.id AS part, 'motion' AS kind
         FROM f s JOIN f p ON p.photo = s.photo AND p.edited = s.edited
         WHERE s.role = 'live' AND p.role = 'clip' AND (s.marked OR NOT p.marked) ORDER BY s.id, {first})
        UNION ALL
        (SELECT s.id, s.path, p.id, 'raw' FROM f s JOIN f p ON p.photo = s.photo AND p.edited = s.edited
         WHERE s.role IN ('live', 'still') AND p.role = 'raw' AND (s.marked OR NOT p.marked) AND coalesce({off} < 5, true) ORDER BY s.id, {first})
        UNION ALL
        (SELECT DISTINCT ON (s.id) s.id, s.path, p.id, 'edit'
         FROM e p JOIN f s ON s.photo = p.photo AND NOT s.edited LEFT JOIN stills t ON t.photo = p.photo
         WHERE (s.marked OR NOT p.marked)
           AND CASE WHEN p.role IN ('live', 'still') THEN (s.role IN ('live', 'still') OR s.role = 'raw' AND NOT t.own) AND coalesce({off} < 5, true)
                    ELSE s.role IN ('clip', 'film') AND t.photo IS NULL AND coalesce({off} < 5 OR {off} < 50400 AND {off} %% 900 NOT BETWEEN 5 AND 895, true) END
         ORDER BY s.id, {first})"""


# For _belong: the photos that these paths (one more parameter) are of
THESE = "photo_name(i.path) COLLATE \"C\" = ANY(ARRAY(SELECT photo_name(p) FROM unnest(%s::text[]) p))"


def _could_be_a_part(path: str) -> bool:
    """Whether a file can be a part of a photo at all, before the database is asked for the photo."""
    name = path.rpartition("/")[2]
    ext = os.path.splitext(name)[1].lower()
    return ext in (".mov", ".mp4") or ext in config.RAW_EXT or "IMG_E" in name or "-edited" in name


class _Parts:
    """What belongs to each of these files (rows with their path, and `sensitive` where they have it)."""

    def __init__(self, c, rows) -> None:
        marks = {r["path"]: bool(r["sensitive"]) for r in rows if r.get("path") and "sensitive" in r}
        paths = [r["path"] for r in rows if r.get("path")]
        self.found = c.execute(_belong(THESE), (list(marks), list(marks.values()), paths)).fetchall() if paths else []
        self.at: dict[str, dict[str, list[int]]] = {}
        self.id: dict[int, dict[str, list[int]]] = {}
        for f in self.found:
            has = self.at.setdefault(f["at"], self.id.setdefault(f["photo"], {}))
            has.setdefault(f["kind"], []).append(f["part"])

    def of(self, path: str) -> list[tuple[str, int]]:
        """All the parts of the photo at this path, by what they are, those of its edit too."""
        has = self.at.get(path, {})
        out = [(kind, i) for kind in ("motion", "raw", "edit") for i in has.get(kind, [])]
        for e in has.get("edit", []):
            its = self.id.get(e, {})
            out += [("edit_motion", i) for i in its.get("motion", [])] + [("raw", i) for i in its.get("raw", [])]
        return out


def _live_pairs(c, rows, edits=False):
    """Says of the photos among these files that are Live Photos which video they play (`live_id`). With `edits`, for a page of
    photos, also which picture is shown for one that was edited (`edit_id`, and `edit_v` for its address), and what that plays
    (`edit_live_id`)."""
    parts = _Parts(c, rows)
    for r in rows:
        has = parts.at.get(r.get("path") or "", {})
        if "motion" in has:
            r.setdefault("live_id", has["motion"][0])
        if edits and "edit" in has:
            r["edit_id"] = has["edit"][0]
            if its := parts.id.get(r["edit_id"], {}).get("motion"):
                r["edit_live_id"] = its[0]
    _edit_versions(c, rows)
    return rows


def _edit_versions(c, rows) -> None:
    """Says beside each `edit_id` how new the edit's picture is (`edit_v`): a later edit takes the earlier one's place under
    the same id, and a picture's address is kept by the browser and the apps for days. One question for the whole page."""
    ids = [r["edit_id"] for r in rows if "edit_id" in r]
    if not ids:
        return
    at = {f["id"]: f["v"] for f in c.execute("SELECT id, floor(extract(epoch FROM mtime))::bigint AS v FROM items "
                                             "WHERE id = ANY(%s) AND mtime IS NOT NULL", (ids,))}
    for r in rows:
        if r.get("edit_id") in at:
            r["edit_v"] = at[r["edit_id"]]


def _live_halves(c, rows):
    """Which files are only a part of a photo, by their ids, as far as these can be: they aren't shown beside it. The photo
    is looked for on the NAS and not among the rows: dated by the camera, it can be a long way from its video."""
    return {f["part"] for f in _Parts(c, [{"path": r["path"]} for r in rows if _could_be_a_part(r["path"])]).found}


def _as_one(c, rows):
    """What a search found, with each photo once: without the parts of a photo that's among them. Where only a part was found, it
    stands for its photo. Says of each what it plays and shows, as _live_pairs does."""
    parts = _Parts(c, rows)
    beside = {i for r in rows for _, i in parts.of(r["path"])}
    return [r for r in _live_pairs(c, rows, edits=True) if r["id"] not in beside]


def _one_photo(c, a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Are these two files (rows with id and path) of one photo: it and a part of it, or two of its parts?"""
    if posixpath.dirname(a["path"]) != posixpath.dirname(b["path"]):
        return False
    parts = _Parts(c, [{"path": a["path"]}])
    return any({a["id"], b["id"]} <= {f["photo"], *(i for _, i in parts.of(f["at"]))} for f in parts.found)


def _part_ids(c, path: str, marked: bool | None = None) -> list[int]:
    """The parts of the photo at this path; `marked` says whether to take it as marked sensitive."""
    row = {"path": path} if marked is None else {"path": path, "sensitive": marked}
    return list(dict.fromkeys(i for _, i in _Parts(c, [row]).of(path)))


def _all_files(c, ids: list[int]) -> list[int]:
    """These files, and of each that belongs to a photo all the others of it, whichever of them it is."""
    rows = c.execute(f"SELECT id, path FROM items WHERE id = ANY(%s) AND {MEDIA}", (ids,)).fetchall()
    every = {r["id"] for r in rows}
    for at in range(0, len(rows), 250):             # (as many as the Map asks about at a time: _map_files)
        some = rows[at:at + 250]
        has: dict[int, list[int]] = {}
        of: dict[int, int] = {}
        for f in c.execute(_belong(THESE), ([], [], [r["path"] for r in some])):
            has.setdefault(f["photo"], []).append(f["part"])
            of[f["part"]] = min(f["photo"], of.get(f["part"], f["photo"]))
        for r in some:
            photo = of.get(r["id"], r["id"])
            photo = of.get(photo, photo)            # an edit's own are its photo's
            for i in (photo, *has.get(photo, [])):
                every |= {i, *has.get(i, [])}
    return sorted(every)


def _parts(c, row) -> list[dict[str, Any]]:
    """A photo's parts for its details, those that this account may see."""
    has = _Parts(c, [row]).of(row["path"])
    known = {r["id"]: r for r in accounts.visible(c.execute("SELECT id, path, name, size FROM items WHERE id = ANY(%s)", ([i for _, i in has],)).fetchall())} if has else {}
    return [{"kind": kind, **{k: known[i][k] for k in ("id", "name", "size")}} for kind, i in has if i in known]


def _photo_map(c) -> dict[int, int]:
    """Every file that's only a part of a photo, with that photo's id: kept until files change, or for the few seconds that a
    page of months is, as with a hundred thousand of them it takes most of a second."""
    from .. import memo
    return memo.get(c, "photo-of", lambda: _photo_of(c, "true"), stale=20, own=True)


def _every_part(c) -> list[int]:
    """The ids of all files that are only a part of a photo."""
    return list(_photo_map(c))


def _no_clips(c) -> tuple[str, list[Any]]:
    """SQL for a list or a count of videos: " AND it isn't the few seconds of a Live Photo", its own or its edit's. Asked for by its
    name or its ending, such a clip is a file like any other. (Kept as _photo_map is.)"""
    from .. import memo
    ids = memo.get(c, "photo-clips", lambda: [r["part"] for r in c.execute(
        f"SELECT DISTINCT part FROM ({_belong('true')}) b WHERE kind = 'motion'", ([], [])).fetchall()], stale=20, own=True)
    return (" AND id <> ALL(%s::bigint[])", [ids]) if ids else ("", [])


def _no_raw_beside(c) -> tuple[str, list[Any]]:
    """SQL for the jobs that look at what's in a photo: leaves out a RAW file whose photo is there as a JPEG or HEIC too, which
    is looked at in its place. It isn't marked as looked at, so it has its turn if that other file goes."""
    ids = _every_part(c)
    return (" AND NOT (id = ANY(%s::bigint[]) AND lower(ext) = ANY(%s))", [ids, list(config.RAW_EXT)]) if ids else ("", [])


def _photo_of(c, which: str, params: Any = ()) -> dict[int, int]:
    """For each file that's only a part of a photo, of those that `which` picks (_belong), that photo's id."""
    rows = c.execute(f"SELECT part, min(photo) AS photo FROM ({_belong(which)}) b GROUP BY 1", ([], [], *params)).fetchall()
    of = {r["part"]: r["photo"] for r in rows}
    return {part: of.get(photo, photo) for part, photo in of.items()}          # an edit's own are its photo's


def _not_a_part(c) -> tuple[str, list[Any]]:
    """SQL for a list of files with photos in it: " AND it isn't only a part of a photo". (By the type of the
    ids the database looks each up in the list. As smaller numbers it went through all of it for every file: 20 seconds.)"""
    ids = _every_part(c)
    return (" AND id <> ALL(%s::bigint[])", [ids]) if ids else ("", [])
