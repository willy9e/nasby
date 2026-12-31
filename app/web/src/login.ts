// The sign-in page (login.html): sign in, make the owner's account, two-step codes, passkeys, another service, and password
// reset by email.
// Kept apart from the app so it loads fast and works before anyone is signed in.
import type { SigninQuestion, SigninStep, SigninToApp } from "./api-types";
import { b64u, unb64u } from "./b64";
import { signedIn, signedOut } from "./signed-out";
import { suggestName } from "./signin-name";
import type { RequestOptionsJSON } from "./types";

/** /api/auth/state */
interface AuthState { needs_password?: boolean; signed_in?: boolean; arrived?: boolean; accounts?: boolean; named?: boolean; passkeys?: boolean; service?: string | null }
/** What a failed request says (FastAPI puts the reason in detail) */
interface Reply { detail?: string; needs_code?: boolean; needs_twofa?: boolean; sent_to?: string; message?: string; signin?: string; confirm?: SigninStep["confirm"]; disconnected?: string }

const el = <E extends HTMLElement = HTMLElement>(id: string): E => {
  const e = document.getElementById(id);
  if (!e) throw new Error(`The sign-in page is missing #${id}`);
  return e as E;
};
const field = (id: string) => el<HTMLInputElement>(id);
const say = (msg: string) => { el("e").textContent = msg; };
const reply = async (r: Response): Promise<Reply> => (await r.json().catch(() => ({}))) as Reply;
const postJSON = (url: string, body?: unknown) =>
  fetch(url, { method: "POST", ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });

/** Why the other service didn't let somebody in, by the word the NAS sends them back with. Never a text of anybody else's */
const cameBackSaying = (word: string, name: string): string => ({
  unknown: `This ${name} account isn't connected to anybody here. Sign in with your password, then connect it under Your account.`,
  away: `${name} isn't answering. Your password works as always.`,
  refused: `${name}'s answer couldn't be used. Your password works as always.`,
  cancelled: `It was cancelled at ${name}. Your password works as always.`,
  old: "That took too long, or was begun in another browser. Start again.",
  wait: "Too many tries. Wait a few minutes, then try again.",
  off: "Signing in with another service is off. Your password works as always.",
  in: "Nasby couldn't keep you signed in here. Try again, or use your password.",
} as Record<string, string>)[word] ?? "";

// Where somebody was headed: the part after # doesn't survive the trip to the other service and back
const KEPT = "nasby.signin.to";
const kept = (): string => { try { const h = sessionStorage.getItem(KEPT) ?? ""; return h.startsWith("#/") ? h : ""; } catch { return ""; } };
const keep = (h: string) => { try { if (h) sessionStorage.setItem(KEPT, h); else sessionStorage.removeItem(KEPT); } catch { /* storage is blocked: Home opens */ } };

