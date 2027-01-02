"""A file's details, the panel that opens beside a page (app/web/src/ui/drawer/, preview.ts): opened from every kind of list, closed, changed, and
what comes late. What's drawn of which file, and for whom, without a browser: tests/test_drawer.py."""
import itertools
import json
import re

import pytest

from . import pictures as P
from .conftest import HIDDEN, PEOPLE

COUNT = itertools.count(1)
TITLE, LIST = "#pv.open .pvtitle", "browse/Documents/Home"
# Notes whatever writes into the details, or takes something out of them, but for Svelte: that makes its parts in a template of its own, and
# the few things that are still put together as text go through ui/OldHtml, which does too
WRITES = """() => {
  window.writes = [];
  const note = (el, what) => { const pv = document.querySelector("#pv"); if (el === pv || pv?.contains(el)) window.writes.push(`${what} on ${el.tagName}.${el.id || el.className}`); };
  for (const p of ["innerHTML", "outerHTML"]) {
    const was = Object.getOwnPropertyDescriptor(Element.prototype, p);
    Object.defineProperty(Element.prototype, p, { ...was, set(x) { note(this, p); was.set.call(this, x); } });
  }
  const add = Element.prototype.insertAdjacentHTML;
  Element.prototype.insertAdjacentHTML = function (at, x) { note(this, "insertAdjacentHTML"); add.call(this, at, x); };
}"""


@pytest.fixture
def papers(nas):
    """papers(2, ".txt") makes a folder with that many made-up files, and gives its address and their numbers"""
    def make(n, ext=".txt"):
        path = f"Documents/Details/Folder {next(COUNT):02}"
        return f"browse/{path}", nas.add({f"{path}/Paper {i}{ext}": f"Made-up {path} {i}".encode() for i in range(n)})
    return make


def _made(tab, *files, **also):
    """The made-up files of the pictures are on the NAS: gives {address: what it says}, which a test may change, and every other request for them
    that was made, as [method, address, what was sent]"""
    asked, told = [], {}
    for it in files:
        told |= {f"/api/items/{it['id']}": it, f"/api/items/{it['id']}/reminders": [], f"/api/items/{it['id']}/faces": [], f"/api/pdf/{it['id']}/form": {"fields": []}}
    told |= {k.replace("__", "/"): v for k, v in also.items()} | {"/api/browse": P.BROWSE}

    def say(r):
        at = r.request.url.removeprefix(tab.base).split("?")[0]
        if r.request.method != "GET" or at not in told and not at.startswith("/api/file/"):
            asked.append([r.request.method, at, r.request.post_data_json if r.request.post_data else None])
        said = told.get(f"{r.request.method} {at}", told.get(at))
        if callable(said):
            said = said(r.request)
        if isinstance(said, int):
            r.fulfill(status=said, json={"detail": "Made-up refusal"})
        elif isinstance(said, bytes):
            r.fulfill(content_type="image/png", body=said)
        elif said is None:
            # (a whole page: of one without these Firefox warns, that it's in quirks mode and names no encoding)
            r.fulfill(content_type="text/html; charset=utf-8", body="<!DOCTYPE html><p>made up")
        else:
            r.fulfill(json=said)
    tab.page.route(re.compile(r"/api/(items|file|thumb|pdf)/9000\d\d|/api/(reminders|faces|conversions)/|/api/unpack/|/api/browse\?"), say)
    return told, asked


def _open(tab, id_):
    tab.page.evaluate("id => window.Nasby.mods.preview.openPreview(id)", id_)


def _said(page):
    return page.locator(".toast").all_inner_texts()


def _write(tab, method="PATCH"):
    return tab.page.expect_response(lambda r: r.request.method == method)


# ---------------------------------------------------------------- from every list, and gone again
NAME = {"home": "Home", "review": "Review"}


@pytest.mark.parametrize("route", ["home", LIST, "search?q=a", "analytics", "deadlines", "review"])
def test_it_opens_from_a_list_and_closes(sign_in, route):
    """Pages that have moved, and pages that haven't: pressed there, the details are that file's. They're emptied once they're out of sight."""
    tab = sign_in("owner", route)
    page, pv = tab.page, tab.page.locator("#pv")
    file = page.locator('#view [data-act="open"]').first
    number, at = file.get_attribute("data-id"), tab.at()
    it = page.request.get(f"{tab.base}/api/items/{number}").json()
    assert pv.get_attribute("aria-hidden") == "true" and pv.locator("*").count() == 0
    for close in (lambda: pv.get_by_role("button", name="Close", exact=True).click(), lambda: page.keyboard.press("Escape")):
        file.click()
        page.locator(TITLE).wait_for()
        assert page.locator(TITLE).inner_text() == (it["title"] or it["name"]) and pv.locator(".pvwhere").get_attribute("title") == it["path"]
        assert pv.get_attribute("aria-hidden") == "false" and tab.at() == at                       # an address isn't made for it
        tab.quiet()
        close()
        assert pv.get_attribute("class") == "pv" and pv.get_attribute("aria-hidden") == "true" and page.locator("html.pvdock, #view .it.on").count() == 0
        page.wait_for_function("() => !document.querySelector('#pv').hasChildNodes()")
    tab.quiet()


def test_it_opens_from_photos_an_album_a_person_and_an_add_on(sign_in, nas):
    """Their photos open large instead; the details come by an address, from the search box at the top, or from what a page calls them by."""
    tab = sign_in("owner")
    page = tab.page
    _made(tab, P.PHOTO, P.BILL)
    for route in ("photos", "albums", "people"):
        tab.peek(f"{route}?open=900002")
        page.locator(TITLE, has_text="Garden.jpg").wait_for()
        tab.peek(route)
        assert page.locator("#pv.open").count() == 0
    year = {"year": 2025, "count": 1, "groups": [{"kind": "made", "label": "Made up", "docs": [P.BILL]}], "missing": [], "rentals": []}
    page.route(tab.base + "/api/taxes/*", lambda r: r.fulfill(json=year))
    tab.go("taxes")
    page.locator('#view [data-act="open"]').click()
    page.locator(TITLE, has_text=P.BILL["title"] or P.BILL["name"]).wait_for()
    page.keyboard.press("Control+k")
    page.locator(".palette input").fill("insurance")
    page.locator(".palette").get_by_text("Home insurance policy").first.click()
    page.locator("#pv .pvwhere[title='Documents/Home/Home insurance policy.pdf']").wait_for()
    tab.quiet()


