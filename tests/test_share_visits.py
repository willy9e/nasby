"""Who used a shared link: what's counted, what's kept of a visitor, who may read it, and what leaves the network."""
import ipaddress
import time

import pytest
from fastapi.testclient import TestClient
from test_accounts_admin import nas  # noqa: F401  (the fixture: an owner, the Admin Boss and Kim)

SAFARI = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
FAR = "93.184.216.34"


def _n(a):
    return int(ipaddress.ip_address(a))


def visitor(nas, address=FAR, agent=SAFARI, **headers):
    return TestClient(nas.api.app, client=(address, 50000), headers={"user-agent": agent, **headers}, follow_redirects=False)


def link(who, **what):
    made = who.post("/api/shares", json=what).json()
    return made["id"], made["url"].split("/s/")[1]


def row(who, sid):
    return next(x for x in who.get("/api/shares").json() if x["id"] == sid)


# ---------------------------------------------------------------- the list of countries
def test_the_list_says_the_country_and_never_one_for_your_own_network():
    from nasby import countries
    lists = countries.read(countries.pack(
        [(_n("8.8.8.0"), _n("8.8.8.255"), "US"), (_n("8.8.9.0"), _n("8.8.9.255"), "us"), (_n("5.1.0.0"), _n("5.1.255.255"), "DE"), (_n("5.1.1.0"), _n("5.1.1.9"), "FR")],
        [(_n("2001:4860::"), _n("2001:4860:ffff:ffff:ffff:ffff:ffff:ffff"), "US")]))
    said = {a: countries.find(a, lists) for a in ("8.8.8.8", "8.8.9.1", "8.8.10.1", "5.1.1.1", "5.0.255.255", "2001:4860:4860::8888", "2001:4861::1", "::ffff:8.8.8.8",
                                                  "192.168.1.4", "100.64.1.1", "10.0.0.1", "::1", "fd00::1", "testclient", "", None)}
    assert said == {"8.8.8.8": "US", "8.8.9.1": "US", "8.8.10.1": "", "5.1.1.1": "DE", "5.0.255.255": "", "2001:4860:4860::8888": "US", "2001:4861::1": "",
                    "::ffff:8.8.8.8": "US", "192.168.1.4": "-", "100.64.1.1": "-", "10.0.0.1": "-", "::1": "-", "fd00::1": "-", "testclient": "", "": "", None: ""}
    with pytest.raises(ValueError):
        countries.read(b"junk" + bytes(20))
    assert countries.find("8.8.8.8", countries.read(countries.pack([], []))) == ""       # no list: no country, and no error


