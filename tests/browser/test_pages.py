"""Every page opens, for every kind of account, and one that's left while the NAS is still answering leaves nothing behind. Written
against the pages as they were before Svelte: a page that moves has to go on passing as it is."""
import os
import re

import pytest

from .conftest import PEOPLE, ROOT, only_here

# What goes wrong on a page today, and isn't the move's to repair. One that's repaired is taken off here: the test says so
KNOWN = {("admin", "setup"): ["403: GET /api/move"]}        # the last step of Set up asks for what's the owner's alone


def _file(nas, name):
    """The number of a made-up file"""
    import psycopg
    with psycopg.connect(nas.db) as c:
        return c.execute("SELECT id FROM items WHERE name = %s", (name,)).fetchone()[0]


@pytest.fixture(scope="session")
def form(nas):
    """The number of a PDF with one box to fill in, which none of the trial NAS's has"""
    import io

    import pikepdf
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    box = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=pikepdf.Name.Tx, T="Full name", F=4, Rect=[72, 700, 300, 720]))
    page.Annots = pikepdf.Array([box])
    pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array([box])))
    out = io.BytesIO()
    pdf.save(out)
    return nas.add({"Documents/Home/Made-up form.pdf": out.getvalue()})[0]


def _parts(tab):
    """The pages of Settings, as its own menu lists them"""
    tab.go("settings")
    return [h[2:] for h in tab.page.eval_on_selector_all(".setnav a", "a => a.map(x => x.getAttribute('href'))") if h.startswith("#/settings/")]


@pytest.mark.parametrize("address", ["http://192.168.1.5:8080", "https://nasby.example.com", "http://127.0.0.1.example.com", "http://localhost@example.com", "file:///etc"])
def test_no_other_computer_is_ever_opened(address):
    with pytest.raises(ValueError, match="isn't this computer"):
        only_here(address)
    assert only_here("http://localhost:8484/x#/home") == "http://localhost:8484"


@pytest.mark.parametrize("who", PEOPLE)
def test_every_page_opens(sign_in, nas, who):
    """Nothing in the console, and nothing that the NAS refuses or doesn't have."""
    tab = sign_in(who)
    routes, wrong = tab.routes(), {}
    assert len(routes) >= {"owner": 55, "admin": 54, "editor": 23, "contributor": 12, "viewer": 12}[who], routes
    if who in ("owner", "admin"):
        routes += _parts(tab)
        assert len(routes) >= 66
        insurance = _file(nas, "Home insurance policy.pdf")
        routes += [f"pdf/{insurance}", f"form/{insurance}", f"edit/{insurance}", "browse/Documents/Home", "search?q=insurance", "music/albums", "library/books"]
    for route in routes:
        try:
            tab.go(route)
        except AssertionError as e:
            tab.wrong.append(str(e))
        if tab.wrong:
            wrong[who, route] = [w for w in tab.wrong if not w.startswith("console error: Failed to load resource")] or tab.wrong[:]        # (said twice)
            tab.wrong.clear()
    assert wrong == {at: what for at, what in KNOWN.items() if at[0] == who}


@pytest.mark.parametrize("again", [False, True], ids=["opening", "asking again"])
@pytest.mark.parametrize("route, path", [("trash", "/api/trash"), ("tasks", "/api/tasks"), ("apps", "/api/apps")])
def test_a_page_thats_left_draws_nothing_any_more(sign_in, route, path, again):
    """The NAS answers a page that somebody has left meanwhile, while it opened or while it asked once more (Tasks does by itself, every
    four seconds; the others when they're opened again): what's on the screen then is another page's."""
    tab = sign_in("owner")
    if again:
        tab.go(route)
    with tab.hold(path) as held:
        if again and route != "tasks":
            tab.page.evaluate("() => void window.Nasby.mods.router.render()")
        elif not again:
            tab.page.evaluate("hash => { location.hash = hash; }", f"#/{route}")
        for _ in range(80):                         # until it has asked
            tab.page.wait_for_timeout(100)
            if held:
                break
        assert [r.request.url for r in held] == [tab.base + path]
        tab.go("rules")
        tab.page.evaluate("""() => { const v = document.querySelector("#view"); window.late = [];
            new MutationObserver(r => r.forEach(x => window.late.push(x.type))).observe(document.querySelector(".main"), { childList: true, subtree: true, characterData: true, attributes: true });
            window.was = v.innerHTML; }""")
        one = held[0].request
    for _ in range(100):
        if one not in tab.open:
            break
        tab.page.wait_for_timeout(50)
    assert one.response().status == 200
    tab.page.wait_for_timeout(600)                  # and time for what it would do with the answer
    assert tab.page.evaluate("() => [window.late.length, document.querySelector('#view').innerHTML === window.was, document.querySelectorAll('.toast, .sqpage').length]") == [0, True, 0]
    assert tab.at() == "rules" and tab.page.title() == "Rules · Nasby" and tab.wrong == []
    tab.go(route)                                   # and the page opens as ever


