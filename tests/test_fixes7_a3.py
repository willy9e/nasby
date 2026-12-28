"""What is read out of files: a file that moves or whose drive goes while it's being read, a date that was found in a
document's words, details emptied by hand, a photo saved over, the day a photo was taken, and shipping labels."""
import json
import os
from types import SimpleNamespace

import pytest

from conftest import client, reset_db  # noqa: F401
from test_fixes_y12 import CARD, PICTURE, _file, _full, _known, _rows, _saved_over, _scan, _write, cl  # noqa: F401


# ---------------------------------------------------------------- a file that moves, or whose drive goes, while it's read
def test_a_file_moved_while_its_being_read_keeps_what_is_known_of_it(cl, monkeypatch):
    """The reader took a file up under one name and didn't find it there: it had been moved meanwhile. Its row, with its
    tags, went with it and is read where it is now."""
    from onenas import db, extract, organize
    i = _file("Docs/new.txt", b"a letter", tags=["keep"], status="new")
    real = extract._work

    def work(row):
        with db.connect() as c:
            organize.move(c, "Docs/new.txt", "Papers/new.txt", item_id=i)
        return real(row)
    with db.connect() as c:
        with monkeypatch.context() as m:
            m.setattr(extract, "_work", work)
            assert extract.process_batch(c) == 1
        assert _known() == {"Papers/new.txt": (i, ["keep"])}
        monkeypatch.setattr(extract, "tika", lambda path, ocr=True: (open(path).read(), {}, None))
        assert extract.process_batch(c) == 1
    assert _rows("SELECT path, status, tags, text_content FROM items") == [
        {"path": "Papers/new.txt", "status": "extracted", "tags": ["keep"], "text_content": "a letter"}]


@pytest.mark.parametrize("noticed", ["by a scan", "by nobody yet"])
def test_a_file_waiting_on_a_drive_thats_pulled_out_keeps_what_is_known_of_it(cl, tmp_path, monkeypatch, noticed):
    """A file that waits to be read isn't deleted when its drive isn't there: a scan keeps what's on such a drive, and so
    does the reader, also when it's the first to find out."""
    from onenas import db, extract, scanner, storage
    monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Usb", "path": "/mnt/Usb"}])
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    monkeypatch.setattr(extract, "tika", lambda path, ocr=True: (open(path).read(), {}, None))
    i = _file("Usb/Docs/new.txt", b"a letter", tags=["keep"], status="new")
    here = _file("Docs/here.txt", b"another", status="new")
    _scan()
    aside = tmp_path.parent / (tmp_path.name + "-aside")
    os.rename(_full("Usb"), aside)
    try:
        monkeypatch.setattr(storage, "offline", lambda conn: ["Usb"])
        if noticed == "by a scan":
            _scan()
        with db.connect() as c:
            while extract.process_batch(c):
                pass
        assert _known() == {"Usb/Docs/new.txt": (i, ["keep"]), "Docs/here.txt": (here, [])}
        assert _rows("SELECT status FROM items WHERE id = %s", i) == [{"status": "new"}]
    finally:
        os.rename(aside, _full("Usb"))
    monkeypatch.setattr(storage, "offline", lambda conn: [])
    _scan()
    with db.connect() as c:
        assert scanner.reachable_sql(c) == ""
        while extract.process_batch(c):
            pass
    assert _rows("SELECT status, tags, text_content FROM items WHERE id = %s", i) == [{"status": "extracted", "tags": ["keep"], "text_content": "a letter"}]


def test_a_file_thats_really_gone_before_its_read_leaves_the_index_as_ever(cl, monkeypatch):
    from onenas import db, extract
    _file("Docs/new.txt", b"a letter", status="new")
    os.remove(_full("Docs/new.txt"))                # the test's own file
    with db.connect() as c:
        assert extract.process_batch(c) == 1
    assert _known() == {}


# ---------------------------------------------------------------- a date found in a document's words
def _ai(monkeypatch, **said):
    """An AI that says this of every file it's given, and no more than this. What it was asked about is in `asked`."""
    from onenas import reading
    base = {"summary": "A card.", "title": "Garden club card", "doc_type": None, "correspondent": None, "amount": None, "doc_date": None, "expires": None,
            "category": None, "tags": [], "suggested_folder": "", "suggested_name": "", "confidence": 0.0, "reason": ""}
    asked: list[str] = []

    def classify(item, folders):
        asked.append(item["name"])
        return {**base, **said}
    a = SimpleNamespace(vision_read=lambda path, ext: None, classify=classify, can_embed=lambda: False)
    monkeypatch.setattr(reading, "ai", lambda: a)
    return asked


def _no_ai(monkeypatch):
    """A NAS without an AI: the rules read everything."""
    from onenas import config, reading
    monkeypatch.setattr(config, "OLLAMA_URL", "")
    monkeypatch.setattr(reading, "ai", lambda: None)


def _own_words(monkeypatch):
    """The reader finds in each file the words that are in it."""
    from onenas import extract
    monkeypatch.setattr(extract, "tika", lambda path, ocr=True: (open(path, encoding="utf-8").read(), {}, None))


def _card(rel="Docs/card.pdf", words=CARD):
    _write(rel, words.encode())
    _scan()
    return _known()[rel][0]


def _read_all(dates=True):
    """Everything is read that waits for it, and then the look for dates in the words comes by, as it does every half minute."""
    from onenas import db, expiry, extract, reading
    with db.connect() as c:
        while extract.process_batch(c) or reading.process_batch(c, []):
            pass
        if dates:
            expiry.backfill(c)


def _ends(i):
    d = _rows("SELECT expires FROM items WHERE id = %s", i)[0]["expires"]
    return str(d) if d else None


def _coming_up(cl):
    return [d["name"] for d in cl.get("/api/deadlines", params={"days": 3650}).json()]