def test_another_page_closes_it_and_the_next_file_takes_its_place(sign_in, papers):
    at, ids = papers(3)
    tab = sign_in("owner", at)
    page = tab.page
    rows = page.locator("#results .it")
    rows.nth(0).locator(".name").click()
    page.locator(TITLE, has_text="Paper 0").wait_for()
    assert page.locator("html.pvdock").count() == 1                            # Browse makes room for it
    page.evaluate("() => { document.querySelector('#pv .body').scrollTop = 200; }")
    rows.nth(1).locator(".name").click()
    page.locator(TITLE, has_text="Paper 1").wait_for()
    assert page.locator("#pv header").count() == 1 and page.evaluate("() => document.querySelector('#pv .body').scrollTop") == 0
    assert page.eval_on_selector_all("#results .it.on", "l => l.map(x => Number(x.dataset.id))") == ids[1:2]
    tab.go("rules")
    assert page.locator("#pv.open, html.pvdock").count() == 0
    page.go_back()                                                          # the address never had the file in it
    page.locator("#results .it").first.wait_for()
    assert page.locator("#pv.open").count() == 0
    tab.peek(f"{at}?open={ids[2]}")                                         # but a link may name one: an email's
    page.locator(TITLE, has_text="Paper 2").wait_for()
    assert page.eval_on_selector_all("#results .it.on", "l => l.map(x => Number(x.dataset.id))") == ids[2:]


def test_a_file_that_may_not_be_seen_is_as_one_thats_gone(sign_in, nas):
    """Neither the words nor anything else tell a file that's hidden from one that was never there."""
    where = {"private": "Users/alex/", "sensitive": "Photos/2026/"}
    found = nas.call("GET", "/api/search?q=keepsake&limit=50&offset=0", cookie=nas.cookies["owner"])[0]["results"]
    ids = {what: next(x["id"] for x in found if x["path"].startswith(at)) for what, at in where.items()}
    tab = sign_in("viewer", "browse/Documents")
    page, told = tab.page, {}
    for what, number in {**ids, "gone": 99_999_999}.items():
        _try = "id => window.Nasby.mods.preview.openPreview(id).then(() => 'opened', e => e.message)"
        told[what] = [page.evaluate(_try, number), page.locator("#pv").evaluate("e => e.outerHTML")]
    assert told["private"][0].lower() == told["sensitive"][0].lower() == told["gone"][0].lower() == "not found"
    assert len({x[1] for x in told.values()}) == 1 and 'class="pv"' in told["gone"][1] and page.locator("#pv *").count() == 0
    tab.wrong.clear()
    tab = sign_in("owner", LIST)                                            # one that's deleted elsewhere while the list still has it
    tab.page.route(re.compile(r"/api/items/\d+$"), lambda r: r.fulfill(status=404, json={"detail": "Not found"}))
    tab.page.locator("#results .it .name").first.click()
    tab.page.locator(".toast", has_text="Not found").wait_for()
    assert tab.page.locator("#pv.open, #results .it.on").count() == 0
    assert tab.wrong and all("404" in x for x in tab.wrong)
    tab.wrong.clear()


def test_signed_out_elsewhere_nothing_of_it_is_left(sign_in):
    tab = sign_in("owner", LIST)
    page = tab.page
    page.locator("#results .it .name").first.click()
    page.locator(TITLE).wait_for()
    tab.quiet()
    kept = page.evaluate("""() => { window.pv = document.querySelector("#pv"); window.dispatchEvent(new StorageEvent("storage", { key: "nasby-signed-out" }));
      return [window.pv.childNodes.length, document.body.childNodes.length, window.Nasby.mods.state.S.openItem]; }""")
    assert kept == [0, 0, None]


# ---------------------------------------------------------------- what comes late
def test_the_file_pressed_last_is_the_one_thats_shown(sign_in, papers):
    at, ids = papers(2)
    tab = sign_in("owner", at)
    page, rows = tab.page, tab.page.locator("#results .it .name")
    with tab.hold(f"/api/items/{ids[0]}"):
        rows.nth(0).click()
        rows.nth(1).click()
        page.locator(TITLE, has_text="Paper 1").wait_for()
    tab.quiet()
    assert page.locator(TITLE).inner_text() == "Paper 1.txt"
    with tab.hold(f"/api/items/{ids[0]}"):                                     # left before it came: it doesn't lie over the next page
        rows.nth(0).click()
        tab.page.wait_for_timeout(50)
        tab.page.evaluate("() => { location.hash = '#/rules'; }")
        page.locator("#view h2", has_text="Rules").wait_for()
    tab.quiet()
    assert page.locator("#pv.open").count() == 0


def test_a_file_pressed_while_the_open_one_is_being_deleted_opens(sign_in, papers):
    """The details that are on their way aren't the deleted file's: closing them with it left the file pressed since unopened."""
    at, ids = papers(2)
    tab = sign_in("owner", at)
    page, rows = tab.page, tab.page.locator("#results .it .name")
    rows.nth(0).click()
    page.locator(TITLE, has_text="Paper 0").wait_for()
    tab.quiet()
    page.on("dialog", lambda d: d.accept())
    trash = []
    page.route(tab.base + "/api/fs/trash", trash.append)                    # not answered until the other file has been pressed
    with tab.hold(f"/api/items/{ids[1]}") as held:
        page.locator("#pv .pvmore summary").click()
        page.locator("#pv").get_by_role("menuitem", name="Move to Trash").click()
        page.locator(f'#results [data-act="open"][data-id="{ids[1]}"]').first.click()
        page.wait_for_timeout(100)
        assert len(trash) == 1 and len(held) == 1
        trash.pop().continue_()
        page.locator(".toast", has_text="Trash").wait_for()
        page.wait_for_timeout(300)
    page.locator(TITLE, has_text="Paper 1").wait_for()
    page.wait_for_timeout(400)
    assert page.locator(TITLE).inner_text() == "Paper 1.txt"
    tab.quiet()


