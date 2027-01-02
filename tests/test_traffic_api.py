"""What Analytics is told about the network: GET /api/analytics/network and /api/analytics/network/now."""
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from conftest import client, reset_db

PW = "Probe-Horse-77-Long"
KEYS = ["stream", "download", "upload", "share", "picture", "page", "cloud"]


@pytest.fixture
def nas(monkeypatch, tmp_path):
    from nasby import config, traffic
    reset_db()
    cl = client()
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    cl.root = tmp_path
    traffic.clear()
    yield cl
    traffic.clear()


def empty():
    """Nothing counted yet, also not the requests that set the NAS up."""
    from nasby import db, traffic
    traffic.clear()
    with db.connect() as c:
        c.execute("DELETE FROM traffic_hours")
        c.execute("DELETE FROM traffic_days")


def hour(reason, place, sent, received, ago=timedelta()):
    from nasby import traffic
    traffic.add(reason, place, sent=sent, received=received, now=(datetime.now(timezone.utc) - ago).timestamp())


def day(on, reason, place, sent, received=0):
    from nasby import db
    with db.connect() as c:
        c.execute("INSERT INTO traffic_days (day, reason, place, sent, received) VALUES (%s, %s, %s, %s, %s)", (on, reason, place, sent, received))


def test_nothing_yet(nas):
    from nasby import db, traffic
    empty()
    with db.connect() as c:
        for span, n in (("day", 24), ("week", 7), ("month", 30), ("year", 12)):
            r = traffic.report(c, span)
            assert (r["range"], r["since"], r["sent"], r["received"], r["places"]) == (span, None, 0, 0, {"home": 0, "outside": 0})
            assert [(x["key"], x["sent"], x["received"]) for x in r["reasons"]] == [(k, 0, 0) for k in KEYS]
            assert len(r["points"]) == n and all(p["by"] == dict.fromkeys(KEYS, 0) for p in r["points"])
            times = [datetime.fromisoformat(p["t"]) for p in r["points"]]
            assert times == sorted(set(times)) and all(t.utcoffset() is not None for t in times)


@pytest.mark.parametrize("span, points", [("day", 24), ("week", 7), ("month", 30), ("year", 12)])
def test_the_ranges(nas, span, points):
    empty()
    hour("stream", "home", 1000, 10)
    hour("upload", "outside", 0, 500, ago=timedelta(hours=2))
    hour("download", "home", 70, 0, ago=timedelta(days=3))
    old = date.today() - timedelta(days=100)
    day(old, "cloud", "outside", 0, 9000)
    day(date.today() - timedelta(days=800), "page", "home", 5)          # older than any range
    r = nas.get("/api/analytics/network", params={"range": span})
    assert r.status_code == 200, r.text
    r = r.json()
    assert len(r["points"]) == points and r["since"] == (date.today() - timedelta(days=800)).isoformat()
    by = {x["key"]: (x["sent"], x["received"]) for x in r["reasons"]}
    assert [x["key"] for x in r["reasons"]] == KEYS and [x["label"] for x in r["reasons"]][:2] == ["Streaming", "Downloads"]
    assert by["stream"] == (1000, 10) and by["upload"] == (0, 500)
    assert by["download"] == ((0, 0) if span == "day" else (70, 0))
    assert by["cloud"] == ((0, 9000) if span == "year" else (0, 0))
    assert (r["sent"], r["received"]) == (sum(v[0] for v in by.values()), sum(v[1] for v in by.values()))
    assert r["places"] == {"home": 1010 + (0 if span == "day" else 70), "outside": 500 + (9000 if span == "year" else 0)}
    assert sum(sum(p["by"].values()) for p in r["points"]) == r["sent"] + r["received"]
    assert r["points"][-1]["by"]["stream"] == 1010                       # the latest point is the one now


def test_the_days_are_the_nas_own(nas):
    """Half past eleven at night in one time zone is the next day in another."""
    from nasby import db, traffic
    empty()
    late = datetime.now(timezone.utc).replace(hour=23, minute=30) - timedelta(days=2)
    traffic.add("download", "home", sent=5, now=late.timestamp())
    traffic.flush()
    with db.connect() as c:
        for zone in ("UTC", "Europe/Helsinki"):
            r = traffic.report(c, "week", ZoneInfo(zone))
            on = [datetime.fromisoformat(p["t"]) for p in r["points"] if p["by"]["download"]]
            assert [(t.date(), t.hour) for t in on] == [(late.astimezone(ZoneInfo(zone)).date(), 0)], zone
            assert r["since"] == late.astimezone(ZoneInfo(zone)).date().isoformat()


