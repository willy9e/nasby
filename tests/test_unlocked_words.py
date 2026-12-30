"""Only the owner may learn that a locked folder exists. What anybody else asks of one is answered, status and words, as
the same about a folder that isn't there; where one that isn't there is taken, as about one they may not use."""
import json
import os

import pytest
from conftest import TEST_PASSWORD, client, reset_db

PW, ALL = "Probe-Horse-77-Long", ["add", "organize", "delete", "share", "ask", "addons"]
NOT_FOUND = (404, {"detail": "not found"})
# A locked folder, one inside it, and a link that leads into it: each beside a place where nothing is
PLACES = [("Home/Vault", "Home/Nowhere"), ("Home/Vault/Sub", "Home/Nowhere/Sub"), ("Home/Link", "Home/Nolink")]
WHO = ["owner", "admin", "editor", "kept"]


@pytest.fixture(scope="module")
def nas(tmp_path_factory):
    from fastapi.testclient import TestClient
    from PIL import Image
    from nasby import api, auth, config, db
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("nas")
    reset_db()
    mp.setattr(config, "DATA_ROOT", str(tmp))
    owner = client(("docedit",))

    class Nas:
        root = tmp
        who = {"owner": owner}
        ids: dict = {}

        def row(self, sql, *args):
            with db.connect() as c:
                r = c.execute(sql, args).fetchone()
            return r and next(iter(r.values()))

        def item(self, path):
            (tmp / path).parent.mkdir(parents=True, exist_ok=True)
            if not (tmp / path).exists():
                (tmp / path).write_bytes(b"x")
            return self.row("INSERT INTO items (path, name, ext, size, status) VALUES (%s, %s, %s, 1, 'done') RETURNING id",
                            path, os.path.basename(path), os.path.splitext(path)[1])

        def tree(self):
            return sorted(os.path.relpath(os.path.join(d, n), tmp) for d, ds, fs in os.walk(tmp) for n in (*ds, *fs))
    n = Nas()
    for d in ("Home/Vault/Sub", "Home/Other", "Home/Takeout", "Users"):
        (tmp / d).mkdir(parents=True)
    os.symlink(tmp / "Home/Vault", tmp / "Home/Link")
    (tmp / "Home/Vault/export.zip").write_bytes(b"PK\x05\x06" + bytes(18))
    Image.new("RGB", (20, 20), "white").save(tmp / "Home/page.pdf")
    n.ids["doc"], n.ids["pdf"] = n.item("Home/a.txt"), n.item("Home/page.pdf")
    for who, level, folders in (("admin", "admin", []), ("editor", "editor", []), ("kept", "editor", ["Home"])):
        r = owner.post("/api/accounts", json={"name": who.title(), "password": PW, "level": level, "everything": not folders, "folders": folders})
        assert r.status_code == 200, r.text
        auth.reset_limits()
        t = TestClient(api.app)
        assert t.post("/api/login", json={"name": who.title(), "password": PW}).status_code == 200
        n.who[who] = t
        n.ids[who] = n.row("SELECT id FROM users WHERE name = %s", who.title())
    # a phone and an upload link from before the folder was locked
    n.keys, n.links = {}, {}
    for who, t in n.who.items():
        n.keys[who] = t.post("/api/phone", json={"name": "Phone", "folder": "Home/Vault"}).json()["key"]
        n.links[who] = t.post("/api/upload-links", json={"folder": "Home/Vault"}).json()["url"].split("/u/")[1]
    assert owner.post("/api/locked", json={"path": "Home/Vault", "password": TEST_PASSWORD}).status_code == 200
    n.ids["shut"] = n.item("Home/Vault/plan.docx")         # as for the moment after a lock, while the file is still listed
    yield n
    mp.undo()
    reset_db()


def _said(r, place=""):
    """An answer, with the place that was asked about taken out of its words."""
    text = r.text.replace(place, "PLACE") if place else r.text
    return r.status_code, json.loads(text)


# ---------------------------------------------------------------- the same question about a locked folder and a missing one
def _upload(t, at, ids):
    return t.post("/api/fs/upload", params={"path": at, "name": "n.txt"}, content=b"n")


ASKED = {
    "new folder in it": lambda t, at, ids: t.post("/api/fs/folder", json={"path": at, "name": "n"}),
    "rename": lambda t, at, ids: t.post("/api/fs/rename", json={"path": at, "name": "Renamed"}),
    "move into": lambda t, at, ids: t.post("/api/fs/move", json={"item_ids": [ids["doc"]], "to": at}),
    "ask what's there": lambda t, at, ids: t.post("/api/fs/move", json={"item_ids": [], "folders": [], "to": at}),
    "move it": lambda t, at, ids: t.post("/api/fs/move", json={"folders": [at], "to": "Home/Other"}),
    "trash": lambda t, at, ids: t.post("/api/fs/trash", json={"folders": [at]}),
    "upload": _upload,
    "upload link": lambda t, at, ids: t.post("/api/upload-links", json={"folder": at}),
    "share link": lambda t, at, ids: t.post("/api/shares", json={"path": at}),
    "share with accounts": lambda t, at, ids: t.post("/api/shared/folders", json={"path": at, "users": [ids["editor"]]}),
    "pdf into it": lambda t, at, ids: t.post("/api/pdf/save", json={"pages": [{"item": ids["pdf"], "page": 0}], "name": "n", "folder": at}),
    "import": lambda t, at, ids: t.post("/api/import", json={"paths": [f"{at}/export.zip"]}),
}


