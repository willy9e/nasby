"""How files move, and what happens while a drive is away: what the index keeps while a scan and a move meet, the right thing
moved, renamed or trashed, a folder's name kept to the letter, and nothing written where a drive isn't (organize.py, files.py,
scanner.py and whatever writes into a drive's folder)."""
import errno
import io
import json
import os
import shutil
import subprocess
import threading
import time

import pytest
from test_fixes_s1 import _meanwhile
from test_fixes_t1 import _at, _full, _known, _knows, _restore, _rows, _run, _scan, _trash, _write, cl  # noqa: F401 (cl is a fixture)
from test_moves_cut_short import DISK, two_drives


def _paths():
    return {r["path"]: r["id"] for r in _rows("SELECT id, path FROM items")}


def _files():
    """Every file on the disk, but for those in the Trash and what Nasby keeps for itself."""
    top = _full("")
    return sorted(rel for d, _, fs in os.walk(top) for f in fs if not (rel := os.path.relpath(os.path.join(d, f), top)).startswith((".nasby-", "_to_delete/")))


def _about(i):
    """All that's known about a file, whatever it's called now."""
    row, more = _knows(i)
    return row and {k: v for k, v in row.items() if k != "tsv"}, more


def _news():
    """What the scans told What changed."""
    return [(r["kind"], r["path"]) for r in _rows("SELECT kind, path FROM file_events ORDER BY id")]


@pytest.fixture()
def disks(cl, monkeypatch):  # noqa: F811
    """With a second drive: what goes from one to the other has to be copied."""
    from nasby import organize
    two_drives(lambda k, v: monkeypatch.setattr(organize, k, v))
    _write(f"{DISK}/here.txt")
    return cl


# ---------------------------------------------------------------- a scan and what moves meanwhile
@pytest.mark.parametrize("sees", ["the new place", "neither place"])
@pytest.mark.parametrize("what", ["folder renamed", "file renamed", "folder moved", "file moved", "approved", "undone"])
def test_a_scan_that_ends_in_the_middle_of_a_move_forgets_nothing(cl, monkeypatch, what, sees):  # noqa: F811
    """A scan that came to its end between a move on the disk and the change of the rows forgot what was moved, and found it
    again as something new: its tags, albums, people and earlier versions were gone, and the answer said that all went well."""
    from nasby import scanner
    one, two = _known("A/one.jpg"), _known("B/two.jpg")
    _run("DELETE FROM suggestions")
    before, beside = _about(one), _about(two)
    sid = _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence, status) VALUES (%s, 'A/one.jpg', 'C/one.jpg', 0.9, %s) RETURNING id",
                one, "pending" if what == "approved" else "rejected")[0]["id"]
    _write("Z/there.txt")
    mid = _rows("INSERT INTO moves (item_id, from_path, to_path) VALUES (%s, 'Z/one.jpg', 'A/one.jpg') RETURNING id", one)[0]["id"]
    _scan()
    _run("UPDATE items SET status = 'done', seen_at = now() - interval '1 day'")
    moved, over, answers = threading.Event(), threading.Event(), []
    real, walk = os.rename, scanner.walk

    def rename(a, b, *more, **k):                       # on the disk it's done, and in the index not yet
        real(a, b, *more, **k)
        moved.set()
        over.wait(20)
    monkeypatch.setattr(os, "rename", rename)
    way, body = {"folder renamed": ("/api/fs/rename", {"path": "A", "name": "New"}), "file renamed": ("/api/fs/rename", {"item_id": one, "name": "new.jpg"}),
                 "folder moved": ("/api/fs/move", {"folders": ["A"], "to": "B"}), "file moved": ("/api/fs/move", {"item_ids": [one], "to": "B"}),
                 "approved": (f"/api/suggestions/{sid}/approve", {}), "undone": (f"/api/moves/{mid}/undo", {})}[what]
    at = {"folder renamed": "New/one.jpg", "file renamed": "A/new.jpg", "folder moved": "B/A/one.jpg", "file moved": "B/one.jpg", "approved": "C/one.jpg",
          "undone": "Z/one.jpg"}[what]
    asking = threading.Thread(target=lambda: answers.append(cl.post(way, json=body)))

    def meanwhile(*a, **k):
        asking.start()
        assert moved.wait(20)
        for full, st in walk(*a, **k):
            if sees == "the new place" or os.path.relpath(full, _full("")) != at:
                yield full, st
    monkeypatch.setattr(scanner, "walk", meanwhile)
    _scan()
    over.set()
    asking.join(20)
    monkeypatch.setattr(scanner, "walk", walk)
    assert answers and answers[0].status_code == 200, answers and answers[0].text
    _scan()                                             # and the next one agrees
    _run("DELETE FROM suggestions WHERE id = %s", sid)
    assert _at(at) == one and _about(one) == before
    assert _at("B/two.jpg") == two and _about(two) == beside
    assert sorted(_paths()) == _files()


def test_a_scan_lists_nothing_at_a_place_that_was_left_while_it_ran(cl, monkeypatch):  # noqa: F811
    """A scan writes down what it met some 2,000 files at a time. What had been renamed, moved or trashed before its lot was
    written was listed once more, at its old place, as a new file that opened to nothing. The next scan told What changed that
    all of those had been deleted, and a big folder's worth of that sets off the alarm for files that vanish."""
    for rel in ("A/one.txt", "A/two.txt", "Big/a.txt", "Big/In/b.txt", "Fold/c.txt", "Bin/d.txt", "Bin/E/e.txt", "Stays/f.txt"):
        _write(rel, rel.encode())
    _scan()
    _run("UPDATE items SET status = 'done', tags = '{mine}', seen_at = now() - interval '1 day'")
    was = _paths()
    _write("Stays/new.txt")                             # what's new, and still there when it's written down
    _write("Stays/for a moment.txt")                    # and what isn't

    def in_browse():
        assert cl.post("/api/fs/rename", json={"item_id": was["A/one.txt"], "name": "uno.txt"}).status_code == 200
        assert cl.post("/api/fs/rename", json={"path": "Big", "name": "Large"}).status_code == 200
        assert cl.post("/api/fs/move", json={"folders": ["Fold"], "item_ids": [was["A/two.txt"]], "to": "Stays"}).json()["moved"] == 2
        _trash(cl, was["Bin/d.txt"], folders=["Bin/E"])
        os.unlink(_full("Stays/for a moment.txt"))
    plain = _meanwhile(monkeypatch, in_browse)
    _scan()
    now = {"A/uno.txt": was["A/one.txt"], "Large/a.txt": was["Big/a.txt"], "Large/In/b.txt": was["Big/In/b.txt"], "Stays/Fold/c.txt": was["Fold/c.txt"],
           "Stays/two.txt": was["A/two.txt"], "Stays/f.txt": was["Stays/f.txt"], "Stays/new.txt": _at("Stays/new.txt")}
    assert _paths() == now
    assert _news() == [("added", "Stays/new.txt")]
    plain()
    _scan()
    assert _paths() == now and sorted(now) == _files()
    assert _news() == [("added", "Stays/new.txt")]


def test_a_folder_on_its_way_to_another_drive_keeps_whats_known_while_scans_run(disks, monkeypatch):
    """A big folder takes an hour to another drive, and scans run meanwhile. They listed what had arrived as new, the old
    entries couldn't follow the files then, the move ended in an error, and the next scan forgot all that was known of them."""
    from nasby import organize
    ids = {n: _known(f"Big/In/{n}.jpg") for n in "abc"}
    alone = _known("Big one.jpg")
    _run("DELETE FROM suggestions")
    before = {i: _about(i) for i in [*ids.values(), alone]}
    _scan()
    _run("UPDATE items SET seen_at = now() - interval '1 day'")
    scans = []

    def scanned(real):
        def do(*a, **k):
            out = real(*a, **k)
            _scan()
            scans.append(real.__name__)
            return out
        return do
    for step in ("_copy_data", "_give", "_take_away"):          # each file is there, all have their place, the originals are gone
        monkeypatch.setattr(organize, step, scanned(getattr(organize, step)))
    r = disks.post("/api/fs/move", json={"folders": ["Big"], "item_ids": [alone], "to": DISK})
    assert r.status_code == 200 and r.json()["moved"] == 2, r.text
    assert scans == ["_copy_data", "_give", "_take_away", "_copy_data", "_copy_data", "_copy_data", "_give", "_take_away"]
    now = {**{f"{DISK}/Big/In/{n}.jpg": i for n, i in ids.items()}, f"{DISK}/Big one.jpg": alone, f"{DISK}/here.txt": _at(f"{DISK}/here.txt")}
    for _ in range(2):
        assert _paths() == now and sorted(now) == _files() and _news() == []
        assert {i: _about(i) for i in before} == before
        _scan()


# ---------------------------------------------------------------- the right thing moves, and its row with it
def test_a_row_left_at_the_place_something_goes_to_is_no_obstacle(cl):  # noqa: F811
    """A file that was deleted by hand is in the index until the next scan. Moving another one to its place ended in an error
    after the file had moved, with the row still at the old place."""
    ids = {rel: _known(rel) for rel in ("A/one.jpg", "A/two.jpg", "A/three.jpg", "A/four.jpg", "Fold/In/five.jpg", "Named/six.jpg")}
    _run("DELETE FROM suggestions")
    before = {i: _about(i) for i in ids.values()}
    stale = ("B/one.jpg", "A/zwei.jpg", "C/three.jpg", "Z/four.jpg", "B/Fold/In/five.jpg", "New/six.jpg")
    for rel in stale:
        _run("INSERT INTO items (path, name, tags) VALUES (%s, %s, '{old}')", rel, os.path.basename(rel))
    os.makedirs(_full("B"))
    os.makedirs(_full("Z"))
    sid = _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'A/three.jpg', 'C/three.jpg', 0.9) RETURNING id", ids["A/three.jpg"])[0]["id"]
    mid = _rows("INSERT INTO moves (item_id, from_path, to_path) VALUES (%s, 'Z/four.jpg', 'A/four.jpg') RETURNING id", ids["A/four.jpg"])[0]["id"]
    for way, body in (("/api/fs/move", {"item_ids": [ids["A/one.jpg"]], "folders": ["Fold"], "to": "B"}),
                      ("/api/fs/rename", {"item_id": ids["A/two.jpg"], "name": "zwei.jpg"}),
                      ("/api/fs/rename", {"path": "Named", "name": "New"}),
                      (f"/api/suggestions/{sid}/approve", {}), (f"/api/moves/{mid}/undo", {})):
        r = cl.post(way, json=body)
        assert r.status_code == 200 and not r.json().get("errors"), r.text
    _run("DELETE FROM suggestions")
    now = dict(zip(stale, ids.values()))
    for _ in range(2):
        assert _paths() == now and _files() == sorted(stale) and {i: _about(i) for i in before} == before
        _scan()


@pytest.mark.parametrize("to", ["Else", DISK])
def test_a_link_goes_and_not_what_it_leads_to(disks, to):
    """A folder can be a link to another one on the NAS. Trashing, moving or renaming it did that with the folder it leads to:
    that one was gone from its place, and what was known about its files with it."""
    inside = _known("Real/Deep/pic.jpg")
    _run("DELETE FROM suggestions")
    before = _about(inside)
    os.makedirs(_full(to), exist_ok=True)
    for name in ("Trashed", "Moved", "Renamed"):
        os.symlink(_full("Real/Deep"), _full(name))
    _scan()
    listed = _paths()
    assert disks.post("/api/fs/trash", json={"folders": ["Trashed"]}).json() == {"trashed": 1, "errors": []}
    assert disks.post("/api/fs/move", json={"folders": ["Moved"], "to": to}).json() == {"moved": 1, "errors": []}
    assert disks.post("/api/fs/rename", json={"path": "Renamed", "name": "Other"}).json() == {"path": "Other"}
    for link in ("_to_delete/Trashed", f"{to}/Moved", "Other"):
        assert os.path.islink(_full(link)) and os.path.isfile(_full(f"{link}/pic.jpg")), link
    assert not any(os.path.lexists(_full(was)) for was in ("Trashed", "Moved", "Renamed"))
    assert os.path.isfile(_full("Real/Deep/pic.jpg")) and _at("Real/Deep/pic.jpg") == inside and _about(inside) == before
    assert _paths() == listed


