"""Pictures of the pages that move to Svelte, before and after: the look may not change by a point.

    python tests/browser/pictures.py take <folder> [trash tasks ...]       the page as it's built now; all of SHOTS, or the ones named
    python tests/browser/pictures.py compare <before> <after>              how much differs in each, and where

Only when it's asked for, as the bench. What's on them is made up here and is the same every time, and so is the clock: on a page of
numbers that move, no two pictures would be alike otherwise. The rest (the menu, the bar at the top) comes from the trial NAS."""
import json
import os
import sys

import pytest

WIDE, PHONE = {"viewport": {"width": 1440, "height": 900}}, {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}
SIZES = {"wide": WIDE, "phone": PHONE}
NOW = "2026-03-14T15:09:00Z"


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


def _menu(page):
    for box in page.locator("#view .it input[type=checkbox]").all()[1:3]:
        box.check()
    page.locator("#view .pdots").click()


def _dots(page):
    page.locator("#view .pdots").click()


def _log(page):
    page.locator("#view button", has_text="Log").first.click()
    page.locator("#applog pre", has_text="Made-up line").wait_for()


# name: the page's address, what the NAS says there, and what's pressed before the picture is taken
SHOTS = {
    "trash": ("trash", {"/api/trash": TRASH}, None),
    "trash-empty": ("trash", {"/api/trash": NO_TRASH}, None),
    "trash-menu": ("trash", {"/api/trash": TRASH}, _menu),
    "tasks": ("tasks", {"/api/tasks": TASKS}, None),
    "apps": ("apps", {"/api/apps": APPS}, None),
    "apps-log": ("apps", {"/api/apps": APPS, "/api/apps/nasby-web/logs": {"ready": True, "text": "\n".join(f"Made-up line {n}" for n in range(30)), "at": None}}, _log),
    "changes": ("changes", {_ASKED: CHANGES}, None),
    "changes-menu": ("changes", {_ASKED: CHANGES}, _dots),
    "changes-hold": ("changes?days=30&kind=deleted&folder=Documents%2FHome", {"/api/changes?days=30&kind=deleted&folder=Documents%2FHome": HELD}, None),
    "changes-empty": ("changes?folder=Documents", {_ASKED + "Documents": HELD_MOVE}, None),
}
WANTED = [s for s in SHOTS if s in os.environ.get("SHOTS", "").split()] or list(SHOTS)


@pytest.mark.parametrize("light", ["light", "dark"])
@pytest.mark.parametrize("size", SIZES)
def test_pictures(nas, sign_in, size, light):
    out = os.environ["PICTURES"]
    tab = sign_in("owner", color_scheme=light, **SIZES[size])
    page = tab.page

    def answer(path, made):
        real = nas.call("GET", path, cookie=nas.cookies["owner"])[0] if path.count("/") < 4 else made
        if made is None:
            made = {k: 0 if isinstance(v, int) else v for k, v in real.items()}
        assert made.keys() <= real.keys() and (made is NO_TRASH or real.keys() - made.keys() <= {"verified"}), f"the NAS answers {path} otherwise by now: {sorted(real)}"
        page.route(nas.base + path, lambda r: r.fulfill(content_type="application/json", body=json.dumps(made)))

    page.clock.set_fixed_time(NOW)
    for path, made in FRAME.items():
        answer(path, made)
    for name in WANTED:
        route, answers, press = SHOTS[name]
        for path, made in answers.items():
            answer(path, made)
        page.goto("about:blank")                     # Nasby anew, and nothing of the page before
        tab.start(route)
        if press:
            press(page)
            page.mouse.move(0, 0)
            tab.quiet(600)
        page.evaluate("() => document.fonts.ready")
        page.screenshot(path=os.path.join(out, f"{name}-{size}-{light}.png"), full_page=True, animations="disabled", caret="hide")
        for path in answers:
            page.unroute(nas.base + path)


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
