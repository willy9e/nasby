"""A file that comes in pieces (upload_pieces.py): it arrives whole, once, goes on where it stopped, and gets no further than
the same file in one request would."""
import hashlib
import json
import os
import threading
import time

import pytest
from fastapi.testclient import TestClient

from test_accounts_files import ALL, nas  # noqa: F401  (nas: a fixture)

P = 1000                                # a piece, here
FILM = hashlib.shake_128(b"film").digest(2500)          # three pieces


@pytest.fixture(autouse=True)
def small(monkeypatch):
    from nasby import upload_pieces
    monkeypatch.setattr(upload_pieces, "PIECE", P)


def ask(t, path="Shared", name="film.mkv", data=FILM, status=200, modified=1798173000000, size=None):
    r = t.post("/api/fs/upload/pieces", json={"path": path, "name": name, "size": len(data) if size is None else size, "modified": modified})
    assert r.status_code == status, r.text
    return r.json()


def put(t, send, n, data=FILM, status=200, at="/api/fs/upload/pieces"):
    r = t.put(f"{at}/{send}/{n}", content=data[n * P:(n + 1) * P])
    assert r.status_code == status, r.text
    return r.json()


def rows(sql, *a):
    from nasby import db
    with db.connect() as c:
        r = c.execute(sql, a)
        return r.fetchall() if r.description else []


def locked(*folders):
    from nasby import db
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(list(folders)))


def there(nas, sub="Shared"):  # noqa: F811
    top = nas.root / sub
    return {str(p.relative_to(top)): p.read_bytes() for p in top.rglob("*") if p.is_file() and p.name != "a.pdf"} if top.exists() else {}


def halves(nas):  # noqa: F811
    return sorted(str(p.relative_to(nas.root)) for p in nas.root.rglob(".nasby-upload-*"))


# ---------------------------------------------------------------- the plain case
def test_a_file_in_pieces_arrives_whole_and_never_overwrites(nas):  # noqa: F811
    nas.file("Shared/film.mkv", b"another film")
    a = ask(nas.api)
    assert a["piece"] == P and a["left"] == [0, 1, 2]
    assert put(nas.api, a["id"], 0) == {"done": False, "left": 2}
    assert put(nas.api, a["id"], 1) == {"done": False, "left": 1}
    assert len(halves(nas)) == 1
    listed = nas.api.get("/api/browse", params={"path": "Shared"}).text
    assert ".nasby-" not in listed
    out = put(nas.api, a["id"], 2)
    assert out == {"done": True, "path": "Shared/film (2).mkv", "bytes": 2500, "id": out["id"]}
    assert there(nas) == {"film.mkv": b"another film", "film (2).mkv": FILM} and not halves(nas)
    assert rows("SELECT path FROM items WHERE id = %s", out["id"]) == [{"path": "Shared/film (2).mkv"}]
    assert len(rows("SELECT 1 FROM file_events WHERE kind = 'added' AND path = 'Shared/film (2).mkv'")) == 1
    assert put(nas.api, a["id"], 2) == out                  # the answer got lost: asked again, nothing is stored
    assert put(nas.api, a["id"], 0) == out and len(there(nas)) == 2
    assert (nas.root / "Shared/film (2).mkv").stat().st_mode & 0o777 == (nas.root / "Shared").stat().st_mode & 0o666


def test_pieces_in_any_order_and_one_twice(nas):  # noqa: F811
    a = ask(nas.api)
    put(nas.api, a["id"], 2)
    assert put(nas.api, a["id"], 2) == {"done": False, "left": 2}
    nas.api.put(f"/api/fs/upload/pieces/{a['id']}/2", content=b"x" * 500)          # it's there: heard out and not written
    put(nas.api, a["id"], 0)
    assert put(nas.api, a["id"], 1)["done"]
    assert there(nas) == {"film.mkv": FILM}


def test_a_piece_of_the_wrong_length_is_not_written_down(nas):  # noqa: F811
    a = ask(nas.api)
    for n, body in ((0, FILM[:999]), (0, FILM[:1001]), (2, FILM[:1000]), (2, b"")):
        r = nas.api.put(f"/api/fs/upload/pieces/{a['id']}/{n}", content=body)
        assert r.status_code == 400 and r.json()["detail"] == f"That piece has to be {P if n < 2 else 500} bytes", r.text
    chunks = (b"y" * 700 for _ in range(2))                 # no length said beforehand
    assert nas.api.put(f"/api/fs/upload/pieces/{a['id']}/0", content=chunks).status_code == 400
    assert rows("SELECT got FROM upload_sends") == [{"got": []}] and there(nas, "Shared").keys() == {os.path.basename(h) for h in halves(nas)}
    for n in (3, -1):
        assert nas.api.put(f"/api/fs/upload/pieces/{a['id']}/{n}", content=b"x").status_code in (404, 405, 422)


