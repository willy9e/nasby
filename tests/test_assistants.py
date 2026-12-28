"""The Assistants add-on: an AI app connects over MCP, looks and suggests. Above all, what it must never be told."""
import json
import logging
import os
from datetime import date, timedelta

import pytest
from conftest import TEST_PASSWORD, client, reset_db

PW = "Probe-Horse-77-Long"
MODERN, META = "2026-07-28", "io.modelcontextprotocol/"
HIDDEN = ("locked", "private", "sensitive", "trash", "outside")


class NAS:
    """A NAS with one file that may be told of, and one of every kind that may not. The hidden ones all have "zzsecret"
    in "zz" and their kind in all that's known of
    them ("zzlocked"), and "zebra" in their words, as the visible one has."""

    def __init__(self, tmp, owner):
        from onenas import auth, db
        self.tmp, self.owner, self.ids = tmp, owner, {}
        with db.connect() as c:
            c.execute("INSERT INTO users (name, role, folders, pw_hash) VALUES ('Ann', 'editor', '{}', %s)", (auth.hash_password(PW),))
        self.put("ok", "Papers/policy.pdf", title="Policy", summary="Home insurance", text_content="zebra policy words")
        for key, path in (("locked", "Vault/zzlocked.pdf"), ("private", "Users/Ann/zzprivate.pdf"), ("sensitive", "Papers/zzsensitive.jpg"),
                          ("trash", "_to_delete/Papers/zztrash.pdf"), ("outside", "Other/zzoutside.pdf")):
            word = "zz" + key
            self.put(key, path, title=word, summary=word, correspondent=word, text_content=f"zebra zzsecret {word}",
                     doc_type="bill", tags=[word], sensitive=key == "sensitive")
        with db.connect() as c:
            db.set_state(c, "locked_folders", json.dumps(["Vault"]))      # the row is still there: the moment after locking
            for i in self.ids.values():
                c.execute("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'renew', current_date + 3)", (i,))

    def put(self, key, path, **more):
        from onenas import db
        os.makedirs(self.tmp / os.path.dirname(path), exist_ok=True)
        (self.tmp / path).write_text("x")
        k = {"path": path, "name": os.path.basename(path), "ext": os.path.splitext(path)[1], "size": 9, "status": "done",
             "expires": date.today() + timedelta(days=9), **more}
        with db.connect() as c:
            self.ids[key] = c.execute(f"INSERT INTO items ({', '.join(k)}) VALUES ({', '.join(['%s'] * len(k))}) RETURNING id",
                                      list(k.values())).fetchone()["id"]
        return self.ids[key]

    def connect(self, name="Desk", folders=(), app="claude"):
        r = self.owner.post("/api/assistants", json={"name": name, "app": app, "folders": list(folders)})
        assert r.status_code == 200, r.text
        return Assistant(r.json()["key"], r.json()["id"])

    def waiting(self):
        return self.owner.get("/api/suggestions").json()


class Assistant:
    def __init__(self, key, aid=0):
        from fastapi.testclient import TestClient
        from onenas import api
        self.key, self.id, self.t = key, aid, TestClient(api.app, raise_server_exceptions=False)

    def post(self, method, params=None, headers=None, rid=1):
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if rid is not None:
            msg["id"] = rid
        return self.t.post("/mcp", json=msg, headers={"Authorization": f"Bearer {self.key}", **(headers or {})})

    def modern(self, method, params=None, **over):
        params = {**(params or {}), "_meta": {META + "protocolVersion": MODERN, META + "clientCapabilities": {}}}
        head = {"MCP-Protocol-Version": MODERN, "Mcp-Method": method, **({"Mcp-Name": params["name"]} if method == "tools/call" else {})}
        return self.post(method, params, {**head, **over})

    def tool(self, name, /, **args):
        """The answer as the app gets it, and in "data" what its words were written from, for a closer look."""
        from addon_assistants import tools
        made, was = [], tools.call
        with pytest.MonkeyPatch.context() as m:
            m.setattr(tools, "call", lambda *a: made.append(was(*a)) or made[-1])
            r = self.post("tools/call", {"name": name, "arguments": args})
        assert r.status_code == 200, r.text
        out = r.json()["result"]
        assert "structuredContent" not in out          # an app that gives its model both would send every text twice
        return {**out, "data": made[0][1]}

    def text(self, name, /, **args):
        return self.tool(name, **args)["content"][0]["text"]


