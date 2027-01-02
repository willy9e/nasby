"""Analytics in use: its charts say their numbers, it asks by itself while the NAS is measured, and its network card asks for its
ranges and for the speed only while somebody can see it. What it says is in tests/test_analytics_page.py."""
import copy
import functools
import json
import re
import time

import pytest

from .pictures import ANALYTICS, NETWORK, SPEED

HIDE = "() => Object.defineProperty(document, 'hidden', { configurable: true, get: () => true })"
SHOW = "() => { delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); }"


class Made:
    """What the NAS says on Analytics from now on, and how often it was asked. `how` of a kind: "answer", "hold", "away" or a status"""

    def __init__(self, tab):
        self.tab = tab
        self.said = {"page": copy.deepcopy(ANALYTICS), "net": copy.deepcopy(NETWORK), "now": copy.deepcopy(SPEED), "scan": {"ok": True}}
        self.how, self.asked, self.held = dict.fromkeys(self.said, "answer"), {k: [] for k in self.said}, []
        at = re.escape(tab.base) + "/api/analytics"
        for kind, end in (("page", "$"), ("net", r"/network\?range=\w+$"), ("now", "/network/now$"), ("scan", "/scan$")):
            tab.page.route(re.compile(at + end), functools.partial(self.answer, kind))

    def answer(self, kind, route):
        url, how = route.request.url, self.how[kind]
        self.asked[kind].append(url)
        if how == "hold":
            self.held.append(route)
            self.tab.held.append(route)          # so that tab.quiet() doesn't wait for it
        elif how == "away":
            route.abort()
        elif how != "answer":
            route.fulfill(status=how, json={"detail": "Made-up refusal"})
        else:
            body = self.said[kind] | ({"range": url.rsplit("=", 1)[1]} if kind == "net" else {})
            route.fulfill(content_type="application/json", body=json.dumps(body))


def _until(page, what, limit=5):
    end = time.time() + limit
    while not what():
        assert time.time() < end, "waited in vain"
        page.wait_for_timeout(25)


@pytest.fixture
def analytics(sign_in):
    """analytics() gives the owner's page with made-up answers, and what was asked for them. `clock`: time goes as it's told to"""
    def open_(clock=False, prepare=None, **how):
        tab = sign_in("owner", **how)
        if clock:
            tab.page.clock.install()
            tab.start("rules")
        made = Made(tab)
        if prepare:
            prepare(made)
        tab.go("analytics")
        return tab, made
    return open_


def _card(page, title):
    return page.locator("#view .viz", has=page.locator(".viz-head b", has_text=re.compile(f"^{title}$")))


def test_a_chart_says_its_number_under_the_pointer_and_with_the_focus(analytics):
    tab, _ = analytics()
    page, tip = tab.page, tab.page.locator("#vtip")
    page.locator("#view .hbars .hb").first.hover()
    assert tip.is_visible() and tip.inner_text() == "Videos: 1.7 TB in 812 files"
    page.mouse.move(0, 0)
    assert tip.is_hidden()
    page.locator("#view .meter").focus()
    assert tip.is_visible() and tip.inner_text() == "93.0% used"
    page.locator("#view .meter").blur()
    assert tip.is_hidden()
    for where, said in ((".segbar i.free", "Free: 745.1 GB (10.0%)"), (".net-cols .col >> nth=2", "Mar 10, 2026: 0 B"), (".net-where i.n-home", "At home: 74.5 GB")):
        page.locator("#view " + where).hover()
        assert tip.inner_text() == said, where
    # the line: the day nearest to the pointer gets the cross line and the dot
    svg = page.locator("#view svg.line")
    svg.scroll_into_view_if_needed()
    box = svg.bounding_box()
    assert svg.locator(".xh").get_attribute("class").split() == ["xh", "hidden"]
    page.mouse.move(box["x"] + box["width"] - 2, box["y"] + 60)
    assert tip.inner_text() == "3/9/2026: 6.8 TB used" and svg.locator(".xh.hidden, .dot.hidden").count() == 0
    assert svg.locator(".xh").get_attribute("x1") == svg.locator(".xh").get_attribute("x2") == svg.locator(".dot").get_attribute("cx") == "588"
    page.mouse.move(box["x"] + 2, box["y"] + 60)
    assert tip.inner_text().startswith("2/14/2026: ")
    page.mouse.move(0, 0)
    assert tip.is_hidden() and svg.locator(".xh.hidden, .dot.hidden").count() == 2
    # the years stand in the line's card, once they're chosen
    page.locator("#view .vcell", has=page.locator("svg.line")).get_by_role("button", name="Age").click()
    page.locator("#view div.cols:not(.net-cols) .col").first.hover()
    assert tip.inner_text() == "2011: 953.7 MB in 1 files"
    page.locator("#view .hbars .hb").first.focus()
    tab.go("rules")
    assert tip.is_hidden() and page.locator("#vtip").count() == 1


