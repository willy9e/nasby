// What a compressed file's details can do: look inside it, show or save one file out of it, and unpack it beside itself.
// Every name in an archive is untrusted: it goes through esc(), and nothing out of one is ever opened as a page.
import type { ArchiveInside, UnpackJob } from "./api-types";
import { $, $$, $maybe, api, dirOf, errText, esc, fmtBytes, guard, icon, isPhone, noAnswer, refusal, toast, wordless } from "./dom";
import { stillOpen } from "./preview";
import { can, parseHash, render } from "./router";
import { toSignIn } from "./signed-out";
import { S } from "./state";
import type { Actions, Item } from "./types";

type Look = "img" | "pdf" | "text";
interface Shown { name: string; look: Look; blob: Blob; url: string; text: string }
/** What's kept while one archive's details are open. The password is only ever here: never stored, gone with the details */
interface Open {
  id: number; it: Item; password?: string; inside?: ArchiveInside; picked: Set<number>; filter: string; busy: boolean;
  ask?: { again: () => Promise<void>; wrong: string } | null; shown?: Shown | null; viewing: number; stop: AbortController;
}
/** An unpacking that was started from this page. It's asked after until it ends, whatever is on the screen */
interface Tracked { job: UnpackJob; paths?: string[]; over: boolean }

let cur: Open | null = null;
const jobs = new Map<number, Tracked>();       // by the archive's item

