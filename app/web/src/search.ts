// Search: what its page (pages/Search.svelte) asks of the NAS and says of a search, and the box in the top line with its suggestions, which is
// there on every page and stays old code until the frame moves
import type { Actions, FacetRow, Facets, Params, PersonPage, PhotoSearch, PictureHits, SearchResult, Suggestions } from "./types";
import { $, KIND_LABEL, api, errText, esc, guard, icon, ls, qs, typeName } from "./dom";
import { pref } from "./prefs";
import { thumbHTML, untick } from "./items";
import { nasTile, photoTile } from "./photos";
import { go, limited, parseHash, setParams } from "./router";
import { S, onPage, setLayout, setResults } from "./state";

export const FILTER_KEYS = ["person", "kind", "doc_type", "correspondent", "category", "tag", "folder", "ext", "date_from", "date_to", "size_min", "size_max"];
/** A size as it goes to the NAS, which reads megabytes with a point: a phone's number keys have a comma where its language
 *  writes one, so "0,5" is a half. Not where the comma could as well part the thousands ("1,024") or stands beside a point
 *  ("1.024,5"): what's meant there is a guess, so it goes as it was typed and the NAS says that it can't read it */
export const megabytes = (typed: string) => /^[+-]?\d*,\d+$/.test(typed) && !/^[+-]?[1-9]\d{0,2},\d{3}$/.test(typed) ? typed.replace(",", ".") : typed;

export const CSV_KEYS = ["person", "kind", "category", "tag", "doc_type", "correspondent"];
/** The values of one of those, which go with commas between them. A sender or tag can have a comma of its own
 *  ("Acme, Inc."): one with a space after it, or nothing, is part of the name, and only a bare comma parts two, as the NAS reads them */
export const csvValues = (v: string | undefined) => (v || "").split(/,(?![ ,]|$)/).filter(x => /[^\s,]/.test(x));

/** The search's own parameters plus this account's defaults (Search's options) */
function withDefaults(p: Params): Params {
  const out: Params = { ...p };
  if (!out.sort) { const d = pref("search.sort"); if (d !== "relevance" || p.q) out.sort = d === "relevance" ? "" : d; }
  if (pref("search.mode") === "exact" && p.q && !p.mode) { out.mode = "keyword"; out.exact = "1"; }
  // an ending says the kind as well: whoever asks for .dmg files wants to see them, archives left out or not
  if (!p.kind && !p.ext && pref("search.exclude_kinds").length) out.not_kind = pref("search.exclude_kinds").join(",");
  if (!p.category && pref("search.exclude_categories").length) out.not_category = pref("search.exclude_categories").join(",");
  for (const k of Object.keys(out)) if (out[k] === "") delete out[k];
  return out;
}

/** The sort and the mode a search gets when its address names none: this account's Search options, else the
 *  usual ones. A choice on the results page is written into the address only when it differs from these, so it
 *  holds against the account's option, and an address (or a saved search) says nothing it doesn't need to. */
export const usualSort = (p: Params) => withDefaults({ ...p, sort: "" }).sort || (p.q ? "relevance" : "newest");
export const usualMode = (p: Params) => withDefaults({ ...p, mode: "" }).mode || "hybrid";

/** What the page is drawn from: the search as its address has it, and the NAS's answers as they come. The page is there at once, so none of them is
 *  waited for, and one that comes after the page was left writes nothing */
export async function loadSearch(params: Params) {
  S.params = params; setResults([]); S.offset = 0;
  setLayout(pref("search.layout"));
  const q = params.q;
  if (q) rememberSearch(q);
  $<HTMLInputElement>("#q").value = q || "";
  return {
    params, recent: q ? [] : recentSearches(),
    named: params.person ? nameThem(csvValues(params.person)) : null,
    filters: loadFacets(),
    // Immich's photos are everybody's: an account that's kept to some folders gets none of them
    photos: q && S.cfg.immich && !limited() ? loadPhotoStrip(q) : null,
    pictures: q && S.cfg.pictures && !params.kind ? loadPictureStrip(q) : null,
    // Refused (a size or a date the NAS can't read): it says why where the results would be, until it's put right
    results: loadResults().then(result => ({ result }), (e: unknown) => ({ failed: errText(e) })),
  };
}
export type SearchData = Awaited<ReturnType<typeof loadSearch>>;

