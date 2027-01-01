"""Birthdays, and faces marked by hand."""
import io
import json
import os
from datetime import date, timedelta

import pytest
from PIL import Image

from conftest import client, reset_db

PW = "Probe-Horse-77-Long"
FRAME = {"x": 0.2, "y": 0.2, "w": 0.2, "h": 0.2}
BOX = [0.2, 0.2, 0.2, 0.2]
FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _vec(n: int) -> list[float]:
    return [1.0 if i == n else 0.0 for i in range(128)]


class Eyes:
    """Stands in for the models. `frame` is who's seen inside a frame drawn by hand, `photo` who's seen in a whole one."""
    def __init__(self):
        self.frame: int | None = None
        self.photo: list[tuple[list[float], int]] = []

    def __call__(self, img):
        # a cut-out for a mark is 480 across; a whole photo here is 400
        if max(img.shape[:2]) == 480:
            return [] if self.frame is None else [{"box": [0.25, 0.25, 0.5, 0.5], "score": 0.9, "vec": _vec(self.frame)}]
        return [{"box": b, "score": 0.95, "vec": _vec(v)} for b, v in self.photo]


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    reset_db()
    cl = client(addons=())
    from nasby import config, faces, memo, thumbs
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "FACES", True)
    monkeypatch.setattr(thumbs, "CACHE_DIR", str(tmp_path / ".cache"))
    eyes = Eyes()
    monkeypatch.setattr(faces, "available", lambda: True)
    monkeypatch.setattr(faces, "detect", eyes)
    memo.forget()
    cl.eyes = eyes
    yield cl
    memo.forget()


def _photo(rel: str, body: bytes | None = None, **cols) -> int:
    from nasby import config, db, scanner
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if body is None:
        out = io.BytesIO()
        Image.new("RGB", (400, 400), "gray").save(out, "JPEG")
        body = out.getvalue()
    with open(full, "wb") as f:
        f.write(body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done', faces_checked = true WHERE id = %s", (i,))
        for k, v in cols.items():
            c.execute(f"UPDATE items SET {k} = %s WHERE id = %s", (v, i))
    return i


def _rows(sql, *p):
    from nasby import db
    with db.connect() as c:
        cur = c.execute(sql, p)
        return cur.fetchall() if cur.description else []


def _faces(item):
    return _rows("SELECT *, vector_norm(embedding) AS norm FROM faces WHERE item_id = %s ORDER BY id", item)


def _auto(item, vec=5, person=None, box=BOX) -> int:
    """A face as the worker stores one."""
    return _rows("INSERT INTO faces (item_id, box, score, embedding, person_id) VALUES (%s, %s, 0.9, %s::vector, %s) RETURNING id",
                 item, box, str(_vec(vec)), person)[0]["id"]


def _person(name=None, birthday=None) -> int:
    return _rows("INSERT INTO people (name, birthday) VALUES (%s, %s) RETURNING id", name, birthday)[0]["id"]


def _mark(cl, item, frame=FRAME, **who):
    return cl.post(f"/api/items/{item}/faces", json={**frame, **who})


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def _look(item):
    """The worker looks at this photo again."""
    from nasby import db, faces
    _rows("UPDATE items SET faces_checked = false WHERE id = %s", item)
    with db.connect() as c:
        assert faces.next_batch(c, 10) == 1


def _account(cl, name, role="editor", **more):
    from fastapi.testclient import TestClient
    from nasby import api, auth
    _ok(cl.post("/api/accounts", json={"name": name, "password": PW, "role": role, **more}))
    auth.reset_limits()
    t = TestClient(api.app)
    _ok(t.post("/api/login", json={"name": name, "password": PW}))
    t.uid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == name)
    return t