(async function () {
  let st: AuthState = {}, creating = false;
  // The page a link was for, or where the person was when their sign-in ran out (the browser brings the part
  // after # along to this page): it opens once they're signed in. Only a page of the app.
  // What the other service sent the browser back with. Read once: a reload is an ordinary sign-in page again.
  const word = new URLSearchParams(location.search).get("signin") ?? "";
  const back = location.hash.startsWith("#/") ? location.hash : word ? kept() : "";
  if (word) history.replaceState(null, "", "/login" + back);
  const home = () => { keep(""); location.href = "/" + back; };
  try {
    const r = await fetch("/api/auth/state");
    st = (await r.json()) as AuthState; creating = !!st.needs_password;
    // Just come in by the other service: it can be another person than the last one here, so what this browser kept goes, as at
    // sign-out. The NAS says so, once (its mark is taken away here), and not the word in the address: anybody can make up that one
    if (st.arrived) {
      await signedIn(); keep("");
      for (const mark of ["__Host-nasby_in=; Secure", "nasby_in="]) document.cookie = `${mark}; Path=/; Max-Age=0; SameSite=Strict`;
    }
    // The two-step code is asked for also where this browser is signed in already: the one who just came isn't yet
    if (st.signed_in && word !== "code" && word !== "app") {
      // in this page's place, or Back would come here and be sent on each time. Connecting that took too long ends here too
      location.replace(word === "old" ? "/#/me?signin=old" : "/" + back);
      return;
    }
    // The NAS itself says nobody is signed in here (signed out from somewhere else, or the sign-in ran out):
    // this browser forgets what it kept. Not when the NAS can't be reached, or answers anything else, nor when it says
    // there's no password yet: it also says that for a moment after a start, before it could read its settings.
    // Not while the app's question is on its way: nobody is signed in until it's answered, and it isn't a sign-in here
    else if (word === "app") { /* leave what the browser kept */ }
    else if (r.ok && !creating && st.signed_in === false) await signedOut();
  } catch { /* shown as a sign-in */ }
  if (!creating && (st.accounts || st.named)) el("namebox").hidden = false;
  let resetting = false, sent = false, coding = word === "code" && !creating;
  const asking = word === "app" && !creating;
  const go = el<HTMLButtonElement>("go");

  const service = st.service || "The other service", svc = el<HTMLAnchorElement>("svc");
  /** The other ways in, beside the password */
  const ways = () => {
    if (creating) return;
    el("forgot").hidden = false;
    if (st.passkeys && window.PublicKeyCredential) el("pk").hidden = false;
    if (st.service) { svc.hidden = false; svc.textContent = `Sign in with ${st.service}`; }
    el("or").hidden = svc.hidden && el("pk").hidden;
  };
  el("forgot").onclick = () => {
    resetting = true; el("signin").hidden = true; el("pk").hidden = true; el("svc").hidden = true; el("or").hidden = true; el("forgot").hidden = true; el("back").hidden = false;
    el("reset").hidden = false; say(""); go.textContent = "Email me a code";
  };
  el("back").onclick = () => location.reload();
  // The box asks a phone for its number pad, for the code of every day. A recovery code has letters, which that doesn't.
  // Another box takes its place: a phone may keep the keyboard it has for one that's left and entered again at once.
  el("letters").onclick = () => {
    const old = field("code");
    if (old.inputMode === "text") { old.focus(); return; }
    const c = old.cloneNode() as HTMLInputElement;
    c.inputMode = "text"; c.placeholder = "3f9a-0c12-b7e4"; c.value = "";
    old.replaceWith(c); c.focus();
  };

  // A new password ends the connection to the other service: said here, before going on
  const disconnected = (name: string) => {
    el("reset").hidden = true; el("back").hidden = true; el("appq").textContent = "Password changed";
    el("appwhy").textContent = `${name} is disconnected; connect it again if you want to.`;
    el("appask").hidden = false; go.textContent = "Continue";
    go.onclick = async e => { e.preventDefault(); await signedIn(); home(); };
  };

  async function resetStep() {
    say("");
    if (!sent) {
      const r = await postJSON("/api/reset/request"), d = await reply(r);
      if (!r.ok) { say(d.detail || "Couldn't send a code"); return; }
      sent = true;
      el("rsInfo").textContent = d.sent_to ? `A code is on its way to ${d.sent_to}. It works for 15 minutes; check spam if it isn't there in a minute.` : d.message ?? "";
      el("rsStep2").hidden = false; el("rsTwofa").hidden = !d.needs_twofa; go.textContent = "Reset password"; field("rc").focus(); return;
    }
    if (field("rp1").value !== field("rp2").value) { say("The new passwords don't match"); return; }
    const r = await postJSON("/api/reset/finish", { code: field("rc").value, second: field("r2").value.trim() || undefined, password: field("rp1").value, confirm: field("rp2").value });
    const d = await reply(r);
    if (r.ok) { await signedIn(); if (d.disconnected) { disconnected(d.disconnected); return; } home(); return; }
    if (d.needs_twofa) { el("rsTwofa").hidden = false; field("r2").focus(); }
    say(d.detail || "That didn't work");
  }

  // Sign in with a passkey
  ways();
  svc.onclick = () => { keep(back); svc.textContent = `Opening ${service}…`; };      // the NAS asks the service first, which can take a moment
  el("pk").onclick = async () => {
    say("");
    try {
      const s0 = (await (await postJSON("/api/passkeys/login/start")).json()) as { handle: string; options: RequestOptionsJSON }, o = s0.options;
      const publicKey: PublicKeyCredentialRequestOptions = { ...o, challenge: unb64u(o.challenge), allowCredentials: o.allowCredentials?.map(c => ({ ...c, id: unb64u(c.id) })) };
      const c = await navigator.credentials.get({ publicKey }) as PublicKeyCredential | null;
      if (!c) return;
      const r0 = c.response as AuthenticatorAssertionResponse;
      const credential = { id: c.id, rawId: b64u(c.rawId), type: c.type, clientExtensionResults: {}, response: { clientDataJSON: b64u(r0.clientDataJSON),
        authenticatorData: b64u(r0.authenticatorData), signature: b64u(r0.signature), userHandle: r0.userHandle ? b64u(r0.userHandle) : null } };
      const r = await postJSON("/api/passkeys/login/finish", { handle: s0.handle, credential });
      if (r.ok) { await signedIn(); home(); return; }
      say((await reply(r)).detail || "That passkey didn't work");
    } catch (err) { if (!(err instanceof DOMException && err.name === "NotAllowedError")) say("Couldn't use a passkey here"); }
  };

  // An app asked to be let in, and the other service has said who it is: nobody gets in before a yes here
  const no = el<HTMLButtonElement>("appno");
  /** The NAS turned the question down: the ordinary sign-in page, saying why */
  const unask = (why: string) => {
    history.replaceState(null, "", "/login" + back);
    if (why === "off") st.service = null;          // its button was drawn before it was turned off
    for (const id of ["appask", "appno"]) el(id).hidden = true;
    go.hidden = false; go.disabled = false; go.onclick = null; go.textContent = "Sign in";
    el("signin").hidden = false; ways(); say(cameBackSaying(why, service)); field("pw").focus();
  };
  async function answer(allow: boolean, id: string) {
    say(""); go.disabled = true; no.disabled = true;           // once: the NAS takes one answer
    try {
      const r = await fetch("/api/signin/confirm", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ allow, id }), signal: AbortSignal.timeout(30_000) });
      const d = (await r.json().catch(() => ({}))) as Partial<SigninToApp> & Reply;
      if (r.ok && d.app?.startsWith("nasby://signin?")) {
        go.hidden = true; no.hidden = true;
        el("appq").textContent = allow ? "You can go back to the app." : "Cancelled. You can go back to the app.";
        el("appwhy").hidden = true;
        location.href = d.app;
        return;
      }
      if (d.signin) { unask(d.signin); return; }
      say(d.detail || "That didn't work. Go back to the app and start again.");
    } catch { say("Couldn't reach Nasby"); }
    go.disabled = false; no.disabled = false;
  }
  async function askForApp() {
    go.hidden = true;
    for (const id of ["pk", "svc", "or", "forgot"]) el(id).hidden = true;
    let q: SigninQuestion;
    try {
      const r = await fetch("/api/signin/confirm", { signal: AbortSignal.timeout(30_000) });
      const d = (await r.json().catch(() => ({}))) as Partial<SigninQuestion> & Reply;
      if (d.signin) { unask(d.signin); return; }
      if (!r.ok || !d.name) throw new Error(d.detail);
      q = d as SigninQuestion;
    } catch {
      say("Couldn't reach Nasby"); go.hidden = false; go.textContent = "Try again";
      go.onclick = e => { e.preventDefault(); location.replace("/login?signin=app" + back); };
      return;
    }
    el("appq").textContent = `Let the app on this device sign in as ${q.name}?`;
    el("appask").hidden = false; no.hidden = false; go.hidden = false; go.textContent = "Sign in";
    no.onclick = () => void answer(false, q.id);
    go.onclick = e => { e.preventDefault(); void answer(true, q.id); };
  }

  // The question stands in place of the form. What follows still has to run: a question the NAS turns down leaves the form
  if (asking) void askForApp(); else el(creating ? "create" : "signin").hidden = false;
  if (asking) { /* nothing to focus */ }
  else if (creating) { go.textContent = "Create account and continue"; document.title = "Create your account · Nasby"; suggestName(field("on"), field("ol")); field("on").focus(); }
  else if (coding) {                 // the service said who it is: only the two-step code is left
    for (const id of ["namebox", "pk", "svc", "or", "forgot"]) el(id).hidden = true;
    const pwField = field("pw").closest<HTMLElement>(".field"); if (pwField) pwField.hidden = true;
    el("codebox").hidden = false; el("back").hidden = false; go.textContent = "Verify";
    el("codewhy").hidden = false; el("codewhy").textContent = `${service} knows you. Two-step sign-in is on for this account, so Nasby asks for its code too.`;
    field("code").focus();
  } else { field("pw").focus(); say(cameBackSaying(word, service)); }

  async function codeStep() {
    const r = await fetch("/api/signin/code", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: field("code").value.trim() }), signal: AbortSignal.timeout(30_000) });
    const d = await reply(r);
    if (r.ok) {
      if (d.confirm) { location.replace("/login?signin=app" + back); return; }      // an app asked: nobody is signed in yet
      await signedIn(); home(); return;
    }
    if (d.signin) { coding = false; location.replace(`/login?signin=${encodeURIComponent(d.signin)}${back}`); return; }      // start over, saying why
    say(d.detail || "That didn't work");
    if (d.needs_code) { field("code").value = ""; field("code").focus(); }
  }

  // Quick hints while typing. The server checks the same rules (and a list of common passwords).
  const weak = (p: string) => {
    const n = [...p].length;                                   // as the server counts: an emoji is one character, and .length says two
    return n < 12 ? `${12 - n} more character(s)` :
      new Set(p).size < 6 ? "Use more different characters" :
      n < 16 && [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(r => r.test(p)).length < 3 ? "Mix upper and lower case, numbers and symbols, or use 16+ characters" : "";
  };
  field("n1").oninput = () => { el("hint").textContent = weak(field("n1").value) || "Looks good"; };

  el<HTMLFormElement>("f").onsubmit = async e => {
    e.preventDefault(); say("");
    if (coding) { go.disabled = true; try { await codeStep(); } catch { say("Couldn't reach Nasby"); } go.disabled = false; return; }
    if (resetting) { go.disabled = true; try { await resetStep(); } catch { say("Couldn't reach Nasby"); } go.disabled = false; return; }
    let url = "/api/login";
    let body: Record<string, string | undefined> = { password: field("pw").value, code: field("code").value.trim() || undefined, name: field("nm").value.trim() || undefined };
    if (creating) {
      const p1 = field("n1").value, p2 = field("n2").value;
      if (!field("on").value.trim()) { say("Fill in your name"); field("on").focus(); return; }
      if (!field("ol").value.trim()) { say("Fill in the name you'll sign in with"); field("ol").focus(); return; }
      if (weak(p1)) { say(weak(p1)); return; }
      if (p1 !== p2) { say("The passwords don't match"); return; }
      url = "/api/setup/password"; body = { password: p1, confirm: p2, name: field("on").value, login: field("ol").value, email: field("oe").value };
    }
    go.disabled = true;
    try {
      const r = await postJSON(url, body);
      if (r.ok) { await signedIn(); if (creating) location.href = "/#/setup"; else home(); return; }
      const d = await reply(r), m = d.detail || (r.status === 401 ? "Wrong password" : "Something went wrong");
      if (d.needs_code) {          // the password was right: now the second step
        const first = el("codebox").hidden;
        el("codebox").hidden = false;
        for (const id of ["pk", "svc", "or"]) el(id).hidden = true;        // one way in has been begun
        const pwField = field("pw").closest<HTMLElement>(".field"); if (pwField) pwField.hidden = true;
        field("code").focus(); go.textContent = "Verify"; go.disabled = false;
        if (first) return;           // just asking for the code, not an error yet
      }
      if (r.status === 409) { location.reload(); return; }
      say(m);
    } catch { say("Couldn't reach Nasby"); }
    go.disabled = false;
  };
})();
