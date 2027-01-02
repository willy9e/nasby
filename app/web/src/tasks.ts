// Tasks: what Nasby is doing right now, what's waiting and why, and the CPU and memory it uses (tasks.py). What the page
// (pages/Tasks.svelte) asks of the NAS and works out, and the sidebar's card: it shows the short version and opens the page.
import type { Task, Tasks, TasksNow } from "./types";
import { $maybe, api, esc, fmtBytes, fmtDateTime, icon, toast } from "./dom";
import { runsIt } from "./router";

export const n = (x: number) => x.toLocaleString();
export const pct = (x: number | null) => x == null ? "" : `${x < 10 ? x.toFixed(1).replace(/\.0$/, "") : Math.round(x)}%`;
let last: TasksNow | null = null;

// ---------------------------------------------------------------- the sidebar's line
/** What's in the row: the job that's running, and what Nasby uses */
function rowInside(): string {
  const d = last, j = d?.jobs[0], more = (d?.jobs.length ?? 0) - 1;
  const use = d && (d.cpu != null || d.mem != null) ? `<span class="muted">${[d.cpu != null ? `CPU ${pct(d.cpu)}` : "", d.mem != null ? fmtBytes(d.mem) : ""].filter(Boolean).join(" · ")}</span>` : "";
  return `${icon(j ? "spin" : "check")}
    <span class="sftxt"><span class="ellip">${j ? `${esc(j.name)}${j.left ? ` <span class="muted">${n(j.left)} left</span>` : more > 0 ? ` <span class="muted">+${more} more</span>` : ""}` : d ? "Nothing running" : "Tasks"}</span>${use}</span>`;
}

/** The row in the sidebar's bottom card (drawn with what's known; refreshTasks() keeps it current) */
export const tasksRowHTML = (): string => `<a class="sfbk sftask" id="sftask" href="#/tasks" title="What Nasby is working on">${rowInside()}</a>`;

/** Keeps the sidebar's line current, while this tab is on screen. The row stays the one it was: only what's in it is written anew,
 *  so a keyboard that's on it stays there */
export async function refreshTasks() {
  if (document.hidden || !runsIt() || !$maybe("#sftask")) return;
  last = await api<TasksNow>("/api/tasks/now").catch(() => last);
  const el = $maybe("#sftask"); if (!el) return;
  el.innerHTML = rowInside();
  el.classList.toggle("busy", !!last?.jobs.length);
}

// ---------------------------------------------------------------- the page
export const loadTasks = () => api<Tasks>("/api/tasks");

/** Pausing, the night hours, one job's own setting or the share of the processor */
export const setControl = (body: Record<string, unknown>) => api("/api/tasks/control", { method: "PUT", body });
export async function scanNow() { await api("/api/scan", { method: "POST" }); toast("Asked for a scan; it starts within a minute"); }
export async function backupNow() { await api("/api/backups/run", { method: "POST" }); toast("Asked for a backup; it takes a minute or so"); }

const howLong = (s: number) => s < 90 ? "about a minute" : s < 5400 ? `about ${Math.round(s / 60)} minutes` : s < 172800 ? `about ${Math.round(s / 3600)} hours` : `about ${Math.round(s / 86400)} days`;

/** Jobs that are one long run, not a count of files */
const ONCE = new Set(["scan", "measure", "backup", "update", "import", "cloud", "offsite"]);

/** What a job's row says about how far it is, after how many are waiting */
export const progressWords = (t: Task): string[] => [
  t.progress ? `${n(t.progress[0])} of ${n(t.progress[1])}` : "",
  ONCE.has(t.key) ? "" : t.hour ? `${n(t.hour)} done in the last hour` : t.day ? `${n(t.day)} done in the last day` : "",
  t.eta ? `${howLong(t.eta)} left at this pace` : "",
  t.state !== "running" && t.last ? `last ${fmtDateTime(t.last)}` : "",
].filter(Boolean);

export const HOURS = Array.from({ length: 24 }, (_, h) => h);
export const hour = (h: number) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric" });
export const SHARES = [25, 50, 75, 100];
export const share = (v: number) => v === 100 ? "the whole processor" : `${v}% of the processor`;
/** The memory in the size people know: the system's own figure is a little under it. */
export const usualGB = (bytes: number) => [1, 2, 3, 4, 6, 8, 10, 12, 16, 18, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256, 512].find(gb => gb >= bytes / 2 ** 30) ?? Math.ceil(bytes / 2 ** 30);
/** Till when the work is paused, where that's a time somebody would wait for ("Until I say" is ten years) */
export const pausedUntil = (at: number | null) => at && at * 1000 < Date.now() + 30 * 864e5 ? ` until ${fmtDateTime(new Date(at * 1000))}` : "";

/** Each part's color: the five biggest have their own (the server sends the biggest first), the others are gray */
export const lookOf = (d: Tasks) => d.containers.map((c, i) => !c.mem ? "" : i < 5 ? `s${i + 1}` : "rest");

/** All of the NAS's memory as one bar, `wide` points wide. Nasby's share of it is its true width, at least 3 px. Its parts are drawn
    inside that, or where they're too thin to tell apart it's one `plain` piece, and the list under it has no color marks. In percent,
    so a resize keeps the shares. */
export function memoryBar(d: Tasks, wide: number) {
  const sum = d.containers.reduce((t, c) => t + (c.mem ?? 0), 0), used = d.mem ?? sum, whole = d.mem_total || 0;
  const looks = lookOf(d);
  const slices = d.containers.map((c, i) => ({ name: c.name, mem: c.mem ?? 0, look: looks[i] ?? "" })).filter(x => x.look.startsWith("s"));
  const small = d.containers.filter((_, i) => looks[i] === "rest");
  if (small.length) slices.push({ name: "Smaller parts", mem: small.reduce((t, c) => t + (c.mem ?? 0), 0), look: "rest" });
  const label = `Memory by part: ${slices.map(x => `${x.name} ${fmtBytes(x.mem)}`).join(", ")}`;
  const own = whole ? Math.min(wide, Math.max(3, wide * used / whole)) : wide, gaps = 2 * (slices.length - 1);
  const plain = slices.length * 3 + gaps > own;
  // Each its share of the room between the gaps, never under 3 px; what the thin ones gain comes off the others
  const room = own - gaps, raw = slices.map(x => Math.max(3, room * x.mem / sum));
  const over = raw.reduce((t, w) => t + w, 0) - room, spare = raw.reduce((t, w) => t + w - 3, 0);
  const px = over > 0 && spare > 0 ? raw.map(w => w - (w - 3) * Math.min(1, over / spare)) : raw;
  const piece = (w: number, look: string, title: string, more = "") => ({ look, style: `flex:0 0 ${w / wide * 100}%${more}`, title });
  const pieces = !slices.length ? [] : plain ? [piece(own, "", `Nasby: ${fmtBytes(used)}`, ";background:var(--fill)")]
    : slices.map((x, i) => piece(px[i] ?? 0, x.look, `${x.name}: ${fmtBytes(x.mem)}`));
  return { label, pieces, plain, free: wide - own > 2 };
}
