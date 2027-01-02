"""A photo that lies on the NAS as several files (its clip, its RAW, its edit, the edit's clip) is one photo everywhere photos are
shown, and what's done to it is done to all of them. Which file belongs to which is told in one place: _belong in routes/common.py."""
import json
import os
import posixpath
import shutil

import pytest
from conftest import client, reset_db
from test_photo_months import PW, _agree, _month, _months, _shot, _signin

DAY = "2025-06-01T10:00:00"
ALL = ("IMG_0001.HEIC", "IMG_0001.MOV", "IMG_0001.DNG", "IMG_E0001.HEIC", "IMG_E0001.MOV")
KINDS = {"IMG_0001.MOV": "motion", "IMG_0001.DNG": "raw", "IMG_E0001.HEIC": "edit", "IMG_E0001.MOV": "edit_motion"}


@pytest.fixture()
def cl():
    reset_db()
    yield client(addons=())
    from nasby import config
    for top in ("Pics", "Other", "Vault", "Users", "_to_delete"):
        shutil.rmtree(os.path.join(config.DATA_ROOT, top), ignore_errors=True)


def _rows(sql, *p):
    from nasby import db
    with db.connect() as c:
        cur = c.execute(sql, p or None)
        return cur.fetchall() if cur.description else []


def _put(rel, taken=DAY, **more):
    """A file with something of its own in it, and its checksum: what a move and the Trash look at."""
    from nasby import config, extract
    iid = _shot(rel, taken, **more)
    full = os.path.join(config.DATA_ROOT, rel)
    open(full, "wb").write(rel.encode())
    size = os.path.getsize(full)
    _rows("UPDATE items SET size = %s, hash = %s, mtime = to_timestamp(%s) WHERE id = %s", size, extract.file_hash(full, size), os.path.getmtime(full), iid)
    return iid


def _photo(folder="Pics", names=ALL, **more):
    return {n: _put(f"{folder}/{n}", **more) for n in names}


def _there(folder):
    from nasby import config
    full = os.path.join(config.DATA_ROOT, folder)
    return sorted(os.listdir(full)) if os.path.isdir(full) else []


def _line(who, **p):
    return who.get("/api/photos/nas", params=p).json()["items"]


def _ids(rows):
    return [r["id"] for r in rows]


def test_a_photo_of_five_files_is_one(cl):
    got = _photo()
    main = got["IMG_0001.HEIC"]
    [row] = _line(cl)
    assert (row["id"], row["live_id"], row["edit_id"], row["edit_live_id"]) == (main, got["IMG_0001.MOV"], got["IMG_E0001.HEIC"], got["IMG_E0001.MOV"])
    assert "parts" not in row
    assert _months(cl) == {"2025-06": 1}
    _agree(cl)
    assert _months(cl, kind="videos") == {} and _months(cl, kind="photos") == {"2025-06": 1}
    d = cl.get(f"/api/items/{main}").json()
    assert {p["name"]: p["kind"] for p in d["parts"]} == KINDS and all(p["size"] for p in d["parts"])
    assert d["live_id"] == got["IMG_0001.MOV"] and d["edit_id"] == got["IMG_E0001.HEIC"]
    # Browse goes on listing every file, and each opens as itself
    assert sorted(i["name"] for i in cl.get("/api/browse", params={"path": "Pics"}).json()["files"]) == sorted(ALL)


