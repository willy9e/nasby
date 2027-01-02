"""The Offline page as it's drawn (app/web/src/pages/Offline.svelte). What its button does is in tests/browser/test_offline.py."""
import re

from web_render import render


def _kept(n, name, **more):
    return {"id": n, "name": name, "kind": "pdf", "size": 2048, "at": "2026-03-09T12:00:00Z", **more}


def page(kept=(), online=True, used=0, ready=True):
    return render("app/web/src/pages/Offline.svelte", {"params": {}, "rest": "", "data": {"kept": list(kept), "online": online, "used": used, "ready": ready}})


def test_each_kept_file_says_what_it_is_and_opens():
    html = page([_kept(7, "a <b>&.pdf"), _kept(8, "roof.jpg", kind="image"), _kept(9, "notes.txt", kind=None, size=None)])
    assert "a &lt;b>&amp;.pdf" in html and "<b>" not in html                       # a file's name is text
    assert '<a class="grow" href="/api/file/7" target="_blank" rel="noopener">' in html
    assert html.count('<div class="it row">') == 3 == len(re.findall(r'<button class="sm ghost">Remove</button>', html))
    said = re.findall(r'<span class="muted small">(kept [^<]+|[^<]+ · kept [^<]+)</span>', html)
    assert [s.split("kept ")[0] for s in said] == ["2.0 KB · ", "2.0 KB · ", ""] and all("2026" in s for s in said), said
    pdf, photo, other = re.findall(r'<span class="tn">(.*?)</span>', html, re.S)       # a picture has its own icon
    assert "<svg" in pdf and pdf == other != photo


def test_the_top_line_says_whether_theres_a_connection_and_whats_used():
    top = '<h2 style="margin:0">Offline</h2><span class="muted small">'
    assert f"{top}Connected</span>" in page()
    assert f"{top}No connection right now · 4.0 KB used on this device</span>" in page(online=False, used=4096)
    assert "pdots" not in page()                                                   # it has no options


def test_an_empty_one_says_so_and_a_browser_that_cant_keep_is_told_why():
    html = page()
    assert "<h3>Nothing kept offline on this device yet</h3>" in html and 'class="list"' not in html and "Remove" not in html
    assert "This browser can only keep files" not in html
    assert '<div class="card" style="padding:14px">This browser can only keep files when Nasby is opened over HTTPS' in page(ready=False)
