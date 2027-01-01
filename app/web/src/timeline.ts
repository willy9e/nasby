// Photos' own grid (#/photos): months laid out from their counts, filled as they come near the screen, a date rail down the
// right edge, and selecting. A search shows its results in the same grid. The viewer only hears of shots (viewer.ts).
import type { AlbumCard, FsResult, NasPhotos, People, Photo, PhotoFilters, PhotoMonths, PhotoPage, PhotoSearch, PictureHits } from "./types";
import { $, $maybe, api, errText, esc, guard, icon, isPhone, ls, toast, undoToast, within } from "./dom";
import { can, go, mayOpen, parseHash, render } from "./router";
import { S, onPage, view } from "./state";
import { optsButton, pref, askAnyway } from "./prefs";
import { PREF_DEFAULTS } from "./prefs-types";
import { immichShot, nasShot, takenAt, thumbOf, veiled, type Shot } from "./shots";
import { openViewer, slideshow, type Viewing } from "./viewer";
import { shareDialog } from "./security";
import { fileMenu, fileRows, popMenu, type Own } from "./filemenu";
import { selBar, type BarMore } from "./items";
import { keep } from "./offline";
import { squidWait } from "./squid";
import { canMark, counted, markable, setMarks, type MarkField, type MarkPage } from "./marks";
import { dateBox, editable, placeBox, ratingBox, type Editing, type Field, type Target } from "./details";
import { NONE, canFilter, filterBox, filterChips, filterParams, filtering, filtersFrom, type Filters } from "./filters";

export interface TimelineOpts { nas: boolean; kind: "" | "photos" | "videos"; q: string; favorites: boolean; archive: boolean; filters: Filters; ready?: () => unknown }

interface Row { from: number; to: number; y: number; h: number; widths: number[] }
interface Block {
  month: string; title: string; n: number; items: Shot[]; seen: Set<string>; after: string | null; done: boolean;
  loading: Promise<void> | null; failed: string; el: HTMLElement; body: HTMLElement; rows: Row[]; height: number; drawn: Map<string, HTMLElement>;
}

const GAP = 4, PHONE_GAP = 2, PHONE_MIN = 88, AT_ONCE = 3, REST = 120;
const SHOT_NAME = /^(screenshot|screen shot|scr_)|_screenshot/i;

/** The height of a row: what this browser's slider says, else the account's own choice, else 170 */
const rowHeight = () => {
  const own = Number(ls("ptile")), saved = pref("photos.tile");
  return own >= 70 && own <= 340 ? own : saved !== PREF_DEFAULTS["photos.tile"] ? saved : 170;
};

const monthTitle = (m: string) => m === "undated" ? "Undated" : new Date(Number(m.slice(0, 4)), Number(m.slice(5)) - 1, 1).toLocaleDateString(undefined, { year: "numeric", month: "long" });
const dayLabel = (d: Date) => `${d.toLocaleDateString(undefined, { weekday: "short" })} ${d.getDate()}`;

let now: { dispose: () => void } | null = null;

