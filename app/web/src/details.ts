// When and where a photo was taken, and its stars, set by hand (photo_details.py): what's asked of the NAS is here, and the
// boxes it's set in, for one photo (viewer.ts) or many (timeline.ts, albums.ts)
import type * as Leaflet from "leaflet";
import { $, $$, $maybe, api, debounce, errText, esc, fmtDateTime, icon, toast, undoToast, within } from "./dom";
import { counted } from "./marks";
import { loadMapLib, streetTiles } from "./photos";
import { can } from "./router";
import { S } from "./state";
import type { Item, PhotosChanged, PhotoWas } from "./types";

export type Field = "taken" | "place" | "rating";
export interface Spot { lat: number; lon: number }
export interface Town extends Spot { name: string; region?: string | null; country?: string | null }
/** One of the photos that's being changed */
export interface Target { id: number; video: boolean; taken: Date | null; place?: string | null }
export interface Editing {
  /** These were changed, or put back: bring the page up to date */
  changed: (ids: number[], field: Field) => unknown;
  /** The box was saved (not called for Undo) */
  saved?: () => void;
  /** Over the viewer, which is dark in light mode too */
  dark?: boolean;
}

/** May this account change them for a file there? One an album only lends has no path. */
export const editable = (path: string | null | undefined) => !!S.cfg.photo_details && !!path && can("organize", path);

// ---------------------------------------------------------------- what the file's details say
/** When it was taken, as the details say it now: the camera's time (or the one set by hand), else the file's own date */
export function takenOf(it: Item): string | null {
  const m = it.meta ?? {}, v = m["exif:DateTimeOriginal"] ?? m["DateTimeOriginal"];
  const t = typeof v === "string" ? v.replace(/^(\d{4}):(\d\d):(\d\d)[ T]/, "$1-$2-$3T") : "";
  return t && !isNaN(new Date(t).getTime()) ? t : it.mtime ?? null;
}
export function spotOf(it: Item): Spot | null {
  const lat = Number(it.meta?.["geo:lat"]), lon = Number(it.meta?.["geo:long"]);
  return it.meta?.["geo:lat"] !== undefined && !isNaN(lat) && !isNaN(lon) && (lat || lon) ? { lat, lon } : null;
}
export const starsOf = (it: Item) => { const n = Math.round(Number(it.meta?.["Rating"])); return n >= 1 && n <= 5 ? n : 0; };
export const coords = (p: Spot) => `${p.lat.toFixed(4)}, ${p.lon.toFixed(4)}`;

/** How old somebody was on the day a photo was taken: null without a birthday, or for a photo from before it */
export function ageAt(birthday: string | null | undefined, when: Date | null): number | null {
  if (!birthday || !when) return null;
  const [y = 0, m = 0, d = 0] = birthday.split("-").map(Number);
  const age = when.getFullYear() - y - (when.getMonth() + 1 < m || (when.getMonth() + 1 === m && when.getDate() < d) ? 1 : 0);
  return age >= 0 ? age : null;
}

export const starRow = (n: number, off = false) => `<div class="stars${off ? " ro" : ""}" role="group" aria-label="Rating">${[1, 2, 3, 4, 5].map(i =>
  `<button type="button" data-v="star" data-star="${i}" class="${i <= n ? "f" : ""}" aria-pressed="${i === n}" aria-label="${i} star${i > 1 ? "s" : ""}"${off ? " disabled" : ""}>${icon("star")}</button>`).join("")}</div>`;

// ---------------------------------------------------------------- the towns the NAS knows
/** The towns whose names begin so. `ready` false: the NAS hasn't got its list of towns */
async function towns(q: string): Promise<{ ready: boolean; towns: Town[] }> {
  const r = await within(api<Town[] | { ready?: boolean; towns?: Town[]; places?: Town[] }>(`/api/places/towns?q=${encodeURIComponent(q)}`));
  return Array.isArray(r) ? { ready: true, towns: r } : { ready: r.ready !== false, towns: r.towns ?? r.places ?? [] };
}
const names = new Map<string, Promise<string | null>>();
/** What the place there is called; null when the NAS can't say */
export function placeName(p: Spot): Promise<string | null> {
  const q = `lat=${p.lat}&lon=${p.lon}`;
  let n = names.get(q);
  if (!n) {
    n = within(api<string | { name?: string | null } | null>(`/api/places/at?${q}`)).then(r => typeof r === "string" ? r : r?.name ?? null)
      .catch(() => { names.delete(q); return null; });
    names.set(q, n);
  }
  return n;
}

