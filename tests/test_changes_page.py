"""What changed as it's drawn (app/web/src/pages/Changes.svelte), and the notice that things are on hold (ui/HoldNotice.svelte), which
is a row of Home's "Needs you" too. What its buttons and boxes do is in tests/browser/test_changes.py."""
import os
import re

import pytest
from test_web_parts import _plain, _same
from web_render import ROOT, render

OWNER, ADMIN, EDITOR = {"owner": True, "admin": True}, {"owner": False, "admin": True}, {"owner": False, "admin": False, "level": "editor"}
PAGE, NOTICE = "app/web/src/pages/Changes.svelte", "app/web/src/ui/HoldNotice.svelte"
BY = ["changes", "owner", "user:7", "main", "move"]


def _n(added=0, changed=0, deleted=0, moved=0, **more):
    return {"added": added, "changed": changed, "deleted": deleted, "moved": moved, **more}


def _file(kind, path, to=None, size=None):
    return {"at": "2026-03-09T12:00:00Z", "kind": kind, "path": path, "to_path": to, "size": size}


def _hold(by, text="12 files got odd names."):
    return {"at": "2026-03-09T12:00:00Z", "by": by, "text": text}


def page(me=OWNER, params=None, **more):
    data = {"days": [_n(1200, moved=1, day="2026-03-09")], "folders": [_n(1200, deleted=2, folder="Docs/a <b>")], "total": 1,
            "events": [_file("added", "Docs/a <b>/n&w.txt", size=2048)], "alert": None, "hold": None, **more}
    return render(PAGE, {"params": params or {}, "rest": "", "data": data}, me)


def _words(html):
    return re.sub(r"<[^>]*>", "", html)


def test_days_folders_and_files_as_they_are_named():
    html = page(total=1201)
    assert '<span class="grow">Mon, Mar 9</span><span class="chip ">1,200 added</span><span class="chip ">1 moved</span></div>' in html
    assert '<span class="grow">Docs/a &lt;b></span><span class="chip ">1,200 added</span><span class="chip due">2 gone</span></a>' in html
    assert '<span class="chip ">added</span> n&amp;w.txt</div>' in html and "<b>" not in html          # a file's name is text
    assert '<div class="path">Docs/a &lt;b>/n&amp;w.txt · 2.0 KB · ' in html
    assert "…and 1,200 more" in html and "more" not in _words(page()).replace("Moves and", "").split("Latest")[1]


def test_the_boxes_show_what_the_address_asks_for():
    def chosen(html):
        return [re.findall(r'<option value="([^"]*)" selected(?:="")?>([^<]*)', box) for box in re.findall(r"<select.*?</select>", html, re.S)]
    assert chosen(page()) == [[("7", "Last 7 days")], [("", "Everything")]]
    assert chosen(page(params={"days": "1", "kind": "deleted"})) == [[("1", "Today")], [("deleted", "Gone")]]
    assert 'aria-label="Period"' in page() and 'aria-label="Kind"' in page() and "✕" not in page()


def test_the_trash_is_the_trash_and_the_folder_asked_for_keeps_its_name():
    html = page(params={"folder": "_to_delete/Docs"}, folders=[_n(deleted=1, folder="_to_delete/Docs"), _n(added=1, folder="(top level)")],
                events=[_file("deleted", "Docs/x.txt", to="_to_delete/Docs/x.txt"), _file("added", "_to_delete/y.txt")])
    assert "_to_delete" not in _words(html)
    assert '<span class="grow">Trash/Docs</span>' in html and "Docs/x.txt → Trash/Docs/x.txt · " in html and ">Trash/y.txt · " in html
    assert re.search(r'<span class="chip"><svg[^>]*>.*?</svg> Trash/Docs <a href="#/changes">✕</a></span>', html, re.S)
    # what a press asks for is the folder's real name, and for the row of the top level none
    assert re.findall(r'<a href="([^"]*)" class="row chrow">', html) == ["#/changes?folder=_to_delete%2FDocs", "#/changes"]
    assert '<span class="grow">(top level)</span>' in html


