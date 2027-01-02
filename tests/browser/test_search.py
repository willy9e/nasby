"""Search, used as somebody uses it. What the NAS finds is made up here (tests/browser/pictures.py's files), so that every list and count is known;
what is asked of it is written down."""
import re
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

from . import pictures as P

PHONE = P.SIZES["phone"]


def _asks(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query, keep_blank_values=True).items()}


def _found(names, total=None, **more):
    """What a search answers: one file for each of these names"""
    rows = [{**P.FILES[0], "id": 800000 + i, "name": n, "title": n, "path": f"Documents/{n}", "snippet": f"<mark>{n}</mark>"} for i, n in enumerate(names)]
    return {"results": rows, "total": len(rows) if total is None else total, "note": None, **more}


def _made(tab, found=P.FOUND, facets=P.FACETS):
    """The NAS answers a search with `found` and its filters with `facets`, each a value or a function of what was asked. Gives what was searched for"""
    asked = []

    def search(route):
        q = _asks(route.request.url)
        asked.append(q)
        route.fulfill(json=found(q) if callable(found) else found)

    def lists(route):
        route.fulfill(json=facets(_asks(route.request.url)) if callable(facets) else facets)
    tab.page.route(tab.base + "/api/search?*", search)
    tab.page.route(tab.base + "/api/facets?*", lists)
    return asked


def _where(tab):
    """What the address keeps the search to"""
    assert tab.at().startswith("search"), tab.at()
    return _asks("/" + tab.at())


def _names(page):
    return page.locator("#results .it .title, #results .it .name").all_inner_texts()


def _wait(tab, **wanted):
    tab.page.wait_for_function("() => document.querySelector('#results > :not(.sqwait)')")
    tab.quiet()
    assert _where(tab) == wanted


def test_what_is_chosen_goes_into_the_address_and_is_asked_for(sign_in):
    tab = sign_in("owner")
    page, asked = tab.page, _made(tab)
    tab.go("search?q=keep")
    assert page.locator("#total").inner_text() == "73 files" and page.locator(".note").inner_text() == "Made-up note"
    # what is usual for this account isn't written into the address, what isn't is
    page.get_by_label("Search mode").select_option("keyword")
    _wait(tab, q="keep", mode="keyword")
    page.get_by_label("Search mode").select_option("hybrid")
    _wait(tab, q="keep")
    page.get_by_label("Sort").select_option("newest")
    _wait(tab, q="keep", sort="newest")
    assert asked[-1]["sort"] == "newest" and page.get_by_label("Sort").input_value() == "newest"
    page.get_by_label("Sort").select_option("relevance")
    _wait(tab, q="keep")
    # a value of a list, on and off again
    pdfs = page.locator("#facets .fv", has_text="PDFs")
    pdfs.click()
    _wait(tab, q="keep", kind="pdf")
    assert pdfs.get_attribute("class").split() == ["fv", "on"] and page.locator("#activef .chip").inner_text() == "PDFs"
    page.locator("#facets .fv", has_text="Images").click()
    _wait(tab, q="keep", kind="pdf,image")
    assert page.locator("#activef .chip").count() == 2 and asked[-1]["kind"] == "pdf,image"
    page.locator("#activef .chip", has_text="PDFs").get_by_role("button", name="Remove").click()
    _wait(tab, q="keep", kind="image")
    page.locator("#facets .chips .chip", has_text="boiler").click()
    _wait(tab, q="keep", kind="image", tag="boiler")
    year = page.locator("#facets .fv[data-v='2026']")
    year.click()
    _wait(tab, q="keep", kind="image", tag="boiler", date_from="2026-01-01", date_to="2026-12-31")
    assert "on" in year.get_attribute("class").split() and page.get_by_label("From", exact=True).input_value() == "2026-01-01"
    year.click()
    _wait(tab, q="keep", kind="image", tag="boiler")
    page.get_by_role("button", name="Clear all").click()
    _wait(tab, q="keep")
    assert page.locator("#activef > *").count() == 0


