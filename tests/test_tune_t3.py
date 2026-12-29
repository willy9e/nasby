"""What arrives from outside is in What changed, a long shared folder says it goes on, and a refused email says why."""
import base64
import io
import json
import re
import smtplib

import pytest
from conftest import TEST_PASSWORD, client, reset_db

PW = "Probe-Horse-77-Long"


def _signin(name=""):
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": PW if name else TEST_PASSWORD}).status_code == 200
    return t


def _anyone():
    from fastapi.testclient import TestClient
    from nasby import api
    return TestClient(api.app)


def _rows(sql, *args):
    from nasby import db
    with db.connect() as c:
        return c.execute(sql, args).fetchall()


@pytest.fixture()
def nas(monkeypatch, tmp_path):
    """The owner, an account kept to one folder, and a locked folder."""
    from nasby import config
    reset_db()
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    for d in ("Kept", "Other", "Vault"):
        (tmp_path / d).mkdir()
    (tmp_path / "Vault" / "secret.txt").write_text("x")
    owner = client(addons=())
    r = owner.post("/api/accounts", json={"name": "Kim", "password": PW, "level": "editor", "everything": False, "folders": ["Kept"]})
    assert r.status_code == 200, r.text
    r = owner.post("/api/locked", json={"path": "Vault"})
    assert r.status_code == 200, r.text
    return owner, _signin("Kim"), tmp_path


def _added():
    return sorted((r["path"], r["size"]) for r in _rows("SELECT path, size FROM file_events WHERE kind = 'added'"))


def _wakes(monkeypatch):
    """What's in the index each time the background loops are told to look, as another connection sees it."""
    from nasby import tasks
    seen = []
    monkeypatch.setattr(tasks, "wake", lambda: seen.append([r["path"] for r in _rows("SELECT path FROM items ORDER BY path")]))
    return seen


# ---------------------------------------------------------------- what arrives
def test_a_file_a_phone_sends_is_in_what_changed_once(nas, monkeypatch):
    owner, kim, _ = nas
    key = kim.post("/api/phone", json={"name": "Phone", "folder": "Kept"}).json()["key"]
    seen = _wakes(monkeypatch)

    def send():
        return _anyone().post("/api/send", params={"name": "a.txt"}, content=b"hello", headers={"Authorization": f"Bearer {key}"})
    assert send().status_code == 200
    assert _added() == [("Kept/a.txt", 5)]
    assert "Kept/a.txt" in seen[-1]                    # told once the file is in the index for everybody
    assert send().status_code == 200                   # the same again, the answer got lost
    assert _added() == [("Kept/a.txt", 5)]
    assert "a.txt" in owner.get("/api/changes").text


def test_a_file_through_an_upload_link_is_in_what_changed(nas, monkeypatch):
    owner, kim, _ = nas
    link = kim.post("/api/upload-links", json={"folder": "Kept"}).json()["url"].rsplit("/", 1)[1]
    seen = _wakes(monkeypatch)
    r = _anyone().put(f"/u/{link}/file", params={"name": "b.txt"}, content=b"four")
    assert r.status_code == 200, r.text
    assert _added() == [("Kept/b.txt", 4)]
    assert seen and "Kept/b.txt" in seen[-1]


def test_a_stranger_cant_put_the_copies_on_hold_with_odd_names(nas):
    from nasby import changes, db
    owner, kim, _ = nas
    link = kim.post("/api/upload-links", json={"folder": "Kept"}).json()["url"].rsplit("/", 1)[1]
    for n in range(6):
        assert _anyone().put(f"/u/{link}/file", params={"name": f"{n}.locked"}, content=b"four").status_code == 200
    with db.connect() as c:
        assert changes.watch(c) is None and changes.held(c) is None
        for n in range(6):              # the same names from anywhere else still set it off
            c.execute("INSERT INTO file_events (kind, path, size) VALUES ('added', %s, 4)", (f"Kept/x{n}.locked",))
        assert "ransomware" in changes.watch(c) and changes.held(c)


def _pdf(pages):
    import pikepdf
    pdf, out = pikepdf.new(), io.BytesIO()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(612, 792))
    pdf.save(out)
    return out.getvalue()