@pytest.mark.parametrize("size,status,why", [(0, 400, "empty"), (20 * 1024 ** 3 + 1, 413, "bigger than 20 GB"), (-1, 400, "empty")])
def test_a_size_that_isnt_taken(nas, size, status, why):  # noqa: F811
    assert why in ask(nas.api, size=size, status=status)["detail"]


def test_a_full_disk_is_said_at_the_start(nas, monkeypatch):  # noqa: F811
    import shutil
    from collections import namedtuple
    monkeypatch.setattr(shutil, "disk_usage", lambda p: namedtuple("U", "total used free")(10_000, 9_000, 1_000))
    assert ask(nas.api, status=413)["detail"] == "There isn't enough free space on this NAS for that file"
    assert not rows("SELECT 1 FROM upload_sends")


# ---------------------------------------------------------------- going on
def test_asked_again_it_goes_on_where_it_stopped(nas):  # noqa: F811
    a = ask(nas.api)
    put(nas.api, a["id"], 1)
    assert ask(nas.api) == {"id": a["id"], "piece": P, "left": [0, 2]}
    assert ask(nas.api, modified=5)["id"] != a["id"]            # another date: another file
    assert ask(nas.api, path="Users/Bob")["id"] != a["id"]
    os.unlink(nas.root / halves(nas)[0])                        # the hidden half went away meanwhile
    assert ask(nas.api) == {"id": a["id"], "piece": P, "left": [0, 1, 2]}
    assert rows("SELECT tmp, got FROM upload_sends WHERE id = %s", a["id"]) == [{"tmp": None, "got": []}]
    put(nas.api, a["id"], 1)
    os.unlink(nas.root / halves(nas)[0])
    assert "isn't there any more" in put(nas.api, a["id"], 0, status=409)["detail"]
    assert ask(nas.api)["left"] == [0, 1, 2]
    for n in (0, 1, 2):
        out = put(nas.api, a["id"], n)
    assert out["done"] and there(nas) == {"film.mkv": FILM}


def test_all_of_it_here_without_a_name_gets_one_with_the_last_piece_again(nas, monkeypatch):  # noqa: F811
    import errno
    from nasby import organize
    a = ask(nas.api)
    put(nas.api, a["id"], 0), put(nas.api, a["id"], 1)
    real = organize.place

    def full(tmp, want):
        raise OSError(errno.ENOSPC, "full")
    monkeypatch.setattr(organize, "place", full)
    assert put(nas.api, a["id"], 2, status=507)["detail"] == "The NAS is full"
    monkeypatch.setattr(organize, "place", real)
    assert ask(nas.api) == {"id": a["id"], "piece": P, "left": [2]}
    assert put(nas.api, a["id"], 2)["done"] and there(nas) == {"film.mkv": FILM}


def test_two_last_pieces_at_once_place_it_once(nas, monkeypatch):  # noqa: F811
    from nasby import organize
    a = ask(nas.api)
    put(nas.api, a["id"], 0), put(nas.api, a["id"], 1)
    real, other, answers = organize.match_owner, [], []

    def meanwhile(path, ref):
        monkeypatch.setattr(organize, "match_owner", real)
        other.append(threading.Thread(target=lambda: answers.append(put(nas.api, a["id"], 2))))
        other[0].start()
        time.sleep(0.5)                 # it's there and waits
        real(path, ref)
    monkeypatch.setattr(organize, "match_owner", meanwhile)
    first = put(nas.api, a["id"], 2)
    other[0].join(20)
    assert answers == [first] and first["id"] and there(nas) == {"film.mkv": FILM}


def test_giving_up_takes_the_half_and_only_ones_own(nas):  # noqa: F811
    ann, bob = nas.signin("Ann"), nas.signin("Bob")
    a = ask(ann)
    put(ann, a["id"], 0)
    for t in (bob, nas.api):
        assert put(t, a["id"], 1, status=404)["detail"] == "There's no upload like that. Send the file again"
        assert t.delete(f"/api/fs/upload/pieces/{a['id']}").status_code == 404
    assert len(halves(nas)) == 1
    assert ann.delete(f"/api/fs/upload/pieces/{a['id']}").json() == {"ok": True}
    assert not halves(nas) and not rows("SELECT 1 FROM upload_sends")
    put(ann, a["id"], 1, status=404)


