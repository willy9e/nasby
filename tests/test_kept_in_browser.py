"""What a browser keeps is shown only to the account it belongs to: the Ask conversation that each tab keeps for itself,
and what all its tabs share. The page's own TypeScript is run here, one "tab" at a time."""
import json
import os
import subprocess

import pytest
from conftest import ROOT
from test_accounts_owner import make, owner, signin  # noqa: F401  (owner: a fixture)
from test_assistants_extension import _runner

WEB = os.path.join(ROOT, "app", "web", "src")

# What a scenario below runs in: tabs of one browser, with the modules under test as they are and stand-ins for the rest
PAGE = r"""
import { readFileSync } from "node:fs";
import * as module from "node:module";
if (!module.stripTypeScriptTypes) { console.log('"old"'); process.exit(); }
class Store {
  constructor() { this.m = new Map(); }
  get length() { return this.m.size; }
  key(i) { return [...this.m.keys()][i] ?? null; }
  getItem(k) { return this.m.get(k) ?? null; }
  setItem(k, v) { this.m.set(k, String(v)); }
  removeItem(k) { this.m.delete(k); }
}
const soon = () => new Promise(r => setTimeout(r, 20));
function tab(browser, path = "/") {
  const heard = o => Object.assign(o, { heard: {}, addEventListener(what, f) { (this.heard[what] ??= []).push(f); },
    tell(what, e) { for (const f of this.heard[what] ?? []) f(e); } });
  const t = { reloads: 0, emptied: 0, address: null, sent: [], sessionStorage: new Store() };
  t.history = { replaceState(_, __, url) { t.address = url; t.location.hash = ""; } };
  t.location = { pathname: path, hash: "", href: "", reload() { t.reloads++; }, replace() {} };
  t.window = heard({ fetch: async url => { t.sent.push(url); return { ok: true, status: 200, json: async () => ({}) }; } });
  t.document = heard({ hidden: true, body: { replaceChildren() { t.emptied++; } } });
  t.globals = { window: t.window, document: t.document, location: t.location, history: t.history, sessionStorage: t.sessionStorage,
    localStorage: browser, navigator: {}, caches: { delete: async () => true }, fetch: (...a) => t.window.fetch(...a) };
  return t;
}
function load(name, globals, need) {
  const out = [];
  const src = module.stripTypeScriptTypes(readFileSync(`${process.env.WEB_SRC}/${name}.ts`, "utf8"))
    .replace(/^import\s*\{([^}]*)\}\s*from\s*"\.\/([\w-]+)";/gm, (_, what, from) => `const {${what.replace(/\bas\b/g, ":")}} = __need("${from}");`)
    .replace(/^export ((?:async )?function|const|let) (\w+)/gm, (_, kind, n) => { out.push(n); return `${kind} ${n}`; });
  return new Function("__need", ...Object.keys(globals), `${src}\nreturn {${out.map(n => `get ${n}() { return ${n}; }`)}};`)(need, ...Object.values(globals));
}
const modules = (t, stand) => { const had = {}; const need = n => had[n] ??= stand[n] ?? load(n, t.globals, need); return need; };
/** The app as a tab loads it, signed in as `me` (undefined: the NAS didn't say who is) */
async function page(t, me, keep = true) {
  const S = { cfg: { me }, chat: [] };
  const need = modules(t, { state: { S, view: () => ({}) }, prefs: { pref: k => k === "ask.keep" ? keep : "" }, addons: {}, browse: {},
    dom: { $: () => null, toast() {} }, items: {}, photos: {}, router: {} });
  const ask = need("ask");
  ask.restoreChat?.();           // main.ts, once it knows who is signed in
  const out = need("signed-out");
  return { S, ask, out };
}
"""