# ---------------------------------------------------------------- birthdays
def test_a_birthday_is_kept_shown_and_taken_away(nas):
    i = _photo("Photos/a.jpg")
    p = _person("Emma")
    _auto(i, person=p)
    _ok(nas.put(f"/api/people/{p}", json={"birthday": "2019-05-04"}))
    assert _ok(nas.get("/api/people", params={"all": 1}))["people"][0]["birthday"] == "2019-05-04"
    assert _ok(nas.get(f"/api/people/{p}"))["person"]["birthday"] == "2019-05-04"
    assert _ok(nas.get(f"/api/items/{i}/faces"))[0]["birthday"] == "2019-05-04"
    _ok(nas.put(f"/api/people/{p}", json={"hidden": False}))           # left out: stays
    assert _ok(nas.get(f"/api/people/{p}"))["person"]["birthday"] == "2019-05-04"
    for day in (date.today().isoformat(), "1800-01-01", None):
        _ok(nas.put(f"/api/people/{p}", json={"birthday": day}))
        assert _ok(nas.get(f"/api/people/{p}"))["person"]["birthday"] == day


@pytest.mark.parametrize("day", ["2019-02-30", "04/05/2019", "20190504", "2019-05-04T00:00:00", "", 2019, True,
                                 (date.today() + timedelta(days=1)).isoformat(), "1799-12-31"])
def test_what_is_no_birthday_is_refused_and_changes_nothing(nas, day):
    p = _person("Emma", "2019-05-04")
    r = nas.put(f"/api/people/{p}", json={"name": "Other", "birthday": day})
    assert r.status_code == 400 and ("birthday" in r.json()["detail"].lower()), r.text
    assert _rows("SELECT name, birthday::text AS b FROM people") == [{"name": "Emma", "b": "2019-05-04"}]


@pytest.mark.parametrize("gone, stays, kept", [("2019-01-01", None, "2019-01-01"), (None, "2018-01-01", "2018-01-01"),
                                               ("2019-01-01", "2018-01-01", "2018-01-01")])
@pytest.mark.parametrize("by_name", [False, True])
def test_merging_keeps_the_birthday(nas, gone, stays, kept, by_name):
    i = _photo("Photos/a.jpg")
    a, b = _person("Em", gone), _person("Emma", stays)
    _auto(i, person=a), _auto(i, 6, b, [0.6, 0.6, 0.2, 0.2])
    if by_name:
        _ok(nas.put(f"/api/people/{a}", json={"name": "Emma", "merge": True}))
    else:
        _ok(nas.post(f"/api/people/{a}/merge", json={"into": b}))
    assert _rows("SELECT id, birthday::text AS b FROM people") == [{"id": b, "b": kept}]


# ---------------------------------------------------------------- marking
def test_a_marked_face_is_recognized_elsewhere(nas):
    from nasby import db, faces
    i, other = _photo("Photos/a.jpg"), _photo("Photos/b.jpg")
    nas.eyes.frame = 3
    got = _ok(_mark(nas, i, name="Emma"))
    p = got["person"]["id"]
    assert got == {"ok": True, "face": got["face"], "person": {"id": p, "name": "Emma"}}
    (f,) = _faces(i)
    assert (f["by_hand"], f["manual"], f["person_id"], round(f["norm"]), [round(x, 3) for x in f["box"]]) == (True, True, p, 1, BOX)
    assert _ok(nas.get(f"/api/items/{i}/faces"))[0]["by_hand"] is True
    nas.eyes.photo = [([0.5, 0.5, 0.2, 0.2], 3)]
    _look(other)
    assert _faces(other)[0]["person_id"] == p
    with db.connect() as c:
        assert faces.available() and c.execute("SELECT count(*) AS n FROM faces WHERE person_id = %s", (p,)).fetchone()["n"] == 2


