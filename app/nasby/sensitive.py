"""Sensitive photos and videos: nudity or sexual content, found by the vision model (the one that
reads scans) looking at each photo once, or at a frame of each video. Immich's own photos are
checked from Immich's preview of each. Marking one by hand (yes or no) always wins over the AI.

What each account sees is its own choice in Photos' options (prefs.py: photos.sensitive): shown,
blurred until tapped, or hidden from Photos, Map, Similar photos, Search and Browse. The owner can
lock "hidden" on another account; then this enforces it in the API too, thumbnails and files
included. On an Apple TV it's like that for every account, the owner's too, whatever it chose. Until a photo has been checked it counts as not sensitive.

SENSITIVE_CHECK (Settings → AI) turns the checking off. It needs the AI add-on.
"""
import io
import json
import logging
import os
import re
import subprocess
import time
from typing import Any

import requests
from psycopg.rows import dict_row
from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, formats, reading, tasks

log = logging.getLogger("nasby.sensitive")
router = APIRouter()
IMAGE_EXTS = tuple(sorted(config.PIL_IMAGE_EXT))
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".3gp", ".mts")
MAX_BYTES = 60 * 1024 * 1024


def judge(jpeg: bytes) -> bool:
    """Whether the AI add-on's vision model sees nudity or sexual content. Raises when it can't be reached."""
    a = reading.ai()
    if a is None:
        raise requests.ConnectionError("there's no AI")
    return parse(a.sensitive(jpeg))


def parse(text: str) -> bool:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    return bool(d.get("nudity") is True or d.get("sexual") is True)


def _frame(path: str) -> bytes | None:
    """A frame from a few seconds into a video, as JPEG."""
    for at in ("3", "0"):
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", at, *formats.MEDIA_ONLY, "-i", path, "-frames:v", "1", "-vf", "scale='min(1024,iw)':-2",
                                "-f", "image2", "-c:v", "mjpeg", "pipe:1"], capture_output=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode == 0 and r.stdout:
            return r.stdout
    return None


def _jpeg(path: str, ext: str) -> bytes | None:
    try:
        if ext in VIDEO_EXTS:
            return _frame(path)
        imgs = reading.page_images(path, ext)
        return imgs[0] if imgs else None
    except Exception:
        return None


def _parts(conn, path: str, marked: bool) -> list[int]:
    """The numbers of a photo's other files: a Live Photo's video, its RAW, its edit (routes/common.py). Each is a file with a row of
    its own, but it's the same scene, and the video has its sound, so it's marked with the photo: by 'photo', as sensitive_by has
    it then, and what came with the photo goes with it again. None for any other file, and not one marked sensitive beside a
    photo that isn't (`marked`): that one was marked by itself, and stays as it is."""
    from .routes.common import _part_ids
    return _part_ids(conn, path, marked)


def _photo_is_marked(conn, part: int, path: str) -> bool:
    """Whether this is a part of a photo that's marked sensitive (_parts). `path` is its own or its photo's: they go by one
    name. It can be of two, the HEIC and a JPEG made of it: then one of them marked will do."""
    from .routes.common import THESE, _part_ids
    marked = conn.execute(f"SELECT i.path FROM items i WHERE i.kind IN ('image', 'video') AND i.sensitive AND i.id <> %s AND {THESE}", (part, [path])).fetchall()
    return any(part in _part_ids(conn, r["path"], True) for r in marked)


def _short(path: str) -> bool:
    """A video that runs for a clip's few seconds. The index can't say yet of one that has just been listed: a film that
    isn't read looks like a clip there, and a mark it got by that would stay."""
    from .livephoto import SHORT
    return 0 < formats._video_seconds(os.path.join(config.DATA_ROOT, path)) < SHORT


