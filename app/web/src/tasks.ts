// Tasks: what Nasby is doing right now, what's waiting and why, and the CPU and memory it uses
// (tasks.py). The sidebar's card shows the short version and opens this page.
import type { Actions, Task, Tasks, TasksNow } from "./types";
import { $, $$, $maybe, api, esc, fmtBytes, fmtDateTime, guard, howFix, icon, stateChip, toast } from "./dom";
import { parseHash, runsIt } from "./router";
import { view } from "./state";

const n = (x: number) => x.toLocaleString();
const pct = (x: number | null) => x == null ? "" : `${x < 10 ? x.toFixed(1).replace(/\.0$/, "") : Math.round(x)}%`;
let last: TasksNow | null = null;

// ---------------------------------------------------------------- the sidebar's line
/** The row in the sidebar's bottom card (drawn with what's known; refreshTasks() keeps it current) */
export function tasksRowHTML(): string {
  const d = last, j = d?.jobs[0], more = (d?.jobs.length ?? 0) - 1;
  const use = d && (d.cpu != null || d.mem != null) ? `<span class="muted">${[d.cpu != null ? `CPU ${pct(d.cpu)}` : "", d.mem != null ? fmtBytes(d.mem) : ""].filter(Boolean).join(" · ")}</span>` : "";
  return `<a class="sfbk sftask" id="sftask" href="#/tasks" title="What Nasby is working on">${icon(j ? "spin" : "check")}
    <span class="sftxt"><span class="ellip">${j ? `${esc(j.name)}${j.left ? ` <span class="muted">${n(j.left)} left</span>` : more > 0 ? ` <span class="muted">+${more} more</span>` : ""}` : d ? "Nothing running" : "Tasks"}</span>${use}</span></a>`;
}

/** Keeps the sidebar's line current, while this tab is on screen */
export async function refreshTasks() {
  if (document.hidden || !runsIt() || !$maybe("#sftask")) return;
  last = await api<TasksNow>("/api/tasks/now").catch(() => last);
  const el = $maybe("#sftask"); if (el) { el.outerHTML = tasksRowHTML(); $maybe("#sftask")?.classList.toggle("busy", !!last?.jobs.length); }
}

// ---------------------------------------------------------------- the page
const howLong = (s: number) => s < 90 ? "about a minute" : s < 5400 ? `about ${Math.round(s / 60)} minutes` : s < 172800 ? `about ${Math.round(s / 3600)} hours` : `about ${Math.round(s / 86400)} days`;

/** Jobs that are one long run, not a count of files */
const ONCE = new Set(["scan", "measure", "backup", "update", "import", "cloud", "offsite"]);

function row(t: Task): string {
  const bits = [
    t.left ? `<b>${n(t.left)}</b> waiting` : "",
    t.progress ? `${n(t.progress[0])} of ${n(t.progress[1])}` : "",
    ONCE.has(t.key) ? "" : t.hour ? `${n(t.hour)} done in the last hour` : t.day ? `${n(t.day)} done in the last day` : "",
    t.eta ? `${howLong(t.eta)} left at this pace` : "",
    t.state !== "running" && t.last ? `last ${fmtDateTime(t.last)}` : "",
  ].filter(Boolean).join(" · ");
  return `<div class="taskrow ${t.state}"><span class="tico">${icon(t.icon)}</span><div class="grow" style="min-width:0">
      <div class="row"><b>${esc(t.name)}</b>${t.state === "failed" ? stateChip("warn", "Failed") : t.state === "paused" ? stateChip("off", "Paused") : ""}</div>
      <div class="small muted">${t.state === "running" && t.detail ? `<span class="ellip" title="${esc(t.detail)}">${esc(t.detail)}</span>` : esc(t.why || t.what)}</div>
      ${bits ? `<div class="small">${bits}</div>` : ""}
      ${t.progress && t.progress[1] ? `<span class="sfbar"><i style="width:${Math.min(100, t.progress[0] / t.progress[1] * 100).toFixed(1)}%"></i></span>` : ""}</div>
    ${t.mode ? `<select class="tmode" data-job="${t.key}" aria-label="When ${esc(t.name)} runs">${[["auto", "Any time"], ["night", "At night"], ["off", "Paused"]].map(([v, l]) => `<option value="${v}" ${v === t.mode ? "selected" : ""}>${l}</option>`).join("")}</select>` : ""}
    ${t.key === "scan" && t.state !== "running" ? `<button class="sm" data-act="taskScan">Scan now</button>` : t.key === "backup" && t.state !== "running" ? `<button class="sm" data-act="taskBackup">Back up now</button>` : ""}</div>`;
}

