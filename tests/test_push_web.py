"""Notifications on the web page: Settings → Notifications, what a browser subscribes and forgets (push.ts), and what
the service worker shows and opens (static/sw.js). The page's own code is run here."""
import json
import os
import subprocess

import pytest
from conftest import ROOT
from test_assistants_extension import _runner
from test_kept_in_browser import _in_browser, _src

SW = os.path.join(ROOT, "app", "nasby", "static", "sw.js")


def _run(tmp_path, script):
    node, env = _runner()
    (tmp_path / "run.mjs").write_text(script)
    r = subprocess.run([*node, "--no-warnings", str(tmp_path / "run.mjs")], capture_output=True, text=True, timeout=60,
                       env={**os.environ, **env})
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.splitlines()[-1])
    if got == "old":
        pytest.skip("this node can't read TypeScript")
    return got


def test_notifications_has_a_page_of_its_own_and_everybody_gets_only_their_part(tmp_path):
    src = _src("settings.ts")
    block = src[src.index("export const SET_GROUPS"):src.index("\n", src.index("export const groupOf"))]
    got = _run(tmp_path, r"""
import * as module from "node:module";
if (!module.stripTypeScriptTypes) { console.log('"old"'); process.exit(); }
const code = module.stripTypeScriptTypes(%s).replace(/^export /gm, "");
const out = {};
for (const [name, owner, runs] of [["owner", true, true], ["admin", false, true], ["other", false, false]]) {
  const { groups, groupOf } = new Function("isOwner", "runsIt", "STEPS", "SET_SUB", code + "\nreturn { groups, groupOf };")(() => owner, () => runs, [], {});
  out[name] = { groups: groups().map(g => [g[0], g[2]]), old: ["alerts", "pushme", "notifications", "connections", "connect"].map(k => groupOf(k)[0]) };
}
console.log(JSON.stringify(out));
""" % json.dumps(block))
    for name in ("owner", "admin"):
        parts = dict(got[name]["groups"])
        assert parts["notifications"] == ["pushme", "alerts"] and "alerts" not in parts["connections"]
        assert got[name]["old"] == ["notifications", "notifications", "notifications", "connections", "connections"], "an old address lost its way"
    assert got["other"]["groups"] == [["notifications", ["pushme"]]], "a part that isn't theirs is listed"
    assert set(got["other"]["old"]) == {"notifications"}


def test_somebody_who_doesnt_run_nasby_opens_their_notifications_and_no_other_setting():
    router, settings = _src("router.ts"), _src("settings.ts")
    assert 'const theirs = route === "settings" && !runsIt();' in router
    assert 'if (!(theirs && ["notifications", "pushme", "alerts"].includes(rest ?? "")))' in router
    assert 'if (theirs && rest === "security") { location.replace("#/me"); return; }' in router      # where their sign-in alert leads
    assert 'runsIt() ? [api<SettingsState>("/api/settings")' in settings          # they are refused it
    own = settings[settings.index("  if (!runsIt()) {\n"):]
    own = own[:own.index("return;")]
    assert 'id="ws-pushme"' in own and "searchBoxHTML" not in own and "wzSave" not in own and "setNavHTML" not in own


def test_a_notification_opens_only_a_page_of_nasby_and_signing_out_ends_them(tmp_path):
    got = _run(tmp_path, r"""
import { readFileSync } from "node:fs";
const heard = {}, shown = [], opened = [], told = [], gone = [];
let windows = [];
const self = { addEventListener: (n, f) => { heard[n] = f; }, skipWaiting() {}, clients: {
    matchAll: async () => windows, openWindow: async u => { opened.push(u); } },
  registration: { showNotification: async (title, o) => { shown.push([title, o.body, o.data.path, o.tag ?? null]); },
    pushManager: { getSubscription: async () => ({ unsubscribe: async () => { gone.push("subscription"); } }) },
    getNotifications: async () => [{ close: () => gone.push("on screen") }] } };
new Function("self", "caches", "location", readFileSync(%s, "utf8"))(self, { delete: async n => gone.push(n) }, { origin: "https://nas" });
const fire = async (name, e) => { let p; heard[name]({ ...e, waitUntil: x => { p = x; } }); await p; };
const push = v => fire("push", { data: v === undefined ? null : { json: () => JSON.parse(v) } });
await push(JSON.stringify({ title: "Backup overdue", body: "3 days", path: "#/status", event: "backup" }));
await push(JSON.stringify({ title: "x", body: "", path: "https://evil.example/#/", event: "" }));
await push("not json");
await push(undefined);
const tap = path => fire("notificationclick", { notification: { close() {}, data: { path } } });
await tap("#/status"); await tap("//evil.example"); await tap("javascript:alert(1)");
const win = url => ({ url, focus: async () => {}, postMessage: m => told.push(m) });
windows = [win("https://nas/login"), win("https://nas/s/abc"), win("https://nas/#/home")];
await tap("#/status"); await tap("https://evil.example");
await fire("message", { data: "signed-out" });
console.log(JSON.stringify({ shown, opened, told, gone: gone.sort() }));
""" % json.dumps(SW))
    assert got["shown"] == [["Backup overdue", "3 days", "#/status", "backup"], ["x", "", "", None],
                            ["Nasby", "Something new on your NAS", "", None], ["Nasby", "Something new on your NAS", "", None]]
    assert got["opened"] == ["/#/status", "/", "/"], "something that isn't a page of Nasby was opened"
    assert got["told"] == [{"type": "go", "path": "#/status"}]
    assert got["gone"] == ["nasby-offline", "nasby-pages-v1", "on screen", "subscription"]