@pytest.mark.parametrize("names, photos", [
    (["IMG_0001 (2).HEIC", "IMG_E0001 (2).HEIC"], ["IMG_0001 (2).HEIC"]),
    (["IMG_0001.HEIC", "IMG_E0001 (2).HEIC"], ["IMG_0001.HEIC", "IMG_E0001 (2).HEIC"]),
    (["IMG_0001 (2).HEIC", "IMG_E0001.HEIC"], ["IMG_0001 (2).HEIC", "IMG_E0001.HEIC"]),
    (["IMG_0001.HEIC", "IMG_E0002.HEIC", "IMG_E10001.HEIC"], ["IMG_0001.HEIC", "IMG_E0002.HEIC", "IMG_E10001.HEIC"]),
    (["Beach.JPG", "Beach-edited.JPG", "Beach.DNG"], ["Beach.JPG"]),
    (["Beach (2).JPG", "Beach-edited (2).JPG"], ["Beach (2).JPG"]),
    (["Beach.JPG", "Beach-edited-more.JPG", "Beach edited.JPG"], ["Beach.JPG", "Beach-edited-more.JPG", "Beach edited.JPG"]),
    (["Shot.png", "Shot.mov"], ["Shot.png", "Shot.mov"]),
    (["Shot.png", "Shot-edited.png"], ["Shot.png"]),
    (["IMG_0003.DNG"], ["IMG_0003.DNG"]),
    (["IMG_E0003.JPG"], ["IMG_E0003.JPG"]),
    (["IMG_0003.DNG", "IMG_E0003.JPG"], ["IMG_0003.DNG"]),
    (["IMG_0004.MOV", "IMG_E0004.MOV"], ["IMG_0004.MOV"]),
    # A photo library copied out of iCloud calls a Live Photo's clip X_HEVC.MOV, and puts a taken name's number behind that
    (["IMG_0005.HEIC", "IMG_0005_HEVC.MOV"], ["IMG_0005.HEIC"]),
    (["IMG_0005-2.HEIC", "IMG_0005_HEVC-2.MOV", "IMG_0005.JPG", "IMG_0005_HEVC.MOV"], ["IMG_0005-2.HEIC", "IMG_0005.JPG"]),
    (["lp_image-7.HEIC", "lp_image_HEVC-7.MOV"], ["lp_image-7.HEIC"]),
    (["IMG_0005 (2).HEIC", "IMG_0005_HEVC (2).MOV"], ["IMG_0005 (2).HEIC"]),
    (["IMG_0005.HEIC", "IMG_E0005.HEIC", "IMG_E0005_HEVC.MOV", "IMG_0005_HEVC.MOV"], ["IMG_0005.HEIC"]),
    (["IMG_0005.HEIC", "IMG_0006_HEVC.MOV"], ["IMG_0005.HEIC", "IMG_0006_HEVC.MOV"]),
    (["IMG_0005.HEIC", "IMG_0005_hevc.MOV", "IMG_0005_HEVC_2.MOV"], ["IMG_0005.HEIC", "IMG_0005_hevc.MOV", "IMG_0005_HEVC_2.MOV"]),
    (["IMG_0005_HEVC.HEIC", "IMG_0005.MOV", "IMG_0005_HEVC.DNG"], ["IMG_0005_HEVC.HEIC", "IMG_0005.MOV"]),
])
def test_which_files_are_one_photo(cl, names, photos):
    for n in names:
        _put(f"Pics/{n}")
    assert sorted(r["name"] for r in _line(cl)) == sorted(photos)
    _agree(cl)


def test_what_isnt_one_photo(cl):
    # In another folder, and with another moment in it: another phone's, whose photo had the same name
    _put("Pics/IMG_0001.HEIC")
    _put("Other/IMG_E0001.HEIC")
    _put("Other/IMG_0001.DNG")
    _put("Pics/IMG_0002.HEIC")
    _put("Pics/IMG_E0002.HEIC", "2024-01-01T10:00:00")
    _put("Pics/IMG_0002.DNG", "2024-01-01T10:00:00")
    _put("Pics/IMG_0003.JPG")                       # a film beside its poster
    _put("Pics/IMG_0003.MOV", meta={"Length": "1:34:00"})
    assert len(_line(cl)) == 7                      # in Other the RAW and the edit are one photo, whose still is gone
    _agree(cl)