def test_the_folder_thats_named_goes_and_not_its_neighbour(cl):  # noqa: F811
    """With "Twin" and "Twin " (a space at its end) side by side, putting "Twin " in the Trash put "Twin" there with its files, and
    Move and Rename took the wrong one too. With only the odd one there, the Trash passed it over and the page said it was in."""
    one, two, odd = _known("Twin/one.jpg"), _known("Twin /two.jpg"), _known("Odd /three.jpg")
    _run("DELETE FROM suggestions")
    before = {i: _about(i) for i in (one, two, odd)}
    os.makedirs(_full("Else"))
    # into the Trash and back
    _trash(cl, folders=["Twin "])
    assert _files() == ["Odd /three.jpg", "Twin/one.jpg"] and os.path.isfile(_full("_to_delete/Twin /two.jpg")) and _at("Twin/one.jpg") == one
    _restore(cl, "_to_delete/Twin ")
    assert _at("Twin /two.jpg") == two and _at("Twin/one.jpg") == one
    # to another place, and by another name
    assert cl.post("/api/fs/move", json={"folders": ["Twin "], "to": "Else"}).json() == {"moved": 1, "errors": []}
    assert _at("Else/Twin /two.jpg") == two and _at("Twin/one.jpg") == one
    assert cl.post("/api/fs/rename", json={"path": "Else/Twin ", "name": "Other"}).json() == {"path": "Else/Other"}
    assert _paths() == {"Twin/one.jpg": one, "Else/Other/two.jpg": two, "Odd /three.jpg": odd}
    assert {i: _about(i) for i in before} == before
    # one with no neighbour: what goes into it, what's in it, and the folder itself
    r = cl.post("/api/fs/upload", params={"path": "Odd ", "name": "new.txt"}, content=b"x")
    assert r.status_code == 200 and r.json()["path"] == "Odd /new.txt", r.text
    assert cl.post("/api/fs/folder", json={"path": "Odd ", "name": "In"}).json() == {"path": "Odd /In"}
    assert cl.post("/api/fs/rename", json={"item_id": odd, "name": "drei.jpg"}).json() == {"path": "Odd /drei.jpg"}
    link = cl.post("/api/upload-links", json={"folder": "Odd "})
    assert link.status_code == 200 and link.json()["folder"] == "Odd ", link.text
    assert cl.post("/api/fs/move", json={"item_ids": [one], "to": "Odd "}).json() == {"moved": 1, "errors": []} and _at("Odd /one.jpg") == one
    _trash(cl, folders=["Odd "])
    assert not os.path.lexists(_full("Odd ")) and sorted(os.listdir(_full("_to_delete/Odd "))) == ["In", "drei.jpg", "new.txt", "one.jpg"]
    assert not os.path.lexists(_full("Odd")) and os.path.isdir(_full("Twin"))


def test_a_folder_that_may_only_be_read_isnt_copied_for_nothing(disks):
    """Out of a folder that Nasby may only read all of it was copied to the other drive first, and stayed there as a copy when
    the original couldn't be taken away. And a file in one was refused its new name with a server error that said nothing."""
    i, _ = _known(f"{DISK}/Shelf/Box/pic.jpg"), _known("Docs/a.jpg")
    before = _files()
    for d in (f"{DISK}/Shelf", f"{DISK}/Shelf/Box"):
        os.chmod(_full(d), 0o555)
    try:
        if os.access(_full(f"{DISK}/Shelf"), os.W_OK):
            pytest.skip("running as a user who may write everywhere")
        for r in (disks.post("/api/fs/trash", json={"folders": [f"{DISK}/Shelf/Box"]}), disks.post("/api/fs/move", json={"folders": [f"{DISK}/Shelf/Box"], "to": "Docs"})):
            assert r.status_code == 200 and (r.json().get("trashed") or r.json().get("moved") or 0) == 0
            assert r.json()["errors"] == [f"{DISK}/Shelf/Box: it's on a drive or in a folder that Nasby may only read"]
        for body in ({"item_id": i, "name": "b.jpg"}, {"path": f"{DISK}/Shelf/Box", "name": "Crate"}):
            r = disks.post("/api/fs/rename", json=body)
            assert r.status_code == 500 and r.json()["detail"] == "The NAS couldn't write there (Permission denied)."
    finally:
        for d in (f"{DISK}/Shelf", f"{DISK}/Shelf/Box"):
            os.chmod(_full(d), 0o755)
    assert _files() == before and _at(f"{DISK}/Shelf/Box/pic.jpg") == i
    assert not [f for _, _, fs in os.walk(_full("_to_delete")) for f in fs]


def test_a_file_that_cant_leave_its_place_leaves_no_copy_at_the_new_one(disks, monkeypatch):
    """A file was to go to another drive out of a place it can be read in but not taken from (a protected file, a drive that turned
    read-only). The move failed, and a whole copy stayed at the new place: one more with every try, "name (2)", "name (3)"."""
    from nasby import organize
    i = _known("Docs/a.jpg")
    os.makedirs(_full(f"{DISK}/Else"))
    os.makedirs(_full("Near"))
    real = os.unlink

    def unlink(path, *a, **k):
        if path == _full("Docs/a.jpg"):
            raise OSError(errno.EROFS, os.strerror(errno.EROFS), path)
        return real(path, *a, **k)
    monkeypatch.setattr(os, "unlink", unlink)
    for _ in range(2):
        r = disks.post("/api/fs/move", json={"item_ids": [i], "to": f"{DISK}/Else"})
        assert r.status_code == 200 and r.json()["moved"] == 0 and len(r.json()["errors"]) == 1, r.text
        assert os.listdir(_full(f"{DISK}/Else")) == [] and _at("Docs/a.jpg") == i and _rows("SELECT * FROM moving") == []
    # and on its own drive, where the disk says no to the new name: nothing is copied in its place
    monkeypatch.setattr(os, "unlink", real)
    copied = []
    monkeypatch.setattr(organize, "_copy", lambda *a, **k: copied.append(a))

    def refuse(src, dst):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), src, None, dst)
    monkeypatch.setattr(organize, "_rename", refuse)
    r = disks.post("/api/fs/move", json={"item_ids": [i], "to": "Near"})
    assert r.json() == {"moved": 0, "errors": ["Docs/a.jpg: Permission denied"]}, r.text
    assert copied == [] and os.listdir(_full("Near")) == [] and _files() == [f"{DISK}/here.txt", "Docs/a.jpg"] and _at("Docs/a.jpg") == i


@pytest.mark.parametrize("way", ["the file", "its folder"])
def test_a_decision_can_be_undone_after_its_file_was_in_the_trash(cl, way):  # noqa: F811
    """What was decided in Review went with a file into the Trash and came back with it, but not which move it had made: History
    offered to undo it, and always refused."""
    i = _known("In/scan.jpg")
    _run("DELETE FROM suggestions")
    sid = _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'In/scan.jpg', 'Filed/Bills/scan.jpg', 0.9) RETURNING id", i)[0]["id"]
    assert cl.post(f"/api/suggestions/{sid}/approve", json={}).json() == {"to_path": "Filed/Bills/scan.jpg"}
    if way == "the file":
        _trash(cl, i)
        _restore(cl, "_to_delete/Filed/Bills/scan.jpg")
    else:
        _trash(cl, folders=["Filed"])
        _restore(cl, "_to_delete/Filed")
    assert _at("Filed/Bills/scan.jpg") == i
    assert [(r["id"], r["status"], r["can_undo"]) for r in cl.get("/api/suggestions/history").json()["rows"]] == [(sid, "approved", True)]
    r = cl.post(f"/api/suggestions/{sid}/undo")
    assert r.status_code == 200, r.text
    assert _at("In/scan.jpg") == i and _files() == ["In/scan.jpg"]
    assert _rows("SELECT status, from_path FROM suggestions") == [{"status": "pending", "from_path": "In/scan.jpg"}]


def test_nothing_is_moved_into_an_apps_library(cl):  # noqa: F811
    """A move by hand into an app library's own top folder ("Cat.lrdata", ".git") wasn't refused: only what lies deeper in one was.
    What was moved there left Nasby's lists at the next scan, with all that was known about it, and was a stray file in the app's library."""
    one, _ = _known("Docs/a.jpg"), _known("Fold/b.jpg")
    _run("DELETE FROM suggestions")
    before = _about(one)
    for lib in ("Cat.lrdata", "Work/.git", "Cat.lrdata/Deep"):
        os.makedirs(_full(lib))
    os.symlink(_full("Cat.lrdata"), _full("Catalog"))
    said = "That's part of an app library (like a Lightroom catalog); changing it would break the app"
    for lib in ("Cat.lrdata", "Work/.git", "Cat.lrdata/Deep", "Catalog"):
        for what in ({"item_ids": [one]}, {"folders": ["Fold"]}):
            r = cl.post("/api/fs/move", json={**what, "to": lib})
            assert (r.status_code, r.json()["detail"]) == (400, said), r.text
    _scan()
    assert _at("Docs/a.jpg") == one and _about(one) == before and _files() == ["Docs/a.jpg", "Fold/b.jpg"]
    # the library itself is a folder that can be moved and renamed, with all that's in it
    assert cl.post("/api/fs/move", json={"folders": ["Cat.lrdata"], "to": "Work"}).json() == {"moved": 1, "errors": []}
    assert cl.post("/api/fs/rename", json={"path": "Work/Cat.lrdata", "name": "Dog.lrdata"}).json() == {"path": "Work/Dog.lrdata"}
    assert os.listdir(_full("Work/Dog.lrdata")) == ["Deep"]


# ---------------------------------------------------------------- two at once
def _both(first, second, at, go):
    """Two requests at once: the second is sent when the first has come to `at`, and that one goes on a moment later (`go`). Their answers."""
    answers = {}
    one = threading.Thread(target=lambda: answers.update(first=first()))
    one.start()
    assert at.wait(20)
    two = threading.Thread(target=lambda: answers.update(second=second()))
    two.start()
    time.sleep(0.7)
    go.set()
    one.join(60), two.join(60)
    assert not one.is_alive() and not two.is_alive()
    return answers["first"], answers["second"]


def test_two_moves_of_one_file_at_once_leave_it_in_one_place(disks, monkeypatch):
    """Two moves of one file at the very same moment, to two folders on another drive, both said they had worked, and left a copy
    in each folder. Nasby knew one of them."""
    from nasby import organize
    i = _known("Docs/a.jpg")
    _run("DELETE FROM suggestions")
    before = _about(i)
    for d in ("One", "Two"):
        os.makedirs(_full(f"{DISK}/{d}"))
    at, go, real = threading.Event(), threading.Event(), organize._take_away

    def take_away(*a, **k):                             # the copy has its place, and the original is still there
        at.set()
        go.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(organize, "_take_away", take_away)
    first, second = _both(lambda: disks.post("/api/fs/move", json={"item_ids": [i], "to": f"{DISK}/One"}),
                          lambda: disks.post("/api/fs/move", json={"item_ids": [i], "to": f"{DISK}/Two"}), at, go)
    assert first.json() == {"moved": 1, "errors": []}, first.text
    assert second.json() == {"moved": 0, "errors": ["Docs/a.jpg: source no longer exists: Docs/a.jpg"]}, second.text
    assert _files() == [f"{DISK}/One/a.jpg", f"{DISK}/here.txt"] and _at(f"{DISK}/One/a.jpg") == i and _about(i) == before
    assert _rows("SELECT * FROM moving") == []


def test_undo_pressed_twice_at_once_takes_a_folder_back_once_and_says_so_in_words(cl, monkeypatch):  # noqa: F811
    """Undo pressed twice for a whole folder (two devices, or again on a slow NAS): the folder went back once, and the one that came
    too late was shown the disk's own text, with the folder's place on the NAS's disk in it."""
    from nasby import organize
    i = _known("Box/a.jpg")
    _trash(cl, folders=["Box"])
    mid = _rows("SELECT id FROM moves ORDER BY id DESC LIMIT 1")[0]["id"]
    at, go, real = threading.Event(), threading.Event(), organize._transfer

    def transfer(*a, **k):
        at.set()
        go.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(organize, "_transfer", transfer)
    first, second = _both(lambda: cl.post(f"/api/moves/{mid}/undo"), lambda: cl.post(f"/api/moves/{mid}/undo"), at, go)
    assert first.status_code == 200 and first.json() == {"path": "Box"}, first.text
    assert (second.status_code, second.json()["detail"]) == (409, "move not found or already undone"), second.text
    assert _files() == ["Box/a.jpg"] and not os.path.lexists(_full("_to_delete/Box"))
    for _ in range(100):                                # what's known about its files comes right after the answer
        if _at("Box/a.jpg") == i:
            break
        time.sleep(0.1)
    assert _at("Box/a.jpg") == i


