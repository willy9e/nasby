// A file's details, in the panel beside the page (#pv): opening and closing them, what they ask of the NAS and what's done from them. ui/drawer/ draws them
import { flushSync, mount, unmount } from "svelte";
import { archiveClosed } from "./archive";
import { markInChat } from "./ask";
import type { FileVersion } from "./api-types";
import type { Here } from "./filemenu";
import { inPlace, openPlayer, type InPlace, type PlayState } from "./player";
import type { Actions, Item, PdfForm } from "./types";
import { $, $$, $maybe, api, dirOf, fmtDate, guard, isPhone, need, toast, typeName } from "./dom";
import { money, patchItem } from "./items";
import { inTurn, pref } from "./prefs";
import { isComponent, parseHash, runsIt } from "./router";
import { endsWith } from "./signed-out";
import { S, setMarked, setOpenItem, view } from "./state";
import Drawer from "./ui/drawer/Drawer.svelte";

// ---------------------------------------------------------------- what's known of a file, for the parts
/** How far the NAS is with a file, for a person: the NAS's own words for it (items.status) say little. The iPhone app says the same */
const STATUS_WORDS: Record<string, string> = { new: "Waiting to be read", extracted: "Read, waiting for its tags", done: "Fully processed", error: "Couldn't be read" };
export const statusOf = (it: Item) => STATUS_WORDS[it.status ?? ""] || it.status;

/** What is known about a file, as text: for an account that may look but not change it, which the NAS would refuse every box */
export const knownOf = (it: Item) => [["Title", it.title], ["Document type", it.doc_type && typeName(it.doc_type)], ["From", it.correspondent], ["Amount", money(it.amount)],
  ["Document date", fmtDate(it.doc_date)], ["Ends / due", fmtDate(it.expires)], ["Category", it.category], ["Tags", (it.tags ?? []).join(", ")]].filter(([, v]) => v);

/** The document types to pick from, under their headings, and those under none */
export function typesOf() {
  const groups = S.cfg.doc_type_groups ?? [], had = new Set(groups.flatMap(g => g.types));
  return { groups, rest: (S.cfg.doc_types ?? []).filter(t => !had.has(t)) };
}

export const extOf = (it: Item) => (it.ext || "").toLowerCase();
const PLAYS = [".mp4", ".mov", ".m4v", ".webm"];
/** A video that plays in its details. Any other has Play beside Open, for the player */
export const playsInIt = (it: Item) => PLAYS.includes(extOf(it));

/** What's shown of a file at the top of its details. `badge`: what stands there when the picture doesn't come. `live`: a Live Photo's few seconds */
export type Media = { as: "picture"; src: string; badge?: string; live?: string } | { as: "page" | "sound"; src: string } | { as: "film"; src: string };
export function mediaOf(it: Item): Media | null {
  const src = `/api/file/${it.id}`, large = `/api/thumb/${it.id}?size=large`, ext = extOf(it), badge = ext.slice(1);
  const thumbed = (S.cfg.thumb_exts || []).includes(ext);
  if (it.kind === "image") {
    // The NAS's smaller picture where it makes one, and a badge when it doesn't come. The file itself for a Live Photo that's played here
    const whole = (it.live_id && pref("photos.live") || !thumbed) && [".jpg", ".jpeg", ".png", ".gif", ".webp"].includes(ext);
    return { as: "picture", ...(whole ? { src } : { src: large, badge }), ...(it.live_id && pref("photos.live") ? { live: `/api/file/${it.live_id}` } : {}) };
  }
  if (it.kind === "pdf") return isPhone() ? { as: "picture", src: `/api/thumb/${it.id}`, badge: "pdf" } : { as: "page", src };
  if (it.kind === "video" && playsInIt(it)) return { as: "film", src };
  if (it.kind === "audio") return { as: "sound", src };
  return it.kind === "video" || thumbed ? { as: "picture", src: large, badge } : null;
}
export const textOf = (it: Item) => `${it.text_preview}${(it.text_len ?? 0) > 8000 ? "\n…" : ""}`;

/** What these details add to the file's one menu (filemenu.ts) */
export function hereOf(it: Item): Here {
  const route = parseHash().route;
  return {
    select: (route === "browse" || route === "search") && S.results.some(r => r.id === it.id), inFolder: route === "browse" && dirOf(it.path) === S.browsePath,
    sensitive: it.kind === "image" || it.kind === "video" ? !!it.sensitive : undefined,
    vision: runsIt() && (it.kind === "pdf" || it.kind === "image") && !it.pdf_lock ? it.ocr_source === "vision" ? "Re-read with AI" : "Read with AI vision" : undefined,
    searchable: runsIt() && extOf(it) === ".pdf" && !it.pdf_lock && !it.conversion && !["done", "skipped", "queued"].includes(it.ocr_state ?? ""),
  };
}

