"""Home as it's drawn (app/web/src/pages/Home.svelte) from made-up answers: its cards, what each says when it has nothing or wasn't
answered, and the card that add-ons put there as a string. What it asks of the NAS and what its buttons do is in tests/browser/test_home.py."""
import re

from test_web_parts import _plain, _same, old
from web_render import render

OWNER = {"owner": True, "admin": True}
PAGE = "app/web/src/pages/Home.svelte"
EMPTY = {"review": "All caught up. New files get a suggestion as the AI reads them.", "due": "Nothing in the next 60 days.",
         "recent": "Nothing indexed yet. Nasby looks for new files every few minutes."}
ADDON = '<section class="hcard "><a class="hhead" href="#/made-up"><h3>Made-up</h3></a><div class="hbig">7</div></section>'


def group(key, n, conf=None):
    return {"key": key, "n": n, "folders": 0, "avg_conf": conf, "renames": 0, "examples": []}


def item(n, name, **more):
    return {"id": n, "name": name, "path": f"Docs/{name}", "ext": ".pdf", "kind": "pdf", "size": 1, "title": None, **more}


def due(row, day=20, month="Mar", text="due in 6d", look="chip due"):
    return {"row": row, "day": day, "month": month, "chip": {"text": text, "look": look} if text else None}


def data(**more):
    """What loadHome (home.ts) gives the page, for an owner's NAS with nothing on it yet"""
    return {"lost": {}, "hold": None, "locked": [], "g": {"total": 0, "groups": []}, "hero": False, "dueDays": 60, "side": None, "health": None, "ig": None,
            "addons": "", "due": [], "recent": [], "grid": ["review", "due", "storage", "addons"], "wide": True, "bars": True, "tip": "", **more}


def home(me=OWNER, **more):
    return render(PAGE, {"params": {}, "rest": "", "data": data(**more)}, me)


def card(html, title):
    return re.search(rf'<section class="hcard [^"]*"><a class="hhead" href="[^"]*"><h3>{title}</h3>.*?</section>', html, re.S)[0]


def words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html)).strip()


def test_the_parts_card_is_the_one_add_ons_get_as_a_string():
    for cls in ("", "warn"):
        part = render("tests/fixtures/HomeCard.svelte", {"title": "Made-up", "href": "#/made-up", "cls": cls, "text": "Two & more"})
        string = old("homeCard", "Made-up", "#/made-up", "<p>Two &amp; more</p>", cls)
        _same(_plain(part), string)
    assert "<svg" in string


def test_an_add_ons_card_stands_among_the_others_as_it_came():
    html = home(addons=ADDON * 2)
    grid = html[html.index('<div class="hgrid">'):html.index('<section class="hrecent">')]
    assert re.search(r"</section>\s*" + re.escape(ADDON * 2) + r"\s*</div>", grid), grid          # no box around them: each is a card of the grid
    assert grid.index("<h3>Storage &amp; backups</h3>") < grid.index("<h3>Made-up</h3>")
    assert "Made-up" not in home(addons=ADDON, grid=["review", "due"])


def test_the_cards_stand_in_the_order_they_are_given():
    titles = lambda html: re.findall(r"<h3>([^<]*)</h3>", html)
    assert titles(home()) == ["Review", "Coming up", "Storage &amp; backups", "Recently added"]
    assert titles(home(grid=["storage", "review"], wide=False)) == ["Storage &amp; backups", "Review"]
    assert titles(home(grid=[], wide=False)) == [] and '<div class="hgrid">' in home(grid=[], wide=False)


def test_review_says_what_waits_and_where_the_most_of_it_would_go():
    groups = [group("Docs/Bills <b>", 1200, 0.934), group("Docs/Two", 3), group("Docs/Three", 2, 0.5), group("Never shown", 1)]
    html = card(home(g={"total": 1207, "groups": groups}), "Review")
    assert '<div class="hbig">1,207<span>filing suggestions waiting</span></div>' in html
    assert re.findall(r'<a href="#/review"><span class="grow">([^<]*)</span><span class="muted small">([^<]*)</span></a>', html) == [
        ("Docs/Bills &lt;b>", "1,200 · 93% sure"), ("Docs/Two", "3"), ("Docs/Three", "2 · 50% sure")]
    assert "<span>filing suggestion waiting</span>" in home(g={"total": 1, "groups": []})


