"""Home, used as somebody uses it: what leads it, its presses, the answers that come late and what an account without the rights is
not asked for. How each card is drawn from its answers is in tests/test_home_page.py."""
import json
import re

import pytest

from . import pictures as P

HOLD = "/api/changes/hold"
GROUPS = "/api/suggestions/groups?by=to"
NEW = "/api/search?sort=newest&limit=12"
LOCKED = [{"id": 900_000 + n, "name": f"Made-up statement {n}.pdf", "path": f"Documents/Made-up statement {n}.pdf"} for n in (1, 2)]
TITLE = "#pv.open .pvtitle"


@pytest.fixture(autouse=True)
def off_hold(nas):
    """Whatever a test does, the trial NAS isn't left on hold"""
    yield
    nas.call("POST", HOLD, {"on": False}, nas.cookies["owner"])


def _locked(tab):
    """Two PDFs wait for a password, until the NAS is told to skip them. Gives what it was told, as it's told"""
    told, files = [], list(LOCKED)

    def skip(r):
        told.append(r.request.method)
        files.clear()
        r.fulfill(content_type="application/json", body=json.dumps({"skipped": 2}))
    tab.page.route(tab.base + "/api/locked-pdfs", lambda r: r.fulfill(content_type="application/json", body=json.dumps({"files": files})))
    tab.page.route(tab.base + "/api/locked-pdfs/skip", skip)
    return told


def _again(tab):
    tab.page.evaluate("() => window.Nasby.mods.router.render()")
    tab.quiet()


def _option(page, name, value):
    page.evaluate("([name, value]) => { const s = window.Nasby.mods.state; s.setOptions({ ...s.S.cfg.ui, [name]: value }, s.S.cfg.ui_locked); }", [name, value])


def _asked(tab, part):
    return [r.url for r in tab.answers if part in r.url]


def _needs(page):
    return page.locator("#view .hneed summary").all_inner_texts()


def test_review_leads_home_until_its_moved_down_or_hidden(sign_in):
    tab = sign_in("owner")
    page = tab.page
    card = page.locator("#view .hgrid .hcard h3", has_text="Review")
    assert [re.sub(r"\s+", " ", x).strip() for x in _needs(page)] == ["1 file is waiting for your yes Review it"] and card.count() == 0
    _option(page, "home.cards", ["due", "review"])
    _again(tab)
    assert page.locator("#view .hneed").count() == 0 and card.count() == 1
    assert page.locator("#view .hgrid .hcard h3").all_inner_texts()[:2] == ["Coming up", "Review"]
    _option(page, "home.hidden", ["review"])
    tab.answers.clear()
    _again(tab)
    assert page.locator("#view .hneed").count() == 0 and card.count() == 0 and _asked(tab, "/api/suggestions/") == [] and _asked(tab, "/api/deadlines")
    tab.quiet()


@pytest.mark.parametrize("by", ["row", "card"])
def test_a_group_pressed_on_home_opens_review_on_it(sign_in, by):
    tab = sign_in("owner")
    page = tab.page
    page.evaluate("() => { const s = window.Nasby.mods.state.S; s.rv = { ...s.rv, by: 'category', tab: 'history' }; }")
    if by == "card":
        _option(page, "home.cards", ["due", "review"])
        _again(tab)
    else:
        page.locator("#view .hneed summary .grow").click()
    page.locator("#view a[href='#/review']", has_text="Documents/Health").click()
    tab.quiet()
    assert tab.at() == "review"
    assert page.evaluate("() => { const { by, key, tab } = window.Nasby.mods.state.S.rv; return [by, key, tab]; }") == ["to", "Documents/Health", "queue"]


def test_skipping_the_pdfs_draws_home_again_with_its_rows_closed(sign_in):
    tab = sign_in("owner")
    page = tab.page
    told = _locked(tab)
    _again(tab)
    assert len(_needs(page)) == 2
    page.locator("#view .hneed summary .grow").first.click()
    assert page.locator("#view .hneed-r[open]").count() == 1
    page.get_by_role("button", name="Skip all").click()
    page.locator(".toast", has_text="Skipped 2: they stay filed by name").wait_for()
    page.get_by_role("button", name="Skip all").wait_for(state="detached")
    tab.quiet()
    assert told == ["POST"] and len(_needs(page)) == 1 and page.locator("#view .hneed-r[open]").count() == 0 and tab.at() == "home"


