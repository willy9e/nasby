// Import from Immich: the other tab of the Import page (import.ts). One of Immich's keys is one person, and their library
// goes to one account here: first it's counted, which changes nothing, then it's copied (immich_import.py).
import type { ImmichCounts, ImmichImport, ImmichStatus } from "./api-types";
import type { Actions } from "./types";
import { $, $$, $maybe, api, errText, esc, fmtBytes, fmtDate, fmtTime, localDay, within } from "./dom";
import { parseHash } from "./router";
import { ensureFolderList } from "./search";
import { IMMICH_KEY_HELP } from "./settings";
import { view } from "./state";

const SPARE = 2 ** 30;                      // what the server keeps free on the disk
const onIt = () => { const h = parseHash(); return h.route === "import" && h.rest === "immich"; };
const active = (st: ImmichStatus | null | undefined) => st?.state === "counting" || st?.state === "running";
/** Done, but dates or names are still being added: their numbers are worth asking for again, less often. */
const settling = (st: ImmichStatus | null) => st?.state === "done" && (st.waiting_details > 0 || st.waiting_faces > 0 && !st.faces_off);

// What's chosen and typed in the first card. Not the key: that stays in its box and nowhere else.
interface Form { who: string; into: string | null; url: string; other: boolean }
const blank = (): Form => ({ who: "", into: null, url: "", other: false });
let form = blank();
let d: ImmichImport | null = null;
let editing = false;                        // the first card, though there's a count or an import to show
let sending = false, pausing = false, asked = 0;
let said = "";                              // what a button was refused
const picks = new Map<string, boolean>();   // the "They're mine" boxes pressed here, until the server has heard
let timer: ReturnType<typeof setTimeout> | undefined;

const later = (ms = 2000) => { clearTimeout(timer); timer = setTimeout(() => void again(), ms); };
export const stopImmich = () => clearTimeout(timer);

async function again() {
  if (!onIt()) return;
  if (document.hidden) { later(); return; }
  try { await refresh(); } catch { later(); }                // a missed answer leaves the page as it is
}

async function refresh() {
  const n = ++asked;
  const next = await within(api<ImmichImport>("/api/import/immich"));
  if (n !== asked || !onIt() || !$maybe("#imm")) return;
  const was = d?.status;
  // The server writes that it has finished a moment before it lets the next one begin
  if (next.busy && active(was) && !active(next.status)) { next.busy = false; later(800); }
  else if (next.busy || active(next.status)) later();
  else if (settling(next.status)) later(10_000);
  else clearTimeout(timer);
  d = next;
  if (active(d.status)) editing = false; else pausing = false;
  draw();
}

/** Opens the tab, with `head` above it. */
export async function viewImmich(head: string, here: () => boolean) {
  clearTimeout(timer);
  const n = ++asked;
  const next = await api<ImmichImport>("/api/import/immich");
  if (!here()) return;
  if (n !== asked || !onIt()) return;
  if (!$maybe("#imm")) { form = blank(); picks.clear(); editing = false; said = ""; sending = pausing = false; }
  d = next;
  if (!$maybe("#imm")) {
    const tab = document.activeElement?.id ?? "";
    view().innerHTML = `<div class="imp">${head}<div id="imm"></div><div class="vh" role="status" id="immSay"></div></div>`;
    if (tab.startsWith("imptab-")) $(`#${tab}`).focus();
  }
  draw();
  void ensureFolderList();                   // the folders "Copy them to" suggests
  if (d.busy || active(d.status)) later();
  else if (settling(d.status)) later(10_000);
}

