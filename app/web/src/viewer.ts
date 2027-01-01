// The photo and video viewer: the whole screen, dark in light mode too. It knows a list of shots (shots.ts) and nothing of the page that made it.
import { addToAlbum } from "./albums";
import { pickFolder } from "./browse";
import { ageAt, coords, dateBox, editable, placeBox, placeName, setStars, spotOf, starRow, starsOf, takenOf, type Editing, type Field, type Target } from "./details";
import { $, $maybe, api, dirOf, errText, esc, fmtBytes, fmtTime, guard, icon, isPhone, localDay, ls, toast, undoToast, within } from "./dom";
import { atWork } from "./items";
import { fileMenu, menuHTML, menuRow } from "./filemenu";
import { keep } from "./offline";
import { markable, setMarks, type MarkField, type MarkPage } from "./marks";
import { inPlace, type InPlace, type PlayState } from "./player";
import { pref } from "./prefs";
import { showMarked } from "./preview";
import { can, canAll, mayOpen, render } from "./router";
import { shareDialog } from "./security";
import { partsHTML, takenAt, thumbOf, veiled, type Shot } from "./shots";
import { S } from "./state";
import type { FaceInPhoto, FsResult, Item, MarkedFace, People, Photo, TrashList } from "./types";

export interface Viewing {
  /** What can be gone through, in order; asked anew at each step, as more may have come */
  shots: () => Shot[];
  /** The key of the one to begin with */
  at: string;
  /** Brings the ones after the last there is. Whether any came */
  more?: () => Promise<boolean>;
  /** It was closed at this one: scroll there and give it the focus */
  closed?: (key: string) => void;
  /** This one was moved to the Trash */
  gone?: (key: string) => void;
  /** This one was put back from there. Whether the page sees to it itself: else it's drawn anew */
  back?: (key: string) => boolean;
  /** When or where these were taken, or their stars, changed. `at`: the one on the screen and the month it's in now; the page
   *  has that one in `shots` again when this is done, where it can */
  edited?: (ids: number[], field: Field, at?: { key: string; month: string }) => unknown;
  /** The page's part in favorites and the archive. `leaves`: marked like this it isn't among the page's photos any more */
  marks?: MarkPage & { leaves?: (s: Shot) => boolean };
}

const SHOWABLE = /\.(jpe?g|png|gif|webp|avif|bmp)$/i;      // what a browser shows from the file itself; HEIC and RAW keep the large preview
const WAIT = 20000, SLIDE = 2600, MOST = 6;

/** Back at the page: the tile of the one it was closed at, on the screen and with the focus */
export function backTo(selector: string) {
  const el = $maybe(selector); if (!el) return;
  const r = el.getBoundingClientRect();
  if (r.top < 90 || r.bottom > innerHeight) el.scrollIntoView({ block: "center" });
  el.focus({ preventScroll: true });
}

let open: { shut: (user: boolean) => Promise<void>; slide: () => void; reread: (ids: number[], field: Field) => Promise<void> } | null = null;

export function openViewer(v: Viewing): void {
  if (open) return;
  open = make(v, new Set([v.at]));
}
/** Nobody asked for the one it begins with, so a sensitive one stays covered there too */
export function slideshow(v: Viewing): void {
  if (open) return;
  open = make(v, new Set());
  open.slide();
}

const button = (act: string, ic: string, label: string, cls = "") => `<button class="vwbtn${cls ? ` ${cls}` : ""}" data-v="${act}" aria-label="${label}" title="${label}">${icon(ic)}</button>`;