@pytest.mark.parametrize("reader", ["rules", "AI"])
@pytest.mark.parametrize("first", ["the look for dates", "the reading"])
def test_a_date_found_in_a_documents_words_stays_when_the_document_is_read(cl, monkeypatch, reader, first):
    """The look for dates has a thread of its own and often comes by before a new file is read. The reading then named
    no date, took away the one that was found, and nothing looked for it again: no reminder came."""
    from onenas import db, expiry, extract, reading
    _own_words(monkeypatch)
    _ai(monkeypatch) if reader == "AI" else _no_ai(monkeypatch)
    i = _card()
    with db.connect() as c:
        while extract.process_batch(c):
            pass
        steps = [lambda: expiry.backfill(c), lambda: reading.process_batch(c, [])]
        for step in steps if first == "the look for dates" else steps[::-1]:
            step()
        expiry.backfill(c)                      # half a minute later
    assert _rows("SELECT status, read_by FROM items WHERE id = %s", i) == [{"status": "done", "read_by": "ai" if reader == "AI" else "rules"}]
    assert _ends(i) == "2029-03-14" and _coming_up(cl) == ["card.pdf"]


@pytest.mark.parametrize("why", ["an AI was added", "Read documents again"])
def test_dates_found_in_the_words_stay_when_all_documents_are_read_again(cl, monkeypatch, why):
    """Then every document lost its date at once."""
    _own_words(monkeypatch)
    _no_ai(monkeypatch)
    ids = [_card(f"Docs/card {n}.pdf") for n in range(3)]
    _read_all()
    assert [_ends(i) for i in ids] == ["2029-03-14"] * 3
    if why == "an AI was added":
        asked = _ai(monkeypatch)
    else:
        assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 3}
        asked = []
    _read_all()
    assert why != "an AI was added" or sorted(asked) == ["card 0.pdf", "card 1.pdf", "card 2.pdf"]
    assert [_ends(i) for i in ids] == ["2029-03-14"] * 3 and len(_coming_up(cl)) == 3


def test_a_date_the_reading_names_counts_before_one_in_the_words(cl, monkeypatch):
    """What the AI says a document's date is stays what goes: the look for dates is for what it left without one."""
    _own_words(monkeypatch)
    _ai(monkeypatch, expires="2031-01-31")
    i = _card()
    _read_all()
    _read_all()
    assert _ends(i) == "2031-01-31"


def test_a_file_whose_words_changed_doesnt_keep_the_old_date(cl, monkeypatch):
    _own_words(monkeypatch)
    _ai(monkeypatch)
    i = _card()
    _read_all()
    assert _ends(i) == "2029-03-14"
    _saved_over("Docs/card.pdf", b"Member of the garden club in town, with the whole family. Paid for good, no end.")
    _scan()
    _read_all()
    assert _ends(i) is None and _coming_up(cl) == []
    _saved_over("Docs/card.pdf", CARD.replace("2029", "2030").encode())
    os.utime(_full("Docs/card.pdf"), (os.path.getmtime(_full("Docs/card.pdf")) + 5,) * 2)
    _scan()
    _read_all()
    assert _ends(i) == "2030-03-14"


def test_documents_that_lost_their_date_before_this_version_are_looked_at_once_more(cl, monkeypatch):
    """Their date had been found and taken away again by the reading. Not one in a file whose details were changed by
    hand: there it may have been taken away on purpose."""
    from onenas import db, expiry
    lost = _file("Docs/card.pdf", read_by="ai", expiry_checked=True, text_content=CARD)
    by_hand = _file("Docs/taken away by hand.pdf", read_by="ai", expiry_checked=True, text_content=CARD, locked=True)
    none = _file("Docs/letter.pdf", read_by="ai", expiry_checked=True, text_content="The party is on Saturday")
    with db.connect() as c:
        assert expiry.backfill(c) == 1
        assert [_ends(i) for i in (lost, by_hand, none)] == ["2029-03-14", None, None]
        c.execute("UPDATE items SET expires = NULL")
        assert expiry.backfill(c) == 0          # only once


def test_that_look_goes_a_few_documents_at_a_time_and_writes_only_those_that_get_a_date(cl):
    """Marking every document to be looked at again, in one statement, kept the database at it for minutes on a NAS with
    many of them, and whatever else changes a file waited that long. Their words are read where they are, a few hundred a
    turn, and only a document that gets its date back is written."""
    from onenas import db, expiry
    cards = [_file(f"Docs/card {n}.pdf", read_by="ai", expiry_checked=True, text_content=CARD) for n in range(3)]
    letters = [_file(f"Docs/letter {n}.pdf", read_by="ai", expiry_checked=True, text_content="The party is on Saturday") for n in range(4)]

    def written():
        """Each row as the database has it written: another one after any change to it."""
        return {r["id"]: r["v"] for r in _rows("SELECT id, xmin::text AS v FROM items")}
    before = written()
    with db.connect() as c:
        assert [expiry.backfill(c, 2) for _ in range(5)] == [0, 0, 2, 1, 0]         # the newest first, and on from where it stopped
        assert db.get_state(c, "expiry_after_reading") == "1"
    assert [_ends(i) for i in cards + letters] == ["2029-03-14"] * 3 + [None] * 4
    assert {i: written()[i] for i in letters} == {i: before[i] for i in letters}
    assert _rows("SELECT count(*) AS n FROM items WHERE expiry_checked") == [{"n": 7}]


# ---------------------------------------------------------------- details set or emptied by hand
def test_a_date_of_the_ais_that_was_taken_away_by_hand_stays_away(cl, monkeypatch):
    """The words that say it are still in the file, and half a minute later the date was back, with its reminders."""
    _own_words(monkeypatch)
    _ai(monkeypatch, expires="2029-03-14")
    i = _card()
    _read_all()
    assert _ends(i) == "2029-03-14" and _coming_up(cl) == ["card.pdf"]
    assert cl.patch(f"/api/items/{i}", json={"expires": None}).json()["expires"] is None
    _read_all()
    assert _ends(i) is None and _coming_up(cl) == []


