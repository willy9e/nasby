import type { Actions, DeletedForGood, PutBack, TrashEntry, TrashList } from "./types";
import { $$, api, esc, emptyHTML, fmtBytes, fmtDate, guard, icon, need, toast, $maybe, pageRow } from "./dom";
import { runsIt } from "./router";
import { pref, optsButton } from "./prefs";
import { S, onPage, view } from "./state";

let total = 0;   // how many things are in the Trash: the page lists the newest 5,000 only

export async function viewTrash() {
  const here = onPage("trash"), d = await api<TrashList>("/api/trash");
  if (!here()) return;
  S.trash = d.items; S.trashSel = new Set(); total = d.total;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Trash</h2><span class="muted small">${d.total.toLocaleString()} item${d.total === 1 ? "" : "s"} · ${fmtBytes(d.bytes)}</span>
      <span class="right row">${optsButton("trash", d.items.length && runsIt() ? `${pageRow("trDelSel", "trash", "Delete for good", ' disabled class="danger"')}${pageRow("trEmpty", "trash", "Empty Trash", ' class="danger"')}` : "")}${d.items.length ? `<button class="sm" data-act="trRestoreSel" disabled>${icon("unarchive")} <span class="lword">Put back</span></button>` : ""}</span></div>
    <p class="muted small">Things you deleted, duplicates set aside, and originals Nasby replaced. ${d.days ? `Each is deleted for good ${d.days} days after it came in${runsIt() ? " (change it in Settings → Drives & folders)" : ""}.` : `Nothing is deleted automatically${runsIt() ? " (Settings → Drives & folders)" : ""}.`}</p>
    ${d.more ? `<p class="muted small">Showing the newest ${d.items.length.toLocaleString()}; ${d.more.toLocaleString()} more ${d.more === 1 ? "is" : "are"} in the Trash too.</p>` : ""}
    ${d.items.length ? `<div class="list">${d.items.map((e: TrashEntry, i: number) => `<label class="it trit"><input type="checkbox" data-act="trPick" data-i="${i}"><div class="tn"><span class="tnicon">${icon(e.folder ? "folder" : "file")}</span></div>
      <div class="grow"><div class="name">${esc(e.from.split("/").pop())}${e.folder ? ` <span class="muted small">· folder, ${e.files} file${e.files === 1 ? "" : "s"}</span>` : ""}</div>
      <div class="path">was in ${esc(e.from.split("/").slice(0, -1).join("/") || "the top folder")} · ${fmtBytes(e.bytes)} · ${fmtDate(e.at)}${e.empties ? ` · deleted ${fmtDate(e.empties)}` : ""}</div></div>
      <button class="sm" data-act="trRestore" data-i="${i}">Put back</button></label>`).join("")}</div>` : emptyHTML("trash", "The Trash is empty")}`;
}

/** A path as a person reads it: the Trash's folder is called _to_delete on the disk */
export const pathText = (p: string) => p.replace(/^_to_delete(?=\/|$)/, "Trash");

export const trPaths = () => [...S.trashSel].map(i => S.trash[i].path);

export function trButtons() { const n = S.trashSel.size; $$<HTMLButtonElement>('[data-act="trRestoreSel"],[data-act="trDelSel"]').forEach((b) => { b.disabled = !n; ($maybe("span", b) ?? b).textContent = b.dataset.act === "trRestoreSel" ? (n ? `Put back ${n}` : "Put back") : (n ? `Delete ${n} for good` : "Delete for good"); }); }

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

/** Deletes some of it for good, or all, and says what went and what couldn't (and why the first of that couldn't) */
async function forGood(body: { paths: string[] } | { all: true }) {
  try {
    const r: DeletedForGood = { deleted: 0, bytes: 0, errors: [] };
    const send = async (b: typeof body) => { const one = await api<DeletedForGood>("/api/trash/delete", { method: "POST", body: b }); r.deleted += one.deleted; r.bytes += one.bytes; r.errors.push(...one.errors); };
    if ("all" in body) await send(body); else await inLots(body.paths, 5000, lot => send({ paths: lot }));
    const n = r.errors.length;
    toast(!n && "all" in body ? `Emptied: ${fmtBytes(r.bytes)} freed`
      : `Deleted ${r.deleted} (${fmtBytes(r.bytes)})${n ? `; ${n < 20 ? n : "20 or more"} couldn't be deleted: ${pathText(r.errors[0])}` : ""}`, n ? 6000 : undefined);
  } finally { await viewTrash(); }        // also when it's a no: of a folder, what could go has gone
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  trPick: (el, e) => { e.stopPropagation(); const i = Number(el.dataset.i); el.checked ? S.trashSel.add(i) : S.trashSel.delete(i); trButtons(); },
  trRestore: (el, e) => guard(async () => { e.preventDefault(); const r = await api<PutBack>("/api/trash/restore", { method: "POST", body: { paths: [need(S.trash[Number(el.dataset.i)]).path] } }); toast(`Put back in ${r.paths[0]}`, 3500); viewTrash(); }),
  trRestoreSel: () => guard(async () => { const paths = trPaths(); let back = 0;
    await inLots(paths, 2000, async lot => { back += (await api<PutBack>("/api/trash/restore", { method: "POST", body: { paths: lot } })).restored; });
    const left = paths.length - back;
    toast(`Put back ${back}${left > 0 ? `; ${left} couldn't be put back` : ""}`, left > 0 ? 4000 : undefined); viewTrash(); }),
  trDelSel: () => guard(async () => { const n = S.trashSel.size; if (!confirm(`Delete ${n} item${n === 1 ? "" : "s"} for good? This can't be undone.`)) return;
    await forGood({ paths: trPaths() }); }),
  trEmpty: () => guard(async () => { if (pref("trash.confirm") && !confirm(`Empty the Trash? Everything in it (${total.toLocaleString()} item${total === 1 ? "" : "s"}) is deleted for good. This can't be undone.`)) return;
    await forGood({ all: true }); }),
} satisfies Actions;
