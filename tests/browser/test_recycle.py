"""The Recycle bin, used as somebody uses it. What's in it is made up here: the trial NAS has no recycle folders to measure."""
import contextlib
import json

TOP, OTHER = "/volume1/@home/made-up/#recycle", "/volume1/Films/#recycle"
ASKED = "**/api/analytics/recycle"


def _bin(running=False, bytes_=4096, folders=(TOP, OTHER)):
    return {"bin": {"at": "2026-03-09T12:00:00Z", "root": "/volume1", "truncated": False, "bytes": bytes_, "files": 2, "count": len(folders),
                    "folders": [{"path": p, "bytes": 2048, "files": 1, "largest": [{"path": "a.txt", "bytes": 5, "changed": 0}], "oldest": [], "opens": True} for p in folders]},
            "running": running}


class Measured:
    """What the NAS says about its recycle folders, from now on: `now`, and how often it was asked. `now` None: no answer comes"""

    def __init__(self, page, now):
        self.now, self.asked = now, 0
        page.route(ASKED, self._answer)

    def _answer(self, r):
        self.asked += 1
        if self.now is None:
            r.abort()
        else:
            r.fulfill(content_type="application/json", body=json.dumps(self.now))


def _open(page):
    return page.evaluate("() => [...document.querySelectorAll('#view .bin')].filter(d => d.open).map(d => d.dataset.bin)")


def _later(tab, ms):
    tab.page.clock.run_for(ms)
    tab.quiet(100)


def _recycle(sign_in, now):
    tab = sign_in("owner")
    nas = Measured(tab.page, now)
    tab.page.clock.install()             # before the page sets a timer
    tab.go("recycle")
    return tab, nas


def test_measure_again_says_so_and_shows_the_new_numbers(sign_in):
    tab, nas = _recycle(sign_in, _bin())
    page, sent = tab.page, []

    def scan(r):
        sent.append(r.request.method)
        nas.now = _bin(running=True, bytes_=8192)
        r.fulfill(json={})
    page.route("**/api/analytics/scan", scan)
    page.locator("#view .bin summary").nth(1).click()
    button = page.locator("#view .toolbar .right > button.sm")
    assert button.inner_text().strip() == "Measure again" and button.is_enabled()
    button.click()
    page.locator("#view .toolbar > .muted", has_text="8.0 KB").wait_for()
    assert sent == ["POST"] and page.locator(".toast").inner_text() == "Measuring the NAS in the background. This page updates when it's done."
    assert button.inner_text().strip() == "Measuring…" and button.is_disabled() and _open(page) == [TOP, OTHER]


