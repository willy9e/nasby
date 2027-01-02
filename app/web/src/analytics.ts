// Analytics: how full the NAS is, what's using the space, its backups, and what Nasby sends and receives. What its page
// (pages/Analytics.svelte) asks of the NAS, and what it makes of the answers, is here
import type { Network, NetworkNow } from "./api-types";
import type { Analytics, FoundBackup, SqlNum } from "./types";
import type { BarRow } from "./ui/charts/chart";
import { KIND_LABEL, Refused, UI, api, errText, fmtBytes, fmtDate, toast } from "./dom";
import { hiddenPart } from "./prefs";

export const GROUP_SLOT: Record<string, number> = { "Your files": 1, "Photo library": 2, "Backups": 3, "Apps (Docker)": 4, "Recycle bin": 5, "System & other": 6 };

/** How long ago: a Unix time in seconds, or a date string */
export const ago = (t: number | string | null | undefined) => { if (!t) return "never"; const s = (Date.now() - (typeof t === "number" ? t * 1000 : new Date(t).getTime())) / 1000;
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : Math.round(s / 86400) === 1 ? "1 day ago" : `${Math.round(s / 86400)} days ago`; };

export const pct = (a: number, b: number) => b ? (a / b * 100) : 0;

export const BACKUP_ICON: Record<string, string> = { "Time Machine": "🕘", "Windows File History": "🪟", "Windows system image": "🪟", "iPhone / iPad": "📱", "Carbon Copy Cloner": "🧬", "Folder backup": "🗂️" };
/** What a scheduled backup's state is called, with its mark */
export const BACKUP_SAID: Record<NonNullable<FoundBackup["status"]>, [mark: string, word: string]> = { good: ["✓", "Up to date"], warning: ["!", "Getting old"], serious: ["✕", "Overdue"] };

/** The endings "Installers and disk images" counts (INSTALLER_EXT in analytics.py), so its link shows the files its number is of */
const INSTALLERS = ".dmg,.pkg,.exe,.msi,.iso,.appimage,.deb,.rpm";

// ---- the page's numbers

export interface AnalyticsPage {
  a: Analytics;
  /** The network card's numbers, asked beside the rest: done once they're in `net`, and true unless a later ask overtook it */
  network?: Promise<boolean> | null;
}

let numbersOnly = false;
/** Asks for the page's numbers once more, and not for the network's, which have their own way. `again` calls the load before it returns */
export function byItself(again: () => Promise<void>) {
  numbersOnly = true;
  try { return again(); } finally { numbersOnly = false; }
}

export async function loadAnalytics(): Promise<AnalyticsPage> {
  // Beside the rest and not before it: a card that has to wait doesn't hold the page up
  const network = !numbersOnly && !hiddenPart("analytics.hidden", "network") ? askNet() : null;
  return { a: await api<Analytics>("/api/analytics"), network };
}

export async function measureAgain() {
  await api("/api/analytics/scan", { method: "POST" });
  toast("Measuring the NAS in the background. This page updates when it's done.");
}

/** The whole disk in one bar: what was measured, what's in use without having been measured, and what the disk says is free */
export function diskParts(groups: { name: string; bytes: number }[], disk: { total: number; free: number; used: number }) {
  const parts = groups.filter(g => g.bytes > 0).map(g => ({ name: g.name, bytes: g.bytes, look: "s" + GROUP_SLOT[g.name] }));
  // The disk keeps a little for itself, so there's always some left over: that's no news under 1%. The room that it holds back for
  // the system (5% of it on many) is neither free nor used, and isn't in here
  const rest = disk.used - parts.reduce((t, g) => t + g.bytes, 0);
  if (rest > disk.total / 100) parts.push({ name: "Not measured", bytes: rest, look: "rest" });
  if (disk.free > 0) parts.push({ name: "Free", bytes: disk.free, look: "free" });
  return parts;
}

export function forecastSaid(fc: Analytics["forecast"]) {
  const days = fc.days_left;
  return {
    head: days != null
      ? `At this rate the NAS is full in about ${days.toLocaleString()} day${days === 1 ? "" : "s"}${fc.full_on ? ` (around ${fmtDate(fc.full_on + "T00:00:00")})` : ""}`
      : fc.per_day != null ? "The NAS isn't filling up noticeably" : "When will it be full?",
    more: (fc.per_day != null ? `Growing about ${fmtBytes(Math.max(0, fc.per_day))} a day, over the last ${fc.days} daily measurements.` : `Needs two weeks of daily measurements (${fc.days} so far).`)
      + (days != null && days < 60 ? " Time to free up space or add a drive: Clean up and Duplicates can help." : ""),
  };
}

const copiesOf = (extra: number) => `${extra.toLocaleString()} extra cop${extra === 1 ? "y" : "ies"}`;

