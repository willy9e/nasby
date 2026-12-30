// Remote access: a card for each way in, what it needs from you, and how it's doing (see addon_remote/)
import type { Actions } from "@core/types";
import { $maybe, api, esc, fmtDate, guard, toast } from "@core/dom";
import { askAnyway } from "@core/prefs";
import { isOwner } from "@core/router";
import { view } from "@core/state";
import { CF, LINKS_ADDRESS, steps } from "./guide";

type Kind = "tailscale" | "cloudflare" | "pangolin";
type Step = "fetching" | "starting" | "signin" | "approve" | "route" | "on" | "error";
interface Device { name: string; os: string; who: string; online: boolean; path: string }
interface Way {
  kind: Kind; name: string; public: boolean; on: boolean; step?: Step; url?: string; said?: string; link?: string; qr?: string | null; again?: boolean;
  https?: boolean; https_link?: string; cert?: string; expires?: string | null; devices?: Device[];
  opens?: "links" | "all" | ""; shares?: boolean; check?: { state: string; said: string; at: string } | null;
}
interface State { ways: Way[]; links: string; twofa: boolean }

const ABOUT: Record<Kind, [string, string]> = {
  tailscale: ["The easiest. Nasby gets an https address only your own devices can open. Install the Tailscale app on each, signed in to the same account.",
    "Its free plan is for personal use."],
  cloudflare: ["A public address for shared links, on a domain you have at Cloudflare. No app needed, and links work for everyone.",
    "Uploads over 100 MB don't go through on its Free and Pro plans, its terms limit streaming video, and Cloudflare can see what passes through."],
  pangolin: ["A public address for shared links, through Pangolin on a server you rent or their cloud.",
    "Links work for everyone. Nobody needs an app or an account to open one."],
};
const ext = (href: string, text: string) => `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(text)}</a>`;
const field = (id: string, label: string, ph = "", type = "text") => `<div class="field"><label for="ra-${id}">${label}</label><input id="ra-${id}" type="${type}" placeholder="${esc(ph)}" autocomplete="off" spellcheck="false"></div>`;
const FORM: Record<Kind, () => string> = {
  tailscale: () => `<details class="small"><summary>More choices</summary><div class="grid2" style="margin-top:10px">${field("name", "Name on your network", "nasby")}${field("server", "Your own Headscale server (optional)", "https://headscale.example.com")}</div></details>`,
  cloudflare: () => `${steps("cloudflare", "connect")}${field("token", "The command, or just its token", "", "password")}`,
  pangolin: () => `${steps("pangolin", "connect")}${field("command", "The command", "", "password")}
    <details class="small"><summary>Fill in the parts instead</summary><div class="grid2" style="margin-top:10px">${field("endpoint", "Pangolin's address", "https://app.pangolin.net")}${field("id", "ID")}${field("secret", "Secret", "", "password")}</div></details>
    ${field("url", "The address it will have there, so links can use it", "https://share.example.com")}`,
};

const wait = (text: string) => `<p class="small"><span class="spin"></span> ${text}</p>`;

function progress(w: Way): string {
  const said = w.said ? `<p class="small err">${esc(w.said)}</p>` : "";
  switch (w.step) {
    case "fetching": return wait("Downloading what it needs. This takes a minute or two the first time.");
    case "starting": return wait("Starting…") + said;
    case "error": return `<p class="err"><b>It isn't working.</b></p>${said}`;
    case "signin": return w.link
      ? `<p>${w.again ? "Tailscale signed Nasby out, as it does every few months. Sign in again:" : "Sign in to Tailscale to add Nasby to your network:"}</p><p>${ext(w.link, "Sign in to Tailscale")}, or scan this with your phone.</p><div class="raqr">${w.qr ?? ""}</div>`
      : (said || wait("Asking Tailscale for a sign-in link…"));
    case "approve": return `<p>One step left: ${ext(w.link ?? "", "approve Nasby in Tailscale")}. Your network asks for that with each new machine.</p>`;
    case "route": return w.kind === "tailscale" ? "" : `<p>Connected. Now give it an address.</p>${steps(w.kind, "route")}${w.kind === "pangolin"
      ? `<p class="small muted">Then type the address you gave it there in <a href="#/settings/sharing">Settings → Sharing</a>, so links can use it.</p>` : ""}`;
    case "on": return working(w);
    default: return "";
  }
}

