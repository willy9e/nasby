"""The lists of files that Browse, Search and others share (app/web/src/ui/ItemList.svelte and what it's made of), used as somebody uses them:
on Browse, which has all of it. What's Browse's own is in test_browse.py."""
import itertools
import json

import pytest

from .test_moved_pages import WRITES

COUNT = itertools.count(1)
ROW = "#results .it"


@pytest.fixture
def folder(nas):
    """folder(3) makes a folder with that many made-up files, and gives its address and their numbers"""
    def make(n, **named):
        path = f"Documents/Lists/Folder {next(COUNT):02}"
        return f"browse/{path}", nas.add({f"{path}/File {i:03}.txt": f"Made-up {path} {i}".encode() for i in range(n)})
    return make


def _select(page):
    page.locator("#view .pdots").click()
    page.locator(".popmenu").get_by_text("Select", exact=True).click()


def _ticked(page):
    """The numbers of the files whose box is ticked, and those whose row is marked as ticked: always the same ones"""
    boxes = page.eval_on_selector_all(f"{ROW} .ck:checked", "l => l.map(x => Number(x.dataset.id))")
    assert boxes == page.eval_on_selector_all(f"{ROW}.sel", "l => l.map(x => Number(x.dataset.id))")
    return boxes


def _has(page, what="className"):
    return page.evaluate(f"() => document.activeElement.{what}")


# ---------------------------------------------------------------- ticking
def test_files_are_ticked_by_their_box_or_anywhere_on_the_row(sign_in, folder):
    at, ids = folder(4)
    tab = sign_in("owner", at)
    page, bar, said = tab.page, tab.page.locator("body > .bulkbar"), tab.page.locator(".bulkbar [role=status]")
    assert page.locator(f"{ROW} .ck").count() == 0 and bar.count() == 0
    _select(page)
    assert page.locator(f"{ROW} .ck").count() == 4 and said.inner_text() == "0 selected" and page.locator("#results .rows.picking").count() == 1
    page.evaluate("() => { window.saidIt = document.querySelector('.bulkbar [role=status]'); }")
    assert bar.get_by_role("button", name="Move to…").is_disabled() and bar.get_by_role("button", name="Done").is_enabled()
    page.locator(f"{ROW} .ck").nth(0).click()
    assert _ticked(page) == ids[:1] and said.inner_text() == "1 selected" and bar.get_by_role("button", name="Move to…").is_enabled()
    page.locator(f"{ROW} .name").nth(2).click()                                 # beside the box: ticked, and not opened
    page.locator(f"{ROW} .name").nth(3).click()
    page.locator(f"{ROW} .name").nth(3).click()
    assert _ticked(page) == [ids[0], ids[2]] and said.inner_text() == "2 selected" and page.locator("#pv.open").count() == 0
    # a screen reader hears how many there are from one and the same place: one that's made anew each time says nothing
    assert page.evaluate("() => window.saidIt.isConnected && window.saidIt.textContent") == "2 selected"
    bar.locator("summary").click()
    assert bar.locator(".bmore > span").inner_text().split("\n") == ["Add tag", "Remove tag", "Set category", "Rename…", "All on page", "Clear"]
    bar.get_by_role("button", name="All on page").click()
    assert _ticked(page) == ids and said.inner_text() == "4 selected" and page.locator(".bmore[open]").count() == 0
    bar.locator("summary").click()
    bar.get_by_role("button", name="Clear").click()
    assert _ticked(page) == [] and said.inner_text() == "0 selected" and page.locator(f"{ROW} .ck").count() == 4
    page.locator(f"{ROW} .ck").nth(1).click()
    bar.get_by_role("button", name="Done").click()
    assert bar.count() == 0 and page.locator(f"{ROW} .ck").count() == 0 and page.locator(f"{ROW}.sel").count() == 0
    assert page.evaluate("() => [window.Nasby.mods.state.S.sel.size, window.Nasby.mods.state.S.selecting]") == [0, False]


def test_list_or_grid_changes_in_place_and_keeps_whats_ticked(sign_in, folder, nas):
    at, ids = folder(3)
    tab = sign_in("owner", at)
    page = tab.page
    _select(page)
    page.locator(f"{ROW} .ck").nth(1).click()
    try:
        page.get_by_role("button", name="Grid").click()
        tab.quiet()
        assert page.locator("#results .grid .it .cap").count() == 3 and page.locator("#results .rows").count() == 0 and _ticked(page) == ids[1:2]
        assert [page.get_by_role("button", name=x).get_attribute("aria-pressed") for x in ("List", "Grid")] == ["false", "true"]
        page.get_by_role("button", name="List").click()
        tab.quiet()
        assert page.locator("#results .rows .it").count() == 3 and _ticked(page) == ids[1:2]
    finally:
        nas.call("DELETE", "/api/prefs", cookie=nas.cookies["owner"])


