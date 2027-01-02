"""The System check, used as somebody uses it: everything at once, one at a time, stopping, leaving in the middle, Compact and the
report. What the checks find is made up here."""
import contextlib
import json
import re

import pytest

NAMES = {"one": "First thing", "database": "Database", "three": "Third thing"}
COMPACT = "Compact the database?\n\nIt gives the empty room in it back to the drive. Search and the lists pause for a few minutes while it runs. Nothing is lost."


def _row(key, state=None, **more):
    return {"key": key, "name": NAMES[key], "icon": "file", "state": state, "said": "", "fix": "", "link": "", "at": "2026-03-09T12:00:00+00:00" if state else None,
            "seconds": 1.5 if state else None, **more}


class Checks:
    """What the NAS says about its checks, here. `asked`: every request, as "POST one"; `results`: what each check will find;
    `holding`: what isn't answered until it's let go (`give`); `lost`: what gets no answer at all"""

    def __init__(self, nas, page):
        self.rows = {k: _row(k) for k in NAMES}
        self.results = {k: _row(k, "ok", said=f"{NAMES[k]} is fine") for k in NAMES}
        self.asked, self.holding, self.held, self.lost, self.no, self.database = [], set(), {}, set(), set(), {"running": False, "last": None}
        page.route(re.compile(re.escape(nas.base) + r"/api/(selfcheck|database)(/.*)?$"), self._answer)

    def _answer(self, route):
        path = route.request.url.split("/api/", 1)[1]
        what = f"{route.request.method} {path.removeprefix('selfcheck/')}"
        self.asked.append(what)
        if what in self.holding:
            self.held[what] = route
            return
        self.give(route, what)

    def give(self, route, what):
        if what in self.lost:
            return route.abort()
        if what in self.no:
            return route.fulfill(status=409, json={"detail": "Made-up refusal"})
        if what == "GET selfcheck":
            body = {"version": "0.0.0", "checks": list(self.rows.values())}
        elif what == "GET database":
            body = {"size": 5_000_000_000, "tables": [], "free": 0, "worth": False, **self.database}
        elif what == "POST database/compact":
            body = {"ok": True}
        else:
            key = what.split()[1]
            body = self.rows[key] = self.results[key]
        route.fulfill(content_type="application/json", body=json.dumps(body))

    def let_go(self, what):
        self.holding.discard(what)
        self.give(self.held.pop(what), what)

    def times(self, what):
        return self.asked.count(what)


@pytest.fixture
def check(nas, sign_in):
    tab = sign_in("owner")
    said = Checks(nas, tab.page)
    tab.go("check")
    return tab, said


def _item(page, key):
    return page.locator(f'#view .ckrow[data-key="{key}"]')


def _button(page, key):
    return _item(page, key).locator("button.ghost")


def _all(page):
    return page.locator("#ckall")


def _head(page):
    return page.locator("#ckhead").inner_text()


def _held(page, said, what):
    for _ in range(100):
        if what in said.held:
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"{what} wasn't asked for: {said.asked}")


def _posts(said):
    return [a for a in said.asked if a.startswith("POST")]


