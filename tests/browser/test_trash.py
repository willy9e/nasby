"""The Trash, used as somebody uses it: files go in, and come back, or go for good."""
import itertools
import os
import re

import pytest

COUNT = itertools.count(1)


@pytest.fixture
def thrown(nas):
    """thrown(3) puts three made-up files into the Trash, and gives their names"""
    def throw(n):
        names = [f"Thrown {next(COUNT):03}.txt" for _ in range(n)]
        ids = nas.add({f"Documents/Thrown/{x}": f"Made-up file {x}".encode() for x in names})
        assert nas.call("POST", "/api/fs/trash", {"item_ids": ids}, nas.cookies["owner"])[0]["trashed"] == n
        return names
    return throw


def _there(nas, names):
    """Of these, the ones that are back in their folder"""
    return [x for x in names if os.path.exists(os.path.join(nas.work, "nas", "Documents", "Thrown", x))]


def _listed(nas):
    return [os.path.basename(e["from"]) for e in nas.call("GET", "/api/trash", cookie=nas.cookies["owner"])[0]["items"]]


def _row(page, name):
    return page.locator("#view .it", has=page.get_by_text(name, exact=True))


def _asked(page, *answers):
    """What the page asks from now on. It's answered with these in turn, and the last one goes on"""
    asked = []

    def told(d):
        asked.append(d.message)
        (d.accept if answers[min(len(asked), len(answers)) - 1] else d.dismiss)()
    page.on("dialog", told)
    return asked


def _menu(page):
    page.locator("#view .pdots").click()
    return page.locator(".popmenu")


def test_whats_ticked_is_put_back_and_nothing_else(nas, sign_in, thrown):
    names = thrown(4)
    tab = sign_in("owner", "trash")
    page, button = tab.page, tab.page.locator("#view .toolbar .right > button.sm")
    assert button.inner_text().strip() == "Put back" and button.is_disabled()
    for x in names[:3]:
        _row(page, x).locator("input").check()
    _row(page, names[2]).locator("input").uncheck()
    assert button.inner_text().strip() == "Put back 2" and button.is_enabled()
    button.click()
    _row(page, names[0]).wait_for(state="detached")
    tab.quiet()
    assert _there(nas, names) == names[:2] and page.locator(".toast").inner_text() == "Put back 2"
    # the others are still there, the page is where it was, and nothing is ticked any more
    assert [_row(page, x).count() for x in names] == [0, 0, 1, 1] and page.locator("#view input:checked").count() == 0
    assert button.inner_text().strip() == "Put back" and button.is_disabled()


def test_a_row_puts_back_its_own_file(nas, sign_in, thrown):
    """Also when the list was another one a moment ago: a row's place in it says nothing."""
    names = thrown(3)
    tab = sign_in("owner", "trash")
    for x in (names[1], names[0]):
        _row(tab.page, x).get_by_role("button", name="Put back").click()
        _row(tab.page, x).wait_for(state="detached")
        assert tab.page.locator(".toast", has_text=f"Put back in Documents/Thrown/{x}").count() == 1
    tab.quiet()
    assert _there(nas, names) == names[:2] and names[2] in _listed(nas)


def test_deleting_for_good_asks_first_and_takes_only_whats_ticked(nas, sign_in, thrown):
    names = thrown(3)
    tab = sign_in("owner", "trash")
    page = tab.page
    menu = _menu(page)
    assert menu.get_by_role("menuitem").all_inner_texts() == ["Delete for good", "Empty Trash", "Options"] and menu.get_by_role("menuitem").first.is_disabled()
    page.keyboard.press("Escape")
    for x in names[:2]:
        _row(page, x).locator("input").check()
    asked = _asked(page, False, True)
    _menu(page).get_by_role("menuitem", name="Delete 2 for good").click()
    tab.quiet()
    assert asked == ["Delete 2 items for good? This can't be undone."] and set(names) <= set(_listed(nas))
    # a no leaves the ticks as they were
    assert page.locator("#view input:checked").count() == 2 and page.locator(".popmenu").count() == 0
    _menu(page).get_by_role("menuitem", name="Delete 2 for good").click()
    _row(page, names[0]).wait_for(state="detached")
    tab.quiet()
    assert set(names) & set(_listed(nas)) == {names[2]} and _there(nas, names) == []
    assert page.locator(".toast").inner_text().startswith("Deleted 2 (")