def test_coming_up_has_the_next_four_dates_with_their_way_in():
    rows = [due(item(3, "Bill.pdf", title="Water <b>", expires="2026-03-20")), due({"id": None, "name": "Made-up warranty", "link": "#/household", "expires": "2026-04-30"}, 30, "Apr", "", "")]
    html = card(home(due=rows), "Coming up")
    assert '<a href="javascript:void 0" data-act="open" data-id="3"><span class="hdate"><b>20</b>Mar</span><span class="grow">Water &lt;b></span><span class="chip due">due in 6d</span></a>' in _plainer(html)
    assert '<a href="javascript:void 0" data-act="goto" data-to="#/household"><span class="hdate"><b>30</b>Apr</span><span class="grow">Made-up warranty</span></a>' in _plainer(html)


def _plainer(html):
    return re.sub(r">\s+<", "><", html)


def test_storage_says_how_full_it_is_how_the_backup_went_and_whats_wrong():
    side = {"disk": {"used": 95, "total": 100, "free": 5}, "backup": {"state": "ok", "label": "Backed <up>", "verified": {"ok": False}}}
    drives = {"drives": [{"status": "warn"}, {"status": "bad"}, {"status": "ok"}], "note": "not said"}
    changed = {"id": 1, "drive": False, "unreadable": False}
    html = card(home(side=side, health=drives, ig={"issues": [changed]}), "Storage &amp; backups")
    assert html.startswith('<section class="hcard warn">') and '<span class="sfbar full"><i style="width: 95.0%;"></i></span>' in html.replace('style="width:95.0%"', 'style="width: 95.0%;"')
    assert "Backed &lt;up>" in html and '<span class="chip due over">restore check failed</span>' in html
    assert '<b class="warnt">2 drives need attention</b>' in html and "not said" not in html
    assert '<b class="warnt">1 file changed by itself</b></span>' in html and '<a class="small" href="#/status">See</a>' in html
    assert '<div id="hspace">' in html                                         # the bars are filled in once it shows: in a browser
    assert '<b class="warnt">1 drive needs attention</b>' in home(side=side, health={"drives": [{"status": "warn"}]})
    fine = card(home(side={"disk": None, "backup": {"state": "off", "label": "No off-site backup"}}, health={"drives": [{"status": "ok"}]}, ig={"issues": []}), "Storage &amp; backups")
    assert fine.startswith('<section class="hcard ">') and "1 drive healthy" in fine and "sfbar" not in fine and "warnt" not in fine and "chip" not in fine
    assert "Made-up note" in home(health={"drives": [], "note": "Made-up note"})
    assert '<div id="hspace">' not in home(bars=False)


def test_a_card_with_nothing_in_it_says_so_and_one_that_wasnt_answered_says_why():
    nothing = home()
    for name, said in EMPTY.items():
        assert f"<span>{said}</span>" in nothing, name
    lost = home(lost={name: f"No connection <{name}>" for name in (*EMPTY, "storage")})
    for name, said in EMPTY.items():
        assert f"<span>No connection &lt;{name}></span>" in lost and said not in lost, name
    assert "<span>No connection &lt;storage></span>" in lost
    # the sidebar's numbers came: the card has something to say, and says no more of what didn't
    assert "No connection" not in home(lost={"storage": "No connection"}, side={"disk": None, "backup": None})


def test_what_was_added_last_is_text_and_has_its_menu():
    html = home(recent=[item(7, 'A "b" <i>.pdf', title="A <title>"), item(8, "Plain.pdf")])
    assert 'title="A &quot;b&quot; &lt;i>.pdf"' in html and '<span class="small">A &lt;title></span>' in html and "<i>.pdf" not in html
    assert html.count('<div class="hfile">') == 2 and 'data-act="fileMenu" data-id="8" aria-haspopup="menu" aria-label="More for Plain.pdf">⋯</button>' in html
    assert "Recently added" not in home(wide=False, recent=[item(7, "Made-up.pdf")])


def test_the_tip_and_the_options_are_at_its_foot():
    html = home(tip="Ctrl")
    assert re.search(r'<div class="hfoot"><span class="muted small">Tip: press <kbd>Ctrl K</kbd> to jump anywhere or run an action\.</span><button class="sm ghost optbtn" data-act="pageOpts" data-route="home"><svg', _plainer(html))
    assert "Tip:" not in home() and words(home()).endswith("Customize Home")
