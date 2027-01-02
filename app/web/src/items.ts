// Files as the lists show them: what a row, a card and a picture say of a file, what's ticked, and what's done to the ticked ones. Drawn by
// the parts in ui/ (ItemList, ItemRow, ItemCard, Thumb, GrowingList, SelBar). Pages that still put their own together as text, and the
// add-ons, have the same as strings here (thumbHTML, dueChip, itemsHTML...): tests/test_web_parts.py holds the two together
import { mount, unmount } from "svelte";
import type { Actions, Item } from "./types";
import { $, $$, $maybe, UI, api, dirOf, esc, fmtBytes, fmtDate, guard, icon, tgtEl, toast, typeName } from "./dom";
import { pref } from "./prefs";
import { can, isComponent, parseHash, render } from "./router";
import { endsWith } from "./signed-out";
import { S, sameAddress, setAtWork, setBar, setResults, setSel, setSelecting } from "./state";
import type { Row } from "./ui/Menu.svelte";
import SelBar from "./ui/SelBar.svelte";

export type ThumbOf = Pick<Item, "id" | "kind" | "ext"> & { sensitive?: boolean | null };

/** A file's thumbnail, or only a badge with its extension when it has none (src is null) */
export function pictureOf(it: ThumbOf) {
  // A sensitive picture is blurred until tapped, for an account that blurs them. One that hides them gets the badge: the
  // NAS sends it no picture, but the browser may have kept one from before that was chosen.
  const sens = it.sensitive ? S.cfg.ui?.["photos.sensitive"] : "";
  const has = sens !== "hide" && (it.kind === "image" || it.kind === "pdf" || (S.cfg.thumb_exts || []).includes((it.ext || "").toLowerCase()));
  return {
    src: has ? `/api/thumb/${it.id}` : null, blurred: sens === "blur", badge: ((it.ext || "").replace(".", "") || it.kind || "file").slice(0, 5),
    page: ["pdf", "document", "spreadsheet", "presentation", "finance", "email"].includes(it.kind || ""),     // white paper, dimmed in dark mode
  };
}

export const extBadge = (it: ThumbOf) => `<span class="badge-ext">${esc(pictureOf(it).badge)}</span>`;
export function thumbHTML(it: ThumbOf) {
  const p = pictureOf(it);
  const img = p.src ? `<img${p.page ? ' class="page"' : ""} loading="lazy" decoding="async" src="${p.src}" alt="" data-fallback="${esc(p.badge)}">` : extBadge(it);
  return p.blurred ? `<span class="sens">${img}</span>` : img;
}

// A picture that was written as text and didn't come: a badge in its place. ui/Thumb.svelte sees to its own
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

/** When a document ends or is due, in words */
export function dueOf(exp: string | null | undefined) {
  if (!exp) return null;
  const d = Math.round((new Date(exp + "T00:00:00").getTime() - new Date(new Date().toDateString()).getTime()) / 864e5);
  return {
    look: d < 0 ? "chip due over" : d <= 30 ? "chip due soon" : "chip due",
    text: d < 0 ? `ended ${fmtDate(exp + "T00:00:00")}` : d === 0 ? "due today" : d <= 60 ? `due in ${d}d` : `ends ${fmtDate(exp + "T00:00:00")}`,
  };
}
export const dueChip = (exp: string | null | undefined) => { const due = dueOf(exp); return due ? `<span class="${due.look}">${esc(due.text)}</span>` : ""; };

/** What a card says of a file in chips: its type, amount and date, its category, and the first of its tags */
export const chipsOf = (it: Item): { look: string; text: string }[] => [
  ...(it.doc_type ? [{ look: "chip kind", text: typeName(it.doc_type) }] : []),
  ...(it.amount != null ? [{ look: "chip kind", text: money(it.amount) }] : []),
  ...[dueOf(it.expires)].filter(due => due !== null),
  ...(it.category ? [{ look: "chip cat", text: it.category }] : []),
  ...(it.tags || []).slice(0, 6).map(text => ({ look: "chip", text })),
];
const chipsHTML = (it: Item) => {
  const all = chipsOf(it).map(c => `<span class="${c.look}">${esc(c.text)}</span>`).join("") + (it.locked ? `<span class="chip lock" title="Edited by you; the AI won't change it">${icon("lock")}edited</span>` : "");
  return all ? `<div class="chips">${all}</div>` : "";
};