def test_the_database_and_python_read_the_names_alike(cl):
    from nasby.routes.common import edit_name, photo_name
    names = [f"A/{n}" for n in ("IMG_0001.HEIC", "IMG_E0001.HEIC", "IMG_E0001 (2).MOV", "IMG_E12.JPG", "IMG_E.JPG", "IMG_EDIT.JPG", "img_e0001.jpg", "XIMG_E0001.JPG", "b-edited.jpg",
                                "b-edited (3).jpg", "b-edited (x).jpg", "-edited.jpg", "IMG_0001-edited.JPG", "IMG_E0001-edited.JPG", "no ending", ".hidden", "a.b.c.jpg", "IMG_E0001 (2) (3).jpg",
                                "line\nIMG_E0001.jpg", "IMG_E٣٣٣٣.jpg", "x (2)-edited.jpg", "IMG_0001_HEVC.MOV", "IMG_0001_HEVC-2.mov",
                                "IMG_0001_HEVC (2).mp4", "IMG_0001_HEVC-2 (3).MoV", "IMG_E0001_HEVC.MOV", "IMG_0001_HEVC.HEIC", "IMG_0001_HEVC", "IMG_0001_hevc.MOV", "_HEVC.MOV",
                                "IMG_0001_HEVC-x.MOV", "IMG_0001_HEVC_HEVC.MOV", "b-edited_HEVC.mov", "IMG_0001_HEVC.MOV.jpg")] + ["IMG_E0001.HEIC", "x.y/IMG_E0001", "IMG_1_HEVC.MOV"]
    for n in names:
        assert _rows("SELECT photo_name(%s) AS p", n)[0]["p"] == photo_name(n)[0], n
    for n in ("A/IMG_0001", "A/IMG_0001 (2)", "A/Beach", "A/Beach (2)"):
        assert photo_name(edit_name(n) + ".jpg") == (n, True), n
    # The clip's own mark makes no edit of it
    assert photo_name("A/IMG_0001_HEVC.MOV") == ("A/IMG_0001", False) and photo_name("A/IMG_0001_HEVC-2.mov") == ("A/IMG_0001-2", False)
    assert photo_name("A/IMG_E0001_HEVC.MOV") == ("A/IMG_0001", True) and photo_name("A/IMG_0001_HEVC.HEIC") == ("A/IMG_0001_HEVC", False)


def test_search_counts_and_lists_videos_without_a_photos_clip(cl):
    got = _photo(names=("IMG_0001.HEIC", "IMG_0001.MOV", "IMG_0002.HEIC", "IMG_0002_HEVC.MOV", "IMG_E0002.HEIC", "IMG_E0002_HEVC.MOV"))
    film, lone = _put("Pics/Holiday.MOV", meta={"Length": "1:34:00"}), _put("Pics/IMG_0009_HEVC.MOV")

    def counted(**p):
        return {k["v"]: k["n"] for k in cl.get("/api/facets", params=p).json()["kind"]}

    def found(**p):
        return sorted(r["id"] for r in cl.get("/api/search", params={"limit": 100, **p}).json()["results"])
    assert counted() == {"image": 3, "video": 2}
    assert found(kind="video") == sorted([film, lone]) and found(kind="video,image") == sorted([film, lone, *(i for n, i in got.items() if n.endswith("HEIC"))])
    assert counted(q="IMG")["video"] == 1 and found(q="IMG", kind="video", mode="keyword") == [lone]
    # Asked for by its ending or its name, a clip is a file like any other
    assert found(q=".mov") == sorted([film, lone, *(i for n, i in got.items() if n.endswith("MOV"))])
    assert got["IMG_0002_HEVC.MOV"] in found(q="IMG_0002_HEVC", mode="keyword")