// ---------------------------------------------------------------- opening and closing
let asked = 0;       // goes up with each file that's asked for, and when the details are closed, as they are when a page is left
let coming: number | null = null;       // the file whose details are on their way: from the press until the NAS has answered, or they're closed
let drawer: ReturnType<typeof draw> | null = null;
const draw = (it: Item, typed: string) => mount(Drawer, { target: $("#pv"), props: { it, typed } });
const empty = () => { if (drawer) void unmount(drawer); drawer = null; };
// A box that's being typed in is left before its details go, so that it's saved. Chrome does that itself as the box is taken away; Firefox
// and Safari don't, and what was typed was lost
const leaveBox = () => { const at = document.activeElement; if (at instanceof HTMLElement && at.matches("#pv :is(input, textarea, select)")) at.blur(); };

let video: InPlace | null = null;
/** A video in the details: as it is, or converted by the NAS where this browser can't play it (player.ts) */
export const playHere = (v: HTMLVideoElement, it: Item, say: (state: PlayState, why?: string) => void) => video = inPlace(v, { id: it.id, src: `/api/file/${it.id}`, ext: extOf(it), say });
const stopVideo = () => { video?.stop(); video = null; };

/** Each time it's called the details are drawn anew, with what the NAS says by now: also the same file's, after something was done to it */
export async function openPreview(id: number) {
  coming = id;
  const n = ++asked, it = await api<Item>("/api/items/" + id).finally(() => { if (n === asked) coming = null; });
  if (n !== asked) return;         // another file was opened since, or another page: this one's details would lie over it
  const typed = stillOpen(id) ? $maybe<HTMLInputElement>("#pvtag")?.value : "";        // the same file's details, drawn again: a tag that's being typed stays
  leaveBox();
  S.current = it;
  stopVideo(); archiveClosed(id); empty();
  const pv = $("#pv");
  drawer = draw(it, typed ?? "");
  flushSync();
  pv.classList.add("open"); pv.setAttribute("aria-hidden", "false");
  markOpen(it.id);
}

/** Whether these are the details on the screen. Asked once something has been done to the file: they may have been closed since, or be another file's.
 *  Not while another file's details are on their way: those come in their place. Closed, as they are for a file that was deleted or renamed, or
 *  drawn again, that would count against the file pressed since: it didn't open, and had to be pressed again. */
export const stillOpen = (id: number) => $("#pv").classList.contains("open") && S.current?.id === id && (coming ?? id) === id;

/** What another module has changed of a file: its reminders (automations.ts), who's in the photo (people.ts: all of it again, or without one face),
 *  that it's kept offline (offline.ts), or that it's sensitive */
export interface Told { reminders?: true; faces?: "again" | { without: number }; offline?: true; sensitive?: boolean }
/** Said by whoever changed it, and never written into the details: they show it, if they're still this file's */
export const detailsChanged = (id: number, what: Told) => { if (stillOpen(id)) drawer?.changed(what); };

/** Marks the row of the file whose details are open. In a wide window Browse's and Search's lists make room for them (.pvdock in app.css) */
function markOpen(id: number | null) {
  setOpenItem(id);
  if (!isComponent()) {                                       // one that is follows it by itself
    $$("#results .it.on").forEach(x => x.classList.remove("on"));
    if (id !== null) $$(`#results .it[data-id="${id}"]`).forEach(x => x.classList.add("on"));
  }
  const root = document.documentElement, route = parseHash().route;
  // Search has its filters beside the list too: it docks only where the list keeps 420 px (380 + 12 go to the details)
  const room = () => ($maybe("#results")?.clientWidth ?? 0) - (root.classList.contains("pvdock") ? 0 : 392) >= 420;
  root.classList.toggle("pvdock", id !== null && (route === "browse" || route === "search" && room()));
}

/** They slide away, and are emptied once they're out of sight */
export function closePreview() {
  leaveBox();
  asked++; coming = null; stopVideo(); archiveClosed(); markOpen(null);
  const pv = $("#pv"); pv.classList.remove("open"); pv.setAttribute("aria-hidden", "true");
  setTimeout(() => { if (!pv.classList.contains("open")) empty(); }, 250);
}
// (signing out, and then Back in a browser that kept the page, ends it twice: the second time the page is empty already)
endsWith(() => { if ($maybe("#pv")) closePreview(); empty(); });