# ---------------------------------------------------------------- what the apps on people's phones go by
ROW = '#youbox .acrow:has([data-act="%s"])'
# Where each is on the page as it's drawn. * is every page
SEEN = {
    "*": ["#view>*", ".app>.side", ".main>.top", ".navfold", "#tabbar", "#mergetabs", ".app", ".main", ".content", ".tip", ".pv:not(.open)"],
    "settings/accounts": [ROW % "mePw", ROW % "meKeys", ".setnav", ".setfind", ".setwrap", ".setjump a", ".wsec", ".card"],
    "settings/personalize": [".whobar"],
    "search?q=insurance": [".facets"],
    "ask": [".askbar"],
    "edit/{pdf}": ['.toolbar [onclick="history.back()"]'],
    "form/{form}": [".fmbar"],
}
# and those that come with something a person does
MADE = {".bulkbar", ".toast"}


def _swift():
    """The places that ios/Nasby/Parts/WebPage.swift names, each as it does"""
    with open(os.path.join(ROOT, "ios", "Nasby", "Parts", "WebPage.swift"), encoding="utf-8") as f:
        swift = f.read()
    rules = [line.strip().split("{")[0] for line in re.search(r'var styles: String \{\s*"""\n(.*?)"""', swift, re.S)[1].splitlines()]
    rules += re.findall(r"querySelector\('([^']+)'\)", swift)
    named = {s for rule in rules for s in re.split(r",(?![^(]*\))", rule)}
    both = '#youbox .acrow:has([data-act="mePw"],[data-act="meKeys"])'
    assert both in named
    return (named - {both} | {ROW % "mePw", ROW % "meKeys"}) - {"", "input", "select", "textarea"} - {s for s in named if s.startswith("html")}


def test_the_apps_find_what_they_hide_and_wait_for(sign_in, nas, form):
    """The iPhone, iPad and Mac apps show some of these pages in a web view, and hide in it by these names what isn't for there: the menu and
    the bars, the password (changing it there would end the app's own session), and a Back that leads nowhere. An app that's on a phone
    already can't be changed."""
    assert {s for at in SEEN.values() for s in at} | MADE == _swift()
    tab = sign_in("owner", viewport={"width": 440, "height": 956})
    there = "s => s.filter(x => !document.querySelector(x))"
    pdf = _file(nas, "Home insurance policy.pdf")
    for route, names in SEEN.items():
        if route != "*":
            tab.go(route.format(pdf=pdf, form=form))
            assert tab.page.evaluate(there, names + SEEN["*"]) == [], route
    # one's own page is the same one, by the address that the app opens
    tab.go("me")
    assert tab.at() == "settings/accounts" and tab.page.evaluate(there, SEEN["settings/accounts"]) == []
    assert [tab.page.locator(f'#youbox .acrow:has([data-act="{act}"])').inner_text().split("\n")[0] for act in ("mePw", "meKeys")] == ["Password", "Passkeys None"]
    tab.go("browse/Documents/Home")
    tab.page.evaluate("() => { const a = window.Nasby.mods.events.A, b = document.createElement('button'); a.selecting(b, new MouseEvent('click')); }")
    tab.page.locator(".ck").first.check()
    tab.page.evaluate("() => window.Nasby.mods.dom.toast('Made up')")
    assert tab.page.evaluate(there, sorted(MADE)) == []


def test_somebody_who_isnt_the_owner_has_the_same_rows(sign_in):
    tab = sign_in("viewer", viewport={"width": 440, "height": 956})
    tab.go("me")
    assert tab.page.evaluate("s => s.map(x => document.querySelectorAll(x).length)", [ROW % "mePw", ROW % "meKeys"]) == [1, 1]