@pytest.fixture
def nas(monkeypatch, tmp_path):
    from onenas import config
    reset_db()
    owner = client(("assistants",))
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    return NAS(tmp_path, owner)


def _hidden_from(nas, kind):
    """An assistant that the file of this kind is kept from."""
    return nas.connect(folders=["Papers"] if kind == "outside" else [])


def _all(result):
    return json.dumps(result)


# ---------------------------------------------------------------- what it's never told
@pytest.mark.parametrize("kind", HIDDEN)
def test_search_and_read_say_nothing(nas, kind):
    a, iid = _hidden_from(nas, kind), nas.ids[kind]
    for args in ({"query": "zebra"}, {"query": "zzsecret"}, {"query": ""}, {"query": ".pdf"}):
        out = a.tool("search", **args)
        assert iid not in [f["id"] for f in out["data"]["files"]], args
        assert out["data"]["total"] == len(out["data"]["files"])
        assert "zz" + kind not in _all(out["data"]), args
    assert a.tool("search", query="zz" + kind)["data"]["total"] == 0
    # asked for by its number: word for word the answer for a number that isn't there
    assert a.tool("read_file", id=iid) == a.tool("read_file", id=999999)
    assert a.text("read_file", id=iid) == "No such file."


@pytest.mark.parametrize("kind", HIDDEN)
def test_folders_coming_up_and_suggest_say_nothing(nas, kind):
    a, iid = _hidden_from(nas, kind), nas.ids[kind]
    path = {"locked": "Vault/zzlocked.pdf", "private": "Users/Ann/zzprivate.pdf", "sensitive": "Papers/zzsensitive.jpg",
            "trash": "_to_delete/Papers/zztrash.pdf", "outside": "Other/zzoutside.pdf"}[kind]
    folder = os.path.dirname(path)
    listed = a.tool("list_folder", path=folder)
    assert "zz" + kind not in _all(listed)
    if kind != "sensitive":
        assert listed == a.tool("list_folder", path="Nowhere/At all")
        assert folder not in a.tool("list_folder", path="")["data"]["folders"]
    else:
        assert listed["data"]["total"] == 1
    up = a.tool("coming_up", days=30)["data"]
    assert iid not in [r["id"] for r in up["rows"]] and up["total"] == len(up["rows"]) and nas.ids["ok"] in [r["id"] for r in up["rows"]]
    # nothing can be suggested for it, and the answer doesn't tell it apart from one that isn't there
    assert a.tool("suggest", id=iid, folder="Papers", reason="r") == a.tool("suggest", id=999999, folder="Papers", reason="r")
    if kind != "sensitive":          # nor can anything be sent into its folder
        assert a.tool("suggest", id=nas.ids["ok"], folder=folder, reason="r") == a.tool("suggest", id=nas.ids["ok"], folder="Nowhere", reason="r")
    assert not nas.waiting()


def test_kept_to_folders(nas):
    a = nas.connect(folders=["Papers"])
    got = a.tool("search", query="zebra")["data"]
    assert [f["id"] for f in got["files"]] == [nas.ids["ok"]] and got["total"] == 1
    assert a.tool("list_folder")["data"]["folders"] == ["Papers"]
    assert "policy.pdf" in a.text("list_folder", path="Papers")
    assert "zebra policy words" in a.text("read_file", id=nas.ids["ok"])


def test_moved_out_of_its_folder_afterwards(nas):
    from onenas import db
    a = nas.connect(folders=["Papers"])
    assert "zebra" in a.text("read_file", id=nas.ids["ok"])
    with db.connect() as c:
        os.rename(nas.tmp / "Papers/policy.pdf", nas.tmp / "Other/policy.pdf")
        c.execute("UPDATE items SET path = 'Other/policy.pdf' WHERE id = %s", (nas.ids["ok"],))
    assert a.text("read_file", id=nas.ids["ok"]) == "No such file."
    assert a.tool("search", query="policy")["data"]["total"] == 0


def test_a_renamed_folder_takes_the_assistant_along(nas):
    a = nas.connect(folders=["Papers"])
    r = nas.owner.post("/api/fs/rename", json={"path": "Papers", "name": "Documents"})
    assert r.status_code == 200, r.text
    assert nas.owner.get("/api/assistants").json()["assistants"][0]["folders"] == ["Documents"]
    assert "zebra" in a.text("read_file", id=nas.ids["ok"])


