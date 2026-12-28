"""What is checked on the disk and kept of books, forms and mail: the copies Duplicates and Clean-up set aside, the
bit-rot check, "Check every PDF", the mailbox, Immich's photos and PDF forms (routes/duplicates.py, integrity.py,
routes/items.py, mail.py, media_text.py, pdf_forms.py). Each test here failed before its fix, but for a few that hold on to
what was right already."""
import errno
import hashlib
import imaplib
import io
import json
import os
import re
from datetime import datetime, timedelta
from stat import S_ISREG

import pytest

from conftest import add_addons, client, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own and nothing kept from the test before."""
    reset_db()
    t = client(addons=())
    from onenas import config, integrity, memo
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    monkeypatch.setattr(config, "INTEGRITY_DAYS", 30)
    memo.forget()
    integrity._silent.clear()                               # which drives didn't answer a moment ago
    yield t
    memo.forget()


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=b"x", days=0, **cols):
    """A file on disk and in the index, read already (with its checksum), first seen `days` ago. Its id."""
    from onenas import db, extract, scanner
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("""UPDATE items SET status = 'done', hash = %s, seen_at = now() - interval '1 minute',
                     added_at = now() - make_interval(days => %s) WHERE id = %s""", (extract.file_hash(_full(rel), len(body)), days, i))
        for k, v in cols.items():
            c.execute(f"UPDATE items SET {k} = %s WHERE id = %s", (v, i))
    return i


def _rows(sql, *a):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, a)]


def _item(i):
    return _rows("SELECT * FROM items WHERE id = %s", i)[0]


def _read(rel):
    """What's in a file at its place; None when it isn't there any more."""
    try:
        with open(_full(rel), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _rot(rel, body=None):
    """What a failing disk does to a file: other contents, the same size and the same date."""
    st = os.stat(_full(rel))
    with open(_full(rel), "r+b") as f:
        f.write(body if body is not None else b"\0" * (st.st_size // 2))
    os.utime(_full(rel), ns=(st.st_atime_ns, st.st_mtime_ns))


# ---------------------------------------------------------------- the copy that stays is read before the other one goes
ROADS = ("duplicates", "folders", "cleanup", "similar")     # the four places where a file is set aside because another like it stays
DEED = b"\xff\xd8 the deed of the house, page by page " * 400
STAYS, GOES = "Docs/deed.jpg", "Backup/deed.jpg"


def _aside(cl, road, keep, goes):
    """Asks for the file `goes` to be set aside while `keep` stays, as one of those places does. How many were moved,
    and what is said about the ones that weren't."""
    a, b = (_rows("SELECT id FROM items WHERE path = %s", rel)[0]["id"] for rel in (keep, goes))
    url, body = {"duplicates": ("/api/duplicates/resolve", {"keep_id": a, "remove_ids": [b]}),
                 "folders": ("/api/duplicates/folders/resolve", {"keep": os.path.dirname(keep), "remove": os.path.dirname(goes)}),
                 "cleanup": ("/api/cleanup/trash", {"ids": [b]}),
                 "similar": ("/api/similar/keep", {"keep": a, "remove": [b]})}[road]
    r = cl.post(url, json=body)
    d = r.json()
    assert r.status_code == 200, r.text
    return (len(d["moved"]) if "moved" in d else d["trashed"],
            "; ".join(f["error"] for f in d["failed"]) if "failed" in d else "; ".join(d["errors"]))


def _problems(cl):
    """What Status lists under the bit-rot check: each file, and whether it's one that can't be read."""
    return [(g["path"], g["unreadable"]) for g in cl.get("/api/integrity").json()["issues"]]


@pytest.mark.parametrize("road", ROADS)
def test_the_copy_that_stays_is_read_through_before_the_other_one_goes(cl, road):
    """Of the copy that stays only the first byte was read. One that had gone bad on the disk since Nasby read it,
    which the bit-rot check hadn't met yet (it comes by once in 30 days), stayed, and the good one went to the
    Trash, which empties itself."""
    _file(STAYS, DEED, days=10), _file(GOES, DEED, days=10)
    _rot(STAYS)
    n, said = _aside(cl, road, STAYS, GOES)
    assert _read(GOES) == DEED and n == 0, "the only good copy went to the Trash, and the damaged one is what's left"
    # it's said why, and where to settle it: Status has the problem from now on, as if the check had been by
    assert "the one that would stay may be damaged" in said and "Status" in said and _problems(cl) == [(STAYS, False)]
    if road != "cleanup":               # nor does the damaged one go as a copy of the good one (Clean-up doesn't list it any more)
        n, said = _aside(cl, road, GOES, STAYS)
        assert n == 0 and "it may be damaged" in said and _read(GOES) == DEED and os.path.isfile(_full(STAYS))