def test_a_pdf_made_by_the_page_tools_is_in_what_changed_and_a_changed_one_is_not_new(nas):
    from nasby import db, scanner
    owner, kim, root = nas
    (root / "Kept" / "in.pdf").write_bytes(_pdf(2))
    with db.connect() as c:
        i = scanner.index_one(c, "Kept/in.pdf")
    r = kim.post("/api/pdf/save", json={"pages": [{"item": i, "page": 0}], "name": "out"})
    assert r.status_code == 200, r.text
    assert _added() == [("Kept/out.pdf", (root / "Kept" / "out.pdf").stat().st_size)]
    r = kim.post("/api/pdf/split", json={"item": i, "every": 1})
    assert r.status_code == 200, r.text
    assert [p for p, _ in _added()] == ["Kept/in - part 1.pdf", "Kept/in - part 2.pdf", "Kept/out.pdf"]
    r = kim.post("/api/pdf/save", json={"pages": [{"item": i, "page": 0}], "replace": str(i)})
    assert r.status_code == 200, r.text
    assert len(_added()) == 3


# ---------------------------------------------------------------- a long shared folder
def _put(path, **k):
    from nasby import db
    k = {"path": path, "name": path.rsplit("/", 1)[1], "ext": ".txt", "size": 1, **k}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(k)}) VALUES ({', '.join(['%s'] * len(k))}) RETURNING id", list(k.values())).fetchone()["id"]


def _listed(page):
    return re.findall(r'\?i=(\d+)"', page)


def _share(who, path="Kept"):
    r = who.post("/api/shares", json={"path": path})
    assert r.status_code == 200, r.text
    return "/s/" + r.json()["url"].rsplit("/", 1)[1]


def test_a_long_shared_folder_says_so_and_has_the_rest(nas, monkeypatch):
    from nasby import shares
    owner, kim, _ = nas
    monkeypatch.setattr(shares, "LIST_MAX", 2)
    # two names that differ only in capitals sort as one, across the end of a page
    ids = [_put(f"Kept/{n}") for n in ("a.txt", "B.txt", "b.txt", "c.txt", "d.txt")]
    url = _share(kim)
    first = _anyone().get(url).text
    assert "1 to 2 of 5" in first and "?page=2" in first and "Previous" not in first
    second, third = _anyone().get(url + "?page=2").text, _anyone().get(url + "?page=3").text
    assert "3 to 4 of 5" in second and "?page=3" in second and "Next 1 " in second
    assert "5 to 5 of 5" in third and "Next" not in third and "Previous 2" in third
    assert [int(x) for p in (first, second, third) for x in _listed(p)] == ids
    past = _anyone().get(url + "?page=9").text
    assert _listed(past) == [] and "Nothing more in here" in past and f'href="{url}?page=1"' in past
    for bad in ("0", "-1", "10000", "1e3", "2 OR 1=1", "<script>"):
        r = _anyone().get(url, params={"page": bad})
        assert r.status_code == 422, bad


def test_a_folder_that_fits_says_nothing_of_it(nas, monkeypatch):
    from nasby import shares
    owner, kim, _ = nas
    monkeypatch.setattr(shares, "LIST_MAX", 2)
    for n in ("a.txt", "b.txt"):
        _put(f"Kept/{n}")
    page = _anyone().get(_share(kim)).text
    assert " of 2" not in page and "?page=" not in page


