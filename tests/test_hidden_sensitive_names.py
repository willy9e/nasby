"""A sensitive photo's name, to an account that hides such photos: no list of what went on says it. Each test here failed before
its fix."""
import json
import os

import pytest

from conftest import ROOT, client, reset_db

SECRET = "Another-Strong-Pass-88"
# The names the marked photo goes by, one after the other, and of another that goes to the Trash
NAMES = ("ochrewhale", "duskotter", "mothlantern")


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own."""
    from nasby import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    memo.forget()
    yield t
    memo.forget()


def _full(rel):
    from nasby import config
    return os.path.join(config.DATA_ROOT, rel)


def _file(rel, body=b"x", **cols):
    from nasby import db, scanner
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    cols = {"status": "done", **cols}
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute(f"UPDATE items SET {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s", (*cols.values(), i))
    return i


def _run(sql, *a):
    from nasby import db
    with db.connect() as c:
        cur = c.execute(sql, a)
        return cur.fetchall() if cur.description else []


def _account(cl, name, role):
    """Another account, signed in."""
    from fastapi.testclient import TestClient
    from nasby import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": SECRET, **({"level": role} if role == "admin" else {"role": role})}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": SECRET}).status_code == 200
    return t


def _admin(cl):
    """An Admin who hides sensitive photos: its own choice, which is all an Admin's can be."""
    t = _account(cl, "Alex", "admin")
    assert t.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    return t


