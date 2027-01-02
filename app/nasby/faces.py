"""People: the faces in the NAS's photos, grouped by person, without Immich.

The worker looks at each photo once (next_batch): YuNet finds the faces and SFace turns each one
into 128 numbers that are close together for the same person (OpenCV Zoo models, baked into the
image: get_models.py). A new face joins the person whose faces it's closest to, if it's close
enough; two close faces with no person yet start one. People get a name when someone names them
on the People page, and can be merged, split one face at a time, or hidden. A face can also be marked by
hand (faces.by_hand); where no face can be made out in the frame its numbers are all zero, which is close
to nothing (the distance is NaN, never under SAME or JOIN).

Nothing leaves the NAS: the models run here, on the CPU, a few photos at a time while nobody is
using the page (background.py).
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse

from . import accounts, config, db, marks, organize, sensitive, sizing, tasks
from .routes.common import _id, _live_pairs, _no_raw_beside, _part_ids, _photo_of, _taken_said, _taken_sql

log = logging.getLogger("nasby.faces")
router = APIRouter()

MODELS = os.environ.get("FACE_MODELS", "/app/models")
DETECT = "face_detection_yunet_2023mar.onnx"
RECOGNIZE = "face_recognition_sface_2021dec.onnx"
MAX_SIDE = 1280            # photos are looked at this size (faces smaller than ~1/40 of it are skipped)
MIN_FACE = 36              # pixels, at MAX_SIDE
MIN_SCORE = 0.86           # how sure YuNet must be it's a face
SAME = 0.55                # cosine distance under which two faces are taken as the same person
JOIN = 0.50                # stricter, for two faces that start a new person together
BATCH = 12
SHOW_AT = 3                # a person shows on the People page once they're in this many photos
SMALLEST = 0.01            # a frame drawn by hand is at least this much of the picture, each way
NO_NUMBERS = str([0.0] * 128)

_lock = threading.Lock()
_models: Any = None


def available() -> bool:
    return os.path.isfile(os.path.join(MODELS, DETECT)) and os.path.isfile(os.path.join(MODELS, RECOGNIZE))


_used = 0.0


def rest() -> None:
    """Give the models' memory back when no face was looked for in ten minutes (two with little memory)."""
    global _models
    with _lock:
        if _models is not None and time.time() - _used > sizing.model_rest():
            _models = None


def _load():
    global _models, _used
    with _lock:
        _used = time.time()
        if _models is None:
            import cv2
            det = cv2.FaceDetectorYN.create(os.path.join(MODELS, DETECT), "", (320, 320), MIN_SCORE, 0.3, 50)
            rec = cv2.FaceRecognizerSF.create(os.path.join(MODELS, RECOGNIZE), "")
            _models = (det, rec)
        return _models


def _open(path: str, side: int = MAX_SIDE):
    """The photo, upright and at most `side` across, as an OpenCV (BGR) array; None if unreadable."""
    import numpy as np

    from . import thumbs
    try:
        return np.asarray(thumbs.picture(path, side))[:, :, ::-1].copy()
    except Exception:
        return None


def detect(img) -> list[dict[str, Any]]:
    """Faces in an image: each {"box": [x, y, w, h] as fractions of the image, "score", "vec"}."""
    import numpy as np
    det, rec = _load()
    h, w = img.shape[:2]
    with _lock:
        det.setInputSize((w, h))
        _, found = det.detect(img)
        out = []
        for f in (found if found is not None else []):
            x, y, fw, fh, score = float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])
            if fw < MIN_FACE or fh < MIN_FACE or score < MIN_SCORE:
                continue
            crop = rec.alignCrop(img, f)
            v = rec.feature(crop).flatten().astype("float32")
            n = float(np.linalg.norm(v)) or 1.0
            out.append({"box": [max(0.0, x / w), max(0.0, y / h), min(1.0, fw / w), min(1.0, fh / h)],
                        "score": score, "vec": (v / n).tolist()})
    return out


# ---------------------------------------------------------------- frames
def _overlap(a: list[float], b: list[float]) -> float:
    """How much two frames (x, y, width, height) have in common, of what they cover together: 0 to 1."""
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    both = max(0.0, w) * max(0.0, h)
    return both / (a[2] * a[3] + b[2] * b[3] - both) if both else 0.0