@pytest.mark.parametrize("why", ["no face there", "no models", "finding faces is off", "the models fail", "not a picture"])
def test_without_numbers_the_mark_is_stored_and_never_matches(nas, monkeypatch, why):
    from nasby import config, db, faces
    i = _photo("Photos/a.jpg", b"not a photo" if why == "not a picture" else None)
    nas.eyes.frame = None if why == "no face there" else 3
    if why == "no models":
        monkeypatch.setattr(faces, "available", lambda: False)
    if why == "finding faces is off":
        monkeypatch.setattr(config, "FACES", False)
    if why == "the models fail":
        monkeypatch.setattr(faces, "detect", lambda img: 1 / 0)
    got = _ok(_mark(nas, i, name="Emma"))
    assert _faces(i)[0]["norm"] == 0 and _faces(i)[0]["score"] == 0
    assert _ok(nas.get("/api/people", params={"all": 1}))["people"][0]["name"] == "Emma"
    assert _ok(nas.get(f"/api/people/{got['person']['id']}"))["total"] == 1
    # neither a new face joins it, nor starts somebody with it
    other = _photo("Photos/b.jpg")
    with db.connect() as c:
        for loose in (False, True):
            if loose:
                c.execute("UPDATE faces SET person_id = NULL WHERE item_id = %s", (i,))
            new = _auto(other, 3)
            assert faces.assign(c, new, _vec(3)) is None
            c.execute("DELETE FROM faces WHERE id = %s", (new,))


def test_the_worker_copes_with_a_mark_without_numbers_as_the_version_before_asks(nas):
    """What the version before this does with every face of a photo: compare the numbers in Python. Empty ones broke it."""
    i = _photo("Photos/a.jpg")
    _ok(_mark(nas, i, name="Emma"))
    (d,) = _rows("SELECT embedding <=> %s::vector AS d FROM faces WHERE item_id = %s", str(_vec(1)), i)
    assert d["d"] is not None and not d["d"] < 0.55
    assert _rows("SELECT is_nullable AS n FROM information_schema.columns WHERE table_name = 'faces' AND column_name = 'embedding'") == [{"n": "NO"}]


def test_a_marked_face_stays_when_the_photo_is_looked_at_again(nas):
    i = _photo("Photos/a.jpg")
    got = _ok(_mark(nas, i, name="Emma"))
    face, p = got["face"], got["person"]["id"]
    _look(i)                                                # nothing found at all
    assert [f["id"] for f in _faces(i)] == [face]
    nas.eyes.photo = [([0.21, 0.21, 0.19, 0.19], 7), ([0.6, 0.6, 0.2, 0.2], 9)]
    _look(i)                                                # found at that spot: it is that one, and gets its numbers
    mine, new = _faces(i)
    assert (mine["id"], mine["person_id"], mine["norm"], [round(x, 2) for x in mine["box"]]) == (face, p, 1.0, BOX)
    assert new["person_id"] is None and round(new["box"][0], 2) == 0.6
    nas.eyes.photo = [([0.22, 0.2, 0.2, 0.2], 8)]
    _look(i)                                                # somebody else's numbers there: the hand wins
    assert [(f["id"], f["person_id"]) for f in _faces(i)] == [(face, p)]
    nas.eyes.photo = [([0.7, 0.1, 0.2, 0.2], 7)]
    _look(i)                                                # the picture was cut: the same face, elsewhere
    (moved,) = _faces(i)
    assert moved["id"] == face and [round(x, 2) for x in moved["box"]] == [0.7, 0.1, 0.2, 0.2]


def test_a_changed_file_keeps_the_mark(nas):
    from nasby import config, db, scanner
    i = _photo("Photos/a.jpg")
    face = _ok(_mark(nas, i, name="Emma"))["face"]
    with open(os.path.join(config.DATA_ROOT, "Photos/a.jpg"), "ab") as f:
        f.write(b"more")
    with db.connect() as c:
        scanner.index_one(c, "Photos/a.jpg")
        assert c.execute("SELECT faces_checked FROM items WHERE id = %s", (i,)).fetchone()["faces_checked"] is False
    _look(i)
    assert [f["id"] for f in _faces(i)] == [face]