class _HalfThere(io.FileIO):
    """A file on a failing disk: it opens, its first 4 KB read, and after that the disk gives an error."""
    def readinto(self, into):
        if self.tell() >= 4096:
            raise OSError(errno.EIO, "Input/output error")
        return super().readinto(memoryview(into)[:4096 - self.tell()])

    def read(self, n=-1):
        got = bytearray(n if n and n > 0 else 1 << 20)
        return bytes(got[:self.readinto(got)])

    readall = read


def _gives_back_its_start_only(monkeypatch, rel):
    from onenas import extract, integrity
    from onenas.routes import duplicates

    def opened(path, mode="r", buffering=-1, *a, **k):
        if str(path) != _full(rel) or "b" not in mode:
            return open(path, mode, buffering, *a, **k)
        return _HalfThere(path, "r") if buffering == 0 else io.BufferedReader(_HalfThere(path, "r"))
    for m in (extract, integrity, duplicates):
        monkeypatch.setattr(m, "open", opened, raising=False)


@pytest.mark.parametrize("road", ROADS)
def test_nor_does_the_other_one_go_when_the_disk_gives_back_only_the_start_of_the_one_that_stays(cl, monkeypatch, road):
    _file(STAYS, DEED, days=10), _file(GOES, DEED, days=10)
    _gives_back_its_start_only(monkeypatch, STAYS)
    n, said = _aside(cl, road, STAYS, GOES)
    assert _read(GOES) == DEED and n == 0, "the only copy that can be read went to the Trash"
    assert "the one that would stay may be damaged" in said and _problems(cl) == [(STAYS, True)]


@pytest.mark.parametrize("road", ROADS)
def test_a_copy_that_isnt_one_any_more_stays_while_the_good_one_does(cl, road):
    """The other way round: the one that would go was changed without its date changing. That can be damage, and it
    can be an edit with a tool that keeps the date: then it's the only one of its kind, and the Trash empties itself."""
    _file(STAYS, DEED, days=10), _file(GOES, DEED, days=10)
    _rot(GOES, b"\xff\xd8 the deed, with a note in the margin")
    n, said = _aside(cl, road, STAYS, GOES)
    assert n == 0 and os.path.isfile(_full(GOES)) and "it may be damaged, so it isn't taken for a copy" in said
    assert _problems(cl) == [(GOES, False)] and _read(STAYS) == DEED


@pytest.mark.parametrize("road", ROADS)
def test_two_good_copies_are_cleared_as_before_and_each_file_is_read_once(cl, monkeypatch, road):
    """Thousands of small copies are cleared in one go: the one that stays isn't read again for each that goes."""
    _file(STAYS, DEED, days=10)
    for n in range(6):
        _file(f"Backup/deed {n}.jpg", DEED, days=10)
    read, real = [], hashlib.file_digest

    def file_digest(f, *a, **k):
        read.append(os.path.relpath(f.name, _full("")))
        return real(f, *a, **k)
    monkeypatch.setattr(hashlib, "file_digest", file_digest)
    ids = [r["id"] for r in _rows("SELECT id FROM items WHERE path LIKE 'Backup/%%' ORDER BY id")]
    keep = _rows("SELECT id FROM items WHERE path = %s", STAYS)[0]["id"]
    url, body = {"duplicates": ("/api/duplicates/resolve", {"keep_id": keep, "remove_ids": ids}),
                 "folders": ("/api/duplicates/folders/resolve", {"keep": "Docs", "remove": "Backup"}),
                 "cleanup": ("/api/cleanup/trash", {"ids": ids}),
                 "similar": ("/api/similar/keep", {"keep": keep, "remove": ids})}[road]
    d = cl.post(url, json=body).json()
    assert (len(d["moved"]) if "moved" in d else d["trashed"]) == 6 and not (d.get("failed") or d.get("errors")), d
    assert os.listdir(_full("Backup")) == [] and _read(STAYS) == DEED and _problems(cl) == []
    assert sorted(read) == sorted([STAYS, *(f"Backup/deed {n}.jpg" for n in range(6))]), read


def test_with_the_bitrot_check_off_the_good_copy_stays_all_the_same(cl, monkeypatch):
    """Nothing is written down for Status then, where the check's card says "off": the answer says by itself why."""
    from onenas import config
    _file(STAYS, DEED, days=10), _file(GOES, DEED, days=10)
    _rot(STAYS)
    monkeypatch.setattr(config, "INTEGRITY_DAYS", 0)
    n, said = _aside(cl, "duplicates", STAYS, GOES)
    assert n == 0 and _read(GOES) == DEED and said == "it isn't the same all the way through as the one that would stay, so it stays"
    assert _rows("SELECT 1 FROM integrity_issues") == []


SHOT, BLURRED = b"\xff\xd8 the sharp shot of the two " * 300, b"\xff\xd8 the same two, a moment later " * 300


