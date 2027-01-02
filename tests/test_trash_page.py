"""The Trash's page as it's drawn (app/web/src/pages/Trash.svelte). What its buttons do is in tests/browser/test_trash.py."""
import re

from web_render import render

OWNER, ADMIN, EDITOR = {"owner": True, "admin": True}, {"owner": False, "admin": True}, {"owner": False, "admin": False, "level": "editor"}


def _gone(path, **more):
    return {"path": f"_to_delete/{path}", "from": path, "folder": False, "bytes": 2048, "at": "2026-03-09T12:00:00Z", "empties": None, **more}


def page(items, me=OWNER, **more):
    return render("app/web/src/pages/Trash.svelte", {"params": {}, "rest": "", "data": {"items": items, "bytes": 4096, "days": 30, "total": len(items), "more": 0, **more}}, me)


def test_each_row_says_what_it_was_and_where():
    html = page([_gone("Docs/a <b>&.txt"), _gone("top.txt"), _gone("Docs/Old", folder=True, files=1), _gone("Docs/Older", folder=True, files=12, empties="2026-04-08T12:00:00Z")])
    assert '<h2 style="margin:0">Trash</h2><span class="muted small">4 items · 4.0 KB</span>' in html
    assert "a &lt;b>&amp;.txt" in html and "<b>" not in html                       # a file's name is text
    assert "was in Docs · 2.0 KB · " in html and "was in the top folder · " in html
    assert "· folder, 1 file<" in html and "· folder, 12 files<" in html and html.count(" · deleted ") == 1
    assert html.count('<label class="it trit">') == 4 == len(re.findall(r'<button class="sm">Put back</button>', html)) and "_to_delete" not in html
    # nothing is ticked yet: the button for that waits. Its word is for a screen reader alone on a phone (app.css)
    top = re.search(r'<span class="right row">(.*?)</span></div>', html, re.S)[1]
    assert re.search(r'<button class="sm" disabled(="")?>', top) and '<span class="lword">Put back</span>' in top


def test_one_is_one_and_what_isnt_listed_is_counted():
    html = page([_gone("a.txt")])
    assert ">1 item · " in html and "more" not in re.sub(r"<[^>]*>", "", html).lower()
    assert "Showing the newest 1; 4,999 more are in the Trash too." in page([_gone("a.txt")], more=4999, total=5000)
    assert "1 more is in the Trash too." in page([_gone("a.txt")], more=1, total=2)


def test_an_empty_one_says_so():
    html = page([])
    assert "<h3>The Trash is empty</h3>" in html and "0 items" in html and "Put back" not in html and 'class="list"' not in html


def test_who_can_change_when_its_emptied_is_told_where():
    there = "Settings → Drives &amp; folders"
    for days, said in ((30, "Each is deleted for good 30 days after it came in"), (0, "Nothing is deleted automatically")):
        for me, sees in ((OWNER, True), (ADMIN, True), (EDITOR, False)):
            html = page([_gone("a.txt")], me, days=days)
            assert said in html and (there in html or there.replace("&amp;", "&") in html) is sees, (days, me)
