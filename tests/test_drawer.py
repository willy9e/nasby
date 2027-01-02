"""A file's details, drawn from made-up files (app/web/src/ui/drawer/, opened by preview.ts): what's said of a file, and to whom. What's pressed in
them, what comes late and where the focus is: tests/browser/test_drawer.py."""
import os
import re

import pytest
from conftest import ROOT
from web_render import render

RIGHTS = ["add", "organize", "delete", "share", "ask", "addons"]


def _who(level, rights, folders=(), **more):
    return {"id": 1, "name": "Made up", "level": level, "owner": level == "owner", "admin": level in ("owner", "admin"), "rights": rights, "folders": list(folders), "home": None, **more}


WHO = {"owner": _who("owner", RIGHTS), "admin": _who("admin", RIGHTS), "editor": _who("editor", RIGHTS), "contributor": _who("contributor", ["add"]), "viewer": _who("viewer", []),
       "kept to a folder": _who("editor", ["add", "organize", "ask"], ["Elsewhere"], rights_in={})}
ODD = '<img src=x> & "quotes"'


def _file(name="Bill.pdf", kind="pdf", **more):
    return {"id": 7, "path": f"Documents/Home/{name}", "name": name, "ext": "." + name.rsplit(".", 1)[-1], "kind": kind, "size": 2_500_000, "mtime": "2026-03-01T12:00:00Z", "title": None, "summary": None,
            "category": None, "tags": [], "status": "done", "locked": False, "doc_type": None, "correspondent": None, "amount": None, "doc_date": None, "expires": None, "meta": None, "error": None, "ocr_source": None,
            "ocr_state": None, "ocr_error": None, "pdf_lock": None, "text_preview": None, "text_len": 0, "copies": [], "conversion": None, "suggestion": None, "parts": [], "versions": 1, "shipping": None, "damaged": False, "sensitive": False, **more}


BILL = _file(title="Water bill", summary="What it says", category="Bills", tags=["warm", "a&b"], doc_type="bill", correspondent="Made-up Water", amount=61.2, doc_date="2026-02-01", expires="2099-01-31", locked=True)
ZIP = _file("Pieces.zip", "archive")


def drawn(it, who="owner", **props):
    return render("tests/fixtures/Details.svelte", {"it": it, **props}, me=WHO[who])


def words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html)).replace("&lt;", "<").replace("&amp;", "&")


BOXES = ('data-d="title"', 'data-d="doc_type"', 'data-d="correspondent"', 'data-d="amount"', 'data-d="doc_date"', 'data-d="expires"', 'id="pvrem"', 'id="pvsum"', 'id="pvcat"', 'id="pvtag"', 'aria-label="Remove tag"')


# ---------------------------------------------------------------- who sees and may do what
@pytest.mark.parametrize("who", WHO)
def test_boxes_are_for_whoever_may_change_the_file(who):
    """A viewer had a box for everything Nasby knows about a file, and was refused whatever they typed or pressed. Who may only look reads the same
    things as text."""
    it = {**BILL, "versions": 3, "conversion": {"id": 1, "original": "kept/Bill.pdf", "at": "2026-03-01T12:00:00Z"}}
    html, may = drawn(it, who), who in ("owner", "admin", "editor", "kept to a folder")
    assert [b for b in BOXES if b in html] == (list(BOXES) if may else [])
    assert ('id="pvtab-file"' in html) == may and ("You've edited this file" in html) == may
    known = [f"<div>{k}</div><div>{v}</div>" for k, v in (("Title", "Water bill"), ("Document type", "bill"), ("From", "Made-up Water"), ("Amount", "$61.20"), ("Document date", "Feb 1, 2026"), ("Ends / due", "Jan 31, 2099"),
                                                          ("Category", "Bills"), ("Tags", "warm, a&amp;b"))]
    assert [k in html for k in known] == [not may] * len(known)
    assert "What it says" in html and "<div>Location</div><div>Documents/Home/Bill.pdf</div>" in html
    runs = who in ("owner", "admin")                                 # the NAS does these for whoever runs it, and for nobody else
    for button in ("Read with AI vision", "Restore original"):
        assert (button in html) == runs, button
    assert ("Make searchable" in drawn(BILL, who)) == runs and "Make searchable" not in html
    menu = html[html.index('aria-label="More"'):]
    assert ("Move to Trash" in menu) == (who in ("owner", "admin", "editor")) and ("Share a link" in menu) == (who in ("owner", "admin", "editor"))


def test_an_account_kept_to_folders_is_asked_folder_by_folder():
    """What somebody shared out of their private folder is for looking at, whatever else the account may do; one's own is one's own."""
    shared = {**BILL, "path": "Users/alex/Bill.pdf"}
    me = _who("editor", RIGHTS, home="Users/kim")
    html = render("tests/fixtures/Details.svelte", {"it": shared}, me=me)
    assert 'id="pvtag"' not in html and "Move to Trash" not in html and "Edit pages" not in html
    html = render("tests/fixtures/Details.svelte", {"it": {**BILL, "path": "Users/kim/Bill.pdf"}}, me={**me, "rights": []})
    assert 'id="pvtag"' in html and "Move to Trash" in html and "Edit pages" in html


