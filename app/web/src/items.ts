import type { Actions, Item } from "./types";
import { $, $maybe, UI, api, dirOf, esc, fmtBytes, fmtDate, guard, icon, snip, tgtEl, toast, typeName } from "./dom";
import { rerenderItems } from "./events";
import { pref } from "./prefs";
import { can, parseHash, render } from "./router";
import { S, sameAddress } from "./state";

export function extBadge(it: ThumbOf) { return `<span class="badge-ext">${esc((it.ext || "").replace(".", "") || it.kind || "file").slice(0, 5)}</span>`; }

/** A file's thumbnail, or a badge with its extension when it has none */
export type ThumbOf = Pick<Item, "id" | "kind" | "ext"> & { sensitive?: boolean | null };
export function thumbHTML(it: ThumbOf) {
  // A sensitive picture is blurred until tapped, for an account that blurs them. One that hides them gets the badge: the
  // NAS sends it no picture, but the browser may have kept one from before that was chosen.
  const sens = it.sensitive ? S.cfg.ui?.["photos.sensitive"] : "";
  const tryThumb = sens !== "hide" && (it.kind === "image" || it.kind === "pdf" || (S.cfg.thumb_exts || []).includes((it.ext || "").toLowerCase()));
  const page = ["pdf", "document", "spreadsheet", "presentation", "finance", "email"].includes(it.kind || "");     // white paper, dimmed in dark mode
  const img = tryThumb ? `<img${page ? ' class="page"' : ""} loading="lazy" decoding="async" src="/api/thumb/${it.id}" alt="" data-fallback="${esc((it.ext || "").replace(".", "") || it.kind)}">` : extBadge(it);
  return sens === "blur" ? `<span class="sens">${img}</span>` : img;
}

document.addEventListener("error", e => {
  const img = e.target;
  if (!(img instanceof HTMLElement)) return;
  if (img.tagName === "IMG" && img.dataset.fallback !== undefined && !img.dataset.failed) {
    img.dataset.failed = "1"; img.outerHTML = `<span class="badge-ext">${esc((img.dataset.fallback ?? "").slice(0, 5))}</span>`;
  }
}, true);

