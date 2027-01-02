"""Renaming many files at once, in the box that lies over the page (app/web/src/ui/RenameBox.svelte), and what every box made of
ui/Dialog.svelte does with the focus, the keyboard and being closed."""
import itertools

import pytest

COUNT = itertools.count(1)
PATTERN = "#rnpat"


@pytest.fixture
def opened(nas, sign_in):
    """opened(3): a folder with that many files, all ticked, and the box open over it"""
    def make(n=3, wait=True):
        path = f"Documents/Renamed/Folder {next(COUNT):02}"
        ids = nas.add({f"{path}/Plain {i}.txt": f"Made-up {path} {i}".encode() for i in range(n)})
        tab = sign_in("owner", f"browse/{path}")
        tab.page.evaluate("() => localStorage.removeItem('nasby.renamePattern')")
        _open(tab.page, wait)
        return tab, path, ids
    return make


def _open(page, wait=True):
    page.locator("#view .pdots").click()
    page.locator(".popmenu").get_by_text("Select", exact=True).click()
    page.locator(".bulkbar summary").click()
    page.get_by_role("button", name="All on page").click()
    page.locator(".bulkbar summary").click()
    page.locator(".bulkbar").get_by_role("button", name="Rename…").click()
    if wait:
        page.locator("#rnprev table").wait_for()


def _focus(page):
    return page.evaluate("() => document.activeElement.id || document.activeElement.innerText || document.activeElement.className")


def _names(nas, path):
    return sorted(f["name"] for f in nas.call("GET", f"/api/browse?path={path.replace('/', '%2F').replace(' ', '%20')}", cookie=nas.cookies["owner"])[0]["files"])


def test_the_box_has_a_name_and_keeps_the_keyboard(opened):
    tab, _, _ = opened()
    page, box = tab.page, tab.page.get_by_role("dialog")
    assert box.get_attribute("aria-label") == "Rename 3 files" == box.locator("h3").inner_text() and box.get_attribute("aria-modal") == "true"
    assert _focus(page) == "rnpat" and page.evaluate("() => document.getSelection().toString()") == "{date} {from} {type}"
    assert page.get_by_label("New name").get_attribute("id") == "rnpat"
    page.keyboard.press("Shift+Tab")
    last = _focus(page)
    page.keyboard.press("Tab")
    assert _focus(page) == "rnpat" and last in ("rngo", "Cancel")               # round, and never to the page behind it
    for _ in range(30):
        page.keyboard.press("Tab")
        assert page.evaluate("() => !!document.activeElement.closest('.modal')")


def test_every_way_of_closing_it_gives_the_focus_back(opened):
    """Once, and to the button whose menu it came from: More had closed over what was pressed in it."""
    tab, _, _ = opened()
    page, box = tab.page, tab.page.locator(".modal-bg")
    page.evaluate("""() => { window.focused = []; document.addEventListener("focusin", e => { if (!e.target.closest(".modal-bg")) window.focused.push(e.target.className); }); }""")
    for close in (lambda: page.keyboard.press("Escape"), lambda: box.get_by_role("button", name="Cancel").click(), lambda: box.click(position={"x": 5, "y": 5})):
        box.locator("h3").click()                                               # a press in it closes nothing
        assert box.count() == 1
        page.evaluate("() => { window.focused.length = 0; }")
        close()
        assert box.count() == 0 and page.evaluate("() => window.focused") == ["selb"] and page.evaluate("() => document.activeElement.matches('.bulkbar summary')")
        page.keyboard.press("Enter")
        page.locator(".bulkbar").get_by_role("button", name="Rename…").click()
        page.locator("#rnprev table").wait_for()
    page.evaluate("() => { location.hash = '#/home'; }")                        # Back, on a phone
    tab.quiet()
    assert box.count() == 0 and page.locator(".bulkbar").count() == 0


def test_the_names_are_those_of_whats_typed_by_now(opened):
    """An answer that comes late is for a pattern that isn't there any more, and the button waits for the one that is."""
    tab, _, ids = opened(wait=False)
    page, go = tab.page, tab.page.locator("#rngo")
    asked = []

    def answer(r):
        body = r.request.post_data_json
        asked.append((body["pattern"], r))
    page.locator("#rnprev table").wait_for()
    page.route("**/api/rename/preview", answer)
    page.locator(PATTERN).fill("first {n}")
    assert go.is_disabled()
    page.wait_for_timeout(350)
    page.locator(PATTERN).fill("second {n}")
    page.wait_for_timeout(350)
    assert [p for p, _ in asked] == ["first {n}", "second {n}"]

    def says(r, to):
        r.fulfill(json={"tokens": {"n": "A number"}, "changes": 3, "rows": [{"id": i, "from": f"a/Plain {n}.txt", "to": f"a/{to} {n}.txt", "error": None} for n, i in enumerate(ids)]})
    says(asked[1][1], "second")
    page.locator("#rnprev", has_text="second 0.txt").wait_for()
    assert go.is_enabled() and go.inner_text() == "Rename 3"
    says(asked[0][1], "first")
    page.wait_for_timeout(100)
    assert "first" not in page.locator("#rnprev").inner_text() and page.locator("#rnprev tr").count() == 4
    # closed while it was still to ask: nothing is asked any more
    page.locator(PATTERN).fill("third")
    page.keyboard.press("Escape")
    page.wait_for_timeout(350)
    assert len(asked) == 2


