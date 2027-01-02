"""What changed, used as somebody uses it: the boxes and folders that choose what's shown, the dots, and the hold and its way on."""
import json

import pytest

HOLD = "/api/changes/hold"


@pytest.fixture(autouse=True)
def off_hold(nas):
    """Whatever a test does, the trial NAS isn't left on hold"""
    yield
    nas.call("POST", HOLD, {"on": False}, nas.cookies["owner"])


def _answers(tab, **more):
    """The NAS says this about what changed, whatever is asked. Gives what was asked, as it's asked"""
    asked, data = [], {"days": [], "folders": [{"folder": f, "added": 1, "changed": 0, "deleted": 0, "moved": 0} for f in ("Documents/Made up & kept", "(top level)")],
                       "events": [], "total": 2, "alert": None, "hold": None, **more}

    def told(r):
        asked.append(r.request.url.split("/api/changes?")[1])
        r.fulfill(content_type="application/json", body=json.dumps(data))
    tab.page.route(tab.base + "/api/changes?*", told)
    return asked


def _asked(page, *answers):
    """What the page asks from now on. It's answered with these in turn, and the last one goes on"""
    asked = []

    def told(d):
        asked.append(d.message)
        (d.accept if answers[min(len(asked), len(answers)) - 1] else d.dismiss)()
    page.on("dialog", told)
    return asked


def _held(nas):
    return nas.call("GET", "/api/changes?days=1", cookie=nas.cookies["owner"])[0]["hold"]


def _button(page, name):
    return page.locator("#view").get_by_role("button", name=name)


def test_the_boxes_and_folders_choose_what_is_shown(sign_in):
    tab = sign_in("owner")
    page = tab.page
    asked = _answers(tab)
    tab.go("changes")
    period, kind = page.get_by_label("Period"), page.get_by_label("Kind")
    assert (period.input_value(), kind.input_value()) == ("7", "")

    def then(press, address, question):
        press()
        page.wait_for_function("a => location.hash === a", arg=address)
        tab.quiet()
        assert asked[-1] == question
    then(lambda: period.select_option("30"), "#/changes?days=30", "days=30&kind=&folder=")
    then(lambda: kind.select_option("moved"), "#/changes?days=30&kind=moved", "days=30&kind=moved&folder=")
    then(lambda: page.locator("#view a.chrow").first.click(), "#/changes?days=30&kind=moved&folder=Documents%2FMade+up+%26+kept", "days=30&kind=moved&folder=Documents%2FMade%20up%20%26%20kept")
    assert page.locator("#view .chip a").count() == 1 and (period.input_value(), kind.input_value()) == ("30", "moved")
    # the folder that's shown already, pressed once more, is asked for once more
    n = len(asked)
    then(lambda: page.locator("#view a.chrow").first.click(), "#/changes?days=30&kind=moved&folder=Documents%2FMade+up+%26+kept", "days=30&kind=moved&folder=Documents%2FMade%20up%20%26%20kept")
    assert len(asked) == n + 1
    then(lambda: page.locator("#view .chip a").click(), "#/changes?days=30&kind=moved", "days=30&kind=moved&folder=")
    then(lambda: kind.select_option(""), "#/changes?days=30", "days=30&kind=&folder=")
    then(page.go_back, "#/changes?days=30&kind=moved", "days=30&kind=moved&folder=")
    assert (period.input_value(), kind.input_value()) == ("30", "moved")
    # an address with a number of days that the box doesn't have shows its first, as it always did
    tab.peek("changes?days=5")
    assert period.input_value() == "1" and asked[-1] == "days=5&kind=&folder="


def test_a_choice_made_while_another_loads_keeps_it(sign_in):
    tab = sign_in("owner")
    page = tab.page
    _answers(tab)
    tab.go("changes")
    period, kind = page.get_by_label("Period"), page.get_by_label("Kind")
    with tab.hold("/api/changes?*") as held:
        period.select_option("30")
        page.wait_for_function("() => location.hash === '#/changes?days=30'")
        # the folders are links: they lead on from the address as it is, too
        assert page.locator("#view a.chrow").first.get_attribute("href") == "#/changes?days=30&folder=Documents%2FMade+up+%26+kept"
        kind.select_option("added", force=True)
        page.wait_for_function("() => location.hash === '#/changes?days=30&kind=added'")
        page.wait_for_timeout(200)
        questions = [r.request.url.split("/api/changes?")[1] for r in held]
    tab.quiet()
    assert questions == ["days=30&kind=&folder=", "days=30&kind=added&folder="]
    assert (period.input_value(), kind.input_value()) == ("30", "added")


