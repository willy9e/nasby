// Notifications in this browser (Web Push): static/sw.js shows them, app/nasby/push.py sends them, and Settings → Notifications
// is where they're seen to. A browser's subscription belongs to the sign-in there is now: signing out or in ends it
// (signed-out.ts), and it's made again for whoever is signed in.
import type { PushAdded, PushDevice, PushState as PushInfo } from "./api-types";
import type { Actions, TestResult } from "./types";
import { b64u, unb64u } from "./b64";
import { $maybe, api, errText, esc, fmtDate, fmtDateTime, guard, icon, toast } from "./dom";
import { failed } from "./connections";
import { isOwner, runsIt } from "./router";
import { drawPart } from "./settings";
import { sinceNow } from "./signed-out";
import { S } from "./state";
import { setAsk } from "./tips";

export type BrowserState = "on" | "off" | "blocked" | "insecure" | "unsupported";
interface Mark { who: number; id: number; endpoint: string }

// MARK: what the NAS was told for this sign-in (signed-out.ts throws it away). OFF: switched off or removed here, and left
// so. Neither is named like a choice, which a settings file would carry to another browser (browserPrefs in security.ts).
const MARK = "nasby-push-at", OFF = "nasby-push-off", LATER = "nasby.pushLater";
const kept = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const keep = (k: string, v: string | null) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* storage is blocked */ } };
const who = () => S.cfg.me?.id ?? 0;
function mark(): Mark | null {
  try { const m = JSON.parse(kept(MARK) || "null") as Mark | null; return m && m.who === who() ? m : null; } catch { return null; }
}

/** Why this browser can't have them at all, or null when it can */
export const cannot = (): "insecure" | "unsupported" | null => !window.isSecureContext ? "insecure"
  : "serviceWorker" in navigator && "PushManager" in window && "Notification" in window ? null : "unsupported";

// Nothing hangs: a browser that can't reach its push service may never answer
function soon<T>(p: Promise<T>, why: string): Promise<T> {
  let t: ReturnType<typeof setTimeout> | undefined;
  return Promise.race([p, new Promise<T>((_, no) => { t = setTimeout(() => no(new Error(why)), 12000); })]).finally(() => clearTimeout(t));
}
// A browser that won't run a service worker at all says so at once; waiting for it to be ready would only run out the time
async function manager() {
  const sw = navigator.serviceWorker, why = "This browser didn't get ready for notifications. Reload the page and try again.";
  if (sw.getRegistration && !await sw.getRegistration()) await sw.register("/sw.js", { scope: "/" }).catch(() => { throw new Error(why); });
  return (await soon(sw.ready, why)).pushManager;
}

// One change at a time: the start of the page and Settings both ask at once
let line: Promise<unknown> = Promise.resolve();
function inLine<T>(f: () => Promise<T>): Promise<T> {
  const r = line.then(f);
  line = r.catch(() => {});
  return r;
}

/** Made with another key than the NAS has now (restored or set up again): it can't be sent to */
const otherKey = (sub: PushSubscription, key: string) => {
  const had = sub.options?.applicationServerKey;
  return !!had && b64u(had) !== key.replace(/=+$/, "");
};
const forDevice = (id: number) => api(`/api/push/${id}`, { method: "DELETE" });

/** Make what the browser has and what the NAS has agree, for a browser that allows notifications and wasn't switched off */
async function sync() {
  if (kept(OFF)) return;
  const over = sinceNow(), m = mark();           // read before the list: another tab may be noting a new one
  const info = await api<PushInfo>("/api/push"), pm = await manager();
  let sub = await pm.getSubscription();
  if (sub && otherKey(sub, info.key)) { await sub.unsubscribe(); sub = null; }
  const listed = !!m && info.devices.some(d => d.id === m.id && d.here);
  if (sub && m && m.endpoint === sub.endpoint) {
    // It was on the NAS's list for this sign-in and isn't any more, while the browser still has it: removed from another device
    if (!listed) await off();
    return;
  }
  sub ??= await soon(pm.subscribe({ userVisibleOnly: true, applicationServerKey: unb64u(info.key) }), "This browser couldn't reach its push service. Try again in a moment.");
  if (over()) { await sub.unsubscribe(); return; }            // somebody signed out meanwhile
  const keys = sub.toJSON().keys ?? {};
  const { id } = await api<PushAdded>("/api/push", { method: "POST", body: { kind: "web", endpoint: sub.endpoint, p256dh: keys["p256dh"], auth: keys["auth"] } });
  if (over()) return;
  keep(MARK, JSON.stringify({ who: who(), id, endpoint: sub.endpoint } satisfies Mark));
  // what this sign-in had before in this browser would never be heard of again
  for (const d of info.devices) if (d.here && d.kind === "web" && d.id !== id) await forDevice(d.id).catch(() => {});
}