@pytest.mark.parametrize("road", ["similar", "cleanup"])
def test_a_shot_isnt_cleared_for_a_better_one_that_went_bad(cl, monkeypatch, road):
    """Similar photos, and Clean-up's list of them: the one that stays is another file than the one that goes, so
    there's nothing to compare it with but what Nasby read in it. It's read again before the lesser shot goes."""
    look = {"phash": 0x0F0F0F0F0F0F0F0F, "px": 12_000_000}
    best, lesser = _file("Trip/IMG_1.jpg", SHOT, days=10, sharp=9.0, **look), _file("Trip/IMG_2.jpg", BLURRED, days=10, sharp=4.0, **look)
    ask = (lambda: cl.post("/api/similar/keep", json={"keep": best, "remove": [lesser]}).json()) if road == "similar" else \
          (lambda: cl.post("/api/cleanup/trash", json={"ids": [lesser], "similar": [lesser]}).json())
    said = lambda d: "; ".join(f["error"] for f in d["failed"]) if "failed" in d else "; ".join(d["errors"])
    _rot("Trip/IMG_1.jpg")
    d = ask()
    assert d["trashed"] == 0 and _read("Trip/IMG_2.jpg") == BLURRED, "the only shot that's whole went to the Trash"
    assert "the one that would stay may be damaged" in said(d) and _problems(cl) == [("Trip/IMG_1.jpg", False)]
    # put right from a backup, with its date kept: the bit-rot check sees that at its next look, and the lesser shot can go
    _rot("Trip/IMG_1.jpg", SHOT)
    from onenas import db, integrity
    with db.connect() as c:
        assert integrity.check_one(c, c.execute("SELECT id, path, size, mtime, hash FROM items WHERE id = %s", (best,)).fetchone()) == "ok"
    d = ask()
    assert d["trashed"] == 1 and not said(d) and _read("Trip/IMG_1.jpg") == SHOT and _read("Trip/IMG_2.jpg") is None


@pytest.mark.parametrize("road", ["similar", "cleanup"])
def test_nor_for_a_better_one_that_the_disk_doesnt_give_back(cl, monkeypatch, road):
    look = {"phash": 0x0F0F0F0F0F0F0F0F, "px": 12_000_000}
    best, lesser = _file("Trip/IMG_1.jpg", SHOT, days=10, sharp=9.0, **look), _file("Trip/IMG_2.jpg", BLURRED, days=10, sharp=4.0, **look)
    _gives_back_its_start_only(monkeypatch, "Trip/IMG_1.jpg")
    d = cl.post("/api/similar/keep", json={"keep": best, "remove": [lesser]}).json() if road == "similar" else \
        cl.post("/api/cleanup/trash", json={"ids": [lesser], "similar": [lesser]}).json()
    assert d["trashed"] == 0 and _read("Trip/IMG_2.jpg") == BLURRED, "the only shot that can be read went to the Trash"
    assert "the one that would stay may be damaged" in str(d) and _problems(cl) == [("Trip/IMG_1.jpg", True)]


# ---------------------------------------------------------------- a whole drive that gives nothing back
def _check(n=1):
    from onenas import db, integrity
    with db.connect() as c:
        return [integrity.run_batch(c) for _ in range(n)]