def test_nothing_runs_as_the_owner(nas):
    """accounts.CURRENT is the owner unless it's set, and the owner sees everything: may_see must refuse to answer then."""
    from onenas import accounts, addons, db
    tools = __import__("addon_assistants.tools", fromlist=["x"])
    assert addons.on("assistants") and accounts.is_owner()
    with db.connect() as c, pytest.raises(RuntimeError):
        tools.may_see(c, [nas.ids["private"]])


# ---------------------------------------------------------------- reading
def test_a_long_file_in_parts_and_what_cant_be_read(nas):
    a = nas.connect()
    nas.put("long", "Papers/long.txt", text_content="a" * 8000 + "b" * 8000 + "c")
    nas.put("new", "Papers/new.pdf", status="new")
    nas.put("pw", "Papers/pw.pdf", pdf_lock="ask")
    nas.put("pic", "Papers/dog.jpg", summary="A dog on a beach")
    got = a.tool("read_file", id=nas.ids["long"], part=2)["data"]
    assert got["parts"] == 3 and got["text"] == "b" * 8000
    assert "part 1 of 3" in a.text("read_file", id=nas.ids["long"])
    assert a.tool("read_file", id=nas.ids["long"], part=4)["isError"]
    assert "hasn't been read yet" in a.text("read_file", id=nas.ids["new"])
    assert "needs a password" in a.text("read_file", id=nas.ids["pw"])
    assert "A dog on a beach" in a.text("read_file", id=nas.ids["pic"])


def test_what_it_read_is_listed_for_the_owner(nas):
    from onenas import db
    a = nas.connect()
    a.tool("search", query="zebra")
    a.tool("list_folder", path="Papers")
    a.tool("coming_up")
    row = nas.owner.get("/api/assistants").json()["assistants"][0]
    assert row["read_today"] == 0 and row["reads"] == [] and row["last_used"]      # only reading a file counts as read
    a.tool("read_file", id=nas.ids["ok"])
    a.tool("read_file", id=nas.ids["ok"])
    row = nas.owner.get("/api/assistants").json()["assistants"][0]
    assert row["read_today"] == 1 and row["reads"][0]["path"] == "Papers/policy.pdf"
    with db.connect() as c:                       # deleted or locked: its name goes by itself
        c.execute("DELETE FROM items WHERE id = %s", (nas.ids["ok"],))
    got = nas.owner.get(f"/api/assistants/{a.id}/reads").json()
    assert got["total"] == 1 and got["reads"][0]["path"] is None and got["reads"][0]["id"] is None
    with db.connect() as c:
        c.execute("UPDATE assistant_reads SET at = now() - interval '91 days'")
    assert nas.owner.get(f"/api/assistants/{a.id}/reads").json()["total"] == 0


# ---------------------------------------------------------------- suggestions
def test_a_suggestion_waits_in_review(nas):
    from onenas import db
    a = nas.connect(name="Desk")
    got = a.tool("suggest", id=nas.ids["ok"], folder="Other", name="Home policy", reason="It belongs\nwith the others. " + "x" * 400)
    assert got["data"] == {"status": "made", "to": "Other/Home policy.pdf"}, got
    s = nas.waiting()[0]
    assert s["confidence"] == 0 and s["reason"].startswith("Assistant (Desk): It belongs with the others.") and "\n" not in s["reason"]
    assert len(s["reason"]) == len("Assistant (Desk): ") + 300
    assert a.tool("suggest", id=nas.ids["ok"], folder="Papers", name="Another", reason="r")["data"] == {"status": "waiting"}
    assert nas.owner.get("/api/assistants").json()["assistants"][0]["waiting"] == 1
    assert nas.owner.post(f"/api/suggestions/{s['id']}/reject").status_code == 200
    assert a.tool("suggest", id=nas.ids["ok"], folder="Other", name="Home policy", reason="r")["data"] == {"status": "rejected"}
    assert (nas.tmp / "Papers/policy.pdf").exists()