def test_the_boxes_of_the_filters_are_searched_by(sign_in):
    tab = sign_in("owner")
    page, asked = tab.page, _made(tab)
    tab.go("search?q=keep")
    least = page.get_by_label("Size in MB, at least")
    least.fill(" 0,5 ")
    least.press("Enter")
    _wait(tab, q="keep", size_min="0.5")               # a comma, where the language writes it, is a point to the NAS
    assert least.input_value() == "0.5" and asked[-1]["size_min"] == "0.5"
    page.get_by_label("Size in MB, at most").fill("1,024")
    page.get_by_label("Size in MB, at most").press("Enter")
    _wait(tab, q="keep", size_min="0.5", size_max="1,024")
    page.get_by_label("From", exact=True).fill("2026-03-01")
    _wait(tab, q="keep", size_min="0.5", size_max="1,024", date_from="2026-03-01")
    page.get_by_label("Folder").fill("Documents")
    page.get_by_label("Folder").press("Enter")
    _wait(tab, q="keep", size_min="0.5", size_max="1,024", date_from="2026-03-01", folder="Documents")
    assert page.locator("#activef .chip").all_inner_texts() == ["From 2026-03-01", "≥ 0.5 MB", "≤ 1,024 MB", "In Documents"] or page.locator("#activef .chip").count() == 4
    assert page.locator("#folderlist option").count() > 0


def test_enter_in_the_folder_box_searches_where_the_browser_reports_no_change(sign_in):
    """WebKit keeps that Enter for the box's list of folders and reports no change. Here every browser is made to behave so."""
    tab = sign_in("owner")
    page, asked = tab.page, _made(tab)
    tab.go("search?q=keep")
    page.evaluate("() => addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); }, true)")
    page.get_by_label("Folder").fill(" Documents ")
    page.get_by_label("Folder").press("Enter")
    _wait(tab, q="keep", folder="Documents")
    assert asked[-1]["folder"] == "Documents"


def test_back_goes_back_once_with_something_typed_in_a_box_of_the_filters(sign_in):
    """A browser reports what's typed in a box as the box is taken off the page: that must not lead back to the search that was just left."""
    tab = sign_in("owner")
    page = tab.page
    _made(tab)
    for before, box in (("home", "Size in MB, at least"), ("search?q=first", "Folder")):
        tab.go(before) if tab.at() != before else None
        tab.go("search?q=second")
        page.get_by_label(box).click()
        page.keyboard.type("5")
        page.go_back()
        page.wait_for_timeout(700)
        tab.quiet()
        assert tab.at() == before, box
        if before != "home":                                # another search: its boxes are its own, with nothing of what was typed
            assert page.get_by_label(box).input_value() == "", box


def test_the_recent_searches_are_offered_until_theyre_cleared(sign_in):
    tab = sign_in("owner")
    page = tab.page
    _made(tab)
    for q in ("boiler", "a <b> & \"c\"", "Boiler"):
        page.evaluate("q => { location.hash = '#/search?q=' + encodeURIComponent(q); }", q)
        page.wait_for_function("q => document.querySelector('#q').value === q", arg=q)
        tab.quiet()
    tab.go("search")
    assert page.locator(".recent a").all_inner_texts() == ["Boiler", "a <b> & \"c\""]
    assert page.locator("#total").inner_text() == "73 files"
    page.locator(".recent").get_by_role("button", name="Clear").click()
    assert page.locator(".recent").count() == 0 and page.evaluate("() => localStorage.getItem('nasby.recentSearches')") == "[]"


def test_load_more_brings_the_next_ones(sign_in):
    """One that comes twice, because files came in between two askings, is listed once and counted for where the next ones begin."""
    tab = sign_in("owner")
    page = tab.page
    pages = {"0": [0, 1, 2], "3": [2, 3], "5": [4]}
    rows = _found([f"file {i}" for i in range(5)])["results"]
    asked = _made(tab, lambda q: {"results": [rows[i] for i in pages[q["offset"]]], "total": 6, "note": None})
    tab.go("search?q=keep")
    assert _names(page) == ["file 0", "file 1", "file 2"] and page.locator("#total").inner_text() == "6 files"
    more = page.get_by_role("button", name="Load more")
    for shown in (4, 5):
        more.click()
        page.wait_for_function("n => document.querySelectorAll('#results .it').length === n", arg=shown)
        tab.quiet()
    assert [q["offset"] for q in asked] == ["0", "3", "5"] and _names(page) == [f"file {i}" for i in range(5)]
    assert more.count() == 0