def test_a_second_undo_while_the_first_is_being_written_down_is_told_the_same(cl, monkeypatch):  # noqa: F811
    """The folder is back already then, and that's what was in the way: "something already exists at the original location"."""
    from nasby import organize
    _known("Box/a.jpg")
    assert cl.post("/api/fs/rename", json={"path": "Box", "name": "Case"}).status_code == 200
    mid = _rows("SELECT id FROM moves ORDER BY id DESC LIMIT 1")[0]["id"]
    at, go, real = threading.Event(), threading.Event(), organize._record_surely

    def record(*a, **k):
        at.set()
        go.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(organize, "_record_surely", record)
    first, second = _both(lambda: cl.post(f"/api/moves/{mid}/undo"), lambda: cl.post(f"/api/moves/{mid}/undo"), at, go)
    assert first.status_code == 200 and first.json() == {"path": "Box"}, first.text
    assert (second.status_code, second.json()["detail"]) == (409, "move not found or already undone"), second.text


def test_what_the_disk_answers_to_an_undo_is_said_in_words(cl, monkeypatch):  # noqa: F811
    """What the disk had answered was passed on as it came, with the folder's place on the NAS's own disk in it twice."""
    from nasby import organize
    one = _known("Docs/one.jpg")
    _known("Box/a.jpg")
    _trash(cl, one, folders=["Box"])
    of = {m["from_path"]: m["id"] for m in cl.get("/api/moves").json()}

    def refuse(src, dst):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), src, None, dst)
    with monkeypatch.context() as m:
        m.setattr(organize, "_rename", refuse)
        for was in ("Box", "Docs/one.jpg"):
            r = cl.post(f"/api/moves/{of[was]}/undo")
            assert (r.status_code, r.json()["detail"]) == (409, "The NAS couldn't write there (Permission denied)."), r.text
        r = cl.post("/api/fs/trash", json={"folders": ["Docs"]})
        assert r.json() == {"trashed": 0, "errors": ["Docs: [Errno 13] Permission denied"]}, r.text
    assert os.path.isfile(_full("_to_delete/Box/a.jpg")) and _rows("SELECT id FROM moves WHERE undone_at IS NOT NULL") == []


def test_what_the_disk_answers_to_a_yes_in_review_is_said_in_words(cl, monkeypatch):  # noqa: F811
    from nasby import organize
    one = _known("In/one.jpg")
    _run("DELETE FROM suggestions")
    _run("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'In/one.jpg', 'Docs/one.jpg', 0.9)", one)

    def full(src, dst):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), src, None, dst)
    with monkeypatch.context() as m:
        m.setattr(organize, "_rename", full)
        r = cl.post(f"/api/suggestions/{_rows('SELECT id FROM suggestions')[0]['id']}/approve", json={})
    assert (r.status_code, r.json()["detail"]) == (409, "The NAS is full"), r.text
    assert [s["error"] for s in cl.get("/api/suggestions/history").json()["rows"]] == ["The NAS is full"]


# ---------------------------------------------------------------- what waits in Review, and History
def test_a_folder_renamed_or_moved_in_browse_is_in_history_and_goes_back_from_there(cl):  # noqa: F811
    """Renaming or moving a whole folder left no line in History, so it couldn't be undone there. Only a folder's way to the Trash
    and back was written down."""
    one = _known("Docs/Old/Deep/a.jpg")
    _run("DELETE FROM suggestions")
    before = _about(one)
    os.makedirs(_full("Else"))
    assert cl.post("/api/fs/rename", json={"path": "Docs/Old", "name": "New"}).json() == {"path": "Docs/New"}
    assert cl.post("/api/fs/move", json={"folders": ["Docs/New"], "to": "Else"}).json() == {"moved": 1, "errors": []}
    rows = cl.get("/api/moves").json()
    assert [(m["from_path"], m["to_path"], m["item_id"], m["folder"], m["undone_at"]) for m in rows] == [
        ("Docs/New", "Else/New", None, True, None), ("Docs/Old", "Docs/New", None, True, None)]
    moved, renamed = (m["id"] for m in rows)
    # the older one can't go first: the folder isn't where that move left it, nor is another one that has its name by now that folder
    r = cl.post(f"/api/moves/{renamed}/undo")
    assert (r.status_code, r.json()["detail"]) == (409, "source no longer exists: Docs/New"), r.text
    _write("Docs/New/somebody elses.txt")
    r = cl.post(f"/api/moves/{renamed}/undo")
    assert (r.status_code, r.json()["detail"]) == (409, "that folder has been moved or renamed since, and another one has its name there now"), r.text
    os.rename(_full("Docs/New"), _full("Docs/Theirs"))
    _write("Docs/New")                                              # nor is a file that's called that
    r = cl.post(f"/api/moves/{renamed}/undo")
    assert (r.status_code, r.json()["detail"]) == (409, "source no longer exists: Docs/New"), r.text
    os.unlink(_full("Docs/New"))
    # the newest first, then
    assert cl.post(f"/api/moves/{moved}/undo").json() == {"path": "Docs/New"}
    assert _at("Docs/New/Deep/a.jpg") == one
    assert cl.post(f"/api/moves/{renamed}/undo").json() == {"path": "Docs/Old"}
    assert _at("Docs/Old/Deep/a.jpg") == one and _about(one) == before
    assert _files() == ["Docs/Old/Deep/a.jpg", "Docs/Theirs/somebody elses.txt"]
    assert all(m["undone_at"] for m in cl.get("/api/moves").json()) and len(cl.get("/api/moves").json()) == 2
    r = cl.post(f"/api/moves/{moved}/undo")
    assert (r.status_code, r.json()["detail"]) == (409, "move not found or already undone")
    _scan()
    assert _at("Docs/Old/Deep/a.jpg") == one and _about(one) == before


def test_a_folder_goes_back_from_history_after_it_was_elsewhere_for_a_while(cl):  # noqa: F811
    """In the Trash and back, with the folder it's in, or by its old name and the new one again: it's the folder that was renamed all the same."""
    one = _known("Docs/Old/a.jpg")
    _run("DELETE FROM suggestions")
    before = _about(one)
    assert cl.post("/api/fs/rename", json={"path": "Docs/Old", "name": "New"}).status_code == 200
    mid = cl.get("/api/moves").json()[0]["id"]
    _trash(cl, folders=["Docs/New"])
    _write("Docs/New/theirs.txt")                                   # while it's in there, another one has its name
    r = cl.post(f"/api/moves/{mid}/undo")
    assert (r.status_code, r.json()["detail"]) == (409, "that folder has been moved or renamed since, and another one has its name there now"), r.text
    os.rename(_full("Docs/New"), _full("Docs/Theirs"))
    assert _restore(cl, "_to_delete/Docs/New") == ["Docs/New"]
    assert cl.post("/api/fs/rename", json={"path": "Docs", "name": "Papers"}).status_code == 200
    r = cl.post(f"/api/moves/{mid}/undo")
    assert (r.status_code, r.json()["detail"]) == (409, "source no longer exists: Docs/New"), r.text
    assert cl.post("/api/fs/rename", json={"path": "Papers", "name": "Docs"}).status_code == 200
    assert cl.post(f"/api/moves/{mid}/undo").json() == {"path": "Docs/Old"}
    assert _at("Docs/Old/a.jpg") == one and _about(one) == before and _files() == ["Docs/Old/a.jpg", "Docs/Theirs/theirs.txt"]