def test_a_date_changed_by_hand_and_then_taken_away_stays_away_too(cl, monkeypatch):
    _own_words(monkeypatch)
    _no_ai(monkeypatch)
    i = _card()
    _read_all()
    assert cl.patch(f"/api/items/{i}", json={"expires": "2030-06-30"}).json()["expires"] == "2030-06-30"
    _read_all()
    assert _ends(i) == "2030-06-30"
    assert cl.patch(f"/api/items/{i}", json={"expires": ""}).json()["expires"] is None
    _read_all()
    assert _ends(i) is None


@pytest.mark.parametrize("edit", [{"tags": ["club"]}, {"title": "Our card"}, {"category": "Personal"}])
def test_a_file_edited_by_hand_whose_date_nobody_touched_still_gets_one(cl, monkeypatch, edit):
    from onenas import db, extract
    _own_words(monkeypatch)
    _no_ai(monkeypatch)
    i = _card()
    with db.connect() as c:
        while extract.process_batch(c):
            pass
    assert cl.patch(f"/api/items/{i}", json=edit).status_code == 200
    _read_all()
    assert _ends(i) == "2029-03-14" and _rows("SELECT locked FROM items WHERE id = %s", i) == [{"locked": True}]


SAID = {"expires": "2029-03-14", "correspondent": "Garden Club", "amount": 12.5, "doc_type": "other"}


def _details(i):
    r = _rows("SELECT title, summary, doc_type, correspondent, amount, doc_date, expires FROM items WHERE id = %s", i)[0]
    return {k: (float(v) if k == "amount" else str(v)) if v is not None else None for k, v in r.items()}


@pytest.mark.parametrize("why", ["the file changed", "an AI was added"])
def test_a_detail_emptied_by_hand_stays_empty_when_the_file_is_read_again(cl, monkeypatch, why):
    """Of a file edited by hand, the reading fills what's blank: also what somebody had emptied on purpose. What nobody
    touched is still filled."""
    _own_words(monkeypatch)
    if why == "the file changed":
        _ai(monkeypatch, **SAID)
    else:
        _no_ai(monkeypatch)
    i = _card()
    _read_all()
    assert _ends(i) == "2029-03-14"
    assert cl.patch(f"/api/items/{i}", json={"expires": None, "correspondent": "", "amount": None}).status_code == 200
    assert _details(i) | {"title": 0, "summary": 0, "doc_type": 0} == {"title": 0, "summary": 0, "doc_type": 0, "correspondent": None, "amount": None,
                                                                      "doc_date": None, "expires": None}
    if why == "the file changed":
        _saved_over("Docs/card.pdf", (CARD + " (paid)").encode())
        _scan()
    _ai(monkeypatch, **SAID, doc_date="2026-03-14")
    _read_all()
    now = _details(i)
    assert _rows("SELECT status, read_by FROM items WHERE id = %s", i) == [{"status": "done", "read_by": "ai"}]
    assert (now["expires"], now["correspondent"], now["amount"]) == (None, None, None)
    assert (now["doc_date"], now["doc_type"]) == ("2026-03-14", "other")        # nobody touched these


def test_what_was_typed_by_hand_stays_when_the_file_is_read_again(cl, monkeypatch):
    """A summary, too: it was the one thing the reading wrote over in a file edited by hand."""
    _own_words(monkeypatch)
    _ai(monkeypatch, **SAID)
    i = _card()
    _read_all()
    mine = {"title": "Our card", "summary": "The family's membership.", "correspondent": "The club in town", "amount": 20.0, "expires": "2030-06-30"}
    for k, v in mine.items():           # one at a time, as the web app sends them
        assert cl.patch(f"/api/items/{i}", json={k: v}).status_code == 200
    _saved_over("Docs/card.pdf", (CARD + " (paid)").encode())
    _scan()
    _read_all()
    assert _details(i) == mine | {"doc_type": "other", "doc_date": None}
    assert _rows("SELECT status, text_content FROM items WHERE id = %s", i) == [{"status": "done", "text_content": CARD + " (paid)"}]


def test_whats_set_by_hand_is_remembered_through_the_trash(cl, monkeypatch):
    _own_words(monkeypatch)
    _ai(monkeypatch, **SAID)
    i = _card()
    _read_all()
    assert cl.patch(f"/api/items/{i}", json={"correspondent": None}).status_code == 200
    assert cl.post("/api/fs/trash", json={"item_ids": [i], "folders": []}).json() == {"trashed": 1, "errors": []} and _known() == {}
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Docs/card.pdf"]}).json()["paths"] == ["Docs/card.pdf"]
    assert _rows("SELECT id, by_hand FROM items") == [{"id": i, "by_hand": ["correspondent"]}]
    assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 1}
    _read_all()
    assert _details(i)["correspondent"] is None


def _category(i):
    return _rows("SELECT category FROM items WHERE id = %s", i)[0]["category"]


@pytest.mark.parametrize("taken_away", ["for one file", "for many at once"])
def test_a_category_taken_away_by_hand_stays_away_when_the_file_is_read_again(cl, monkeypatch, taken_away):
    """(none) in a file's list of categories, or the category taken off many files at once: the next reading put the
    AI's back, as it did with the other details."""
    _own_words(monkeypatch)
    _ai(monkeypatch, **SAID, category="Finance")
    i = _card()
    _read_all()
    assert _category(i) == "Finance"
    if taken_away == "for one file":
        assert cl.patch(f"/api/items/{i}", json={"category": ""}).json()["category"] is None
    else:
        assert cl.post("/api/items/bulk", json={"ids": [i], "category": ""}).json() == {"updated": 1}
    assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 1}
    _read_all()
    assert _rows("SELECT status, category FROM items WHERE id = %s", i) == [{"status": "done", "category": None}]
    assert cl.patch(f"/api/items/{i}", json={"category": "Personal"}).json()["category"] == "Personal"      # and one given by hand stays, as ever
    assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 1}
    _read_all()
    assert _category(i) == "Personal"


