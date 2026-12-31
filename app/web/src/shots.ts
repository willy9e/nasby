import type { NasPhoto, Photo } from "./types";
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
  file?: string;
  /** The album it was opened from. One of this account's own can have it as its cover */
  album?: { id: number; name: string; mine: boolean };
  /** For what isn't a photo or a video (an album can hold any file): where it opens */
  open?: string;
}

type OnNas = Pick<NasPhoto, "id" | "name"> & Partial<Pick<NasPhoto, "path" | "taken" | "ratio" | "length" | "favorite" | "archived">> & { live_id?: number | null; kind?: string | null; sensitive?: boolean | null; mtime?: string | null };

export const nasShot = (p: OnNas): Shot => ({
  key: `n${p.id}`, home: "nas", id: String(p.id), name: p.name, taken: p.taken ?? p.mtime ?? null, video: p.kind === "video", length: p.length ?? null, ratio: p.ratio ?? null,
  live: p.live_id ? `/api/file/${p.live_id}` : null, sensitive: !!p.sensitive, path: p.path ?? null, place: null, photo: null,
  ...(typeof p.favorite === "boolean" ? { favorite: p.favorite, archived: !!p.archived } : {}),
});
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

export const thumbOf = (s: Shot, large = false) => (large ? s.large : s.thumb) ?? (s.home === "nas" ? `/api/thumb/${s.id}${large ? "?size=large" : ""}`
  : `/api/immich/thumb/${encodeURIComponent(s.id)}?size=${large ? "preview" : "thumbnail"}${s.video ? "&kind=video" : ""}`);

/** Marked sensitive, and this account wants those blurred until they're tapped */
export const veiled = (s: Shot) => s.sensitive && pref("photos.sensitive") === "blur";
