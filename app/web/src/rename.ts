// Renaming many files at once after a pattern: what it asks of the NAS. The box for it is ui/RenameBox.svelte
import type { Actions } from "./types";
import { api, ls, toast } from "./dom";
import { openDialog } from "./dialog";
import { atWork, nFiles } from "./items";
import { mayOpen, render } from "./router";
import { S, sameAddress } from "./state";
import RenameBox from "./ui/RenameBox.svelte";

export const RENAME_PRESETS = ["{date} {from} {type}", "{date} {title}", "{year}-{month} {name}", "{folder} {n:3}"];

/** /api/rename/preview: the new name of each file, and the {tokens} a pattern can use */
export interface RenamePreview { tokens: Record<string, string>; changes: number; rows: { id: number; from: string; to: string | null; error: string | null; same?: boolean }[] }

export const openRename = (ids: number[]) => { if (ids.length) openDialog(RenameBox, { ids }); };

/** The pattern that was used last, in this browser */
export const lastPattern = () => ls("renamePattern") || RENAME_PRESETS[0]!;
export const newNames = (ids: number[], pattern: string) => api<RenamePreview>("/api/rename/preview", { method: "POST", body: { ids, pattern } });

/** Gives the files their names, which takes a while for thousands. `done`: the NAS has answered */
export async function giveNames(ids: number[], pattern: string, done: () => void) {
  const here = sameAddress();
  const r = await atWork(`Renaming ${nFiles(ids.length)}…`, () => api<{ done: number; skipped: { id: number; reason: string }[] }>("/api/rename/apply", { method: "POST", body: { ids, pattern } }));
  ls("renamePattern", pattern); done();
  toast(`Renamed ${r.done.toLocaleString()}${r.skipped.length ? `, ${r.skipped.length} skipped` : ""}. ${mayOpen("history") ? "Undo it in History." : "Whoever runs Nasby can undo it in History."}`, 5000);
  // not another page, opened while thousands of files got their names: drawn again, it would lose what's typed or half done there
  if (here()) render();
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  bulkRename: () => openRename([...S.sel]),
} satisfies Actions;