def _middle_in(a: list[float], b: list[float]) -> bool:
    return b[0] <= a[0] + a[2] / 2 <= b[0] + b[2] and b[1] <= a[1] + a[3] / 2 <= b[1] + b[3]


def _same_spot(a: list[float], b: list[float]) -> bool:
    """Do two frames mean one face? One drawn by hand is often looser than the detector's; two heads side by side
    don't have each other's middle inside."""
    o = _overlap(a, b)
    return o >= 0.4 or (o >= 0.15 and _middle_in(a, b) and _middle_in(b, a))


def _numbers(path: str, box: list[float]) -> tuple[list[float], float] | None:
    """The 128 numbers (and how sure the detector is) of the face in this frame, drawn by hand; None when none can be
    made out there, or faces can't or shouldn't be looked for here."""
    if not config.FACES or not available():
        return None
    try:
        from PIL import Image
        img = _open(path, 4096)                 # a small face in a big picture needs its pixels
        if img is None:
            return None
        H, W = img.shape[:2]
        x, y, w, h = box
        left, top = int(max(0.0, x - w / 2) * W), int(max(0.0, y - h / 2) * H)       # with room around it, as the detector likes
        cut = img[top:int(min(1.0, y + h * 1.5) * H), left:int(min(1.0, x + w * 1.5) * W)]
        ch, cw = cut.shape[:2]
        k = 480 / max(cw, ch)
        import numpy as np
        small = np.asarray(Image.fromarray(np.ascontiguousarray(cut)).resize((max(1, round(cw * k)), max(1, round(ch * k)))))
        best: tuple[float, list[float], float] | None = None
        for f in detect(small):
            fx, fy, fw, fh = f["box"]
            at = [(left + fx * cw) / W, (top + fy * ch) / H, fw * cw / W, fh * ch / H]
            # Only the face that was framed: not a neighbour's, nor a small one somewhere in a big frame
            if _middle_in(at, box) and _middle_in(box, at) and at[2] * at[3] >= 0.15 * w * h and (best is None or _overlap(at, box) > best[0]):
                best = (_overlap(at, box), f["vec"], f["score"])
        return (best[1], best[2]) if best else None
    except Exception as e:                      # the mark is stored all the same
        log.info("the face marked in %s: %s", path, e)
        return None


# ---------------------------------------------------------------- grouping
def assign(conn, face_id: int, vec: list[float]) -> int | None:
    """Put a new face with the person it matches, or start a person with a matching loose face."""
    near = conn.execute("""SELECT id, person_id, embedding <=> %s::vector AS d FROM faces
                           WHERE id <> %s AND NOT rejected ORDER BY embedding <=> %s::vector LIMIT 8""",
                        (str(vec), face_id, str(vec))).fetchall()
    votes: dict[int, list[float]] = {}
    for r in near:
        if r["person_id"] and r["d"] < SAME:
            votes.setdefault(r["person_id"], []).append(r["d"])
    if votes:
        pid = min(votes, key=lambda p: (-len(votes[p]), min(votes[p])))
    else:
        loose = next((r for r in near if not r["person_id"] and r["d"] < JOIN), None)
        if not loose:
            return None
        pid = conn.execute("INSERT INTO people DEFAULT VALUES RETURNING id").fetchone()["id"]
        conn.execute("UPDATE faces SET person_id = %s WHERE id = %s", (pid, loose["id"]))
    conn.execute("UPDATE faces SET person_id = %s WHERE id = %s", (pid, face_id))
    return pid


def _look_again(conn) -> None:
    """Once: photos that changed since they were first seen are looked at again. They used to keep the faces of what
    was there before, and nobody in another picture saved under the name was ever found. (Since then the scanner
    sees to it when a photo changes.)"""
    if not db.get_state(conn, "faces_follow_edits"):
        conn.execute("UPDATE items SET faces_checked = false WHERE kind = 'image' AND faces_checked AND changed_at IS NOT NULL")
        db.set_state(conn, "faces_follow_edits", "1")
    # Once: RAW photos couldn't be opened here, and were marked as looked at all the same
    if not db.get_state(conn, "faces_in_raw"):
        conn.execute("""UPDATE items i SET faces_checked = false WHERE kind = 'image' AND faces_checked AND lower(ext) = ANY(%s)
                        AND NOT EXISTS (SELECT 1 FROM faces f WHERE f.item_id = i.id)""", (list(config.RAW_EXT),))
        db.set_state(conn, "faces_in_raw", "1")