def test_one_that_arrived_cant_be_given_up(nas):  # noqa: F811
    a = ask(nas.api)
    for n in (0, 1, 2):
        put(nas.api, a["id"], n)
    assert nas.api.delete(f"/api/fs/upload/pieces/{a['id']}").status_code == 409 and there(nas) == {"film.mkv": FILM}


# ---------------------------------------------------------------- who may
@pytest.fixture()
def four(nas):  # noqa: F811
    nas.account("Boss", ALL, level="admin"), nas.account("Ed", ALL, level="editor")
    nas.account("Kay", ("add",), folders=("Kept",), level="contributor")
    for d in ("Kept", "Vault"):
        (nas.root / d).mkdir()
    locked("Vault")
    nas.who = {"owner": nas.api, **{n: nas.signin(n) for n in ("Boss", "Ed", "Kay", "Bob")}}
    return nas


def test_each_goes_only_where_it_may_add(four):
    may = {"owner": {"Shared", "Kept", "Users/Ann"}, "Boss": {"Shared", "Kept", "Users/Ann"}, "Ed": {"Shared", "Kept"}, "Kay": {"Kept"}, "Bob": set()}
    for who, t in four.who.items():
        for place in ("Shared", "Kept", "Vault", "Users/Ann"):
            r = t.post("/api/fs/upload/pieces", json={"path": place, "name": "f.bin", "size": 2500, "modified": 1})
            assert (r.status_code == 200) == (place in may[who]), (who, place, r.text)
            if who != "owner" and place == "Vault":         # of a locked folder they read what they read of one that isn't there
                gone = t.post("/api/fs/upload/pieces", json={"path": "Nowhere", "name": "f.bin", "size": 2500, "modified": 1})
                assert "lock" not in r.text.lower() and (r.status_code, r.json()) == (gone.status_code, gone.json()), (who, r.text, gone.text)
        own = f"Users/{who}"
        if who in ("Bob", "Ed"):
            assert t.post("/api/fs/upload/pieces", json={"path": own, "name": "f.bin", "size": 2500, "modified": 1}).status_code == 200


def test_a_folder_locked_after_the_start_takes_no_more(four):
    sends = {who: ask(t, path="Kept" if who == "Kay" else "Shared", name=f"{who}.mkv")["id"] for who, t in four.who.items() if who != "Bob"}
    for who, send in sends.items():
        put(four.who[who], send, 0)
    before = {h: (four.root / h).read_bytes() for h in halves(four)}
    locked("Vault", "Shared", "Kept")
    for who, send in sends.items():
        for n in (0, 1):
            r = four.who[who].put(f"/api/fs/upload/pieces/{send}/{n}", content=FILM[n * P:(n + 1) * P])
            assert r.status_code in (400, 403, 404), (who, r.text)
            assert ("locked" in r.text) == (who == "owner"), (who, r.text)
    assert {h: (four.root / h).read_bytes() for h in halves(four)} == before
    # given up all the same: nothing in the locked folder is touched
    assert four.who["Ed"].delete(f"/api/fs/upload/pieces/{sends['Ed']}").json() == {"ok": True}
    assert {h: (four.root / h).read_bytes() for h in halves(four)} == before
    locked()
    assert put(four.who["Boss"], sends["Boss"], 1)["left"] == 1


def test_an_account_that_may_not_add_any_more_is_refused(nas):  # noqa: F811
    bob_id = nas.bob
    nas.give(bob_id, "add")
    bob = nas.signin("Bob")
    a = ask(bob)
    put(bob, a["id"], 0)
    nas.give(bob_id)
    assert put(nas.signin("Bob"), a["id"], 1, status=403)["detail"]
    assert rows("SELECT got FROM upload_sends") == [{"got": [0]}]


# ---------------------------------------------------------------- through a link
@pytest.fixture()
def link(nas):  # noqa: F811
    from nasby import api
    (nas.root / "Shared/In").mkdir()
    r = nas.api.post("/api/upload-links", json={"folder": "Shared/In", "title": "Send"})
    nas.token = r.json()["url"].rsplit("/", 1)[1]
    nas.at = f"/u/{nas.token}/pieces"
    nas.out = TestClient(api.app, base_url="http://share.example.com:8090")          # through the door for links
    return nas


