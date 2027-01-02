import type { Item, NasPhoto, Photo, PhotoPart } from "./types";
import { esc, fmtBytes } from "./dom";
import { pref } from "./prefs";

/** A photo or video as Photos and the viewer show it, wherever it is: on the NAS, or in Immich */
export interface Shot {
  /** Its own among all of them: "n12" on the NAS, "i<id>" in Immich */
  key: string;
  home: "nas" | "immich";
  id: string;
  name: string;
  taken: string | null;
  video: boolean;
  length: string | null;
  /** Width ÷ height as it's shown. Null: not known before the picture is there */
  ratio: number | null;
  /** The address of a Live Photo's few seconds, where it has them */
  live: string | null;
  /** Its edit, where it has one: that's the file that's looked at, played and downloaded. All else is done to the photo */
  edit?: string;
  sensitive: boolean;
  /** What this account marked it as. Not there where it can't: Immich's, or a picture only lent */
  favorite?: boolean;
  archived?: boolean;
  path: string | null;
  place: string | null;
  /** What Immich says of it, for its details */
  photo: Photo | null;
  /** Other addresses than the usual ones: an album shared with this account lends its pictures through the album's own */
  thumb?: string;
  large?: string;
  /** How new the edit's picture is, for its address */
  editV?: number | null;
  file?: string;
  /** The album it was opened from. One of this account's own can have it as its cover */
  album?: { id: number; name: string; mine: boolean };
  /** For what isn't a photo or a video (an album can hold any file): where it opens */
  open?: string;
}

type OnNas = Pick<NasPhoto, "id" | "name"> & Partial<Pick<NasPhoto, "path" | "taken" | "ratio" | "length" | "place" | "favorite" | "archived">> & Edited & { live_id?: number | null; kind?: string | null; sensitive?: boolean | null; mtime?: string | null };

interface Edited { edit_id?: number | null; edit_v?: number | null; edit_live_id?: number | null }
/** A photo as it's looked at: `pic` is the file that's shown, its edit where it has one, and then the few seconds are the edit's own */
/** The address of a small or large picture. An edit's says how new it is (`v`): a later edit takes its place under the same
 *  number, and the browser keeps a picture for days */
export const thumbAt = (id: number | string, v?: number | null, large = false) => {
  const q = [large ? "size=large" : "", v ? `v=${v}` : ""].filter(Boolean).join("&");
  return `/api/thumb/${id}${q ? `?${q}` : ""}`;
};
export const asShown = <T extends { id: number; live_id?: number | null }>(p: T & Edited): T & { pic: number } =>
  p.edit_id ? { ...p, pic: p.edit_id, live_id: p.edit_live_id ?? undefined } : { ...p, pic: p.id };

const PART: Record<PhotoPart["kind"], string> = { edit: "Edit", raw: "RAW", motion: "Motion", edit_motion: "Edit's motion" };
/** The files a photo consists of, for its details: each opens, or downloads where the browser can't show it. Nothing for a photo of one file */
export const partsOf = (it: Item) => it.parts?.length ? [{ id: it.id, name: it.name, size: it.size, label: "Original" },
  ...(["edit", "raw", "motion", "edit_motion"] as const).flatMap(k => (it.parts ?? []).filter(p => p.kind === k).map(p => ({ ...p, label: PART[k] })))]
  .map(p => ({ id: p.id, label: p.label, title: `${p.name}${p.size != null ? ` · ${fmtBytes(p.size)}` : ""}` })) : [];
/** The same as text, for the photo viewer. ui/drawer/Facts.svelte draws them in a file's details */
export const partsHTML = (it: Item) => partsOf(it).map(p => `<a href="/api/file/${p.id}" target="_blank" rel="noopener" title="${esc(p.title)}">${p.label}</a>`).join(", ");

const shotOf = (p: OnNas & { pic: number }): Shot => ({
  key: `n${p.id}`, home: "nas", id: String(p.id), name: p.name, taken: p.taken ?? p.mtime ?? null, video: p.kind === "video", length: p.length ?? null, ratio: p.ratio ?? null,
  live: p.live_id ? `/api/file/${p.live_id}` : null, sensitive: !!p.sensitive, path: p.path ?? null, place: p.place ?? null, photo: null,
  ...(p.pic !== p.id ? { edit: String(p.pic), editV: p.edit_v ?? null } : {}),
  ...(typeof p.favorite === "boolean" ? { favorite: p.favorite, archived: !!p.archived } : {}),
});
export const nasShot = (p: OnNas): Shot => shotOf(asShown(p));
export const immichShot = (p: Photo): Shot => ({
  key: `i${p.id}`, home: "immich", id: p.id, name: p.name ?? "", taken: p.taken ?? null, video: p.type === "VIDEO", length: p.duration ?? null, ratio: p.ratio ?? null,
  live: p.live ? `/api/immich/video/${encodeURIComponent(p.live)}` : null, sensitive: !!p.sensitive, path: null, place: p.place ?? null, photo: p,
});

/** When it was taken. A camera's time is shown as it wrote it, whatever zone this computer is in, and so is Immich's, though that says
 *  Z. A Z from the NAS is a file's own date, a moment: that's shown by the clock here */
export const takenAt = (s: Shot): Date | null => {
  const d = s.taken ? new Date(s.home === "immich" ? s.taken.replace(/Z$|[+-]\d\d:\d\d$/, "") : s.taken) : null;
  return d && !isNaN(d.getTime()) ? d : null;
};

export const thumbOf = (s: Shot, large = false) => (large ? s.large : s.thumb) ?? (s.home === "nas" ? thumbAt(s.edit ?? s.id, s.editV, large)
  : `/api/immich/thumb/${encodeURIComponent(s.id)}?size=${large ? "preview" : "thumbnail"}${s.video ? "&kind=video" : ""}`);

/** Marked sensitive, and this account wants those blurred until they're tapped */
export const veiled = (s: Shot) => s.sensitive && pref("photos.sensitive") === "blur";