@pytest.mark.parametrize("edit", [{"tags": ["club"]}, {"title": "Our card"}])
def test_a_file_edited_by_hand_whose_category_nobody_touched_still_gets_one(cl, monkeypatch, edit):
    _own_words(monkeypatch)
    _ai(monkeypatch, **SAID)
    i = _card()
    _read_all()
    assert _category(i) is None
    assert cl.patch(f"/api/items/{i}", json=edit).status_code == 200
    _ai(monkeypatch, **SAID, category="Finance")
    assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 1}
    _read_all()
    assert _category(i) == "Finance"


@pytest.mark.parametrize("at_once", [1, 2])
def test_what_is_changed_by_hand_while_the_ai_is_at_the_file_stays(cl, monkeypatch, at_once):
    """The AI takes its time over a file, and several are taken up together. What somebody typed in the meantime was
    written over with the AI's answer, by what the reading knew of the file when it took it up: a date taken away was
    back, a title and tags typed were gone."""
    from onenas import config, reading
    monkeypatch.setattr(config, "AI_PARALLEL", at_once)
    _own_words(monkeypatch)
    _ai(monkeypatch, **SAID, tags=["card"], category="Finance")
    i, other = _card(), _card("Docs/another card.pdf")
    _read_all()
    assert (_ends(i), _tags(i), _category(i)) == ("2029-03-14", ["card"], "Finance")
    answer = reading.ai().classify

    def slow(item, folders):
        if item["id"] == i:                 # while the AI is at it, somebody changes its details
            for change in ({"expires": None}, {"title": "Our card"}, {"tags": ["ours"]}, {"category": ""}):
                assert cl.patch(f"/api/items/{i}", json=change).status_code == 200
        return answer(item, folders)
    monkeypatch.setattr(reading.ai(), "classify", slow)
    assert cl.post("/api/reprocess", json={"scope": "documents"}).json() == {"queued": 2}
    _read_all()
    assert _rows("SELECT status, read_by FROM items WHERE id = ANY(%s)", [i, other]) == [{"status": "done", "read_by": "ai"}] * 2
    now = _details(i)
    assert (now["expires"], now["title"], _tags(i), _category(i)) == (None, "Our card", ["ours"], None)
    assert (now["correspondent"], now["amount"]) == ("Garden Club", 12.5)          # nobody touched these
    assert (_ends(other), _tags(other), _category(other)) == ("2029-03-14", ["card"], "Finance")


# ---------------------------------------------------------------- another picture saved over a photo
@pytest.fixture()
def seeing(cl, monkeypatch):
    """Search by what's in a photo is on, and so are its tags, with a model that sees in each picture what this says of its
    name. For the photos' numbers to be made and their tags given: look()."""
    from onenas import config, db, photo_tags, pictures
    shows: dict[str, str] = {}
    things = list(photo_tags.THINGS)

    def numbers(thing, much=1.0):
        return [much * (t == thing) for t in things] + [0.0] * (512 - len(things))
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(config, "PHOTO_TAGS", True)
    for name, does in (("ready", lambda: True), ("chip_setup", lambda conn: None), ("_picture", lambda row: row["path"]),
                       ("text_vector", lambda words: numbers(things[list(photo_tags.THINGS.values()).index(words)])),
                       ("image_vectors", lambda ims: [numbers(shows[os.path.basename(path)], 0.4) for path in ims])):
        monkeypatch.setattr(pictures, name, does)
    photo_tags._things.cache_clear()

    def look():
        with db.connect() as c:
            return pictures.next_batch(c), photo_tags.next_batch(c)
    yield shows, look
    photo_tags._things.cache_clear()


def _tags(i):
    return _rows("SELECT tags FROM items WHERE id = %s", i)[0]["tags"]


def _another(rel, body=PICTURE + b" of something else"):
    """Another picture is saved under a photo's name, and the next scan has seen it."""
    _saved_over(rel, body)
    _scan()
    _rows("UPDATE items SET status = 'done' WHERE path = %s RETURNING id", rel)


def test_a_photo_saved_over_with_another_picture_gets_that_ones_tags(seeing):
    """It kept the tags of the picture before (a beach was still tagged "dog") and never got any of its own."""
    shows, look = seeing
    shows.update({"pic.jpg": "dog", "same.jpg": "cat"})
    i, same = _file("Photos/pic.jpg", PICTURE), _file("Photos/same.jpg", PICTURE)
    assert look() == (2, 2) and (_tags(i), _tags(same)) == (["dog"], ["cat"])
    shows["pic.jpg"] = "beach"
    _another("Photos/pic.jpg")
    assert look() == (1, 1)                     # the one that changed, and no other
    assert (_tags(i), _tags(same)) == (["beach"], ["cat"])
    assert look() == (0, 0)


def test_only_the_tags_the_picture_before_was_given_here_go(seeing):
    """What the photo has from elsewhere stays: its own keywords, what the rules or the AI called it."""
    shows, look = seeing
    shows["pic.jpg"] = "dog"
    i = _file("Photos/pic.jpg", PICTURE, tags=["holiday 2024", "cat"])
    assert look() == (1, 1) and _tags(i) == ["holiday 2024", "cat", "dog"]
    shows["pic.jpg"] = "beach"
    _another("Photos/pic.jpg")
    assert look() == (1, 1) and _tags(i) == ["holiday 2024", "cat", "beach"]


@pytest.mark.parametrize("tagging", ["on", "turned off since"])
def test_a_photo_that_shows_the_same_as_before_keeps_its_tags_as_they_are(seeing, monkeypatch, tagging):
    """A rating written into the file, or a copy that gave it another date: the picture is the same."""
    from onenas import config
    shows, look = seeing
    shows["pic.jpg"] = "dog"
    i = _file("Photos/pic.jpg", PICTURE)
    assert look() == (1, 1)
    _rows("UPDATE items SET tags = tags || '{rex}' WHERE id = %s RETURNING id", i)
    monkeypatch.setattr(config, "PHOTO_TAGS", tagging == "on")
    _another("Photos/pic.jpg", PICTURE + b" with a rating")
    assert look() == (1, tagging == "on") and _tags(i) == ["dog", "rex"]


