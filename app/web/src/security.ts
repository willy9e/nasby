import type { ShareCount, ShareStats } from "./api-types";
import type { SettingKey } from "./settings-types";
import type { ActivityState, OffsiteState, PasskeyState, ResetSetup, SecurityState, ShareTarget } from "./state";
import type { Actions, B64, CfgCount, ConfigPlan, CreationOptionsJSON, Reach, Share, SettingsState, ShareAddress, ShareCheck } from "./types";
import { hasAddon } from "./addons";
import { b64u, unb64u } from "./b64";
import { $, $maybe, api, errText, esc, fmtBytes, fmtDate, fmtDateTime, fmtTime, guard, icon, need, noAnswer, toast } from "./dom";
import { go, isOwner, parseHash, renderNav, runsIt } from "./router";
import { mailSteps } from "./mail-guide";
import { followOffsite } from "./offfiles";
import { V, WZ, drawPart, settle, saveSettings, typedSince, viewSettings, wzCollect } from "./settings";
import { signedOut, toSignIn } from "./signed-out";
import { S, sameAddress } from "./state";
import { saveDrivesIfChanged } from "./storage";

export const ACT_KINDS: [kinds: string, label: string][] = [["", "Everything"], ["signin,signin_failed,signout", "Sign-ins"], ["signin_failed", "Failed sign-ins"], ["security", "Security changes"],
  ["download", "Files opened"], ["edit", "Edits"], ["move", "Moves"], ["delete", "Deletions"], ["settings", "Settings"], ["system", "Updates & backups"]];

export const ACT_LABEL: Record<string, string> = { signin: "Signed in", signin_failed: "Failed sign-in", signout: "Signed out", security: "Security", download: "Opened", edit: "Edited", move: "Moved", delete: "Deleted", settings: "Settings", system: "System" };

export const actURL = () => `/api/activity?kind=${encodeURIComponent(S.act.kind)}&q=${encodeURIComponent(S.act.q)}&limit=100&offset=${S.act.offset}`;

export function actHTML() {
  const d = S.act.d || { rows: [], total: 0, failed_7d: 0 };
  return `<div id="actbox">${d.failed_7d ? `<p class="small warn-note">${d.failed_7d} failed sign-in${d.failed_7d === 1 ? "" : "s"} in the last 7 days. <a href="javascript:void 0" data-act="actFails">Show them</a></p>` : ""}
    <div class="toolbar"><select data-act="actKind" aria-label="Show">${ACT_KINDS.map(([k, l]) => `<option value="${k}" ${k === S.act.kind ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input type="search" data-act="actQ" aria-label="Filter by file, address or browser" placeholder="Filter by file, address or browser" value="${esc(S.act.q)}" maxlength="200" style="flex:1 1 220px;max-width:360px">
      <span class="muted small right">${d.total.toLocaleString()} event${d.total === 1 ? "" : "s"} · kept for a year</span></div>
    ${d.rows.length ? `<div class="card tablewrap acttab"><table class="small">${d.rows.map(r => `<tr class="${r.kind === "signin_failed" ? "bad" : ""}"><td class="nowrap">${fmtDateTime(r.at)}</td>
      <td><span class="chip ${r.kind === "signin_failed" ? "due over" : ""}">${ACT_LABEL[r.kind] || esc(r.kind)}</span></td><td class="wrap">${esc(r.detail)}</td><td class="muted nowrap">${esc(r.agent || "")}<br>${esc(r.ip || "")}</td></tr>`).join("")}</table></div>
      ${d.total > d.rows.length ? `<div class="row" style="justify-content:center"><button class="sm" data-act="actMore">Show older</button></div>` : ""}`
      : `<div class="empty small">Nothing yet.</div>`}</div>`;
}

/** Goes up each time the log is asked for anew, as Review's lists are (rvAsked in review.ts): two filters set one after the
 *  other ask twice, and the answer that came last was shown, which may be the first one's */
let actAsked = 0;
/** The one of them that's on the page: what "Show older" adds to */
let actShown = 0;

export async function actReload(more = false) {
  if (actShown !== actAsked) more = false;         // while another list is on its way "Show older" still stands under the one before it: that other one is asked for then
  const from = S.act.offset = more ? S.act.d?.rows.length ?? 0 : 0, n = more ? actAsked : ++actAsked, d = await api<NonNullable<ActivityState["d"]>>(actURL());
  if (n !== actAsked) return;
  if (more && S.act.d?.rows.length !== from) return;            // pressed twice: they're there already
  actShown = n;
  S.act.d = more ? { ...d, rows: [...(S.act.d?.rows ?? []), ...d.rows] } : d;
  const b = $("#actbox"); if (b) b.outerHTML = actHTML();
}

/** The newest of them for a page of Settings that's being drawn, with the filter as it stands */
export async function actLoad() {
  const act = S.act = { ...S.act, offset: 0 }, n = ++actAsked, d = await api<NonNullable<ActivityState["d"]>>(actURL());
  if (n === actAsked) { act.d = d; actShown = n; }          // else the filter was changed meanwhile, and that one's answer is on its way or here
}

/** The browsers signed in, as they are now */
export async function secReload() { S.sec = await api<SecurityState>("/api/security"); drawPart("sessions", need(WZ["sessions"])); }

/** Asks for the password again before something that matters, in a box that hides the letters and that a password
 *  manager can fill in. Gives the password, or null when the person backs out (Cancel, Escape, a click beside the box). */
export function askPassword(why: string): Promise<string | null> {
  return new Promise(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" style="max-width:440px"><h3 style="margin-top:0;overflow-wrap:anywhere">${esc(why)}</h3>
      <div class="field"><label>Your Nasby password, to be sure it's you</label><input name="p" type="password" autocomplete="current-password" required></div>
      <div class="row" style="justify-content:flex-end"><button type="button" data-m="x">Cancel</button><button class="primary">Continue</button></div></form>`;
    const done = (pw: string | null) => { document.removeEventListener("keydown", key, true); bg.remove(); res(pw); };
    // Escape is caught here, ahead of the page's own (events.ts), which would take the box away and leave the question unanswered
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); done(null); } };
    document.addEventListener("keydown", key, true);
    $<HTMLFormElement>("form", bg).onsubmit = e => { e.preventDefault(); done($<HTMLInputElement>("input", bg).value); };
    bg.onclick = e => { if (e.target === bg || (e.target as HTMLElement).dataset.m) done(null); };
    document.body.appendChild(bg); $<HTMLInputElement>("input", bg).focus();
  });
}