def test_nothing_found_and_a_search_thats_refused_say_so(sign_in):
    tab = sign_in("owner")
    page = tab.page
    _made(tab, P.NOT_FOUND, P.NO_FACETS)
    tab.go("search?q=keep")
    assert page.locator("#results").inner_text() == "No matches. Try fewer filters or different words." and page.locator("#total").inner_text() == "0 files"
    assert page.get_by_role("button", name="Load more").count() == 0
    page.unroute(tab.base + "/api/search?*")
    page.route(tab.base + "/api/search?*", lambda r: r.fulfill(status=400, json={"detail": "size_min isn't a number of <megabytes>"}))
    tab.peek("search?q=keep&size_min=x")
    assert page.locator("#results > .empty").inner_text() == "size_min isn't a number of <megabytes>" and page.locator("#total").inner_text() == ""
    assert page.get_by_label("Size in MB, at least").input_value() == "x"          # there to be put right
    assert [x.split(":")[0] for x in tab.wrong if x.startswith("400")] == ["400"]
    # and an answer that no results can be made of: said in the same place, with the page's boxes still there
    page.unroute(tab.base + "/api/search?*")
    page.route(tab.base + "/api/search?*", lambda r: r.fulfill(json={}))
    tab.peek("search?q=other")
    assert page.locator("#results > .empty").inner_text() and page.locator("#results .sqwait").count() == 0 and page.get_by_label("Sort").count() == 1
    tab.wrong.clear()


def test_the_corrected_word_can_be_searched_for_as_typed(sign_in):
    tab = sign_in("owner")
    page = tab.page
    asked = _made(tab, lambda q: _found(["a"], corrected="boiler", original="boilr") if "exact" not in q else _found([]))
    tab.go("search?q=boilr")
    assert page.locator("#note").inner_text() == "Nothing matched boilr, so these are results for boiler. Search for boilr exactly"
    page.get_by_role("link", name="Search for boilr exactly").click()
    _wait(tab, q="boilr", exact="1")
    assert asked[-1]["exact"] == "1" and page.locator("#note > *").count() == 0


def test_the_filters_of_a_narrow_window_open_and_close(sign_in):
    tab = sign_in("owner", **PHONE)
    page = tab.page
    _made(tab)
    tab.go("search?q=keep")
    drawer, shade = page.locator("#facets"), page.locator(".drawer-bg")
    is_open = lambda: "open" in drawer.get_attribute("class").split()
    for close in (lambda: page.get_by_role("button", name="Close the filters").click(), lambda: shade.click(position={"x": 380, "y": 400}),
                  lambda: page.keyboard.press("Escape"), lambda: page.locator("#filterBtn").dispatch_event("click")):
        assert not is_open() and shade.count() == 0
        page.locator("#filterBtn").click()
        assert is_open() and shade.count() == 1
        close()
        assert not is_open() and shade.count() == 0
    # a value that's chosen in it: the filters of the new search are closed
    page.locator("#filterBtn").click()
    page.locator("#facets .fv", has_text="PDFs").click()
    _wait(tab, q="keep", kind="pdf")
    assert not is_open() and shade.count() == 0
    # left for another page, and that one slow to come: nothing of the filters stays over what's on the screen
    page.locator("#filterBtn").click()
    with tab.hold("/api/rules"):
        page.evaluate("() => { location.hash = '#/rules'; }")
        page.wait_for_timeout(150)
        assert not is_open() and shade.count() == 0
    page.locator("#view h2", has_text="Rules").wait_for()
    tab.quiet()


