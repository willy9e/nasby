"""Home's "Needs you" card: the hold on off-site copies, what waits in Review and the PDFs that need a password stood as three boxes of
three kinds, one on the other, and pushed the rest of Home down. They are rows of one card now, in the color the hero had."""
import os
import re

from web_render import render

ROOT = os.path.join(os.path.dirname(__file__), "..", "app")


def _read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


def test_home_has_one_card_for_what_needs_you():
    home = _read("web/src/home.ts")
    view = _part(home, "export async function viewHome()", "\n}\n")
    assert view.count("needsHTML(") == 1
    assert "holdHTML" not in home and "heroHTML" not in home and "lockedHTML" not in home
    card = _part(home, "function needsHTML(", "\n}\n")
    # the hold first, then Review, then the PDFs; and no card with nothing in it
    assert re.search(r"\[holdRowHTML\(hold\), .*reviewRow\(g\).*, lockedRow\(locked\)\]\.filter\(Boolean\)", card)
    assert 'rows.length ? `<section class="hneed">' in card and ': "";' in card
    assert "Needs you <span>${rows.length}</span>" in card
    # Review's row is there when the hero was: Review leads the cards and something waits
    assert 'const hero = order[0] === "review" && g.total > 0;' in view and "hero ? g : null" in view


def test_the_hold_is_never_folded_away_and_says_what_it_said():
    changes = _read("web/src/changes.ts")
    row = _part(changes, "export const holdRowHTML", ";\n")
    assert "<details" not in row and "<summary" not in row and 'class="hneed-r hold"' in row
    assert "Off-site copies and clean-ups are on hold." in row and "esc(h.text)" in row
    # one set of words for the row and for the banner on "What changed" (the buttons: tests/test_changes_page.py)
    assert row.count("holdWhy(h)") == 1 and row.count("holdBtns(h)") == 1
    for by in ("changes", "owner", "main", "move"):
        banner = render("app/web/src/ui/HoldNotice.svelte", {"hold": {"at": "2026-03-09T12:00:00Z", "by": by, "text": "Made-up <why>."}})
        assert "<details" not in banner and "<summary" not in banner and "Off-site copies and clean-ups are on hold.</b> Made-up &lt;why>." in banner
        assert ('href="#/settings/move">Finish the move' in banner) is (by == "move") and ("carry on</button>" in banner) is (by != "move")
    btns = _part(changes, "const holdBtns", ";\n")
    assert 'data-act="chFine"' in btns and 'href="#/changes?days=1"' in btns and 'href="#/settings/move"' in btns
    assert "{#if d.hold}<HoldNotice hold={d.hold}" in _read("web/src/pages/Changes.svelte")      # that page keeps its banner


def test_the_rows_that_open_keep_their_buttons_and_their_words_for_one():
    home = _read("web/src/home.ts")
    row = _part(home, "const needRow", ";\n")
    assert row.index("<summary>") < row.index("${btn}") < row.index("</summary>")          # the button is there before the row is opened
    review, locked = _part(home, "function reviewRow(", "\n}\n"), _part(home, "function lockedRow(", "\n}\n")
    assert 'file${one ? " is" : "s are"} waiting for your yes' in review and 'Review ${one ? "it" : "them"}' in review
    assert 'href="#/review"' in review and 'data-act="homeGroup"' in review and "slice(0, 4)" in review
    assert 'data-act="homeSkipLocked"' in locked and 'n === 200 ? "200 or more" : n' in locked
    assert "slice(0, 5)" in locked and "and ${n - 5} more" in locked and 'data-act="open"' in locked


def test_the_card_is_one_like_the_others_with_one_button_that_leads_and_the_hero_is_gone():
    css = _read("nasby/static/app.css")
    # It was a block in the person's color with every button alike, and outweighed all else on Home
    assert re.search(r"\.hneed\{background:var\(--card\);color:var\(--ink\);border:1px solid color-mix\(in srgb,var\(--fill\) 45%,var\(--line\)\)", css)
    assert ".hneed h3+details.hneed-r summary .btn,.hneed h3+details.hneed-r summary button{background:var(--fill);color:var(--accent-ink);" in css
    assert ".hneed-r summary .btn,.hneed-r summary button{background" not in css.replace(".hneed h3+details.hneed-r summary .btn,.hneed h3+details.hneed-r summary button{background", "")
    assert ".hgrid{align-items:start}" not in css                     # Home's cards are as tall as the tallest in their row
    assert re.search(r"\.hneed-r\.hold\{[^}]*background:var\(--card\);color:var\(--ink\)", css)       # the warning on a panel of its own
    assert re.search(r"\.hneed-r\.hold>svg\.i,\.hneed-r\.hold b\{color:var\(--warn\)\}", css)
    home = _read("web/src/home.ts")
    assert "export async function viewHome()" in home              # Home is still drawn there: "hhero" missing says something
    assert "hhero" not in css and "hhero" not in home