def test_what_a_move_and_a_rename_take_along(cl):
    got = _photo()
    main = got["IMG_0001.HEIC"]
    assert cl.post("/api/fs/rename", json={"item_id": main, "name": "IMG_0042.HEIC"}).status_code == 200
    assert _there("Pics") == sorted(n.replace("0001", "0042") for n in ALL) and len(_line(cl)) == 1
    assert cl.post("/api/fs/rename", json={"item_id": main, "name": "Beach.HEIC"}).status_code == 200
    beach = ["Beach-edited.HEIC", "Beach-edited.MOV", "Beach.DNG", "Beach.HEIC", "Beach.MOV"]
    assert _there("Pics") == beach and _ids(_line(cl)) == [main]
    # A name one of them would need is taken: nothing is renamed
    _put("Pics/Sea-edited.HEIC")
    assert cl.post("/api/fs/rename", json={"item_id": main, "name": "Sea.HEIC"}).status_code == 409
    assert _there("Pics") == sorted([*beach, "Sea-edited.HEIC"])
    # Where one name is taken, all of them get the same number, and one Undo brings them back
    _put("Other/Beach.DNG", "2020-01-01T10:00:00")
    r = cl.post("/api/fs/move", json={"item_ids": [main], "to": "Other"}).json()
    assert not r["errors"] and r["moved"] == 1
    assert _there("Other") == sorted(["Beach.DNG", "Beach (2).HEIC", "Beach (2).MOV", "Beach (2).DNG", "Beach-edited (2).HEIC", "Beach-edited (2).MOV"])
    [batch] = {m["batch"] for m in _rows("SELECT batch FROM moves WHERE to_path LIKE 'Other/%%'")}
    assert cl.post(f"/api/moves/batch/{batch}/undo").status_code == 200
    assert _there("Pics") == sorted([*beach, "Sea-edited.HEIC"]) and _there("Other") == ["Beach.DNG"]


def test_a_part_in_browse_goes_alone(cl):
    got = _photo()
    assert cl.post("/api/fs/trash", json={"item_ids": [got["IMG_0001.DNG"]]}).json()["trashed"] == 1
    assert _there("Pics") == sorted(set(ALL) - {"IMG_0001.DNG"})
    _put("Other/a.txt")
    assert cl.post("/api/fs/move", json={"item_ids": [got["IMG_0001.MOV"]], "to": "Other"}).json()["moved"] == 1
    assert _there("Other") == ["IMG_0001.MOV", "a.txt"] and len(_there("Pics")) == 3


def test_the_trash_and_back(cl):
    got = _photo()
    main = got["IMG_0001.HEIC"]
    r = cl.post("/api/fs/trash", json={"item_ids": [main]}).json()
    assert not r["errors"] and _there("Pics") == [] and _line(cl) == []
    items = cl.get("/api/trash").json()["items"]
    assert sorted(posixpath.basename(i["from"]) for i in items) == sorted(ALL)
    # Its name is taken meanwhile, by another photo: it comes back beside that one, all of it by one name
    other = _put("Pics/IMG_0001.HEIC", "2021-01-01T10:00:00")
    at = next(i["path"] for i in items if i["from"] == "Pics/IMG_0001.HEIC")
    back = cl.post("/api/trash/restore", json={"paths": [at]}).json()
    assert back["restored"] == 1 and not back["errors"] and back["paths"] == ["Pics/IMG_0001 (2).HEIC"]
    assert _there("Pics") == sorted(["IMG_0001.HEIC", "IMG_0001 (2).HEIC", "IMG_0001 (2).MOV", "IMG_0001 (2).DNG", "IMG_E0001 (2).HEIC", "IMG_E0001 (2).MOV"])
    assert sorted(_ids(_line(cl))) == sorted([main, other]) and cl.get("/api/trash").json()["items"] == []


def test_only_what_went_with_it_comes_back(cl):
    got = _photo()
    cl.post("/api/fs/trash", json={"item_ids": [got["IMG_0001.DNG"]]})
    cl.post("/api/fs/trash", json={"item_ids": [got["IMG_0001.HEIC"]]})
    at = {i["from"]: i["path"] for i in cl.get("/api/trash").json()["items"]}
    assert cl.post("/api/trash/restore", json={"paths": [at["Pics/IMG_E0001.HEIC"]]}).json()["restored"] == 1       # a part alone comes alone
    assert _there("Pics") == ["IMG_E0001.HEIC"]
    assert cl.post("/api/trash/restore", json={"paths": [at["Pics/IMG_0001.HEIC"]]}).json()["restored"] == 1
    assert _there("Pics") == sorted(set(ALL) - {"IMG_0001.DNG"})