def test_a_table_is_opened_and_shut_by_its_button(analytics):
    tab, _ = analytics()
    card = _card(tab.page, "By file type")
    button = card.get_by_role("button", name="Table")
    assert card.locator(".viz-table").is_hidden()
    button.click()
    assert card.locator(".viz-table").is_visible() and "on" in button.get_attribute("class").split()
    button.click()
    assert card.locator(".viz-table").is_hidden() and "on" not in button.get_attribute("class").split()


def test_a_card_shows_the_chart_thats_chosen_above_it(analytics):
    tab, _ = analytics()
    page = tab.page
    space = page.locator("#view .vcell", has=page.locator(".hbars"))
    chosen = lambda card: card.locator(".seg button.on").inner_text()
    assert [b.inner_text() for b in space.locator(".seg button").all()] == ["Type", "Folder", "Extension", "Camera"] and chosen(space) == "Type"
    space.get_by_role("button", name="Table").click()
    space.get_by_role("button", name="Folder").click()
    folders = _card(page, "Biggest folders")
    assert chosen(space) == "Folder" and _card(page, "By file type").count() == 0 and page.locator("#view .hbars").count() == 1
    assert folders.locator(".hb-l").first.inner_text() == "Videos" and folders.locator(".viz-table").is_hidden()      # a table is its chart's
    space.get_by_role("button", name="Camera").click()
    assert _card(page, "Cameras").locator(".hb-t span").first.inner_text() == "12,000"
    time = page.locator("#view .vcell", has=page.locator("svg.line"))
    assert chosen(time) == "Used"
    time.get_by_role("button", name="Age").click()
    assert _card(page, "By age").locator(".col").count() == 16 and page.locator("#view svg.line").count() == 0
    page.locator("#view .vcell", has=page.locator(".cols:not(.net-cols)")).get_by_role("button", name="Used").click()
    assert _card(page, "Used space over time").locator("svg.line").count() == 1
    # every row is as tall as its two cards
    boxes = [c.bounding_box() for c in page.locator("#view .vgrid > .vcell").all()]
    assert len(boxes) == 6 and all(round(a["height"]) == round(b["height"]) and a["y"] == b["y"] and a["width"] > b["width"] for a, b in zip(boxes[::2], boxes[1::2]))


def test_measure_again_tells_the_nas_and_asks_for_everything_anew(analytics):
    tab, made = analytics()
    page = tab.page
    _card(page, "By file type").get_by_role("button", name="Table").click()
    page.evaluate("() => { window.was = document.querySelector('#view .viz.hero'); }")
    asked = {k: len(v) for k, v in made.asked.items()}
    made.said["page"]["running"] = True
    made.said["net"]["sent"] = 5_000_000_000
    page.get_by_role("button", name="Measure again").click()
    page.locator(".toast", has_text="Measuring the NAS in the background. This page updates when it's done.").wait_for()
    page.locator("#view .hero", has_text="Measuring now…").wait_for()
    page.locator("#view .net-n", has_text="4.7 GB").wait_for()
    assert len(made.asked["scan"]) == 1 and len(made.asked["page"]) == asked["page"] + 1 and len(made.asked["net"]) == asked["net"] + 1
    # the page stayed the one it was
    assert page.evaluate("() => window.was === document.querySelector('#view .viz.hero')") and _card(page, "By file type").locator(".viz-table").is_visible()
    assert page.get_by_role("button", name="Measure again").is_disabled()


