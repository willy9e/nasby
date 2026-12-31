"""Favorites and the archive of Photos (marks.py): each account's own, of what it can see, and they stay with the file."""
import os
import shutil

import pytest
from conftest import client, reset_db
from test_photo_months import PW, _agree, _months, _shot, _signin


@pytest.fixture()
def cl():
    reset_db()
    yield client(addons=())
    from nasby import config
    for top in ("Pics", "Vault", "Docs", "Users", "_to_delete"):
        shutil.rmtree(os.path.join(config.DATA_ROOT, top), ignore_errors=True)


def _mark(who, *ids, **said):
    return who.post("/api/photos/marks", json={"ids": list(ids), **said})


def _line(who, **p):
    return [r["id"] for r in who.get("/api/photos/nas", params=p).json()["items"]]


def _people(cl):
    for name, more in (("Ada", {"level": "admin"}), ("Ed", {"level": "editor", "everything": True}), ("Vi", {"level": "viewer", "everything": True}),
                       ("Kit", {"level": "viewer", "folders": ["Pics"]})):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, **more})
        assert r.status_code == 200, r.text
    return {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}


def test_favorites_and_the_archive(cl):
    a, b, v = (_shot(f"Pics/{n}", f"2025-0{i}-01T10:00:00", **({"meta": {"Length": "0:34"}} if n.endswith("v") else {}))
               for i, n in ((3, "a.jpg"), (2, "b.jpg"), (1, "v.mov")))
    assert cl.get("/api/config").json()["photo_marks"] is True
    assert _mark(cl, a, v, favorite=True).json() == {"ok": True, "ids": sorted([a, v])}
    assert _line(cl) == [a, b, v] and _line(cl, favorites=1) == [a, v] and _line(cl, favorites=1, kind="videos") == [v]
    assert {r["id"]: (r["favorite"], r["archived"]) for r in cl.get("/api/photos/nas").json()["items"]} == {a: (True, False), b: (False, False), v: (True, False)}
    # Archived: out of Photos and of Favorites, but the heart stays
    assert _mark(cl, a, archived=True).status_code == 200
    assert _line(cl) == [b, v] and _line(cl, favorites=1) == [v] and _line(cl, archived=1) == [a]
    assert cl.get("/api/photos/nas?archived=1").json()["items"][0]["favorite"] is True
    for p in ({}, {"favorites": 1}, {"archived": 1}):
        _agree(cl, **p)
    # and everywhere else as before
    assert a in [i["id"] for i in cl.get("/api/search?q=a.jpg").json()["results"]] and cl.get(f"/api/items/{a}").status_code == 200
    assert _mark(cl, a, archived=False).status_code == 200
    assert _line(cl) == [a, b, v] and _line(cl, favorites=1) == [a, v] and _line(cl, archived=1) == []
    # Nothing said of it any more: nothing kept
    from nasby import db
    _mark(cl, a, v, favorite=False)
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM photo_marks").fetchone()["n"] == 0


def test_a_live_photo_is_one_in_each(cl):
    still = _shot("Pics/IMG_1.HEIC", "2025-06-01T10:00:00")
    _shot("Pics/IMG_1.MOV", "2025-06-01T10:00:00", meta={"Length": "0:03"})
    other = _shot("Pics/x.jpg", "2025-05-01T10:00:00")
    _mark(cl, still, favorite=True)
    assert _months(cl, favorites=1) == {"2025-06": 1}
    _mark(cl, still, archived=True)
    assert _line(cl) == [other] and _months(cl) == {"2025-05": 1}       # its video doesn't stay behind
    assert _months(cl, archived=1) == {"2025-06": 1} and cl.get("/api/photos/nas?archived=1").json()["items"][0]["live_id"]
    for p in ({}, {"favorites": 1}, {"archived": 1}):
        _agree(cl, **p)


def test_what_isnt_a_mark_is_refused(cl):
    a, pdf = _shot("Pics/a.jpg"), _shot("Pics/p.pdf")
    for body in ({}, {"ids": [a]}, {"ids": [a], "favorite": "yes"}, {"ids": [a], "favorite": 1}, {"ids": [a], "archived": None}, {"ids": ["x"], "favorite": True}, {"ids": a, "favorite": True}):
        assert cl.post("/api/photos/marks", json=body).status_code == 400, body
    assert _mark(cl, a, a, pdf, 999999, favorite=True).json()["ids"] == [a]
    assert _mark(cl, favorite=True).json()["ids"] == []