def pass_on(conn, paths: list[str] | None = None, clips: bool = False) -> int:
    """The parts of the photos that are marked (the short video of a Live Photo, a RAW, an edit) get their photo's mark, where they
    have none: how many did. One that was found only after its photo had been marked (a phone sends the photo first), or was put
    beside it later, had none. The check gives it one when its turn comes (_look), but that takes the AI, and is off as Nasby comes: such a video stayed
    in Browse and played, also for an account made to hide such pictures. So the worker does this by itself, every minute.
    Not a file that somebody said something of by itself, and not a film beside its poster (_parts). With `paths`, only
    these files get it: for what has just been listed (scanner.index_one), before anything of it is read. A video among them
    only when it's short, or when the phone has said that it's a photo's (`clips`)."""
    from .livephoto import CLIP
    from .routes.common import THESE, _belong, _could_be_a_part
    if paths is not None:
        # Asked for every new file, thousands in a row: most can't be a part of a photo, and often nothing is marked at all
        paths = [p for p in paths if _could_be_a_part(p)]
        if not paths or not conn.execute("SELECT 1 FROM items WHERE sensitive LIMIT 1").fetchone():
            return 0
    which = "photo_name(i.path) COLLATE \"C\" = ANY(ARRAY(SELECT photo_name(path) FROM items WHERE sensitive AND kind IN ('image', 'video')))"
    if paths is not None:
        which += f" AND {THESE}"
    cur = conn.cursor(row_factory=dict_row)         # a scan's connection can give its rows as tuples
    found = cur.execute(f"""SELECT b.part, b.photo, coalesce(i.sensitive, false) AS marked, p.path FROM ({_belong(which)}) b
                            JOIN items i ON i.id = b.photo JOIN items p ON p.id = b.part""", ([], [], *([paths] if paths is not None else []))).fetchall()
    if paths is not None:
        found = [r for r in found if r["path"] in paths and (clips or not r["path"].lower().endswith(CLIP) or _short(r["path"]))]
    parts = {r["part"] for r in found if r["marked"]}
    parts |= {r["part"] for r in found if r["photo"] in parts}             # the edit's own video goes with it
    if not parts:
        return 0
    return conn.execute("""UPDATE items SET sensitive = true, sensitive_by = 'photo'
                           WHERE id = ANY(%s) AND sensitive IS NOT TRUE AND sensitive_by IS DISTINCT FROM 'you'""", (list(parts),)).rowcount


# What's still to be asked about: never looked at, or marked before another picture was saved over it. That one keeps
# its mark until it has been looked at (scanner.AGAIN). Status counts the same ones (tasks._waiting).
TODO = "(sensitive IS NULL OR sensitive_by IS NOT DISTINCT FROM 'changed')"


def _ask_again(conn) -> None:
    """Once: photos and videos that changed since they were first seen are asked about again. They used to keep the
    answer for what was there before, so an explicit picture saved over a harmless one stayed unmarked. (Since then
    the scanner sees to it when a file changes.) What a person said by hand stays, and what's on a locked drive isn't
    shown to the AI (scanner.note_locked_roads)."""
    from . import scanner
    if not db.get_state(conn, "sensitive_follows_edits"):
        conn.execute(f"""UPDATE items SET sensitive = CASE WHEN sensitive THEN true END, sensitive_by = CASE WHEN sensitive THEN 'changed' END
                         WHERE kind IN ('image', 'video') AND changed_at IS NOT NULL AND sensitive IS NOT NULL
                           AND sensitive_by IS DISTINCT FROM 'you' AND sensitive_by IS DISTINCT FROM 'changed'{scanner.unlocked_sql("path")}""")
        db.set_state(conn, "sensitive_follows_edits", "1")


# One that was set aside is tried again after ten minutes, then after as long again as it has waited by then, and in the end
# once a day (as a photo that couldn't be described: media_text.AGAIN). In a query that calls its table `a`.
AGAIN = "a.tried < now() - least(greatest(a.tried - a.at, interval '10 minutes'), interval '1 day')"
_saw = 0.0              # when the AI last looked at the plain picture (_sees)