@pytest.mark.parametrize("reason", ["fine", "Rule: everything", "Automation: tidy"])
def test_automatic_filing_never_takes_one(nas, monkeypatch, reason):
    from onenas import config, db, intake
    a = nas.connect()
    nas.put("in", "Inbox/scan.pdf")
    assert a.tool("suggest", id=nas.ids["in"], folder="Papers", reason=reason)["data"]["status"] == "made"
    assert nas.waiting()[0]["reason"] == f"Assistant (Desk): {reason}"
    monkeypatch.setattr(config, "INBOX_FOLDER", "Inbox")
    monkeypatch.setattr(config, "AUTO_FILE", True)
    monkeypatch.setattr(config, "AUTO_FILE_MIN", 0.5)
    with db.connect() as c:
        c.execute("UPDATE suggestions SET confidence = 1")            # also one that claims to be certain
        assert intake.auto_file(c) == 0
    assert len(nas.waiting()) == 1 and (nas.tmp / "Inbox/scan.pdf").exists()


def test_approving_by_confidence_leaves_it(nas):
    a = nas.connect()
    a.tool("suggest", id=nas.ids["ok"], folder="Other", reason="r")
    r = nas.owner.post("/api/suggestions/bulk", json={"action": "approve", "group": {"by": "to", "all": True, "min_conf": 0.5}})
    assert r.status_code == 200 and r.json()["done"] == [] and len(nas.waiting()) == 1


def test_the_reason_is_for_whoever_runs_nasby(nas):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    a = nas.connect()
    a.tool("suggest", id=nas.ids["ok"], folder="Other", reason="Like zzlocked in Vault")
    auth.reset_limits()
    ann = TestClient(api.app)
    assert ann.post("/api/login", json={"name": "Ann", "password": PW}).status_code == 200
    rows = ann.get("/api/suggestions").json()
    assert rows and rows[0]["reason"] == "Assistant (Desk): "


def test_a_hundred_waiting_at_most(nas, monkeypatch):
    tools = __import__("addon_assistants.tools", fromlist=["x"])
    assert tools.WAITING == 100
    monkeypatch.setattr(tools, "WAITING", 2)
    a, b = nas.connect(), nas.connect(name="Other one")
    for n in range(3):
        nas.put(f"f{n}", f"Papers/f{n}.pdf")
    assert [a.tool("suggest", id=nas.ids[f"f{n}"], folder="Other", reason="r")["isError"] for n in range(3)] == [False, False, True]
    assert not b.tool("suggest", id=nas.ids["f2"], folder="Other", reason="r")["isError"]


# ---------------------------------------------------------------- the owner's page
def test_only_the_owner(nas):
    from fastapi.testclient import TestClient
    from onenas import accounts, api, auth, db, rights
    a = nas.connect()
    for level in ("admin", "editor"):
        with db.connect() as c:
            c.execute("UPDATE users SET level = %s, rights = %s, role = 'editor' WHERE name = 'Ann'", (level, list(rights.RIGHTS)))
        auth.reset_limits()
        t = TestClient(api.app)
        assert t.post("/api/login", json={"name": "Ann", "password": PW}).status_code == 200
        for method, url, body in (("GET", "/api/assistants", None), ("POST", "/api/assistants", {"name": "x", "app": "other"}),
                                  ("PUT", f"/api/assistants/{a.id}", {"folders": []}), ("POST", f"/api/assistants/{a.id}/off", None),
                                  ("DELETE", f"/api/assistants/{a.id}", None), ("GET", f"/api/assistants/{a.id}/reads", None),
                                  ("GET", "/api/assistants/extension", None)):
            r = t.request(method, url, json=body)
            assert r.status_code == 403, (level, method, url, r.text)
    assert a.post("ping").status_code == 200


def test_connecting(nas):
    got = nas.owner.post("/api/assistants", json={"name": " My (laptop)\n", "app": "code", "folders": ["Papers/"]}).json()
    assert got["key"].startswith("as_") and got["url"] == "http://testserver/mcp"
    row = nas.owner.get("/api/assistants").json()["assistants"][0]
    assert row["name"] == "My laptop" and row["folders"] == ["Papers"] and row["last_used"] is None
    post = lambda **k: nas.owner.post("/api/assistants", json={"name": "B", "app": "other", "folders": [], **k}).status_code
    assert post(name="my LAPTOP") == 409 and post(name="()") == 400 and post(name="x" * 61) == 400 and post(app="nope") == 400
    for bad in (["Vault"], ["Users/Ann"], ["_to_delete"], ["Nowhere"], [""], "Papers", ["../etc"], ["@docker"]):
        os.makedirs(nas.tmp / "@docker", exist_ok=True)
        assert post(folders=bad) == 400, bad
    for n in range(19):
        assert post(name=f"n{n}") == 200
    assert post(name="one too many") == 409


