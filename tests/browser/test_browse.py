"""Browse, used as somebody uses it: folders, the order of the files, new folders, uploading by button and by dropping, and a locked folder.
The list of files and its menus are in test_file_lists.py."""
import itertools
import os
import re
import urllib.error
from urllib.parse import quote

import pytest

from .conftest import _said

COUNT = itertools.count(1)
ROW = "#results .it"
LOCKED, KEPT = _said("HIDDEN")["locked"]
GONE = "This folder isn't on the NAS. It may have been moved, renamed or deleted."
ELSEWHERE = "Files are uploaded in Browse: open the folder they should go into and drop them there."
DROP = """([kind, names, on]) => {
  const t = new DataTransfer();
  if (names) for (const n of names) t.items.add(new File(["Made-up " + n], n)); else t.setData("text/plain", "made-up words");
  const e = new DragEvent(kind, { bubbles: true, cancelable: true, dataTransfer: t });
  document.querySelector(on).dispatchEvent(e); return e.defaultPrevented;
}"""


@pytest.fixture
def place(nas):
    """place("a.txt") makes a folder with these made-up files in it, and gives its path"""
    def make(*names):
        path = f"Documents/Browsed/Folder {next(COUNT):02}"
        nas.add({f"{path}/{x}": (f"Made-up {path} {x} " * (1 + i)).encode() for i, x in enumerate(names)})
        return path
    return make


@pytest.fixture
def shut(nas):
    """Whatever a test opens is locked again after it: every tab of an account here has the same sign-in"""
    yield _said("PASSWORD")
    nas.call("POST", "/api/locked/close", {}, nas.cookies["owner"])


def _names(page):
    return page.locator(f"{ROW} .name").all_inner_texts()


def _in(nas, path):
    return sorted(os.listdir(os.path.join(nas.work, "nas", path)))


def _menu(page):
    page.locator("#view .pdots").click()
    return page.locator(".popmenu").get_by_role("menuitem")


def _drop(page, *names, on="#view > *"):
    return page.evaluate(DROP, ["drop", names or None, on])


def _toast(page, words):
    page.locator(".toast", has_text=words).wait_for()


# ---------------------------------------------------------------- folders
def test_going_into_a_folder_and_back_up(sign_in, place):
    path = place("In it.txt", "Deeper/Deepest.txt")
    tab = sign_in("owner", "browse/Documents/Browsed")
    page = tab.page
    page.locator("#view .folder", has_text=path.rsplit("/", 1)[1]).click()
    page.locator(ROW).first.wait_for()
    tab.quiet()
    assert tab.at() == "browse/" + quote(path) and _names(page) == ["In it.txt"] and page.locator("#view .folder").all_inner_texts()[0].startswith("Deeper")
    page.locator("#view .folder").click()
    page.locator(f"{ROW} .name", has_text="Deepest.txt").wait_for()
    page.locator("#view .crumbs a").nth(1).click()
    page.locator("#view .folder", has_text="Taxes").wait_for()
    tab.quiet()
    assert tab.at() == "browse/Documents" and page.evaluate("() => scrollY") == 0


def test_another_order(sign_in, place):
    at = "browse/" + place("b.txt", "c.txt", "a.txt")
    tab = sign_in("owner", at)
    page, by = tab.page, tab.page.get_by_role("combobox", name="Sort")
    assert _names(page) == ["a.txt", "b.txt", "c.txt"] and by.input_value() == "name"
    by.select_option("largest")
    page.wait_for_function("() => document.querySelector('#results .name').innerText === 'a.txt' && location.hash.endsWith('sort=largest')")
    tab.quiet()
    assert _names(page) == ["a.txt", "c.txt", "b.txt"] and by.input_value() == "largest" and tab.at().startswith(quote(at))
    page.go_back()
    page.wait_for_function("() => !location.hash.includes('sort')")
    tab.quiet()
    assert _names(page) == ["a.txt", "b.txt", "c.txt"] and by.input_value() == "name"


