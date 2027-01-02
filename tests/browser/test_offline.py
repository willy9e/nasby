"""The Offline page, used as somebody uses it: a file is kept from its details, listed, and taken off this device again. The page asks
the NAS for nothing, so what test_moved_pages.py tries with an answer of the NAS's is tried here with what the browser keeps."""
import itertools

import pytest

COUNT = itertools.count(1)
EMPTY = "Nothing kept offline on this device yet"

# what this browser holds: the numbers on the list, and the files themselves
HELD = """async () => {
  const c = await caches.open("nasby-offline"), list = await c.match("/offline/list.json");
  return { list: list ? (await list.json()).map(f => f.id) : [], files: (await c.keys()).map(r => new URL(r.url).pathname).filter(p => p.startsWith("/api/file/")).sort() };
}"""
# puts a list there, as one that was left from before
PLANT = """async list => (await caches.open("nasby-offline")).put("/offline/list.json", new Response(JSON.stringify(list)))"""


def _listed(n, name):
    return {"id": n, "name": name, "kind": None, "size": 12, "at": "2026-03-09T12:00:00Z"}


@pytest.fixture
def files(nas):
    """files(2) puts two made-up files on the NAS, and gives {number: name}"""
    def make(n):
        names = [f"Kept {next(COUNT):03}.txt" for _ in range(n)]
        ids = nas.add({f"Documents/Kept/{x}": f"Made-up file {x}".encode() for x in names})
        return dict(zip(ids, names, strict=True))
    return make


def _keep(tab, n):
    """As somebody does it: the file's details, and Keep offline there"""
    tab.peek(f"offline?open={n}")
    tab.page.locator("#pv .pvmore > summary").click()
    tab.page.locator('#pv [data-act="keepOffline"]').click()
    tab.page.locator('#pv [data-act="keepOffline"]', has_text="Update the offline copy").wait_for(state="attached")      # the menu has closed
    tab.page.keyboard.press("Escape")
    tab.quiet()


def _row(page, name):
    return page.locator("#view .it", has=page.get_by_text(name, exact=True))


def test_a_kept_file_is_listed_without_a_connection_and_removed_alone(sign_in, files):
    (a, first), (b, second) = files(2).items()
    tab = sign_in("owner")
    page = tab.page
    _keep(tab, a)
    _keep(tab, b)
    assert page.evaluate(HELD) == {"list": [a, b], "files": sorted([f"/api/file/{a}", f"/api/file/{b}"])}
    # the page is for when the NAS can't be reached: nothing of it comes from there
    tab.go("home")
    page.context.set_offline(True)
    page.evaluate("() => { location.hash = '#/offline'; }")
    page.locator("#view .toolbar", has_text="No connection right now").wait_for()
    assert page.locator("#view .it").count() == 2 and _row(page, first).locator("a").get_attribute("href") == f"/api/file/{a}"
    page.context.set_offline(False)
    tab.wrong.clear()                                   # what the frame asked for meanwhile got no answer
    tab.go("home")
    tab.go("offline")
    # the second row first: a button that takes the first of the list would pass the other way round
    _row(page, second).get_by_role("button", name="Remove").click()
    _row(page, second).wait_for(state="detached")
    tab.quiet()
    assert _row(page, first).count() == 1
    assert page.evaluate(HELD) == {"list": [a], "files": [f"/api/file/{a}"]}
    _row(page, first).get_by_role("button", name="Remove").click()
    page.get_by_role("heading", name=EMPTY).wait_for()
    assert page.evaluate(HELD) == {"list": [], "files": []}


def test_a_file_thats_on_the_list_twice_doesnt_keep_the_page_from_opening(sign_in):
    tab = sign_in("owner")
    tab.page.evaluate(PLANT, [_listed(900001, "Twice.txt"), _listed(900001, "Twice.txt"), _listed(900002, "Once.txt")])
    tab.go("offline")
    assert tab.page.locator("#view .it").count() == 3
    _row(tab.page, "Once.txt").get_by_role("button", name="Remove").click()      # not the first row, and only its own file goes
    _row(tab.page, "Once.txt").wait_for(state="detached")
    assert _row(tab.page, "Twice.txt").count() == 2
    _row(tab.page, "Twice.txt").first.get_by_role("button", name="Remove").click()
    _row(tab.page, "Twice.txt").first.wait_for(state="detached")
    assert tab.page.locator("#view .it").count() == 0


def test_a_list_that_cant_be_drawn_says_so_and_tries_again(sign_in):
    tab = sign_in("owner")
    tab.page.evaluate(PLANT, [None])
    tab.page.evaluate("() => { location.hash = '#/offline'; }")
    tab.page.locator("#view > .sqfail").wait_for()
    assert tab.page.locator("#view > *").count() == 1 and "This page didn't open" in tab.page.locator(".sqfail").inner_text()
    tab.page.evaluate(PLANT, [])
    tab.page.get_by_role("button", name="Try again").click()
    tab.page.locator("#view > .toolbar").wait_for()
    tab.quiet()
    assert tab.page.locator(".sqfail, .sqpage").count() == 0


def test_left_while_it_reads_it_draws_nothing_over_the_next_page(sign_in):
    tab = sign_in("owner")
    tab.page.evaluate("() => { navigator.storage.estimate = () => new Promise(done => { window.answer = done; }); location.hash = '#/offline'; }")
    tab.page.wait_for_function("() => window.answer")
    tab.page.evaluate("() => { location.hash = '#/rules'; }")
    tab.page.locator("#view h2", has_text="Rules").wait_for()
    tab.page.evaluate("() => window.answer({ usage: 1 })")
    tab.page.wait_for_timeout(200)
    assert tab.page.locator("#view h2").first.inner_text() == "Rules" and tab.page.get_by_role("heading", name=EMPTY).count() == 0


def test_remove_does_nothing_once_the_page_has_been_left_or_the_window_emptied(sign_in):
    tab = sign_in("owner")
    tab.page.evaluate(PLANT, [_listed(900001, "Stays.txt")])
    tab.go("offline")
    with tab.hold("/api/rules"):                     # the next page is on its way, and this one is still to be seen
        tab.page.evaluate("() => { location.hash = '#/rules'; }")
        tab.page.wait_for_timeout(150)
        _row(tab.page, "Stays.txt").get_by_role("button", name="Remove").dispatch_event("click")
        tab.page.wait_for_timeout(150)
        assert tab.page.evaluate(HELD)["list"] == [900001]
    tab.quiet()
    tab.go("offline")
    # somebody signed out in another tab
    tab.page.evaluate("""() => {
      window.was = document.querySelector("#view");
      window.dispatchEvent(new StorageEvent("storage", { key: "nasby-signed-out" }));
      window.was.querySelectorAll("button").forEach(b => b.click());
    }""")
    tab.page.wait_for_timeout(200)
    assert tab.page.evaluate("() => [document.body.childNodes.length, window.was.querySelectorAll('button').length]") == [0, 1]
    assert tab.page.evaluate(HELD)["list"] == [900001]