// ---------------------------------------------------------------- what's shown
const num = (n: number) => n.toLocaleString();
const many = (n: number, one: string, more: string) => `${num(n)} ${n === 1 ? one : more}`;
const host = (url: string) => url.replace(/^http:\/\//, "");
const line = (label: string, value: string | number = "", small = "") =>
  `<div class="impln"><span>${esc(label)}${small ? `<small>${esc(small)}</small>` : ""}</span><b>${esc(typeof value === "number" ? num(value) : value)}</b></div>`;
const big = (items: [string, string][]) => `<div class="impbig">${items.map(([v, l]) => `<div><b>${esc(v)}</b>${esc(l)}</div>`).join("")}</div>`;
const fold = (id: string, summary: string, body: string, open = false) => `<details id="${id}"${open ? " open" : ""}><summary>${summary}</summary>${body}</details>`;
const button = (act: string, label: string, primary = false, off = false) =>
  `<button type="button" id="imm-${act}" data-act="${act}" class="${primary ? "primary" : ""}"${off || sending ? " disabled" : ""}>${esc(label)}</button>`;
const heading = (text: string) => `<h3 tabindex="-1">${esc(text)}</h3>`;
const alertHTML = () => said ? `<p class="err" role="alert">${esc(said)}</p>` : "";
const busyNote = (busy: boolean) => busy ? `<p class="muted small">Another import is running. This can start once it's done.</p>` : "";
const safe = (text = "Nasby only reads from Immich. Nothing there is changed or deleted.") => `<p class="muted small impsafe">${text}</p>`;
const bar = (label: string, done: number, total: number) => total
  ? `<div class="sfbar" role="progressbar" aria-label="${label}" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${done}" aria-valuetext="${num(done)} of ${num(total)}"><i style="width:${Math.min(100, done / total * 100).toFixed(1)}%"></i></div>`
  : `<div class="sfbar wait" role="progressbar" aria-label="${label}"><i></i></div>`;

/** What came in the runs before this one, and is still here: `done` and `total` are only about this run. */
const before = (st: ImmichStatus) => Math.max(0, (st.counts?.came ?? 0) - (st.counts?.gone ?? 0));

/** Never more than the whole: one that came in part is both here and still to do. */
const upTo = (st: ImmichStatus, k: number) => st.counts ? Math.min(k, st.counts.photos + st.counts.videos) : k;

/** A folder where it can't be told whether the photos are the person's own or Immich's. They're copied unless said to be theirs. */
interface Unsure { folder: string; n: number; bytes: number }
const unsureOf = (st: ImmichStatus) => (st.counts as (ImmichCounts & { unsure?: Unsure[] }) | null)?.unsure ?? [];
const isMine = (st: ImmichStatus, folder: string) => picks.get(folder) ?? (st as ImmichStatus & { mine?: string[] }).mine?.includes(folder) ?? false;
/** How many are still to be copied, and how large they are, without those said to be the person's own. */
function toCopy(st: ImmichStatus) {
  const own = unsureOf(st).filter(u => isMine(st, u.folder)), c = st.counts;
  return { new: Math.max(0, (c?.new ?? 0) - own.reduce((k, u) => k + u.n, 0)), need: Math.max(0, (c?.need ?? 0) - own.reduce((k, u) => k + u.bytes, 0)) };
}
/** What goes with "start". The whole list each time, so that an unticked box takes it back. */
const mineSaid = () => {
  const st = d?.status, all = st ? unsureOf(st) : [];
  return st && all.length ? { mine: all.filter(u => isMine(st, u.folder)).map(u => u.folder) } : {};
};

const unsureLine = (st: ImmichStatus, u: Unsure, i: number) => `<div class="impln"><span>${esc(u.n === 1 ? `1 photo in ${u.folder || "the main folder"} looks like Immich's own file`
  : `${num(u.n)} photos in ${u.folder || "the main folder"} look like Immich's own files`)}<small>They're copied, in case they go when Immich does.</small>
  <label class="row"><input type="checkbox" id="immMine${i}" data-folder="${esc(u.folder)}"${isMine(st, u.folder) ? " checked" : ""}> They're mine, don't copy them again</label></span></div>`;

/** The signed-in account: an Admin is only offered their own, the owner all of them. */
const mine = (data: ImmichImport) => data.accounts.length === 1 ? data.accounts[0]!.who : "owner";
const chosen = (data: ImmichImport) => data.accounts.find(a => a.who === (form.who || data.status?.who)) ?? data.accounts.find(a => a.who === mine(data)) ?? data.accounts[0]!;

/** An address whose key needn't be typed, for the account that's chosen: one that was entered and is still kept, or Settings'. */
function known(data: ImmichImport): { url: string; from: string; settings: boolean } | null {
  const st = data.status, who = chosen(data).who;
  if (form.other) return null;
  if (st?.key_kept && st.who === who && st.reason !== "refused") return { url: st.url, from: "with the key you entered", settings: false };
  // The key in Settings is the owner's own: somebody else's photos need their own key
  return data.connected && who === "owner" ? { url: data.connected, from: "from Settings", settings: true } : null;
}

const intoOf = (data: ImmichImport) => {
  const a = chosen(data), st = data.status;
  return form.into ?? (st && st.who === a.who ? st.into : a.into);
};

function connectCard(data: ImmichImport, busy: boolean) {
  const k = known(data), a = chosen(data), me = mine(data);
  // Somebody else's key, on the same Immich as a rule
  const url = form.url || (!form.other && a.who !== me ? data.status?.url ?? data.connected ?? "" : "");
  return `<form class="card" id="immForm" novalidate>${heading("Bring your Immich library to Nasby")}
    <p class="muted">Photos and videos are copied to this NAS, with your albums, people, favorites, dates and places. First you see what would come over.</p>
    ${k ? `<div class="impln"><span>Immich<small>${esc(host(k.url))}, ${k.from}</small></span><button type="button" class="sm" id="imm-immOther" data-act="immOther">Use another</button></div>`
      : `<div class="grid2"><div class="field"><label for="immUrl">Immich's address</label><input id="immUrl" inputmode="url" autocapitalize="off" spellcheck="false" placeholder="http://nas.local:2283" value="${esc(url)}"></div>
        <div class="field"><label for="immKey">API key</label><input id="immKey" type="password" autocomplete="off" placeholder="Paste it here" aria-describedby="immHelp"></div></div>
        <p class="muted small" id="immHelp">${IMMICH_KEY_HELP} Each person in Immich has a key of their own.</p>`}
    <div class="grid2"><div class="field"><label for="immWho">Whose photos are they?</label><select id="immWho">${data.accounts.map(x => `<option value="${esc(x.who)}"${x.who === a.who ? " selected" : ""}>${x.who === me ? "Me" : esc(x.name)}</option>`).join("")}</select></div>
      <div class="field"><label for="immInto">Copy them to</label><input id="immInto" list="folderlist" autocapitalize="off" spellcheck="false" value="${esc(intoOf(data))}"></div></div>
    ${alertHTML()}${busyNote(busy)}
    <div class="row wrap impacts"><button class="primary" id="imm-count"${busy || sending ? " disabled" : ""}>See what would come over</button></div></form>${safe()}`;
}

/** What the key isn't allowed. `lead`: nothing above has said so. */
function missingHTML(st: ImmichStatus, lead = "") {
  return st.missing.length ? `${lead ? `<p class="err">${lead}</p>` : ""}${st.missing.map(m => line(m.permission, m.needed ? "Needed" : "", m.why)).join("")}` : "";
}

const leftOut = (st: ImmichStatus) => st.left_out.length ? fold("immLeft", "What doesn't come over", st.left_out.map(l => line(l.why, l.n ?? "")).join("")) : "";

const forgetButton = (st: ImmichStatus) => st.key_kept ? `<button type="button" class="ghost right" id="imm-immForget" data-act="immForget"${sending ? " disabled" : ""}>Forget the key</button>` : "";

function countedCard(data: ImmichImport, st: ImmichStatus, n: ImmichCounts, busy: boolean) {
  const all = n.photos + n.videos, left = toCopy(st), short = left.new ? Math.max(0, left.need + SPARE - n.free) : 0;
  const here = n.here + n.came;
  const details = [n.dates && `${num(n.dates)} with a date`, n.places && `${num(n.places)} with a place`, n.stars && `${num(n.stars)} with stars`, n.descriptions && `${num(n.descriptions)} with a description`].filter(Boolean).join(", ");
  const whose = st.who === mine(data) ? "" : ` For ${st.name}, into ${st.into}.`;
  return `<div class="card">${heading(!all ? "Immich has no photos for this key" : left.new ? "This would come over" : "Nothing new to copy")}
    <p class="muted">Nothing has been copied yet.${esc(whose)}</p>
    ${big([[num(n.photos), n.photos === 1 ? "photo" : "photos"], [num(n.videos), n.videos === 1 ? "video" : "videos"], [fmtBytes(left.need), "to copy"]])}
    ${missingHTML(st, "The key isn't allowed everything. Add this to it in Immich, or make a new one:")}
    ${here ? line("Already on this NAS", here, "Not copied again. They still get their albums and favorites.") : ""}
    ${unsureOf(st).map((u, i) => unsureLine(st, u, i)).join("")}
    ${n.gone ? line("Deleted here since they came", n.gone, "Not brought again") : ""}
    ${n.compare ? line("In a folder Immich only looks at", n.compare, "Compared with what's on the NAS once they're copied") : ""}
    ${n.in_immich ? line("In Immich's own storage", n.in_immich, "Copied out of it all the same: they go when Immich does") : ""}
    ${n.albums === null ? "" : line("Albums", n.albums)}
    ${n.people === null ? "" : line("People with a name", n.people, st.faces_off ? "Their names wait, as Nasby doesn't look for faces" : "Matched once Nasby has found the faces itself")}
    ${line("Favorites", n.favorites)}${line("Archived", n.archived)}
    ${details ? line("Dates, places and stars", "", details) : ""}
    ${n.tags ? line("Tags", n.tags) : ""}
    ${n.edits ? line("Edits made in Immich", n.edits, "Each beside its photo") : ""}
    ${line("Free space", fmtBytes(n.free))}
    ${leftOut(st)}
    ${short ? `<p class="err" role="alert">Not enough room: ${fmtBytes(short)} short. It needs ${fmtBytes(left.need)}, and 1 GB is to stay free.</p>` : ""}
    ${alertHTML()}${busyNote(busy)}
    <div class="row wrap impacts">${all && !short ? button("immCopy", left.new ? "Copy them to Nasby" : n.new ? "Bring over the rest" : "Update albums and favorites", true, busy) : ""}${button("immBack", "Back")}${forgetButton(st)}</div></div>${safe()}`;
}

/** The owner also sees an Admin's while it runs: it says whose it is. */
const whose = (data: ImmichImport, st: ImmichStatus) => st.who === mine(data) ? "" : `<p class="muted">For ${esc(st.name)}, into ${esc(st.into)}.</p>`;

function countingCard(data: ImmichImport, st: ImmichStatus) {
  return `<div class="card"><div class="row">${heading("Counting what's in Immich").replace("<h3", '<h3 class="grow"')}<button type="button" class="sm" id="imm-immStop" data-act="immStop"${sending || pausing ? " disabled" : ""}>Stop</button></div>
    ${whose(data, st)}${bar("Counting", 0, 0)}<p>${esc(st.message)}</p>${alertHTML()}
    <p class="muted small">Nothing is copied or changed. You can leave this page.</p></div>${safe()}`;
}

function runningCard(data: ImmichImport, st: ImmichStatus) {
  // No numbers until this run knows how many there are: it can still be waiting for Immich or a drive
  const need = toCopy(st).need, done = upTo(st, before(st) + st.done), total = st.total ? upTo(st, before(st) + st.total) : 0;
  return `<div class="card"><div class="row">${heading("Copying from Immich").replace("<h3", '<h3 class="grow"')}<button type="button" class="sm" id="imm-immStop" data-act="immStop"${sending || pausing ? " disabled" : ""}>${pausing ? "Pausing…" : "Pause"}</button></div>
    ${whose(data, st)}${bar("Copied from Immich", done, total)}
    ${total ? `<div class="row wrap"><span class="grow">${num(done)} of ${num(total)}</span><span class="muted">${fmtBytes(st.bytes)}${need ? ` of ${fmtBytes(need)}` : ""}</span></div>` : ""}
    ${!st.total || st.done >= st.total ? `<p>${esc(st.message)}</p>` : ""}${alertHTML()}
    <p class="muted small">You can leave this page. Each file is checked against Immich before it counts. After a restart, Nasby goes on from here.</p></div>${safe()}`;
}

const STOPPED: Record<string, string> = { you: "Paused", restart: "Stopped when Nasby restarted", away: "Immich isn't answering", refused: "Immich needs the key again", immich: "Immich has errors",
  full: "The NAS is full", drive: "A drive is away", folder: "That folder can't be used", account: "This account can't have it any more", nasby: "Something went wrong in Nasby" };

/** The server still has a key for it: the one that was typed, or the one in Settings, which is only for the owner's own. */
const hasKey = (data: ImmichImport, st: ImmichStatus) => st.key_kept || (st.who === "owner" && data.connected === st.url);

function stoppedCard(data: ImmichImport, st: ImmichStatus, busy: boolean) {
  const counting = st.state === "failed", why = st.reason ?? "nasby";
  const title = st.missing.some(m => m.needed) ? "The key isn't allowed everything" : counting ? (why === "you" ? "Counting stopped" : why === "away" || why === "refused" || why === "immich" ? STOPPED[why]! : "The count didn't finish") : STOPPED[why] ?? STOPPED["nasby"]!;
  const here = upTo(st, before(st) + st.copied + st.found), total = upTo(st, before(st) + st.total);
  // A count is tried again with the key that's kept; an import goes on where the server says it can
  const retry = counting ? hasKey(data, st) && (why !== "refused" || st.missing.length > 0) : st.can_go_on;
  const change = why === "folder" ? "Change the folder" : why === "away" || why === "immich" ? "Change the address" : "Back";
  const acts = retry ? `${button(counting ? "immRecount" : "immCopy", counting ? "Try again" : "Go on", true, busy)}${button("immBack", change)}`
    : why === "refused" || (!counting && !st.can_go_on) ? button("immRekey", "Enter the key again", true) : button("immBack", change, true);
  return `<div class="card">${heading(title)}<p>${esc(st.message)}</p>
    ${!counting && st.total ? `<p class="muted">${num(here)} of ${num(total)} are here and checked. Nothing is lost${why === "restart" ? "" : ", and Nasby goes on where it stopped"}.</p>${bar("Copied from Immich", here, total)}` : ""}
    ${missingHTML(st)}${problemsHTML(st)}${alertHTML()}${busyNote(busy)}
    <div class="row wrap impacts">${acts}${forgetButton(st)}</div></div>${safe()}`;
}

function problemsHTML(st: ImmichStatus) {
  if (!st.problem_total) return "";
  return fold("immProblems", `<span class="err">${num(st.problem_total)} didn't come over, or not all of it</span>`,
    st.problems.map(p => line(p.name, "", p.why)).join("") + (st.problem_total > st.problems.length ? `<p class="muted small">The first ${st.problems.length} are listed.</p>` : ""), true);
}

