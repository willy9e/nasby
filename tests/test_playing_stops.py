"""A film that's playing stops for whoever may no longer see it: locked, marked sensitive, or out of the account's folders."""
import shutil
import subprocess
from datetime import datetime, timezone

import pytest
from conftest import client, reset_db

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")

PW = "Probe-Horse-77-Long"
ALL = ["add", "organize", "delete", "share", "ask", "addons"]


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("film") / "a.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x120:r=10:d=30", "-c:v", "mpeg4", p], check=True, capture_output=True, timeout=120)
    return p


@pytest.fixture
def nas(film, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from nasby import api, auth, config, db, player, rights
    reset_db()
    owner = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    pw = auth.hash_password(PW)

    class Nas:
        api_ = owner

        def account(self, name, level="viewer", folders=()):
            role, disabled = rights.legacy(level, ALL, list(folders), None, False)
            with db.connect() as c:
                c.execute("INSERT INTO users (name, pw_hash, level, rights, folders, role, disabled) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                          (name, pw, level, ALL, list(folders), role, disabled))
            auth.reset_limits()
            t = TestClient(api.app)
            assert t.post("/api/login", json={"name": name, "password": PW}).status_code == 200
            return t

        def file(self, path):
            full = tmp_path / path
            full.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(film, full)
            with db.connect() as c:
                return c.execute("INSERT INTO items (path, name, ext, size, mtime, status) VALUES (%s, %s, '.mkv', %s, %s, 'done') RETURNING id",
                                 (path, full.name, full.stat().st_size, datetime.fromtimestamp(full.stat().st_mtime, timezone.utc))).fetchone()["id"]

        def play(self, who, i):
            """The list of pieces and the first piece of a viewing that has begun and answers."""
            r = who.post(f"/api/play/{i}/start", json={})
            assert r.status_code == 200, r.text
            urls = [r.json()["url"], r.json()["url"].rsplit("/", 1)[0] + "/00000.ts"]
            assert codes(who, urls) == [200, 200]
            return urls

    yield Nas()
    with player._lock:
        for sid in list(player._sessions):
            player._stop(sid)


def codes(who, urls):
    return [who.get(u).status_code for u in urls]


def test_locked_while_it_plays(nas):
    i = nas.file("Vault/a.mkv")
    boss = nas.account("Boss", "admin")
    on_owner, on_boss = nas.play(nas.api_, i), nas.play(boss, i)
    assert nas.api_.post("/api/locked", json={"path": "Vault"}).status_code == 200
    assert codes(boss, on_boss) == [404, 404]
    assert codes(nas.api_, on_owner) == [404, 404]


def test_marked_sensitive_while_it_plays(nas):
    i = nas.file("Shared/a.mkv")
    eve, sam = nas.account("Eve"), nas.account("Sam")
    assert eve.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    on_eve, on_sam = nas.play(eve, i), nas.play(sam, i)
    assert nas.api_.post(f"/api/items/{i}/sensitive", json={"on": True}).status_code == 200
    assert codes(eve, on_eve) == [404, 404]
    assert codes(sam, on_sam) == [200, 200]          # who only blurs them may still watch


def test_moved_out_of_an_accounts_folders_while_it_plays(nas):
    from nasby import db
    i = nas.file("Kids/a.mkv")
    kim = nas.account("Kim", folders=["Kids"])
    on_kim = nas.play(kim, i)
    with db.connect() as c:
        c.execute("UPDATE items SET path = 'Shared/a.mkv' WHERE id = %s", (i,))
    assert codes(kim, on_kim) == [404, 404]
