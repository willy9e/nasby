"""What holds for every page that has moved to Svelte, as router.ts lists them (sveltePage): a page that moves is in here by itself."""
import os
import re

import pytest

from . import made_up_drive
from .conftest import ROOT

with open(os.path.join(ROOT, "app", "web", "src", "router.ts"), encoding="utf-8") as f:
    MOVED = re.findall(r'\b(\w+): sveltePage\("(\w+)", ', f.read())
# a page that says nothing without a word more in its address
ADDRESS = {"drives": f"drives/{made_up_drive.KEY}"}
PAGES = [ADDRESS.get(route, route) for route, _ in MOVED]
# What each asks the NAS for before it's drawn
ASKS = {"trash": "/api/trash", "apps": "/api/apps", "tasks": "/api/tasks", "browse": "/api/browse?path=&sort=name", "search": "/api/search?*", "analytics": "/api/analytics",
        "recycle": "/api/analytics/recycle", "check": "/api/selfcheck", f"drives/{made_up_drive.KEY}": f"/api/drives/{made_up_drive.KEY}",
        "changes": "/api/changes?days=7&kind=&folder=", "home": "/api/suggestions/groups?by=to",
        "scan": None, "offline": None}      # (Scan and Offline ask for nothing: see test_scan.py and test_offline.py)
# A page that's there before its answer has come says where the answer would be that it can't be shown (tests/browser/test_search.py)
SAYS_INSIDE = {"search"}
ASKED = [p for p in PAGES if ASKS.get(p, p)]
# An answer that no page can be made of is {}. A page that draws that as "nothing there" gets one that it can't
UNDRAWABLE = {"changes": {"total": 1}, "home": {"total": 1}}


@pytest.fixture(autouse=True)
def _a_drive_to_ask_about(nas):
    made_up_drive.put(nas)


def test_the_moved_pages_are_known_here():
    assert PAGES and all(route == name for route, name in MOVED), MOVED       # one that asks by another name than its own is never drawn
    assert ASKS.keys() == set(PAGES), "say in ASKS what the page's `load` asks for"


# Notes every time that markup is written into the page that's open, or into something in it, by anything but Svelte: that builds its nodes
# one by one, or from a <template>. The squid draws itself
WRITES = """() => {
  window.writes = [];
  const note = (el, what) => { const v = document.querySelector("#view"); if (v && (el === v || v.contains(el)) && !el.closest("nas-squid, .sqfail")) window.writes.push(`${what} on ${el.tagName}.${el.className}`); };
  for (const p of ["innerHTML", "outerHTML"]) {
    const was = Object.getOwnPropertyDescriptor(Element.prototype, p);
    Object.defineProperty(Element.prototype, p, { ...was, set(x) { note(this, p); was.set.call(this, x); } });
  }
  const add = Element.prototype.insertAdjacentHTML;
  Element.prototype.insertAdjacentHTML = function (at, x) { note(this, "insertAdjacentHTML"); add.call(this, at, x); };
}"""


@pytest.mark.parametrize("route", PAGES)
def test_only_the_component_writes_into_a_moved_page(sign_in, route):
    """Svelte loses track of what something else replaced, and leaves rows behind that belong to nothing."""
    tab = sign_in("owner")
    tab.page.evaluate(WRITES)
    tab.go("rules")
    assert tab.page.evaluate("() => window.writes.splice(0).length") > 0, "an old page writes its markup, and nothing was noted"
    tab.go(route)
    tab.page.evaluate("() => window.Nasby.mods.router.render()")                 # drawn again, as old code does
    tab.page.wait_for_timeout(4500)                                              # and Tasks by itself
    tab.quiet()
    assert tab.page.evaluate("() => window.writes") == []