def _leave_the_marked(conn, item_id: int, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the detector found in a photo, without the faces that somebody marked in it by hand: those stay as they are,
    also when nothing is found there. One found at the same spot is that face. One with the same numbers elsewhere is
    too, moved (the picture was cut or turned)."""
    mine = conn.execute("SELECT id, box, vector_norm(embedding) AS norm FROM faces WHERE item_id = %s AND by_hand", (item_id,)).fetchall()
    taken: dict[int, int] = {}                  # what was found -> the marked face it is
    for _, i, fid in sorted((-_overlap(f["box"], m["box"]), i, m["id"]) for i, f in enumerate(found) for m in mine
                            if _same_spot(f["box"], m["box"])):
        if i not in taken and fid not in taken.values():
            taken[i] = fid
            # Marked where nothing could be made out, and now something is: from here on it's recognized by it
            conn.execute("""UPDATE faces SET embedding = %s::vector, score = %s WHERE id = %s AND vector_norm(embedding) = 0""",
                         (str(found[i]["vec"]), found[i]["score"], fid))
    for i, f in enumerate(found):
        for m in mine:
            if i in taken or m["id"] in taken.values() or not m["norm"]:
                continue
            if conn.execute("UPDATE faces SET box = %s WHERE id = %s AND embedding <=> %s::vector < %s RETURNING id",
                            (f["box"], m["id"], str(f["vec"]), SAME)).fetchone():
                taken[i] = m["id"]
    return [f for i, f in enumerate(found) if i not in taken]


def next_batch(conn, n: int = BATCH) -> int:
    """Look at the next few photos nobody has checked for faces. Returns how many it looked at."""
    if not available() or not config.FACES:
        return 0
    _look_again(conn)
    from . import scanner
    once, op = _no_raw_beside(conn)
    rows = conn.execute(f"""SELECT id, path FROM items WHERE kind = 'image' AND NOT faces_checked{once}{scanner.reachable_sql(conn)}
                            ORDER BY id DESC LIMIT %s""", (*op, n)).fetchall()
    for r in rows:
        tasks.note(r["path"])
        img = _open(os.path.join(config.DATA_ROOT, r["path"]))
        if scanner.moved_on(conn, r):
            continue
        found, looked = [], False
        if img is not None:
            try:
                found, looked = detect(img), True
            except Exception as e:
                log.info("faces in %s: %s", r["path"], e)
        with conn.transaction():
            # Nobody marks a face in this photo by hand in between (mark_face waits for the same row)
            conn.execute("SELECT 1 FROM items WHERE id = %s FOR NO KEY UPDATE", (r["id"],))
            found = _leave_the_marked(conn, r["id"], found)
            # A photo that's looked at again (it changed: scanner.AGAIN, and giving it a rating does that too) has faces already.
            # One that's found again stays the one it was, where it is now: whose it is, what somebody said of it by hand, and
            # whether it's the one a person is shown with. The closest go together first, or two who look alike would change places.
            near = sorted((k["d"], i, k["id"]) for i, f in enumerate(found) for k in conn.execute(
                "SELECT id, embedding <=> %s::vector AS d FROM faces WHERE item_id = %s AND NOT by_hand", (str(f["vec"]), r["id"])).fetchall())
            again: dict[int, int] = {}
            for d, i, fid in near:
                if d < SAME and i not in again and fid not in again.values():
                    again[i] = fid
            if looked:              # and one that isn't in the picture any more goes: its person would be shown a photo of somebody else
                conn.execute("DELETE FROM faces WHERE item_id = %s AND NOT by_hand AND id <> ALL(%s)", (r["id"], list(again.values())))
            for i, f in enumerate(found):
                if i in again:
                    was = conn.execute("UPDATE faces SET box = %s, score = %s, embedding = %s::vector WHERE id = %s RETURNING person_id, manual",
                                       (f["box"], f["score"], str(f["vec"]), again[i])).fetchone()
                    if was["person_id"] or was["manual"]:
                        continue
                else:
                    again[i] = conn.execute("INSERT INTO faces (item_id, box, score, embedding) VALUES (%s, %s, %s, %s::vector) RETURNING id",
                                            (r["id"], f["box"], f["score"], str(f["vec"]))).fetchone()["id"]
                assign(conn, again[i], f["vec"])
            conn.execute("UPDATE items SET faces_checked = true WHERE id = %s", (r["id"],))
    return len(rows)


# ---------------------------------------------------------------- the People page
def _seen(alias: str = "i") -> tuple[str, list]:
    """What this account may see of the photos (its folders, sensitive photos hidden if it hides them)."""
    sc, sp = accounts.scope_sql(f"{alias}.path")
    return sc + sensitive.sql(f"{alias}."), sp


def _whole(c, pid: int | None = None) -> tuple[str, list[Any]]:
    """SQL for the photos (items i) that the faces (f) are in, or only this person's: somebody in a photo's edit, or in its RAW,
    is in that photo, which is one however many files it has."""
    of = _photo_of(c, r"""photo_name(i.path) COLLATE "C" = ANY(ARRAY(SELECT photo_name(n.path) FROM faces f JOIN items n ON n.id = f.item_id
                          WHERE (n.ext = ANY(%s) OR n.path LIKE '%%IMG\_E%%' OR n.path LIKE '%%-edited%%') AND (%s::bigint IS NULL OR f.person_id = %s)))""",
                   (list(config.RAW_EXT), pid, pid))
    if not of:
        return "JOIN items i ON i.id = f.item_id", []
    return ("LEFT JOIN unnest(%s::bigint[], %s::bigint[]) AS o(part, photo) ON o.part = f.item_id JOIN items i ON i.id = coalesce(o.photo, f.item_id)",
            [list(of), list(of.values())])


def _known() -> tuple[str, list]:
    """SQL (over `people p`) that leaves out who's in no photo this account may see: somebody who is only in another's
    private photos, or only in pictures it hides, isn't there for it, by their name or by their number (which is easily
    guessed: 1, 2, 3). The owner knows everybody."""
    if accounts.is_owner():
        return "", []
    sc, sp = _seen()
    return (f" AND EXISTS (SELECT 1 FROM faces f JOIN items i ON i.id = f.item_id WHERE f.person_id = p.id AND NOT f.rejected{sc})", sp) if sc else ("", [])


def _person(c, pid: int) -> dict[str, Any]:
    """Somebody by their number, which is easily guessed."""
    known, kp = _known()
    p = c.execute(f"SELECT id, name, hidden, birthday::text AS birthday FROM people p WHERE id = %s{known}", (pid, *kp)).fetchone()
    if not p:
        raise HTTPException(404, "not found")
    return dict(p)


@router.get("/api/people")
def people(hidden: int = 0, all: int = 0):
    sc, sp = _seen()
    with db.connect() as c:
        photos, pp = _whole(c)
    rows = conn_rows(f"""
        SELECT p.id, p.name, p.hidden, p.birthday::text AS birthday, count(DISTINCT i.id) AS photos,
               (array_agg(f.id ORDER BY (p.cover_face = f.id) DESC, f.score DESC))[1] AS cover
        FROM people p JOIN faces f ON f.person_id = p.id {photos}
        WHERE NOT f.rejected {'' if hidden else 'AND NOT p.hidden'} {sc}
        GROUP BY p.id HAVING count(DISTINCT i.id) >= %s OR p.name IS NOT NULL
        ORDER BY (p.name IS NULL), count(DISTINCT i.id) DESC LIMIT 500""", [*pp, *sp, 1 if all else SHOW_AT])
    from . import scanner
    with db.connect() as c:
        here = scanner.reachable_sql(c, "i.")           # as next_batch takes them: not what's on a drive that's away
        once, op = _no_raw_beside(c)
        state = {"available": available(), "on": config.FACES,
                 "left": c.execute(f"SELECT count(*) AS n FROM items i WHERE i.kind = 'image' AND NOT i.faces_checked{once}{sc}{here}", [*op, *sp]).fetchone()["n"],
                 "faces": c.execute(f"SELECT count(*) AS n FROM faces f JOIN items i ON i.id = f.item_id WHERE true{sc}" if sc
                                    else "SELECT count(*) AS n FROM faces", sp).fetchone()["n"]}
    return {"people": rows, **state}


def conn_rows(sql: str, params: list) -> list[dict[str, Any]]:
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, params)]


# Nobody, and nothing waiting to go back to them (delete_face): a face marked by hand remembers the group it came from
NOBODYS = """NOT EXISTS (SELECT 1 FROM faces WHERE person_id = p.id)
             AND NOT EXISTS (SELECT 1 FROM faces WHERE before->'person' = to_jsonb(p.id))"""


def _confirmed(c, pid: int, but: int = 0) -> None:
    """Somebody has said who this is (named, merged, a birthday, another of their faces): from here on Undo of a mark
    that gave them their name leaves it. `but`: a second click on that very mark says nothing new."""
    c.execute("UPDATE faces SET before = before - 'named' WHERE before->'person' = to_jsonb(%s::bigint) AND id <> %s", (pid, but))


def _called(c, name: str, but: int = 0) -> dict[str, Any] | None:
    """Who goes by this name already, of those this account knows (_known), other than `but`."""
    known, kp = _known()
    return c.execute(f"SELECT id, name FROM people p WHERE lower(name) = lower(%s) AND id <> %s{known} ORDER BY id LIMIT 1", (name, but, *kp)).fetchone()


@router.get("/api/people/{pid}")
def person(pid: int, offset: int = Query(0, ge=0), limit: int = Query(120, ge=1, le=500)):
    sc, sp = _seen()
    with db.connect() as c:
        p = _person(c, pid)
        whole, wp = _whole(c, pid)
        photos = c.execute(f"""SELECT DISTINCT ON ({_taken_sql("i.")}, i.id) i.id, i.name, i.path, i.mtime, i.kind, i.sensitive, f.id AS face, {_taken_said("i.")} AS taken
                               FROM faces f {whole}
                               WHERE f.person_id = %s AND NOT f.rejected {sc}
                               ORDER BY {_taken_sql("i.")} DESC NULLS LAST, i.id DESC, (f.item_id = i.id) DESC LIMIT %s OFFSET %s""",
                           [*wp, pid, *sp, limit, offset]).fetchall()
        total = c.execute(f"SELECT count(DISTINCT i.id) AS n FROM faces f {whole} "
                          f"WHERE f.person_id = %s AND NOT f.rejected {sc}", [*wp, pid, *sp]).fetchone()["n"]
        marks.put(c, photos)
        _live_pairs(c, photos, edits=True)              # a Live Photo plays its few seconds here too, as in Photos
    return {"person": p, "photos": [dict(r) for r in photos], "total": total}


def _birthday(value: Any) -> date | None:
    """A birthday as it's sent: "2019-05-04", or null for none."""
    if value is None:
        return None
    day = None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            day = date.fromisoformat(value)
        except ValueError:
            pass
    if day is None:
        raise HTTPException(400, "That isn't a date. A birthday is written like 2019-05-04")
    if day > date.today():
        raise HTTPException(400, "A birthday can't be in the future")
    if day.year < 1800:
        raise HTTPException(400, "A birthday can't be before 1800")
    return day


