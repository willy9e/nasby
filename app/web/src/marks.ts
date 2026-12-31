// Favorites and the archive (marks.py): what's marked is sent from here, wherever it's pressed
import { api, errText, toast, undoToast, within } from "./dom";
import { limited } from "./router";
import type { Shot } from "./shots";
import { S } from "./state";
import type { Marked } from "./types";

export type MarkField = "favorite" | "archived";
/** A page that shows marked photos */
export interface MarkPage {
  /** Show them so, at once: also the way back when the NAS says no */
  show: (ids: number[], field: MarkField, value: boolean) => void;
  /** The NAS has answered */
  settled?: (ids: number[]) => void;
}

/** A NAS from before has no marks, and an account that's kept to some folders is refused them */
export const canMark = () => !!S.cfg.photo_marks && !limited();
/** Only what the NAS told the marks of: not Immich's, and not a picture an album lends that this account can't open */
export const markable = (s: Shot) => canMark() && s.home === "nas" && typeof s.favorite === "boolean" && !s.open;

export const counted = (list: { video: boolean }[]) => {
  const what = list.every(s => s.video) ? "video" : list.some(s => s.video) ? "item" : "photo";
  return `${list.length.toLocaleString()} ${what}${list.length === 1 ? "" : "s"}`;
};

const MOST = 5000;      // the NAS takes no more in one request
const busy = new Set<string>();

/** `ids` are those it changes and no others, so that Undo is the opposite for exactly these and each is as it was before */
export async function setMarks(ids: number[], field: MarkField, value: boolean, page: MarkPage, said?: (done: number[]) => string): Promise<void> {
  // Pressed again while it's on its way: nothing more is sent
  const todo = ids.filter(id => !busy.has(`${field} ${id}`));
  if (!todo.length) return;
  for (const id of todo) busy.add(`${field} ${id}`);
  page.show(todo, field, value);
  const done = new Set<number>();
  let why = "";
  try {
    for (let i = 0; i < todo.length; i += MOST) {
      const r = await within(api<Marked>("/api/photos/marks", { method: "POST", body: { ids: todo.slice(i, i + MOST), [field]: value } }));
      for (const id of r.ids) done.add(id);
    }
  } catch (e) { why = errText(e); }
  for (const id of todo) busy.delete(`${field} ${id}`);
  const missed = todo.filter(id => !done.has(id));
  if (missed.length) page.show(missed, field, !value);
  page.settled?.(todo);
  const not = !missed.length ? "" : !done.size ? why || "It isn't there any more"
    : `${missed.length.toLocaleString()} couldn't be done: ${why || "no longer there"}`;
  if (done.size && said) undoToast(said([...done]) + (not && `; ${not}`), () => setMarks([...done], field, !value, page));
  else if (not) toast(not, 6000);
}
