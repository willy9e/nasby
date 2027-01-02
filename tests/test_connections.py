"""Notifications, calendar feed, Home Assistant, speech-to-text, photo descriptions, cloud drives."""
import json, os, shutil, stat, subprocess
from datetime import date, datetime, timedelta

import pytest
from urllib.parse import urlparse
from conftest import HOOKS, PIC, reset_db, client

HAS_FFMPEG = shutil.which("ffmpeg")


@pytest.fixture
def nas():
    shutil.rmtree("/tmp/nas2/Conn", ignore_errors=True); os.makedirs("/tmp/nas2/Conn")
    reset_db()
    from nasby import config, db
    for k, v in {"NOTIFY_PROVIDER": "off", "TRANSCRIBE_URL": "", "PHOTO_CAPTIONS": False, "NASBY_URL": ""}.items():
        setattr(config, k, v)
    db.init(); config.invalidate()
    c = db.connect()
    config.refresh(c)
    HOOKS.clear()
    yield c
    for k, v in {"NOTIFY_PROVIDER": "off", "TRANSCRIBE_URL": "", "PHOTO_CAPTIONS": False, "NASBY_URL": ""}.items():
        setattr(config, k, v)
    c.close()


def _client():
    from fastapi.testclient import TestClient
    from nasby import api
    return client()


def test_notifications_alerts_and_digest(nas):
    from nasby import config, db, notify, scanner
    cl = _client()
    assert cl.post("/api/notify/test").status_code == 400                       # not set up yet
    cl.put("/api/settings", json={"notify_provider": "webhook", "notify_url": "http://127.0.0.1:8777/hook",
                                  "nasby_url": "http://nas.local:8484", "notify_digest_hour": 8})
    assert cl.post("/api/notify/test").json()["ok"] is True
    assert json.loads(HOOKS[-1][2])["title"] == "Nasby test"

    # something due + an overdue backup + a nearly full disk + an update
    open("/tmp/nas2/Conn/lease.pdf", "w").write("x"); scanner.scan(nas)
    nas.execute("UPDATE items SET title='Lease ends: 41 Main St', expires=current_date + 3 WHERE path='Conn/lease.pdf'")
    old = (datetime.now() - timedelta(days=20)).timestamp()
    db.set_state(nas, "analytics_volume", json.dumps({"disk": {"total": 100, "used": 95, "free": 5},
        "backups": [{"kind": "Time Machine", "name": "MacBook", "path": "/volume1/TM/MacBook.sparsebundle", "last": old, "bytes": 1}]}))
    db.set_state(nas, "update_latest", "v99.0.0")
    HOOKS.clear()
    config.invalidate(); config.refresh(nas)
    assert notify.run(nas, now=datetime(2026, 12, 21, 8, 5)) == 5        # 0.10: the lease also gets its own reminder
    msgs = {json.loads(h[2])["event"]: json.loads(h[2]) for h in HOOKS}
    assert any(json.loads(h[2])["title"] == "Lease ends in 3 days" for h in HOOKS)
    assert "MacBook" in msgs["backup"]["title"] and msgs["disk"]["title"] == "NAS almost full"
    assert msgs["update"]["title"] == "Nasby v99.0.0 is available"
    assert "Lease ends: 41 Main St" in msgs["digest"]["message"] and msgs["digest"]["url"] == "http://nas.local:8484/#/deadlines"
    HOOKS.clear()
    assert notify.run(nas, now=datetime(2026, 12, 21, 8, 30)) == 0                # nothing repeats
    assert notify.run(nas, now=datetime(2026, 12, 21, 15, 0)) == 0                # digest only at its hour

    # ntfy format
    config.NOTIFY_PROVIDER, config.NOTIFY_URL, config.NOTIFY_TOKEN = "ntfy", "http://127.0.0.1:8777/ntfy/my-topic", "tk"
    notify.send("Hi", "Body text", "#/review", "review")
    path, headers, raw = HOOKS[-1]
    assert path == "/ntfy/my-topic" and raw == b"Body text" and headers["Title"] == "Hi"
    assert headers["Authorization"] == "Bearer tk" and headers["Click"] == "http://nas.local:8484/#/review"
    assert notify._tg("a.b(c)") == "a\\.b\\(c\\)"