export async function showTimeline(o: TimelineOpts) {
  now?.dispose();
  const here = onPage("photos", "videos");
  const results = !!o.q, what = o.kind === "videos" ? "videos" : o.kind === "photos" ? "photos" : "photos and videos";
  const unit = o.kind === "videos" ? "video" : "photo";
  const count = (n: number) => `${n.toLocaleString()} ${unit}${n === 1 ? "" : "s"}`;
  // The filter (filters.ts): what's on, what can be chosen, and the box while it's open. Only where the NAS can, and never over Immich's
  let fl = o.filters, choices: PhotoFilters | null = null, panel: ReturnType<typeof filterBox> | null = null, ready = false, round = 0, asked = 0;
  const filterable = o.nas && !!S.cfg.photo_filters;
  const link = (kind: string) => { const p = new URLSearchParams({ ...(kind ? { kind } : {}), ...(o.q ? { q: o.q } : {}), ...filterParams(fl) }).toString(); return `#/photos${p ? "?" + p : ""}`; };

  const marking = o.nas && canMark();
  const note = o.archive ? `<p class="tlnote">Kept out of Photos, for you only. They're still in their folders, albums and Search.</p>` : "";

  view().innerHTML = `<div class="tlpage"><div class="tlbar"></div>${note}<div class="fchips"></div><div id="pbody" class="tl">${squidWait()}</div>
    <div class="tlrail hidden" role="slider" tabindex="0" aria-label="Jump to a month" aria-orientation="vertical" aria-valuemin="0"><span class="now"></span><span class="bubble"></span></div></div>`;
  const page = $(".tlpage"), bar = $(".tlbar"), chips = $(".fchips"), body = $("#pbody"), rail = $(".tlrail"), marker = $(".now", rail), bubble = $(".bubble", rail);

  let blocks: Block[] = [], dead = false, width = 0, picking = false, current = -1, lastKey = "", inflight = 0, dragging = false, hovering = -1;
  let restT: ReturnType<typeof setTimeout> | undefined, idleT: ReturnType<typeof setTimeout> | undefined, holdT: ReturnType<typeof setTimeout> | undefined, frame = 0, held = false, pumpY = 0;
  const drawn = new Set<Block>(), shown = new Set<string>(), paths = new Map<number, string>();
  // Also those that have left the grid, to bring them back to their month
  const known = new Map<number, { s: Shot; month: string }>(), stale = new Set<string>();
  const stop = new AbortController(), on = { signal: stop.signal };

  // ------------------------------------------------------------ the line above the photos
  const kinds = [["", "All"], ["photos", "Photos"], ["videos", "Videos"], ...(marking && !results ? [["favorites", "Favorites"]] : [])] as [string, string][];
  const filters = (cls: string, more = "") => kinds.map(([k, l]) => `<a href="${link(k)}"${more} class="${cls}${(o.favorites ? "favorites" : o.kind) === k ? " on" : ""}">${l}</a>`).join("");
  const row = (tl: string, ic: string, label: string, cls = "") => `<button type="button" role="menuitem" data-tl="${tl}"${cls ? ` class="${cls}"` : ""}>${icon(ic)}<span>${label}</span></button>`;
  const button = (act: string, ic: string, label: string, extra = "", cls = "") => `<button type="button" class="iconbtn${cls ? ` ${cls}` : ""}" ${act} aria-label="${label}" title="${label}" ${extra}>${icon(ic)}</button>`;

  function selectedPaths() { return [...S.sel].map(id => paths.get(id)); }

  function drawBar() {
    page.classList.toggle("picking", picking);
    if (picking) {
      bar.innerHTML = `<h2 class="grow-phone"></h2>`;
      current = -1; heading(); pickBar();
      return;
    }
    $maybe(".bulkbar")?.remove();
    // No funnel when there's nothing to filter by, unless a filter is on
    const funnel = filterable && (filtering(fl) || canFilter(choices)), lit = filtering(fl) ? " lit" : "";
    bar.innerHTML = `${o.archive ? button('data-tl="leave"', "back", "Back to Photos") : ""}<h2 class="grow-phone"></h2>${results ? button('data-tl="clear"', "x", "Clear the search") : ""}${o.archive ? "" : `<div class="segl wide">${filters("")}</div>`}<span class="grow wide"></span>
      <label class="psize muted wide" title="Photo size">${icon("grid")}<input type="range" min="70" max="340" step="10" value="${rowHeight()}" data-act="ptile" aria-label="Photo size"></label>
      ${funnel ? button('data-tl="filter"', "funnel", "Filter", "", `wide${lit}`) : ""}
      ${o.nas ? button('data-tl="select"', "check", "Select") : ""}
      ${optsButton("photos", `${row("slideshow", "film", "Slideshow")}${funnel ? row("filter", "funnel", "Filter…", `phone${lit}`) : ""}
        ${o.archive ? "" : `<div class="phone tlkinds">${filters("", ' role="menuitem"')}</div>`}${marking && !o.archive ? row("archive", "archive", "Archive") : ""}`)}`;
    current = -1; heading();
  }

  /** The bar for what's ticked (items.ts) */
  function pickBar() {
    const n = S.sel.size, p = selectedPaths(), picked = chosen(), may = (right: "share" | "organize" | "delete") => can(right, ...p);
    const faved = n > 0 && picked.every(s => s.favorite), away = n > 0 ? picked.every(s => s.archived) : o.archive;
    const edits: BarMore[] = !!S.cfg.photo_details && (n ? p.every(editable) : can("organize"))
      ? [['data-sel="date"', "cal", "Date and time…"], ['data-sel="place"', "map", "Place…"], ['data-sel="rating"', "star", "Rating…"]] : [];
    const more: BarMore[] = [
      ...(marking ? [['data-sel="fav"', "heart", faved ? "Not a favorite" : "Favorite"] as BarMore] : []),
      ['data-sel="download"', "download", "Download"],
      ...(marking ? [['data-sel="arch"', away ? "unarchive" : "archive", away ? "Put back in Photos" : "Archive"] as BarMore] : []),
      ...edits,
    ];
    selBar({
      n, more, done: 'data-sel="done"', album: 'data-act="albumAddSel"', offline: 'data-sel="offline"',
      move: may("organize") ? 'data-act="fsMoveSel"' : null, share: may("share") ? 'data-sel="share"' : null, trash: may("delete") ? 'data-act="fsTrashSel"' : null,
      run: {
        done: () => setPicking(false), share, download: () => download(chosen()), fav: () => markChosen("favorite"), arch: () => markChosen("archived"),
        date: () => editChosen(dateBox), place: () => editChosen(placeBox), rating: () => editChosen(ratingBox),
        offline: () => guard(() => keep(chosen().map(s => ({ id: Number(s.id), name: s.name, kind: s.video ? "video" : "image" })))),
      },
    });
  }

  /** The menu of one tile */
  function tileMenu(key: string, at: { x: number; y: number }, tile: HTMLElement) {
    const f = find(key); if (!f) return;
    const s = blocks[f[0]]!.items[f[1]]!, id = Number(s.id), how = pref("photos.sensitive");
    if (s.home === "immich") {
      const url = s.photo?.url || (S.cfg.immich_url ? `${S.cfg.immich_url}/photos/${s.id}` : "");
      const own: Own = { immich: () => { window.open(url, "_blank", "noopener"); } };
      popMenu(fileRows(fileMenu({ path: null, kind: null }, { immich: !!url }), { id: 0, name: s.name, path: null }, own), `More for ${s.name}`, at, tile, own);
      return;
    }
    const marks = markable(s), groups = fileMenu({ path: s.path, kind: s.video ? "video" : "image" }, {
      select: true, fav: marks ? !!s.favorite : undefined, archived: marks ? !!s.archived : undefined,
      sensitive: !(s.sensitive && how === "hide") ? s.sensitive : undefined,
    });
    const own: Own = {
      select: () => { if (S.sel.has(id)) setPicking(true); else void toggle(key, false); },
      download: () => download([s]), offline: () => guard(() => keep([{ id, name: s.name, kind: s.video ? "video" : "image" }])),
      fav: () => markChosen("favorite", [s]), archive: () => markChosen("archived", [s]), share: () => linkTo(s),
    };
    popMenu(fileRows(groups, { id, name: s.name, path: s.path, sensitive: s.sensitive }, own), `More for ${s.name}`, at, tile, own);
  }

  /** The month under the line above, with its count */
  function heading() {
    const h = bar.querySelector("h2"); if (!h) return;
    if (results) { const b = blocks[0]; h.innerHTML = `Results${b?.done && !b.failed ? `<small>${b.items.length.toLocaleString()} found</small>` : ""}`; return; }
    if (o.archive) { const n = blocks.reduce((sum, b) => sum + b.n, 0); h.innerHTML = `Archive${blocks.length ? `<small>${count(n)}</small>` : ""}`; return; }
    const i = blockAt(anchorY()); if (i === current && h.textContent) return;
    current = i;
    const b = blocks[i];
    h.innerHTML = b?.n ? `${esc(b.title)}${o.favorites ? "" : `<small>${count(b.n)}</small>`}` : o.favorites ? "Favorites" : "Photos";
  }

  // ------------------------------------------------------------ where things are
  const barTop = () => $maybe(".top")?.offsetHeight ?? 0;
  /** Just under the sticky lines, in page coordinates */
  const anchorY = () => scrollY + barTop() + bar.offsetHeight + 2;
  const topOf = (el: Element) => el.getBoundingClientRect().top + scrollY;
  const live = () => blocks.filter(b => b.n > 0);
  /** The block at a height of the page: the last one that begins above it */
  function blockAt(y: number) {
    let lo = 0, hi = blocks.length - 1, found = blocks.findIndex(b => b.n > 0);
    while (lo <= hi) {
      let m = (lo + hi) >> 1;
      while (m > lo && !blocks[m]!.n) m--;
      const b = blocks[m]!;
      if (!b.n) { lo = ((lo + hi) >> 1) + 1; continue; }
      if (topOf(b.el) <= y) { found = m; lo = ((lo + hi) >> 1) + 1; } else hi = m - 1;
    }
    return found;
  }
  const rowOf = (b: Block, i: number) => b.rows.find(r => i >= r.from && i < r.to);

  // ------------------------------------------------------------ rows
  function layout(b: Block) {
    const phone = isPhone(), H = rowHeight(), rows: Row[] = [];
    let y = 0, per: number, step: number;
    if (phone) {
      const cols = Math.max(1, Math.floor((width + PHONE_GAP) / (PHONE_MIN + PHONE_GAP))), size = (width - (cols - 1) * PHONE_GAP) / cols;
      for (let from = 0; from < b.items.length; from += cols, y += size + PHONE_GAP) {
        const to = Math.min(b.items.length, from + cols);
        rows.push({ from, to, y, h: size, widths: Array<number>(to - from).fill(size) });
      }
      per = cols; step = size + PHONE_GAP;
    } else {
      for (let from = 0; from < b.items.length; y += H + GAP) {
        const basis: number[] = [];
        let sum = 0, to = from;
        while (to < b.items.length) {
          const w = H * Math.min(4, Math.max(0.4, b.items[to]!.ratio ?? 4 / 3));
          if (to > from && sum + w + (to - from) * GAP > width) break;
          basis.push(w); sum += w; to++;
        }
        const room = width - (to - from - 1) * GAP, grow = to < b.items.length || !b.done ? room / sum : Math.min(1.6, room / sum);
        rows.push({ from, to, y, h: H, widths: basis.map(w => w * grow) });
        from = to;
      }
      per = Math.max(1, Math.floor((width + GAP) / (H * 1.3 + GAP))); step = H + GAP;
    }
    const waiting = b.done ? 0 : Math.max(b.failed || !b.items.length ? 1 : 0, Math.ceil((b.n - b.items.length) / per));
    b.rows = rows; b.height = y + waiting * step;
    b.el.hidden = !b.n;
    b.body.style.height = `${b.height}px`;
    b.body.classList.toggle("wait", waiting > 0);
    b.body.style.setProperty("--step", `${step}px`);
  }

  function tile(b: Block, i: number, w: number) {
    const s = b.items[i]!, d = takenAt(s), p = s.photo;
    const moving = s.live && pref("photos.live"), hov = !moving && s.video && pref("photos.autoplay");
    const first = !results && d && d.getDate() !== (b.items[i - 1] ? takenAt(b.items[i - 1]!) : null)?.getDate();
    const sel = S.sel.has(Number(s.id));
    const label = [p?.caption || s.name, d ? d.toLocaleDateString(undefined, { dateStyle: "long" }) : "", s.place, s.video ? "video" : "", s.favorite ? "favorite" : "", results && s.archived ? "archived" : ""].filter(Boolean).join(", ");
    const motion = moving ? (s.home === "nas" ? `data-live-src="${esc(s.live!)}"` : `data-live="${esc(p?.live ?? "")}"`) : hov ? `data-live-src="${s.home === "nas" ? `/api/file/${s.edit ?? s.id}` : `/api/immich/video/${esc(s.id)}`}"` : "";
    // Only a search shows archived ones among the others, so only there they're told apart
    const marks = `${results && s.archived ? `<span class="mkbox">${icon("archive")}</span>` : ""}${s.favorite ? `<span class="mkfav">${icon("heart")}</span>` : ""}`;
    return `<a href="javascript:void 0" class="ph${s.video ? " isvid" : ""}${hov ? " hoverplay" : ""}${moving ? " islive" : ""}${veiled(s) && !shown.has(s.key) ? " sens" : ""}${sel ? " on" : ""}" style="width:${w.toFixed(2)}px" data-k="${esc(s.key)}" ${motion} aria-label="${esc(label)}"${picking ? ` role="checkbox" aria-checked="${sel}"` : ""}>
      <img loading="lazy" decoding="async" src="${esc(thumbOf(s))}" alt="" draggable="false" onerror="this.parentNode.classList.add('nothumb');this.remove()">${o.nas ? `<span class="pick" aria-hidden="true"><svg class="i" viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg></span>` : ""}${s.video || moving || marks ? `<span class="mk">${s.video ? `${esc(s.length ?? "")}${icon("play")}` : moving ? `<span class="livebadge">LIVE</span>` : ""}${marks}</span>` : ""}${first ? `<span class="day"><b>${esc(dayLabel(d))}</b>${s.place ? `<span> · ${esc(s.place)}</span>` : ""}</span>` : ""}</a>`;
  }

  /** Only the rows near the screen are in the page: `lo` to `hi`, from the top of the block's own body */
  function drawBlock(b: Block, lo: number, hi: number) {
    const keep = new Map<string, HTMLElement>();
    let a = 0, z = b.rows.length;
    while (a < z) { const m = (a + z) >> 1; if (b.rows[m]!.y + b.rows[m]!.h < lo) a = m + 1; else z = m; }
    for (let i = a; i < b.rows.length && b.rows[i]!.y <= hi; i++) {
      // (everything a tile shows: a date or place that was put right is a new row. Whether the first one says its day goes by the one before)
      const r = b.rows[i]!, sig = `${r.from}:${r.widths.map(w => w.toFixed(1)).join(",")}:${b.items.slice(r.from, r.to).map(s => `${s.key}${s.favorite ? "f" : ""}${s.archived ? "a" : ""}${s.taken ?? ""}${s.place ?? ""}`).join(",")}:${b.items[r.from - 1]?.taken ?? ""}:${picking}`;
      let el = b.drawn.get(sig);
      if (!el) {
        el = document.createElement("div"); el.className = "tlr";
        el.innerHTML = r.widths.map((w, k) => tile(b, r.from + k, w)).join("");
        b.body.appendChild(el);
      }
      el.style.top = `${r.y}px`; el.style.height = `${r.h}px`;
      keep.set(sig, el);
    }
    for (const [sig, el] of b.drawn) if (!keep.has(sig)) el.remove();
    b.drawn = keep;
    let err = b.body.querySelector<HTMLElement>(".tlfail");
    if (b.failed && !err) {
      err = document.createElement("div"); err.className = "tlfail"; err.setAttribute("role", "alert");
      err.innerHTML = `<span>${esc(b.title || "The search")} couldn't be loaded: ${esc(b.failed)}</span><button type="button" class="sm" data-tl="again">Try again</button>`;
      b.body.prepend(err);
    } else if (!b.failed) err?.remove();
  }

  const clearRows = (b: Block) => { for (const el of b.drawn.values()) el.remove(); b.drawn.clear(); };

  function draw() {
    if (dead || !blocks.length) return;
    const lo = scrollY - innerHeight * 1.5, hi = scrollY + innerHeight * 2.5, seen = new Set<Block>();
    for (let i = Math.max(0, blockAt(lo)); i < blocks.length; i++) {
      const b = blocks[i]!; if (!b.n) continue;
      const t = topOf(b.body);
      if (t > hi) break;
      if (t + b.height < lo) continue;
      drawBlock(b, lo - t, hi - t); seen.add(b); drawn.add(b);
    }
    for (const b of drawn) if (!seen.has(b)) { clearRows(b); drawn.delete(b); }
  }

  /** What's on the screen stays where it is, whatever grows or shrinks above it */
  function steady(change: () => void, moving = new Set<string>()) {
    const y = anchorY();
    let spot: (() => number) | null = null;
    const i = scrollY > 0 ? blockAt(y) : -1, b = blocks[i];
    if (b && b.el.getBoundingClientRect().top + scrollY <= y) {
      // (held by one that stays: not by one that's on its way to another date)
      const bt = topOf(b.body), stays = (r: Row) => b.items.slice(r.from, r.to).find(s => !moving.has(s.key)), row = b.rows.find(r => bt + r.y + r.h > y && stays(r)), next = blocks.slice(i + 1).find(x => x.n > 0);
      if (row) {
        const key = stays(row)!.key, off = bt + row.y - y;
        spot = () => { const at = b.items.findIndex(s => s.key === key), r = at < 0 ? undefined : rowOf(b, at); return r ? topOf(b.body) + r.y - off : y; };
      } else if (y - topOf(b.el) > innerHeight / 3 && next && topOf(next.el) < y + innerHeight) {
        const off = topOf(next.el) - y; spot = () => topOf(next.el) - off;
      } else { const off = topOf(b.el) - y; spot = () => topOf(b.el) - off; }
    }
    change();
    if (spot) { const d = spot() - y; if (Math.abs(d) >= 0.5) scrollBy(0, d); }
  }

  function relayout() {
    const w = blocks[0] ? $(".tl").clientWidth - parseFloat(getComputedStyle(body).paddingLeft) - parseFloat(getComputedStyle(body).paddingRight) : 0;
    width = w;
    page.style.setProperty("--toph", `${barTop()}px`);
    for (const b of blocks) layout(b);
  }
  const redo = () => { steady(() => { relayout(); draw(); }); drawRail(); };

  // ------------------------------------------------------------ fetching
  function addItems(b: Block, items: Shot[]) {
    for (const s of items) {
      const k = s.photo?.checksum || s.key;
      if (b.seen.has(s.key) || b.seen.has(k)) continue;
      b.seen.add(s.key); b.seen.add(k); b.items.push(s);
      known.set(Number(s.id), { s, month: b.month });
      if (s.path) paths.set(Number(s.id), s.path);
    }
  }
  const showIt = (p: Photo) => pref("photos.screenshots") || !SHOT_NAME.test(p.name || "");
  const nasQuery = () => `kind=${o.kind}&screenshots=${pref("photos.screenshots") ? 1 : 0}&exclude=${encodeURIComponent(pref("photos.exclude").join(","))}${o.favorites ? "&favorites=1" : ""}${o.archive ? "&archived=1" : ""}${filtered()}`;
  const filtered = () => { const p = new URLSearchParams(filterParams(fl)).toString(); return p ? `&${p}` : ""; };

  async function askMonth(month: string, after: string | null): Promise<{ items: Shot[]; after: string | null }> {
    const q = `month=${month}${after ? "&after=" + encodeURIComponent(after) : ""}`;
    if (o.nas) {
      const r = await within(api<NasPhotos>(`/api/photos/nas?${q}&${nasQuery()}`));
      return { items: r.items.map(nasShot), after: r.after ?? null };
    }
    const r = await within(api<PhotoPage>(`/api/photos/timeline?${q}${o.kind ? "&kind=" + o.kind : ""}`));
    if (r.error) throw new Error(r.error);
    return { items: r.items.filter(showIt).map(immichShot), after: r.after ?? null };
  }

  /** The next page of a month. Asked for while it's on its way, it's the same one */
  function fetchMore(b: Block): Promise<void> {
    if (b.loading || b.done) return b.loading ?? Promise.resolve();
    inflight++; b.failed = "";
    return b.loading = (async () => {
      try {
        const r = await askMonth(b.month, b.after);
        if (dead) return;
        steady(() => { addItems(b, r.items); b.after = r.after; b.done = !r.after; if (b.done) b.n = b.items.length; layout(b); draw(); });
      } catch (e) {
        if (dead) return;
        steady(() => { b.failed = errText(e); layout(b); draw(); });
      } finally { b.loading = null; inflight--; if (!dead) { heading(); drawRail(); } }
    })();
  }

  /** All of a month, for selecting it. Whether it's all there */
  async function loadAll(b: Block) {
    while (!b.done && !dead) { await fetchMore(b); if (b.failed) return false; }
    return !dead;
  }

  /** What's near the screen and not there yet, the nearest first, a few at a time */
  function pump() {
    if (dead || results) return;
    pumpY = scrollY;
    const lo = scrollY - innerHeight * 1.5, hi = scrollY + innerHeight * 2.5, mid = scrollY + innerHeight / 2;
    const want: [number, Block][] = [];
    for (let i = Math.max(0, blockAt(lo)); i < blocks.length; i++) {
      const b = blocks[i]!; if (!b.n) continue;
      const t = topOf(b.body);
      if (t > hi) break;
      if (t + b.height >= lo && !b.done && !b.loading && !b.failed) want.push([mid < t ? t - mid : mid > t + b.height ? mid - t - b.height : 0, b]);
    }
    for (const [, b] of want.sort((a, c) => a[0] - c[0])) {
      if (inflight >= AT_ONCE) break;
      void fetchMore(b).then(() => { if (!dead) pump(); });
    }
  }
  /** Not every month that's passed on the way: it waits until the page rests, unless it's only moving slowly */
  function soon() {
    clearTimeout(restT);
    restT = setTimeout(pump, REST);
    if (!dragging && Math.abs(scrollY - pumpY) > innerHeight / 3 && Math.abs(scrollY - pumpY) < innerHeight) pump();
  }

  // ------------------------------------------------------------ the dates down the edge
  const most = () => Math.max(1, document.documentElement.scrollHeight - innerHeight);
  let railFrame = 0;
  function drawRail() {
    if (railFrame) return;
    railFrame = requestAnimationFrame(() => {
      railFrame = 0;
      if (dead) return;
      const list = live();
      rail.classList.toggle("hidden", results || list.length < 2 && most() < innerHeight);
      if (rail.classList.contains("hidden")) return;
      page.style.setProperty("--barh", `${bar.offsetHeight}px`);
      const h = rail.clientHeight, max = most(), off = barTop() + bar.offsetHeight;
      let html = "", last = -99, dotAt = -99, year = "";
      for (const b of list) {
        const y = b.month.slice(0, 4), at = Math.min(1, Math.max(0, (topOf(b.el) - off) / max)) * h;
        if (y !== year && at - last > 18) { html += `<i style="top:${at}px">${b.month === "undated" ? "?" : y}</i>`; last = dotAt = at; }
        else if (at - dotAt > 10) { html += `<u style="top:${at}px"></u>`; dotAt = at; }
        year = y;
      }
      for (const el of rail.querySelectorAll("i,u")) el.remove();
      marker.insertAdjacentHTML("beforebegin", html);
      mark();
    });
  }
  function mark() {
    if (rail.classList.contains("hidden")) return;
    const f = Math.min(1, scrollY / most());
    marker.style.top = `${f * 100}%`;
    const list = live(), b = blocks[blockAt(anchorY())];
    rail.setAttribute("aria-valuemax", String(Math.max(0, list.length - 1)));
    rail.setAttribute("aria-valuenow", String(b ? list.indexOf(b) : 0));
    rail.setAttribute("aria-valuetext", b?.title ?? "");
    const at = hovering >= 0 && !dragging ? blocks[blockAt(hovering * most() + barTop() + bar.offsetHeight + 2)] : b;
    bubble.textContent = at?.title ?? "";
    bubble.style.top = `${(hovering >= 0 && !dragging ? hovering : f) * 100}%`;
  }
  const along = (e: PointerEvent) => { const r = rail.getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)); };
  function jumpTo(b: Block | undefined) {
    if (!b) return;
    scrollTo(0, Math.max(0, topOf(b.el) - barTop() - bar.offsetHeight));
  }
  rail.addEventListener("pointerdown", e => { e.preventDefault(); rail.setPointerCapture(e.pointerId); dragging = true; rail.classList.add("drag"); scrollTo(0, along(e) * most()); mark(); }, on);
  rail.addEventListener("pointermove", e => { hovering = along(e); if (dragging) scrollTo(0, hovering * most()); mark(); }, on);
  rail.addEventListener("pointerleave", () => { hovering = -1; mark(); }, on);
  for (const x of ["pointerup", "pointercancel"] as const) rail.addEventListener(x, () => { if (!dragging) return; dragging = false; rail.classList.remove("drag"); if (isPhone()) hovering = -1; soon(); idle(); }, on);
  rail.addEventListener("keydown", e => {
    const list = live(), at = list.indexOf(blocks[blockAt(anchorY())]!);
    const step: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1, PageDown: 12, PageUp: -12, Home: -list.length, End: list.length };
    if (step[e.key] === undefined) return;
    e.preventDefault();
    jumpTo(list[Math.min(list.length - 1, Math.max(0, at + step[e.key]!))]);
  }, on);
  /** On a phone the handle is there while the page moves */
  function idle() {
    rail.classList.add("moving");
    clearTimeout(idleT);
    idleT = setTimeout(() => { if (!dragging) rail.classList.remove("moving"); }, 1500);
  }

  // ------------------------------------------------------------ selecting
  function markTiles() {
    for (const el of body.querySelectorAll<HTMLElement>(".ph")) {
      const sel = S.sel.has(Number(el.dataset.k!.slice(1)));
      el.classList.toggle("on", sel);
      if (picking) { el.setAttribute("role", "checkbox"); el.setAttribute("aria-checked", String(sel)); } else { el.removeAttribute("role"); el.removeAttribute("aria-checked"); }
    }
    for (const b of blocks) { const h = b.el.querySelector<HTMLButtonElement>(".mon button"); if (h) h.disabled = !picking; }
  }
  function setPicking(v: boolean) {
    if (picking === v) { drawBar(); markTiles(); return; }
    steady(() => {
      picking = v;
      if (!v) { S.sel.clear(); lastKey = ""; }
      drawBar(); markTiles(); draw();
    });
  }
  const find = (key: string): [number, number] | null => {
    for (let i = 0; i < blocks.length; i++) { const k = blocks[i]!.items.findIndex(s => s.key === key); if (k >= 0) return [i, k]; }
    return null;
  };
  async function toggle(key: string, range: boolean) {
    const id = Number(key.slice(1)), from = range && lastKey ? find(lastKey) : null, to = find(key);
    if (from && to) {
      lastKey = key;
      let [a, z] = [from, to];
      if (z[0] < a[0] || z[0] === a[0] && z[1] < a[1]) [a, z] = [z, a];
      const between = blocks.slice(a[0], z[0]);
      // What lies between may not have come yet: it's brought first, or nothing would say that it's left out
      if (between.some(b => !b.done)) { setPicking(true); toast("Getting the photos in between…"); }
      for (const b of between) if (!await loadAll(b)) { if (!dead) toast(`${b.title} couldn't be loaded, so only what's there is selected`); break; }
      if (dead) return;
      for (let i = a[0]; i <= z[0]; i++) {
        const items = blocks[i]!.items;
        for (const s of items.slice(i === a[0] ? a[1] : 0, i === z[0] ? z[1] + 1 : items.length)) S.sel.add(Number(s.id));
      }
    } else {
      S.sel.has(id) ? S.sel.delete(id) : S.sel.add(id);
      lastKey = key;
    }
    setPicking(true);
  }
  async function pickMonth(b: Block) {
    if (!b.done) toast(`Getting all of ${b.title}…`);
    if (!await loadAll(b)) { if (!dead) toast(`${b.title} couldn't be loaded: ${b.failed}`); return; }
    const ids = b.items.map(s => Number(s.id)), all = ids.every(i => S.sel.has(i));
    for (const i of ids) all ? S.sel.delete(i) : S.sel.add(i);
    setPicking(true);
  }

  const chosen = () => blocks.flatMap(b => b.items).filter(s => S.sel.has(Number(s.id)));
  function download(list: Shot[]) {
    if (list.length > 20 && !askAnyway(`Download ${list.length.toLocaleString()} files one by one?`)) return;
    list.forEach((s, i) => setTimeout(() => {
      const a = document.createElement("a"); a.href = `/api/file/${s.edit ?? s.id}?download=true`; a.download = s.name; document.body.appendChild(a); a.click(); a.remove();
    }, i * 300));
  }
  /** As it's shown: with the edit, and not the original with what was cropped away (as in the viewer) */
  const linkTo = (s: Shot) => shareDialog({ item_id: Number(s.edit ?? s.id), label: s.name });
  function share() {
    const list = chosen();
    if (list.length !== 1) { toast("A link is for one photo at a time. For several, add them to an album and share that."); return; }
    linkTo(list[0]!);
  }

  // ------------------------------------------------------------ after files have been moved or trashed
  /** The months asked about again, and these months' photos with them: the page stays where it is */
  async function refresh(months: Set<string>, redated = new Set<string>()) {
    const mine = round, got = await askMonths();
    // Dates changed: a month with more or fewer than before got or lost some, wherever they came from
    if (redated.size) for (const b of blocks) if ((got.get(b.month) ?? 0) !== b.n) months.add(b.month);
    await Promise.all(blocks.filter(b => months.has(b.month)).map(b => b.loading));
    const fresh = new Map<string, { items: Shot[]; after: string | null }>();
    for (const b of blocks) {
      if (!months.has(b.month) || !b.items.length) continue;
      const items: Shot[] = [];
      let after: string | null = null;
      const want = b.done ? Infinity : b.items.length;
      do { const r = await askMonth(b.month, after); items.push(...r.items); after = r.after; } while (after && items.length < want);
      fresh.set(b.month, { items, after });
    }
    if (dead) return;
    if (mine !== round) { void loadChoices(); return; }        // other filters were chosen meanwhile: what came is of the ones before
    steady(() => {
      // A month there was nothing in before takes its place, newest first and the undated ones last
      const have = new Set(blocks.map(b => b.month)), rank = (m: string) => m === "undated" ? "" : m;
      for (const [m, n] of got) {
        if (have.has(m) || results) continue;
        const b = block(m, monthTitle(m), n), at = blocks.findIndex(x => rank(x.month) < rank(m));
        if (at < 0) { body.appendChild(b.el); blocks.push(b); } else { body.insertBefore(b.el, blocks[at]!.el); blocks.splice(at, 0, b); }
      }
      for (const b of blocks) {
        b.n = got.get(b.month) ?? 0;
        const f = fresh.get(b.month);
        if (f) { b.items = []; b.seen.clear(); addItems(b, f.items); b.after = f.after; b.done = !f.after; if (b.done) b.n = b.items.length; }
        else if (months.has(b.month)) { b.done = false; b.items = []; b.seen.clear(); b.after = null; }
        layout(b);
      }
      // What was said to be empty has something again
      if (live().length && !body.querySelector(".tlm")) { body.replaceChildren(...blocks.map(b => b.el)); relayout(); }
      draw();
    }, redated);
    current = -1; heading(); drawRail();
    if (!live().length) none();
    pump(); void loadChoices();
  }
  const monthsOf = (ids: number[]) => new Set(blocks.filter(b => b.items.some(s => ids.includes(Number(s.id)))).map(b => b.month));
  async function changed(months: Set<string>) {
    try { await refresh(months); } catch (e) { if (!dead) toast(`The page couldn't be brought up to date: ${errText(e)}`, 6000); }
  }

  async function trashed(ids: number[], r: FsResult) {
    const months = monthsOf(ids), list = blocks.flatMap(b => b.items).filter(s => ids.includes(Number(s.id)));
    S.sel.clear(); setPicking(false);
    const left = r.errors.length ? `${r.errors.length} couldn't go there: ${r.errors[0]}` : "";
    if (!r.trashed) toast(left || "Nothing was there to move to the Trash", 6000);
    await changed(months);
    if (!r.trashed || dead && !list.length) return;
    const stayed = new Set(blocks.flatMap(b => b.items.map(s => s.id)));
    const went = list.filter(s => !stayed.has(s.id) && s.path);
    undoToast(`${count(r.trashed)} moved to Trash${left && `; ${left}`}`, async () => {
      // The Trash is asked where each of them lies now. A Live Photo's short video went along under its own name
      const trash = await api<{ items: { path: string; from: string }[] }>("/api/trash");
      const stem = (p: string) => p.replace(/\.[^./]*$/, "");
      const found: string[] = [];
      for (const s of went) {
        const own = trash.items.find(e => e.from === s.path);
        if (own) found.push(own.path);
        const clip = s.live ? trash.items.find(e => stem(e.from) === stem(s.path!) && /\.(mov|mp4)$/i.test(e.from)) : undefined;
        if (clip) found.push(clip.path);
      }
      if (!found.length) throw new Error("they aren't in the Trash any more");
      const back = await api<{ restored: number; errors: string[] }>("/api/trash/restore", { method: "POST", body: { paths: found } });
      if (back.errors.length) toast(back.errors[0]!, 6000);
      await changed(months);
    }, e => `Couldn't undo: ${errText(e)}. It's in the Trash.`);
  }
  S.photosTrashed = trashed;
  S.photosMoved = async ids => { const months = monthsOf(ids); S.sel.clear(); setPicking(false); await changed(months); };

  // ------------------------------------------------------------ date, place and stars
  /** They were changed. `at`: the one the viewer shows, which is brought along to where it is now */
  async function edited(ids: number[], field: Field, at?: { key: string; month: string }) {
    if (dead) { if (["photos", "videos"].includes(parseHash().route) && !viewing()) void render(); return; }
    // The grid shows no stars: they matter when they're filtered by, and to what the filter offers
    if (field === "rating" && !fl.rating) { void loadChoices(); return; }
    try {
      if (results) {
        const items = await askResults(), b = blocks[0];
        if (dead || !b) return;
        steady(() => { b.items = []; b.seen.clear(); addItems(b, items.shots); b.n = b.items.length; layout(b); draw(); });
        if (!b.n) none(); else if (!body.querySelector(".tlm")) { body.replaceChildren(b.el); relayout(); draw(); }
        heading(); void loadChoices();
        return;
      }
      await refresh(monthsOf(ids), new Set(ids.map(id => `n${id}`)));
      const b = at && !find(at.key) ? blocks.find(x => x.month === at.month) : undefined;
      while (b && !dead && !b.done && !find(at!.key)) { await fetchMore(b); if (b.failed) break; }
    } catch (e) { if (!dead) toast(`The page couldn't be brought up to date: ${errText(e)}`, 6000); }
  }
  function editChosen(run: (list: Target[], ed: Editing) => unknown) {
    const list = chosen().map(s => ({ id: Number(s.id), video: s.video, taken: takenAt(s), place: s.place }));
    if (list.length) void run(list, { changed: edited, saved: () => setPicking(false) });
  }

  // ------------------------------------------------------------ favorites and the archive
  const belongs = (s: Shot) => results || !!s.archived === o.archive && (!o.favorites || !!s.favorite);
  const viewing = () => document.documentElement.classList.contains("viewing");
  /** What isn't of this page any more leaves the grid: of `ids`, or of all there is */
  function drop(ids?: number[]) {
    const out = (s: Shot) => !belongs(s) && (!ids || ids.includes(Number(s.id)));
    steady(() => {
      for (const b of blocks) {
        const stay = b.items.filter(s => !out(s)), gone = b.items.length - stay.length;
        if (gone) { for (const s of b.items) if (out(s)) S.sel.delete(Number(s.id)); b.items = stay; b.n -= gone; stale.add(b.month); layout(b); }
      }
      draw();
    });
    current = -1; heading(); drawRail();
    if (blocks.length && !live().length) none();
  }
  const catchUp = () => { if (!stale.size) return; const months = new Set(stale); stale.clear(); void changed(months); };
  const marks: MarkPage = {
    show(ids, field: MarkField, value) {
      if (dead) return;
      for (const id of ids) { const k = known.get(id); if (k) k.s[field] = value; }
      // A heart taken off in the viewer: the photo stays in there, and leaves the grid when that's closed
      if (field === "favorite" && viewing()) draw(); else drop(ids);
    },
    settled(ids) {
      // Undo pressed after this grid was left: the one that's there now is drawn anew
      if (dead) { if (["photos", "videos"].includes(parseHash().route) && !viewing()) void render(); return; }
      for (const id of ids) { const k = known.get(id); if (k && (!belongs(k.s) || !find(k.s.key))) stale.add(k.month); }
      if (!viewing()) catchUp();
    },
  };
  function markChosen(field: MarkField, list = chosen()) {
    if (!list.length) return;
    // All of them have it: it's taken off. Else all of them get it
    const value = !list.every(s => s[field]), todo = list.filter(s => !!s[field] !== value);
    const said = (done: number[]) => {
      const n = counted(todo.filter(s => done.includes(Number(s.id))));
      return field === "favorite" ? `${n} ${value ? "added to" : "taken out of"} Favorites` : `${n} ${value ? "archived" : "back in Photos"}`;
    };
    setPicking(false);
    void setMarks(todo.map(s => Number(s.id)), field, value, marks, said);
  }

  // ------------------------------------------------------------ the viewer
  /** From the month it was opened in, as far as what's there goes on without a gap */
  function run(at: number): [number, number] {
    let a = at, z = at;
    while (a > 0 && (!blocks[a - 1]!.n || blocks[a - 1]!.done)) a--;
    while (z < blocks.length - 1 && (!blocks[z]!.n || blocks[z]!.done) && (!blocks[z + 1]!.n || blocks[z + 1]!.items.length)) z++;
    return [a, z];
  }
  function open(key: string, slides = false) {
    const at = find(key); if (!at) return;
    let month = blocks[at[0]]!.month;            // months come and go as dates are changed, so it's held by its name
    const start = () => Math.max(0, blocks.findIndex(b => b.month === month));
    const shots = () => { const [a, z] = run(start()); return blocks.slice(a, z + 1).flatMap(b => b.items); };
    const more = async () => {
      const had = shots().length;
      for (;;) {
        const [, z] = run(start());
        let b = blocks[z]!;
        if (b.done) { const next = blocks.slice(z + 1).find(x => x.n > 0); if (!next) return false; b = next; }
        await fetchMore(b);
        if (b.failed) { toast(`${b.title} couldn't be loaded: ${b.failed}`); return false; }
        if (dead) return false;
        if (shots().length > had) return true;
      }
    };
    const closed = (k: string) => {
      if (dead) return;
      drop(); catchUp();
      const f = find(k); if (!f) return;
      const b = blocks[f[0]]!, r = rowOf(b, f[1]); if (!r) return;
      const y = topOf(b.body) + r.y, lo = anchorY();
      if (y < lo || y + r.h > scrollY + innerHeight) scrollTo(0, y - (innerHeight - r.h) / 2);
      draw();
      body.querySelector<HTMLElement>(`.ph[data-k="${CSS.escape(k)}"]`)?.focus({ preventScroll: true });
    };
    const left = new Map<string, string>();
    const gone = (k: string) => {
      const f = find(k); if (!f) return;
      const b = blocks[f[0]]!;
      left.set(k, b.month);
      S.sel.delete(Number(b.items[f[1]]!.id));
      steady(() => { b.items.splice(f[1], 1); b.n--; layout(b); draw(); });
      current = -1; heading(); drawRail();
      if (!live().length) none();
    };
    // Put back: its month is asked for again, and the page stays where it is
    const back = (k: string) => { const m = left.get(k); if (dead || !m || !live().length) return false; void changed(new Set([m])); return true; };
    const moved = async (ids: number[], field: Field, now?: { key: string; month: string }) => {
      await edited(ids, field, now);
      const f = now && find(now.key); if (f) month = blocks[f[0]]!.month;
    };
    const v: Viewing = { shots, at: key, more, closed, gone, back, edited: moved, marks: { ...marks, leaves: s => !results && !!s.archived !== o.archive } };
    if (slides) slideshow(v); else openViewer(v);
  }

  // ------------------------------------------------------------ what's pressed
  // The rows of the three dots' menu lie beside the page, not in it
  document.addEventListener("click", e => { if ((e.target as Element).closest(".popmenu [data-tl]")) pressed(e); }, on);
  page.addEventListener("click", pressed, on);
  function pressed(e: MouseEvent) {
    const t = e.target as Element, act = t.closest<HTMLElement>("[data-tl]")?.dataset.tl;
    if (act) {
      if (act === "select") setPicking(true);
      if (act === "clear") go("photos", { kind: o.kind, ...filterParams(fl) });
      if (act === "archive") go("photos", filterParams(fl), "archive");
      if (act === "leave") go("photos", filterParams(fl));
      if (act === "filter") openFilter();
      if (act === "unfilter") { const k = t.closest<HTMLElement>("[data-f]")!.dataset.f as keyof Filters; setFilters({ ...fl, [k]: NONE[k] }, true); }
      if (act === "slideshow") { const first = body.querySelectorAll<HTMLElement>(".ph"), y = barTop() + bar.offsetHeight; const at = [...first].find(el => el.getBoundingClientRect().top >= y - 4) ?? first[0]; if (at) open(at.dataset.k!, true); }
      if (act === "again") { const b = blocks.find(x => x.el.contains(t)); if (b) { b.failed = ""; results ? void showTimeline(o) : void fetchMore(b).then(pump); } }
      if (act === "month") { const b = blocks.find(x => x.el.contains(t)); if (b && picking) void pickMonth(b); }
      return;
    }
    const el = t.closest<HTMLElement>(".ph"); if (!el) return;
    e.preventDefault();
    if (held) { held = false; return; }
    const key = el.dataset.k!;
    if (o.nas && (picking || t.closest(".pick"))) void toggle(key, (e as MouseEvent).shiftKey);
    else open(key);
  }
  // A sensitive one that was tapped stays shown, also when its row is drawn again
  body.addEventListener("unsens", e => { const k = (e.target as HTMLElement).dataset.k; if (k) shown.add(k); }, on);
  // A finger held on a photo selects it
  let fx = 0, fy = 0;
  body.addEventListener("pointerdown", e => {
    held = false; clearTimeout(holdT);
    const el = (e.target as Element).closest<HTMLElement>(".ph");
    if (!el || !o.nas || e.pointerType === "mouse") return;
    fx = e.clientX; fy = e.clientY;
    holdT = setTimeout(() => { held = true; void toggle(el.dataset.k!, false); }, 420);
  }, on);
  body.addEventListener("pointermove", e => { if (Math.hypot(e.clientX - fx, e.clientY - fy) > 10) clearTimeout(holdT); }, on);
  for (const x of ["pointerup", "pointercancel"] as const) body.addEventListener(x, () => clearTimeout(holdT), on);
  // A finger's hold selects; a right-click, without Shift, opens the tile's menu
  body.addEventListener("contextmenu", e => {
    if (held || (e as PointerEvent).pointerType === "touch") { e.preventDefault(); return; }
    const el = (e.target as Element).closest<HTMLElement>(".ph"); if (!el || e.shiftKey) return;
    e.preventDefault(); tileMenu(el.dataset.k!, { x: e.clientX, y: e.clientY }, el);
  }, on);
  // Before the Escape in events.ts, which would take a menu away first and then look no different from nothing being open
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && picking && !$maybe(".modal-bg, .bmore[open], .optpop, .popmenu, .palette")) setPicking(false);
  }, { capture: true, signal: stop.signal });
  page.addEventListener("input", e => { if ((e.target as HTMLElement).dataset.act === "ptile") requestAnimationFrame(redo); }, on);

  addEventListener("scroll", () => {
    clearTimeout(holdT); idle();
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; if (dead) return; draw(); heading(); mark(); });
    soon();
  }, { passive: true, signal: stop.signal });
  let seenW = 0, seenH = innerHeight;
  const sizes = new ResizeObserver(() => {
    const w = body.clientWidth;
    if (w === seenW && innerHeight === seenH) return;
    seenW = w; seenH = innerHeight;
    if (blocks.length) { redo(); pump(); }
  });
  sizes.observe(body);
  addEventListener("resize", () => { if (innerHeight !== seenH && blocks.length) { seenH = innerHeight; draw(); drawRail(); pump(); } }, on);

  const me = now = { dispose() {
    dead = true; panel?.shut(); stop.abort(); if (picking) $maybe(".bulkbar")?.remove(); sizes.disconnect(); clearTimeout(restT); clearTimeout(idleT); clearTimeout(holdT);
    if (S.photosTrashed === trashed) { delete S.photosTrashed; delete S.photosMoved; }
    if (now === me) now = null;
  } };
  S.cleanup = () => me.dispose();

  // ------------------------------------------------------------ the first of it
  function block(month: string, title: string, n: number): Block {
    const el = document.createElement("section"); el.className = "tlm";
    el.innerHTML = `${results ? "" : `<h3 class="mon"><button type="button" data-tl="month" title="Select all of ${esc(title)}" disabled>${esc(title)}</button></h3>`}<div class="tlbody"></div>`;
    return { month, title, n, items: [], seen: new Set(), after: null, done: false, loading: null, failed: "", el, body: el.lastElementChild as HTMLElement, rows: [], height: 0, drawn: new Map() };
  }
  const none = () => {
    body.innerHTML = `<div class="empty">${filtering(fl) ? "No photos with these filters." : o.archive ? "The archive is empty. Photos you archive leave the timeline and wait here." : o.favorites ? "No favorites yet. Open a photo and press the heart."
      : results ? `No ${what} look like that. Try simpler words, like the main thing in the picture.`
      : o.nas ? `No ${what} found in the NAS's folders.` : `No ${what} yet. Has Immich finished scanning your library?`}</div>`;
    rail.classList.add("hidden");
  };
  async function askMonths() {
    const r = await within(api<PhotoMonths & { error?: string; enabled?: boolean }>(o.nas ? `/api/photos/nas/months?${nasQuery()}` : `/api/photos/timeline/months${o.kind ? "?kind=" + o.kind : ""}`));
    if (r.error) throw new Error(r.error);
    return new Map(r.months.map(m => [m.month, m.n]));
  }

  async function askResults(): Promise<{ shots: Shot[]; why: string }> {
    if (o.nas) {
      const r = await within(api<PictureHits>(`/api/pictures/search?limit=200&kind=${o.kind}&q=${encodeURIComponent(o.q)}${filtered()}`));
      return { shots: r.items.map(nasShot), why: r.on ? "" : "Searching photos by what's in them isn't on." };
    }
    const r = await within(api<PhotoSearch>(`/api/photos?q=${encodeURIComponent(o.q)}${o.kind ? "&kind=" + o.kind : ""}`));
    if (r.error) throw new Error(r.error);
    return { shots: (r.results || []).filter(showIt).map(immichShot), why: "" };
  }

  /** `quiet`: what's there stays until the new is here. An answer to an earlier filter is dropped (`round`) */
  async function first(quiet = false) {
    const mine = ++round;
    ready = false; panel?.draw();
    if (!quiet) body.innerHTML = squidWait();
    try {
      if (results) {
        const { shots: items, why } = await askResults();
        if (!here() || dead || mine !== round) return;
        const b = block("results", "", 0);
        drawn.clear(); addItems(b, items); b.done = true; b.n = b.items.length; blocks = [b];
        if (!b.n) { none(); if (why) body.innerHTML = `<div class="empty">${why}</div>`; settled(); return; }
      } else {
        const got = await askMonths();
        if (!here() || dead || mine !== round) return;
        drawn.clear(); blocks = [...got].map(([m, n]) => block(m, monthTitle(m), n));
        if (!blocks.length) { none(); settled(); return; }
      }
    } catch (e) {
      if (!here() || dead || mine !== round) return;
      blocks = []; rail.classList.add("hidden"); body.innerHTML = `<div class="empty">The ${what} couldn't be loaded: ${esc(errText(e))}<br><button type="button" class="sm" style="margin-top:12px">Try again</button></div>`;
      body.querySelector("button")!.onclick = () => void first();
      return;
    }
    body.replaceChildren(...blocks.map(b => b.el));
    relayout(); draw(); settled(); drawRail(); pump();
  }
  /** What's shown is there: the line above, and the filter's box with its number */
  function settled() { ready = true; current = -1; heading(); panel?.draw(); }

  // ------------------------------------------------------------ the filter
  const shownCount = () => ready ? count(blocks.reduce((sum, b) => sum + b.n, 0)) : "";
  function drawChips() { chips.innerHTML = filterable ? filterChips(fl, choices) : ""; }
  /** What there is to choose from, for what's shown now */
  async function loadChoices() {
    if (!filterable) return;
    const mine = ++asked;
    // (no answer leaves what was there: the photos are the page, and they say it when the NAS is away)
    const got = await within(api<PhotoFilters>(`/api/photos/filters?${nasQuery()}`)).catch(() => null);
    if (dead || mine !== asked) return;
    if (got) choices = got;
    else if (panel && !choices) { toast("What can be chosen couldn't be asked for", 6000); panel.shut(); }
    if (!picking) { const had = bar.contains(document.activeElement) ? document.activeElement!.getAttribute("data-tl") : null; drawBar(); if (had) bar.querySelector<HTMLElement>(`[data-tl="${had}"]`)?.focus({ preventScroll: true }); }
    drawChips(); panel?.draw();
  }
  /** `add`: as a step that Back takes back. The address changes without the page being drawn anew */
  function setFilters(next: Filters, add: boolean) {
    fl = next;
    const q = new URLSearchParams(filterParams(fl)).toString();
    history[add ? "pushState" : "replaceState"](history.state, "", o.archive ? `#/photos/archive${q ? "?" + q : ""}` : link(o.favorites ? "favorites" : o.kind));
    setPicking(false); drawBar(); drawChips(); scrollTo(0, 0);
    void first(true); void loadChoices();
  }
  function openFilter() {
    if (panel) return;
    let stepped = false;
    panel = filterBox({
      now: () => fl, choices: () => choices, shown: shownCount,
      set: f => { setFilters(f, !stepped); stepped = true; },
      closed: () => { panel = null; if (dead) return; const b = bar.querySelector<HTMLElement>('[data-tl="filter"]'); (b?.offsetParent ? b : bar.querySelector<HTMLElement>(".pdots"))?.focus({ preventScroll: true }); },
    });
    void loadChoices();
  }

  drawBar(); drawChips();
  page.style.setProperty("--toph", `${barTop()}px`);
  o.ready?.();
  void loadChoices();
  await first();
}