def test_the_move_of_a_folder_that_was_cut_short_is_in_history_once(cl, monkeypatch):  # noqa: F811
    from nasby import db, organize
    one = _known("Docs/Old/a.jpg")
    with monkeypatch.context() as m:
        m.setattr(organize, "_record_surely", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stopped")))
        with pytest.raises(RuntimeError):
            cl.post("/api/fs/rename", json={"path": "Docs/Old", "name": "New"})
    assert os.path.isfile(_full("Docs/New/a.jpg")) and cl.get("/api/moves").json() == []
    with db.connect() as c:
        assert organize.recover(c) == 1 and organize.recover(c) == 0
    m, = cl.get("/api/moves").json()
    assert (m["from_path"], m["to_path"], m["folder"]) == ("Docs/Old", "Docs/New", True) and _at("Docs/New/a.jpg") == one
    assert cl.post(f"/api/moves/{m['id']}/undo").json() == {"path": "Docs/Old"} and _at("Docs/Old/a.jpg") == one


def test_a_folders_move_is_shown_and_taken_back_by_who_may(cl):  # noqa: F811
    """As a file's is: nobody is told of what goes on in somebody else's private folder, and an account that can't move anything takes nothing back."""
    from test_last_look_eyes2 import _account
    ann, bob, eve = _account(cl, "Ann"), _account(cl, "Bob"), _account(cl, "Eve", "viewer")
    os.makedirs(_full("Users/Ann/Mine/Deep"))
    os.makedirs(_full("Docs/Old"))
    assert ann.post("/api/fs/rename", json={"path": "Users/Ann/Mine", "name": "Hers"}).status_code == 200
    assert ann.post("/api/fs/move", json={"folders": ["Users/Ann/Hers"], "to": "Docs"}).json()["moved"] == 1
    assert bob.post("/api/fs/rename", json={"path": "Docs/Old", "name": "New"}).status_code == 200
    ours, out, hers = (m["id"] for m in cl.get("/api/moves").json())
    seen = lambda who: [m["id"] for m in who.get("/api/moves").json()]
    assert seen(ann) == [ours, out, hers] and seen(bob) == [ours] and seen(eve) == [ours]
    r = eve.post(f"/api/moves/{ours}/undo")
    assert r.status_code == 403, r.text
    for mid in (out, hers):
        r = bob.post(f"/api/moves/{mid}/undo")
        assert (r.status_code, r.json()["detail"]) == (409, "move not found or already undone"), r.text
    assert os.path.isdir(_full("Docs/New")) and os.path.isdir(_full("Docs/Hers/Deep"))
    assert ann.post(f"/api/moves/{ours}/undo").json() == {"path": "Docs/Old"}
    assert ann.post(f"/api/moves/{out}/undo").json() == {"path": "Users/Ann/Hers"}
    assert ann.post(f"/api/moves/{hers}/undo").json() == {"path": "Users/Ann/Mine"}


def test_a_folder_that_is_somebodys_private_one_by_now_stays(cl):  # noqa: F811
    """Undo in History takes along no more than Browse does. A folder that was moved among the private ones, and became an account's own,
    would have been nobody's in its old place."""
    from test_last_look_eyes2 import _account
    _known("Kim/a.jpg")
    os.makedirs(_full("Users"))
    assert cl.post("/api/fs/move", json={"folders": ["Kim"], "to": "Users"}).json()["moved"] == 1
    mid = cl.get("/api/moves").json()[0]["id"]
    kim = _account(cl, "Kim")
    r = cl.post(f"/api/moves/{mid}/undo")
    assert r.status_code == 409 and "Kim's private folder" in r.json()["detail"], r.text
    assert os.path.isfile(_full("Users/Kim/a.jpg")) and not os.path.lexists(_full("Kim"))
    assert kim.get("/api/browse", params={"path": "Users/Kim"}).status_code == 200


def test_everybodys_private_folders_are_private_when_their_folder_goes_back_too(cl):  # noqa: F811
    from nasby import config
    from test_last_look_eyes2 import _account
    ann, bob = _account(cl, "Ann"), _account(cl, "Bob")
    _write("Users/Ann/a.txt")
    _scan()
    assert cl.post("/api/fs/rename", json={"path": "Users", "name": "People"}).status_code == 200
    assert config.HOMES_FOLDER == "People"
    mid = cl.get("/api/moves").json()[0]["id"]
    assert cl.post(f"/api/moves/{mid}/undo").json() == {"path": "Users"} and config.HOMES_FOLDER == "Users"
    names = lambda who: [r["path"] for r in who.get("/api/browse", params={"path": "Users/Ann"}).json().get("files", [])]
    assert names(ann) == ["Users/Ann/a.txt"] and bob.get("/api/browse", params={"path": "Users/Ann"}).status_code == 404


def _suggested(i, was, to, status="pending", **more):
    return _rows("INSERT INTO suggestions (item_id, from_path, to_path, confidence, status, folder) VALUES (%s, %s, %s, 0.6, %s, %s) RETURNING id",
                 i, was, to, status, more.get("folder", False))[0]["id"]


def _waiting(cl):  # noqa: F811
    return sorted((s["from_path"], s["to_path"]) for s in cl.get("/api/suggestions").json())


def test_what_waits_in_review_goes_by_where_its_file_is_after_a_move_by_hand(cl):  # noqa: F811
    """A suggestion whose file somebody had moved or renamed meanwhile stayed in Review as it was, also after a scan: Approve
    always answered "file has moved since this suggestion was made", and only Reject got rid of it."""
    from nasby import db
    from nasby.routes import review
    ids = {name: _known(f"In/{name}.jpg") for name in ("moved", "renamed", "named", "done", "back")}
    _run("DELETE FROM suggestions")
    for name, to in (("moved", "Docs/moved.jpg"), ("renamed", "Docs/renamed.jpg"), ("named", "Docs/A better name.jpg"), ("done", "Docs/done.jpg"), ("back", "Docs/back.jpg")):
        _suggested(ids[name], f"In/{name}.jpg", to)
    os.makedirs(_full("Else"))
    os.makedirs(_full("Docs"))
    assert cl.post("/api/fs/move", json={"item_ids": [ids["moved"], ids["named"], ids["back"]], "to": "Else"}).json()["moved"] == 3
    assert cl.post("/api/fs/rename", json={"item_id": ids["renamed"], "name": "mine.jpg"}).status_code == 200
    assert cl.post("/api/fs/move", json={"item_ids": [ids["done"]], "to": "Docs"}).json()["moved"] == 1          # where it was to go: nothing is left to ask
    mid = _rows("SELECT id FROM moves WHERE item_id = %s", ids["back"])[0]["id"]
    assert cl.post(f"/api/moves/{mid}/undo").status_code == 200
    _scan()
    now = [("Else/moved.jpg", "Docs/moved.jpg"), ("Else/named.jpg", "Docs/A better name.jpg"), ("In/back.jpg", "Docs/back.jpg"), ("In/mine.jpg", "Docs/mine.jpg")]
    assert _waiting(cl) == now
    with db.connect() as c:
        assert review.waiting(c) == 4
    # and each can be approved
    for s in cl.get("/api/suggestions").json():
        r = cl.post(f"/api/suggestions/{s['id']}/approve", json={})
        assert r.status_code == 200, r.text
    assert _paths() == {"Docs/moved.jpg": ids["moved"], "Docs/A better name.jpg": ids["named"], "Docs/back.jpg": ids["back"], "Docs/mine.jpg": ids["renamed"],
                        "Docs/done.jpg": ids["done"]}
    assert _waiting(cl) == []
    assert len(cl.get("/api/suggestions/history").json()["rows"]) == 4


def test_what_a_suggestion_leaves_as_it_was_goes_along_with_the_file(cl):  # noqa: F811
    """One that was only about the name doesn't take the file back into the folder it was in, one that was only about the folder isn't
    waiting for a file that's in there, whatever number that got, and a better name keeps to the kind of file it is by now."""
    ids = {rel: _known(rel) for rel in ("In/name.jpg", "In/ending.jpg", "In/beside.jpg", "In/there.jpg")}
    _run("DELETE FROM suggestions")
    for rel, to in (("In/name.jpg", "In/A day out.jpg"), ("In/ending.jpg", "Docs/A day out.jpg"), ("In/beside.jpg", "Docs/beside.jpg"), ("In/there.jpg", "Docs/there.jpg")):
        _suggested(ids[rel], rel, to)
    for rel in ("Else/beside.jpg", "Docs/there.jpg"):
        _write(rel, b"another one")
    assert cl.post("/api/fs/move", json={"item_ids": [ids["In/name.jpg"], ids["In/beside.jpg"]], "to": "Else"}).json()["moved"] == 2
    assert cl.post("/api/fs/move", json={"item_ids": [ids["In/there.jpg"]], "to": "Docs"}).json()["moved"] == 1
    assert cl.post("/api/fs/rename", json={"item_id": ids["In/ending.jpg"], "name": "ending.png"}).status_code == 200
    assert _at("Docs/there (2).jpg") == ids["In/there.jpg"]
    assert _waiting(cl) == [("Else/beside (2).jpg", "Docs/beside.jpg"), ("Else/name.jpg", "Else/A day out.jpg"), ("In/ending.png", "Docs/A day out.png")]


@pytest.mark.parametrize("way", ["the file", "its folder"])
def test_nothing_waits_to_take_a_file_out_of_a_private_folder_its_in_by_now(cl, way):  # noqa: F811
    """Whoever puts a file into their private folder means it to be private: nobody is asked any more to file it among everybody's. With its
    folder, the suggestion stayed as it was, and nobody could approve it."""
    from test_last_look_eyes2 import _account
    ann, one = _account(cl, "Ann"), _known("In/Box/a.jpg")
    two = _known("In/b.jpg")
    _run("DELETE FROM suggestions")
    _suggested(one, "In/Box/a.jpg", "Docs/a.jpg")
    _suggested(two, "In/b.jpg", "Docs/b.jpg")
    assert ann.post("/api/fs/move", json={**({"item_ids": [one]} if way == "the file" else {"folders": ["In/Box"]}), "to": "Users/Ann"}).json()["moved"] == 1
    assert _waiting(cl) == [("In/b.jpg", "Docs/b.jpg")] and _rows("SELECT count(*) AS n FROM suggestions") == [{"n": 1}]


def test_what_waits_for_a_file_from_the_trash_goes_by_where_it_came_back(cl):  # noqa: F811
    one = _known("In/a.jpg")
    _run("DELETE FROM suggestions")
    _suggested(one, "In/a.jpg", "Docs/A day out.jpg")
    _trash(cl, one)
    _write("In/a.jpg", b"the next one")
    assert _restore(cl, "_to_delete/In/a.jpg") == ["In/a (2).jpg"] and _at("In/a (2).jpg") == one
    assert _waiting(cl) == [("In/a (2).jpg", "Docs/A day out.jpg")]


def test_a_rejected_one_thats_taken_back_waits_by_where_its_file_is(cl):  # noqa: F811
    moved, done = _known("In/moved.jpg"), _known("In/done.jpg")
    _run("DELETE FROM suggestions")
    a, b = _suggested(moved, "In/moved.jpg", "Docs/moved.jpg"), _suggested(done, "In/done.jpg", "Docs/done.jpg")
    for sid in (a, b):
        assert cl.post(f"/api/suggestions/{sid}/reject").status_code == 200
    os.makedirs(_full("Else"))
    os.makedirs(_full("Docs"))
    assert cl.post("/api/fs/move", json={"item_ids": [moved], "to": "Else"}).json()["moved"] == 1
    assert cl.post("/api/fs/move", json={"item_ids": [done], "to": "Docs"}).json()["moved"] == 1
    for sid in (a, b):
        assert cl.post(f"/api/suggestions/{sid}/undo").json() == {"ok": True, "result": "back in Review"}
    # The second one's file is where it was to go. It was asked for, so it waits, and goes at the next yes
    assert _waiting(cl) == [("Else/moved.jpg", "Docs/moved.jpg"), ("In/done.jpg", "Docs/done.jpg")]
    assert cl.post(f"/api/suggestions/{a}/approve", json={}).json() == {"to_path": "Docs/moved.jpg"}
    r = cl.post(f"/api/suggestions/{b}/approve", json={})
    assert (r.status_code, r.json()["detail"]) == (409, "file has moved since this suggestion was made") and _waiting(cl) == [], r.text
    assert _paths() == {"Docs/moved.jpg": moved, "Docs/done.jpg": done}


def test_what_was_left_behind_in_review_before_can_be_approved_at_the_next_look(cl):  # noqa: F811
    """What waits since before Nasby let it follow. The first yes was to a card with the old place on it: nothing is moved by that."""
    one = _known("Else/a.jpg")
    _run("DELETE FROM suggestions")
    sid = _suggested(one, "In/a.jpg", "Docs/a.jpg")
    r = cl.post(f"/api/suggestions/{sid}/approve", json={})
    assert (r.status_code, r.json()["detail"]) == (409, "file has moved since this suggestion was made"), r.text
    assert _at("Else/a.jpg") == one and _waiting(cl) == [("Else/a.jpg", "Docs/a.jpg")]
    assert cl.post(f"/api/suggestions/{sid}/approve", json={}).json() == {"to_path": "Docs/a.jpg"} and _at("Docs/a.jpg") == one


# ---------------------------------------------------------------- the two halves of a Live Photo
def _live(*stems):
    ids = [(_known(f"{s}.HEIC"), _known(f"{s}.MOV")) for s in stems]
    _run("UPDATE items SET ext = lower(right(path, 5)) WHERE path LIKE '%%.HEIC'")       # _known has every file down as a .jpg
    _run("UPDATE items SET ext = lower(right(path, 4)) WHERE path LIKE '%%.MOV'")
    return ids[0] if len(ids) == 1 else ids


@pytest.mark.parametrize("act", ["move", "trash", "rename"])
def test_a_live_photos_clip_goes_where_its_photo_goes(cl, act):  # noqa: F811
    """Photos shows the two as one and names only the photo: the clip stayed behind, and showed up as a video of its own."""
    photo, _clip = _live("In/a")
    os.makedirs(_full("Else"))
    if act == "move":
        assert cl.post("/api/fs/move", json={"item_ids": [photo], "to": "Else"}).json() == {"moved": 1, "errors": []}
        assert sorted(_paths()) == ["Else/a.HEIC", "Else/a.MOV"]
    elif act == "trash":
        assert cl.post("/api/fs/trash", json={"item_ids": [photo]}).json() == {"trashed": 1, "errors": []}
        assert _paths() == {} and os.path.isfile(_full("_to_delete/In/a.MOV"))
    else:
        assert cl.post("/api/fs/rename", json={"item_id": photo, "name": "beach.HEIC"}).json() == {"path": "In/beach.HEIC"}
        assert sorted(_paths()) == ["In/beach.HEIC", "In/beach.MOV"]


def test_a_clip_stays_with_the_other_photo_that_plays_it(cl):  # noqa: F811
    photo, _clip = _live("In/a")
    _known("In/a.jpg")
    assert cl.post("/api/fs/trash", json={"item_ids": [photo]}).json()["trashed"] == 1
    assert sorted(_paths()) == ["In/a.MOV", "In/a.jpg"]


def test_a_live_photo_isnt_renamed_onto_another_clips_name(cl):  # noqa: F811
    photo, _clip = _live("In/a")
    _write("In/b.MOV", b"a film of its own")
    r = cl.post("/api/fs/rename", json={"item_id": photo, "name": "b.HEIC"})
    assert (r.status_code, r.json()["detail"]) == (409, "There's already something with that name here")
    assert sorted(_paths()) == ["In/a.HEIC", "In/a.MOV"]


@pytest.mark.parametrize("how", ["one by one", "all at once"])
def test_undo_doesnt_put_a_clip_back_beside_somebody_elses_photo(cl, how):  # noqa: F811
    """The photo was refused, its old name being taken, and its clip went back alone: it played with the other picture."""
    photo, clip = _live("In/a")
    os.makedirs(_full("Else"))
    assert cl.post("/api/fs/move", json={"item_ids": [photo], "to": "Else"}).json()["moved"] == 1
    _write("In/a.HEIC", b"somebody else's")
    lines = [r["id"] for r in _rows("SELECT id FROM moves WHERE item_id = ANY(%s) ORDER BY id DESC", [photo, clip])]
    if how == "one by one":
        assert [cl.post(f"/api/moves/{i}/undo").status_code for i in reversed(lines)] == [409, 409]
    else:
        _run("UPDATE moves SET batch = 'both' WHERE id = ANY(%s)", lines)
        assert cl.post("/api/moves/batch/both/undo").json()["done"] == 0
    assert os.path.isfile(_full("Else/a.MOV")) and not os.path.exists(_full("In/a.MOV"))


def test_undo_puts_a_live_photo_back_line_by_line(cl):  # noqa: F811
    photo, clip = _live("In/a")
    os.makedirs(_full("Else"))
    assert cl.post("/api/fs/move", json={"item_ids": [photo], "to": "Else"}).json()["moved"] == 1
    for i in [r["id"] for r in _rows("SELECT id FROM moves WHERE item_id = ANY(%s) ORDER BY id DESC", [photo, clip])]:
        assert cl.post(f"/api/moves/{i}/undo").status_code == 200
    assert sorted(_paths()) == ["In/a.HEIC", "In/a.MOV"]


# ---------------------------------------------------------------- a drive that isn't connected
AWAY = "The drive it goes to isn't connected right now"


class _Usb:
    """Usb, a drive that was added in Drives & folders. When it goes, what's left is the NAS's own folder it was mounted on."""

    def __init__(self, monkeypatch, aside):
        self.top, self.aside, self.there, real = _full("Usb"), str(aside), True, os.path.ismount
        monkeypatch.setattr(os.path, "ismount", lambda p: self.there if str(p) == self.top else real(p))
        _run("INSERT INTO state (key, value) VALUES ('drives', %s)", json.dumps([{"path": "/mnt/Usb", "name": "Usb"}]))
        os.makedirs(self.top)

    def goes(self):
        os.rename(self.top, self.aside)
        os.makedirs(self.top)
        self.there = False

    def comes(self):
        shutil.rmtree(self.top)
        os.rename(self.aside, self.top)
        self.there = True

    def has(self):
        return sorted(os.path.relpath(os.path.join(d, n), self.top) for d, ds, fs in os.walk(self.top) for n in (*ds, *fs))


@pytest.fixture()
def usb(cl, monkeypatch, tmp_path_factory):  # noqa: F811
    from nasby import storage
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path_factory.mktemp("state")))
    return _Usb(monkeypatch, tmp_path_factory.mktemp("aside") / "Usb")