def test_calendar_feed_and_home_assistant(nas):
    from nasby import scanner
    open("/tmp/nas2/Conn/insurance.pdf", "w").write("x"); scanner.scan(nas)
    nas.execute("UPDATE items SET title='Insurance renewal, State Farm; policy 12', expires=%s, amount=812.5, doc_type='insurance' "
                "WHERE name='insurance.pdf'", (date.today() + timedelta(days=5),))
    cl = _client()
    con = cl.get("/api/connections").json()
    cal_path = urlparse(con["calendar_url"]).path
    assert cl.get("/calendar/wrong.ics").status_code == 404
    ics = cl.get(cal_path)
    assert ics.status_code == 200 and ics.headers["content-type"].startswith("text/calendar")
    body = ics.text
    assert "SUMMARY:Insurance renewal\\, State Farm\\; policy 12" in body
    assert "@nasby" in body and "unique_id: nasby_update" in json.dumps(con)      # calendars and Home Assistant know these by it
    assert f"DTSTART;VALUE=DATE:{date.today() + timedelta(days=5):%Y%m%d}" in body and "insurance · $812.50" in body
    assert all(len(l.encode()) <= 75 for l in body.split("\r\n"))
    ha_path = urlparse(con["ha_url"]).path
    s = cl.get(ha_path).json()
    assert s["due_7_days"] == 1 and s["next_due"].startswith("Insurance renewal") and s["files"] >= 1
    assert cl.get("/api/ha/nope").status_code == 404
    assert "value_json.due_7_days" in con["ha_yaml"] and ha_path in con["ha_yaml"]
    # rotating makes the old link stop working
    assert cl.post("/api/connections/rotate", json={"which": "calendar"}).json() == {"ok": True}
    assert cl.get(cal_path).status_code == 404


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_transcripts(nas):
    from nasby import config, extract, media_text, scanner
    d = "/tmp/nas2/Conn"
    subprocess.run(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", "sine=frequency=300:duration=3", "-y", f"{d}/voice memo.m4a"], check=True)
    subprocess.run(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", "sine=frequency=500:duration=3", "-metadata", "artist=Band",
                    "-metadata", "album=LP", "-y", f"{d}/song.mp3"], check=True)
    scanner.scan(nas)
    while extract.process_batch(nas):
        pass
    cl = _client()
    t = cl.post("/api/transcribe/test", json={"url": "http://127.0.0.1:8777/v1", "key": "sk-1"}).json()
    assert t["ok"] is True and HOOKS[-1][0] == "/v1/audio/transcriptions" and HOOKS[-1][1]["Authorization"] == "Bearer sk-1"
    assert cl.post("/api/transcribe/test", json={"url": "http://127.0.0.1:9/v1"}).json()["ok"] is False
    config.TRANSCRIBE_URL, config.TRANSCRIBE_SCOPE, config.TRANSCRIBE_KEY = "http://127.0.0.1:8777/v1", "audio", ""
    while media_text.transcribe_next(nas):
        pass
    rows = {r["name"]: r for r in nas.execute("SELECT name, transcript_state, status, text_content FROM items WHERE path LIKE 'Conn/%'")}
    memo = rows["voice memo.m4a"]
    assert memo["transcript_state"] == "done" and memo["status"] == "extracted" and "tenant called about a leak" in memo["text_content"]
    assert rows["song.mp3"]["transcript_state"] == "skipped"                     # music isn't transcribed
    assert media_text._endpoint("http://x:8000") == "http://x:8000/v1/audio/transcriptions"
    assert media_text._endpoint("http://x/v1/") == "http://x/v1/audio/transcriptions"


