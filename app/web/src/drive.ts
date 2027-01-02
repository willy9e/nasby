// One drive in full (Status → click a drive): what its page (pages/Drives.svelte) asks of the NAS, and what it works out
// from the answer
import type { DriveDay, DriveDetail } from "./types";
import { api, fmtDate, localDay, toast } from "./dom";
import { go } from "./router";

/** What a drive's health is called, and the colour of the chip that says it */
export const ST: Record<string, [words: string, look: string]> = { ok: ["Healthy", ""], warn: ["Needs attention", "due soon"], fail: ["Failing", "due over"], unknown: ["No health data", "lock"] };

export const days = (h: number | null) => h == null ? "–" : h >= 24 * 365 ? `${(h / 24 / 365).toFixed(1)} years` : `${Math.round(h / 24).toLocaleString()} days`;

type Reading = Exclude<keyof DriveDay, "day">;
const W = 520, H = 70;

/** The points of a small line chart of one reading over the days recorded, and what it says about them. None for one day. */
function spark(rows: DriveDay[], k: Reading, label: string, unit = "") {
  const pts = rows.flatMap(r => { const v = r[k]; return typeof v === "number" ? [{ day: r.day, v }] : []; });
  if (pts.length < 2) return [];
  const vals = pts.map(p => p.v), lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  return [{ label, size: `0 0 ${W} ${H}`, range: `${fmtDate(pts[0].day + "T12:00:00")} – now · ${lo.toLocaleString()}${unit} to ${hi.toLocaleString()}${unit}`,
    points: vals.map((v, i) => `${(i / (vals.length - 1) * W).toFixed(1)},${(H - 6 - (v - lo) / span * (H - 12)).toFixed(1)}`).join(" ") }];
}

/** The charts that are worth showing: the temperature, and of the rest those that ever were anything */
export const charts = (h: DriveDay[]) => [...spark(h, "temp", "Temperature", "°C"),
  ...(h.some(x => x.reallocated) ? spark(h, "reallocated", "Reallocated sectors") : []),
  ...(h.some(x => x.pending) ? spark(h, "pending", "Sectors waiting to be reallocated") : []),
  ...(h.some(x => x.wear != null) ? spark(h, "wear", "Rated life used", "%") : [])];

const WATCHED = { "Reallocated sectors": "reallocated", "Sectors waiting to be reallocated": "pending", "Unreadable sectors": "uncorrectable", "Uncorrectable errors": "uncorrectable" } as const;

/** How one of the things to look at changed over the last 30 days of history: null where that isn't known */
export function trend(rows: DriveDay[], name: string) {
  if (!(name in WATCHED)) return null;
  const k = WATCHED[name as keyof typeof WATCHED];
  const back = localDay(new Date(Date.now() - 30 * 864e5));
  const old = rows.find(r => r.day >= back && r[k] != null), now = rows[rows.length - 1];
  if (!old || !now || now[k] == null || old.day === now.day) return null;
  const dlt = Number(now[k]) - Number(old[k]), since = `since ${fmtDate(old.day + "T12:00:00")}`;
  return dlt > 0 ? { look: "chip due over", words: `up ${dlt.toLocaleString()} ${since}` } : { look: "chip", words: `no change ${since}` };
}

/** The drive in the address. Without one they're all listed on Status: it goes there, and this page never comes, so that the
 *  one before stays to be seen until Status has its answers */
export function loadDrive(_params: unknown, key: string) {
  if (!key) { go("status"); return new Promise<never>(() => {}); }
  return api<DriveDetail>(`/api/drives/${encodeURIComponent(key)}`);
}

export async function selfTest(key: string) {
  await api(`/api/drives/${encodeURIComponent(key)}/test`, { method: "POST" });
  toast("Self-test started. The result shows here in a few minutes.", 4000);
}