TOKEN = '{"access_token": "abc", "token_type": "Bearer", "refresh_token": "r", "expiry": "2027-01-01T00:00:00Z"}'


def _asked(cl, way):  # noqa: F811
    """What puts something on Usb in this way, asked for while it's there: a function to ask with, as often as one likes."""
    from fastapi.testclient import TestClient
    from nasby import api
    from test_fixes_s1 import _pdf
    post = lambda to, /, **body: lambda: cl.post(to, json=body)
    if way == "a new folder":
        return post("/api/fs/folder", path="Usb", name="New")
    if way == "an upload":
        return lambda: cl.post("/api/fs/upload", params={"path": "Usb", "name": "x.txt"}, content=b"x")
    if way == "a file moved":
        return post("/api/fs/move", item_ids=[_known("Docs/a.jpg")], to="Usb")
    if way == "a folder moved":
        _known("Docs/a.jpg")
        return post("/api/fs/move", folders=["Docs"], to="Usb")
    if way == "a file put back":
        _trash(cl, _known("Usb/a.jpg"))
        return post("/api/trash/restore", paths=["_to_delete/Usb/a.jpg"])
    if way == "a folder put back":
        _known("Usb/Films/a.jpg")
        _trash(cl, folders=["Usb/Films"])
        return post("/api/trash/restore", paths=["_to_delete/Usb/Films"])
    if way == "approved":
        one = _known("Docs/a.jpg")
        _run("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'Docs/a.jpg', 'Usb/Films/a.jpg', 0.9)", one)
        sid, = [r["id"] for r in _rows("SELECT id FROM suggestions WHERE status = 'pending'")]
        return post(f"/api/suggestions/{sid}/approve")
    if way == "an earlier version":
        one = _known("Usb/a.jpg")
        vid, = [r["id"] for r in _rows("SELECT id FROM file_versions WHERE item_id = %s", one)]
        return post(f"/api/items/{one}/versions/{vid}/restore")
    if way == "a PDF made":
        _write("Docs/in.pdf", _pdf())
        _scan()
        return post("/api/pdf/save", pages=[{"item": _at("Docs/in.pdf"), "page": 0}], name="new", folder="Usb")
    if way == "a scan":
        from PIL import Image
        photo = io.BytesIO()
        Image.new("RGB", (300, 400), "white").save(photo, "JPEG")
        page = cl.post("/api/capture/page", content=photo.getvalue(), headers={"Content-Type": "image/jpeg"}).json()["id"]
        return post("/api/capture/save", pages=[{"id": page, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}], name="Bill", folder="Usb/Scans")
    if way == "from a phone":
        key = cl.post("/api/phone", json={"name": "Phone", "folder": "Usb/Phone"}).json()["key"]
        return lambda: TestClient(api.app).post("/api/send", params={"name": "x.txt"}, content=b"x", headers={"Authorization": f"Bearer {key}"})
    assert way.startswith("an upload link into")
    folder = {"it": "Usb", "a folder": "Usb/Films"}[way.removeprefix("an upload link into ")]
    os.makedirs(_full(folder), exist_ok=True)
    token = cl.post("/api/upload-links", json={"folder": folder, "ask_name": False}).json()["url"].rsplit("/", 1)[1]
    return lambda: TestClient(api.app).put(f"/u/{token}/file", params={"name": "x.txt"}, content=b"x")


@pytest.mark.parametrize("way", ["a new folder", "an upload", "a file moved", "a folder moved", "a file put back", "a folder put back", "approved", "an earlier version",
                                 "a PDF made", "a scan", "from a phone", "an upload link into it", "an upload link into a folder"])
