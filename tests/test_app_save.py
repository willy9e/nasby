"""An app saves a changed file over the original (POST /api/fs/replace): what was there is kept as a version."""
import pytest

from test_accounts_files import nas  # noqa: F401  (a fixture)


def _state(t, iid):
    r = t.get(f"/api/file/{iid}")
    assert r.status_code == 200
    return r.headers["x-onenas-state"]


def _save(t, iid, state, data=b"new words"):
    return t.post("/api/fs/replace", params={"item_id": iid, "state": state}, content=data)


def test_a_changed_file_goes_over_the_original_and_the_original_is_kept(nas):  # noqa: F811
    i = nas.file("Documents/notes.txt", b"old words")
    had = _state(nas.api, i)
    assert nas.api.get(f"/api/items/{i}").json()["state"] == had
    r = _save(nas.api, i, had)
    assert r.status_code == 200, r.text
    assert r.json() == {"path": "Documents/notes.txt", "id": i, "bytes": 9, "state": _state(nas.api, i)}
    assert (nas.root / "Documents/notes.txt").read_bytes() == b"new words"
    assert sorted(p.name for p in (nas.root / "Documents").iterdir() if p.is_file()) == ["notes.txt"]
    (v,) = nas.api.get(f"/api/items/{i}/versions").json()
    assert nas.api.get(f"/api/items/{i}/versions/{v['id']}/file").content == b"old words"


def test_one_that_changed_on_the_nas_stays_as_it_is(nas):  # noqa: F811
    i = nas.file("Documents/notes.txt", b"old words")
    had = _state(nas.api, i)
    (nas.root / "Documents/notes.txt").write_bytes(b"somebody else's words")
    r = _save(nas.api, i, had)
    assert r.status_code == 409 and "changed on the NAS" in r.json()["detail"]
    assert _save(nas.api, i, "").status_code == 400
    assert (nas.root / "Documents/notes.txt").read_bytes() == b"somebody else's words"
    assert not list((nas.root / "Documents").glob(".onenas-*"))


def test_one_saved_while_the_new_one_was_on_its_way_stays(nas, monkeypatch):  # noqa: F811
    from onenas import versions
    i = nas.file("Documents/notes.txt", b"old words")
    had, keep = _state(nas.api, i), versions._keep_now

    def meanwhile(c, it):
        kept = keep(c, it)
        (nas.root / "Documents/notes.txt").write_bytes(b"just saved over the network")
        return kept
    monkeypatch.setattr(versions, "_keep_now", meanwhile)
    assert _save(nas.api, i, had).status_code == 409
    assert (nas.root / "Documents/notes.txt").read_bytes() == b"just saved over the network"


def test_one_whose_original_cant_be_kept_stays(nas, monkeypatch):  # noqa: F811
    from onenas import versions
    i = nas.file("Documents/notes.txt", b"old words")
    had = _state(nas.api, i)
    monkeypatch.setattr(versions, "_keep_now", lambda c, it: False)
    assert _save(nas.api, i, had).status_code == 409
    assert (nas.root / "Documents/notes.txt").read_bytes() == b"old words"


@pytest.mark.parametrize("who,path,code", [("Bob", "Shared/n.txt", 403), ("Ann", "Users/Ann/n.txt", None)])
def test_rights_count(nas, who, path, code):  # noqa: F811
    i = nas.file(path, b"old words")
    had = _state(nas.api, i)
    r = _save(nas.signin(who), i, had)
    if code:
        assert r.status_code == code
        assert (nas.root / path).read_bytes() == b"old words"
    else:
        assert r.status_code == 200, r.text


def test_locked_folders_count(nas):  # noqa: F811
    from onenas import db, locked
    i = nas.file("Vault/n.txt", b"old words")
    had = _state(nas.api, i)
    with db.connect() as c:
        db.set_state(c, "locked_folders", '["Vault"]')
        assert locked.folders(c) == ["Vault"]
    assert _save(nas.api, i, had).status_code == 400
    assert (nas.root / "Vault/n.txt").read_bytes() == b"old words"


def test_the_original_is_surely_kept_before_the_new_one_takes_its_place(nas, monkeypatch):  # noqa: F811
    """Should the database go away right after the swap, what was there is a version all the same."""
    import os

    from onenas import db, files
    i = nas.file("Documents/notes.txt", b"old words")
    had, swap, kept = _state(nas.api, i), os.replace, []

    def swapped(a, b, **k):
        if ".onenas-upload-" in str(a):
            with db.connect() as c:             # another connection sees only what's surely written down
                kept.append(c.execute("SELECT count(*) AS n FROM file_versions WHERE item_id = %s", (i,)).fetchone()["n"])
        return swap(a, b, **k)
    monkeypatch.setattr(files.os, "replace", swapped)
    assert _save(nas.api, i, had).status_code == 200
    assert kept == [1]
