"""Attacks on the import from Immich: a process that's killed for real, an Immich that lies, dates that jump, two things at once."""
import json
import os
import random
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid

import pytest

from test_accounts_files import ALL, nas  # noqa: F401
from test_immich_import import INTO, KEY, ME, clip, count, ended, face, found, get, item, lib, lock, names_laid, on, picture, read_by_the_worker, rows, server, start, states, tree, who_is, whole  # noqa: F401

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
    kills, midway, out = 0, 0, ""
    for _ in range(60):
        p = subprocess.Popen([sys.executable, "-c", CHILD, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"),
                              str(nas.root), str(lib.state), lib.url, KEY], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert p.stdout.readline() == "go\n", p.stderr.read()
        try:
            out, err = p.communicate(timeout=rnd.uniform(0.2, 0.7) + kills * 0.03 if kills < 25 else 60)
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
