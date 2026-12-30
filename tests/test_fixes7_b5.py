"""After 0.29.1: Ask, search, rules, Review's saved views and the activity log. Each test here failed before its fix."""
import json
import os
import threading
import time
import types

import pytest

from conftest import TEST_PASSWORD, client, reset_db

SECRET = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own."""
    from nasby import activity, config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    memo.forget()
    activity._recent.clear()            # what the log left out as said already, in the tests before this one
    yield t
    memo.forget()


def _full(rel):
    from nasby import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)


def _file(rel, body=b"x"):
    """A file on the disk that Nasby knows, as after a scan a minute ago. Its number."""
    from nasby import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done', seen_at = now() - interval '1 minute' WHERE id = %s", (i,))
    return i


def _rows(sql, *a):
    from nasby import db
    with db.connect() as c:
        return c.execute(sql, a).fetchall()


def _account(cl, name, level="editor"):
    """Another account, signed in."""
    from fastapi.testclient import TestClient
    from nasby import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": SECRET, "level": level, "everything": True}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": SECRET}).status_code == 200
    return t


# ---------------------------------------------------------------- the activity log
def _opened():
    """The log's lines about files that were sent, the oldest first: (who, what it says)."""
    return [(r["who"], r["detail"]) for r in _rows("SELECT who, detail FROM activity WHERE kind = 'download' ORDER BY id")]


LETTER = bytes(range(256)) * 4


@pytest.mark.parametrize("asked, sent", [
    ({"Range": "bytes=1-"}, LETTER[1:]),                                    # all but its first byte
    ({"Range": "bytes=-1023"}, LETTER[1:]),                                 # the same, counted from its end
    ({"Range": "bytes=600-"}, LETTER[600:]),
    ({"Range": "Bytes = 1-1022"}, LETTER[1:1023]),
    ({"Range": "bytes=1-1", "If-Range": '"another"'}, LETTER),              # not the file this reader has: all of it is sent
    ({"Range": "bytes=1-1,3-"}, None),                                      # two parts in one reply
])
def test_a_file_thats_read_from_further_in_is_in_the_activity_log(cl, asked, sent):
    """The log noted a file when it was asked for from its beginning, so that a film isn't a line for each of its parts. A file that
    was only ever asked for from its second byte on was no line at all, and neither was one in several parts or one that was sent
    whole to somebody who had asked for a part. It goes by what is sent now."""
    i = _file("Papers/letter.txt", LETTER)
    r = cl.get(f"/api/file/{i}", headers=asked)
    assert r.status_code in (200, 206) and (sent is None or r.content == sent)
    assert _opened() == [("", "Opened Papers/letter.txt")]
    # the parts that follow are no more lines: a film is asked for in many
    for part in ("bytes=300-", "bytes=1-", "bytes=700-899"):
        assert cl.get(f"/api/file/{i}", headers={"Range": part}).status_code == 206
    assert _opened() == [("", "Opened Papers/letter.txt")]


def test_a_film_is_one_line_and_what_an_app_asks_to_hear_of_a_file_is_none(cl, monkeypatch):
    """What the pages and the iPhone app ask is as it was: a film that plays is one line, hours long as it is, a file opened again later is
    another, and the one byte that the app asks for to hear whether a file is still as it was (bytes=1-1) is nobody opening it."""
    from nasby import activity
    i = _file("Movies/Film.mp4", LETTER)
    for _ in range(3):
        r = cl.get(f"/api/file/{i}", headers={"Range": "bytes=1-1"})
        assert r.status_code == 206 and r.content == LETTER[1:2] and r.headers["etag"]
    assert _opened() == []
    now = [1_000_000.0]
    monkeypatch.setattr(activity, "time", types.SimpleNamespace(time=lambda: now[0]))         # the log's own clock, and no other
    assert cl.get(f"/api/file/{i}", headers={"Range": "bytes=0-"}).content == LETTER          # as a <video> asks
    for minutes in (1, 20, 90, 170):
        now[0] = 1_000_000.0 + 60 * minutes
        assert cl.get(f"/api/file/{i}", headers={"Range": f"bytes={minutes}-"}).status_code == 206
    assert _opened() == [("", "Opened Movies/Film.mp4")]
    now[0] += 60 * 11                                           # opened again, from its beginning: as it always was, a line of its own
    assert cl.get(f"/api/file/{i}").status_code == 200
    assert _opened() == [("", "Opened Movies/Film.mp4")] * 2
    now[0] += 3600 * 9                                          # the next morning, on from where it stopped
    assert cl.get(f"/api/file/{i}", headers={"Range": "bytes=512-"}).status_code == 206
    assert _opened() == [("", "Opened Movies/Film.mp4")] * 3


