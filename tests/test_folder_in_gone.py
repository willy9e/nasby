"""A folder isn't made inside one that isn't there, unless the request says the ones on the way may be made."""
import pytest

from test_accounts_files import nas  # noqa: F401  (a fixture)

APP = {"User-Agent": "OneNAS-iOS/0.29.1"}


def _make(nas, headers=None, **more):  # noqa: F811
    return nas.api.post("/api/fs/folder", json={"path": "Shared/Gone", "name": "New", **more}, headers=headers or {})


@pytest.mark.parametrize("headers,more", [(None, {}), (None, {"parents": False}), (APP, {"parents": False}), (APP, {"there": True}),
                                          (None, {"there": True, "parents": True})])
def test_refused_in_one_that_isnt_there(nas, headers, more):  # noqa: F811
    r = _make(nas, headers, **more)
    assert r.status_code == 409 and "isn't there" in r.json()["detail"], r.text
    assert not (nas.root / "Shared/Gone").exists()


@pytest.mark.parametrize("headers,more", [(None, {"parents": True}), (APP, {})])      # the second: today's app, for its photo backup
def test_made_with_the_ones_on_the_way(nas, headers, more):  # noqa: F811
    assert _make(nas, headers, **more).status_code == 200
    assert (nas.root / "Shared/Gone/New").is_dir()


def test_in_one_thats_there_nothing_has_to_be_said(nas):  # noqa: F811
    assert nas.api.post("/api/fs/folder", json={"path": "Shared", "name": "New"}).status_code == 200