// ---------------------------------------------------------------- recent searches (this browser)
const RECENT = "recentSearches";
export function recentSearches(): string[] { if (!pref("search.history")) return []; try { return JSON.parse(ls(RECENT) || "[]") as string[]; } catch { return []; } }
function rememberSearch(q: string) {
  if (!pref("search.history")) return;
  ls(RECENT, JSON.stringify([q, ...recentSearches().filter(x => x.toLowerCase() !== q.toLowerCase())].slice(0, 10)));
}
export const forgetSearches = () => ls(RECENT, "[]");

// ---------------------------------------------------------------- suggestions while typing
let sugT: ReturnType<typeof setTimeout> | undefined, sugSeq = 0, sugIdx = -1;
/** It can have the focus itself (not by Tab): Safari takes the focus out of the box when a link in the list is pressed, and Home's
 *  search box on a phone is a round button without it. The list went from under the finger, and the press came to nothing */
function sugBox() { let b = document.getElementById("sugbox"); if (!b) { b = document.createElement("div"); b.id = "sugbox"; b.className = "sugbox"; b.tabIndex = -1; b.setAttribute("role", "listbox"); $("#qform").appendChild(b); } return b; }
/** The list goes, and with it what's still on its way: suggestions the NAS hasn't answered yet, and those for a letter typed just now. They were
 *  drawn when they arrived: over the results, after Enter. */
export function closeSuggest() { clearTimeout(sugT); sugSeq++; document.getElementById("sugbox")?.remove(); sugIdx = -1; }
async function suggest(q: string) {
  const seq = ++sugSeq;
  if (q.length < 2) {
    const r = recentSearches();
    if (!r.length || q) { closeSuggest(); return; }
    sugBox().innerHTML = `<div class="sughead">Recent searches</div>${r.slice(0, 6).map(x => `<a class="sug" href="#/search?q=${encodeURIComponent(x)}">${icon("history")}<span>${esc(x)}</span></a>`).join("")}`;
    return;
  }
  const d = await api<Suggestions>(`/api/suggest?q=${encodeURIComponent(q)}&limit=${pref("search.suggest_count")}`).catch(() => null);
  if (!d || seq !== sugSeq || $<HTMLInputElement>("#q").value.trim() !== q) return;
  const files = d.files.map(f => { S.byId.set(f.id, f); return `<a class="sug" href="javascript:void 0" data-act="open" data-id="${f.id}"><span class="sugtn">${thumbHTML(f)}</span><span class="grow"><b>${esc(f.title || f.name)}</b><span class="small muted ellip">${esc(f.path)}</span></span></a>`; }).join("");
  const more = [
    ...d.folders.map(f => `<a class="sug" href="#/browse/${f.path.split("/").map(encodeURIComponent).join("/")}">${icon("folder")}<span class="grow">${esc(f.path)}</span><span class="small muted">${f.n}</span></a>`),
    ...d.categories.map(c => `<a class="sug" href="#/search?category=${encodeURIComponent(c)}">${icon("rules")}<span class="grow">Category: ${esc(c)}</span></a>`),
    ...d.senders.map(c => `<a class="sug" href="#/search?correspondent=${encodeURIComponent(c)}">${icon("users")}<span class="grow">From ${esc(c)}</span></a>`),
    ...(d.people ?? []).map(p => `<a class="sug" href="#/people/${p.id}">${icon("users")}<span class="grow">${esc(p.name)}'s photos</span></a>`)].join("");
  if (!files && !more) { sugBox().innerHTML = `<div class="sughead">Nothing matches yet. Press Enter to search everything.</div>`; return; }
  sugBox().innerHTML = `${files ? `<div class="sughead">Files</div>${files}` : ""}${more ? `<div class="sughead">Folders and more</div>${more}` : ""}
    <a class="sug all" href="#/search?q=${encodeURIComponent(q)}">${icon("search")}<span>All results for “${esc(q)}”</span><kbd>Enter</kbd></a>`;
  sugIdx = -1;
}
const qEl = () => $<HTMLInputElement>("#q");
qEl().addEventListener("input", () => {
  if (!pref("search.suggest") || qEl().dataset.photos || qEl().dataset.page) return;
  clearTimeout(sugT); const q = qEl().value.trim();
  sugT = setTimeout(() => guard(() => suggest(q)), q.length < 2 ? 0 : 160);
});
qEl().addEventListener("focus", () => { if (pref("search.suggest") && !qEl().value.trim() && !qEl().dataset.photos && !qEl().dataset.page) guard(() => suggest("")); });
qEl().addEventListener("keydown", e => {
  const box = document.getElementById("sugbox"); if (!box) return;
  const items = [...box.querySelectorAll<HTMLElement>("a.sug")];
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); sugIdx = (sugIdx + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
    items.forEach((a, i) => a.classList.toggle("on", i === sugIdx)); items[sugIdx]?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter" && sugIdx >= 0 && items[sugIdx]) { e.preventDefault(); items[sugIdx].click(); closeSuggest(); qEl().blur(); }
  else if (e.key === "Escape") closeSuggest();
});
document.addEventListener("click", e => { const t = e.target as HTMLElement; if (!t.closest("#qform")) closeSuggest(); else if (t.closest("a.sug")) setTimeout(closeSuggest, 0); });

