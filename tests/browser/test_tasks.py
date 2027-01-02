"""The Tasks page in use: its numbers move by themselves, what's chosen is told to the NAS, and the sidebar's row stays itself."""
import contextlib
import copy
import json

import pytest


def _task(key, name, state, **more):
    return {"key": key, "name": name, "icon": "file", "what": f"What {key} is for", "state": state, "why": "", "detail": "", "left": None, "hour": 0, "day": 0,
            "last": None, "eta": None, "progress": None, "mode": None, **more}


def _made():
    return {"tasks": [_task("read", "Reading new files", "running", left=1234, hour=321, progress=[766, 2000], mode="auto"), _task("scan", "Looking", "waiting", why="Soon"),
                      _task("backup", "Backup", "idle")],
            "errors": 0, "ai_ok": True, "in_use": False, "worker_ok": False,
            "control": {"paused": False, "paused_until": None, "night_all": False, "night": [1, 6], "is_night": False, "jobs": {}, "cpu": 50, "cpu_auto": False, "cpu_fit": 75, "files": 2},
            "containers": [{"name": n, "cpu": c, "mem": m, "live": True} for n, c, m in (("Worker", 61.0, 900_000_000), ("Database", 4.5, 620_000_000), ("Web", 1.1, 210_000_000))],
            "cpu": 16.6, "mem": 1_730_000_000, "mem_total": 8_000_000_000, "cores": 4}


def _answers(tab, made):
    """The NAS says about its tasks what's in made[0] from now on. Gives the list of the times it was asked"""
    asked = []

    def say(route):
        asked.append(route.request.url)
        route.fulfill(content_type="application/json", body=json.dumps(made[0]))
    tab.page.route(tab.base + "/api/tasks", say)
    return asked


def _open(sign_in, made):
    tab = sign_in("owner")
    asked = _answers(tab, made)
    tab.go("tasks")
    return tab, asked


def _next(page):
    """Waits for the next numbers, which the page asks for by itself"""
    with page.expect_response("**/api/tasks", timeout=8000):
        pass
    page.wait_for_timeout(100)


def test_new_numbers_change_only_what_changed(sign_in):
    """The rows stay the rows they were: nothing jumps, what was opened stays open, and only the numbers that moved are written."""
    made = [_made()]
    tab, _ = _open(sign_in, made)
    page = tab.page
    page.locator("#wfix summary").click()
    page.evaluate("""() => {
      const v = document.querySelector("#view"), all = () => [...v.querySelectorAll("*")];
      window.was = all(); window.changes = [];
      new MutationObserver(r => r.forEach(x => window.changes.push(x.type === "characterData" ? "text " + x.target.textContent
        : x.type === "attributes" ? x.attributeName + " of " + x.target.tagName : "nodes"))).observe(v, { childList: true, subtree: true, characterData: true, attributes: true });
    }""")
    new = copy.deepcopy(made[0])
    new["tasks"][0].update(left=1200, progress=[800, 2000])
    new["cpu"] = 18.2
    made[0] = new
    _next(page)
    assert page.evaluate("() => [window.was.every(x => x.isConnected), document.querySelectorAll('#view *').length === window.was.length]") == [True, True]
    assert sorted(page.evaluate("() => window.changes")) == sorted(["text 18%", "text 1,200", "text  waiting · 800 of 2,000 · 321 done in the last hour", "style of I"])
    assert page.locator("#wfix").get_attribute("open") is not None


def test_a_job_that_moves_on_takes_its_new_words(sign_in):
    made = [_made()]
    tab, _ = _open(sign_in, made)
    new = copy.deepcopy(made[0])
    new["tasks"][0].update(state="idle", left=None, progress=None, hour=0, day=7)
    new["worker_ok"] = True
    made[0] = new
    _next(tab.page)
    row = tab.page.locator(".taskrow", has_text="Reading new files")
    assert row.get_attribute("class") == "taskrow idle" and row.locator(".small").all_inner_texts() == ["What read is for", "7 done in the last day"]
    assert row.locator(".sfbar").count() == 0 and tab.page.locator("#view .note").count() == 0
    assert tab.page.locator("#view h3").all_text_contents() == ["Working on now", "Waiting", "CPU and memory by part", "Done for now"]
    assert "Nothing right now." in tab.page.locator("#view .tasklist").first.inner_text()