def test_nothing_goes_to_a_drive_that_isnt_connected(cl, usb, monkeypatch, tmp_path_factory, way):  # noqa: F811
    """What was put on a drive that wasn't connected went into the NAS's own empty folder at its place: the answer said that all
    went well, and it was out of sight as soon as the drive was back. A new folder still did, and an earlier version put back,
    and a PDF made there."""
    monkeypatch.setenv("CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
    ask = _asked(cl, way)
    on_it, others = usb.has(), [p for p in _files() if not p.startswith("Usb/")]
    cards = _rows("SELECT id, status FROM suggestions ORDER BY id")
    usb.goes()
    r = ask()
    if way in ("a file moved", "a folder moved"):           # a move answers for each thing it was asked to move
        assert r.status_code == 200 and r.json() == {"moved": 0, "errors": [f"{'Docs/a.jpg' if way == 'a file moved' else 'Docs'}: {AWAY}"]}, r.text
    else:
        assert (r.status_code, r.json()["detail"]) == (409, AWAY), r.text
    # nothing is in its place, and what was to go there is where it was
    assert usb.has() == [] and [p for p in _files() if not p.startswith("Usb/")] == others
    assert _rows("SELECT id, status FROM suggestions ORDER BY id") == cards and _rows("SELECT * FROM moving") == []
    # once it's connected the same thing is done. Also when there's nothing on it, as on a new disk
    usb.comes()
    assert usb.has() == on_it
    r = ask()
    assert r.status_code == 200 and not r.json().get("errors"), r.text
    assert usb.has()


@pytest.mark.parametrize("way,body", [("/api/phone", {"name": "Phone", "folder": "Usb/Phone"}), ("/api/upload-links", {"folder": "Usb"}),
                                      ("/api/cloud", {"name": "Drive", "type": "drive", "token": TOKEN, "dest": "Usb/Cloud"})])
def test_a_folder_on_a_drive_that_isnt_connected_can_be_chosen_for_later_and_nothing_is_made_there(cl, usb, way, body):  # noqa: F811
    usb.goes()
    r = cl.post(way, json=body)
    assert r.status_code == 200, r.text
    assert usb.has() == []


def test_what_leads_to_a_drive_that_isnt_connected_takes_nothing(cl, usb):  # noqa: F811
    """The same by way of a link in the main folder, when something got into the drive's place before: then the way there is open."""
    one = _known("Docs/a.jpg")
    os.symlink("Usb/Films", _full("Films"))
    usb.goes()
    _write("Usb/Films/old.txt")
    r = cl.post("/api/fs/upload", params={"path": "Films", "name": "x.txt"}, content=b"x")
    assert (r.status_code, r.json()["detail"]) == (409, AWAY)
    r = cl.post("/api/fs/folder", json={"path": "Films", "name": "New"})
    assert (r.status_code, r.json()["detail"]) == (409, AWAY)
    r = cl.post("/api/fs/move", json={"item_ids": [one], "to": "Films"})
    assert r.json() == {"moved": 0, "errors": [f"Docs/a.jpg: {AWAY}"]}, r.text
    assert usb.has() == ["Films", "Films/old.txt"] and _paths() == {"Docs/a.jpg": one}


def test_what_got_into_the_place_of_a_drive_can_be_taken_out_of_it(cl, usb):  # noqa: F811
    """What Nasby had put in there before it knew better."""
    usb.goes()
    one, two = _known("Usb/Sent/one.jpg"), _known("Usb/two.jpg")
    os.makedirs(_full("Docs"))
    r = cl.post("/api/fs/move", json={"item_ids": [two], "folders": ["Usb/Sent"], "to": "Docs"})
    assert r.json() == {"moved": 2, "errors": []}, r.text
    assert usb.has() == [] and _paths() == {"Docs/Sent/one.jpg": one, "Docs/two.jpg": two}
    # and one that's asked for by name isn't put back there, with the reason
    mid = _rows("SELECT id FROM moves WHERE item_id = %s", two)[0]["id"]
    r = cl.post(f"/api/moves/{mid}/undo")
    assert r.status_code == 409 and "isn't connected right now" in r.json()["detail"]
    assert usb.has() == [] and _at("Docs/two.jpg") == two


def test_a_drive_that_isnt_connected_stays_that_when_something_got_into_its_place(cl, usb):  # noqa: F811
    """A scan took a drive for gone only while the folder at its place was empty. With anything in there the drive counted as
    back, and the scan forgot every file on it, with their tags and albums."""
    one = _known("Usb/Films/a.jpg")
    _scan()
    before = _about(one)
    usb.goes()
    _write("Usb/Sent/stray.txt")
    for _ in range(2):
        _scan()
        assert _at("Usb/Films/a.jpg") == one and _about(one) == before
    r = cl.post("/api/fs/upload", params={"path": "Usb/Sent", "name": "x.txt"}, content=b"x")
    assert (r.status_code, r.json()["detail"]) == (409, AWAY)
    usb.comes()
    _scan()
    assert _at("Usb/Films/a.jpg") == one and _about(one) == before


def _set(cl, monkeypatch, **values):  # noqa: F811
    """What's in the settings after these were sent, as the pages send them. They stay in this process, so they're put back when the test is over."""
    from nasby import config
    for key in values:
        monkeypatch.setattr(config, config.SETTINGS[key][0], config.current(key))
    r = cl.put("/api/settings", json=values)
    assert r.status_code == 200, r.text
    got = [r.json()["values"][key] for key in values]
    return got[0] if len(got) == 1 else got


def _round(way):
    """A round of what runs by itself in the inbox's container."""
    from nasby import automations, cloud, config, db, intake
    with db.connect() as c:
        config.refresh(c, max_age=0)
        return {"inbox": intake.process_inbox, "filing": intake.auto_file, "automations": automations.next_batch, "cloud": cloud.sync_all}[way](c)


def test_the_inbox_on_a_drive_that_isnt_connected_waits_and_says_so(cl, usb, monkeypatch):  # noqa: F811
    """Its folder isn't made anew in the drive's place, and the emails' attachments don't go there. Status said so of the emails,
    and nothing of the files that wait in the inbox itself."""
    from nasby import config, db, intake, mail
    from test_intake import FakeIMAP, _mail
    monkeypatch.setattr(config, "OCR_INBOX", False)
    monkeypatch.setattr(intake, "SETTLE_SECONDS", 0)
    for k, v in {"MAIL_ENABLED": True, "MAIL_HOST": "imap.test", "MAIL_USER": "u", "MAIL_PASSWORD": "p", "MAIL_FOLDER": "INBOX", "MAIL_ONLY_UNREAD": True, "MAIL_FROM": [],
                 "MAIL_AFTER": "read"}.items():
        monkeypatch.setattr(config, k, v)
    assert _set(cl, monkeypatch, inbox_folder="Usb/In") == "Usb/In"
    _write("Usb/In/a.txt")
    box = FakeIMAP([_mail("Pat <pat@example.com>", "Bill", [("bill.pdf", b"%PDF-1.7 a bill", "application/pdf")])])

    def check():
        with db.connect() as c:
            return mail.run(c, client=box), cl.get("/api/intake").json()
    usb.goes()
    assert _round("inbox") == 0 and usb.has() == []
    n, said = check()
    assert n == 0 and usb.has() == [] and not any(box.flags.values())                       # it's still unread
    assert AWAY in said["mail_error"]
    assert said["inbox"] == "Usb/In" and said["inbox_error"] == "Its drive isn't connected right now. What's in it waits until it is"
    usb.comes()
    assert _round("inbox") == 1 and _at("Usb/In/a.txt")
    n, said = check()
    assert (n, said["mail_error"], said["inbox_error"]) == (1, "", "") and len(usb.has()) == 3 and usb.has()[1].endswith("Pat - bill.pdf")


def test_a_cloud_drive_on_a_drive_that_isnt_connected_waits_and_the_next_one_is_copied(cl, usb, monkeypatch):  # noqa: F811
    from nasby import cloud
    for name, dest in (("One", "Usb/Cloud"), ("Two", "Cloud/Two")):
        assert cl.post("/api/cloud", json={"name": name, "type": "drive", "token": TOKEN, "dest": dest}).status_code == 200

    def rclone(args, conf, timeout):
        with open(os.path.join(args[2], "came.txt"), "w") as f:
            f.write("x")
        return subprocess.CompletedProcess(args, 0, "", "INFO  : came.txt: Copied (new)")
    monkeypatch.setattr(cloud, "_rclone", rclone)
    usb.goes()

    def copied():
        assert _round("cloud") == 2
        st = {r["name"]: r["status"] for r in cl.get("/api/connections").json()["cloud"]}
        return (st["One"]["ok"], st["One"]["error"], st["One"]["copied"]), (st["Two"]["ok"], st["Two"]["error"], st["Two"]["copied"])
    one, two = copied()
    assert one[0] is False and AWAY in one[1] and one[2] == 0 and two == (True, None, 1)
    assert usb.has() == [] and _files() == ["Cloud/Two/came.txt"]
    usb.comes()
    assert copied() == ((True, None, 1), (True, None, 1)) and usb.has() == ["Cloud", "Cloud/came.txt"]


@pytest.mark.parametrize("way", ["filing", "automations"])
def test_what_is_filed_by_itself_waits_for_a_drive_that_isnt_connected(cl, usb, monkeypatch, way):  # noqa: F811
    """A move that can't be made is given up otherwise: a suggestion is in History then, and an automation has had its turn."""
    from nasby import config
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(config, "INBOX_FOLDER", "In")
    if way == "automations":
        r = cl.post("/api/automations", json={"name": "Films", "match": {"field": "name", "match_type": "contains", "pattern": "film"},
                                              "actions": {"folder": "Usb/Films", "add_tags": ["film"]}})
        assert r.status_code == 200, r.text
    one = _known("In/a film.jpg")
    _run("DELETE FROM suggestions")
    if way == "filing":
        _run("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'In/a film.jpg', 'Usb/Films/a film.jpg', 0.95)", one)
    else:
        _run("UPDATE items SET added_at = now(), tags = '{}' WHERE id = %s", one)
    usb.goes()
    for _ in range(2):
        assert _round(way) == 0
    assert usb.has() == [] and _at("In/a film.jpg") == one and (way == "filing" or _rows("SELECT tags FROM items")[0]["tags"] == [])
    usb.comes()
    assert _round(way) == 1 and _round(way) == 0 and _at("Usb/Films/a film.jpg") == one


@pytest.mark.parametrize("photos", ["a link to a folder on the drive", "the drive itself"])
def test_an_import_puts_nothing_in_the_place_of_a_drive(cl, usb, photos):  # noqa: F811
    """Its folders are in the main folder as a rule. But Photos can be a link to a folder on another drive, or be that drive."""
    import zipfile
    from nasby import db, importer
    if photos == "the drive itself":
        _run("UPDATE state SET value = %s WHERE key = 'drives'", json.dumps([{"path": "/mnt/Usb", "name": "Photos"}]))
        os.rename(usb.top, _full("Photos"))
        usb.top = _full("Photos")
    else:
        os.makedirs(_full("Usb/Photos"))
        os.symlink("Usb/Photos", _full("Photos"))
    with zipfile.ZipFile(_full("Docs.zip"), "w") as z:
        z.writestr("Takeout/Google Photos/Trip/a.jpg", b"a photo")
        z.writestr("Takeout/Drive/plan.txt", b"a plan")
    was = usb.has()
    usb.goes()
    if was:
        os.makedirs(_full("Usb/Photos"))                 # as something that was sent there once left it

    def run():
        with db.connect() as c:
            st = importer.run(c, ["Docs.zip"])
        return st["imported"], st["failed"], st["errors"]
    n, failed, errors = run()
    assert (n, failed) == (1, 1) and errors == [f"Takeout/Google Photos/Trip/a.jpg: {AWAY}"] and usb.has() == was
    usb.comes()
    assert run() == (1, 0, []) and len([p for p in usb.has() if p.endswith("a.jpg")]) == 1


# ---------------------------------------------------------------- a folder that's named in Settings or in an account's options
LISTS = ("exclude_folders", "app_files_keep", "files_offsite", "movie_folders", "tv_folders", "book_folders", "audiobook_folders", "photo_folders")


def _load(monkeypatch, f):
    """A settings file's settings, on a NAS that has none of its own for them yet."""
    from nasby import config, configbackup, db
    with db.connect() as c:
        for key in f["settings"]:
            c.execute("DELETE FROM settings WHERE key = %s", (key,))
            monkeypatch.setattr(config, config.SETTINGS[key][0], config.SETTINGS[key][1]([] if key in LISTS else ""))
        configbackup.apply(c, f, parts=("settings",))
        config.refresh(c, max_age=0)


def test_the_folder_left_out_is_the_one_thats_named_and_not_its_neighbour(cl, monkeypatch):  # noqa: F811
    """Leaving out "Old ", by a tap on its name in Settings, left out "Old": the next scan forgot everything it knew of that
    folder's files, and "Old " stayed in the index."""
    one, two = _known("Old/one.jpg"), _known("Old /two.jpg")
    _run("DELETE FROM suggestions")
    before = _about(one)
    assert _set(cl, monkeypatch, exclude_folders=["Old "]) == ["Old "] == cl.get("/api/storage").json()["exclude_folders"]
    _scan()
    assert _paths() == {"Old/one.jpg": one} and _about(one) == before and _rows("SELECT 1 FROM items WHERE id = %s", two) == []
    # The page sends its list again with every Save, and by then the folder may be away (its drive unplugged)
    os.rename(_full("Old "), _full("Away"))
    assert _set(cl, monkeypatch, exclude_folders=["Old ", "Downloads "]) == ["Old ", "Downloads"]            # there's none called "Downloads "
    _scan()
    assert _at("Old/one.jpg") == one and _about(one) == before and _at("Away/two.jpg")
    # what's typed is tidied, as it was
    assert _set(cl, monkeypatch, exclude_folders=[" Old /", "/Downloads/", "Backups\\Old laptop ", "../etc", "Downloads", " "]) == [
        "Old", "Downloads", "Backups/Old laptop"]


@pytest.mark.parametrize("key", [*LISTS, "inbox_folder", "music_folder", "recordings_folder", "homes_folder"])
def test_every_setting_that_names_a_folder_keeps_its_name_to_the_letter(cl, monkeypatch, key):  # noqa: F811
    """So did the app folders that are indexed anyway, the folders copied off-site, the Library's, the photo folders, the inbox,
    the music, the recordings and everybody's private folders."""
    names = ["Pics ", " Pics", "Pics", "My/Pics ", "My /Pics", "My\\Pics"]
    if key == "photo_folders":                              # a name, which counts wherever a folder is called that
        names = ["Pics ", " Pics", "Pics", "My\\Pics"]
        _known("Family/Pics /a.jpg"), _known("Family/ Pics/b.jpg")
    else:
        for name in names:
            os.makedirs(_full(name))
    made, one = os.listdir(_full("")), key not in LISTS

    def as_sent():
        for name in names if one else [[n] for n in names]:
            assert _set(cl, monkeypatch, **{key: name}) == name
        if not one:
            assert _set(cl, monkeypatch, **{key: names}) == names
            assert _set(cl, monkeypatch, **{key: ["Pics ", "Not there "]}) == ["Pics ", "Not there"]
    as_sent()
    # saved already, and away now
    if one:
        assert _set(cl, monkeypatch, **{key: "Pics "}) == "Pics "
    for name in made:
        os.rename(_full(name), _full(f"away-{name}"))
    if key == "photo_folders":
        _run("DELETE FROM items")
    saved = "Pics " if one else ["Pics ", "Not there"]
    assert _set(cl, monkeypatch, **{key: saved}) == saved
    # read back from the settings file, on this NAS or another one
    from nasby import config, configbackup, db
    with db.connect() as c:
        f = configbackup.gather(c)[0]["settings"]
    _load(monkeypatch, {"settings": {key: f[key]}})
    assert config.current(key) == saved
    # and typed, with none called that
    assert _set(cl, monkeypatch, **{key: "Other " if one else ["Other "]}) == ("Other" if one else ["Other"])


@pytest.mark.parametrize("key", ["photo_folders", "movie_folders", "tv_folders", "book_folders", "audiobook_folders"])
def test_a_name_that_ends_with_a_space_stays_that_on_the_webs_one_line(cl, monkeypatch, key):  # noqa: F811
    """The web's page has these lists on one line, with a comma and a space between the folders, and sends it with every Save."""
    for name in ("Pics ", "Pics", "Shows"):
        os.makedirs(_full(name))
    line = "Shows, Pics , Films"
    assert _set(cl, monkeypatch, **{key: line}) == ["Shows", "Pics ", "Films"]
    os.rename(_full("Pics "), _full("Away"))
    assert _set(cl, monkeypatch, **{key: line}) == ["Shows", "Pics ", "Films"]
    assert _set(cl, monkeypatch, **{key: "Pics , Shows ,Films , "}) == ["Pics ", "Shows", "Films"]
    assert _set(cl, monkeypatch, **{key: "Pics ,Shows"}) == ["Pics ", "Shows"]
    assert _set(cl, monkeypatch, **{key: "Pics "}) == ["Pics "]                          # one folder has no comma beside it
    assert _set(cl, monkeypatch, **{key: "Shows, Pics"}) == ["Shows", "Pics"]
    assert _set(cl, monkeypatch, **{key: "Shows, Pics "}) == ["Shows", "Pics"]


def test_what_an_admin_saves_or_downloads_keeps_the_names_to_the_letter(cl, monkeypatch):  # noqa: F811
    """An Admin isn't told of a locked folder, and what isn't told stays in the list when they save it. The list was put
    together from the names then, without the spaces. So was the one in an Admin's settings file."""
    from test_accounts_admin import _lock
    from test_last_look_eyes2 import _account
    boss = _account(cl, "Kim", "admin")
    for name in ("Old ", "Old", "Shut", "Pics ", "Pics"):
        os.makedirs(_full(name))
    keys = {"exclude_folders": ["Shut/tmp", "Old "], "movie_folders": ["Pics ", "Shut/Films"]}
    assert _set(cl, monkeypatch, **keys) == list(keys.values())
    _lock("Shut")
    told = boss.get("/api/settings").json()["values"]
    assert (told["exclude_folders"], told["movie_folders"]) == (["Old "], ["Pics "])
    owners = lambda: [cl.get("/api/settings").json()["values"][k] for k in keys]
    # the pages send what they have: a list, or one line
    assert boss.put("/api/settings", json={"exclude_folders": ["Old "], "movie_folders": "Pics "}).status_code == 200
    assert owners() == list(keys.values())
    assert boss.put("/api/settings", json={"exclude_folders": ["Old ", "New"], "movie_folders": "Pics , Films"}).status_code == 200
    assert owners() == [["Shut/tmp", "Old ", "New"], ["Pics ", "Shut/Films", "Films"]]
    f = boss.post("/api/config-backup/export", json={}).json()
    assert "Shut" not in json.dumps(f)
    _load(monkeypatch, {"settings": {k: f["settings"][k] for k in keys}})
    assert owners() == [["Old ", "New"], ["Pics ", "Films"]]


def test_a_folder_that_goes_along_with_a_move_keeps_its_name_to_the_letter(cl, monkeypatch):  # noqa: F811
    """What's left out goes along when a folder it's in is renamed. A name with a backslash was read back as two folders."""
    one = _known("Box/a/b/c.jpg")
    for name in ("Box/a\\b", "Box/Old "):
        os.makedirs(_full(name))
    assert _set(cl, monkeypatch, exclude_folders=["Box/a\\b", "Box/Old "]) == ["Box/a\\b", "Box/Old "]
    assert cl.post("/api/fs/rename", json={"path": "Box", "name": "Crate"}).status_code == 200
    assert cl.get("/api/settings").json()["values"]["exclude_folders"] == ["Crate/a\\b", "Crate/Old "]
    _scan()
    assert _paths() == {"Crate/a/b/c.jpg": one}


def test_private_folders_stay_private_whatever_ends_their_folders_name(cl, monkeypatch):  # noqa: F811
    """Whether the private folders can be somewhere else was asked of a tidied name: "Users " was taken for "Users", where they
    are, and nothing was said."""
    from test_last_look_eyes2 import _account
    _account(cl, "Ann")
    _known("Users/Ann/diary.jpg")
    os.makedirs(_full("Users "))
    from nasby import config
    monkeypatch.setattr(config, "HOMES_FOLDER", config.HOMES_FOLDER)
    r = cl.put("/api/settings", json={"homes_folder": "Users "})
    assert r.status_code == 409 and r.json()["detail"].startswith("Ann has files in Users,"), r.text
    os.rmdir(_full("Users "))
    # everything in it goes along to a folder of such a name, and Settings can be saved after that
    os.makedirs(_full("Mine "))
    assert cl.post("/api/fs/move", json={"folders": ["Users"], "to": "Mine "}).json() == {"moved": 1, "errors": []}
    assert _at("Mine /Users/Ann/diary.jpg") and cl.get("/api/settings").json()["values"]["homes_folder"] == "Mine /Users"
    os.rename(_full("Mine "), _full("Away"))
    assert _set(cl, monkeypatch, homes_folder="Mine /Users") == "Mine /Users"


def test_the_copy_that_comes_back_is_of_the_folder_thats_chosen(cl, monkeypatch):  # noqa: F811
    """With "Old" and "Old " both copied off-site, "Old " chosen under Put back brought the copy of "Old"."""
    from nasby import offsite_files
    asked = []
    monkeypatch.setattr(offsite_files, "configured", lambda: True)
    monkeypatch.setattr(offsite_files, "_begun", lambda c, one: asked.append((one["folder"], one["to"].split("/", 2)[2])) or {"to": "under way"})
    for name in ("Old", "Old "):
        os.makedirs(_full(name))
    assert _set(cl, monkeypatch, files_offsite=["Old", "Old "]) == ["Old", "Old "]
    for sent in ("Old ", "Old", " /Old/ "):
        assert cl.post("/api/offsite/files/restore", json={"folder": sent}).json() == {"ok": True, "to": "under way"}
    assert asked == [("Old ", "Old "), ("Old", "Old"), ("Old", "Old")]
    assert _set(cl, monkeypatch, files_offsite=["Old "]) == ["Old "] and cl.post("/api/offsite/files/restore", json={"folder": "Old"}).status_code == 400


def test_the_inbox_is_the_one_thats_named(cl, monkeypatch, tmp_path_factory):  # noqa: F811
    """With an inbox called "In ", the files in "In" were taken for what waits in it, and what was sent to it went there."""
    from PIL import Image
    from nasby import intake, phone
    monkeypatch.setenv("CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
    os.makedirs(_full("In")), os.makedirs(_full("In "))
    assert _set(cl, monkeypatch, inbox_folder="In ") == "In "
    assert intake.inbox_rel() == "In " and phone._default_folder({"role": "owner", "id": 1}) == "In "
    photo = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(photo, "JPEG")
    page = cl.post("/api/capture/page", content=photo.getvalue(), headers={"Content-Type": "image/jpeg"}).json()["id"]
    r = cl.post("/api/capture/save", json={"pages": [{"id": page, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}], "name": "Bill"})
    assert r.status_code == 200, r.text
    assert (r.json()["path"], r.json()["inbox"]) == ("In /Bill.pdf", True)


def test_what_was_left_out_already_stays_that_when_a_volume_is_added(cl, monkeypatch, tmp_path_factory):  # noqa: F811
    """The main folder is a part of the volume that's added, and so that part is left out by itself: the list was saved without the spaces."""
    from nasby import config, storage
    state = tmp_path_factory.mktemp("state")
    (state / "storage").mkdir()
    (state / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    (state / "storage" / "mountinfo").write_text("22 1 179:1 / / rw - ext4 /dev/mmcblk0p1 rw\n40 22 0:40 / /volume2 rw - btrfs /dev/sdb1 rw\n"
                                                 "41 22 0:41 /@home /home rw - btrfs /dev/sdb1 rw\n")
    monkeypatch.setattr(storage, "STATE_DIR", str(state))
    monkeypatch.setenv("NAS_ROOT", "/home/me")
    os.makedirs(_full("Old ")), os.makedirs(_full("Old"))
    assert _set(cl, monkeypatch, exclude_folders=["Old "]) == ["Old "]
    r = cl.post("/api/storage/drives", json={"drives": [{"path": "/volume2", "name": "Two"}]})
    assert r.status_code == 200, r.text
    assert cl.get("/api/settings").json()["values"]["exclude_folders"] == ["Old ", "Two/@home/me"] == config.EXCLUDE_FOLDERS


def test_photos_and_duplicates_leave_out_the_folder_thats_named(cl):  # noqa: F811
    """The folders an account leaves out of Photos, and those that never count as copies (its backups), were tidied too: "Pics "
    was left out as "Pics", so its files could be cleaned up as copies, and the ones in "Pics" weren't copies of anything."""
    for rel in ("Pics/a.jpg", "Pics /b.jpg", "Else/c.jpg"):
        _known(rel)
    _run("UPDATE items SET hash = 'same', size = 10, sensitive = false, status = 'done'")

    def shown(**more):
        return sorted(p["name"] for p in cl.get("/api/photos/nas", params=more).json()["items"])

    def copies():
        return [sorted(f["path"] for f in g["files"]) for g in cl.get("/api/duplicates").json()["groups"]]
    assert shown() == ["a.jpg", "b.jpg", "c.jpg"] and copies() == [["Else/c.jpg", "Pics /b.jpg", "Pics/a.jpg"]]
    r = cl.put("/api/prefs", json={"photos.exclude": ["Pics "], "dupes.exclude": ["Pics ", "Not there "]})
    assert r.status_code == 200, r.text
    assert (r.json()["prefs"]["photos.exclude"], r.json()["prefs"]["dupes.exclude"]) == (["Pics "], ["Pics ", "Not there"])
    assert shown(exclude="Pics ") == ["a.jpg", "c.jpg"] and copies() == [["Else/c.jpg", "Pics/a.jpg"]]
    # sent again when the folder is away: by the web's form, or by the owner for somebody else's account
    os.rename(_full("Pics "), _full("Away"))
    assert cl.put("/api/prefs", json={"dupes.exclude": ["Pics ", "/Pics/ "]}).json()["prefs"]["dupes.exclude"] == ["Pics ", "/Pics/"]
    assert cl.put("/api/prefs", json={"photos.exclude": ["Pics  "]}).json()["prefs"]["photos.exclude"] == ["Pics"]            # typed


def test_the_folder_an_account_starts_in_stays_the_one_thats_named(cl):  # noqa: F811
    """So does the one folder that an option names: the space at its end was gone at the next Save after its drive had been unplugged."""
    from test_last_look_eyes2 import _account
    _account(cl, "Ann")
    uid = _rows("SELECT id FROM users WHERE name = 'Ann'")[0]["id"]
    os.makedirs(_full("Pics ")), os.makedirs(_full("Pics"))
    page = {"browse.start": "Pics ", "ask.scope": "Pics ", "scan.folder": "Pics ", "photos.exclude": ["Pics "], "dupes.exclude": ["Pics "]}
    theirs = lambda: {k: cl.put(f"/api/accounts/{uid}/prefs", json={"prefs": page}).json()["prefs"][k] for k in page}
    own = lambda: {k: cl.put("/api/prefs", json=page).json()["prefs"][k] for k in page}
    assert own() == theirs() == page
    os.rename(_full("Pics "), _full("Away"))
    assert own() == theirs() == page
    assert cl.put("/api/prefs", json={"browse.start": "Else "}).json()["prefs"]["browse.start"] == "Else"


def test_a_cloud_drive_is_copied_into_the_folder_thats_named(cl, monkeypatch):  # noqa: F811
    from nasby import cloud
    os.makedirs(_full("Pics ")), os.makedirs(_full("Pics"))
    for name, sent in (("One", "Pics "), ("Two", "Pics /Two "), ("Three", " Else\\Three/")):
        assert cl.post("/api/cloud", json={"name": name, "type": "drive", "token": TOKEN, "dest": sent}).status_code == 200

    def rclone(args, conf, timeout):
        with open(os.path.join(args[2], "came.txt"), "w") as f:
            f.write("x")
        return subprocess.CompletedProcess(args, 0, "", "INFO  : came.txt: Copied (new)")
    monkeypatch.setattr(cloud, "_rclone", rclone)
    assert [d["dest"] for d in cl.get("/api/connections").json()["cloud"]] == ["Pics ", "Pics /Two", "Else/Three"]
    assert _round("cloud") == 3 and _files() == ["Else/Three/came.txt", "Pics /Two/came.txt", "Pics /came.txt"]


# ---------------------------------------------------------------- a main folder that's locked, and what still wrote into it
SHUT = "The main folder isn't there right now. If it's encrypted, it has to be unlocked first"


@pytest.fixture()
def locked_main(cl, monkeypatch, tmp_path_factory):  # noqa: F811
    """The main folder is encrypted and not unlocked: an empty folder but for the drive that's added, and Nasby is on hold with that."""
    from nasby import changes, db, storage
    monkeypatch.setattr(storage, "_is_mounted", lambda full: True)
    _write(f"{DISK}/here.txt")
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volume2", "name": DISK}]))
    for n in range(25):
        _known(f"Docs/{n}.txt")
    _run("UPDATE items SET added_at = now() - interval '1 day'")
    aside = tmp_path_factory.mktemp("unlocked")
    for name in os.listdir(_full("")):
        if name != DISK and not name.startswith("."):
            shutil.move(_full(name), str(aside / name))
    _scan()
    with db.connect() as c:
        assert changes.held(c)["by"] == "main"
    return cl


def test_nothing_is_put_back_from_off_site_into_a_locked_main_folder(locked_main, monkeypatch):
    from nasby import config, offsite, offsite_files

    def rclone(args, timeout=0):
        if args[0] == "copy":
            os.makedirs(args[2], exist_ok=True)
            with open(os.path.join(args[2], "a.txt"), "w") as f:
                f.write("x")
        return ""
    monkeypatch.setattr(offsite, "_rclone", rclone)
    monkeypatch.setattr(offsite_files, "configured", lambda: True)
    monkeypatch.setattr(config, "FILES_OFFSITE", ["Docs"])
    r = locked_main.post("/api/offsite/files/restore", json={"folder": "Docs"})
    assert (r.status_code, r.json()["detail"]) == (409, SHUT)
    assert not os.path.exists(_full("_restored"))


def test_an_import_doesnt_start_while_the_main_folder_is_locked(locked_main):
    import zipfile
    with zipfile.ZipFile(_full(f"{DISK}/Docs.zip"), "w") as z:
        z.writestr("Takeout/Drive/plan.txt", b"a plan")
    r = locked_main.post("/api/import", json={"paths": [f"{DISK}/Docs.zip"]})
    assert (r.status_code, r.json().get("detail")) == (409, SHUT)
    assert not os.path.exists(_full("Imports"))


# ---------------------------------------------------------------- a drive inside a chosen folder that isn't connected, and the copy off-site
def _copy_of(monkeypatch, chosen: list[str]) -> list[list[str]]:
    """Makes the night's copy of these folders, and hands back what rclone was asked to do."""
    from nasby import config, db, offsite, offsite_files
    calls: list[list[str]] = []
    monkeypatch.setattr(offsite, "_rclone", lambda args, timeout=0: calls.append(args) or "")
    monkeypatch.setattr(config, "FILES_OFFSITE", chosen)
    with db.connect() as c:                             # the copy there is known to be of these folders, so it's kept in step with them
        db.set_state(c, "files_offsite_other", json.dumps({"known": chosen, "asked": {}, "first": {}, "kept": {}}))
    for f in offsite_files.folders():
        offsite_files._copied(None, f, "2026-12-27")
    return calls


def test_what_a_drive_inside_a_chosen_folder_has_off_site_stays_while_the_drive_is_away(cl, monkeypatch):  # noqa: F811
    from nasby import db, storage
    _write("Media/here.txt")
    os.makedirs(_full("Media/usb[1]"))                  # what the drive leaves behind: an empty folder
    with db.connect() as c:                             # as a scan notes it while the drive is there
        db.set_state(c, "mounts_inside", json.dumps({"Media/usb[1]": "2026-12-26T03:00:00+00:00"}))
    monkeypatch.setattr(storage, "_is_mounted", lambda full: False)
    (away,) = _copy_of(monkeypatch, ["Media"])
    assert "/usb\\[1\\]/**" in away and "--delete-excluded" not in away
    monkeypatch.setattr(storage, "_is_mounted", lambda full: True)
    (back,) = _copy_of(monkeypatch, ["Media"])
    assert "/usb\\[1\\]/**" not in back and "--delete-excluded" in back
    # A chosen folder that's all on that drive isn't copied at all, whatever has landed in the folder underneath
    monkeypatch.setattr(storage, "_is_mounted", lambda full: False)
    _write("Media/usb[1]/landed.txt")
    assert _copy_of(monkeypatch, ["Media/usb[1]"]) == []


def test_a_folder_that_came_up_empty_keeps_its_copy_off_site(cl, monkeypatch):  # noqa: F811
    from nasby import db
    _write("Media/here.txt")
    os.makedirs(_full("Media/vault"))
    with db.connect() as c:                             # as the first scan after a start notes it
        db.set_state(c, "folders_empty", json.dumps({"Media/vault": "2026-12-27T03:00:00+00:00"}))
    (args,) = _copy_of(monkeypatch, ["Media"])
    assert "/vault/**" in args
    _write("Media/vault/back.txt")
    (args,) = _copy_of(monkeypatch, ["Media"])
    assert "/vault/**" not in args


# ---------------------------------------------------------------- a folder that's locked while something is on its way into it
def _lock_folder(folder: str) -> None:
    """What locking a folder does, at the moment a test asks for it."""
    from nasby import db, locked
    with db.connect() as c:
        locked._change(c, lambda now: {*now, folder})
        locked.forget(c, folder)


def _listed(folder: str) -> list[str]:
    from nasby import db
    with db.connect() as c:
        return [r["path"] for r in c.execute("SELECT path FROM items WHERE path LIKE %s", (f"{folder}/%",))]


@pytest.mark.parametrize("what", ["folder", "file"])
def test_what_arrives_in_a_folder_that_was_locked_on_the_way_isnt_listed(cl, monkeypatch, what):  # noqa: F811
    from nasby import organize
    _write("Papers/passport.txt")
    os.makedirs(_full("Vault"))
    _scan()
    iid = _at("Papers/passport.txt")
    real = organize._record

    def record(conn, m, *args, **kwargs):               # it has arrived, and the folder is locked before that's written down
        _lock_folder("Vault")
        return real(conn, m, *args, **kwargs)
    monkeypatch.setattr(organize, "_record", record)
    body = {"folders": ["Papers"]} if what == "folder" else {"item_ids": [iid]}
    assert cl.post("/api/fs/move", json={**body, "to": "Vault"}).json() == {"moved": 1, "errors": []}
    assert os.path.isfile(_full("Vault/Papers/passport.txt" if what == "folder" else "Vault/passport.txt"))
    assert _listed("Vault") == []
    from nasby import db
    with db.connect() as c:                             # History keeps its line, for when the folder is open, and Undo goes by that
        assert [(m["to_path"], m["undone_at"]) for m in c.execute("SELECT * FROM moves")] == [("Vault/Papers" if what == "folder" else "Vault/passport.txt", None)]


@pytest.mark.parametrize("how", ["split", "save"])
def test_a_pdf_made_in_a_folder_that_was_locked_meanwhile_isnt_listed(cl, monkeypatch, how):  # noqa: F811
    import pikepdf
    from nasby import pdf_tools
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(200, 200))
    pdf.add_blank_page(page_size=(200, 200))
    os.makedirs(_full("Vault"))
    pdf.save(_full("Vault/passport.pdf"))
    _scan()
    iid = _at("Vault/passport.pdf")
    name, real, written = "_write" if how == "split" else "save_new", None, []
    real = getattr(pdf_tools, name)

    def write(*args):                                   # the folder is locked as the last of it is written
        out = real(*args)
        written.append(out)
        if len(written) == (2 if how == "split" else 1):
            _lock_folder("Vault")
        return out
    monkeypatch.setattr(pdf_tools, name, write)
    body = {"item": iid, "every": 1} if how == "split" else {"pages": [{"item": iid, "page": 0}], "name": "copy"}
    r = cl.post(f"/api/pdf/{how}", json=body)
    assert r.status_code == 200 and _listed("Vault") == [], r.text


def test_an_automation_files_into_a_locked_folder_one_after_the_other(cl):  # noqa: F811
    """One that moves files by itself may go on filing into a folder that's locked by now. What it files there is off the lists at
    once, and the ones after it have their turn in the same round."""
    from nasby import automations, db
    os.makedirs(_full("Vault"))
    for n in ("one", "two"):
        _write(f"Post/{n} bill.txt")
    _scan()
    _run("UPDATE items SET status = 'done'")
    _lock_folder("Vault")
    a = cl.post("/api/automations", json={"name": "Bills", "match": {"field": "name", "pattern": "bill"}, "actions": {"folder": "Vault"}}).json()["id"]
    cl.post(f"/api/automations/{a}/existing")
    with db.connect() as c:
        assert automations.next_batch(c) == 2 and automations.next_batch(c) == 0
    assert _files() == ["Vault/one bill.txt", "Vault/two bill.txt"] and _paths() == {}
    # Which goes first is up to the disk: files are numbered in the order it lists them
    assert sorted(r["to_path"] for r in _rows("SELECT to_path FROM moves")) == ["Vault/one bill.txt", "Vault/two bill.txt"]


def test_a_pdf_of_yours_among_a_programs_files_is_read_again_when_its_changed(cl, monkeypatch):  # noqa: F811
    """One that you did something with stays in the index among a program's files, which scans pass by. Nothing but the saving
    itself says that it's another file by now."""
    import pikepdf
    from nasby import config
    monkeypatch.setattr(config, "APP_FILES", False)
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(200, 200))
    pdf.add_blank_page(page_size=(200, 200))
    _write("code/env/pyvenv.cfg")
    pdf.save(_full("code/env/manual.pdf"))
    _scan()
    iid = _at("code/env/manual.pdf")
    _run("UPDATE items SET locked = true, status = 'done' WHERE id = %s", iid)
    monkeypatch.setattr(config, "APP_FILES", True)
    _scan()
    assert _paths() == {"code/env/manual.pdf": iid}
    r = cl.post("/api/pdf/save", json={"pages": [{"item": iid, "page": 0}], "replace": iid})
    assert r.status_code == 200 and r.json()["id"] == iid, r.text
    row, = _rows("SELECT size, status FROM items WHERE id = %s", iid)
    assert (row["size"], row["status"]) == (os.path.getsize(_full("code/env/manual.pdf")), "new")


# ---------------------------------------------------------------- another disk in a drive's place, and the inbox's container
STICK = "X15Disk"


@pytest.fixture()
def stick(cl, monkeypatch, tmp_path):  # noqa: F811
    """A USB stick that was added in Drives & folders, as test_fixes_y3.py has it. With .swapped() somebody else's is in its socket."""
    import test_fixes_x15
    from nasby import config, storage
    from test_fixes_y3 import _another_stick, _stick
    monkeypatch.setattr(test_fixes_x15, "NAS", config.DATA_ROOT)
    (tmp_path / "state" / "storage").mkdir(parents=True)
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path / "state"))
    disk = _stick(cl, monkeypatch, tmp_path)
    disk.state, disk.swapped = tmp_path / "state", lambda: _another_stick(disk, tmp_path)
    return disk