/** Off in this browser, and left so: it unsubscribes first, which stops them also when the NAS can't be asked */
async function off() {
  keep(OFF, "1");
  const m = mark();
  if (!cannot()) await manager().then(p => p.getSubscription()).then(s => s?.unsubscribe()).catch(() => {});
  const info = await api<PushInfo>("/api/push").catch(() => null);
  const ids = new Set(info?.devices.filter(d => d.here && d.kind === "web").map(d => d.id));
  if (m) ids.add(m.id);
  for (const id of ids) await forDevice(id).catch(() => {});          // gone already is as good
  keep(MARK, null);
}

export async function state(): Promise<BrowserState> {
  const why = cannot();
  if (why) return why;
  if (Notification.permission === "denied") return "blocked";
  if (Notification.permission !== "granted" || kept(OFF)) return "off";
  const sub = await (await manager()).getSubscription();
  return sub && mark()?.endpoint === sub.endpoint ? "on" : "off";
}

/** Ask the browser (only from a press), then subscribe and tell the NAS */
export async function turnOn(): Promise<BrowserState> {
  const why = cannot();
  if (why) return why;
  if (await Notification.requestPermission() !== "granted") return Notification.permission === "denied" ? "blocked" : "off";
  setAsk("");
  await inLine(async () => {
    keep(OFF, null); keep(MARK, null);
    await (await (await manager()).getSubscription())?.unsubscribe();      // a new one: the old may be dead
    await sync();
  });
  return "on";
}

export const turnOff = () => inLine(off);

/** After sign-in: a browser that allows notifications has them on; one that wasn't asked yet gets one line asking */
export async function askOnce() {
  if (!S.cfg.push || cannot()) return;
  if (Notification.permission === "granted") await inLine(sync).catch(e => console.warn("notifications:", errText(e)));
  else if (Notification.permission === "default" && !kept(OFF) && !kept(LATER))
    setAsk(`${icon("bell")}<span class="grow">Get notifications from Nasby in this browser?</span><button class="sm primary" data-act="pushYes">Turn on</button><button class="sm ghost" data-act="pushNo">Not now</button>`);
}

/** The sign-in was made anew without leaving the page (the owner's new password): the old one's device went with it */
export async function signedInAnew() { keep(MARK, null); await askOnce(); }

/** A tap on a notification, told by the service worker to a window that's open. Only a page of Nasby is gone to. */
export function hearTaps() {
  navigator.serviceWorker?.addEventListener("message", e => {
    const d = e.data as { type?: unknown; path?: unknown } | null;
    if (d?.type === "go" && typeof d.path === "string" && d.path.startsWith("#/")) location.hash = d.path;
  });
}

// ---------------------------------------------------------------- Settings → Notifications, On this device
let shown: { state: BrowserState | null; devices: PushDevice[] | null; why: string } = { state: null, devices: null, why: "" };

const list = () => api<PushInfo>("/api/push").then(i => i.devices, () => null);
async function read(why = "") {
  const [devices, now] = await Promise.all([list(), state().catch((e): BrowserState => { why ||= errText(e); return "off"; })]);
  shown = { state: now, devices, why };
}
const draw = () => drawPart("pushme", pushHTML);

/** For the page that's about to be drawn: the list. What this browser says, which can take it a while, is drawn in after,
 *  once what had to be made right (a subscription that's missing) has been. */