/** What the public address opens, as Nasby found when it tried it, and what to change when that isn't shared links only */
function reached(w: Way): string {
  if (!w.public) return "";
  if (w.opens === "all") return `<p class="warn-note small">This address opens all of Nasby, with its sign-in page. To open only shared links, ${w.kind === "cloudflare" ? `open your tunnel's <b>${CF.routes}</b> tab ${ext(CF.page, "at Cloudflare")} and change this address's <b>${CF.serviceURL}</b>` : "change its target in Pangolin"} to <code>${LINKS_ADDRESS}</code> <button class="sm" data-act="copyText" data-v="${LINKS_ADDRESS}">Copy</button></p>`;
  const c = w.check;
  if (c?.state === "links" || c?.state === "all" || w.kind === "tailscale") return "";
  // A way that was given its address up front (Pangolin) never stops at "route": until a test got through, what's left to do there is said here
  return `${c ? `<p class="warn-note small">${esc(c.said)}</p>` : ""}${!c && w.kind === "cloudflare" ? "" : `<details style="margin-bottom:8px"${w.kind === "pangolin" ? " open" : ""}><summary class="small">What's left to do there</summary>${steps(w.kind, "route")}</details>`}`;
}

function working(w: Way): string {
  const here = !!w.url && location.origin === new URL(w.url).origin;
  const days = w.expires ? Math.floor((Date.parse(w.expires) - Date.now()) / 864e5) : null;
  const notes = [
    reached(w),
    w.said ? `<p class="warn-note small">${esc(w.said)}${w.link ? ` ${ext(w.link, "Open its settings")}` : ""}</p>` : "",
    w.kind === "tailscale" && w.url && !w.https ? `<p class="warn-note small">Works, but only as http so far. Turn on HTTPS certificates for your network (free, one click) to get passkeys, offline files and the phone app: ${ext(w.https_link || "https://login.tailscale.com/admin/dns", "turn on HTTPS")}. This page notices by itself.</p>` : "",
    w.cert === "getting" ? `<p class="small muted"><span class="spin"></span> Getting its certificate. The address opens in a minute or so.</p>` : w.cert && w.cert !== "ok" ? `<p class="warn-note small">Tailscale couldn't get a certificate yet: ${esc(w.cert)}</p>` : "",
    days !== null && days < 1000 ? `<p class="small ${days < 14 ? "warn-note" : "muted"}">Tailscale signs Nasby out on ${fmtDate(w.expires)}. To avoid that, open ${ext("https://login.tailscale.com/admin/machines", "Machines")}, then <b>⋯ → Disable key expiry</b> beside Nasby.</p>` : "",
  ].join("");
  const devs = (w.devices ?? []).map(d => `<div class="it"><div class="grow"><div class="name">${esc(d.name)}</div><div class="path">${[d.os, d.who, d.online ? "connected" : "not connected", d.path].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("");
  return `<div class="row wrap" style="align-items:flex-start;gap:18px"><div class="grow" style="min-width:240px">
      <p style="font-size:1.05em;overflow-wrap:anywhere">${w.url ? ext(w.url, w.url) : "Connected"}</p>
      ${w.url ? `<div class="row wrap"><button class="sm" data-act="copyText" data-v="${esc(w.url)}">Copy</button>${w.opens === "links" ? `<span class="chip">Only shared links</span>` : LINKS === w.url ? `<span class="chip">Used in ${ALERTS}</span>` : `<button class="sm" data-act="raLinks" data-k="${w.kind}">Use it in ${ALERTS}</button>`}${!w.public ? "" : w.shares ? `<span class="chip">Used for shared links</span>` : `<button class="sm" data-act="raShare" data-k="${w.kind}">Use it for shared links</button>`}${here ? `<span class="chip">You're here now</span>` : ""}</div>` : ""}
      ${notes}</div>${w.qr ? `<div class="raqr" title="Scan with your phone">${w.qr}</div>` : ""}</div>
    ${devs ? `<details data-devs style="margin-top:8px"${devsOpen() ? " open" : ""}><summary class="small">Devices on your network (${w.devices!.length})</summary><div class="list">${devs}</div><p class="small muted">"Relayed" means a device couldn't connect straight to the NAS, so it goes through a slower stop on the way.</p></details>` : ""}`;
}

let LINKS = "";
let ALERTS = "alerts and links";                                          // only alerts once shared links have an address of their own
const devsOpen = () => !!$maybe("#remote details[data-devs][open]");     // stays open when the page is drawn again
function card(w: Way, s: State): string {
  const [what, note] = ABOUT[w.kind];
  if (w.on) return `<div class="card" style="padding:16px 18px;margin-bottom:12px"><div class="row"><b class="grow">${esc(w.name)}</b>
      <span class="chip">${w.step === "on" ? (w.public ? "On, public" : "On, private") : w.step === "error" ? "Problem" : "Setting up"}</span>
      <button class="sm ghost" data-act="raOff" data-k="${w.kind}" data-url="${esc(w.url ?? "")}" data-n="${esc(w.name)}">Turn off</button></div>${progress(w)}</div>`;
  const locked = w.public && !s.twofa;
  return `<details class="card" style="padding:14px 18px;margin-bottom:12px" data-way="${w.kind}"><summary><b>${esc(w.name)}</b>${w.kind === "tailscale" ? ` <span class="chip">Recommended</span>` : ""}<div class="small muted" style="margin-top:3px">${what}</div></summary>
    <p class="small muted">${note}</p>${locked
      ? `<p class="warn-note small">This is a public address, so ${isOwner() ? `two-step sign-in has to be on first. <a href="#/settings/twofa">Turn it on</a>` : "the owner has to turn on their two-step sign-in first."}</p>`
      : `${FORM[w.kind]()}<button class="primary" style="margin-top:12px" data-act="raOn" data-k="${w.kind}">${w.kind === "tailscale" ? "Connect with Tailscale" : "Connect"}</button>`}</details>`;
}

let timer = 0;
let drawn = "", every = 30000;
const later = (ms: number) => { clearTimeout(timer); timer = window.setTimeout(again, ms); };
function again() {
  if (!$maybe("#remote") || !location.hash.startsWith("#/remote")) return;
  if (document.hidden) { later(4000); return; }
  draw(true).catch(() => later(every));                   // a missed answer leaves the page as it is
}
export const viewRemote = () => draw(false);
async function draw(poll: boolean) {
  clearTimeout(timer);
  const s = await api<State>("/api/remote");
  if (!location.hash.startsWith("#/remote")) return;
  LINKS = s.links;
  ALERTS = s.ways.some(w => w.shares) ? "alerts" : "alerts and links";
  const text = JSON.stringify(s), box = $maybe("#remote");
  // redrawn only when something changed, so a half-filled form or a QR code stays put, and by itself never while somebody is in a box
  if (!box || (text !== drawn && !(poll && document.activeElement?.matches("#remote input")))) {
    const open = box?.querySelector<HTMLElement>("details[data-way][open]")?.dataset.way;
    const typed = [...(box?.querySelectorAll<HTMLInputElement>("details[data-way] input") ?? [])].filter(i => i.value).map(i => [i.closest<HTMLElement>("[data-way]")?.dataset.way, i.id, i.value]);
    const on = s.ways.filter(w => w.on), off = s.ways.filter(w => !w.on), part = (title: string, sub: string, ws: Way[]) => ws.length ? `<h3 style="margin:18px 0 4px">${title}</h3><p class="small muted" style="margin:0 0 10px">${sub}</p>${ws.map(w => card(w, s)).join("")}` : "";
    view().innerHTML = `<div id="remote" style="max-width:820px"><div class="toolbar"><h2 style="margin:0">Remote access</h2></div>
      <p class="muted">Open Nasby away from home. Nothing is opened on your router.</p>
      ${on.map(w => card(w, s)).join("")}
      ${part("Private", "Only your own devices can reach Nasby. Best for you and your family.", off.filter(w => !w.public))}
      ${part("Public", "Anyone on the internet can reach these. For shared links that work for everyone, on a domain of your own.", off.filter(w => w.public))}</div>`;
    drawn = text;
    if (open) view().querySelector(`details[data-way="${open}"]`)?.setAttribute("open", "");
    for (const [way, id, v] of typed) { const i = view().querySelector<HTMLInputElement>(`details[data-way="${way}"] #${id}`); if (i) { i.value = v!; i.closest("details")?.setAttribute("open", ""); } }
  }
  const busy = s.ways.some(w => w.on && (w.step !== "on" || w.cert === "getting" || (w.kind === "tailscale" && !w.https)));
  later(every = busy ? 4000 : 30000);
}

export const actions: Actions = {
  raOn: el => guard(async () => {
    const kind = el.dataset.k as Kind, body: Record<string, string> = {};
    document.querySelectorAll<HTMLInputElement>(`details[data-way="${kind}"] input`).forEach(i => { if (i.value.trim()) body[i.id.slice(3)] = i.value.trim(); });
    await api(`/api/remote/${kind}/on`, { method: "POST", body });
    await viewRemote();
  }),
  raOff: el => guard(async () => {
    const { k, url, n } = el.dataset, here = !!url && location.origin === new URL(url).origin;
    // Away from home there's no way back in without it, so it's asked also where only deleting is. Whether this page came by it isn't
    // always known: Pangolin's address can be left out, a tunnel can have two, and there's none to go by while it's starting
    if (!askAnyway(here ? `Turn off ${n}? You're using it right now: this page stops working as soon as it's off, so be somewhere you can reach Nasby at home. You'd have to connect it again to use it later.`
      : `Turn off ${n}? If you opened this page through it, it stops working as soon as it's off, so be somewhere you can reach Nasby at home. You'd have to connect it again to use it later.`)) return;
    await api(`/api/remote/${k}/off`, { method: "POST" });
    toast(`${n} is off`);
    await viewRemote();
  }),
  raShare: el => guard(async () => { await api("/api/remote/share", { method: "POST", body: { kind: el.dataset.k } }); toast("Shared links use that address now"); await viewRemote(); }),
  raLinks: el => guard(async () => { await api("/api/remote/links", { method: "POST", body: { kind: el.dataset.k } }); toast("Alerts and links use that address now"); await viewRemote(); }),
};