export const where = (it: Item) => dirOf(it.path) || "/";

// A NAS photo with a same-named short video next to it (iPhone export) plays like a Live Photo, and a video plays a preview
// under the mouse: where the options for photos and videos say so, as on the Photos page (nasTile, photoTile in photos.ts).
// As they come, a video doesn't
export const movingOf = (it: Item) => it.live_id && pref("photos.live") ? { look: "islive", src: `/api/file/${it.live_id}` }
  : it.kind === "video" && pref("photos.autoplay") ? { look: "hoverplay", src: `/api/file/${it.id}` } : null;
const tnHTML = (it: Item) => {
  const m = movingOf(it);
  return `<div class="tn${m ? ` ${m.look}" data-live-src="${m.src}` : ""}">${thumbHTML(it)}${m?.look === "islive" ? `<span class="livebadge">LIVE</span>` : ""}</div>`;
};

/** How Browse and Search show their files: tiles, or rows of two lines in columns unless the page's options ask for the roomy cards */
export const lookOf = (route: string, layout: string) => layout === "grid" ? "grid" : route === "browse" && !pref("browse.roomy") || route === "search" && !pref("search.roomy") ? "rows" : "cards";
const look = () => lookOf(parseHash().route, S.layout);

/** Words that the NAS marks what was found in (<mark>), in pieces */
export function foundIn(s: string) {
  let hit = false;
  return s.split(/(<\/?mark>)/).flatMap(text => { if (!/^<\/?mark>$/.test(text)) return text ? [{ text, hit }] : []; hit = text === "<mark>"; return []; });
}
const foundHTML = (s: string) => foundIn(s).map(p => p.hit ? `<mark>${esc(p.text)}</mark>` : esc(p.text)).join("");

/** The words found, as a row's second line. It's cut at the end, so what comes long before the first of them is left out */
export function why(s: string) {
  const at = s.indexOf("<mark>");
  // only what comes before the mark is looked through for a place to cut: the found word itself is never cut into
  const c = at > 30 ? s.slice(at - 24, at).search(/\s/) : 0;
  return `…${at > 30 ? s.slice(c < 0 ? at : at - 24 + c + 1) : s}…`;
}

/** The color of the small tag with a file's type on its picture */
const EXT_TONE: Record<string, string> = { pdf: "pdf", document: "doc", spreadsheet: "xls", finance: "xls", image: "img" };
/** That tag */
export const tagOf = (it: Item) => { const text = (it.ext || "").replace(".", "").slice(0, 4); return text ? { look: `ext ${EXT_TONE[it.kind ?? ""] ?? ""}`, text } : null; };

/** A row's second line: what's known of the file, and where it is when nothing is known yet, or it was searched for (what's found comes from all over) */
export function factsOf(it: Item, searched: boolean) {
  const type = it.doc_type ? typeName(it.doc_type) : "", known = [type.charAt(0).toUpperCase() + type.slice(1), it.correspondent, money(it.amount)].filter(Boolean);
  return (known.length ? [...known, searched ? where(it) : ""] : [it.title ? it.name : "", where(it)]).filter(Boolean).join(" · ");
}
/** The words that were found in it, where Search shows them */
export const whyOf = (it: Item, searched: boolean) => searched && pref("search.snippets") && it.snippet ? why(it.snippet) : "";
/** A roomy card's second line */
export const lineOf = (it: Item) => [it.title ? it.name : "", it.correspondent, where(it), fmtBytes(it.size), fmtDate(it.doc_date ? it.doc_date + "T00:00:00" : it.mtime)].filter((x, i) => i > 1 || x).join(" · ");

/** The three dots of a file's menu (filemenu.ts) */
const dots = (it: Item) => `<button type="button" class="x fmenu" data-act="fileMenu" data-id="${it.id}" aria-haspopup="menu" aria-label="More for ${esc(it.name)}">⋯</button>`;

function rowHTML(it: Item, ck: string) {
  const searched = parseHash().route === "search", tag = tagOf(it), found = whyOf(it, searched);
  return `<div class="it ${S.sel.has(it.id) ? "sel" : ""}${S.openItem === it.id ? " on" : ""}" data-act="open" data-id="${it.id}">${ck}
    <span class="tnbox">${tnHTML(it)}${tag ? `<em class="${tag.look}">${esc(tag.text)}</em>` : ""}</span>
    <div class="grow"><div class="name" title="${esc(searched ? it.path : it.name)}">${esc(it.title || it.name)}</div><div class="path">${found ? foundHTML(found) : esc(factsOf(it, searched))}</div></div>
    ${it.expires ? `<span class="c-due">${dueChip(it.expires)}</span>` : `<span class="c-due none" aria-hidden="true">–</span>`}
    <span class="c-size">${fmtBytes(it.size)}</span><span class="c-date">${fmtDate(it.mtime)}</span>${dots(it)}</div>`;
}