/** "12 of 17": the people of Immich whose name is on a photo here. */
function peopleLine(st: ImmichStatus) {
  const all = st.counts?.people;
  if (!all) return "";
  const here = Math.min(st.people_here, all);
  const why = here === all ? "" : st.faces_off ? "Their names wait, as Nasby doesn't look for faces"
    : st.waiting_faces ? "The rest follow as Nasby finds the faces" : "The others aren't on a photo here";
  return line("People", `${num(here)} of ${num(all)}`, why);
}

function doneCard(st: ImmichStatus, busy: boolean) {
  const at = new Date(st.at), when = `${localDay(at) === localDay() ? "today" : fmtDate(at)} at ${fmtTime(at)}`;
  const here = upTo(st, before(st) + st.copied + st.found), n = st.counts;
  // Albums, favorites and the archive are only known as Immich has them: the reply counts what came of them in one run alone
  const numbers: [string, string][] = [[num(here), here === 1 ? "photo or video here" : "photos and videos here"]];
  if (n && n.albums !== null) numbers.push([num(n.albums), n.albums === 1 ? "album in Immich" : "albums in Immich"]);
  if (n) numbers.push([num(n.favorites), n.favorites === 1 ? "favorite in Immich" : "favorites in Immich"]);
  const title = here ? "Your Immich library is here" : st.problem_total ? "Nothing came over" : "Nothing new in Immich";
  return `<div class="card">${heading(title)}<p class="muted">Finished ${esc(when)}.${st.copied ? " Every copied file was checked against Immich." : ""}</p>
    ${big(numbers)}
    ${st.copied && st.copied !== here ? line("Copied this time", st.copied) : ""}
    ${st.found ? line("On the NAS already", st.found, "Not copied again") : ""}
    ${n?.gone ? line("Deleted here since they came", n.gone, "Not brought again") : ""}
    ${n?.archived ? line("Archived in Immich", n.archived) : ""}
    ${peopleLine(st)}
    ${st.waiting_details ? line("Dates, places, stars and tags", "", `Still being added to ${many(st.waiting_details, "photo", "photos")}, in the background`) : ""}
    ${missingHTML(st, "The key isn't allowed everything:")}${problemsHTML(st)}${leftOut(st)}
    ${alertHTML()}${busyNote(busy)}
    <div class="row wrap impacts">${button("immNew", "Get what's new since", true, busy)}<a class="btn" id="imm-photos" href="#/photos">Open Photos</a>${button("immAnother", "Import another library")}${forgetButton(st)}</div></div>
    ${safe("Keep Immich until you've looked through your photos here and have a backup of them.")}`;
}

