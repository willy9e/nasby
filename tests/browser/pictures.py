"""Pictures of the pages that move to Svelte, before and after: the look may not change by a point.

    python tests/browser/pictures.py take <folder> [trash tasks ...]       the page as it's built now; all of SHOTS, or the ones named
    python tests/browser/pictures.py compare <before> <after>              how much differs in each, and where

Only when it's asked for, as the bench. What's on them is made up here and is the same every time, and so is the clock: on a page of
numbers that move, no two pictures would be alike otherwise. The rest (the menu, the bar at the top) comes from the trial NAS."""
import json
import os
import re
import sys
from urllib.parse import quote

import pytest

try:
    from . import made_up_drive
except ImportError:                              # run by itself to take pictures, it's a module of no package
    import made_up_drive

WIDE, PHONE = {"viewport": {"width": 1440, "height": 900}}, {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}
SIZES = {"wide": WIDE, "phone": PHONE}
NOW = "2026-03-14T15:09:00Z"


def _dots(page):
    page.locator("#view .pdots").click()


def _trashed(path, n, **more):
    return {"path": f"_to_delete/made-up/{path}", "from": path, "folder": False, "bytes": 1234567 * n, "at": f"2026-03-{n:02}T12:00:00Z", **more}


TRASH = {"items": [_trashed("Documents/Home/Boiler manual.pdf", 9, empties="2026-04-08T12:00:00Z"), _trashed("Scan.pdf", 8),
                   _trashed("Photos/2026/Garden", 7, folder=True, files=12, empties="2026-04-06T12:00:00Z"), _trashed("Projects/Empty", 6, folder=True, files=1),
                   _trashed("Documents/Made-up <b>letters</b> & \"notes\"/A name that goes on and on so that it has to stay in its row however narrow the window is.docx", 5),
                   *(_trashed(f"Music/Made-up album/Track {n:02}.mp3", n) for n in (4, 3, 2, 1))],
         "bytes": 98765432, "days": 30, "total": 5012, "more": 5003}
NO_TRASH = {"items": [], "bytes": 0, "days": 0, "total": 0, "more": 0}


def _task(key, name, icon, state, **more):
    return {"key": key, "name": name, "icon": icon, "what": f"What {name.lower()} is for", "state": state, "why": "", "detail": "", "left": None, "hour": 0,
            "day": 0, "last": None, "eta": None, "progress": None, "mode": None, **more}


TASKS = {"tasks": [_task("read", "Reading new files", "file", "running", detail="Documents/Home/Boiler manual.pdf", left=1234, hour=321, eta=7200, progress=[766, 2000], mode="auto"),
                   _task("scan", "Looking for new files", "search", "waiting", why="Starts again within the hour", last="2026-03-14T14:10:00Z"),
                   _task("faces", "Finding faces", "users", "paused", why="Paused until tonight", left=40, mode="night"),
                   _task("offsite", "Copy away from home", "cloud", "failed", why="The other place didn't answer", last="2026-03-13T03:00:00Z"),
                   _task("backup", "Backup", "shield", "idle", last="2026-03-14T03:00:00Z"),
                   _task("video", "Small copies of videos", "film", "off")],
         "errors": 3, "ai_ok": False, "in_use": False, "worker_ok": False,
         "control": {"paused": False, "paused_until": None, "night_all": False, "night": [1, 6], "is_night": False, "jobs": {}, "cpu": 50, "cpu_auto": False, "cpu_fit": 75, "files": 2},
         "containers": [{"name": n, "cpu": c, "mem": m, "live": True} for n, c, m in
                        (("Worker", 61.2, 900_000_000), ("Database", 4.5, 620_000_000), ("Web", 1.1, 210_000_000), ("Document reader", 0.2, 180_000_000),
                         ("Intake", 0.1, 90_000_000), ("Updater", 0.0, 20_000_000), ("Backup", None, None))],
         "cpu": 67.1, "mem": 2_020_000_000, "mem_total": 8_000_000_000, "cores": 4}


def _app(name, project, state="running", **more):
    return {"name": name, "image": f"example/{name}:1", "state": state, "health": None, "up_since": None, "up_seconds": 90_000, "restarts": 0, "exit_code": None, "project": project,
            "service": "", "ports": [], "cpu": 1.25, "mem": "312.4MiB", "mem_pct": 4.0, "update": False, "built_here": False, "can_restart": True, **more}


APPS = {"online": True, "apps": [_app("nasby-web", "nasby", service="web", health="healthy", ports=["8080→8080"], built_here=True), _app("nasby-db", "nasby", service="db", can_restart=False),
                                 _app("madeup-player", "player", health="unhealthy", restarts=7, up_seconds=240, ports=["8096→8096", "8920→8920"], update=True),
                                 _app("madeup-notes", "notes", "exited", exit_code=1, up_seconds=None, cpu=None, mem=None), _app("madeup-sync", "", "restarting", mem="1.5GiB")],
        "checked": "2026-03-14T15:08:00Z", "updates_checked": "2026-03-14T04:00:00Z", "problems": ["madeup-player", "madeup-sync"], "updates": ["madeup-player"]}


def _file(n, name, kind, **more):
    """A file as Browse and Search list it"""
    folder = more.pop("folder", "Documents/Home")
    return {"id": 900_000 + n, "path": f"{folder}/{name}", "name": name, "ext": os.path.splitext(name)[1].lower(), "kind": kind, "size": 54_321 * n, "mtime": f"2026-03-{n % 28 + 1:02}T12:00:00Z",
            "summary": None, "category": None, "tags": [], "status": "done", "hash": None, "locked": False, "title": None, "doc_type": None, "correspondent": None, "amount": None,
            "doc_date": None, "expires": None, "ocr_source": None, "sensitive": False, **more}


FILES = [
    _file(1, "Boiler manual.pdf", "pdf", title="How the boiler is looked after", doc_type="manual", correspondent="Made-up Heating & Sons", summary="When it's to be looked after, and by whom.", category="Home", tags=["boiler", "a&b", "warm"]),
    _file(2, "Garden.jpg", "image", folder="Photos/2026"),
    _file(3, "Bill 03.pdf", "pdf", title="Water bill", doc_type="bill", correspondent="Made-up Water", amount="1234.50", doc_date="2026-02-28", expires="2026-03-20", locked=True, category="Bills", tags=[f"tag {n}" for n in range(8)]),
    _file(4, "Lease.docx", "document", expires="2026-01-31", doc_type="other"),
    _file(5, "Warranty <b>card</b> & \"notes\" with a name that goes on and on so that it has to stay in its row however narrow the window is.txt", "document", expires="2026-12-31"),
    _file(6, "Numbers.xlsx", "spreadsheet", amount="-12"),
    _file(7, "Covered.jpg", "image", sensitive=True),
    _file(8, "Live.heic", "image", live_id=900_009),
    _file(10, "Short film.mp4", "video", folder="Movies/Made up"),
    _file(11, "Nothing known", None, size=0, mtime=None),
    _file(12, "Pieces.zip", "archive", expires="2026-03-14"),
]
SUBFOLDERS = [{"name": "Empty", "files": 0, "bytes": 0, "mtime": None, "number": 900_001}, {"name": "Made-up <b>letters</b> & a name that goes on and on", "files": 1234, "bytes": 98_765_432, "mtime": "2026-03-01T12:00:00Z"},
              {"name": "Shut", "files": 0, "bytes": 0, "mtime": None, "locked": True}]