def test_what_is_kept_of_a_visitor():
    from nasby import visits
    assert visits.short("93.184.216.34") == "93.184.216.0" and visits.short("2001:4860:4860::8888") == "2001:4860:4860::" and visits.short("x") == ""
    assert visits.visitor("a" * 40, FAR, SAFARI) != visits.visitor("b" * 40, FAR, SAFARI)          # not the same on another link
    assert FAR not in visits.visitor("a" * 40, FAR, SAFARI)
    assert [visits.device(a) for a in (SAFARI, CHROME, "curl/8.1", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)")] == ["iPhone", "Windows", "Something else", "Mac"]
    came = {r: visits.came(r, "nas.example.com") for r in (
        "https://mail.google.com/mail/u/0/", "android-app://com.google.android.gm/", "https://web.whatsapp.com/", "https://www.google.de/search?q=secret+words",
        "https://www.example.org/a/private/page?token=1", "https://nas.example.com/s/abc", "javascript:alert(1)", "", "https://exa<b>mple.org/",
        "https://about.me/x", "https://designalley.com/", "https://spiderweb.de/", "https://t.me/s/x", "https://web.de/mail", "https://googleplex.example/")}
    assert list(came.values()) == ["A link in a mail", "A link in a mail", "A chat app", "A search", "example.org", "", "", "", "",
                                   "about.me", "designalley.com", "spiderweb.de", "A chat app", "A link in a mail", "googleplex.example"]
    for agent in ("WhatsApp/2.23.20 A", "TelegramBot (like TwitterBot)", "facebookexternalhit/1.1 Facebot Twitterbot/1.0", "Slackbot-LinkExpanding 1.0", "Mozilla/5.0 (compatible; Discordbot/2.0)", ""):
        assert not agent.strip() or visits.PREVIEW.search(agent), agent
    cubot = "Mozilla/5.0 (Linux; Android 12; CUBOT NOTE 20 Build/SP1A) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36"       # a phone, and no bot
    assert not any(visits.PREVIEW.search(a) for a in (SAFARI, CHROME, "curl/8.1", cubot))


# ---------------------------------------------------------------- what's counted
def test_opens_downloads_and_visitors_are_counted_apart(nas, monkeypatch):
    from nasby import countries, db
    monkeypatch.setattr(countries, "find", lambda a, lists=None: "DE" if a == FAR else "-")
    a, b = nas.file("Shared/Trip/beach.txt"), nas.file("Shared/Trip/group.txt")
    sid, t = link(nas.api, path="Shared/Trip")
    assert (row(nas.api, sid)["views"], row(nas.api, sid)["downloads"], row(nas.api, sid)["visitors"]) == (0, 0, 0)
    ann = visitor(nas, referer="https://mail.google.com/mail/u/0/#inbox/abc")
    for url in (f"/s/{t}", f"/s/{t}?i={a}", f"/s/{t}", f"/s/{t}/t/{a}"):                 # looking around in it is one visit
        assert ann.get(url).status_code == 200
    assert ann.get(f"/s/{t}/f/{a}").status_code == 200                                   # shown on the page: no download
    assert ann.get(f"/s/{t}/f/{a}?download=1").status_code == 200
    assert ann.get(f"/s/{t}/f/{a}?download=1", headers={"range": "bytes=0-"}).status_code in (200, 206)
    ann.get(f"/s/{t}/f/{a}?download=1", headers={"range": "bytes=1-"})                   # the rest of one that's under way
    ann.get(f"/s/{t}/f/{a}?download=1", headers={"range": "bytes=0-1"})                  # a phone looking what's coming
    assert ann.get(f"/s/{t}?i=999999").status_code == 404 and ann.get(f"/s/{t}?p=../..").status_code == 404      # nothing was shown: no visit
    assert visitor(nas, "192.168.1.20", CHROME).get(f"/s/{t}").status_code == 200       # somebody at home
    assert visitor(nas, FAR, "WhatsApp/2.23.20 A").get(f"/s/{t}").status_code == 200    # the chat's little picture of the link
    assert visitor(nas, FAR, "").get(f"/s/{t}/f/{b}?download=1").status_code == 200     # and whatever says nothing of itself
    r = row(nas.api, sid)
    assert (r["views"], r["downloads"], r["visitors"], r["opens30"], r["downloads30"]) == (2, 2, 2, 2, 2)
    for _ in range(40):                                                                  # (what was sent is written down behind the reply)
        s = nas.api.get(f"/api/shares/{sid}/stats").json()
        if s["sent"] >= 5:
            break
        time.sleep(0.05)
    assert len(s["days"]) == 14 and s["days"][-1]["opens"] == 2 and s["days"][-1]["downloads"] == 2 and sum(d["opens"] for d in s["days"][:-1]) == 0
    assert s["sent"] == 5 and s["previews"] == 1 and s["kept_days"] == 90                # the bytes that went: a file is one, and one piece began past its end
    assert sorted((w["code"], w["n"]) for w in s["where"]) == [("-", 1), ("DE", 1)]
    assert sorted((w["name"], w["n"]) for w in s["came"]) == [("A link in a mail", 1), ("Not said", 1)]
    assert sorted((w["name"], w["n"]) for w in s["device"]) == [("Windows", 1), ("iPhone", 1)]
    assert s["files"] == [{"name": "beach.txt", "n": 2}] and s["last"]["code"] in ("DE", "-") and s["last"]["name"] == ""
    with db.connect() as c:
        kept = c.execute("SELECT kind, addr, visitor, came FROM share_visits WHERE share_id = %s", (sid,)).fetchall()
        assert sorted(k["kind"] for k in kept) == ["download", "download", "open", "open"]       # a preview is counted, and nothing kept of it
        assert {k["addr"] for k in kept} == {"93.184.216.0", "192.168.1.0"} and not any(FAR in str(k) or "inbox" in str(k) for k in kept)
        # half an hour on, the same visitor is a visit again, and not another visitor
        c.execute("UPDATE share_visits SET at = at - interval '31 minutes' WHERE share_id = %s", (sid,))
    assert ann.get(f"/s/{t}").status_code == 200
    assert (row(nas.api, sid)["views"], row(nas.api, sid)["visitors"]) == (3, 2)


def test_behind_a_proxy_nasby_wasnt_told_of_a_visitor_is_nowhere_and_not_at_home(nas):
    from nasby import db
    nas.file("Shared/Trip/beach.txt")
    sid, t = link(nas.api, path="Shared/Trip")
    assert visitor(nas, "172.18.0.5", SAFARI, **{"x-forwarded-for": FAR}).get(f"/s/{t}").status_code == 200       # the proxy's address, in Docker
    assert visitor(nas, "192.168.1.20", CHROME).get(f"/s/{t}").status_code == 200
    with db.connect() as c:
        assert [r["country"] for r in c.execute("SELECT country FROM share_visits WHERE share_id = %s ORDER BY id", (sid,))] == ["", "-"]


def test_a_flood_of_visits_is_counted_and_not_each_kept(nas, monkeypatch):
    from nasby import db, visits
    monkeypatch.setattr(visits, "DAY_MOST", 3)
    nas.file("Shared/Trip/beach.txt")
    sid, t = link(nas.api, path="Shared/Trip")
    for n in range(6):
        assert visitor(nas, f"93.184.216.{n + 1}").get(f"/s/{t}").status_code == 200
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM share_visits WHERE share_id = %s", (sid,)).fetchone()["n"] == 3
    assert row(nas.api, sid)["views"] == 6 and nas.api.get(f"/api/shares/{sid}/stats").json()["days"][-1]["opens"] == 6


def test_a_link_for_viewing_counts_no_download_and_one_that_ended_counts_nothing(nas):
    a = nas.file("Shared/plan.txt")
    sid, t = link(nas.api, item_id=a, download=False)
    ann = visitor(nas)
    assert ann.get(f"/s/{t}").status_code == 200 and ann.get(f"/s/{t}/f/{a}?download=1").status_code == 403
    assert (row(nas.api, sid)["views"], row(nas.api, sid)["downloads"]) == (1, 0)
    assert nas.api.get(f"/api/shares/{sid}/stats").json()["files"] == []                 # one file: nothing to tell apart
    nas.api.post(f"/api/shares/{sid}/end")
    assert visitor(nas, "93.184.216.35").get(f"/s/{t}").status_code == 404
    assert (row(nas.api, sid)["views"], row(nas.api, sid)["visitors"]) == (1, 1)
    assert nas.api.get(f"/api/shares/{sid}/stats").status_code == 200                    # its numbers can still be read


def test_a_link_from_before_doesnt_say_it_was_never_downloaded(nas):
    from nasby import db
    a = nas.file("Shared/old.txt")
    with db.connect() as c:
        sid = c.execute("INSERT INTO shares (token, path, is_dir, created_by, views) VALUES (%s, 'Shared/old.txt', false, '', 7) RETURNING id", ("o" * 43,)).fetchone()["id"]
        db.init()                                                                        # the database is set up at every start: twice is as good as once
    r = row(nas.api, sid)
    assert r["downloads"] is None and r["views"] == 7 and r["visitors"] == 0
    assert visitor(nas).get(f"/s/{'o' * 43}/f/{a}?download=1").status_code == 200
    assert row(nas.api, sid)["downloads"] == 1


def test_a_visit_that_cant_be_written_down_opens_the_link_all_the_same(nas, monkeypatch):
    from nasby import visits
    nas.file("Shared/Trip/beach.txt")
    sid, t = link(nas.api, path="Shared/Trip")
    monkeypatch.setattr(visits, "device", lambda agent: 1 / 0)
    r = visitor(nas).get(f"/s/{t}")
    assert r.status_code == 200 and "beach.txt" in r.text and row(nas.api, sid)["views"] == 0


# ---------------------------------------------------------------- who may read it
def test_a_links_numbers_are_for_whoever_the_list_shows_the_link_to(nas):
    from nasby import db
    a = nas.file("Shared/Trip/beach.txt")
    nas.account("Lee")
    kim, lee = nas.signin("Kim"), nas.signin("Lee")
    sid, t = link(kim, path="Shared/Trip")
    assert visitor(nas).get(f"/s/{t}/f/{a}?download=1").status_code == 200
    for who, code in ((kim, 200), (nas.admin, 200), (nas.api, 200), (lee, 404), (TestClient(nas.api.app), 401)):
        assert who.get(f"/api/shares/{sid}/stats").status_code == code
    assert lee.get("/api/shares/999999/stats").status_code == 404 and kim.get("/api/shares/999999/stats").text == lee.get(f"/api/shares/{sid}/stats").text
    assert visitor(nas).get(f"/api/shares/{sid}/stats").status_code == 401               # and for nobody who only has the link
    door = TestClient(nas.api.app, base_url="http://share.example.com:8090", cookies=dict(kim.cookies))
    assert door.get(f"/api/shares/{sid}/stats").status_code == 404                       # nor at the address that's for links alone
    # A file that went where its maker may not look is counted, and not named to them
    with db.connect() as c:
        c.execute("UPDATE items SET path = 'Users/Boss/payslip.txt', name = 'payslip.txt' WHERE id = %s", (a,))
    said = kim.get(f"/api/shares/{sid}/stats")
    assert said.json()["files"] == [{"name": "", "n": 1, "rest": True}] and "payslip" not in said.text


def test_a_locked_folders_link_has_no_numbers_for_an_admin(nas):
    from nasby import db
    nas.file("Zvault/deed.txt")
    with db.connect() as c:
        sid = c.execute("INSERT INTO shares (token, path, is_dir, created_by) VALUES ('tok', 'Zvault', true, '') RETURNING id").fetchone()["id"]
        c.execute("INSERT INTO share_visits (share_id, kind, country) VALUES (%s, 'open', 'DE')", (sid,))
    assert nas.admin.get(f"/api/shares/{sid}/stats").status_code == 200
    assert nas.api.post("/api/locked", json={"path": "Zvault"}).status_code == 200
    gone = nas.admin.get(f"/api/shares/{sid}/stats")
    assert gone.status_code == 404 and gone.text == nas.admin.get("/api/shares/999999/stats").text
    assert nas.api.get(f"/api/shares/{sid}/stats").status_code == 200                    # the owner knows the folder


# ---------------------------------------------------------------- what's forgotten, and what leaves the network
def test_old_visits_are_forgotten_and_the_totals_stay(nas):
    from nasby import db, visits
    nas.file("Shared/Trip/beach.txt")
    sid, t = link(nas.api, path="Shared/Trip")
    assert visitor(nas).get(f"/s/{t}").status_code == 200
    assert nas.admin.put("/api/settings", json={"share_visit_days": 30}).json()["values"]["share_visit_days"] == 30
    with db.connect() as c:
        assert visits.forget(c) == 0
        c.execute("UPDATE share_visits SET at = now() - interval '31 days'")
        assert visits.forget(c) == 1 and c.execute("SELECT count(*) AS n FROM share_visits").fetchone()["n"] == 0
    s = nas.api.get(f"/api/shares/{sid}/stats").json()
    assert (s["where"], s["came"], s["device"], s["kept_days"]) == ([], [], [], 30) and s["days"][-1]["opens"] == 1
    assert s["last"]["code"] == "" and row(nas.api, sid)["views"] == 1 and row(nas.api, sid)["visitors"] == 1
    for bad, kept in ((0, 1), (99999, 3650), ("", 90)):
        assert nas.api.put("/api/settings", json={"share_visit_days": bad}).json()["values"]["share_visit_days"] == kept


def test_no_address_leaves_the_network_unless_the_lookup_is_turned_on(nas, monkeypatch):
    from nasby import countries, db, visits
    asked = []
    monkeypatch.setattr(visits, "lookup", lambda address: asked.append(address) or ("AT", "Vienna"))
    monkeypatch.setattr(countries, "find", lambda a, lists=None: "DE" if a.startswith("93.") else "-")
    monkeypatch.setattr(visits, "_known", type(visits._known)())
    nas.file("Shared/Trip/beach.txt")
    sid, t = link(nas.api, path="Shared/Trip")

    def settle():
        for _ in range(100):
            if visits._asked.empty() and all(r["place"] for r in rows("93.184.216.%")):
                return
            time.sleep(0.05)

    def rows(like):
        with db.connect() as c:
            return c.execute("SELECT country, place FROM share_visits WHERE share_id = %s AND addr LIKE %s AND kind = 'open' ORDER BY id", (sid, like)).fetchall()
    assert nas.api.get("/api/settings").json()["values"]["share_place"] == "list"       # as it comes
    assert visitor(nas).get(f"/s/{t}").status_code == 200
    time.sleep(0.3)
    assert asked == [] and rows("93.%") == [{"country": "DE", "place": ""}]
    assert nas.api.put("/api/settings", json={"share_place": "anything else"}).json()["values"]["share_place"] == "list"
    assert nas.api.put("/api/settings", json={"share_place": "online"}).json()["values"]["share_place"] == "online"
    assert visitor(nas, "93.184.216.77", CHROME).get(f"/s/{t}").status_code == 200
    assert visitor(nas, "192.168.1.20", CHROME).get(f"/s/{t}").status_code == 200       # never an address of the home network
    assert visitor(nas, "93.184.216.78", "WhatsApp/2.23.20 A").get(f"/s/{t}").status_code == 200      # nor a preview's
    settle()
    assert asked == ["93.184.216.77"] and rows("93.%")[-1] == {"country": "AT", "place": "Vienna"} and rows("192.%") == [{"country": "-", "place": ""}]
    where = nas.api.get(f"/api/shares/{sid}/stats").json()["where"]
    assert {"name": "Vienna", "code": "AT", "n": 1} in where
    assert nas.api.put("/api/settings", json={"share_place": "list"}).json()["values"]["share_place"] == "list"
    assert visitor(nas, "93.184.216.79", CHROME).get(f"/s/{t}").status_code == 200
    time.sleep(0.3)
    assert asked == ["93.184.216.77"]


def test_the_lookup_sends_the_address_alone_and_believes_little(monkeypatch):
    from nasby import visits
    sent = []

    class Reply:
        status_code = 200

        def __init__(self, said):
            self.said = said

        def json(self):
            if isinstance(self.said, Exception):
                raise self.said
            return self.said

    def get(url, **more):
        sent.append((url, more))
        return Reply(answers.pop(0))
    answers = [{"success": True, "city": "Mün<script>chen\n", "country_code": "de"}, {"success": False, "message": "limit"}, {"success": True, "city": 5, "country_code": "Germany"},
               ["no"], ValueError("not JSON"), {"success": "true", "city": "X", "country_code": "DE"}]
    monkeypatch.setattr(visits.requests, "get", get)
    assert [visits.lookup(FAR) for _ in range(6)] == [("DE", "Mün script chen"), None, None, None, None, None]
    url, more = sent[0]
    assert url == "https://ipwho.is/" + FAR and more["timeout"] <= 5 and more["allow_redirects"] is False
    assert set(more) == {"params", "timeout", "allow_redirects"} and more["params"] == {"fields": "success,city,country_code"}     # no headers of Nasby's, nothing of the link

    def away(url, **more):
        raise visits.requests.ConnectionError("no internet")
    monkeypatch.setattr(visits.requests, "get", away)
    assert visits.lookup(FAR) is None