def test_a_second_click_makes_nothing_new(nas):
    i = _photo("Photos/a.jpg")
    one = _ok(_mark(nas, i, name="Emma"))
    assert _ok(_mark(nas, i, name="emma"))["face"] == one["face"]
    assert _ok(_mark(nas, i, person=one["person"]["id"])) == one
    assert len(_faces(i)) == 1 and len(_rows("SELECT * FROM people")) == 1
    r = _mark(nas, i, name="Ben")
    assert r.status_code == 409 and "Emma" in r.json()["detail"]
    assert len(_faces(i)) == 1 and len(_rows("SELECT * FROM people")) == 1
    _ok(_mark(nas, i, {"x": 0.6, "y": 0.6, "w": 0.2, "h": 0.2}, name="Ben"))           # elsewhere is another face
    assert len(_faces(i)) == 2


def test_marking_a_face_that_was_found_doesnt_double_it_and_undo_gives_it_back(nas):
    i = _photo("Photos/a.jpg")
    found = _auto(i)
    got = _ok(_mark(nas, i, {"x": 0.18, "y": 0.18, "w": 0.25, "h": 0.25}, name="Emma"))
    assert got["face"] == found and len(_faces(i)) == 1
    nas.eyes.photo = [(BOX, 5)]
    _look(i)
    assert [(f["id"], f["person_id"]) for f in _faces(i)] == [(found, got["person"]["id"])]
    _ok(nas.delete(f"/api/faces/{found}"))
    (f,) = _faces(i)
    assert (f["id"], f["person_id"], f["by_hand"], f["manual"], f["norm"]) == (found, None, False, False, 1.0)
    assert _rows("SELECT * FROM people") == []


def test_naming_a_found_face_by_marking_names_its_group(nas):
    i, other = _photo("Photos/a.jpg"), _photo("Photos/b.jpg")
    group = _person()
    _auto(i, person=group), _auto(other, person=group)
    assert _ok(_mark(nas, i, name="Emma"))["person"] == {"id": group, "name": "Emma"}


def test_somebody_without_a_name_can_be_picked(nas):
    group = _person()
    _auto(_photo("Photos/b.jpg"), person=group)
    assert _ok(_mark(nas, _photo("Photos/a.jpg"), person=group))["person"] == {"id": group, "name": None}


def _state(face):
    return _rows("""SELECT f.person_id, f.manual, f.rejected, f.by_hand, f.before, p.name FROM faces f LEFT JOIN people p ON p.id = f.person_id
                    WHERE f.id = %s""", face)[0]


@pytest.mark.parametrize("was", ["in an unnamed group", "alone in an unnamed group", "not a face", "nobody's", "not anyone we know", "put in a group by hand"])
@pytest.mark.parametrize("whom", ["somebody new", "somebody there already"])
def test_undo_puts_back_what_was_there(nas, was, whom):
    i = _photo("Photos/a.jpg")
    emma = _person("Emma")
    _auto(_photo("Photos/e.jpg"), 2, emma)
    group = _person() if "group" in was else None
    face = _auto(i, person=group)
    if was == "in an unnamed group":
        _auto(_photo("Photos/b.jpg"), person=group)
    if was == "not a face":
        _rows("UPDATE faces SET rejected = true, manual = true WHERE id = %s", face)
    if was in ("not anyone we know", "put in a group by hand"):
        _rows("UPDATE faces SET manual = true WHERE id = %s", face)
    before = _state(face)
    who = {"name": "Ben"} if whom == "somebody new" else {"person": emma}
    assert _ok(_mark(nas, i, **who))["face"] == face
    _ok(_mark(nas, i, **who))                               # a second click changes nothing about what Undo does
    _ok(nas.delete(f"/api/faces/{face}"))
    assert _state(face) == before
    assert sorted(p["name"] or "" for p in _rows("SELECT name FROM people")) == sorted([*([""] if group else []), "Emma"])