export const money = (a: number | string | null | undefined) => {
  if (a == null || a === "") return "";
  try { return Number(a).toLocaleString(undefined, { style: "currency", currency: UI.currency || "USD" }); }
  catch { return (Number(a) < 0 ? "-$" : "$") + Math.abs(Number(a)).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
};

export function dueChip(exp: string | null | undefined) {
  if (!exp) return "";
  const d = Math.round((new Date(exp + "T00:00:00").getTime() - new Date(new Date().toDateString()).getTime()) / 864e5);
  const cls = d < 0 ? "chip due over" : d <= 30 ? "chip due soon" : "chip due";
  const label = d < 0 ? `ended ${fmtDate(exp + "T00:00:00")}` : d === 0 ? "due today" : d <= 60 ? `due in ${d}d` : `ends ${fmtDate(exp + "T00:00:00")}`;
  return `<span class="${cls}">${esc(label)}</span>`;
}

export function chipsHTML(it: Item) {
  const dt = (it.doc_type ? `<span class="chip kind">${esc(typeName(it.doc_type))}</span>` : "") + (it.amount != null ? `<span class="chip kind">${money(it.amount)}</span>` : "") + dueChip(it.expires);
  const c = dt + (it.category ? `<span class="chip cat">${esc(it.category)}</span>` : "");
  const t = (it.tags || []).slice(0, 6).map((x: string) => `<span class="chip">${esc(x)}</span>`).join("");
  const l = it.locked ? `<span class="chip lock" title="Edited by you; the AI won't change it">${icon("lock")}edited</span>` : "";
  return c || t || l ? `<div class="chips">${c}${t}${l}</div>` : "";
}

export function where(it: Item) { return esc(dirOf(it.path) || "/"); }

// A NAS photo with a same-named short video next to it (iPhone export) plays like a Live Photo, and a video plays a preview
// under the mouse: where the options for photos and videos say so, as on the Photos page (nasTile, photoTile in photos.ts).
// As they come, a video doesn't
export const tnHTML = (it: Item) => it.live_id && pref("photos.live")
  ? `<div class="tn islive" data-live-src="/api/file/${it.live_id}">${thumbHTML(it)}<span class="livebadge">LIVE</span></div>`
  : it.kind === "video" && pref("photos.autoplay") ? `<div class="tn hoverplay" data-live-src="/api/file/${it.id}">${thumbHTML(it)}</div>`
  : `<div class="tn">${thumbHTML(it)}</div>`;

/** Browse's and Search's lists are rows of two lines in columns, unless the page's options ask for the roomy cards */
const dense = () => { const r = parseHash().route; return S.layout === "list" && (r === "browse" && !pref("browse.roomy") || r === "search" && !pref("search.roomy")); };

/** The words found, as a row's second line. It's cut at the end, so what comes long before the first of them is left out */
function why(s: string) {
  const at = s.indexOf("<mark>");
  // only what comes before the mark is looked through for a place to cut: the found word itself is never cut into
  const c = at > 30 ? s.slice(at - 24, at).search(/\s/) : 0;
  return `…${snip(at > 30 ? s.slice(c < 0 ? at : at - 24 + c + 1) : s)}…`;
}

/** The color of the small tag with a file's type on its picture */
const EXT_TONE: Record<string, string> = { pdf: "pdf", document: "doc", spreadsheet: "xls", finance: "xls", image: "img" };

/** The three dots of a file's menu (filemenu.ts) */
const dots = (it: Item) => `<button type="button" class="x fmenu" data-act="fileMenu" data-id="${it.id}" aria-haspopup="menu" aria-label="More for ${esc(it.name)}">⋯</button>`;

function rowHTML(it: Item, ck: string) {
  const type = it.doc_type ? typeName(it.doc_type) : "", ext = (it.ext || "").replace(".", "").slice(0, 4);
  let facts = [esc(type.charAt(0).toUpperCase() + type.slice(1)), esc(it.correspondent), money(it.amount)].filter(Boolean);
  if (!facts.length) facts = [it.title ? esc(it.name) : "", where(it)].filter(Boolean);        // nothing is known about it yet
  else if (parseHash().route === "search") facts.push(where(it));                              // what's found comes from all over
  const found = parseHash().route === "search" && pref("search.snippets") && it.snippet;
  const open = S.current?.id === it.id && $("#pv").classList.contains("open");
  return `<div class="it ${S.sel.has(it.id) ? "sel" : ""}${open ? " on" : ""}" data-act="open" data-id="${it.id}">${ck}
    <span class="tnbox">${tnHTML(it)}${ext ? `<em class="ext ${EXT_TONE[it.kind ?? ""] ?? ""}">${esc(ext)}</em>` : ""}</span>
    <div class="grow"><div class="name" title="${esc(parseHash().route === "search" ? it.path : it.name)}">${esc(it.title || it.name)}</div><div class="path">${found ? why(found) : facts.join(" · ")}</div></div>
    ${it.expires ? `<span class="c-due">${dueChip(it.expires)}</span>` : `<span class="c-due none" aria-hidden="true">–</span>`}
    <span class="c-size">${fmtBytes(it.size)}</span><span class="c-date">${fmtDate(it.mtime)}</span>${dots(it)}</div>`;
}

export function itemHTML(it: Item) {
  S.byId.set(it.id, it);
  const ck = S.selecting ? `<input type="checkbox" class="ck" data-act="pick" data-id="${it.id}" ${S.sel.has(it.id) ? "checked" : ""}>` : "";
  if (S.layout === "grid")
    return `<div class="it ${S.sel.has(it.id) ? "sel" : ""}" data-act="open" data-id="${it.id}">${ck}${tnHTML(it)}<div class="cap" title="${esc(it.name)}">${esc(it.title || it.name)}</div>${dots(it)}</div>`;
  if (dense()) return rowHTML(it, ck);
  return `<div class="it ${S.sel.has(it.id) ? "sel" : ""}" data-act="open" data-id="${it.id}">${ck}
    ${tnHTML(it)}
    <div class="grow"><div class="name">${esc(it.title || it.name)}</div>
      <div class="path">${it.title ? esc(it.name) + " · " : ""}${it.correspondent ? esc(it.correspondent) + " · " : ""}${where(it)} · ${fmtBytes(it.size)} · ${fmtDate(it.doc_date ? it.doc_date + "T00:00:00" : it.mtime)}</div>
      ${it.summary ? `<div class="sum">${esc(it.summary)}</div>` : ""}
      ${it.snippet ? `<div class="snip">…${snip(it.snippet)}…</div>` : ""}
      ${chipsHTML(it)}</div>${dots(it)}</div>`;
}

// Long lists are drawn a screenful at a time: the first CHUNK now, the next when the reader
// scrolls near the end (a marker at the bottom is watched). A folder of 3,000 files opens as fast
// as one of 150. Selecting "All on page" still works from S.results, not from what's drawn.
const CHUNK = 150;
const LATER = new Map<string, () => [string, boolean]>();       // the next screenful, and whether more is left
let laterN = 0;
const growMore = new IntersectionObserver(entries => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    const mark = e.target as HTMLElement, key = mark.dataset.k ?? "", next = LATER.get(key);
    growMore.unobserve(mark);
    if (!next) { mark.remove(); continue; }
    const [now, more] = next();
    mark.insertAdjacentHTML("beforebegin", now);
    if (more) growMore.observe(mark); else { LATER.delete(key); mark.remove(); }
  }
}, { rootMargin: "1200px 0px" });
new MutationObserver(() => document.querySelectorAll<HTMLElement>(".growmark:not([data-w])").forEach(m => { m.dataset.w = "1"; growMore.observe(m); }))
  .observe(document.documentElement, { childList: true, subtree: true });