_FOLDER, _EMPTY = "/api/browse?path=Documents%2FHome&sort=name", "/api/browse?path=Empty%20folder&sort=name"
BROWSE = {"path": "Documents/Home", "folders": SUBFOLDERS, "files": FILES}
# More than one screenful (CHUNK in items.ts), and few enough for one picture
MANY = {"path": "Documents/Home", "folders": [], "files": [_file(n, f"Made-up file {n:03}{ext}", kind) for n in range(100, 340) for ext, kind in [[(".txt", "document"), (".zip", "archive"), (".xlsx", "spreadsheet")][n % 3]]]}
_FOUND = "/api/search?q=made-up&limit=50&offset=0"
FOUND = {"results": [{**f, "snippet": s} for f, s in zip(FILES, [
            "<mark>Made-up</mark> words at the start, and more after them", "Some words that come long before what was looked for, and then the <mark>made-up</mark> one & <b>more</b>", None, None, "no mark in it",
            *[None] * 6], strict=True)], "total": 73, "note": "Made-up note"}
NOT_FOUND = {"results": [], "total": 0, "note": None}
FACETS = {"kind": [{"v": "pdf", "n": 2}, {"v": "image", "n": 3}], "category": [{"v": "Home", "n": 1}, {"v": "__none__", "n": 9}], "doc_type": [{"v": "bill", "n": 1}], "correspondent": [{"v": "Made-up <b>Water</b>", "n": 1}],
          "tag": [{"v": "a&b", "n": 1}, {"v": "boiler", "n": 1}], "year": [{"v": 2026, "n": 11}]}
NO_FACETS = {k: [] for k in FACETS}


def _thumbs():
    """What the pictures among them look like: each kind of edge, as the page cuts them"""
    import io

    from PIL import Image
    out = {}
    for n, size in ((1, (200, 280)), (2, (320, 240)), (7, (320, 240)), (8, (240, 320)), (10, (320, 180))):
        b = io.BytesIO()
        Image.linear_gradient("L").resize(size).convert("RGB").point([(i * n + k * 60) % 256 for k in range(3) for i in range(256)]).save(b, "PNG")
        out[f"/api/thumb/{900_000 + n}"] = b.getvalue()
    return out


THUMBS = _thumbs()
RENAMES = {"tokens": {"date": "The document's date", "from": "Who it's <from>", "type": "What kind it is"}, "changes": 2,
           "rows": [{"id": 900_001, "from": "Documents/Home/Boiler manual.pdf", "to": "Documents/Home/2026-03-02 Made-up Heating & Sons manual.pdf", "error": None},
                    {"id": 900_002, "from": "Photos/2026/Garden.jpg", "to": "Photos/2026/Garden.jpg", "error": None, "same": True},
                    {"id": 900_003, "from": "Documents/Home/Bill 03.pdf", "to": "Documents/Home/2026-02-28 Made-up Water bill.pdf", "error": None},
                    {"id": 900_004, "from": "Documents/Home/Lease.docx", "to": None, "error": "It has no <date>"}]}


def _of(bytes_, files, **more):
    return {"files": files, "bytes": bytes_, **more}


def _day(n):
    return f"2026-{'02' if n < 15 else '03'}-{(n + 14) if n < 15 else (n - 14):02}"