// The places chosen lately. Not with "nasby." in front: those are choices, which a settings file carries (security.ts)
const LATELY = "nasby-places";
function lately(): Town[] {
  try { const l: unknown = JSON.parse(localStorage.getItem(LATELY) ?? "[]"); return Array.isArray(l) ? (l as Town[]) : []; } catch { return []; }
}
function remember(t: Town) {
  try { localStorage.setItem(LATELY, JSON.stringify([t, ...lately().filter(x => x.name !== t.name)].slice(0, 5))); } catch { /* storage is blocked */ }
}

// ---------------------------------------------------------------- sending it
type Change = { taken?: string | null; shift?: number; place?: Spot | false | null; rating?: number | null };
const MOST = 5000;                  // the NAS takes no more in one request
const busy = new Set<string>();
const pieces = <T>(l: T[]) => Array.from({ length: Math.ceil(l.length / MOST) }, (_, i) => l.slice(i * MOST, (i + 1) * MOST));

/** Changes these and says so, with Undo. "" when something was done (what wasn't is in the message), else why nothing was. */
export async function change(list: Target[], what: Change, said: (n: string) => string, field: Field, ed: Editing): Promise<string> {
  // Pressed again while it's on its way: nothing more is sent
  const ids = list.map(t => t.id).filter(id => !busy.has(`${field} ${id}`));
  if (!ids.length) return "";
  for (const id of ids) busy.add(`${field} ${id}`);
  const done: number[] = [], undo: PhotoWas[] = [];
  let why = "";
  try {
    for (const part of pieces(ids)) {
      const r = await within(api<PhotosChanged>("/api/photos/details", { method: "POST", body: { ids: part, ...what } }));
      for (const id of r.ids) done.push(id);
      for (const u of r.undo) undo.push(u);
    }
  } catch (e) { why = errText(e); }
  for (const id of ids) busy.delete(`${field} ${id}`);
  if (!done.length) return why || "Nothing was changed: they aren't there any more";
  const missed = ids.length - done.length;
  // "Nothing was changed" is said of one piece, and others were
  const not = missed ? `; ${missed.toLocaleString()} couldn't be changed${why && `: ${why.replace(/\.? *Nothing was changed\.?$/, "")}`}` : "";
  ed.saved?.();
  const went = new Set(done);
  void ed.changed(done, field);
  undoToast(said(counted(list.filter(t => went.has(t.id)))) + not, async () => {
    let back = 0;
    try {
      for (const part of pieces(undo)) { await within(api<PhotosChanged>("/api/photos/details/undo", { method: "POST", body: { undo: part } })); back += part.length; }
    } finally { if (back) void ed.changed(done, field); }
  }, e => `Couldn't undo all of it: ${errText(e)}`);
  return "";
}

const stars = (n: number) => `${n} star${n > 1 ? "s" : ""}`;
export const setStars = (list: Target[], n: number, ed: Editing) => change(list, { rating: n }, c => n ? `${c}: ${stars(n)}` : `Stars taken off ${c}`, "rating", ed);

// ---------------------------------------------------------------- the boxes
interface EditBox { bg: HTMLElement; box: HTMLElement; shut: () => void; gone: () => boolean; save: (run: () => Promise<string>) => Promise<void> }

function editBox(ed: Editing, title: string, html: string, closed?: () => void): EditBox | null {
  if ($maybe(".edbg")) return null;                   // pressed twice: the box is open already
  const bg = document.createElement("div"); bg.className = "modal-bg edbg";
  bg.innerHTML = `<form class="modal ed1${ed.dark ? " dk" : ""}" novalidate><h3>${esc(title)}</h3>${html}</form>`;
  const box = bg.firstElementChild as HTMLElement;
  let shutAlready = false, sending = false;
  const shut = () => { if (shutAlready) return; shutAlready = true; removeEventListener("popstate", shut); closed?.(); bg.remove(); };
  // (events.ts closes it on Escape, as a click beside it does)
  bg.onclick = e => { const t = e.target as Element; if (t === bg || t.closest("[data-m=cancel]")) shut(); };
  addEventListener("popstate", shut);
  document.body.appendChild(bg);
  const save = async (run: () => Promise<string>) => {
    if (sending) return;
    sending = true;
    const all = $$<HTMLButtonElement>(".foot button:not([data-m=cancel]), .stars button", box);
    for (const b of all) b.disabled = true;
    const why = await run();
    sending = false;
    if (!why) return shut();
    for (const b of all) b.disabled = false;
    const err = $maybe(".edwhy", box);
    if (err) err.textContent = why; else toast(why, 6000);
  };
  return { bg, box, shut, gone: () => shutAlready, save };
}