def lask(nas, name="film.mkv", who="Zoe", data=FILM, status=200, size=None, token=None):  # noqa: F811
    r = nas.out.post(f"/u/{token or nas.token}/pieces", json={"name": name, "who": who, "size": len(data) if size is None else size, "modified": 7})
    assert r.status_code == status, r.text
    return r.json()


def lput(nas, send, n, data=FILM, status=200):  # noqa: F811
    return put(nas.out, send, n, data, status, at=nas.at)


def counted():
    r, = rows("SELECT files, bytes FROM upload_links ORDER BY id LIMIT 1")
    return r["files"], r["bytes"]


def test_through_a_link(link):
    a = lask(link)
    assert a["left"] == [0, 1, 2]
    lput(link, a["id"], 0)
    assert lask(link) == {**a, "left": [1, 2]}
    assert lask(link, who="Yan")["id"] != a["id"]
    lput(link, a["id"], 1)
    assert counted() == (0, 0)
    assert lput(link, a["id"], 2) == {"done": True, "bytes": 2500}              # where it went says what else is there
    assert lput(link, a["id"], 2) == {"done": True, "bytes": 2500} and counted() == (1, 2500)
    assert (link.root / "Shared/In/Zoe/film.mkv").read_bytes() == FILM
    assert rows("SELECT 1 FROM items WHERE path = 'Shared/In/Zoe/film.mkv'")
    assert rows("SELECT 1 FROM activity WHERE detail = 'Received Shared/In/Zoe/film.mkv through an upload link'")
    b = lask(link)
    for n in (0, 1, 2):
        lput(link, b["id"], n)
    assert (link.root / "Shared/In/Zoe/film (2).mkv").read_bytes() == FILM


def test_the_links_room(link):
    rows("UPDATE upload_links SET max_bytes = 4999")
    assert "more than this link has room for" in lask(link, size=5000, status=413)["detail"]
    a, b = lask(link, name="a.mkv"), lask(link, name="b.mkv")       # both fit by themselves
    lput(link, a["id"], 0), lput(link, a["id"], 1)
    lput(link, b["id"], 0), lput(link, b["id"], 1)
    rows("UPDATE upload_links SET bytes = 2500")                    # another came meanwhile
    assert "room" in lput(link, a["id"], 2, status=413)["detail"]
    rows("UPDATE upload_links SET bytes = 0")
    assert lput(link, a["id"], 2)["done"]
    assert "room" in lput(link, b["id"], 2, status=413)["detail"]   # 4999 - 2500 isn't room for it
    assert counted() == (1, 2500)


def test_the_room_is_looked_at_once_more_when_it_gets_its_name(link, monkeypatch):
    from nasby import upload_pieces
    rows("UPDATE upload_links SET max_bytes = 3000")
    a = lask(link, name="a.mkv")
    lput(link, a["id"], 0), lput(link, a["id"], 1)
    written = upload_pieces._written

    def then(*a):                                                   # another gets its name right after this one's questions
        written(*a)
        rows("UPDATE upload_links SET bytes = 600")
    monkeypatch.setattr(upload_pieces, "_written", then)
    assert "room" in lput(link, a["id"], 2, status=413)["detail"]
    assert counted() == (0, 600) and not halves(link) and not rows("SELECT 1 FROM upload_sends")
    assert not (link.root / "Shared/In/Zoe/a.mkv").exists()


def test_halves_dont_add_up_to_more_than_the_link_takes(link):
    rows("UPDATE upload_links SET max_bytes = 3000")
    a, b = lask(link, name="a.mkv"), lask(link, name="b.mkv")
    lput(link, a["id"], 0), lput(link, a["id"], 1), lput(link, b["id"], 0)
    assert "room" in lput(link, b["id"], 1, status=413)["detail"]
    assert "room" in lask(link, name="c.mkv", status=413)["detail"]
    assert link.out.delete(f"{link.at}/{a['id']}").json() == {"ok": True}
    assert lput(link, b["id"], 1)["left"] == 1


def test_a_link_asks_all_it_asks_of_one_request(link):
    from nasby import uploads
    a = lask(link)
    lput(link, a["id"], 0)
    assert lask(link, name="../x", status=400) and lask(link, who="w" * 61, status=400)
    rows("UPDATE upload_links SET files = %s", uploads.MAX_FILES)
    lput(link, a["id"], 1, status=413), lask(link, status=413)
    rows("UPDATE upload_links SET files = 0")
    locked("Shared/In")
    r = lput(link, a["id"], 1, status=409)
    assert r["detail"] == "The folder this link points to isn't there any more" == lask(link, status=409)["detail"]
    locked()
    lput(link, a["id"], 1)
    rows("UPDATE upload_links SET revoked_at = now()")
    assert lput(link, a["id"], 2, status=404)["detail"] == "This link has ended"
    assert lask(link, status=404) and link.out.delete(f"{link.at}/{a['id']}").status_code == 404


