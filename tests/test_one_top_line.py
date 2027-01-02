"""A page's top line is the same everywhere: the page's name as the side menu says it, the count and the sort, and at the right the
view switch, three dots for the page's options and at most one button with a word. There's no second search box: the one at the top
searches the page that's open."""
import glob
import os
import re

from web_render import render

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "app", "web", "src")
ADDONS = os.path.join(ROOT, "addons")


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def _pages():
    """Every .ts and .svelte file of the page and of the add-ons, also in folders below. With too few of either a sweep is
    looking in the wrong place and would find nothing wrong."""
    found = []
    for at, least in ((WEB, 75), (os.path.join(ADDONS, "*", "web"), 40)):
        files = [p for x in ("*.ts", "*.svelte") for p in glob.glob(os.path.join(at, "**", x), recursive=True)]
        assert len(files) >= least, f"only {len(files)} files under {at}"
        found += files
    return {os.path.relpath(p, ROOT): _read(p) for p in found}


def _trash():
    """The Trash's page with one thing in it, as the owner sees it"""
    gone = {"path": "_to_delete/a.txt", "from": "a.txt", "folder": False, "bytes": 1, "at": "2026-03-09T12:00:00Z", "empties": None}
    return render("app/web/src/pages/Trash.svelte", {"params": {}, "rest": "", "data": {"items": [gone], "bytes": 1, "days": 30, "total": 1, "more": 0}})


def _check():
    """The System check's page, before any check has run"""
    row = {"key": "files", "name": "Your files", "icon": "folder", "state": None, "said": "", "fix": "", "link": "", "at": None, "seconds": None}
    return render("app/web/src/pages/Check.svelte", {"params": {}, "rest": "", "data": {"version": "0.0.0", "checks": [row]}})


def test_no_page_has_a_search_box_of_its_own():
    """What's left is no page's search: the folder filter of Review, the activity log's filter in Settings, Settings' own finder,
    the filter inside an archive's preview, and the two boxes that lie over a page (a town, a file to add to a PDF)."""
    boxes = sorted((os.path.basename(p), t) for p, text in _pages().items() for t in re.findall(r'type="search"[^>`]*?(?:id|name|data-act)="(\w+)"', text))
    boxes += sorted((os.path.basename(p), t) for p, text in _pages().items() for t in re.findall(r'(?:id|name|data-act)="(\w+)"[^>`]*?type="search"', text))
    assert {t for _, t in boxes} == {"rvSrc", "actQ", "setq", "arcfilter", "town", "pkq"}, boxes


def test_the_box_at_the_top_searches_the_page_thats_open():
    pages = _pages()
    for page, call in (("app/web/src/music.ts", 'pageSearch("Music", q, 100,'), ("app/web/src/library.ts", "pageSearch(tab"), ("app/web/src/review.ts", 'pageSearch("decisions", h.q || "", 300,'),
                       ("app/web/src/review.ts", 'pageSearch("Review", S.rv.q, 200,'), ("addons/recipes/web/recipes.ts", 'pageSearch("Recipes", q, 100,'), ("addons/rentals/web/bank.ts", 'pageSearch("Bank", v.q, 200,')):
        assert call in pages[page], page
    events = pages["app/web/src/events.ts"]
    assert events.index("return photoSubmit();") < events.index("if (pageSubmit()) return;") < events.index('route === "search" ? setParams')
    # another page that opens gets the box for everything again, and no suggestions from all files lie over a page's own search
    assert "pageSearchOff(); photoBox(false);" in pages["app/web/src/router.ts"]
    assert pages["app/web/src/search.ts"].count("qEl().dataset.page") == 2