/** A long list's HTML: a screenful now, or as many as were `shown` before, and the rest as the reader gets there */
export function growingHTML<T>(all: T[], one: (x: T) => string, shown = 0) {
  const first = Math.max(CHUNK, shown);
  if (all.length <= first + CHUNK / 2) return all.map(x => one(x)).join("");
  if (LATER.size > 20) LATER.clear();                   // lists already replaced
  const key = String(++laterN), rest = all.slice(first);
  LATER.set(key, () => [rest.splice(0, CHUNK).map(x => one(x)).join(""), rest.length > 0]);
  return `${all.slice(0, first).map(x => one(x)).join("")}<div class="growmark" data-k="${key}" aria-hidden="true"></div>`;
}

export function itemsHTML(items: Item[]) {
  const cls = dense() ? `list rows${S.selecting ? " picking" : ""}` : S.layout;
  const head = dense() ? `<div class="rowhd"><span></span><span>Name</span><span class="c-due">Needs you by</span><span class="c-size">Size</span><span class="c-date">Changed</span><span></span></div>` : "";
  return `<div class="${cls}">${head}${growingHTML(items, itemHTML)}</div>`;
}

export function layoutButtons() {
  // Browse and Search have the two views as one control, and Select in their More menu: while selecting, it's ended from the bar below
  return `<span class="viewseg">${(["list", "grid"] as const).map(v =>
    `<button class="${S.layout === v ? "on" : ""}" data-act="layout" data-v="${v}" aria-label="${v === "list" ? "List" : "Grid"}" aria-pressed="${S.layout === v}">${icon(v)}</button>`).join("")}</span>`;
}

/** Everything selected is a PDF or a picture */
const canCombine = () => { const k = S.results.filter(r => S.sel.has(r.id)); return k.length === S.sel.size && k.every(r => r.kind === "pdf" || r.kind === "image"); };

/** How many things are being done to the ticked files right now (atWork). Meanwhile a line says so in the bar's place: the bar is
 *  there, for the files that are ticked, but not to be seen or pressed. */
let busy = 0;
const showBar = (bar: HTMLElement | null) => { if (bar) bar.style.display = busy ? "none" : ""; };

/** A line of the bar's More: its button's attributes, icon, words, and whether it needs something ticked */
export type BarMore = [attrs: string, icon: string, label: string, needsPick?: boolean];
export interface SelBar {
  n: number;
  /** The attributes of each button; null where this account may not, and it's left out */
  move: string | null; album: string | null; offline: string | null; share: string | null; trash: string | null;
  more: BarMore[];
  done: string;
  /** What a page does itself, for its data-sel buttons */
  run?: Record<string, () => unknown>;
}

/** The one bar for what's ticked: in Browse, Search, Photos and an album */
export function selBar(o: SelBar) {
  let bar = $maybe(".bulkbar");
  if (!bar) { bar = document.createElement("div"); bar.className = "bulkbar"; bar.setAttribute("role", "toolbar"); bar.setAttribute("aria-label", "Selected files"); document.body.appendChild(bar); }
  const off = (needs: boolean) => needs && !o.n ? " disabled" : "";
  const button = (attrs: string | null, ic: string, word: string, label: string, needs = true, cls = "") =>
    attrs === null ? "" : `<button type="button" class="selb${cls}" ${attrs} aria-label="${label}" title="${label}"${off(needs)}>${icon(ic)}<span>${word}</span></button>`;
  bar.innerHTML = `<strong role="status">${o.n.toLocaleString()} selected</strong>${button(o.move, "folder", "Move", "Move to…")}${button(o.album, "album", "Album", "Add to album")}${button(o.offline, "offline", "Offline", "Keep offline")}${button(o.share, "link", "Share", "Share a link…")}${button(o.trash, "trash", "Trash", "Move to Trash", true, " danger")}${o.more.length ? `<details class="bmore"><summary class="selb" aria-label="More" title="More">${icon("more")}<span>More</span></summary><span>${o.more.map(([attrs, ic, label, needs]) => `<button type="button" ${attrs}${off(needs ?? true)}>${icon(ic)}<span>${label}</span></button>`).join("")}</span></details>` : ""}${button(o.done, "x", "Done", "Done", false)}`;
  bar.onclick = e => { void o.run?.[(e.target as Element).closest<HTMLButtonElement>("[data-sel]:not(:disabled)")?.dataset.sel ?? ""]?.(); };
  showBar(bar);
}