def test_what_comes_late_for_one_file_isnt_shown_in_another_ones(sign_in):
    """Its reminders, its earlier versions, its faces and whether it can be filled in: each is asked for on its own."""
    tab = sign_in("owner", LIST)
    page = tab.page
    first, second = {**P.BILL, "versions": 3, "title": "First"}, {**P.SCAN, "versions": 3, "title": "Second"}
    _made(tab, first, second, **{"/api/items/900003/reminders": P.REMINDERS, "/api/items/900003/versions": P.VERSIONS, "/api/pdf/900003/form": {"fields": [{"readonly": False}]}})
    late = re.compile(r"/api/(items/900003/(reminders|versions)|pdf/900003/form)$")
    held = []
    page.route(late, held.append)
    _open(tab, 900003)
    page.locator("#pv [role=tab]", has_text="File info").click()
    page.locator("#pv button", has_text="Show them").click()
    page.wait_for_timeout(100)
    _open(tab, 900001)
    assert page.locator(TITLE).inner_text() == "Second" and len(held) == 3
    page.unroute(late)
    for r in held:
        r.fallback()
    tab.quiet()
    assert page.locator("#pv .verlist, #pv .pvrem .row.small, #pv a[href^='#/form/']").count() == 0
    _open(tab, 900003)                                                          # its own do come
    page.locator("#pv .pvrem", has_text="Renew <it>").wait_for(state="attached")
    page.locator('#pv a[href="#/form/900003"]').wait_for(state="attached")


# ---------------------------------------------------------------- what's typed
def test_what_is_typed_is_saved_to_that_file_and_shown_in_the_list(sign_in, papers):
    """A box is left by pressing another file: what was typed in it is the first one's, whose row says so, and the other one stays open."""
    at, ids = papers(2)
    tab = sign_in("owner", at)
    page, rows = tab.page, tab.page.locator("#results .it .name")
    rows.nth(0).click()
    page.locator(TITLE, has_text="Paper 0").wait_for()
    tab.quiet()
    page.locator("#pv [data-d=title]").fill("A made-up title")
    with _write(tab) as sent:
        rows.nth(1).click()
    assert sent.value.url.endswith(f"/api/items/{ids[0]}")
    page.locator(TITLE, has_text="Paper 1").wait_for()
    tab.quiet()
    assert rows.all_text_contents() == ["A made-up title", "Paper 1.txt"] and page.locator(TITLE).inner_text() == "Paper 1.txt"
    for field, what, kept in (("doc_type", "bill", "bill"), ("correspondent", "  Made-up Shop ", "Made-up Shop"), ("amount", "12.5", 12.5), ("doc_date", "2026-02-01", "2026-02-01"), ("expires", "2031-02-03", "2031-02-03")):
        box = page.locator(f"#pv [data-d={field}]")
        with _write(tab) as sent:
            box.select_option(what) if field == "doc_type" else box.fill(what)
            if field in ("correspondent", "amount"):                         # (one with a date is saved as soon as that's whole)
                box.press("Tab")
        assert sent.value.json()[field] == kept, field
    for box, field, what in (("#pvsum", "summary", "Made-up words"), ("#pvcat", "category", None)):
        with _write(tab) as sent:
            if what:
                page.locator(box).fill(what)
                page.locator(box).press("Tab")
            else:
                page.locator(box).select_option(index=1)
        assert sent.value.json()[field] and sent.value.url.endswith(f"/api/items/{ids[1]}")
    tab.quiet()


def _tags(page):
    return page.locator("#pvtags .chip").all_inner_texts()


def test_two_tags_typed_one_right_after_the_other_both_stay(sign_in, nas, papers):
    """The list of tags goes out whole: the second went out with the list from before the first, and took it off again."""
    at, ids = papers(2)
    tab = sign_in("owner", at)
    page = tab.page
    page.locator("#results .it .name").nth(0).click()
    page.locator("#pvtag").fill("first")
    page.keyboard.press("Enter")
    assert page.locator("#pvtag").input_value() == ""                       # at once: the next can be typed
    page.keyboard.type("second")
    page.keyboard.press("Enter")
    page.keyboard.type("thi")
    page.wait_for_function("() => document.querySelectorAll('#pvtags .chip').length === 2")
    tab.quiet()
    assert _tags(page) == ["first", "second"] and page.locator("#pvtag").input_value() == "thi"       # what's being typed stays, drawn again or not
    assert page.evaluate("() => document.activeElement.id") == "pvtag"
    page.locator("#pvtag").fill("")
    with _write(tab):                                                       # taken off on the way to another file: that one's stay as they are
        page.locator("#pvtags .chip button").nth(0).click()
        page.locator("#results .it .name").nth(1).click()
    page.locator(TITLE, has_text="Paper 1").wait_for()
    tab.quiet()
    assert _tags(page) == [] and nas.call("GET", f"/api/items/{ids[0]}", cookie=nas.cookies["owner"])[0]["tags"] == ["second"]
    assert nas.call("GET", f"/api/items/{ids[1]}", cookie=nas.cookies["owner"])[0]["tags"] in ([], None)


def test_a_tag_that_couldnt_be_saved_is_back_in_its_box(sign_in, papers):
    at, _ = papers(1)
    tab = sign_in("owner", at)
    page = tab.page
    page.locator("#results .it .name").click()
    page.locator(TITLE).wait_for()
    page.route(re.compile(r"/api/items/\d+$"), lambda r: r.fulfill(status=403, json={"detail": "Made-up refusal"}) if r.request.method == "PATCH" else r.fallback())
    page.locator("#pvtag").fill("made up")
    page.keyboard.press("Enter")
    page.locator(".toast", has_text="Made-up refusal").wait_for()
    assert page.locator("#pvtag").input_value() == "made up" and _tags(page) == []
    assert tab.wrong and all("403" in x for x in tab.wrong)
    tab.wrong.clear()


