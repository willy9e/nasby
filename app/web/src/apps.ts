// Apps: the Docker containers on the NAS (Nasby's own, Immich, Tailscale...). What its page (pages/Apps.svelte) asks of the NAS,
// and how it says what comes back
import type { App, AppLog, Apps } from "./types";
import { api } from "./dom";
import { pref } from "./prefs";

export const loadApps = () => api<Apps>("/api/apps");
export const refreshApps = () => api("/api/apps/refresh", { method: "POST" });
export const restartApp = (name: string) => api(`/api/apps/${encodeURIComponent(name)}/restart`, { method: "POST" });

const logsOf = (name: string) => `/api/apps/${encodeURIComponent(name)}/logs`;
export const askForLog = (name: string) => api(logsOf(name), { method: "POST" });

/** The log that was asked for, once the updater has fetched it: looked for every 1.5 seconds, for half a minute. null once it isn't
 *  `wanted` any more (closed, another one asked for, the page left), and nothing more is asked of the NAS then */
export async function awaitLog(name: string, wanted: () => boolean): Promise<string | null> {
  for (let i = 0; i < 20; i++) {
    await new Promise(r => setTimeout(r, 1500));
    if (!wanted()) return null;
    const l = await api<AppLog>(logsOf(name));
    if (l.ready) return l.text || "(empty)";
  }
  return "The log didn't arrive. Is the updater service running?";
}

/** The apps as the page lists them, under their headings: the pinned ones first, then by compose project or all together, as the
 *  options say. What the options hide isn't in it */
export function appGroups(d: Apps): [string, App[]][] {
  const pins = pref("apps.pins").map(x => x.toLowerCase());
  const pinned = (a: App) => pins.includes(a.name.toLowerCase()) || pins.includes((a.service || "").toLowerCase());
  const list = d.apps.filter(a => !(pref("apps.hide_stopped") && a.state !== "running" && !d.problems.includes(a.name)) && !(pref("apps.hide_nasby") && a.built_here && /nasby/i.test(a.project + a.name)));
  const groups = new Map<string, App[]>();
  if (list.some(pinned)) groups.set("Pinned", list.filter(pinned));
  for (const a of list.filter(a => !pinned(a))) { const g = pref("apps.group") ? a.project || "Other" : "All apps"; groups.set(g, [...(groups.get(g) ?? []), a]); }
  return [...groups];
}

/** An app's state in words, and the classes of its chip */
export function appState(a: App): { look: string; text: string } {
  if (a.state === "running" && a.health === "unhealthy") return { look: "chip due over", text: "Unhealthy" };
  if (a.state === "running" && a.health === "starting") return { look: "chip due soon", text: "Starting" };
  if (a.state === "running") return { look: "chip", text: "Running" };
  if (a.state === "restarting") return { look: "chip due over", text: "Restarting over and over" };
  if (a.state === "exited") return { look: `chip ${a.exit_code ? "due over" : "lock"}`, text: a.exit_code ? `Stopped (error ${a.exit_code})` : "Stopped" };
  return { look: "chip lock", text: a.state };
}

export const ago = (s: number | null) => s == null ? "" : s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} days`;

/** Docker's "3.953MiB" as "4 MB", the way sizes are written everywhere else */
export function memory(m: string | null) {
  const x = m?.match(/^([\d.]+)\s*([KMGT]?)i?B$/i);
  if (!x) return m ?? "";
  const n = Number(x[1]), u = (x[2] ?? "").toUpperCase();
  return u === "K" || !u ? "under 1 MB" : `${u === "M" ? Math.round(n) : n.toFixed(1)} ${u}B`;
}

/** The image's name without the 64-character fingerprint some carry (it's in the tooltip) */
export const imageName = (s: string) => s.replace(/@sha256:[0-9a-f]+$/, "");