def test_what_couldnt_go_is_said_and_the_list_is_read_anew(nas, sign_in, thrown):
    """Half done is said as half done, by the name that a person knows the Trash by."""
    names = thrown(2)
    tab = sign_in("owner", "trash")
    page = tab.page
    page.route(nas.base + "/api/trash/delete", lambda r: r.fulfill(json={"deleted": 1, "bytes": 2048, "errors": [f"_to_delete/{names[1]}: made up"]}))
    for x in names:
        _row(page, x).locator("input").check()
    _asked(page, True)
    with page.expect_response("**/api/trash"):
        _menu(page).get_by_role("menuitem", name="Delete 2 for good").click()
    assert page.locator(".toast").inner_text() == f"Deleted 1 (2.0 KB); 1 couldn't be deleted: Trash/{names[1]}: made up"
    # and after a refusal too: of a folder, what could go has gone
    page.route(nas.base + "/api/trash/delete", lambda r: r.fulfill(status=409, json={"detail": "Made-up refusal"}))
    _row(page, names[0]).locator("input").check()
    with page.expect_response("**/api/trash"):
        _menu(page).get_by_role("menuitem", name="Delete 1 for good").click()
    page.locator(".toast", has_text="Made-up refusal").wait_for()
    tab.quiet()
    assert [w for w in tab.wrong if "409" not in w] == []
    tab.wrong.clear()


def test_the_three_dots_go_by_the_keyboard(nas, sign_in, thrown):
    thrown(1)
    tab = sign_in("owner", "trash")
    page, has = tab.page, "() => document.activeElement.innerText || document.activeElement.title"
    page.locator("#view .pdots").focus()
    page.keyboard.press("Enter")
    assert page.evaluate(has) == "Empty Trash"                                  # the first that can be pressed
    assert page.locator(".popmenu[role=menu]").get_attribute("aria-label") == "More"
    page.keyboard.press("ArrowDown")
    assert page.evaluate(has) == "Options"
    page.keyboard.press("ArrowDown")
    assert page.evaluate(has) == "Empty Trash"
    page.keyboard.press("Escape")
    assert page.locator(".popmenu").count() == 0 and page.evaluate("() => document.activeElement.className") == "pdots"
    # a press beside it closes it as well, and another page does
    _menu(page)
    page.wait_for_timeout(50)
    page.locator("#view h2").click()
    assert page.locator(".popmenu").count() == 0
    _menu(page)
    tab.go("rules")
    assert page.locator(".popmenu").count() == 0


def test_an_option_thats_changed_counts_at_once_and_the_dots_have_the_focus_back(nas, sign_in, thrown):
    """The page is drawn again behind its options with every change that's made in them: its dots are others by the time the box closes."""
    thrown(1)
    tab = sign_in("owner", "trash")
    page = tab.page
    page.evaluate("() => { window.dots = document.querySelector('#view .pdots'); }")
    try:
        _menu(page).get_by_role("menuitem", name="Options").click()
        box = page.locator(".optpop")
        assert box.locator("b").first.inner_text() == "History & Trash options"
        with page.expect_response("**/api/trash"):
            box.locator('[data-pref="trash.confirm"]').select_option(label="Just do it")
        tab.quiet()
        assert page.evaluate("() => window.dots.isConnected") is False and page.locator("#view .pdots").count() == 1
        box.get_by_role("button", name="Close").click()
        assert page.evaluate("() => document.activeElement === document.querySelector('#view .pdots')")
    finally:
        nas.call("PUT", "/api/prefs", {"trash.confirm": True}, nas.cookies["owner"])