/** The four numbers under the bar */
export function tiles(a: Analytics) {
  const c = a.index.cleanup, t = a.index.totals, v = a.volume;
  return [
    ["Indexed files", Number(t.files).toLocaleString(), fmtBytes(t.bytes)],
    ["Duplicates", fmtBytes(c.duplicates.bytes), copiesOf(Number(c.duplicates.files)), "#/dupes"],
    ["Recycle bin", v ? fmtBytes(v.recycle) : "–", v && v.recycle ? "See what's in it" : "deleted, not yet emptied", v && v.recycle ? "#/recycle" : ""],
    ["Backups", v ? String(v.backups.length) : "–", v && v.backups.length ? fmtBytes(v.backups.reduce((s: number, b) => s + b.bytes, 0)) : "none found"],
  ].map(([name, value, sub, href]) => ({ name, value, sub, href }));
}

/** Where space could be freed, the biggest first */
export function freeable(a: Analytics) {
  const c = a.index.cleanup, v = a.volume, extra = Number(c.duplicates.files);
  const all: [bytes: SqlNum, title: string, sub: string, href: string, cta: string][] = [
    [c.duplicates.bytes, "Duplicate files", `${copiesOf(extra)} of ${extra === 1 ? "a file" : "files"} you already have`, "#/dupes", "Review duplicates"],
    [v ? v.recycle : 0, "Recycle bin", "Files deleted over the network but still taking space", "#/recycle", "See what's in it"],
    [c.installers.bytes, "Installers and disk images", `${Number(c.installers.files).toLocaleString()} .dmg, .exe, .iso and similar files`, "#/search?sort=largest&ext=" + encodeURIComponent(INSTALLERS), "Show them"],
    [c.big_videos.bytes, "Large videos (over 1 GB)", `${Number(c.big_videos.files).toLocaleString()} videos`, "#/search?kind=video&size_min=1024&sort=largest", "Show them"],
    [c.old.bytes, "Not changed in 5+ years", `${Number(c.old.files).toLocaleString()} files: good candidates for an archive drive`, "", ""],
    [v ? v.thumb_cache : 0, "Thumbnail caches", "Made by the NAS's own apps; safe, rebuilt if removed", "", ""],
  ];
  return all.map(([bytes, title, sub, href, cta]) => ({ bytes: Number(bytes), title, sub, href, cta })).filter(r => r.bytes > 0).sort((x, y) => y.bytes - x.bytes);
}

/** What the charts are drawn from */
export function chartsOf(a: Analytics) {
  const ix = a.index, v = a.volume;
  const kinds: BarRow[] = ix.kinds.filter(k => Number(k.bytes) > 0).map(k => {
    const label = KIND_LABEL[k.kind ?? ""] || k.kind || "(none)";
    return { label, value: Number(k.bytes), text: fmtBytes(k.bytes), tip: `${label}: ${fmtBytes(k.bytes)} in ${Number(k.files).toLocaleString()} files`, href: `#/search?kind=${encodeURIComponent(k.kind ?? "")}` };
  });
  const exts: BarRow[] = ix.exts.map(e => ({ label: e.ext, value: Number(e.bytes), text: fmtBytes(e.bytes), tip: `${e.ext}: ${fmtBytes(e.bytes)} in ${Number(e.files).toLocaleString()} files` }));
  const volume = v ? v.folders.slice(0, 15) : null;
  const folders: BarRow[] = (volume || ix.subfolders).map(f => ({ label: f.path, value: Number(f.bytes), text: fmtBytes(f.bytes), tip: `${f.path}: ${fmtBytes(f.bytes)} · ${Number(f.files).toLocaleString()} files` }));
  const years = ix.years.map(y => ({ label: String(y.year), value: Number(y.bytes), tip: `${y.year}: ${fmtBytes(y.bytes)} in ${Number(y.files).toLocaleString()} files` }));
  const cameras: BarRow[] = ix.cameras.map(k => ({ label: k.camera || "Unknown", value: Number(k.files), text: Number(k.files).toLocaleString(), tip: `${k.camera}: ${Number(k.files).toLocaleString()} photos${Number(k.raw) ? ` (${Number(k.raw).toLocaleString()} RAW)` : ""}, ${fmtBytes(k.bytes)}` }));
  const history = ix.history.map(h => ({ x: new Date(h.day), y: Number(h.used) }));
  return { kinds, exts, folders, wholeNas: !!volume, years, cameras, history };
}

// ---- Network: what Nasby itself sends and receives (traffic.py). Its numbers are asked for apart from the rest of the page, so that
// one that can't be had says so on its own card only

export type Range = Network["range"];
export const NET_RANGES = [["day", "Day", "Hour"], ["week", "Week", "Day"], ["month", "Month", "Day"], ["year", "Year", "Month"]] as const;

export interface NetShown { range: Range; found: Network | null; why: string }
/** What the network card had last: kept while Nasby is open, so that it has its numbers at once when the page is opened again */
export const net: NetShown = { range: "week", found: null, why: "" };
let netAsked = 0;

/** A NAS that takes the request and never answers must not leave the card waiting */
const inTime = <T>(ms: number, answer: Promise<T>) => new Promise<T>((done, fail) => {
  const t = setTimeout(() => fail(new Error("The NAS didn't answer. Check the connection and try again.")), ms);
  answer.then(done, fail).finally(() => clearTimeout(t));
});

