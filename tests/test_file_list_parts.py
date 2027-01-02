"""Files as the lists show them, drawn from made-up ones: by the parts that moved pages use (app/web/src/ui/ItemList.svelte and what it's made
of), and by the functions that put the same together as text for the others (items.ts, filemenu.ts). Both have to say the same, and neither may say
more than an account may know. What's pressed, and what happens then, is in tests/browser/test_file_lists.py."""
import re

import pytest
from web_render import render

OWNER = {"owner": True, "admin": True, "level": "owner", "can": {"add": True, "organize": True, "share": True, "delete": True}}
ODD = '<img src=x> & "quotes"'


def _file(i, name, kind, **more):
    return {"id": i, "name": name, "path": f"Documents/Home/{name}", "ext": "." + name.rsplit(".", 1)[-1] if "." in name else "", "size": 2_500_000 * i, "mtime": "2026-03-01T12:00:00Z", "kind": kind, **more}


FILES = [
    _file(1, "Plain.txt", "text"),
    _file(2, "Scan.pdf", "pdf", title="Water bill", doc_type="bill", correspondent="Made-up Water", amount="61.20", expires="2099-01-31", doc_date="2026-02-01", category="Bills",
          tags=["a", "b", "c", "d", "e", "f", "g"], locked=True, summary="What it says", snippet="Long before what was looked for stands the <mark>water</mark> & the <mark>bill</mark>"),
    _file(3, f"{ODD}.pdf", "pdf", title=ODD, correspondent=ODD, category=ODD, tags=[ODD], summary=ODD, snippet=f"{ODD} <mark>{ODD}</mark> {ODD}"),
    _file(4, "Private.jpg", "image", sensitive=True), _file(5, "Moves.jpg", "image", live_id=50), _file(6, "Film.mp4", "video", expires="2020-01-01"),
    _file(7, "no ending", None), _file(8, "Letter.docx", "document", title="A letter", snippet="no mark at all"),
]


def drawn(what, **props):
    html = render("tests/fixtures/FileList.svelte", {"what": what, **props})
    html = re.sub(r'class="([^"]*)"', lambda m: f'class="{" ".join(m[1].split())}"', html)
    html = re.sub(r' (?:data-fallback|data-w|data-k|data-menu|onerror)="[^"]*"| (?:style|class)=""', "", html)       # how each sees to what isn't there yet
    return re.sub(r'\b(disabled|checked|download)=""', r"\1", html).replace("&gt;", ">").replace("&quot;", '"')


def pieces(html):
    """Every tag with its attributes, in whichever order they're written, and the words"""
    words = re.sub(r"(<[^>]*>)\s+|\s+(?=<)", r"\1", re.sub(r'"(?=[^<>]*<)', "“", html) if "<img src=x" in html else html)
    return [(m[1], sorted(re.findall(r'[\w-]+(?:="[^"]*")?', m[2])), m[3].strip()) for m in re.finditer(r"<(/?[\w-]+)((?:\"[^\"]*\"|[^>\"])*)>([^<]*)", words)]


WAYS = {
    "rows": {}, "roomy": {"ui": {"browse.roomy": True, "search.roomy": True}}, "tiles": {"layout": "grid"},
    "ticking": {"picking": True, "ticked": [2, 5]}, "ticking tiles": {"picking": True, "ticked": [2], "layout": "grid"}, "ticking roomy": {"picking": True, "ticked": [3], "ui": {"browse.roomy": True, "search.roomy": True}},
    "one open": {"open": 3}, "blurred": {"ui": {"photos.sensitive": "blur"}}, "hidden": {"ui": {"photos.sensitive": "hide"}}, "moving": {"ui": {"photos.live": True, "photos.autoplay": True}},
    "no words found": {"ui": {"search.snippets": False}},
}


@pytest.mark.parametrize("route", ["browse", "search"])
@pytest.mark.parametrize("way", WAYS)
def test_a_list_of_parts_is_the_one_put_together_as_text(way, route):
    was, now = (pieces(drawn("list", files=FILES, route=route, text=text, **WAYS[way])) for text in (True, False))
    assert len(now) > 70 and now == was


def test_the_small_ones_are_the_same_too():
    for layout in ("list", "grid"):
        assert pieces(drawn("views", layout=layout)) == pieces(drawn("views", layout=layout, text=True))
    for f in FILES:
        for how in ("show", "blur", "hide"):
            one, old = drawn("thumb", files=[f], ui={"photos.sensitive": how}), drawn("thumb", files=[f], ui={"photos.sensitive": how}, text=True)
            assert pieces(one) and pieces(old)[:len(pieces(one))] == pieces(one)


def test_what_a_file_is_called_is_text():
    for route in ("browse", "search"):
        for ui in ({}, {"browse.roomy": True, "search.roomy": True}):
            html = render("tests/fixtures/FileList.svelte", {"what": "list", "files": FILES[2:3], "route": route, "ui": ui})
            assert "&lt;img src=x>" in html and not re.search(r"<img src=x", html)
    found = render("tests/fixtures/FileList.svelte", {"what": "list", "files": FILES[2:3], "route": "search"})
    assert found.count("<mark>") == 1 and "<mark>&lt;img src=x>" in found                                       # only what the NAS marked


@pytest.mark.parametrize("text", [True, False])
def test_a_sensitive_picture_is_asked_for_only_by_whoever_doesnt_hide_it(text):
    """The browser may have kept one from before hiding was chosen: not even its address is written."""
    for layout in ("list", "grid"):
        html = drawn("list", files=FILES, layout=layout, ui={"photos.sensitive": "hide"}, text=text)
        assert "/api/thumb/5" in html and "/api/thumb/4" not in html
        assert re.search(r'<span class="sens"><img [^>]*/api/thumb/4"', drawn("list", files=FILES, layout=layout, ui={"photos.sensitive": "blur"}, text=text))