def test_a_mark_over_a_mark_undoes_to_the_first_state(nas):
    i = _photo("Photos/a.jpg")
    face = _auto(i)
    before = _state(face)
    _ok(_mark(nas, i, name="Ben"))
    _ok(nas.post(f"/api/faces/{face}", json={"person": None}))
    _ok(_mark(nas, i, name="Ada"))
    _ok(nas.delete(f"/api/faces/{face}"))
    assert _state(face) == before


@pytest.mark.parametrize("since", ["renamed", "named again", "a birthday", "a birthday taken away again", "merged into", "another face confirmed",
                                   "another face marked", "another face marked by name"])
def test_undo_leaves_a_name_that_somebody_confirmed_since(nas, since):
    i, other = _photo("Photos/a.jpg"), _photo("Photos/b.jpg")
    group = _person()
    face, second = _auto(i, person=group), _auto(other, person=group)
    _ok(_mark(nas, i, name="Emma"))
    name = "Emma"
    if since == "renamed":
        name = "Emily"
        _ok(nas.put(f"/api/people/{group}", json={"name": name}))
    if since == "named again":
        _ok(nas.put(f"/api/people/{group}", json={"name": "Emma"}))
    if since.startswith("a birthday"):
        _ok(nas.put(f"/api/people/{group}", json={"birthday": "2019-05-04"}))
        if since.endswith("again"):
            _ok(nas.put(f"/api/people/{group}", json={"birthday": None}))
    if since == "merged into":
        em = _person("Em")
        _auto(_photo("Photos/c.jpg"), 8, em)
        _ok(nas.post(f"/api/people/{em}/merge", json={"into": group}))
    if since == "another face confirmed":
        _ok(nas.post(f"/api/faces/{second}", json={"person": group}))
    if since == "another face marked":
        _ok(_mark(nas, other, person=group))
    if since == "another face marked by name":
        _ok(_mark(nas, other, {"x": 0.6, "y": 0.6, "w": 0.2, "h": 0.2}, name="Emma"))
    _ok(nas.delete(f"/api/faces/{face}"))
    assert (_state(face)["person_id"], _state(face)["name"]) == (group, name)


def test_undo_when_the_former_group_is_gone_leaves_nobody(nas):
    i = _photo("Photos/a.jpg")
    group, emma = _person(), _person("Emma")
    face = _auto(i, person=group)
    _ok(_mark(nas, i, person=emma))
    _ok(nas.post(f"/api/people/{group}/merge", json={"into": emma}))
    _ok(nas.delete(f"/api/faces/{face}"))
    assert (_state(face)["person_id"], _state(face)["manual"]) == (None, False)


def test_a_taken_name_changes_nothing_else_either(nas):
    _auto(_photo("Photos/a.jpg"), person=_person("Emma"))
    ben = _person("Ben", "2019-05-04")
    assert nas.put(f"/api/people/{ben}", json={"name": "Emma", "birthday": None}).status_code == 409
    assert _rows("SELECT birthday::text AS b FROM people WHERE id = %s", ben) == [{"b": "2019-05-04"}]


def test_only_a_marked_face_is_removed(nas):
    i, other = _photo("Photos/a.jpg"), _photo("Photos/b.jpg")
    emma = _person("Emma")
    auto = _auto(other, person=emma)
    r = nas.delete(f"/api/faces/{auto}")
    assert r.status_code == 409 and len(_faces(other)) == 1
    mine = _ok(_mark(nas, i, person=emma))["face"]
    _ok(nas.delete(f"/api/faces/{mine}"))
    assert _faces(i) == [] and len(_rows("SELECT * FROM people")) == 1          # she's in another photo
    assert nas.delete(f"/api/faces/{mine}").status_code == 404
    new = _ok(_mark(nas, i, name="Ben"))["face"]
    _ok(nas.delete(f"/api/faces/{new}"))
    assert [p["name"] for p in _rows("SELECT name FROM people")] == ["Emma"]     # Undo of "Someone new" leaves nobody
    ada = _ok(_mark(nas, i, name="Ada"))
    _ok(nas.put(f"/api/people/{ada['person']['id']}", json={"birthday": "2019-05-04"}))
    _ok(nas.delete(f"/api/faces/{ada['face']}"))
    assert len(_rows("SELECT * FROM people WHERE name = 'Ada'")) == 1             # what was typed about her isn't lost