def test_carry_on_is_asked_first(nas, sign_in):
    """One press would otherwise let files that somebody else changed or deleted through to the off-site copy."""
    nas.call("POST", HOLD, {"on": True}, nas.cookies["owner"])
    tab = sign_in("owner")
    page = tab.page
    asked, sent, answer = [], [], [False]
    page.on("dialog", lambda d: (asked.append(d.message), d.accept() if answer[0] else d.dismiss()))
    page.on("request", lambda r: sent.append([r.method, r.post_data_json]) if r.url == tab.base + HOLD else None)
    button = page.get_by_role("button", name="These changes were mine: carry on")
    button.click()
    tab.quiet()
    assert asked == ["Let the off-site copy and clean-ups carry on? Files changed or deleted here will change there too."]
    assert sent == [] and button.count() == 1
    answer[0] = True
    button.click()
    button.wait_for(state="detached")
    tab.quiet()
    assert len(asked) == 2 and sent == [["POST", {"on": False}]]


def test_a_photo_marked_as_sensitive_is_covered_on_home_at_once(sign_in):
    tab = sign_in("owner", "rules")
    page = tab.page
    photo = {**P.PHOTO, "live_id": None, "sensitive": False}
    page.route(tab.base + NEW, lambda r: r.fulfill(json={**P.BROWSE, "results": [photo], "total": 1}))
    page.route(re.compile(r"/api/(thumb|file)/900002"), lambda r: r.fulfill(content_type="image/png", body=P.THUMBS["/api/thumb/900002"]))
    page.route(re.compile(r"/api/items/900002(/\w+)?$"), lambda r: r.fulfill(json=photo if r.request.url.endswith("900002") else [] if r.request.method == "GET" else {}))
    tab.go("home")
    picture, covered = page.locator("#view .hfile .tn img"), page.locator("#view .hfile .tn .sens")
    picture.wait_for()
    _option(page, "photos.sensitive", "blur")
    page.evaluate("() => window.Nasby.mods.preview.openPreview(900002)")
    page.locator(TITLE).wait_for()
    assert covered.count() == 0
    for name, count in (("Mark as sensitive", 1), ("Not sensitive", 0)):
        page.locator("#pv .pvmore summary").click()
        page.locator("#pv").get_by_role("menuitem", name=name).click()
        covered.nth(0).wait_for(state="attached" if count else "detached", timeout=3000)
        assert covered.count() == count and picture.count() == 1
        tab.quiet()


@pytest.mark.parametrize("press", ["Skip all", "These changes were mine: carry on"])
def test_an_answer_that_comes_once_home_was_left_draws_nothing(nas, sign_in, press):
    nas.call("POST", HOLD, {"on": True}, nas.cookies["owner"])
    tab = sign_in("owner")
    page = tab.page
    told = _locked(tab)
    _again(tab)
    page.on("dialog", lambda d: d.accept())
    asks = []
    page.on("request", lambda r: asks.append(r.url) if "/api/deadlines" in r.url else None)
    waiting = "/api/locked-pdfs/skip" if press == "Skip all" else HOLD
    held = []
    page.route(tab.base + waiting, held.append)                  # over _locked's, for the PDFs
    page.get_by_role("button", name=press).click()
    page.wait_for_timeout(200)
    assert len(held) == 1
    page.evaluate("() => { location.hash = '#/rules'; }")
    page.locator("#view h2", has_text="Rules").wait_for()
    page.evaluate("() => { window.there = document.querySelector('#view > *'); }")
    asks.clear()
    if press == "Skip all":
        held.pop().fulfill(content_type="application/json", body='{"skipped": 2}')
    else:
        held.pop().continue_()
    page.locator(".toast", has_text="Skipped 2" if press == "Skip all" else "Carrying on").wait_for()
    page.wait_for_timeout(400)
    assert asks == [] and page.evaluate("() => window.there.isConnected") and page.locator("#view .home").count() == 0
    assert told == []


def test_home_left_while_it_loads_isnt_drawn_over_the_next_page(sign_in):
    tab = sign_in("owner", "rules")
    page = tab.page
    with tab.hold("/api/deadlines?days=60&past=0") as held:
        page.evaluate("() => { location.hash = '#/home'; }")
        page.wait_for_timeout(300)
        assert len(held) == 1
        page.evaluate("() => { location.hash = '#/rules'; }")
        page.wait_for_timeout(300)
    tab.quiet()
    # neither its cards, nor the greeting and the menu's mark that go with it
    assert page.locator("#view h2", has_text="Rules").count() == 1 and page.locator("#view .home").count() == 0
    assert page.locator(".top.greets").count() == 0 and page.locator('#nav a.active[href="#/home"]').count() == 0