/** All of the NAS's memory as one bar, and every part in the list under it. fillBar() draws the bar once its width is known. */
function partsHTML(d: Tasks): string {
  if (!d.containers.length) return "";
  const used = d.mem ?? d.containers.reduce((t, c) => t + (c.mem ?? 0), 0), whole = d.mem_total || 0;
  const looks = lookOf(d);
  return `<h3>CPU and memory by part</h3><div class="card taskbox">
    <div class="row"><span class="grow"><b>${fmtBytes(used)}</b> <span class="muted">${whole ? `of ${fmtBytes(whole)}, by Nasby` : "used by Nasby"}</span></span>${whole ? `<span class="muted">${pct(used / whole * 100)}</span>` : ""}</div>
    <div class="segbar" role="img"></div>
    <div class="memlist small">${d.containers.map((c, i) => `<div class="row"><b class="sw ${looks[i]}"></b><span class="grow">${esc(c.name)}</span><span class="tnum">${c.mem != null ? fmtBytes(c.mem) : "–"}</span><span class="tnum muted">${c.cpu != null ? pct(c.cpu) + " CPU" : "–"}</span></div>`).join("")}</div>
    <div class="small muted">${whole ? "The whole bar is this NAS's memory. The gray end is free or used by other things." : "The whole bar is the memory Nasby uses."} CPU is per core: 100% is one core fully busy. Parts that don't report themselves are up to a minute old.</div></div>`;
}

/** Each part's color: the five biggest have their own (the server sends the biggest first), the others are gray */
const lookOf = (d: Tasks) => d.containers.map((c, i) => !c.mem ? "" : i < 5 ? `s${i + 1}` : "rest");

/** Nasby's share of the bar is its true width, at least 3 px. Its parts are drawn inside that, or where they're too
    thin to tell apart it's one plain piece, and the list has no color marks. In percent, so a resize keeps the shares. */
function fillBar(d: Tasks) {
  const bar = $maybe(".taskbox .segbar"); if (!bar) return;
  const sum = d.containers.reduce((t, c) => t + (c.mem ?? 0), 0), used = d.mem ?? sum, whole = d.mem_total || 0, wide = bar.clientWidth;
  const looks = lookOf(d);
  const slices = d.containers.map((c, i) => ({ name: c.name, mem: c.mem ?? 0, look: looks[i] })).filter(x => x.look?.startsWith("s"));
  const small = d.containers.filter((_, i) => looks[i] === "rest");
  if (small.length) slices.push({ name: "Smaller parts", mem: small.reduce((t, c) => t + (c.mem ?? 0), 0), look: "rest" });
  bar.setAttribute("aria-label", `Memory by part: ${slices.map(x => `${x.name} ${fmtBytes(x.mem)}`).join(", ")}`);
  const own = whole ? Math.min(wide, Math.max(3, wide * used / whole)) : wide, gaps = 2 * (slices.length - 1);
  const plain = slices.length * 3 + gaps > own;
  // Each its share of the room between the gaps, never under 3 px; what the thin ones gain comes off the others
  const room = own - gaps, raw = slices.map(x => Math.max(3, room * x.mem / sum));
  const over = raw.reduce((t, w) => t + w, 0) - room, spare = raw.reduce((t, w) => t + w - 3, 0);
  const px = over > 0 && spare > 0 ? raw.map(w => w - (w - 3) * Math.min(1, over / spare)) : raw;
  const piece = (w: number, look: string, title: string, more = "") => `<i class="${look}" style="flex:0 0 ${w / wide * 100}%${more}" title="${esc(title)}"></i>`;
  bar.innerHTML = (!slices.length ? "" : plain ? piece(own, "", `Nasby: ${fmtBytes(used)}`, ";background:var(--fill)")
    : slices.map((x, i) => piece(px[i] ?? 0, x.look ?? "", `${x.name}: ${fmtBytes(x.mem)}`)).join(""))
    + (wide - own > 2 ? `<i class="free" style="flex:1;min-width:0" title="Free, or used by other things"></i>` : "");
  if (plain) $$(".taskbox .memlist .sw").forEach(x => x.remove());
}