export function itemHTML(it: Item) {
  S.byId.set(it.id, it);
  const ck = S.selecting ? `<input type="checkbox" class="ck" data-act="pick" data-id="${it.id}" ${S.sel.has(it.id) ? "checked" : ""}>` : "", how = look();
  if (how === "rows") return rowHTML(it, ck);
  const inside = how === "grid" ? `${tnHTML(it)}<div class="cap" title="${esc(it.name)}">${esc(it.title || it.name)}</div>` : `
    ${tnHTML(it)}
    <div class="grow"><div class="name">${esc(it.title || it.name)}</div>
      <div class="path">${esc(lineOf(it))}</div>
      ${it.summary ? `<div class="sum">${esc(it.summary)}</div>` : ""}
      ${it.snippet ? `<div class="snip">…${foundHTML(it.snippet)}…</div>` : ""}
      ${chipsHTML(it)}</div>`;
  return `<div class="it ${S.sel.has(it.id) ? "sel" : ""}" data-act="open" data-id="${it.id}">${ck}${inside}${dots(it)}</div>`;
}

// Long lists are drawn a screenful at a time: the first CHUNK now, the next when the reader
// scrolls near the end (a marker at the bottom is watched). A folder of 3,000 files opens as fast
// as one of 150. Selecting "All on page" still works from S.results, not from what's drawn.
export const CHUNK = 150;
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
  const how = look(), cls = how === "rows" ? `list rows${S.selecting ? " picking" : ""}` : S.layout;
  const head = how === "rows" ? `<div class="rowhd"><span></span><span>Name</span><span class="c-due">Needs you by</span><span class="c-size">Size</span><span class="c-date">Changed</span><span></span></div>` : "";
  return `<div class="${cls}">${head}${growingHTML(items, itemHTML)}</div>`;
}

export function layoutButtons() {
  // Browse and Search have the two views as one control, and Select in their More menu: while selecting, it's ended from the bar below
  return `<span class="viewseg">${(["list", "grid"] as const).map(v =>
    `<button class="${S.layout === v ? "on" : ""}" data-act="layout" data-v="${v}" aria-label="${v === "list" ? "List" : "Grid"}" aria-pressed="${S.layout === v}">${icon(v)}</button>`).join("")}</span>`;
}

/** Everything selected is a PDF or a picture */
const canCombine = () => { const k = S.results.filter(r => S.sel.has(r.id)); return k.length === S.sel.size && k.every(r => r.kind === "pdf" || r.kind === "image"); };

/** What a button of the bar does: an action that's pressed by its name (events.ts), or what the page does itself */
type Press = Pick<Row, "act" | "data" | "press">;
/** The bar for what's ticked. A button is null where this account may not do that, and is left out */
export interface Bar {
  n: number;
  move: Press | null; album: Press | null; offline: Press | null; share: Press | null; trash: Press | null;
  /** Its More. A line needs something ticked, unless it says `always` */
  more: (Row & { always?: boolean })[];
  done: Press;
}

/** The one bar for what's ticked: in Browse, Search, Photos and an album (ui/SelBar.svelte). It's there from the first tick until noBar(), and follows what it's told */
let bar: Record<string, unknown> | null = null;
export function selBar(o: Bar) { setBar(o); bar ??= mount(SelBar, { target: document.body }); }
export function noBar() { if (bar) void unmount(bar); bar = null; setBar(null); }
endsWith(noBar);