def test_all_of_it_picked_in_browse(cl):
    got = _photo()
    assert cl.post("/api/fs/trash", json={"item_ids": list(got.values())}).json()["trashed"] == 5
    at = [i["path"] for i in cl.get("/api/trash").json()["items"]]
    back = cl.post("/api/trash/restore", json={"paths": at}).json()
    assert back["restored"] == 5 and not back["errors"] and _there("Pics") == sorted(ALL)


def test_a_bulk_rename_keeps_a_photo_together(cl):
    got = _photo()
    ids, body = [got["IMG_0001.HEIC"]], {"pattern": "Trip {n}"}
    rows = cl.post("/api/rename/preview", json={"ids": ids, **body}).json()["rows"]
    assert len(rows) == 5 and not [r for r in rows if r["error"]]
    names = sorted(posixpath.basename(r["to"]) for r in rows)
    stem = os.path.splitext(next(n for n in names if n.endswith(".DNG")))[0]
    assert names == sorted([f"{stem}.HEIC", f"{stem}.MOV", f"{stem}.DNG", f"{stem}-edited.HEIC", f"{stem}-edited.MOV"])


def test_marks_and_the_archive(cl):
    got = _photo()
    main = got["IMG_0001.HEIC"]
    assert cl.post("/api/photos/marks", json={"ids": [main], "archived": True, "favorite": True}).status_code == 200
    assert _line(cl) == [] and _months(cl) == {}
    assert _ids(_line(cl, archived=1)) == [main] and _months(cl, archived=1) == {"2025-06": 1}


def test_sensitive_goes_for_all_of_it(cl):
    from nasby import db, sensitive
    got = _photo()
    main = got["IMG_0001.HEIC"]
    said = lambda: {r["name"]: bool(r["sensitive"]) for r in _rows("SELECT name, sensitive FROM items")}        # noqa: E731
    assert cl.post(f"/api/items/{main}/sensitive", json={"on": True}).status_code == 200
    assert all(said().values())
    assert cl.post(f"/api/items/{main}/sensitive", json={"on": False}).status_code == 200
    assert not any(said().values())
    # The edit alone is marked: it's no part of a photo that isn't, or that one would show it
    assert cl.post(f"/api/items/{got['IMG_E0001.HEIC']}/sensitive", json={"on": True}).status_code == 200
    row = next(r for r in _line(cl) if r["id"] == main)
    assert "edit_id" not in row and not said()["IMG_0001.HEIC"]
    assert "IMG_E0001.HEIC" not in [p["name"] for p in cl.get(f"/api/items/{main}").json()["parts"]]
    # What came later than the mark gets it, without the AI
    _rows("UPDATE items SET sensitive = NULL, sensitive_by = NULL")
    _rows("UPDATE items SET sensitive = true WHERE id = %s", main)
    with db.connect() as c:
        assert sensitive.pass_on(c) == 4 and sensitive.pass_on(c) == 0
    assert all(said().values())


def test_albums_people_and_the_map(cl):
    got = _photo(meta={"geo:lat": "10.5", "geo:long": "20.5"})
    main = got["IMG_0001.HEIC"]
    aid = cl.post("/api/albums", json={"name": "Trip"}).json()["id"]
    assert cl.put(f"/api/albums/{aid}", json={"add": list(got.values())}).status_code == 200
    page = cl.get(f"/api/albums/{aid}").json()
    assert (page["total"], _ids(page["items"]), page["items"][0]["edit_id"]) == (1, [main], got["IMG_E0001.HEIC"])
    assert next(a for a in cl.get("/api/albums").json() if a["id"] == aid)["files"] == 1
    pid = _rows("INSERT INTO people (name) VALUES ('Ann') RETURNING id")[0]["id"]
    for n in ("IMG_0001.HEIC", "IMG_E0001.HEIC", "IMG_0001.DNG"):
        _rows("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.9, %s::vector, %s)", got[n], [0.2, 0.2, 0.3, 0.3], str([0.1] * 128), pid)
    photos = cl.get(f"/api/people/{pid}").json()["photos"]
    assert _ids(photos) == [main] and photos[0]["edit_id"] == got["IMG_E0001.HEIC"]
    pins = cl.get("/api/map/points").json()["files"]
    assert [(p["id"], p["edit_id"]) for p in pins] == [(main, got["IMG_E0001.HEIC"])]