const hour = (h: number) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric" });
const share = (v: number) => v === 100 ? "the whole processor" : `${v}% of the processor`;
/** The memory in the size people know: the system's own figure is a little under it. */
const usualGB = (bytes: number) => [1, 2, 3, 4, 6, 8, 10, 12, 16, 18, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256, 512].find(gb => gb >= bytes / 2 ** 30) ?? Math.ceil(bytes / 2 ** 30);
/** The line under "May use": what Automatic made of this NAS, or what it would. */
function automaticHTML(d: Tasks) {
  const c = d.control, nas = `this NAS, ${d.cores} ${d.cores === 1 ? "core" : "cores"}${d.mem_total ? ` and ${usualGB(d.mem_total)} GB` : ""}`;
  return `<div class="small muted tcown">${c.cpu_auto ? `Set for ${nas}: reads ${c.files === 1 ? "one file at a time" : `${c.files} files at once`}.`
    : `You chose ${share(c.cpu)}. For ${nas}, Nasby would take ${share(c.cpu_fit)}. <button data-act="taskAuto">Use Automatic</button>`}</div>`;
}
function controlHTML(d: Tasks) {
  const c = d.control, hrs = (v: number, id: string) => `<select id="${id}" aria-label="Hour">${Array.from({ length: 24 }, (_, h) => `<option value="${h}" ${h === v ? "selected" : ""}>${hour(h)}</option>`).join("")}</select>`;
  const until = c.paused_until && c.paused_until * 1000 < Date.now() + 30 * 864e5 ? ` until ${fmtDateTime(new Date(c.paused_until * 1000))}` : "";
  return `<div class="card taskctl">${c.paused ? `<div class="row wrap"><b class="grow">${icon("pause")} Background work is paused${until}</b><button class="primary sm" data-act="taskPause" data-v="0">Carry on now</button></div>
      <div class="small muted">New files are still found, and backups and email still run.</div>`
    : `<div class="row wrap"><span class="grow">Background work</span><button class="sm" data-act="taskPause" data-v="60">Pause for an hour</button><button class="sm" data-act="taskPause" data-v="morning">Until morning</button><button class="sm" data-act="taskPause" data-v="on">Until I say</button></div>`}
    <div class="row wrap tctl2"><label>Runs <select id="tcNight"><option value="">at any hour</option><option value="1" ${c.night_all ? "selected" : ""}>only at night</option></select></label>
      <label>Night is ${hrs(c.night[0], "tcA")} to ${hrs(c.night[1], "tcB")}</label>
      <label>May use <select id="tcCpu"><option value="auto" ${c.cpu_auto ? "selected" : ""}>Automatic: ${share(c.cpu_fit)}</option>${[25, 50, 75, 100].map(v => `<option value="${v}" ${!c.cpu_auto && v === c.cpu ? "selected" : ""}>${share(v)}</option>`).join("")}</select></label></div>
    ${automaticHTML(d)}</div>`;
}
const control = (b: Record<string, unknown>) => guard(async () => { await api("/api/tasks/control", { method: "PUT", body: b }); await viewTasks(); });

