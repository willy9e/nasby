// What changed: what its page (pages/Changes.svelte) asks of the NAS, and what it says about it. And the notice that off-site copies and
// clean-ups are on hold: its words and what its button does (ui/HoldNotice.svelte draws it, here and on Home)
import type { ChangeEvent, Changes, Params } from "./types";
import { api, fmtBytes, fmtDateTime, toast } from "./dom";
import { S } from "./state";
import { pathText } from "./trash";

export const KINDS: [string, string][] = [["", "Everything"], ["added", "Added"], ["changed", "Changed"], ["deleted", "Gone"], ["moved", "Moved"]];
export const WORD: Record<string, string> = { added: "added", changed: "changed", deleted: "gone", moved: "moved" };

/** What the page's address asks for */
export const asked = (params: Params) => ({ days: Number(params.days) || 7, kind: params.kind || "", folder: params.folder || "" });

export function loadChanges(params: Params) {
  const { days, kind, folder } = asked(params);
  return api<Changes>(`/api/changes?days=${days}&kind=${kind}&folder=${encodeURIComponent(folder)}`);
}

/** The address of this page kept to one folder, or to none (""): where a press on a folder leads (go(), in router.ts) */
export function folderAddress(params: Params, folder: string) {
  const qs = new URLSearchParams(Object.entries({ ...params, folder }).filter(([, v]) => v !== "")).toString();
  return `#/changes${qs ? "?" + qs : ""}`;
}

/** The folder that's asked for, for a row of "By folder": what stands for the top of the main folder there is none */
export const realFolder = (folder: string) => folder === "(top level)" ? "" : folder;

export const dayName = (day: string) => new Date(day + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });

/** Under a file's name: where it is, where it went, how big and when */
export const whereAndWhen = (e: ChangeEvent) =>
  pathText(e.path) + (e.to_path ? ` → ${pathText(e.to_path)}` : "") + (e.size != null ? ` · ${fmtBytes(e.size)}` : "") + ` · ${fmtDateTime(e.at)}`;

/** Off-site copies and clean-ups are on hold: why, and the way on. (By "main", the main folder came up empty: nobody's computer did that.) */
export type Held = NonNullable<Changes["hold"]>;
export const holdWhy = (h: Held) => h.by === "move" ? "" : h.by === "main" ? "So good copies aren't cleared out for an empty folder." : "So good copies aren't replaced by damaged ones. If these changes were yours, carry on. If not, turn off the computer that made them first.";

/** Asked in one place, for the page's button and Home's: by the words "deleted", it's asked also by who wants only those questions (prefs.ts) */
export const mayCarryOn = () => confirm("Let the off-site copy and clean-ups carry on? Files changed or deleted here will change there too.");
export async function carryOn() { await api("/api/changes/hold", { method: "POST", body: { on: false } }); S.cfg.hold = false; toast("Carrying on"); }
export async function putOnHold() { await api("/api/changes/hold", { method: "POST", body: { on: true } }); S.cfg.hold = true; }
