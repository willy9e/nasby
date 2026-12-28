"""Each folder has a number of its own in the listing, which goes along when Nasby renames or moves it."""
import shutil

from test_accounts_files import nas  # noqa: F401  (a fixture)


def _numbers(nas, path="Shared"):  # noqa: F811
    r = nas.api.get("/api/browse", params={"path": path})
    assert r.status_code == 200, r.text
    return {f["name"]: f.get("number") for f in r.json()["folders"]}


def _post(nas, what, **body):  # noqa: F811
    r = nas.api.post(f"/api/fs/{what}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_it_stays_through_a_rename_and_a_move_also_of_the_one_above(nas):  # noqa: F811
    nas.file("Shared/Trips/Rome/a.txt")
    (nas.root / "Shared/Trips/Empty").mkdir()
    top = _numbers(nas)["Trips"]
    under = _numbers(nas, "Shared/Trips")
    assert len({top, *under.values()}) == 3 and None not in (top, *under.values()) and _numbers(nas)["Trips"] == top
    _post(nas, "rename", path="Shared/Trips", name="Travels")
    assert _numbers(nas)["Travels"] == top and _numbers(nas, "Shared/Travels") == under
    _post(nas, "move", folders=["Shared/Travels"], to="Users/Bob")
    assert _numbers(nas, "Users/Bob")["Travels"] == top and _numbers(nas, "Users/Bob/Travels") == under


def test_a_later_one_of_the_same_name_gets_another(nas):  # noqa: F811
    _post(nas, "folder", path="Shared", name="Box")
    first = _numbers(nas)["Box"]
    _post(nas, "trash", folders=["Shared/Box"])
    _post(nas, "folder", path="Shared", name="Box")
    second = _numbers(nas)["Box"]
    assert second != first
    # deleted and made again from a computer on the network: another folder, though not by way of Nasby
    (nas.root / "Shared/Box").rename(nas.root / "kept-aside")
    (nas.root / "Shared/Box").mkdir()
    assert _numbers(nas)["Box"] not in (first, second)
    shutil.rmtree(nas.root / "Shared/Box")


def test_one_put_back_from_the_trash_has_its_own_again(nas):  # noqa: F811
    nas.file("Shared/Box/a.txt")
    first = _numbers(nas)["Box"]
    _post(nas, "trash", folders=["Shared/Box"])
    assert nas.api.post("/api/trash/restore", json={"paths": ["_to_delete/Shared/Box"]}).json()["errors"] == []
    assert _numbers(nas)["Box"] == first