def test_a_shared_file_thats_read_from_further_in_is_in_the_activity_log(cl):
    """The same through a share link: whoever has the link asked for the file from its second byte on, and the log had no line."""
    from fastapi.testclient import TestClient
    from nasby import api
    i = _file("Papers/deed.txt", LETTER)
    link = cl.post("/api/shares", json={"item_id": i, "days": 7}).json()["url"].split("testserver")[-1]
    anon = TestClient(api.app)
    for _ in range(2):
        assert anon.get(f"{link}/f/{i}", headers={"Range": "bytes=1-1"}).content == LETTER[1:2]
    assert _opened() == []
    r = anon.get(f"{link}/f/{i}", headers={"Range": "bytes=1-"})
    assert r.status_code == 206 and r.content == LETTER[1:]
    assert _opened() == [("(share link)", "Opened Papers/deed.txt through a share link")]
    assert anon.get(f"{link}/f/{i}", headers={"Range": "bytes=512-"}).status_code == 206
    assert anon.get(f"{link}/f/{i}").content == LETTER and anon.get(f"{link}/f/{i}?download=1").content == LETTER
    assert _opened() == [("(share link)", "Opened Papers/deed.txt through a share link")]
    # a file that isn't sent is no line: one that the link isn't for
    other = _file("Papers/other.txt", LETTER)
    assert anon.get(f"{link}/f/{other}").status_code == 404
    assert len(_opened()) == 1


def test_two_accounts_at_one_address_each_have_their_line(cl):
    """Two people behind one address, as at home behind a proxy: the second one's opening of a file within ten minutes of the first's was
    taken for the first one asking again, and left out."""
    i = _file("Papers/plan.txt", LETTER)
    kim = _account(cl, "kim")
    assert cl.get(f"/api/file/{i}").status_code == 200 and kim.get(f"/api/file/{i}").status_code == 200
    assert kim.get(f"/api/file/{i}").status_code == 200 and cl.get(f"/api/file/{i}", headers={"Range": "bytes=9-"}).status_code == 206
    assert _opened() == [("", "Opened Papers/plan.txt"), ("kim", "Opened Papers/plan.txt")]


@pytest.mark.parametrize("written", ["+{}", "%20{}", "{}.0", "{}%20"])
def test_no_file_is_sent_for_a_number_that_the_log_cant_read(cl, written):
    """The addresses that send a file take its number in plain figures, as the log reads it: a file of one's own, one in a shared album and
    one through a share link. Written any other way it's no address of Nasby's."""
    from fastapi.testclient import TestClient
    from nasby import api
    i = _file("Papers/deed.txt", LETTER)
    link = cl.post("/api/shares", json={"item_id": i, "days": 7}).json()["url"].split("testserver")[-1]
    aid = cl.post("/api/albums", json={"name": "House", "items": [i]}).json()["id"]
    for who, there in ((TestClient(api.app), f"{link}/f/"), (cl, "/api/file/"), (cl, f"/api/albums/{aid}/file/")):
        r = who.get(there + written.format(i))
        assert r.status_code == 404 and LETTER not in r.content, there
        assert _opened() == []
    for who, there in ((TestClient(api.app), f"{link}/f/"), (cl, "/api/file/")):       # written with noughts it's the number still
        assert who.get(f"{there}00{i}").content == LETTER
    assert _opened() == [("(share link)", "Opened Papers/deed.txt through a share link"), ("", "Opened Papers/deed.txt")]