export async function viewTasks() {
  const d = await api<Tasks>("/api/tasks");
  if (parseHash().route !== "tasks") return;            // went elsewhere while it loaded
  const by = (...s: string[]) => d.tasks.filter(t => s.includes(t.state));
  const run = by("running"), wait = by("waiting", "paused", "failed"), idle = by("idle").filter(t => t.key !== "update"), off = by("off");
  const card = (title: string, list: Task[], none = "") => list.length || none ? `<h3>${title}</h3><div class="card tasklist">${list.length ? list.map(row).join("") : `<div class="muted small" style="padding:12px 14px">${none}</div>`}</div>` : "";
  const fixOpen = $maybe<HTMLDetailsElement>("#wfix")?.open;          // the page redraws every few seconds
  view().innerHTML = `<div class="toolbar phead"><h2>Tasks</h2><span class="muted count">Updates by itself</span></div>
    ${d.worker_ok ? "" : `<div class="note">${stateChip("warn", "needs attention")} The part that does the background work hasn't answered for a while. It may just be restarting.${howFix('If this stays, check the background worker on <a href="#/apps">Apps</a>.', "wfix")}</div>`}
    ${d.ai_ok ? "" : `<div class="note">The AI isn't answering, so reading new files is waiting. Everything else carries on, and Nasby looks for it again every minute. See <a href="#/ai">AI</a>.</div>`}
    <div class="stats tasknums"><div class="stat"><div class="small muted">CPU</div><div class="v">${pct(d.cpu) || "–"}</div><div class="small muted">of this NAS's ${d.cores} cores, by Nasby</div></div>
      <div class="stat"><div class="small muted">Memory</div><div class="v">${d.mem != null ? fmtBytes(d.mem) : "–"}</div><div class="small muted">${d.mem_total ? `of ${fmtBytes(d.mem_total)}, by Nasby` : "used by Nasby"}</div></div>
      <div class="stat"><div class="small muted">Running</div><div class="v">${run.length}</div><div class="small muted">${wait.length} waiting</div></div>
      ${d.errors ? `<div class="stat"><div class="small muted">Couldn't be read</div><div class="v">${n(d.errors)}</div><div class="small"><a href="#/status">See which files</a></div></div>` : ""}</div>
    ${controlHTML(d)}
    ${card("Working on now", run, "Nothing right now. Nasby looks for new files on its own.")}
    ${card("Waiting", wait)}
    ${partsHTML(d)}
    ${card("Done for now", idle)}
    ${off.length ? `<p class="small muted">Turned off or not set up: ${off.map(t => esc(t.name)).join(", ")}.</p>` : ""}`;
  fillBar(d);
  if (fixOpen) { const x = $maybe<HTMLDetailsElement>("#wfix"); if (x) x.open = true; }
  $$<HTMLSelectElement>(".tmode").forEach(x => { x.onchange = () => control({ jobs: { [x.dataset.job ?? ""]: x.value } }); });
  $<HTMLSelectElement>("#tcNight").onchange = e => control({ night_all: !!(e.target as HTMLSelectElement).value });
  $("#tcA").onchange = $("#tcB").onchange = () => control({ night: [Number($<HTMLSelectElement>("#tcA").value), Number($<HTMLSelectElement>("#tcB").value)] });
  $<HTMLSelectElement>("#tcCpu").onchange = e => { const v = (e.target as HTMLSelectElement).value; control({ cpu: v === "auto" ? v : Number(v) }); };
  clearTimeout(timer);
  const again = () => { if (parseHash().route !== "tasks") return; if (document.hidden || document.activeElement?.tagName === "SELECT") { timer = setTimeout(again, 4000); return; } viewTasks().catch(() => { timer = setTimeout(again, 15000); }); };
  timer = setTimeout(again, 4000);
}
let timer: ReturnType<typeof setTimeout> | undefined;

export const actions = {
  taskAuto: () => control({ cpu: "auto" }),
  taskPause: el => control({ pause: /^\d+$/.test(el.dataset.v ?? "") ? Number(el.dataset.v) : el.dataset.v }),
  taskScan: () => guard(async () => { await api("/api/scan", { method: "POST" }); toast("Asked for a scan; it starts within a minute"); }),
  taskBackup: () => guard(async () => { await api("/api/backups/run", { method: "POST" }); toast("Asked for a backup; it takes a minute or so"); }),
} satisfies Actions;