def test_the_tags_of_the_picture_before_go_while_tags_for_photos_are_off_too(seeing, monkeypatch):
    """They're wrong all the same. No new ones come."""
    from onenas import config
    shows, look = seeing
    shows["pic.jpg"] = "dog"
    i = _file("Photos/pic.jpg", PICTURE, tags=["rex"])
    assert look() == (1, 1) and _tags(i) == ["rex", "dog"]
    monkeypatch.setattr(config, "PHOTO_TAGS", False)
    shows["pic.jpg"] = "beach"
    _another("Photos/pic.jpg")
    assert look() == (1, 0) and _tags(i) == ["rex"]


def test_a_photo_tagged_by_hand_keeps_its_tags_when_another_picture_is_saved_over_it(seeing, cl):
    shows, look = seeing
    shows["pic.jpg"] = "dog"
    i = _file("Photos/pic.jpg", PICTURE)
    assert look() == (1, 1) and _tags(i) == ["dog"]
    assert cl.patch(f"/api/items/{i}", json={"tags": ["dog", "rex"]}).status_code == 200
    shows["pic.jpg"] = "beach"
    _another("Photos/pic.jpg")
    assert look() == (1, 1) and _tags(i) == ["dog", "rex"]


def test_a_photo_that_cant_be_opened_any_more_loses_the_tags_of_the_picture_before(seeing, monkeypatch):
    from onenas import pictures
    shows, look = seeing
    shows["pic.jpg"] = "dog"
    i = _file("Photos/pic.jpg", PICTURE, tags=["holiday 2024"])
    assert look() == (1, 1) and _tags(i) == ["holiday 2024", "dog"]
    monkeypatch.setattr(pictures, "_picture", lambda row: None)
    _another("Photos/pic.jpg", b"not a picture any more")
    assert look() == (1, 0) and _tags(i) == ["holiday 2024"]


def test_photos_saved_over_before_this_version_get_tags_of_their_own_once(seeing):
    """Their numbers are the new picture's already, and they were never looked at for tags again. Which of their tags were
    the old picture's, nobody can tell any more: those stay."""
    from onenas import db, pictures
    shows, look = seeing
    shows.update({"over.jpg": "dog", "same.jpg": "cat"})
    over, same = _file("Photos/over.jpg", PICTURE), _file("Photos/same.jpg", PICTURE)
    assert look() == (2, 2)
    shows["over.jpg"] = "beach"
    with db.connect() as c:                     # as an older version left one that was saved over
        c.execute("UPDATE image_vectors SET embedding = %s::vector WHERE item_id = %s", (str(pictures.image_vectors(["over.jpg"])[0]), over))
        c.execute("UPDATE items SET changed_at = now() WHERE id = %s", (over,))
        c.execute("DELETE FROM state WHERE key = 'photo_tags_follow_edits'")
    assert look() == (0, 1) and (_tags(over), _tags(same)) == (["dog", "beach"], ["cat"])
    assert look() == (0, 0)


# ---------------------------------------------------------------- a drive that's pulled out between two scans
class _Usb:
    """An added drive with files on it, that can be pulled out and put back in."""

    def __init__(self, monkeypatch):
        from onenas import storage
        self.away: list[str] = []
        monkeypatch.setattr(storage, "configured", lambda conn: [{"name": "Usb", "path": "/mnt/Usb"}])
        monkeypatch.setattr(storage, "offline", lambda conn: list(self.away))

    def out(self):
        os.rename(_full("Usb"), _full("").rstrip("/") + "-unplugged")
        os.makedirs(_full("Usb"))                       # what's left is the empty folder it was mounted at
        self.away.append("Usb")

    def back(self):
        os.rmdir(_full("Usb"))
        os.rename(_full("").rstrip("/") + "-unplugged", _full("Usb"))
        self.away.clear()


@pytest.mark.parametrize("noticed", ["by a scan", "by nobody yet"])
def test_photos_on_a_drive_thats_pulled_out_are_looked_at_when_its_back(cl, monkeypatch, noticed):
    """The jobs couldn't open them and wrote them down as looked at: nobody in them, no words, nothing to spare anyone, like
    no other photo. None is looked at twice, so that stayed."""
    from onenas import config, db, faces, photo_text, reading, sensitive, similar
    from test_fixes_y12 import EXPLICIT
    from test_round18 import _vec
    usb = _Usb(monkeypatch)
    monkeypatch.setattr(config, "SENSITIVE_CHECK", True)
    monkeypatch.setattr(config, "PHOTO_TEXT", True)
    monkeypatch.setattr(reading, "ai", lambda: object())
    monkeypatch.setattr(sensitive, "immich_batch", lambda conn, limit: 0)
    monkeypatch.setattr(sensitive, "_jpeg", lambda path, ext: open(path, "rb").read())
    monkeypatch.setattr(sensitive, "judge", lambda jpeg: jpeg == EXPLICIT)
    monkeypatch.setattr(photo_text, "read", lambda path: "birthday party")
    monkeypatch.setattr(similar, "fingerprint", lambda path: (12345, 10, 1000) if os.path.isfile(path) else None)
    monkeypatch.setattr(faces, "available", lambda: True)
    monkeypatch.setattr(faces, "_open", lambda p: p if os.path.isfile(p) else None)
    monkeypatch.setattr(faces, "detect", lambda img: [{"box": [0.2, 0.2, 0.3, 0.3], "score": 0.95, "vec": _vec(1)}])
    i = _file("Usb/party.jpg", EXPLICIT)
    _scan()

    def jobs():
        with db.connect() as c:
            for _ in range(3):
                faces.next_batch(c), photo_text.next_batch(c), sensitive.next_batch(c), similar.compute_batch(c)
            r = c.execute("""SELECT sensitive, phash, text_content, (SELECT count(*) FROM faces f WHERE f.item_id = items.id) AS faces
                             FROM items WHERE id = %s""", (i,)).fetchone()
        return dict(r)
    usb.out()
    if noticed == "by a scan":
        _scan()
    assert jobs() == {"sensitive": None, "phash": None, "text_content": None, "faces": 0}
    usb.back()
    _scan()
    assert jobs() == {"sensitive": True, "phash": 12345, "text_content": "birthday party", "faces": 1}


