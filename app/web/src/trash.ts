// The Trash: what its page (pages/Trash.svelte) asks of the NAS, and what it says about it
import type { DeletedForGood, PutBack, TrashList } from "./types";
import { api, fmtBytes, toast } from "./dom";

/** The newest 5,000 things in it */
export const loadTrash = () => api<TrashList>("/api/trash");

/** A path as a person reads it: the Trash's folder is called _to_delete on the disk */
export const pathText = (p: string) => p.replace(/^_to_delete(?=\/|$)/, "Trash");

/** One request takes only so many (files.py), so more go in lots, one after the other. The two halves of a Live Photo stay in
    one lot, where the server puts them back in the right order. A lot that's refused whole doesn't keep the others: what it
    was told is thrown only when `ask` got nowhere with any of them. */
async function inLots(paths: string[], most: number, ask: (lot: string[]) => Promise<void>) {
  const halves = new Map<string, string[]>();
  for (const p of paths) { const stem = p.replace(/\.[^./]*$/, ""), same = halves.get(stem); if (same) same.push(p); else halves.set(stem, [p]); }
  const lots: string[][] = [[]];
  for (const same of halves.values()) {
    if (lots[lots.length - 1].length + same.length > most) lots.push([]);
    lots[lots.length - 1].push(...same);
  }
  let went = false, no: unknown;
  for (const lot of lots) try { await ask(lot); went = true; } catch (e) { no ??= e; }
  if (!went) throw no;
}

const restore = (paths: string[]) => api<PutBack>("/api/trash/restore", { method: "POST", body: { paths } });

export async function putOneBack(path: string) { toast(`Put back in ${(await restore([path])).paths[0]}`, 3500); }

/** Puts some of it back, and says how many it couldn't */
export async function putBack(paths: string[]) {
  let back = 0;
  await inLots(paths, 2000, async lot => { back += (await restore(lot)).restored; });
  const left = paths.length - back;
  toast(`Put back ${back}${left > 0 ? `; ${left} couldn't be put back` : ""}`, left > 0 ? 4000 : undefined);
}

/** Deletes some of it for good, or all, and says what went and what couldn't (and why the first of that couldn't) */
export async function forGood(body: { paths: string[] } | { all: true }) {
  const r: DeletedForGood = { deleted: 0, bytes: 0, errors: [] };
  const send = async (b: typeof body) => { const one = await api<DeletedForGood>("/api/trash/delete", { method: "POST", body: b }); r.deleted += one.deleted; r.bytes += one.bytes; r.errors.push(...one.errors); };
  if ("all" in body) await send(body); else await inLots(body.paths, 5000, lot => send({ paths: lot }));
  const n = r.errors.length;
  toast(!n && "all" in body ? `Emptied: ${fmtBytes(r.bytes)} freed`
    : `Deleted ${r.deleted} (${fmtBytes(r.bytes)})${n ? `; ${n < 20 ? n : "20 or more"} couldn't be deleted: ${pathText(r.errors[0])}` : ""}`, n ? 6000 : undefined);
}
