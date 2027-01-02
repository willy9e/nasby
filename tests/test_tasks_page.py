"""The Tasks page as it's drawn (app/web/src/pages/Tasks.svelte). What moves and what its buttons do is in tests/browser/test_tasks.py."""
import re

from web_render import render

OWNER = {"owner": True, "admin": True}


def _task(key, name, state, **more):
    return {"key": key, "name": name, "icon": "file", "what": f"What {key} is for", "state": state, "why": "", "detail": "", "left": None, "hour": 0, "day": 0,
            "last": None, "eta": None, "progress": None, "mode": None, **more}


def page(tasks=(), control=None, **more):
    control = {"paused": False, "paused_until": None, "night_all": False, "night": [1, 6], "is_night": False, "jobs": {}, "cpu": 75, "cpu_auto": True, "cpu_fit": 75, "files": 2, **(control or {})}
    data = {"tasks": list(tasks), "errors": 0, "ai_ok": True, "in_use": False, "worker_ok": True, "control": control, "containers": [], "cpu": None, "mem": None,
            "mem_total": None, "cores": 4, **more}
    return render("app/web/src/pages/Tasks.svelte", {"params": {}, "rest": "", "data": data}, OWNER)


def _chosen(html, id):
    return re.findall(r'<option value="(\w*)" selected', re.search(rf'<select[^>]*id="{id}".*?</select>', html, re.S)[0])


def test_each_job_says_how_far_it_is_and_why_it_waits():
    html = page([_task("read", "Reading <b>", "running", detail='a "<i>".pdf', left=1234, hour=321, eta=7200, progress=[766, 2000], why="not said while it runs"),
                 _task("faces", "Finding faces", "paused", why="Paused until tonight", left=40, mode="night"),
                 _task("offsite", "Copy away", "failed", why="The other place didn't answer", day=5, hour=5),
                 _task("backup", "Backup", "idle", last="2026-03-14T03:00:00Z"), _task("video", "Small copies", "off"), _task("ocr", "Reading scans", "off")])
    assert "Reading &lt;b>" in html and "<i>" not in html and '<span class="ellip" title="a &quot;&lt;i>&quot;.pdf">a "&lt;i>".pdf</span>' in html
    assert '<div class="small"><b>1,234</b> waiting · 766 of 2,000 · 321 done in the last hour · about 2 hours left at this pace</div>' in html
    assert '<i style="width:38.3%"></i>' in html and "not said while it runs" not in html
    assert '<span class="state off">Paused</span>' in html and '<span class="state warn">Failed</span>' in html and "Paused until tonight" in html
    assert "5 done in the last" not in html                                       # a copy away is one long run, not a count of files
    assert "What backup is for" in html and re.search(r'<div class="small">last Mar 14, 2026,? 3:00\sAM</div>', html)
    assert "Turned off or not set up: Small copies, Reading scans." in html and html.count('class="taskrow ') == 4
    # what runs, what waits and what's done each have their card, in that order; only a job that can be paused has its box
    assert re.findall(r"<h3>(.*?)</h3>", html) == ["Working on now", "Waiting", "Done for now"]
    assert re.findall(r'<select class="tmode" data-job="(\w+)" aria-label="(.*?)">', html) == [("faces", "When Finding faces runs")]
    assert re.search(r'<option value="night" selected(="")?>At night</option>', html)
    assert "Nothing right now. Nasby looks for new files on its own." in page() and re.findall(r"<h3>(.*?)</h3>", page()) == ["Working on now"]


def test_what_can_be_started_by_hand_has_its_button():
    html = page([_task("scan", "Looking", "waiting"), _task("backup", "Backup", "idle"), _task("read", "Reading", "idle")])
    assert html.count(">Scan now</button>") == 1 == html.count(">Back up now</button>")
    running = page([_task("scan", "Looking", "running"), _task("backup", "Backup", "running")])
    assert "Scan now" not in running and "Back up now" not in running


def test_the_top_says_whats_wrong_and_the_numbers():
    html = page()
    assert '<h2>Tasks</h2><span class="muted count">Updates by itself</span>' in html and "pdots" not in html
    assert 'class="note"' not in html and "Couldn't be read" not in html and '<div class="v">–</div>' in html and "used by Nasby" in html
    assert "CPU and memory by part" not in html
    bad = page([_task("a", "A", "running"), _task("b", "B", "waiting"), _task("c", "C", "failed")], worker_ok=False, ai_ok=False, errors=1234, cpu=67.1, mem=2_000_000_000, mem_total=8_000_000_000)
    assert '<span class="state warn">needs attention</span> The part that does the background work' in bad and 'restarting.<details class="howfix" id="wfix"><summary>How to fix</summary>' in bad
    assert 'See <a href="#/ai">AI</a>.' in bad and '<div class="v">1,234</div><div class="small"><a href="#/status">See which files</a>' in bad
    assert '<div class="v">67%</div>' in bad and "of 7.5 GB, by Nasby" in bad and '<div class="v">1</div><div class="small muted">2 waiting</div>' in bad


def test_the_controls_show_what_holds():
    html = page()
    assert all(f">{w}</button>" in html for w in ("Pause for an hour", "Until morning", "Until I say")) and "Carry on now" not in html and "Use Automatic" not in html
    assert (_chosen(html, "tcNight"), _chosen(html, "tcA"), _chosen(html, "tcB"), _chosen(html, "tcCpu")) == ([""], ["1"], ["6"], ["auto"])
    assert "Set for this NAS, 4 cores: reads 2 files at once." in html
    mine = page(control={"night_all": True, "night": [23, 0], "cpu": 100, "cpu_auto": False, "cpu_fit": 50}, mem_total=8_000_000_000, cores=1)
    assert (_chosen(mine, "tcNight"), _chosen(mine, "tcA"), _chosen(mine, "tcB"), _chosen(mine, "tcCpu")) == (["1"], ["23"], ["0"], ["100"])
    assert "You chose the whole processor. For this NAS, 1 core and 8 GB, Nasby would take 50% of the processor. <button>Use Automatic</button>" in mine
    assert "reads one file at a time." in page(control={"files": 1})
    stopped = page(control={"paused": True, "paused_until": 4102444800})         # ("Until I say": ten years is no time to name)
    assert "Background work is paused</b>" in stopped and ">Carry on now</button>" in stopped and "Pause for an hour" not in stopped
    assert "New files are still found, and backups and email still run." in stopped
    assert re.search(r"Background work is paused until Jan 1, 2000[^<]+</b>", page(control={"paused": True, "paused_until": 946684800}))


def test_every_part_of_the_memory_is_in_the_list():
    parts = [{"name": "Worker <x>", "cpu": 61.25, "mem": 900_000_000, "live": True}, {"name": "Backups", "cpu": None, "mem": None, "live": False}]
    html = page(containers=parts, mem=900_000_000, mem_total=8_000_000_000)
    assert "<h3>CPU and memory by part</h3>" in html and "<b>858.3 MB</b> <span class=\"muted\">of 7.5 GB, by Nasby</span>" in html and '<span class="muted">11%</span>' in html
    assert '<b class="sw s1"></b><span class="grow">Worker &lt;x></span><span class="tnum">858.3 MB</span><span class="tnum muted">61% CPU</span>' in html
    assert '<span class="grow">Backups</span><span class="tnum">–</span><span class="tnum muted">–</span>' in html
    assert '<div class="segbar" role="img">' in html and "The gray end is free or used by other things. CPU is per core" in html
    assert "The whole bar is the memory Nasby uses. CPU is per core" in page(containers=parts)
