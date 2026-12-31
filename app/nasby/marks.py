"""Favorites and the archive of Photos: what each account says of a photo or video, for itself alone.

An archived photo isn't in Photos any more, and nothing else about it changes: its file stays where it is, and albums, people and
search have it as before. Nobody is told what another account marked, the owner neither. The marks hang on the file's row
(photo_marks), so they go along when it's moved or renamed, and into the Trash and back (organize.keep).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from . import accounts, db
from .albums import me
from .routes.common import MEDIA, _ids

router = APIRouter()


def where(favorites: bool, archived: bool) -> tuple[str, list[Any]]:
    """SQL for what Photos shows of `items`: without the archive or that alone, and of it all or the favorites."""
    has = "id IN (SELECT item_id FROM photo_marks WHERE who = %s AND archived)"
    sql, args = has if archived else f"NOT {has}", [me()]
    if favorites:
        sql += " AND id IN (SELECT item_id FROM photo_marks WHERE who = %s AND favorite)"
        args.append(me())
    return sql, args


def version(c) -> str:
    """Another text whenever this account marked something: for an answer kept until then (memo)."""
    r = c.execute("SELECT count(*) AS n, max(changed_at) AS last FROM photo_marks WHERE who = %s", (me(),)).fetchone()
    return f"{r['n']} {r['last']}"


def put(c, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Says of each of these photos whether it's a favorite of the account that's looking, and in its archive."""
    marked = {r["item_id"]: r for r in c.execute("SELECT item_id, favorite, archived FROM photo_marks WHERE who = %s AND item_id = ANY(%s)",
                                                 (me(), [r["id"] for r in rows]))} if rows else {}
    for r in rows:
        m = marked.get(r["id"])
        r["favorite"], r["archived"] = bool(m and m["favorite"]), bool(m and m["archived"])
    return rows


@router.post("/api/photos/marks")
def mark(body: dict = Body(...)):
    """Marks photos and videos for the account that asks: {"ids": [...], "favorite": true or false, "archived": true or false}, one of
    the two or both. It changes nothing for anybody else, so it takes no switch. `ids` in the answer are those it was
    done to: one that's gone, or that this account can't see, isn't among them."""
    new = {k: body[k] for k in ("favorite", "archived") if body.get(k) is not None}
    if not new or not all(isinstance(v, bool) for v in new.values()):
        raise HTTPException(400, "Say whether it's a favorite, or archived: true or false")
    ids = _ids(body, "ids")
    fav, arch = new.get("favorite"), new.get("archived")
    with db.connect() as c, c.transaction():
        # An account's marks one after the other: two requests for the same photos, in another order, stood in each other's way
        c.execute("SELECT pg_advisory_xact_lock(770242, hashtext(%s))", (me(),))
        # Held until this is saved: a file that goes to the Trash meanwhile would be gone when its mark is written
        ok = [r["id"] for r in c.execute(f"SELECT id FROM items WHERE id = ANY(%s) AND {MEDIA} ORDER BY id FOR KEY SHARE", (accounts.seen(c, ids),))]
        if fav or arch:
            c.execute("""INSERT INTO photo_marks AS m (item_id, who, favorite, archived)
                         SELECT i, %(who)s, coalesce(%(fav)s, false), coalesce(%(arch)s, false) FROM unnest(%(ids)s::bigint[]) i ORDER BY i
                         ON CONFLICT (item_id, who) DO UPDATE SET favorite = coalesce(%(fav)s, m.favorite), archived = coalesce(%(arch)s, m.archived),
                                                                  changed_at = clock_timestamp()""",
                      {"who": me(), "fav": fav, "arch": arch, "ids": ok})
        else:
            c.execute("""UPDATE photo_marks SET favorite = coalesce(%s, favorite), archived = coalesce(%s, archived), changed_at = clock_timestamp()
                         WHERE who = %s AND item_id = ANY(%s)""", (fav, arch, me(), ok))
        c.execute("DELETE FROM photo_marks WHERE who = %s AND item_id = ANY(%s) AND NOT favorite AND NOT archived", (me(), ok))
    return {"ok": True, "ids": ok}