@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("what", ASKED)
def test_a_locked_folder_answers_as_a_missing_one(nas, what, who):
    t, was = nas.who[who], nas.tree()
    for locked, missing in PLACES:
        if what == "import" and locked.endswith("Sub"):
            continue                                        # there's no export in there to name
        there = ASKED[what](t, locked, nas.ids)
        if who == "owner":
            assert "lock" in there.text.lower(), (locked, there.status_code, there.text)
            continue
        gone = ASKED[what](t, missing, nas.ids)
        assert _said(there, locked) == _said(gone, missing), (locked, there.text, gone.text)
        assert "lock" not in there.text.lower()
    assert nas.tree() == was


# ---------------------------------------------------------------- where one that isn't there is taken
TAKEN = {
    "new folder under it": lambda t, at, ids: t.post("/api/fs/folder", json={"path": at, "name": "n", "parents": True}),
    "phone": lambda t, at, ids: t.post("/api/phone", json={"name": "Phone 2", "folder": at}),
    "approve into": lambda t, at, ids: t.post(f"/api/suggestions/{_waiting(ids)}/approve", json={"to_path": f"{at}/a.txt"}),
}


def _waiting(ids):
    from nasby import db
    with db.connect() as c:
        c.execute("DELETE FROM suggestions")
        return c.execute("""INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence)
                            VALUES (%s, 'Home/a.txt', 'Home/Other/a.txt', 'r', 1) RETURNING id""", (ids["doc"],)).fetchone()["id"]


@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("what", TAKEN)
def test_where_a_missing_folder_is_taken(nas, what, who):
    t, was = nas.who[who], nas.tree()
    for locked, _ in PLACES:
        r = TAKEN[what](t, locked, nas.ids)
        if what == "approve into" and who == "kept":            # no account kept to folders approves anything
            assert r.status_code == 403
        elif who == "owner":
            assert "lock" in r.text.lower(), (locked, r.status_code, r.text)
        else:
            assert (r.status_code, r.json()) == NOT_FOUND, (locked, r.text)
    assert nas.tree() == was


@pytest.mark.parametrize("who", WHO)
def test_a_new_folder_by_its_name(nas, who):
    r = nas.who[who].post("/api/fs/folder", json={"path": "Home", "name": "Vault"})
    if who == "owner":
        assert r.json() == {"detail": "That's in a locked folder"}
    else:
        assert (r.status_code, r.json()) == NOT_FOUND


# ---------------------------------------------------------------- what was set up before it was locked
@pytest.mark.parametrize("who", WHO)
def test_a_phone_that_sent_there(nas, who):
    from fastapi.testclient import TestClient
    from nasby import api
    was = nas.tree()
    r = TestClient(api.app).post("/api/send", params={"name": "n.jpg"}, content=b"n", headers={"Authorization": f"Bearer {nas.keys[who]}"})
    card = next(d for d in nas.who[who].get("/api/phone").json()["devices"] if d["name"] == "Phone")
    if who == "owner":
        assert r.json() == {"detail": "That's in a locked folder"} and card["stopped"].startswith("That's in a locked folder.")
    else:
        assert (r.status_code, r.json()) == NOT_FOUND
        assert card["stopped"].startswith("Your account can't put files into that folder any more.")
    assert nas.tree() == was


@pytest.mark.parametrize("who", WHO)
def test_a_stranger_with_an_upload_link(nas, who):
    """Whoever made the link, a stranger sends through it."""
    from fastapi.testclient import TestClient
    from nasby import api
    was = nas.tree()
    r = TestClient(api.app).put(f"/u/{nas.links[who]}/file", params={"name": "n.txt"}, content=b"n")
    assert (r.status_code, r.json()) == (409, {"detail": "The folder this link points to isn't there any more"})
    assert nas.tree() == was