def test_what_is_no_mark_is_refused(nas):
    i = _photo("Photos/a.jpg")
    doc = _photo("Photos/a.txt", b"words")
    emma = _person("Emma")
    for frame in ({"x": -0.1}, {"x": 0.9}, {"y": 0.9}, {"w": 0}, {"w": 0.005}, {"h": -0.2}, {"w": "0.2"}, {"w": True}, {"x": None}, {"x": 10**400}):
        r = _mark(nas, i, {**FRAME, **frame}, name="Emma")
        assert r.status_code == 400, (frame, r.text)
    for bad in ("NaN", "Infinity"):
        r = nas.post(f"/api/items/{i}/faces", content=f'{{"x":{bad},"y":0.2,"w":0.2,"h":0.2,"name":"Emma"}}', headers={"Content-Type": "application/json"})
        assert r.status_code == 400, r.text
    for who in ({}, {"name": "  "}, {"person": "one"}):
        assert _mark(nas, i, **who).status_code == 400, who
    assert _mark(nas, i, person=emma + 99).status_code == 404
    assert _mark(nas, doc, person=emma).status_code == 400
    assert _mark(nas, i + 99, person=emma).status_code == 404
    assert _rows("SELECT * FROM faces") == [] and len(_rows("SELECT * FROM people")) == 1


def test_a_marked_face_has_its_portrait(nas):
    face = _ok(_mark(nas, _photo("Photos/a.jpg"), name="Emma"))["face"]
    r = nas.get(f"/api/faces/{face}/thumb")
    assert r.status_code == 200 and r.content[8:12] == b"WEBP"


def test_a_face_in_a_raw_photo_has_its_portrait(nas):
    with open(f"{FIX}/sample.dng", "rb") as f:
        i = _photo("Photos/a.dng", f.read())
    r = nas.get(f"/api/faces/{_auto(i)}/thumb")
    assert r.status_code == 200 and r.content[8:12] == b"WEBP", r.text


def test_a_small_face_of_a_big_photo_keeps_its_pixels_in_the_portrait(nas):
    out = io.BytesIO()
    Image.new("RGB", (4000, 3000), "gray").save(out, "PNG")
    r = nas.get(f"/api/faces/{_auto(_photo('Photos/big.png', out.getvalue()), box=[0.4, 0.4, 0.05, 0.05])}/thumb")
    assert Image.open(io.BytesIO(r.content)).size == (192, 192)            # from 1280 across it would be 102


# ---------------------------------------------------------------- who may
def test_an_editor_marks_and_sets_birthdays(nas):
    i = _photo("Photos/a.jpg")
    ed = _account(nas, "Ed")
    got = _ok(_mark(ed, i, name="Emma"))
    _ok(ed.put(f"/api/people/{got['person']['id']}", json={"birthday": "2019-05-04"}))
    _ok(ed.delete(f"/api/faces/{got['face']}"))


def test_who_may_not_name_may_not_mark(nas):
    i = _photo("Shared/a.jpg")
    p = _person("Emma")
    face = _ok(_mark(nas, i, person=p))["face"]
    for who in (_account(nas, "Vi", "viewer"), _account(nas, "Kid", "viewer", folders=["Shared"])):
        assert _mark(who, i, {"x": 0.6, "y": 0.6, "w": 0.2, "h": 0.2}, name="Ben").status_code == 403
        assert who.delete(f"/api/faces/{face}").status_code == 403
        assert who.put(f"/api/people/{p}", json={"birthday": "2019-05-04"}).status_code == 403
    assert len(_rows("SELECT * FROM faces")) == 1


