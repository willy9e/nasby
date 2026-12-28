"""The same file sent again with the sender's own key for it is stored once (POST /api/fs/upload?key=)."""
import pytest

from test_accounts_files import nas  # noqa: F401  (a fixture)

KEY = "8C1F0A2E-1111-4222-8333-944455556666"


def _send(t, key=KEY, data=b"a photo", path="Shared", name="p.jpg"):
    return t.post("/api/fs/upload", params={"path": path, "name": name, **({"key": key} if key else {})}, content=data)


def _there(nas):  # noqa: F811
    return sorted(p.name for p in (nas.root / "Shared").iterdir() if p.name != "a.pdf")


def test_the_same_key_again_stores_nothing(nas):  # noqa: F811
    first = _send(nas.api).json()
    again = _send(nas.api).json()
    assert again == {**first, "already": True} and "already" not in first
    assert _there(nas) == ["p.jpg"]
    assert _send(nas.api, key="another-key-1").json()["path"] == "Shared/p (2).jpg"


def test_without_a_key_all_is_as_it_was(nas):  # noqa: F811
    _send(nas.api, key=None)
    assert _send(nas.api, key=None).json()["path"] == "Shared/p (2).jpg"


def test_after_a_day_or_once_its_gone_its_stored_again(nas):  # noqa: F811
    from onenas import db
    _send(nas.api)
    (nas.root / "Shared/p.jpg").rename(nas.root / "elsewhere.jpg")
    assert "already" not in _send(nas.api).json()
    with db.connect() as c:
        c.execute("UPDATE upload_keys SET at = now() - interval '25 hours'")
    assert _send(nas.api).json()["path"] == "Shared/p (2).jpg"


def test_one_moved_since_is_said_where_it_is(nas):  # noqa: F811
    first = _send(nas.api).json()
    assert nas.api.post("/api/fs/move", json={"item_ids": [first["id"]], "to": "Users/Bob"}).status_code == 200
    again = _send(nas.api).json()
    assert again["path"] == "Users/Bob/p.jpg" and again["already"] and _there(nas) == []


def test_two_on_the_way_at_once_are_stored_once(nas, monkeypatch):  # noqa: F811
    from onenas import organize
    place, answers = organize.match_owner, []

    def meanwhile(path, ref):
        monkeypatch.setattr(organize, "match_owner", place)
        answers.append(_send(nas.api).json())
        place(path, ref)
    monkeypatch.setattr(organize, "match_owner", meanwhile)
    late = _send(nas.api).json()
    assert late == {**answers[0], "already": True}
    assert _there(nas) == ["p.jpg"]


def test_a_key_is_its_accounts_own(nas):  # noqa: F811
    _send(nas.api)
    r = _send(nas.signin("Ann"))
    assert r.json()["path"] == "Shared/p (2).jpg", r.text


@pytest.mark.parametrize("key", ["short", "x" * 101, "has space in it"])
def test_what_isnt_a_key_is_refused(nas, key):  # noqa: F811
    assert _send(nas.api, key=key).status_code == 400
