"""A shared movie's page: the player has its room before the browser knows anything of the movie (a bare <video>
is 300 by 150 until then, and stays so for a file the browser can't read), and the page says which kinds may not play."""
import os
import re

import pytest

from conftest import client, reset_db


@pytest.fixture(scope="module")
def nas():
    reset_db()
    cl = client()
    from nasby import config, db, scanner
    os.makedirs(os.path.join(config.DATA_ROOT, "Films"), exist_ok=True)
    for name in ("a.mkv", "b.mp4"):
        with open(os.path.join(config.DATA_ROOT, "Films", name), "wb") as f:
            f.write(b"\0" * 64)
    with db.connect() as c:
        scanner.scan(c)
        cl.ids = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM items WHERE path LIKE 'Films/%'").fetchall()}
    return cl


def page(nas, name, **how):
    url = nas.post("/api/shares", json={"item_id": nas.ids[name], **how}).json()["url"]
    r = nas.get("/s/" + url.split("/s/")[1])
    assert r.status_code == 200
    return r.text


def test_the_player_has_its_room_before_the_movie_is_read(nas):
    from nasby import shares
    rule = ";".join(re.findall(r"\.media video\{([^}]*)\}", shares.CSS))
    assert ";width:100%" in ";" + rule and "aspect-ratio:16/9" in rule
    video = re.search(r"<video[^>]*>", page(nas, "a.mkv"))
    assert video and f'poster="/s/' in video.group(0) and f'/t/{nas.ids["a.mkv"]}?size=large"' in video.group(0)


def test_it_says_when_a_kind_of_movie_may_not_play(nas):
    assert "Not every browser plays .mkv movies. Download it to watch." in page(nas, "a.mkv")
    only = page(nas, "a.mkv", download=False)
    assert "Not every browser plays .mkv movies, so it may not play here." in only and "Download" not in only
    assert "Not every browser" not in page(nas, "b.mp4")