def aside(conn) -> int:
    """How many pictures couldn't be checked when it was their turn, and wait for their next try (for Tasks)."""
    return conn.execute("SELECT (SELECT count(*) FROM sensitive_aside) + (SELECT count(*) FROM immich_sensitive_aside) AS n").fetchone()["n"]


class _Away(Exception):
    """The AI, or Immich, doesn't answer at all: there's no more of them for now."""


def _sees() -> bool:
    """Does the AI look at pictures at all? Asked with a plain one after it failed at a picture: some make a model stop (a
    very large one, say), and then it's that picture. Without its model, or the memory for it, it's all of them."""
    global _saw
    if time.time() - _saw < 600:
        return True
    from PIL import Image
    plain = io.BytesIO()
    Image.new("RGB", (640, 480), (90, 140, 200)).save(plain, "JPEG")
    try:
        judge(plain.getvalue())
    except requests.RequestException:
        return False
    _saw = time.time()
    return True


def _asked(jpeg: bytes) -> bool | None:
    """judge, for the check. None when the AI fails at this picture and not at others: it's set aside for a while, and the
    ones after it don't wait. At such a picture the check ended its turn, every time, and none after it was ever looked at.
    _Away when the AI doesn't answer at all."""
    try:
        return judge(jpeg)
    except (requests.HTTPError, requests.ReadTimeout) as e:
        log.info("sensitive: the AI couldn't look at a picture (%s)", e)
        if _sees():
            return None
        raise _Away from e
    except requests.RequestException as e:
        log.info("sensitive: couldn't reach the AI (%s)", e)
        raise _Away from e


def _look(conn, r: dict[str, Any]) -> int | None:
    """Ask about one photo or video on the NAS, and keep the answer. 1 when it has one now, 0 when there was nothing to ask
    (it can't be read, or has gone elsewhere meanwhile), None when the AI couldn't do this one (_asked)."""
    from . import scanner
    tasks.note(r["path"])
    # A part of a photo isn't asked about once the photo is marked: one frame of its video, or an edit, can look harmless
    if _photo_is_marked(conn, r["id"], r["path"]):
        conn.execute("UPDATE items SET sensitive = true, sensitive_by = 'photo' WHERE id = %s AND sensitive_by IS DISTINCT FROM 'you'", (r["id"],))
        return 1
    full = os.path.join(config.DATA_ROOT, r["path"])
    img = _jpeg(full, (r["ext"] or "").lower()) if os.path.isfile(full) else None
    if scanner.moved_on(conn, r):
        return 0
    if img is None:         # one that was marked stays so: nothing says that it's harmless now
        conn.execute(f"UPDATE items SET sensitive = coalesce(sensitive, false), sensitive_by = 'unreadable' WHERE id = %s AND {TODO}", (r["id"],))
        return 0
    flag = _asked(img)
    if flag is None:
        return None
    said = conn.execute("UPDATE items SET sensitive = %s, sensitive_by = 'ai' WHERE id = %s AND sensitive_by IS DISTINCT FROM 'you'", (flag, r["id"]))
    for part in _parts(conn, r["path"], True) if (flag or r["sensitive"]) and said.rowcount else []:
        if flag:            # looked at before its photo, or not yet: it goes with the photo, unless somebody said otherwise
            conn.execute("UPDATE items SET sensitive = true, sensitive_by = 'photo' WHERE id = %s AND sensitive_by IS DISTINCT FROM 'you'", (part,))
        elif not _photo_is_marked(conn, part, r["path"]):       # its photo's mark went: now it's asked about itself
            conn.execute("UPDATE items SET sensitive_by = 'changed' WHERE id = %s AND sensitive_by = 'photo'", (part,))
    return 1