def test_while_measuring_it_goes_on_asking_after_a_missed_answer_and_a_hidden_tab(sign_in):
    tab, nas = _recycle(sign_in, _bin(running=True))
    page = tab.page
    assert nas.asked == 1
    _later(tab, 14000)
    assert nas.asked == 1
    nas.now = None                                   # no answer: the page stays as it is, with no line about it
    _later(tab, 1500)
    assert nas.asked == 2 and page.locator("#view .bin").count() == 2 and page.locator(".toast, #view .sqfail").count() == 0
    assert all("recycle" in w or "ERR_FAILED" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()
    nas.now = _bin(running=True, bytes_=8192)
    _later(tab, 15500)
    assert nas.asked == 3 and "8.0 KB" in page.locator("#view .toolbar > .muted").inner_text()
    # nobody looks: nothing is asked, and it carries on when somebody does
    page.evaluate("() => { window.away = true; Object.defineProperty(document, 'hidden', { get: () => window.away, configurable: true }); }")
    _later(tab, 40000)
    assert nas.asked == 3
    page.evaluate("() => { window.away = false; }")
    nas.now = _bin(bytes_=16384)
    _later(tab, 4500)
    assert nas.asked == 4 and "16.0 KB" in page.locator("#view .toolbar > .muted").inner_text()
    _later(tab, 60000)                               # done: nothing more is asked
    assert nas.asked == 4


def test_drawn_again_while_measuring_there_is_still_one_timer_and_none_once_left(sign_in):
    tab, nas = _recycle(sign_in, _bin(running=True))
    for _ in range(2):
        tab.page.evaluate("() => window.Nasby.mods.router.render()")
        tab.quiet()
    assert nas.asked == 3
    _later(tab, 15500)
    assert nas.asked == 4
    tab.go("rules")
    _later(tab, 60000)
    assert nas.asked == 4


def test_whats_open_stays_open(sign_in):
    tab, nas = _recycle(sign_in, _bin(running=True))
    page, summaries = tab.page, tab.page.locator("#view .bin summary")
    assert _open(page) == [TOP]
    summaries.nth(0).click()
    summaries.nth(1).click()
    # new numbers, and the folders in another order: each stays as it was left
    nas.now = _bin(running=True, bytes_=8192, folders=(OTHER, TOP))
    _later(tab, 15500)
    assert "8.0 KB" in page.locator("#view .toolbar > .muted").inner_text() and _open(page) == [OTHER]
    # and drawn anew, as old code does after an option was changed
    page.evaluate("() => window.Nasby.mods.router.render()")
    tab.quiet()
    assert _open(page) == [OTHER]
    # also what is opened while the answer is still on its way
    with tab.hold("/api/analytics/recycle") as held:
        page.evaluate("() => { window.Nasby.mods.router.render(); }")
        page.wait_for_timeout(200)
        assert len(held) == 1
        summaries.nth(1).click()
        held.pop().fulfill(json=_bin(folders=(OTHER, TOP)))
    tab.quiet()
    assert _open(page) == [OTHER, TOP]


def test_the_same_folder_listed_twice_is_two_cards(sign_in):
    tab, _ = _recycle(sign_in, _bin(folders=(TOP, TOP)))
    assert tab.page.locator("#view .bin").count() == 2


def test_inside_a_folder_and_back(sign_in):
    tab, _ = _recycle(sign_in, _bin())
    page, asked = tab.page, []
    entry = lambda path: {"name": path.rsplit("/", 1)[-1], "path": path, "bytes": 0, "changed": 0, "opens": True}

    def listing(r):
        from urllib.parse import parse_qs, urlsplit
        path = parse_qs(urlsplit(r.request.url).query).get("path", [""])[0]
        asked.append(path)
        r.fulfill(json={"folder": TOP, "path": path, "folders": [entry(f"{path}/Deeper".lstrip("/"))], "files": [], "more": 0})
    page.route("**/api/recycle/list**", listing)
    page.get_by_role("link", name="Look through all of it").first.click()
    page.locator("#view h2", has_text="Recycle bin").wait_for()
    page.get_by_role("link", name="Deeper").focus()
    page.keyboard.press("Enter")
    page.locator("#view h2", has_text="Deeper").wait_for()
    tab.quiet()
    # the row that had the focus isn't the next folder's row, which stands where it stood
    assert page.evaluate("() => document.activeElement === document.body")
    assert asked == ["", "Deeper"] and page.locator("#view .binp b").inner_text() == "Deeper"
    page.locator("#view .binp a", has_text="Recycle bin").click()
    page.locator("#view .bin").first.wait_for()
    assert _open(page) == [TOP]                      # come back to, it starts as ever


def test_the_three_dots_lead_to_analytics(sign_in):
    tab, _ = _recycle(sign_in, _bin())
    page = tab.page
    page.locator("#view .pdots").focus()
    page.keyboard.press("Enter")
    menu = page.locator(".popmenu[role=menu]")
    assert menu.get_attribute("aria-label") == "More" and menu.get_by_role("menuitem").all_inner_texts() == ["Analytics"]
    assert page.evaluate("() => document.activeElement.getAttribute('href')") == "#/analytics"
    page.keyboard.press("Escape")
    assert page.locator(".popmenu").count() == 0 and page.evaluate("() => document.activeElement.className") == "pdots"
    page.locator("#view .pdots").click()
    with contextlib.suppress(Exception):
        page.get_by_role("menuitem", name="Analytics").click()
    page.wait_for_function("() => location.hash === '#/analytics'")
    tab.quiet()