// ---------------------------------------------------------------- the page: what's asked for and what it says
/** Whose photos a search keeps to ("Search within", on a person's page), by the numbers the address has. Asked for with
 *  each search: somebody may have been given a name, or another one, since */
const whose = new Map<string, string>();
async function nameThem(ids: string[]) {
  await Promise.all(ids.map(async id => { const d = await api<PersonPage>(`/api/people/${encodeURIComponent(id)}?limit=1`).catch(() => null); if (d) whose.set(id, d.person.name ?? ""); }));
}

/** What the search keeps to, each to be taken away by itself */
export function filterChips(p: Params) {
  const out: { k: string; v: string; label: string }[] = [];
  for (const k of FILTER_KEYS) {
    if (!p[k]) continue;
    const vals = CSV_KEYS.includes(k) ? csvValues(p[k]) : [p[k]];
    for (const v of vals) {
      let label = v;
      if (k === "person") label = `Photos of ${whose.get(v) || "one person"}`;
      if (k === "kind") label = KIND_LABEL[v] || v;
      if (k === "doc_type") label = typeName(v);
      if (k === "category" && v === "__none__") label = "Uncategorized";
      if (k === "date_from") label = "From " + v; if (k === "date_to") label = "To " + v;
      if (k === "size_min") label = "≥ " + v + " MB"; if (k === "size_max") label = "≤ " + v + " MB";
      if (k === "folder") label = "In " + v; if (k === "tag") label = "#" + v; if (k === "correspondent") label = "From " + v;
      out.push({ k, v, label });
    }
  }
  return out;
}

/** The files found, listed (S.results) where the search is still the open one: the first of them, or the ones after those that are listed.
 *  `more`: whether there are others still. Nothing where another page is open by now */