def test_the_bar_is_away_while_the_nas_is_at_work(sign_in, folder):
    """Pressed again meanwhile, it sent the same files off once more. And the page is drawn again after, with nothing ticked."""
    at, _ = folder(2)
    tab = sign_in("owner", at)
    page, bar = tab.page, tab.page.locator(".bulkbar")
    _select(page)
    page.locator(f"{ROW} .ck").nth(0).click()
    page.once("dialog", lambda d: d.accept("made-up"))
    with tab.hold("/api/items/bulk") as held:
        bar.locator("summary").click()
        bar.get_by_role("button", name="Add tag").click()
        page.locator(".toast", has_text="Updating 1 file…").wait_for()
        assert len(held) == 1 and bar.count() == 1 and not bar.is_visible()
    page.locator(".toast", has_text="Updated 1 file").wait_for()
    page.locator(".bulkbar").wait_for(state="detached")
    tab.quiet()
    assert _ticked(page) == [] and page.locator(ROW).count() == 2


# ---------------------------------------------------------------- long lists
def test_a_long_list_grows_as_somebody_scrolls(sign_in, folder):
    at, ids = folder(400)
    tab = sign_in("owner", at)
    page = tab.page
    assert page.locator(ROW).count() == 150 and page.locator(".growmark").count() == 1
    page.wait_for_timeout(200)
    assert page.locator(ROW).count() == 150                                     # not before somebody gets near its end
    _select(page)
    page.locator(f"{ROW} .ck").nth(0).click()
    page.locator(".bulkbar summary").click()
    page.get_by_role("button", name="All on page").click()
    assert page.locator(".bulkbar [role=status]").inner_text() == "400 selected"       # also the ones that aren't drawn yet
    for _ in range(40):
        page.evaluate("() => scrollTo(0, document.scrollingElement.scrollHeight)")
        page.wait_for_timeout(30)
        if not page.locator(".growmark").count():
            break
    assert _ticked(page) == ids and page.locator(".growmark").count() == 0


def test_a_large_window_is_filled_without_scrolling(sign_in, folder, nas):
    """Where a whole screenful more still leaves the end in view, the next one comes as well."""
    at, _ = folder(700)
    tab = sign_in("owner", at)
    page = tab.page
    try:
        page.set_viewport_size({"width": 3200, "height": 2600})
        page.get_by_role("button", name="Grid").click()
        page.wait_for_function("() => { const m = document.querySelector('.growmark'); return !m || m.getBoundingClientRect().top > innerHeight + 1200; }", timeout=5000)
        assert page.locator(ROW).count() > 300
    finally:
        nas.call("DELETE", "/api/prefs", cookie=nas.cookies["owner"])


def test_another_folder_begins_at_its_top(sign_in, folder):
    (long, _), (other, ids) = folder(400), folder(300)
    tab = sign_in("owner", long)
    for _ in range(3):
        tab.page.evaluate("() => scrollTo(0, document.scrollingElement.scrollHeight)")
        tab.page.wait_for_timeout(60)
    assert tab.page.locator(ROW).count() > 150
    tab.peek(other)
    assert tab.page.eval_on_selector_all(ROW, "l => l.map(x => Number(x.dataset.id))") == ids[:150] and tab.page.evaluate("() => scrollY") == 0
    for _ in range(3):
        tab.page.evaluate("() => scrollTo(0, document.scrollingElement.scrollHeight)")
        tab.page.wait_for_timeout(60)
    assert tab.page.locator(ROW).count() == 300
    tab.page.get_by_role("combobox", name="Sort").select_option("largest")          # the same folder in another order: from its top as well
    tab.page.wait_for_function("() => document.querySelectorAll('#results .it').length === 150 && scrollY === 0", timeout=5000)
    tab.quiet()