def test_whats_ticked_ends_with_the_folder(sign_in, place):
    one, other = place("a.txt", "b.txt"), place("c.txt")
    tab = sign_in("owner", "browse/" + one)
    page = tab.page
    _menu(page).get_by_text("Select", exact=True).click()
    page.locator(f"{ROW} .ck").first.click()
    assert _menu(page).all_inner_texts()[1] == "Done"
    page.keyboard.press("Escape")
    with tab.hold(f"/api/browse?path={quote(other, safe='')}&sort=name"):
        page.evaluate("h => { location.hash = h; }", "#/browse/" + other)
        page.locator(".sqpage").wait_for()                      # a folder that's slow to come has the squid over it, as a page has
    page.locator(f"{ROW} .name", has_text="c.txt").wait_for()
    tab.quiet()
    assert page.locator(".sqpage").count() == 0
    assert page.locator(f"{ROW} .ck").count() == 0 and page.locator("body > .bulkbar").count() == 0 and _names(page) == ["c.txt"]


def test_the_folder_opened_last_is_the_one_thats_shown(sign_in, place):
    """The first one's answer comes after the second's."""
    slow, quick = place("Slow.txt"), place("Quick.txt")
    tab = sign_in("owner", "browse/Documents")
    page = tab.page
    with tab.hold(f"/api/browse?path={quote(slow, safe='')}&sort=name") as held:
        page.evaluate("h => { location.hash = h; }", "#/browse/" + slow)
        page.wait_for_timeout(150)
        assert len(held) == 1
        page.evaluate("h => { location.hash = h; }", "#/browse/" + quick)
        page.locator(f"{ROW} .name", has_text="Quick.txt").wait_for()
    tab.quiet()
    assert _names(page) == ["Quick.txt"] and page.evaluate("() => window.Nasby.mods.state.S.results.map(r => r.name)") == ["Quick.txt"]
    assert page.evaluate("() => window.Nasby.mods.state.S.browsePath") == quick


def test_left_while_it_loads(sign_in, place):
    path = place("Slow.txt")
    tab = sign_in("owner", "home")
    page = tab.page
    with tab.hold(f"/api/browse?path={quote(path, safe='')}&sort=name") as held:
        page.evaluate("h => { location.hash = h; }", "#/browse/" + path)
        page.wait_for_timeout(150)
        assert len(held) == 1
        tab.go("rules")
    tab.quiet()
    assert page.locator("#view h2", has_text="Rules").count() == 1 and page.locator("#view .crumbs").count() == 0 and page.title().startswith("Rules")
    assert page.evaluate("() => window.Nasby.mods.state.S.results.length") == 0