def test_what_is_typed_goes_to_the_file_it_was_typed_for_when_another_opens_under_it(sign_in, papers):
    """Nothing was pressed, so the box wasn't left first: the next file's details take its place, as from a link in an address."""
    at, ids = papers(2)
    tab = sign_in("owner", at)
    page = tab.page
    page.locator("#results .it .name").nth(0).click()
    page.locator(TITLE, has_text="Paper 0").wait_for()
    tab.quiet()
    page.locator("#pv [data-d=title]").fill("A made-up title")
    writes = []
    page.on("request", lambda r: writes.append(r) if r.method == "PATCH" else None)
    with _write(tab) as sent:
        _open(tab, ids[1])
    assert sent.value.url.endswith(f"/api/items/{ids[0]}") and sent.value.request.post_data_json == {"title": "A made-up title"}
    page.locator(TITLE, has_text="Paper 1").wait_for()
    tab.quiet()
    assert len(writes) == 1


def test_a_box_thats_typed_in_is_left_before_its_details_are_closed(sign_in, papers):
    """Chrome says that a box has changed as it's taken away, Firefox and Safari don't: so it's left first, while it's still there."""
    at, ids = papers(1)
    tab = sign_in("owner", at)
    page = tab.page
    page.locator("#results .it .name").click()
    page.locator(TITLE).wait_for()
    tab.quiet()
    page.locator("#pv [data-d=title]").fill("A made-up title")
    with _write(tab) as sent:
        left = page.evaluate("""() => {
          let changed = 0; addEventListener("change", () => changed++, true);
          window.Nasby.mods.preview.closePreview();
          return [changed, document.querySelector("#pv").contains(document.activeElement)];   // at once: they're emptied only once out of sight
        }""")
    assert left == [1, False]
    assert sent.value.url.endswith(f"/api/items/{ids[0]}") and sent.value.request.post_data_json == {"title": "A made-up title"}
    tab.quiet()


def test_each_opening_listens_for_clicks_once(sign_in, papers):
    """Each opening is new details, and what they listen for on the panel ends with them: or every file opened would leave one more behind."""
    at, ids = papers(3)
    tab = sign_in("owner", at)
    page = tab.page
    page.evaluate("""() => {
      const pv = document.querySelector("#pv"), add = pv.addEventListener, off = pv.removeEventListener;
      window.listening = new Set();
      pv.addEventListener = function (type, fn, how) { if (type === "click") window.listening.add(fn); add.call(this, type, fn, how); };
      pv.removeEventListener = function (type, fn, how) { if (type === "click") window.listening.delete(fn); off.call(this, type, fn, how); };
    }""")
    for number in ids * 2:
        _open(tab, number)
        assert page.evaluate("() => window.listening.size") == 1
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.querySelector('#pv').hasChildNodes() && window.listening.size === 0")


def test_back_after_signing_out_loads_the_page_anew(sign_in):
    """A browser that kept the page shows it again on Back. It was put away empty as it was left, so it has to be asked for anew:
    what ends the details ran a second time, on a page with nothing in it, and stopped before that."""
    tab = sign_in("owner")
    page = tab.page
    page.evaluate("() => { window.old = true; localStorage.setItem('nasby-signed-out', 'since'); window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })); }")
    assert page.evaluate("() => document.body.childNodes.length") == 0 and tab.wrong == []
    with page.expect_event("load", timeout=5000):
        page.evaluate("() => { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); }")
    page.wait_for_function("() => !window.old && document.querySelector('#view > :not(.sqboot)')")
    tab.quiet()
    assert tab.wrong == []


@pytest.mark.parametrize("refused", [False, True])
def test_a_photo_is_shown_by_the_nas_smaller_picture(sign_in, refused):
    """Not by the whole file. Where the NAS refuses it (a sensitive photo, for an account that hides them), its extension stands there."""
    tab = sign_in("owner", LIST)
    page = tab.page
    _made(tab, {**P.PHOTO, "live_id": None})
    pictures = []
    page.on("request", lambda r: pictures.append(r.url.removeprefix(tab.base)) if "/900002" in r.url and "/api/items/" not in r.url else None)
    page.route(tab.base + "/api/thumb/900002?size=large", lambda r: r.fulfill(status=404) if refused else r.fulfill(content_type="image/png", body=P.THUMBS["/api/thumb/900002"]))
    _open(tab, 900002)
    page.locator("#pv .media .badge-ext" if refused else "#pv .media img").wait_for()
    tab.quiet()
    assert pictures == ["/api/thumb/900002?size=large"]
    assert page.locator("#pv .media img").count() == (0 if refused else 1) and (not refused or page.locator("#pv .media .badge-ext").inner_text().lower() == "jpg")


# ---------------------------------------------------------------- More, and the tabs
def test_more_by_mouse_and_keyboard(sign_in):
    tab = sign_in("owner")
    page = tab.page
    _made(tab, P.BILL, P.PHOTO)
    tab.go(LIST)
    _open(tab, 900003)
    menu, rows = page.locator("#pv .pvmore[open]"), page.locator("#pv .pvmore").get_by_role("menuitem")
    page.locator("#pv .pvmore summary").focus()
    page.keyboard.press("Enter")
    menu.wait_for()
    assert rows.count() > 5
    page.wait_for_function("said => document.activeElement.innerText === said", arg=rows.first.inner_text())
    page.keyboard.press("End")
    assert page.evaluate("() => document.activeElement.innerText") == "Move to Trash"
    page.keyboard.press("Escape")                                           # the menu alone, and back to its button
    assert menu.count() == 0 and page.evaluate("() => document.activeElement.tagName") == "SUMMARY" and page.locator("#pv.open").count() == 1
    page.keyboard.press("Enter")
    page.locator("#pv .pvtitle").click()                                    # a click elsewhere in them
    assert menu.count() == 0
    page.locator("#pv [role=tab]", has_text="File info").click()
    page.locator("#pv .pvmore summary").click()
    rows.filter(has_text="Edit details").click()                            # to the boxes, whichever tab was open
    assert menu.count() == 0 and page.evaluate("() => document.activeElement.dataset.d") == "title" and page.locator("#pvp-details").is_visible()
    page.locator("#pv .pvmore summary").click()
    rows.filter(has_text="Select").click()                                  # ticking begins with this file, and they're out of the way
    assert page.locator("#pv.open").count() == 0 and page.locator("#results .it.sel").get_attribute("data-id") == "900003"