const IMAGES: Record<string, string> = { ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp" };
const TEXTS = [".txt", ".md", ".csv", ".log", ".json", ".xml", ".ini", ".yml", ".yaml", ".srt", ".nfo"];
const TEXT_MAX = 1024 * 1024;

export const isArchive = (it: Item) => (S.cfg.archive_exts ?? []).includes((it.ext || "").toLowerCase());
const baseName = (p: string) => p.slice(p.lastIndexOf("/") + 1);
const mine = (c: Open) => cur === c && stillOpen(c.id);
const running = (t?: Tracked) => !!t && (t.job.state === "waiting" || t.job.state === "running");

/** The buttons an archive has in its details, in place of Open (which would only download it) */
export const archiveButtons = (it: Item) => `<button class="primary" data-act="arcLook">Look inside</button>${can("add", dirOf(it.path)) ? `<button data-act="arcUnpack">${icon("box")} Unpack</button>` : ""}`;

/** The details have been drawn: what was open of this archive goes back into them, and another file's is forgotten */
export function archiveDrawn(it: Item) {
  if (cur && cur.id !== it.id) archiveClosed();
  const box = $maybe("#pvarc"); if (!box) return;
  cur ??= { id: it.id, it, picked: new Set(), filter: "", busy: false, viewing: 0, stop: new AbortController() };
  const c = cur; c.it = it;
  box.innerHTML = `<div id="arcview"></div><div id="arcpw"></div><div id="arclist"></div>
    <div id="arcjob"><div class="small" id="arcjobtext" aria-live="polite"></div><div class="arcbar" hidden><i></i></div><div id="arcjobdo"></div></div>`;
  box.onchange = e => tick(c, e.target as HTMLInputElement);
  box.oninput = e => { const el = e.target as HTMLInputElement; if (el.id === "arcfilter") { c.filter = el.value; filterRows(c); } };
  box.onsubmit = e => {
    e.preventDefault();
    const pw = $<HTMLInputElement>("#arcpwbox"), again = c.ask?.again;
    if (!pw.value) { pw.focus(); return; }
    if (!again) return;
    c.password = pw.value;
    const go = $<HTMLButtonElement>("#arcpw button"); go.disabled = true;
    void attempt(c, again).finally(() => { go.disabled = false; });
  };
  drawView(c); drawAsk(c); drawList(c); drawJob(c);
}

/** The details are closed, or show another file: the password is forgotten and what was shown is let go. Unpacking goes on */
export function archiveClosed() {
  const c = cur; if (!c) return;
  cur = null; c.password = undefined; c.stop.abort(); closeView(c);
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
  c.password = undefined; c.ask = { again, wrong }; drawAsk(c);
  const pw = $maybe<HTMLInputElement>("#arcpwbox"); pw?.focus(); pw?.scrollIntoView({ block: "nearest" });
}

function drawAsk(c: Open) {
  const box = $maybe("#arcpw"); if (!box) return;
  box.innerHTML = c.ask ? `<form class="note small" id="arcpwform"><div>${icon("lock")} <b>This file needs a password.</b></div>
    <div class="row wrap" style="margin-top:8px"><input id="arcpwbox" type="password" autocomplete="off" maxlength="1024" placeholder="Its password" aria-label="Its password" aria-describedby="arcpwerr" style="flex:1;min-width:140px"><button class="primary sm" type="submit">Use it</button></div>
    <div class="err" id="arcpwerr" role="alert" style="margin-top:6px">${esc(c.ask.wrong)}</div>
    <div class="muted" style="margin-top:6px">The password is used to open it and isn't saved.</div></form>` : "";
}

async function list(c: Open) {
  c.busy = true; drawList(c);
  try {
    const d = await api<ArchiveInside>(`/api/items/${c.id}/archive`, { method: "POST", body: { password: c.password } });
    if (!mine(c)) return;
    c.picked.clear(); c.filter = "";
    if (d.needs_password) { c.inside = undefined; askPassword(c, () => list(c), ""); }
    else { c.inside = d; c.ask = null; drawAsk(c); }
  } finally { c.busy = false; if (mine(c)) drawList(c); }
}

const unpackLabel = (c: Open) => c.picked.size ? `Unpack ${c.picked.size.toLocaleString()} ${c.picked.size === 1 ? "file" : "files"}` : "Unpack all";

function drawList(c: Open) {
  const box = $maybe("#arclist"); if (!box) return;
  const d = c.inside;
  if (!d) { box.innerHTML = c.busy ? `<div class="small muted" role="status">Looking inside…</div>` : ""; return; }
  const add = can("add", dirOf(c.it.path));
  box.innerHTML = `<div class="small arcsum"><b>${d.count.toLocaleString()} ${d.count === 1 ? "file" : "files"}</b>${d.size != null ? ` · ${fmtBytes(d.size)}` : ""}${d.locked ? ` · ${icon("lock")} needs a password` : ""}</div>
    ${d.cut ? `<div class="small muted">The first ${d.files.length.toLocaleString()} are shown</div>` : ""}
    ${d.files.length > 12 ? `<input type="search" id="arcfilter" placeholder="Filter" aria-label="Filter the files inside" value="${esc(c.filter)}">` : ""}
    ${d.files.length ? `<div class="arcfiles">${d.files.map((f, i) => {
      const name = baseName(f.path), folder = f.path.slice(0, f.path.length - name.length);
      return `<div class="arcrow">${add ? `<label class="arctick"><input type="checkbox" class="ck" data-i="${i}" ${c.picked.has(i) ? "checked" : ""} aria-label="Unpack ${esc(f.path)}"></label>` : ""}<button class="arcname" data-act="arcFile" data-i="${i}"${f.locked ? ` aria-label="${esc(f.path)}, needs a password"` : ""}>${folder ? `<span class="muted">${esc(folder)}</span>` : ""}${esc(name)}</button><span class="muted arcsize"${f.locked ? ' title="Needs a password"' : ""}>${f.locked ? `${icon("lock")} ` : ""}${f.size != null ? fmtBytes(f.size) : ""}</span></div>`;
    }).join("")}</div>` : ""}
    ${add && d.count ? `<div class="arcfoot"><button data-act="arcUnpack" id="arcgo">${unpackLabel(c)}</button><div class="small muted">Goes into ${esc(dirOf(c.it.path) || "the top folder")}. The archive stays as it is.</div></div>` : ""}`;
  filterRows(c); holdUnpack(c);
}

function filterRows(c: Open) {
  const q = c.filter.trim().toLowerCase();
  $$("#arclist .arcrow").forEach((row, i) => { row.hidden = !!q && !(c.inside?.files[i]?.path.toLowerCase().includes(q) ?? false); });
}

function tick(c: Open, el: HTMLInputElement) {
  if (el.type !== "checkbox") return;
  const i = Number(el.dataset.i);
  if (el.checked) c.picked.add(i); else c.picked.delete(i);
  const go = $maybe("#arcgo"); if (go) go.textContent = unpackLabel(c);
}

/** Unpack waits while one is on its way for this file */
const holdUnpack = (c: Open) => { $$<HTMLButtonElement>("#pv [data-act=arcUnpack]").forEach(b => { b.disabled = c.busy || running(jobs.get(c.id)); }); };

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

async function openFile(c: Open, i: number) {
  const f = c.inside?.files[i]; if (!f) return;
  const name = baseName(f.path), look = lookOf(name);
  const again = async () => {
    const n = look ? ++c.viewing : c.viewing;
    toast(`Getting ${name}…`);
    const blob = await fileBytes(c.id, f.path, c.password, c.stop.signal);
    if (!mine(c)) return;
    c.ask = null; drawAsk(c);
    if (!look) { save(blob, name); return; }
    const text = look === "text" ? await blob.slice(0, TEXT_MAX).text() : "";
    if (!mine(c) || n !== c.viewing) return;      // another one was asked for since
    closeView(c);
    const type = look === "pdf" ? "application/pdf" : IMAGES[name.slice(name.lastIndexOf(".")).toLowerCase()];
    c.shown = { name, look, blob, text, url: look === "text" ? "" : URL.createObjectURL(new Blob([blob], { type: type ?? "application/octet-stream" })) };
    drawView(c); $maybe("#arcview")?.scrollIntoView({ block: "nearest" });
  };
  if (f.locked && c.password === undefined) askPassword(c, again, ""); else await attempt(c, again);
}

function drawView(c: Open) {
  const box = $maybe("#arcview"); if (!box) return;
  const v = c.shown;
  if (!v) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="arcview"><div class="row"><b class="grow small">${esc(v.name)}</b><button class="sm" data-act="arcSave">Save</button><button class="sm" data-act="arcCloseView">Close</button></div>
    ${v.look === "img" ? `<img src="${esc(v.url)}" alt="${esc(v.name)}">` : v.look === "pdf" ? `<iframe src="${esc(v.url)}" title="${esc(v.name)}"></iframe>` : `<pre></pre>${v.blob.size > TEXT_MAX ? `<div class="small muted">Only the first 1 MB is shown</div>` : ""}`}</div>`;
  if (v.look === "text") $("pre", box).textContent = v.text;
}

function closeView(c: Open) {
  if (c.shown?.url) URL.revokeObjectURL(c.shown.url);
  c.shown = null; drawView(c);
}

// Unpacking

async function unpack(c: Open, paths?: string[]) {
  if (c.busy || running(jobs.get(c.id))) return;
  c.busy = true; holdUnpack(c);
  try {
    const job = await api<UnpackJob>(`/api/items/${c.id}/unpack`, { method: "POST", body: { password: c.password, paths } });
    const t: Tracked = { job, paths, over: false };
    jobs.set(c.id, t);
    if (mine(c)) { c.ask = null; drawAsk(c); drawJob(c); $maybe("#arcjob")?.scrollIntoView({ block: "nearest" }); }
    void follow(t);
  } finally { c.busy = false; if (mine(c)) holdUnpack(c); }
}

async function follow(t: Tracked) {
  let failed = 0;
  while (running(t) && jobs.get(t.job.item_id) === t) {
    await new Promise(done => setTimeout(done, 1000));
    try { const job = await api<UnpackJob>(`/api/unpack/${encodeURIComponent(t.job.id)}`); if (!t.over) t.job = job; failed = 0; }
    catch { if (++failed >= 30) t.job = { ...t.job, state: "failed", password: false, error: "Nasby lost track of this unpacking. Look in the folder to see what's there." }; }
    if (cur && cur.id === t.job.item_id && mine(cur)) drawJob(cur);
  }
  if (jobs.get(t.job.item_id) === t) ended(t);
}

/** Said in the details when they're this file's, and in a line at the bottom of whatever page is open when they aren't */
function ended(t: Tracked) {
  if (t.over) return;
  t.over = true;
  const j = t.job, c = cur && cur.id === j.item_id && mine(cur) ? cur : null;
  if (c) {
    drawJob(c);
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

function drawJob(c: Open) {
  const text = $maybe("#arcjobtext"), bar = $maybe("#arcjob .arcbar"), buttons = $maybe("#arcjobdo"); if (!text || !bar || !buttons) return;
  const t = jobs.get(c.id), j = t?.job;
  holdUnpack(c);
  const on = running(t);
  bar.hidden = !on || !j?.total;
  if (on && j?.total) $("i", bar).style.width = `${Math.min(100, 100 * j.written / j.total)}%`;
  const say = !j ? "" : j.state === "waiting" ? "Waiting to unpack…" : j.state === "running" ? `Unpacking… ${fmtBytes(j.written)}${j.total ? ` of ${fmtBytes(j.total)}` : ""}`
    : j.state === "done" ? (j.path === null ? "Unpacked" : `${j.is_folder ? "Unpacked into" : "Unpacked:"} <b>${esc(baseName(j.path))}</b>`) + (j.left_out ? `. ${j.left_out === 1 ? "A link in it was" : `${j.left_out.toLocaleString()} links in it were`} left out.` : "")
    : j.state === "cancelled" ? "Unpacking was cancelled" : j.password ? "" : `<span class="err">${esc(j.error || "It couldn't be unpacked")}</span>`;
  if (text.innerHTML !== say) text.innerHTML = say;
  const kind = on ? "cancel" : j?.state === "done" && j.path !== null ? "show" : "";
  if (buttons.dataset.kind === kind) return;       // left alone, so the button keeps the focus while the numbers go up
  buttons.dataset.kind = kind;
  buttons.innerHTML = kind === "cancel" ? `<button class="sm" data-act="arcCancel">Cancel</button>`
    : kind === "show" && j?.path != null ? `<button class="sm" data-act="cd" data-path="${esc(j.is_folder ? j.path : dirOf(j.path))}">${icon("folder")} Show it</button>` : "";
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  arcLook: () => {
    const c = cur; if (!c || c.busy) return;
    if (c.inside || c.ask) { $maybe("#arcpwbox")?.focus(); $maybe("#pvarc")?.scrollIntoView({ block: "nearest" }); return; }
    void attempt(c, () => list(c));
  },
  arcUnpack: () => {
    const c = cur; if (!c) return;
    const files = c.inside?.files, paths = files && c.picked.size ? [...c.picked].sort((a, b) => a - b).flatMap(i => files[i]?.path ?? []) : undefined;
    void attempt(c, () => unpack(c, paths));
  },
  arcFile: el => { if (cur) void openFile(cur, Number(el.dataset.i)); },
  arcSave: () => { if (cur?.shown) save(cur.shown.blob, cur.shown.name); },
  arcCloseView: () => { if (cur) { cur.viewing++; closeView(cur); } },
  arcCancel: () => guard(async () => {
    const t = cur && jobs.get(cur.id); if (!t) return;
    const job = await api<UnpackJob>(`/api/unpack/${encodeURIComponent(t.job.id)}/cancel`, { method: "POST" });
    if (!t.over) t.job = job;
    if (cur && cur.id === job.item_id) drawJob(cur);
  }),
} satisfies Actions;