export async function loadResults(next = false) {
  // One that came twice is listed once (setResults), and counts all the same for where the next ones begin: S.offset, how many did
  const here = onPage("search"), listed = next ? S.results.length : 0, twice = next ? S.offset ?? 0 : 0;
  const data = await api<SearchResult>("/api/search?" + qs({ ...withDefaults(S.params), limit: pref("search.limit"), offset: listed + twice }));
  if (!here()) return undefined;
  if (!next) untick();                       // ticked on what was there while this search ran: unseen in it, and Move to Trash took it
  setResults(next ? S.results.concat(data.results) : data.results);
  S.total = data.total;
  S.offset = twice + listed + data.results.length - S.results.length;
  return { ...data, more: S.results.length + S.offset < data.total && data.results.length > 0 };
}
export type Found = NonNullable<Awaited<ReturnType<typeof loadResults>>>;

/** A value of the filters, as it's said */
export const facetWord = (key: string, v: string) => key === "kind" ? (KIND_LABEL[v] || v) : key === "category" && v === "__none__" ? "Uncategorized" : key === "doc_type" ? typeName(v) : v;

/** The lists of the filters: what each box holds, in parts where its values stand under headings of their own */
function facetLists(f: Facets) {
  const box = (key: string, rows: FacetRow[], label: string) => rows.length ? [{ key, label, parts: [{ head: "", rows }] }] : [];
  // Document types stand under their headings, and only the ones some file has
  const types = (rows: FacetRow[]) => {
    const groups = S.cfg.doc_type_groups ?? [], had = new Set(groups.flatMap(g => g.types)), rest = rows.filter(r => !had.has(r.v));
    const parts = groups.map(g => ({ head: g.label, rows: rows.filter(r => g.types.includes(r.v)) })).filter(g => g.rows.length);
    return rows.length ? [{ key: "doc_type", label: "Document type", parts: [...parts, { head: parts.length && rest.length ? "Not sorted" : "", rows: rest }] }] : [];
  };
  return {
    boxes: [...box("kind", f.kind, "File type"), ...types(f.doc_type || []), ...box("correspondent", f.correspondent || [], "From"), ...box("category", f.category, "Category")],
    tags: f.tag.length ? f.tag : [], years: f.year.slice(0, 12),
  };
}
export type Filters = ReturnType<typeof facetLists>;

export async function loadFacets() {
  const here = onPage("search");
  // Counted for the search as it's run: with this account's defaults, and within one person's photos
  const p = Object.fromEntries(Object.entries(withDefaults(S.params)).filter(([k]) => ["q", "exact", "not_kind", "not_category", "person", "sensitive"].includes(k) || FILTER_KEYS.includes(k)));
  // No lists when the search is refused, but the boxes are there, with what was typed in them to put right. Nor for an account that's kept to
  // some folders: they are counted over everybody's files, and the NAS doesn't give it them
  const none: Facets = { kind: [], category: [], doc_type: [], correspondent: [], tag: [], year: [] };
  const f = limited() ? none : await api<Facets>("/api/facets?" + qs(p)).catch(() => none);
  if (!here()) return undefined;
  ensureFolderList();
  return facetLists(f);
}

/** Immich's photos that the words find, as their tiles (photos.ts) */
export async function loadPhotoStrip(q: string) {
  const here = onPage("search"), r = await api<PhotoSearch>("/api/photos?q=" + encodeURIComponent(q)).catch(() => null);
  if (!here()) return undefined;
  if (!r || !r.results || !r.results.length) return undefined;
  S.photoList = r.results;
  return r.results.slice(0, 12).map(photoTile).join("");
}

/** Photos on the NAS that look like the words (pictures.py), shown above the files */
export async function loadPictureStrip(q: string) {
  const here = onPage("search"), r = await api<PictureHits>(`/api/pictures/search?limit=12&q=${encodeURIComponent(q)}`).catch(() => null);
  if (!here()) return undefined;
  return r?.items.length ? r.items : undefined;
}

/** Its tile, as photos.ts puts it together. Marked as sensitive since the NAS answered, it's covered, or not there for who hides those */
export function pictureTile(p: PictureHits["items"][number], marked = p.sensitive) {
  return marked && p.sensitive !== marked && pref("photos.sensitive") === "hide" ? "" : nasTile({ ...p, sensitive: marked });
}