def test_similar_and_duplicates_leave_a_photo_whole(cl):
    got = _photo()
    _rows("UPDATE items SET phash = 77, sharp = 5, px = 12000000 WHERE kind = 'image'")
    assert cl.get("/api/similar").json()["total"] == 0
    # An edit that's the same to the byte as its photo isn't offered against it
    from nasby import config
    data = open(os.path.join(config.DATA_ROOT, "Pics/IMG_0001.HEIC"), "rb").read()
    open(os.path.join(config.DATA_ROOT, "Pics/IMG_E0001.HEIC"), "wb").write(data)
    _rows("UPDATE items e SET hash = m.hash, size = m.size FROM items m WHERE m.id = %s AND e.id = %s", got["IMG_0001.HEIC"], got["IMG_E0001.HEIC"])
    assert cl.get("/api/duplicates").json()["total_groups"] == 0
    assert not cl.get(f"/api/items/{got['IMG_0001.HEIC']}").json().get("copies")


def test_a_worse_shot_goes_whole(cl):
    from nasby import config
    got = _photo()
    better = _put("Pics/IMG_0009.HEIC", "2025-06-01T10:00:01")
    _rows("UPDATE items SET phash = 77, sharp = 5, px = 12000000 WHERE id = ANY(%s)", [got["IMG_0001.HEIC"], better])
    _rows("UPDATE items SET sharp = 9 WHERE id = %s", better)
    [group] = cl.get("/api/similar").json()["groups"]
    assert sorted(_ids(group["photos"])) == sorted([got["IMG_0001.HEIC"], better])
    r = cl.post("/api/similar/keep", json={"keep": better, "remove": [got["IMG_0001.HEIC"]]})
    assert r.status_code == 200, r.text
    assert _there("Pics") == ["IMG_0009.HEIC"] and os.path.isdir(os.path.join(config.DATA_ROOT, "_to_delete"))