def test_the_tab_stays_from_file_to_file(sign_in):
    tab = sign_in("owner", LIST)
    page = tab.page
    _made(tab, P.BILL, {**P.SCAN, "text_preview": None}, P.PHOTO)
    on = lambda: page.eval_on_selector_all("#pv [role=tab]", "l => l.filter(x => x.ariaSelected === 'true').map(x => [x.textContent, document.getElementById(x.getAttribute('aria-controls')).hidden])")
    _open(tab, 900003)
    assert on() == [["Details", False]]
    page.locator("#pv [role=tab]", has_text="Text in it").click()
    assert on() == [["Text in it", False]] and page.locator("#pvp-details").is_hidden() and "Made-up <b>words</b> in it" in page.locator("#pvp-text").inner_text()
    _open(tab, 900001)
    assert on() == [["Details", False]]                                      # it has no text
    _open(tab, 900003)
    assert on() == [["Text in it", False]]
    page.locator("#pv [role=tab]", has_text="Details").click()


# ---------------------------------------------------------------- what's done to the file
def test_a_pdf_that_needs_a_password(sign_in):
    tab = sign_in("owner", LIST)
    page = tab.page
    told, asked = _made(tab, P.SCAN, **{"POST /api/items/900001/pdf-password": 400})
    _open(tab, 900001)
    page.locator("#pvlock button", has_text="Read it").click()              # nothing typed: nothing is sent
    assert asked == [] and page.evaluate("() => document.activeElement.id") == "pvlockpw"
    page.keyboard.type("made-up word")
    page.keyboard.press("Enter")
    page.locator(".toast", has_text="Made-up refusal").wait_for()
    assert page.locator("#pvlock button", has_text="Read it").is_enabled() and asked == [["POST", "/api/items/900001/pdf-password", {"password": "made-up word"}]]
    told |= {"POST /api/items/900001/pdf-password": {"words": 3, "copies": 2}, "/api/items/900001": {**P.SCAN, "pdf_lock": "open"}}
    page.keyboard.press("Enter")
    page.locator(".toast", has_text="Read. It's filed again in a moment. Its 2 identical copies were read too.").wait_for()
    page.locator("#pv", has_text="the one you typed, which wasn't saved").wait_for()
    told["/api/items/900001"] = P.SCAN
    _open(tab, 900001)
    told["/api/items/900001"] = {**P.SCAN, "pdf_lock": "skip"}
    page.locator("#pvlock button", has_text="Skip").click()
    page.locator("#pvlock", has_text="You skipped it").wait_for()
    assert asked[-1] == ["POST", "/api/items/900001/pdf-password", {"skip": True}]
    assert tab.wrong and all("400" in x for x in tab.wrong)
    tab.wrong.clear()


def test_earlier_versions_and_the_original_are_put_back_once_asked(sign_in):
    tab = sign_in("owner", LIST)
    page, asks = tab.page, []
    told, asked = _made(tab, {**P.BILL, "versions": 3}, **{"/api/items/900003/versions": P.VERSIONS, "POST /api/items/900003/versions/2/restore": {}, "POST /api/conversions/1/restore": {}})
    answer = [False]
    page.on("dialog", lambda d: (asks.append(d.message), d.accept() if answer[0] else d.dismiss()))
    page.evaluate("() => { const s = window.Nasby.mods.state; s.setOptions({ ...s.S.cfg.ui, 'ui.confirm': 'always' }, s.S.cfg.ui_locked); }")      # or it's only asked before something is deleted
    _open(tab, 900003)
    page.locator("#pv [role=tab]", has_text="File info").click()
    page.locator("#pvver button", has_text="Show them").click()
    page.locator("#pvver .verlist").wait_for()
    assert page.locator("#pvver .name").all_text_contents() == ["Now", "Saved Mar 2, 2026 7:00 AM", "Saved Mar 1, 2026 7:00 AM"]
    assert page.locator("#pvver a").evaluate_all("l => l.map(a => a.getAttribute('href'))") == [f"/api/items/900003/versions/{n}/file" for n in (2, 1)]
    for _ in range(2):
        page.locator("#pvver button", has_text="Put back").first.click()
        assert (asked != []) == answer[0]
        answer[0] = True
    page.locator(".toast", has_text="Put back").wait_for()
    page.locator("#pvver button", has_text="Show them").wait_for()           # drawn again, as the file is now
    told["/api/items/900003"] = {**P.BILL, "conversion": None}
    page.locator("#pv button", has_text="Restore original").click()
    page.locator("#pv button", has_text="Restore original").wait_for(state="detached")
    assert asks == ["Put this version back? The file as it is now is kept as a version too, so you can undo it."] * 2 + ["Put the original file back? The searchable copy goes to the Trash."]
    assert [x[:2] for x in asked if x[0] == "POST"] == [["POST", "/api/items/900003/versions/2/restore"], ["POST", "/api/conversions/1/restore"]]
    page.locator("#pv [role=tab]", has_text="Details").click()