export function showCodes(codes: string[]) {
  const bg = document.createElement("div"); bg.className = "modal-bg"; bg.dataset.once = "";      // Back doesn't take it away (main.ts)
  bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Save your recovery codes</h3>
    <p class="small muted">If you lose your phone, each of these lets you sign in once. Keep them somewhere safe, like your password manager. They won't be shown again.</p>
    <pre class="codes">${codes.map(esc).join("\n")}</pre>
    <div class="row" style="justify-content:flex-end"><button data-act="copyText" data-v="${esc(codes.join("\n"))}">Copy</button><button class="primary" data-act="closeModal">I've saved them</button></div></div>`;
  document.body.appendChild(bg);
}

/** A new or used passkey, as JSON the server can check (a registration or a sign-in, whichever the browser made) */
export function credJSON(c: PublicKeyCredential) {
  const r = c.response as AuthenticatorResponse & Partial<AuthenticatorAttestationResponse & AuthenticatorAssertionResponse>;
  const response: Record<string, B64 | string[]> = { clientDataJSON: b64u(r.clientDataJSON) };
  if (r.attestationObject) { response.attestationObject = b64u(r.attestationObject); if (r.getTransports) response.transports = r.getTransports(); }
  if (r.authenticatorData && r.signature) { response.authenticatorData = b64u(r.authenticatorData); response.signature = b64u(r.signature); if (r.userHandle) response.userHandle = b64u(r.userHandle); }
  return { id: c.id, rawId: b64u(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults ? c.getClientExtensionResults() : {}, response,
    ...(c.authenticatorAttachment ? { authenticatorAttachment: c.authenticatorAttachment } : {}) };
}

export function passkeysHTML() {
  const p: Pick<PasskeyState, "passkeys"> & Partial<PasskeyState> = S.pk || { passkeys: [] };
  const list = p.passkeys.length ? `<div class="list">${p.passkeys.map(k => `<div class="it"><div class="grow"><div class="name">${esc(k.name || "Passkey")}</div>
      <div class="path">for ${esc(k.rp_id)} · added ${fmtDate(k.created_at)}${k.last_used ? ` · last used ${fmtDate(k.last_used)}` : ""}</div></div>
      <button class="sm" data-act="pkRemove" data-id="${k.id}">Remove</button></div>`).join("")}</div>` : "";
  return `<div id="pkbox"><p class="small muted">Sign in with Face ID, Touch ID, Windows Hello or a security key instead of typing your password. A passkey also stands in for the two-step code.</p>
    ${list}${p.usable ? `<button class="primary sm" data-act="pkAdd" style="margin-top:10px">Add a passkey on this device</button>`
      : `<div class="card note small">Passkeys need Nasby on an <b>https</b> address with a name. You're on <code>${esc(location.host)}</code>. ${runsIt() ? 'The <a href="#/addons">Remote access add-on</a> gives Nasby one through Tailscale; open that address, then add a passkey there.' : "The owner can give it one with the Remote access add-on. Open that address then, and add a passkey there."} <a href="https://github.com/willy9e/nasby#away-from-home" target="_blank" rel="noopener">More about it</a></div>`}</div>`;
}

export async function pkReload() { S.pk = await api<PasskeyState>("/api/passkeys"); const b = $("#pkbox"); if (b) b.outerHTML = passkeysHTML(); }

// "Send with" on the card for sending email: Cloudflare's server, port and user name are always these, so they aren't asked for.
// It isn't a setting. What was chosen counts until the settings are loaded again; then it's by the server that is saved.
const CF_HOST = "smtp.mx.cloudflare.net";
let rsVia: { st: typeof S.st; cf: boolean } | null = null;
const viaCloudflare = () => rsVia?.st === S.st ? !!rsVia?.cf : V("smtp_host") === CF_HOST;

/** Another choice draws the card again. What's typed for the one account isn't carried into the other's boxes */
export function rsChoose(via: string) {
  rsVia = { st: S.st, cf: via === "cloudflare" };
  settle('[data-k^="smtp_"]');
  drawPart("reset", resetHTML);
}

/** Before a save of the card for sending email. On Cloudflare there has to be an address to send from, and a token unless its own is
 *  saved already. Leaving Cloudflare with no password typed takes the token away: kept, it would be sent to the other server */
export function readySending(vals: ReturnType<typeof wzCollect>) {
  const via = $maybe<HTMLSelectElement>("#wz #rsVia")?.value;
  if (via === undefined) return;
  if (via !== "cloudflare") {
    if (V("smtp_host") === CF_HOST && !vals.smtp_password) vals.smtp_password = "__clear__";
    return;
  }
  const refuse = (k: string, why: string) => { $(`#wz [data-k="${k}"]`).focus(); throw new Error(why); };
  if (!/\S@\S/.test(String(vals.smtp_from ?? ""))) refuse("smtp_from", "Type the address to send from, like nasby@yourdomain.com");
  if (V("smtp_host") !== CF_HOST && !String(vals.smtp_password ?? "").trim()) refuse("smtp_password", "Paste the API token from Cloudflare");
}

export function resetHTML() {
  const r: Partial<ResetSetup> = S.rs || {}, sm: Partial<ResetSetup["smtp"]> = r.smtp || {};
  const saved = V("smtp_password").set, cf = viaCloudflare(), savedCF = V("smtp_host") === CF_HOST;
  // With Cloudflare saved, the boxes for any other account start empty: its values aren't theirs
  const was = <T>(v: T) => savedCF ? undefined : v;
  // The guide is open until Cloudflare is the saved account. Drawn again while somebody's here, it stays as they left it
  const drawn = $maybe<HTMLDetailsElement>("#mailGuide"), guideOpen = drawn?.dataset.saved === String(savedCF) ? drawn.open : !savedCF;
  // While no address is set, the box begins with the owner's own, the one they gave as theirs "for resetting your password"
  return `<div id="rsbox"><p class="small muted">If you forget your password, "Forgot password?" on the sign-in page emails a one-time code to the address below. ${r.twofa ? "Because two-step sign-in is on, a reset also needs your authenticator app or a recovery code." : "Turn on two-step sign-in too: then someone who gets into your email still can't reset it."} Every browser is signed out after a reset, and you're told by email${S.cfg.alerts ? " and on your phone" : ""}.</p>
    <div class="card" style="padding:14px 16px;margin-bottom:12px"><b class="small">Sending email</b>
      <div class="field" style="margin-top:8px"><label>Send with</label><select id="rsVia" data-act="rsVia"><option value="" ${cf ? "" : "selected"}>Any email account</option>
        <option value="cloudflare" ${cf ? "selected" : ""}>Cloudflare, from your own domain</option></select></div>
      ${cf ? `<p class="small muted" style="margin:4px 0 10px">Sends from your own domain. On Cloudflare's free plan, it only sends to addresses you've confirmed there.</p>
      <details id="mailGuide" data-saved="${savedCF}" style="margin-bottom:10px"${guideOpen ? " open" : ""}><summary class="small">How to set it up at Cloudflare</summary>${mailSteps()}</details>
      <input type="hidden" data-k="smtp_host" value="${CF_HOST}"><input type="hidden" data-k="smtp_port" value="465"><input type="hidden" data-k="smtp_user" value="api_token">
      <div class="field"><label>API token</label><input type="password" data-k="smtp_password" autocomplete="off" placeholder="${saved && savedCF ? "Saved. Leave blank to keep it" : "Paste it here"}"></div>
      <div class="field"><label>Send from (an address at your domain)</label><input data-k="smtp_from" value="${esc(V("smtp_from") || "")}" placeholder="nasby@yourdomain.com"></div>`
      : `<p class="small muted" style="margin:4px 0 10px">Any email account can send the codes. Gmail, iCloud and Outlook need an <i>app password</i>, not your normal one.${V("mail_user") ? " Blank fields use your email-import account." : ""}</p>
      <div class="grid2"><div class="field"><label>Server</label><input data-k="smtp_host" value="${esc(was(V("smtp_host")) || "")}" placeholder="${esc(was(sm.host) || "smtp.gmail.com")}"></div>
        <div class="field"><label>Port</label><input data-k="smtp_port" value="${esc(was(V("smtp_port")) || 587)}" placeholder="587"></div></div>
      <div class="grid2"><div class="field"><label>User name</label><input data-k="smtp_user" value="${esc(was(V("smtp_user")) || "")}" placeholder="${esc(was(sm.user) || "you@gmail.com")}" autocomplete="off"></div>
        <div class="field"><label>App password</label><input type="password" data-k="smtp_password" autocomplete="off" placeholder="${savedCF ? (V("mail_user") ? "Using the email-import password" : "Paste it here") : saved ? "Saved. Leave blank to keep it" : r.can_send ? "Using the email-import password" : "Paste it here"}"></div></div>
      <div class="field"><label>Send as (optional)</label><input data-k="smtp_from" value="${esc(was(V("smtp_from")) || "")}" placeholder="${esc(was(sm.from) || "same as the user name")}"></div>`}
      <button class="sm" data-act="wzSave">Save</button></div>
    ${r.email ? `<p><span class="chip">On</span> Reset codes go to <b>${esc(r.email)}</b>. <a href="javascript:void 0" data-act="rsRemove">Turn off</a></p>` : ""}
    <div class="field"><label>${r.email ? "Use a different address" : "Recovery email address"}</label><div class="row"><input id="rsEmail" type="email" placeholder="you@example.com" value="${esc(r.pending || (r.email ? "" : S.cfg.me?.email ?? ""))}" autocomplete="email">
      <button class="sm ${r.email ? "" : "primary"}" data-act="rsSend" ${r.can_send ? "" : "disabled title='Set up sending email first'"}>Send a confirmation code</button></div>
      <div class="small muted" style="margin-top:4px">Pick one only you can read, ideally not the same account Nasby sends from.</div></div>
    <div id="rsConfirm" ${r.pending ? "" : "hidden"} class="field"><label>Code from that email</label><div class="row"><input id="rsCode" inputmode="numeric" maxlength="12" placeholder="1234 5678" autocomplete="one-time-code"><button class="primary sm" data-act="rsConfirm">Confirm</button></div></div></div>`;
}

/** Password reset by email, as it stands now. The address and the code have gone to the NAS; what's typed for sending email stays until it's saved. */
export async function rsReload() { S.rs = await api<ResetSetup>("/api/reset/setup"); settle("#rsEmail, #rsCode"); drawPart("reset", resetHTML); }

/** The links whose details are open, and what the NAS said of each: its numbers, or why they didn't come. Kept here, so a list that's drawn again stays as it was */
const openLinks = new Set<number>(), linkStats = new Map<number, ShareStats | string>();

const counted = (n: number, one: string) => `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`;

const regions = (() => { try { return new Intl.DisplayNames(["en"], { type: "region" }); } catch { return null; } })();
const country = (code: string) => { try { return regions?.of(code) || code; } catch { return code; } };
/** Where somebody was: "-" is the person's own network, and an empty code a place nothing is known of */
const placeName = (code: string, city: string) => code === "-" ? "Your own network" : !code ? "Not known" : city ? `${city}, ${country(code)}` : country(code);

function daysHTML(days: ShareStats["days"], sent: number) {
  const most = days.reduce<ShareStats["days"][number] | undefined>((a, d) => d.opens + d.downloads > (a ? a.opens + a.downloads : 0) ? d : a, undefined);
  const max = most ? most.opens + most.downloads : 1;
  const bar = (n: number, cls: string) => n > 0 ? `<i class="${cls}" style="height:${(n / max * 100).toFixed(1)}%"></i>` : "";
  return `<div><div class="lkleg"><span>Last 14 days</span><span><b class="sw o"></b>Opens</span><span><b class="sw d"></b>Downloads</span><span class="lksent">${fmtBytes(sent)} sent</span></div>
    <div class="lkbars" role="img" aria-label="${esc(most ? `Opens and downloads per day, most on ${fmtDate(most.day)}` : "No opens or downloads in the last 14 days")}">${days.map(d => `<div>${bar(d.opens, "o")}${bar(d.downloads, "d")}</div>`).join("")}</div>
    <div class="lkends"><span>${esc(fmtDate(days[0]?.day))}</span><span>${esc(fmtDate(days[days.length - 1]?.day))}</span></div></div>`;
}

function listHTML(title: string, rows: ShareCount[], name: (r: ShareCount) => string) {
  return rows.length ? `<div><div class="lkt">${title}</div>${rows.map(r => { const n = esc(name(r)); return `<div class="lkr"><span title="${n}">${n}</span><span class="muted">${r.n.toLocaleString()}</span></div>`; }).join("")}</div>` : "";
}

/** "Last opened today at 09:12 from Germany. 6 previews made by chat apps aren't counted." */
function lastSays({ last, previews }: ShareStats) {
  const said: string[] = [];
  if (last) {
    const at = new Date(last.at), yesterday = new Date(); yesterday.setDate(yesterday.getDate() - 1);
    const day = at.toDateString() === new Date().toDateString() ? "today" : at.toDateString() === yesterday.toDateString() ? "yesterday" : `on ${fmtDate(at)}`;
    const from = last.code === "-" ? "your own network" : last.code ? placeName(last.code, last.name) : "";
    said.push(`Last opened ${day} at ${fmtTime(at)}${from ? ` from ${from}` : ""}.`);
  }
  if (previews) said.push(previews === 1 ? "1 preview made by a chat app isn't counted." : `${previews.toLocaleString()} previews made by chat apps aren't counted.`);
  return said.join(" ");
}

function statsHTML(x: Share) {
  const s = linkStats.get(x.id);
  if (s === undefined) return `<div class="small muted">Loading…</div>`;
  if (typeof s === "string") return `<div class="row wrap"><span class="small err">Couldn't load this link's numbers. ${esc(s)}</span><button class="sm" data-act="linkRetry" data-id="${x.id}">Retry</button></div>`;
  const days = s.days ?? [];
  if (!s.last && !x.views && !x.downloads && !days.some(d => d.opens || d.downloads)) return `<div class="small muted">Nobody has opened it yet.</div>`;
  const other = (r: ShareCount) => r.rest ? "Others" : r.name;
  const lists = listHTML("Where", s.where ?? [], r => r.rest ? "Elsewhere" : placeName(r.code ?? "", r.name)) + listHTML("Came from", s.came ?? [], other)
    + listHTML("Opened on", s.device ?? [], other) + listHTML("Most downloaded", s.files ?? [], other);
  const says = lastSays(s);
  return daysHTML(days, s.sent) + (lists ? `<div class="lkcols">${lists}</div>` : "") + (says ? `<div class="lksays">${esc(says)}</div>` : "");
}

function drawStats(id: number) {
  const box = $maybe(`#lkd-${id}`), x = S.links.find(l => l.id === id);
  if (box && x) box.innerHTML = statsHTML(x);
}

async function loadStats(id: number) {
  try { linkStats.set(id, await api<ShareStats>(`/api/shares/${id}/stats`)); }
  catch (e) { linkStats.set(id, errText(e)); }
  drawStats(id);
}

/** The list has just been asked for anew: so are the numbers of the rows that are open */
export const freshLinkStats = () => { for (const id of openLinks) void loadStats(id); };

/** The line under a link's name */
function linkLine(x: Share) {
  const till = x.live ? (x.expires_at ? `until ${fmtDate(x.expires_at)}` : "no end date") : x.revoked_at ? `turned off ${fmtDate(x.revoked_at)}` : `ended ${fmtDate(x.expires_at)}`;
  // downloads is null for a link made before they and visitors were counted: it says what it always said, until one is
  const used = x.visitors === undefined || x.downloads == null ? [`opened ${x.views} time${x.views === 1 ? "" : "s"}`]
    : [counted(x.views, "open"), x.downloads ? counted(x.downloads, "download") : x.downloads === 0 && x.download ? "never downloaded" : "", counted(x.visitors, "visitor")];
  return [till, ...used, x.download ? "" : "view only", x.created_by ? `by ${esc(x.created_by)}` : ""].filter(Boolean).join(" · ");
}

const ONLINE_SENDS = "This sends the internet address of everyone who opens a link to ipwho.is, a lookup service outside your network. Nothing else is sent: no file names, no link, nothing about you.";

/** What's set for all links: only for whoever may change settings */
function linkSetHTML() {
  if (!shAddr?.can_set) return "";
  const online = V("share_place") === "online", keep = Number(V("share_visit_days")) || 90;
  const days = [...new Set([30, 90, 180, 365, keep])].sort((a, b) => a - b);
  const place = (v: string, label: string) => { const on = online === (v === "online"); return `<button class="${on ? "on" : ""}" aria-pressed="${on}" data-act="linkPlace" data-v="${v}">${label}</button>`; };
  return `<div class="lkset"><div class="lkopt"><div><b>Where visitors are</b><div class="small muted">${online ? "The city, from ipwho.is, a lookup service on the internet." : "The country, from a list inside Nasby. Nothing leaves your network."}</div></div>
      <div class="seg" role="group" aria-label="Where visitors are">${place("list", "Country")}${place("online", "City, looked up online")}</div></div>
    ${online ? `<div class="warn-note small">${ONLINE_SENDS} Switch back to Country and it stops at once.</div>` : ""}
    <div class="lkopt lkkeep"><div><b>Keep visitor details</b><div class="small muted">Addresses are stored shortened. The totals stay after the details are gone.</div></div>
      <select data-act="linkKeep" aria-label="Keep visitor details">${days.map(d => `<option value="${d}" ${d === keep ? "selected" : ""}>${d} days</option>`).join("")}</select></div></div>`;
}

export function linksHTML(list: Share[], compact: boolean) {
  const live = list.filter(x => x.live), old = list.filter(x => !x.live);
  // A row from a NAS that counts only opens has no details to open
  const row = (x: Share) => {
    const has = x.visitors !== undefined, open = has && openLinks.has(x.id);
    const name = `${icon(x.is_dir ? "folder" : "link")}<span class="grow"><span class="lkname">${esc(x.path.split("/").pop())}${x.note ? ` <span class="muted small">· ${esc(x.note)}</span>` : ""}</span>
      <span class="lkline">${linkLine(x)}${compact ? "" : ` · <code>${esc(x.path)}</code>`}</span>${x.stopped ? `<span class="lkline err">${esc(x.stopped)}</span>` : ""}</span>`;
    return `<div class="lk"><div class="lkrow">${has ? `<button class="lkhead" data-act="linkOpen" data-id="${x.id}" aria-expanded="${open}" aria-controls="lkd-${x.id}">${name}</button>` : `<div class="lkhead">${name}</div>`}
      ${x.url ? `<button class="sm" data-act="copyText" data-v="${esc(x.url)}">Copy link</button>` : ""}${x.live ? `<button class="sm" data-act="linkEnd" data-id="${x.id}">Turn off</button>` : ""}</div>
      ${has ? `<div class="lkd" id="lkd-${x.id}"${open ? "" : " hidden"}>${open ? statsHTML(x) : ""}</div>` : ""}</div>`;
  };
  const sum = (k: "opens30" | "downloads30") => list.reduce((n, x) => n + (x[k] ?? 0), 0);
  const total = !compact && list.some(x => x.opens30 !== undefined) ? `<p class="small muted">${live.length.toLocaleString()} on · ${counted(sum("opens30"), "open")} and ${counted(sum("downloads30"), "download")} in the last 30 days</p>` : "";
  const shown = old.slice(0, 50);
  const ended = old.length && !compact ? `<details class="lkold"${shown.some(x => openLinks.has(x.id)) ? " open" : ""}><summary class="small muted">${old.length} ended</summary>${shown.map(row).join("")}</details>` : "";
  const inside = (live.length || compact ? "" : `<div class="lknone muted small">No links yet.</div>`) + live.map(row).join("") + ended + (compact ? "" : linkSetHTML());
  return `<div id="linkbox">${compact ? "" : `<p class="small muted">Links that open one file or folder without signing in. Make one from a file's details (Share a link…) or from a folder in Browse. Anyone with the link can see what it points to until it ends.</p>`}
    ${total}${inside ? `<div class="lkbox">${inside}</div>` : ""}</div>`;
}

/** The list and what's set under it, drawn again. The ended ones stay open if they were */
function drawLinks() {
  const box = $maybe("#linkbox"); if (!box) return;
  const was = !!$maybe<HTMLDetailsElement>(".lkold", box)?.open;
  box.outerHTML = linksHTML(S.links, false);
  const now = $maybe<HTMLDetailsElement>("#linkbox .lkold"); if (now && was) now.open = true;
}

/** Saves one of the two settings under the list, at once. Not through saveSettings, which takes whatever else is typed on the page for saved */
async function saveLinkSetting(body: { share_place: "list" | "online" } | { share_visit_days: number }) {
  try { S.st = await api<SettingsState>("/api/settings", { method: "PUT", body }); toast("Saved"); }
  finally { drawLinks(); }                          // also when refused: the choice goes back to what's saved
}

export const keepVisits = (days: string) => guard(() => saveLinkSetting({ share_visit_days: Number(days) }));

/** Who can open a link, and for one that few can, what to do about it */
export function reachHTML(reach: Reach, canSet: boolean) {
  if (reach === "public") return `<p class="small">Anyone with the link can open it.</p>`;
  return `<div class="warn-note small" style="margin:10px 0">Only people on your Tailscale or home network can open it. ${canSet
    ? `<a class="btn sm" href="#/${hasAddon("remote") ? "remote" : "addons"}" data-act="closeModal">Set up a public address</a>` : "Ask the owner for a public address."}</div>`;
}

/** Says it in a box before the link is made. A link made meanwhile has said its own, which stays */
export async function sayReach(where: HTMLElement) {
  const a = await api<ShareAddress>("/api/shares/address").catch(() => null);
  if (a && !where.dataset.made) where.innerHTML = reachHTML(a.reach, a.can_set);
}

/** The same once the link is made, by what the NAS says of that link */
export function madeReach(where: HTMLElement, reach: Reach | undefined) {
  if (!reach) return;
  where.dataset.made = "1"; where.innerHTML = reachHTML(reach, isOwner());
}

let shAddr: ShareAddress | null = null;
export const loadShareAddress = async () => { shAddr = await api<ShareAddress>("/api/shares/address").catch(() => null); };

const BY = { typed: "You typed this one.", cloudflare: "It's your Cloudflare tunnel's.", pangolin: "It's the one you have at Pangolin.", "": "" };
const checkHTML = (c: ShareCheck) => `<p class="small ${c.state === "links" ? "" : "warn-note"}">${esc(c.said)} <span class="muted">Tested ${fmtDateTime(c.at)}.</span></p>`;

export function shareAddressHTML() {
  const a = shAddr; if (!a) return "";
  return `<div id="shaddr" style="margin-bottom:18px"><b class="small">Address for shared links</b>
    <p class="small" style="margin:4px 0;overflow-wrap:anywhere">${a.url && a.by ? `<code>${esc(a.url)}</code> ${BY[a.by]}` : "None of their own yet, so links use the address you open Nasby at."}</p>
    ${reachHTML(a.reach, a.can_set)}
    ${a.can_set ? `<div class="field"><label for="shurl">Your own address (optional)</label><input id="shurl" data-k="share_url" value="${esc(V("share_url") || "")}" placeholder="https://share.example.com" autocomplete="off" spellcheck="false"></div>
    <div class="row wrap"><button class="sm" data-act="shSave">Save</button><button class="sm" data-act="shTest">Test it</button></div>${a.check ? checkHTML(a.check) : ""}` : ""}</div>`;
}

/** Saves what's typed, when it differs, and draws the part again */
async function saveShareAddress() {
  const typed = $<HTMLInputElement>("#shurl").value.trim();
  if (typed !== (V("share_url") || "")) await saveSettings({ share_url: typed });
  settle("#shurl");
  await loadShareAddress();
}

export function shareDialog(target: ShareTarget) {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Share ${esc(target.label)}</h3>
    <p class="small muted">The link shows ${target.path ? "the files in this folder (and its folders)" : "this file"} without signing in, until it ends. ${runsIt() ? "You" : "The owner"} can turn it off any time in Settings → Sharing.</p>
    <div id="shWho"></div>
    <div class="grid2"><div class="field"><label>Link works for</label><select id="shDays"><option value="1">1 day</option><option value="7" selected>7 days</option><option value="30">30 days</option><option value="365">1 year</option>${runsIt() ? `<option value="">No end date</option>` : ""}</select></div>
      <div class="field"><label>They can</label><select id="shDl"><option value="1">View and download</option><option value="0">View only</option></select></div></div>
    <div class="field"><label>Note for them (optional)</label><input id="shNote" maxlength="200" placeholder="Receipts for the driveway job"></div>
    <div id="shOut"></div>
    <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Close</button><button class="primary" data-act="shMake">Make link</button></div></div>`;
  S.shTarget = target; document.body.appendChild(bg);
  void sayReach($("#shWho", bg));
}



/** How the newest backup's copy stands. Drawn again by itself while it's on its way (followOffsite) */
export function sendingHTML() {
  const st = S.off?.status;
  return `<div id="offst">${st ? `<div class="card note small ${st.state === "failed" ? "bad" : ""}" style="margin-bottom:12px">${st.state === "done" ? "✓ " : st.state === "failed" ? "✕ " : "… "}${esc(st.message)} · ${fmtDateTime(st.at)}${st.kept ? ` · ${st.kept} kept there` : ""}</div>` : ""}</div>`;
}

export function offsiteHTML() {
  const o: Partial<OffsiteState> = S.off || {}, k = V("offsite_kind") || "";
  const sec = (key: "offsite_secret" | "offsite_passphrase", lbl: string, ph: string) => `<div class="field"><label>${lbl}</label><input type="password" data-k="${key}" autocomplete="off" placeholder="${V(key).set ? "Saved. Leave blank to keep it" : ph}"></div>`;
  const txt = (key: SettingKey, lbl: string, ph: string, extra = "") => `<div class="field"><label>${lbl}</label><input data-k="${key}" value="${esc(V(key) ?? "")}" placeholder="${ph}" ${extra}></div>`;
  return `<div id="offbox"><p class="small muted">Also send each night's backup somewhere that isn't this NAS, so a fire, theft or a failed array doesn't take the backups with it. Everything is encrypted with your passphrase before it leaves, so the storage company can't read it.</p>
    ${sendingHTML()}
    <div class="field"><label>Send backups to</label><select data-k="offsite_kind" data-act="offKind"><option value="" ${!k ? "selected" : ""}>Nowhere (off)</option>
      <option value="s3" ${k === "s3" ? "selected" : ""}>${esc(o.kinds ? o.kinds.s3 : "S3")}</option><option value="sftp" ${k === "sftp" ? "selected" : ""}>${esc(o.kinds ? o.kinds.sftp : "SFTP")}</option></select></div>
    <div ${k === "s3" ? "" : "hidden"} id="offS3" data-by="offsite_kind"><div class="grid2">${txt("offsite_endpoint", "Endpoint", "s3.us-west-004.backblazeb2.com")}${txt("offsite_region", "Region (if it asks)", "us-west-004")}</div>
      <div class="grid2">${txt("offsite_bucket", "Bucket", "my-nasby-backups")}${txt("offsite_path", "Folder in the bucket", "nasby")}</div>
      <div class="grid2">${txt("offsite_key_id", "Key ID", "keyID / access key", 'autocomplete="off"')}${sec("offsite_secret", "Secret key", "applicationKey / secret")}</div>
      <p class="small muted">Make a bucket just for this, and a key that can only reach that bucket.</p></div>
    <div ${k === "sftp" ? "" : "hidden"} id="offSftp" data-by="offsite_kind"><div class="grid2">${txt("offsite_host", "Computer or NAS", "parents-nas.tailnet.ts.net")}${txt("offsite_port", "Port", "22")}</div>
      <div class="grid2">${txt("offsite_user", "User name", "backup")}${k === "sftp" ? sec("offsite_secret", "Password", "its SFTP password") : ""}</div>
      ${k === "sftp" ? txt("offsite_path", "Folder there", "nasby-backups") : ""}<p class="small muted">Another NAS at a friend's or family member's house works well, reached over Tailscale.</p></div>
    <div ${k ? "" : "hidden"} id="offCommon" data-by="offsite_kind"><div class="grid2">${sec("offsite_passphrase", "Encryption passphrase (10+ characters)", "Keep it in your password manager")}${txt("offsite_keep", "Copies to keep there", "14", 'type="number" min="1" max="365"')}</div>
      <div class="card note small">Without the passphrase, the copies can't be opened, by anyone, you included. Save it in your password manager now.</div></div>
    <div class="row wrap" style="margin-top:12px"><button class="primary sm" data-act="wzSave">Save</button>${o.configured ? `<button class="sm" data-act="offTest">Test it</button><button class="sm" data-act="offSend">Send the newest backup now</button>` : ""}</div></div>`;
}

export const CFG_LABEL: Record<string, string> = { settings: "Settings", rules: "Filing rules", saved_searches: "Saved searches", properties: "Properties", playlists: "Playlists", review_views: "Review views", play_positions: "Places in audiobooks and podcasts", locked_folders: "Locked folders" };

/** This browser's own choices (theme, layout…), which a settings file carries too */
export const browserPrefs = () => { const o: Record<string, string> = {}; try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k?.startsWith("nasby.")) o[k] = localStorage.getItem(k) ?? ""; } } catch { } return o; };