def test_each_account_has_its_own(cl):
    ids = _people(cl)
    a, b = _shot("Pics/a.jpg", "2025-06-01T10:00:00"), _shot("Pics/b.jpg", "2025-05-01T10:00:00")
    ada, ed, vi = (_signin(n) for n in ("Ada", "Ed", "Vi"))
    assert _mark(vi, a, favorite=True, archived=True).json()["ids"] == [a]      # it takes no switch: nothing changes for others
    assert _line(vi) == [b] and _line(vi, archived=1) == [a]
    for who in (cl, ada, ed):
        assert _line(who) == [a, b] and _line(who, archived=1) == _line(who, favorites=1) == []
        assert not any(r["favorite"] or r["archived"] for r in who.get("/api/photos/nas").json()["items"])
    # An account that goes takes its marks along
    assert cl.delete(f"/api/accounts/{ids['Vi']}").status_code == 200
    from nasby import db
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM photo_marks").fetchone()["n"] == 0


def test_only_of_what_it_can_see(cl):
    ids = _people(cl)
    mine, docs, home, shy = _shot("Pics/a.jpg"), _shot("Docs/b.jpg"), _shot("Users/Ada/c.jpg"), _shot("Docs/d.jpg", sensitive=True)
    kit, ed = _signin("Kit"), _signin("Ed")
    r = _mark(ed, mine, docs, home, favorite=True)
    assert r.json()["ids"] == [mine, docs]                              # not in another's own folder, and it isn't told so
    assert _mark(cl, mine, docs, home, shy, favorite=True).json()["ids"] == [mine, docs, home, shy]
    # Photos isn't there for an account kept to some folders, so neither are these
    assert _mark(kit, mine, favorite=True).status_code == 403
    assert _mark(kit, docs, favorite=True).status_code == 403
    # What it can't see any more isn't shown either, though it was marked
    assert cl.post("/api/locked", json={"path": "Docs"}).status_code == 200
    assert _line(ed, favorites=1) == [mine]
    # An album lends a photo without saying anything of it
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [mine, home]}).json()["id"]
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [ids["Ed"]]}).status_code == 200
    got = {i["id"]: i for i in ed.get(f"/api/albums/{aid}").json()["items"]}
    assert got[mine]["favorite"] is True and got[mine]["archived"] is False
    assert "favorite" not in got[home] and "archived" not in got[home]


def test_they_stay_with_the_file(cl):
    """Moved, renamed, in the Trash and back, and only its capitals changed."""
    a = _shot("Pics/a.jpg", "2025-06-01T10:00:00")
    _mark(cl, a, favorite=True, archived=True)

    def here(name):
        got = cl.get("/api/photos/nas?archived=1").json()["items"]
        assert [(r["path"], r["favorite"], r["archived"]) for r in got] == [(name, True, True)]
        return got[0]["id"]
    assert cl.post("/api/fs/rename", json={"item_id": a, "name": "A.jpg"}).status_code == 200
    here("Pics/A.jpg")
    assert cl.post("/api/fs/folder", json={"path": "Pics", "name": "New"}).status_code == 200
    r = cl.post("/api/fs/move", json={"item_ids": [a], "to": "Pics/New"})
    assert r.status_code == 200, r.text
    i = here("Pics/New/A.jpg")
    r = cl.post("/api/fs/trash", json={"item_ids": [i]})
    assert r.status_code == 200, r.text
    assert _line(cl, archived=1) == _line(cl) == []
    from nasby import db
    with db.connect() as c:
        kept = c.execute("SELECT path FROM trash_kept").fetchone()["path"]
    r = cl.post("/api/trash/restore", json={"paths": [kept]})
    assert r.status_code == 200, r.text
    assert here("Pics/New/A.jpg") == i


def test_a_mark_shows_at_once(cl, monkeypatch):
    """The months are kept in memory for a while: not past a mark."""
    monkeypatch.setenv("NASBY_MEMO", "1")
    a = _shot("Pics/a.jpg", "2025-06-01T10:00:00")
    _shot("Pics/b.jpg", "2025-05-01T10:00:00")
    assert _months(cl) == {"2025-06": 1, "2025-05": 1} and _months(cl, favorites=1) == {}
    _mark(cl, a, favorite=True)
    assert _months(cl, favorites=1) == {"2025-06": 1}
    _mark(cl, a, archived=True)
    assert _months(cl) == {"2025-05": 1} and _months(cl, archived=1) == {"2025-06": 1}
    _mark(cl, a, archived=False)
    assert _months(cl) == {"2025-06": 1, "2025-05": 1}


def test_many_at_once(cl):
    """The same photos marked by several requests at a time, in one order and the other: none is refused, and the last word counts."""
    from concurrent.futures import ThreadPoolExecutor
    ids = [_shot(f"Pics/{i:03}.jpg", "2025-06-01T10:00:00") for i in range(200)]

    def go(k):
        return {_mark(cl, *ids[::-1 if k % 2 else 1], **{"favorite" if k % 3 else "archived": bool(k // 6 % 2)}).status_code for _ in range(2)}
    with ThreadPoolExecutor(8) as pool:
        assert set().union(*pool.map(go, range(48))) == {200}
    _mark(cl, *ids, favorite=True, archived=False)
    assert _months(cl, favorites=1) == {"2025-06": 200}