def test_somebody_out_of_sight_keeps_their_birthday_to_themselves(nas):
    mine = _photo("Shared/a.jpg")
    secret = _photo("Private/b.jpg")
    emma = _person("Emma", "2019-05-04")
    face = _auto(secret, person=emma)
    kid = _account(nas, "Kid", "viewer", folders=["Shared"])
    for r in (kid.get(f"/api/people/{emma}"), kid.get(f"/api/items/{secret}/faces")):
        assert r.status_code == 404 and "2019" not in r.text
    assert "2019" not in kid.get("/api/people", params={"all": 1}).text and kid.get(f"/api/items/{mine}/faces").json() == []
    assert face


@pytest.mark.parametrize("where", ["somebody's own folder", "a locked drive", "a sensitive photo"])
def test_marking_stays_out_of_what_an_account_cant_see(nas, where):
    from nasby import db
    mom = _account(nas, "Mom")
    rel = "Users/Mom/a.jpg" if where == "somebody's own folder" else "Drive/a.jpg"
    i = _photo(rel, **({"sensitive": True} if where == "a sensitive photo" else {}))
    emma = _person("Emma", "2019-05-04")
    nas.eyes.frame = 3
    face = _ok(_mark(nas, i, person=emma))["face"]
    ed = _account(nas, "Ed")
    if where == "a locked drive":           # an Admin sees private folders, and still not a locked drive
        from nasby import auth
        _rows("UPDATE users SET level = 'admin' WHERE id = %s", ed.uid)
        auth.reset_limits()
        _ok(ed.post("/api/login", json={"name": "Ed", "password": PW}))
        assert _ok(ed.get("/api/me"))["level"] == "admin"
    if where == "a locked drive":
        with db.connect() as c:
            db.set_state(c, "locked_roads", json.dumps(["Drive"]))
    if where == "a sensitive photo":
        _ok(nas.put(f"/api/accounts/{ed.uid}/prefs", json={"locked": {"photos.sensitive": "hide"}}))
    for r in (_mark(ed, i, {"x": 0.6, "y": 0.6, "w": 0.2, "h": 0.2}, name="Ben"), ed.delete(f"/api/faces/{face}"),
              ed.put(f"/api/people/{emma}", json={"birthday": None}), ed.get(f"/api/people/{emma}"), ed.get(f"/api/faces/{face}/thumb")):
        assert r.status_code == 404 and "2019" not in r.text and "Emma" not in r.text, r.text
    assert "Emma" not in ed.get("/api/people", params={"all": 1}).text
    # her name on a photo Ed does see makes a second Emma, and tells nothing of the first
    other = _photo("Shared/c.jpg")
    got = _ok(_mark(ed, other, name="Emma"))
    assert got["person"]["id"] != emma and mom
    assert _rows("SELECT birthday::text AS b FROM people WHERE id = %s", emma) == [{"b": "2019-05-04"}]
    if where != "a locked drive":
        assert ed.put(f"/api/people/{got['person']['id']}", json={"name": "Emma"}).status_code == 200


def test_a_mark_survives_the_trash(nas):
    i = _photo("Photos/a.jpg")
    got = _ok(_mark(nas, i, name="Emma"))
    assert _ok(nas.post("/api/fs/trash", json={"item_ids": [i]}))["trashed"] == 1
    assert _rows("SELECT * FROM faces") == []
    _ok(nas.post("/api/trash/restore", json={"paths": [_ok(nas.get("/api/trash"))["items"][0]["path"]]}))
    assert [(f["id"], f["by_hand"], f["person_id"]) for f in _faces(i)] == [(got["face"], True, got["person"]["id"])]
