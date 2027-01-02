"""The Recycle bin's page as it's drawn (app/web/src/pages/Recycle.svelte). What it does is in tests/browser/test_recycle.py."""
import re

from web_render import render

TOP = "/volume1/@home/made-up/#recycle"


def _file(path, changed=1_700_000_000, n=1):
    return {"path": path, "bytes": 2048 * n, "changed": changed}


def _folder(path=TOP, files=2, opens=True, largest=(), oldest=()):
    return {"path": path, "bytes": 4096, "files": files, "largest": list(largest), "oldest": list(oldest), "opens": opens}


def _bin(folders, **more):
    return {"at": "2026-03-09T12:00:00Z", "root": "/volume1", "truncated": False, "bytes": 8192, "files": 3, "count": len(folders), "folders": folders, **more}


def page(bin_, running=False):
    return render("app/web/src/pages/Recycle.svelte", {"params": {}, "rest": "", "data": {"at": "all", "page": {"bin": bin_, "running": running}, "open": None}})


def inside(path, folders=(), files=(), more=0):
    listing = {"folder": TOP, "path": path, "folders": list(folders), "files": list(files), "more": more}
    return render("app/web/src/pages/Recycle.svelte", {"params": {}, "rest": "", "data": {"at": "inside", "top": TOP, "path": path, "listing": listing}})


def _words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", html))


def test_each_folder_says_what_it_holds_and_the_first_is_open():
    files = [_file("Docs/a <b>&.txt"), _file("top.zip", changed=0), _file("caf\ufffd.txt")]
    html = page(_bin([_folder(largest=files, oldest=files[:1]), _folder("/volume1/Films/#recycle", files=1, opens=False, largest=files[:1])]))
    assert '<h2 style="margin:0">Recycle bin</h2><span class="muted">8.0 KB in 3 files</span>' in html
    assert 'class="pdots"' in html          # the row behind them is drawn on the press: tests/browser/test_recycle.py
    assert re.findall(r'<details class="card bin" data-bin="([^"]+)"( open="")?>', html) == [(TOP, ' open=""'), ("/volume1/Films/#recycle", "")]
    assert "2 files · " in _words(html) and "1 file · " in _words(html)
    assert "a &lt;b>&amp;.txt" in html and "<b>&" not in html                       # a file's name is text
    assert ">Docs</span>" in html and html.count("Top of the recycle folder") == 2 and ">no date</span>" in html
    assert html.count("<h3>Largest files</h3>") == html.count("<h3>Oldest files</h3>") == 2 and html.count("Nothing to list.") == 1
    # a file opens in a tab of its own. Not one whose name isn't text, nor any of a folder that Nasby can't reach
    opened = re.findall(r'<a class="lf-r binf" target="_blank" rel="noopener" href="/api/recycle/file\?folder=([^&]+)&amp;path=([^"]+)"', html)
    assert [p for _, p in opened] == ["Docs%2Fa%20%3Cb%3E%26.txt", "top.zip", "Docs%2Fa%20%3Cb%3E%26.txt"]
    assert {f for f, _ in opened} == {"%2Fvolume1%2F%40home%2Fmade-up%2F%23recycle"} and html.count('<div class="lf-r binf">') == 2
    assert html.count("Look through all of it") == 1 and html.count("Nasby can't open these files") == 1
    assert '<a href="#/settings/drives">Settings → Drives' in html and '<a href="#/trash">its own Trash</a>' in html


def test_what_was_measured_and_what_was_left_out():
    html = page(_bin([_folder()]))
    assert "Measured " in html and ", in <b>/volume1</b>. Other volumes" in html and "stopped early" not in html and "locked folders" not in html
    assert "largest of" not in html
    html = page(_bin([_folder()], root="", truncated=True, locked=3 * 1024 * 1024, count=1234))
    assert ", in your Nasby folder. Other volumes" in html and "so some files may be missing." in html
    assert "locked folders hold <b>3.0 MB</b>, which isn't counted here" in html
    assert "Showing the 1 largest of 1,234 recycle folders." in _words(html)


def test_the_empty_ones_say_which_they_are():
    none = page(_bin([]))
    assert "<h3>No files in any recycle folder here</h3>" in none and "Measured " in none
    assert "<h3>No files" not in page(_bin([], locked=5))                       # what there is lies in a locked folder, and is said above
    never = page(None)
    assert "<h3>Nothing measured yet</h3><p>Press Measure again to look through the recycle folders.</p>" in never and "Measured " not in never
    assert '<span class="muted">' not in never and ">Measure again</span>" in never and "disabled" not in never
    first = page(None, running=True)
    assert "Measuring your NAS." in first and "<h3>" not in first
    assert re.search(r'<button class="sm" disabled(="")?>', first) and ">Measuring…</span>" in first


def test_inside_a_folder_the_way_there_is_shown():
    entry = lambda name, opens: {"name": name, "path": f"Photos/2019/{name}", "bytes": 1024, "changed": 0, "opens": opens}
    html = inside("Photos/2019", [entry("Garden <i>", True), entry("Shut", False)], [entry("a.jpg", True)], more=1234)
    assert '<h2 style="margin:0">2019</h2>' in html
    trail = re.search(r'<p class="small binp">(.*?)</p>', html, re.S)[1]
    assert _words(trail) == f"Recycle bin › {TOP} › Photos › 2019" and "<b>2019</b>" in trail
    assert re.findall(r'href="#/recycle\?folder=[^&]+&amp;path=([^"]*)"', trail) == ["", "Photos"]
    assert html.count('<a class="lf-r binf" href="#/recycle?') == 1 and "Garden &lt;i>" in html and '<div class="lf-r binf"><span class="ellip">' in html
    assert 'href="/api/recycle/file?' in html and "1,234 more aren't shown." in _words(html) and "Nothing to show" not in html
    empty = inside("")
    assert '<h2 style="margin:0">Recycle bin</h2>' in empty and "Nothing to show in this folder." in empty and "aren't shown" not in empty