# ---------------------------------------------------------------- pictures
def test_a_picture_that_doesnt_come_is_a_badge(sign_in):
    tab = sign_in("owner")
    page = tab.page
    page.route("**/api/thumb/*", lambda r: r.fulfill(status=404))
    # Home has shown one of these photos already: loaded anew, the page asks for it again and doesn't take the one it kept
    page.reload()
    tab.go("browse/Photos/2026")
    page.locator("#results .tn .badge-ext").first.wait_for()
    # Firefox and WebKit ask for a lazy picture only when it's near the window (Chrome from much further off): each is brought there
    page.wait_for_function("() => { const i = document.querySelector('#results img'); i?.scrollIntoView({ block: 'center' }); return !i; }", timeout=15000)
    tab.quiet()
    # textContent, not innerText: a row far from the window isn't laid out, and Firefox and WebKit then give "" for what's written in it
    assert page.locator("#results img").count() == 0 and {t.strip().upper() for t in page.locator("#results .badge-ext").all_text_contents()} == {"JPG"}   # capitals are the style sheet's
    page.unroute("**/api/thumb/*")
    tab.go("home")
    tab.go("browse/Photos/2026")
    assert page.locator("#results img").count() == page.locator(ROW).count() > 3 and page.locator("#results .badge-ext").count() == 0


def test_a_picture_marked_as_sensitive_is_covered_at_once(sign_in, nas):
    """In the list behind its details, as it will be when the page is opened again (the owner here blurs them)."""
    tab = sign_in("owner", "browse/Photos/2026")
    page = tab.page
    page.evaluate("() => { const s = window.Nasby.mods.state; s.setOptions({ ...s.S.cfg.ui, 'photos.sensitive': 'blur' }, s.S.cfg.ui_locked); }")
    row = page.locator(ROW, has_text="IMG_1001")
    number = int(row.get_attribute("data-id"))
    assert row.locator(".sens").count() == 0
    try:
        for said, n in (("Mark as sensitive", 1), ("Not sensitive", 0)):
            page.evaluate("id => window.Nasby.mods.preview.openPreview(id)", number)
            page.locator("#pv .pvmore summary").click()
            with page.expect_response("**/sensitive"):
                page.locator("#pv").get_by_role("menuitem", name=said).click()
            tab.quiet()
            assert row.locator(".tn > .sens > img").count() == n and row.locator("img").count() == 1
    finally:
        nas.call("POST", f"/api/items/{number}/sensitive", {"on": False}, nas.cookies["owner"])


# ---------------------------------------------------------------- a file's details beside its list
def test_the_open_files_row_is_marked_and_says_what_was_changed(sign_in, folder):
    at, ids = folder(3)
    tab = sign_in("owner", at)
    page, on = tab.page, lambda: tab.page.eval_on_selector_all(f"{ROW}.on", "l => l.map(x => Number(x.dataset.id))")
    page.locator(f"{ROW} .name").nth(0).click()
    page.locator("#pv.open .pvtitle").wait_for()
    assert on() == ids[:1]
    page.locator(f"{ROW} .name").nth(1).click()
    page.locator("#pv .pvtitle", has_text="File 001").wait_for()
    assert on() == ids[1:2]
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        page.locator("#pv [data-d=title]").fill("A made-up title")
        page.locator("#pv [data-d=title]").press("Tab")
    page.locator(f"{ROW} .name", has_text="A made-up title").wait_for()
    assert page.locator(f"{ROW} .name").all_text_contents() == ["File 000.txt", "A made-up title", "File 002.txt"] and on() == ids[1:2]
    page.locator("#pv [data-act=closePv]").click()
    assert on() == []


# ---------------------------------------------------------------- the menu of a file
def test_a_files_menu_by_mouse_and_keyboard(sign_in, folder):
    at, ids = folder(2)
    tab = sign_in("owner", at)
    page, menu = tab.page, tab.page.locator("body > .popmenu")
    page.locator(f"{ROW} > .fmenu").nth(1).focus()
    page.keyboard.press("Enter")
    lines = ["Select", "Share a link…", "Download", "Keep offline", "Rename…", "Move to…", "Edit details", "Move to Trash"]
    assert menu.get_by_role("menuitem").all_inner_texts() == lines and menu.get_attribute("aria-label") == "More for File 001.txt"
    assert menu.locator(".msep").count() == 3 and menu.locator(".danger").inner_text() == "Move to Trash"
    assert menu.locator("a").get_attribute("href") == f"/api/file/{ids[1]}?download=true" and menu.locator("a").get_attribute("download") == ""
    assert _has(page, "innerText") == "Select"
    page.keyboard.press("End")
    assert _has(page, "innerText") == "Move to Trash"
    page.keyboard.press("ArrowDown")
    assert _has(page, "innerText") == "Select"
    page.keyboard.press("Escape")
    assert menu.count() == 0 and page.evaluate("() => document.activeElement.dataset.act + document.activeElement.dataset.id") == f"fileMenu{ids[1]}"
    page.locator(f"{ROW} .name").nth(0).click(button="right")
    assert menu.get_attribute("aria-label") == "More for File 000.txt"
    menu.get_by_role("menuitem", name="Select").click()                         # ticking begins with the file whose menu it was
    assert _ticked(page) == ids[:1] and page.locator(".bulkbar [role=status]").inner_text() == "1 selected"
    page.wait_for_timeout(50)
    assert menu.count() == 0
    page.once("dialog", lambda d: d.accept("Renamed once.txt"))                 # an action of the old pages, by its name
    page.locator(f"{ROW} > .fmenu").nth(1).click()
    with page.expect_response("**/api/fs/rename"):
        menu.get_by_role("menuitem", name="Rename…").click()
    page.locator(f"{ROW} .name", has_text="Renamed once.txt").wait_for()
    tab.quiet()


