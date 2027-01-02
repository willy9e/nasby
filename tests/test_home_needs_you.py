"""Home's "Needs you" card: the hold on off-site copies, what waits in Review and the PDFs that need a password stood as three boxes of
three kinds, one on the other, and pushed the rest of Home down. They are rows of one card now, in the color the hero had."""
import os
import re

from test_home_page import group, home
from web_render import render

ROOT = os.path.join(os.path.dirname(__file__), "..", "app")


def _read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


def _hold(by="changes"):
    return {"at": "2026-03-09T12:00:00Z", "by": by, "text": "Made-up <why>."}


def _waiting(total):
    return {"g": {"total": total, "groups": [group(f"Docs/{i}", 10 - i) for i in range(6)]}, "hero": True, "grid": ["due"]}


def _pdfs(n):
    return [{"id": 900 + i, "name": f"Made-up {i} <b>.pdf", "path": f"Docs/Made-up {i}.pdf"} for i in range(n)]


def _card(html):
    return re.search(r'<section class="hneed">.*?</section>', html, re.S)[0]


def test_home_has_one_card_for_what_needs_you():
    html = home(hold=_hold(), locked=_pdfs(2), **_waiting(3))
    assert html.count('<section class="hneed">') == 1
    card = _card(html)
    # the hold first, then Review, then the PDFs; and no card with nothing in it
    assert "<h3>Needs you <span>3</span></h3>" in card
    assert card.index('class="hneed-r hold"') < card.index("waiting for your yes") < card.index("need a password")
    assert "<h3>Needs you <span>1</span></h3>" in _card(home(locked=_pdfs(1)))
    assert "hneed" not in home() and "hneed" not in home(g={"total": 5, "groups": []}, hero=False)
    # Review's row is there when the hero was: Review leads the cards and something waits (tried in tests/browser/test_home.py)
    load = _part(_read("web/src/home.ts"), "export async function loadHome()", "\n}\n")
    assert 'const hero = order[0] === "review" && g.total > 0;' in load and "g, hero, " in load


def test_the_hold_is_never_folded_away_and_says_what_it_said():
    for by in ("changes", "owner", "main", "move"):
        banner = render("app/web/src/ui/HoldNotice.svelte", {"hold": _hold(by)})
        row = render("app/web/src/ui/HoldNotice.svelte", {"hold": _hold(by), "row": True})
        card = _card(home(hold=_hold(by)))
        assert 'class="hneed-r hold"' in row and 'class="hneed-r hold"' in card
        for html in (banner, row, card):
            assert "<details" not in html and "<summary" not in html and "Off-site copies and clean-ups are on hold.</b> Made-up &lt;why>." in html
            assert ('href="#/settings/move">Finish the move' in html) is (by == "move") and ("carry on</button>" in html) is (by != "move")
            assert ('href="#/changes?days=1">See what changed' in html) is (by != "move")
        # one set of words for the row and for the banner on "What changed"
        why = re.search(r'<div class="small">(.*?)</div>', row, re.S)[1]
        assert (why == "" and by == "move") or (why in banner and why)
    assert "{#if d.hold}<HoldNotice hold={d.hold}" in _read("web/src/pages/Changes.svelte")      # that page keeps its banner


def test_the_rows_that_open_keep_their_buttons_and_their_words_for_one():
    def rows(**more):
        return re.findall(r"<details class=\"hneed-r\"><summary>(.*?)</summary>(.*?)</details>", home(**more), re.S)

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html)).strip()
    (one, inside), = rows(**_waiting(1))
    assert words(one) == "1 file is waiting for your yes Review it" and '<a class="btn sm" href="#/review">Review it</a>' in one      # the button is there before the row is opened
    assert "<p>Nasby worked out where it belongs. Nothing moves until you approve it.</p>" in inside
    (many, inside), = rows(**_waiting(1200))
    assert words(many) == "1,200 files are waiting for your yes Review them" and "where they belong." in inside
    assert inside.count('<a href="#/review">') == 4 and '<span class="grow">Docs/0</span><b>10</b>' in inside and "Docs/4" not in inside
    (one, inside), = rows(locked=_pdfs(1))
    assert words(one) == "1 PDF needs a password Skip it" and '<button class="sm">Skip it</button>' in one
    assert "<p>Open it to type it, or skip it to leave it filed by name.</p>" in inside and "more" not in inside
    (many, inside), = rows(locked=_pdfs(7))
    assert words(many) == "7 PDFs need a password Skip all" and "Open one to type it, or skip them to leave them filed by name." in inside
    assert inside.count('data-act="open"') == 5 and "<p>and 2 more</p>" in inside and 'data-id="900" title="Docs/Made-up 0.pdf"' in inside and "Made-up 0 &lt;b>.pdf" in inside
    assert words(rows(locked=_pdfs(200))[0][0]) == "200 or more PDFs need a password Skip all"


def test_the_card_has_the_heros_color_and_the_hero_is_gone():
    css = _read("nasby/static/app.css")
    assert re.search(r"\.hneed\{[^}]*background:var\(--fill\);color:var\(--accent-ink\)", css)
    assert re.search(r"\.hneed-r\.hold\{[^}]*background:var\(--card\);color:var\(--ink\)", css)       # the warning on a panel of its own
    assert re.search(r"\.hneed-r\.hold>svg\.i,\.hneed-r\.hold b\{color:var\(--warn\)\}", css)
    page, code = _read("web/src/pages/Home.svelte"), _read("web/src/home.ts")
    assert '<section class="hneed">' in page and "export async function loadHome()" in code       # Home is drawn there: "hhero" missing says something
    assert "hhero" not in css and "hhero" not in page and "hhero" not in code