@pytest.mark.parametrize("text", [True, False])
def test_a_picture_moves_only_where_the_options_say_so(text):
    """What photos.ts plays under the mouse goes by data-live-src: without the option there's none. As they come, Live Photos do and videos don't."""
    for ui, src in (({"photos.live": True, "photos.autoplay": False}, ["/api/file/50"]), ({"photos.live": False, "photos.autoplay": False}, []),
                    ({"photos.live": False, "photos.autoplay": True}, ["/api/file/6"]), ({}, ["/api/file/50"])):
        for how in ({}, {"layout": "grid"}, {"ui": {"browse.roomy": True}}):
            html = drawn("list", files=FILES, text=text, **{**how, "ui": {**how.get("ui", {}), **ui}})
            assert re.findall(r'data-live-src="([^"]+)"', html) == src and html.count("LIVE</span>") == src.count("/api/file/50"), (ui, how)


@pytest.mark.parametrize("text", [True, False])
def test_a_long_list_begins_with_a_screenful(text):
    """Of 226 files 150 are drawn, and a mark that more comes; the last few aren't left for later."""
    many = [_file(i, f"File {i}.txt", "text") for i in range(1, 227)]
    for n, there, mark in ((226, 150, 1), (225, 225, 0)):
        html = drawn("list", files=many[:n], text=text)
        assert html.count('data-act="open"') == there and html.count('class="growmark"') == mark


def test_a_file_listed_twice_is_there_once():
    """Another file came between two pages of results, so the second begins with the last of the first. A key that comes twice stops a page."""
    html = drawn("list", files=[*FILES, {**FILES[1], "title": "As the NAS has it now"}])
    assert html.count('data-act="open"') == len(FILES) and "As the NAS has it now" in html and "Water bill" not in html


# ---------------------------------------------------------------- the menus
HERE = {"select": True, "slides": False, "fav": False, "archived": True, "cover": True, "immich": True, "sensitive": False, "vision": "Read with AI vision", "searchable": True}


@pytest.mark.parametrize("name", ["Scan.pdf", ODD])
def test_a_files_menu_is_the_same_in_the_parts_and_as_text(name):
    one = [{**_file(9, name, "image"), "path": f"Documents/{ODD}/{name}"}]
    for here in ({}, HERE):
        now, was = drawn("menu", files=one, here=here, me=OWNER), drawn("menu", files=one, here=here, me=OWNER, text=True)
        assert pieces(now) == pieces(was) and now.count('role="menuitem"') == (17 if here else 9)
    acts = re.findall(r'data-act="(\w+)"', now)
    assert acts == ["shareItem", "albumAddOne", "keepOffline", "fsRenameItem", "fsMoveSel", "open", "cd", "markSensitive", "vision", "searchable", "fsTrashItem"]
    assert now.index("Move to Trash") > now.index("Make searchable") and now.count('class="danger"') == 1 and now.count('class="msep"') == 3


def test_a_folders_menu_and_a_locked_ones():
    at = [{**FILES[0], "path": f"Documents/{ODD}"}]
    html = drawn("folder", files=at, me=OWNER)
    assert re.findall(r'data-act="(\w+)"', html) == ["shareFolder", "shareFolderHere", "fsRenameFolder", "fsMoveFolder", "lockFolder", "askHere", "fsTrashFolder"]
    assert html.count("data-path=") == 7 and "<img src=x" not in re.sub(r'"[^"]*"', "", html.replace("&lt;", "‹"))
    assert re.findall(r'data-act="(\w+)"', drawn("folder", files=at, me=OWNER, locked=True)) == ["unlockFolder"]
    # and one who doesn't run Nasby is offered nothing of a folder that's locked
    assert "menuitem" not in drawn("folder", files=at, me={**OWNER, "owner": False, "admin": False, "level": "editor"}, locked=True)


# ---------------------------------------------------------------- the bar for what's ticked
def _bar(n, **more):
    return {"n": n, "move": {"act": "fsMoveSel"}, "album": {"act": "albumAddSel"}, "offline": {"act": "keepOfflineSel"}, "share": {"act": "shareSel"}, "trash": {"act": "fsTrashSel"}, "done": {"act": "selecting"},
            "more": [{"act": "bulkAddTag", "icon": "plus", "label": "Add tag"}, {"act": "selAll", "icon": "check", "label": "All on page", "always": True}], **more}


def test_the_bar_has_one_order_and_says_how_many():
    html = drawn("bar", bar=_bar(1234))
    assert re.findall(r'aria-label="([^"]+)"', html) == ["Selected files", "Move to…", "Add to album", "Keep offline", "Share a link…", "Move to Trash", "More", "Done"]
    assert '<strong role="status">1,234 selected</strong>' in html and "disabled" not in html and html.count("danger") == 1
    # one that this account may not do isn't there
    assert re.findall(r'data-act="(\w+)"', drawn("bar", bar=_bar(1, move=None, trash=None, share=None))) == ["albumAddSel", "keepOfflineSel", "bulkAddTag", "selAll", "selecting"]
    assert "bmore" not in drawn("bar", bar=_bar(1, more=[]))


def test_with_nothing_ticked_only_what_needs_nothing_can_be_pressed():
    html = drawn("bar", bar=_bar(0))
    on = [re.search(r'data-act="(\w+)"', tag)[1] for tag in re.findall(r"<button[^>]*>", html) if "disabled" not in tag]
    assert on == ["selAll", "selecting"] and html.count("disabled") == 6
    assert "bulkbar" not in drawn("bar")