def test_the_bars_of_space_come_once_home_is_there(sign_in):
    tab = sign_in("owner", "rules")
    page = tab.page
    bars = page.locator("#hspace .segbar")
    with tab.hold("/api/stats") as held:
        page.evaluate("() => { location.hash = '#/home'; }")
        page.locator("#view .hfoot").wait_for()
        page.wait_for_timeout(200)
        assert len(held) == 1 and bars.count() == 0
    bars.wait_for()
    assert bars.get_attribute("aria-label").startswith("Space by kind of file: ")
    assert page.locator("#hspace .seglegend > span").count() == bars.locator("i").count() >= 1
    assert re.search(r": .+, [\d.]+% of your files$", bars.locator("i").first.get_attribute("title"))
    tab.quiet()


def test_nothing_is_asked_for_the_owners_card_by_an_account_without_it(sign_in):
    tab = sign_in("editor")
    titles = tab.page.locator("#view h3").all_inner_texts()
    assert "Coming up" in titles and "Storage & backups" not in titles
    assert tab.page.locator("#hspace").count() == 0 and _asked(tab, "/api/drives") == _asked(tab, "/api/integrity") == []         # (/api/stats: the menu asks it)
    assert _asked(tab, "/api/deadlines")


def test_a_card_that_wasnt_answered_says_why(sign_in):
    tab = sign_in("owner")
    page = tab.page
    page.route(tab.base + "/api/deadlines?days=60&past=0", lambda r: r.fulfill(status=500, json={"detail": "Made-up <reason>"}))
    _again(tab)
    card = page.locator("#view .hcard", has=page.locator("h3", has_text="Coming up"))
    assert card.locator(".hempty").inner_text() == "Made-up <reason>"
    assert tab.wrong and all("500" in x for x in tab.wrong), tab.wrong
    tab.wrong.clear()


def test_a_file_on_home_opens_its_details_and_has_its_menu(sign_in, nas):
    tab = sign_in("owner")
    page = tab.page
    newest = next(x for x in nas.call("GET", NEW, cookie=nas.cookies["owner"])[0]["results"] if x["kind"] != "image")        # a picture opens large
    tile = page.locator("#view .hfile", has=page.locator(f'[data-id="{newest["id"]}"]')).first
    tile.get_by_role("button", name=f"More for {newest['name']}").click()
    page.locator(".popmenu").get_by_role("menuitem", name="Download").wait_for()
    page.keyboard.press("Escape")
    tile.locator("a").click()
    page.locator(TITLE, has_text=newest["title"] or newest["name"]).wait_for()
    page.keyboard.press("Escape")
    row = page.locator("#view .hlist a[data-act='open']").first
    title = row.locator(".grow").inner_text()
    row.click()
    page.locator(TITLE, has_text=title).wait_for()
    tab.quiet()
    assert tab.at() == "home"


def test_homes_buttons_do_nothing_once_the_window_is_put_away(nas, sign_in):
    """Somebody signed out in another tab (tests/browser/test_moved_pages.py does this for the pages that always have a button)."""
    nas.call("POST", HOLD, {"on": True}, nas.cookies["owner"])
    tab = sign_in("owner")
    page = tab.page
    told = _locked(tab)
    _again(tab)
    assert page.locator("#view button:not([data-act])").count() == 2
    asked = []
    page.on("dialog", lambda d: (asked.append(d.message), d.accept()))
    page.evaluate("""() => { window.was = document.querySelector("#view"); window.dispatchEvent(new StorageEvent("storage", { key: "nasby-signed-out" })); }""")
    page.evaluate("() => window.was.querySelectorAll('button:not([data-act])').forEach(b => b.click())")
    page.wait_for_timeout(200)
    assert told == [] and asked == [] and page.evaluate("() => document.body.childNodes.length") == 0


def test_on_a_phone_the_search_takes_homes_top_line_while_something_is_typed(sign_in):
    tab = sign_in("owner", viewport={"width": 390, "height": 844}, has_touch=True)
    page = tab.page
    hello, box = page.locator(".top .hello"), page.locator("#q")
    assert hello.is_visible() and hello.inner_text().startswith("Good ")
    page.locator("#qform").click()
    box.fill("insurance")
    assert not hello.is_visible() and box.bounding_box()["width"] > 200
    box.press("Enter")
    page.locator("#results").wait_for()
    tab.quiet()
    assert tab.at().startswith("search") and not hello.is_visible()
