"""What Nasby sends and receives (traffic.py): the reason and place of a byte, and the totals that are kept."""
from datetime import datetime, timedelta, timezone

import pytest

from conftest import reset_db


@pytest.fixture
def traffic():
    from nasby import traffic
    traffic.clear()
    yield traffic
    traffic.clear()


@pytest.fixture
def conn(traffic):
    reset_db()
    from nasby import db
    db.init()
    with db.connect() as c:
        yield c


def ts(*at):
    return datetime(*at, tzinfo=timezone.utc).timestamp()


def hours(c):
    return [(r["hour"].astimezone(timezone.utc).hour, r["reason"], r["place"], r["sent"], r["received"])
            for r in c.execute("SELECT * FROM traffic_hours ORDER BY hour, reason, place").fetchall()]


@pytest.mark.parametrize("method,path,want", [
    ("GET", "/s/abc", "share"), ("GET", "/s/abc/f/12", "share"), ("GET", "/s/abc/t/12", "share"), ("GET", "/s/abc/f/12/zip", "share"),
    ("GET", "/u/abc", "share"), ("PUT", "/u/abc/file", "share"),
    ("GET", "/api/play/5", "stream"), ("GET", "/api/play/s/x1/seg00001.ts", "stream"), ("POST", "/api/play/5/start", "stream"),
    ("GET", "/api/immich/video/aaaa", "stream"),
    ("GET", "/api/file/12", "download"), ("GET", "/api/albums/3/file/12", "download"), ("GET", "/api/items/4/versions/2/file", "download"),
    ("POST", "/api/items/4/archive/file", "download"), ("GET", "/api/locked/file", "download"), ("GET", "/api/recycle/file", "download"),
    ("GET", "/api/move/file", "download"), ("GET", "/api/taxes/2026/zip", "download"), ("GET", "/api/inventory/claim.zip", "download"),
    ("GET", "/api/inventory/export.csv", "download"), ("GET", "/api/properties/2/export", "download"),
    ("GET", "/api/business/report.csv", "download"), ("GET", "/api/shipping/report.csv", "download"),
    ("POST", "/api/config-backup/export", "download"), ("GET", "/api/library/comic/7/3", "download"),
    ("GET", "/api/library/epub/7/part/OEBPS/ch1.xhtml", "download"),
    ("POST", "/api/fs/upload", "upload"), ("POST", "/api/fs/replace", "upload"), ("PUT", "/api/move/upload", "upload"),
    ("POST", "/api/send", "upload"), ("POST", "/api/photos/backup", "upload"), ("PUT", "/api/photos/backup/ab/photo/0", "upload"),
    ("POST", "/api/capture/page", "upload"), ("POST", "/api/config-backup/preview", "upload"), ("POST", "/api/config-backup/restore", "upload"),
    ("GET", "/api/thumb/9", "picture"), ("GET", "/api/faces/9/thumb", "picture"), ("GET", "/api/albums/3/thumb/9", "picture"),
    ("GET", "/api/immich/thumb/aaaa", "picture"), ("GET", "/api/library/cover/9", "picture"), ("GET", "/api/pdf/9/page/1", "picture"),
    ("GET", "/api/capture/page/ab12", "picture"),
    # photo search and setting it up: words, not pictures
    ("GET", "/api/pictures", "page"), ("GET", "/api/pictures/search", "page"), ("GET", "/api/pictures/chip", "page"),
    ("GET", "/", "page"), ("GET", "/static/app.js", "page"), ("GET", "/api/search", "page"), ("GET", "/api/library/comic/7", "page"),
    ("GET", "/api/library/epub/7", "page"), ("GET", "/api/items/4/versions", "page"), ("GET", "/api/immich/asset/aaaa", "page"),
    ("GET", "/api/analytics/network", "page"), ("GET", "/api/nothing/known", "page"),
])
def test_reason_by_address(traffic, method, path, want):
    assert traffic.reason(method, path) == want


def test_reason_keys_and_labels(traffic):
    assert list(traffic.REASONS.items()) == [("stream", "Streaming"), ("download", "Downloads"), ("upload", "Uploads"), ("share", "Shared links"),
                                             ("picture", "Pictures and previews"), ("page", "Pages and lists"), ("cloud", "Cloud drives")]