def test_it_waits_while_a_box_has_the_focus_or_nobody_looks_and_ends_with_the_page(sign_in):
    made = [_made()]
    tab, asked = _open(sign_in, made)
    page = tab.page
    page.locator("#tcCpu").focus()
    n = len(asked)
    page.wait_for_timeout(4600)
    assert len(asked) == n
    page.evaluate("() => { document.activeElement.blur(); Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); }")
    page.wait_for_timeout(4600)
    assert len(asked) == n
    page.evaluate("() => { delete document.hidden; }")
    _next(page)
    assert len(asked) == n + 1
    tab.go("rules")
    page.wait_for_timeout(4600)
    assert len(asked) == n + 1


def test_a_nas_thats_away_for_a_moment_isnt_said(sign_in):
    """No message every few seconds: the numbers stay, and it's asked again a while later."""
    made = [_made()]
    tab = sign_in("owner")
    page = tab.page
    page.clock.install()
    tab.start("rules")
    asked = _answers(tab, made)
    tab.go("tasks")
    away = []
    page.route(tab.base + "/api/tasks", lambda r: (away.append(1), r.abort()))
    page.clock.run_for(4100)
    page.wait_for_timeout(200)
    page.clock.run_for(11000)
    page.wait_for_timeout(200)
    assert len(away) == 1 and page.locator(".toast, .sqfail").count() == 0 and page.locator("#view .taskrow").count() == 3
    page.unroute(tab.base + "/api/tasks")
    made[0] = _made() | {"cpu": 33.0}
    asked = _answers(tab, made)
    page.clock.run_for(5000)
    page.locator("#view .stat .v", has_text="33%").wait_for()
    assert len(asked) == 1
    assert tab.wrong and all("/api/tasks" in w or "Failed to load resource" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()


def test_after_choices_the_numbers_are_asked_for_once_and_not_once_for_each(sign_in):
    """Every answer starts the four seconds anew, and the ones that were running end."""
    made = [_made()]
    tab, asked = _open(sign_in, made)
    page = tab.page
    page.route(tab.base + "/api/tasks/control", lambda r: r.fulfill(json={}))
    for name in ("Pause for an hour", "Until morning"):
        with page.expect_response("**/api/tasks", timeout=3000):
            page.get_by_role("button", name=name).click()
        page.wait_for_timeout(300)
    n = len(asked)
    page.wait_for_timeout(9000)
    assert len(asked) - n == 2                                                   # four and eight seconds after the last one


def test_the_numbers_go_on_after_the_page_was_drawn_again_and_that_failed(sign_in):
    """Drawn again while its own question is out: that answer is dropped, and when the new drawing fails too, no numbers have
    come that would start the next four seconds."""
    made = [_made()]
    tab = sign_in("owner")
    page = tab.page
    page.clock.install()
    tab.start("rules")
    _answers(tab, made)
    tab.go("tasks")
    how, held, asked = ["hold"], [], []

    def say(route):
        asked.append(route.request.url)
        if how[0] == "hold":
            held.append(route)
        elif how[0] == "fail":
            route.fulfill(status=409, json={"detail": "Made-up refusal"})
        else:
            route.fulfill(content_type="application/json", body=json.dumps(made[0]))
    page.route(tab.base + "/api/tasks", say)
    page.clock.run_for(4100)
    page.wait_for_timeout(200)
    assert len(held) == 1
    how[0] = "fail"
    page.evaluate("() => window.Nasby.mods.router.render()")
    page.locator(".toast", has_text="Made-up refusal").wait_for()
    how[0] = "answer"
    held[0].fulfill(content_type="application/json", body=json.dumps(made[0]))
    page.wait_for_timeout(200)
    made[0] = _made() | {"cpu": 33.0}
    page.clock.run_for(4100)
    page.locator("#view .stat .v", has_text="33%").wait_for(timeout=3000)
    assert len(asked) == 3
    assert [w for w in tab.wrong if "409" not in w] == []
    tab.wrong.clear()


# ---------------------------------------------------------------- what's chosen, told to the real trial NAS
@pytest.fixture
def control(nas):
    """What the trial NAS holds now, and how it was again afterwards"""
    def now():
        return nas.call("GET", "/api/tasks", cookie=nas.cookies["owner"])[0]["control"]
    was = now()
    yield now
    nas.call("PUT", "/api/tasks/control", {"pause": 0, "night_all": was["night_all"], "night": was["night"], "cpu": "auto" if was["cpu_auto"] else was["cpu"],
                                           "jobs": {"read": was["jobs"].get("read", "auto"), "ocr": was["jobs"].get("ocr", "auto")}}, nas.cookies["owner"])


@contextlib.contextmanager
def _told(page, body):
    """What's done inside sends this to the NAS, and then the page asks anew. The numbers that are asked for by the clock may be
    on their way as it's pressed: only what's asked once the NAS has answered counts"""
    answered, after = [], []

    def got(r):
        if r.url.endswith("/api/tasks/control"):
            answered.append(r)

    def asked(r):
        if answered and r.url.endswith("/api/tasks"):
            after.append(r)
    page.on("response", got)
    page.on("request", asked)
    try:
        with page.expect_response(lambda r: r.request in after) as again:
            yield
        put = answered[0].request
        assert (put.method, put.post_data_json) == ("PUT", body)
        again.value.finished()
        page.wait_for_timeout(100)
    finally:
        page.remove_listener("response", got)
        page.remove_listener("request", asked)


def test_what_is_chosen_is_told_and_shown(sign_in, control):
    tab = sign_in("owner", "tasks")
    page, focused = tab.page, "() => document.activeElement.tagName"
    with _told(page, {"cpu": 25}):
        page.locator("#tcCpu").select_option("25")
    assert control()["cpu"] == 25 and "You chose 25% of the processor." in page.locator("#view .tcown").inner_text()
    assert page.locator("#tcCpu").input_value() == "25" and page.evaluate(focused) != "SELECT", "while a box has the focus the numbers don't move"
    with _told(page, {"cpu": "auto"}):
        page.get_by_role("button", name="Use Automatic").click()
    assert page.locator("#tcCpu").input_value() == "auto" and page.get_by_role("button", name="Use Automatic").count() == 0
    with _told(page, {"night": [2, control()["night"][1]]}):
        page.locator("#tcA").select_option("2")
    with _told(page, {"night": [2, 5]}):
        page.locator("#tcB").select_option("5")
    assert control()["night"] == [2, 5]
    with _told(page, {"night_all": True}):
        page.locator("#tcNight").select_option("1")
    with _told(page, {"night_all": False}):
        page.locator("#tcNight").select_option("")
    for name, sent in (("Pause for an hour", 60), ("Until morning", "morning"), ("Until I say", "on")):
        with _told(page, {"pause": sent}):
            page.get_by_role("button", name=name).click()
        assert control()["paused"] and "Background work is paused" in page.locator("#view .taskctl").inner_text()
        with _told(page, {"pause": 0}):
            page.get_by_role("button", name="Carry on now").click()
        assert not control()["paused"]


def test_one_jobs_own_box_is_told_with_its_name(sign_in):
    made = [_made()]
    tab, _ = _open(sign_in, made)
    sent = []
    tab.page.route(tab.base + "/api/tasks/control", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={})))
    made[0] = _made()
    made[0]["tasks"][0]["mode"] = "off"
    with tab.page.expect_response("**/api/tasks", timeout=3000):
        tab.page.get_by_label("When Reading new files runs").select_option("off")
    assert sent == [{"jobs": {"read": "off"}}] and tab.page.locator(".tmode").input_value() == "off"