def test_a_file_thats_opened_in_a_shared_album_is_in_the_activity_log(cl):
    """In an album that somebody shared, a file is sent by the album's own address, since it may be in a folder the other account can't
    open. That was no line in the log, whichever part of it was asked for."""
    i, other = _file("Papers/plan.txt", LETTER), _file("Papers/other.txt", LETTER)
    kim = _account(cl, "kim")
    aid = cl.post("/api/albums", json={"name": "House", "items": [i]}).json()["id"]
    uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "kim")
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [uid]}).status_code == 200
    assert kim.get(f"/api/albums/{aid}/file/{other}").status_code == 404
    assert _opened() == []
    assert kim.get(f"/api/albums/{aid}/file/{i}", headers={"Range": "bytes=1-"}).content == LETTER[1:]
    assert kim.get(f"/api/albums/{aid}/file/{i}").content == LETTER
    assert kim.get(f"/api/albums/{aid}/file/{i}?download=true").content == LETTER
    assert _opened() == [("kim", "Opened Papers/plan.txt")]


# ---------------------------------------------------------------- the folders that Settings names
def _scan(sub=None):
    from nasby import db, scanner
    with db.connect() as c:
        return scanner.scan(c, sub)


LIBRARY = ("movie_folders", "tv_folders", "book_folders", "audiobook_folders")


@pytest.mark.parametrize("way", ["renamed", "moved", "said after a restore"])
def test_a_folder_that_settings_names_is_named_there_by_its_new_place(cl, way):
    """Settings names the folders that are copied off site, and the Library's, by their paths. One that got another name or another
    place in Browse, or that's in a folder that did, was named there by its old path: it wasn't copied off site any more until
    somebody chose it again, and the Library had lost what's in it."""
    from nasby import db, library, offsite_files
    for f in ("Media/Films/Heat (1995).mkv", "Media/Shows/Lost/s01e01.mkv", "Media/Read aloud/Emma/01.mp3", "Papers/will.pdf", "Books/Emma.epub",
              "Media/Comics /Asterix.cbz"):                    # (a name with a space at its end, as a folder made over the network can have)
        _write(f)
    os.makedirs(_full("Attic"))
    chosen = {"files_offsite": ["Papers", "Media/Films", "Gone/Away"], "movie_folders": ["Media/Films"], "tv_folders": ["Media/Shows", "Other/TV"],
              "book_folders": ["Books", "/Media/Comics /"], "audiobook_folders": ["Media/Read aloud"]}
    assert cl.put("/api/settings", json=chosen).status_code == 200
    with db.connect() as c:             # as an older Nasby saved what its page sent: on one line
        c.execute("UPDATE settings SET value = to_jsonb('Media/Shows, Other/TV'::text) WHERE key = 'tv_folders'")
    _scan()
    now = "Attic/Media" if way == "moved" else "Video"
    if way == "renamed":
        assert cl.post("/api/fs/rename", json={"path": "Media", "name": "Video"}).status_code == 200
    elif way == "moved":
        assert cl.post("/api/fs/move", json={"folders": ["Media"], "to": "Attic"}).json() == {"moved": 1, "errors": []}
    else:
        with db.connect() as c:
            db.set_state(c, "move_waiting", "1")
        os.rename(_full("Media"), _full("Video"))
        assert cl.post("/api/move/folder", json={"from": "Media", "to": "Video"}).status_code == 200
        assert cl.post("/api/move/ready").status_code == 200
    said = cl.get("/api/settings").json()["values"]
    assert said["files_offsite"] == ["Papers", f"{now}/Films", "Gone/Away"]
    assert [said[k] for k in LIBRARY] == [[f"{now}/Films"], [f"{now}/Shows", "Other/TV"], ["Books", f"{now}/Comics "], [f"{now}/Read aloud"]]
    # and so it's copied, and in the Library, as before
    assert offsite_files.folders() == ["Papers", f"{now}/Films"] and library.is_audiobook(f"{now}/Read aloud/Emma/01.mp3")
    # a line stays a line: the page's next Save looks whether a comma in it is in a folder's own name
    assert [r["value"] for r in _rows("SELECT value FROM settings WHERE key = 'tv_folders'")] == [f"{now}/Shows, Other/TV"]
    # one that's chosen itself
    assert cl.post("/api/fs/rename", json={"path": "Papers", "name": "Deeds"}).status_code == 200
    assert cl.post("/api/fs/rename", json={"path": "Books", "name": "Read"}).status_code == 200
    said = cl.get("/api/settings").json()["values"]
    assert said["files_offsite"] == ["Deeds", f"{now}/Films", "Gone/Away"] and said["book_folders"] == ["Read", f"{now}/Comics "]
    # a new name with a comma in it would be two folders on a line
    top = now.split("/")[0]
    assert cl.post("/api/fs/rename", json={"path": top, "name": "Seen, and kept"}).status_code == 200
    now = now.replace(top, "Seen, and kept", 1)
    said = cl.get("/api/settings").json()["values"]
    assert said["tv_folders"] == [f"{now}/Shows", "Other/TV"] and said["files_offsite"] == ["Deeds", f"{now}/Films", "Gone/Away"]