export async function ensureFolderList() {
  if (!S.folders) S.folders = await api<string[]>("/api/folders").catch((): string[] => []);
  if (!$("#folderlist")) {
    const dl = document.createElement("datalist"); dl.id = "folderlist";
    dl.innerHTML = (S.folders ?? []).map(f => `<option value="${esc(f)}">`).join(""); document.body.appendChild(dl);
  }
}

// ---------------------------------------------------------------- what's chosen on the page: each is kept in the address
export function toggleCsv(key: string, v: string) {
  const set = new Set(csvValues(S.params[key]));
  set.has(v) ? set.delete(v) : set.add(v);
  setParams({ [key]: [...set].join(",") });
}
export const removeFilter = (k: string, v: string) => { if (CSV_KEYS.includes(k)) toggleCsv(k, v); else setParams({ [k]: "" }); };
export const clearFilters = () => go("search", S.params.q ? { q: S.params.q } : {});
export const yearChosen = (p: Params, y: number) => p.date_from === `${y}-01-01` && p.date_to === `${y}-12-31`;
export const chooseYear = (y: number) => setParams(yearChosen(S.params, y) ? { date_from: "", date_to: "" } : { date_from: `${y}-01-01`, date_to: `${y}-12-31` });
/** A choice is kept in the address unless it is what this account's Search options give anyway */
export const chooseSort = (v: string) => setParams({ sort: v === usualSort(S.params) ? "" : v });
export const chooseMode = (v: string) => setParams({ mode: v === usualMode(S.params) ? "" : v });
/** A box of the filters: a date, a size or a folder */
export const setFilter = (k: string, typed: string) => setParams({ [k]: k.startsWith("size_") ? megabytes(typed.trim()) : typed.trim() });

/** Enter in the folder's box, which has a list of folders to pick from. WebKit (Safari) keeps that Enter for the list and reports no change, so the box
 *  is read here, a moment later: a folder that was picked from the list is in it by then. Where a change is reported as well, the address says it already */
export function enterFolder(box: HTMLInputElement) {
  setTimeout(() => { if (box.value.trim() !== (parseHash().params.folder ?? "")) setFilter("folder", box.value); });
}

/** The filters' drawer (a narrow window), as the page that draws it holds it. Its button is in the bar at the top, and the router and Escape close it */
let drawer: { toggle(): void; close(): void } | null = null;
export function holdDrawer(d: NonNullable<typeof drawer>) { drawer = d; return () => { if (drawer === d) drawer = null; }; }
export function closeFacets() { drawer?.close(); }

// What the buttons outside the page do (see events.ts): the menu's saved searches, the filter button at the top, and "Find it on this NAS" in Settings
export const actions = {
  detect: el => guard(async () => {
    const msg = $("#detectMsg"); msg.textContent = "Looking…";
    const f = await api<Record<string, { url: string; port: number }>>("/api/setup/detect", { method: "POST" }).catch((e: unknown) => { msg.textContent = ""; throw e; }); const hit = f[el.dataset.svc ?? ""];
    if (!msg.isConnected) return;               // it takes a few seconds: another page is open by now
    if (!hit) { msg.textContent = "Not found on the usual ports. Enter the address yourself."; return; }
    const pre = "immich";
    $<HTMLInputElement>(`[data-k="${pre}_url"]`).value = hit.url;
    const pub = $<HTMLInputElement>(`[data-k="${pre}_public_url"]`); if (!pub.value) pub.value = `${location.protocol}//${location.hostname}:${hit.port}`;
    msg.textContent = `Found on port ${hit.port}.`;
  }),
  toggleFacets: () => drawer?.toggle(),
  runSaved: el => { const s = S.saved.find(x => x.id === Number(el.dataset.id)); if (s) go("search", s.params); $(".modal-bg")?.remove(); },
} satisfies Actions;