// ---------------------------------------------------------------- what's done to the file
/** Saves edits to a file; reopen redraws its details with what came back. It says whether they were saved. */
export const saveItem = (id: number, patch: Partial<Record<keyof Item, unknown>>, reopen = false) => guard(async () => {
  const it = await api<Item>("/api/items/" + id, { method: "PATCH", body: patch });
  if (S.current?.id === it.id) S.current = it;
  toast("Saved");
  patchItem(it.id, { tags: it.tags, category: it.category, summary: it.summary, title: it.title, doc_type: it.doc_type, correspondent: it.correspondent, amount: it.amount, doc_date: it.doc_date, expires: it.expires, locked: true });
  if (reopen && stillOpen(it.id)) { await openPreview(it.id); $maybe("#pvtag")?.focus(); }
  return true;
});

/** A tag is added to a file, or taken off. Its tags go to the NAS all together, so each change is made to what the file has by then, read
 *  again first, and is through before the next begins: a second tag typed before the NAS had answered the first went out with the list from
 *  before, and took the first one off again, though both said "Saved". It's for the file `id`, whichever is open by its turn. */
export const changeTags = (id: number, how: (now: string[]) => string[]) => guard(() => inTurn(async () =>
  saveItem(id, { tags: how((await api<Item>("/api/items/" + id)).tags ?? []) }, true)));

const drawAgain = async (id: number) => { if (stillOpen(id)) await openPreview(id); };

/** The password of a PDF that needs one, typed in its details */
export const openLocked = (id: number, password: string) => guard(async () => {
  const r = await api<{ words: number; copies: number }>(`/api/items/${id}/pdf-password`, { method: "POST", body: { password } });
  toast((r.words ? "Read. It's filed again in a moment." : "It opened, but there are no words in it to read.") + (r.copies ? ` Its ${r.copies === 1 ? "identical copy was" : `${r.copies} identical copies were`} read too.` : ""), 4500);
  await drawAgain(id);
});
export const skipLocked = (id: number) => guard(async () => { await api(`/api/items/${id}/pdf-password`, { method: "POST", body: { skip: true } }); toast("Skipped: it stays filed by its name"); await drawAgain(id); });

export const restoreOriginal = (id: number, conversion: number) => guard(async () => {
  if (!confirm("Put the original file back? The searchable copy goes to the Trash.")) return;
  await api(`/api/conversions/${conversion}/restore`, { method: "POST" }); toast("Original restored"); await drawAgain(id);
});

export const versionsOf = (id: number) => api<FileVersion[]>(`/api/items/${id}/versions`);
export const putBack = (id: number, version: number) => guard(async () => {
  if (!confirm("Put this version back? The file as it is now is kept as a version too, so you can undo it.")) return;
  await api(`/api/items/${id}/versions/${version}/restore`, { method: "POST" });
  toast("Put back"); await drawAgain(id);
});

/** Whether a PDF has something to fill in */
export const hasForm = (id: number) => api<PdfForm>(`/api/pdf/${id}/form`).then(f => f.fields.some(x => !x.readonly)).catch(() => false);
export const playIt = (it: Item) => guard(() => openPlayer({ id: it.id, title: it.title || it.name, at: 0, queue: [] }));

/** A picture was marked as sensitive, or isn't any more: what the page behind its details shows of it is covered, or shown,
 *  at once, as it will be when the page is opened again. */
export function showMarked(id: number, on: boolean) {
  const how = pref("photos.sensitive");
  patchItem(id, { sensitive: on });
  markInChat(id, on);
  setMarked(id, on);
  detailsChanged(id, { sensitive: on });
  if (how === "show" || isComponent()) return;                // one that is follows S.marked by itself
  for (const a of view().querySelectorAll(`.pgrid a[data-id="${id}"]`)) {
    if (on && how === "hide") a.remove(); else { a.classList.remove("unsens"); a.classList.toggle("sens", on && how === "blur"); }
  }
}

// What this page's buttons and links do (see events.ts): the lines of a file's menu, wherever it's opened, and what opens a file
export const actions = {
  searchable: () => guard(async () => { const id = need(S.current).id; await api(`/api/items/${id}/searchable`, { method: "POST" }); toast("Queued: it'll be a searchable PDF in a minute or two."); await drawAgain(id); }),
  markSensitive: el => guard(async () => {
    const id = Number(el.dataset.id), on = el.dataset.on === "1";
    await api(`/api/items/${id}/sensitive`, { method: "POST", body: { on } });
    showMarked(id, on);
    S.photosMoved?.([id]);          // on Photos, its month is asked for again
    toast(on ? `Marked as sensitive: ${pref("photos.sensitive") === "show" ? "it's still shown, by your Photos options" : pref("photos.sensitive") === "blur" ? "it's blurred now" : "it's hidden now"}` : "Marked as not sensitive");
  }),
  open: el => {
    // Browse's options can make clicking a file download it instead
    if (pref("browse.click") === "download" && parseHash().route === "browse" && el.closest("#results")) { location.href = `/api/file/${el.dataset.id}?download=true`; return; }
    guard(() => openPreview(Number(el.dataset.id)));
  },
} satisfies Actions;
