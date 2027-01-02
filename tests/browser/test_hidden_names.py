"""Names leak too. The trial NAS has a locked folder, a folder in somebody's private one, and a sensitive photo that all but the owner
hide, each with a name that's nowhere else (HIDDEN in ios/dev/test_server.py). Whoever may not know of one goes through every page
there is for them, and the name is neither on the page, nor in what the browser keeps, nor in anything that the NAS sent."""
import pytest

from .conftest import HIDDEN, PEOPLE
from .test_pages import _parts

# An account's own, or whoever runs Nasby
MAY = {"admin": HIDDEN["private"]}
# Where one is today all the same: {(who, name): the only pages that have it}. It isn't the web page's to repair, as the NAS sends it: the list
# of what went on, in Settings → Security, says "Marked <the photo> as sensitive" to an Admin who hides such photos.
# One that's repaired is taken off here: the test says so
KNOWN = {("admin", "ochrewhale"): {"settings/security"}}
# Besides the pages themselves: the folders that the three are in, and a search that all of them answer to
MORE = ["browse/Documents", "browse/Documents/Home", "browse/Photos/2026", "browse/Users", "browse/Users/alex", "search?q=keepsake", "photos?q=keepsake"]

KEPT = """async () => {
  const out = [document.title, location.href, document.documentElement.outerHTML, document.body.innerText, ...[...document.querySelectorAll("input, textarea")].map(x => x.value),
    JSON.stringify({ ...localStorage }), JSON.stringify({ ...sessionStorage }), JSON.stringify(history.state)];
  let kept = 0;
  for (const name of window.caches ? await caches.keys() : []) { const c = await caches.open(name);
    for (const r of await c.keys()) { kept++; out.push(name + " " + r.url, await (await c.match(r)).text()); } }
  return { text: out.join("\\n"), kept: window.caches ? kept : null, databases: indexedDB.databases ? (await indexedDB.databases()).map(d => d.name) : [] };
}"""


def _walk(tab):
    """{a name that's hidden: the pages where it turned up}, how many answers were looked through, and how many the browser keeps (None: it
    has no place for them at an address without https)"""
    words = [w for ws in HIDDEN.values() for w in ws]
    found, looked = {w: set() for w in words}, 0
    routes = tab.routes()
    if "settings" in routes:
        routes += _parts(tab)
    for route in routes + MORE:
        tab.peek(route)
        here = tab.page.evaluate(KEPT)
        assert here["databases"] == [], "the browser keeps a database now: look into it here"
        sent = [here["text"].encode()]
        for r in tab.answers:
            sent.append(f"{r.url} {r.headers}".encode())
            if r.request.resource_type not in ("image", "media", "font") and not 300 <= r.status < 400:
                sent.append(r.body())
                looked += 1
        tab.answers.clear()
        for w in words:
            if any(w.encode() in s.lower() for s in sent):
                found[w].add(route)
    tab.wrong.clear()               # an address that isn't for this account says no, as it should
    return found, looked, here["kept"]


@pytest.mark.parametrize("who", PEOPLE)
def test_a_hidden_name_is_nowhere(sign_in, who, engine):
    tab = sign_in(who, workers="allow")         # with the service worker, which keeps some answers in the browser
    found, looked, kept = _walk(tab)
    assert looked >= 60 and (kept is None and engine in ("firefox", "webkit") or kept >= 1), "hardly anything was looked at"
    if who == "owner":
        # the owner comes across all of them, so these walks go where the names are. But for what's inside the locked folder: that
        # isn't named to the owner either, until the password opened it
        assert found.pop("quartzfern") == set()
        assert {w: bool(at) for w, at in found.items()} == dict.fromkeys(found, True)
        return
    for w in MAY.get(who, []):
        assert found.pop(w), f"{who} may see {w}, and didn't"
    assert {w: at for w, at in found.items() if at} == {w: at for (whose, w), at in KNOWN.items() if whose == who}
