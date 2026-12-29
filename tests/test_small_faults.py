"""Five small faults: a business client couldn't be corrected or removed from its page, the AI page wiped what Test and Measure
speed had found, one unanswered request took a card off Status, a refused email could name somebody, and only the thirty most common
genres could be picked."""
import json
import os
import re

import pytest
from conftest import ROOT, client, reset_db
from test_tune_t3 import USER, smtp  # noqa: F401
from test_tune_t4 import _js, _part


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- a business client
@pytest.fixture()
def shop():
    reset_db()
    return client(addons=("business",))


def test_a_client_is_corrected_without_losing_the_notes(shop):
    """The page knows the name and the email. A change that sent just those emptied the notes, and an empty name was dropped unsaid."""
    was = shop.post("/api/business/clients", json={"name": "Acme", "email": "a@example.com", "notes": "net 30"}).json()
    r = shop.put(f"/api/business/clients/{was['id']}", json={"name": "Acme Ltd", "email": "b@example.com"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["email"], r.json()["notes"]) == ("Acme Ltd", "b@example.com", "net 30")
    r = shop.put(f"/api/business/clients/{was['id']}", json={"name": " ", "email": ""})
    assert (r.status_code, r.json()["detail"]) == (400, "A client needs a name")
    assert shop.get("/api/business").json()["clients"][0]["name"] == "Acme Ltd"
    assert shop.put("/api/business/clients/999999", json={"name": "Nobody"}).status_code == 404


def test_a_removed_clients_invoices_are_kept(shop):
    """What the page says before it removes one."""
    who = shop.post("/api/business/clients", json={"name": "Acme"}).json()
    shop.post("/api/business/invoices", json={"client_id": who["id"], "amount": 800, "number": "INV-1"})
    assert shop.delete(f"/api/business/clients/{who['id']}").status_code == 200
    b = shop.get("/api/business").json()
    assert b["clients"] == [] and b["owed"] == 800
    assert [(i["number"], i["client"], i["client_id"]) for i in b["unpaid"]] == [("INV-1", None, None)]


def test_the_page_offers_to_correct_and_remove_a_client():
    src = _read("addons", "business", "web", "business.ts")
    assert 'data-act="bizClientEdit"' in src and 'data-act="bizClientDel"' in src
    assert 'method: id ? "PUT" : "POST"' in _part(src, "bizClientSave:", "bizClientDel:")
    removing = _part(src, "bizClientDel:", "bizSet:")
    assert removing.index("confirm(") < removing.index('method: "DELETE"')           # asked before it goes
    assert "kept" in removing and "no longer say" in removing                         # and what becomes of the invoices


# ---------------------------------------------------------------- the AI page
def test_what_test_and_measure_speed_found_stays_while_the_ai_page_draws_itself():
    """While the AI is being set up the page draws itself every three seconds. The answer to Test was gone with the next one, and a
    measurement went on writing into a box that was no longer on the page."""
    src = _read("addons", "ai", "web", "ai.ts")
    results = re.search(r"^const RESULTS = .*$", src, re.M)
    assert results, "nothing is carried over"
    fn = _part(src, "function carried(", "\n}\n") + "\n}\n"
    fn = fn.replace("(what: string[])", "(what)").replace(" as const", "")
    got = _js(results[0] + "\n" + fn + r"""
      let page = {};
      const node = s => ({ text: "", replaceWith(other) { page[s] = other; } });
      const fresh = () => { page = {}; for (const s of RESULTS) page[s] = node(s); };     // the page drawn anew
      const $maybe = s => page[s] ?? null;
      fresh();
      page["#aiMsg"].text = "Connected"; const box = page["#aiSpeed"];
      const putBack = carried(RESULTS);
      fresh();
      putBack();
      box.text = "12 files a minute";           // the measurement goes on writing into the box it has
      const kept = [page["#aiMsg"].text, page["#aiSpeed"].text];
      const none = carried([]);                 // opened anew: nothing of before
      fresh();
      none();
      console.log(JSON.stringify({ results: RESULTS, kept, anew: page["#aiMsg"].text }));
    """)
    for want in ("#aiMsg", "#aiModels", "#aiSpeed", "#aiList", "#aipage [data-act=aiSpeed]"):
        assert want in got["results"]
    assert got["kept"] == ["Connected", "12 files a minute"] and got["anew"] == ""
    draw = _part(src, "async function draw(", "\n}\n")
    assert draw.index("carried(poll ? RESULTS : [])") < draw.index("view().innerHTML =") < draw.index("putBack();")


# ---------------------------------------------------------------- Status
CARDS = ("/api/intake", "/api/backups", "/api/drives", "/api/integrity", "/api/storage")


def test_a_card_whose_request_fails_stands_as_it_was():
    """Status asks again by itself. A request that failed, once, took its card off the page until the next round."""
    src = _read("app", "web", "src", "status.ts")
    assert "const known = " in src, "nothing is kept"
    code = src[src.index("const known = "):]
    code = code[:code.index("\n}\n", code.index("async function lastKnown")) + 3]
    code = re.sub(r"new Map<[^()]*>\(\)", "new Map()", code)
    code = code.replace("<T>(url: string): Promise<{ v: T | null; at?: number }>", "(url)").replace("api<T>(url)", "api(url)")
    code = code.replace("was.v as T", "was.v")
    got = _js("class Refused extends Error {}\nlet next; const api = async () => { if (next instanceof Error) throw next; return next; };\n"
              + code + r"""
      (async () => {
        const out = [], ask = async answer => { next = answer; const r = await lastKnown("/a"); out.push([r.v, typeof r.at]); };
        await ask(new Error("no answer"));      // never answered: there's nothing to show
        await ask({ n: 1 });
        await ask(new Error("no answer"));      // the card as it was, with when that was
        await ask({ n: 2 });
        await ask(new Refused("Not yours"));    // no longer for this account: gone, and it stays gone
        await ask(new Error("no answer"));
        console.log(JSON.stringify(out));
      })();""")
    assert got == [[None, "undefined"], [{"n": 1}, "undefined"], [{"n": 1}, "number"], [{"n": 2}, "undefined"], [None, "undefined"], [None, "undefined"]]
    view = _part(src, "export async function viewStatus()", "\n}\n")
    for url in CARDS:
        assert re.search(r"lastKnown<\w+>\(\"%s\"\)" % url, view), url
    assert "Refused" in _part(_read("app", "web", "src", "dom.ts"), "export async function api<T>", "\n}\n")


def test_an_old_card_says_from_when_it_is():
    src = _read("app", "web", "src", "status.ts")
    assert "const aged = " in src, "an old card looks new"
    fn = src[src.index("const aged = "):src.index("\n", src.index("const aged = "))]
    fn = fn.replace("(card: string, at?: number)", "(card, at)")
    got = _js("const fmtDateTime = d => 'then';\n" + fn + r"""
      console.log(JSON.stringify([aged('<div class="card"><b>Drives</b></div>', 5), aged('<div class="card">x</div>'), aged("", 5)]));""")
    assert got[0].startswith('<div class="card"><b>Drives</b><div ') and "as of then" in got[0] and got[0].endswith("</div></div>")
    assert got[1:] == ['<div class="card">x</div>', ""]


# ---------------------------------------------------------------- a refused email
def _refused(to="jane.doe@homeofthedoes.example"):
    from nasby import mailer
    with pytest.raises(mailer.SendError) as e:
        mailer.send(to, "Hi", "body")
    return str(e.value)


def test_a_refusal_names_nobody(smtp, monkeypatch):  # noqa: F811
    """An address was taken out of the server's words, a mailbox or a person named without one was not."""
    from nasby import config
    monkeypatch.setattr(config, "SMTP_FROM", "kit.marlow@example.com")
    smtp.update(at="to", said=b"5.1.1 Mailbox jane.doe is unavailable: no user Jane Doe (DOE_JANE) at homeofthedoes.example, ask Kit Marlow")
    said = _refused()
    words = said.split("The server said: ")[1]
    for gone in ("jane", "doe", "kit", "marlow", "homeofthedoes"):
        assert gone not in words.lower(), (gone, said)
    assert words.startswith("550 5.1.1 Mailbox ") and "is unavailable: no user" in words


def test_nor_any_of_several_it_was_for(smtp):  # noqa: F811
    """“Send to” can hold more than one address, each with a name written beside it, and a server may drop the dot."""
    smtp.update(at="to", said=b"5.1.1 Robin Ashby (rashby), B Marsh and bmarsh are all unknown")
    words = _refused("Robin Ashby <rashby@x.example>, b.marsh@y.example").split("The server said: ")[1]
    for gone in ("robin", "ashby", "marsh"):
        assert gone not in words.lower(), words
    assert words.startswith("550 5.1.1 ") and words.endswith("are all unknown"), words


def test_and_not_the_person_who_signs_in(smtp, monkeypatch):  # noqa: F811
    from nasby import config
    monkeypatch.setattr(config, "SMTP_USER", "marta.olsen85@example.com")
    smtp.update(at="login", said=b"5.7.8 Marta Olsen may not sign in")
    said = _refused()
    assert "Marta" not in said and "Olsen" not in said and "may not sign in" in said, said


def test_words_that_are_no_names_stay(smtp):  # noqa: F811
    """A user name without an @ is a login, not a person: Cloudflare's is “api_token”, and its errors are about an API token."""
    assert USER == "api_token"
    smtp.update(said=b"5.7.1 Invalid API token: daily sending limit exceeded")
    assert _refused().endswith("The server said: 550 5.7.1 Invalid API token: daily sending limit exceeded")


def test_and_what_went_wrong_can_still_be_read(smtp, monkeypatch):  # noqa: F811
    """A mailbox called mail@ is nobody's name, and that the sending domain isn't verified is the reason itself."""
    from nasby import config
    monkeypatch.setattr(config, "SMTP_FROM", "mail@family.example")
    smtp.update(said=b"5.7.1 Unable to send mail: the domain family.example is not verified")
    assert _refused().endswith("The server said: 550 5.7.1 Unable to send mail: the domain family.example is not verified")


def test_an_address_with_a_letter_like_o_is_not_named_in_the_log(smtp):  # noqa: F811
    """What a password reset couldn't send is written in the activity log, which Admins read; the recovery address is masked there."""
    said = _refused("änna.berg@example.org")
    assert "a letter like ö" in said and "änna.berg" not in said and "like ä•••@e•••.org" in said, said


# ---------------------------------------------------------------- genres
def test_every_genre_can_be_picked():
    """The list held the thirty most common ones. A film whose genre was rarer couldn't be found by it."""
    from nasby import db
    reset_db()
    cl = client(addons=())
    names = [f"Genre {n:02d}" for n in range(45)]
    with db.connect() as c:
        for n, genre in enumerate(names):
            i = c.execute("INSERT INTO items (path, name, ext, status, size) VALUES (%s, %s, '.mkv', 'done', 1) RETURNING id",
                          (f"Movies/{n}.mkv", f"{n}.mkv")).fetchone()["id"]
            c.execute("INSERT INTO library (item_id, kind, path, title, grp, genres) VALUES (%s, 'movie', %s, %s, %s, %s)",
                      (i, f"Movies/{n}.mkv", f"Film {n}", f"film {n}", [genre] if n else [genre, names[-1]]))
    got = cl.get("/api/library/movies/list").json()
    assert sorted(got["genres"]) == names and got["genres"][0] == names[-1]          # all of them, the most common first
    assert [x["title"] for x in cl.get(f"/api/library/movies/list?genre={names[40]}").json()["items"]] == ["Film 40"]
    assert json.dumps(got["genres"]) == json.dumps(cl.get("/api/library/movies/list").json()["genres"])