def _kept_from(cl):
    """An Editor the owner made hide them."""
    t = _account(cl, "Kim", "editor")
    n = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Kim")
    assert cl.put(f"/api/accounts/{n}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    return t


def _mark(cl, i):
    assert cl.post(f"/api/items/{i}/sensitive", json={"on": True}).status_code == 200


def _story(cl):
    """A photo is renamed, marked, opened, renamed, shared and moved, and another goes to the Trash."""
    i, j = _file("Photos/IMG_1.jpg", b"a picture"), _file("Photos/IMG_2.jpg", b"another")
    os.makedirs(_full("House"))
    assert cl.post("/api/fs/rename", json={"item_id": i, "name": "Ochrewhale.jpg"}).status_code == 200
    _mark(cl, i)
    assert cl.get(f"/api/file/{i}").status_code == 200
    assert cl.post("/api/fs/rename", json={"item_id": i, "name": "Duskotter.jpg"}).status_code == 200
    assert cl.post("/api/shares", json={"item_id": i, "days": 1}).status_code == 200
    assert cl.post("/api/fs/move", json={"item_ids": [i], "to": "House"}).status_code == 200
    assert cl.post("/api/fs/rename", json={"item_id": j, "name": "Mothlantern.jpg"}).status_code == 200
    _mark(cl, j)
    assert cl.post("/api/fs/trash", json={"item_ids": [j]}).json()["trashed"] == 1
    return i, j


def _named(who, address):
    r = who.get(address)
    assert r.status_code == 200, (address, r.text)
    return [n for n in NAMES if n in r.text.lower()]


LISTS = ("/api/activity", "/api/changes", "/api/moves", "/api/moves?whole=true", "/api/trash", "/api/shares")


def test_no_list_of_what_went_on_names_it_to_an_admin_who_hides_such_photos(cl):
    """The activity list said "Marked <the photo> as sensitive", and What changed, History, the Trash and the shared links named it."""
    _story(cl)
    alex = _admin(cl)
    assert {a: _named(alex, a) for a in LISTS} == dict.fromkeys(LISTS, [])
    # a search doesn't find the lines by the name either, nor count them
    for name in NAMES:
        assert alex.get("/api/activity", params={"q": name}).json()["total"] == 0, name
    # the lines stay, without the name, and the link stays to be turned off
    said = [r["detail"] for r in alex.get("/api/activity").json()["rows"]]
    assert said.count("Something about a sensitive photo or video, which your account hides") >= 6 and "Moved 1 item to House" in said
    assert [s["path"] for s in alex.get("/api/shares").json()] == ["A sensitive photo or video"]
    # the owner, who doesn't hide them, is told everything as before
    assert all(_named(cl, a) for a in LISTS)
    # and an Admin who shows them again is too
    assert alex.put("/api/prefs", json={"photos.sensitive": "blur"}).status_code == 200
    assert all(_named(alex, a) for a in LISTS)


def test_empty_trash_leaves_what_it_didnt_show(cl):
    _, j = _story(cl)
    alex = _admin(cl)
    where = _run("SELECT to_path FROM moves WHERE item_id = %s AND to_path LIKE '\\_to\\_delete/%%'", j)[0]["to_path"]
    assert alex.get("/api/trash").json()["total"] == 0
    assert alex.post("/api/trash/delete", json={"all": True}).status_code == 200
    assert os.path.isfile(_full(where))


def test_a_marked_one_is_known_after_its_folder_was_renamed_and_by_a_name_given_outside_nasby(cl):
    i = _file("Trip/Ochrewhale.jpg", b"a picture")
    assert cl.get(f"/api/file/{i}").status_code == 200                   # "Opened Trip/Ochrewhale.jpg"
    _mark(cl, i)
    assert cl.post("/api/fs/rename", json={"path": "Trip", "name": "Holiday"}).status_code == 200
    alex = _admin(cl)
    assert _named(alex, "/api/activity") == []
    # renamed by hand on the NAS: no move says so, and "Marked ... as sensitive" is about one whatever it's called now
    _run("UPDATE items SET path = 'Holiday/x.jpg', name = 'x.jpg' WHERE id = %s", i)
    _run("DELETE FROM moves")
    assert not any(d.startswith("Marked ") for d in (r["detail"] for r in alex.get("/api/activity").json()["rows"]))


def test_an_account_made_to_hide_them_gets_no_review_of_one(cl):
    """Review and its History named it to an Editor the owner had made hide such photos."""
    i = _file("Photos/Ochrewhale.jpg", b"a picture", sensitive=True, sensitive_by="you")
    new = _run("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) SELECT id, path, 'House/Ochrewhale.jpg', 'x', 0.9 FROM items WHERE id = %s RETURNING id", i)[0]["id"]
    _run("""INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence, status, decided_at)
            SELECT id, path, 'Bills/Ochrewhale.jpg', 'x', 0.9, 'rejected', now() FROM items WHERE id = %s""", i)
    kim = _kept_from(cl)
    for address in ("/api/suggestions", "/api/suggestions/groups", "/api/suggestions/history"):
        assert _named(kim, address) == [], address
    assert kim.get("/api/suggestions/groups").json()["total"] == 0
    assert kim.get("/api/suggestions/history").json()["counts"] == {}
    got, none = (kim.post(f"/api/suggestions/{n}/approve", json={}) for n in (new, 999999))     # as one that isn't there
    assert (got.status_code, got.text) == (none.status_code, none.text) and got.status_code >= 400 and os.path.isfile(_full("Photos/Ochrewhale.jpg"))
    # whoever hides them by their own choice still files them, without a picture (test_fixes_x6)
    assert _named(_admin(cl), "/api/suggestions") == ["ochrewhale"]


def test_the_other_places_that_name_files_dont_either(cl):
    """The damaged files, the Diagnostics report, the weekly email's preview, and what a job is working at."""
    from nasby import sensitive, tasks
    i = _file("Photos/Ochrewhale.jpg", b"a picture", sensitive=True, sensitive_by="you")
    _run("UPDATE items SET status = 'error', error = %s, expires = current_date + 3 WHERE id = %s", "couldn't read Photos/Ochrewhale.jpg", i)
    _run("INSERT INTO integrity_issues (item_id, path, expected, found) VALUES (%s, 'Photos/Ochrewhale.jpg', 'a', 'b')", i)
    alex = _admin(cl)
    for address in ("/api/integrity", "/api/diagnostics", "/api/weekly/preview", "/api/intake"):
        assert _named(alex, address) == [], address
        assert address == "/api/intake" or _named(cl, address), address
    assert len(alex.get("/api/integrity").json()["issues"]) == 1         # still told of, as a damaged file must be
    marked = {"Photos/Ochrewhale.jpg"}
    assert sensitive.unnamed("Reading Photos/Ochrewhale.jpg", marked) == "Reading a sensitive photo or video"
    assert sensitive.unnamed("Old Photos/Ochrewhale.jpgx", marked) == "Old Photos/Ochrewhale.jpgx"
    with tasks.running("read", "Photos/Ochrewhale.jpg"):
        from nasby import db
        with db.connect() as c:                          # as the worker says it
            db.set_state(c, "tasks:worker", json.dumps(tasks.snapshot()))
        assert _named(alex, "/api/tasks/now") == []


def test_set_up_is_only_for_the_owner():
    """An Admin who opened #/setup got a refusal from the NAS: the page asked for the move from another NAS, which is the
    owner's alone, as finishing Set up is."""
    def page(name):
        with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
            return f.read()
    settings = page("settings.ts")
    view = settings[settings.index("export async function viewSettings("):]
    assert view.index("if (!isOwner()) {") < view.index('api<SettingsState>("/api/settings")') < view.index("loadMove()")
    assert "setup_done === false && router.isOwner()" in page("main.ts")


def _hidden_owner(cl):
    """The owner marks a photo that has a date, and hides such photos themself."""
    i = _file("Albumx/Ochrewhale.jpg", b"a picture")
    _run("UPDATE items SET expires = current_date + 3 WHERE id = %s", i)
    assert cl.post("/api/fs/rename", json={"path": "Albumx", "name": "Albumy"}).status_code == 200
    _mark(cl, i)
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    return i


def test_what_changed_doesnt_name_it_where_it_was_before_its_folder_was_renamed(cl):
    _run("INSERT INTO file_events (kind, path, size) VALUES ('added', 'Albumx/Ochrewhale.jpg', 1)")
    _hidden_owner(cl)
    assert _named(cl, "/api/changes") == []


def test_trying_a_rule_or_an_automation_doesnt_find_it(cl):
    _hidden_owner(cl)
    match = {"field": "name", "match_type": "contains", "pattern": "ochre"}
    for address, body in (("/api/rules/test", {"name": "n", "target_folder": "House", **match}), ("/api/automations/test", {"match": match})):
        r = cl.post(address, json=body)
        assert r.status_code == 200 and r.json() == {"matched": 0, "sample": []}, (address, r.text)


def test_messages_about_dates_dont_name_it(cl):
    """The daily summary, the alerts, the calendar feed and what Home Assistant reads."""
    from nasby import config, connections, db, expiry, notify
    i = _hidden_owner(cl)
    assert cl.post(f"/api/items/{i}/reminders", json={"on_date": "2000-01-01"}).status_code == 200
    config.NOTIFY_EVENTS, before = ["due"], config.NOTIFY_EVENTS
    try:
        with db.connect() as c:
            from nasby import automations
            said = [str(notify.digest(c)), str(automations.alerts(c)), str(connections.summary(c)), str(expiry.upcoming(c))]
    finally:
        config.NOTIFY_EVENTS = before
    assert not [s for s in said if "ochrewhale" in s.lower()] and "a sensitive photo or video" in said[0]
    assert _named(cl, "/api/weekly/preview") == []
    _run("INSERT INTO settings (key, value) VALUES ('calendar_token', to_jsonb('tok'::text)) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
    assert _named(cl, "/calendar/tok.ics") == []


def test_a_locked_account_cant_undo_a_review_decision_about_one(cl):
    i = _file("Photos/Ochrewhale.jpg", b"a picture", sensitive=True, sensitive_by="you")
    old = _run("""INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence, status, decided_at)
                  SELECT id, path, 'Bills/Ochrewhale.jpg', 'x', 0.9, 'rejected', now() FROM items WHERE id = %s RETURNING id""", i)[0]["id"]
    kim = _kept_from(cl)
    r = kim.post("/api/suggestions/undo", json={"ids": [old]})
    assert "ochrewhale" not in r.text.lower() and _run("SELECT status FROM suggestions WHERE id = %s", old)[0]["status"] == "rejected"


def test_the_family_records_and_the_binder_dont_name_its_scan(cl):
    cl = client(addons=("family", "binder"))
    i = _file("Photos/Ochrewhale.jpg", b"a picture")
    pid = cl.post("/api/family", json={"name": "Robin"}).json()["id"]
    assert cl.post(f"/api/family/{pid}/records", json={"kind": "id", "title": "Passport", "item_id": i}).status_code == 200
    assert cl.post("/api/binder", json={"section": "places", "title": "Passports", "item_id": i}).status_code == 200
    assert _named(cl, f"/api/family/{pid}") and _named(cl, "/api/binder")
    _mark(cl, i)
    assert cl.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert _named(cl, f"/api/family/{pid}") == [] and _named(cl, "/api/binder") == []
