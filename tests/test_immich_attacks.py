"""Attacks on the import from Immich: a process that's killed for real, an Immich that lies, dates that jump, two things at once."""
import json
import os
import random
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid

import pytest

from test_accounts_files import ALL, nas  # noqa: F401
from test_immich_import import INTO, KEY, ME, clip, count, crash, ended, face, found, get, item, lib, lock, names_laid, on, picture, read_by_the_worker, restart, rows, server, start, states, tree, who_is, whole  # noqa: F401

CHILD = """
import sys, os
sys.path.insert(0, sys.argv[1])
root, state, url, key = sys.argv[2:6]
from nasby import config, db, immich_import, photo_backup, importer
config.DATA_ROOT = root
immich_import.STATE_DIR = state
immich_import.PAUSE = 0.01
with db.connect() as c:
    photo_backup.settle(c)
immich_import.at_start()
kept = {"url": url, "key": key, "who": "owner", "into": None, "by": "owner"}
immich_import._keep(kept)
st = immich_import._begun("running", kept, "Owner", immich_import.FOLDER, "")
print("go", flush=True)
with importer._lock, db.connect() as c:
    immich_import._work(c, st, kept, False)
print(st["state"], st["reason"], st["problem_total"], flush=True)
"""


@pytest.fixture
def zone(monkeypatch):
    was = os.environ.get("TZ")

    def to(name):
        os.environ["TZ"] = name
        time.tzset()
    yield to
    os.environ.pop("TZ", None) if was is None else os.environ.__setitem__("TZ", was)
    time.tzset()