// ---------------------------------------------------------------- the box at the top, while on Photos
const box = () => $<HTMLInputElement>("#q");
const shut = () => $maybe(".find")?.remove();

/** The top bar's box searches photos (with `q`, what it was asked), or everything again */
export function photoBox(on: boolean, q = "") {
  const el = box();
  if (on) el.dataset.photos = "1"; else delete el.dataset.photos;
  el.setAttribute("aria-label", on ? "Search photos" : "Search everything");
  el.placeholder = on ? "Search photos: a dog, Lisbon, Emma…" : "Search everything…";
  el.maxLength = on ? 300 : -1 >>> 1;
  if (on && document.activeElement !== el) el.value = q;
  if (!on) shut();
}
const searchFor = (q: string) => {
  const { route, params } = parseHash(), kind = route === "videos" ? "videos" : params.kind === "favorites" ? "" : params.kind || "";
  go("photos", { ...(kind ? { kind } : {}), ...(q ? { q } : {}), ...filterParams(filtersFrom(params)) });
};
export const photoSubmit = () => { shut(); searchFor(box().value.trim()); };

/** Chips under the empty box: the people with names, and the albums, where there are any */
async function offer() {
  if (!box().dataset.photos || box().value || $maybe(".find")) return;
  const [people, albums] = await Promise.all([
    mayOpen("people") ? api<People>("/api/people").then(r => r.people.filter(p => p.name && !p.hidden).slice(0, 8), () => []) : [],
    mayOpen("albums") ? api<AlbumCard[]>("/api/albums").then(r => r.slice(0, 8), () => []) : [],
  ]);
  if (document.activeElement !== box() || box().value || $maybe(".find") || !people.length && !albums.length) return;
  const el = document.createElement("div"); el.className = "find";
  el.innerHTML = `${people.length ? `<h5>People</h5><div class="chips">${people.map(p => `<a class="chip" href="#/people/${p.id}">${p.cover ? `<img src="/api/faces/${p.cover}/thumb" alt="">` : ""}${esc(p.name!)}</a>`).join("")}</div>` : ""}
    ${albums.length ? `<h5>Albums</h5><div class="chips">${albums.map(a => `<a class="chip" href="#/albums/${a.id}">${icon("album")}${esc(a.name)}</a>`).join("")}</div>` : ""}`;
  $("#qform").appendChild(el);
}
box().addEventListener("focus", () => void offer());
box().addEventListener("input", () => {
  if (!box().dataset.photos) return;
  if (box().value) { shut(); return; }
  if (parseHash().params.q) searchFor(""); else void offer();
});
box().addEventListener("keydown", e => { if (e.key === "Escape") shut(); });
document.addEventListener("click", e => { const t = e.target as Element; if (!t.closest("#qform") || t.closest(".find a")) shut(); });
document.addEventListener("focusin", e => { if (!(e.target as Element).closest("#qform")) shut(); });