def test_reminders_are_added_and_dropped(sign_in, papers):
    at, _ = papers(1)
    tab = sign_in("owner", at)
    page = tab.page
    page.locator("#results .it .name").click()
    page.locator("#pvrem button", has_text="Remind me").click()
    box = page.locator(".modal-bg")
    box.locator("input[type=date]").fill("2031-04-05")
    with _write(tab, "POST"):
        box.get_by_role("button", name="Save").or_(box.get_by_role("button", name="Remind me")).click()
    page.locator("#pvrem .row.small", has_text="Apr 5, 2031").wait_for()
    with _write(tab, "DELETE"):
        page.locator("#pvrem").get_by_role("button", name="Remove").click()
    page.locator("#pvrem .row.small").wait_for(state="detached")
    assert page.locator("#pvrem button", has_text="Remind me").count() == 1
    tab.quiet()


def test_faces_are_named_and_taken_out(sign_in):
    tab = sign_in("owner", LIST)
    page = tab.page
    told, asked = _made(tab, P.PHOTO, **{"/api/items/900002/faces": P.FACES, "POST /api/faces/900102": {}, "POST /api/faces/900101": {}})
    page.route(re.compile(r"/api/people(/.*)?$"), lambda r: (asked.append([r.request.method, "people", r.request.post_data_json if r.request.post_data else None]), r.fulfill(json={"id": 900202})))
    _open(tab, 900002)
    chips = page.locator("#pvfaces .facechip")
    page.locator("#pvfaces", has_text="Made-up <Anna>").wait_for()
    assert chips.count() == 2
    told["/api/items/900002/faces"] = [P.FACES[0], {**P.FACES[1], "person_id": 900_202, "name": "Made-up Bert"}]
    page.once("dialog", lambda d: d.accept("Made-up Bert"))
    page.locator("#pvfaces [data-act=faceName]").first.click()
    page.locator("#pvfaces", has_text="Made-up Bert").wait_for()
    assert any(x[0] == "POST" for x in asked)
    page.locator("#pvfaces [data-act=faceWrong]").first.click()
    page.locator(".toast", has_text="Taken out of that person").wait_for()
    assert chips.count() == 1 and "Made-up Bert" in page.locator("#pvfaces").inner_text() and [x for x in asked if x[0] == "POST"][-1] == ["POST", "/api/faces/900101", {"person": None}]
    told["/api/items/900002/faces"] = []                                     # a photo without any says nothing of it
    _open(tab, 900002)
    tab.quiet()
    assert page.locator("#pvfaces").inner_text() == ""


def test_marked_as_sensitive_its_covered_where_it_stands(sign_in):
    """On every page that shows it: the strip over Search and a person's page (still old) beside the details' own button. How an account wants
    it, blurred, hidden or shown, is its own."""
    tab = sign_in("owner")
    page = tab.page
    told, _ = _made(tab, P.PHOTO)
    told["POST /api/items/900002/sensitive"] = lambda r: told.update({"/api/items/900002": {**P.PHOTO, "sensitive": r.post_data_json["on"]}}) or {}
    page.route(tab.base + "/api/pictures/search?*", lambda r: r.fulfill(json={"on": True, "items": [{"id": n, "name": f"{n}.jpg", "kind": "image", "sensitive": False} for n in (900002, 900007)]}))
    page.route(re.compile(r"/api/search\?"), lambda r: r.fulfill(json={"results": [], "total": 0, "query": "", "mode": "best", "related": []}))
    how = "how => { const s = window.Nasby.mods.state; s.S.cfg.pictures = true; s.setOptions({ ...s.S.cfg.ui, 'photos.sensitive': how }, s.S.cfg.ui_locked); }"
    strip, old = "#picstrip .pgrid > a", "#view .pgrid > a"

    def mark(said):
        _open(tab, 900002)
        page.locator("#pv .pvmore summary").click()
        page.locator("#pv").get_by_role("menuitem", name=said).click()
        page.locator(".toast", has_text="arked as ").last.wait_for()
        page.wait_for_function("() => !document.querySelector('#pv .pvmore[open]')")
        page.locator("#pv .pvmore summary").click()                          # the line says the other way round now
        other = "Not sensitive" if said.startswith("Mark") else "Mark as sensitive"
        assert page.locator("#pv").get_by_role("menuitem", name=other).count() == 1
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")

    def old_page():                                                        # a page that puts its tiles in itself, as People and Ask do
        tab.peek("home")
        tab.go("rules")
        page.evaluate("""() => { document.querySelector("#view").innerHTML = `<div class="pgrid"><a data-id="900002"></a><a data-id="900007"></a></div>`; }""")
    for draw, tiles in ((lambda: (tab.peek("home"), tab.go("search?q=keep")), strip), (old_page, old)):
        for setting, left, covered in (("blur", 2, 1), ("show", 2, 0), ("hide", 1, 0)):
            page.evaluate(how, setting)
            told["/api/items/900002"] = P.PHOTO
            draw()
            assert (page.locator(tiles).count(), page.locator(f"{tiles}.sens").count()) == (2, 0)
            mark("Mark as sensitive")
            assert (page.locator(tiles).count(), page.locator(f"{tiles}.sens").count()) == (left, covered), (setting, tiles)
            if setting == "blur":
                mark("Not sensitive")
                assert page.locator(f"{tiles}.sens").count() == 0
    tab.quiet()


def test_kept_offline_its_line_says_so(sign_in, papers):
    """Kept already, the line offers to bring the copy up to date, here too, and the file it's about is the one that's asked for."""
    at, _ = papers(2)
    tab = sign_in("owner", at)
    page = tab.page
    words = lambda: page.locator("#pv .pvmore [data-act=keepOffline]").inner_text()
    page.locator("#results .it .name").nth(0).click()
    page.locator("#pv .pvmore summary").click()
    assert words() == "Keep offline"
    page.locator("#pv .pvmore [data-act=keepOffline]").click()
    page.locator("#pv .pvmore [data-act=keepOffline]", has_text="Update the offline copy").wait_for(state="attached")
    for i, said in ((1, "Keep offline"), (0, "Update the offline copy")):
        page.locator("#results .it .name").nth(i).click()
        page.locator(TITLE, has_text=f"Paper {i}").wait_for()
        page.locator("#pv .pvmore summary").click()
        page.wait_for_timeout(100)
        assert words() == said
        page.keyboard.press("Escape")
    tab.quiet()