GB = 1_000_000_000
ANALYTICS = {
    "index": {
        "totals": _of(3100 * GB, 48210),
        "kinds": [_of(1900 * GB, 812, kind="video"), _of(800 * GB, 30111, kind="image"), _of(40 * GB, 9000, kind="document"), _of(22 * GB, 1, kind="audio"), _of(GB, 12, kind=""), _of(0, 3, kind="archive")],
        "exts": [_of(900 * GB, 500, ext=".mkv"), _of(400 * GB, 300, ext=".mp4"), _of(300 * GB, 20000, ext=".jpg"), _of(9 * GB, 70, ext=".<b>&")],
        "folders": [_of(1200 * GB, 900, path="Videos")],
        "subfolders": [_of(1200 * GB, 900, path="Videos/Made-up holiday"), _of(600 * GB, 12000, path="Photos/2025")],
        "years": [_of((n % 5 + 1) * GB, 10 * n + 1, year=2011 + n) for n in range(16)],
        "largest": [{"id": 1, "path": "Videos/Made-up holiday/Clip 01.mkv", "name": "Clip 01.mkv", "kind": "video", "size": 42 * GB},
                    {"id": 2, "path": "Documents/Made-up <b>letters</b> & \"notes\"/A name that goes on and on so that it has to stay in its row however narrow the window is.iso", "name": "A name that goes on and on so that it has to stay in its row however narrow the window is.iso", "kind": "other", "size": 9 * GB},
                    {"id": 3, "path": "big.bin", "name": "big.bin", "kind": "other", "size": 3 * GB}],
        "categories": [],
        "cameras": [_of(500 * GB, 12000, camera="Madeup Cam 5", raw=3000), _of(90 * GB, 800, camera="Madeup Phone", raw=0)],
        "cleanup": {"duplicates": _of(31 * GB, 1), "installers": _of(12 * GB, 41), "big_videos": _of(700 * GB, 220), "old": _of(90 * GB, 5100)},
        "history": [{"day": _day(n), "used": (6000 + 60 * n) * GB, "total": 8000 * GB} for n in range(1, 25)],
    },
    "volume": {"at": "2026-03-14T12:09:00Z", "seconds": 250, "whole_volume": False, "truncated": True, "disk": {"total": 8000 * GB, "free": 800 * GB, "used": 7440 * GB},
               "groups": [{"name": n, "bytes": b * GB} for n, b in (("Your files", 3100), ("Photo library", 900), ("Backups", 1500), ("Apps (Docker)", 300), ("Recycle bin", 20), ("System & other", 0))],
               "folders": [_of(1900 * GB, 812, path="Videos"), _of(800 * GB, 30111, path="Photos/Made-up <year>"), _of(40 * GB, 1, path="Documents")],
               "backups": [{"kind": k, "name": n, "path": f"/volume1/Made-up/{n}", "bytes": b * GB, "files": 10, "last": last, "status": st, **more} for k, n, b, last, st, more in
                           (("Time Machine", "Made-up laptop", 700, 1773490000.0, "good", {"snapshots": 31}), ("iPhone / iPad", "Made-up phone", 500, 1772600000.0, "warning", {}),
                            ("Windows File History", "Made-up PC", 200, 1769000000.0, "serious", {}), ("Folder backup", "Old <b>backup</b>", 100, None, None, {}))],
               "recycle": 20 * GB, "thumb_cache": 3 * GB, "files": 60000},
    "running": False, "backup_warn_days": 7, "groups": ["Your files", "Photo library", "Backups", "Apps (Docker)", "Recycle bin", "System & other"],
    "forecast": {"used": 7440 * GB, "total": 8000 * GB, "per_day": 3 * GB, "days_left": 41, "full_on": "2026-04-24", "days": 24, "points": []},
}
# Nothing measured yet, and nothing counted
NO_ANALYTICS = {
    "index": {"totals": _of(0, 0), "kinds": [], "exts": [], "folders": [], "subfolders": [], "years": [], "largest": [], "categories": [], "cameras": [],
              "cleanup": {k: _of(0, 0) for k in ("duplicates", "installers", "big_videos", "old")}, "history": []},
    "volume": None, "running": False, "backup_warn_days": 7, "groups": [],
    "forecast": {"used": 5 * GB, "total": 8000 * GB, "per_day": None, "days_left": None, "full_on": None, "days": 1, "points": []},
}
_REASONS = (("stream", "Videos and music"), ("download", "Downloads"), ("upload", "Uploads"), ("share", "Shared links"), ("picture", "Pictures"), ("page", "The page"), ("cloud", "Cloud copies"))
NETWORK = {
    "range": "week", "since": "2026-01-02", "sent": 91 * GB, "received": 12 * GB,
    "reasons": [{"key": k, "label": label, "sent": (7 - n) * 3 * GB if n != 6 else 0, "received": 5 * GB if k == "upload" else 0} for n, (k, label) in enumerate(_REASONS)],
    "places": {"home": 80 * GB, "outside": 23 * GB},
    "points": [{"t": f"2026-03-{8 + d:02}T00:00:00-05:00", "by": {k: (d + 1) * (6 - n) * GB // 4 for n, (k, _) in enumerate(_REASONS[:6])} if d != 2 else {}} for d in range(7)],
}
NO_NETWORK = {"range": "week", "since": None, "sent": 0, "received": 0, "reasons": [], "places": {"home": 0, "outside": 0}, "points": []}
SPEED = {"sent_per_s": 2_500_000, "received_per_s": 12_000, "reasons": ["stream"]}


def _analytics(more=None, network=None, speed=None):
    return {"/api/analytics": more or ANALYTICS, "/api/analytics/network?range=week": network or NETWORK, "/api/analytics/network/now": speed or SPEED}


def _tables(page):
    for button in page.locator("#view button", has_text="Table").all():
        button.click()


def _tip(page):
    page.locator("#netcard .col").nth(4).focus()
    page.locator(".vtip:not(.hidden)").wait_for()


def _binned(path, n, **more):
    return {"path": path, "bytes": 2_345_678 * n, "changed": 1_700_000_000 + 86400 * n, **more}


BIN_TOP = "/volume1/@home/made-up/#recycle"
_BIG = [_binned("Films/Made-up film.mkv", 900), _binned("Photos/2019/Garden/IMG_0001.JPG", 40), _binned("at-the-top.zip", 7),
        _binned("A folder with a name that goes on and on/and a file in it with a name that goes on so that it is cut off however wide the window is.iso", 5),
        _binned("Scans/caf\ufffd <b> & \"notes\".pdf", 2, changed=0)]
RECYCLE = {"bin": {"at": "2026-03-14T12:09:00Z", "root": "/volume1", "truncated": True, "bytes": 5_000_000_000, "files": 12345, "count": 27, "locked": 7_000_000,
                   "folders": [{"path": BIN_TOP, "bytes": 4_000_000_000, "files": 12000, "largest": _BIG, "oldest": _BIG[::-1], "opens": True},
                               {"path": "/volume1/Made-up share with a name that goes on so that it takes a second line on a phone/#recycle", "bytes": 900_000_000, "files": 344,
                                "largest": _BIG[:2], "oldest": [], "opens": False},
                               {"path": "/volume2/Films/#recycle", "bytes": 100_000_000, "files": 1, "largest": _BIG[:1], "oldest": _BIG[:1], "opens": True}]},
           "running": False}
BIN_LIST = {"folder": BIN_TOP, "path": "Photos/2019", "folders": [{"name": "Garden", "path": "Photos/2019/Garden", "bytes": 0, "changed": 0, "opens": True},
                                                                  {"name": "caf\ufffd", "path": "Photos/2019/caf\ufffd", "bytes": 0, "changed": 0, "opens": False}],
            "files": [{"name": f.split("/")[-1], "path": f"Photos/2019/{f.split('/')[-1]}", "bytes": 3_456_789 * n, "changed": 1_700_000_000 + 86400 * n, "opens": True}
                      for f, n in (("Made-up photo <i>.JPG", 5), ("Made-up scan.pdf", 3), ("caf\ufffd.txt", 1))], "more": 1234}


def _second_bin(page):
    page.locator("#view .bin summary").nth(1).click()


def _inside(listing):
    def press(page):
        page.route("**/api/recycle/list**", lambda r: r.fulfill(content_type="application/json", body=json.dumps(listing)))
        page.evaluate("hash => { location.hash = hash; }", "#/recycle?folder=" + quote(BIN_TOP, safe="") + "&path=" + quote(listing["path"], safe=""))
        page.locator("#view p.binp").wait_for()
        page.mouse.move(0, 0)
    return press


# One drive in full: one with something to look at, and one that's fine and says little
MADE_UP = made_up_drive.KEY


def _drive_day(day, temp, reallocated, pending=0, wear=None):
    return {"day": day, "temp": temp, "hours": 8000, "reallocated": reallocated, "pending": pending, "uncorrectable": 3, "wear": wear, "written": None}


def _attr(i, name, raw, **more):
    return {"id": i, "name": name, "value": 100, "worst": 98, "thresh": 50, "raw": raw, "failing": False, "watch": False, **more}


_READ = {"temp": 35, "hours": 8736, "reallocated": 64, "pending": 2, "uncorrectable": 3, "crc": 0, "wear": None, "media_errors": None, "written": 1_024_000_000_000}
DRIVE = {"name": "Made-up <Disk> 1000", "device": "/dev/sda", "type": "ATA", "key": MADE_UP, "serial": "UP-1", "size": 1000204886016, "temp": 35, "hours": 8736, "status": "warn",
         "notes": ["64 reallocated sectors", "2 sectors waiting to be reallocated"], "usb": False, "advice": "Make sure what's on this drive is backed up. Watch whether the numbers below grow.",
         "facts": [{"label": k, "value": v} for k, v in (("Model", "Made-up <Disk> 1000"), ("Serial number", MADE_UP), ("Kind", "Hard drive (5,400 rpm)"), ("Where", "Inside the NAS"), ("Device", "/dev/sda"))],
         "readings": _READ, "previous": None, "temp_min": 15, "temp_max": 52, "power_cycles": 1210, "unsafe_shutdowns": None, "errors_logged": 2,
         "issues": [{"name": "Reallocated sectors", "value": "64", "what": "Spots on the disk that went bad and were swapped for spare ones.", "was": "60"},
                    {"name": "Sectors waiting to be reallocated", "value": "2", "what": "Often the first sign of trouble.", "was": None},
                    {"name": "Cable errors (CRC)", "value": "7", "what": "Almost always the cable or the connector, not the disk.", "was": None}],
         "attributes": [_attr(1, "Raw Read Error Rate", "0"), _attr(5, "Reallocated Sector Ct", "64", watch=True), _attr(197, "Current Pending Sector", "2", failing=True),
                        _attr(None, "Unnamed", "1", value=None, worst=None, thresh=None)],
         "nvme": [], "tests": [{"kind": "Short offline", "result": "Completed without error", "passed": True, "hours": 8700},
                               {"kind": "Extended offline", "result": "Completed: read failure", "passed": False, "hours": 100},
                               {"kind": "Short offline", "result": "Aborted by host", "passed": None, "hours": None}],
         "can_test": True, "history": [_drive_day("2026-02-01", 31, 40), _drive_day("2026-02-10", 33, 40), _drive_day("2026-02-20", 38, 52, 2, 1), _drive_day("2026-03-01", 36, 60, 2, 2), _drive_day("2026-03-14", 35, 64, 2, 3)],
         "checked": "2026-03-14T15:00:00Z", "test_running": False}
QUIET_DRIVE = {**DRIVE, "name": "Made-up SSD 128", "device": "/dev/nvme0", "type": "NVMe", "serial": "", "size": None, "status": "ok", "notes": [], "advice": "Nothing to do.",
               "readings": {**_READ, "temp": None, "hours": 72, "written": None, "wear": 0}, "temp_min": None, "temp_max": None, "power_cycles": None, "unsafe_shutdowns": 2, "errors_logged": None,
               "issues": [], "attributes": [], "nvme": [{"name": "Data units written", "raw": "2000"}, {"name": "Available spare", "raw": "100"}], "tests": [], "can_test": False,
               "history": [], "checked": None}


@pytest.fixture(autouse=True)
def _a_drive_to_ask_about(nas):
    made_up_drive.put(nas)


def _every_reading(page):
    page.locator("#view summary").click()




def _changed(kind, path, n, size=None, to=None):
    return {"at": f"2026-03-{n:02}T1{n % 10}:05:00Z", "kind": kind, "path": path, "to_path": to, "size": size}


def _counts(added=0, changed=0, deleted=0, moved=0, **more):
    return {"added": added, "changed": changed, "deleted": deleted, "moved": moved, **more}


CHANGES = {"days": [_counts(1200, 3, 0, 1, day="2026-03-14"), _counts(0, 0, 2, 0, day="2026-03-13"), _counts(5, 41, 7, 12, day="2026-03-09")],
           "folders": [_counts(1200, 41, 7, 12, folder="Photos/2026"), _counts(3, 3, 0, 0, folder="Documents/Made-up <b>letters</b> & \"notes\""),
                       _counts(2, 0, 2, 1, folder="(top level)"), _counts(0, 0, 1, 0, folder="_to_delete/made-up")],
           "events": [_changed("added", "Photos/2026/Garden/IMG_0001.jpg", 14, 2_345_678), _changed("changed", "Documents/Home/Boiler manual.pdf", 14, 123),
                      _changed("deleted", "Documents/Home/Scan.pdf", 13, to="_to_delete/Documents/Home/Scan.pdf"), _changed("moved", "Scan 2.pdf", 12, to="Documents/Home/Lease.pdf"),
                      _changed("added", "Documents/Made-up <b>letters</b> & \"notes\"/A name that goes on and on so that it has to stay in its row however narrow the window is.docx", 9, 0)],
           "total": 1265, "alert": "61 files changed or disappeared in the last hour (7 gone). If you didn't do this, it could be ransomware or a sync gone wrong.", "hold": None}
HELD = {**CHANGES, "hold": {"at": "2026-03-14T14:00:00Z", "by": "changes", "text": "61 files changed or disappeared in the last hour (7 gone)."}}
HELD_MOVE = {"days": [], "folders": [], "events": [], "total": 0, "alert": None,
             "hold": {"at": "2026-03-14T14:00:00Z", "by": "move", "text": "Nasby was restored, and your files aren't all here yet."}}
_ASKED = "/api/changes?days=7&kind=&folder="

# Everywhere: the parts of the frame that move by themselves
FRAME = {"/api/sidebar": {"ai_ok": True, "version": "0.0.0", "disk": {"used": 3_000_000_000_000, "total": 8_000_000_000_000, "free": 5_000_000_000_000},
                          "backup": {"state": "ok", "label": "Backed up", "day": "2026-03-14", "time": "03:00"}},
         "/api/tasks/now": {"jobs": [], "cpu": 12.5, "mem": 2_020_000_000, "mem_total": 8_000_000_000, "cores": 4},
         "/api/stats": None}


def _checked(key, name, state, said="", fix="", link="", at="2026-03-14T14:10:00Z"):
    return {"key": key, "name": name, "icon": "file", "state": state, "said": said, "fix": fix, "link": link, "at": at if state else None, "seconds": 1.2 if state else None}


CHECKS = {"version": "0.0.0", "checks": [
    _checked("files", "Your files", "ok", "Can read and write your files. 5,000 GB free (62%).", at="2026-03-14T15:02:00Z"),
    _checked("database", "Database", "ok", "12,345 files in the index, 800 MB. About 1.3 GB of that is empty room.", link="act:dbCompact"),
    _checked("workers", "Background services", "warn", "Not answering: intake.", "Restart it on the Apps page.", "#/apps"),
    _checked("drives", "Drives", "fail", "A made-up drive <b>says</b> & \"warns\", in a sentence that goes on and on so that it has to wrap however wide the window is, and then some more of the same until it surely does.", "Look at the drive on the Status page.", "#/status"),
    _checked("offsite", "Off-site copy", "off", "No off-site copy is set up.", "Choose where the copy goes, in Settings.", "#/settings/backups"),
    _checked("alerts", "Alerts", "ok", "A test alert was sent.", link="#/settings/alerts"),
    _checked("video", "Playing videos", None)]}
UNCHECKED = {"version": "0.0.0", "checks": [_checked(c["key"], c["name"], None) for c in CHECKS["checks"]]}


def _checks_menu(page):
    page.locator("#view .pdots").click()


def _checking(page):
    # the first check is never answered, and it's no request that would be waited for
    page.evaluate("() => { const f = window.fetch; window.fetch = (u, o) => String(u).startsWith('/api/selfcheck/') ? new Promise(() => {}) : f(u, o); }")
    page.locator("#ckall").click()
    page.locator(".ckrow.busy").wait_for()


def _menu(page):
    for box in page.locator("#view .it input[type=checkbox]").all()[1:3]:
        box.check()
    page.locator("#view .pdots").click()


def _log(page):
    page.locator("#view button", has_text="Log").first.click()
    page.locator("#applog pre", has_text="Made-up line").wait_for()


def _options(**chosen):
    """With other options than the trial NAS has for its owner. Nothing is told to the NAS: the next picture would have them too"""
    def press(page):
        page.evaluate("""async ui => { const { state: s, router } = window.Nasby.mods; s.setOptions({ ...s.S.cfg.ui, ...ui }, s.S.cfg.ui_locked); await router.render(); }""",
                      {k.replace("_", ".", 1): v for k, v in chosen.items()})
    return press


def _to_the_end(page):
    """Scrolled through, so that the whole list is drawn, and back at its top"""
    page.evaluate("""async () => {
      const el = document.scrollingElement, wait = () => new Promise(r => setTimeout(r, 60));
      for (let y = 0; y < el.scrollHeight || document.querySelector(".growmark"); y += 600) { scrollTo(0, y); await wait(); }
      scrollTo(0, 0); await wait();
    }""")
    assert page.locator("#results .it").count() == len(MANY["files"])


def _picking(*more):
    """Select, and a few of them ticked, and then what `more` does"""
    def press(page):
        page.locator("#view .pdots").click()
        page.locator(".popmenu").get_by_text("Select", exact=True).click()
        for box in page.locator("#results input[type=checkbox]").all()[:3]:
            box.check()
        for do in more:
            do(page)
    return press


def _renaming(page):
    page.route("**/api/rename/preview", lambda r: r.fulfill(json=RENAMES))
    page.locator(".bulkbar summary").click()
    page.locator(".bulkbar button", has_text="Rename").click()
    page.locator("#rnprev table").wait_for()


def _shut(inside=None, still=False):
    """Goes to a locked folder, which the trial NAS answers otherwise than these pictures need it: with its password still to be given, or open with this inside"""
    def press(page):
        page.route("**/api/browse?path=Made-up%20shut*", lambda r: r.fulfill(json={"path": "Made-up shut", "folders": [], "files": [], "locked": True}))
        page.route("**/api/locked/list?path=Made-up%20shut*", lambda r: r.fulfill(json=inside) if inside else r.fulfill(status=404 if still else 423, json={"detail": "no"}))
        page.route("**/api/locked", lambda r: r.fulfill(json={"folders": [], "open": still}))
        page.evaluate("() => { location.hash = '#/browse/Made-up%20shut'; }")
        page.locator(".lockgate, .empty, #view .list").first.wait_for()
    return press


def _photos(page):
    """Two made-up photos picked for Scan: a sheet on a dark table. The NAS finds the first one's edges and not the second one's"""
    import io

    from PIL import Image, ImageDraw
    sheet = Image.new("RGB", (600, 800), (52, 46, 40))
    on = ImageDraw.Draw(sheet)
    on.polygon([(60, 64), (540, 80), (528, 736), (72, 720)], fill=(236, 234, 228))
    for y in range(160, 640, 40):
        on.line([(130, y), (470, y + 4)], fill=(90, 90, 96), width=6)
    jpg = io.BytesIO()
    sheet.save(jpg, "JPEG", quality=90)
    said = [{"id": f"made-up-page-00000{n}", "width": 600, "height": 800, "corners": corners, "found": found} for n, corners, found in
            ((1, [[0.1, 0.08], [0.9, 0.1], [0.88, 0.92], [0.12, 0.9]], True), (2, [[0, 0], [1, 0], [1, 1], [0, 1]], False))]

    def nas(route):
        if route.request.method == "POST":
            route.fulfill(json=said.pop(0))
        else:
            route.fulfill(content_type="image/jpeg", body=jpg.getvalue())
    page.route("**/api/capture/page**", nas)
    page.locator("#scanPick").set_input_files([{"name": f"photo-{n}.jpg", "mimeType": "image/jpeg", "buffer": jpg.getvalue()} for n in (1, 2)])
    page.locator("#view .scanstrip button").nth(1).wait_for()
    page.locator(".toast").first.wait_for(state="detached")


def _turned(page):
    _photos(page)
    page.locator("#view .scanstrip button").first.click()
    page.locator("#view button", has_text="Turn").click()
    page.locator("#scanName").fill("Made-up letter")
    page.locator("#scanColor").select_option("gray")
    page.locator("#view .scanstage circle").nth(2).focus()
    page.keyboard.press("Shift+ArrowLeft")
    page.locator(".toast").first.wait_for(state="detached")


KEPT = [{"id": 900001, "name": "Made-up boiler manual.pdf", "kind": "pdf", "size": 2_345_678, "at": "2026-03-09T12:00:00Z"},
        {"id": 900002, "name": "Made-up garden.jpg", "kind": "image", "size": 4_000, "at": "2026-03-08T07:30:00Z"},
        {"id": 900003, "name": "Made-up <b>letters</b> & \"notes\" with a name that goes on and on so that it has to stay in its row however narrow the window is.docx",
         "kind": None, "size": None, "at": "2026-02-01T23:59:00Z"}]


def _offline(kept, secure=True):
    """The Offline page shows what this browser keeps, not what the NAS says: it's put there, and the page drawn again. How much of the
    device is used is made up too, as the browser's own figure moves."""
    def press(page):
        page.evaluate("""async ([kept, secure]) => {
          navigator.storage.estimate = async () => ({ usage: 12345678 });
          if (!secure) Object.defineProperty(window, "isSecureContext", { value: false });
          await (await caches.open("nasby-offline")).put("/offline/list.json", new Response(JSON.stringify(kept)));
          await window.Nasby.mods.router.render();
        }""", [kept, secure])
    return press


def _facts(name, **more):
    """What the NAS says of one of FILES when its details are opened"""
    f = next(x for x in FILES if x["name"] == name)
    return {**f, "meta": None, "error": None, "mime": None, "ocr_state": None, "ocr_error": None, "pdf_lock": None, "text_preview": None, "text_len": 0, "state": "made-up", "copies": [], "conversion": None,
            "suggestion": None, "parts": [], "versions": 1, "shipping": None, "damaged": False, "has_thumb": True, **more}


def _drawer(it, also=(), *then, me=None):
    """A file of BROWSE pressed: its details beside the list, in a window so high that all of them are seen. `also` is what else the NAS says for
    them, `me` who looks"""
    told = {f"/api/items/{it['id']}": it, f"/api/items/{it['id']}/reminders": [], f"/api/items/{it['id']}/faces": [], f"/api/pdf/{it['id']}/form": {"fields": []}, **dict(also)}

    def say(made):
        how = {"content_type": "text/html" if made.startswith(b"<") else "image/png", "body": made} if isinstance(made, bytes) else {"json": made}
        return lambda r: r.fulfill(**how)

    def press(page):
        for path, made in told.items():
            page.route(re.compile(re.escape(path) + r"(\?[^/]*)?$"), say(made))
        page.set_viewport_size({"width": page.viewport_size["width"], "height": 2000})
        if me:
            page.evaluate("""async me => { const { state: s, router } = window.Nasby.mods; s.setMe({ ...s.S.cfg.me, ...me }); await router.render(); }""", me)
        page.locator(f'#results [data-act="open"][data-id="{it["id"]}"]').first.click()
        page.locator("#pv.open .pvtitle").wait_for()
        page.wait_for_timeout(400)               # it slides in
        for do in then:
            do(page)
    return press


def _tab(name):
    return lambda page: page.locator("#pv [role=tab]", has_text=name).click()


def _button(name):
    return lambda page: page.locator("#pv button", has_text=name).first.click()


def _end(page):
    """Its lower part: beside a tall document it doesn't all fit"""
    page.evaluate("() => { document.querySelector('#pv .body').scrollTop = 1e6; }")


PAPER = b"<!doctype html><body style='margin:0;background:#dde'><h1>Made-up paper</h1>"
_A = {"name": "Made-up Shop", "company": None, "street": "1 Example Street", "city": "Sampletown", "state": "NC", "zip": "00000", "country": "US"}
BILL = _facts("Bill 03.pdf", text_preview="Made-up <b>words</b> in it\nand a second line", text_len=9000, error="Made-up <i>fault</i>", suggestion={"id": 1, "to_path": "Documents/Bills/Bill & 03.pdf"}, damaged=True,
              copies=[{"id": 900_001, "path": "Documents/Home/Copy <1>.pdf"}, {"id": 900_004, "path": "Documents/Home/Copy 2.pdf"}], conversion={"id": 1, "original": "made-up/Bill 03.pdf", "at": "2026-03-01T12:00:00Z"},
              shipping={"carrier": "made", "carrier_name": "Made-up Post", "number": "MADE123", "url": "https://example.com/MADE123", "direct": True, "label": True, "direction": "sent", "service": "Slow", "weight": "2 lb", "from": _A, "to": {**_A, "name": "Sam <Sample>"}})
SCAN = _facts("Boiler manual.pdf", pdf_lock="ask", ocr_state="failed", ocr_error="Made-up reason", ocr_source="vision")
PHOTO = _facts("Garden.jpg", live_id=900_009, parts=[{"kind": "raw", "id": 900_020, "name": "Garden.dng", "size": 23_456_789}, {"kind": "motion", "id": 900_009, "name": "Garden.mov", "size": None}],
               meta={"Make": "Made-up", "Model": "Camera One", "Lens": "50 mm <f/1.8>", "FNumber": "f/1.8", "ExposureTime": "1/250", "ISO": "100", "FocalLength": "50 mm", "DateTimeOriginal": "2026-03-02T10:11:12", "geo:lat": "35.1234", "geo:long": "-80.5678",
                     "Rating": 4, "Keywords": "garden & tree"})
FACES = [{"id": n, "box": [0, 0, 1, 1], "person_id": who, "name": name, "birthday": None, "by_hand": False} for n, who, name in ((900_101, 900_201, "Made-up <Anna>"), (900_102, None, None))]
_ZIP_FILES = [{"path": p, "size": s, "modified": None, "locked": lk} for p, s, lk in [("Letters/A & b.txt", 1234, False), ("Letters/<c>.pdf", 123_456, True), ("d.jpg", None, False), *((f"Made-up {n:02}.txt", n * 100, False) for n in range(12))]]
INSIDE = {"format": "zip", "files": _ZIP_FILES, "count": 2345, "size": 9_876_543, "locked": True, "needs_password": False, "cut": True}
UNPACKED = {"id": "made-up", "item_id": 900_012, "name": "Pieces.zip", "state": "done", "written": 9_876_543, "total": 9_876_543, "files": 3, "path": "Documents/Home/Pieces & <more>", "is_folder": True, "left_out": 2, "error": None, "password": False}
VERSIONS = [{"id": n, "size": 54_321 * n, "mtime": "2026-03-01T12:00:00Z" if n != 2 else None, "saved_at": f"2026-03-0{n}T12:00:00Z", "current": n == 3} for n in (3, 2, 1)]
REMINDERS = [{"id": 1, "text": "Renew <it>", "on_date": "2026-04-01", "before_days": None, "sent_at": None, "due": "2026-04-01"}, {"id": 2, "text": "", "on_date": None, "before_days": 30, "sent_at": "2026-03-01T12:00:00Z", "due": "2026-12-01"}]
_BY_THE_LIST = ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS})
DRAWERS = {
    "drawer-document": _drawer(BILL, {"/api/file/900003": PAPER, "/api/pdf/900003/form": {"fields": [{"readonly": False}]}, "/api/items/900003/reminders": REMINDERS}),
    "drawer-document-file": _drawer(BILL, {"/api/file/900003": PAPER}, _tab("File info"), _end),
    "drawer-document-end": _drawer(BILL, {"/api/file/900003": PAPER, "/api/items/900003/reminders": REMINDERS}, _end),
    "drawer-document-text": _drawer(BILL, {"/api/file/900003": PAPER}, _tab("Text in it"), _end),
    "drawer-more": _drawer(BILL, {"/api/file/900003": PAPER}, lambda page: page.locator("#pv .pvmore summary").click()),
    "drawer-scan": _drawer(SCAN, {"/api/file/900001": PAPER}, _end),
    "drawer-photo": _drawer(PHOTO, {"/api/file/900002": THUMBS["/api/thumb/900002"], "/api/items/900002/faces": FACES, **{f"/api/faces/{f['id']}/thumb": THUMBS["/api/thumb/900007"] for f in FACES}}, _tab("File info")),
    "drawer-photo-plain": _drawer(_facts("Garden.jpg"), {"/api/thumb/900002": THUMBS["/api/thumb/900002"]}),
    "drawer-video": _drawer(_facts("Short film.mp4"), {"/api/file/900010": b"no film"}, lambda page: page.locator("#pv .pvsay button").wait_for()),
    "drawer-archive": _drawer(_facts("Pieces.zip"), {"/api/items/900012/archive": INSIDE}, _button("Look inside"), lambda page: page.locator("#arclist .arctick input").nth(1).check()),
    "drawer-archive-unpacked": _drawer(_facts("Pieces.zip"), {"/api/items/900012/archive": INSIDE, "/api/items/900012/archive/file": THUMBS["/api/thumb/900002"], "/api/items/900012/unpack": UNPACKED}, _button("Look inside"), _button("d.jpg"),
                                       lambda page: page.locator("#arcview img").wait_for(), _button("Unpack all"), lambda page: page.locator("#arcjobdo button").wait_for(), lambda page: page.locator(".toast").first.wait_for(state="detached")),
    "drawer-archive-password": _drawer(_facts("Pieces.zip"), {"/api/items/900012/archive": {**INSIDE, "files": [], "needs_password": True}}, _button("Look inside"), lambda page: page.locator("#arcpwbox").wait_for()),
    "drawer-versions": _drawer(_facts("Lease.docx", versions=3), {"/api/items/900004/versions": VERSIONS}, _tab("File info"), _button("Show them"), lambda page: page.locator("#pvver .verlist").wait_for()),
    "drawer-reminders": _drawer(_facts(FILES[4]["name"], text_preview="Made-up <b>words</b>", text_len=20), {"/api/items/900005/reminders": REMINDERS}),
    "drawer-plain": _drawer(_facts("Nothing known")),
    "drawer-looking": _drawer(BILL, {"/api/file/900003": PAPER}, me={"owner": False, "admin": False, "level": "viewer", "rights": [], "folders": [], "home": None}),
    "drawer-looking-end": _drawer(BILL, {"/api/file/900003": PAPER}, _end, me={"owner": False, "admin": False, "level": "viewer", "rights": [], "folders": [], "home": None}),
}


# Home. Every answer it asks for, with something in each card; `_home` puts them there and draws the page anew, and takes them away after
def _group(key, n, conf, renames=0):
    return {"key": key, "n": n, "folders": 0, "avg_conf": conf, "renames": renames, "examples": []}


def _due(n, name, expires, **more):
    return {**_file(n, name, "pdf"), "expires": expires, "source": "document", "what": "ends", "label": "Made-up", "warn_days": 30, "days_left": 3, **more}


_GROUPS = "/api/suggestions/groups?by=to"
_DUE, _RECENT = "/api/deadlines?days=60&past=0", "/api/search?sort=newest&limit=12"
_HELD = {"at": "2026-03-14T14:00:00Z", "by": "changes", "text": "61 files changed or disappeared in the last hour (7 gone) <b>made up</b>."}
_KINDS = [{"kind": k, "n": 10, "bytes": b * GB} for k, b in (("image", 900), ("video", 1900), ("audio", 120), ("pdf", 30), ("document", 10), ("archive", 200))]
HOME = {
    _GROUPS: {"total": 1207, "matching": 1207, "newest": 1, "found": [], "groups": [_group("Documents/Bills & <receipts>", 1200, 0.93), _group("", 3, None), _group("Documents/Made-up " + "long " * 30, 2, 0.5),
                                                                              _group("Photos/2026", 1, 1.0), _group("Never shown", 1, 1.0)]},
    _DUE: [_due(3, "Bill 03.pdf", "2026-03-20", title="Water bill & <notes>"), _due(4, "Lease.docx", "2026-03-01"), _due(12, "Pieces.zip", "2026-03-14"),
           {**_due(13, "Made-up warranty", "2026-04-30"), "id": None, "link": "#/household", "source": "inventory", "ext": None, "kind": None}, _due(14, "Never shown.pdf", "2026-05-01")],
    _RECENT: {"results": FILES, "total": 73, "note": None},
    "/api/drives": {"online": True, "drives": [{"status": "warn"}, {"status": "ok"}, {"status": "ok"}], "checked": None, "note": None},
    "/api/integrity": {"on": True, "days": 30, "files": 100, "checked": 90, "due": 10, "last": None, "resolved": 0,
                       "issues": [{"id": 1, "item_id": None, "path": "Made-up.bin", "size": 1, "found_at": "2026-03-01T12:00:00Z", "unreadable": False, "drive": False, "has_good_copy": False}]},
    "/api/locked-pdfs": {"files": [{"id": 900_000 + n, "name": f"Made-up statement {n} <b>.pdf", "path": f"Documents/Made-up statement {n}.pdf"} for n in range(1, 8)]},
    "/api/changes?days=1&limit=1": {"days": [], "folders": [], "events": [], "total": 0, "alert": None, "hold": _HELD},
    "/api/sidebar": {**FRAME["/api/sidebar"], "disk": {"used": 7_400_000_000_000, "total": 8_000_000_000_000, "free": 600_000_000_000},
                     "backup": {"state": "ok", "label": "Backed up", "day": "2026-03-14", "time": "03:00", "verified": {"ok": False, "at": "2026-03-10T03:00:00Z"}}},
    "/api/stats": {"pending": 1207, "due_30": 3, "due_counts": {}, "kinds": _KINDS},
    "/api/vehicles": [{"id": 1, "name": "Made-up <van>", "overdue": 2, "next": None, "miles_now": 1000}, {"id": 2, "name": "Made-up bike", "overdue": 0, "next": {"what": "Service", "due_on": "2026-04-01"}, "miles_now": None}],
    "/api/subscriptions": {"per_month": 12.5, "per_year": 150, "subscriptions": [{"active": True}], "trials": [{}, {}]},
    "/api/shipping": {"packages": [], "year": 2026, "sent": 0, "received": 0},
    "/api/business": {"invoices": [], "unpaid": [], "settings": {"name": ""}, "owed": 0, "overdue": 0, "income": 0, "year": 2026},
    "/api/properties": [],
    **THUMBS,
}
# A NAS that has only just been set up
HOME_NEW = {**HOME, _GROUPS: {**HOME[_GROUPS], "total": 0, "matching": 0, "newest": None, "groups": []}, _DUE: [], _RECENT: {"results": [], "total": 0, "note": None},
            "/api/drives": {"online": False, "drives": [], "checked": None, "note": "The NAS hasn't been asked about its drives yet."}, "/api/integrity": {**HOME["/api/integrity"], "issues": []},
            "/api/locked-pdfs": {"files": []}, "/api/changes?days=1&limit=1": {**HOME["/api/changes?days=1&limit=1"], "hold": None},
            "/api/sidebar": {**FRAME["/api/sidebar"], "disk": None, "backup": {"state": "off", "label": "No off-site backup"}}, "/api/stats": {"pending": 0, "due_30": 0, "due_counts": {}, "kinds": []},
            "/api/vehicles": [], "/api/subscriptions": {"per_month": 0, "per_year": 0, "subscriptions": [], "trials": []}}


def _says(how):
    """A route's answer. (Not a default argument of a lambda: Playwright would hand it the request)"""
    return lambda r: r.fulfill(**how)


def _home(answers, me=None, hold=False, failing=False, then=None):
    def press(page):
        base = page.url.split("/#")[0]
        routes = []
        for path, made in answers.items():
            url = re.compile(re.escape(base + path) + "$")
            routes.append(url)
            picture = isinstance(made, bytes)
            page.route(url, _says({"content_type": "image/png", "body": made} if picture else {"status": 500, "json": {"detail": "Made-up <reason>"}} if failing else {"json": made}))
        page.evaluate("""async ([me, hold]) => { const { state: s, router } = window.Nasby.mods; if (me) s.setMe({ ...s.S.cfg.me, ...me }); if (hold) s.S.cfg.hold = true; await router.render(); }""", [me, hold])
        page.wait_for_timeout(600)
        if then:
            then(page)
        for url in routes:
            page.unroute(url)
    return press


def _open_rows(page):
    for row in page.locator("#view .hneed-r summary").all():
        row.locator(".grow").click()


def _looking(folders):
    return {"owner": False, "admin": False, "level": "viewer", "rights": [], "folders": folders, "home": None}


HOMES = {
    "home-trial": ("home", {}, None),                                            # with what the trial NAS really has
    "home": ("home", {}, _home(HOME, hold=True)),
    "home-open": ("home", {}, _home(HOME, hold=True, then=_open_rows)),
    "home-new": ("home", {}, _home(HOME_NEW)),
    "home-lost": ("home", {}, _home(HOME, failing=True)),
    "home-viewer": ("home", {}, _home(HOME, me=_looking([]))),
    "home-viewer-kept": ("home", {}, None),                                       # signed in as the Viewer who's kept to one folder (WHO)
    "home-editor": ("home", {}, None),
}
# who a picture is taken as, where it isn't the owner
WHO = {"home-viewer-kept": "viewer", "home-editor": "editor"}


# name: the page's address, what the NAS says there, and what's pressed before the picture is taken
SHOTS = {
    **HOMES,
    **{name: (*_BY_THE_LIST, press) for name, press in DRAWERS.items()},
    "trash": ("trash", {"/api/trash": TRASH}, None),
    "trash-empty": ("trash", {"/api/trash": NO_TRASH}, None),
    "trash-menu": ("trash", {"/api/trash": TRASH}, _menu),
    "tasks": ("tasks", {"/api/tasks": TASKS}, None),
    "apps": ("apps", {"/api/apps": APPS}, None),
    "check": ("check", {"/api/selfcheck": CHECKS}, None),
    "check-new": ("check", {"/api/selfcheck": UNCHECKED}, None),
    "check-menu": ("check", {"/api/selfcheck": CHECKS}, _checks_menu),
    "check-running": ("check", {"/api/selfcheck": CHECKS}, _checking),
    "apps-log": ("apps", {"/api/apps": APPS, "/api/apps/nasby-web/logs": {"ready": True, "text": "\n".join(f"Made-up line {n}" for n in range(30)), "at": None}}, _log),
    "browse": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, None),
    "browse-grid": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, _options(browse_layout="grid")),
    "browse-roomy": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, _options(browse_roomy=True)),
    "browse-many": ("browse/Documents/Home", {_FOLDER: MANY}, _to_the_end),
    "browse-many-grid": ("browse/Documents/Home", {_FOLDER: MANY}, lambda page: (_options(browse_layout="grid")(page), _to_the_end(page))),
    "browse-select": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, _picking()),
    "browse-select-grid": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, lambda page: (_options(browse_layout="grid")(page), _picking()(page))),
    "browse-select-more": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, _picking(lambda page: page.locator(".bulkbar summary").click())),
    "browse-rename": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, _picking(_renaming)),
    "browse-file-menu": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, lambda page: page.locator("#results .fmenu").nth(1).click()),
    "browse-folder-menu": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, lambda page: page.locator("#view .folder .fmenu").nth(1).click()),
    "browse-empty": ("browse/Empty folder", {_EMPTY: {"path": "Empty folder", "folders": [], "files": []}}, None),
    "browse-top": ("browse", {"/api/browse?path=&sort=name": {"path": "", "folders": [*SUBFOLDERS, *({"name": n, "files": 12, "bytes": 3456, "mtime": None} for n in ("Drive A", "Drive B"))], "files": FILES[:2]}, **THUMBS},
                   lambda page: (page.evaluate("() => { window.Nasby.mods.state.S.cfg.drives = ['Drive A', 'Drive B']; }"), _options(browse_drives="group")(page))),
    "browse-plain": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, _options(browse_sizes=False)),
    "browse-gone": ("browse/Made-up gone", {"/api/browse?path=Made-up%20gone&sort=name": {"path": "Made-up gone", "folders": [], "files": [], "missing": True}}, None),
    "browse-menu": ("browse/Documents/Home", {_FOLDER: BROWSE, **THUMBS}, lambda page: page.locator("#view .pdots").click()),
    "browse-locked": ("trash", {}, _shut()),
    "browse-locked-gone": ("trash", {}, _shut(still=True)),
    "browse-locked-open": ("trash", {}, _shut({"folders": [{"name": "Made-up inside", "mtime": 0}], "files": [{"name": f"Made-up letter {n}.pdf", "path": f"Made-up shut/Made-up letter {n}.pdf", "size": 54_321 * n, "mtime": 1_772_000_000, "ext": ".pdf"} for n in (1, 2)]})),
    "search": ("search?q=made-up", {_FOUND: FOUND, "/api/facets?q=made-up": FACETS, **THUMBS}, None),
    "search-grid": ("search?q=made-up", {_FOUND: FOUND, "/api/facets?q=made-up": FACETS, **THUMBS}, _options(search_layout="grid")),
    "search-roomy": ("search?q=made-up", {_FOUND: FOUND, "/api/facets?q=made-up": FACETS, **THUMBS}, _options(search_roomy=True)),
    "search-select": ("search?q=made-up", {_FOUND: FOUND, "/api/facets?q=made-up": FACETS, **THUMBS}, _picking()),
    "search-none": ("search?q=made-up", {_FOUND: NOT_FOUND, "/api/facets?q=made-up": NO_FACETS}, None),
    "analytics": ("analytics", _analytics(), None),
    "analytics-tables": ("analytics", _analytics(), _tables),
    "analytics-tip": ("analytics", _analytics(), _tip),
    "analytics-bare": ("analytics", _analytics(NO_ANALYTICS, NO_NETWORK, {"sent_per_s": 0, "received_per_s": 0, "reasons": []}), None),
    "recycle": ("recycle", {"/api/analytics/recycle": RECYCLE}, None),
    "recycle-shut": ("recycle", {"/api/analytics/recycle": RECYCLE}, _second_bin),
    "recycle-menu": ("recycle", {"/api/analytics/recycle": RECYCLE}, _dots),
    "recycle-again": ("recycle", {"/api/analytics/recycle": {**RECYCLE, "running": True}}, None),
    "recycle-none": ("recycle", {"/api/analytics/recycle": {"bin": {**RECYCLE["bin"], "folders": [], "count": 0, "locked": 0, "truncated": False, "root": ""}, "running": False}}, None),
    "recycle-never": ("recycle", {"/api/analytics/recycle": {"bin": None, "running": False}}, None),
    "recycle-measuring": ("recycle", {"/api/analytics/recycle": {"bin": None, "running": True}}, None),
    "recycle-inside": ("recycle", {"/api/analytics/recycle": RECYCLE}, _inside(BIN_LIST)),
    "recycle-inside-empty": ("recycle", {"/api/analytics/recycle": RECYCLE}, _inside({**BIN_LIST, "path": "", "folders": [], "files": [], "more": 0})),
    "scan": ("scan", {}, None),
    "scan-pages": ("scan", {}, _photos),
    "scan-turned": ("scan", {}, _turned),
    "scan-menu": ("scan", {}, _dots),
    "drives": (f"drives/{MADE_UP}", {f"/api/drives/{MADE_UP}": DRIVE}, None),
    "drives-readings": (f"drives/{MADE_UP}", {f"/api/drives/{MADE_UP}": DRIVE}, _every_reading),
    "drives-quiet": (f"drives/{MADE_UP}", {f"/api/drives/{MADE_UP}": QUIET_DRIVE}, _every_reading),
    "changes": ("changes", {_ASKED: CHANGES}, None),
    "changes-menu": ("changes", {_ASKED: CHANGES}, _dots),
    "changes-hold": ("changes?days=30&kind=deleted&folder=Documents%2FHome", {"/api/changes?days=30&kind=deleted&folder=Documents%2FHome": HELD}, None),
    "changes-empty": ("changes?folder=Documents", {_ASKED + "Documents": HELD_MOVE}, None),
    "offline-empty": ("offline", {}, _offline([])),
    "offline": ("offline", {}, _offline(KEPT)),
    "offline-plain": ("offline", {}, _offline(KEPT[:1], secure=False)),
}
WANTED = [s for s in SHOTS if s in os.environ.get("SHOTS", "").split()] or list(SHOTS)


