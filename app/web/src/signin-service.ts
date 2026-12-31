// Signing in with another service (oidc.py), inside Nasby: one's own connection on "Your account", and the owner's setup.
// The button on the sign-in page is in login.ts.
import type { MySignin, SigninOff, SigninService, SigninSetup } from "./api-types";
import { $, $$, api, copyText, errText, esc, icon, within } from "./dom";
import { askAnyway } from "./prefs";

/** Who's connected, and for the owner what's set up. Left out when the NAS couldn't say */
export interface Signin { me?: MySignin; setup?: SigninSetup }

export async function loadSignin(owner: boolean): Promise<Signin> {
  const [me, setup] = await Promise.all([within(api<MySignin>("/api/me/signin")).catch(() => undefined),
    owner ? within(api<SigninSetup>("/api/signin/service")).catch(() => undefined) : undefined]);
  return { me, setup };
}

/** What came of the last try at connecting, shown on the row until the page is left */
let went = "";

const row = (main: string, sub: string, side: string) => `<div class="acrow"><div class="grow">${main}${sub ? `<div class="small muted">${sub}</div>` : ""}${went && side.includes("data-act=\"meConnect\"") ? `<div class="small err" role="alert">${esc(went)}</div>` : ""}</div>${side}</div>`;
const unreachable = `<button class="sm" data-act="svcRetry">Try again</button>`;

/** The row on one's own card. None while there's no service */
export function signinRow(s: Signin): string {
  const me = s.me;
  if (!me) return row("Signing in with another service", "Couldn't ask the NAS about it just now", unreachable);
  if (!me.name) return "";
  const name = esc(me.name);
  return me.connected ? row(name, me.label ? `Connected as ${esc(me.label)}` : "Connected", `<button class="sm" data-act="meDisconnect">Disconnect</button>`)
    : row(`${name} <span class="chip lock">Not connected</span>`, `Then you can sign in with ${name} too`, `<button class="sm" data-act="meConnect">Connect</button>`);
}

const connected = (n: number) => n === 0 ? "Nobody has connected it yet" : n === 1 ? "1 person connected it" : `${n} people connected it`;

/** The owner's part of Accounts */
export function signinSection(s: Signin): string {
  const setup = s.setup, on = setup?.service;
  return `<h3 class="wsech" style="margin:22px 0 10px">Signing in with another service</h3><div class="card aclist">${!setup ? row("Couldn't ask the NAS about it just now", "", unreachable)
    : on ? row(esc(on.name), connected(setup.people), `<span class="row"><button class="sm" data-act="svcSetup">Change</button><button class="sm" data-act="svcOff">Turn off</button></span>`)
    : row("Google, Authentik, Authelia, Pocket ID…", "A second way in, beside the password", `<button class="sm primary" data-act="svcSetup">Set up</button>`)}</div>`;
}

// ---------------------------------------------------------------- off to the service, and back
const FLOW = "nasby.signin.flow";      // the way back is a fresh page: whether it was the owner's test or one's own connecting
type Flow = "test" | "connect";
function leaveFor(url: string, flow: Flow) {
  try { sessionStorage.setItem(FLOW, flow); } catch { /* storage is blocked: the word that comes back says enough */ }
  location.href = url;
}

/** The word the service sent the browser back with, taken out of the address. "" when this isn't such a visit */
function cameWith(): { word: string; flow: string } {
  const [path, qs] = location.hash.split("?"), params = new URLSearchParams(qs ?? ""), word = params.get("signin") ?? "";
  if (!word) return { word: "", flow: "" };
  params.delete("signin");
  history.replaceState(null, "", `${path}${params.size ? `?${params}` : ""}`);
  let flow = "";
  try { flow = sessionStorage.getItem(FLOW) ?? ""; sessionStorage.removeItem(FLOW); } catch { /* as above */ }
  return { word, flow };
}

const sentence = (word: string, name: string, flow: Flow): string => {
  const none = flow === "test" ? "" : " Nothing was connected.";
  const said: Record<string, string> = {
    taken: `That ${name} account is connected to somebody else here.${none}`,
    away: `${name} isn't answering.${none}`,
    refused: `${name}'s answer couldn't be used.${none}`,
    cancelled: `It was cancelled at ${name}.${none}`,
    old: "That took too long, or was begun in another browser. Start again.",
    wait: "Too many tries. Wait a few minutes, then try again.",
    off: "Signing in with another service is off.",
  };
  return said[word] ?? `That didn't work.${none}`;
};