@pytest.mark.parametrize("noticed", ["by a scan", "by nobody yet"])
def test_papers_that_wait_for_the_ai_on_a_drive_thats_pulled_out_go_on_waiting(cl, monkeypatch, noticed):
    """A scan of a paper waits for the AI's eyes. With its drive away it ended as an error, three tries later for good, and
    needed "Retry errors"."""
    from onenas import db, extract, reading
    usb = _Usb(monkeypatch)
    ids = [_file(f"Usb/scan{n}.pdf", b"%PDF-1.4 a scan", status="extracted") for n in range(3)]
    _scan()
    _rows("UPDATE items SET status = 'extracted' WHERE id = ANY(%s) RETURNING id", ids)
    seen: list[str] = []

    def eyes(path, ext):
        seen.append(os.path.basename(path))
        return open(path, "rb").read().decode() + ", read by the AI's eyes, all " + "of it " * 20
    a = SimpleNamespace(vision_read=eyes, classify=lambda item, folders: {"summary": "A scan.", "category": None, "tags": [], "confidence": 0,
                                                                          "suggested_folder": "", "suggested_name": ""}, can_embed=lambda: False)
    monkeypatch.setattr(reading, "ai", lambda: a)
    usb.out()
    if noticed == "by a scan":
        _scan()
    with db.connect() as c:
        for _ in range(4):
            reading.process_batch(c, [], 10)
            c.execute("UPDATE items SET updated_at = now() - interval '30 days'")       # the next try of what failed is due
            extract.retry_failed(c)
        assert _rows("SELECT status, error, tries FROM items WHERE id = ANY(%s)", ids) == [{"status": "extracted", "error": None, "tries": 0}] * 3
        usb.back()
        _scan()
        while reading.process_batch(c, [], 10):
            pass
    assert sorted(set(seen[-3:])) == ["scan0.pdf", "scan1.pdf", "scan2.pdf"]
    assert {r["status"] for r in _rows("SELECT status FROM items WHERE id = ANY(%s)", ids)} == {"done"}


def test_tasks_doesnt_count_what_no_job_can_reach(cl, monkeypatch):
    """With a drive away, Tasks went on saying that its files were waiting, for as long as it was away. So did People, Photos
    and Similar photos about the photos on it."""
    from onenas import config, db, faces, pictures, similar, tasks
    usb = _Usb(monkeypatch)
    jobs = ("read", "ai", "faces", "similar", "photo_text", "sensitive", "transcribe", "pictures", "library")
    monkeypatch.setattr(tasks, "_counted", lambda: {k: True for k in ("faces", "photo_text", "sensitive", "transcribe", "verify", "library", "pictures", "meaning")})
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(faces, "available", lambda: True)
    for n in range(5):
        _file(f"Usb/p{n}.jpg", PICTURE, status="new" if n == 0 else "done")
    _file("Usb/memo.m4a", b"x")
    _file("Usb/A tale.m4b", b"x", transcript_state="done")
    _file("Usb/scan.pdf", b"x", status="extracted")
    here = _file("Photos/here.jpg", PICTURE)
    _scan()
    _rows("UPDATE items SET status = 'done' WHERE id = %s RETURNING id", here)

    def waits():
        with db.connect() as c:
            left = tasks._waiting(c)
        pages = cl.get("/api/people").json()["left"], cl.get("/api/pictures").json()["left"], cl.get("/api/similar").json()["still_checking"]
        return {k: left[k] for k in jobs}, pages
    assert waits() == ({"read": 1, "ai": 1, "faces": 6, "similar": 6, "photo_text": 5, "sensitive": 5, "transcribe": 1, "pictures": 6, "library": 1}, (6, 6, 6))
    usb.out()
    _scan()
    assert waits() == ({"read": 0, "ai": 0, "faces": 1, "similar": 1, "photo_text": 1, "sensitive": 1, "transcribe": 0, "pictures": 1, "library": 0}, (1, 1, 1))
    monkeypatch.setattr(similar, "fingerprint", lambda path: (12345, 10, 1000))
    with db.connect() as c:
        assert similar.compute_batch(c) == 1            # the one that's here, as Tasks said
    usb.back()
    _scan()
    assert waits() == ({"read": 1, "ai": 1, "faces": 6, "similar": 5, "photo_text": 5, "sensitive": 5, "transcribe": 1, "pictures": 6, "library": 1}, (6, 6, 5))


# ---------------------------------------------------------------- the day a photo was taken
COPIED = "2026-12-01T09:00:00+00:00"            # the date of every file here, unless it says another: the day it was copied to the NAS
NEVER = ["0000-00-00T00:00:00", "2024-02-30T10:00:00", "2023-02-29T10:00:00", "2024-04-31T10:00:00", "2024-13-01T10:00:00",
         "2024-05-01T24:30:00", "0002-11-30T00:00:00"]


def _shot(rel, taken=None, copied=COPIED, own=None, length=None, **cols):
    """A photo or a video as the index has it once it's read, with the moment its camera wrote down. RAW pictures and videos
    have that under Nasby's own name for it (raw.py, formats.read_video); the usual pictures, JPEG and HEIC, under the
    document reader's. `own`: say which."""
    if own is None:
        own = rel.lower().endswith((".arw", ".mov", ".avi"))
    meta = {"DateTimeOriginal" if own else "exif:DateTimeOriginal": taken, "Length": length}
    return _file(rel, PICTURE, mtime=copied, meta=json.dumps({k: v for k, v in meta.items() if v}), **cols)