@pytest.mark.parametrize("light", ["light", "dark"])
@pytest.mark.parametrize("size", SIZES)
def test_pictures(nas, sign_in, size, light):
    out = os.environ["PICTURES"]
    tabs = {who: sign_in(who, color_scheme=light, **SIZES[size]) for who in dict.fromkeys(WHO.get(name, "owner") for name in WANTED)}

    def answer(path, made):
        if isinstance(made, bytes):
            page.route(nas.base + path, lambda r: r.fulfill(content_type="image/png", body=made))
            return
        real = nas.call("GET", path, cookie=nas.cookies["owner"])[0] if path.count("/") < 4 else made
        if made is None:
            made = {k: 0 if isinstance(v, int) else v for k, v in real.items()}
        assert made.keys() <= real.keys() and (made is NO_TRASH or real.keys() - made.keys() <= {"verified"}), f"the NAS answers {path} otherwise by now: {sorted(real)}"
        page.route(nas.base + path, lambda r: r.fulfill(content_type="application/json", body=json.dumps(made)))

    for tab in tabs.values():
        page = tab.page
        page.clock.set_fixed_time(NOW)
        if tab is tabs.get("owner"):
            for path, made in FRAME.items():
                answer(path, made)
    for name in WANTED:
        route, answers, press = SHOTS[name]
        tab = tabs[WHO.get(name, "owner")]
        page = tab.page
        for path, made in answers.items():
            answer(path, made)
        page.goto("about:blank")                     # Nasby anew, and nothing of the page before
        page.set_viewport_size(SIZES[size]["viewport"])
        tab.start(route)
        if press:
            press(page)
            page.mouse.move(0, 0)
            tab.quiet(600)
        page.evaluate("() => document.fonts.ready")
        page.screenshot(path=os.path.join(out, f"{name}-{size}-{light}.png"), full_page=True, animations="disabled", caret="hide")
        for path in answers:
            page.unroute(nas.base + path)
        if name.startswith("home"):
            tab.wrong.clear()                        # home-lost: every answer is a no
        if name.startswith("browse-locked"):
            tab.wrong.clear()                        # that a folder is locked, the NAS says with an error