/** Says what came of connecting, or of the test. Gives what the test's box should say, when it was the test */
export function cameBack(s: Signin, say: (msg: string) => void): { tested: boolean; why: string } | null {
  const { word, flow } = cameWith();
  went = "";
  if (!word) return null;
  const draft = s.setup?.draft;
  if (word === "tested" || (flow === "test" && s.setup)) return { tested: word === "tested", why: word === "tested" ? "" : draft?.said ? `${draft.name}: ${draft.said}.` : sentence(word, draft?.name ?? "The service", "test") };
  const name = s.me?.name ?? "The other service";
  if (word === "connected") say(`${name} is connected. You can sign in with it now.`);
  else if (s.me?.name && !s.me.connected) went = sentence(word, name, "connect");
  else say(sentence(word, name, "connect"));
  return null;
}

// ---------------------------------------------------------------- the boxes
function box(inner: string): HTMLFormElement {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<form class="modal signbox" style="max-width:460px" novalidate>${inner}</form>`;
  document.body.appendChild(bg);
  // Back from the service's page, the browser may show this one as it was left, with its button waiting
  window.addEventListener("pageshow", e => { if (e.persisted) bg.remove(); }, { once: true });
  return $<HTMLFormElement>("form", bg);
}

const buttons = (go: string) => `<div class="err small" role="alert"></div><div class="row wrap" style="justify-content:flex-end;margin-top:12px"><button type="button" data-act="closeModal">Cancel</button><button class="primary">${go}</button></div>`;

/** Sends a box, once at a time, and says in it what went wrong */
function sends(f: HTMLFormElement, busy: string, send: () => Promise<unknown>) {
  f.onsubmit = async e => {
    e.preventDefault();
    const b = $<HTMLButtonElement>("button.primary", f), was = b.textContent; if (b.disabled) return;
    b.disabled = true; b.textContent = busy; $(".err", f).textContent = "";
    try { await send(); } catch (err) { $(".err", f).textContent = errText(err); b.disabled = false; b.textContent = was; }
  };
}

export function connectBox(me: MySignin) {
  const name = me.name ?? "the other service";
  went = "";
  const f = box(`<h3 style="margin-top:0">Connect ${esc(name)}</h3><div class="field"><label for="sgPw">Your Nasby password</label><input id="sgPw" type="password" autocomplete="current-password" maxlength="1024"></div>
    <p class="small muted">${esc(name)} then asks who you are. Nasby keeps only which account it is.</p>${buttons(`Go on to ${esc(name)}`)}`);
  const pw = $<HTMLInputElement>("#sgPw", f);
  sends(f, `Opening ${name}…`, async () => {
    if (!pw.value) throw new Error("Type your Nasby password");
    const r = await within(api<SigninOff>("/api/me/signin/start", { method: "POST", body: { password: pw.value } }));
    leaveFor(r.url, "connect");
  });
  pw.focus();
}

export const disconnect = () => within(api("/api/me/signin", { method: "DELETE" }));

// Disconnecting signs a browser out that came in by the service, so that one is asked first
export const mayDisconnect = (me: MySignin): boolean =>
  !me.came_by_it || askAnyway(`You came in with ${me.name}, so this signs you out here.`);

/** As the NAS writes a service's address (oidc.py), to know whether the saved secret is for what's typed */
const issuerOf = (url: string) => url.trim().replace(/\/\.well-known\/openid-configuration$/, "").replace(/\/+$/, "");
interface Typed { kind: SigninService["kind"]; name: string; issuer: string; client_id: string; secret: string }
const same = (s: SigninService | null | undefined, v: Typed) => !!s && s.kind === v.kind && s.client_id === v.client_id.trim() && (v.kind === "google" || issuerOf(s.issuer) === issuerOf(v.issuer));

/** The owner sets it up, tries it, and turns it on. `back`: what the test that was just made came to */
export function setupBox(setup: SigninSetup, turnedOn: () => Promise<unknown>, back?: { tested: boolean; why: string }) {
  const from = setup.draft ?? setup.service;
  const v: Typed = { kind: from?.kind ?? "google", name: from?.kind === "own" ? from.name : "", issuer: from?.kind === "own" ? from.issuer : "", client_id: from?.client_id ?? "", secret: "" };
  const redirect = `${location.origin}/api/signin/back`;
  let why = back?.why ?? (setup.draft && !setup.draft.tested && setup.draft.said ? `${setup.draft.name}: ${setup.draft.said}.` : "");
  const ready = () => { const d = setup.draft; return !!d?.tested && same(d, v) && !v.secret && (v.kind === "google" || v.name.trim() === d.name); };
  const kept = () => !v.secret && [setup.draft, setup.service].some(s => same(s, v));
  // The NAS says when what's saved is at an http address
  const plain = () => [setup.draft, setup.service].some(s => s?.plain && same(s, v));
  const kind = (k: Typed["kind"], title: string, text: string) => `<button type="button" class="role" data-k="${k}" aria-pressed="${v.kind === k}"><b>${title}</b><span class="small muted">${text}</span></button>`;
  const input = (id: keyof Typed, label: string, more: string) => `<div class="field"><label for="sg_${id}">${label}</label><input id="sg_${id}" data-f="${id}" value="${esc(v[id])}" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" ${more}></div>`;
  const f = box("");

  function draw() {
    const google = v.kind === "google", on = setup.service, off = ready(), d = setup.draft;
    f.innerHTML = `<h3 style="margin-top:0">Sign in with another service</h3>
      <div class="roles">${kind("google", "Google", "Needs https and a domain")}${kind("own", "Another one", "Authentik, Authelia, Pocket ID…")}</div>
      ${google ? "" : input("name", "Name on the button", `maxlength="40" placeholder="Authentik"`) + input("issuer", "Its address", `type="url" inputmode="url" placeholder="https://auth.example.com"`)}
      <div class="field"><label>Give this address to ${google ? "Google" : "it"}</label><div class="signcopy"><code>${esc(redirect)}</code><button type="button" class="sm" data-copy>${icon("copy")} Copy</button></div></div>
      ${input("client_id", "Client ID", `maxlength="300"`)}
      <div class="field"><label for="sg_secret">Client secret</label><input id="sg_secret" data-f="secret" type="password" autocomplete="off" maxlength="500" value="${esc(v.secret)}" placeholder="${kept() ? "Saved. Leave blank to keep it" : "Paste it here"}"></div>
      <p class="small muted" id="sg_plain" style="margin:0 0 10px" ${plain() ? "" : "hidden"}>This address is http: anyone on your network could pretend to be it. Use https if it has it.</p>
      ${off && d ? `<div class="note small">It works. ${google ? "Google" : "It"} answered and knew you. The button is on the sign-in page once you turn it on.${on && on.issuer !== d.issuer && setup.people ? ` Turning it on ends ${setup.people === 1 ? "1 person's connection" : `${setup.people} people's connections`} to ${esc(on.name)}.` : ""}</div>` : ""}
      ${buttons(off ? "Turn on" : "Test it")}`;
    $(".err", f).textContent = why;
    $$<HTMLInputElement>("[data-f]", f).forEach(el => el.oninput = () => {
      v[el.dataset.f as "name" | "issuer" | "client_id" | "secret"] = el.value;
      $<HTMLInputElement>("#sg_secret", f).placeholder = kept() ? "Saved. Leave blank to keep it" : "Paste it here";
      $("#sg_plain", f).hidden = !plain();
      // Anything typed after the test isn't what was tested
      if (off && !ready()) { why = ""; const at = el.id, caret = el.selectionStart; draw(); const now = $<HTMLInputElement>(`#${at}`, f); now.focus(); if (now.type !== "url") now.setSelectionRange(caret, caret); }
    });
    $$<HTMLButtonElement>("[data-k]", f).forEach(b => b.onclick = () => { if (v.kind === b.dataset.k) return; v.kind = b.dataset.k as Typed["kind"]; why = ""; draw(); $(`[data-k="${v.kind}"]`, f).focus(); });
    $<HTMLButtonElement>("[data-copy]", f).onclick = () => void copyText(redirect);
    sends(f, off ? "Turning on…" : "Asking…", async () => {
      why = "";
      if (ready()) {
        await within(api<SigninSetup>("/api/signin/service", { method: "PUT", body: { on: true } }));
        f.closest(".modal-bg")?.remove();
        await turnedOn();
        return;
      }
      await within(api<SigninSetup>("/api/signin/service", { method: "PUT", body: { ...v, name: v.kind === "google" ? "Google" : v.name, address: location.origin } }));
      const r = await within(api<SigninOff>("/api/signin/service/test", { method: "POST" }));
      leaveFor(r.url, "test");
    });
  }
  draw();
}

/** Turns it off, after saying whom that reaches. Says whether it did */
export async function turnOff(setup: SigninSetup): Promise<boolean> {
  const name = setup.service?.name ?? "the other service", n = setup.people;
  const whom = n === 0 ? "" : ` ${n === 1 ? "1 person's connection ends" : `${n} people's connections end`}, and whoever came in with it is signed out.`;
  // Asked also where only deleting is: everybody's connection is gone for good
  if (!askAnyway(`Turn off signing in with ${name}?${whom} Passwords and passkeys go on working.`)) return false;
  await within(api("/api/signin/service", { method: "DELETE" }));
  return true;
}