# ---------------------------------------------------------------- an archive
def test_an_archive_is_looked_into_and_unpacked(sign_in):
    """(The NAS's own side is tests/test_archives.py: the tools it opens one with aren't on every computer.)"""
    tab = sign_in("owner")
    page = tab.page
    files = ["Letters/a <b>.txt", "page.html", *(f"Note {n:02}.txt" for n in range(12))]
    inside = {**P.INSIDE, "files": [{"path": x, "size": 1, "modified": None, "locked": False} for x in files], "count": 14, "locked": False, "cut": False}
    job = {**P.UNPACKED, "state": "running", "written": 5_000_000}
    at = "/api/items/900012"
    told, asked = _made(tab, P._facts("Pieces.zip"), **{f"{at}/archive": inside, f"POST {at}/unpack": job, "/api/unpack/made-up": job, "POST /api/unpack/made-up/cancel": {**job, "state": "cancelled"}})
    page.route(re.compile(at + "/archive/file$"), lambda r: r.fulfill(content_type="application/octet-stream", body="Made-up <i>words</i>" if "Letters" in r.request.post_data else "<script>window.ran = 1</script>"))
    tab.go(LIST)
    page.locator("#results .it .name", has_text="Pieces.zip").click()
    page.locator("#pv button", has_text="Look inside").click()
    rows = page.locator("#arclist .arcrow:visible")
    page.locator("#arclist .arcsum").wait_for()
    assert rows.count() == 14 and page.locator(".arcsum").inner_text().startswith("14 files")
    page.locator("#arcfilter").fill("letters")
    assert rows.count() == 1 and page.evaluate("() => document.activeElement.id") == "arcfilter"
    rows.locator(".arcname").click()
    page.locator("#arcview pre").wait_for()
    assert page.locator("#arcview pre").inner_text() == "Made-up <i>words</i>" and page.locator("#arcfilter").input_value() == "letters"
    page.locator("#arcview button", has_text="Close").click()
    assert page.locator("#arcview *").count() == 0
    page.locator("#arcfilter").fill("page")                                  # a web page out of an archive is only ever saved
    with page.expect_download() as got:
        rows.locator(".arcname").click()
    assert got.value.suggested_filename == "page.html" and page.evaluate("() => window.ran") is None
    rows.locator("input").check()
    page.locator("#arcfilter").fill("")
    rows.nth(2).locator("input").check()
    assert page.locator("#arcgo").inner_text() == "Unpack 2 files" and rows.nth(1).locator("input").is_checked()
    page.locator("#arcgo").click()
    page.locator("#arcjobtext", has_text="Unpacking…").wait_for()
    assert asked[-1][1] == f"{at}/unpack" and asked[-1][2]["paths"] == ["page.html", "Note 00.txt"]
    assert page.locator("#arcgo").is_disabled() and page.locator("#pv .actions button", has_text="Unpack").is_disabled()
    page.locator("#arcjobdo button", has_text="Cancel").click()
    page.locator("#arcjobtext", has_text="Unpacking was cancelled").wait_for()
    told["/api/unpack/made-up"] = {**P.UNPACKED, "path": "Documents/Home/Pieces"}
    page.locator("#arcgo").click()
    page.locator("#arcjobtext", has_text="Unpacked into Pieces").wait_for()
    page.locator("#arcjobdo button", has_text="Show it").click()
    page.wait_for_function("() => location.hash === '#/browse/Documents/Home/Pieces'")
    assert page.locator("#pv.open").count() == 0
    tab.quiet()
    _open(tab, 900012)                                                      # closed meanwhile, it's said at the bottom of the page
    told["/api/unpack/made-up"] = job
    page.locator("#pv button", has_text="Unpack").first.click()
    page.locator("#arcjobtext", has_text="Unpacking…").wait_for()
    tab.go("rules")
    told["/api/unpack/made-up"] = P.UNPACKED
    page.locator(".toast", has_text="Unpacked Pieces.zip into Pieces & <more>").wait_for()
    tab.quiet()


def test_an_archives_password_is_asked_for_and_forgotten(sign_in):
    tab = sign_in("owner", LIST)
    page = tab.page
    it = P._facts("Pieces.zip")

    def inside(r):
        typed = (r.post_data_json or {}).get("password")
        return P.INSIDE if typed == "right" else {**P.INSIDE, "files": [], "needs_password": True} if typed is None else "wrong"
    _, asked = _made(tab, it, P.BILL)
    page.route(re.compile(r"/api/items/900012/archive$"), lambda r: (asked.append(["POST", "archive", r.request.post_data_json]),
                                                                     r.fulfill(status=400, json={"detail": "That password doesn't open it"}) if inside(r.request) == "wrong" else r.fulfill(json=inside(r.request))))
    _open(tab, 900012)
    page.locator("#pv button", has_text="Look inside").click()
    page.locator("#arcpwbox").wait_for()
    assert page.evaluate("() => document.activeElement.id") == "arcpwbox" and page.locator("#arcpwerr").inner_text() == ""
    page.locator("#arcpwform button").click()                               # nothing typed: nothing is sent
    assert len(asked) == 1
    page.keyboard.type("wrong")
    page.keyboard.press("Enter")
    page.locator("#arcpwerr", has_text="That password doesn't open it").wait_for()
    assert page.locator("#arcpwbox").input_value() == "" and page.evaluate("() => document.activeElement.id") == "arcpwbox"
    page.keyboard.type("right")
    page.keyboard.press("Enter")
    page.locator("#arclist .arcfiles").wait_for()
    assert page.locator("#arcpwform").count() == 0
    _open(tab, 900012)                                                      # the same file's, drawn again: what was open of it stays
    assert page.locator("#arclist .arcfiles").count() == 1
    _open(tab, 900003)
    _open(tab, 900012)                                                      # another's in between: gone, and the password with it
    assert page.locator("#arclist .arcfiles").count() == 0
    page.locator("#pv button", has_text="Look inside").click()
    page.locator("#arcpwbox").wait_for()
    assert asked[-1][2].get("password") is None
    assert not page.evaluate("() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes('right')")
    assert all("400" in x for x in tab.wrong)
    tab.wrong.clear()