def test_everything_is_checked_one_after_another_and_the_card_says_so(check):
    tab, said = check
    page = tab.page
    assert _head(page).startswith("Not run yet") and _all(page).inner_text().strip() == "Check everything"
    page.evaluate("() => { window.was = [document.querySelector('#ckhead'), ...document.querySelectorAll('#view .ckrow')]; }")
    said.holding = {"POST one", "POST database"}
    _all(page).click()
    _held(page, said, "POST one")
    assert _head(page).startswith("Checking 1 of 3") and "The AI can take a minute" in _head(page) and _all(page).inner_text().strip() == "Stop"
    assert "busy" in _item(page, "one").get_attribute("class") and _item(page, "one").locator(".state").inner_text() == "Checking…"
    assert _item(page, "one").locator(".ckmark svg").count() == 1 and page.locator("#view .ckrow button.ghost:disabled").count() == 3
    assert _posts(said) == ["POST one"]                                                  # one at a time
    said.let_go("POST one")
    _held(page, said, "POST database")
    assert _head(page).startswith("Checking 2 of 3") and _item(page, "one").locator(".state").inner_text() == "Works"
    assert "First thing is fine" in _item(page, "one").inner_text() and _button(page, "one").inner_text() == "Again"
    said.let_go("POST database")
    page.locator("#ckhead", has_text="Everything works").wait_for()
    tab.quiet()
    assert _posts(said) == ["POST one", "POST database", "POST three"] and "3 working" in _head(page)
    assert _all(page).inner_text().strip() == "Check everything" and page.locator("#view .ckrow button.ghost:enabled").count() == 3
    # the card that's read out and the rows are the ones they were
    assert page.evaluate("() => window.was.every(x => x.isConnected)") and page.locator("#ckhead").get_attribute("role") == "status"


def test_stop_ends_the_run_after_the_one_under_way(check):
    tab, said = check
    page = tab.page
    said.holding = {"POST one"}
    _all(page).click()
    _held(page, said, "POST one")
    _all(page).click()
    page.locator(".toast", has_text="Stopping after this one").wait_for()
    said.let_go("POST one")
    page.locator("#ckall", has_text="Check everything").wait_for()
    tab.quiet()
    assert _posts(said) == ["POST one"] and _item(page, "database").locator(".state").inner_text() == "Not checked yet"
    # and the next press runs them all again
    _all(page).click()
    page.locator("#ckhead", has_text="3 working").wait_for()
    assert _posts(said) == ["POST one", "POST one", "POST database", "POST three"]


def test_one_row_is_checked_by_itself(check):
    tab, said = check
    page = tab.page
    said.results["three"] = _row("three", "fail", said="It <b>broke", fix="Mend it", link="#/apps")
    assert _button(page, "three").inner_text() == "Check"
    said.holding = {"POST three"}
    _button(page, "three").click()
    _held(page, said, "POST three")
    assert _all(page).inner_text().strip() == "Stop" and _head(page).startswith("Checking 3 of 3")
    assert page.locator("#view .ckrow button.ghost:disabled").count() == 3
    said.let_go("POST three")
    page.locator("#ckhead", has_text="1 thing doesn't work").wait_for()
    row = _item(page, "three")
    assert "fail" in row.get_attribute("class") and "It <b>broke" in row.inner_text() and "What to do: Mend it" in row.inner_text()
    assert row.locator("a.btn").get_attribute("href") == "#/apps" and _posts(said) == ["POST three"] and _all(page).inner_text().strip() == "Check everything"


