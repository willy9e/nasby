"""A shared album lends its files to an account, not where they are: of a file that account can't open itself, the album
tells no folder, tags, category or summary (albums.get_album)."""
import io
import os
import shutil

import pytest
from conftest import client, reset_db
from PIL import Image
from test_photo_months import PW, _shot, _signin

# What each file's folder, tags, category and summary are about. A reply with any of a word's in it has told of that file
MINE, OUTSIDE, HOME, SHUT = "kingfisher", "quartz", "heron", "marmalade"


@pytest.fixture()
def cl():
    reset_db()
    yield client(addons=())
    from nasby import config
    for top in ("Pics", "quartz clinic", "marmalade vault", "Users"):
        shutil.rmtree(os.path.join(config.DATA_ROOT, top), ignore_errors=True)


def _told(word):
    return {"summary": f"{word} summary", "category": f"{word} category", "tags": [f"{word} tag"]}


def _file(rel, word=None, live=False):
    """A real photo, so that a thumbnail can be made of it, with a Live Photo's few seconds beside it where asked."""
    from nasby import config
    iid = _shot(rel, "2025-06-01T10:00:00", **(_told(word) if word else {}))
    jpg = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(jpg, "JPEG")
    open(os.path.join(config.DATA_ROOT, rel), "wb").write(jpg.getvalue())
    if live:
        _shot(os.path.splitext(rel)[0] + ".MOV", meta={"Length": "0:02"})
    return iid


def _accounts(cl):
    for name, more in (("Ada", {"level": "admin"}), ("Ed", {"level": "editor", "everything": True}), ("Kit", {"level": "viewer", "folders": ["Pics"]})):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, **more})
        assert r.status_code == 200, r.text
    return {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}


def _album(who, aid):
    r = who.get(f"/api/albums/{aid}")
    assert r.status_code == 200, r.text
    return r.text.lower(), {i["id"]: i for i in r.json()["items"]}


def _whole(item, rel, word):
    assert item["path"] == rel
    assert {k: item[k] for k in ("summary", "category", "tags")} == _told(word)


def _bare(item, name):
    """What the album still says of a file that account can't open: enough to show it."""
    assert item["name"] == name and item["kind"] == "image" and item["taken"].startswith("2025-06-01") and "sensitive" in item and not item["sensitive"]
    assert item["path"] == ""                        # empty and not left out: released apps want it there
    assert not {"tags", "summary", "category", "live_id"} & set(item)


def test_a_shared_album_tells_no_folder_an_account_cant_open(cl):
    ids = _accounts(cl)
    mine = _file("Pics/kingfisher walk/a.jpg", MINE, live=True)
    outside = _file("quartz clinic/b.jpg", OUTSIDE, live=True)
    home = _file("Users/Ada/heron dossier/c.jpg", HOME)
    shut = _file("marmalade vault/d.jpg", SHUT)
    aid = cl.post("/api/albums", json={"name": "Trip", "items": [mine, outside, home, shut]}).json()["id"]
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [ids["Ada"], ids["Ed"], ids["Kit"]]}).status_code == 200
    assert cl.post("/api/locked", json={"path": "marmalade vault"}).status_code == 200

    kit = _signin("Kit")
    text, got = _album(kit, aid)
    assert set(got) == {mine, outside, home}
    assert not [w for w in (OUTSIDE, HOME, SHUT) if w in text], text
    _bare(got[outside], "b.jpg")
    _bare(got[home], "c.jpg")
    _whole(got[mine], "Pics/kingfisher walk/a.jpg", MINE)
    assert "live_id" in got[mine]
    for way in ("thumb", "file"):                    # the album still lends the picture itself
        r = kit.get(f"/api/albums/{aid}/{way}/{outside}")
        assert r.status_code == 200 and r.content, way

    text, got = _album(_signin("Ed"), aid)
    assert set(got) == {mine, outside, home}
    assert not [w for w in (HOME, SHUT) if w in text], text
    _bare(got[home], "c.jpg")
    _whole(got[mine], "Pics/kingfisher walk/a.jpg", MINE)
    _whole(got[outside], "quartz clinic/b.jpg", OUTSIDE)
    assert "live_id" in got[outside]

    # Locking a folder takes its files out of the index, so no album has them any more, the owner's neither
    for who in (_signin("Ada"), cl):
        text, got = _album(who, aid)
        assert set(got) == {mine, outside, home} and SHUT not in text, text
        _whole(got[mine], "Pics/kingfisher walk/a.jpg", MINE)
        _whole(got[outside], "quartz clinic/b.jpg", OUTSIDE)
        _whole(got[home], "Users/Ada/heron dossier/c.jpg", HOME)


def test_nor_in_an_album_of_its_own_that_others_add_to(cl):
    ids = _accounts(cl)
    mine = _file("Pics/kingfisher walk/a.jpg", MINE)
    outside = _file("quartz clinic/b.jpg", OUTSIDE)
    kit = _signin("Kit")
    r = kit.post("/api/albums", json={"name": "Ours", "items": [mine]})
    assert r.status_code == 200, r.text
    aid = r.json()["id"]
    assert cl.put(f"/api/albums/{aid}", json={"others_add": True}).status_code == 200
    assert cl.put(f"/api/albums/{aid}/share", json={"users": [ids["Ed"]]}).status_code == 200
    r = _signin("Ed").put(f"/api/albums/{aid}", json={"add": [outside]})
    assert r.status_code == 200 and r.json()["added"] == 1, r.text

    text, got = _album(kit, aid)
    assert set(got) == {mine, outside} and OUTSIDE not in text, text
    _bare(got[outside], "b.jpg")
    _whole(got[mine], "Pics/kingfisher walk/a.jpg", MINE)