def test_emptying_it_asks_with_how_much_there_is(nas, sign_in, thrown):
    names = thrown(2)
    tab = sign_in("owner", "trash")
    page, n = tab.page, len(_listed(nas))
    asked = _asked(page, True)
    _menu(page).get_by_role("menuitem", name="Empty Trash").click()
    page.locator("#view .empty.es").wait_for()
    tab.quiet()
    assert asked == [f"Empty the Trash? Everything in it ({n} items) is deleted for good. This can't be undone."]
    assert _listed(nas) == [] and _there(nas, names) == []
    assert re.match(r"Emptied: .* freed$", page.locator(".toast").inner_text())
    assert page.locator("#view .empty.es h3").inner_text() == "The Trash is empty" and page.locator("#view .toolbar button.sm").count() == 0
    assert _menu(page).get_by_role("menuitem").all_inner_texts() == ["Options"]


def test_only_who_runs_nasby_can_delete_for_good(nas, sign_in, thrown):
    """An Editor puts things back. When the rights change while the page is open, it's drawn by the new ones (state.ts tells it)."""
    names = thrown(1)
    tab = sign_in("editor", "trash")
    assert _row(tab.page, names[0]).count() == 1 and "Settings → Drives & folders" not in tab.page.locator("#view").inner_text()
    assert _menu(tab.page).get_by_role("menuitem").all_inner_texts() == ["Options"]
    tab.page.keyboard.press("Escape")
    tab = sign_in("owner", "trash")
    assert "Settings → Drives & folders" in tab.page.locator("#view").inner_text()
    tab.page.evaluate("() => { const s = window.Nasby.mods.state; s.setMe({ ...s.S.cfg.me, owner: false, admin: false }); }")
    assert "Settings → Drives & folders" not in tab.page.locator("#view").inner_text()
    assert _menu(tab.page).get_by_role("menuitem").all_inner_texts() == ["Options"]


def test_the_same_path_listed_twice_is_two_rows(sign_in):
    tab = sign_in("owner")
    one = {"path": "_to_delete/made-up/Twice.txt", "from": "Documents/Twice.txt", "folder": False, "bytes": 5, "at": "2026-03-09T12:00:00Z"}
    tab.page.route(tab.base + "/api/trash", lambda r: r.fulfill(json={"items": [one, one], "bytes": 10, "days": 30, "total": 2, "more": 0}))
    tab.go("trash")
    assert _row(tab.page, "Twice.txt").count() == 2


def test_a_closed_menu_follows_nothing_any_more(nas, sign_in, thrown):
    """Its rows come from the page, which changes them as files are ticked."""
    names = thrown(1)
    tab = sign_in("owner", "trash")
    page = tab.page
    _menu(page)
    page.evaluate("() => { window.menu = document.querySelector('.popmenu'); }")
    assert page.evaluate("() => window.menu.querySelectorAll('[role=menuitem]').length") == 3
    page.keyboard.press("Escape")
    _row(page, names[0]).locator("input").check()
    # its component has ended and taken its rows along: one that still ran would have them here, renamed for the tick
    assert page.evaluate("() => [window.menu.isConnected, window.menu.querySelectorAll('[role=menuitem]').length]") == [False, 0]


def test_a_menu_ends_with_the_page_it_came_from(nas, sign_in, thrown):
    """Opened while the same page is being drawn again: it's the old page's menu, and goes when that does."""
    thrown(1)
    tab = sign_in("owner", "trash")
    page = tab.page
    with tab.hold("/api/trash") as held:
        page.evaluate("() => { window.Nasby.mods.router.render(); }")
        page.wait_for_timeout(200)
        assert len(held) == 1
        _menu(page)
        assert page.locator(".popmenu").count() == 1
    tab.quiet()
    assert page.locator(".popmenu").count() == 0


def test_it_ends_when_somebody_signed_out_in_another_tab(nas, sign_in, thrown):
    """The window is emptied then, and the page with it: it follows nothing any more (signed-out.ts)."""
    thrown(1)
    tab = sign_in("owner", "trash")
    was = tab.page.evaluate("""() => {
      window.was = document.querySelector("#view"); const s = window.Nasby.mods.state;
      window.dispatchEvent(new StorageEvent("storage", { key: "nasby-signed-out" }));
      s.setMe({ ...s.S.cfg.me, owner: false, admin: false });
      return new Promise(done => setTimeout(() => done(window.was.textContent), 50));
    }""")
    assert "Settings → Drives & folders" in was, "it was still drawn by the rights of whoever is signed in"