function make(v: Viewing, asked: Set<string>) {
  const from = document.activeElement;
  const box = document.createElement("div");
  box.className = "vw"; box.tabIndex = -1;
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-label", "Photo viewer");
  box.innerHTML = `<div class="vwtop">${button("close", "back", "Back")}<div class="vwwhen"><b></b><span></span></div><div class="vwset vwwide"></div></div>
    <div class="vwstage"><div class="vwpane"></div>${button("prev", "chevl", "Previous", "vwgo vwprev")}${button("next", "chevr", "Next", "vwgo vwnext")}
      <button class="vwbig" data-v="play" aria-label="Play" hidden>${icon("play")}</button><button class="vwlive" data-v="live" hidden>${icon("live")} Live</button>
      <button class="vwveil" data-v="unveil" hidden>Sensitive · tap to show</button><span class="vwzoom" aria-live="polite" hidden></span><div class="vwnote" role="status" hidden></div></div>
    <div class="vwstrip" aria-label="Photos nearby"></div><div class="vwset vwrow"></div><aside class="vwinfo" aria-label="Details" hidden></aside>`;
  const stage = $(".vwstage", box), pane = $(".vwpane", box), strip = $(".vwstrip", box), info = $(".vwinfo", box), note = $(".vwnote", box);
  const big = $<HTMLButtonElement>(".vwbig", box), liveBtn = $<HTMLButtonElement>(".vwlive", box), veilBtn = $(".vwveil", box), zoomTag = $(".vwzoom", box);

  const removed = new Set<string>(), patches = new Map<string, Partial<Shot>>(), details = new Map<string, Promise<Details>>();
  let key = v.at, last = 0, step = 0, dead = false, redraw = false, moreAt = -1, asking: Promise<boolean> | null = null;
  let z = 1, ox = 0, oy = 0, video: InPlace | null = null, videoState: PlayState = "idle";
  let showInfo = ls("vinfo") ? ls("vinfo") === "1" : innerWidth > 1200;
  let playing = false, slideT = 0, loadT = 0, zoomT = 0;

  /** The list as it is now, less what was moved to the Trash from here */
  // One that was put back after the page had let go of it stands where it stood, until the page is drawn anew
  const restored: { shot: Shot; after: string | undefined }[] = [];
  const list = (): Shot[] => {
    const all = v.shots().filter(s => !removed.has(s.key));
    for (const r of restored) if (!removed.has(r.shot.key) && !all.some(s => s.key === r.shot.key)) all.splice(all.findIndex(s => s.key === r.after) + 1, 0, r.shot);
    return all.map(s => patches.has(s.key) ? { ...s, ...patches.get(s.key) } : s);
  };
  const where = (l: Shot[]) => { const i = l.findIndex(s => s.key === key); return i >= 0 ? i : Math.min(last, l.length - 1); };
  const current = (): Shot | undefined => { const l = list(); return l[where(l)]; };
  const hidden = (s: Shot) => veiled(s) && !asked.has(s.key);
  const fileOf = (s: Shot) => s.file ?? (s.home === "nas" ? `/api/file/${s.edit ?? s.id}` : null);
  const patch = (k: string, p: Partial<Shot>) => patches.set(k, { ...patches.get(k), ...p });

  // ------------------------------------------------------------ what's on the screen
  function show() {
    const l = list(), i = where(l), s = l[i];
    if (!s) return void shut(true);
    key = s.key; last = i;
    const me = ++step;
    endMark();
    stopMedia(); z = 1; ox = oy = 0;
    bars(s, i, l.length);
    stageFor(s, me);
    drawStrip(l, i);
    drawInfo();
    for (const n of [l[i + 1], l[i - 1]]) if (n && !n.video && !n.open) new Image().src = thumbOf(n, true);
    near(l, i);
    // One opened from the map arrives with its id alone
    if (s.home === "immich" && s.photo && s.photo.type === undefined) void more(s).then(d => {
      if (!d.photo) return;
      patch(s.key, { taken: d.photo.taken ?? null, place: d.photo.place ?? null, name: d.photo.name ?? "", video: d.photo.type === "VIDEO", sensitive: !!d.photo.sensitive,
        live: d.photo.live ? `/api/immich/video/${encodeURIComponent(d.photo.live)}` : null, photo: { ...s.photo, ...d.photo } as Photo });
      if (!dead && key === s.key) show();
    });
  }

  /** Near the end of what there is, the ones after it are asked for */
  function near(l: Shot[], i: number) {
    if (!v.more || asking || i < l.length - 5 || moreAt === v.shots().length) return;
    moreAt = v.shots().length;
    asking = v.more().catch(() => false).then(came => {
      asking = null;
      if (came && !dead) { const now = list(), at = where(now); if (now[at]) { arrows(at, now.length); drawStrip(now, at); } }
      return came;
    });
  }

  function arrows(i: number, n: number) {
    $<HTMLButtonElement>(".vwprev", box).disabled = i <= 0; $<HTMLButtonElement>(".vwnext", box).disabled = i >= n - 1;
  }

  function when(s: Shot): [string, string] {
    const d = takenAt(s);
    return !d ? ["", ""] : [d.toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" }), fmtTime(d)];
  }

  const nasPath = (s: Shot) => s.home === "nas" ? s.path : null;
  function actionsFor(s: Shot, row: boolean) {
    const path = nasPath(s), heart = markable(s) ? button("fav", "heart", s.favorite ? "Not a favorite" : "Favorite", s.favorite ? "faved" : "") : "";
    return heart + (path && can("share", path) ? button("share", "link", "Share a link…") : "") + button("info", "info", "Details", showInfo ? "on" : "")
      + (row && path && can("delete", path) ? button("trash", "trash", "Move to Trash") : "") + button("more", "more", "More");
  }

  function bars(s: Shot, i: number, n: number) {
    const [date, time] = when(s);
    $(".vwwhen b", box).textContent = date;
    $(".vwwhen span", box).textContent = [time, s.place].filter(Boolean).join(" · ");
    // The button that was pressed is drawn anew: the focus stays on its successor
    const had = document.activeElement instanceof HTMLElement && document.activeElement.closest(".vwset") ? document.activeElement : null;
    $(".vwwide", box).innerHTML = actionsFor(s, false);
    $(".vwrow", box).innerHTML = actionsFor(s, true);
    if (had) $maybe(`${had.closest(".vwrow") ? ".vwrow" : ".vwwide"} [data-v="${had.dataset.v}"]`, box)?.focus();
    arrows(i, n);
  }

  function stopMedia() {
    video?.stop(); video = null; videoState = "idle";
    clearTimeout(loadT); clearTimeout(slideT);
    liveStop();
    note.hidden = big.hidden = liveBtn.hidden = veilBtn.hidden = zoomTag.hidden = true;
  }

  function say(html: string, again?: () => void) {
    note.hidden = !html; note.innerHTML = html + (again ? ` <button class="vwtry">Try again</button>` : "");
    if (again) $("button.vwtry", note).onclick = () => { say(""); again(); };
  }

  function stageFor(s: Shot, me: number) {
    const veil = hidden(s), thumb = thumbOf(s);
    pane.className = `vwpane${veil ? " veil" : ""}`; pane.style.transform = "";
    pane.innerHTML = `<img class="vwpic" alt="" draggable="false">`;
    stage.classList.toggle("zoomable", !s.video && !veil);
    veilBtn.hidden = !veil;
    const img = $<HTMLImageElement>(".vwpic", pane), large = thumbOf(s, true), late = () => dead || me !== step;
    img.onerror = () => img.classList.add("none");
    img.onload = () => { img.classList.remove("none"); layout(); };
    img.src = thumb;
    // The large preview takes the small one's place when it has come
    const load = () => {
      const pre = new Image();
      const done = (ok: boolean) => {
        if (late()) return;
        clearTimeout(loadT);
        if (ok) { img.src = large; img.dataset.large = String(pre.naturalWidth); say(""); zoomed(); }
        else if (!s.video) say(!navigator.onLine ? "You're offline." : s.open ? "There's no preview of this file." : s.home === "immich" ? "Immich hasn't made a preview for this yet." : "The picture couldn't be loaded.", load);
        if (s.open) note.insertAdjacentHTML("beforeend", ` <a href="${esc(s.open)}" target="_blank" rel="noopener">Open ${esc(s.name)}</a>`);
        if (playing && !s.video) wait();
      };
      pre.onload = () => done(true); pre.onerror = () => done(false);
      clearTimeout(loadT);
      loadT = window.setTimeout(() => { if (late()) return; pre.onload = pre.onerror = null; pre.src = ""; done(false); }, WAIT);
      pre.src = large;
    };
    load();
    if (veil) return;
    if (s.video) videoFor(s, large, me);
    else if (s.live && pref("photos.live")) liveBtn.hidden = false;
  }

  function videoFor(s: Shot, poster: string, me: number) {
    const src = s.home === "immich" ? `/api/immich/video/${encodeURIComponent(s.id)}` : `${fileOf(s)}?preview=1`;     // preview: not noted as a file somebody opened
    const el = Object.assign(document.createElement("video"), { className: "vwvid", controls: true, playsInline: true, poster });
    el.setAttribute("playsinline", "");
    pane.appendChild(el);
    big.hidden = false;
    el.onended = () => { if (playing) go(1); };
    video = inPlace(el, {
      // a shared album's pictures are lent: the NAS converts nothing of theirs for this account
      id: s.home === "nas" && !s.file ? Number(s.edit ?? s.id) : null, src, ext: s.home === "nas" ? s.name.slice(s.name.lastIndexOf(".")) : undefined,
      say: (state, why) => {
        if (dead || me !== step) return;
        videoState = state;
        pane.classList.toggle("running", state === "playing");
        if (state === "playing") big.hidden = true;
        if (state === "wait") big.hidden = true;
        if (state === "failed") { big.hidden = true; say(esc(why), () => video?.play()); if (playing) wait(); }
        else say(state === "wait" ? `${icon("spin")} Getting this video ready…` : "");
      },
    });
    if (playing) video.play();
  }

  // ------------------------------------------------------------ Live Photos
  let holdT = 0, held = false;
  function liveStop() { clearTimeout(holdT); held = false; const el = $maybe<HTMLVideoElement>(".vwmotion", pane); if (el) { el.pause(); el.removeAttribute("src"); el.load(); el.remove(); } }
  function livePlayOnce() {
    const s = current(); if (!s?.live || !pref("photos.live") || hidden(s) || $maybe(".vwmotion", pane)) return;
    const el = Object.assign(document.createElement("video"), { className: "vwmotion", playsInline: true, src: s.home === "nas" ? `${s.live}?preview=1` : s.live });
    el.setAttribute("playsinline", "");
    el.onended = liveStop; el.onerror = () => { liveStop(); toast("The Live Photo's motion couldn't be played"); };
    pane.appendChild(el);
    el.play().catch(() => { el.muted = true; el.play().catch(liveStop); });
  }

  // ------------------------------------------------------------ size, zoom and where it is
  function layout() {
    const s = current(), img = $maybe<HTMLImageElement>(".vwpic", pane); if (!s || !img) return;
    const W = stage.clientWidth, H = stage.clientHeight, r = s.ratio ?? (img.naturalWidth && img.naturalHeight ? img.naturalWidth / img.naturalHeight : W / H);
    const w = Math.min(W, H * r);
    pane.style.width = `${w}px`; pane.style.height = `${w / r}px`;
    place();
  }
  function place() {
    const mx = Math.max(0, (pane.offsetWidth * z - stage.clientWidth) / 2), my = Math.max(0, (pane.offsetHeight * z - stage.clientHeight) / 2);
    ox = Math.max(-mx, Math.min(mx, ox)); oy = Math.max(-my, Math.min(my, oy));
    pane.style.transform = z === 1 ? "" : `translate(${ox}px,${oy}px) scale(${z})`;
    stage.classList.toggle("zoomed", z > 1);
  }
  /** Zoom to `to`, keeping what's under the point where it is (from the middle of the stage) */
  function zoom(to: number, x = 0, y = 0) {
    if (!stage.classList.contains("zoomable")) return;
    const next = Math.max(1, Math.min(MOST, to)); if (next === z) return;
    ox = x - (x - ox) * next / z; oy = y - (y - oy) * next / z; z = next;
    place();
    zoomTag.textContent = `${Math.round(z * 100)}%`; zoomTag.hidden = false;
    clearTimeout(zoomT); zoomT = window.setTimeout(() => { zoomTag.hidden = true; }, 1200);
    zoomed();
  }
  /** Looked at closer than the preview's own pixels: the file itself, where the browser can show it */
  function zoomed() {
    const s = current(), img = $maybe<HTMLImageElement>(".vwpic", pane), file = s && fileOf(s);
    if (!s || !img || !file || z === 1 || s.video || img.dataset.full || !SHOWABLE.test(s.name) || !img.dataset.large) return;
    if (pane.offsetWidth * z * devicePixelRatio <= Number(img.dataset.large) * 1.05) return;
    img.dataset.full = "1";
    const me = step, full = new Image();
    full.onload = () => { if (!dead && me === step) img.src = full.src; };
    full.src = `${file}?preview=1`;
  }
  const point = (e: { clientX: number; clientY: number }): [number, number] => { const b = stage.getBoundingClientRect(); return [e.clientX - b.left - b.width / 2, e.clientY - b.top - b.height / 2]; };

  // ------------------------------------------------------------ moving on
  function go(by: number) {
    const l = list(), i = where(l);
    let j = i + by;
    if (playing) while (l[j] && hidden(l[j] as Shot)) j += by;
    const next = l[j];
    if (next) { key = next.key; show(); return; }
    // past the last there is: those that are on their way, or are asked for now
    if (by > 0 && (asking || v.more)) { moreAt = -1; near(l, i); void asking?.then(came => { if (!dead && came && where(list()) === i) go(by); else if (playing && !came) stopSlides(); }); }
    else if (playing) stopSlides();
  }

  // ------------------------------------------------------------ the strip of neighbours
  const thumbs = new Map<string, HTMLButtonElement>();
  function drawStrip(l: Shot[], i: number) {
    const near = l.slice(Math.max(0, i - 20), i + 21), keep = new Set(near.map(s => s.key));
    for (const [k, b] of thumbs) if (!keep.has(k)) { b.remove(); thumbs.delete(k); }
    let before = strip.firstElementChild;
    for (const s of near) {
      let b = thumbs.get(s.key);
      if (!b) {
        b = document.createElement("button"); b.dataset.k = s.key;
        b.innerHTML = `<img src="${esc(thumbOf(s))}" alt="" loading="lazy" decoding="async" onerror="this.remove()">`;
        thumbs.set(s.key, b);
      }
      b.classList.toggle("on", s.key === key); b.classList.toggle("veil", hidden(s));
      b.setAttribute("aria-label", hidden(s) ? "Sensitive photo" : s.name || (s.video ? "Video" : "Photo"));
      if (s.key === key) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
      if (b === before) before = b.nextElementSibling; else strip.insertBefore(b, before);
    }
    centre();
  }
  function centre() {
    const on = thumbs.get(key); if (on) strip.scrollLeft = on.offsetLeft + on.offsetWidth / 2 - strip.clientWidth / 2;
  }

  // ------------------------------------------------------------ details
  interface Details { item?: Item; faces?: FaceInPhoto[]; photo?: Photo; place?: string | null; error?: string }
  function more(s: Shot): Promise<Details> {
    let d = details.get(s.key);
    if (!d) {
      d = (async (): Promise<Details> => {
        if (s.home === "immich") return { photo: await api<Photo>(`/api/immich/asset/${encodeURIComponent(s.id)}`) };
        if (s.path === null) return {};
        const [item, faces] = await Promise.all([api<Item>(`/api/items/${s.id}`), s.video ? [] : api<FaceInPhoto[]>(`/api/items/${s.id}/faces`).catch((): FaceInPhoto[] => [])]);
        const spot = item.photo_details ? spotOf(item) : null;
        return { item, faces, place: item.place ?? (spot ? await placeName(spot) : null) };
      })().catch((e: unknown) => { details.delete(s.key); return { error: errText(e) }; });
      details.set(s.key, d);
    }
    return d;
  }

  const fact = (ic: string, main: string, sub = "") => main || sub ? `<div class="vwfact">${icon(ic)}<span>${main}${sub ? `<small>${sub}</small>` : ""}</span></div>` : "";
  function camera(m: Record<string, unknown>): [string, string] {
    const g = (...ks: string[]) => { for (const k of ks) if (m[k]) return String(m[k]); return ""; };
    const make = g("Make", "tiff:Make", "exif:Make"), model = g("Model", "tiff:Model", "exif:Model"), exp = g("ExposureTime", "exif:ExposureTime"), iso = g("ISO", "exif:IsoSpeedRatings");
    const name = model && make && !model.toLowerCase().startsWith((make.toLowerCase().split(" ")[0]) ?? "") ? `${make} ${model}` : model || make;
    const settings = [g("Lens"), g("FocalLength"), g("FNumber"), exp && (exp.includes("/") || Number(exp) >= 1 ? `${exp} s` : `1/${Math.round(1 / Number(exp))} s`), iso && `ISO ${iso}`,
      g("Resolution"), g("Frame rate"), g("Video codec")].filter(Boolean).join(" · ");
    return [name, settings];
  }

  function detailsHTML(s: Shot, d: Details): string {
    const it = d.item, ph = d.photo ?? s.photo ?? undefined, m = it?.meta ?? {};
    // What's set by hand is the NAS's photos' only: Immich's have none of it, and neither has a picture an album lends
    const own = it?.photo_details && S.cfg.photo_details ? it.photo_details : null, edit = !!own && editable(it?.path);
    const taken = own && it ? takenOf(it) : null, at0 = taken ? { ...s, taken } : s;
    const [date, time] = when(at0), born = takenAt(at0);
    const about = it?.summary || ph?.caption || "";
    const named = [...new Map((d.faces ?? []).filter(f => f.name && f.person_id).map(f => [f.person_id, f])).values()];
    const faces = named.map(f => { const age = ageAt(f.birthday, born), inner = `<img src="/api/faces/${f.id}/thumb" alt="">${esc(f.name)}${age === null ? "" : `, ${age}`}`; return mayOpen("people") ? `<a href="#/people/${f.person_id}">${inner}</a>` : `<span>${inner}</span>`; }).join("")
      || (ph?.people ?? []).map(n => `<span>${esc(n)}</span>`).join("");
    const lat = Number(m["geo:lat"]), lon = Number(m["geo:long"]), at = m["geo:lat"] !== undefined && !isNaN(lat) && !isNaN(lon) ? `${lat.toFixed(4)}, ${lon.toFixed(4)}` : "";
    const [cam, settings] = ph ? [ph.camera ?? "", [ph.lens, ph.settings].filter(Boolean).join(" · ")] : camera(m);
    const w = m["tiff:ImageWidth"], h = m["tiff:ImageLength"];
    const size = [ph?.dims ?? (w && h ? `${w} × ${h}` : ""), it?.size != null ? fmtBytes(it.size) : ph?.bytes ? fmtBytes(ph.bytes) : ""].filter(Boolean).join(" · ");
    const path = it?.path ?? "", folder = path ? dirOf(path) : "";
    const toMap = mayOpen("map") ? `<a href="#/map">Show on the map</a>` : "";
    const add = own && !s.video && !hidden(s) && canAll("organize") ? `<button type="button" class="vwadd" data-v="who" aria-label="Add a person" title="Add a person">${icon("plus")}${faces ? "" : "Add a person"}</button>` : "";
    /* A row with a pencil: all of it is the button, and a link in it stays a link */
    const row = (ic: string, label: string, act: string, main: string, sub: string) => edit
      ? `<div class="vwfact vwed">${icon(ic)}<span>${main}<small>${sub}</small></span><button type="button" data-v="${act}" aria-label="${label}" title="${label}">${icon("pencil")}</button></div>` : fact(ic, main, sub);
    const hand = (f: Field) => !!own?.set.includes(f), spot = own && it ? spotOf(it) : null, where = own ? spot ? d.place || coords(spot) : "" : s.place || it?.place || at;
    const dateRow = own ? row("cal", "Change the date and time", "date", esc(date), [esc(time), hand("taken") ? "changed by hand" : ""].filter(Boolean).join(" · ")) : fact("cal", esc(date), esc(time));
    const placeRow = own ? row("map", "Change the place", "place", where ? esc(where) : edit ? "Add a place" : "Place",
      hand("place") ? "Changed by hand" : where ? toMap : "Not known") : fact("map", esc(where), where ? toMap : "");
    return `${about ? `<p class="vwabout">${esc(about)}</p>` : ""}${own && it ? starRow(starsOf(it), !edit) : ""}${faces || add ? `<div class="vwwho" aria-label="People">${faces}${add}</div>` : ""}
      ${dateRow}${placeRow}${fact("camera", esc(cam || settings), cam ? esc(settings) : "")}
      ${fact("photo", esc(it?.name ?? s.name), [esc(size), it ? partsHTML(it) : ""].filter(Boolean).join("<br>"))}
      ${path ? fact("folder", esc(folder || "Top folder"), mayOpen("browse") ? `<a href="#/browse/${folder.split("/").map(encodeURIComponent).join("/")}">Show in Browse</a>` : "") : ""}
      ${s.album || nasPath(s) ? fact("album", s.album ? `<a href="#/albums/${s.album.id}">${esc(s.album.name)}</a>` : "Albums", nasPath(s) ? `<button class="vwlink" data-v="album">Add to album</button>` : "") : ""}
      ${d.error ? `<p class="vwerr">${esc(d.error)} <button class="vwlink" data-v="retry">Try again</button></p>` : ""}`;
  }

  function drawInfo() {
    const s = current(), on = showInfo && !playing && !!s;
    info.hidden = !on; box.classList.toggle("withinfo", on);
    if (!on || !s) return;
    const me = step, head = `<div class="vwhead"><h3>Details</h3>${button("info", "x", "Close details")}</div>`;
    info.innerHTML = head + detailsHTML(s, {});
    void more(s).then(d => { if (!dead && me === step && showInfo) info.innerHTML = head + detailsHTML(s, d); });
  }

  // ------------------------------------------------------------ what can be done
  let menu: HTMLElement | null = null;
  const closeMenu = () => { if (!menu) return false; menu.remove(); menu = null; $maybe(`${isPhone() ? ".vwrow" : ".vwwide"} [data-v="more"]`, box)?.focus(); return true; };
  function openMenu() {
    if (closeMenu()) return;
    const s = current(); if (!s) return;
    const path = nasPath(s), file = fileOf(s), how = pref("photos.sensitive");
    const immich = s.home === "immich" ? s.photo?.url || (S.cfg.immich_url ? `${S.cfg.immich_url}/photos/${s.id}` : "") : "";
    // What a file has anywhere, and what only a picture on the screen has
    const groups = fileMenu({ path, kind: s.open ? null : s.video ? "video" : "image" }, {
      slides: true, download: s.home === "nas" && !!file, cover: !!s.album?.mine && !s.open, immich: !!immich,
      fav: markable(s) ? !!s.favorite : undefined, archived: markable(s) ? !!s.archived : undefined,
      sensitive: !s.open && !(s.sensitive && how === "hide") ? s.sensitive : undefined,
    });
    menu = document.createElement("div"); menu.className = "vwmenu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "More");
    menu.innerHTML = menuHTML(groups, e => e[0] === "immich" ? `<a role="menuitem" href="${esc(immich)}" target="_blank" rel="noopener">${icon(e[1])}<span>${e[2]}</span></a>` : menuRow(e, `data-v="${e[0]}"`));
    box.appendChild(menu);
    $("[role=menuitem]", menu).focus();
  }

  function download(s: Shot) {
    const a = Object.assign(document.createElement("a"), { href: `${fileOf(s)}?download=true`, download: "" });
    document.body.appendChild(a); a.click(); a.remove();
  }

  const moveTo = (s: Shot) => guard(async () => {
    const to = await pickFolder(`Move ${s.name} to…`, dirOf(s.path ?? ""), true); if (to === null) return;
    const r = await atWork(`Moving ${s.name}…`, () => api<FsResult>("/api/fs/move", { method: "POST", body: { item_ids: [Number(s.id)], to, places: true } }));
    if (r.errors.length) return toast(r.errors[0] ?? "", 6000);
    toast(r.moved ? `Moved. ${mayOpen("history") ? "Undo it from History." : "Whoever runs Nasby can undo it in History."}` : "It's in that folder already, or isn't there any more");
    // Where its name was taken it has another one now, and Trash's Undo goes by the path
    if (r.moved) { const path = r.places?.[String(s.id)] ?? (to ? `${to}/${s.name}` : s.name); patch(s.key, { path, name: path.split("/").pop() ?? s.name }); refresh(s.key); }
  });

  const rename = (s: Shot) => guard(async () => {
    const n = prompt("Rename to", s.name); if (!n || n === s.name || n.trim() === s.name) return;
    await api("/api/fs/rename", { method: "POST", body: { item_id: Number(s.id), name: n.trim() } });
    toast(`Renamed. ${mayOpen("history") ? "Undo it from History." : "Whoever runs Nasby can undo it in History."}`);
    patch(s.key, { name: n.trim(), path: dirOf(s.path ?? "") ? `${dirOf(s.path ?? "")}/${n.trim()}` : n.trim() }); refresh(s.key);
  });
  const refresh = (k: string) => { details.delete(k); if (!dead && key === k) { drawInfo(); const l = list(); bars(l[where(l)] as Shot, where(l), l.length); } };

  const mark = (s: Shot) => guard(async () => {
    const on = !s.sensitive, how = pref("photos.sensitive");
    await api(`/api/items/${s.id}/sensitive`, { method: "POST", body: { on } });
    patch(s.key, { sensitive: on }); showMarked(Number(s.id), on);
    toast(on ? `Marked as sensitive: ${how === "show" ? "it's still shown, by your Photos options" : how === "blur" ? "it's blurred now" : "it's hidden now"}` : "Marked as not sensitive");
    if (on && how === "hide") leave(s.key); else if (!dead && key === s.key) show();
  });

  /** It isn't in the list any more: on to the one after it, or before it */
  function leave(k: string) {
    removed.add(k); v.gone?.(k);
    if (!dead && key === k) onward();
  }
  function onward() {
    const l = list(); if (!l.length) return void shut(true);
    key = (l[Math.min(last, l.length - 1)] as Shot).key; show();
  }

  function setMark(s: Shot, field: MarkField) {
    if (!markable(s)) return;
    const value = !s[field], l = list(), before = l[l.findIndex(x => x.key === s.key) - 1]?.key;
    const page: MarkPage = {
      show: (ids, f, on) => {
        patch(s.key, { [f]: on }); v.marks?.show(ids, f, on);
        if (v.marks?.leaves?.({ ...s, ...patches.get(s.key) })) { removed.add(s.key); if (!dead && key === s.key) onward(); }
        else if (removed.delete(s.key)) {
          // Back again: the page may not have asked for it anew yet
          if (dead) return;
          if (!v.shots().some(x => x.key === s.key)) restored.push({ shot: s, after: before });
          key = s.key; show();
        } else if (!dead && key === s.key) { const now = list(), at = where(now); bars(now[at] as Shot, at, now.length); }
      },
      settled: ids => v.marks?.settled?.(ids),
    };
    // The heart shows for itself what happened
    void setMarks([Number(s.id)], field, value, page, field === "archived" ? () => value ? "Archived" : "Back in Photos" : undefined);
  }

  const trash = (s: Shot) => guard(async () => {
    const path = s.path ?? "", l = list(), before = l[l.findIndex(x => x.key === s.key) - 1]?.key;
    const r = await api<FsResult>("/api/fs/trash", { method: "POST", body: { item_ids: [Number(s.id)] } });
    if (r.errors.length) return toast(r.errors[0] ?? "", 6000);
    leave(s.key);
    if (!r.trashed) return toast("It isn't there any more");
    offerUndo(path, !!s.live, () => {
      removed.delete(s.key);
      // The page's list may have let go of it: then it's drawn anew once the viewer is closed
      const seenTo = v.back?.(s.key) ?? false;
      if (dead) { if (!seenTo) render(); return; }
      if (!seenTo) redraw = true;
      restored.push({ shot: s, after: before }); key = s.key; show();
    });
  });

  /** "Moved to Trash" with a way back, which outlasts the viewer */
  function offerUndo(path: string, live: boolean, back: () => void) {
    $maybe(".vwsay")?.remove();
    const t = document.createElement("div"); t.className = "vwsay"; t.setAttribute("role", "status");
    t.innerHTML = `<span>Moved to Trash</span><button>Undo</button>`;
    document.body.appendChild(t);
    const gone = setTimeout(() => t.remove(), 8000);
    $<HTMLButtonElement>("button", t).onclick = () => guard(async () => {
      clearTimeout(gone); t.remove();
      const all = (await api<TrashList>("/api/trash")).items, stem = path.replace(/\.[^./]*$/, "").toLowerCase();
      // Newest first: the file, and a Live Photo's video that went with it
      const found = [all.find(e => e.from === path), live ? all.find(e => /\.(mov|mp4)$/i.test(e.from) && e.from !== path && e.from.replace(/\.[^./]*$/, "").toLowerCase() === stem) : undefined]
        .flatMap(e => e ? [e.path] : []);
      if (!found.length) return toast("It's in the Trash: put it back from there", 5000);
      const r = await api<{ errors: string[] }>("/api/trash/restore", { method: "POST", body: { paths: found } });
      toast(r.errors[0] ?? "Put back", r.errors[0] ? 6000 : undefined);
      back();
    });
  }

  const cover = (s: Shot) => guard(async () => { await api(`/api/albums/${s.album?.id}`, { method: "PUT", body: { cover: Number(s.id) } }); toast(`It's the cover of ${s.album?.name} now`); });

  // ------------------------------------------------------------ slideshow
  function wait() { clearTimeout(slideT); slideT = window.setTimeout(() => { if (playing) go(1); }, SLIDE); }
  function slide() {
    if (playing) return;
    closeMenu(); endMark();
    playing = true; box.classList.add("playing"); box.focus({ preventScroll: true });
    const s = current();
    if (s && hidden(s)) { go(1); if (hidden(current() as Shot)) { stopSlides(); toast("Sensitive photos aren't in the slideshow"); return; } }
    else show();
    toast("Slideshow. Tap to stop");
  }
  function stopSlides() {
    if (!playing) return;
    playing = false; box.classList.remove("playing"); clearTimeout(slideT);
    drawInfo();
  }

  // ------------------------------------------------------------ pressing, dragging, keys
  // ------------------------------------------------------------ date, place and stars
  const target = (s: Shot, d: Details): Target => ({ id: Number(s.id), video: s.video, taken: takenAt(d.item ? { ...s, taken: takenOf(d.item) } : s), place: d.place ?? s.place });
  const editing: Editing = { dark: true, changed: (ids, field) => open ? open.reread(ids, field) : v.edited?.(ids, field) };
  /** What was changed is asked for anew, the page is brought up to date, and the viewer stays on the photo it shows */
  async function reread(ids: number[], field: Field) {
    const mine = new Set(ids.map(id => `n${id}`));
    for (const k of mine) { details.delete(k); const p = patches.get(k); if (p) { delete p.taken; delete p.place; } }
    if (dead) { await v.edited?.(ids, field); return; }
    const s = current(), on = s && mine.has(s.key) ? s : undefined;
    let at: { key: string; month: string } | undefined;
    if (on) {
      const d = await more(on);
      if (d.item) {
        const taken = takenOf(d.item), date = takenAt({ ...on, taken });
        patch(on.key, { taken, place: d.place ?? null });
        at = { key: on.key, month: date ? localDay(date).slice(0, 7) : "undated" };
      }
    }
    const was = list(), before = on ? was[was.findIndex(x => x.key === on.key) - 1]?.key : undefined;
    await v.edited?.(ids, field, at);
    // Moved to where the page hasn't got to, or not one of what's filtered for any more: it stays here all the same
    if (on && !v.shots().some(x => x.key === on.key) && !restored.some(r => r.shot.key === on.key)) restored.push({ shot: on, after: before });
    if (dead) return;
    const focus = (document.activeElement as HTMLElement | null)?.dataset.v ?? lastEdit;
    const l = list(), i = where(l), now = l[i];
    if (!now) return;
    bars(now, i, l.length); drawStrip(l, i); drawInfo();
    if (now.key === on?.key && focus && (!document.activeElement || document.activeElement === document.body || info.contains(document.activeElement)))
      void more(now).then(() => $maybe(`[data-v="${focus}"]`, info)?.focus({ preventScroll: true }));
  }
  let lastEdit = "";
  const withDetails = (s: Shot, run: (t: Target, d: Details) => unknown) => void more(s).then(d => { if (!dead && key === s.key && editable(d.item?.path)) run(target(s, d), d); });

  // ------------------------------------------------------------ somebody the NAS didn't find
  interface Marking { s: Shot; frame: HTMLElement; panel: HTMLElement; x: number; y: number; w: number; h: number; sending: boolean }
  let marking: Marking | null = null;
  function endMark() {
    if (!marking) return;
    marking.frame.remove(); marking.panel.remove(); marking = null;
    box.classList.remove("marking");
  }
  function frameAt(m: Marking, x: number, y: number, w = m.w) {
    // It stays square on the screen, and inside the picture
    const ratio = pane.offsetWidth / (pane.offsetHeight || 1);
    m.w = Math.max(.03, Math.min(w, 1, 1 / ratio)); m.h = m.w * ratio;
    m.x = Math.max(0, Math.min(1 - m.w, x)); m.y = Math.max(0, Math.min(1 - m.h, y));
    for (const [k, n] of [["left", m.x], ["top", m.y], ["width", m.w], ["height", m.h]] as const) m.frame.style.setProperty(k, `${n * 100}%`);
  }
  async function startMark(s: Shot) {
    if (marking) return;
    zoom(1);
    const frame = document.createElement("div"); frame.className = "vwframe"; frame.tabIndex = 0;
    frame.setAttribute("role", "group"); frame.setAttribute("aria-label", "Frame around the face: arrows move it, plus and minus size it");
    frame.innerHTML = "<i></i>";
    const panel = document.createElement("div"); panel.className = "vwmark";
    const m: Marking = marking = { s, frame, panel, x: 0, y: 0, w: 0, h: 0, sending: false };
    box.classList.add("marking");                 // on a phone the details lie over the picture: they wait
    pane.appendChild(frame); stage.appendChild(panel);
    layout();
    const side = Math.min(pane.offsetWidth, pane.offsetHeight) * .3 / (pane.offsetWidth || 1);
    frameAt(m, .5 - side / 2, .35 - side * pane.offsetWidth / (pane.offsetHeight || 1) / 2, side);
    let grab: { px: number; py: number; x: number; y: number; w: number; size: boolean } | null = null;
    frame.addEventListener("pointerdown", e => {
      e.stopPropagation(); e.preventDefault(); frame.setPointerCapture(e.pointerId); frame.focus({ preventScroll: true });
      grab = { px: e.clientX, py: e.clientY, x: m.x, y: m.y, w: m.w, size: (e.target as Element).tagName === "I" };
    });
    frame.addEventListener("pointermove", e => {
      if (!grab) return;
      e.stopPropagation();
      const dx = (e.clientX - grab.px) / pane.offsetWidth, dy = (e.clientY - grab.py) / pane.offsetHeight;
      if (grab.size) frameAt(m, m.x, m.y, grab.w + dx); else frameAt(m, grab.x + dx, grab.y + dy);
    });
    for (const x of ["pointerup", "pointercancel"] as const) frame.addEventListener(x, e => { e.stopPropagation(); grab = null; });
    const say = (inner: string) => { panel.innerHTML = `<p>Drag the frame onto the face, then pick who it is</p>${inner}`; };
    const cancel = `<button type="button" data-m="cancel">Cancel</button>`;
    say(`<div>${cancel}</div>`);
    panel.addEventListener("click", e => {
      const t = (e.target as Element).closest<HTMLElement>("button"); if (!t) return;
      e.stopPropagation();
      if (t.dataset.m === "cancel") { endMark(); $maybe('[data-v="who"]', info)?.focus(); }
      if (t.dataset.m === "new") {
        say(`<form><input name="name" aria-label="Their name" placeholder="Their name" maxlength="60" autocomplete="off"><button type="submit" class="primary">Add</button>${cancel}</form>`);
        $("input", panel).focus();
      }
      if (t.dataset.person) void put(m, { person: Number(t.dataset.person) });
    });
    panel.addEventListener("submit", e => { e.preventDefault(); const name = $<HTMLInputElement>("[name=name]", panel).value.trim(); if (name) void put(m, { name }); });
    frame.focus({ preventScroll: true });
    const known = await api<People>("/api/people?all=1").then(r => r.people.filter(p => p.name && !p.hidden), () => []);
    if (marking === m && !$maybe("form", panel)) say(`<div>${known.map(p => `<button type="button" data-person="${p.id}">${esc(p.name)}</button>`).join("")}<button type="button" data-m="new">${icon("plus")}Someone new…</button>${cancel}</div>`);
  }
  async function put(m: Marking, who: { person: number } | { name: string }) {
    if (m.sending) return;
    m.sending = true;
    try {
      const r = await within(api<MarkedFace>(`/api/items/${m.s.id}/faces`, { method: "POST", body: { x: +m.x.toFixed(4), y: +m.y.toFixed(4), w: +m.w.toFixed(4), h: +m.h.toFixed(4), ...who } }));
      // The same name on the same spot gives back the face that was there: an Undo would take that one away
      const was = await details.get(m.s.key), had = was?.faces?.some(f => f.id === r.face && f.person_id === r.person.id && !!f.name);
      if (marking === m) endMark();
      facesChanged(m.s.key);
      if (had) toast(`${r.person.name ?? "Someone"} is already marked there`);
      else undoToast(`${r.person.name ?? "Someone"} is in this photo`, async () => { await within(api(`/api/faces/${r.face}`, { method: "DELETE" })); facesChanged(m.s.key); });
    } catch (e) {
      m.sending = false;
      // Said where the names are: a message at the foot would lie over them
      const why = marking === m ? $maybe("p", m.panel) : null;
      if (why) { why.setAttribute("role", "alert"); why.textContent = errText(e); } else toast(errText(e), 6000);
    }
  }
  function facesChanged(k: string) { details.delete(k); if (!dead && key === k) drawInfo(); }

  const press: Record<string, (s: Shot, b: HTMLElement) => unknown> = {
    date: s => { lastEdit = "date"; withDetails(s, t => void dateBox([t], editing)); },
    place: s => { lastEdit = "place"; withDetails(s, t => void placeBox([t], editing)); },
    // The star that's set takes them all off
    star: (s, b) => { const n = Number(b.dataset.star); lastEdit = "star"; withDetails(s, (t, d) => void setStars([t], d.item && starsOf(d.item) === n ? 0 : n, editing).then(why => { if (why) toast(why, 6000); })); },
    who: s => void startMark(s),
    close: () => shut(true), prev: () => go(-1), next: () => go(1), more: openMenu, slides: slide, download, move: moveTo, rename, sensitive: mark, trash, cover,
    offline: s => guard(() => keep([{ id: Number(s.id), name: s.name, kind: s.video ? "video" : "image" }])),
    details: () => { if (!showInfo) press.info?.(current() as Shot, box); },
    folder: s => void shut(false).then(() => { location.hash = `#/browse/${dirOf(s.path ?? "").split("/").map(encodeURIComponent).join("/")}`; }),
    fav: s => setMark(s, "favorite"), archive: s => setMark(s, "archived"),
    share: s => shareDialog({ item_id: Number(s.edit ?? s.id), label: s.name }),
    album: s => guard(() => addToAlbum([Number(s.id)])),
    info: () => { endMark(); showInfo = !showInfo; ls("vinfo", showInfo ? "1" : "0"); const l = list(); bars(l[where(l)] as Shot, where(l), l.length); drawInfo(); $maybe(`${isPhone() ? ".vwrow" : ".vwwide"} [data-v="info"]`, box)?.focus(); },
    play: () => video?.play(), live: () => { if (!held) livePlayOnce(); held = false; },
    unveil: s => { asked.add(s.key); show(); box.focus({ preventScroll: true }); }, retry: () => drawInfo(),
  };
  box.addEventListener("click", e => {
    const t = e.target as Element, k = t.closest<HTMLElement>(".vwstrip [data-k]")?.dataset.k;
    if (swallow) { swallow = false; e.preventDefault(); return; }
    if (k) { key = k; show(); thumbs.get(k)?.focus({ preventScroll: true }); return; }
    // A link in the details leads away: the viewer closes first, so that Back doesn't open it again
    const a = t.closest<HTMLAnchorElement>('a[href^="#"]');
    if (a) { e.preventDefault(); void shut(false).then(() => { location.hash = a.getAttribute("href") ?? ""; }); return; }
    const b = t.closest<HTMLElement>("[data-v]"), s = current();
    if (menu && !menu.contains(t) && b?.dataset.v !== "more") closeMenu();
    if (!b || !s || (b as HTMLButtonElement).disabled) return;
    const fn = press[b.dataset.v ?? ""];
    if (menu?.contains(b)) closeMenu();
    void fn?.(s, b);
  });

  const pts = new Map<number, PointerEvent>();
  let start = { x: 0, y: 0, ox: 0, oy: 0 }, moved = 0, apart = 0, z0 = 1, pinched = false, tapped = { at: 0, x: 0, y: 0 }, swallow = false;
  const two = (): [PointerEvent, PointerEvent] => [...pts.values()] as [PointerEvent, PointerEvent];
  box.addEventListener("pointerdown", e => {
    if (playing) { stopSlides(); swallow = true; setTimeout(() => { swallow = false; }, 400); return; }
    const t = e.target as Element;
    if (t.closest(".vwlive")) { held = false; holdT = window.setTimeout(() => { held = true; livePlayOnce(); }, 280); return; }
    // A video that's playing has its own buttons
    if (marking || !stage.contains(t) || t.closest("button, a, .vwnote") || (t.closest("video.vwvid") && videoState === "playing")) return;
    pts.set(e.pointerId, e); stage.setPointerCapture?.(e.pointerId);
    if (pts.size === 1) { start = { x: e.clientX, y: e.clientY, ox, oy }; moved = 0; pinched = false; holdT = window.setTimeout(() => { if (moved < 8 && z === 1 && pts.size === 1) { held = true; livePlayOnce(); } }, 280); }
    if (pts.size === 2) { const [a, b] = two(); apart = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY); z0 = z; pinched = true; clearTimeout(holdT); }
  });
  box.addEventListener("pointermove", e => {
    if (!pts.has(e.pointerId)) return;
    pts.set(e.pointerId, e);
    if (pts.size === 2) { const [a, b] = two(); const [x, y] = point({ clientX: (a.clientX + b.clientX) / 2, clientY: (a.clientY + b.clientY) / 2 }); zoom(z0 * Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) / (apart || 1), x, y); return; }
    if (pinched) return;
    const dx = e.clientX - start.x, dy = e.clientY - start.y;
    moved = Math.max(moved, Math.hypot(dx, dy)); if (moved > 8) clearTimeout(holdT);
    pane.classList.add("dragging");
    if (z > 1) { ox = start.ox + dx; oy = start.oy + dy; place(); } else pane.style.transform = `translate(${dx}px,${Math.max(0, dy) * .6}px)`;
  });
  const up = (e: PointerEvent) => {
    clearTimeout(holdT);
    if (held) { if (!pts.size) setTimeout(() => { held = false; }, 0); liveStop(); }
    if (!pts.delete(e.pointerId) || pts.size) return;
    pane.classList.remove("dragging");
    const dx = e.clientX - start.x, dy = e.clientY - start.y;
    if (pinched) return;
    if (moved < 8) {
      const now = e.timeStamp;
      if (now - tapped.at < 300 && Math.hypot(e.clientX - tapped.x, e.clientY - tapped.y) < 30) { const [x, y] = point(e); zoom(z > 1 ? 1 : 2.5, x, y); tapped.at = 0; }
      else tapped = { at: now, x: e.clientX, y: e.clientY };
      return place();
    }
    if (z > 1) return;
    place();
    if (e.type === "pointercancel") return;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) go(dx < 0 ? 1 : -1); else if (dy > 110) void shut(true);
  };
  box.addEventListener("pointerup", up); box.addEventListener("pointercancel", up);
  box.addEventListener("contextmenu", e => { if ((e.target as Element).closest(".vwlive, .vwpane") && current()?.live) e.preventDefault(); });
  stage.addEventListener("wheel", e => {
    e.preventDefault(); if (marking) return; if (playing) return stopSlides();
    const [x, y] = point(e);
    zoom(z * Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .0025)), x, y);
  }, { passive: false });

  // Before the page's own shortcuts (events.ts) hear of them. A box over the viewer (Share, Add to album) has the keys to itself
  const keys = (e: KeyboardEvent) => {
    if ($maybe(".modal-bg")) return;
    if (e.key === "Tab") return;                     // goes round in here (boxes.ts)
    const eat = () => { e.preventDefault(); e.stopPropagation(); };
    if (playing) { eat(); stopSlides(); return; }
    const on = e.target as HTMLElement;
    if (e.key === "Escape") { eat(); if (marking) { endMark(); $maybe('[data-v="who"]', info)?.focus(); } else if (!closeMenu()) void shut(true); return; }
    // What's typed in a field pages nothing
    if (on.matches("input, textarea, select")) { e.stopPropagation(); return; }
    if (marking && on === marking.frame) {
      const m = marking, by: Record<string, [number, number, number]> = { ArrowLeft: [-.01, 0, 0], ArrowRight: [.01, 0, 0], ArrowUp: [0, -.01, 0], ArrowDown: [0, .01, 0], "+": [0, 0, .01], "=": [0, 0, .01], "-": [0, 0, -.01] };
      const d = by[e.key];
      if (d) { eat(); frameAt(m, m.x + d[0], m.y + d[1], m.w + d[2]); } else e.stopPropagation();
      return;
    }
    if (marking) { e.stopPropagation(); return; }
    if (menu && ["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
      eat(); const all = [...menu.querySelectorAll<HTMLElement>("[role=menuitem]")], i = all.indexOf(on);
      all[e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : (i + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length]?.focus(); return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) { if (e.key.toLowerCase() === "k") eat(); return; }
    if (on.tagName === "VIDEO" && /^(Arrow| )/.test(e.key)) { e.stopPropagation(); return; }       // the video's own keys
    const f: Record<string, () => unknown> = {
      ArrowLeft: () => go(-1), ArrowRight: () => go(1), "+": () => zoom(z * 1.5), "=": () => zoom(z * 1.5), "-": () => zoom(z / 1.5), "0": () => zoom(1),
      i: () => press.info?.(current() as Shot, box), f: () => press.fav?.(current() as Shot, box), a: () => press.archive?.(current() as Shot, box), "/": () => {}, ...(video && on.tagName !== "BUTTON" ? { " ": () => video?.play() } : {}),
    };
    if (f[e.key]) { eat(); f[e.key]?.(); } else e.stopPropagation();
  };

  // ------------------------------------------------------------ opening and closing
  let popped: (() => void) | null = null, byHand = true;
  const onPop = () => { teardown(byHand); popped?.(); };
  const onHash = () => teardown(false);
  const sizes = new ResizeObserver(() => { layout(); centre(); });
  function teardown(user: boolean) {
    if (dead) return;
    dead = true; open = null;
    const at = key;
    history.scrollRestoration = restores;
    stopMedia(); sizes.disconnect();
    removeEventListener("keydown", keys, true); removeEventListener("popstate", onPop); removeEventListener("hashchange", onHash);
    box.remove(); document.documentElement.classList.remove("viewing");
    if (!user) return;
    if (v.closed) v.closed(at); else if (from instanceof HTMLElement && from.isConnected) from.focus({ preventScroll: true });
    if (redraw) render();
  }
  /** `user`: closed by hand, so the page scrolls to where one got. Not when a link in here leads elsewhere */
  function shut(user: boolean): Promise<void> {
    if (dead) return Promise.resolve();
    if (!(history.state as { viewer?: boolean } | null)?.viewer) { teardown(user); return Promise.resolve(); }
    // The entry that opening made goes again, and Back closes it, the same way
    return new Promise<void>(done => { popped = () => done(); byHand = user; history.back(); });
  }

  // The page scrolls to where one got, not the browser back to where one began
  const restores = history.scrollRestoration;
  history.scrollRestoration = "manual";
  history.pushState({ viewer: true }, "");
  addEventListener("keydown", keys, true); addEventListener("popstate", onPop); addEventListener("hashchange", onHash);
  document.documentElement.classList.add("viewing");
  document.body.appendChild(box);
  sizes.observe(stage);
  show();
  $('[data-v="close"]', box).focus({ preventScroll: true });
  return { shut, slide, reread };
}