@router.put("/api/people/{pid}")
def edit_person(pid: int, body: dict = Body(...)):
    with db.connect() as c, c.transaction():           # refused, nothing is changed: also not the birthday sent with a taken name
        me = _person(c, pid)
        cover = _id(body, "cover", "a face's number") if "cover" in body else 0         # read before the name is changed: refused, nothing is
        if "birthday" in body:
            birthday = _birthday(body["birthday"])          # likewise
            c.execute("UPDATE people SET birthday = %s WHERE id = %s", (birthday, pid))
        if "name" in body:
            name = (body.get("name") or "").strip()[:60] or None
            # Somebody this account doesn't know of may go by that name too. They aren't told of here, nor merged with: the
            # two stay two, under one name, until somebody who sees both says they're the same
            same = _called(c, name, pid) if name else None
            if same and body.get("merge"):
                return _join(c, me, same)
            if same:
                raise HTTPException(409, f"Someone is already called {name}. Merge them instead?")
            c.execute("UPDATE people SET name = %s WHERE id = %s", (name, pid))
        if "name" in body or "birthday" in body:
            _confirmed(c, pid)
        if "hidden" in body:
            c.execute("UPDATE people SET hidden = %s WHERE id = %s", (bool(body["hidden"]), pid))
        if "cover" in body:
            c.execute("UPDATE people SET cover_face = %s WHERE id = %s AND EXISTS (SELECT 1 FROM faces WHERE id = %s AND person_id = %s)",
                      (cover, pid, cover, pid))
    return {"ok": True}