def test_a_folders_menu(sign_in, nas):
    tab = sign_in("owner", "browse/Documents")
    page, menu = tab.page, tab.page.locator(".popmenu")
    page.locator(".folder", has_text="Taxes").locator(".fmenu").click()
    assert menu.get_by_role("menuitem").all_inner_texts() == ["Share a link…", "Share with people…", "Rename…", "Move to…", "Lock folder…", "Ask about it", "Move to Trash"]
    assert menu.locator("[data-act=lockFolder]").get_attribute("data-path") == "Documents/Taxes" and menu.locator(".msep").count() == 2
    page.keyboard.press("Escape")
    page.locator(".folder.locked .fmenu").click()                               # what a locked folder offers
    assert menu.get_by_role("menuitem").all_inner_texts() == ["Stop locking"]


def test_a_menu_says_that_a_file_is_kept_here_already(sign_in, folder):
    at, ids = folder(2)
    tab = sign_in("owner", at)
    page, menu = tab.page, tab.page.locator(".popmenu")
    page.evaluate("""async id => (await caches.open("nasby-offline")).put("/offline/list.json", new Response(JSON.stringify([{ id, name: "File 000.txt" }])))""", ids[0])
    for i, said in ((0, "Update the offline copy"), (1, "Keep offline")):
        page.locator(f"{ROW} > .fmenu").nth(i).click()
        page.wait_for_timeout(100)
        assert menu.locator("[data-act=keepOffline]").inner_text() == said
        page.keyboard.press("Escape")


def test_nothing_old_writes_into_a_list_of_parts(sign_in, folder):
    """Ticked, its details opened, changed and marked, looked at the other way and with its menu opened: Svelte alone draws it again."""
    at, _ = folder(200)
    tab = sign_in("owner", at)
    page = tab.page
    page.evaluate(WRITES)
    _select(page)
    page.locator(f"{ROW} .name").nth(1).click()
    page.locator(".bulkbar summary").click()
    page.get_by_role("button", name="All on page").click()
    page.get_by_role("button", name="Done").click()
    page.evaluate("() => scrollTo(0, document.scrollingElement.scrollHeight)")
    page.wait_for_timeout(100)
    page.evaluate("() => scrollTo(0, 0)")
    page.locator(f"{ROW} .name").nth(0).click()
    page.locator("#pv.open .pvtitle").wait_for()
    page.evaluate("async id => { const p = window.Nasby.mods.preview; await p.saveItem({ title: 'Made up' }); p.showMarked(id, true); p.showMarked(id, false); p.closePreview(); }",
                  int(page.locator(ROW).nth(0).get_attribute("data-id")))
    page.locator(f"{ROW} > .fmenu").nth(0).click()
    page.locator(".popmenu").get_by_role("menuitem", name="Select").click()
    page.evaluate("() => window.Nasby.mods.state.setLayout('grid')")
    page.wait_for_timeout(50)
    assert page.locator("#results .grid .it.sel").count() == 1 and page.locator("#results .cap").first.inner_text() == "Made up"
    assert page.evaluate("() => window.writes") == []
    tab.quiet()


# ---------------------------------------------------------------- the same bar in Photos and in an album
def test_the_bar_in_an_album(sign_in, nas):
    ids = [x["id"] for x in nas.call("GET", "/api/browse?path=Photos%2F2026", cookie=nas.cookies["owner"])[0]["files"][:3]]
    album = nas.call("POST", "/api/albums", {"name": "Made-up album"}, nas.cookies["owner"])[0]["id"]
    nas.call("PUT", f"/api/albums/{album}", {"add": ids}, nas.cookies["owner"])
    tab = sign_in("owner", f"albums/{album}")
    page, bar = tab.page, tab.page.locator("body > .bulkbar")
    _select(page)
    page.locator(".pgrid .ck").nth(0).click()
    page.locator(".pgrid a").nth(1).click()
    assert bar.locator("[role=status]").inner_text() == "2 selected"
    bar.locator("summary").click()
    with page.expect_response(lambda r: r.request.method == "PUT"):
        bar.get_by_role("button", name="Take out of the album").click()
    bar.wait_for(state="detached")
    tab.quiet()
    assert page.locator(".pgrid a").count() == 1
    _select(page)
    bar.get_by_role("button", name="Done").click()
    bar.wait_for(state="detached")
    nas.call("DELETE", f"/api/albums/{album}", cookie=nas.cookies["owner"])