def test_a_refusal_is_said_and_the_box_shows_what_holds(sign_in):
    made = [_made()]
    tab, asked = _open(sign_in, made)
    page = tab.page
    page.route(tab.base + "/api/tasks/control", lambda r: r.fulfill(status=409, json={"detail": "Made-up refusal"}))
    page.locator("#tcCpu").select_option("25")
    page.locator(".toast", has_text="Made-up refusal").wait_for()
    page.evaluate("() => document.activeElement.blur()")
    _next(page)
    assert page.locator("#tcCpu").input_value() == "50"                           # the NAS's numbers haven't changed, and neither may the box
    assert [w for w in tab.wrong if "409" not in w] == []
    tab.wrong.clear()


def test_scan_now_and_back_up_now(sign_in):
    made = [_made()]
    tab, _ = _open(sign_in, made)
    page, sent = tab.page, []
    for path in ("/api/scan", "/api/backups/run"):
        page.route(tab.base + path, lambda r: (sent.append((r.request.method, r.request.url.removeprefix(tab.base))), r.fulfill(json={})))
    page.get_by_role("button", name="Scan now").click()
    page.locator(".toast", has_text="Asked for a scan; it starts within a minute").wait_for()
    page.get_by_role("button", name="Back up now").click()
    page.locator(".toast", has_text="Asked for a backup; it takes a minute or so").wait_for()
    assert sent == [("POST", "/api/scan"), ("POST", "/api/backups/run")]