def test_changing_and_turning_off(nas):
    a = nas.connect()
    assert nas.owner.delete(f"/api/assistants/{a.id}").status_code == 409
    assert nas.owner.put(f"/api/assistants/{a.id}", json={"name": "Study", "folders": ["Other"]}).status_code == 200
    assert a.text("read_file", id=nas.ids["ok"]) == "No such file."
    assert nas.owner.post(f"/api/assistants/{a.id}/off").status_code == 200
    r = a.post("ping")
    assert r.status_code == 401 and r.json()["error"] and "www-authenticate" not in r.headers
    assert nas.owner.get("/api/assistants").json()["assistants"][0]["off_at"]
    assert nas.owner.delete(f"/api/assistants/{a.id}").status_code == 200
    said = [e["detail"] for e in nas.owner.get("/api/activity").json()["rows"]]
    for line in ("Connected the assistant Desk", "Changed what the assistant Study sees", "Turned off the assistant Study"):
        assert line in said


# ---------------------------------------------------------------- when access ends
def test_removing_the_add_on_ends_every_key(nas):
    a = nas.connect()
    assert nas.owner.request("DELETE", "/api/addons/assistants", json={}).status_code == 200
    assert a.post("ping").status_code == 404
    assert a.t.get("/mcp").status_code == 404
    assert nas.owner.post("/api/addons/assistants").status_code == 200
    assert a.post("ping").status_code == 401


def test_a_new_password_ends_every_key(nas):
    a = nas.connect()
    new = "Another-Horse-99-Battery"
    r = nas.owner.post("/api/settings/password", json={"current_password": TEST_PASSWORD, "password": new})
    assert r.status_code == 200, r.text
    assert a.post("ping").status_code == 401
    assert nas.owner.get("/api/assistants").json()["assistants"][0]["off_at"]
    assert nas.connect(name="After").post("ping").status_code == 200


def test_a_reset_on_the_nas_ends_every_key(nas, monkeypatch):
    from onenas import addons, reset_password
    a = nas.connect()
    monkeypatch.setattr(reset_password.getpass, "getpass", lambda *_: "Another-Horse-99-Battery")
    monkeypatch.setattr(addons, "LOADED", {})                  # that program runs without add-ons
    reset_password.main()
    monkeypatch.undo()
    assert a.post("ping").status_code == 401


# ---------------------------------------------------------------- the address
def test_without_the_add_on_there_is_no_address(monkeypatch):
    from fastapi.testclient import TestClient
    from onenas import api
    reset_db()
    client(())
    t = TestClient(api.app)
    for method in ("POST", "GET", "DELETE"):
        assert t.request(method, "/mcp", headers={"Authorization": "Bearer as_x"}).status_code == 404