def test_while_they_slide_away_an_archives_buttons_do_nothing(sign_in):
    tab = sign_in("owner", LIST)
    page = tab.page
    _, asked = _made(tab, P._facts("Pieces.zip"), **{"/api/items/900012/archive": P.INSIDE})
    _open(tab, 900012)
    page.locator("#pv button", has_text="Look inside").click()
    page.locator("#arcgo").wait_for()
    asked.clear()
    page.evaluate("""() => { window.Nasby.mods.preview.closePreview();
      for (const b of document.querySelectorAll("#pv .arcname, #arcgo, #arcview button")) b.click(); }""")
    page.wait_for_timeout(400)
    assert asked == [] and _said(page) == [] and page.locator("#pv *").count() == 0


# ---------------------------------------------------------------- a video
def test_a_video_stops_when_they_close(sign_in):
    """What it was sent is let go of too, or it went on playing where nobody saw it."""
    tab = sign_in("owner", LIST)
    page = tab.page
    _made(tab, P._facts("Short film.mp4"), **{"/api/file/900010": b"no film"})
    _open(tab, 900010)
    page.locator("#pv video").wait_for()
    page.locator("#pv .pvsay").wait_for()                                   # said where it can't be played as it is
    assert page.evaluate("""() => { const film = document.querySelector("#pv video"), did = []; film.src = "/api/file/900010";
      film.pause = () => did.push("paused"); film.load = () => did.push("let go");
      window.Nasby.mods.preview.closePreview(); return [did, film.getAttribute("src")]; }""") == [["paused", "let go"], None]
    tab.wrong.clear()


# ---------------------------------------------------------------- who writes
def test_only_svelte_writes_into_it(sign_in):
    """Faces named, a reminder dropped, a photo marked, its copy kept: whoever did it says so, and the details draw it."""
    tab = sign_in("owner", LIST)
    page = tab.page
    told, _ = _made(tab, {**P.PHOTO, "versions": 3}, {**P.BILL, "versions": 3}, **{"/api/items/900002/faces": P.FACES, "/api/items/900003/reminders": P.REMINDERS, "/api/items/900003/versions": P.VERSIONS, "POST /api/faces/900101": {}, "POST /api/items/900002/sensitive": {},
                                                "DELETE /api/reminders/1": {}})
    page.evaluate(WRITES)
    page.evaluate("() => { const pv = document.querySelector('#pv'); pv.insertAdjacentHTML('beforeend', '<i></i>'); pv.innerHTML = ''; }")
    assert len(page.evaluate("() => window.writes.splice(0)")) == 2, "it notes nothing"
    _open(tab, 900002)
    page.locator("#pvfaces [data-act=faceWrong]").first.click()
    page.locator(".toast", has_text="Taken out").wait_for()
    page.evaluate("() => { const p = window.Nasby.mods.preview; p.showMarked(900002, true); p.showMarked(900002, false); }")
    _open(tab, 900003)
    page.locator("#pvrem .row.small").first.wait_for()
    told["/api/items/900003/reminders"] = P.REMINDERS[1:]
    page.locator("#pvrem").get_by_role("button", name="Remove").first.click()
    page.wait_for_function("() => document.querySelectorAll('#pvrem .row.small').length === 1")
    page.locator("#pv [role=tab]", has_text="File info").click()
    page.locator("#pvver button", has_text="Show them").click()
    page.locator("#pvver .verlist").wait_for()
    page.locator("#pv [role=tab]", has_text="Details").click()
    page.evaluate("() => window.Nasby.mods.preview.closePreview()")
    page.wait_for_function("() => !document.querySelector('#pv').hasChildNodes()")
    assert page.evaluate("() => window.writes") == []


# ---------------------------------------------------------------- who sees what
@pytest.mark.parametrize("who", PEOPLE)
def test_nothing_of_a_hidden_file_comes_through_another_ones_details(sign_in, nas, who):
    """A file that has an identical copy in the locked folder, in somebody's private one and beside the sensitive photo: whoever may not know of
    those reads of none in its details, in any of their tabs, nor in what the NAS sent for them."""
    import psycopg
    path = f"{'House' if who == 'contributor' else 'Documents'}/Twins {who}"            # the contributor and the viewer are each kept to some
    number, = nas.add({f"{path}/Twin.txt": b"The same made-up words"})
    with psycopg.connect(nas.db) as c:
        hidden = c.execute("SELECT id, hash FROM items WHERE path ILIKE ANY(%s)", ([f"%{w}%" for ws in HIDDEN.values() for w in ws],)).fetchall()
        assert len(hidden) >= 2
        c.execute("UPDATE items SET hash = 'made up' WHERE id = ANY(%s)", ([number, *(n for n, _ in hidden)],))
    try:
        tab = sign_in(who, f"browse/{path}")
        tab.answers.clear()
        tab.page.locator("#results .it .name").first.click()
        tab.page.locator(TITLE).wait_for()
        tab.quiet()
        heard = (tab.page.locator("#pv").evaluate("e => e.outerHTML") + json.dumps([r.text() for r in tab.answers if "/api/" in r.url and "/thumb/" not in r.url])).lower()
        shown = tab.page.locator("#pv a[data-act=open]").count()
    finally:
        with psycopg.connect(nas.db) as c:
            c.cursor().executemany("UPDATE items SET hash = %s WHERE id = %s", [(was, n) for n, was in hidden] + [(None, number)])
    mine = HIDDEN["private"] if who == "admin" else HIDDEN["private"] + HIDDEN["sensitive"] if who == "owner" else []
    assert {w: w in heard for ws in HIDDEN.values() for w in ws} == {w: w in mine for ws in HIDDEN.values() for w in ws}
    assert shown == {"owner": 2, "admin": 1}.get(who, 0)                       # so that it's the copies that were looked at