def test_a_renamed_folder_takes_the_half_along(link):
    a = lask(link, who="")
    lput(link, a["id"], 0)
    assert link.api.post("/api/fs/rename", json={"path": "Shared/In", "name": "Out"}).status_code == 200
    lput(link, a["id"], 1)
    assert lput(link, a["id"], 2)["done"] and (link.root / "Shared/Out/film.mkv").read_bytes() == FILM


def test_ids_dont_cross(link):
    other = link.api.post("/api/upload-links", json={"folder": "Shared", "title": "Two"}).json()["url"].rsplit("/", 1)[1]
    a, mine = lask(link), ask(link.api)
    assert put(link.out, a["id"], 0, status=404, at=f"/u/{other}/pieces")
    assert put(link.out, mine["id"], 0, status=404, at=link.at)
    assert put(link.api, a["id"], 0, status=404)
    assert link.out.delete(f"/u/{other}/pieces/{a['id']}").status_code == 404
    assert link.out.delete(f"{link.at}/{mine['id']}").status_code == 404
    assert link.api.delete(f"/api/fs/upload/pieces/{a['id']}").status_code == 404
    assert len(rows("SELECT 1 FROM upload_sends")) == 2


def test_the_door_lets_these_three_through(link):
    from nasby import door
    u, send = "/u/" + "t" * 43, "s" * 24
    assert door.may("POST", f"{u}/pieces") and door.may("PUT", f"{u}/pieces/{send}/0") and door.may("DELETE", f"{u}/pieces/{send}")
    for m, p in (("POST", f"{u}/pieces/"), ("POST", f"{u}/pieces/{send}"), ("PUT", f"{u}/pieces/{send}"), ("PUT", f"{u}/pieces/{send}/0/extra"),
                 ("DELETE", f"{u}/pieces/{send}/0"), ("DELETE", f"{u}/pieces"), ("GET", f"{u}/pieces"), ("PUT", f"{u}/pieces/x/1/extra"),
                 ("DELETE", f"/api/fs/upload/pieces/{send}"), ("POST", "/api/fs/upload/pieces")):
        assert not door.may(m, p), (m, p)
    assert link.out.post("/api/fs/upload/pieces", json={}).status_code == 404


# ---------------------------------------------------------------- by itself
def _old():
    rows("UPDATE upload_sends SET at = now() - interval '8 days'")


def test_a_week_without_a_piece_and_its_forgotten(nas, monkeypatch):  # noqa: F811
    from nasby import db, storage, upload_pieces

    def clear():
        with db.connect() as c:
            return upload_pieces.clear(c)
    a = ask(nas.api)
    put(nas.api, a["id"], 0)
    assert clear() == 0
    _old()
    locked("Shared")
    assert clear() == 0 and len(halves(nas)) == 1
    locked()
    with monkeypatch.context() as m:
        m.setattr(storage, "not_there", lambda c, rel: "That drive isn't connected")
        assert clear() == 0 and len(halves(nas)) == 1
    assert clear() == 1 and not halves(nas) and not rows("SELECT 1 FROM upload_sends")


def test_a_waiting_half_isnt_put_into_the_trash(nas, monkeypatch):  # noqa: F811
    from nasby import db, files, scanner
    a = ask(nas.api)
    put(nas.api, a["id"], 0)
    waits = halves(nas)[0]
    (nas.root / "Shared/.nasby-upload-orphaned").write_bytes(b"half")
    monkeypatch.setattr(files, "UNFINISHED_DAYS", 0)
    with db.connect() as c:
        scanner.scan(c)
        assert files.clear_unfinished(c) == 1
    assert halves(nas) and waits in halves(nas) and not (nas.root / "Shared/.nasby-upload-orphaned").exists()
    assert put(nas.api, a["id"], 1)["left"] == 1


def test_the_table_is_made_once_and_again(nas):  # noqa: F811
    from nasby import db
    ask(nas.api)
    db.init(), db.init()
    assert len(rows("SELECT 1 FROM upload_sends")) == 1