export function updateBulk() {
  const n = S.sel.size;
  if (!n && !S.selecting) { noBar(); return; }
  // what may be done to the ones selected, as far as they're on this page (the NAS asks again for each)
  const paths = S.results.filter(r => S.sel.has(r.id)).map(r => r.path), edit = can("organize", ...paths);
  selBar({
    n, done: { act: "selecting" }, album: { act: "albumAddSel" }, offline: { act: "keepOfflineSel" },
    move: edit ? { act: "fsMoveSel" } : null, share: can("share", ...paths) ? { act: "shareSel" } : null, trash: can("delete", ...paths) ? { act: "fsTrashSel" } : null,
    more: [
      ...(edit ? [{ act: "bulkAddTag", icon: "plus", label: "Add tag" }, { act: "bulkRmTag", icon: "x", label: "Remove tag" }, { act: "bulkCat", icon: "rules", label: "Set category" }, { act: "bulkRename", icon: "pen", label: "Rename…" }] : []),
      ...(n && canCombine() && can("add", ...paths) ? [{ act: "pdSel", icon: "dupes", label: n > 1 ? "Combine into a PDF" : "Edit pages" }] : []),
      { act: "selAll", icon: "check", label: "All on page", always: true }, { act: "selClear", icon: "circle", label: "Clear" },
    ],
  });
}

// ---------------------------------------------------------------- what's ticked, and what's known of a file, changed
// A page made of parts follows S (state.ts) by itself. One that's still drawn as text is drawn again here, as far as it has to be

/** Browse's and Search's list, and the buttons over it, drawn as text once more */
export function rerenderItems() {
  const r = $("#results"); if (!r || isComponent()) return;
  const { route } = parseHash();
  if (route === "search" || route === "browse") { if (S.results.length) r.innerHTML = itemsHTML(S.results); }
  $$(".toolbar .right").forEach(el => { const keep = [...el.children].filter(c => !c.matches("[data-act=layout],[data-act=selecting],.viewseg")); el.innerHTML = layoutButtons(); keep.forEach(c => el.appendChild(c)); });
}
const oldRow = (id: number) => isComponent() ? null : $maybe(`#results .it[data-id="${id}"]`);

/** A file is ticked, or its tick taken away */
export function pickItem(id: number, on = !S.sel.has(id)) {
  setSel(on ? [...S.sel, id] : [...S.sel].filter(x => x !== id));
  const row = oldRow(id), ck = row && $maybe<HTMLInputElement>(".ck", row);
  row?.classList.toggle("sel", on); if (ck) ck.checked = on;
  updateBulk();
}
/** Nothing is ticked: before another list takes the place of the one on the screen, which could still be ticked while that one came */
export function untick() { setSel([]); updateBulk(); }
/** Files can be ticked, beginning with this one: Select in its menu */
export function startPicking(id: number) { setSelecting(true); setSel([...S.sel, id]); rerenderItems(); updateBulk(); }

/** Something of a file has changed: every list that shows it says so */
export function patchItem(id: number, patch: Partial<Item>) {
  const it = S.byId.get(id); if (!it) return;
  Object.assign(it, patch);                                  // for whoever else holds on to it: an album, Home
  if (S.results.some(r => r.id === id)) setResults(S.results.map(r => r.id === id ? { ...r, ...patch } : r), false);
  const row = oldRow(id); if (row) row.outerHTML = itemHTML(it);
}

/** "1 file", "3,000 files" */
export const nFiles = (n: number) => `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;

/** What's done to many files at once takes the NAS a while when they are thousands. As long as it does, a line says so, as one
 *  does for an upload, and the bar over the ticked files is away: pressed again meanwhile, it sent the same files off once more.
 *  It's back after, on whatever page has one by then, for what is ticked there. */
export async function atWork<T>(what: string, run: () => Promise<T>): Promise<T> {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = what; document.body.appendChild(t);
  setAtWork(S.atWork + 1);
  try { return await run(); } finally { setAtWork(S.atWork - 1); t.remove(); }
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
  pick: (el, e) => { e.stopPropagation(); pickItem(Number(el.dataset.id), el.checked); },
  selecting: () => { setSelecting(!S.selecting); if (!S.selecting) setSel([]); updateBulk(); rerenderItems(); },
  selAll: () => { setSel([...S.sel, ...S.results.map(r => r.id)]); setSelecting(true); rerenderItems(); updateBulk(); },
  selClear: () => { setSel([]); updateBulk(); rerenderItems(); },
  bulkAddTag: () => { const t = prompt("Tag to add to the selected files:"); if (t && t.trim()) bulkEdit({ add_tags: [t.trim()] }); },
  bulkRmTag: () => { const t = prompt("Tag to remove from the selected files:"); if (t && t.trim()) bulkEdit({ remove_tags: [t.trim()] }); },
  bulkCat: async () => { const r = await chooseCategory(); if (r) bulkEdit({ category: r.v }); },
} satisfies Actions;