def test_place(traffic):
    for home in ("192.168.1.5", "10.0.0.2", "127.0.0.1", "::1", "100.100.1.1", "fe80::1", "fe80::1%eth0", "::ffff:192.168.1.5", None, ""):
        assert traffic.place(home) == "home", home
    for out in ("8.8.8.8", "2001:4860::1", "::ffff:8.8.8.8"):
        assert traffic.place(out) == "outside", out


def test_flush_adds_up(traffic, conn):
    now = ts(2027, 1, 1, 14, 30)
    traffic.add("download", "home", sent=100, now=now)
    traffic.add("download", "home", sent=20, received=3, now=now)
    assert traffic.flush(conn) == 1
    traffic.add("download", "home", sent=5, now=now)
    assert traffic.flush(conn) == 1
    assert hours(conn) == [(14, "download", "home", 125, 3)]
    assert traffic.flush(conn) == 0                      # nothing left, and nothing counted twice
    traffic.add("page", "home", now=now)                 # nothing is no row
    assert traffic.flush(conn) == 0 and len(hours(conn)) == 1


def test_hour_boundary(traffic, conn):
    traffic.add("upload", "outside", received=7, now=ts(2027, 1, 1, 14, 59, 59))
    traffic.add("upload", "outside", received=9, now=ts(2027, 1, 1, 15, 0, 1))
    traffic.flush(conn)
    assert hours(conn) == [(14, "upload", "outside", 0, 7), (15, "upload", "outside", 0, 9)]


def test_flush_keeps_totals_when_db_is_away(traffic, conn):
    from nasby import db
    now = ts(2027, 1, 1, 14, 30)
    traffic.add("stream", "home", sent=1000, now=now)
    gone = db._open()
    gone.close()
    assert traffic.flush(gone) == 0
    traffic.add("stream", "home", sent=1, now=now)
    assert traffic.flush(conn) == 1 and traffic.flush(conn) == 0
    assert hours(conn) == [(14, "stream", "home", 1001, 0)]


def test_flush_opens_its_own_connection(traffic, conn):
    traffic.add("page", "home", sent=4)
    assert traffic.flush() == 1
    assert conn.execute("SELECT sum(sent) AS s FROM traffic_hours").fetchone()["s"] == 4


def test_roll_up_twice(traffic, conn):
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    noon = (now - timedelta(days=40)).astimezone().replace(hour=12)
    young = now - timedelta(days=10)
    for at, sent in ((noon, 10), (noon + timedelta(hours=1), 5), (young, 100)):
        traffic.add("download", "home", sent=sent, received=1, now=at.timestamp())
    traffic.flush(conn)

    def kept():
        return ([(r["day"], r["reason"], r["place"], r["sent"], r["received"]) for r in conn.execute("SELECT * FROM traffic_days").fetchall()],
                [(r["sent"], r["received"]) for r in conn.execute("SELECT * FROM traffic_hours").fetchall()])
    traffic.roll_up(conn)
    want = ([(noon.date(), "download", "home", 15, 2)], [(100, 1)])
    assert kept() == want
    traffic.roll_up(conn)
    assert kept() == want


def test_now_quiet_and_busy(traffic):
    assert traffic.now() == {"sent_per_s": 0, "received_per_s": 0, "reasons": []}
    traffic.add("upload", "home", received=5000)
    traffic.add("stream", "home", sent=100_000)
    assert traffic.now() == {"sent_per_s": 10_000, "received_per_s": 500, "reasons": ["stream", "upload"]}
    traffic.add("page", "home", sent=10**9, live=False)          # counted, but no part of "now"
    assert traffic.now()["sent_per_s"] == 10_000


def test_now_forgets(traffic):
    import time
    traffic.add("stream", "home", sent=100_000, now=time.time() - 30)
    assert traffic.now() == {"sent_per_s": 0, "received_per_s": 0, "reasons": []}


def test_totals_hold_nothing_but_numbers(traffic, conn):
    columns = conn.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_name LIKE 'traffic_%'").fetchall()
    assert {(c["table_name"], c["column_name"]) for c in columns} == {
        (t, n) for t, when in (("traffic_hours", "hour"), ("traffic_days", "day")) for n in (when, "reason", "place", "sent", "received")}