def test_a_library_folder_in_somebodys_private_folder_isnt_the_households_there(cl):
    """What files into a folder or looks in it doesn't follow it into somebody's private folder: a rule doesn't, nor a phone, and the
    Library's folders don't either. The copy off site goes on: that's the owner's, of all that's on the NAS."""
    _write("Media/Shows/Lost/s01e01.mkv")
    kim = _account(cl, "kim")
    assert cl.put("/api/settings", json={"files_offsite": ["Media/Shows"], "tv_folders": ["Media/Shows"]}).status_code == 200
    _scan()
    assert kim.post("/api/fs/move", json={"folders": ["Media/Shows"], "to": "Users/kim"}).json() == {"moved": 1, "errors": []}
    said = cl.get("/api/settings").json()["values"]
    assert said["tv_folders"] == ["Media/Shows"] and said["files_offsite"] == ["Users/kim/Shows"]
    # her folder with her new name: all of it goes along
    assert cl.put("/api/settings", json={"tv_folders": ["Users/kim/Shows"]}).status_code == 200
    kid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "kim")
    assert cl.put(f"/api/accounts/{kid}", json={"name": "kimberly"}).status_code == 200
    said = cl.get("/api/settings").json()["values"]
    assert said["tv_folders"] == ["Users/kimberly/Shows"] and said["files_offsite"] == ["Users/kimberly/Shows"]


# ---------------------------------------------------------------- Ask
def _garden(*names):
    """Files that "garden" finds, by their numbers."""
    from nasby import db
    ids = [_file(f"Shared/{n}.txt", b"garden") for n in names]
    with db.connect() as c:
        c.execute("UPDATE items SET title = 'Garden ' || name, text_content = 'What grows in the garden' WHERE id = ANY(%s)", (ids,))
    return ids


@pytest.mark.parametrize("text, col, was, now, by_hand", [("tag the garden files as plants", "tags", [], ["plants"], ["trees"]),
                                                          ("set the category of the garden files to Home", "category", None, "Home", "Legal & Contracts")])