@pytest.mark.parametrize("route", [r for r in ASKED if r not in SAYS_INSIDE])
def test_a_moved_page_that_cant_be_drawn_says_so_and_tries_again(sign_in, route):
    """An answer that the page can't be made of: nothing half drawn stays, and Try again opens it."""
    tab = sign_in("owner", "rules")                 # not on the page that's tried: its address wouldn't change
    tab.page.route(tab.base + ASKS[route], lambda r: r.fulfill(json=UNDRAWABLE.get(route, {})))
    tab.page.evaluate("hash => { location.hash = hash; }", f"#/{route}")
    tab.page.locator("#view > .sqfail").wait_for()
    assert tab.page.locator("#view > *").count() == 1 and "This page didn't open" in tab.page.locator(".sqfail").inner_text()
    tab.page.unroute(tab.base + ASKS[route])
    tab.page.get_by_role("button", name="Try again").click()
    tab.page.locator("#view > .toolbar, #view > .home").first.wait_for()          # a page may have two such lines; Home has none
    tab.quiet()
    assert tab.page.locator(".sqfail, .sqpage").count() == 0


@pytest.mark.parametrize("route", PAGES)
def test_a_moved_page_stays_to_be_seen_until_the_next_one_comes_but_has_ended(sign_in, route):
    """As with every page: what's on the screen isn't taken away before there's something else. But its buttons do nothing any more."""
    tab = sign_in("owner", route)
    was = tab.page.evaluate("() => document.querySelector('#view').innerText")
    with tab.hold("/api/rules"):
        tab.page.evaluate("() => { location.hash = '#/rules'; }")
        tab.page.wait_for_timeout(150)
        assert tab.page.evaluate("() => document.querySelector('#view').innerText") == was
        tab.page.evaluate("() => document.querySelectorAll('#view button:not([data-act])').forEach(b => b.click())")
        tab.page.wait_for_timeout(100)
        assert tab.page.locator(".popmenu, .toast").count() == 0
        tab.page.locator(".sqpage").wait_for()                                   # the squid over it, as ever
    tab.page.locator("#view h2", has_text="Rules").wait_for()
    tab.quiet()


# an empty Offline page has no button, and Home has one only while something needs the person: test_offline.py and test_home.py have one
@pytest.mark.parametrize("route", [p for p in PAGES if p not in ("offline", "home")])
def test_a_moved_page_has_ended_before_the_window_is_emptied(sign_in, route):
    """Somebody signed out in another tab: this one is put away at once, and nothing of the page goes on in it."""
    tab = sign_in("owner", route)
    assert tab.page.locator("#view button:not([data-act])").count() > 0
    # what it drew is kept hold of: it follows nothing any more, also not who is signed in, and its buttons do nothing
    was, now = tab.page.evaluate("""() => {
      window.was = document.querySelector("#view"); const s = window.Nasby.mods.state, was = window.was.textContent;
      window.dispatchEvent(new StorageEvent("storage", { key: "nasby-signed-out" }));
      s.setMe({ ...s.S.cfg.me, owner: false, admin: false });
      return new Promise(done => setTimeout(() => done([was, window.was.textContent]), 50));
    }""")
    assert now == was
    assert tab.page.evaluate("() => document.body.childNodes.length") == 0
    tab.answers.clear()
    tab.page.evaluate("() => window.was.querySelectorAll('button:not([data-act])').forEach(b => b.click())")
    assert tab.page.evaluate("() => document.body.childNodes.length") == 0, "a button of it still opens a menu, or says something"
    tab.page.wait_for_timeout(4500)                                              # Tasks asks every four seconds
    asks = ASKS[route]                                   # (one that ends in * stands for whatever follows)
    assert [r.url for r in tab.answers if (asks and (asks[:-1] in r.url if asks.endswith("*") else r.url.endswith(asks))) or r.request.method != "GET"] == []


def test_a_page_that_draws_nothing_is_told_also_after_a_page_that_has_moved(sign_in):
    """A page that has moved puts what it drew back as it's left, for the next one to draw over. That isn't the next one drawing: or the tests
    and the bench would take a page that never comes for one that did."""
    tab = sign_in("owner")
    with tab.hold("/api/trash"), pytest.raises(AssertionError, match="drew nothing"):
        tab.go("trash")
    tab.quiet()