const foot = (links: string, save = true) => `<div class="edwhy err" role="alert"></div><div class="foot">${links}<span class="edend"><button type="button" data-m="cancel">Cancel</button>${save ? `<button type="submit" class="primary">Save</button>` : ""}</span></div>`;
const link = (m: string, text: string) => `<button type="button" class="tx" data-m="${m}">${text}</button>`;
const sayDate = (d: Date) => `${d.toLocaleDateString(undefined, { weekday: "short" })}, ${fmtDateTime(d)}`;
const two = (n: number) => String(n).padStart(2, "0");
const photos = (list: Target[]) => counted(list);

/** The file's details of the one photo: what the box starts with */
const one = (list: Target[]) => list.length === 1 ? within(api<Item>(`/api/items/${list[0]!.id}`)) : null;

export async function dateBox(list: Target[], ed: Editing): Promise<void> {
  let it: Item | null;
  try { it = await one(list); } catch (e) { toast(errText(e), 6000); return; }
  const sorted = [...list].sort((a, b) => (a.taken?.getTime() ?? 0) - (b.taken?.getTime() ?? 0));
  const first = sorted[0], last = sorted[sorted.length - 1];
  if (!first || !last) return;
  const now = it ? takenOf(it) : null, start = (now ? new Date(now) : first.taken) ?? new Date();
  const day = `${start.getFullYear()}-${two(start.getMonth() + 1)}-${two(start.getDate())}`, time = `${two(start.getHours())}:${two(start.getMinutes())}`;
  const hand = !!it?.photo_details?.set.includes("taken"), camera = it?.photo_details?.file.taken;
  const line = !it ? "The originals stay as they are."
    : hand ? camera ? `The camera says ${sayDate(new Date(camera))}` : "The camera wrote down no date"
    : camera ? "As the camera wrote it down" : "The date of the file: the camera wrote down none";
  const stepper = (k: "d" | "h", what: string, unit: string) => `<div class="step"><button type="button" data-step="${k}-1" aria-label="${what} earlier">−</button><b data-n="${k}">0<small>${unit}</small></b><button type="button" data-step="${k}1" aria-label="${what} later">+</button></div>`;
  const b = editBox(ed, it ? "Date and time" : `Date and time of ${photos(list)}`, `<p class="edsub">${esc(line)}</p>
    ${it ? "" : `<div class="edseg" role="group"><button type="button" data-way="move" aria-pressed="true">Move them all</button><button type="button" data-way="set" aria-pressed="false">One date for all</button></div>`}
    <div class="two" data-part="set"${it ? "" : " hidden"}><input type="date" name="day" aria-label="Date" min="1800-01-01" max="${new Date().getFullYear() + 1}-12-31" value="${day}"><input type="time" name="time" aria-label="Time" value="${time}"></div>
    ${it ? "" : `<div data-part="move"><div class="two">${stepper("d", "A day", "days")}${stepper("h", "An hour", "hours")}</div><div class="was"><span>First</span><div data-was="first"></div><span>Last</span><div data-was="last"></div></div></div>`}
    ${foot(!it || hand ? link("back", "Back to the camera's") : "")}`);
  if (!b) return;
  let way = it ? "set" : "move";
  const by = { d: 0, h: 0 };
  const moved = (t: Date) => { const d = new Date(t); d.setDate(d.getDate() + by.d); d.setHours(d.getHours() + by.h); return d; };
  const preview = () => {
    for (const k of ["d", "h"] as const) { const n = $maybe(`[data-n="${k}"]`, b.box); if (n) n.firstChild!.textContent = `${by[k] > 0 ? "+" : ""}${by[k]}`; }
    for (const [k, t] of [["first", first], ["last", last]] as const) {
      const el = $maybe(`[data-was="${k}"]`, b.box); if (el && t.taken) el.innerHTML = `${esc(sayDate(t.taken))}<b>${esc(sayDate(moved(t.taken)))}</b>`;
    }
  };
  preview();
  b.box.addEventListener("click", e => {
    const t = (e.target as Element).closest<HTMLElement>("button"); if (!t) return;
    const step = t.dataset.step;
    if (step) { by[step[0] as "d" | "h"] += Number(step.slice(1)); preview(); }
    if (t.dataset.way) {
      way = t.dataset.way;
      for (const x of $$("[data-way]", b.box)) x.setAttribute("aria-pressed", String(x.dataset.way === way));
      for (const x of $$("[data-part]", b.box)) x.hidden = x.dataset.part !== way;
    }
    if (t.dataset.m === "back") void b.save(() => change(list, { taken: null }, c => `${c} back to the camera's date`, "taken", ed));
  });
  b.box.addEventListener("submit", e => {
    e.preventDefault();
    const said = (c: string) => `Date changed for ${c}`;
    if (way === "move") {
      const shift = by.d * 1440 + by.h * 60;
      if (!shift) return b.shut();
      void b.save(() => change(list, { shift }, said, "taken", ed));
      return;
    }
    const d = $<HTMLInputElement>("[name=day]", b.box).value, t = $<HTMLInputElement>("[name=time]", b.box).value;
    if (!d || !t) { $(".edwhy", b.box).textContent = "Fill in both the date and the time."; return; }
    if (it && d === day && t === time) return b.shut();
    void b.save(() => change(list, { taken: `${d}T${t}` }, said, "taken", ed));
  });
}

