// Photos' filter: stars, place, camera and lens. They stand in the address like the page's other choices; the box they're chosen in
// and the chips above the photos are here, the months and results they narrow are timeline.ts
import { $, $maybe, esc, icon } from "./dom";
import { starRow } from "./details";
import type { Params, PhotoFilters } from "./types";

export interface Filters { rating: string; place: string; camera: string; lens: string }
const KEYS = ["rating", "place", "camera", "lens"] as const;
export const NONE: Filters = { rating: "", place: "", camera: "", lens: "" };

export const filtersFrom = (p: Params): Filters => ({ rating: /^[1-5]$/.test(p.rating ?? "") ? p.rating! : "", place: p.place ?? "", camera: p.camera ?? "", lens: p.lens ?? "" });
export const filtering = (f: Filters) => KEYS.some(k => f[k]);
/** The ones that are on, for an address or a question to the NAS */
export const filterParams = (f: Filters): Record<string, string> => Object.fromEntries(KEYS.filter(k => f[k]).map(k => [k, f[k]]));
export const canFilter = (c: PhotoFilters | null) => !!c && (Object.values(c.ratings).some(n => n > 0) || !!(c.places.length || c.cameras.length || c.lenses.length));

const stars = (r: string) => `${r}${r < "5" ? "+" : ""} star${r === "1" ? "" : "s"}`;
// What a place is called, kept: one that nothing is left of is no longer among the choices, and its chip still names it
const called = new Map<string, string>();
// (after a reload nobody has said its name: then it's the town and the country of "Lisbon, Lisbon, Portugal")
const nameOf = (place: string) => { const p = place.split(", "); return called.get(place) ?? (p.length > 2 ? `${p[0]}, ${p[p.length - 1]}` : place); };
export function filterChips(f: Filters, c: PhotoFilters | null) {
  for (const p of c?.places ?? []) called.set(p.value, p.name);
  const place = nameOf(f.place);
  return KEYS.filter(k => f[k]).map(k => {
    const t = k === "rating" ? stars(f.rating) : k === "place" ? place : f[k];
    return `<button type="button" data-tl="unfilter" data-f="${k}" aria-label="Without ${esc(t)}"><span>${esc(t)}</span>${icon("x")}</button>`;
  }).join("");
}

export interface FilterPage {
  now: () => Filters;
  choices: () => PhotoFilters | null;
  /** How many are shown, as "28 photos"; "" while that isn't known */
  shown: () => string;
  set: (f: Filters) => void;
  closed: () => void;
}

/** The box they're chosen in. Every choice is applied at once, behind it */
export function filterBox(page: FilterPage): { draw: () => void; shut: () => void } {
  const bg = document.createElement("div"); bg.className = "modal-bg fbg";
  bg.innerHTML = `<div class="modal ed1"><h3>Filter</h3><div></div></div>`;
  const box = bg.firstElementChild as HTMLElement;
  let done = false;
  const shut = () => { if (done) return; done = true; removeEventListener("popstate", shut); bg.remove(); page.closed(); };
  // (events.ts closes it on Escape, as a click beside it does)
  bg.onclick = e => { if (e.target === bg) shut(); };
  addEventListener("popstate", shut);
  const draw = () => {
    if (done) return;
    const f = page.now(), c = page.choices(), body = $(":scope > div", box);
    const at = document.activeElement, had = at instanceof HTMLElement && body.contains(at) ? { ...at.dataset } : null;
    // A section where there's something to choose, or something chosen: that one is there also when nothing has it any more
    const row = (k: "place" | "camera" | "lens", title: string, all: { name: string; value?: string }[], most = Infinity) => {
      const list = all.map(x => ({ name: x.name, value: x.value ?? x.name }));
      const top = list.slice(0, most);
      if (f[k] && !top.some(x => x.value === f[k])) top.push(list.find(x => x.value === f[k]) ?? { name: k === "place" ? nameOf(f[k]) : f[k], value: f[k] });
      return top.length ? `<h5>${title}</h5><div class="edchips" role="group" aria-label="${title}">${top.map(x =>
        `<button type="button" data-k="${k}" data-val="${esc(x.value)}" class="${f[k] === x.value ? "on" : ""}" aria-pressed="${f[k] === x.value}">${esc(x.name)}</button>`).join("")}</div>` : "";
    };
    const rated = !!f.rating || !!c && Object.values(c.ratings).some(n => n > 0), shown = page.shown();
    body.innerHTML = `${c ? `${rated ? `<h5>Rating</h5>${starRow(Number(f.rating))}` : ""}${row("place", "Place", c.places, 6)}${row("camera", "Camera", c.cameras)}${row("lens", "Lens", c.lenses)}` : `<p class="edsub" role="status">Looking for what can be chosen…</p>`}
      <div class="foot">${filtering(f) ? `<button type="button" class="tx" data-k="clear">Clear</button>` : ""}<span class="edend"><button type="button" class="primary" data-k="done">${filtering(f) ? `Show ${esc(shown)}` : "Done"}</button></span></div>`;
    if (had) ($maybe(had.star ? `[data-star="${had.star}"]` : had.val !== undefined ? `[data-k="${had.k}"][data-val="${CSS.escape(had.val)}"]` : `[data-k="${had.k}"]`, body) ?? box).focus({ preventScroll: true });
  };
  box.addEventListener("click", e => {
    const t = (e.target as Element).closest<HTMLElement>("button"); if (!t) return;
    const f = page.now(), { k, val, star } = t.dataset;
    if (k === "done") return shut();
    if (k === "clear") page.set(NONE);
    // Pressed again, it's taken off
    else if (star) page.set({ ...f, rating: f.rating === star ? "" : star });
    else if (k === "place" || k === "camera" || k === "lens") page.set({ ...f, [k]: f[k] === val ? "" : val! });
  });
  document.body.appendChild(bg);
  draw();
  return { draw, shut };
}