def _in_container(m, name, state):
    """From here on it's this container's process, with what docker-compose.yml lets it see of the state folder."""
    import yaml
    from nasby import storage
    from test_fixes_y3 import _only_read
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "docker-compose.yml"), encoding="utf-8") as f:
        mounts = [v for v in yaml.safe_load(f)["services"][name]["volumes"] if v.removesuffix(":ro").endswith(":/state")]
    if not mounts:
        m.setattr(storage, "STATE_DIR", str(state) + "/none")
    elif mounts[0].endswith(":ro"):
        _only_read(m, state)


def _on_it():
    return [p for p in _files() if p.startswith(STICK + "/")]


def _cloud_to(cl, monkeypatch, dest):  # noqa: F811
    from nasby import cloud
    assert cl.post("/api/cloud", json={"name": "One", "type": "drive", "token": TOKEN, "dest": dest}).status_code == 200

    def rclone(args, conf, timeout):
        with open(os.path.join(args[2], "private.pdf"), "w") as f:
            f.write("x")
        return subprocess.CompletedProcess(args, 0, "", "INFO  : private.pdf: Copied (new)")
    monkeypatch.setattr(cloud, "_rclone", rclone)


@pytest.mark.parametrize("way", ["cloud", "mail", "inbox", "filing"])
def test_nothing_of_yours_goes_onto_somebody_elses_stick_by_itself(cl, stick, monkeypatch, way):  # noqa: F811
    """The pages said "not connected", as another stick was in the drive's socket. The container that copies cloud drives, saves
    the emails' attachments and files the inbox couldn't see which stick it was, and put them onto that one."""
    from nasby import config, db, intake, mail, storage
    from test_intake import FakeIMAP, _mail
    monkeypatch.setattr(config, "OCR_INBOX", False)
    monkeypatch.setattr(intake, "SETTLE_SECONDS", 0)
    if way == "cloud":
        _cloud_to(cl, monkeypatch, STICK + "/Cloud")
        go = lambda: _round("cloud")
    elif way == "filing":
        monkeypatch.setattr(config, "AUTO_FILE", True)
        monkeypatch.setattr(config, "INBOX_FOLDER", "In")
        one = _known("In/bill.pdf")
        _run("DELETE FROM suggestions")
        _run("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'In/bill.pdf', %s, 0.95)", one, STICK + "/Bills/bill.pdf")
        go = lambda: _round("filing")
    else:
        for k, v in {"MAIL_ENABLED": True, "MAIL_HOST": "imap.test", "MAIL_USER": "u", "MAIL_PASSWORD": "p", "MAIL_FOLDER": "INBOX", "MAIL_ONLY_UNREAD": True,
                     "MAIL_FROM": [], "MAIL_AFTER": "read"}.items():
            monkeypatch.setattr(config, k, v)
        assert _set(cl, monkeypatch, inbox_folder=STICK + "/In") == STICK + "/In"
        box = FakeIMAP([_mail("Pat <pat@example.com>", "Bill", [("bill.pdf", b"%PDF-1.7 a bill", "application/pdf")])])

        def go():
            if way == "inbox":
                return _round("inbox")
            with db.connect() as c:
                return mail.run(c, client=box)
    stick.swapped()
    if way == "inbox":
        _write(STICK + "/In/theirs.pdf")
    before, known = _on_it(), _paths()
    assert cl.get("/api/storage").json()["offline"] == [STICK]
    _in_container(monkeypatch, "intake", stick.state)
    go()
    assert _on_it() == before and _paths() == known


