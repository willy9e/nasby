"""Search's page as it's drawn before the NAS has answered (app/web/src/pages/Search.svelte). What it shows of the answers, and what its buttons and boxes do,
is in tests/browser/test_search.py."""
import os
import re

from web_render import ROOT, render

OWNER = {"owner": True, "admin": True, "level": "owner"}


def page(params, recent=(), me=OWNER):
    return render("app/web/src/pages/Search.svelte", {"params": params, "rest": "", "data": {"params": params, "recent": list(recent)}}, me)


def test_its_drawn_at_once_with_what_the_address_keeps_to():
    html = page({"q": "a <b>", "kind": "pdf,image", "folder": "Documents", "size_min": "0.5"})
    assert '<div class="muted small">Loading filters…</div>' in html and "nas-squid" in html and 'class="empty"' not in html
    # what each Remove takes away is in the component, not on the button (test_lighter.py): tests/browser/test_search.py presses them
    chips = re.findall(r'<span class="chip">([^<]*)<button aria-label="Remove">', html)
    assert chips == ["PDFs", "Images", "In Documents", "≥ 0.5 MB"]
    assert "Clear all</button>" in html and "<b>" not in html
    assert '<select aria-label="Search mode">' in html and '<option value="relevance" selected' in html


def test_without_words_there_is_no_mode_and_the_newest_come_first_with_the_recent_searches_above():
    html = page({}, ["boiler", 'a & "b"'])
    assert "Search mode" not in html and "Best match" not in html and '<option value="newest" selected' in html
    assert re.findall(r'<a class="chip" href="([^"]*)">', html) == ["#/search?q=boiler", "#/search?q=a%20%26%20%22b%22"]
    assert "Clear all" not in html and ">Recent:</span>" in html
    assert ">Recent:</span>" not in page({})


def test_a_search_within_one_persons_photos_says_so_before_the_name_has_come():
    assert re.findall(r'<span class="chip">([^<]*)<button aria-label="Remove">', page({"person": "7,8"})) == ["Photos of one person"] * 2


def test_the_tiles_of_photos_are_as_photos_ts_writes_them():
    """Photos hasn't moved (Stage 5): the tiles in the two strips above the files are its own text, shown through ui/OldHtml."""
    assert render("app/web/src/ui/OldHtml.svelte", {"html": '<a class="x" data-id="1">a &amp; b</a><i></i>'}) == '<a class="x" data-id="1">a &amp; b</a><i></i>'
    with open(os.path.join(ROOT, "app", "web", "src", "pages", "Search.svelte"), encoding="utf-8") as f:
        assert re.findall(r"<OldHtml html=\{(.+?)\} />", f.read()) == ["got.photos", 'pictureTile(p, now("marked").get(p.id))']