function cardHTML(data: ImmichImport): [card: string, html: string] {
  const st = data.status, busy = data.busy && !active(st);
  if (!st || editing) return ["connect", connectCard(data, busy)];
  if (st.state === "counting") return [st.state, countingCard(data, st)];
  if (st.state === "running") return [st.state, runningCard(data, st)];
  if (st.state === "counted" && st.counts) return [st.state, countedCard(data, st, st.counts, busy)];
  if (st.state === "done") return [st.state, doneCard(st, busy)];
  return [st.state === "counted" ? "failed" : st.state, stoppedCard(data, st, busy)];
}

let drawn = "";

function draw() {
  const box = $maybe("#imm");
  if (!box || !d) return;
  const [card, html] = cardHTML(d);
  const was = box.dataset.card;
  if (html === drawn && was === card) return;
  const at = box.contains(document.activeElement) ? document.activeElement!.id : null;
  const open = new Map($$<HTMLDetailsElement>("details", box).map(x => [x.id, x.open]));
  const boxes = $$<HTMLInputElement>("input:not([type=checkbox])", box);
  box.innerHTML = drawn = html;
  box.dataset.card = card;
  // The boxes are moved over as they are, with what's typed in them and where the cursor stands. The key's is never written to.
  for (const old of boxes) {
    const now = $maybe<HTMLInputElement>(`#${old.id}`, box);
    if (!now) continue;
    if (old.id !== "immKey" && old.value !== now.value) old.value = now.value;
    now.replaceWith(old);
  }
  if (was === card) $$<HTMLDetailsElement>("details", box).forEach(x => { x.open = open.get(x.id) ?? x.open; });
  wire(box);
  if (at !== null) {
    const now = was === card && at ? $maybe(`#${at}`, box) : null;
    (now && !(now as HTMLButtonElement).disabled ? now : $("h3", box)).focus();
  }
  if (was && was !== card) $("#immSay").textContent = $("h3", box).textContent;
}

