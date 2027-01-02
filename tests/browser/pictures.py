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

# Everywhere: the parts of the frame that move by themselves
FRAME = {"/api/sidebar": {"ai_ok": True, "version": "0.0.0", "disk": {"used": 3_000_000_000_000, "total": 8_000_000_000_000, "free": 5_000_000_000_000},
                          "backup": {"state": "ok", "label": "Backed up", "day": "2026-03-14", "time": "03:00"}},
         "/api/tasks/now": {"jobs": [], "cpu": 12.5, "mem": 2_020_000_000, "mem_total": 8_000_000_000, "cores": 4},
         "/api/stats": None}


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


# name: the page's address, what the NAS says there, and what's pressed before the picture is taken
SHOTS = {
    "trash": ("trash", {"/api/trash": TRASH}, None),
    "trash-empty": ("trash", {"/api/trash": NO_TRASH}, None),
    "trash-menu": ("trash", {"/api/trash": TRASH}, _menu),
    "tasks": ("tasks", {"/api/tasks": TASKS}, None),
    "apps": ("apps", {"/api/apps": APPS}, None),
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
}
WANTED = [s for s in SHOTS if s in os.environ.get("SHOTS", "").split()] or list(SHOTS)


@pytest.mark.parametrize("light", ["light", "dark"])
@pytest.mark.parametrize("size", SIZES)
def test_pictures(nas, sign_in, size, light):
    out = os.environ["PICTURES"]
    tab = sign_in("owner", color_scheme=light, **SIZES[size])
    page = tab.page

    def answer(path, made):
        if isinstance(made, bytes):
            page.route(nas.base + path, lambda r: r.fulfill(content_type="image/png", body=made))
            return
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