def test_each_account_hears_only_of_what_it_sees(cl):
    """As the owner, an Admin, an Editor and an account kept to one folder, with a locked folder there."""
    pics, vault = _photo(), _photo("Vault", taken="2025-02-01T10:00:00")
    for name, more in (("Ada", {"level": "admin"}), ("Ed", {"level": "editor", "everything": True}), ("Kit", {"level": "editor", "folders": ["Pics"]})):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, **more})
        assert r.status_code == 200, r.text
    ids = {a["name"]: a["id"] for a in cl.get("/api/accounts").json()}
    assert cl.post("/api/locked", json={"path": "Vault"}).status_code == 200
    main, secret = pics["IMG_0001.HEIC"], vault["IMG_0001.HEIC"]
    for name in ("Ada", "Ed", "Kit"):
        who = _signin(name)
        d = who.get(f"/api/items/{main}").json()
        assert {p["name"]: p["kind"] for p in d["parts"]} == KINDS, name
        assert who.get(f"/api/items/{secret}").status_code in (403, 404), name
        assert not who.post("/api/fs/trash", json={"item_ids": [secret]}).json().get("trashed"), name
        if name != "Kit":
            assert _ids(_line(who)) == [main] and _months(who) == {"2025-06": 1}, name
    assert _there("Vault") == sorted(ALL)
    # An account made to hide sensitive pictures: a part that's marked is neither named nor counted, the photo stays
    assert cl.post(f"/api/items/{pics['IMG_0001.DNG']}/sensitive", json={"on": True}).status_code == 200
    assert cl.put(f"/api/accounts/{ids['Ed']}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    ed = _signin("Ed")
    d = ed.get(f"/api/items/{main}").json()
    assert "raw" not in [p["kind"] for p in d["parts"]] and "IMG_0001.DNG" not in json.dumps(d)
    r = ed.post("/api/fs/trash", json={"item_ids": [main]})
    assert "DNG" not in r.text and _there("Pics") == ["IMG_0001.DNG"]
    assert _month(ed, "2025-06") == []


def test_history_takes_the_trash_back_in_one_go(cl):
    got = _photo()
    cl.post("/api/fs/trash", json={"item_ids": [got["IMG_0001.HEIC"]]})
    [batch] = {m["batch"] for m in _rows("SELECT batch FROM moves")}
    r = cl.post(f"/api/moves/batch/{batch}/undo")
    assert r.status_code == 200, r.text
    assert _there("Pics") == sorted(ALL) and _ids(_line(cl)) == [got["IMG_0001.HEIC"]]


def test_two_photos_put_back_at_once(cl):
    one, two = _photo(), _photo("Other")
    assert cl.post("/api/fs/trash", json={"item_ids": [one["IMG_0001.HEIC"], two["IMG_0001.HEIC"]]}).json()["trashed"] == 2
    at = [i["path"] for i in cl.get("/api/trash").json()["items"] if i["from"].endswith("IMG_0001.HEIC")]
    assert cl.post("/api/trash/restore", json={"paths": at}).json()["restored"] == 2
    assert _there("Pics") == _there("Other") == sorted(ALL)


def test_a_smart_album_and_one_lent_to_somebody(cl):
    got = _photo()
    r = cl.post("/api/albums", json={"name": "June", "smart": {"folder": "Pics"}})
    page = cl.get(f"/api/albums/{r.json()['id']}").json()
    assert (page["total"], _ids(page["items"])) == (1, [got["IMG_0001.HEIC"]])
    # Lent to an account that can't open the folder: the photo, and not a word of its other files
    assert cl.post("/api/accounts", json={"name": "Kit", "password": PW, "level": "viewer", "folders": ["Other"]}).status_code == 200
    kit_id = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kit")
    aid = cl.post("/api/albums", json={"name": "Trip"}).json()["id"]
    cl.put(f"/api/albums/{aid}", json={"add": list(got.values())})
    r = cl.put(f"/api/albums/{aid}/share", json={"users": [kit_id]})
    assert r.status_code == 200, r.text
    kit = _signin("Kit")
    page = kit.get(f"/api/albums/{aid}").json()
    assert (page["total"], _ids(page["items"])) == (1, [got["IMG_0001.HEIC"]])
    assert not {"edit_id", "edit_v", "edit_live_id", "live_id", "parts"} & set(page["items"][0])
    for n in KINDS:
        assert kit.get(f"/api/file/{got[n]}").status_code in (403, 404), n
    # As it was edited: what was cropped away isn't lent. Whoever can open the folder gets the file they ask for
    at = f"/api/albums/{aid}/file/{got['IMG_0001.HEIC']}"
    assert kit.get(at).content == b"Pics/IMG_E0001.HEIC"
    assert cl.get(at).content == b"Pics/IMG_0001.HEIC"
    # Nor how new its edit is. So its picture's address stays when a later edit takes the earlier one's place, and it's
    # asked for again each time: unchanged, the NAS says just that
    from PIL import Image

    from nasby import config
    for n in ("IMG_0001.HEIC", "IMG_E0001.HEIC"):
        Image.new("RGB", (60, 40), "red" if "E" in n else "blue").save(os.path.join(config.DATA_ROOT, "Pics", n), "JPEG")
    small = f"/api/albums/{aid}/thumb/{got['IMG_0001.HEIC']}"
    lent, mine = kit.get(small), cl.get(small)
    assert lent.status_code == mine.status_code == 200
    assert lent.headers["cache-control"] == "private, no-cache" and mine.headers["cache-control"] == "private, max-age=604800"
    assert kit.get(small, headers={"If-None-Match": lent.headers["etag"]}).status_code == 304


def test_cleanup_offers_no_photo_against_its_own_files(cl):
    _photo()
    _rows("UPDATE items SET phash = 77, sharp = 5, px = 12000000, hash = 'same', size = 5 WHERE kind = 'image'")
    assert "IMG_" not in cl.get("/api/cleanup").text
