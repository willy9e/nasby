"""Web Home in one round: it waited for up to three rounds of requests, asked for cards that were hidden, and fetched all of Analytics
for five bars. A bare % in an address left the squid for good, and offline mode kept every version of every file it had ever kept."""
import json
import os
import re
import shutil
import subprocess

import pytest

APP = os.path.join(os.path.dirname(__file__), "..", "app")
VSCODE = "/Applications/Visual Studio Code.app/Contents/MacOS/Code"


def _read(*path):
    with open(os.path.join(APP, *path), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


def _js(code):
    """What a piece of the page's JavaScript prints, run for real."""
    node, env = shutil.which("node"), {}
    if not node:
        if not os.path.exists(VSCODE):
            pytest.skip("no node, and no VS Code to run it with")
        node, env = VSCODE, {"ELECTRON_RUN_AS_NODE": "1"}
    r = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=60, env={**os.environ, **env})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_home_asks_everything_at_once_and_nothing_for_a_hidden_card():
    view = _part(_read("web", "src", "home.ts"), "export async function loadHome()", "\n}\n")
    asked = _part(view, "await Promise.all([", "]);\n")
    for url in ("/api/suggestions/groups", "/api/deadlines", "/api/search", "/api/drives", "/api/integrity", "/api/locked-pdfs", "/api/changes"):
        assert url in asked, url
    assert view.count("await ") == 1                                        # one round
    for card, what in (("review", "/api/suggestions/groups"), ("due", "/api/deadlines"), ("recent", "/api/search"),
                       ("storage", "sidebarData()"), ("storage", "/api/drives"), ("storage", "/api/integrity")):
        line = next(x for x in re.split(r",\s*\n", asked) if what in x)
        assert f'!hide.has("{card}")' in line, what
    # what "Needs you" counts besides Review is asked whatever is hidden
    for what in ("/api/locked-pdfs", "/api/changes"):
        assert "hide" not in next(x for x in re.split(r",\s*\n", asked) if what in x), what
    # with Review hidden, nothing came: the menu's count stays as it was
    assert 'if (!hide.has("review") && mine("review") && !lost.review) S.pending = g.total;' in view


def test_homes_bars_come_from_the_quick_counts():
    home = _read("web", "src", "home.ts")
    bars = _part(home, "export async function spaceByKind()", "\n}\n")
    page = _read("web", "src", "pages", "Home.svelte")
    assert "export async function loadHome()" in home and "spaceByKind()" in page           # Home's bars come from there: the address missing says something
    assert 'api<Stats>("/api/stats")' in bars and "/api/analytics" not in home + page


def test_a_bare_percent_in_an_address_is_taken_as_it_stands():
    router = _read("web", "src", "router.ts")
    code = router[router.index("export function parseHash()") - 600:router.index("export function go(")]
    helper = re.search(r"^const plain = .*$", code, re.M)
    fns = (helper[0] if helper else "") + "\n" + _part(code, "export function parseHash()", "\n}\n") + "\n}\n"
    fns = fns.replace("export ", "").replace("(s: string)", "(s)")
    got = _js('const pref = () => ""; const location = {};\n' + fns + """
      console.log(JSON.stringify(["#/browse/100%", "#/browse/a%20b/50%/%C3%A9", "#/browse/Scans%202?q=1"].map(h => { location.hash = h; return parseHash().rest; })));""")
    assert got == ["100%", "a b/50%/é", "Scans 2"]


# A cache as the browser keeps one, as far as sw.js goes by it
SW = r"""
const on = {}, self = { addEventListener: (k, f) => { on[k] = f; }, skipWaiting() {}, clients: { claim() {} } };
const location = { origin: "https://nas.test" }, abs = u => new URL(typeof u === "string" ? u : u.url, location.origin);
const kept = new Map();
const cache = {
  async match(req) { return kept.get(abs(req).href)?.clone(); },
  async put(req, res) { const body = await res.text(); kept.set(abs(req).href, new Response(body)); },
  async keys(req, o = {}) { return [...kept.keys()].filter(k => !req || (o.ignoreSearch ? new URL(k).pathname === abs(req).pathname : k === abs(req).href)).map(url => ({ url })); },
  async delete(req) { return kept.delete(abs(req).href); },
};
const caches = { open: async () => cache, match: async req => cache.match(req), keys: async () => [] };
let broken = false;
process.on("unhandledRejection", () => {});      // a browser only notes it
const fetch = async () => broken ? new Response(new ReadableStream({ start(c) { c.error(new Error("cut off")); } })) : new Response("new");
"""


def test_offline_mode_lets_the_earlier_versions_of_a_file_go():
    got = _js(SW + _read("nasby", "static", "sw.js") + r"""
const has = () => [...kept.keys()].map(k => k.slice(location.origin.length)).sort();
const ask = async path => { let r; on.fetch({ request: new Request(location.origin + path), respondWith: p => { r = p; } }); await r; await new Promise(d => setTimeout(d, 50)); return has(); };
const keep = (path, body) => kept.set(location.origin + path, new Response(body));
(async () => {
  const out = {};
  keep("/", '<script src="/static/app.js?v=2"></script><link href="/static/app.css?v=1">');
  keep("/static/app.js?v=1", "old"); keep("/static/app.css?v=1", "old"); keep("/static/fonts/a.woff2", "font"); keep("/static/brand/x.svg", "logo");
  keep("/addons/ai/web.js?v=1", "old");
  broken = true; out.cut = await ask("/static/app.js?v=2"); broken = false;                   // it didn't arrive whole
  out.script = await ask("/static/app.js?v=2");
  out.signedOut = await ask("/static/app.css?v=2");                                          // the kept page still names v=1
  out.addon = await ask("/addons/ai/web.js?v=2");
  out.font = await ask("/static/fonts/b.woff2");
  console.log(JSON.stringify(out));
})();
""")
    rest = ["/", "/static/brand/x.svg", "/static/fonts/a.woff2"]
    assert got["cut"] == sorted([*rest, "/addons/ai/web.js?v=1", "/static/app.css?v=1", "/static/app.js?v=1"])
    assert got["script"] == sorted([*rest, "/addons/ai/web.js?v=1", "/static/app.css?v=1", "/static/app.js?v=2"])
    assert got["signedOut"] == sorted([*rest, "/addons/ai/web.js?v=1", "/static/app.css?v=1", "/static/app.css?v=2", "/static/app.js?v=2"])
    assert got["addon"] == sorted([*rest, "/addons/ai/web.js?v=2", "/static/app.css?v=1", "/static/app.css?v=2", "/static/app.js?v=2"])
    assert "/static/fonts/b.woff2" in got["font"] and "/static/fonts/a.woff2" in got["font"]


def test_a_cache_that_nothing_reads_goes():
    """Signing out clears the ones in use only, so files kept offline in any other would stay for whoever comes next."""
    got = _js(SW + _read("nasby", "static", "sw.js") + r"""
let names = [SHELL, FILES, PAGES, "nasby-shell-v1", "earlier-offline", "earlier-pages-v1"], done;
caches.keys = async () => names;
caches.delete = async k => { names = names.filter(n => n !== k); return true; };
on.activate({ waitUntil: p => { done = p; } });
done.then(() => console.log(JSON.stringify(names)));
""")
    assert got == ["nasby-shell-v3", "nasby-offline", "nasby-pages-v1"]