# A browser with push, and a NAS that keeps a list of devices: push.ts as it is, one "page load" at a time
BROWSER = r"""
const nas = { key: "AQID", devices: [], next: 1, posts: 0 };
const push = { sub: null, made: 0 };
const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer;
const manager = { getSubscription: async () => push.sub, subscribe: async o => {
    const endpoint = `https://push/${++push.made}`;
    return push.sub = { endpoint, options: { applicationServerKey: o.applicationServerKey.buffer },
      toJSON: () => ({ keys: { p256dh: "p", auth: "a" } }), unsubscribe: async () => { push.sub = null; } }; } };
const api = async (path, o = {}) => {
  if (path === "/api/push" && o.method === "POST") {
    nas.posts++;
    let d = nas.devices.find(x => x.endpoint === o.body.endpoint);
    if (!d) nas.devices.push(d = { id: nas.next++, kind: "web", endpoint: o.body.endpoint });
    d.here = true; return { id: d.id };
  }
  if (path === "/api/push") return { key: nas.key, devices: nas.devices.map(d => ({ ...d })) };
  nas.devices = nas.devices.filter(d => `/api/push/${d.id}` !== path); return { ok: true };
};
const store = new Store();
let asked = "", permission = "granted";
async function load_(me = 0) {
  const t = tab(store);
  Object.assign(t.window, { isSecureContext: true, PushManager: {}, Notification: {} });
  t.globals.navigator = t.window.navigator = { serviceWorker: { ready: Promise.resolve({ pushManager: manager }) } };
  t.globals.Notification = { get permission() { return permission; }, requestPermission: async () => permission = "granted" };
  const S = { cfg: { me: { id: me }, push: true } };
  const need = modules(t, { state: { S }, dom: { api, errText: String, icon: () => "", $maybe: () => null }, connections: {}, router: {},
    settings: {}, tips: { setAsk: h => { asked = h; } } });
  const p = need("push"), out = need("signed-out");
  await out.forgetting;
  return { p, out };
}
const ids = () => nas.devices.map(d => d.id);
"""


def test_a_browser_that_allows_them_has_them_on_and_stays_off_once_taken_off(tmp_path):
    got = _in_browser(tmp_path, BROWSER + r"""
const seen = {};
let a = await load_();
await a.p.askOnce();
seen.first = { ids: ids(), state: await a.p.state(), posts: nas.posts };
await (await load_()).p.askOnce();
seen.again = nas.posts;                                        // nothing to tell the NAS a second time
nas.key = "BAUG";                                              // the NAS was set up again
await (await load_()).p.askOnce();
seen.key = { sub: push.sub.endpoint, ids: ids() };
// taken off the list from another device
nas.devices = [];
a = await load_();
await a.p.askOnce();
seen.removed = { state: await a.p.state(), sub: push.sub, ids: ids() };
await a.out.signedOut();
a = await load_();
await a.p.askOnce();
seen.staysOff = { state: await a.p.state(), ids: ids() };
seen.on = await a.p.turnOn();
seen.onIds = ids().length;
await a.p.turnOff();
seen.off = { state: await a.p.state(), sub: push.sub, ids: ids() };
console.log(JSON.stringify(seen));
""")
    assert got["first"] == {"ids": [1], "state": "on", "posts": 1}
    assert got["again"] == 1
    assert got["key"] == {"sub": "https://push/2", "ids": [2]}, "the one made with the old key was kept"
    assert got["removed"] == {"state": "off", "sub": None, "ids": []}
    assert got["staysOff"] == {"state": "off", "ids": []}, "it turned itself on again"
    assert got["on"] == "on" and got["onIds"] == 1
    assert got["off"] == {"state": "off", "sub": None, "ids": []}


def test_the_next_sign_in_registers_the_browser_as_its_own(tmp_path):
    got = _in_browser(tmp_path, BROWSER + r"""
const a = await load_(0);
await a.p.askOnce();
await a.out.signedOut();                    // the service worker unsubscribes; here it hasn't got to it yet
const posts = nas.posts;
nas.devices.forEach(d => d.here = false);
const b = await load_(7);
const before = await b.p.state();
await b.p.askOnce();
permission = "default"; asked = "";
await (await load_(7)).p.askOnce();
const q = asked.includes("Get notifications");
store.setItem("nasby.pushLater", "1"); asked = "";
await (await load_(7)).p.askOnce();
console.log(JSON.stringify({ before, again: nas.posts - posts, state: await b.p.state(), q, later: asked }));
""")
    assert got == {"before": "off", "again": 1, "state": "off", "q": True, "later": ""}


def test_signing_out_and_a_new_password_throw_away_what_was_noted():
    assert 'localStorage.removeItem("nasby-push-at")' in _src("signed-out.ts")
    assert "void signedInAnew();" in _src("accounts-page.ts")       # the old sign-in's device went with it