def test_an_answer_that_comes_late_isnt_shown_under_the_next_search(sign_in):
    tab = sign_in("owner")
    page, late = tab.page, []

    def answer(made):
        def handle(route):
            q = _asks(route.request.url)["q"]
            if q == "first":
                late.append((route, made("first")))
            else:
                route.fulfill(json=made(q))
        return handle
    page.route(tab.base + "/api/search?*", answer(lambda q: _found([f"{q} 1", f"{q} 2"], total=9)))
    page.route(tab.base + "/api/facets?*", answer(lambda q: {**P.NO_FACETS, "correspondent": [{"v": q, "n": 1}]}))

    def let_go():
        for route, made in late:
            route.fulfill(json=made)
        late.clear()
        tab.quiet()
    for then in ("search?q=second", "rules", "search?q=second"):
        page.evaluate("() => { location.hash = '#/search?q=first'; }")
        page.wait_for_function("() => document.querySelector('#q').value === 'first'")
        page.wait_for_timeout(100)
        assert len(late) == 2 and page.locator("#results .sqwait").count() == 1
        page.evaluate("hash => { location.hash = hash; }", f"#/{then}")
        page.locator("#view h2" if then == "rules" else "#results .it").first.wait_for()
        let_go()
        if then == "rules":
            assert page.locator("#results").count() == 0
        else:
            assert page.locator("#facets .fv").all_inner_texts() == ["second\n1"] or page.locator("#facets .fv").count() == 1 and "second" in page.locator("#facets .fv").inner_text()
            assert len(_names(page)) == 2 and all("second" in x for x in _names(page))
            # what "Load more" goes on from is what's shown
            with page.expect_request(re.compile(r"/api/search\?.*offset=2")) as more:
                page.get_by_role("button", name="Load more").click()
            assert _asks(more.value.url)["q"] == "second"
            tab.quiet()


def test_the_menu_picks_files_and_saves_the_search(nas, sign_in):
    tab = sign_in("owner")
    page = tab.page
    _made(tab)
    tab.go("search?q=keep")
    dots, menu = page.locator("#view .pdots"), page.locator(".popmenu")
    dots.click()
    assert menu.get_by_role("menuitem").all_inner_texts() == ["Select", "Save", "Smart album", "Options"]
    menu.get_by_role("menuitem", name="Select").click()
    page.locator("#results input[type=checkbox]").first.check()
    assert page.locator(".bulkbar").is_visible()
    dots.click()
    menu.get_by_role("menuitem", name="Done").click()
    assert page.locator("#results input[type=checkbox]").count() == 0 and page.locator(".bulkbar:visible").count() == 0
    asked = []
    page.once("dialog", lambda d: (asked.append((d.message, d.default_value)), d.accept("Made-up saved")))
    dots.click()
    menu.get_by_role("menuitem", name="Save", exact=True).click()
    tab.quiet()
    saved = nas.call("GET", "/api/saved", cookie=nas.cookies["owner"])[0]
    try:
        assert asked == [("Name this search:", "keep")]
        assert [(x["name"], x["params"]) for x in saved] == [("Made-up saved", {"q": "keep"})]
    finally:
        for x in saved:
            nas.call("DELETE", f"/api/saved/{x['id']}", cookie=nas.cookies["owner"])
    page.once("dialog", lambda d: (asked.append((d.message, d.default_value)), d.dismiss()))
    dots.click()
    menu.get_by_role("menuitem", name="Smart album").click()
    tab.quiet()
    assert asked[-1] == ("Name this smart album:", "keep")
    # a menu that's open doesn't stay over another page
    dots.click()
    assert menu.count() == 1
    tab.go("rules")
    assert menu.count() == 0


@pytest.mark.parametrize("who", ["viewer", "contributor"])
def test_saving_a_search_is_offered_only_to_whoever_may(sign_in, who):
    tab = sign_in(who)
    _made(tab)
    tab.go("search?q=keep")
    may = tab.page.evaluate("() => window.Nasby.mods.router.canAll('organize')")
    tab.page.locator("#view .pdots").click()
    items = tab.page.locator(".popmenu").get_by_role("menuitem").all_inner_texts()
    assert ("Save" in items) is may and {"Select", "Smart album", "Options"} <= set(items)
    assert who != "viewer" or not may


