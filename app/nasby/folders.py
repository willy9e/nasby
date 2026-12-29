"""A number for each folder, for an app to know one again after it got another name or place. It's given when a folder is
first listed, goes along with Nasby's own renames and moves (into the Trash and out too), and isn't a later folder's of the
same name: one made through Nasby starts without (forget), and one made over the network is another one on the disk (ino)."""
import os
from typing import Any

from . import config, organize


def _on_disk(path: str) -> int | None:
    try:
        return os.stat(os.path.join(config.DATA_ROOT, path)).st_ino
    except OSError:
        return None


def numbers(conn, paths: list[str]) -> dict[str, int]:
    """{path: its number}, of those that are on the disk."""
    now = {p: ino for p in paths if (ino := _on_disk(p)) is not None}
    had = {r["path"]: r for r in conn.execute("SELECT path, id, ino FROM folder_numbers WHERE path = ANY(%s)", (list(now),))}
    out = {p: r["id"] for p, r in had.items() if r["ino"] == now[p]}
    for p, ino in now.items():
        if p not in out:
            if p in had:                        # another folder has the name by now
                conn.execute("DELETE FROM folder_numbers WHERE path = %s AND ino <> %s", (p, ino))
            out[p] = conn.execute("""INSERT INTO folder_numbers (path, ino) VALUES (%s, %s)
                                     ON CONFLICT (path) DO UPDATE SET ino = excluded.ino RETURNING id""", (p, ino)).fetchone()["id"]
    return out


def moved(conn, went: dict[str, str]) -> None:
    """Folders are elsewhere now ({where each was: where it is}): their numbers, and those of the ones in them, go along.
    All at once: two can take each other's places."""
    rows: list[tuple[Any, str]] = []
    for old, new in went.items():
        for r in conn.execute("SELECT id, path FROM folder_numbers WHERE path = %s OR path LIKE %s", organize._at_or_in(old)).fetchall():
            rows.append((r["id"], new + r["path"][len(old):]))
    if not rows:
        return
    ids, to = [i for i, _ in rows], [p for _, p in rows]
    conn.execute("DELETE FROM folder_numbers WHERE path = ANY(%s) AND NOT id = ANY(%s)", (to, ids))
    conn.execute("UPDATE folder_numbers SET path = '/' || id WHERE id = ANY(%s)", (ids,))      # out of each other's way
    for i, p in rows:
        conn.execute("UPDATE folder_numbers SET path = %s, ino = coalesce(%s, ino) WHERE id = %s", (p, _on_disk(p), i))


def forget(conn, path: str) -> None:
    """A new folder was made here: it isn't any that was here before."""
    conn.execute("DELETE FROM folder_numbers WHERE path = %s OR path LIKE %s", organize._at_or_in(path))