const PIN = `<svg viewBox="0 0 24 24"><path d="M12 22s7-7.2 7-12.5a7 7 0 1 0-14 0C5 14.8 12 22 12 22z"/><circle cx="12" cy="9.5" r="2.3"/></svg>`;

export async function placeBox(list: Target[], ed: Editing): Promise<void> {
  let it: Item | null;
  try { it = await one(list); } catch (e) { toast(errText(e), 6000); return; }
  const now = it ? spotOf(it) : null, hand = !!it?.photo_details?.set.includes("place");
  const same = list.every(t => t.place === list[0]?.place) ? list[0]?.place : null;
  let map: Leaflet.Map | null = null, pin: Leaflet.Marker | null = null;
  let picked: (Spot & { name: string | null }) | null = null;
  const b = editBox(ed, it ? "Place" : `Place of ${photos(list)}`, `<p class="edsub" aria-live="polite">${esc(!it ? same || "The originals stay as they are." : now ? coords(now) : "No place yet")}</p>
    <input type="search" name="town" placeholder="Search for a town" aria-label="Search for a town" autocomplete="off">
    <p class="edsub edno" hidden>The list of towns isn't on the NAS yet, so tap the map.</p>
    <div class="edchips"></div><div class="edmap mapbox" role="application" aria-label="Map: tap to set the place, or press Enter for its middle"></div>
    ${foot(it ? hand ? link("back", "Back to the camera's") : now ? link("none", "Remove the place") : "" : `<span class="edlinks">${link("none", "Remove the place")}${link("back", "Back to the camera's")}</span>`)}`,
    () => { map?.remove(); map = null; });
  if (!b) return;
  const sub = $(".edsub", b.box), chips = $(".edchips", b.box), input = $<HTMLInputElement>("[name=town]", b.box), el = $(".edmap", b.box);
  let shown: Town[] = [], asked = 0;
  const draw = (list: Town[], none = "") => {
    shown = list;
    chips.innerHTML = list.map((t, i) => `<button type="button" data-town="${i}" class="${picked && picked.lat === t.lat && picked.lon === t.lon ? "on" : ""}">${esc(t.name)}${
      list.some(x => x !== t && x.name === t.name) || input.value ? `<small>${esc([t.region, t.country].filter(Boolean).join(", "))}</small>` : ""}</button>`).join("") || (none && `<span class="edsub">${esc(none)}</span>`);
  };
  const mark = (p: Spot) => {
    if (!map) return;
    if (pin) pin.setLatLng([p.lat, p.lon]);
    else pin = L.marker([p.lat, p.lon], { icon: L.divIcon({ html: PIN, className: "edpin", iconSize: [30, 30], iconAnchor: [15, 30] }), keyboard: false }).addTo(map);
  };
  const pick = (p: Spot, name: string | null) => {
    const mine = picked = { lat: p.lat, lon: p.lon, name };
    sub.textContent = name ?? coords(p);
    mark(p);
    if (!name) void placeName(p).then(n => { if (n && picked === mine) { mine.name = n; sub.textContent = n; } });
  };
  draw(lately());
  if (now) void placeName(now).then(n => { if (n && !picked) sub.textContent = n; });
  const noTowns = () => { input.hidden = true; $(".edno", b.box).hidden = false; };
  towns("").then(r => { if (!r.ready) noTowns(); }, () => {});         // an error is said when somebody searches
  const search = debounce(async () => {
    const q = input.value.trim(), n = ++asked;
    if (!q) return draw(lately());
    try {
      const r = await towns(q);
      if (n !== asked) return;
      if (!r.ready) { noTowns(); draw(lately()); } else draw(r.towns, "No town like that. Tap the map instead.");
    } catch (e) { if (n === asked) draw([], `The towns couldn't be searched: ${errText(e)}`); }
  }, 200);
  input.addEventListener("input", () => void search());
  input.addEventListener("keydown", e => { if (e.key === "Enter") e.preventDefault(); });
  b.box.addEventListener("click", e => {
    const t = (e.target as Element).closest<HTMLElement>("button"); if (!t) return;
    const town = shown[Number(t.dataset.town ?? -1)];
    if (town) {
      pick(town, town.name);
      for (const x of $$("[data-town]", chips)) x.classList.toggle("on", x === t);
      map?.setView([town.lat, town.lon], 12);
    }
    if (t.dataset.m === "none") void b.save(() => change(list, { place: false }, c => `Place removed from ${c}`, "place", ed));
    if (t.dataset.m === "back") void b.save(() => change(list, { place: null }, c => `${c} back to the camera's place`, "place", ed));
  });
  b.box.addEventListener("submit", e => {
    e.preventDefault();
    const p = picked; if (!p) return b.shut();
    void b.save(async () => {
      const name = p.name ?? await placeName(p);
      const why = await change(list, { place: { lat: p.lat, lon: p.lon } }, c => name ? `${c}: ${name}` : `Place changed for ${c}`, "place", ed);
      if (!why && name) remember({ name, lat: p.lat, lon: p.lon });
      return why;
    });
  });
  // The Map page's map, brought only now that it's needed
  try { await loadMapLib(); }
  catch (e) { if (!b.gone()) el.innerHTML = `<div class="empty">${esc(errText(e))}</div>`; return; }
  if (b.gone()) return;
  const m = map = L.map(el, { worldCopyJump: true });
  streetTiles(el, m);
  const at = picked ?? now;
  if (at) { m.setView([at.lat, at.lon], 12); mark(at); } else m.setView([30, 0], 1);
  const tap = (ll: Leaflet.LatLng) => {
    const w = m.wrapLatLng(ll);
    pick({ lat: Number(w.lat.toFixed(5)), lon: Number(w.lng.toFixed(5)) }, null);
    for (const x of $$("[data-town]", chips)) x.classList.remove("on");
  };
  m.on("click", (e: Leaflet.LeafletMouseEvent) => tap(e.latlng));
  el.addEventListener("keydown", e => { if (e.key === "Enter" && e.target === el) { e.preventDefault(); tap(m.getCenter()); } });
}

export function ratingBox(list: Target[], ed: Editing): void {
  const b = editBox(ed, `Rating for ${photos(list)}`, `<p class="edsub">Everybody who sees the photo sees its stars.</p>${starRow(0)}
    ${foot(link("none", "No stars"), false)}`);
  b?.box.addEventListener("click", e => {
    const t = (e.target as Element).closest<HTMLElement>("button"); if (!t) return;
    const n = t.dataset.m === "none" ? 0 : Number(t.dataset.star ?? -1);
    if (n >= 0) void b.save(() => setStars(list, n, ed));
  });
}