def test_a_word_is_put_where_the_cursor_is_and_a_start_replaces_all(opened):
    tab, _, _ = opened()
    page, pat = tab.page, tab.page.locator(PATTERN)
    pat.fill("ab")
    pat.press("ArrowLeft")
    page.locator("#rntok button", has_text="{name}").click()
    assert pat.input_value() == "a{name}b" and _focus(page) == "rnpat"
    page.get_by_text("{folder} {n:3}", exact=True).click()
    assert pat.input_value() == "{folder} {n:3}"
    page.locator("#rnprev td", has_text="002").first.wait_for()
    tab.quiet()


def test_a_refusal_is_said_in_the_box_and_it_stays(opened, nas):
    tab, path, _ = opened()
    page = tab.page
    page.route("**/api/rename/apply", lambda r: r.fulfill(status=409, json={"detail": "Made-up refusal"}))
    page.locator(PATTERN).fill("x {n}")
    page.locator("#rnprev td", has_text="x 1.txt").first.wait_for()
    page.locator("#rngo").click()
    page.locator(".toast", has_text="Made-up refusal").wait_for()
    assert page.locator("#rngo").is_enabled() and page.locator(PATTERN).is_enabled() and page.locator(".bulkbar").is_visible()
    page.route("**/api/rename/preview", lambda r: r.fulfill(status=400, json={"detail": "No such <b>token</b>"}))
    page.locator(PATTERN).fill("{nonsense}")
    page.locator("#rnprev .err", has_text="No such <b>token</b>").wait_for()    # as text
    assert page.locator("#rngo").is_disabled() and _names(nas, path) == ["Plain 0.txt", "Plain 1.txt", "Plain 2.txt"]
    tab.quiet()
    assert all("409" in w or "400" in w for w in tab.wrong)
    tab.wrong.clear()


def test_the_files_get_the_names_that_stood_there(opened, nas):
    tab, path, _ = opened()
    page = tab.page
    page.locator(PATTERN).fill("Made up {n}")
    page.locator("#rnprev td", has_text="Made up 1.txt").first.wait_for()
    with tab.hold("/api/rename/apply"):
        page.locator("#rngo").click()
        page.locator(".toast", has_text="Renaming 3 files…").wait_for()
        # meanwhile nothing in the box changes them, or sends them again
        assert page.locator("#rngo").is_disabled() and page.locator(PATTERN).is_disabled() and not page.locator(".bulkbar").is_visible()
        page.locator("#rntok button").first.click()
        page.locator(".rnpre").first.click()
        assert page.locator(PATTERN).input_value() == "Made up {n}"
    page.locator(".toast", has_text="Renamed 3. Undo it in History.").wait_for()
    tab.quiet()
    assert page.locator(".modal-bg, .bulkbar").count() == 0 and _names(nas, path) == ["Made up 1.txt", "Made up 2.txt", "Made up 3.txt"]
    assert page.locator("#results .name").all_text_contents() == ["Made up 1.txt", "Made up 2.txt", "Made up 3.txt"]
    _open(page)                                                                 # and it begins with what was used last
    assert page.locator(PATTERN).input_value() == "Made up {n}"


def test_a_box_ends_when_the_window_is_emptied(opened):
    """Somebody signed out in another tab: the box goes, the bar goes, and what it was about to ask isn't asked."""
    tab, _, _ = opened()
    page, asked = tab.page, []
    page.on("request", lambda r: asked.append(r.url))
    page.locator(PATTERN).fill("not asked any more")
    page.evaluate("""() => { window.box = document.querySelector(".modal-bg"); window.bar = document.querySelector(".bulkbar");
      window.dispatchEvent(new StorageEvent("storage", { key: "nasby-signed-out" })); }""")
    assert page.evaluate("() => document.body.childNodes.length") == 0
    page.evaluate("() => { window.Nasby.mods.items.selBar({ ...window.Nasby.mods.state.S.bar, n: 9, more: [], done: {} }); }")
    assert page.evaluate("() => [document.querySelectorAll('.bulkbar').length, window.bar.innerText.includes('9 selected')]") == [1, False]
    page.wait_for_timeout(350)
    assert not [u for u in asked if "/api/rename" in u]
