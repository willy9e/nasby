"""The parts of the web page that its moved pages are made of (app/web/src/ui). Most are there twice while pages move: as a component,
and as the function that puts the same markup together as text for the pages that haven't moved. Both have to look the same."""
import re

from web_render import render

UI = "app/web/src/ui/"


def part(component, **props):
    return _plain(render(UI + component + ".svelte", props))


def old(form, *args):
    return _plain(render("tests/fixtures/OldForms.svelte", {"form": form, "args": list(args)}))


def _plain(html):
    """Without what makes no difference to look at: how an attribute without a value is written, the space between tags of a menu or a
    line, and the name that an old button is pressed by, where a component has a handler."""
    html = re.sub(r'\b(disabled|checked)=""', r"\1", html).replace("&gt;", ">")
    return re.sub(r"\s+(?=<)|(?<=>)\s+", "", re.sub(r' data-act="(?!pageOpts)\w+"', "", html)).strip()


def _same(a, b):
    """The same tags with the same attributes, in whichever order they're written, and the same words"""
    def pieces(html):
        return [(m[1], sorted(re.findall(r'[\w-]+(?:="[^"]*")?', m[2])), m[3]) for m in re.finditer(r"<(/?[\w-]+)([^>]*)>([^<]*)", html)]
    assert pieces(a) and pieces(a) == pieces(b)


def test_the_small_parts_are_as_the_old_pages_have_them():
    _same(part("Icon", name="trash"), old("icon", "trash"))
    assert "<path" in part("Icon", name="trash")                                  # not two empty ones
    _same(part("Empty", icon="trash", title="Nothing <b>here</b>"), old("emptyHTML", "trash", "Nothing <b>here</b>"))
    _same(part("Chip", look="warn", text="2 & more"), old("stateChip", "warn", "2 & more"))
    _same(part("Wait"), old("squidWait"))


def test_what_a_part_is_given_is_text():
    for html in (part("Empty", icon="trash", title="<img src=x>"), part("Chip", look="off", text="<img src=x>"),
                 part("PageHead", title="<img src=x>", note="<img src=x>", route="trash"), part("Menu", route="none", rows=[{"icon": "trash", "label": "<img src=x>"}])):
        assert "&lt;img src=x>" in html and "<img" not in html


def test_a_bar_says_how_far_it_is_and_no_further():
    assert part("Progress", done=1, of=3) == '<span class="sfbar"><i style="width:33.3%"></i></span>'
    assert 'style="width:100.0%"' in part("Progress", done=5, of=3)


def test_the_menu_has_the_rows_the_old_one_has():
    rows = [{"icon": "trash", "label": "Delete for good", "danger": True, "disabled": True}, {"icon": "folder", "label": "Plain"}]
    was = old("pageRow", "a", "trash", "Delete for good", ' disabled class="danger"') + old("pageRow", "b", "folder", "Plain")
    _same(part("Menu", route="none", rows=rows), was)
    # its options come last, where the page has some (PAGE_SECTION, prefs.ts)
    options = re.search(r"<template>(.*)</template>", old("optsButton", "trash"))[1]
    assert 'data-act="pageOpts" data-route="trash"' in options
    _same(part("Menu", route="trash", rows=rows), was + options)


def test_a_pages_top_line_is_the_old_ones():
    dots = re.sub(r"<template>.*?</template>", "", old("optsButton", "trash"))
    assert dots.count("<button") == 1 and 'class="pdots"' in dots
    _same(part("PageHead", title="Trash", note="3 items", route="trash"),
          f'<div class="toolbar"><h2 style="margin:0">Trash</h2><span class="muted small">3 items</span><span class="right row">{dots}</span></div>')
    # a page with no options and no rows of its own has no dots
    plain = part("PageHead", title="A", note="", route="none")
    assert "pdots" not in plain and "right row" not in plain
    assert "pdots" in part("PageHead", title="A", note="", route="none", rows=[{"icon": "trash", "label": "B"}])


def test_a_day_is_written_as_the_browser_writes_it():
    """One way to write it is kept for a whole drawing (dom.ts). Also of a plain day, which is that day here, and of what's no date."""
    said = render("tests/fixtures/Days.svelte", {"days": ["2026-03-09T12:00:00Z", "2026-03-09", "2026-12-31T23:59:59Z", "nonsense"]})
    rows = re.findall(r"<li>(.*?)=(.*?)</li>", said)
    assert len(rows) == 4 and all(a == b and a for a, b in rows), rows