def test_the_memory_bar_is_drawn_to_its_width(sign_in):
    made = [_made()]
    tab, _ = _open(sign_in, made)
    page = tab.page
    bar = page.locator(".taskbox .segbar")
    assert bar.get_attribute("aria-label") == "Memory by part: Worker 858.3 MB, Database 591.3 MB, Web 200.3 MB"
    assert bar.locator("i").evaluate_all("x => x.map(i => [i.className, i.title])") == [
        ["s1", "Worker: 858.3 MB"], ["s2", "Database: 591.3 MB"], ["s3", "Web: 200.3 MB"], ["free", "Free, or used by other things"]]
    own = bar.evaluate("b => [...b.children].slice(0, 3).reduce((t, i) => t + i.getBoundingClientRect().width, 4) / b.clientWidth")
    assert abs(own - 1_730_000_000 / 8_000_000_000) < 0.01 and page.locator(".memlist .sw").count() == 3
    # too thin to tell its parts apart: one plain piece, and the list has no color marks. And back
    thin = _made() | {"mem": 20_000_000}
    made[0] = thin
    _next(page)
    assert bar.locator("i").evaluate_all("x => x.map(i => i.title)") == ["Nasby: 19.1 MB", "Free, or used by other things"] and page.locator(".memlist .sw").count() == 0
    made[0] = _made()
    _next(page)
    assert bar.locator("i").count() == 4 and page.locator(".memlist .sw").count() == 3


def test_the_sidebars_row_stays_the_row_it_was(sign_in):
    """It was replaced as a whole every few seconds, and a keyboard that was on it went back to the top of the window."""
    tab = sign_in("owner")
    page = tab.page
    job = {"key": "read", "name": "Reading <new> files", "icon": "file", "detail": "", "active": True, "left": 12}
    page.route(tab.base + "/api/tasks/now", lambda r: r.fulfill(json={"jobs": [job], "cpu": 12.5, "mem": 2_000_000_000, "mem_total": 8_000_000_000, "cores": 4}))
    page.locator("#sftask").focus()
    page.evaluate("() => { window.row = document.querySelector('#sftask'); }")
    words = page.locator("#sftask .sftxt > .ellip")
    words.filter(has_text="Reading <new> files").wait_for(timeout=12000)                 # it's asked for every 8 seconds
    assert words.inner_text() == "Reading <new> files 12 left" and page.locator("#sftask .sftxt > .muted").inner_text() == "CPU 13% · 1.9 GB"
    assert page.evaluate("() => [window.row === document.querySelector('#sftask'), document.activeElement === window.row, window.row.className]") == [True, True, "sfbk sftask busy"]