def test_undo_says_how_many_files_were_changed_since(cl, text, col, was, now, by_hand):
    """An editor tags files by asking, or gives them a category. By the time of the Undo one was given another by hand, one is in somebody
    else's private folder, one is marked sensitive while this account is made to hide those, and one is in the Trash. Undo leaves these as
    they are, and its answer had no word of it: the page said of all four that they were changed since. The first is the only one that was,
    and it's counted now. Of the others nothing is said: the page knows how many files it had changed, and whoever else undoes a change by
    its number isn't told that it was about a file they can't see."""
    from nasby import db
    back, changed, private, hidden, trashed = ids = _garden("beds", "trees", "pond", "shed", "weeds")
    kim, ann = _account(cl, "kim"), _account(cl, "ann")
    done = kim.post("/api/ask/apply", json={"text": text, "ids": ids}).json()
    assert done["done"] == 5, done
    undo = f"/api/ask/actions/{done['action_id']}/undo"
    has = lambda: {r["id"]: r[col] for r in _rows(f"SELECT id, {col} FROM items WHERE id = ANY(%s)", ids)}
    assert has() == dict.fromkeys(ids, now)
    assert kim.patch(f"/api/items/{changed}", json={col: by_hand}).status_code == 200
    assert ann.post("/api/fs/move", json={"item_ids": [private], "to": "Users/ann"}).json() == {"moved": 1, "errors": []}
    uid = next(u["id"] for u in cl.get("/api/accounts").json() if u["name"] == "kim")
    assert cl.put(f"/api/accounts/{uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = true WHERE id = %s", (hidden,))
    assert cl.post("/api/fs/trash", json={"item_ids": [trashed]}).json()["trashed"] == 1
    assert kim.post(undo).json() == {"undone": 1, "skipped": [], "changed_since": 1}
    assert has() == {back: was, changed: by_hand, private: now, hidden: now}
    # the two out of kim's sight can still be taken back, by who may see them
    assert cl.post(undo).json() == {"undone": 2, "skipped": [], "changed_since": 0}
    assert has() == {back: was, changed: by_hand, private: was, hidden: was}
    assert cl.post(undo).status_code == 404


# ---------------------------------------------------------------- search
def test_smart_and_keyword_in_a_chosen_order_says_these_are_matches_by_words(cl, monkeypatch):
    """ "Smart + keyword" in a chosen order (an account's usual order comes with every search) lists the files with the words in
    them and leaves out what only the meaning finds, and it didn't say so. "Smart only" does, in the same place. Only while
    search by meaning is on: without it, "Smart + keyword" is by words in any order."""
    from nasby import config, db, reading
    monkeypatch.setattr(reading, "embed", lambda text, kind="document": [1.0] + [0.0] * (config.EMBED_DIM - 1))
    monkeypatch.setattr(reading, "can_embed", lambda: True)
    with db.connect() as c:             # five files that were read for their meaning, and two with the word in their names
        c.execute("""INSERT INTO items (path, name, ext, status, size, embedding)
                     SELECT 'Read/f' || g || '.txt', 'f' || g || '.txt', '.txt', 'done', 1, ('[1,' || (g * 0.01)::text || repeat(',0', %s) || ']')::vector
                     FROM generate_series(1, 5) g""", (config.EMBED_DIM - 2,))
        for name, day in (("power bill.txt", "2026-03-10"), ("power cut.txt", "2026-04-10")):
            c.execute("INSERT INTO items (path, name, ext, status, size, mtime) VALUES (%s, %s, '.txt', 'done', 1, %s)", (f"Words/{name}", name, f"{day}T12:00:00+00:00"))
    look = lambda **how: cl.get("/api/search", params={"q": "power", "exact": "1", **how}).json()
    by_words = "Search by meaning can only show the best match first, so in this order these are matches by words."
    for order in ("newest", "oldest", "added", "largest", "smallest", "name"):
        got = look(mode="hybrid", sort=order)
        assert (sorted(r["name"] for r in got["results"]), got["total"]) == (["power bill.txt", "power cut.txt"], 2), order
        assert got["note"] == by_words, order                           # it was None
    assert look(sort="newest")["note"] == by_words                       # "Smart + keyword" is how a search is made unless another way is chosen
    # the best match first is by both, with nothing to say
    got = look(mode="hybrid")
    assert got["note"] is None and len(got["results"]) == 7
    # and words alone are what was asked for
    assert look(mode="keyword", sort="newest")["note"] is None
    # switched off, it's by words in any order, which is no news: only "Smart only" says why
    monkeypatch.setattr(reading, "can_embed", lambda: False)
    monkeypatch.setattr(reading, "embed", lambda text, kind="document": (_ for _ in ()).throw(reading.AIDown("off")))
    assert look(mode="hybrid", sort="newest")["note"] is None and look(mode="hybrid")["note"] is None
    assert look(mode="semantic", sort="newest")["note"] == "Search by meaning isn't turned on, so these are matches by words."