def test_the_dots_have_the_way_to_moves_and_approvals():
    """Their rows are drawn once they're pressed: tests/browser/test_changes.py does that."""
    assert re.search(r'<button type="button" class="pdots" aria-haspopup="menu" title="More" aria-label="More">⋯</button>', page())
    assert '{ icon: "history", label: "Moves and approvals", href: "#/history" }' in open(os.path.join(ROOT, PAGE), encoding="utf-8").read()


def test_nothing_in_this_period_says_so():
    html = page(total=0, days=[], folders=[], events=[])
    assert "<h3>Nothing changed in this period</h3>" in html and "chgrid" not in html and "Latest" not in html
    assert "<h3>Nothing changed in this period in this folder</h3>" in page(params={"folder": "Docs"}, total=0, events=[])


def test_who_runs_nasby_can_put_it_on_hold_and_the_alert_gives_way_to_the_hold():
    button = '<button class="sm" title="Stop the off-site copy and clean-ups until you say">'
    for me, sees in ((OWNER, True), (ADMIN, True), (EDITOR, False)):
        assert (button in page(me)) is sees, me
    assert "<b><svg" not in page() and "on hold." not in page()
    assert "Lots changed at once.</b> 300 files &lt;x>" in page(alert="300 files <x>")
    held = page(alert="300 files", hold=_hold("changes"))
    assert "on hold.</b> 12 files got odd names." in held and "Lots changed at once" not in held and button not in held


WHY = "So good copies aren't replaced by damaged ones. If these changes were yours, carry on. If not, turn off the computer that made them first."


@pytest.mark.parametrize("by", BY)
def test_the_notice_as_homes_row_is_what_home_draws(by):
    """The markup that stood in Home's "Needs you" as long as it was a string there"""
    text = "12 files <i>odd</i> & more."
    part = render(NOTICE, {"hold": _hold(by, text), "row": True})
    why = "" if by == "move" else "So good copies aren't cleared out for an empty folder." if by == "main" else WHY
    buttons = ('<a class="btn sm" href="#/settings/move">Finish the move</a>' if by == "move" else
               f'<button class="primary sm">{"I took them out" if by == "main" else "These changes were mine"}: carry on</button><a class="btn sm" href="#/changes?days=1">See what changed</a>')
    icon = render("app/web/src/ui/Icon.svelte", {"name": "shield"})
    _same(_plain(part), _plain(f'<div class="hneed-r hold">{icon}<div class="grow"><b>Off-site copies and clean-ups are on hold.</b> 12 files &lt;i>odd&lt;/i> &amp; more.<div class="small">{why}</div></div><div class="row wrap">{buttons}</div></div>'))
    assert "&lt;i>odd" in part


def test_the_notice_says_why_and_the_way_on():
    said = {by: render(NOTICE, {"hold": _hold(by)}) for by in BY}
    for by, html in said.items():
        assert html.startswith('<div class="card note bad" style="margin-bottom:12px"><b><svg'), by
        assert "<details" not in html and "<summary" not in html and "Off-site copies and clean-ups are on hold.</b> 12 files got odd names." in html
    for by in ("changes", "owner", "user:7"):
        assert "aren't replaced by damaged ones" in said[by] and ">These changes were mine: carry on</button>" in said[by] and 'href="#/changes?days=1">See what changed' in said[by]
    assert "for an empty folder." in said["main"] and ">I took them out: carry on</button>" in said["main"]
    move = said["move"]
    assert '<div style="margin-top:8px"><a class="btn sm" href="#/settings/move">Finish the move</a></div>' in move and "<button" not in move and 'class="small"' not in move
    # Home's row for a move has its line for why, empty: app.css leaves an empty one out
    assert '<div class="small"></div>' in render(NOTICE, {"hold": _hold("move"), "row": True})
