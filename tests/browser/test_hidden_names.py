"""Names leak too. The trial NAS has a locked folder, a folder in somebody's private one, and a sensitive photo that all but the owner
hide, each with a name that's nowhere else (HIDDEN in ios/dev/test_server.py). Whoever may not know of one goes through every page
there is for them, and the name is neither on the page, nor in what the browser keeps, nor in anything that the NAS sent."""
import pytest

from .conftest import HIDDEN, PEOPLE
from .test_pages import _parts

# An account's own, or whoever runs Nasby
MAY = {"admin": HIDDEN["private"]}
# Where one is today all the same: {(who, name): the only pages that have it}. One that's repaired is taken off here: the test says so
KNOWN = {}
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


def _walk(tab, engine):
    """{a name that's hidden: the pages where it turned up}, what was looked at, and how many answers the browser keeps (None: it has no
    place for them at an address without https). What was looked at: the pages walked, those of them where an answer of the API was read,
    how many answers were read, and the addresses of those that couldn't be"""
    from playwright.sync_api import Error
    words = [w for ws in HIDDEN.values() for w in ws]
    found, looked, heard, unread = {w: set() for w in words}, 0, set(), []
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
                try:
                    sent.append(r.body())
                except Error as e:
                    # Firefox now and then can't hand over an answer's body again. Only there, and only for these two reasons
                    if engine != "firefox" or not any(x in str(e) for x in ("NS_ERROR_INVALID_CONTENT_ENCODING", "navigated away from")):
                        raise
                    at = r.url.removeprefix(tab.base)
                    if r.request.method == "GET":       # so that the names are still looked for in what the NAS says at that address
                        sent.append(tab.page.request.get(r.url).body())
                        # The service worker hands this one on (sw.js keeps it for offline), and Firefox can't give such a gzipped
                        # answer's body again. It's asked for at every first visit of a page with a tip, so it isn't counted as
                        # unread: its words were just looked through, and KEPT reads the copy that the service worker keeps
                        if at == "/api/prefs":
                            continue
                    unread.append(at)
                else:
                    looked += 1
                    if r.url.startswith(tab.base + "/api/"):
                        heard.add(route)
        tab.answers.clear()
        for w in words:
            if any(w.encode() in s.lower() for s in sent):
                found[w].add(route)
    tab.wrong.clear()               # an address that isn't for this account says no, as it should
    return found, (len(routes + MORE), len(heard), looked, unread), here["kept"]


@pytest.mark.parametrize("who", PEOPLE)
def test_a_hidden_name_is_nowhere(sign_in, who, engine):
    tab = sign_in(who, workers="allow")         # with the service worker, which keeps some answers in the browser
    found, (walked, heard, looked, unread), kept = _walk(tab, engine)
    # How many answers come differs between browsers (a headless one asks for no favicon, say), so what counts is on how many of the pages
    # an answer of the API was read. A walk that sees no further than the first page it loaded has one. 19: the fewest that anybody has
    assert walked >= 19 and heard * 2 >= walked, f"hardly anything was looked at: {heard} of {walked} pages"
    assert len(unread) * 10 <= looked, f"too much couldn't be read, beside {looked} that could: {unread}"
    assert kept is None and engine in ("firefox", "webkit") or kept >= 1, "the browser keeps nothing"
    if who == "owner":
        # the owner comes across all of them, so these walks go where the names are. But for what's inside the locked folder: that
        # isn't named to the owner either, until the password opened it
        assert found.pop("quartzfern") == set()
        assert {w: bool(at) for w, at in found.items()} == dict.fromkeys(found, True)
        return
    for w in MAY.get(who, []):
        assert found.pop(w), f"{who} may see {w}, and didn't"
    assert {w: at for w, at in found.items() if at} == {w: at for (whose, w), at in KNOWN.items() if whose == who}