def test_while_its_measured_it_asks_every_15_seconds_and_the_page_stays(analytics):
    tab, made = analytics(clock=True, prepare=lambda m: m.said["page"].update(running=True))
    page = tab.page
    table = _card(page, "By file type")
    table.get_by_role("button", name="Table").click()
    page.locator("#view svg.line").hover()                                               # its cross line and dot are out
    tab.quiet()
    page.evaluate("""() => {
      window.was = [...document.querySelectorAll("#view .card")]; window.changes = 0;
      new MutationObserver(r => { window.changes += r.filter(x => !(x.target.nodeType === 1 ? x.target : x.target.parentElement)?.closest("#netnow")).length; })
        .observe(document.querySelector("#view"), { childList: true, subtree: true, characterData: true, attributes: true });
    }""")
    same = "() => { const now = [...document.querySelectorAll('#view .card')]; return now.length === window.was.length && now.every((c, i) => c === window.was[i]); }"

    def later(ms):
        page.clock.run_for(ms)
        page.wait_for_timeout(200)

    later(15100)
    assert len(made.asked["page"]) == 2 and len(made.asked["net"]) == 1                  # the network's numbers have their own way
    assert page.evaluate(same) and page.evaluate("() => window.changes") == 0             # the same answer: nothing is written
    assert table.locator(".viz-table").is_visible() and page.locator("#view .sqwait, .sqpage").count() == 0
    assert page.locator("#view svg.line .xh.hidden").count() == 0 and page.locator("#vtip:not(.hidden)").count() == 1
    made.said["page"]["volume"]["disk"]["used"] = 7_000_000_000_000
    later(15100)
    assert page.locator("#view .hero-n").inner_text() == "6.4 TB" and page.evaluate(same) and table.locator(".viz-table").is_visible()
    # a missed answer: nothing is said, and it's asked again later
    made.how["page"] = "away"
    n = len(made.asked["page"])
    later(15100)
    assert len(made.asked["page"]) == n + 1 and page.locator(".toast, .sqfail").count() == 0 and page.evaluate(same)
    made.how["page"] = "answer"
    later(15100)
    assert len(made.asked["page"]) == n + 2
    assert tab.wrong and all("/api/analytics" in w or "Failed to load resource" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()
    # a tab that's out of sight asks nothing, and carries on when it's shown
    page.evaluate(HIDE)
    n = len(made.asked["page"])
    later(15100)
    later(12000)
    assert len(made.asked["page"]) == n
    page.evaluate(SHOW)
    made.said["page"]["running"] = False
    later(4100)
    assert len(made.asked["page"]) == n + 1
    later(60000)                                                                          # measured: nothing more to follow
    assert len(made.asked["page"]) == n + 1


def test_left_it_asks_no_more(analytics):
    tab, made = analytics(clock=True, prepare=lambda m: m.said["page"].update(running=True))
    _until(tab.page, lambda: made.asked["now"])
    tab.go("rules")
    n = {k: len(v) for k, v in made.asked.items()}
    tab.page.clock.run_for(60000)
    tab.page.wait_for_timeout(300)
    assert {k: len(v) for k, v in made.asked.items()} == n
    # and opened again, it's followed once: nothing of the one before goes on beside it
    tab.go("analytics")
    asked = len(made.asked["page"])
    for _ in range(2):
        tab.page.clock.run_for(15100)
        tab.page.wait_for_timeout(300)
    assert len(made.asked["page"]) == asked + 2


def test_a_range_is_asked_for_and_the_choice_says_which_is_shown(analytics):
    tab, made = analytics()
    page, card = tab.page, tab.page.locator("#netcard")
    chosen = lambda: card.locator(".seg button.on").inner_text()
    card.get_by_role("button", name="Table").click()
    card.get_by_role("button", name="Year").click()
    card.locator("th", has_text="Month").wait_for()
    assert made.asked["net"][-1].endswith("range=year") and chosen() == "Year" and card.get_by_role("button", name="Year").get_attribute("aria-pressed") == "true"
    assert page.evaluate("() => document.activeElement.textContent") == "Year" and card.locator(".viz-table").is_visible()
    # one that can't be had: said, and the choice goes back to the range of the numbers that are there
    made.how["net"] = 500
    card.get_by_role("button", name="Month").click()
    page.locator(".toast", has_text="Made-up refusal").wait_for()
    assert chosen() == "Year" and card.locator(".net-cols").count() == 1
    # one that comes after a later one was asked for is dropped
    made.how["net"] = "hold"
    card.get_by_role("button", name="Day").click()
    _until(page, lambda: made.held)
    assert chosen() == "Day"                                                             # marked at once
    made.how["net"] = "answer"
    card.get_by_role("button", name="Week").click()
    card.locator("th", has_text="Day").wait_for()
    made.held[0].fulfill(content_type="application/json", body=json.dumps(NETWORK | {"range": "day", "sent": 1}))
    tab.quiet()
    assert chosen() == "Week" and card.locator("th").first.inner_text() == "Day" and card.locator(".net-n").first.inner_text() == "84.8 GB"
    # an account that may no longer have them: the numbers go, and the card says why
    made.how["net"] = 403
    card.get_by_role("button", name="Month").click()
    card.locator(".small.muted", has_text="Made-up refusal").wait_for()
    assert card.locator(".net-n, .seg, table").count() == 0
    assert tab.wrong and all(re.search(r"500|403|Failed to load resource", w) for w in tab.wrong), tab.wrong
    tab.wrong.clear()


def test_a_nas_that_never_answers_about_the_network_is_said_to_be_that(analytics):
    tab, made = analytics(clock=True, prepare=lambda m: m.how.update(net="hold"))
    page, card = tab.page, tab.page.locator("#netcard")
    assert card.inner_text().split() == ["Network", "Loading…"] and page.locator("#view .hero").count() == 1       # it holds nothing else up
    page.clock.run_for(20100)
    card.locator(".small.muted", has_text="The NAS didn't answer. Check the connection and try again.").wait_for()


def test_opened_again_the_card_has_what_it_had_at_once(analytics):
    tab, made = analytics()
    tab.go("rules")
    made.how["net"] = "hold"
    tab.page.evaluate("() => { location.hash = '#/analytics'; }")
    tab.page.locator("#netcard .net-n", has_text="84.8 GB").wait_for()
    _until(tab.page, lambda: made.held)
    made.held[0].fulfill(content_type="application/json", body=json.dumps(NETWORK | {"sent": 2048}))
    tab.page.locator("#netcard .net-n", has_text="2.0 KB").wait_for()
    tab.quiet()


def test_the_speed_is_asked_only_while_the_card_can_be_seen(analytics):
    tab, made = analytics(clock=True, viewport={"width": 390, "height": 844}, has_touch=True)
    page, line = tab.page, tab.page.locator("#netnow")
    line.wait_for(state="attached")
    assert made.asked["now"] == [] and line.inner_text() == "—"                            # the card is further down

    def later(ms):
        page.clock.run_for(ms)
        page.wait_for_timeout(200)

    line.scroll_into_view_if_needed()
    _until(page, lambda: made.asked["now"])
    line.locator(".net-rate").first.wait_for()
    assert " ".join(line.inner_text().split()).endswith("· Videos and music")
    assert [x.inner_text() for x in line.locator(".net-rate b").all()] == ["11.7 KB/s", "2.4 MB/s"]
    assert line.locator(".net-rate").evaluate_all("r => r.map(x => x.title)") == ["down", "up"]
    made.said["now"] = {"sent_per_s": 0, "received_per_s": 0, "reasons": []}
    later(5100)
    assert len(made.asked["now"]) == 2 and line.inner_text() == "Quiet"
    made.how["now"] = "away"
    later(5100)
    assert len(made.asked["now"]) == 3 and line.inner_text() == "—" and page.locator(".toast").count() == 0
    made.how["now"] = "answer"
    later(5100)
    assert len(made.asked["now"]) == 4 and line.inner_text() == "Quiet"
    assert tab.wrong and all("/network/now" in w or "Failed to load resource" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()
    page.evaluate(HIDE)
    page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
    later(20000)
    assert len(made.asked["now"]) == 4
    page.evaluate(SHOW)
    _until(page, lambda: len(made.asked["now"]) == 5)
    page.evaluate("() => scrollTo(0, 0)")
    page.wait_for_timeout(200)
    later(30000)
    assert len(made.asked["now"]) == 5


def test_a_network_card_thats_hidden_asks_nothing(analytics, nas):
    hide = lambda parts: nas.call("PUT", "/api/prefs", {"analytics.hidden": parts}, nas.cookies["owner"])
    hide(["network", "hero"])
    try:
        tab, made = analytics()
        assert tab.page.locator("#netcard, #view .hero").count() == 0 and tab.page.locator("#view .stats").count() == 1
        assert made.asked["net"] == made.asked["now"] == [] and len(made.asked["page"]) == 1
    finally:
        hide([])


def test_one_of_the_largest_files_opens(sign_in):
    """The trial NAS's own numbers: a row of Largest files opens that file beside the page, as it did."""
    tab = sign_in("owner", "analytics")
    row = tab.page.locator("#view .lf-r").first
    name = row.locator(".ellip").get_attribute("title").rsplit("/", 1)[-1]
    row.click()
    tab.page.locator("#pv.open", has_text=name).wait_for()
    tab.quiet()
    assert tab.at() == "analytics"


def test_the_top_line_has_its_title_and_no_empty_note(analytics):
    tab, _ = analytics()
    assert tab.page.locator("#view .toolbar h2").first.inner_text() == "Analytics"
    assert tab.page.locator("#view .toolbar h2 + span.muted").count() == 0