def test_a_choice_after_one_that_didnt_load_keeps_it(sign_in):
    tab = sign_in("owner")
    page = tab.page
    asked = _answers(tab)
    tab.go("changes")
    refuse = lambda r: r.fulfill(status=409, json={"detail": "Made-up refusal"})
    page.route(tab.base + "/api/changes?*", refuse)
    page.get_by_label("Period").select_option("30")
    page.locator("#view > .sqfail").wait_for()
    page.unroute(tab.base + "/api/changes?*", refuse)
    page.get_by_role("button", name="Try again").click()
    page.get_by_label("Kind").select_option("added")
    page.wait_for_function("() => location.hash === '#/changes?days=30&kind=added'")
    tab.quiet()
    assert asked[-1] == "days=30&kind=added&folder=" and tab.wrong and all("409" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()


def test_the_dots_lead_to_moves_and_approvals(sign_in):
    tab = sign_in("owner", "changes")
    page = tab.page
    page.locator("#view .pdots").click()
    menu = page.locator(".popmenu[role=menu]")
    assert menu.get_attribute("aria-label") == "More" and menu.get_by_role("menuitem").all_inner_texts() == ["Moves and approvals"]
    page.keyboard.press("Escape")
    assert page.locator(".popmenu").count() == 0 and page.evaluate("() => document.activeElement.className") == "pdots"
    page.locator("#view .pdots").click()
    menu.get_by_role("menuitem").click()
    page.locator("#view h2", has_text="History").wait_for()
    tab.quiet()


def test_put_on_hold_and_carried_on_again_which_is_asked_first(nas, sign_in):
    tab = sign_in("owner", "changes")
    page = tab.page
    _button(page, "Put on hold").click()
    page.locator("#view .card.note", has_text="on hold").wait_for()
    tab.quiet()
    assert _held(nas)["by"] == "owner" and _button(page, "Put on hold").count() == 0
    asked = _asked(page, False, True)
    _button(page, "These changes were mine: carry on").click()
    tab.quiet()
    assert asked == ["Let the off-site copy and clean-ups carry on? Files changed or deleted here will change there too."] and _held(nas)
    _button(page, "These changes were mine: carry on").click()
    _button(page, "Put on hold").wait_for()
    tab.quiet()
    assert _held(nas) is None and page.locator(".toast").inner_text() == "Carrying on" and page.locator("#view .card.note", has_text="on hold").count() == 0


def test_homes_button_still_carries_on_and_home_is_drawn_again(nas, sign_in):
    nas.call("POST", HOLD, {"on": True}, nas.cookies["owner"])
    tab = sign_in("owner")
    page = tab.page
    row = page.locator("#view .hneed-r.hold")
    row.wait_for()
    _asked(page, True)
    row.get_by_role("button").click()
    row.wait_for(state="detached")
    tab.quiet()
    assert _held(nas) is None and tab.at() == "home"


@pytest.mark.parametrize("press", ["Put on hold", "These changes were mine: carry on"])
def test_an_answer_that_comes_once_the_page_was_left_draws_nothing(nas, sign_in, press):
    if press != "Put on hold":
        nas.call("POST", HOLD, {"on": True}, nas.cookies["owner"])
    tab = sign_in("owner", "changes")
    page = tab.page
    _asked(page, True)
    with tab.hold(HOLD) as held:
        _button(page, press).click()
        page.wait_for_timeout(200)
        assert len(held) == 1
        tab.page.evaluate("() => { location.hash = '#/rules'; }")
        page.locator("#view h2", has_text="Rules").wait_for()
        page.evaluate("() => { window.there = document.querySelector('#view > *'); }")
        before = len(tab.answers)
    tab.quiet()
    # Rules is left as it is, nothing of What changed is asked for, and the NAS was still told
    assert page.evaluate("() => window.there.isConnected") and page.locator("#view h2", has_text="What changed").count() == 0
    assert [r.url for r in tab.answers[before:] if "/api/changes?" in r.url or r.url.endswith("/api/rules")] == []
    assert (_held(nas) is None) == (press != "Put on hold")