def test_a_month_of_a_year_holds_its_days_and_hours(nas):
    from nasby import db, traffic
    empty()
    first = date.today().replace(day=1)
    day(first, "share", "outside", 100)
    traffic.add("share", "home", sent=1)
    traffic.flush()
    with db.connect() as c:
        last = traffic.report(c, "year")["points"][-1]
    assert last["by"]["share"] == 101 and datetime.fromisoformat(last["t"]).date() == first


def test_what_isnt_written_yet_is_there(nas):
    empty()
    hour("stream", "home", 123, 0)
    assert {x["key"]: x["sent"] for x in nas.get("/api/analytics/network?range=day").json()["reasons"]}["stream"] == 123


def test_a_range_there_isnt(nas):
    assert nas.get("/api/analytics/network?range=decade").status_code == 422
    assert nas.get("/api/analytics/network").json()["range"] == "day"


def test_now(nas):
    empty()
    assert nas.get("/api/analytics/network/now").json() == {"sent_per_s": 0, "received_per_s": 0, "reasons": []}
    # asking for it is counted, and doesn't show in what it says
    assert nas.get("/api/analytics/network/now").json()["reasons"] == []
    hour("stream", "home", 5_000_000, 0)
    assert nas.get("/api/analytics/network/now").json() == {"sent_per_s": 500_000, "received_per_s": 0, "reasons": ["stream"]}


def test_who_may_ask(nas):
    from nasby import api, auth
    people = {"Boss": {"level": "admin", "everything": True}, "Edna": {"level": "editor", "everything": True}, "Vic": {"level": "viewer", "everything": True},
              "Kept": {"level": "viewer", "folders": ["Shared"]}}
    (nas.root / "Shared").mkdir()
    who = {"owner": nas, "nobody": TestClient(api.app)}
    for name, body in people.items():
        r = nas.post("/api/accounts", json={"name": name, "password": PW, **body})
        assert r.status_code == 200, r.text
        auth.reset_limits()
        who[name] = TestClient(api.app)
        assert who[name].post("/api/login", json={"name": name, "password": PW}).status_code == 200
    said = {}
    for name, t in who.items():
        codes = [t.get(u).status_code for u in ("/api/analytics", "/api/analytics/network?range=week", "/api/analytics/network/now")]
        assert len(set(codes)) == 1, (name, codes)                       # the same as Analytics itself
        said[name] = codes[0]
    assert said == {"owner": 200, "Boss": 200, "Edna": 200, "Vic": 200, "Kept": 403, "nobody": 401}


def test_no_name_is_in_it(nas):
    from nasby import db, scanner
    for path in ("Vaultzz/lockedzz.txt", "Users/Annzz/privatezz.txt", "Sharedzz/openzz.txt"):
        (nas.root / path).parent.mkdir(parents=True, exist_ok=True)
        (nas.root / path).write_text("x" * 100)
    with db.connect() as c:
        scanner.scan(c)
        ids = [r["id"] for r in c.execute("SELECT id FROM items ORDER BY id").fetchall()]
    assert len(ids) == 3
    empty()
    for i in ids:
        assert nas.get(f"/api/file/{i}").status_code == 200
    share = nas.post("/api/shares", json={"path": "Sharedzz"}).json()["url"].split("/s/")[1]
    TestClient(nas.app).get(f"/s/{share}")
    assert nas.post("/api/locked", json={"path": "Vaultzz"}).status_code == 200
    assert nas.post("/api/fs/upload", params={"path": "Users/Annzz", "name": "sentzz.txt"}, content=b"x").status_code == 200
    for url in ("/api/analytics/network?range=day", "/api/analytics/network?range=year", "/api/analytics/network/now"):
        r = nas.get(url)
        assert r.status_code == 200
        for name in ("zz", share, "testclient", os.sep + "tmp"):
            assert name not in r.text, (url, name)
    with db.connect() as c:
        rows = c.execute("SELECT * FROM traffic_hours").fetchall()
    assert rows and all(r["reason"] in KEYS and r["place"] in ("home", "outside") for r in rows)
