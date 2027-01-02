// The Recycle bin: what its page (pages/Recycle.svelte) asks of the NAS, and works out. Look and open only.
import type { BinFolder, BinListing, Params, RecyclePage } from "./types";
import { $$, api, toast } from "./dom";

const query = (folder: string, path: string) => `folder=${encodeURIComponent(folder)}&path=${encodeURIComponent(path)}`;
/** The page's address inside a recycle folder, and the server's for one file of it */
export const inside = (folder: string, path = "") => `#/recycle?${query(folder, path)}`;
export const fileAddress = (folder: string, path: string) => `/api/recycle/file?${query(folder, path)}`;

export const count = (n: number) => `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;

/** What the page shows: all the recycle folders, or one folder inside one of them */
export type Bin =
  | { at: "all"; page: RecyclePage; open: ReadonlySet<string> | null }
  | { at: "inside"; top: string; path: string; listing: BinListing };

/** The recycle folders that are open on the screen, by their paths; null when none of them is drawn */
function openNow() {
  const drawn = $$<HTMLDetailsElement>(".bin");
  return drawn.length ? new Set(drawn.filter(d => d.open).map(d => d.dataset.bin ?? "")) : null;
}

export async function loadRecycle(params: Params): Promise<Bin> {
  if (params.folder) {
    const top = String(params.folder), path = String(params.path ?? "");
    return { at: "inside", top, path, listing: await api<BinListing>(`/api/recycle/list?${query(top, path)}`) };
  }
  const page = await api<RecyclePage>("/api/analytics/recycle");
  return { at: "all", page, open: openNow() };          // after the answer: what was opened while it was on its way stays open
}

/** A key for each folder. A key that comes twice stops the page: a path listed twice gets one of its own */
export function keyed(folders: BinFolder[]) {
  const times = new Map<string, number>();
  return folders.map(f => { const nth = times.get(f.path) ?? 0; times.set(f.path, nth + 1); return { f, key: nth ? `${nth}\n${f.path}` : f.path }; });
}

export async function measure() {
  await api("/api/analytics/scan", { method: "POST" });
  toast("Measuring the NAS in the background. This page updates when it's done.");
}