def next_batch(conn, limit: int = 3) -> int:
    """Check a few photos and videos on the NAS, then a few of Immich's. Returns how many were checked."""
    if not config.SENSITIVE_CHECK or reading.ai() is None or db.get_state(conn, "ai_ok") == "0":
        return 0
    _ask_again(conn)
    done = 0
    from . import scanner
    todo = f"""SELECT id, path, ext, sensitive FROM items LEFT JOIN sensitive_aside a ON a.item_id = items.id
               WHERE kind IN ('image', 'video') AND {TODO} AND status IN ('done', 'extracted')
                 AND lower(ext) = ANY(%s) AND size <= %s{scanner.reachable_sql(conn)}"""
    args = (list(IMAGE_EXTS + VIDEO_EXTS), MAX_BYTES)
    try:
        rows = conn.execute(f"{todo} AND a.item_id IS NULL ORDER BY id DESC LIMIT %s", (*args, limit)).fetchall()
        for r in rows:
            got = _look(conn, r)
            if got is None:
                conn.execute("INSERT INTO sensitive_aside (item_id) VALUES (%s) ON CONFLICT (item_id) DO NOTHING", (r["id"],))
            done += got or 0
        # With what this turn has left, those that were set aside have another try. One at least: a picture that the AI can
        # do by now would wait for every new one, and those keep coming
        for r in conn.execute(f"{todo} AND {AGAIN} ORDER BY a.tried LIMIT %s", (*args, max(1, limit - len(rows)))).fetchall():
            got = _look(conn, r)
            if got is None:
                conn.execute("UPDATE sensitive_aside SET tried = now() WHERE item_id = %s", (r["id"],))
            done += got or 0
        # What has its answer by now, from the AI or from a person, isn't waited for any more
        conn.execute(f"DELETE FROM sensitive_aside a USING items WHERE items.id = a.item_id AND NOT {TODO}")
        return done + immich_batch(conn, max(0, limit - done))
    except _Away:
        return done


def _look_at_asset(asset_id: str) -> bool | None:
    """Ask about one of Immich's photos, by its preview. None when there's no answer to be had of this one now: Immich has
    no preview of it (it said so, having listed the photo a moment ago), or the AI fails at it and not at others. _Away
    when Immich or the AI doesn't answer at all."""
    from .connectors import immich
    try:
        data, _ = immich.thumbnail_sized(asset_id, "preview")
    except requests.HTTPError as e:
        log.info("sensitive: no preview of %s (%s)", asset_id, e)
        return None
    except requests.RequestException as e:
        log.info("sensitive: %s", e)
        raise _Away from e
    return _asked(data)


def immich_batch(conn, limit: int) -> int:
    """Check a few of Immich's photos. How many got their answer. A photo there's none to be had of is set aside for a while
    and has had its turn, like one that was checked: at such a photo the turn ended, every time, and no photo on its page
    or after it was ever checked."""
    from .connectors import immich
    from .media_text import _gone
    if not limit or not immich.enabled():
        return 0
    page = int(db.get_state(conn, "sensitive_page") or 1)
    done = tried = 0                                    # tried: checked, or set aside
    keep = "INSERT INTO immich_sensitive (asset_id, sensitive) VALUES (%s, %s) ON CONFLICT (asset_id) DO NOTHING"
    try:
        for pg in ([1, page] if page > 1 else [1]):      # the newest first, then on through the library
            try:
                res = immich.timeline(pg, size=100)
            except Exception as e:
                log.info("sensitive: couldn't list Immich's photos (%s)", e)
                return done
            ids = [a["id"] for a in res["items"]]
            have = {r["asset_id"] for r in conn.execute("""SELECT asset_id FROM immich_sensitive WHERE asset_id = ANY(%s)
                                                           UNION ALL SELECT asset_id FROM immich_sensitive_aside WHERE asset_id = ANY(%s)""", (ids, ids))}
            todo = [a for a in res["items"] if a["id"] not in have]
            for a in todo[: limit - tried]:
                flag = _look_at_asset(a["id"])
                tried += 1
                if flag is None:
                    conn.execute("INSERT INTO immich_sensitive_aside (asset_id) VALUES (%s) ON CONFLICT (asset_id) DO NOTHING", (a["id"],))
                    continue
                conn.execute(keep, (a["id"], flag))
                done += 1
            if tried >= limit:
                break
            if pg == page and not todo:
                db.set_state(conn, "sensitive_page", str(res["next"] or 1))
        # Those that were set aside have another try, as the NAS's own do (next_batch)
        for r in conn.execute(f"SELECT asset_id FROM immich_sensitive_aside a WHERE {AGAIN} ORDER BY a.tried LIMIT %s", (max(1, limit - tried),)).fetchall():
            flag = _look_at_asset(r["asset_id"])
            if flag is not None:
                conn.execute(keep, (r["asset_id"], flag))
                done += 1
            if flag is not None or _gone(r["asset_id"]):    # (deleted in Immich since it was set aside)
                conn.execute("DELETE FROM immich_sensitive_aside WHERE asset_id = %s", (r["asset_id"],))
            else:
                conn.execute("UPDATE immich_sensitive_aside SET tried = now() WHERE asset_id = %s", (r["asset_id"],))
    except _Away:
        pass
    return done