export async function loadPush() {
  shown = { state: cannot(), devices: await list(), why: "" };
  const fix = !cannot() && Notification.permission === "granted" && !kept(OFF) ? inLine(sync) : Promise.resolve();
  void fix.then(() => read(), e => read(errText(e))).then(() => setTimeout(draw));
}

function reason(): string {
  if (shown.why) return `<span class="err">${esc(shown.why)}</span>`;
  switch (shown.state) {
    case "on": return "Notifications arrive here, also when Nasby isn't open.";
    case "insecure": return `Needs an https address${runsIt() ? ': see <a href="#/settings/remotepage">Remote access</a>' : ""}`;
    case "blocked": return "Blocked in this browser's settings";
    case "unsupported": return /iPhone|iPad/.test(navigator.userAgent) ? "This browser can't. Add Nasby to the Home Screen and open it from there." : "This browser can't";
    case null: return "Looking…";
    default: return "Off";
  }
}

function deviceHTML(d: PushDevice) {
  const name = d.name || "A device";
  const last = d.last_error ? `<span class="err">Didn't get the last one: ${esc(d.last_error)}</span>` : d.last_ok ? `last alert ${esc(fmtDateTime(d.last_ok))}` : `added ${esc(fmtDate(d.created_at))}`;
  return `<div class="acrow"><div class="grow"><b>${esc(name)}</b>${d.here ? ' <span class="chip">this one</span>' : ""}<span class="small muted" style="display:block">${d.kind === "web" ? "Browser" : "App"} · ${last}</span></div>
    <button class="iconbtn" data-act="pushRemove" data-id="${d.id}" data-here="${d.here && d.kind === "web" ? "1" : ""}" aria-label="Remove ${esc(name)}" title="Remove">${icon("x")}</button></div>`;
}

export function pushHTML() {
  const { state: now, devices } = shown, stuck = now !== "on" && now !== "off";
  return `<div class="card aclist pushcard">
    <label class="acrow"><span class="grow"><b>This browser</b><span class="small muted" style="display:block">${reason()}</span></span>
      <input type="checkbox" class="switch" role="switch" data-act="pushSwitch" aria-label="Notifications in this browser" ${now === "on" ? "checked" : ""} ${stuck ? "disabled" : ""}></label>
    <div class="acrow"><b class="grow">Your devices</b>${devices?.length ? '<button class="sm" data-act="pushTest">Send a test</button>' : ""}</div>
    ${devices === null ? '<div class="acrow small muted">The list couldn\'t be read just now.</div>' : devices.length ? devices.map(deviceHTML).join("") : '<div class="acrow small muted">No device gets notifications yet.</div>'}
    <div class="acrow small hidden" id="pushMsg"></div></div>
    ${isOwner() ? "" : '<p class="small muted">You hear of new sign-ins to your account, and of files sent to your upload links.</p>'}`;
}

function said(html: string) { const at = $maybe("#pushMsg"); if (at) { at.classList.remove("hidden"); at.innerHTML = html; } }

// What this page's buttons and links do (see events.ts)
export const actions = {
  pushSwitch: el => guard(async () => {
    const box = el as HTMLInputElement, on = box.checked;
    box.disabled = true;
    try { if (on) await turnOn(); else await turnOff(); await read(); }
    catch (e) { await read(errText(e)); }
    draw();
  }),
  pushRemove: el => guard(async () => {
    if (el.dataset.here) await turnOff(); else await forDevice(Number(el.dataset.id));
    await read(); draw();
  }),
  pushTest: () => guard(async () => {
    said('<span class="muted">Sending…</span>');
    const t = await api<TestResult>("/api/push/test", { method: "POST" }).catch(failed);
    await read(); draw();
    said(t.ok ? esc(t.message) : `<span class="err">${esc(t.message)}</span>`);
  }),
  pushYes: () => guard(async () => {
    const now = await turnOn();
    setAsk("");
    if (now === "on") toast("Notifications are on in this browser");
    else if (now === "blocked") toast("Blocked in this browser's settings");
    else keep(LATER, "1");            // closed without an answer
  }),
  pushNo: () => { keep(LATER, "1"); setAsk(""); },
} satisfies Actions;