def test_the_count_tells_of_no_hidden_file(nas, monkeypatch):
    from nasby import db, scanner, shares
    owner, kim, _ = nas
    monkeypatch.setattr(shares, "LIST_MAX", 2)
    shown = [_put(f"Kept/Deep <x>/f{n}.txt") for n in range(3)]
    _put("Kept/Deep <x>/private.jpg", sensitive=True)
    _put("Kept/Deep <x>/Drive/locked.txt")
    url = _share(kim)
    kid = next(a["id"] for a in owner.get("/api/accounts").json() if a["name"] == "Kim")
    assert owner.put(f"/api/accounts/{kid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    with db.connect() as c:
        scanner.note_locked_roads(c, {"Kept/Deep <x>/Drive"})
    page = _anyone().get(url, params={"p": "Deep <x>"}).text
    assert "1 to 2 of 3" in page and "of 4" not in page and "of 5" not in page
    assert 'href="' + url + '?p=Deep%20%3Cx%3E&amp;page=2"' in page and "<x>" not in page
    rest = _anyone().get(url, params={"p": "Deep <x>", "page": 2}).text
    assert [int(x) for x in _listed(page) + _listed(rest)] == shown
    assert "private" not in page + rest and "locked.txt" not in page + rest


# ---------------------------------------------------------------- a refused email
USER, SECRET = "api_token", "made-up Token+123"
ECHO = base64.b64encode(f"\0{USER}\0{SECRET}".encode()).decode()


@pytest.fixture()
def smtp(monkeypatch):
    """An email server that refuses with whatever `said` holds."""
    from nasby import config, mailer
    state = {"at": "send", "said": b"", "code": 550}
    for k, v in {"SMTP_HOST": "smtp.example.com", "SMTP_PORT": 587, "SMTP_USER": USER, "SMTP_PASSWORD": SECRET, "SMTP_FROM": "nas@example.com"}.items():
        monkeypatch.setattr(config, k, v)

    class Refusing:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context=None): pass
        def has_extn(self, name): return False

        def login(self, u, p):
            if state["at"] == "login":
                raise smtplib.SMTPAuthenticationError(state["code"], state["said"])

        def send_message(self, m):
            if state["at"] == "to":
                raise smtplib.SMTPRecipientsRefused({m["To"]: (state["code"], state["said"])})
            if state["at"] == "from":
                raise smtplib.SMTPSenderRefused(state["code"], state["said"], m["From"])
            raise smtplib.SMTPDataError(state["code"], state["said"])
    monkeypatch.setattr(mailer.smtplib, "SMTP", Refusing)
    return state


def _refusal():
    from nasby import mailer
    with pytest.raises(mailer.SendError) as e:
        mailer.send("someone@example.org", "Hi", "body")
    return str(e.value)


@pytest.mark.parametrize("at", ["login", "to", "from", "send"])
def test_the_servers_reason_is_said(smtp, at):
    smtp.update(at=at, said=b"5.7.1 Sender domain is not verified")
    said = _refusal()
    assert said.endswith("The server said: 550 5.7.1 Sender domain is not verified"), said
    assert said.startswith("The email server didn't accept" if at == "login" else "Couldn't send email through smtp.example.com:587 (")


def test_the_servers_words_hold_nothing_private_and_stay_on_one_line(smtp):
    smtp.update(said=(f"no <someone@example.org> nas%40example.com \"jo hn\"@example.com\r\nuser {USER.upper()} pass {SECRET}\n"
                      f"madeupToken AUTH PLAIN {ECHO} {base64.b64encode(SECRET.encode()).decode()} "
                      "key 0123456789abcdefghij0123456789abcdefghij\x00\x1b[31m end").encode())
    said = _refusal()
    words = said.split("The server said: ")[1]
    low = said.lower()
    for gone in ("@", "%40", "someone", USER, SECRET.lower(), ECHO.lower(), "0123456789", "jo hn", "example.org"):
        assert gone.lower() not in low, (gone, said)
    assert said.isprintable() and len(words) <= 160 and words.startswith("550 no ")
    smtp.update(said=b"why " * 200)
    assert len(_refusal().split("The server said: ")[1]) <= 160


def test_a_password_with_spaces_is_not_said_without_them(smtp, monkeypatch):
    from nasby import config
    monkeypatch.setattr(config, "SMTP_PASSWORD", "abcd efgh ijkl")
    monkeypatch.setattr(config, "SMTP_USER", "jane.doe@example.com")
    smtp.update(said=b"bad abcdefghijkl / abcd efgh ijkl for jane.doe")
    said = _refusal()
    assert "abcd" not in said and "jane" not in said, said


def test_a_stranger_asking_for_a_reset_hears_the_same_and_the_log_has_no_address(smtp, nas):
    from nasby import auth, db
    with db.connect() as c:
        db.set_state(c, "reset_email", json.dumps("me@example.org"))
    from nasby import reset
    with db.connect() as c:
        assert reset.recovery_email(c)
    smtp.update(said=b"5.1.1 <me@example.org> is unknown here", at="to")
    auth.reset_limits()
    r = _anyone().post("/api/reset/request")
    assert (r.status_code, r.json()) == (200, {"ok": True, "message": "If password reset by email is turned on, a code is on its way to the recovery address."})
    line = _rows("SELECT detail FROM activity WHERE detail LIKE 'Couldn''t send a password reset code%%'")[0]["detail"]
    assert "5.1.1" in line and "@" not in line