def _the_day(of=COPIED):
    """A file's date as Photos says it."""
    return _rows("SELECT %s::timestamptz::timestamp AS t", of)[0]["t"].isoformat()


def _timeline(cl):
    """The NAS's own Photos from the top: each one's name and the moment it stands at."""
    out, page = [], 1
    while page:
        r = cl.get("/api/photos/nas", params={"page": page}).json()
        out += [(i["name"], i["taken"][:19]) for i in r["items"]]
        page = r["next"]
    return out


def test_the_usual_photos_stand_on_the_day_they_were_taken(cl):
    """A JPEG or a HEIC has its day under the document reader's name for it, and Photos asked only for Nasby's own name,
    which RAW pictures and videos have. Copied from a stick, every usual photo stood on the day of the copy."""
    _shot("Photos/raw.arw", "2023-03-03T08:00:00")
    _shot("Photos/usual.jpg", "2024-05-01T10:20:00")
    _shot("Photos/phone.heic", "2025-08-09T18:30:00")
    _shot("Photos/clip.mov", "2022-01-02T03:04:05")
    _shot("Photos/old camera.avi", "2003-03-10 15:04:43")         # with a space, as a video that names no zone can say it (formats._clock)
    _shot("Photos/saved from the web.png")
    assert _timeline(cl) == [("saved from the web.png", _the_day()), ("phone.heic", "2025-08-09T18:30:00"), ("usual.jpg", "2024-05-01T10:20:00"),
                             ("raw.arw", "2023-03-03T08:00:00"), ("clip.mov", "2022-01-02T03:04:05"), ("old camera.avi", "2003-03-10T15:04:43")]


def test_a_day_that_never_was_goes_by_the_files_date_and_takes_no_page_down(cl):
    """A camera whose clock was never set writes zeros for its day, and a day can be one the calendar hasn't got. Asked to
    make a time of that, the database gave the whole page up: Photos, and Similar photos. Such a photo goes by the date of
    its file, like one that says nothing."""
    for n, said in enumerate(NEVER):
        for own in (True, False):
            _shot(f"Photos/never {n} {'own' if own else 'reader'}.jpg", said, own=own, phash=1000 + 2 * n + own, sharp=1.0, px=1000, hash=f"n{n}{own}")
    _shot("Photos/real.jpg", "2024-02-29T23:59:59", phash=999, sharp=1.0, px=1000, hash="real")
    days = dict(_timeline(cl))
    assert len(days) == 2 * len(NEVER) + 1 and days.pop("real.jpg") == "2024-02-29T23:59:59"
    assert set(days.values()) == {_the_day()}
    assert cl.get("/api/similar").status_code == 200


def test_similar_photos_are_taken_together_by_the_cameras_clock(cl):
    """Two that look nearly alike are a group when they were taken within ten minutes. For the usual photos that went by
    the files' dates: two shots of one moment, copied on different days, were no group, and two of different years that
    were copied together were one."""
    look = {"sharp": 1.0, "px": 1000}
    one = [_shot("Photos/shot 1.jpg", "2024-05-01T10:20:00", phash=0xFFFF, hash="a", **look),
           _shot("Photos/shot 2.jpg", "2024-05-01T10:20:02", "2026-12-09T09:00:00+00:00", phash=0xFFFE, hash="b", **look)]
    _shot("Photos/last year.jpg", "2023-07-01T12:00:00", phash=0x7FFF000000000000, hash="c", **look)
    _shot("Photos/this year.jpg", "2024-07-01T12:00:00", phash=0x7FFE000000000000, hash="d", **look)
    assert [sorted(p["id"] for p in g["photos"]) for g in cl.get("/api/similar").json()["groups"]] == [one]


def test_a_clip_renamed_doesnt_take_the_name_of_another_moments_photo(cl):
    """Renaming many at once looks at when each was taken, so that a clip doesn't get the name of somebody else's photo and
    play with it from then on. A usual photo's moment wasn't found, as it's under the reader's name: the clip took the name."""
    def rename(i):
        return [os.path.basename(r["to"]) for r in cl.post("/api/rename/preview", json={"ids": [i], "pattern": "Day"}).json()["rows"]]
    _shot("In/Day.HEIC", "2026-07-04T10:00:00")
    anothers, its_own, says_nothing = (_shot(f"In/IMG_{n}.MOV", clock and f"2026-07-04T{clock}", length="0:03")
                                       for n, clock in enumerate(("12:30:15", "09:59:58", None)))
    assert [rename(i) for i in (anothers, its_own, says_nothing)] == [["Day (2).MOV"], ["Day.MOV"], ["Day.MOV"]]


# ---------------------------------------------------------------- shipping labels
SHEET = ('UPS Ground,Tracking number,1Z999AA10123456784\nShip To,Ann Lee,12 Elm Street,"Springfield, IL 62704"\n'
         'Ship From,Bob Ray,9 Oak Road,"Portland, OR 97201"\nWeight,2 lbs\n')


@pytest.mark.parametrize("at_once", [1, 2])
def test_a_sheet_that_reads_like_a_shipping_label_gets_the_ais_answer(cl, monkeypatch, at_once):
    """The AI isn't asked about a shipping label: the rules know those for certain. Two places said what is one, and of a
    spreadsheet they said different things: given to the AI together with another file it got no answer, and ended as
    an error without a kind, a title or a place."""
    from onenas import config, db, reading
    monkeypatch.setattr(config, "AI_PARALLEL", at_once)
    asked = _ai(monkeypatch, summary="A list of orders.", title="Orders")
    ids = [_file("Docs/order 4471.csv", SHEET.encode(), status="extracted", text_content=SHEET),
           _file("Docs/letter.txt", b"x", status="extracted", text_content="A letter about the garden club in town, with much to say about it.")]
    with db.connect() as c:
        reading.process_batch(c, [], 10)
    assert _rows("SELECT name, status, error, title, read_by FROM items WHERE id = ANY(%s) ORDER BY id", ids) == [
        {"name": name, "status": "done", "error": None, "title": "Orders", "read_by": "ai"} for name in ("order 4471.csv", "letter.txt")]
    assert sorted(asked) == ["letter.txt", "order 4471.csv"]
    assert _rows("SELECT coalesce(meta, '{}') ? 'shipping' AS label FROM items WHERE id = %s", ids[0]) == [{"label": False}]       # a sheet is no label
    assert [reading.shipping.is_label({"kind": k, "name": "order 4471.csv", "text_content": SHEET}) for k in ("spreadsheet", "pdf")] == [False, True]