# Two runs of the very same page differ at up to some twenty points, by so much of 255: it's how the browser rounds the corners of boxes
ROUNDING = 8


def compare(before, after):
    """Prints for each picture how many points differ, and the smallest box around all of them. Gives how many pictures differ by more than ROUNDING."""
    from PIL import Image, ImageChops
    names, differ = sorted(n for n in os.listdir(after) if n.endswith(".png")), 0
    assert names, f"no pictures in {after}"
    for name in names:
        if not os.path.exists(os.path.join(before, name)):
            print(f"{name:32} there's none from before")
            differ += 1
            continue
        a, b = (Image.open(os.path.join(x, name)).convert("RGB") for x in (before, after))
        if a.size != b.size:
            print(f"{name:32} {a.size} before, {b.size} now")
            differ += 1
            continue
        d = ImageChops.difference(a, b)
        most = ImageChops.lighter(ImageChops.lighter(*d.split()[:2]), d.split()[2])
        n = a.width * a.height - most.histogram()[0]
        differ += most.getextrema()[1] > ROUNDING
        print(f"{name:32} {a.width}x{a.height}  {n} points differ" + (f", in {d.getbbox()}, by up to {most.getextrema()[1]} of 255" if n else ""))
    return differ


if __name__ == "__main__":
    if sys.argv[1:2] == ["compare"] and len(sys.argv) == 4:
        sys.exit(1 if compare(*sys.argv[2:]) else 0)
    if sys.argv[1:2] != ["take"] or len(sys.argv) < 3 or set(sys.argv[3:]) - SHOTS.keys():
        sys.exit(__doc__)
    folder = os.path.abspath(sys.argv[2])
    os.makedirs(folder, exist_ok=True)
    os.environ |= {"PICTURES": folder, "SHOTS": " ".join(sys.argv[3:])}
    sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", os.path.abspath(__file__)]))
