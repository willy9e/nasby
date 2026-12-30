// What this browser kept under the names from before Nasby was called Nasby ("onenas", up to 0.39.0; "hub" before 0.1.0).
// It's carried over to the new names and the old ones are removed. The one file of the web app that knows them.
// It uses nothing else of the app: theme-early.ts runs it before the page paints.

/** Nasby's own containers by their project and name: onenas is an install from before 0.40.0. */
export const OURS = /nasby|onenas/i;

const PREFIXES = ["onenas.", "hub."];                    // the newer one first: where both have a key, its value counts
const OUT = "onenas-signed-out";
const CACHES: [string, string][] = [["onenas-offline", "nasby-offline"], ["onenas-pages-v1", "nasby-pages-v1"]];
const LIST = "/offline/list.json";                       // the list of kept files (offline.ts)

/** Set while this browser still has to forget: somebody signed out on a page from before that was still open (signed-out.ts). */
export const FORGET = "nasby-forget";

/** When such a page last signed out, if it has since this was carried over. */
export const oldSignedOut = () => localStorage.getItem(OUT);

/** A page from before that's still open learns of a sign-out here by the old name only. What's written for it is noted,
 *  so that it isn't taken for a sign-out of its own. */
export function tellOld(now: string): void {
  try { localStorage.setItem("nasby-told", now); localStorage.setItem(OUT, now); } catch { /* storage is blocked */ }
}

/** Everything in the browser's own storage, under its new name. A choice that's already there under the new name stays. */
export function carryStorage(): void {
  try {
    for (const s of [localStorage, sessionStorage]) for (const from of PREFIXES) {
      const keys = Array.from({ length: s.length }, (_, i) => s.key(i)).filter((k): k is string => !!k && k.startsWith(from));
      for (const k of keys) {
        const to = "nasby." + k.slice(from.length), v = s.getItem(k);
        s.removeItem(k);                                 // first: a storage that's full has no room for both
        try { if (v !== null && s.getItem(to) === null) s.setItem(to, v); } catch { s.setItem(k, v!); }
      }
    }
    const out = localStorage.getItem(OUT);
    if (out !== null && out !== localStorage.getItem("nasby-told")) {
      // The first time it may be from long ago, and what's here has been kept since. After that it's a page from before that's
      // still open, where somebody has just signed out: what's here under the new names is theirs, and is to be forgotten.
      localStorage.removeItem(OUT);                      // first, here too: it makes the room for the next line
      if (localStorage.getItem("nasby-carried")) localStorage.setItem(FORGET, "1");
      localStorage.setItem("nasby-signed-out", String(Math.max(Number(out) || 0, Number(localStorage.getItem("nasby-signed-out")) || 0)));
    }
    localStorage.setItem("nasby-carried", "1");
  } catch { /* storage is blocked, or full: what wasn't carried is tried again */ }
}

/** The files kept offline and the last copies of pages, moved into caches under the new names, one by one so that they need
 *  no room twice. `over` says that somebody has signed out meanwhile: then nothing more is carried. */
export async function carryCaches(over: () => boolean): Promise<void> {
  if (!("caches" in window)) return;
  for (const [from, to] of CACHES) {
    if (!(await caches.has(from))) continue;
    const old = await caches.open(from), now = await caches.open(to);
    // the list of kept files first: what's on it can be removed again, also when this stops halfway
    const all = [...await old.keys()].sort((a, b) => Number(b.url.endsWith(LIST)) - Number(a.url.endsWith(LIST)));
    for (const req of all) {
      const kept = await old.match(req), there = await now.match(req);
      if (over()) return;                                // signing out removes the old caches too
      if (kept && !there) await now.put(req, kept);
      else if (kept && there && req.url.endsWith(LIST)) {
        const a = await there.json() as { id: number }[], b = await kept.json() as { id: number }[];
        await now.put(req, new Response(JSON.stringify([...a, ...b.filter(x => !a.some(y => y.id === x.id))]), { headers: { "Content-Type": "application/json" } }));
      }
      await old.delete(req);
    }
    await caches.delete(from);
  }
}

/** Signing out: what's still under an old name of whoever was signed in. */
export async function dropOld(theirs: readonly string[]): Promise<void> {
  try {
    for (const from of PREFIXES) { for (const k of theirs) localStorage.removeItem(from + k); sessionStorage.removeItem(from + "chat"); }
  } catch { /* storage is blocked: nothing was kept */ }
  try { for (const [from] of CACHES) await caches.delete(from); } catch { /* none, or not over HTTPS */ }
}