/** Goes up each time the NAS is asked what a settings file would do: for another file, for "Add" or "Replace". "Load it" loads the
 *  file picked last, the way that's ticked: only what was answered for that is shown, and nothing once it was cancelled */
let cfgAsked = 0;

export async function cfgPreview() {
  const box = $("#cfgPlan"), c = S.cfgFile, n = ++cfgAsked, late = () => n !== cfgAsked || S.cfgFile !== c; if (!box || !c) return;
  const body = { file: c.text, replace: c.replace, passphrase: c.phrase || undefined };
  let p: ConfigPlan;
  try { p = await api<ConfigPlan>("/api/config-backup/preview", { method: "POST", body }); }
  catch (e) { if (late()) return; box.innerHTML = `<div class="err small" style="margin-top:12px">${esc(errText(e))}</div>`; if (c.phrase) { c.phrase = ""; } return; }
  if (late()) return;
  c.plan = p;
  // Replace takes away what's here of a kind (v.here says how many), also when the file has none to put in its place
  const theHere = (n: number) => n === 1 ? "the one here" : `the ${n.toLocaleString()} here`;
  const row = (k: string, v: (CfgCount & Partial<ConfigPlan["settings"]>) | undefined) => v && (v.in_file || v.here || k === "settings") ? `<tr><td>${CFG_LABEL[k]}</td><td class="num">${v.in_file ?? ""}</td><td class="muted">${k === "settings" ? (v.in_file ? ((v.change ?? []).length ? `${v.change?.length} will change` : "same as now") : "none chosen (defaults)") + ((v.skipped ?? []).length ? `, ${v.skipped?.length} not used here` : "")
    : v.needs ? `needs the ${esc(v.needs)} add-on: not loaded`
    : v.here ? (v.in_file > (v.left_out?.length ?? 0) ? `${v.add ? `${v.add} ` : ""}replace${v.add === 1 ? "s" : ""} ${theHere(v.here)}` : `${theHere(v.here)} ${v.here === 1 ? "is" : "are"} removed`)
    : k === "locked_folders" ? (v.add ? `${v.add} will be locked: Nasby forgets what it knows of the files inside` : "already locked")
    : v.add !== undefined ? (v.add ? `${v.add} new` : v.left_out?.length ? "none new" : "already here") : c.replace && k !== "play_positions" ? "replace what's here" : "added if missing"}${v.left_out?.length ? `; ${v.left_out.length} left out` : ""}</td></tr>` : "";
  box.innerHTML = `<div style="margin-top:16px;border-top:1px solid var(--line);padding-top:14px">
    <div class="small muted">${esc(c.name)} · made ${p.made ? fmtDateTime(p.made) : "?"}${p.nasby ? ` by Nasby ${esc(p.nasby)}` : ""}</div>
    <table class="small cfgtab"><tr class="muted"><td></td><td class="num">In file</td><td></td></tr>${Object.keys(CFG_LABEL).map(k => row(k, (p as unknown as Record<string, CfgCount | undefined>)[k])).join("")}
      ${p.browser ? `<tr><td>Look and feel</td><td></td><td class="muted">this browser</td></tr>` : ""}</table>
    ${p.files_found.of ? `<div class="small muted">${p.files_found.found} of ${p.files_found.of} songs in playlists and audiobooks are on this NAS; the rest are skipped.</div>` : ""}
    ${(p.rules.left_out ?? []).map(r => `<div class="small muted">The rule “${esc(r.name)}” is left out, because of its folder. ${esc(r.why)}.</div>`).join("")}
    ${p.locked_folders === null ? `<div class="small muted">This file doesn't say which folders were locked. If some were, lock them again in Browse (Lock folder… in a folder's menu): what's locked here stays locked.</div>` : ""}
    ${p.has_secrets ? (p.secrets_opened ? `<div class="small" style="margin-top:8px">🔓 Passwords and keys will be loaded too.</div>`
      : `<div class="field" style="margin-top:10px"><label>This file has passwords and keys. Its passphrase, to load them too (optional):</label><div class="row"><input id="cfgOpen" type="password" maxlength="256"><button class="sm" data-act="cfgUnlock">Unlock</button></div></div>`) : ""}
    <div class="row wrap" style="margin-top:10px"><label class="row" style="gap:6px"><input type="radio" name="cfgMode" value="merge" ${c.replace ? "" : "checked"}> Add the file's rules, searches, properties and playlists to the ones here</label>
      <label class="row" style="gap:6px"><input type="radio" name="cfgMode" value="replace" ${c.replace ? "checked" : ""}> Replace rules, searches, properties and playlists with the file's</label></div>
    ${p.settings.in_file ? `<div class="small muted" style="margin-top:6px">Settings come from the file either way.</div>` : ""}
    <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="sm" data-act="cfgCancel">Cancel</button><button class="primary sm" data-act="cfgLoad">Load it</button></div></div>`;
}

/** Empties boxes the NAS has taken what was in, if they're still there: another page may be open by the time it answers */
const emptied = (...boxes: string[]) => { for (const b of boxes) { const i = $maybe<HTMLInputElement>(b); if (i) i.value = ""; } };

// What this page's buttons and links do (see events.ts)
export const actions = {
  wzGo: el => go(parseHash().route, {}, el.dataset.to),
  wzSaveQuiet: () => saveSettings(wzCollect()),
  wzSave: el => guard(async () => {
    const here = sameAddress(), vals = wzCollect(), since = typedSince();      // what's typed from here on isn't sent, and stays in its box
    await saveSettings(vals);
    await saveDrivesIfChanged();
    S.cfg = await api("/api/config"); renderNav(parseHash().route);
    toast("Saved");
    // The setup goes on to its next step, but not from a page that was opened while this was being saved
    if (!el.dataset.next) viewSettings({}, S.step, since); else if (here()) go(parseHash().route, {}, el.dataset.next);
  }),
  wzLater: () => guard(async () => { const here = sameAddress(); await api("/api/setup/complete", { method: "POST" }); S.cfg = await api("/api/config"); if (here()) go("home"); }),
  wzFinish: () => guard(async () => { const here = sameAddress(); await api("/api/setup/complete", { method: "POST" }); S.cfg = await api("/api/config"); toast("Scanning started"); if (here()) go("status"); }),
  signOut: () => guard(async () => {
    await api("/api/logout", { method: "POST" });
    // The page this was pressed on isn't for whoever signs in next. Anything this page still asks the NAS is turned away
    // from now on, and would take its address along to the sign-in page (toSignIn).
    history.replaceState(null, "", "/");
    await signedOut(); location.href = "/login";
  }),
  rsSend: () => guard(async () => {
    const email = $<HTMLInputElement>("#rsEmail").value.trim(); if (!email) { $("#rsEmail").focus(); return; }
    const pw = await askPassword("Set the recovery email"); if (!pw) return;
    const r = await api<{ sent_to: string }>("/api/reset/email", { method: "POST", body: { email, password: pw } });
    await rsReload(); const c = $maybe("#rsConfirm"); if (c) { c.hidden = false; $("#rsCode", c).focus(); }
    toast(`Code sent to ${r.sent_to}. Check spam if it isn't there in a minute.`, 4500);
  }),
  rsConfirm: () => guard(async () => { const r = await api<{ email: string }>("/api/reset/email/confirm", { method: "POST", body: { code: $<HTMLInputElement>("#rsCode").value } });
    toast(`Password reset by email is on, to ${r.email}`, 4000); rsReload(); }),
  rsRemove: () => guard(async () => { const pw = await askPassword("Turn off password reset by email"); if (!pw) return;
    await api("/api/reset/email/remove", { method: "POST", body: { password: pw } }); toast("Password reset by email is off"); rsReload(); }),
  shareItem: el => shareDialog({ item_id: Number(el.dataset.id), label: el.dataset.name ?? "this file" }),
  shareSel: () => {
    const [id, more] = [...S.sel];
    if (id === undefined || more !== undefined) { toast("A link is for one file at a time. For several, add them to an album and share that."); return; }
    // An album shows a photo with its edit, and so does the link. A list shows each file by itself
    const it = S.results.find(r => r.id === id) ?? S.byId.get(id);
    shareDialog({ item_id: it?.edit_id ?? id, label: it?.name ?? "this file" });
  },
  shareFolder: el => { const path = el.dataset.path ?? ""; shareDialog({ path, label: path.split("/").pop() || path }); },
  shMake: el => guard(async () => {
    const t = need(S.shTarget, "The share"), box = el.closest(".modal-bg"), d = $<HTMLInputElement>("#shDays").value;
    el.disabled = true;                  // pressed twice it made two links, of which only one was shown
    const r = await api<Share>("/api/shares", { method: "POST", body: { ...(t.item_id ? { item_id: t.item_id } : { path: t.path }), days: d ? Number(d) : null, download: $<HTMLInputElement>("#shDl").value === "1", note: $<HTMLInputElement>("#shNote").value } }).finally(() => { el.disabled = false; });
    const out = box?.isConnected ? $maybe("#shOut", box) : null;          // the box it was asked for in: another file's may be open by now, and this isn't the link to that
    if (!out) { toast(`The link was made. ${runsIt() ? "You find it" : "The owner finds it"} in Settings → Sharing.`, 5000); return; }   // the box was closed meanwhile
    out.innerHTML = `<div class="field"><label>Link</label><div class="row"><input readonly value="${esc(r.url)}" id="shUrl" onfocus="this.select()"><button class="primary" data-act="copyText" data-v="${esc(r.url)}">Copy</button></div>
      <div class="small muted" style="margin-top:4px">${r.expires_at ? `Works until ${fmtDateTime(r.expires_at)}` : "Works until you turn it off"}.</div></div>`;
    madeReach($("#shWho", box!), r.reach);
    el.remove();
    if (r.url && navigator.share && matchMedia("(pointer:coarse)").matches) navigator.share({ url: r.url }).catch(() => {});
  }),
  shSave: () => guard(async () => { await saveShareAddress(); drawPart("links", WZ.links); toast("Saved"); }),
  shTest: el => guard(async () => {
    el.disabled = true; el.textContent = "Testing…";
    try {
      await saveShareAddress();
      if (shAddr?.url) { const check = await api<ShareCheck>("/api/shares/address/check", { method: "POST" }); if (shAddr) shAddr.check = check; }
      else toast("Type an address first, or set up Cloudflare or Pangolin in Remote access.", 5000);
    } finally { el.disabled = false; el.textContent = "Test it"; }
    drawPart("links", WZ.links);
  }),
  linkEnd: el => guard(async () => { if (!confirm("Turn off this link? It stops working right away.")) return;
    await api(`/api/shares/${el.dataset.id}/end`, { method: "POST" }); S.links = await api<Share[]>("/api/shares"); drawLinks(); toast("Link turned off"); }),
  linkOpen: el => {
    const id = Number(el.dataset.id), box = $maybe(`#lkd-${id}`); if (!box) return;
    const open = !openLinks.has(id);
    if (open) openLinks.add(id); else openLinks.delete(id);
    el.setAttribute("aria-expanded", String(open)); box.hidden = !open;
    if (open) { drawStats(id); void loadStats(id); }
  },
  linkRetry: el => { const id = Number(el.dataset.id); linkStats.delete(id); drawStats(id); void loadStats(id); },
  linkPlace: el => guard(async () => {
    const to = el.dataset.v === "online" ? "online" : "list";
    if ((V("share_place") === "online") === (to === "online")) return;
    if (to === "online" && !confirm(ONLINE_SENDS)) return;
    await saveLinkSetting({ share_place: to });
  }),
  pkAdd: () => guard(async () => {
    if (!window.PublicKeyCredential) throw new Error("This browser can't make passkeys");
    const pw = await askPassword("Add a passkey"); if (!pw) return;
    const st = await api<{ handle: string; options: CreationOptionsJSON }>("/api/passkeys/register/start", { method: "POST", body: { password: pw } }), o = st.options;
    const publicKey: PublicKeyCredentialCreationOptions = { ...o, challenge: unb64u(o.challenge), user: { ...o.user, id: unb64u(o.user.id) },
      excludeCredentials: (o.excludeCredentials || []).map(c => ({ ...c, id: unb64u(c.id) })) };
    const cred = await navigator.credentials.create({ publicKey }) as PublicKeyCredential | null;
    if (!cred) return;
    await api("/api/passkeys/register/finish", { method: "POST", body: { handle: st.handle, credential: credJSON(cred) } });
    toast("Passkey added. Next time, choose “Sign in with a passkey”."); pkReload();
  }),
  pkRemove: el => guard(async () => { if (!confirm("Remove this passkey? You can still sign in with your password.")) return; await api(`/api/passkeys/${el.dataset.id}`, { method: "DELETE" }); pkReload(); }),
  offTest: el => guard(async () => {
    // "Testing…" stays on the button, which is off meanwhile: the test is three steps of up to two minutes each when the storage is slow. The
    // word went after a second and a half, with nothing to show that it was still going, and the button could be pressed again.
    const label = el.textContent; el.disabled = true; el.textContent = "Testing…";
    try { await api("/api/offsite/test", { method: "POST" }); }
    finally { el.disabled = false; el.textContent = label; }
    toast("It works: Nasby wrote, read back and deleted a test file there, encrypted.");
  }),
  offSend: () => guard(async () => { await api("/api/offsite/send", { method: "POST" }).finally(() => followOffsite(true)); toast("Sending. This page shows how it went when it's done.", 3500); }),
  cfgExport: () => guard(async () => {
    const body: { browser: Record<string, string>; passphrase?: string; password?: string } = { browser: browserPrefs() };
    if ($<HTMLInputElement>("#cfgSecrets").checked) {
      const p1 = $<HTMLInputElement>("#cfgP1").value, p2 = $<HTMLInputElement>("#cfgP2").value;
      // Characters as the NAS counts them: an emoji is one, and .length says two
      if ([...p1].length < 8) { toast("Use a passphrase of at least 8 characters"); $("#cfgP1").focus(); return; }
      if (p1 !== p2) { toast("The passphrases don't match"); $("#cfgP2").focus(); return; }
      const pw = await askPassword("Include passwords and keys in the file"); if (!pw) return;
      Object.assign(body, { passphrase: p1, password: pw });
    }
    const r = await fetch("/api/config-backup/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(noAnswer);
    if (r.status === 401) { await toSignIn(r); return; }
    if (!r.ok) { let m = "Couldn't make the file"; try { m = ((await r.json()) as { detail?: string }).detail || m; } catch { } throw new Error(m); }
    const blob = await r.blob(), a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = (r.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "nasby-settings.json";
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    emptied("#cfgP1", "#cfgP2"); toast(body.passphrase ? "Downloaded. Keep the passphrase with it, somewhere else." : "Downloaded");
  }),
  cfgPick: () => $("#cfgFile").click(),
  cfgUnlock: () => { if (!S.cfgFile) return; S.cfgFile.phrase = $<HTMLInputElement>("#cfgOpen").value; cfgPreview(); },
  cfgCancel: () => { S.cfgFile = null; $("#cfgPlan").innerHTML = ""; },
  cfgLoad: () => guard(async () => {
    const c = S.cfgFile; if (!c) return;
    // Units and tenants aren't in the file: those of a property that it has too stay
    if (c.replace && !confirm("Replace your filing rules, saved searches, properties, playlists and Review views with the ones in this file?"
      + (c.plan?.properties.here ? " A property that isn't in the file is removed, with its units and tenants." : ""))) return;
    const pw = await askPassword("Load this settings file"); if (!pw) return;
    const r = await api<{ done: Record<string, number>; not_loaded?: Record<string, string>; rules_left_out?: CfgCount["left_out"]; browser: Record<string, string> | null }>("/api/config-backup/restore", { method: "POST", body: { file: c.text, replace: c.replace, passphrase: c.phrase || undefined, password: pw } });
    if (r.browser) for (const [k, v] of Object.entries(r.browser)) { try { if (k.startsWith("nasby.")) localStorage.setItem(k, v); } catch { } }
    // What the file has for an add-on that isn't added here stayed out. Said in a box to close: the page loads itself anew, and a toast would go with it
    const left = Object.entries(r.not_loaded ?? {}).map(([k, addon]) => `The file's ${(CFG_LABEL[k] ?? k).toLowerCase()} weren't loaded: they need the ${addon} add-on. Add it in Manage add-ons, then load the file again.`);
    // nor did a filing rule come in for a folder that Rules wouldn't take, each with what Rules says of it
    for (const x of r.rules_left_out ?? []) left.push(`The rule “${x.name}” was left out, because of its folder. ${x.why}.`);
    S.cfgFile = null;
    if (left.length) { alert(`Settings loaded.\n\n${left.join("\n")}`); location.reload(); return; }
    toast("Settings loaded"); setTimeout(() => location.reload(), 700);
  }),
  sesEnd: el => guard(async () => { await api(`/api/security/sessions/${el.dataset.id}/end`, { method: "POST" }); toast("Signed out"); secReload(); actReload(); }),
  sesOthers: () => guard(async () => { if (!confirm(`Sign out every other browser and phone?${S.sec?.sessions.some(x => x.who) ? " That signs out the other accounts too." : ""} They'll need the password again, and the browsers forget their offline files.`)) return;
    const r = await api<{ ended: number }>("/api/security/sessions/others/end", { method: "POST" }); toast(`Signed out ${r.ended}`); secReload(); actReload(); }),
  actMore: () => guard(() => actReload(true)),
  actFails: () => guard(async () => { S.act.kind = "signin_failed"; await actReload(); }),
} satisfies Actions;