# ---------------------------------------------------------------- by number
@pytest.mark.parametrize("who", WHO)
def test_a_document_in_it(nas, who):
    r = nas.who[who].get(f"/api/docedit/config/{nas.ids['shut']}")
    if who == "owner":
        assert (r.status_code, r.json()) == (403, {"detail": "That file is in a locked folder"})
    else:
        assert (r.status_code, r.json()) == NOT_FOUND == _said(nas.who[who].get("/api/docedit/config/999999"))


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_a_searchable_copy_from_it(nas, who):
    (nas.root / "_originals").mkdir(exist_ok=True)
    (nas.root / "_originals/tax.pdf").write_bytes(b"x")
    cid = nas.row("INSERT INTO conversions (path, original, size) VALUES ('Home/Vault/tax.pdf', '_originals/tax.pdf', 1) RETURNING id")
    t = nas.who[who]
    r = t.post(f"/api/conversions/{cid}/restore")
    if who == "owner":
        assert r.json() == {"detail": "That's in a locked folder"}
    else:
        assert _said(r) == _said(t.post("/api/conversions/999999/restore"))


@pytest.mark.parametrize("who", WHO)
def test_undoing_what_leads_into_it(nas, who):
    """The paths don't say that it's locked: a link leads there."""
    mid = nas.row("INSERT INTO moves (item_id, from_path, to_path) VALUES (%s, 'Home/Link/a.txt', 'Home/a.txt') RETURNING id", nas.ids["doc"])
    t = nas.who[who]
    r = t.post(f"/api/moves/{mid}/undo")
    if who == "owner":
        assert r.json() == {"detail": "That's in a locked folder"}
    else:
        assert _said(r) == _said(t.post("/api/moves/999999/undo")) and "lock" not in r.text


# ---------------------------------------------------------------- what's said in a sentence, or kept for later
@pytest.mark.parametrize("who", WHO)
def test_ask(nas, who):
    from fastapi import HTTPException
    from nasby import accounts, ask_actions, db

    def said(folder):
        with db.connect() as c:
            u = accounts.OWNER if who == "owner" else accounts.by_key(c, f"user:{nas.ids[who]}")
            token = accounts.CURRENT.set(u)
            try:
                ask_actions._target(c, "move", folder)
            except HTTPException as e:
                return e.status_code, e.detail.replace(folder, "PLACE")
            finally:
                accounts.CURRENT.reset(token)
        return 200, ""
    for locked, _ in PLACES:
        status, words = said(locked)
        if who == "owner":
            assert words == "That's in a locked folder"
        else:
            assert (status, words) == (403, "Your account can't put files there"), locked


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_a_rule_and_a_cloud_drive(nas, who):
    t = nas.who[who]
    rule = t.post("/api/rules", json={"name": f"r {who}", "field": "name", "match_type": "contains", "pattern": "zz", "target_folder": "Home/Vault"})
    cloud = t.post("/api/cloud", json={"name": "Drive", "type": "drive", "folder": "", "dest": "Home/Vault", "token": "{}"})
    if who == "owner":
        assert rule.json() == {"detail": "That's in a locked folder"} and "That's in a locked folder" in cloud.text
    else:
        assert (rule.status_code, rule.json()) == NOT_FOUND
        assert cloud.json() == {"detail": "The NAS folder can't be Home/Vault. Your account can't put files there"}


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_what_automations_and_imports_wrote_down(nas, who):
    from nasby import activity, automations, db
    with db.connect() as c:
        c.execute("DELETE FROM automations")
        aid = c.execute("""INSERT INTO automations (name, match, actions) VALUES ('Sort', '{"field": "name", "match_type": "contains", "pattern": "a", "folder": "", "category": ""}',
                           '{"folder": "Home/{year}", "review": true}')
                           RETURNING id""").fetchone()["id"]
        c.execute("INSERT INTO automation_runs (automation_id, item_id, matched, said) VALUES (%s, %s, true, %s)",
                  (aid, nas.ids["doc"], f"no move: {automations.LOCKED}"))
        activity.log("move", f"Automation “Sort” on Home/a.txt: no move: {automations.LOCKED}", conn=c, who="")
        db.set_state(c, "import_status", json.dumps({
            "state": "done", "message": "", "at": "2026-01-01T00:00:00+00:00", "sources": ["Home/Takeout"], "done": 1, "total": 1, "imported": 0, "duplicates": 0, "dated": 0, "bytes": 0,
            "folders": [], "failed": 1, "errors": ["Home/x: it's a locked folder: what's in there wasn't imported"]}))
    t = nas.who[who]
    seen = t.get("/api/automations").text + t.get("/api/activity", params={"q": "Sort"}).text + json.dumps(t.get("/api/import").json()["status"])
    assert ("locked" in seen) == (who == "owner"), seen


def test_a_hidden_automation_is_not_there_to_run(nas):
    """An Admin isn't told of an automation that names a locked folder, not by its number either."""
    aid = nas.row("""INSERT INTO automations (name, enabled, match, actions) VALUES ('Home/Vault', false, '{}', '{}') RETURNING id""")
    t = nas.who["admin"]
    assert _said(t.post(f"/api/automations/{aid}/existing")) == _said(t.post("/api/automations/999999/existing"))
    assert nas.who["owner"].post(f"/api/automations/{aid}/existing").status_code == 409