def test_a_check_that_gets_no_answer_says_so_in_its_row(check):
    tab, said = check
    page = tab.page
    said.lost = {"POST one"}
    _all(page).click()
    page.locator("#ckhead", has_text="1 thing doesn't work").wait_for()
    tab.quiet()
    assert "The check couldn't finish: The NAS didn't answer." in _item(page, "one").inner_text() and _item(page, "one").locator("a.btn").count() == 0
    assert _posts(said) == ["POST one", "POST database", "POST three"]                   # the others are still checked
    assert all("api/selfcheck/one" in w or "ERR_FAILED" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()


def test_leaving_the_page_ends_the_run_after_the_one_under_way(check):
    tab, said = check
    page = tab.page
    said.holding = {"POST one"}
    _all(page).click()
    _held(page, said, "POST one")
    tab.page.evaluate("() => { location.hash = '#/rules'; }")
    page.locator("#view h2", has_text="Rules").wait_for()
    said.let_go("POST one")
    page.wait_for_timeout(500)
    tab.quiet()
    assert _posts(said) == ["POST one"] and page.locator("#view h2").inner_text() == "Rules" and page.locator("#view .ckrow").count() == 0


@pytest.mark.parametrize("how", ["left and back", "drawn again"])
def test_a_page_drawn_while_a_run_is_under_way_goes_on_with_it(check, how):
    tab, said = check
    page = tab.page
    said.holding = {"POST one", "POST database"}
    _all(page).click()
    _held(page, said, "POST one")
    if how == "drawn again":
        page.evaluate("() => window.Nasby.mods.router.render()")
        _held(page, said, "POST one")
        page.wait_for_timeout(500)
    else:
        page.evaluate("() => { location.hash = '#/rules'; }")
        page.locator("#view h2", has_text="Rules").wait_for()
        page.evaluate("() => { location.hash = '#/check'; }")
        page.locator("#view .ckrow").first.wait_for()
    assert said.times("GET selfcheck") == 2 and _head(page).startswith("Checking 1 of 3") and "busy" in _item(page, "one").get_attribute("class")
    assert page.locator("#view .ckrow button.ghost:disabled").count() == 3
    said.let_go("POST one")
    _held(page, said, "POST database")
    # what the check that was under way found is on the new page, and the run goes on there
    assert _item(page, "one").locator(".state").inner_text() == "Works" and _all(page).inner_text().strip() == "Stop"
    said.let_go("POST database")
    page.locator("#ckhead", has_text="3 working").wait_for()
    assert _posts(said) == ["POST one", "POST database", "POST three"]


def test_an_answer_that_comes_after_a_newer_one_doesnt_take_over_the_run(check):
    tab, said = check
    page = tab.page
    tab.go("rules")
    said.holding = {"GET selfcheck"}
    page.evaluate("() => { location.hash = '#/check'; }")
    _held(page, said, "GET selfcheck")
    page.evaluate("() => { location.hash = '#/rules'; }")
    page.locator("#view h2", has_text="Rules").wait_for()
    said.holding = set()
    tab.held.append(said.held["GET selfcheck"])     # so that tab.go doesn't wait for it
    tab.go("check")
    tab.held.clear()
    said.let_go("GET selfcheck")                    # the first visit's answer, last
    page.wait_for_timeout(300)
    tab.quiet()
    _all(page).click()
    page.locator("#ckhead", has_text="3 working").wait_for()
    assert _item(page, "three").locator(".state").inner_text() == "Works"


def test_two_presses_before_the_buttons_are_greyed_run_one_check(check):
    tab, said = check
    page = tab.page
    said.holding = {"POST one"}
    page.evaluate("() => { const all = document.querySelectorAll('#view .ckrow button.ghost'); all[0].click(); all[0].click(); all[1].click(); }")
    _held(page, said, "POST one")
    page.wait_for_timeout(300)
    assert _posts(said) == ["POST one"]
    said.let_go("POST one")
    page.locator("#ckall", has_text="Check everything").wait_for()
    tab.quiet()
    assert _posts(said) == ["POST one"]


def _dialogs(page, *answers):
    asked, answers = [], list(answers)

    def told(d):
        asked.append(d.message)
        (d.accept if answers.pop(0) else d.dismiss)()
    page.on("dialog", told)
    return asked


@contextlib.contextmanager
def _compactable(tab, said):
    """The page with the database's row as one that has room to give back"""
    said.rows["database"] = _row("database", "ok", said="Room to spare", link="act:dbCompact")
    said.results["database"] = said.rows["database"]
    tab.go("rules")
    tab.go("check")
    yield _item(tab.page, "database").locator("button:not(.ghost)")


def test_compact_asks_first_and_its_button_comes_back_when_no_answer_did(check):
    tab, said = check
    page = tab.page
    asked = _dialogs(page, False, True)
    with _compactable(tab, said) as button:
        button.click()
        tab.quiet()
        assert asked == [COMPACT] and _posts(said) == [] and button.inner_text() == "Compact" and button.is_enabled()
        said.holding = {"POST database/compact"}
        button.click()
        _held(page, said, "POST database/compact")
        assert button.inner_text() == "Compacting…" and button.is_disabled()
        said.lost = {"POST database/compact"}
        said.let_go("POST database/compact")
        page.locator(".toast", has_text="The NAS didn't answer").wait_for()
        assert button.inner_text() == "Compact" and button.is_enabled()
    assert said.times("GET database") == 0
    assert all("database/compact" in w or "ERR_FAILED" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()


def test_compact_says_when_its_done_and_checks_the_database_again(check):
    tab, said = check
    page = tab.page
    _dialogs(page, True)
    with _compactable(tab, said) as button:
        page.clock.install()                       # from here on, time goes as it's told to
        said.database = {"running": True, "last": None}
        button.click()
        page.locator(".toast", has_text="Compacting. This page says when it's done.").wait_for()
        assert button.is_disabled()
        with page.expect_response("**/api/database"):
            page.clock.run_for(5100)
        page.wait_for_timeout(50)
        assert said.times("POST database") == 0
        said.database = {"running": False, "last": {"before": 5_300_000_000, "after": 1_200_000_000}}
        said.results["database"] = _row("database", "ok", said="All tidy")
        with page.expect_response("**/api/selfcheck/database"):
            page.clock.run_for(5100)
        page.locator(".toast", has_text="Done: 5.3 GB is now 1.2 GB").wait_for()
        _item(page, "database").get_by_text("All tidy").wait_for()
        assert button.count() == 0 and said.times("POST database") == 1 and said.times("GET database") == 2


def test_compacting_is_not_asked_about_once_the_page_was_left(check):
    tab, said = check
    page = tab.page
    _dialogs(page, True)
    with _compactable(tab, said) as button:
        said.database = {"running": True, "last": None}
        button.click()
        page.locator(".toast", has_text="Compacting.").wait_for()
        tab.go("rules")
        page.wait_for_timeout(6000)
    assert said.times("GET database") <= 1 and said.times("POST database") == 0


def test_another_check_gives_the_compact_button_back(check):
    """As before: once the rows are drawn anew, the button is as the NAS has the row."""
    tab, said = check
    page = tab.page
    _dialogs(page, True)
    with _compactable(tab, said) as button:
        said.database = {"running": True, "last": None}
        button.click()
        page.locator(".toast", has_text="Compacting.").wait_for()
        assert button.is_disabled()
        _button(page, "one").click()
        _item(page, "one").get_by_text("First thing is fine").wait_for()
        assert button.is_enabled() and button.inner_text() == "Compact"
        tab.go("rules")


def _clipboard(page, engine):
    """What's on the clipboard. Only Chromium lets a test allow the page to read it: in the others it's pasted into a box, as
    somebody would"""
    if engine in ("chrome", "chromium"):
        return page.evaluate("() => navigator.clipboard.readText()")
    page.evaluate("() => { const box = document.createElement('textarea'); box.id = 'pasted'; document.body.appendChild(box); box.focus(); }")
    page.keyboard.press("ControlOrMeta+V")
    return page.locator("#pasted").input_value()


def test_the_three_dots_copy_the_report_and_download_diagnostics(nas, check, engine):
    tab, said = check
    page = tab.page
    if engine in ("chrome", "chromium"):          # the others don't know these permissions, and write on a press without them
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=nas.base)
    _button(page, "one").click()
    _item(page, "one").get_by_text("First thing is fine").wait_for()
    page.locator("#view .pdots").click()
    rows = page.locator(".popmenu [role=menuitem]")
    assert rows.all_inner_texts() == ["Download diagnostics", "Copy report"]
    link = rows.nth(0)
    assert link.evaluate("a => [a.tagName, a.getAttribute('href'), a.hasAttribute('download')]") == ["A", "/api/diagnostics", True]
    assert link.get_attribute("title").startswith("One text file to send along with a problem")
    rows.nth(1).click()
    page.locator(".toast", has_text="Copied. It has no passwords or keys in it").wait_for()
    assert page.locator(".popmenu").count() == 0
    text = _clipboard(page, engine).split("\n")
    assert text[0] == "Nasby 0.0.0 system check" and text[2:] == ["Works         First thing: First thing is fine (1.5s)", "Not checked   Database: ", "Not checked   Third thing: "]