# ---------------------------------------------------------------- rules
def test_apply_says_why_a_rule_files_nothing(cl):
    """ "Apply to existing files" for a rule whose folder takes no files any more, the Trash or a folder that was locked since,
    answered that so many files match and sent nothing to Review, without a word why. It says so now, in the words that typing
    such a folder into a rule gets. An account that isn't told of a locked folder isn't told of it this way either."""
    from nasby import rules
    _file("In/flyer from the school.pdf"), _file("In/flyer from the club.pdf")
    os.makedirs(_full("Vault/Flyers")), os.makedirs(_full("Kept"))
    flyers = {"name": "Flyers", "field": "name", "match_type": "contains", "pattern": "flyer", "add_tags": ["flyer"]}
    made = cl.post("/api/rules", json={**flyers, "target_folder": "Vault/Flyers"})
    assert made.status_code == 200, made.text
    apply = lambda who, rid: who.post(f"/api/rules/{rid}/apply").json()
    rid, none = made.json()["id"], {"matched": 2, "updated": 2, "suggested": 0}
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200            # locked since
    assert apply(cl, rid) == {**none, "why": "That's in a locked folder"}
    admin = _account(cl, "sam", "admin")
    assert admin.get("/api/rules").json() == [] and apply(admin, rid) == {"detail": "Not Found"}      # as for no rule at all
    # one that an older Nasby saved with a folder in the Trash: that's no secret, and whoever runs Nasby is told
    old = _rows("INSERT INTO rules (name, field, match_type, pattern, target_folder) VALUES ('Old flyers', 'name', 'contains', 'flyer', '_to_delete/flyers') RETURNING id")[0]["id"]
    rules.invalidate()
    assert apply(cl, old) == apply(admin, old) == {**none, "why": "Nasby keeps that folder for itself"}
    # one whose top folder isn't there, as a rule never makes that one: its drive is unplugged, or it got another name over the network
    assert cl.put(f"/api/rules/{rid}", json={**flyers, "target_folder": "Kept/Flyers"}).status_code == 200
    os.rename(_full("Kept"), _full("Kept elsewhere"))
    assert apply(cl, rid) == {**none, "why": "There's no folder called “Kept” right now. Its drive may be unplugged, or it was renamed."}
    # and a rule that files has nothing to say, also when its moves are waiting in Review already
    os.rename(_full("Kept elsewhere"), _full("Kept"))
    assert apply(cl, rid) == {**none, "suggested": 2} and apply(cl, rid) == none


# ---------------------------------------------------------------- Review's saved views
def _meanwhile(monkeypatch, moment, send):
    """Somebody else's request, just when Review's views were read ("read") or are about to be written back ("written"). That goes on
    when `send` has its answer, or waits for this. Gives what tells the answer: its status, and what's in it."""
    from nasby import db
    read, write, others, answers = db.get_state, db.set_state, [], []

    def now(key):
        if key == "review_views" and not others:
            others.append(threading.Thread(target=lambda: answers.append(send())))
            others[0].start()
            waits, end = "SELECT 1 FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'", time.monotonic() + 20
            while others[0].is_alive() and not _rows(waits) and time.monotonic() < end:
                time.sleep(0.02)

    def get_state(conn, key, *default):
        was = read(conn, key, *default)
        now(key)
        return was

    def set_state(conn, key, value):
        now(key)
        return write(conn, key, value)

    def answer():
        others[0].join(20)
        return answers[0].status_code, answers[0].json()

    monkeypatch.setattr(db, *(("get_state", get_state) if moment == "read" else ("set_state", set_state)))
    return answer


HERS = {"name": "Unsure bills", "max": 0.7, "src": "Bills"}