def _a_day_later(hours=25):
    """A day has gone by since the check last looked: by the files' own times, and by what it wrote down of drives."""
    from onenas import db, integrity
    integrity._silent.clear()                               # that a drive didn't answer is remembered for ten minutes
    with db.connect() as c:
        c.execute("UPDATE items SET verified_at = verified_at - %s, verify_tried = verify_tried - %s", (timedelta(hours=hours),) * 2)
        if noted := db.get_state(c, "integrity_silent"):
            earlier = lambda m: (datetime.fromisoformat(m[0]) - timedelta(hours=hours)).isoformat()
            db.set_state(c, "integrity_silent", re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+[+]00:00", earlier, noted))


def _alerts():
    from onenas import db, notify
    with db.connect() as c:
        return [(m[0], m[1], m[4]) for m in notify.alerts(c)]


def _drive_dies(monkeypatch, *folders, its_files_too=False):
    """The drives at these folders ("": the main folder's own) fail: their folders and files are listed and looked at as
    ever, and reading any of them gives an error. With its_files_too, so does looking at a file, as when the NAS doesn't
    have that in its memory any more. Undone by the one it gives back."""
    from onenas import extract, integrity, storage
    looks, dead = os.stat, True
    if storage.MOUNTS.startswith("/proc/"):                 # a disk goes by its number here, and not by what this computer has mounted
        monkeypatch.setattr(storage, "MOUNTS", "/nowhere")

    def on(path):
        rel = os.path.relpath(str(path), _full("")) if str(path).startswith(_full("")[:-1]) else ".."
        return "" if rel.split("/")[0] not in ("USB", "Vault") and not rel.startswith("..") else rel.split("/")[0]

    def stat(path, *a, **k):                                # each of them is a disk of its own
        st = looks(path, *a, **k)
        if its_files_too and dead and S_ISREG(st.st_mode) and on(path) in folders:
            raise OSError(errno.EIO, "Input/output error")
        extra = {"USB": 1, "Vault": 2}.get(on(path), 0) if isinstance(path, str) else 0
        return os.stat_result([*st[:2], st.st_dev + extra, *st[3:]], {"st_mtime": st.st_mtime, "st_mtime_ns": st.st_mtime_ns}) if extra else st

    def opened(path, *a, **k):
        if dead and on(path) in folders:
            raise OSError(errno.EIO, "Input/output error")
        return open(path, *a, **k)

    def back():
        nonlocal dead
        dead = False
    monkeypatch.setattr(os, "stat", stat)
    for m in (extract, integrity):
        monkeypatch.setattr(m, "open", opened, raising=False)
    return back


def _films(folder="USB", n=5):
    return [_file(f"{folder}/film{i}.mkv", b"a film %d" % i, days=90 - i) for i in range(n)]


def _said(cl):
    """Status' list of problems: of whole drives, and of files."""
    issues = cl.get("/api/integrity").json()["issues"]
    return [g["path"] for g in issues if g["item_id"] is None], [g["path"] for g in issues if g["item_id"] is not None]


def test_a_drive_that_gives_nothing_back_is_one_problem_and_one_alert(cl, monkeypatch):
    """Its folders still showed, and the check passed over its files without a word, day after day. They aren't damaged
    one by one, so none of them is a problem of its own: it's the drive."""
    films, will = _films(), _file("Docs/will.txt", b"my last will", days=60)
    back = _drive_dies(monkeypatch, "USB")
    assert _check(2) == [6, 0] and _item(will)["verified_at"]
    assert _said(cl) == ([], []) and _alerts() == []        # it can be over in an hour: a cable that's being changed
    _a_day_later()
    assert _check(2) == [5, 0]
    assert _said(cl) == (["Everything on “USB”"], []), "nothing on that drive could be read for two days, and Status said nothing"
    g, = cl.get("/api/integrity").json()["issues"]
    assert (g["item_id"], g["unreadable"], g["has_good_copy"], g["size"], g["drive"]) == (None, True, False, None, True)
    since = datetime.fromisoformat(g["found_at"])
    assert timedelta(hours=24) < datetime.now(since.tzinfo) - since < timedelta(hours=26)       # since when it's so, not since it's said
    (title, text, how), = _alerts()
    assert title == "A drive can't be read" and "“USB”" in text and "unplugged" in text and how == "high"
    # still so on the third day: the one problem, which was told
    _a_day_later()
    assert _check(2) == [5, 0] and _said(cl) == (["Everything on “USB”"], []) and _alerts() == []
    # and as soon as a file on it reads again it's over
    back()
    _a_day_later()
    assert _check(2) == [5, 0] and _said(cl) == ([], []) and all(_item(i)["verified_at"] for i in films) and _alerts() == []
    assert [r["detail"] for r in _rows("SELECT detail FROM activity WHERE detail LIKE '%%bit-rot%%'")] == ["The bit-rot check can read what's on “USB” again"]


def test_so_is_one_that_doesnt_even_tell_of_its_files_any_more(cl, monkeypatch):
    """What a failing drive holds is in the NAS's memory for a while. After that its folders still show, by name."""
    _films()
    _file("Docs/will.txt", b"my last will", days=60)
    _drive_dies(monkeypatch, "USB", its_files_too=True)
    assert _check(2) == [6, 0]
    _a_day_later()
    assert _check(2) == [5, 0]
    assert _said(cl) == (["Everything on “USB”"], []) and [a[0] for a in _alerts()] == ["A drive can't be read"]


def test_a_drive_thats_back_is_noticed_within_the_hour(cl, monkeypatch):
    """Its files have their next turn a day after the last."""
    films = _films()
    back = _drive_dies(monkeypatch, "USB")
    for _ in range(2):
        _check()
        _a_day_later()
    _check()
    back()
    assert _check() == [0] and _said(cl)[0] == ["Everything on “USB”"]
    _a_day_later(hours=1)
    assert _check() == [0] and _said(cl) == ([], []) and not _item(films[0])["verified_at"]


def test_the_main_folders_own_drive_is_said_to_be_that(cl, monkeypatch):
    films = _films()
    for n in range(4):
        _file(f"Docs {n}/will.txt", b"my last will", days=60)
    _drive_dies(monkeypatch, "")
    for _ in range(2):
        _check(2)
        _a_day_later()
    assert _said(cl) == (["Everything on the main folder's drive"], []) and all(_item(i)["verified_at"] for i in films)
    assert [a[0] for a in _alerts()] == ["A drive can't be read"]


def test_two_silences_with_something_read_in_between_arent_two_days_running(cl, monkeypatch):
    """Nor is one from last week, when the NAS was off since."""
    films = _films()
    back = _drive_dies(monkeypatch, "USB")
    _check()
    back()
    _a_day_later()
    assert _check() == [5]
    from onenas import db
    with db.connect() as c:
        c.execute("UPDATE items SET verified_at = NULL")
    _drive_dies(monkeypatch, "USB")
    assert _check() == [5] and _said(cl) == ([], [])
    _a_day_later(24 * 7)
    assert _check() == [5] and _said(cl) == ([], []) and films
    _a_day_later()
    assert _check() == [5] and _said(cl) == (["Everything on “USB”"], [])


def test_shared_folders_on_one_btrfs_drive_are_one_drive(cl, monkeypatch, tmp_path_factory):
    """Each has a device number of its own there, so one by one they passed for drives of their own."""
    from onenas import db, storage
    _films("USB", 3), _films("Vault", 3)
    mounts = tmp_path_factory.mktemp("mounts") / "list"
    mounts.write_text(f"90 1 0:42 /@data {os.path.realpath(_full(''))} rw,relatime - btrfs /dev/mapper/cachedev_0 rw\n")
    monkeypatch.setattr(storage, "MOUNTS", str(mounts))
    # every file in one of them is damaged, and the drive gives the other's back: each of those is a problem, and at once
    back = _drive_dies(monkeypatch, "USB")
    assert _check(2) == [6, 0] and _said(cl)[0] == [] and sorted(_said(cl)[1]) == [f"USB/film{i}.mkv" for i in range(3)]
    back()
    for lost in ((), ("USB", "Vault")):                     # all put right, and then the whole drive fails: that's one problem
        with db.connect() as c:
            c.execute("UPDATE items SET verified_at = NULL, verify_tried = NULL")
        _drive_dies(monkeypatch, *lost)
        for _ in range(2):
            _check()
            _a_day_later()
        assert _said(cl) == (["Everything on the main folder's drive"] if lost else [], [])


def test_a_drive_with_a_few_damaged_folders_isnt_called_a_dead_one(cl, monkeypatch):
    """A few others are read to find out whether it's the drive, and those can all be in folders that are damaged."""
    from onenas import extract, integrity
    damaged, now = ("Bills", "Cars", "Docs", "Estate"), datetime.now().astimezone()
    for name in damaged:
        _file(f"{name}/old.txt", f"old {name}".encode(), days=60)
        for n in range(4):                                  # these were still fine last week, so they're the likeliest to be read
            _file(f"{name}/{n}.txt", f"{name} {n}".encode(), days=60, verified_at=now - timedelta(days=6))
    _file("Work/plan.txt", b"it reads", days=5)             # its own turn comes when it's 30 days old

    def opened(path, *a, **k):
        if str(path).startswith(tuple(_full(d) for d in damaged)):
            raise OSError(errno.EIO, "Input/output error")
        return open(path, *a, **k)
    for m in (extract, integrity):
        monkeypatch.setattr(m, "open", opened, raising=False)
    for _ in range(3):
        _check(2)
        _a_day_later()
    assert _said(cl)[0] == []


@pytest.mark.parametrize("place", ["", "USB/"])
def test_nor_is_one_with_a_big_damaged_folder_that_read_well_last_week(cl, monkeypatch, place):
    """Files that read lately are asked first whether the drive is there, and those can all be of the one folder that's damaged."""
    from onenas import extract, integrity
    last_week = datetime.now().astimezone() - timedelta(days=6)
    for n in range(40):
        _file(f"{place}Photos/2019/{n}.jpg", b"\xff\xd8 %d" % n, days=60, verified_at=last_week)
    _file(f"{place}Photos/2019/old.jpg", b"\xff\xd8 old", days=60)
    for n in range(20):                                     # these came in lately, and weren't due a check yet
        _file(f"{place}Photos/2026/{n}.jpg", b"\xff\xd8 new %d" % n, days=5)
    _file("Vault/other.txt", b"on another drive", days=5)
    _drive_dies(monkeypatch)                                # USB and Vault are disks of their own, and both are fine

    def opened(path, *a, **k):
        if str(path).startswith(_full(f"{place}Photos/2019/")):
            raise OSError(errno.EIO, "Input/output error")
        return open(path, *a, **k)
    for m in (extract, integrity):
        monkeypatch.setattr(m, "open", opened, raising=False)
    for _ in range(3):
        _check(2)
        _a_day_later()
    assert _said(cl)[0] == [], "half of what's on that drive can be read"


def test_nothing_is_said_of_drives_while_onenas_has_just_started(cl, monkeypatch):
    """Which disks are in their places isn't known for a moment then, and all the added ones count as not there. The problem
    of one of them would be over, and told a second time the day after."""
    from onenas import storage
    _films()
    _file("Docs/will.txt", b"my last will", days=60)
    _drive_dies(monkeypatch, "USB")
    for _ in range(2):
        _check()
        _a_day_later()
    assert _said(cl)[0] == ["Everything on “USB”"] and len(_alerts()) == 1
    with monkeypatch.context() as m:
        m.setattr(storage, "unsure", lambda drives: True)
        m.setattr(storage, "offline", lambda conn: ["USB"])
        _check()
        assert _said(cl)[0] == ["Everything on “USB”"], "the problem was gone after Nasby was started again"
        # nor when it's asked for, which is what somebody does who has just turned the NAS off and on because of this
        g, = cl.get("/api/integrity").json()["issues"]
        r = cl.post(f"/api/integrity/{g['id']}/accept")
        assert r.status_code == 409 and "just started" in r.json()["detail"] and _said(cl)[0] == ["Everything on “USB”"], r.text
    for _ in range(2):
        _check()
        _a_day_later()
    assert _said(cl)[0] == ["Everything on “USB”"] and _alerts() == []


def _mounted(monkeypatch, tmp_path_factory, usb, on_nas=True):
    """What's mounted: the main folder, and `usb` (its filesystem and where it comes from) as the added volume USB. `on_nas`:
    the NAS has that volume mounted itself. When a drive is pulled out it isn't any more, while Nasby keeps what it was started with."""
    from onenas import db, storage
    state = tmp_path_factory.mktemp("state")
    os.makedirs(state / "storage")
    root, line = os.path.realpath(_full("")), "{} 1 {} / {} rw,relatime - {} rw\n".format
    (state / "mounts").write_text(line(90, "8:3", root, "ext4 /dev/sda3") + line(91, "8:33", root + "/USB", usb))
    (state / "storage" / "mountinfo").write_text(line(30, "8:3", "/volume1", "ext4 /dev/sda3") + (line(31, "8:33", "/volumeUSB1/usbshare", usb) if on_nas else ""))
    monkeypatch.setattr(storage, "MOUNTS", str(state / "mounts"))
    monkeypatch.setattr(storage, "STATE_DIR", str(state))
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/volumeUSB1/usbshare", "name": "USB"}]))
        assert storage.offline(c) == []                     # its folder still shows, so it counts as there


@pytest.mark.parametrize("what, usb, on_nas, said", [
    ("a disk in the NAS", "ext4 /dev/sdc1", True, True),
    ("one that was pulled out, and that the NAS has let go of", "ext4 /dev/sdc1", False, False),
    ("a share on a computer that's off", "cifs //desktop/films", True, False),
    ("the same, by another road", "nfs4 192.168.1.20:/films", True, False)])
def test_only_a_drive_thats_there_can_be_failing(cl, monkeypatch, tmp_path_factory, what, usb, on_nas, said):
    _films()
    _file("Docs/will.txt", b"my last will", days=60)
    _mounted(monkeypatch, tmp_path_factory, usb, on_nas)
    _drive_dies(monkeypatch, "USB")
    for _ in range(3):
        _check(2)
        _a_day_later()
    assert _said(cl) == (["Everything on “USB”"] if said else [], []), what
    assert [a[0] for a in _alerts()] == (["A drive can't be read"] if said else []), what


@pytest.mark.parametrize("how", ["unplugged", "taken off the list"])
def test_a_drive_that_isnt_there_any_more_leaves_status(cl, monkeypatch, how):
    """It's what's done about a drive that fails. Drives & folders says that it isn't connected."""
    from onenas import db, storage
    _films()
    _file("Docs/will.txt", b"my last will", days=60)
    _drive_dies(monkeypatch, "USB")
    for _ in range(2):
        _check()
        _a_day_later()
    assert _said(cl)[0] == ["Everything on “USB”"]
    if how == "unplugged":
        monkeypatch.setattr(storage, "offline", lambda conn: ["USB"])
    else:
        with db.connect() as c:
            storage.forget(c, "USB")
    _check()
    assert _said(cl) == ([], [])


def test_its_fine_looks_whether_the_drive_is_back(cl, monkeypatch):
    """The iPhone app has that button on every problem."""
    films = _films()
    _file("Docs/will.txt", b"my last will", days=60)
    back = _drive_dies(monkeypatch, "USB")
    for _ in range(2):
        _check()
        _a_day_later()
    g, = cl.get("/api/integrity").json()["issues"]
    r = cl.post(f"/api/integrity/{g['id']}/accept")
    assert r.status_code == 409 and "can't be read" in r.json()["detail"] and _said(cl)[0] == ["Everything on “USB”"], r.text
    assert cl.post(f"/api/integrity/{g['id']}/restore").status_code == 409
    back()
    assert cl.post(f"/api/integrity/{g['id']}/accept").json() == {"ok": True}
    assert _said(cl) == ([], []) and films


# ---------------------------------------------------------------- "Check every PDF"
def test_check_every_pdf_takes_folders_whose_name_begins_with_an_underscore(cl):
    """It passed over every folder at the top that begins with an underscore, _Archive say, and a PDF there that does. The page
    went on saying that so many aren't checked, and pressing the button again changed nothing."""
    mine = [_file(rel, b"%PDF-1.4") for rel in ("Docs/a.pdf", "_Archive/b.pdf", "_Scans 2019/c.pdf", "_top.pdf", "Docs/_originals/d.pdf")]
    unchecked = lambda: cl.get("/api/intake").json()["pdf_unchecked"]
    press = lambda: cl.post("/api/searchable/all").json()["queued"]
    assert unchecked() == 5
    assert press() == 5 and [_item(i)["ocr_state"] for i in mine] == ["queued"] * 5
    assert unchecked() == 0 and press() == 0
    # Nasby's own two at the top are left alone: the Trash, and the scans it keeps as they were. Nor do they count, should the index know of any
    own = [_file(rel, b"%PDF-1.4") for rel in ("_to_delete/Docs/e.pdf", "_originals/Docs/f.pdf")]
    assert unchecked() == 0 and press() == 0 and [_item(i)["ocr_state"] for i in own] == [None, None]


@pytest.mark.parametrize("lost", [False, True])
def test_a_mail_server_without_move_still_gives_every_email(cl, monkeypatch, lost):
    """A server that doesn't know MOVE answers BAD, which the mail library raises as an error: each check brought in one
    email and ended there. A line that drops at that moment still ends the check."""
    from onenas import config, db, mail
    from test_intake import FakeIMAP, _mail

    class Old(FakeIMAP):
        def uid(self, cmd, *args):
            if cmd == "MOVE":
                if lost:
                    raise imaplib.IMAP4.abort("socket error: EOF")
                raise imaplib.IMAP4.error("UID command error: BAD [b'Unknown command']")
            return super().uid(cmd, *args)

    for k, v in {"INBOX_FOLDER": "Inbox", "MAIL_ENABLED": True, "MAIL_HOST": "imap.test", "MAIL_USER": "u", "MAIL_PASSWORD": "p",
                 "MAIL_FOLDER": "INBOX", "MAIL_ONLY_UNREAD": True, "MAIL_FROM": [], "MAIL_AFTER": "move"}.items():
        monkeypatch.setattr(config, k, v)
    os.makedirs(_full("Inbox"))
    box = Old([_mail("Pat <pat@example.com>", f"Bill {n}", attach=[(f"bill {n}.pdf", b"%PDF-1.7 " + bytes(str(n), "ascii"), "application/pdf")]) for n in (1, 2, 3)])
    with db.connect() as c:
        n = mail.run(c, client=box)
        said = db.get_state(c, "mail_error")
    read = [u for u in box.flags if "\\Seen" in box.flags[u]]
    if lost:
        assert "socket error" in said and read == [] and len(os.listdir(_full("Inbox"))) == 1
    else:
        assert (n, said, len(read), len(os.listdir(_full("Inbox")))) == (3, "", 3, 3)


def test_a_problem_found_before_the_update_is_looked_at_again_at_once(cl):
    """It was looked at again only at its normal turn, up to 30 days later, also when the file had been put right since. It
    stays on Status until it has been read."""
    from onenas import db, integrity
    i = _file("Papers/deed.pdf", b"%PDF-1.7 the deed", verified_at=datetime.now().astimezone())
    with db.connect() as c:             # as the version before left it
        c.execute("""INSERT INTO integrity_issues (item_id, path, expected, found, size)
                     SELECT id, path, hash, 'something else', size FROM items WHERE id = %s""", (i,))
        c.execute("DELETE FROM state WHERE key = 'migrated_integrity_open'")
    db.init()
    with db.connect() as c:
        assert [r["id"] for r in integrity.due(c)] == [i]
    assert len(cl.get("/api/integrity").json()["issues"]) == 1
    with db.connect() as c:
        assert integrity.check_one(c, integrity.due(c)[0]) == "ok"
    assert cl.get("/api/integrity").json()["issues"] == []
    db.init()                           # once: a later start leaves the dates alone
    with db.connect() as c:
        assert integrity.due(c) == []


class _Answer:
    """What Immich says of one photo."""
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


@pytest.mark.parametrize("since", [{"isArchived": True, "visibility": "archive"}, {"isArchived": True},
                                   {"visibility": "locked"}, {"isTrashed": True}], ids=["archived", "older", "locked", "trashed"])
def test_a_photo_thats_left_immichs_timeline_isnt_waited_for(cl, monkeypatch, since):
    """A photo the AI had no words for, and that was archived in Immich since, was counted on Tasks for good and the AI
    was asked about it about once a day. Taken out of the archive again, it gets its description."""
    add_addons(("ai",))
    from addon_ai import ollama
    from onenas import config, db, media_text
    from onenas.connectors import immich
    there, said, asked = {}, [""], []

    def caption(data):
        asked.append(data)
        return said[0]
    monkeypatch.setattr(media_text.reading, "ai", lambda: ollama)
    monkeypatch.setattr(ollama, "caption", caption)
    monkeypatch.setattr(config, "PHOTO_CAPTIONS", True)
    monkeypatch.setattr(immich, "enabled", lambda: True)
    monkeypatch.setattr(immich, "timeline", lambda page, size, kind: {"items": [] if there else [{"id": "p1"}], "next": None})
    monkeypatch.setattr(immich, "thumbnail_sized", lambda asset_id, size: (b"p1", "image/jpeg"))
    monkeypatch.setattr(immich.requests, "get", lambda url, **k: _Answer({"id": "p1", "type": "IMAGE", **there}))

    def turn():
        with db.connect() as c:
            c.execute("UPDATE photo_captions_aside SET tried = tried - interval '25 hours', at = at - interval '25 hours'")
            media_text.captions_next(c)
            return media_text.captions_aside(c)

    assert turn() == 1
    assert turn() == 1                                      # still in the timeline (or an Immich that doesn't say): it waits
    there.update(since)
    assert turn() == 0
    times = len(asked)
    assert turn() == 0 and len(asked) == times
    there.clear()                                           # back in the timeline
    said[0] = "a beach"
    turn()
    with db.connect() as c:
        assert c.execute("SELECT caption FROM photo_captions WHERE asset_id = 'p1'").fetchone()["caption"] == "a beach"


# ---------------------------------------------------------------- a form with more boxes than are listed
def _repeating_form():
    """Four text fields, the first of them with a second box on page two."""
    import pikepdf
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=(612, 792))
    for n, name in enumerate(("name", "town", "phone", "email")):
        c.acroForm.textfield(name=name, x=72, y=660 - 40 * n, width=250, height=20, fontSize=12)
    c.showPage()
    c.acroForm.textfield(name="again", x=72, y=660, width=250, height=20, fontSize=12)
    c.showPage()
    c.save()
    p = pikepdf.open(io.BytesIO(b.getvalue()))
    first, again = p.pages[0].obj.Annots[0], p.pages[1].obj.Annots[0]
    fields = p.Root.AcroForm.Fields
    field = p.make_indirect(pikepdf.Dictionary(FT=first.FT, T=first.T, Kids=pikepdf.Array([first, again])))
    for w in (first, again):
        for k in ("/FT", "/T", "/V", "/DV"):
            if k in w:
                del w[k]
        w.Parent = field
    p.Root.AcroForm.Fields = pikepdf.Array([field, fields[1], fields[2], fields[3]])
    out = io.BytesIO()
    p.save(out)
    return out.getvalue()