def test_a_drive_isnt_said_to_be_away_while_its_only_not_known_yet(cl, stick, monkeypatch):  # noqa: F811
    """Right after a start it takes the health service a moment to say which disks are there. What copies cloud drives and fetches
    emails waits for that, or it would say "not connected" and only try again in a few hours. Where nobody looks, as drive
    health is off, it goes on after three minutes. And what goes elsewhere doesn't wait for a drive at all."""
    from nasby import cloud, config, db, intake, storage
    monkeypatch.setattr(config, "MAIL_ENABLED", True)
    _cloud_to(cl, monkeypatch, STICK + "/Cloud")
    monkeypatch.setattr(storage, "_BORN", time.time() + 5)
    monkeypatch.setattr(storage, "_asked", 0.0)
    _in_container(monkeypatch, "intake", stick.state)
    _set(cl, monkeypatch, inbox_folder=STICK + "/In")
    with db.connect() as c:
        config.refresh(c, max_age=0)
        db.set_state(c, "cloud_requested", "1")
        assert not cloud.due(c) and not intake.mail_due(c, 0)
        assert db.get_state(c, "look_wanted") == "1"                    # the web app asks for the look: this one may only read there
        _set(cl, monkeypatch, inbox_folder="In")
        config.refresh(c, max_age=0)
        assert intake.mail_due(c, 0) and not intake.mail_due(c, time.time() + 60)
        _set(cl, monkeypatch, inbox_folder=STICK + "/In")
        config.refresh(c, max_age=0)
        monkeypatch.setattr(storage, "_asked", time.monotonic() - storage.LOOK_WAIT - 1)
        assert cloud.due(c) and intake.mail_due(c, 0) and storage.offline(c) == []
    assert _round("cloud") == 1 and STICK + "/Cloud/private.pdf" in _on_it()


def test_drives_the_inboxs_scan_passed_by_are_looked_at_again_soon(cl, stick, monkeypatch):  # noqa: F811
    """It lists what's in the inbox while it isn't known yet which disks are there, and until a full scan says that they are,
    nothing on them is read."""
    from nasby import db, scanner, storage
    _write("In/a.txt")
    monkeypatch.setattr(storage, "_BORN", time.time() + 5)
    monkeypatch.setattr(storage, "_asked", 0.0)
    monkeypatch.setattr(storage.time, "sleep", lambda seconds: None)
    with db.connect() as c:
        db.set_state(c, "scan_requested", "0")
        scanner.scan(c, sub="In")
        assert db.get_state(c, "volumes_away") == json.dumps([STICK]) and db.get_state(c, "scan_requested") == "1"
