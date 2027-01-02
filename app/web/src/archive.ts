// What a compressed file's details can do: look inside it, show or save one file out of it, and unpack it beside itself. Drawn by
// ui/drawer/Archive.svelte. Every name in an archive is untrusted: nothing out of one is ever opened as a page.
import type { ArchiveInside, UnpackJob } from "./api-types";
import { $maybe, api, dirOf, errText, guard, isPhone, noAnswer, refusal, toast, wordless } from "./dom";
import { stillOpen } from "./preview";
import { parseHash, render } from "./router";
import { toSignIn } from "./signed-out";
import { S } from "./state";
import type { Item } from "./types";

type Look = "img" | "pdf" | "text";
interface Shown { name: string; look: Look; blob: Blob; url: string; text: string }
/** What's kept while one archive's details are open. The password is only ever here: never stored, gone with the details, which are
 *  on the screen a moment longer: what's pressed in them then does nothing. Whoever changes a field calls `drawn`, which shows it at once */
export interface Open {
  id: number; drawn: () => void; password?: string; inside?: ArchiveInside; picked: Set<number>; filter: string; busy: boolean;
  ask?: { again: () => Promise<void>; wrong: string } | null; shown?: Shown | null; viewing: number; stop: AbortController;
}
/** An unpacking that was started from this page. It's asked after until it ends, whatever is on the screen */
interface Tracked { job: UnpackJob; paths?: string[]; over: boolean }

let cur: Open | null = null;
const jobs = new Map<number, Tracked>();       // by the archive's item

const IMAGES: Record<string, string> = { ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp" };
const TEXTS = [".txt", ".md", ".csv", ".log", ".json", ".xml", ".ini", ".yml", ".yaml", ".srt", ".nfo"];
export const TEXT_MAX = 1024 * 1024;

export const isArchive = (it: Item) => (S.cfg.archive_exts ?? []).includes((it.ext || "").toLowerCase());
export const baseName = (p: string) => p.slice(p.lastIndexOf("/") + 1);
const mine = (c: Open) => cur === c && stillOpen(c.id);
const running = (t?: Tracked): t is Tracked => !!t && (t.job.state === "waiting" || t.job.state === "running");

/** The details are drawn: what was open of this archive goes back into them. Nothing for what isn't one */
export function archiveDrawn(it: Item, drawn: () => void): Open | null {
  if (!isArchive(it)) return null;
  cur ??= { id: it.id, drawn, picked: new Set(), filter: "", busy: false, viewing: 0, stop: new AbortController() };
  cur.drawn = drawn;
  return cur;
}

/** The details are closed, or show another file (`next`): the password is forgotten and what was shown is let go. Unpacking goes on */
export function archiveClosed(next?: number) {
  const c = cur; if (!c || c.id === next) return;
  cur = null; c.password = undefined; c.stop.abort(); unshow(c);
  if (jobs.get(c.id)?.over) jobs.delete(c.id);
}

/** Does something that may want a password: asks for it (or says it was the wrong one) and can then do it again */
async function attempt(c: Open, what: () => Promise<void>) {
  const sent = c.password !== undefined;
  try { await what(); } catch (e) {
    if (!mine(c)) return;
    const m = errText(e);
    if (/password/i.test(m)) askPassword(c, what, sent ? m : ""); else toast(m, 4000);
  }
}

function askPassword(c: Open, again: () => Promise<void>, wrong: string) {
  c.password = undefined; c.ask = { again, wrong }; c.drawn();
  const pw = $maybe<HTMLInputElement>("#arcpwbox"); pw?.focus(); pw?.scrollIntoView({ block: "nearest" });
}

/** The password has been typed: what asked for it is done again */
export async function unlock(c: Open, password: string) {
  const again = c.ask?.again; if (!again || cur !== c) return;
  c.password = password;
  await attempt(c, again);
}

async function list(c: Open) {
  c.busy = true; c.drawn();
  try {
    const d = await api<ArchiveInside>(`/api/items/${c.id}/archive`, { method: "POST", body: { password: c.password } });
    if (!mine(c)) return;
    c.picked = new Set(); c.filter = "";
    if (d.needs_password) { c.inside = undefined; askPassword(c, () => list(c), ""); }
    else { c.inside = d; c.ask = null; }
  } finally { c.busy = false; c.drawn(); }
}

export function pick(c: Open, i: number, on: boolean) {
  const now = new Set(c.picked); if (on) now.add(i); else now.delete(i);
  c.picked = now; c.drawn();
}

/** Unpack waits while one is on its way for this file */
export const atWork = (c: Open) => c.busy || running(jobs.get(c.id));

// Showing or saving one file from inside

/** For .catch() on what's asked for with this signal: no answer, unless it was the page that stopped waiting (the details were closed) */
const unanswered = (signal: AbortSignal) => (e: unknown): never => { if (signal.aborted) throw e; return noAnswer(); };

/** api() reads JSON only: this asks for a file's bytes, and says what went wrong the way api() does */
async function fileBytes(id: number, path: string, password: string | undefined, signal: AbortSignal): Promise<Blob> {
  const r = await fetch(`/api/items/${id}/archive/file`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path, password }), signal }).catch(unanswered(signal));
  if (r.status === 401) { await toSignIn(r); throw new Error("Please sign in"); }
  if (!r.ok) { let m = wordless(r); try { m = refusal(((await r.json()) as { detail?: unknown }).detail, m); } catch { /* not JSON */ } throw new Error(m); }
  return await r.blob().catch(unanswered(signal));
}