# ---------------------------------------------------------------- what its menu does
def test_a_new_folder(nas, sign_in, place):
    path = place("a.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    for said in ("   ", "Made here "):
        page.once("dialog", lambda d, said=said: d.accept(said))
        _menu(page).get_by_text("New folder").click()
    page.locator("#view .folder", has_text="Made here").wait_for()
    tab.quiet()
    assert _in(nas, path) == ["Made here", "a.txt"]


def test_a_new_folder_isnt_made_in_one_that_went_away(nas, sign_in, place):
    """Somebody moved it meanwhile: making it again there would bring back half of it."""
    path = place("a.txt")
    tab = sign_in("owner", "browse/" + path)
    os.rename(os.path.join(nas.work, "nas", path), os.path.join(nas.work, "nas", path + " moved"))
    tab.page.once("dialog", lambda d: d.accept("Made here"))
    with tab.page.expect_response("**/api/fs/folder") as said:
        _menu(tab.page).get_by_text("New folder").click()
    assert said.value.status >= 400 and not os.path.exists(os.path.join(nas.work, "nas", path))
    tab.page.locator(".toast").wait_for()
    tab.wrong.clear()


def test_search_here(sign_in, place):
    path = place("a.txt")
    tab = sign_in("owner", "browse/" + path)
    _menu(tab.page).get_by_text("Search here").click()
    tab.page.wait_for_function("() => location.hash.startsWith('#/search')")
    tab.quiet()
    assert tab.at().startswith("search?folder=") and tab.page.locator(f"{ROW} .name").all_inner_texts() == ["a.txt"]


# ---------------------------------------------------------------- uploading
def test_upload_by_its_button(nas, sign_in, place):
    path = place("a.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    for name in ("Sent 1.txt", "Sent 2.txt"):
        with page.expect_file_chooser() as box:
            page.get_by_role("button", name="Upload").click()
        box.value.set_files([{"name": name, "mimeType": "text/plain", "buffer": b"Made-up " + name.encode()}])
        page.locator(f"{ROW} .name", has_text=name).wait_for()
    tab.quiet()
    assert _in(nas, path) == ["Sent 1.txt", "Sent 2.txt", "a.txt"] and page.locator(".toast").last.inner_text() == "Uploaded 1 file."


def test_dropped_files_go_into_the_folder_on_the_screen(nas, sign_in, place):
    path, next_one = place("a.txt"), place("b.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    assert page.evaluate(DROP, ["dragover", ["x.txt"], "#view > *"]) and page.locator("#view.dropping").count() == 1
    assert _drop(page, "Dropped 1.txt", "Dropped 2.txt") and page.locator("#view.dropping").count() == 0
    page.locator(f"{ROW} .name", has_text="Dropped 2.txt").wait_for()
    tab.quiet()
    assert _in(nas, path) == ["Dropped 1.txt", "Dropped 2.txt", "a.txt"]
    # the next folder is on its way: the one that's seen takes them
    with tab.hold(f"/api/browse?path={quote(next_one, safe='')}&sort=name"):
        page.evaluate("h => { location.hash = h; }", "#/browse/" + next_one)
        page.wait_for_timeout(150)
        _drop(page, "Dropped 3.txt")
        _toast(page, "Uploaded 1 file.")
    tab.quiet()
    assert "Dropped 3.txt" in _in(nas, path) and _in(nas, next_one) == ["b.txt"]
    _drop(page, "Dropped 4.txt")                                # and now this one
    page.locator(f"{ROW} .name", has_text="Dropped 4.txt").wait_for()
    tab.quiet()
    assert _in(nas, next_one) == ["Dropped 4.txt", "b.txt"]


def test_dropped_on_another_page_they_go_nowhere(nas, sign_in, place):
    """A file dropped on Photos went into the folder that was seen last. And the browser doesn't open it in place of Nasby."""
    path = place("a.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    tab.go("rules")
    assert page.evaluate(DROP, ["dragover", ["x.txt"], "#view > *"]) and page.locator("#view.dropping").count() == 0
    assert _drop(page, "Dropped.txt")
    _toast(page, ELSEWHERE)
    with tab.hold("/api/browse?path=Documents&sort=name"):           # on the way back: what's seen is still the other page
        page.evaluate("() => { location.hash = '#/browse/Documents'; }")
        page.wait_for_timeout(150)
        page.evaluate("() => document.querySelectorAll('.toast').forEach(t => t.remove())")
        assert _drop(page, "Dropped.txt")
        _toast(page, ELSEWHERE)
    tab.quiet()
    assert _in(nas, path) == ["a.txt"] and "Dropped.txt" not in _in(nas, "Documents")


def test_dropped_on_a_folder_that_didnt_open_they_go_nowhere(nas, sign_in, place):
    path = place("a.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    page.route(nas.base + "/api/browse?path=Documents&sort=name", lambda r: r.fulfill(status=500, json={"detail": "made up"}))
    page.evaluate("() => { location.hash = '#/browse/Documents'; }")
    page.locator("#view > .sqfail").wait_for()
    _drop(page, "Dropped.txt")
    _toast(page, ELSEWHERE)
    tab.quiet()
    assert _in(nas, path) == ["a.txt"] and "Dropped.txt" not in _in(nas, "Documents")
    tab.wrong.clear()


def test_words_dragged_over_the_page_are_left_alone(sign_in, place):
    tab = sign_in("owner", "browse/" + place("a.txt"))
    assert not tab.page.evaluate(DROP, ["dragover", None, "#view > *"]) and not _drop(tab.page) and tab.page.locator("#view.dropping, .toast").count() == 0


def test_whoever_may_not_add_files_has_nowhere_to_drop_them(nas, sign_in):
    tab = sign_in("viewer", "browse/Documents")
    asked = []
    tab.page.on("request", lambda r: asked.append(r.url) if r.method == "POST" else None)
    assert tab.page.get_by_role("button", name="Upload").count() == 0 and "New folder" not in _menu(tab.page).all_inner_texts()
    tab.page.keyboard.press("Escape")
    _drop(tab.page, "Dropped.txt")
    tab.quiet()
    assert asked == [] and "Dropped.txt" not in _in(nas, "Documents")


# ---------------------------------------------------------------- a locked folder
def test_a_locked_folder_opens_with_the_password(nas, sign_in, shut):
    tab = sign_in("owner", f"browse/{LOCKED}")
    page, box = tab.page, tab.page.locator("#lkpw")
    assert page.evaluate("() => document.activeElement.id") == "lkpw" and page.locator("#view h2").inner_text() == f"{LOCKED.split('/')[1]} is locked"
    assert _menu(page).all_inner_texts() == ["Options"]
    page.keyboard.press("Escape")
    box.fill("made up and wrong")
    box.press("Enter")
    page.locator(".toast").wait_for()
    tab.quiet()
    assert page.locator(".lockgate").count() == 1 and KEPT not in page.content() and box.input_value() == "made up and wrong"
    box.fill(shut)
    page.get_by_role("button", name="Open", exact=True).click()
    page.get_by_role("link", name=KEPT).wait_for()
    tab.quiet()
    assert page.locator("#view .toolbar .muted").inner_text() == "0 folders · 1 files · open for 10 minutes" and page.locator("#lkpw").count() == 0
    assert tab.page.request.get(nas.base + page.get_by_role("link", name=KEPT).get_attribute("href")).status == 200
    # a folder that isn't in it: the password was given already, so it isn't asked for again
    tab.peek(f"browse/{LOCKED}/Not there")
    assert page.locator("#view .empty").inner_text() == GONE and page.locator("#lkpw").count() == 0
    tab.go(f"browse/{LOCKED}")
    page.get_by_role("button", name="Lock now").click()
    box.wait_for()
    tab.quiet()
    assert KEPT not in page.content() and box.input_value() == "" and page.evaluate("() => document.activeElement.id") == "lkpw"
    tab.wrong.clear()                   # a locked folder's list says so with an error


def test_left_while_the_lock_opens(sign_in, shut):
    tab = sign_in("owner", f"browse/{LOCKED}")
    page = tab.page
    page.locator("#lkpw").fill(shut)
    with tab.hold("/api/locked/open") as held:
        page.locator("#lkpw").press("Enter")
        page.wait_for_timeout(100)
        assert len(held) == 1
        tab.go("rules")
    tab.quiet()
    assert page.locator("#view h2", has_text="Rules").count() == 1 and KEPT not in page.content()
    tab.wrong.clear()


def test_files_dropped_on_a_locked_folder_dont_go_into_the_one_before(nas, sign_in, place):
    """The NAS takes none for a locked folder, and says so."""
    path = place("a.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    tab.peek(f"browse/{LOCKED}")
    with page.expect_request("**/api/fs/upload*") as sent:
        _drop(page, "Dropped.txt")
    _toast(page, "couldn't upload 1")
    tab.quiet()
    assert f"path={quote(LOCKED, safe='')}" in sent.value.url and _in(nas, path) == ["a.txt"] and "Dropped.txt" not in _in(nas, LOCKED)
    tab.wrong.clear()


def test_another_locked_folder_asks_anew(sign_in):
    """What was typed for one isn't in the box of the next, and the cursor is."""
    tab = sign_in("owner", f"browse/{LOCKED}")
    page, box = tab.page, tab.page.locator("#lkpw")
    box.fill("made up")
    page.evaluate("() => document.activeElement.blur()")
    tab.peek(f"browse/{LOCKED}/Deeper")
    assert page.locator("#view h2").inner_text() == "Deeper is locked" and box.input_value() == "" and page.evaluate("() => document.activeElement.id") == "lkpw"
    assert page.evaluate(DROP, ["dragover", ["x.txt"], "#view > *"]), "nothing else was open before, and the browser opens what's dropped here"
    tab.wrong.clear()


@pytest.mark.parametrize("who", ["admin", "editor"])
def test_a_locked_folder_is_to_others_one_that_isnt_there(sign_in, who):
    """Not in its parent's list or count, and its address is answered word for word as one that nobody ever made."""
    tab = sign_in(who, "browse/Documents")
    page, name = tab.page, LOCKED.split("/")[1]
    assert name not in page.content() and page.locator("#view .folder.locked").count() == 0
    n = page.locator("#view .folder").count()
    assert page.locator("#view .toolbar .pcount").inner_text().startswith(f"{n} folders")
    seen = []
    for at in (LOCKED, "Documents/Nobody made this"):
        tab.peek("browse/" + at)
        seen.append([x.replace(at.split("/")[1], "*") for x in (page.locator("#view").inner_text(), page.title())] + [page.locator("#lkpw").count(), sorted(tab.wrong)])
        menu = _menu(page).all_inner_texts()
        seen[-1].append(menu)
        page.keyboard.press("Escape")
        tab.wrong.clear()
    assert seen[0] == seen[1] and GONE in seen[0][0] and seen[0][2] == 0, seen


def test_the_address_of_a_folder_is_written_as_it_was(sign_in, nas):
    """Signs that mean something in an address are a folder's name here: each crumb leads where it says."""
    name = "50% & more #1 + ä"
    nas.add({f"Documents/Browsed/{name}/Inside/a.txt": b"Made-up signs"})
    tab = sign_in("owner", "browse/Documents/Browsed")
    page = tab.page
    page.locator("#view .folder", has_text=name).click()
    page.locator("#view .folder", has_text="Inside").click()
    page.locator(ROW).first.wait_for()
    assert page.locator("#view .crumbs a").all_inner_texts() == ["Browse", "Documents", "Browsed", name, "Inside"]
    page.locator("#view .crumbs a").nth(3).click()
    page.locator("#view .folder", has_text="Inside").wait_for()
    tab.quiet()
    assert re.sub(r"\?.*", "", tab.at()) == "browse/Documents/Browsed/" + quote(name)


# ---------------------------------------------------------------- while the next folder is on its way
def _newest(path):
    return f"/api/browse?path={quote(path, safe='')}&sort=newest"


def _by_name(path):
    return f"/api/browse?path={quote(path, safe='')}&sort=name"


# Leaves for another folder and, 0.15 s later, ticks the first file of the one that's still seen. All of it in the page: from 0.3 s on the folder
# before is hidden (pageload.ts), and three clicks sent from here, one after another, took longer than that in Firefox and WebKit on CI
TICK = """async ([hash, row]) => {
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const press = async find => {
    const el = find();
    if (!el || getComputedStyle(el).visibility !== "visible") throw new Error(`not there to be pressed: ${find}`);
    el.click();
    await wait(0);
  };
  location.hash = hash;
  await wait(150);
  await press(() => document.querySelector("#view .pdots"));
  await press(() => [...document.querySelectorAll(".popmenu [role=menuitem]")].find(x => x.textContent.trim() === "Select"));
  await press(() => document.querySelector(`${row} .ck`));
}"""


def _tick_while_on_its_way(page, path):
    """The folder that's seen can still be ticked"""
    page.evaluate(TICK, ["#/browse/" + path, ROW])
    assert page.locator(".bulkbar [role=status]").inner_text() == "1 selected"


def test_what_was_ticked_while_the_next_folder_came_isnt_carried_into_it(sign_in, place):
    path, next_one = place("a.txt"), place("b.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    with tab.hold(_by_name(next_one)):
        _tick_while_on_its_way(page, next_one)
    page.locator(f"{ROW} .name", has_text="b.txt").wait_for()
    tab.quiet()
    assert page.evaluate("() => window.Nasby.mods.state.S.sel.size") == 0 and page.locator(f"{ROW} .ck:checked").count() == 0
    assert page.locator(".bulkbar [role=status]", has_text="1 selected").count() == 0


def test_nor_to_the_page_that_says_the_next_folder_didnt_open(nas, sign_in, place):
    path, next_one = place("a.txt"), place("b.txt")
    tab = sign_in("owner", "browse/" + path)
    page, held = tab.page, []
    page.route(nas.base + _by_name(next_one), held.append)
    _tick_while_on_its_way(page, next_one)
    held[0].fulfill(status=500, json={"detail": "made up"})
    page.locator("#view > .sqfail").wait_for()
    assert page.locator(".bulkbar").count() == 0 and page.evaluate("() => window.Nasby.mods.state.S.sel.size") == 0
    tab.open.clear()
    tab.wrong.clear()


def test_the_sort_box_says_how_the_folder_on_the_screen_is_sorted(sign_in, place):
    path, next_one = place("a.txt"), place("b.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    box = page.get_by_role("combobox", name="Sort")
    with tab.hold(_newest(path)):
        box.select_option("newest")
        page.wait_for_timeout(150)
        page.evaluate("h => { location.hash = h; }", "#/browse/" + next_one)
        page.locator(f"{ROW} .name", has_text="b.txt").wait_for()
    tab.quiet()
    assert box.input_value() == "name"


def test_the_upload_button_sends_to_the_folder_on_the_screen(nas, sign_in, place):
    path, next_one = place("a.txt"), place("b.txt")
    tab = sign_in("owner", "browse/" + path)
    page = tab.page
    with tab.hold(_by_name(next_one)):
        page.evaluate("h => { location.hash = h; }", "#/browse/" + next_one)
        page.wait_for_timeout(150)
        page.locator("#fsFiles").set_input_files([{"name": "Picked.txt", "mimeType": "text/plain", "buffer": b"Made-up picked"}])
        _toast(page, "Uploaded 1 file.")
    tab.quiet()
    assert _in(nas, path) == ["Picked.txt", "a.txt"] and _in(nas, next_one) == ["b.txt"]


def test_move_to_trash_isnt_offered_to_who_may_not_delete(nas, sign_in):
    """Mira may add files and ask about them, and nothing is taken away by her. The NAS says no as well."""
    tab = sign_in("contributor", "browse/Photos/2026")
    page = tab.page
    _menu(page).filter(has_text="Select").click()
    page.locator(f"{ROW} .ck").first.click()
    bar = page.locator("body > .bulkbar")
    assert bar.locator("[role=status]").inner_text() == "1 selected"
    assert bar.get_by_role("button", name="Move to Trash").count() == 0 and "Move to Trash" not in bar.text_content()
    number = int(page.locator(ROW).first.get_attribute("data-id"))
    with pytest.raises(urllib.error.HTTPError) as no:
        nas.call("POST", "/api/fs/trash", {"item_ids": [number]}, nas.cookies["contributor"])
    assert no.value.code == 403, no.value.read()
    assert number in [x["id"] for x in nas.call("GET", "/api/browse?path=Photos%2F2026", cookie=nas.cookies["owner"])[0]["files"]]
