"""Browse's page as it's drawn (app/web/src/pages/Browse.svelte): a folder's folders and files, and a locked folder's page. What's pressed on it,
uploading and dropping are in tests/browser/test_browse.py, the list of files in test_file_list_parts.py."""
import re

from web_render import render

OWNER = {"owner": True, "admin": True, "rights": [], "folders": []}
ADMIN = {**OWNER, "owner": False}
VIEWER = {"owner": False, "admin": False, "rights": [], "folders": []}
ADDS = {**VIEWER, "rights": ["add"]}
GONE = "This folder isn't on the NAS. It may have been moved, renamed or deleted."
ODD = 'a "b" & <img src=x>'


def _file(i, name):
    return {"id": i, "name": name, "path": f"Documents/{name}", "ext": ".txt", "size": 2048, "mtime": "2026-03-01T12:00:00Z", "kind": "text"}


def _folder(name, **more):
    return {"name": name, "files": 1234, "bytes": 4096, "mtime": None, **more}


def page(path, me=OWNER, params=None, **data):
    return render("app/web/src/pages/Browse.svelte", {"params": params or {}, "rest": path, "data": {"path": path, "folders": [], "files": [], **data}}, me)


def test_a_folder_says_where_it_is_and_whats_in_it():
    html = page(f"Documents/50% {ODD}", folders=[_folder("Home"), _folder(ODD)], files=[_file(1, "a.txt"), _file(2, "b.txt")])
    crumbs = re.search(r'^\s*<div class="crumbs">(.*?)</div>', html, re.S)[1]
    assert re.findall(r'<a href="([^"]*)">', crumbs) == ["#/browse", "#/browse/Documents", "#/browse/Documents/50%25%20a%20%22b%22%20%26%20%3Cimg%20src%3Dx%3E"]
    assert crumbs.endswith("50% a \"b\" &amp; &lt;img src=x></a>") and "<img src=x" not in html
    # the line under it is the one that app.css goes by (.crumbs+.toolbar), with its buttons on the right, which go on to a second line (.toolbar>.right.row)
    bar = re.search(r'</div>\s*<div class="toolbar">(.*?)</span></div>', html, re.S)[1]
    assert '<span>2 folders</span><span class="sep"> · </span><span>2 files</span>' in bar and "<div" not in bar
    right = bar[bar.index('<span class="right row">'):]
    assert re.findall(r'aria-label="([^"]+)"', right) == ["List", "Grid", "More", "Upload"]
    assert re.findall(r'<h3 class="sect">(\w+)</h3>', html) == ["Folders", "Files"] and html.count('<div class="meta">1,234 files · 4.0 KB</div>') == 2
    assert 'data-act="cd" data-path="Documents/50% a &quot;b&quot; &amp; <img src=x>/Home"' in html.replace("&lt;", "<")
    assert html.count('data-act="open"') == 2 and "has more files" not in html
    assert 'data-path="Home"' in page("", folders=[_folder("Home")]), "at the top a folder's path is its name"


def test_how_its_sorted_is_chosen_in_the_list():
    def chosen(**params):
        html = page("Documents", params=params)
        assert re.findall(r'<option value="(\w+)"', html) == ["name", "newest", "oldest", "largest"] and '<select aria-label="Sort">' in html
        return re.findall(r'<option value="(\w+)" selected', html)
    assert chosen() == ["name"] and chosen(sort="largest") == ["largest"]
    assert chosen(sort="odd") == ["name"], "the list stands empty"


def test_more_files_than_are_listed_are_told_of():
    html = page("Documents", files=[_file(i, f"{i}.txt") for i in range(3)], more=True)
    assert "<span>3+ files</span>" in html and "This folder has more files than the 3 shown here. Search to find the others." in html


def test_an_empty_folder_says_what_can_be_done():
    """Files are dropped on it only by whoever may add some there, and so it is with the Upload button."""
    for me, says, hint in ((OWNER, "Nothing here yet", True), (ADDS, "Nothing here yet", True), (VIEWER, "Nothing indexed here yet", False)):
        html = page("Documents", me)
        assert f"<h3>{says}</h3>" in html and ("Drop files on this page to upload them." in html) is hint and ('aria-label="Upload"' in html) is hint, me
    assert "Nothing" not in page("Documents", folders=[_folder("Home")]) and "Files</h3>" not in page("Documents", folders=[_folder("Home")])


def test_a_folder_that_isnt_there():
    """What the NAS says of it to an Admin is word for word what it says of a locked one (routes/search.py), and the page has nothing else to go by."""
    for me in (OWNER, ADMIN, VIEWER):
        html = page("Documents/Shut", me, missing=True)
        assert f'<div class="empty">{GONE}</div>' in html and "lock" not in html.lower() and "password" not in html.lower()


def test_only_the_owner_sees_what_can_be_done_with_a_locked_folder():
    for me, menu in ((OWNER, 1), (ADMIN, 0)):           # (the NAS doesn't even list it to an Admin)
        html = page("Documents", me, folders=[_folder("Shut", locked=True)])
        row = html[html.index('<div class="folder locked"'):]
        assert '<div class="meta">Locked</div>' in row and "1,234" not in row, me
        assert row.count('data-act="folderMenu"') == menu == row.count('data-locked="1"'), me


# ---------------------------------------------------------------- a locked folder's page
def test_a_locked_folder_asks_for_the_password():
    html = page(f"Documents/{ODD}", locked=True, inside="asks")
    assert '<div class="lockgate">' in html and '<h2>a "b" &amp; &lt;img src=x> is locked</h2>' in html and 'aria-label="Upload"' not in html
    assert re.search(r'<input type="password" id="lkpw" autocomplete="current-password" placeholder="Password"', html) and '<button class="primary">Open</button>' in html


def test_one_that_isnt_there_while_the_lock_is_open_doesnt_ask_again():
    html = page("Documents/Shut/Nothing", locked=True, inside="gone")
    assert f'<div class="empty">{GONE}</div>' in html and "password" not in html.lower() and re.search(r'<div class="crumbs"><svg', html)


def test_whats_in_a_locked_folder_while_its_open():
    inside = {"folders": [{"name": "Old", "mtime": 0}], "files": [{"name": ODD, "path": f"Shut/{ODD}", "size": 2048, "mtime": 1_772_000_000, "ext": ""}]}
    html = page("Shut", locked=True, inside=inside)
    assert "1 folders · 1 files · open for 10 minutes" in html and ">Lock now</button>" in html and 'data-act="cd" data-path="Shut/Old"' in html
    there = "/api/locked/file?path=Shut%2Fa%20%22b%22%20%26%20%3Cimg%20src%3Dx%3E"
    assert f'<a class="name" href="{there}" target="_blank" rel="noopener">a "b" &amp; &lt;img src=x></a>' in html
    assert f'href="{there}&amp;download=true">Download</a>' in html and "<img" not in html
    assert '<div class="empty">Nothing here.</div>' in page("Shut", locked=True, inside={"folders": [], "files": []})
