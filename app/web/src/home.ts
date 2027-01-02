// Home: what its page (pages/Home.svelte) asks of the NAS and what follows from the answers. And the card that add-ons put on it
import type { Due, Integrity, Item, Stats } from "./api-types";
import type { Changes, DriveHealth, SearchResult, SuggestionGroups } from "./types";
import { addonHome } from "./addons";
import { api, errText, icon, toast } from "./dom";
import { dueOf } from "./items";
import { addonRole, canAll, mayOpen, renderNav, sidebarData } from "./router";
import { S, onPage } from "./state";
import { HOME_LEADS, pref } from "./prefs";

/** A card on Home, as a string: add-ons use it for theirs (ui/HomeCard.svelte is the same card for the page itself) */
export const homeCard = (title: string, href: string, body: string, cls = "") => `<section class="hcard ${cls}"><a class="hhead" href="${href}"><h3>${title}</h3>${icon("arrow")}</a>${body}</section>`;

/** A PDF that needs a password before it can be read */
export interface LockedPdf { id: number; name: string; path: string }

/** Home's cards, in the order they stand in until Options says otherwise */
const CARDS = ["review", "due", "storage", "addons", "recent"] as const;
export type HomeCardName = (typeof CARDS)[number];
const isCard = (name: string): name is HomeCardName => (CARDS as readonly string[]).includes(name);

/** The kinds of file as the few people think in; anything else is Other */
const SPACE: [string, string[]][] = [["Photos", ["image"]], ["Videos", ["video"]], ["Music", ["audio"]], ["Papers", ["pdf", "document", "spreadsheet", "presentation", "email", "ebook"]]];

/** One kind's part of the bar: `look` is its color, which stays its own when another kind has nothing */
export interface SpaceBar { label: string; bytes: number; look: string; share: number }

/** Space by kind of file, asked for once Home is showing: it can take a moment after files were added */
export async function spaceByKind(): Promise<SpaceBar[]> {
  // not from Analytics, which works out far more than the bars need
  const s = await api<Stats>("/api/stats").catch(() => null); if (!s) return [];
  const size = (kinds: string[]) => s.kinds.filter(k => kinds.includes(k.kind ?? "")).reduce((t, k) => t + Number(k.bytes), 0);
  const rows = SPACE.map(([label, kinds]) => ({ label, bytes: size(kinds) })), all = s.kinds.reduce((t, k) => t + Number(k.bytes), 0);
  rows.push({ label: "Other", bytes: all - rows.reduce((t, x) => t + x.bytes, 0) });
  return rows.map((x, i) => ({ ...x, look: `s${i + 1}`, share: x.bytes / all * 100 })).filter(x => x.bytes > 0);
}

/** Everything Home is drawn from: one round of questions, and nothing for a hidden card */
export async function loadHome() {
  const here = onPage("home"), hide = new Set(pref("home.hidden")), nRecent = pref("home.recent"), dueDays = pref("due.days");
  // A card is for an account that can open the page it leads to. Everyone got them all: "Storage & backups" and, for an account that only
  // looks, "Review" led straight back here, and what they're made of was asked for each time (the drives and the bit-rot check, to be refused).
  const mine = (c: string) => !HOME_LEADS[c] || mayOpen(HOME_LEADS[c]);
  // A card whose files didn't come says why. "All caught up", "Nothing in the next 60 days" and "Nothing indexed yet" stood there without a
  // connection, as if the NAS were empty.
  const lost: Record<string, string> = {}, or = <T>(card: string, none: T) => (e: unknown): T => { lost[card] = errText(e); return none; };
  // All in one round, and nothing for a hidden card. The locked PDFs and the hold belong to "Needs you", which no option hides.
  const [side, g, due, recent, addonCards, health, ig, lockedPdfs, hold] = await Promise.all([!hide.has("storage") && mine("storage") ? sidebarData() : Promise.resolve(null),
    !hide.has("review") && mine("review") ? api<SuggestionGroups>("/api/suggestions/groups?by=to").catch(or<Pick<SuggestionGroups, "total" | "groups">>("review", { total: 0, groups: [] })) : Promise.resolve({ total: 0, groups: [] } as Pick<SuggestionGroups, "total" | "groups">),
    !hide.has("due") && mine("due") ? api<Due[]>(`/api/deadlines?days=${dueDays}&past=0`).catch(or<Due[]>("due", [])) : Promise.resolve([] as Due[]),
    nRecent && !hide.has("recent") ? api<SearchResult>(`/api/search?sort=newest&limit=${nRecent}`).catch(or<Pick<SearchResult, "results">>("recent", { results: [] })) : Promise.resolve({ results: [] } as Pick<SearchResult, "results">),
    hide.has("addons") ? Promise.resolve("") : addonHome(pref("addons.home_hidden"), addonRole()),
    !hide.has("storage") && mine("storage") ? api<DriveHealth>("/api/drives").catch(or<DriveHealth | null>("storage", null)) : Promise.resolve(null),
    !hide.has("storage") && mine("storage") ? api<Integrity>("/api/integrity").catch(() => null) : Promise.resolve(null),
    canAll("organize") ? api<{ files: LockedPdf[] }>("/api/locked-pdfs").then(r => r.files).catch((): LockedPdf[] => []) : Promise.resolve([] as LockedPdf[]),
    S.cfg.move_waiting || S.cfg.hold ? api<Changes>("/api/changes?days=1&limit=1").then(r => r.hold ?? null).catch(() => null) : Promise.resolve(null)]);
  const hidden = new Set(pref("due.hidden_sources")), dueShown = due.filter(r => !hidden.has(r.source));
  const order = [...pref("home.cards").filter(isCard), ...CARDS.filter(c => !pref("home.cards").includes(c))].filter(c => mine(c) && !hide.has(c) && !(c === "recent" && !nRecent));
  // Review leads the page while something waits, unless it was moved down (Options)
  const hero = order[0] === "review" && g.total > 0;
  const recentFiles: Item[] = recent.results || [];
  if (here()) {
    if (!hide.has("review") && mine("review") && !lost.review) S.pending = g.total;
    renderNav("home");
    // the menu of a file and its details go by what's here
    recentFiles.forEach(r => S.byId.set(r.id, r)); due.forEach(r => { if (r.id) S.byId.set(r.id, { ...r, id: r.id }); });
  }
  return {
    lost, hold, locked: lockedPdfs, g, hero, dueDays, side, health, ig, addons: addonCards,
    due: dueShown.slice(0, 4).map(r => {
      const on = new Date(r.expires + "T00:00:00");
      return { row: r, day: on.getDate(), month: on.toLocaleDateString(undefined, { month: "short" }), chip: dueOf(r.expires) };
    }),
    recent: recentFiles,
    grid: order.filter(c => c !== "recent" && !(hero && c === "review")), wide: order.includes("recent"),
    // only the owner's Storage card has the bars
    bars: S.cfg.me?.role === "owner" || !S.cfg.me,
    tip: pref("home.tip") && pref("ui.shortcuts") ? (/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl") : "",
  };
}
export type HomeData = Awaited<ReturnType<typeof loadHome>>;

/** A group pressed on Home: Review opens on it */
export function pickGroup(key: string | null) { S.rv = { ...S.rv, by: "to", key: key ?? "", tab: "queue" }; }

/** "Skip all" of the PDFs that need a password */
export async function skipLocked() {
  const r = await api<{ skipped: number }>("/api/locked-pdfs/skip", { method: "POST" });
  toast(`Skipped ${r.skipped}: they stay filed by name`);
}
