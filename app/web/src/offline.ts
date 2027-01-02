// Offline: files kept on this phone or computer for when there's no connection (static/sw.js
// serves them then). The list of kept files lives in the browser's own storage, next to them.
// What was kept is cleared when nobody is signed in any more (signed-out.ts). Its page is pages/Offline.svelte.
import type { Actions, Item } from "./types";
import { $, guard, noAnswer, toast } from "./dom";
import { sinceNow, toSignIn } from "./signed-out";
import { S } from "./state";

const FILES = "nasby-offline";
const LIST = "/offline/list.json";
interface Kept { id: number; name: string; kind: string | null; size: number | null; at: string }

export const offlineReady = () => "serviceWorker" in navigator && "caches" in window && window.isSecureContext;

/** Start the service worker (once per page load); quiet when the browser can't (plain http). */
export function startOffline() {
  if (!offlineReady()) return;
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(e => console.warn("offline mode unavailable:", e));
}

async function list(): Promise<Kept[]> {
  try {
    const r = await (await caches.open(FILES)).match(LIST);
    return r ? await r.json() as Kept[] : [];
  } catch { return []; }
}

async function saveList(k: Kept[]) {
  const c = await caches.open(FILES);
  await c.put(LIST, new Response(JSON.stringify(k), { headers: { "Content-Type": "application/json" } }));
}

/** Keep these files on this device: the file and its thumbnail, fetched now. */
export async function keep(items: { id: number; name: string; kind?: string | null; size?: number | null }[]) {
  if (!offlineReady()) { toast("Keeping files offline needs Nasby opened over HTTPS (the Remote access add-on sets that up)"); return; }
  const over = sinceNow();
  const c = await caches.open(FILES), have = await list(), done: Kept[] = [];
  // Kept here and nowhere else: the browser's ordinary cache would keep a second copy, for weeks, that signing out
  // can't take away. (And what it has from before may be older than the file is now.)
  const get = (url: string) => fetch(url, { credentials: "same-origin", cache: "no-store" });
  // What was fetched has to be on the list, also when this stops halfway: what isn't there can't be removed again.
  // Not once somebody has signed out: that removed the files and the list, and this would write the names back.
  const listed = async () => { if (!over()) await saveList([...have.filter(h => !done.some(d => d.id === h.id)), ...done]); };
  // No answer at all (the NAS is restarting, the Wi-Fi dropped) stops this as a sign-in that ran out does, and so does a file that breaks off
  // halfway, or one there's no room for here. The connection is a TypeError to fetch and a NetworkError to Chrome's cache: it's said in Nasby's words
  const stopped = async (e: unknown): Promise<never> => { await listed(); if (e instanceof Error && /^(Type|Network|Abort)Error$/.test(e.name)) noAnswer(); throw e; };
  for (const it of items) {
    const r = await get(`/api/file/${it.id}`).catch(stopped);
    if (r.status === 401) { await listed(); await toSignIn(r); return; }
    if (!r.ok) continue;
    await c.put(`/api/file/${it.id}`, r).catch(stopped);
    const t = await get(`/api/thumb/${it.id}`).catch(() => null);
    if (t?.ok) await c.put(`/api/thumb/${it.id}`, t).catch(() => { /* the file is here, and is on the list without its picture */ });
    done.push({ id: it.id, name: it.name, kind: it.kind ?? null, size: it.size ?? null, at: new Date().toISOString() });
  }
  await listed();
  toast(done.length === items.length ? `Kept ${done.length} offline on this device` : `Kept ${done.length} of ${items.length} offline`);
}

/** "Keep offline" in a file's menu, for one that's kept on this device already: pressed again, it fetches the file as it is on the NAS by now,
 *  and that's what it says */
export const keptWords = async (id: number) => (await list()).some(k => k.id === id) ? "Update the offline copy" : null;
/** The same for a button that was written as text */
export async function keptButton(b: HTMLElement) {
  const words = await keptWords(Number(b.dataset.id)); if (words) $("span", b).textContent = words;
}

/** Takes one file off this device */
export async function forget(id: number) {
  const c = await caches.open(FILES);
  await c.delete(`/api/file/${id}`); await c.delete(`/api/thumb/${id}`);
  await saveList((await list()).filter(k => k.id !== id));
}

/** What the Offline page shows, all of it from this browser: nothing is asked of the NAS */
export async function loadOffline() {
  const kept = await list(), online = navigator.onLine;
  let used = 0;
  try { used = (await navigator.storage?.estimate())?.usage ?? 0; } catch { /* not told */ }
  return { kept, online, used, ready: offlineReady() };
}
export type OfflinePage = Awaited<ReturnType<typeof loadOffline>>;

export const actions = {
  keepOffline: el => guard(async () => { const id = Number(el.dataset.id), it = S.current?.id === id ? S.current : S.byId.get(id); await keep([{ id: Number(el.dataset.id), name: el.dataset.name ?? "file", kind: it?.kind, size: it?.size }]); await keptButton(el); }),
  keepOfflineSel: () => guard(async () => {
    const ids = [...S.sel], items = ids.map(id => S.results.find(r => r.id === id) ?? S.byId.get(id)).filter((x): x is Item => !!x);
    await keep(items.length ? items : ids.map(id => ({ id, name: `file ${id}` })));
  }),
} satisfies Actions;