# ---------------------------------------------------------------- killed for real
@pytest.mark.parametrize("seed", range(int(os.environ.get("KILL_FROM", 0)), int(os.environ.get("KILL_TO", 2))))
def test_killed_at_random_moments(nas, lib, seed):  # noqa: F811
    """SIGKILL, again and again, until one run gets through: every byte is there, once, under its own name. Two rounds here, as they're slow: after
    a change to how photos are placed, run many with KILL_FROM and KILL_TO."""
    rnd = random.Random(seed)
    want, pairs = [], {}
    for n in range(12):
        a, v = lib.live("IMG_7.HEIC", n=100 + n)            # twelve different ones of one name
        want += [lib.data[a], lib.data[v]]
        pairs[lib.data[a]] = lib.data[v]
    for n in range(12):
        e = lib.add(f"E{n}.jpg", isEdited=True)
        lib.edited[e] = picture(500 + n, (80, 40))
        want += [lib.data[e], lib.edited[e]]
    for n in range(4):
        want.append(lib.data[lib.add(f"film{n}.mp4", clip(900 + n) * 400, kind="VIDEO")])
    lib.before = lambda p: time.sleep(rnd.random() * 0.01)
    originals = lambda: [x for _, x in lib.asked if x.endswith("/original")]
    kills, midway, out = 0, 0, ""
    for _ in range(60):
        p = subprocess.Popen([sys.executable, "-c", CHILD, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"),
                              str(nas.root), str(lib.state), lib.url, KEY], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert p.stdout.readline() == "go\n", p.stderr.read()
        wait = rnd.uniform(0.2, 0.7) + kills * 0.03 if kills < 25 else 60
        if kills % 2 and kills < 25:            # every other time once photos are coming, however slow the computer is
            had, end, wait = len(originals()), time.time() + 60, rnd.random() * 0.15
            while len(originals()) < had + 2 and p.poll() is None and time.time() < end:        # (the first is the count's, which looks whether the key may)
                time.sleep(0.002)
        try:
            out, err = p.communicate(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            p.send_signal(signal.SIGKILL)
            p.communicate()
            kills += 1
            midway += bool(rows("SELECT 1 FROM photo_sends"))
    print("kills", kills, "in the middle of a photo", midway, out)
    assert out.startswith("done None 0"), (out, err, rows("SELECT name, state, why FROM immich_assets WHERE state NOT IN ('done', 'there')"), rows("SELECT value FROM state WHERE key = 'immich_import:owner'"))
    assert midway, kills
    got = tree(nas, INTO)
    odd = {k for k, v in got.items() if v not in want or list(got.values()).count(v) > 1}
    assert not odd and len(got) == len(want), (sorted(odd), len(got), len(want), kills, rows("SELECT * FROM photo_sends"), rows("SELECT * FROM photo_send_parts"))
    for stem in {os.path.splitext(k)[0] for k in got if "IMG_7" in k}:           # each photo beside its own half
        assert got[stem + ".MOV"] == pairs[got[stem + ".HEIC"]]
    whole(nas)
    assert set(states().values()) == {"done"}
    assert {r["path"] for r in rows("SELECT path FROM items WHERE path LIKE %s", INTO + "/%")} == {f"{INTO}/{k}" for k in got}


def test_cut_off_while_it_cleans_up_leaves_nothing_behind(nas, lib, monkeypatch):  # noqa: F811
    """Killed between the files and what's known of them. Whatever is left is known, and the next run takes it away."""
    from nasby import db, immich_import, photo_backup
    i = lib.add("a.jpg")
    folder = nas.root / INTO
    folder.mkdir(parents=True)
    (folder / ".nasby-upload-0123abcd").write_bytes(b"half")
    rows("INSERT INTO photo_sends (id, who, device, photo, root, folder, name) VALUES ('s', 'owner', %s, %s, %s, %s, 'a')", immich_import.DEVICE, i, INTO, INTO)
    rows("INSERT INTO photo_send_parts (send, kind, ending, size, hash, sha256, tmp) VALUES ('s', 'photo', '.jpg', 9, '', '', '.nasby-upload-0123abcd')")
    real = photo_backup._hidden

    def cut(*a):
        raise SystemError("the power goes out")
    with db.connect() as c:
        for hide in (cut, lambda *a: (real(*a), cut())):
            monkeypatch.setattr(photo_backup, "_hidden", hide)
            with pytest.raises(SystemError):
                immich_import._drop(c, rows("SELECT * FROM photo_sends")[0])
            assert len(rows("SELECT 1 FROM photo_sends")) == 1
    monkeypatch.setattr(photo_backup, "_hidden", real)
    assert start(nas.api)["state"] == "done"
    assert list(tree(nas, INTO).values()) == [lib.data[i]] and not rows("SELECT 1 FROM photo_sends")


def test_what_the_killed_one_still_had_on_its_way_is_waited_for(nas, lib):  # noqa: F811
    """Its last words reach the database after the next one has started."""
    import psycopg
    from nasby import config
    i = lib.add("a.jpg")
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as before:
        before.execute("SELECT pg_advisory_lock(770246)")
        assert nas.api.post("/api/import/immich/start", json={"url": lib.url, "key": KEY}).status_code == 200
        time.sleep(1)
        assert get(nas.api)["status"]["state"] == "running" and not [p for _, p in lib.asked if p.endswith("/original")]
    assert ended(nas.api)["state"] == "done" and list(tree(nas, INTO).values()) == [lib.data[i]]


# ---------------------------------------------------------------- two at once
def test_scans_and_other_files_of_the_name_meanwhile(nas, lib, monkeypatch):  # noqa: F811
    from nasby import db, photo_backup, scanner
    ids = [lib.add("same.jpg") for _ in range(15)]
    theirs, stop, real = {}, threading.Event(), photo_backup._choose

    def choose(c, s, parts, rel, full):             # somebody saves a file under that very name between choosing and naming
        out = real(c, s, parts, rel, full)
        if len(theirs) < 5:
            at = os.path.join(full, out["photo"][0])
            if not os.path.exists(at):
                with open(at, "wb") as f:
                    f.write(b"mine %d" % len(theirs))
                theirs[at] = b"mine %d" % len(theirs)
        return out
    monkeypatch.setattr(photo_backup, "_choose", choose)

    def scan():
        with db.connect() as c:
            while not stop.is_set():
                scanner.scan(c)
    t = threading.Thread(target=scan)
    t.start()
    try:
        st = start(nas.api)
        st = start(nas.api) if st["problem_total"] else st
    finally:
        stop.set()
        t.join()
    assert theirs and all(open(k, "rb").read() == v for k, v in theirs.items())
    got = list(tree(nas, INTO).values())
    assert sorted(x for x in got if not x.startswith(b"mine")) == sorted(lib.data[i] for i in ids), st
    assert not rows("SELECT path FROM items GROUP BY path HAVING count(*) > 1")


def test_another_admins_count_doesnt_take_away_what_the_owner_can_go_on_with(nas, lib):  # noqa: F811
    nas.account("Dan", ALL, level="admin")
    dan = nas.signin("Dan")
    for _ in range(3):
        lib.add()
    lib.on = {f"/api/assets/{max(lib.assets)}/original": lambda h: h.no(401)}
    assert start(nas.api)["state"] == "stopped"
    lib.on = {}
    count(nas.api)                                  # the key is kept, as is
    count(dan)
    r = nas.api.post("/api/import/immich/start", json={})
    assert r.status_code == 200, r.text
    ended(nas.api)


# ---------------------------------------------------------------- an Immich that lies, or is ill
def test_ten_broken_files_dont_keep_the_rest_away_for_ever(nas, lib):  # noqa: F811
    """Ten that Immich always fails on, and they come first. The next run has to get past them."""
    ids = sorted(lib.add(f"{n}.jpg") for n in range(14))
    lib.on = {f"/api/assets/{i}/original": lambda h: h.no(500) for i in ids[:10]}
    st = start(nas.api)
    assert st["state"] == "stopped" and st["reason"] == "immich"
    for _ in range(3):
        on(nas.api)
    assert {states()[i] for i in ids[10:]} == {"done"}


@pytest.mark.parametrize("what", [{"exifInfo": ["x"]}, {"exifInfo": {"latitude": "north", "longitude": {}}}, {"tags": 5}, {"originalPath": {"a": 1}, "originalFileName": "x"}, {"localDateTime": [1]}])
def test_one_odd_answer_doesnt_stop_the_others(nas, lib, what):  # noqa: F811
    first, other = sorted(lib.add(f"{n}.jpg") for n in range(2))
    lib.on = {f"/api/assets/{first}": lambda h: h.reply({**lib.assets[first], **what})}
    st = start(nas.api)
    assert st["state"] == "done" and states()[other] == "done", (st["reason"], st["message"])


@pytest.mark.parametrize("what", [{"exifInfo": ["x"]}, {"exifInfo": {"fileSizeInByte": 1e30}}, {"exifInfo": {"fileSizeInByte": float("inf")}}])
def test_one_odd_row_in_the_list_doesnt_stop_the_others(nas, lib, what):  # noqa: F811
    lib.add("ok.jpg")
    lib.assets[lib.add("odd.jpg")].update(what)
    st = start(nas.api)
    assert st["state"] == "done" and "done" in states().values(), (st["reason"], st["message"])


def test_an_odd_face_doesnt_stop_it(nas, lib):  # noqa: F811
    i = lib.add("a.jpg")
    lib.people = {"p": {"id": str(uuid.uuid4()), "name": "Emma"}}
    f = face("Emma", (0.1, 0.1, 0.2, 0.2))
    f["boundingBoxX2"] = float("inf")
    lib.faces[i] = [f]
    assert start(nas.api)["state"] == "done"


def test_a_list_with_ever_new_cursors_ends(nas, lib):  # noqa: F811
    i = lib.add()
    lib.on = {"/api/search/metadata": lambda h: h.reply({"assets": {"items": [lib.assets[i]], "nextCursor": str(uuid.uuid4()), "nextPage": None}})}
    try:
        assert count(nas.api)["state"] in ("failed", "counted")
    finally:
        nas.api.post("/api/import/immich/cancel")


def test_people_that_never_end(nas, lib):  # noqa: F811
    lib.add()
    lib.on = {"/api/people": lambda h: h.reply({"people": [{"id": str(uuid.uuid4()), "name": "A"}], "hasNextPage": True})}
    began = time.time()
    st = count(nas.api)
    print("people", time.time() - began)
    assert st["state"] == "counted"
    assert len([p for _, p in lib.asked if p == "/api/people"]) <= 200          # not as many as a slow Immich takes minutes for


@pytest.mark.parametrize("how", ["silent", "headers", "nobody stops it"])
def test_stop_is_heard_while_immich_says_nothing(nas, lib, how, monkeypatch):  # noqa: F811
    """As long as WAIT is, in real life a minute, and with a header now and then for ever: that ends by itself, too."""
    from nasby import immich_import
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    over = threading.Event()

    def drip(one):
        try:
            one.recv(4000)
            if how != "silent":
                one.sendall(b"HTTP/1.1 200 OK\r\n")
            while not over.wait(0.3):
                if how != "silent":
                    one.sendall(b"X-A: b\r\n")
        except OSError:
            pass

    def serve():
        while not over.is_set():
            try:
                threading.Thread(target=drip, args=(s.accept()[0],), daemon=True).start()
            except OSError:
                return
    threading.Thread(target=serve, daemon=True).start()
    if how == "nobody stops it":
        monkeypatch.setattr(immich_import, "HEADERS", 1)
    try:
        assert nas.api.post("/api/import/immich/count", json={"url": f"http://127.0.0.1:{s.getsockname()[1]}", "key": KEY}).status_code == 200
        if how == "nobody stops it":
            assert ended(nas.api, 20)["reason"] == "away"
            return
        time.sleep(1)
        nas.api.post("/api/import/immich/cancel")
        st = ended(nas.api, 5)
        assert st["reason"] == "you"
    finally:
        over.set()
        s.close()
        ended(nas.api, 20)


# ---------------------------------------------------------------- what's on the NAS already
def test_a_folder_with_a_like_name_isnt_immichs_storage(nas, lib):  # noqa: F811
    """Immich's template made library/ann/2024/a.jpg. That Photos/ann/2024/a.jpg is on the NAS too doesn't make all of Photos Immich's."""
    i = lib.add("a.jpg", path="/data/library/ann/2024/a.jpg")
    nas.file("Photos/ann/2024/a.jpg", lib.data[i])
    st = start(nas.api)
    assert st["state"] == "done", (st["reason"], st["message"])


def test_immichs_storage_under_another_name(nas, lib):  # noqa: F811
    """docker-compose can have library/<label> on a folder of its own: /nas/anns:/data/library/ann. It goes when Immich does."""
    i = lib.add("a.jpg", path="/data/library/ann/2024/05/a.jpg")
    nas.file("anns/2024/05/a.jpg", lib.data[i])
    assert count(nas.api)["counts"]["here"] == 0
    start(nas.api)
    assert lib.data[i] in came_to(nas)


def came_to(nas):  # noqa: F811
    return tree(nas, INTO).values()


# ---------------------------------------------------------------- dates
def test_a_video_of_an_android_phone_keeps_its_time(nas, lib, zone, monkeypatch):  # noqa: F811
    """Its file says 10:20Z and no zone, so Immich's localDateTime is 10:20 (metadata.service.ts, getDates). On a NAS in Berlin it was 12:20, and
    that's what Nasby reads out of the same file."""
    from nasby import formats
    zone("Europe/Berlin")
    lib.add("PXL.mp4", clip(3), kind="VIDEO", taken="2024-05-01T10:20:00")
    start(nas.api)
    v, = rows("SELECT path, mtime FROM items WHERE name = 'PXL.mp4'")
    full = str(nas.root / v["path"])
    assert formats._clock("2024-05-01T10:20:00.000000Z", "/nowhere", 5) == "2024-05-01T10:20:00.000000Z"     # (no file: as it's written)
    os.utime(nas.root / "Inbox", (1714558800 + 5, 1714558800 + 5))
    plain = formats._clock("2024-05-01T10:20:00.000000Z", str(nas.root), 5)
    got = formats._clock("2024-05-01T10:20:00.000000Z", full, 5)
    read_by_the_worker(nas, PXL={"DateTimeOriginal": plain})
    now = item(v["path"])
    print(plain, got, v["mtime"], now["photo_set"])
    assert plain == "2024-05-01T12:20:00"
    assert now["photo_set"] is None and got == plain and v["mtime"].timestamp() == 1714558800


def test_a_picture_without_a_date_keeps_the_moment_of_its_file(nas, lib, zone):  # noqa: F811
    """Immich gives the moment in both fields then, in UTC, and no time zone."""
    zone("America/New_York")
    lib.add("IMG-20240501-WA0001.jpg", taken="2024-05-01T02:20:00", exif={"timeZone": None})
    start(nas.api)
    r, = rows("SELECT path, mtime FROM items WHERE name LIKE 'IMG-2024%%'")
    assert r["mtime"].timestamp() == 1714530000, r


def test_an_hour_that_the_nas_didnt_have(nas, lib, zone):  # noqa: F811
    """02:30 on the night the clocks went forward in Berlin: a photo from Tokyo can well be of then."""
    zone("Europe/Berlin")
    lib.add("t.jpg", taken="2024-03-31T02:30:00")
    start(nas.api)
    r, = rows("SELECT path FROM items WHERE name = 't.jpg'")
    read_by_the_worker(nas, t={"DateTimeOriginal": "2024-03-31 02:30:00"})
    assert item(r["path"])["photo_set"] is None, item(r["path"])["photo_set"]


@pytest.mark.parametrize("known, file, want", [
    # the camera's clock, and Immich says the same by its digits, or by the moment
    (("2024-05-01T10:00:00", "2024-05-01T10:00:00", False), ("image", "2024-05-01T10:00:00"), None),
    (("2024-05-01T10:00:00", "2024-05-01T10:00:00", False), ("video", "2024-05-01T12:00:00"), None),
    (("2024-05-01T19:00:00", "2024-05-01T10:00:00", True), ("image", "2024-05-01T19:00:00"), None),
    # corrected in Immich, where the zone is known: the clock there
    (("2019-05-01T19:00:00", "2019-05-01T10:00:00", True), ("image", "2024-05-01T19:00:00"), "2019-05-01T19:00:00"),
    # a video's moment, which nobody knows the zone of: this NAS's clock
    (("2019-05-01T10:00:00", "2019-05-01T10:00:00", False), ("video", "2024-05-01T12:00:00"), "2019-05-01T12:00:00"),
    (("2019-05-01T10:00:00", "2019-05-01T10:00:00", False), ("image", "2024-05-01T12:00:00"), "2019-05-01T10:00:00")])
def test_which_date_is_laid(zone, known, file, want):
    from nasby import immich_import
    zone("Europe/Berlin")
    k = {"taken": known[0], "moment": known[1] + "+00:00", "zoned": known[2]}
    assert immich_import._taken(k, {"kind": file[0], "camera": file[1], "mtime": None}) == want


# ---------------------------------------------------------------- what somebody changed here
def test_a_name_taken_away_here_doesnt_come_back(nas, lib, monkeypatch):  # noqa: F811
    L, emma = (0.1, 0.2, 0.1, 0.2), str(uuid.uuid4())
    lib.people = {emma: {"id": emma, "name": "Emma"}}
    a = lib.add("a.jpg")
    lib.faces[a] = [face("Emma", L, emma)]
    start(nas.api)
    at = f"{INTO}/2024/05/"
    fa = found(at + "a.jpg", L)
    names_laid(monkeypatch)
    pid = who_is(fa)["id"]
    assert nas.api.put(f"/api/people/{pid}", json={"name": ""}).status_code == 200
    b = lib.add("b.jpg")
    lib.faces[b] = [face("Emma", L, emma)]
    start(nas.api)
    found(at + "b.jpg", L, pid)
    names_laid(monkeypatch)
    assert who_is(fa)["name"] is None


def test_moved_and_renamed_folders_dont_bring_anything_again(nas, lib):  # noqa: F811
    from nasby import db, organize
    for n in range(3):
        lib.live(f"L{n}.HEIC", n=60 + n)
    start(nas.api)
    with db.connect() as c:
        for r in rows("SELECT id, path FROM items WHERE path LIKE %s", INTO + "/%"):
            organize.move(c, r["path"], "Elsewhere/" + os.path.basename(r["path"]).replace("L", "x"), item_id=r["id"])
    before = tree(nas)
    for _ in range(2):
        st = start(nas.api)
        assert st["state"] == "done" and st["copied"] == 0 and st["counts"]["gone"] == 0
    assert tree(nas) == before


# ---------------------------------------------------------------- who learns what
def test_a_folder_locked_meanwhile_isnt_named_to_an_admin(nas, lib):  # noqa: F811
    nas.account("Dan", ALL, level="admin")
    for _ in range(3):
        lib.add()
    lib.before = lambda p: p.endswith("/original") and lock("Secret")
    (nas.root / "Secret").mkdir()
    st = start(nas.api, into="Secret/Immich")
    assert st["state"] == "stopped", st
    dan = nas.signin("Dan")
    for url in ("/api/activity", "/api/tasks", "/api/import/immich", "/api/import", "/api/diagnostics", "/api/tasks/now"):
        r = dan.get(url)
        assert "Secret" not in r.text, (url, [x for x in r.text.split('"') if "Secret" in x])


def test_a_key_goes_with_the_account(nas, lib):  # noqa: F811
    lib.add()
    count(nas.api, who=f"user:{nas.ann}")
    assert nas.api.delete(f"/api/accounts/{nas.ann}").status_code == 200
    assert not [p for p in lib.state.iterdir() if KEY in p.read_text()]


def test_keys_go_when_an_account_may_no_longer_import(nas, lib):  # noqa: F811
    """Each has their own. One that's turned off loses it, and nobody else does."""
    nas.account("Dan", ALL, level="admin")
    dan = nas.signin("Dan")
    lib.add()
    count(nas.api)
    r = dan.post("/api/import/immich/count", json={"url": lib.url, "key": KEY + "dans"})
    assert r.status_code == 200
    ended(dan)
    kept = lambda: json.loads((lib.state / "immich-import.json").read_text())
    assert sorted(kept()) == ["owner", next(k for k in kept() if k != "owner")] and len(kept()) == 2
    uid = next(k for k in kept() if k != "owner").split(":")[1]
    assert nas.api.put(f"/api/accounts/{uid}", json={"disabled": True}).status_code == 200
    assert list(kept()) == ["owner"] and KEY + "dans" not in (lib.state / "immich-import.json").read_text()
    assert get(nas.api)["status"]["key_kept"]


def test_names_with_slashes_and_line_ends(nas, lib):  # noqa: F811
    x = str(uuid.uuid4())
    i = lib.add("../../../etc/pass\nwd\x1b[31mgpj.jpg", tags=[{"id": "t", "name": "a\nb\x1b", "value": "a"}])
    lib.albums[x] = {"id": x, "albumName": "../A\n\x1b[2J<b>", "assetCount": 1, "ownerId": ME, "albumUsers": [], "_assets": [i]}
    st = start(nas.api)
    assert st["state"] == "done", st
    read_by_the_worker(nas)
    path, = [r["path"] for r in rows("SELECT path FROM items WHERE path LIKE %s", INTO + "/%")]
    assert path.count("/") == INTO.count("/") + 3 and path.isprintable(), repr(path)


def test_it_doesnt_wait_behind_a_photo_thats_wrong_for_the_worker(nas, lib):  # noqa: F811
    for n, (y, lat) in enumerate((("1800-01-01T00:00:00", 90.0), ("2028-01-01T00:00:00", -90), ("1969-12-31T23:59:59", 1e-9))):
        lib.add(f"{n}.jpg", taken=y, exif={"latitude": lat, "longitude": 180, "rating": 5, "description": "\x00\ud800x"})
    st = start(nas.api)
    assert st["state"] == "done" and not st["problem_total"], st
    read_by_the_worker(nas)
    assert not rows("SELECT 1 FROM immich_assets WHERE known IS NOT NULL")


def test_an_answer_thats_too_big_isnt_called_silence(nas, lib, monkeypatch):  # noqa: F811
    """What isn't Immich can send anything. It's said as what it is, not as silence."""
    from nasby import immich_import
    monkeypatch.setattr(immich_import, "BIGGEST", 1000)
    lib.add()
    lib.on = {"/api/users/me": lambda h: h.reply(b"x" * 5000)}
    st = count(nas.api)
    assert st["state"] == "failed" and "doesn't answer" not in st["message"], st["message"]


def test_a_phone_that_sends_the_same_photo_at_that_moment(nas, lib, monkeypatch):  # noqa: F811
    """It gets its place while the import is fetching its own copy: one is enough."""
    from nasby import immich_import
    i, real = lib.add("a.jpg"), immich_import.Copy.place

    def place(self, *a):
        nas.file("Photos/Phone/a.jpg", lib.data[i])
        return real(self, *a)
    monkeypatch.setattr(immich_import.Copy, "place", place)
    start(nas.api)
    assert list(tree(nas).values()).count(lib.data[i]) == 1


def test_deleted_right_after_it_came_isnt_brought_again(nas, lib, monkeypatch):  # noqa: F811
    """The power goes out between the photo's place and the word that it's done, and somebody deletes it before the next run."""
    from nasby import immich_import
    i, real = lib.add("a.jpg"), immich_import.Copy.seen_to

    def cut(*a):
        raise RuntimeError("the power goes out")
    monkeypatch.setattr(immich_import.Copy, "seen_to", cut)
    assert start(nas.api)["state"] == "stopped"
    r, = rows("SELECT id, path FROM items WHERE name = 'a.jpg'")
    os.unlink(nas.root / r["path"])
    rows("DELETE FROM items WHERE id = %s", r["id"])
    monkeypatch.setattr(immich_import.Copy, "seen_to", real)
    start(nas.api)
    assert lib.data[i] not in tree(nas).values()


def test_cut_off_before_it_was_written_down_what_is_missing(nas, lib, monkeypatch):  # noqa: F811
    """The photo came without its moving half, and the power went out before that was noted: the half still comes, beside it."""
    from nasby import immich_import
    (a, v), real = lib.live("IMG_1.HEIC", n=5), immich_import.Copy.seen_to
    lib.on = {f"/api/assets/{v}/original": lambda h: h.no(404)}

    def cut(*a):
        raise SystemError("the power goes out")
    monkeypatch.setattr(immich_import.Copy, "seen_to", cut)
    start(nas.api)
    assert states()[a] == "came" and list(tree(nas, INTO).values()) == [lib.data[a]]
    monkeypatch.setattr(immich_import.Copy, "seen_to", real)
    lib.on = {}
    assert start(nas.api)["state"] == "done"
    assert states()[a] == "done" and sorted(tree(nas, INTO).values()) == sorted([lib.data[a], lib.data[v]])


def test_an_admin_finds_nothing_of_the_owners_import(nas, lib):  # noqa: F811
    dan = nas.account("Dan", ALL, level="admin")
    nas.account("Kim", ALL, folders=("Shared",), level="editor")
    (nas.root / "Shared").mkdir(exist_ok=True)
    i = lib.add("very-private-name.jpg")
    lib.add("odd-private-name.jpg")
    lib.on = {f"/api/assets/{max(lib.assets)}/original": lambda h: h.no(404)}
    start(nas.api, who=f"user:{nas.ann}")
    for who in ("Dan", "Kim", "Bob"):
        t = nas.signin(who)
        for url in ("/api/activity", "/api/tasks", "/api/import/immich", "/api/import", "/api/diagnostics", "/api/albums", "/api/people", "/api/search?q=private"):
            r = t.get(url)
            if who == "Dan" and url.startswith("/api/search"):
                continue                        # an Admin may see all files but the locked ones
            assert "private-name" not in r.text, (who, url)


def test_cancel_and_start_again_and_again(nas, lib):  # noqa: F811
    ids = [lib.add("same.jpg") for _ in range(25)]
    rnd = random.Random(1)
    lib.before = lambda p: time.sleep(0.003)
    for _ in range(12):
        nas.api.post("/api/import/immich/start", json={"url": lib.url, "key": KEY})
        nas.api.post("/api/import/immich/start", json={})
        time.sleep(rnd.random() * 0.5)
        nas.api.post("/api/import/immich/cancel")
        ended(nas.api)
    assert start(nas.api)["state"] == "done"
    assert sorted(tree(nas, INTO).values()) == sorted(lib.data[i] for i in ids)
    whole(nas)


# ---------------------------------------------------------------- the second look
def templ(lib, n, sub="2024/05"):
    return [lib.add(f"IMG_{k}.jpg", path=f"/data/library/admin/{sub}/IMG_{k}.jpg") for k in range(n)]


@pytest.mark.parametrize("seen", [False, True])
@pytest.mark.parametrize("sub", ["2024/05", "2024/2024-05-01"])
def test_a_phone_backup_laid_out_like_immichs_template(nas, lib, seen, sub):  # noqa: F811
    for i in templ(lib, 6, sub):
        name = lib.assets[i]["originalFileName"]
        nas.file(f"Photos/{sub}/{name}", lib.data[i])
        if seen:
            nas.file(f"docker/immich/library/admin/{sub}/{name}", lib.data[i])
    n = count(nas.api)["counts"]
    if seen:                                            # Immich's own files are others than these
        assert n["here"] == 6 and not n["unsure"] and start(nas.api)["copied"] == 0
        return
    # "Photos" could be library/admin under another name (test_immichs_storage_under_another_name): that's told, and copied if nobody says anything
    size = sum(len(lib.data[i]) for i in lib.assets)
    assert (n["here"], n["new"], n["need"], n["unsure"]) == (0, 6, size, [{"folder": "Photos", "n": 6, "bytes": size}])
    st = start(nas.api, mine=["Photos"])
    assert st["copied"] == 0 and st["found"] == 6 and st["mine"] == ["Photos"] and st["counts"]["unsure"] == n["unsure"]
    # and it's still said when what's new is brought later: the key is gone by then
    rows("DELETE FROM immich_assets")
    assert start(nas.api)["copied"] == 0
    rows("DELETE FROM immich_assets")
    assert start(nas.api, mine=[])["copied"] == 6        # taken back


def test_immich_set_up_anew_then_imported_again(nas, lib):  # noqa: F811
    ids = templ(lib, 6)
    assert start(nas.api)["copied"] == 6
    for i in ids:
        new = str(uuid.uuid4())
        lib.assets[new] = {**lib.assets.pop(i), "id": new}
        lib.data[new] = lib.data.pop(i)
    st = start(nas.api)
    assert st["copied"] == 0


def test_a_backup_put_back_then_goes_on(nas, lib):  # noqa: F811
    """The database of during the import is put back; the files and the key file are as they are now."""
    from nasby import db, immich_import
    templ(lib, 6)
    bad = lib.add("bad.jpg")
    lib.on = {f"/api/assets/{bad}/original": lambda h: h.no(404)}
    st = start(nas.api)
    assert st["state"] == "done" and st["problem_total"] == 1
    rows("DELETE FROM immich_assets")
    with db.connect() as c:
        immich_import._save(c, {**immich_import.status(c), "state": "running", "far": 0})
    lib.asked.clear()
    st = restart(nas.api)
    assert len(tree(nas, INTO)) == 6


def test_immich_went_down_before_nasby(nas, lib, monkeypatch):  # noqa: F811
    """The whole NAS restarts, and Immich is stopped a few seconds before Nasby is."""
    from nasby import immich_import
    for n in range(4):
        lib.add(f"{n}.jpg")
    seen = []

    def gone(p):
        if p.endswith("/original"):
            seen.append(p)
            if len(seen) > 3:
                def drop(h):
                    h.close_connection = True
                    h.connection.close()
                lib.on = {x: drop for x in ["/api/users/me", *[f"/api/assets/{i}{s}" for i in lib.assets for s in ("", "/original")]]}
    lib.before = gone
    monkeypatch.setattr(threading, "excepthook", lambda a: None)
    st = start(nas.api)
    lib.before, lib.on = lambda p: None, {}
    st = restart(nas.api)
    assert st["state"] == "done"


def test_only_folders_that_were_named_can_be_mine(nas, lib):  # noqa: F811
    for i in templ(lib, 2):
        nas.file(f"anns/2024/05/{lib.assets[i]['originalFileName']}", lib.data[i])
    other = lib.add("o.jpg", path="/data/library/admin/2024/06/o.jpg")
    nas.file("Secret/2024/06/o.jpg", lib.data[other])
    lock("Secret")
    for mine in (["anns"], ["Secret"], "anns", [5]):
        assert nas.api.post("/api/import/immich/start", json={"url": lib.url, "key": KEY, "mine": mine}).status_code == 400
    n = count(nas.api)["counts"]
    assert [u["folder"] for u in n["unsure"]] == ["anns"] and n["new"] == 3
    for mine in (["Secret"], ["Photos"], ["anns", ""], ["anns/2024"]):
        assert nas.api.post("/api/import/immich/start", json={"mine": mine}).status_code == 400
    lock("Secret", "anns")                               # since the count
    st = get(nas.api)["status"]
    assert st["counts"]["unsure"] == [] and "anns" not in json.dumps(st)
    lock()
    st = start(nas.api, mine=["anns"])
    assert (st["copied"], st["found"]) == (1, 2)


def test_what_is_mine_doesnt_hold_for_a_folder_inside(nas, lib):  # noqa: F811
    """Photos is the person's, and Immich's storage lies in it as Photos/anns."""
    a, b = templ(lib, 2)
    nas.file("Photos/2024/05/IMG_0.jpg", lib.data[a])
    nas.file("Photos/anns/2024/05/IMG_1.jpg", lib.data[b])
    assert {u["folder"] for u in count(nas.api)["counts"]["unsure"]} == {"Photos", "Photos/anns"}
    assert start(nas.api, mine=["Photos"])["copied"] == 1 and lib.data[b] in came_to(nas) and lib.data[a] not in came_to(nas)


def test_the_very_file_under_two_names_is_immichs(nas, lib):  # noqa: F811
    """The same storage is seen as docker/immich/library/admin and as anns."""
    i, = templ(lib, 1)
    nas.file("docker/immich/library/admin/2024/05/IMG_0.jpg", lib.data[i])
    nas.file("anns/2024/05/IMG_0.jpg", b"x" * len(lib.data[i]))
    os.unlink(nas.root / "anns/2024/05/IMG_0.jpg")
    os.link(nas.root / "docker/immich/library/admin/2024/05/IMG_0.jpg", nas.root / "anns/2024/05/IMG_0.jpg")
    t = (nas.root / "anns/2024/05/IMG_0.jpg").stat().st_mtime
    rows("UPDATE items SET mtime = to_timestamp(%s) WHERE path = 'anns/2024/05/IMG_0.jpg'", t)
    n = count(nas.api)["counts"]
    assert n["here"] == 0 and n["unsure"] == []
    start(nas.api)
    assert lib.data[i] in came_to(nas)


def test_a_folder_the_phone_sent_to_is_the_persons(nas, lib):  # noqa: F811
    ids = templ(lib, 2)
    for i in ids:
        nas.file(f"Phone/2024/05/{lib.assets[i]['originalFileName']}", lib.data[i])
    rows("INSERT INTO photo_backup_folders (who, folder) VALUES ('owner', 'Phone')")
    n = count(nas.api)["counts"]
    assert n["here"] == 2 and n["unsure"] == []


def test_another_target_folder_when_the_database_was_put_back(nas, lib):  # noqa: F811
    templ(lib, 3)
    lib.on = {f"/api/assets/{lib.add('bad.jpg')}/original": lambda h: h.no(404)}
    assert start(nas.api, into="Photos/All")["copied"] == 3
    rows("DELETE FROM immich_assets")
    rows("DELETE FROM immich_folders")
    st = on(nas.api)
    assert st["copied"] == 0 and st["found"] == 3


def test_immich_was_gone_long_before_nasby(nas, lib, monkeypatch):  # noqa: F811
    """Then Immich being away was what was wrong, and the restart has nothing to do with it."""
    from nasby import immich_import
    ids = [lib.add(f"{n}.jpg") for n in range(3)]
    lib.on = {f"/api/assets/{i}": lambda h: h.connection.shutdown(socket.SHUT_RDWR) for i in ids}
    monkeypatch.setattr(immich_import, "PATIENCE", 0.1)
    assert start(nas.api)["reason"] == "away"
    time.sleep(1)
    lib.on = {}
    st = restart(nas.api)
    assert (st["state"], st["reason"]) == ("stopped", "away") and "stays" not in st


@pytest.mark.parametrize("what", ["cancel", "forget", "nothing"])
def test_the_second_one_waits_its_turn(nas, lib, monkeypatch, what):  # noqa: F811
    from nasby import db, immich_import, importer
    dan = nas.account("Dan", ALL, level="admin")
    t = nas.signin("Dan")
    for n in range(3):
        lib.add(f"{n}.jpg")
    crash(monkeypatch, {"url": lib.url, "key": KEY}, t=nas.api, n=1)
    with db.connect() as c:
        immich_import.settle(c)
    crash(monkeypatch, {"url": lib.url, "key": KEY}, by=f"user:{dan}", t=t, n=1)
    go = threading.Event()
    lib.before = lambda p: p == "/api/users/me" and go.wait(20)
    immich_import.at_start()
    try:
        end = time.time() + 20
        while len(immich_import._queue) != 1:
            assert time.time() < end
            time.sleep(0.01)
        waiting, other = (nas.api, t) if immich_import._queue == ["owner"] else (t, nas.api)
        st = get(waiting)["status"]
        assert st["state"] == "running" and st["message"] == "Goes on after the one that's running" and not st["can_go_on"]
        if what != "nothing":
            assert waiting.post(f"/api/import/immich/{what}").status_code == 200
            st = get(waiting)["status"]
            if waiting is nas.api and what == "forget":
                assert st["who"] == f"user:{dan}"            # the owner sees the Admin's now
            elif waiting is t:
                assert st is None if what == "forget" else (st["state"], st["reason"], st["can_go_on"]) == ("stopped", "you", True)
        assert get(other)["status"]["state"] == "running"
    finally:
        go.set()
    while any(x.name == "immich-import" for x in threading.enumerate()):
        time.sleep(0.01)
    assert get(other)["status"]["state"] == "done"
    st = get(waiting)["status"]
    assert st is None if what == "forget" else st["state"] == ("stopped" if what == "cancel" else "done")


def test_room_for_a_phone_and_an_import(nas, lib):  # noqa: F811
    """What a phone still sends is left free by the import, and of the import's own file only what hasn't come counts for a phone."""
    from nasby import accounts, db, photo_backup
    (nas.root / "Photos").mkdir(exist_ok=True)
    (nas.root / "Photos/.nasby-upload-0123abcd").write_bytes(b"x" * 300)
    for i, device, size, tmp in (("a", photo_backup.IMPORT, 1000, ".nasby-upload-0123abcd"), ("b", "Phone", 5000, None)):
        rows("INSERT INTO photo_sends (id, who, device, photo, root, folder, name) VALUES (%s, 'owner', %s, 'p', 'Photos', 'Photos', 'a')", i, device)
        rows("INSERT INTO photo_send_parts (send, kind, ending, size, hash, sha256, tmp) VALUES (%s, 'photo', '.jpg', %s, '', '', %s)", i, size, tmp)
    with db.connect() as c:
        tok = accounts.CURRENT.set(accounts.OWNER)
        try:
            full = str(nas.root / "Photos")
            assert photo_backup.Room(c, phones=True).needed(full) == 5000
            assert photo_backup.Room(c).needed(full) == 5000 + 700
        finally:
            accounts.CURRENT.reset(tok)


@pytest.mark.parametrize("when", ["before", "after"])
def test_stop_while_it_gets_its_names(nas, lib, monkeypatch, when):  # noqa: F811
    from nasby import photo_backup
    a, v = lib.live("IMG_1.HEIC", n=5)
    lib.add("z.jpg")
    real = photo_backup._place

    def place(*x, **k):
        if when == "before":
            assert nas.api.post("/api/import/immich/cancel").status_code == 200
            time.sleep(0.5)
        out = real(*x, **k)
        if when == "after":
            assert nas.api.post("/api/import/immich/cancel").status_code == 200
            time.sleep(0.5)
        return out
    monkeypatch.setattr(photo_backup, "_place", place)
    st = start(nas.api)
    monkeypatch.setattr(photo_backup, "_place", real)
    assert st["reason"] == "you" and not rows("SELECT 1 FROM photo_sends")
    st = on(nas.api)
    assert st["state"] == "done" and sorted(tree(nas, INTO).values()) == sorted(lib.data.values())


def test_last_day_over(nas, lib, monkeypatch):  # noqa: F811
    dan = nas.account("Dan", ALL, level="admin")
    t = nas.signin("Dan")
    for n in range(3):
        lib.add(f"{n}.jpg")
    crash(monkeypatch, {"url": lib.url, "key": KEY}, by=f"user:{dan}", t=t, n=1)
    rows("UPDATE users SET ends_on = current_date - 3 WHERE id = %s", dan)
    lib.asked.clear()
    from nasby import immich_import
    immich_import.at_start()
    time.sleep(1)
    assert not lib.asked and not [p for p in lib.state.iterdir() if KEY in p.read_text()]


def test_the_clock_is_put_back_meanwhile(nas, lib, monkeypatch):  # noqa: F811
    from nasby import immich_import
    lib.add()
    real = immich_import._weigh

    def weigh(c, *a):
        out = real(c, *a)
        c.execute("UPDATE immich_assets SET at = now() + interval '5 seconds'")
        return out
    monkeypatch.setattr(immich_import, "_weigh", weigh)
    st = start(nas.api)
    assert "new" not in states().values() or st["state"] != "done"


def test_cut_works_with_tls(tmp_path):
    from nasby import immich_import
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(tmp_path / "k"), "-out", str(tmp_path / "c"), "-days", "2", "-subj", "/CN=localhost"], check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tmp_path / "c", tmp_path / "k")
    s = socket.create_server(("127.0.0.1", 0))

    def serve():
        one = ctx.wrap_socket(s.accept()[0], server_side=True)
        one.recv(4000)
        time.sleep(20)
    threading.Thread(target=serve, daemon=True).start()
    stop = threading.Event()
    threading.Timer(1, stop.set).start()
    began = time.time()
    with immich_import.Immich(f"https://127.0.0.1:{s.getsockname()[1]}", KEY, stop.is_set) as im:
        im._s.verify = False
        with pytest.raises(immich_import.Halt) as e:
            im.get("/api/users/me")
    assert time.time() - began < 3 and e.value.reason == "you"


def test_partial_file_when_the_drive_goes(nas, lib, monkeypatch, tmp_path):  # noqa: F811
    """The drive is pulled while a film comes: what had come of it is still on it, and is it still known of?"""
    import errno
    from nasby import immich_import
    i = lib.add("film.mp4", clip(1) * 2000, kind="VIDEO")
    away, real = tmp_path / "unplugged", immich_import._sums

    def sums(path):
        (nas.root / "Photos").rename(away)
        raise OSError(errno.EIO, "gone")
    monkeypatch.setattr(immich_import, "_sums", sums)
    st = start(nas.api)
    left = [p.name for p in away.rglob(".nasby-upload*")]
    assert not left or rows("SELECT tmp FROM photo_send_parts")
