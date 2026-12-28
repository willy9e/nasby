"""A search that is nothing but file endings (".zip", "*.jpg, .png") lists the files that end so, and nothing else."""
import json
import os
import shutil

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"


@pytest.fixture()
def cl():
    reset_db()
    shutil.rmtree(f"{NAS}/Ends", ignore_errors=True)
    yield client(addons=())
    shutil.rmtree(f"{NAS}/Ends", ignore_errors=True)


def _file(name, **cols):
    from onenas import db, scanner
    os.makedirs(f"{NAS}/Ends", exist_ok=True)
    with open(f"{NAS}/Ends/{name}", "wb") as f:
        f.write(b"x")
    with db.connect() as c:
        i = scanner.index_one(c, f"Ends/{name}")
        cols = {"status": "done", **cols}
        c.execute(f"UPDATE items SET {', '.join(k + ' = %s' for k in cols)} WHERE id = %s", [*cols.values(), i])
    return i


def _some():
    """Two archives, and files that only speak of zips."""
    return {n: _file(n, **cols) for n, cols in {
        "backup.zip": {}, "Holiday.ZIP": {}, "all.tar.gz": {}, "log.gz": {},
        "zip codes.txt": {"text_content": "every zip in the state, zip by zip"},
        "old.zip.txt": {"text_content": "what was in the zip"},
        "beach.jpg": {"tags": ["zip"], "title": "zip"}, "cat.png": {}}.items()}


def _names(cl, q, **more):
    r = cl.get("/api/search", params={"q": q, **more}).json()
    assert r["total"] == len(r["results"]) and "corrected" not in r
    return sorted(x["name"] for x in r["results"])


def test_an_ending_lists_only_the_files_that_end_so(cl):
    _some()
    for q in (".zip", "*.zip", " .ZIP "):
        for mode in ("hybrid", "keyword", "semantic"):
            assert _names(cl, q, mode=mode) == ["Holiday.ZIP", "backup.zip"], (q, mode)
    assert _names(cl, ".jpg .png") == _names(cl, "*.jpg, *.png") == ["beach.jpg", "cat.png"]
    assert _names(cl, ".gz") == ["all.tar.gz", "log.gz"] and _names(cl, ".tar.gz") == ["all.tar.gz"]
    assert _names(cl, ".rar") == []                                            # an ending all the same: none here, so none are shown
    assert _names(cl, ".zip", kind="image") == []


def test_words_are_still_words(cl):
    _some()
    _file("dotnet.txt", text_content="A book about .NET and what it is for")
    assert "zip codes.txt" in _names(cl, "zip", mode="keyword")                 # no dot: the word
    assert "zip codes.txt" in _names(cl, "zip codes", mode="keyword")
    assert _names(cl, ".net", mode="keyword") == ["dotnet.txt"]                  # no kind of file, and nothing here ends so
    assert _names(cl, "backup .zip", mode="keyword") != ["Holiday.ZIP", "backup.zip"]


def test_the_filters_beside_it_count_the_same_files(cl):
    _some()
    f = cl.get("/api/facets", params={"q": ".zip"}).json()
    assert f["kind"] == [{"v": "archive", "n": 2}] and f["tag"] == []


def test_archives_that_are_left_out_come_when_theyre_asked_for_by_ending(cl):
    _some()
    assert _names(cl, ".zip", not_kind="archive") == ["Holiday.ZIP", "backup.zip"]
    assert _names(cl, "backup", mode="keyword", not_kind="archive") == []


def test_what_the_box_offers_while_typing(cl):
    _some()
    offered = lambda q: sorted(x["name"] for x in cl.get("/api/suggest", params={"q": q}).json()["files"])
    assert offered(".zip") == offered(".zi") == ["Holiday.ZIP", "backup.zip"]
    assert offered(".rar") == []
    assert "zip codes.txt" in offered("zip")


def test_the_bell_of_a_saved_search_counts_them_too(cl):
    from onenas import db, notify
    with db.connect() as c:
        c.execute("INSERT INTO saved_searches (name, params, watch) VALUES ('Zips', %s, true)", (json.dumps({"q": ".zip"}),))
        assert notify.watch_alerts(c) == []
    _some()
    with db.connect() as c:
        assert [m[0] for m in notify.watch_alerts(c)] == ["2 new in “Zips”"]


def test_photos_that_look_like_an_ending_arent_looked_for(cl, monkeypatch):
    """".zip" was looked for as "a photo of .zip", and whatever photos came nearest stood over the files."""
    from onenas import config, pictures
    ids = _some()
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)

    def looked(q):
        raise AssertionError(f"looked for a photo of {q}")
    monkeypatch.setattr(pictures, "text_vector", looked)
    found = lambda q, **p: [x["id"] for x in cl.get("/api/pictures/search", params={"q": q, **p}).json()["items"]]
    assert found(".zip") == []
    assert found(".jpg") == [ids["beach.jpg"]] and found(".jpg", kind="videos") == []


def test_immich_is_asked_for_the_name_and_not_for_what_it_looks_like(cl, monkeypatch):
    from onenas.connectors import immich

    def looked(*a, **k):
        raise AssertionError("looked for a photo of an ending")
    monkeypatch.setattr(immich, "smart_search", looked)
    found = lambda q, **p: [x["name"] for x in cl.get("/api/photos", params={"q": q, **p}).json()["results"]]
    assert found(".zip") == []                      # the stand-in for Immich answers with all it has, whatever the name
    assert found(".jpg") == ["x.jpg"] and found(".mov .jpg") == ["x.jpg", "clip.mov"] and found(".mov", kind="photos") == []