def test_a_file_the_ai_wasnt_asked_about_is_asked_when_its_read(cl, monkeypatch):
    """However the two come to say different things: a file that was left out of the asking as a label, and is none when
    it's read, is asked about then. It ended as an error."""
    from onenas import config, db, reading
    monkeypatch.setattr(config, "AI_PARALLEL", 2)
    monkeypatch.setattr(reading.shipping, "is_label", lambda item: item["name"] == "letter.txt")
    asked = _ai(monkeypatch, summary="A letter.", title="Letter")
    ids = [_file(f"Docs/{name}", b"x", status="extracted", text_content="A letter about the garden club in town, with much to say about it.")
           for name in ("letter.txt", "another.txt")]
    with db.connect() as c:
        reading.process_batch(c, [], 10)
    assert _rows("SELECT status, error, title FROM items WHERE id = ANY(%s)", ids) == [{"status": "done", "error": None, "title": "Letter"}] * 2
    assert sorted(asked) == ["another.txt", "letter.txt"]


def test_sheets_that_ended_as_errors_for_that_are_read_after_the_update(cl, monkeypatch):
    """They had their three tries and failed each time, so they'd wait for "Retry errors" for good. The worker gives them
    back to the reading when it starts, as it does with what the document reader left unread."""
    from onenas import db, extract, reading
    _ai(monkeypatch, summary="A list of orders.", title="Orders")
    sheet = _file("Docs/order 4471.csv", SHEET.encode(), status="error", error="ai: 'result'", tries=3, text_content=SHEET)
    other = _file("Docs/letter.txt", b"x", status="error", error="ai: the model took too long", tries=3, text_content="A letter about the garden club in town.")
    with db.connect() as c:
        assert extract.retry_unread(c) == 1 and extract.retry_unread(c) == 0
        reading.process_batch(c, [], 10)
    assert _rows("SELECT id, status, error, title FROM items ORDER BY id") == [
        {"id": sheet, "status": "done", "error": None, "title": "Orders"}, {"id": other, "status": "error", "error": "ai: the model took too long", "title": None}]


LABEL = ("UPS Ground\nTracking number: 1Z999AA10123456784\nShip To: Ann Lee\n12 Elm Street\nSpringfield, IL 62704\n"
         "Ship From: Bob Ray\n9 Oak Road\nPortland, OR 97201\n2 lbs\n")


def _sideways(monkeypatch):
    """Labels saved sideways: a file has no words until it's turned and read again, and that takes the file."""
    from onenas import photo_text
    monkeypatch.setattr(photo_text, "read_turned", lambda path, ext: [LABEL] if os.path.isfile(path) else [])


@pytest.mark.parametrize("noticed", ["by a scan", "by nobody yet"])
@pytest.mark.parametrize("read_by", ["the rules, without an AI", "the quick loop"])
def test_a_label_on_a_drive_thats_pulled_out_is_looked_at_when_its_back(cl, monkeypatch, read_by, noticed):
    """The drive went after the label's words were taken out and before it was read. Turned, there was no file to read: it
    was written down as no package and as read, and nobody looked again when the drive was back."""
    from onenas import config, db, reading
    usb = _Usb(monkeypatch)
    _sideways(monkeypatch)
    if read_by == "the quick loop":
        _ai(monkeypatch)
        monkeypatch.setattr(config, "VISION_MODE", "off")
    else:
        _no_ai(monkeypatch)
    i = _file("Usb/label 4471.pdf", b"%PDF-1.4 a label, sideways", text_content="")
    _scan()
    _rows("UPDATE items SET status = 'extracted' WHERE id = %s RETURNING id", i)

    def read():
        with db.connect() as c:
            for _ in range(3):
                reading.process_plain(c, []) if read_by == "the quick loop" else reading.process_batch(c, [])
        return _rows("SELECT status, doc_type, meta->'shipping'->>'number' AS number FROM items WHERE id = %s", i)[0]
    usb.out()
    if noticed == "by a scan":
        _scan()
    assert read() == {"status": "extracted", "doc_type": None, "number": None}
    usb.back()
    _scan()
    assert read() == {"status": "done", "doc_type": "shipping label", "number": "1Z999AA10123456784"}


def test_the_look_for_labels_in_older_files_waits_for_a_drive_thats_away(cl, monkeypatch):
    """Files read before Nasby knew shipping labels are looked through once, a few hundred at a time. That went on past the
    files of a drive that wasn't connected just then, and a label on it was never found."""
    from onenas import db, shipping
    usb = _Usb(monkeypatch)
    _sideways(monkeypatch)
    first, away, after = (_file(f"{where}/UPS label {n}.pdf", b"%PDF-1.4 a label, sideways", text_content="") for n, where in enumerate(("Docs", "Usb", "Docs")))
    _scan()
    _rows("UPDATE items SET status = 'done' RETURNING id")

    def labels():
        return [r["id"] for r in _rows("SELECT id FROM items WHERE meta ? 'shipping' ORDER BY id")]
    usb.out()
    _scan()
    with db.connect() as c:
        assert shipping.older(c) == 1 and labels() == [first]           # as far as the one that isn't there
        assert [shipping.older(c), shipping.older(c)] == [0, 0]         # where it waits: nothing done, so the worker rests
        usb.back()
        _scan()
        assert shipping.older(c) == 2 and labels() == [first, away, after]
        assert shipping.older(c) == 0