/** A download, typed as plain bytes so that no browser shows it as a page */
function save(blob: Blob, name: string) {
  const a = document.createElement("a"), url = URL.createObjectURL(new Blob([blob], { type: "application/octet-stream" }));
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

/** Pictures, PDFs and plain text are shown here; everything else (web pages and drawings too) is only ever saved */
function lookOf(name: string): Look | null {
  const ext = name.slice(name.lastIndexOf(".")).toLowerCase();
  return ext in IMAGES ? "img" : ext === ".pdf" && !isPhone() ? "pdf" : TEXTS.includes(ext) ? "text" : null;
}

export async function openFile(c: Open, i: number) {
  const f = c.inside?.files[i]; if (!f || cur !== c) return;
  const name = baseName(f.path), look = lookOf(name);
  const again = async () => {
    const n = look ? ++c.viewing : c.viewing;
    toast(`Getting ${name}…`);
    const blob = await fileBytes(c.id, f.path, c.password, c.stop.signal);
    if (!mine(c)) return;
    c.ask = null; c.drawn();
    if (!look) { save(blob, name); return; }
    const text = look === "text" ? await blob.slice(0, TEXT_MAX).text() : "";
    if (!mine(c) || n !== c.viewing) return;      // another one was asked for since
    unshow(c);
    const type = look === "pdf" ? "application/pdf" : IMAGES[name.slice(name.lastIndexOf(".")).toLowerCase()];
    c.shown = { name, look, blob, text, url: look === "text" ? "" : URL.createObjectURL(new Blob([blob], { type: type ?? "application/octet-stream" })) };
    c.drawn(); $maybe("#arcview")?.scrollIntoView({ block: "nearest" });
  };
  if (f.locked && c.password === undefined) askPassword(c, again, ""); else await attempt(c, again);
}

function unshow(c: Open) {
  if (c.shown?.url) URL.revokeObjectURL(c.shown.url);
  c.shown = null; c.drawn();
}
export const closeShown = (c: Open) => { c.viewing++; unshow(c); };
export const saveShown = (c: Open) => { if (c.shown) save(c.shown.blob, c.shown.name); };

// Unpacking

async function unpack(c: Open, paths?: string[]) {
  if (c.busy || running(jobs.get(c.id))) return;
  c.busy = true; c.drawn();
  try {
    const job = await api<UnpackJob>(`/api/items/${c.id}/unpack`, { method: "POST", body: { password: c.password, paths } });
    const t: Tracked = { job, paths, over: false };
    jobs.set(c.id, t);
    if (mine(c)) { c.ask = null; c.drawn(); $maybe("#arcjob")?.scrollIntoView({ block: "nearest" }); }
    void follow(t);
  } finally { c.busy = false; c.drawn(); }
}

async function follow(t: Tracked) {
  let failed = 0;
  while (running(t) && jobs.get(t.job.item_id) === t) {
    await new Promise(done => setTimeout(done, 1000));
    try { const job = await api<UnpackJob>(`/api/unpack/${encodeURIComponent(t.job.id)}`); if (!t.over) t.job = job; failed = 0; }
    catch { if (++failed >= 30) t.job = { ...t.job, state: "failed", password: false, error: "Nasby lost track of this unpacking. Look in the folder to see what's there." }; }
    if (cur && cur.id === t.job.item_id && mine(cur)) cur.drawn();
  }
  if (jobs.get(t.job.item_id) === t) ended(t);
}

/** Said in the details when they're this file's, and in a line at the bottom of whatever page is open when they aren't */
function ended(t: Tracked) {
  if (t.over) return;
  t.over = true;
  const j = t.job, c = cur && cur.id === j.item_id && mine(cur) ? cur : null;
  if (c) {
    c.drawn();
    if (j.state === "failed" && j.password) askPassword(c, () => unpack(c, t.paths), c.password !== undefined ? j.error ?? "" : "");
  } else {
    jobs.delete(j.item_id);
    if (j.state === "done") toast(`Unpacked ${j.name}${j.path ? (j.is_folder ? ` into ${baseName(j.path)}` : `: ${baseName(j.path)}`) : ""}`, 4500);
    else if (j.state === "failed") toast(`Couldn't unpack ${j.name}: ${j.error ?? "something went wrong"}`, 6000);
  }
  // Browse is showing the folder it landed in: its list is drawn again
  const at = parseHash();
  if (j.state === "done" && j.path !== null && at.route === "browse" && at.rest === dirOf(j.path)) void render();
}

/** How the unpacking is going, or went: in words with the name of what came out of it, and what can be done about it */
export function unpacking(c: Open) {
  const t = jobs.get(c.id), j = t?.job, on = running(t);
  return {
    percent: on && j?.total ? Math.min(100, 100 * j.written / j.total) : null, cancel: on, job: j,
    show: j?.state === "done" && j.path !== null ? { name: baseName(j.path), folder: j.is_folder ? j.path : dirOf(j.path) } : null,
  };
}

export function look(c: Open) {
  if (c.busy || cur !== c) return;
  if (c.inside || c.ask) { $maybe("#arcpwbox")?.focus(); $maybe("#pvarc")?.scrollIntoView({ block: "nearest" }); return; }
  void attempt(c, () => list(c));
}
/** What's ticked of it, or all */
export function unpackPicked(c: Open) {
  if (cur !== c) return;
  const files = c.inside?.files, paths = files && c.picked.size ? [...c.picked].sort((a, b) => a - b).flatMap(i => files[i]?.path ?? []) : undefined;
  void attempt(c, () => unpack(c, paths));
}
export const cancel = (c: Open) => guard(async () => {
  const t = jobs.get(c.id); if (!t) return;
  const job = await api<UnpackJob>(`/api/unpack/${encodeURIComponent(t.job.id)}/cancel`, { method: "POST" });
  if (!t.over) t.job = job;
  if (cur === c) c.drawn();
});