def test_photo_descriptions(nas):
    from conftest import add_addons
    from nasby import config, media_text
    add_addons(("ai",))
    config.PHOTO_CAPTIONS = True
    assert media_text.captions_next(nas) == 1                                    # the photo (videos are skipped)
    caps = {r["asset_id"]: r["caption"] for r in nas.execute("SELECT asset_id, caption FROM photo_captions")}
    assert caps[PIC].startswith("Home Depot receipt")
    assert media_text.captions_next(nas) == 0                                    # nothing left
    cl = _client()
    r = cl.get("/api/photos", params={"q": "receipt plumbing"}).json()["results"]
    assert r[0]["id"] == PIC and "Home Depot" in r[0]["caption"]
    tl = cl.get("/api/photos/timeline").json()["items"]
    assert tl[0]["caption"].startswith("Home Depot")


def test_cloud_drives(nas, tmp_path, monkeypatch):
    from nasby import cloud
    # a stand-in rclone: "copies" a file and refreshes the token like the real one does
    fake = tmp_path / "rclone"
    fake.write_text("""#!/usr/bin/env python3
import sys, configparser, json, os
args = sys.argv[1:]; conf = args[args.index('--config') + 1]
cp = configparser.ConfigParser(); cp.read(conf)
sec = cp.sections()[0]; tok = json.loads(cp[sec]['token']); tok['access_token'] = 'refreshed'
cp[sec]['token'] = json.dumps(tok); cp.write(open(conf, 'w'))
if 'lsjson' in args: print(json.dumps([{"Name": "a"}, {"Name": "b"}])); sys.exit(0)
if 'copy' in args:
    dest = args[args.index('copy') + 2]; os.makedirs(dest, exist_ok=True)
    open(os.path.join(dest, 'from-cloud.txt'), 'w').write('hi')
    print('INFO  : from-cloud.txt: Copied (new)', file=sys.stderr); sys.exit(0)
""")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    cl = _client()
    tok = 'Paste the following into your remote machine --->\n{"access_token":"abc","token_type":"Bearer","refresh_token":"r","expiry":"2027-01-01T00:00:00Z"}\n<---End paste'
    assert cl.post("/api/cloud", json={"name": "bad/name", "type": "drive", "token": tok}).status_code == 400
    assert "token" in cl.post("/api/cloud", json={"name": "GDrive", "type": "drive", "token": "nope"}).json()["detail"]
    assert cl.post("/api/cloud", json={"name": "GDrive", "type": "drive", "token": tok, "dest": "../etc"}).status_code == 400
    r = cl.post("/api/cloud", json={"name": "GDrive", "type": "drive", "token": tok, "folder": "/Work/"})
    assert r.status_code == 200 and r.json()["dest"] == "Cloud/GDrive" and "token" not in r.json()
    assert cl.post("/api/cloud", json={"name": "gdrive", "type": "drive", "token": tok}).status_code == 400    # duplicate
    assert cl.post("/api/cloud/GDrive/test").json() == {"ok": True, "message": "Connected: 2 items in /Work"}

    # the conf rclone sees: read-only Drive scope, the token, 0600
    p = tmp_path / "c.conf"
    cloud.write_conf(cloud.remotes(nas), str(p))
    txt = p.read_text()
    assert "scope = drive.readonly" in txt and '"access_token": "refreshed"' in txt and stat.S_IMODE(p.stat().st_mode) == 0o600

    assert cloud.due(nas) is True
    assert cloud.sync_all(nas) == 1
    assert open("/tmp/nas2/Cloud/GDrive/from-cloud.txt").read() == "hi"
    con = cl.get("/api/connections").json()
    st = con["cloud"][0]["status"]
    assert st["ok"] and st["copied"] == 1 and "token" not in json.dumps(con)
    assert cloud.due(nas) is False
    from nasby import db
    assert db.get_state(nas, "scan_requested") == "1"
    assert cl.delete("/api/cloud/GDrive").json() == {"ok": True} and cloud.remotes(nas) == []
    assert os.path.exists("/tmp/nas2/Cloud/GDrive/from-cloud.txt")              # removing a drive keeps the copies
    shutil.rmtree("/tmp/nas2/Cloud", ignore_errors=True)