def test_an_addons_buttons_are_for_whoever_can_open_its_pages():
    assert {who: "Made-up button" in drawn(BILL, who) for who in WHO} == {"owner": True, "admin": True, "editor": True, "contributor": False, "viewer": False, "kept to a folder": False}


def test_links_lead_only_where_the_account_may_go():
    it = {**BILL, "damaged": True, "suggestion": {"id": 1, "to_path": "Bills/Water.pdf"}}
    for who in WHO:
        html = drawn(it, who)
        assert "a sign of damage." in html and ('<a href="#/status">See Status</a>.' in html) == ("See Status" in html) == (who in ("owner", "admin")), who
        assert "Suggested move to <b>Bills/Water.pdf</b>, waiting in " in html and ('<a href="#/review">Review</a>.' in html) == (who in ("owner", "admin", "editor")), who


def test_a_locked_pdf_asks_for_its_password_where_that_helps():
    for lock, ask, words_ in (("ask", True, "Type it to have the file read"), ("skip", True, "You skipped it"), ("open", False, "the one you typed, which wasn't saved")):
        html = drawn(_file(pdf_lock=lock, ocr_state="failed", ocr_error="Made-up reason"))
        assert ('id="pvlockpw"' in html) == ask and words_ in html and (">Skip</button>" in html) == (lock == "ask") and "Made-up reason" not in html
        assert "Read with AI vision" not in html and "Make searchable" not in html
    html = drawn(_file(pdf_lock="ask"), "viewer")
    assert "pvlockpw" not in html and "This PDF needs a password, so it's filed by its name." in html


# ---------------------------------------------------------------- what's said
def test_everything_thats_known_of_a_file_is_text():
    """Names, tags and what a file says of itself come from anywhere."""
    address = {k: ODD for k in ("name", "company", "street", "city", "state", "zip", "country")}
    it = _file(f"{ODD}.pdf", path=f"{ODD}/{ODD}.pdf", title=ODD, summary=ODD, category=ODD, tags=[ODD], doc_type=ODD, correspondent=ODD, error=ODD, text_preview=ODD, ocr_state="failed", ocr_error=ODD, status=ODD, damaged=True,
               copies=[{"id": 8, "path": ODD}], conversion={"id": 1, "original": ODD, "at": ""}, suggestion={"id": 1, "to_path": ODD}, meta={"Model": ODD, "Lens": ODD, "Title": ODD, "Keywords": ODD}, parts=[{"kind": "raw", "id": 9, "name": ODD, "size": 1}],
               shipping={"carrier": ODD, "carrier_name": ODD, "number": ODD, "url": "https://example.com/?a=1&b=2", "direct": True, "label": True, "direction": ODD, "service": ODD, "weight": ODD, "from": address, "to": address})
    for who in ("owner", "viewer"):
        html = drawn(it, who, typed=ODD)
        assert html.count("&lt;img src=x") >= 25 and not re.search(r"<img src=x", re.sub(r'="[^"]*"', "", html))
        assert "https://example.com/?a=1&amp;b=2" in html
    faces = [{"id": 1, "box": [], "person_id": 2, "name": ODD, "birthday": None, "by_hand": False}]
    assert "&lt;img src=x" in (html := drawn(it, what="faces", faces=faces)) and "<img src=x" not in html
    inside = {"inside": {"format": "zip", "files": [{"path": f"{ODD}/{ODD}", "size": 1, "modified": None, "locked": True}], "count": 1, "size": 1, "locked": True, "needs_password": False, "cut": False},
              "ask": {"wrong": ODD}, "shown": {"name": ODD, "look": "text", "blob": {"size": 1}, "url": "", "text": ODD}}
    html = drawn(ZIP, what="archive", inside=inside)
    assert html.count("&lt;img src=x") >= 6 and not re.search(r"<img src=x", re.sub(r'="[^"]*"', "", html))


def test_how_far_the_nas_is_with_a_file_is_said_in_plain_words():
    with open(os.path.join(ROOT, "app", "nasby", "schema.sql"), encoding="utf-8") as f:
        stored = re.search(r"status\s+TEXT NOT NULL DEFAULT 'new',\s*-- ([\w |]+)", f.read()).group(1).split(" | ")
    # every state a file can be in has its words, and they're the ones the iPhone app uses for it. One it doesn't know is said as stored
    said = {"new": "Waiting to be read", "extracted": "Read, waiting for its tags", "done": "Fully processed", "error": "Couldn't be read"}
    assert stored == list(said)
    for status, plain in {**said, "made up": "made up"}.items():
        assert f"<div>Status</div><div>{plain}</div>" in drawn(_file(status=status))
    assert "<div>Status</div><div></div>" in drawn(_file(status=None))                 # not "null"
    assert '<div>Status</div><div>Fully processed · text read by AI vision · <span class="err">Made-up reason</span></div>' in drawn(_file(ocr_source="vision", error="Made-up reason"))