def test_an_option_thats_changed_counts_at_once(nas, sign_in):
    tab = sign_in("owner")
    page = tab.page
    _made(tab)
    tab.go("search?q=keep")
    assert not page.locator("#results").get_attribute("class")
    try:
        page.locator("#view .pdots").click()
        page.locator(".popmenu").get_by_role("menuitem", name="Options").click()
        page.locator('.optpop [data-pref="search.snippets"]').select_option(label="Hide them")
        page.wait_for_function("() => document.querySelector('#results.nosnip > .list, #results.nosnip > div:not(.sqwait)')")
        tab.quiet()
    finally:
        nas.call("PUT", "/api/prefs", {"search.snippets": True}, nas.cookies["owner"])


def test_photos_that_the_words_find_are_shown_above_the_files(sign_in):
    tab = sign_in("owner")
    page = tab.page
    _made(tab)
    photos = {"enabled": True, "results": [{"id": f"p{i}", "url": "#", "type": "IMAGE", "name": f"IMG_{i}.jpg"} for i in range(14)]}
    page.route(tab.base + "/api/photos?*", lambda r: r.fulfill(json=photos))
    page.route(tab.base + "/api/pictures/search?*", lambda r: r.fulfill(json={"on": True, "items": [{"id": 900002, "name": "Garden <b>.jpg", "kind": "image", "sensitive": False}]}))
    page.route(tab.base + "/api/immich/thumb/*", lambda r: r.fulfill(content_type="image/png", body=P.THUMBS["/api/thumb/900002"]))
    page.evaluate("() => { const s = window.Nasby.mods.state; s.S.cfg.pictures = true; s.S.cfg.immich = true; }")
    tab.go("search?q=keep")
    assert page.locator("#photostrip > h3").all_inner_texts() == ["Photos in Immich", "Files"]
    assert page.locator("#photostrip > .pgrid > *").count() == 12
    assert page.locator("#picstrip > a.hhead").get_attribute("href") == "#/photos?q=keep" and page.locator("#picstrip > .pgrid > a").count() == 1
    tab.go("search")
    assert page.locator("#photostrip > *, #picstrip > *").count() == 0


def test_a_search_within_one_persons_photos_names_them(sign_in):
    tab = sign_in("owner")
    page = tab.page
    asked, lists = _made(tab), []
    page.route(tab.base + "/api/people/7?*", lambda r: r.fulfill(json={"person": {"name": "Made-up Anna"}}))
    page.on("request", lambda r: lists.append(_asks(r.url)) if "/api/facets?" in r.url else None)
    tab.go("search?q=keep&person=7")
    assert page.locator("#activef .chip").inner_text() == "Photos of Made-up Anna"
    assert asked[-1]["person"] == "7" and lists[-1]["person"] == "7"
    page.locator("#activef .chip").get_by_role("button", name="Remove").click()
    _wait(tab, q="keep")


def test_what_was_ticked_while_a_search_ran_isnt_carried_into_it(sign_in):
    """A file ticked and unseen among what's found would go along to the Trash."""
    tab = sign_in("owner", "browse/Documents/Home")
    page = tab.page
    number = int(page.locator("#results .it").first.get_attribute("data-id"))
    with tab.hold("/api/search?*"):
        page.evaluate("() => { location.hash = '#/search?q=insurance'; }")
        page.wait_for_timeout(200)
        page.evaluate("id => window.Nasby.mods.items.pickItem(id)", number)
        assert page.evaluate("() => window.Nasby.mods.state.S.sel.size") == 1
    page.locator("#total", has_text="file").wait_for()
    tab.quiet()
    assert page.evaluate("() => window.Nasby.mods.state.S.sel.size") == 0 and page.locator("body > .bulkbar").count() == 0