def test_a_pages_options_are_one_three_dots_button_and_one_menu():
    pages = _pages()
    dom = pages["app/web/src/dom.ts"]
    assert 'class="pdots" data-act="pageMenu" aria-haspopup="menu" title="More" aria-label="More">⋯</button>' in dom
    assert 'popMenu(el.nextElementSibling?.innerHTML ?? "", "More", el, el);' in pages["app/web/src/filemenu.ts"]
    assert "pageDots(rows + " in pages["app/web/src/prefs.ts"]
    # the bar for what's ticked has a More of its own; no page has another button for its options
    assert [p for p, text in pages.items() if '<details class="bmore">' in text] == ["app/web/src/ui/SelBar.svelte"]
    assert sorted(p for p, text in pages.items() if 'data-act="pageOpts"' in text) == ["app/web/src/pages/Home.svelte", "app/web/src/ui/Menu.svelte"]
    # on a page that has moved they're PageHead's and Menu's, which look the same (test_web_parts.py), in the same one menu
    assert sorted(p for p, text in pages.items() if 'class="pdots"' in text) == ["app/web/src/dom.ts", "app/web/src/ui/Dots.svelte"]
    dots = pages["app/web/src/ui/Dots.svelte"]
    assert dots.count("<button") == 1 and dots.count("popMenu(into =>") == 1 and "mount(Menu," in dots and '"More", by, by);' in dots
    # PageHead has them, and the pages whose top line says more than its can: none of them has a button or a menu of its own
    for name in ("ui/PageHead", "pages/Browse", "pages/Search", "pages/Scan", "pages/Recycle", "pages/Changes"):
        text = pages[f"app/web/src/{name}.svelte"]
        assert text.count("<Dots ") == 1 and "popMenu(" not in text, name


def test_less_used_buttons_are_rows_of_the_dots_not_buttons_in_the_line():
    pages = _pages()
    for page, rows in (("app/web/src/albums.ts", ("albumNewSmart", "albumRename", "albumSelect", "albumDelete")),
                       ("app/web/src/music.ts", ("muOrganize",)),
                       ("addons/binder/web/binder.ts", ()), ("addons/business/web/business.ts", ("bizSet",)), ("addons/family/web/family.ts", ("fmNewPet", "fmPrint")),
                       ("addons/recipes/web/recipes.ts", ("rcNew", "rcScan", "rcDel")), ("addons/rentals/web/bank.ts", ("bkReread",)), ("addons/resumes/web/resumes.ts", ("rsCompare",))):
        for act in rows:
            assert re.search(rf'(?:pageRow|item)\("{act}"', pages[page]), (page, act)
            # the one that stays a button: Rename on a smart album that can't be opened
            assert not re.search(rf'<button[^<>]*data-act="{act}"', pages[page]) or act == "albumRename", (page, act)
    # the Trash's: no buttons on the page. That they're in its menu is seen in tests/browser/test_trash.py, and Browse's in test_browse.py
    html = _trash()
    assert html.count("<button") == 3 and 'class="pdots"' in html and not re.search("Delete|Empty Trash", html)
    # the System check's too: tests/browser/test_check.py opens its menu and presses Copy report
    html = _check()
    assert 'class="pdots"' in html and "Copy report" not in html


def test_a_page_is_called_what_the_side_menu_calls_it():
    pages = _pages()
    for page, name in (("addons/household/web/inventory.ts", "Household"), ("addons/household/web/upkeep.ts", "Household"),
                       ("addons/resumes/web/resumes.ts", "Resumes"), ("addons/business/web/business.ts", "Business")):
        assert f'<h2 style="margin:0">{name}</h2>' in pages[page], page
        assert not re.search(r'<h2 style="margin:0">(Inventory|Upkeep|Applications)</h2>', pages[page]), page


def test_on_a_phone_the_three_dots_stand_on_the_titles_line():
    """The rule moved only the old Options button up beside the title: the three dots fell to a line of their own, at the left."""
    css = _read(ROOT, "app", "nasby", "static", "app.css")
    line = ".toolbar:has(>.right):is(:has(>h2:first-child),:has(>a:first-child+h2))"
    assert ".optbtn{order" not in css and ".phead>.right{display:contents}" not in css
    assert line + ">.right:not(.viewsw){order:-2;flex-wrap:nowrap}" in css and line + ">.muted{order:-3;flex:1 1 0;" in css
    assert css.index(line + ">h2{order:-4;") < css.index(line + '::after{content:"";order:-1;flex-basis:100%')
    # the button beside them is its picture alone there, as Upload is in Browse, and keeps its word for a screen reader
    assert ".lword{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}" in css
    for page in ("albums.ts", "status.ts", "pages/Changes.svelte"):
        assert 'class="lword"' in _read(WEB, page), page
    assert re.search(r'</svg>\s*<span class="lword">Check everything</span></button>', _check())
    assert re.search(r'</svg>\s*<span class="lword">Put back</span></button>', _trash())
