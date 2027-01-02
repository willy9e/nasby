"""Scan's page as it's drawn (app/web/src/pages/Scan.svelte). Photos, corners and saving are in tests/browser/test_scan.py."""
import re

from web_render import render

OWNER = {"owner": True, "admin": True}


def test_before_the_first_photo():
    html = render("app/web/src/pages/Scan.svelte", {"params": {}, "rest": "", "data": None}, OWNER)
    assert '<h2 style="margin:0">Scan</h2><span class="muted small below">Pages go into <code>Scans</code> as one PDF, made searchable and filed like anything else there.</span>' in html
    assert '<span class="right"><button type="button" class="pdots" aria-haspopup="menu" title="More" aria-label="More">⋯</button></span>' in html
    said = re.sub(r"<[^>]*>", " ", html)
    assert "Lay the page on a darker surface" in said and "Take a photo" in said and "Choose photos" in said
    assert "Save PDF" not in said and "scanstrip" not in html
    # the camera for one photo, and any number from those the phone has
    assert re.search(r'<input type="file" id="scanCam" accept="image/\*" capture="environment" hidden(="")?\s*/?>', html)
    assert re.search(r'<input type="file" id="scanPick" accept="image/\*" multiple(="")? hidden(="")?\s*/?>', html)