function wire(box: HTMLElement) {
  $$<HTMLInputElement>("input[data-folder]", box).forEach(x => { x.onchange = () => { picks.set(x.dataset.folder!, x.checked); draw(); }; });
  const f = $maybe<HTMLFormElement>("#immForm", box);
  if (!f) return;
  f.onsubmit = e => { e.preventDefault(); void count(); };
  const url = $maybe<HTMLInputElement>("#immUrl", box), into = $<HTMLInputElement>("#immInto", box), who = $<HTMLSelectElement>("#immWho", box);
  if (url) url.oninput = () => { form.url = url.value; };
  into.oninput = () => { form.into = into.value; };
  who.onchange = () => { form.who = who.value; said = ""; draw(); };
}

// ---------------------------------------------------------------- what the buttons do
/** One thing at a time: a second press while the first is on its way does nothing. */
async function send(what: "count" | "start" | "cancel" | "forget", body?: object) {
  if (sending) return;
  sending = true; said = "";
  const at = document.activeElement?.id;
  $$<HTMLButtonElement>("#imm button").forEach(b => { b.disabled = true; });
  try {
    await within(api(`/api/import/immich/${what}`, { method: "POST", ...(body ? { body } : {}) }));
    if (what === "cancel") pausing = true; else { editing = false; form = blank(); picks.clear(); }
    asked++;                                // an answer that's on its way is from before this
    await refresh();
  } catch (e) {
    said = errText(e);
    await refresh().catch(() => { });
  } finally {
    sending = false;
    drawn = ""; draw();
    if (at && document.activeElement === document.body) ($maybe(`#imm #${at}:enabled`) ?? $maybe("#imm h3"))?.focus();
  }
}