@router.post("/api/people/{pid}/merge")
def merge(pid: int, body: dict = Body(...)):
    """Two groups that are the same person: pid's faces join `into`."""
    into = _id(body, "into", "a person's number")
    if into == pid or not into:
        raise HTTPException(400, "Pick someone else to merge with")
    with db.connect() as c:
        return _join(c, _person(c, pid), _person(c, into))                      # both: it can't be undone


def _join(c, a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """a's faces join b's, and a's name when b has none."""
    with c.transaction():
        # Also in the photos that are in the Trash. First: it takes the longest, and nothing else waits for it yet
        organize.kept_faces(c, a["id"], b["id"])
        c.execute("UPDATE faces SET person_id = %s WHERE person_id = %s", (b["id"], a["id"]))
        if not b["name"] and a["name"]:
            c.execute("UPDATE people SET name = %s WHERE id = %s", (a["name"], b["id"]))
        # The birthday there is; of two, the one of who stays
        c.execute("UPDATE people SET birthday = coalesce(people.birthday, was.birthday) FROM people was WHERE people.id = %s AND was.id = %s",
                  (b["id"], a["id"]))
        _named_by_number(c, a["id"], b["id"])
        c.execute("UPDATE immich_people SET person_id = %s, made = false WHERE person_id = %s", (b["id"], a["id"]))         # who they are in Immich (immich_import.py)
        _confirmed(c, b["id"])
        c.execute("DELETE FROM people WHERE id = %s", (a["id"],))
    return {"ok": True, "id": b["id"]}


def _named_by_number(c, was: int, now: int) -> None:
    """A saved search (with its bell) and a smart album name people by their numbers, with commas between. Those
    that named the one who is merged away name the one who stays from here on: left as they were, they asked
    for somebody who isn't there any more, and found nothing."""
    for table, col in (("saved_searches", "params"), ("albums", "smart")):
        for r in c.execute(f"SELECT id, {col}->>'person' AS people FROM {table} WHERE {col}->>'person' IS NOT NULL").fetchall():
            people = [x.strip() for x in r["people"].split(",") if x.strip()]
            if str(was) in people:
                people = list(dict.fromkeys(str(now) if x == str(was) else x for x in people))         # each once, in their order
                c.execute(f"UPDATE {table} SET {col} = jsonb_set({col}, '{{person}}', to_jsonb(%s::text)) WHERE id = %s", (",".join(people), r["id"]))


@router.post("/api/faces/{fid}")
def fix_face(fid: int, body: dict = Body(...)):
    """Correct one face: give it to a person (by id or a name), or say it isn't anyone we know
    (person None) or isn't a face at all (rejected)."""
    with db.connect() as c:
        f = c.execute("SELECT f.id, f.person_id, f.item_id, i.path FROM faces f JOIN items i ON i.id = f.item_id WHERE f.id = %s", (fid,)).fetchone()
        if not f:
            raise HTTPException(404, "not found")
        accounts.check_path(f["path"])                # who is in a photo is changed by those who may see it
        sensitive.check_details(c, f["item_id"])
        # The same person's in the photo's other files with it, or they'd still be in that photo
        these = [fid, *(r["id"] for r in c.execute("SELECT id FROM faces WHERE item_id = ANY(%s) AND person_id = %s", (_part_ids(c, f["path"]), f["person_id"])))]
        if body.get("rejected"):
            c.execute("UPDATE faces SET rejected = true, person_id = NULL, manual = true WHERE id = ANY(%s)", (these,))
            return {"ok": True}
        pid = body.get("person")
        if body.get("name"):
            name = str(body["name"]).strip()[:60]
            same = _called(c, name)         # of those this account knows: the face doesn't join the ones in photos it can't see
            group = c.execute("SELECT id FROM people WHERE id = %s AND name IS NULL", (f["person_id"],)).fetchone() if f["person_id"] else None
            if same:
                pid = same["id"]
            elif group:             # naming a face names the group it's already in
                c.execute("UPDATE people SET name = %s WHERE id = %s", (name, group["id"]))
                _confirmed(c, group["id"])
                return {"ok": True, "person": group["id"]}
            else:
                pid = c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
        elif pid is not None:       # by number: somebody who is there (a word, or the number of nobody, was a bare "Internal Server Error")
            pid = _person(c, _id(body, "person", "a person's number"))["id"]
        c.execute("UPDATE faces SET person_id = %s, manual = true WHERE id = ANY(%s)", (pid, these))
        if pid is not None:
            _confirmed(c, pid)
        c.execute(f"DELETE FROM people p WHERE p.name IS NULL AND {NOBODYS}")
    return {"ok": True, "person": pid}


@router.get("/api/items/{item_id}/faces")
def item_faces(item_id: int):
    with db.connect() as c:
        it = c.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()
        if not it:
            raise HTTPException(404, "not found")
        accounts.check_path(it["path"])
        sensitive.check_item(c, item_id)
        rows = c.execute("""SELECT f.id, f.box, f.person_id, p.name, p.birthday::text AS birthday, f.by_hand FROM faces f LEFT JOIN people p ON p.id = f.person_id
                            WHERE f.item_id = %s AND NOT f.rejected ORDER BY (f.box)[1]""", (item_id,)).fetchall()
    return [dict(r) for r in rows]


def _frame(body: dict) -> list[float]:
    """The frame drawn around a face: parts (0 to 1) of the upright picture."""
    try:
        if any(isinstance(body.get(k), bool) or not isinstance(body.get(k), (int, float)) for k in "xywh"):
            raise ValueError
        x, y, w, h = (float(body[k]) for k in "xywh")
    except (ValueError, OverflowError):
        raise HTTPException(400, "Draw a frame around the face")
    if not all(map(math.isfinite, (x, y, w, h))) or x < 0 or y < 0 or x + w > 1.0001 or y + h > 1.0001:
        raise HTTPException(400, "The frame has to be inside the picture")
    if w < SMALLEST or h < SMALLEST:
        raise HTTPException(400, "That frame is too small")
    return [x, y, w, h]


@router.post("/api/items/{item_id}/faces")
def mark_face(item_id: int, body: dict = Body(...)):
    """Somebody marks a face by hand: a frame, and who it is (by number, or a name)."""
    box = _frame(body)
    name = str(body.get("name") or "").strip()[:60]
    number = None if name else _id(body, "person", "a person's number")
    if not name and not number:
        raise HTTPException(400, "Pick who it is, or type a name")
    with db.connect() as c:
        it = c.execute("SELECT path, kind FROM items WHERE id = %s", (item_id,)).fetchone()
        if not it:
            raise HTTPException(404, "not found")
        accounts.check_path(it["path"])             # as for naming a face (fix_face)
        sensitive.check_details(c, item_id)
        if it["kind"] != "image":
            raise HTTPException(400, "Faces can only be marked in a photo")
        if number:
            _person(c, number)                      # refused before the photo is opened
    seen = _numbers(os.path.join(config.DATA_ROOT, it["path"]), box)        # takes a moment: no connection is held
    with db.connect() as c, c.transaction():
        # One at a time per photo, also against the worker: a second click finds what the first one made
        if not c.execute("SELECT 1 FROM items WHERE id = %s FOR NO KEY UPDATE", (item_id,)).fetchone():
            raise HTTPException(404, "not found")
        who = _person(c, number) if number else _called(c, name)            # of those this account knows
        there = c.execute("""SELECT f.id, f.box, f.person_id, f.manual, f.rejected, p.name FROM faces f LEFT JOIN people p ON p.id = f.person_id
                             WHERE f.item_id = %s""", (item_id,)).fetchall()
        at = max((f for f in there if _same_spot(box, f["box"])), key=lambda f: _overlap(box, f["box"]), default=None)
        if at and at["person_id"] and not at["rejected"]:
            if (who and who["id"] == at["person_id"]) or (name and (at["name"] or "").lower() == name.lower()):
                _confirmed(c, at["person_id"], at["id"])
                return {"ok": True, "face": at["id"], "person": {"id": at["person_id"], "name": at["name"]}}
            if at["name"]:                          # never over somebody's name without a word
                raise HTTPException(409, f"{at['name']} is already marked there. Say it isn't {at['name']} first")
        named = None
        if who:
            pid, name = who["id"], who["name"]
            _confirmed(c, pid)
        elif at and at["person_id"] and not at["rejected"]:         # naming a face names the group it's already in
            named = name
            pid = at["person_id"]
            c.execute("UPDATE people SET name = %s WHERE id = %s", (name, pid))
        else:
            pid = c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
        if at:              # the detector had it already: it stays that face, with its numbers, and how it was is kept
            face = at["id"]
            was = {"person": at["person_id"], "manual": at["manual"], "rejected": at["rejected"], **({"named": named} if named else {})}
            # Marked over a mark: what was there before the first one
            c.execute("""UPDATE faces SET person_id = %s, manual = true, rejected = false, by_hand = true,
                                before = CASE WHEN by_hand THEN before ELSE %s::jsonb END
                         WHERE id = %s""", (pid, json.dumps(was), face))
        else:
            vec, score = seen or (None, 0.0)        # no numbers: never the picture a person is shown with, if there's another
            face = c.execute("""INSERT INTO faces (item_id, box, score, embedding, person_id, manual, by_hand)
                                VALUES (%s, %s, %s, %s::vector, %s, true, true) RETURNING id""",
                             (item_id, box, score, str(vec) if vec else NO_NUMBERS, pid)).fetchone()["id"]
        c.execute(f"DELETE FROM people p WHERE p.name IS NULL AND {NOBODYS}")
    return {"ok": True, "face": face, "person": {"id": pid, "name": name}}


@router.delete("/api/faces/{fid}")
def delete_face(fid: int):
    """Take back a face marked by hand. (One the detector found has "not this person": it would only be found again.)"""
    with db.connect() as c, c.transaction():
        f = c.execute("""SELECT f.item_id, f.person_id, f.by_hand, f.before, i.path FROM faces f JOIN items i ON i.id = f.item_id
                         WHERE f.id = %s FOR UPDATE OF f""", (fid,)).fetchone()
        if not f:
            raise HTTPException(404, "not found")
        accounts.check_path(f["path"])
        sensitive.check_details(c, f["item_id"])
        if not f["by_hand"]:
            raise HTTPException(409, "Only a face marked by hand can be removed. For this one, say it isn't that person")
        if was := f["before"]:      # the detector had it before it was marked: as it was then (with nobody, if they're gone)
            c.execute("""UPDATE faces SET person_id = (SELECT id FROM people WHERE id = %s), manual = %s, rejected = %s, by_hand = false, before = NULL
                         WHERE id = %s""", (was["person"], was["manual"], was["rejected"], fid))
            if was.get("named"):
                c.execute("UPDATE people SET name = NULL WHERE id = %s AND name = %s AND birthday IS NULL", (was["person"], was["named"]))
        else:
            c.execute("DELETE FROM faces WHERE id = %s", (fid,))
        # Who was only there by this goes too, as after Undo of "Someone new". Not one with a birthday, or with photos in the Trash
        c.execute(f"""DELETE FROM people p WHERE id = %s AND birthday IS NULL AND {NOBODYS}
                     AND NOT EXISTS (SELECT 1 FROM trash_kept k WHERE k.linked->'faces' @> jsonb_build_array(jsonb_build_object('person_id', p.id)))""",
                  (f["person_id"],))
    return {"ok": True}


@router.get("/api/faces/{fid}/thumb")
def face_thumb(fid: int):
    """A square picture of one face (cached), for the People page."""
    with db.connect() as c:
        f = c.execute("SELECT f.id, f.box, i.id AS item_id, i.path, i.mtime FROM faces f JOIN items i ON i.id = f.item_id WHERE f.id = %s",
                      (fid,)).fetchone()
        if not f:
            raise HTTPException(404, "not found")
        accounts.check_path(f["path"])
        sensitive.check_item(c, f["item_id"])
    from . import thumbs
    out = os.path.join(thumbs.CACHE_DIR, "faces", f"{fid}-{int(f['mtime'].timestamp()) if f['mtime'] else 0}.webp")
    if not os.path.exists(out):
        try:
            whole = thumbs.picture(os.path.join(config.DATA_ROOT, f["path"]), MAX_SIDE, whole=True)       # RAW too
            W, H = whole.size
            x, y, w, h = f["box"]
            cx, cy, side = (x + w / 2) * W, (y + h / 2) * H, max(w * W, h * H) * 1.6
            im = whole.crop((int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)))
            im.thumbnail((192, 192))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            im.save(out + ".tmp", "WEBP", quality=82)
            os.replace(out + ".tmp", out)
        except Exception:
            raise HTTPException(404, "no picture")
    return FileResponse(out, media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})


def match_names(conn, q: str, limit: int = 3) -> list[dict[str, Any]]:
    """Named people whose names match what's typed (for search suggestions), as far as they're in a photo this account
    may see. Each sign as it stands: a _ stood for any letter, so "__" offered everybody."""
    known, kp = _known()
    return [dict(r) for r in conn.execute(
        f"SELECT id, name FROM people p WHERE name ILIKE %s AND NOT hidden{known} ORDER BY length(name) LIMIT %s",
        ("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", *kp, limit))]