def test_the_bar_in_photos(sign_in, nas):
    tab = sign_in("owner")
    page, bar = tab.page, tab.page.locator("body > .bulkbar")
    page.evaluate("() => { const s = window.Nasby.mods.state; s.setOptions({ ...s.S.cfg.ui, 'photos.source': 'nas' }, s.S.cfg.ui_locked); }")
    tab.go("photos")
    page.locator("[data-tl=select]").first.click()
    assert bar.locator("[role=status]").inner_text() == "0 selected" and bar.get_by_role("button", name="Share a link…").is_disabled()
    page.locator("#view a.ph").first.click()
    assert bar.locator("[role=status]").inner_text() == "1 selected"
    bar.locator("summary").click()
    with page.expect_response("**/api/photos/marks") as sent:
        bar.get_by_role("button", name="Favorite", exact=True).click()
    nas.call("POST", "/api/photos/marks", {**json.loads(sent.value.request.post_data), "favorite": False}, nas.cookies["owner"])
    bar.wait_for(state="detached")                                              # done: the ticks are gone, and the bar with them
    tab.quiet()
    page.locator("[data-tl=select]").first.click()
    bar.get_by_role("button", name="Done").click()
    bar.wait_for(state="detached")


def test_select_in_a_files_menu_keeps_what_was_ticked(sign_in, folder):
    at, ids = folder(3)
    tab = sign_in("owner", at)
    page = tab.page
    _select(page)
    page.locator(f"{ROW} .ck").nth(0).click()
    page.locator(f"{ROW} .name").nth(2).click(button="right")
    page.locator("body > .popmenu").get_by_role("menuitem", name="Select").click()
    assert _ticked(page) == [ids[0], ids[2]] and page.locator(".bulkbar [role=status]").inner_text() == "2 selected"


def test_a_long_lists_end_is_watched_no_longer_once_the_page_is_left(sign_in, folder):
    at, _ = folder(400)
    tab = sign_in("owner")
    tab.page.evaluate("""() => {
      window.watching = new Set();
      const Was = window.IntersectionObserver;
      window.IntersectionObserver = class extends Was {
        observe(el) { if (el.classList.contains("growmark")) window.watching.add(this); super.observe(el); }
        disconnect() { window.watching.delete(this); super.disconnect(); }
      };
    }""")
    tab.go(at)
    assert tab.page.evaluate("() => window.watching.size") == 1
    tab.go("rules")
    assert tab.page.evaluate("() => window.watching.size") == 0


def test_a_photo_can_be_marked_again_in_an_album_after_browse(sign_in, nas):
    """Browse's list was still kept, and what was changed of the photo filled S.byId from it again: the album's own copy was told nothing."""
    owner = nas.cookies["owner"]
    number = next(x["id"] for x in nas.call("GET", "/api/browse?path=Photos%2F2026", cookie=owner)[0]["files"] if "IMG_1001" in x["name"])
    album = nas.call("POST", "/api/albums", {"name": "Made-up marked"}, owner)[0]["id"]
    nas.call("PUT", f"/api/albums/{album}", {"add": [number]}, owner)
    try:
        tab = sign_in("owner", "browse/Photos/2026")
        page = tab.page
        page.evaluate("() => { const s = window.Nasby.mods.state; s.setOptions({ ...s.S.cfg.ui, 'photos.sensitive': 'blur' }, s.S.cfg.ui_locked); }")
        tab.go(f"albums/{album}")
        tile = page.locator(f".pgrid a[data-id='{number}']")
        for on in (True, False, True):
            tile.click(button="right")
            with page.expect_response("**/sensitive") as sent:
                page.locator("body > .popmenu [data-act=markSensitive]").click()
            tab.quiet()
            assert sent.value.request.post_data_json == {"on": on} and ("sens" in (tile.get_attribute("class") or "").split()) is on
    finally:
        nas.call("POST", f"/api/items/{number}/sensitive", {"on": False}, owner)
        nas.call("DELETE", f"/api/albums/{album}", cookie=owner)
