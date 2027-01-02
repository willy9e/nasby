// System check (#/check): tries each part of Nasby for real, one after another, and says how to fix what doesn't work
// (selfcheck.py). What its page (pages/Check.svelte) asks of the NAS and says about it is here, and the run, which is one check
// after another and goes on when the page is drawn again.
import type { CheckRow, SelfCheck } from "./types";
import { api, copyText, errText, fmtDateTime, toast } from "./dom";
import { parseHash } from "./router";

export const SAY: Record<string, [label: string, mark: string]> = { ok: ["Works", "✓"], warn: ["Look at this", "!"], fail: ["Doesn't work", "×"], off: ["Not set up", "–"] };

// ---------------------------------------------------------------- the run
let d: SelfCheck | null = null, running = "", stop = false;
let shows: (key?: string) => void = () => {};

/** The key of the check that's under way, or "" */
export const busy = () => running;
/** Who to tell when a check begins or ends: with its key, or with none once what was asked for is over. Gives what ends that */
export function follow(tell: (key?: string) => void) {
  shows = tell;
  return () => { if (shows === tell) shows = () => {}; };
}

/** The checks with what the last run of each found */
export const loadCheck = () => api<SelfCheck>("/api/selfcheck");
/** What the page shows, handed over by it: a check that ends is written into this. Not by loadCheck, as an answer can come too late to be shown */
export const runOn = (shown: SelfCheck) => { d = shown; };

async function one(key: string) {
  if (!d) return;
  running = key; shows(key);
  let r: CheckRow;
  try { r = await api<CheckRow>(`/api/selfcheck/${key}`, { method: "POST" }); }
  catch (e) { const c = d.checks.find(x => x.key === key)!; r = { ...c, state: "fail", said: `The check couldn't finish: ${errText(e)}`, fix: "", link: "" }; }
  d.checks = d.checks.map(c => c.key === key ? r : c);
  running = ""; shows(key);
}

/** One row's Check or Again. Nothing while another is under way */
export async function checkOne(key: string) { if (!running) { await one(key); shows(); } }

/** Check everything. Pressed while a check is under way it's Stop: the run ends after that one. Leaving the page ends it too */
export async function checkAll() {
  if (running) { stop = true; toast("Stopping after this one"); return; }
  stop = false;
  for (const c of d?.checks ?? []) { if (stop || parseHash().route !== "check") break; await one(c.key); }
  shows();
}

// ---------------------------------------------------------------- compacting the database
export const askToCompact = () => api("/api/database/compact", { method: "POST" });

/** Says so once the compacting that was asked for is done, and checks the database again. Looked for every 5 seconds while this page
 *  is open, for 20 minutes */
export async function awaitCompacted() {
  toast("Compacting. This page says when it's done.", 6000);
  for (let i = 0; i < 240 && parseHash().route === "check"; i++) {
    await new Promise(done => setTimeout(done, 5000));
    const r = await api<{ running: boolean; last: { before: number; after: number } | null }>("/api/database").catch(() => null);      // no answer: it's busy with it
    if (r && !r.running) { if (r.last) toast(`Done: ${(r.last.before / 1e9).toFixed(1)} GB is now ${(r.last.after / 1e9).toFixed(1)} GB`, 8000); break; }
  }
  if (parseHash().route === "check" && !running) { await one("database"); shows(); }
}

// ---------------------------------------------------------------- what it says
/** The card at the top: where the run stands, or what the last one found. `running`: the key of the check under way, or "" */
export function summary(cs: CheckRow[], running: string): { title: string; more: string } {
  const n = (s: string) => cs.filter(c => c.state === s).length, done = cs.filter(c => c.state).length, last = cs.map(c => c.at ?? "").sort().pop();
  if (running) return { title: `Checking ${cs.findIndex(c => c.key === running) + 1} of ${cs.length}`, more: "The AI can take a minute if its model has to load." };
  if (!done) return { title: "Not run yet", more: "Takes about a minute. It sends one test alert, and changes nothing." };
  const bad = n("fail"), meh = n("warn");
  return {
    title: bad ? `${bad} thing${bad === 1 ? "" : "s"} ${bad === 1 ? "doesn't" : "don't"} work` : meh ? `Everything works, ${meh} thing${meh === 1 ? "" : "s"} to look at` : "Everything works",
    more: `${n("ok")} working${n("off") ? `, ${n("off")} not set up` : ""}${last ? ` · last checked ${fmtDateTime(last)}` : ""}`,
  };
}

/** Copy report */
export function copyReport(d: SelfCheck) {
  const text = [`Nasby ${d.version} system check`, navigator.userAgent, ...d.checks.map(c => `${(SAY[c.state ?? ""]?.[0] ?? "Not checked").padEnd(13)} ${c.name}: ${c.said}${c.seconds != null ? ` (${c.seconds}s)` : ""}`)].join("\n");
  void copyText(text, "Copied. It has no passwords or keys in it, but it may name other computers' addresses on your network.");
}