# ---------------------------------------------------------------- what an account may see
def mode() -> str:
    from . import prefs
    if accounts.on_tv() or accounts.current().get("hides"):          # an assistant's (the Assistants add-on): it's never shown them, nor that there are any
        return "hide"
    return prefs.sensitive_mode()


def hiding() -> bool:
    return mode() == "hide"


def sql(alias: str = "") -> str:
    """ " AND NOT sensitive" for the account making this request, if it hides them."""
    return f" AND NOT coalesce({alias}sensitive, false)" if hiding() else ""


def immich_flags(conn, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    return {r["asset_id"] for r in conn.execute("SELECT asset_id FROM immich_sensitive WHERE asset_id = ANY(%s) AND sensitive", (ids,))}


def check_item(conn, item_id: int) -> None:
    """Refuse a sensitive file or thumbnail to an account that hides them."""
    if conn.execute("SELECT 1 FROM items WHERE id = %s AND sensitive", (item_id,)).fetchone() and hiding():
        raise HTTPException(404, "not found")


def made_to_hide(conn, who=None) -> bool:
    """The owner made this account (or `who`) hide them, or it's on an Apple TV: for it, a sensitive file isn't there."""
    from . import prefs
    return accounts.on_tv(who) or prefs.locks_for(conn, who or accounts.current()).get("photos.sensitive") == "hide"


def check_details(conn, item_id: int) -> None:
    """Refuse what's known about a sensitive file (its name, folder, summary), and what's done with it by its number,
    to an account the owner made hide them. One that hides them by its own choice still gets it: it has the file's
    page open when it marks one, the iPhone app reads that page again then, and there the mark is taken back."""
    if made_to_hide(conn) and conn.execute("SELECT 1 FROM items WHERE id = %s AND sensitive", (item_id,)).fetchone():
        raise HTTPException(404, "not found")


# ---------------------------------------------------------------- naming them
# "Hide them everywhere" is about names too. A list of what went on (`listed`) leaves a marked file out, or doesn't say which it
# is, for every account that hides them, also by its own choice. What's done with one (undo, put back) is refused only to an
# account the owner made hide them: one that chose to has the file's page open when it marks or moves it.
A_MARKED_ONE = "a sensitive photo or video"
_MARKED = """SELECT id, path FROM items WHERE sensitive
             UNION ALL SELECT item_id, item->>'path' FROM trash_kept WHERE (item->>'sensitive')::boolean
             UNION ALL SELECT item_id, path FROM gone_files g WHERE sensitive AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = g.item_id)"""


def _left_out(conn, listed: bool) -> bool:
    return hiding() if listed else made_to_hide(conn)


def places(conn) -> set[str]:
    """Every place where a marked file is, or was before it was renamed, moved or went: what no line may name to an account that
    hides them. Empty for one that doesn't."""
    if not hiding():
        return set()
    cur = conn.cursor(row_factory=dict_row)
    found = {r["path"] for r in cur.execute(f"""WITH marked AS ({_MARKED})
        SELECT path FROM marked
        UNION SELECT path FROM trash_kept WHERE (item->>'sensitive')::boolean
        UNION SELECT unnest(ARRAY[from_path, to_path]) FROM moves WHERE item_id IN (SELECT id FROM marked)""")} - {None}
    if found:       # a folder that was renamed or moved is one move, whatever was in it. The latest first, back from where things are
        for m in cur.execute("SELECT from_path, to_path FROM moves WHERE item_id IS NULL ORDER BY id DESC").fetchall():
            to = m["to_path"]
            found |= {m["from_path"] + p[len(to):] for p in found if p == to or p.startswith(to + "/")}
    return found


def name_sql(expr: str, alias: str = "") -> str:
    """What a message or a list calls a file: `expr`, but not which one it is when it's sensitive and this account hides those."""
    return f"CASE WHEN coalesce({alias}sensitive, false) THEN '{A_MARKED_ONE}' ELSE {expr} END" if hiding() else expr


def unnamed(text: str, marked: set[str]) -> str:
    """`text` without the names of what's in `marked` (places): each is replaced where it stands as a whole."""
    if not text or not marked:
        return text
    exts = {os.path.splitext(p)[1] for p in marked} - {""}
    if not exts:
        return text
    starts = [0, *(m.end() for m in re.finditer(r"[ (\"'=:“]", text))]
    out, done = [], 0
    for m in re.finditer("(?:" + "|".join(map(re.escape, sorted(exts, key=len, reverse=True))) + r")(?![^\W_])", text):
        at = next((s for s in starts if done <= s < m.start() and text[s:m.end()] in marked), None)
        if at is not None:
            out += [text[done:at], A_MARKED_ONE]
            done = m.end()
    return "".join(out) + text[done:]


def lines(conn) -> list[int]:
    """The numbers of the lines of the activity log that name a marked file, for an account that hides them."""
    if not hiding():
        return []
    marked = {re.sub(r"[\x00-\x1f]", " ", p) for p in places(conn)}           # as a line has it (activity.log)
    exts = {os.path.splitext(p)[1] for p in marked} - {""}
    like = ["%" + e.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for e in exts]
    rows = conn.cursor(row_factory=dict_row).execute(
        """SELECT id, detail FROM (SELECT id, detail FROM activity UNION ALL SELECT id, detail FROM tv_activity) AS kept WHERE detail LIKE ANY(%s::text[]) OR detail ~ '^Marked .+ as sensitive$' OR length(detail) >= 400""",
        (like,)).fetchall()
    # "Marked ... as sensitive" is about one whatever it's called now, also when it was renamed outside Nasby. And a line that
    # was cut off can have lost the end of a name, by which it would be known
    return [r["id"] for r in rows if re.match(r"Marked .+ as sensitive$", r["detail"]) or (marked and len(r["detail"]) >= 400)
            or unnamed(r["detail"], marked) != r["detail"]]


def ids_sql(conn, col: str) -> str:
    """ " AND ..." that leaves out the rows about a marked file (`col` is its number), for an account the owner made hide them."""
    return f" AND NOT EXISTS (SELECT 1 FROM ({_MARKED}) marked WHERE marked.id = {col})" if made_to_hide(conn) else ""


def moves_sql(conn, listed: bool = False) -> str:
    """For the rows of "moves" that an account is told of (`listed`), or may undo: " AND ..." that leaves out the moves of a file
    that's marked sensitive. For an account the owner made hide them that file isn't there, and so neither is what was done
    with it. A move's file is the one of its number, wherever that is by now, also in the Trash
    (what's known about it waits there with it: organize.keep) or gone for good (gone_files), and the one that lies at either
    of its two places. The move that put a file back from the Trash names no number: the one that had taken it there does."""
    if not _left_out(conn, listed):
        return ""
    return """ AND NOT EXISTS (SELECT 1 FROM (SELECT coalesce(moves.item_id, (SELECT p.item_id FROM moves p WHERE p.to_path = moves.from_path AND p.id < moves.id
                                                                              ORDER BY p.id DESC LIMIT 1)) AS id) f
                               WHERE EXISTS (SELECT 1 FROM items s WHERE (s.id = f.id OR s.path IN (moves.from_path, moves.to_path)) AND s.sensitive)
                                  OR EXISTS (SELECT 1 FROM trash_kept k WHERE (k.item_id = f.id OR k.path IN (moves.from_path, moves.to_path))
                                             AND (k.item->>'sensitive')::boolean)
                                  OR EXISTS (SELECT 1 FROM gone_files g WHERE g.item_id = f.id AND g.sensitive AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = g.item_id)))"""


def events_sql(conn) -> str:
    """The same for the rows of "file_events" (What changed), which know a file by its place alone: not those of a place where a
    marked file is, or was before it was moved or went."""
    if not made_to_hide(conn):
        return ""
    return """ AND path NOT IN (WITH marked AS (SELECT id, path FROM items WHERE sensitive
                                             UNION ALL SELECT item_id, item->>'path' FROM trash_kept WHERE (item->>'sensitive')::boolean
                                             UNION ALL SELECT item_id, path FROM gone_files g WHERE sensitive AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = g.item_id))
                             SELECT path FROM marked WHERE path IS NOT NULL
                             UNION ALL SELECT unnest(ARRAY[m.from_path, m.to_path]) FROM moves m WHERE m.item_id IN (SELECT id FROM marked))"""


def in_trash(conn, only: str | None = None, listed: bool = False) -> set[str]:
    """Where in the Trash the files lie that are marked sensitive, when the owner made this account hide them (`listed`: or it
    chose to, for the Trash's page and "Empty Trash", which mustn't delete what it didn't show): to it they
    aren't in there, as they weren't where they came from. All of them, or `only` the one at this place if it's one. Empty for
    every other account. (What's known about a file waits in the Trash with it: organize.keep.) A folder that went in whole
    is one thing in there, and is listed and put back as that, as it's moved as one in Browse."""
    if not _left_out(conn, listed):
        return set()
    return {r["path"] for r in conn.execute("""SELECT path FROM trash_kept WHERE starts_with(path, '_to_delete/') AND (item->>'sensitive')::boolean
                                               AND (%s::text IS NULL OR path = %s)""", (only, only))}


def check_asset(conn, asset_id: str) -> None:
    if hiding() and immich_flags(conn, [asset_id]):
        raise HTTPException(404, "not found")


def mark_immich(conn, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Immich photos with their flag, minus the flagged ones for an account that hides them."""
    flags = immich_flags(conn, [a["id"] for a in items])
    for a in items:
        a["sensitive"] = a["id"] in flags
    return [a for a in items if not a["sensitive"]] if hiding() else items


# ---------------------------------------------------------------- API
def _may_unmark(conn, marked: bool | None) -> bool:
    """Whether this account's "not sensitive" changes anything, of a picture that's marked or not, or that nobody has checked
    yet (None). An account the owner made hide these can't say one isn't sensitive after all, and so see it again: for that
    account it isn't there. Nor does its word stand for the check that hasn't come to a picture yet: the AI would never
    look at that one, and it would stay in sight of every account that's to be spared such pictures. Of one that was
    checked and is fine it says nothing new, and nothing is written: a person's word would hold when another picture is
    saved over that one. One that hides them by its own choice may: it could as well change its option."""
    if not made_to_hide(conn):
        return True
    if marked:
        raise HTTPException(404, "not found")
    if marked is None:
        raise HTTPException(403, "Your account can't say that of a picture nobody has checked yet. Ask the owner")
    return False


@router.post("/api/items/{item_id}/sensitive")
def mark(item_id: int, request: Request, body: dict = Body(...)):
    on = bool(body.get("on"))
    with db.connect() as c:
        # Every check comes before the change: each statement is saved as it runs, so a refusal after it undoes nothing
        r = c.execute("SELECT path, sensitive FROM items WHERE id = %s", (item_id,)).fetchone()
        if not r:
            raise HTTPException(404, "No such file")
        accounts.check_path(r["path"])
        accounts.need("organize", r["path"])
        if not on and not _may_unmark(c, r["sensitive"]):
            return {"ok": True, "sensitive": False}
        # Its parts with it: only the still of a Live Photo was marked, and its video stayed in Browse and in Search and
        # played, also for an account made to hide such pictures
        parts = _parts(c, r["path"], on or bool(r["sensitive"]))
        with c.transaction():
            c.execute("UPDATE items SET sensitive = %s, sensitive_by = 'you' WHERE id = %s", (on, item_id))
            for part in parts:
                if on:
                    c.execute("UPDATE items SET sensitive = true, sensitive_by = 'photo' WHERE id = %s AND sensitive IS NOT TRUE", (part,))
                elif not _photo_is_marked(c, part, r["path"]):       # not while it's another photo's too, which is still marked
                    # and not one that was marked by itself, before or since: that was said of this file
                    c.execute("""UPDATE items SET sensitive = false, sensitive_by = 'you'
                                 WHERE id = %s AND (sensitive IS NOT TRUE OR sensitive_by = 'photo')""", (part,))
    activity.log("settings", f"Marked {r['path']} as {'sensitive' if on else 'not sensitive'}", request)
    return {"ok": True, "sensitive": on}


@router.post("/api/immich/asset/{asset_id}/sensitive")
def mark_asset(asset_id: str, body: dict = Body(...)):
    from .connectors import immich
    if not immich.allowed() or not immich.valid_id(asset_id):
        raise HTTPException(404)
    with db.connect() as c:
        if not body.get("on"):
            had = c.execute("SELECT sensitive FROM immich_sensitive WHERE asset_id = %s", (asset_id,)).fetchone()
            if not _may_unmark(c, had["sensitive"] if had else None):
                return {"ok": True, "sensitive": False}
        c.execute("""INSERT INTO immich_sensitive (asset_id, sensitive, by) VALUES (%s, %s, 'you')
                     ON CONFLICT (asset_id) DO UPDATE SET sensitive = EXCLUDED.sensitive, by = 'you', at = now()""", (asset_id, bool(body.get("on"))))
    return {"ok": True, "sensitive": bool(body.get("on"))}


@router.get("/api/sensitive")
def status():
    """How far the checking has got (Photos' options)."""
    if not accounts.runs_it():
        raise HTTPException(403)
    with db.connect() as c:
        r = c.execute(f"""SELECT count(*) FILTER (WHERE NOT {TODO}) AS checked, count(*) AS total, count(*) FILTER (WHERE sensitive) AS flagged
                          FROM items WHERE kind IN ('image', 'video')""").fetchone()
        from .connectors import immich
        im = c.execute("SELECT count(*) AS checked, count(*) FILTER (WHERE sensitive) AS flagged FROM immich_sensitive WHERE %s", (immich.allowed(),)).fetchone()
    return {"on": config.SENSITIVE_CHECK, "nas_checked": r["checked"], "nas_total": r["total"], "nas_flagged": r["flagged"],
            "immich_checked": im["checked"], "immich_flagged": im["flagged"]}