def test_the_picture_at_the_top():
    jpg, heic = _file("A.jpg", "image", live_id=8), _file("A.heic", "image")
    assert '<div class="lbmedia islive" data-live-src="/api/file/8"><img src="/api/file/7"' in drawn(jpg, ui={"photos.live": True})
    assert "livebadge" not in drawn(jpg, ui={"photos.live": False}) and "/api/thumb/7?size=large" in drawn(heic)             # Live Photos as stills, here too
    # the NAS's smaller picture where it makes one, not the whole photo: the file itself only under a Live Photo that's played, and where it makes none
    for still in (drawn(_file("A.jpg", "image")), drawn(jpg, ui={"photos.live": False})):
        assert '<img src="/api/thumb/7?size=large"' in still and '<img src="/api/file/7"' not in still
    assert '<img src="/api/file/7"' in drawn(_file("A.png", "image"))
    assert '<iframe src="/api/file/7"' in drawn(BILL) and "iframe" not in (phone := drawn(BILL, phone=True)) and 'src="/api/thumb/7"' in phone
    assert "<video " in drawn(_file("A.mov", "video")) and "> Play</button>" in (mkv := drawn(_file("A.mkv", "video"))) and "<video" not in mkv
    assert "<audio " in drawn(_file("A.mp3", "audio"))
    text = _file("A.txt", "document", text_preview="Some\nwords", text_len=9000)
    assert "<pre>Some\nwords\n…</pre>" in drawn(text) and "Text in it" not in drawn(text)            # once is enough
    assert "Text in it" in drawn({**BILL, "text_preview": "Some"}) and '<span class="badge-ext">zip</span>' in drawn({**ZIP, "text_preview": "a.txt"})


def test_a_photos_other_files_are_the_same_here_as_in_the_viewer():
    it = _file("A.jpg", "image", parts=[{"kind": k, "id": 20 + n, "name": f'{k} & "b"', "size": 1000 if n else None} for n, k in enumerate(("motion", "raw", "edit", "edit_motion"))])
    html, text = drawn(it), drawn(it, what="parts")
    assert re.findall(r">([^<]+)</a>", text) == ["Original", "Edit", "RAW", "Motion", "Edit's motion"]
    assert f"<div>Photo's files</div><div>{text}</div>".replace("&quot;", '"') in html.replace("&quot;", '"')
    assert "Photo's files" not in drawn(_file("A.jpg", "image"))


def test_earlier_versions_are_offered_when_there_are_some():
    assert '<h3>Earlier versions <span class="muted small">2</span></h3>' in drawn({**BILL, "versions": 3}) and "Show them" in drawn({**BILL, "versions": 2})
    assert "Earlier versions" not in drawn(BILL)


# ---------------------------------------------------------------- what's in an archive
INSIDE = {"format": "zip", "files": [{"path": "Letters/a.txt", "size": 1024, "modified": None, "locked": False}, {"path": "b.pdf", "size": None, "modified": None, "locked": True}], "count": 2000, "size": 2048, "locked": True,
          "needs_password": False, "cut": True}


def test_what_is_in_an_archive():
    html = drawn(ZIP)
    assert ">Look inside</button>" in html and "> Unpack</button>" in html and ">Open</a>" not in html and ">Look inside</button>" not in drawn(BILL)
    assert "Look inside" in (looks := drawn(ZIP, "viewer")) and "Unpack" not in looks                      # unpacking adds files to that folder
    html = drawn(ZIP, what="archive", inside={"inside": INSIDE}, ticked=[1])
    assert words(html).strip().startswith("2,000 files · 2.0 KB · needs a password The first 2 are shown Letters/ a.txt 1.0 KB b.pdf Unpack 1 file Goes into Documents/Home. The archive stays as it is.")
    assert 'aria-label="b.pdf, needs a password"' in html and html.count("checked") == 1 and "arcfilter" not in html
    assert "arcfilter" in drawn(ZIP, what="archive", inside={"inside": {**INSIDE, "files": INSIDE["files"][:1] * 13}})
    html = drawn(ZIP, "viewer", what="archive", inside={"inside": INSIDE})
    assert "checkbox" not in html and "Unpack" not in html and "a.txt" in html
    # what an unpacking comes to is read out from a line that's there before
    assert '<div class="small" id="arcjobtext" aria-live="polite"></div>' in re.sub(r">\s+<", "><", drawn(ZIP, what="archive"))
