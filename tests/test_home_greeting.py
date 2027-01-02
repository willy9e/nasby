"""Home's greeting ("Good evening" and the date) stands in the bar at the top, at its left. The search box is a round
button at the right there, with the others, and opens into a box when it's clicked."""
import os
import re

from test_home_page import data
from web_render import render

WEB = os.path.join(os.path.dirname(__file__), "..", "app")


def _read(path):
    with open(os.path.join(WEB, path), encoding="utf-8") as f:
        return f.read()


def test_the_greeting_is_in_the_top_bar_and_only_on_home():
    page, router = _read("nasby/static/index.html"), _read("web/src/router.ts")
    home, drawn = _read("web/src/home.ts"), _read("web/src/pages/Home.svelte")
    # at the left, and the search box with the buttons at the right
    bar = page[page.index('<div class="top">'):page.index('<div class="mergetabs')]
    assert bar.index('id="hello"') < bar.index('id="qform"') < bar.index('class="top-actions"')
    hello = router[router.index("function renderHello("):]
    hello = hello[:hello.index("\n}\n")]
    assert 'route === "home" && pref("home.greeting")' in hello       # and nowhere for somebody who hid it (Options, Greeting)
    assert "export async function loadHome()" in home and '<div class="home">' in drawn       # Home is drawn there: "Good" missing says something
    assert "Good morning" in hello and "Good evening" in hello and "Good" not in home + drawn
    assert "renderHello(route);" in router[router.index("export function renderNav("):router.index("function renderHello(")]
    # the squid beside it on a phone is a second drawing: the first one's colors can't be had while the side menu isn't shown
    assert 'class="logo"' in page and re.search(r"replace\(/\\barm\(\?=", hello)


def test_the_greeting_is_at_the_left_and_search_is_a_round_button_at_the_right():
    css = _read("nasby/static/app.css")
    closed = ".top.greets .q:has(input:placeholder-shown):not(:focus-within)"
    assert ".top.greets .hello{flex:1;min-width:0}.top.greets .top-actions{margin-left:0}" in css      # the greeting takes the room, the rest is at the right
    assert "display:grid" not in css[css.index("/* Home's greeting"):css.index(".hello .logo{")]
    # a round button the others' size until it's clicked or something is typed in it, then a box
    assert closed + "{width:38px;height:38px;border-radius:50%" in css and ".top.greets .q{flex:none;width:340px;" in css
    assert closed + " input::placeholder{color:transparent}" in css and closed + " .sugbox{display:none}" in css
    phone = css[css.index("/* phone */"):css.index("@media (min-width:821px){.tabbar")]
    assert closed + "{width:36px;height:36px}" in phone
    # where there's no room for both, the box takes the bar while it's open
    opened = ".top.greets:has(.q:focus-within,.q input:not(:placeholder-shown))"
    assert opened + " .hello{display:none}" in phone and opened + " .q{flex:1;width:auto;" in phone


def test_homes_options_are_at_its_foot_and_open_above_their_button():
    drawn, prefs = render("app/web/src/pages/Home.svelte", {"params": {}, "rest": "", "data": data()}), _read("web/src/prefs.ts")
    foot = drawn[drawn.index('<div class="hfoot">'):]
    assert 'class="sm ghost optbtn" data-act="pageOpts" data-route="home"' in foot and "Customize Home" in foot and "<section" not in foot
    opens = prefs[prefs.index("pageOpts: el =>"):prefs.index("pageOptsClose: ()")]
    assert "r.top - pop.offsetHeight - 6" in opens and "innerWidth - pop.offsetWidth - 8" in opens