async function count() {
  if (!d) return;
  const k = known(d), a = chosen(d), url = k?.url ?? $<HTMLInputElement>("#immUrl").value.trim();
  const key = k ? "" : $<HTMLInputElement>("#immKey").value.trim(), into = intoOf(d).trim();
  if (!url || (!k && !key)) { said = url ? "Enter the API key" : "Enter the address of Immich"; draw(); $(url ? "#immKey" : "#immUrl").focus(); return; }
  const from = k?.settings ? { connected: true } : { url, ...(key ? { key } : {}) };
  await send("count", { ...from, who: a.who, into: into === a.into ? "" : into });
}

const edit = (patch: Partial<Form> = {}) => {
  const st = d?.status;
  form = { ...blank(), who: st?.who ?? "", url: st?.url ?? "", ...patch };
  editing = true; said = ""; draw();
};

export const actions: Actions = {
  immOther: () => { form.other = true; form.url = ""; said = ""; draw(); $("#immUrl").focus(); },
  immBack: () => edit(),
  immRekey: () => { edit({ other: true }); $("#immKey").focus(); },
  immAnother: () => edit({ other: true, who: "", url: "" }),
  immCopy: () => void send("start", mineSaid()),
  immRecount: () => void send("count", {}),
  // After everything has come the key that was typed is forgotten: then only the one in Settings is left, and that's for the owner's own
  immNew: () => {
    const st = d?.status;
    if (!d || !st) return;
    if (st.key_kept) void send("start", {});
    else if (d.connected === st.url && st.who === "owner") void send("start", { connected: true, into: st.into });
    else edit();
  },
  immStop: () => void send("cancel"),
  immForget: () => {
    if (!d?.status || !confirm(d.status.state === "done" || d.status.state === "counted" ? "Forget the key? What came stays. For another count or import you enter it again."
      : "Forget the key? What came stays. The list of what hasn't come goes too, and this import can't go on without the key.")) return;
    void send("forget");
  },
};