def _in_browser(tmp_path, scenario):
    node, env = _runner()
    (tmp_path / "page.mjs").write_text(PAGE + scenario)
    r = subprocess.run([*node, "--no-warnings", str(tmp_path / "page.mjs")], capture_output=True, text=True, timeout=60,
                       env={**os.environ, **env, "WEB_SRC": WEB})
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.splitlines()[-1])
    if got == "old":
        pytest.skip("this node can't read TypeScript")
    return got


def _src(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


def test_a_kept_conversation_is_shown_to_nobody_but_whose_it_is(tmp_path):
    """A tab keeps its own copy of the Ask conversation, which signing out in another tab can't reach. Whoever signed in
    next saw it on that tab: the questions, the answers and the names of files they may not see."""
    got = _in_browser(tmp_path, r"""
const talk = () => [{ role: "user", content: "When does the house insurance renew?", folder: "House" },
  { role: "assistant", content: "In May.", sources: [{ n: 1, id: 3, title: "House insurance policy.pdf" }], photos: [{ id: 3, name: "roof.jpg" }] }];
const first = tab(new Store()), p = await page(first, { id: 0 });
p.S.chat = talk(); p.ask.markInChat(3, true);                       // the page keeps it
const kept = first.sessionStorage.getItem("nasby.chat");
/** The same tab loading again, for whoever is signed in by then */
async function again(me, keep = true, stored = kept) {
  const t = tab(new Store()); t.sessionStorage.setItem("nasby.chat", stored);
  const q = await page(t, me, keep);
  return { shown: q.S.chat.length, folder: q.S.askFolder ?? null, left: t.sessionStorage.getItem("nasby.chat"), q, t };
}
const brief = ({ shown, folder, left }) => ({ shown, folder, left: left !== null });
const unknown = await again(undefined);
unknown.q.S.chat = talk(); unknown.q.ask.markInChat(3, true);
// The settings are read again in a tab that's still open, after somebody else has signed in
const late = tab(new Store()), l = await page(late, { id: 0 });
l.S.chat = talk(); l.S.cfg = { me: { id: 7 } }; l.ask.markInChat(3, true);
console.log(JSON.stringify({
  same: brief(await again({ id: 0 })),
  other: brief(await again({ id: 7 })),
  "from before": brief(await again({ id: 0 }, true, JSON.stringify(talk()))),
  off: brief(await again({ id: 0 }, false)),
  unknown: brief(unknown),
  "unknown leaves it": unknown.t.sessionStorage.getItem("nasby.chat") === kept,
  late: brief(await again({ id: 7 }, true, late.sessionStorage.getItem("nasby.chat"))),
}));
""")
    none = {"shown": 0, "folder": None, "left": False}
    assert got["same"] == {"shown": 2, "folder": "House", "left": True}
    assert got["other"] == none, "another account was shown it"
    assert got["from before"] == none, "one from before it was noted whose it is was shown"
    assert got["off"] == none, "kept though the account says to start fresh"
    # not known who is signed in: nothing is shown, and nothing is thrown away or written over
    assert got["unknown"] == {"shown": 0, "folder": None, "left": True} and got["unknown leaves it"]
    assert got["late"] == none, "what one account asked was noted as another's"


def test_the_conversation_is_read_back_only_once_it_is_known_who_is_signed_in():
    main = _src("main.ts")
    assert main.index('await api<Config>("/api/config")') < main.index("restoreChat();") < main.index("else render();")


def test_a_tab_left_open_shows_nothing_once_somebody_has_signed_out(tmp_path):
    """It went on showing what it had until it had loaded anew: beside the tab that signed out, or for a moment when
    somebody switched to it, and longer while the NAS was slow to answer. And its address went along to whoever signed
    in next: a search that was run again as theirs, the name of a folder."""
    got = _in_browser(tmp_path, r"""
const browser = new Store(), here = tab(browser), hidden = tab(browser), beside = tab(browser), login = tab(browser, "/login");
beside.document.hidden = false;
const [a] = [await page(here, { id: 0 }), await page(hidden, { id: 0 }), await page(beside, { id: 0 }), await page(login, undefined)];
for (const t of [hidden, beside, login]) t.window.tell("storage", { key: "nasby.mode" });
const quiet = hidden.emptied + beside.emptied + login.emptied;
await a.out.signedOut();
for (const t of [hidden, beside, login]) t.window.tell("storage", { key: "nasby-signed-out" });
const before = [hidden.emptied, hidden.reloads, beside.emptied, beside.reloads, login.emptied, login.reloads];
hidden.document.hidden = false; hidden.document.tell("visibilitychange");
console.log(JSON.stringify({ quiet, before, looked: hidden.reloads, address: [hidden.address, beside.address, login.address] }));
""")
    assert got == {"quiet": 0, "before": [1, 0, 1, 1, 0, 0], "looked": 1, "address": ["/", "/", None]}


def test_a_tab_left_open_sends_nothing_once_somebody_has_signed_out_or_in(tmp_path):
    """What was still running in it went on as whoever had signed in by then: an upload put the rest of one person's files
    in under the other's sign-in, and a video saved where it had got to among what the other carries on watching."""
    got = _in_browser(tmp_path, r"""
const browser = new Store(), left = tab(browser), here = tab(browser), login = tab(browser, "/login");
await page(left, { id: 0 }); const b = await page(here, { id: 0 }); await page(login, undefined);
const sends = t => { const n = t.sent.length; t.window.fetch("/api/x"); return t.sent.length > n; };
const before = [sends(left), sends(here), sends(login)];
await b.out.signedOut();
console.log(JSON.stringify({ before, after: [sends(left), sends(here), sends(login)] }));
""")
    assert got == {"before": [True, True, True], "after": [False, False, True]}


def test_a_download_for_offline_writes_no_list_once_somebody_has_signed_out(tmp_path):
    """The names of the files were written back after signing out had removed them, and whoever signed in next read them
    under Offline."""
    got = _in_browser(tmp_path, r"""
const kept = new Map(), browser = new Store();
let during = async () => {};
const caches = { async has(n) { return kept.has(n); }, async delete(n) { return kept.delete(n); },
  async open(n) { if (!kept.has(n)) kept.set(n, new Map()); const m = kept.get(n);
    return { async put(k, r) { await during(k); m.set(k, r); }, async match(k) { return m.get(k)?.clone(); }, async delete(k) { m.delete(k); } }; } };
const [t, other] = [tab(browser), tab(browser)];
for (const x of [t, other]) { x.globals.caches = x.window.caches = caches; x.window.isSecureContext = true; x.globals.navigator = { serviceWorker: {} }; }
const offline = load("offline", t.globals, modules(t, { state: { onPage: () => () => true },
  dom: { $: () => null, toast() {}, noAnswer() { throw new Error("no answer"); } }, preview: { detailsChanged() {} } }));
const b = await page(other, { id: 0 });
const names = async () => ((await (await (await caches.open("nasby-offline")).match("/offline/list.json"))?.json()) ?? []).map(f => f.name);
const files = [{ id: 1, name: "Lease.pdf" }, { id: 2, name: "Deed.pdf" }];
await offline.keep(files);
const signedIn = await names();
// as the very last piece is being put away: nothing more is asked of the NAS after it
during = async k => { if (k === "/api/thumb/2") await b.out.signedOut(); };
await offline.keep(files);
console.log(JSON.stringify({ signedIn, after: await names() }));
""")
    assert got == {"signedIn": ["Lease.pdf", "Deed.pdf"], "after": []}


def test_a_window_turned_away_comes_back_to_its_page_also_when_the_one_beside_it_was_first(tmp_path):
    """Both are turned away at about the same moment, after a night's sleep. The one that forgets first mustn't take the
    other's address from under it."""
    got = _in_browser(tmp_path, r"""
const t = tab(new Store()), p = await page(t, { id: 0 });
t.location.hash = "#/browse/House";
const going = p.out.toSignIn({ json: async () => ({ needs_password: false }) });
t.window.tell("storage", { key: "nasby-signed-out" });      // the window beside it has just forgotten
await going;
console.log(JSON.stringify(t.location.href));
""")
    assert got == "/login#/browse/House"


def test_signing_in_on_a_page_left_open_forgets_what_somebody_else_left(tmp_path):
    """A sign-in page that was opened while nobody was signed in forgot then, and not again: whoever signed in on it
    later, after somebody else had and without signing out, got that person's recent searches and saved signature."""
    got = _in_browser(tmp_path, r"""
const browser = new Store(), t = tab(browser, "/login"), boxes = {};
t.document.getElementById = id => boxes[id] ??= { value: "", hidden: true, textContent: "", focus() {}, closest: () => null };
let right = false;
const reply = (status, body) => ({ ok: status < 300, status, json: async () => body });
t.globals.fetch = async url => url === "/api/auth/state" ? reply(200, { signed_in: false }) : right ? reply(200, { ok: true }) : reply(401, { detail: "Wrong password" });
load("login", t.globals, modules(t, { b64: {}, "signin-name": {} }));
await soon();
// somebody else signs in in another tab, and uses it
const theirs = ["nasby.recentSearches", "nasby.sign", "nasby.renamePattern", "earlier.sign"];
for (const k of theirs) browser.setItem(k, "theirs");
browser.setItem("nasby.mode", "dark");
const told = browser.getItem("nasby-signed-out"), left = () => theirs.filter(k => browser.getItem(k) !== null).length;
const submit = () => t.document.getElementById("f").onsubmit({ preventDefault() {} });
await soon(); await submit();
const wrong = left();
right = true; await submit();
console.log(JSON.stringify({ wrong, right: left(), mode: browser.getItem("nasby.mode"), tabs: browser.getItem("nasby-signed-out") !== told, at: t.location.href }));
""")
    assert got["wrong"] == 4, "a wrong password made the browser forget"
    assert got == {"wrong": 4, "right": 0, "mode": "dark", "tabs": True, "at": "/"}


def test_every_way_of_signing_in_forgets_first():
    """Password, passkey, reset by email, the two-step code and the first password each go into the app from a line of their own."""
    login = _src("login.ts")
    into = [line for line in login.splitlines() if "home();" in line or 'location.href = "/#/setup"' in line]
    assert len(into) == 5                                     # and "Continue", after a reset that disconnected the other service
    for line in into:
        assert "await signedIn(); " in line, line
    # Nothing else goes there by itself. (An app's own address is left before anybody is signed in here.)
    assert [line.split("location.href = ")[1].split(";")[0] for line in login.splitlines() if "location.href = " in line] == ['"/" + back', "d.app", '"/#/setup"']


def test_a_word_in_the_address_makes_no_browser_forget():
    """Any website can lead somebody to /login?signin=in. Only the NAS's own word that they've just come in empties the browser."""
    login = _src("login.ts")
    assert 'word === "in"' not in login
    empties = [line.strip() for line in login.splitlines() if "await signedIn();" in line and "home();" not in line and "location.href" not in line]
    assert empties == ['await signedIn(); keep("");'] and "if (st.arrived) {\n      await signedIn();" in login


def test_the_nas_says_whose_page_it_is(owner):  # noqa: F811
    """By a number that no later account gets: a name can be given to somebody else."""
    ann, bo = make(owner, "Ann"), make(owner, "Bo")

    def who(browser):
        return browser.get("/api/config").json()["me"].get("id")
    assert (who(owner), who(signin("Ann")), who(signin("Bo"))) == (0, ann["id"], bo["id"])
    assert owner.delete(f"/api/accounts/{ann['id']}").status_code == 200
    again = make(owner, "Ann")
    assert again["id"] != ann["id"] and who(signin("Ann")) == again["id"]
