"""Immich's photos are the owner's alone until Settings opens them to the other accounts: Immich knows nothing of the folders
that are locked in Nasby. An account kept to folders and an Apple TV don't get them either way."""
import shutil

import pytest
from conftest import PIC, VID, client, reset_db
from test_tv_accounts import PW, _add, _anyone, _run, _tv

CAPTION = "a zebrawood canoe"
WHO = ("Ada", "Eddie", "Vera")                  # an Admin, an Editor, a Viewer: the switch is about them
NEVER = ("Kim", "TV")                           # kept to a folder, and the owner on an Apple TV
IDS: dict[str, int] = {}


@pytest.fixture(scope="module")
def owner():
    from nasby import config, scanner, db
    reset_db()
    cl = client(("ai",))
    shutil.rmtree(config.DATA_ROOT, ignore_errors=True)
    from PIL import Image
    import os
    for rel in ("Photos/beach.jpg", "Stream/swing.jpg"):
        os.makedirs(os.path.dirname(os.path.join(config.DATA_ROOT, rel)), exist_ok=True)
        Image.new("RGB", (40, 30), (len(rel), 90, 40)).save(os.path.join(config.DATA_ROOT, rel))
        with db.connect() as c:
            IDS[rel] = scanner.index_one(c, rel)
    _run("""UPDATE items SET status = 'done', meta = '{"geo:lat": "35.05", "geo:long": "24.5"}'""")
    _run("INSERT INTO photo_captions (asset_id, caption, type, taken) VALUES (%s, %s, 'IMAGE', '2025-06-01T10:00:00')", PIC, CAPTION)
    _run("INSERT INTO immich_sensitive (asset_id, sensitive, by) VALUES (%s, false, 'you')", VID)
    for name, level, folders in (("Ada", "admin", []), ("Eddie", "editor", []), ("Vera", "viewer", []), ("Kim", "viewer", ["Stream"])):
        r = cl.post("/api/accounts", json={"name": name, "password": PW, "level": level, **({"folders": folders} if folders else {"everything": True})})
        assert r.status_code == 200, r.text
    yield cl
    shutil.rmtree(config.DATA_ROOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def afresh(owner):
    from nasby import auth
    auth.reset_limits()
    _open(owner, False)
    yield
    _open(owner, False)


def _open(owner, on):
    r = owner.put("/api/settings", json={"immich_others": on})
    assert r.status_code == 200, r.text


def _as(owner, name):
    if name == "Owner":
        return owner
    cl = _anyone()
    if name == "TV":
        _run("DELETE FROM tvs")
        _, key = _tv(owner)
        _add(owner, key, account="owner")
        r = cl.post("/api/tv/open", json={"id": _run("SELECT max(id) AS id FROM tv_accounts")[0]["id"]}, headers={"X-Nasby-TV-Key": key})
    else:
        r = cl.post("/api/login", json={"name": name, "password": PW})
    assert r.status_code == 200, r.text
    return cl


def _sees(cl):
    """Each way there is to Immich's photos, and whether something of them comes through it."""
    def ok(url):
        r = cl.get(url)
        assert r.status_code in (200, 403, 404), (url, r.status_code, r.text)
        return r.json() if r.status_code == 200 and "json" in r.headers["content-type"] else r
    def some(url, key):
        got = ok(url)
        return isinstance(got, dict) and bool(got.get(key))
    def says(url, *words):
        r = cl.get(url)
        return r.status_code == 200 and any(w in r.text for w in words)
    return {"list": some("/api/photos/timeline", "items"),
            "count": some("/api/photos/timeline/months", "months"),
            "map marker": says("/api/map/points", PIC),
            "caption search": says("/api/photos?q=zebrawood", CAPTION),
            "picture": cl.get(f"/api/immich/thumb/{PIC}").status_code == 200,
            "details": cl.get(f"/api/immich/asset/{PIC}").status_code == 200,
            "video": cl.get(f"/api/immich/video/{VID}").status_code == 200}


ALL = dict.fromkeys(("list", "count", "map marker", "caption search", "picture", "details", "video"), True)
NONE = dict.fromkeys(ALL, False)


@pytest.mark.parametrize("on", [False, True])
def test_the_owner_sees_immich_either_way(owner, on):
    _open(owner, on)
    assert _sees(owner) == ALL
    assert owner.get("/api/config").json()["immich"] is True


@pytest.mark.parametrize("name", WHO)
def test_closed_to_the_others_until_the_owner_opens_it(owner, name):
    cl = _as(owner, name)
    assert _sees(cl) == NONE
    _open(owner, True)
    assert _sees(cl) == ALL
    _open(owner, False)                                    # and closed again at once
    assert _sees(cl) == NONE


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("name", NEVER)
def test_never_to_an_account_kept_to_folders_or_an_apple_tv(owner, name, on):
    cl = _as(owner, name)
    _open(owner, on)
    assert _sees(cl) == NONE


def test_the_setting_starts_off(owner):
    from nasby import config
    assert config._START["IMMICH_OTHERS"] is False


@pytest.mark.parametrize("name", [*WHO, "Kim"])
def test_photos_is_as_on_a_nas_without_immich(owner, name):
    """What the web page and the apps go by: nothing offered, and the NAS's own photos in their place, on the Map too."""
    cl = _as(owner, name)
    assert cl.put("/api/prefs", json={"photos.source": "immich"}).status_code == 200
    cfg = cl.get("/api/config").json()
    assert (cfg["immich"], cfg["immich_url"], cfg["ui"]["photos.source"]) == (False, "", "both")
    assert cl.get("/api/prefs").json()["prefs"]["photos.source"] == "both"
    if name != "Kim":              # these three are refused to an account kept to folders as a whole
        assert cl.get("/api/photos").json() == {"enabled": False, "results": []}
        assert cl.get("/api/photos/timeline").json() == {"enabled": False, "items": [], "next": None}
        # the NAS's own photos in your photo folders were left to Immich there: without it they have their pins
        assert {f["id"] for f in cl.get("/api/map/points").json()["files"]} == set(IDS.values())
        assert cl.get("/api/stats").json()["immich"] is (name == "Ada")        # an Admin's Status page is about the connection
        _open(owner, True)
        cfg = cl.get("/api/config").json()
        assert (cfg["immich"], cfg["ui"]["photos.source"]) == (True, "immich")          # their own choice was kept
    cl.put("/api/prefs", json={"photos.source": "both"})


def test_only_the_owner_turns_it_on(owner):
    ada = _as(owner, "Ada")
    r = ada.put("/api/settings", json={"immich_others": True})
    assert r.status_code == 403 and r.json()["detail"] == "Only the owner can say who sees Immich's photos"
    assert ada.put("/api/settings", json={"immich_others": False}).status_code == 200        # as it is: a page sends all its fields
    assert _sees(ada) == NONE


def test_an_admin_is_told_no_numbers_of_immichs_photos(owner):
    ada = _as(owner, "Ada")
    of = lambda cl: (cl.get("/api/sensitive").json()["immich_checked"], cl.get("/api/connections").json()["captions"])
    assert of(owner) == (1, 1)
    assert of(ada) == (0, None)
    assert "photo_captions:" in owner.get("/api/diagnostics").text
    assert "photo_captions" not in ada.get("/api/diagnostics").text and "immich_sensitive" not in ada.get("/api/diagnostics").text
    _open(owner, True)
    assert of(ada) == (1, 1)


def test_the_describing_job_tells_an_admin_nothing_of_them(owner, monkeypatch):
    from nasby import tasks
    monkeypatch.setattr(tasks, "_captions_on", lambda: True)
    _run("INSERT INTO task_counts (key, slot, at, n) VALUES ('captions', date_trunc('hour', now()), now(), 7)")
    row = lambda cl: next(t for t in cl.get("/api/tasks").json()["tasks"] if t["key"] == "captions")
    assert row(owner)["day"] == 7 and "described" in row(owner)["why"]
    got = row(_as(owner, "Ada"))
    assert (got["day"], got["hour"], got["last"], got["left"], got["why"]) == (0, 0, None, None, "")
    _run("DELETE FROM task_counts")


def test_marking_one_of_them_is_refused_too(owner):
    eddie = _as(owner, "Eddie")
    assert eddie.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": True}).status_code == 404
    assert not _run("SELECT 1 FROM immich_sensitive WHERE asset_id = %s", PIC)
    _open(owner, True)
    assert eddie.post(f"/api/immich/asset/{PIC}/sensitive", json={"on": True}).status_code == 200
    _run("DELETE FROM immich_sensitive WHERE asset_id = %s", PIC)


def test_another_accounts_browser_asks_again_for_each_picture(owner):
    assert owner.get(f"/api/immich/thumb/{PIC}").headers["cache-control"] == "private, max-age=86400"
    _open(owner, True)
    assert _as(owner, "Vera").get(f"/api/immich/thumb/{PIC}").headers["cache-control"] == "private, no-cache"


def test_a_video_thats_playing_stops_when_its_closed(owner, monkeypatch):
    from nasby import config
    from nasby.connectors import immich

    class Playing:
        status_code, headers = 200, {"Content-Type": "video/mp4"}

        def iter_content(self, size):
            yield b"first "
            config.IMMICH_OTHERS = False            # the owner turns the switch off meanwhile
            yield b"second"

        def close(self):
            pass

    vera = _as(owner, "Vera")
    _open(owner, True)
    monkeypatch.setattr(immich, "video_stream", lambda *a: Playing())
    assert vera.get(f"/api/immich/video/{VID}").content == b"first "


def test_an_admin_cant_send_immichs_key_somewhere_else(owner):
    """Nasby sends the saved key to whatever address Immich has: an Admin who could change the address would hold the key, and the photos."""
    from nasby import config
    ada = _as(owner, "Ada")
    was = config.IMMICH_URL
    r = ada.put("/api/settings", json={"immich_url": "http://elsewhere.test:2283"})
    assert r.status_code == 403 and r.json()["detail"] == "Only the owner can change where Immich is and its key"
    assert ada.put("/api/settings", json={"immich_api_key": "another"}).status_code == 403
    assert config.IMMICH_URL == was
    assert ada.put("/api/settings", json={"immich_url": was}).status_code == 200              # as it is: a page sends all its fields
