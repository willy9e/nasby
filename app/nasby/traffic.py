"""What Nasby itself sends and receives, as totals for each reason, place and hour.

api.Count adds up the size of every request and reply body as it passes. The totals are kept in memory and written every
half minute (writer in api.py, and cloud.py for what rclone brought in). Nothing is kept of a transfer but its reason, its
place, its hour and two numbers: no file, folder, account, device or address."""
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

from . import clients, db

log = logging.getLogger("nasby.traffic")

# In this order everywhere
REASONS = {"stream": "Streaming", "download": "Downloads", "upload": "Uploads", "share": "Shared links",
           "picture": "Pictures and previews", "page": "Pages and lists", "cloud": "Cloud drives"}
PLACES = ("home", "outside")
HOURS_KEPT = 35         # days that totals are kept by the hour, and by the day from then on

# The reason goes by the address alone. The first that fits; what none knows is a page or a list, so a new one is never lost
_FILES = re.compile(r"^/api/(file/\d+|albums/\d+/file/\d+|items/\d+/(versions/\d+|archive)/file|(locked|recycle|move)/file"
                    r"|library/comic/\d+/\d+|library/epub/\d+/part/.+)$")
_BY_ADDRESS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("share", re.compile(r"^/[su]/")),                                          # whatever goes through a link, also its pictures
    ("stream", re.compile(r"^/api/(play/|immich/video/)")),
    ("upload", re.compile(r"^/api/(fs/(upload|replace)|move/upload|send|photos/backup(/.*)?|capture/page|config-backup/(preview|restore))$")),
    ("picture", re.compile(r"^/api/(.*/)?(thumb|cover)(/|$)|^/api/pdf/\d+/page/\d+$|^/api/capture/page/")),
    ("download", _FILES),
    ("download", re.compile(r"^/api/.*(/zip$|\.zip$|\.csv$|/export)")),
)


def reason(method: str, path: str) -> str:
    return next((why for why, rx in _BY_ADDRESS if rx.search(path)), "page")


def place(host: str | None) -> str:
    """"home" or "outside". No address at all (a Unix socket) is the NAS itself."""
    return "home" if not host or clients.near(host) else "outside"


_lock = threading.Lock()
_totals: dict[tuple[int, str, str], list[int]] = {}        # (the hour's start, reason, place): [sent, received], still to be written
_recent: dict[tuple[int, str], list[int]] = {}             # (second, reason): the same, of the last minute, for "now"
WINDOW = 60


def add(reason: str, place: str, sent: int = 0, received: int = 0, now: float | None = None, live: bool = True) -> None:
    """`live`: whether it's part of the speed shown now. What an open page asks by itself isn't, or it would never be quiet."""
    if not sent and not received:
        return
    at = time.time() if now is None else now
    with _lock:
        _put(_totals, (int(at // 3600) * 3600, reason, place), sent, received)
        if live:
            if (int(at), reason) not in _recent and len(_recent) > WINDOW:
                for k in [k for k in _recent if k[0] < at - WINDOW]:
                    del _recent[k]
            _put(_recent, (int(at), reason), sent, received)


def _put(into: dict, key: tuple, sent: int, received: int) -> None:
    v = into.setdefault(key, [0, 0])
    v[0] += sent
    v[1] += received


def clear() -> None:
    """Forget what's in memory (tests)."""
    with _lock:
        _totals.clear()
        _recent.clear()


def flush(conn: Any = None) -> int:
    """Write the totals and start again. When the database is away they're kept for the next try. How many rows."""
    global _totals
    with _lock:
        out, _totals = _totals, {}
    if not out:
        return 0
    try:
        if conn is None:
            with db.connect() as c:
                _write(c, out)
        else:
            _write(conn, out)
    except Exception as e:
        log.warning("couldn't write what went over the network, it's tried again: %s", e)
        with _lock:
            for key, (sent, received) in out.items():
                _put(_totals, key, sent, received)
        return 0
    return len(out)


def _write(conn: Any, totals: dict[tuple[int, str, str], list[int]]) -> None:
    rows = [(hour, why, where, sent, received) for (hour, why, where), (sent, received) in sorted(totals.items())]      # sorted: two processes write
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany("""INSERT INTO traffic_hours (hour, reason, place, sent, received) VALUES (to_timestamp(%s), %s, %s, %s, %s)
                           ON CONFLICT (hour, reason, place) DO UPDATE SET sent = traffic_hours.sent + EXCLUDED.sent,
                             received = traffic_hours.received + EXCLUDED.received""", rows)


def now(seconds: int = 10) -> dict[str, Any]:
    """The speed over the last few seconds, and the reasons behind it, the largest first."""
    since = time.time() - seconds
    by: dict[str, list[int]] = {}
    with _lock:
        for (at, why), (sent, received) in _recent.items():
            if at > since:
                _put(by, (why,), sent, received)
    sent, received = (sum(v[i] for v in by.values()) // seconds for i in (0, 1))
    reasons = [k[0] for k, v in sorted(by.items(), key=lambda kv: -sum(kv[1]))] if sent or received else []
    return {"sent_per_s": sent, "received_per_s": received, "reasons": reasons}


# ---------------------------------------------------------------- days, and what's shown
def _local(at: datetime, tz: tzinfo | None) -> datetime:
    return at.astimezone(tz)            # None: the NAS's own time zone (TZ), which Analytics and the weekly email go by


def _midnight(day: date, tz: tzinfo | None) -> datetime:
    at = datetime(day.year, day.month, day.day, tzinfo=tz)
    return at if tz else at.astimezone()


def roll_up(conn: Any, tz: tzinfo | None = None) -> None:
    """Hours older than HOURS_KEPT days become days (the NAS's own), all in one go: nothing is lost or counted twice."""
    before = _midnight(datetime.now(tz).date() - timedelta(days=HOURS_KEPT), tz)
    with conn.transaction():
        days: dict[tuple, list[int]] = {}
        for r in conn.execute("DELETE FROM traffic_hours WHERE hour < %s RETURNING hour, reason, place, sent, received", (before,)).fetchall():
            _put(days, (_local(r["hour"], tz).date(), r["reason"], r["place"]), r["sent"], r["received"])
        if days:
            with conn.cursor() as cur:
                cur.executemany("""INSERT INTO traffic_days (day, reason, place, sent, received) VALUES (%s, %s, %s, %s, %s)
                                   ON CONFLICT (day, reason, place) DO UPDATE SET sent = traffic_days.sent + EXCLUDED.sent,
                                     received = traffic_days.received + EXCLUDED.received""",
                                [(*key, *v) for key, v in sorted(days.items())])