def test_a_box_past_the_listed_fields_that_repeats_an_answer_is_drawn(cl, monkeypatch):
    from onenas import pdf_forms, pdf_tools
    monkeypatch.setattr(pdf_forms, "MAX_FIELDS", 2)
    i = _file("Docs/form.pdf", _repeating_form())
    d = cl.get(f"/api/pdf/{i}/form").json()
    assert [(f["name"], [b["page"] for b in f["boxes"]]) for f in d["fields"]] == [("name", [0, 1]), ("town", [0])] and d["more"]
    r = cl.post("/api/pdf/fill", json={"item": i, "values": {"name": "Ada Lovelace"}, "name": "done"})
    assert r.status_code == 200, r.text
    with open(_full("Docs/done.pdf"), "rb") as f:
        made = f.read()
    for page in (0, 1):
        box = pdf_tools._page_image(made, page, 1224).crop((150, 224, 640, 260)).convert("L")     # inside the first box
        assert sum(1 for p in box.tobytes() if p < 90) > 100, f"page {page + 1}"


# ---------------------------------------------------------------- "that was on purpose"
@pytest.mark.parametrize("by, marked, then", [("ai", False, (None, None)), ("ai", True, (True, "changed")), ("you", False, (False, "you"))])
def test_a_picture_taken_as_changed_on_purpose_is_looked_at_again(cl, by, marked, then):
    i = _file("Photos/a.jpg", b"\xff\xd8 one picture " * 100, days=40, sensitive=marked, sensitive_by=by, faces_checked=True,
              phash=5, tags=["family"])
    _rot("Photos/a.jpg", b"\xff\xd8 another one! ")
    _check()
    (issue,) = cl.get("/api/integrity").json()["issues"]
    assert cl.post(f"/api/integrity/{issue['id']}/accept").status_code == 200
    it = _item(i)
    assert (it["status"], it["faces_checked"], it["phash"]) == ("new", False, None) and it["changed_at"]
    assert (it["sensitive"], it["sensitive_by"]) == then
    assert it["hash"] == issue_found(issue["id"]) and it["tags"] == ["family"]
    assert _problems(cl) == []


def issue_found(iid):
    return _rows("SELECT found FROM integrity_issues WHERE id = %s", iid)[0]["found"]