export function updateBulk() {
  const n = S.sel.size;
  if (!n && !S.selecting) { $maybe(".bulkbar")?.remove(); return; }
  // what may be done to the ones selected, as far as they're on this page (the NAS asks again for each)
  const paths = S.results.filter(r => S.sel.has(r.id)).map(r => r.path), edit = can("organize", ...paths);
  const more: BarMore[] = [
    ...(edit ? [['data-act="bulkAddTag"', "plus", "Add tag"], ['data-act="bulkRmTag"', "x", "Remove tag"], ['data-act="bulkCat"', "rules", "Set category"], ['data-act="bulkRename"', "pen", "Rename…"]] as BarMore[] : []),
    ...(n && canCombine() && can("add", ...paths) ? [['data-act="pdSel"', "dupes", n > 1 ? "Combine into a PDF" : "Edit pages"] as BarMore] : []),
    ['data-act="selAll"', "check", "All on page", false], ['data-act="selClear"', "circle", "Clear"],
  ];
  selBar({
    n, more, done: 'data-act="selecting"', album: 'data-act="albumAddSel"', offline: 'data-act="keepOfflineSel"',
    move: edit ? 'data-act="fsMoveSel"' : null, share: can("share", ...paths) ? 'data-act="shareSel"' : null, trash: can("delete", ...paths) ? 'data-act="fsTrashSel"' : null,
  });
}

/** "1 file", "3,000 files" */
export const nFiles = (n: number) => `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;

/** What's done to many files at once takes the NAS a while when they are thousands. As long as it does, a line says so, as one
 *  does for an upload, and the bar over the ticked files is away: pressed again meanwhile, it sent the same files off once more.
 *  It's back after, on whatever page has one by then, for what is ticked there. */
export async function atWork<T>(what: string, run: () => Promise<T>): Promise<T> {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = what; document.body.appendChild(t);
  busy++; showBar($maybe<HTMLElement>(".bulkbar"));
  try { return await run(); } finally { busy--; t.remove(); showBar($maybe<HTMLElement>(".bulkbar")); }
}

export async function bulkEdit(body: { add_tags?: string[]; remove_tags?: string[]; category?: string }) {
  await guard(async () => {
    // The files and the page as they are when it's pressed. Once the NAS has answered another page may be open, with ticks of its
    // own: that one isn't drawn again, which would lose what's typed or half done there
    const ids = [...S.sel], here = sameAddress();
    await atWork(`Updating ${nFiles(ids.length)}…`, () => api("/api/items/bulk", { method: "POST", body: { ids, ...body } }));
    toast(`Updated ${nFiles(ids.length)}`); if (here()) render();
  });
}

export function chooseCategory() {
  return new Promise<{ v: string } | null>(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal"><h2>Set category</h2><select id="bcat" aria-label="Category" style="width:100%"><option value="">(none)</option>${S.cfg.categories.map(c => `<option>${esc(c)}</option>`).join("")}</select><div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button><button class="primary" data-m="ok">Apply</button></div></div>`;
    bg.onclick = e => { const m = tgtEl(e).dataset.m; if (e.target === bg || m === "cancel") { bg.remove(); res(null); } if (m === "ok") { const v = $<HTMLInputElement>("#bcat").value; bg.remove(); res({ v }); } };
    document.body.appendChild(bg);
  });
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  pick: (el, e) => { e.stopPropagation(); const id = Number(el.dataset.id); el.checked ? S.sel.add(id) : S.sel.delete(id); el.closest(".it")?.classList.toggle("sel", el.checked); updateBulk(); },
  selecting: () => { S.selecting = !S.selecting; if (!S.selecting) S.sel.clear(); updateBulk(); rerenderItems(); },
  selAll: () => { S.results.forEach(r => S.sel.add(r.id)); S.selecting = true; rerenderItems(); updateBulk(); },
  selClear: () => { S.sel.clear(); updateBulk(); rerenderItems(); },
  bulkAddTag: () => { const t = prompt("Tag to add to the selected files:"); if (t && t.trim()) bulkEdit({ add_tags: [t.trim()] }); },
  bulkRmTag: () => { const t = prompt("Tag to remove from the selected files:"); if (t && t.trim()) bulkEdit({ remove_tags: [t.trim()] }); },
  bulkCat: async () => { const r = await chooseCategory(); if (r) bulkEdit({ category: r.v }); },
} satisfies Actions;