/** Asks for the numbers of a range (the one that's chosen, unless told another) and puts them in `net`. False when a later ask
 *  overtook this one: its answer is dropped. It never fails: what went wrong is in `net`, or said */
export async function askNet(range?: Range): Promise<boolean> {
  if (range) net.range = range;
  const ask = ++netAsked;
  try {
    const found = await inTime(20000, api<Network>(`/api/analytics/network?range=${net.range}`));
    if (ask !== netAsked) return false;
    net.found = found; net.why = "";
  } catch (e) {
    if (ask !== netAsked) return false;
    // The numbers that are here stay, and the choice says which range they're of. Not for an account that may no longer have them
    if (net.found && !(e instanceof Refused)) { if (net.found.range !== net.range) toast(errText(e)); net.range = net.found.range; }
    else { net.found = null; net.why = errText(e); }
  }
  return true;
}

/** What a point is called, by the NAS's clock, wherever it's read ("2027-01-01T14:00:00+01:00"). `full`: for what stands by itself */
export function pointName(t: string, range: Range, full = false) {
  const day = t.slice(0, 10), at = new Date(t.slice(0, 13) + ":00:00Z"), utc = { timeZone: "UTC" } as const;
  if (range === "day") return (full ? fmtDate(day) + ", " : "") + at.toLocaleTimeString(undefined, { ...utc, hour: "numeric", ...(full ? { minute: "2-digit" } : {}), ...(UI.clock === "auto" ? {} : { hour12: UI.clock === "12" }) });
  if (range === "year") return at.toLocaleDateString(undefined, { ...utc, month: "short", ...(full ? { year: "numeric" } : {}) });
  if (full) return fmtDate(day);
  return at.toLocaleDateString(undefined, range === "week" ? { ...utc, weekday: "short" } : { ...utc, month: "short", day: "numeric" });
}

/** The network card's chart: a column for each point with the reasons that have anything, where it went, and the same as a table */
export function netChart(n: Network) {
  const total = (r: { sent: number; received: number }) => r.sent + r.received;
  const drawn = n.reasons.filter(r => total(r) > 0);
  const sums = n.points.map(p => drawn.reduce((t, r) => t + (p.by[r.key] ?? 0), 0)), max = Math.max(1, ...sums);
  // Counted back from the latest, so the last label never runs into the one before it
  const every = Math.ceil(n.points.length / 7);
  return {
    legend: drawn.map(r => ({ key: r.key, label: r.label, bytes: total(r) })),
    columns: n.points.map((p, i) => {
      const parts = drawn.filter(r => (p.by[r.key] ?? 0) > 0), sum = sums[i] ?? 0;
      return {
        t: p.t, sum, height: sum / max * 100,
        tip: `${pointName(p.t, n.range, true)}: ${fmtBytes(sum)}${parts.length ? " · " + parts.map(r => `${r.label} ${fmtBytes(p.by[r.key])}`).join(", ") : ""}`,
        parts: parts.map(r => ({ key: r.key, grow: (p.by[r.key] ?? 0) / sum })),
        label: (n.points.length - 1 - i) % every === 0 ? pointName(p.t, n.range) : "",
      };
    }),
    places: [{ name: "At home", bytes: n.places.home, key: "home" }, { name: "Outside", bytes: n.places.outside, key: "outside" }],
    rows: drawn.length ? n.points.map((p, i) => [pointName(p.t, n.range, true), ...drawn.map(r => fmtBytes(p.by[r.key] ?? 0)), fmtBytes(sums[i])]) : null,
    cols: [NET_RANGES.find(r => r[0] === n.range)?.[2] ?? "When", ...drawn.map(r => r.label), "Total"],
  };
}

/** The speed, asked every 5 seconds and only while somebody can see it: the card on the screen, the tab in front. Gives what ends it */
export function watchSpeed(card: Element, say: (speed: NetworkNow | null) => void) {
  let timer: ReturnType<typeof setTimeout> | undefined, asking = false, onScreen = false, over = false;
  const ask = async () => {
    clearTimeout(timer);
    if (over || asking || !onScreen || document.hidden) return;
    asking = true;
    let speed: NetworkNow | null = null;
    try { speed = await inTime(10000, api<NetworkNow>("/api/analytics/network/now")); }
    catch { /* shown as "—", and asked again */ }
    asking = false;
    if (over) return;
    say(speed);
    clearTimeout(timer);
    timer = setTimeout(ask, 5000);
  };
  const seen = new IntersectionObserver(found => { onScreen = !!found[found.length - 1]?.isIntersecting; void ask(); });
  seen.observe(card);
  const shown = () => { if (document.hidden) clearTimeout(timer); else void ask(); };
  document.addEventListener("visibilitychange", shown);
  return () => { over = true; clearTimeout(timer); seen.disconnect(); document.removeEventListener("visibilitychange", shown); };
}