# What rclone 1.60 (the one in the image) writes with --stats-one-line, every minute of a copy and once at its end
STATS = "2027/01/01 03:0%d:00 INFO  :   %11s / 1.500 MiB, %s, 25.600 KiB/s, ETA %s%s\n"
SAID = ("2027/01/01 03:00:01 INFO  : Trip/a.jpg: Copied (new)\n"
        + STATS % (1, "512 KiB", "33%", "40s", " (xfr#0/2)")
        + "2027/01/01 03:01:01 INFO  : Trip/b.jpg: Copied (new)\n"
        + STATS % (2, "1.500 MiB", "100%", "0s", " (xfr#2/2)"))


def _copy_that_says(monkeypatch, nas, said, code=0, cut=False):
    """A copy of one cloud drive, with rclone's words put in its place: what was counted, and how the drive's copy went."""
    from nasby import cloud, db, traffic

    def rclone(args, conf, timeout):
        assert args[args.index("--stats") + 1] != "0"           # with none, a copy that goes well says no totals at all
        if cut:
            raise cloud.CutShort(args, 1, said.encode(), [])
        return subprocess.CompletedProcess(args, code, "", said)

    monkeypatch.setattr(cloud, "_rclone", rclone)
    cloud.save_remotes(nas, [{"name": "GDrive", "type": "drive", "token": {"access_token": "a"}, "folder": "", "dest": "Cloud/GDrive", "id": "x"}])
    traffic.clear()
    nas.execute("DELETE FROM traffic_hours")
    cloud.sync_all(nas)
    rows = nas.execute("SELECT reason, place, sum(sent) AS sent, sum(received) AS received FROM traffic_hours GROUP BY 1, 2").fetchall()
    return [(r["reason"], r["place"], r["sent"], r["received"]) for r in rows], json.loads(db.get_state(nas, "cloud_status"))["GDrive"]


def test_cloud_run_is_counted(nas, monkeypatch):
    counted, st = _copy_that_says(monkeypatch, nas, SAID)
    assert counted == [("cloud", "outside", 0, 1572864)]         # the last line's: they add up as the copy goes
    assert st["ok"] and st["copied"] == 2


def test_a_cut_off_cloud_run_counts_what_came(nas, monkeypatch):
    counted, st = _copy_that_says(monkeypatch, nas, SAID, cut=True)
    assert counted == [("cloud", "outside", 0, 1572864)] and st["more"]


def test_no_stats_line_counts_nothing(nas, monkeypatch):
    counted, st = _copy_that_says(monkeypatch, nas, "2027/01/01 03:00:01 INFO  : Trip/a.jpg: Copied (new)\n")
    assert counted == [] and st["ok"]


def test_a_failed_copy_says_what_went_wrong_and_not_the_totals(nas, monkeypatch):
    said = "2027/01/01 03:00:01 ERROR : Failed to copy: no space left\n" + STATS % (1, "0 B", "0%", "-", "")
    counted, st = _copy_that_says(monkeypatch, nas, said, code=1)
    assert counted == [] and st["error"].endswith("no space left")


@pytest.mark.parametrize("line, want", [
    (STATS % (1, "0 B", "-", "-", ""), 0), (STATS % (1, "999 B", "100%", "0s", " (chk#3/3)"), 999), (STATS % (1, "2 GiB", "-", "-", " (xfr#1/1, chk#1/1)"), 2 << 30),
    ("2027/01/01 03:00:01 INFO  : a file 5 MiB, 100%.txt: Copied (new)\n", 0), ("", 0),
])
def test_the_totals_line_of_rclone(line, want):
    from nasby import cloud
    assert cloud._received(line) == want