@pytest.mark.parametrize("moment", ["read", "written"])
@pytest.mark.parametrize("was, now, deletes", [
    ("Shared/Scans", "Shared/Paper", False),
    ("Shared/Scans", "Shared/Paper", True),                 # and she deletes the view on that folder
    ("Users/ann/Scans", "Users/ann/Paper", False),          # a view that she isn't given: it's on Ann's private folder
    ("Users/ann/Scans", "Shared/Scans", False),             # and one that she is from now on
])
def test_a_view_saved_while_a_folder_gets_another_name_is_there_and_so_is_the_name(cl, monkeypatch, was, now, deletes, moment):
    """A folder's new name or place is written into Review's saved views, all of them in one piece. Kim saves a view between that
    reading and writing: hers was gone. Just before the writing she waits for it now, for a moment. What her page sent is from before
    it, with the folder's old name in the view on it. That one keeps the new name, whether she had been given the view or not, and is
    only gone when she deleted it."""
    _write(f"{was}/a.pdf"), os.makedirs(_full("Shared"), exist_ok=True)
    kim, _ = _account(cl, "kim"), _account(cl, "ann")
    view, sees = lambda f: {"name": "New scans", "min": 0.9, "src": f}, lambda f: not f.startswith("Users/ann/")
    assert cl.put("/api/review/views", json=[view(was)]).json() == [view(was)]
    seen = kim.get("/api/review/views").json()
    assert seen == ([view(was)] if sees(was) else [])
    answer = _meanwhile(monkeypatch, moment, lambda: kim.put("/api/review/views", json=[HERS] if deletes else [*seen, HERS]))
    top, name = now.rsplit("/", 1)
    r = cl.post("/api/fs/rename", json={"path": was, "name": name}) if was.startswith(top) else cl.post("/api/fs/move", json={"folders": [was], "to": top})
    assert r.status_code == 200 and os.path.isfile(_full(f"{now}/a.pdf")), r.text
    told, then = answer(), now if moment == "written" else was              # she had her answer after the new name was in, or before
    assert cl.get("/api/review/views").json() == ([HERS] if deletes else [view(now), HERS])
    assert told == (200, [HERS] if deletes or not sees(then) else [view(then), HERS])


@pytest.mark.parametrize("replace", [False, True])
def test_a_view_saved_while_a_settings_file_is_loaded_is_there_and_so_are_the_files(cl, monkeypatch, replace):
    """A settings file's views are put among those here, or in their place, in the same way, and one that was saved between that
    reading and writing was gone as well. She waits for this too, and what the file did to the list isn't lost for hers."""
    kim, mine, came = _account(cl, "kim"), {"name": "Sure ones", "min": 0.9}, {"name": "From the file", "max": 0.5}
    assert cl.put("/api/review/views", json=[mine]).json() == [mine]
    answer = _meanwhile(monkeypatch, "written", lambda: kim.put("/api/review/views", json=[mine, HERS]))
    file = json.dumps({"format": "onenas-settings", "version": 1, "review_views": [came]})
    assert cl.post("/api/config-backup/restore", json={"file": file, "password": TEST_PASSWORD, "replace": replace}).status_code == 200
    told, views = answer(), [came, HERS] if replace else [mine, came, HERS]
    assert cl.get("/api/review/views").json() == views and told == (200, views)


# ---------------------------------------------------------------- the tests themselves
def test_what_was_counted_for_one_test_isnt_kept_for_the_next(monkeypatch):
    """Without NASBY_TESTS=1, which a database with "test" in its name does without, Nasby keeps what it has counted for a while, as on a
    NAS. Each test gets a new database (reset_db), and what had been counted in the last one was still there for it: test_round19 heard of
    another test's files from Tasks that way, and test_analytics from Analytics."""
    from nasby import db
    monkeypatch.delenv("NASBY_TESTS", raising=False)
    for n in (3, 1):
        reset_db()
        cl = client(addons=())
        with db.connect() as c:
            c.execute("""INSERT INTO items (path, name, ext, status, size, category)
                         SELECT 'In/' || g || '.pdf', g || '.pdf', '.pdf', 'new', 1, %s FROM generate_series(1, %s) g""", (f"Garden {n}", n))
        said = {"tasks": next(t["left"] for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "read"),
                "analytics": cl.get("/api/analytics").json()["index"]["totals"]["files"],
                "search": cl.get("/api/suggest", params={"q": "garden"}).json()["categories"]}
        assert said == {"tasks": n, "analytics": n, "search": [f"Garden {n}"]}