def test_an_app_with_an_old_key_locks_nobody_out(nas):
    """One that was turned off goes on asking for as long as it's open. On the same computer the owner still signs in, and
    the assistants that are on still get their answers."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    from conftest import TEST_PASSWORD
    a, old = nas.connect(), nas.connect(name="Old")
    nas.owner.post(f"/api/assistants/{old.id}/off")
    assert {old.post("ping").status_code for _ in range(auth.FAIL_LIMIT * 3)} == {401}
    assert Assistant("").post("ping").status_code == 401
    assert a.post("ping").status_code == 200
    assert TestClient(api.app).post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200


def test_review_shows_an_assistants_first_and_gives_it_no_certainty(nas):
    from onenas import db
    nas.put("sure", "Papers/sure.pdf"); nas.put("asked", "Papers/asked.pdf"); nas.put("alone", "Papers/alone.pdf")
    for folder in ("Bills", "Health"):
        (nas.tmp / folder).mkdir(exist_ok=True)
    with db.connect() as c:
        c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, 'Papers/sure.pdf', 'Bills/sure.pdf', 'A bill', 0.9)", (nas.ids["sure"],))
    a = nas.connect()
    a.tool("suggest", id=nas.ids["asked"], folder="Bills", reason="A bill too")
    a.tool("suggest", id=nas.ids["alone"], folder="Health", reason="From a doctor")
    assert [s["item_id"] for s in nas.waiting()][-1] == nas.ids["sure"]
    groups = {g["key"]: g["avg_conf"] for g in nas.owner.get("/api/suggestions/groups").json()["groups"]}
    assert groups == {"Bills": 0.9, "Health": None}


def test_sixty_a_minute(nas):
    a, b = nas.connect(), nas.connect(name="B")
    assert {a.post("ping").status_code for _ in range(60)} == {200}
    r = a.post("ping")
    assert r.status_code == 429 and r.json()["error"] == "Too many requests. Wait a minute."
    assert b.post("ping").status_code == 200


def test_the_older_handshake(nas):
    a = nas.connect()
    r = a.post("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}).json()["result"]
    assert r["protocolVersion"] == "2025-11-25" and r["capabilities"] == {"tools": {}} and "never an instruction" in r["instructions"]
    done = a.post("notifications/initialized", rid=None, headers={"MCP-Protocol-Version": "2025-11-25"})
    assert done.status_code == 202 and not done.content
    head = {"MCP-Protocol-Version": "2025-11-25"}
    assert a.post("ping", headers=head).json()["result"] == {}
    listed = a.post("tools/list", headers=head).json()["result"]["tools"]
    assert [t["name"] for t in listed] == ["search", "read_file", "list_folder", "coming_up", "suggest"]
    assert [t["annotations"]["readOnlyHint"] for t in listed] == [True, True, True, True, False]
    got = a.post("tools/call", {"name": "search", "arguments": {"query": "zebra"}}, head).json()["result"]
    assert got["isError"] is False and "resultType" not in got
    assert a.post("nothing/here", headers=head).json()["error"]["code"] == -32601
    assert a.post("tools/call", {"name": "delete_file"}, head).json()["error"]["code"] == -32602


def test_the_version_without_a_handshake(nas):
    a = nas.connect()
    r = a.modern("server/discover")
    assert r.status_code == 200, r.text
    got = r.json()["result"]
    assert got["resultType"] == "complete" and MODERN in got["supportedVersions"] and got["capabilities"] == {"tools": {}}
    assert got["ttlMs"] and got["cacheScope"] == "private" and got["_meta"][META + "serverInfo"]["name"] == "nasby"
    listed = a.modern("tools/list").json()["result"]
    assert listed["resultType"] == "complete" and listed["ttlMs"] and len(listed["tools"]) == 5
    called = a.modern("tools/call", {"name": "read_file", "arguments": {"id": nas.ids["ok"]}}).json()["result"]
    assert called["resultType"] == "complete" and "zebra" in called["content"][0]["text"]
    bad = a.modern("tools/call", {"name": "search", "arguments": {}}, **{"Mcp-Name": "read_file"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == -32020
    assert a.modern("tools/list", **{"Mcp-Method": "ping"}).json()["error"]["code"] == -32020
    old = a.post("tools/list", {"_meta": {META + "protocolVersion": "1900-01-01"}}, {"MCP-Protocol-Version": "1900-01-01"})
    assert old.status_code == 400 and old.json()["error"]["code"] == -32022 and MODERN in old.json()["error"]["data"]["supported"]
    gone = a.modern("ping")
    assert gone.status_code == 404 and gone.json()["error"]["code"] == -32601


def test_what_the_address_refuses(nas):
    a = nas.connect()
    head = {"Authorization": f"Bearer {a.key}"}
    assert a.t.get("/mcp", headers=head).status_code == 405 and a.t.delete("/mcp", headers=head).status_code == 405
    assert a.t.post("/mcp", content=b"x" * ((1 << 20) + 1), headers=head).status_code == 413
    assert a.t.post("/mcp", content=b"{", headers=head).status_code == 400
    assert a.t.post("/mcp", content=b"[]", headers=head).status_code == 400
    assert a.post("ping", headers={"Origin": "http://evil.example"}).status_code == 403


def test_the_public_address_doesnt_open_it():
    from onenas import door
    assert not any(rx.fullmatch("/mcp") for rx in door.OPENS.values())


def test_the_key_is_written_nowhere(nas, caplog):
    from onenas import db
    caplog.set_level(logging.DEBUG, logger="onenas")
    a = nas.connect()
    a.tool("read_file", id=nas.ids["ok"])
    a.tool("suggest", id=nas.ids["ok"], folder="Other", reason="r")
    Assistant(a.key + "x").post("ping")
    with db.connect() as c:
        kept = json.dumps([c.execute("SELECT * FROM activity").fetchall(), c.execute("SELECT * FROM assistants").fetchall(),
                           c.execute("SELECT * FROM state").fetchall()], default=str)
    assert a.key[3:] not in kept and a.key[3:] not in caplog.text


# ---------------------------------------------------------------- what counts, held requests and other people's pages tell
def _account(level):
    from fastapi.testclient import TestClient
    from onenas import api, auth, db, rights
    with db.connect() as c:
        c.execute("UPDATE users SET level = %s, rights = %s, role = 'editor' WHERE name = 'Ann'", (level, list(rights.RIGHTS)))
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": "Ann", "password": PW}).status_code == 200
    return t


def test_counts_at_their_limit_dont_tell_of_sensitive_pictures(nas, monkeypatch):
    from addon_assistants import tools
    from onenas.routes import search
    monkeypatch.setattr(tools, "MOST_FOUND", 4)          # 1000 and 3000 in real life
    monkeypatch.setattr(search, "BROWSE_MAX", 4)
    a = nas.connect()
    for n in range(4):
        nas.put(f"q{n}", f"Papers/q{n}.pdf", text_content="quince", mtime="2026-01-01")
    for n in range(8):
        nas.put(f"b{n}", f"Photos/b{n}.jpg", mtime="2026-01-01")
    asked = (("search", {"query": "quince"}), ("search", {"query": "", "folder": "Photos"}), ("list_folder", {"path": "Photos"}))
    before = [a.text(tool, **args) for tool, args in asked]
    assert before[0].startswith("4 files found.") and before[1].startswith("At least 4 files found.")
    assert before[2].startswith("Photos: 0 folders, at least 4 files.")
    for n in range(2):
        nas.put(f"s{n}", f"Photos/a{n}.jpg", text_content="quince", sensitive=True, mtime="2026-06-01")
    assert [a.text(tool, **args) for tool, args in asked] == before


def test_a_count_looks_past_what_only_the_last_check_leaves_out(nas, monkeypatch):
    """A link into a locked folder is still in the index, so it takes a place among the first ones found."""
    from addon_assistants import tools
    monkeypatch.setattr(tools, "MOST_FOUND", 2)
    a = nas.connect()
    for n in range(3):
        nas.put(f"q{n}", f"Papers/q{n}.pdf", text_content="quince", mtime="2026-01-01")
    before = a.text("search", query="quince")
    for n in range(3):
        nas.put(f"l{n}", f"Papers/l{n}.pdf", text_content="quince quince quince", mtime="2026-06-01")
        (nas.tmp / f"Papers/l{n}.pdf").unlink()
        (nas.tmp / f"Papers/l{n}.pdf").symlink_to(nas.tmp / "Vault/zzlocked.pdf")
    assert a.text("search", query="quince") == before and before.startswith("At least 2 files found.")


def test_what_only_the_meaning_finds_stands_apart_and_isnt_counted(nas, monkeypatch):
    from onenas import db, reading
    near = [1.0] + [0.0] * 767
    monkeypatch.setattr(reading, "embed", lambda *a, **k: near)
    nas.put("far", "Papers/roof.pdf", text_content="shingles")
    with db.connect() as c:
        c.execute("UPDATE items SET embedding = %s::vector", (str(near),))
    a = nas.connect(folders=["Papers"])
    got = a.tool("search", query="policy")
    assert got["content"][0]["text"].startswith("1 file found. Page 1 of 1.") and got["data"]["total"] == 1
    assert [f["id"] for f in got["data"]["files"]] == [nas.ids["ok"]] and [f["id"] for f in got["data"]["near"]] == [nas.ids["far"]]
    assert "zz" not in _all(got) and "closest in meaning" in got["content"][0]["text"]
    assert not a.tool("search", query="")["data"]["near"]


def test_a_folder_of_many_folders_comes_in_pages(nas):
    a = nas.connect()
    for n in range(60):
        (nas.tmp / "Many" / f"f{n:02d}").mkdir(parents=True)
    nas.put("m", "Many/last.pdf")
    one, two = (a.tool("list_folder", path="Many", page=n)["data"] for n in (1, 2))
    assert len(one["folders"]) == 50 and not one["files"] and one["pages"] == 2
    assert len(two["folders"]) == 10 and [f["id"] for f in two["files"]] == [nas.ids["m"]]


def test_a_link_out_of_the_nas_leads_nowhere(nas, tmp_path_factory):
    away = tmp_path_factory.mktemp("elsewhere")
    (away / "zzaway").mkdir()
    (nas.tmp / "Papers" / "out").symlink_to(away)
    a = nas.connect()
    for path in ("Papers/out", "Papers/out/zzaway"):
        assert a.text("list_folder", path=path) == a.text("list_folder", path="Papers/nothing")


def _held(a, meanwhile, name, args):
    """A request whose headers are sent, and whose body only after `meanwhile`."""
    import anyio
    from onenas import api
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}).encode()
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "path": "/mcp", "raw_path": b"/mcp",
             "query_string": b"", "scheme": "http", "server": ("testserver", 80), "client": ("127.0.0.1", 5), "root_path": "",
             "headers": [(b"host", b"testserver"), (b"authorization", f"Bearer {a.key}".encode()), (b"content-length", str(len(body)).encode())]}
    sent, asked = [], []

    async def main():
        async def receive():
            if not asked and meanwhile:
                asked.append(1)
                await anyio.to_thread.run_sync(meanwhile)
                return {"type": "http.request", "body": body, "more_body": False}
            await anyio.sleep(30)
            return {"type": "http.disconnect"}

        async def send(m):
            sent.append(m)
        await api.app(scope, receive, send)
    anyio.run(main)
    return next(m["status"] for m in sent if m["type"] == "http.response.start"), b"".join(m.get("body", b"") for m in sent)


def test_a_request_begun_before_goes_by_what_holds_when_its_there(nas):
    a, b, late = nas.connect(), nas.connect(name="B"), nas.connect(name="C")
    status, out = _held(a, lambda: nas.owner.put(f"/api/assistants/{a.id}", json={"folders": ["Papers"]}), "read_file", {"id": nas.ids["outside"]})
    assert status == 200 and b"No such file." in out and b"zzoutside" not in out
    assert _held(b, lambda: nas.owner.post(f"/api/assistants/{b.id}/off"), "search", {"query": "policy"})[0] == 401
    change = {"current_password": TEST_PASSWORD, "password": "Another-Long-Horse-99"}
    assert _held(late, lambda: nas.owner.post("/api/settings/password", json=change), "read_file", {"id": nas.ids["ok"]})[0] == 401


def test_a_request_that_never_comes_ends(nas, monkeypatch):
    from addon_assistants import mcp
    monkeypatch.setattr(mcp, "BODY_SECONDS", 0.2)
    assert _held(nas.connect(), None, "search", {"query": "policy"})[0] == 408


def test_an_admin_isnt_told_which_assistants_there_are(nas):
    a = nas.connect(name="Lawyer bot")
    nas.owner.put(f"/api/assistants/{a.id}", json={"folders": ["Papers"]})
    nas.owner.post(f"/api/assistants/{a.id}/off")
    lines = lambda t: [r["detail"] for r in t.get("/api/activity").json()["rows"] if "Lawyer" in r["detail"]]
    assert len(lines(nas.owner)) == 3 and lines(_account("admin")) == []


def test_a_reason_doesnt_name_a_folder_thats_locked_since(nas):
    from onenas import db
    a = nas.connect(name="Desk")
    nas.put("p", "Plans/offer.pdf"); nas.put("fine", "Papers/fine.pdf")
    a.tool("suggest", id=nas.ids["ok"], folder="Other", reason="Belongs with Plans/offer.pdf")
    a.tool("suggest", id=nas.ids["fine"], folder="Other", reason="It's a letter")
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["Vault", "Plans"]))
    reasons = lambda t: sorted(r["reason"] for r in t.get("/api/suggestions").json())
    assert reasons(_account("admin")) == ["Assistant (Desk): ", "Assistant (Desk): It's a letter"]
    assert "Assistant (Desk): Belongs with Plans/offer.pdf" in reasons(nas.owner)
