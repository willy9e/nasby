// The one menu of a file, and of a folder, wherever it's met: three dots, right-click, a file's details and the photo viewer. One list in one
// order: a line that doesn't apply, or that this account may not use, is left out and the rest stay where they are.
import type { Actions, Item } from "./types";
import { $$, $maybe, dirOf, esc, icon } from "./dom";
import { rerenderItems } from "./events";
import { updateBulk } from "./items";
import { keptButton } from "./offline";
import { can, isOwner, mayOpen, parseHash } from "./router";
import { S } from "./state";

export type MenuAct = "select" | "slides" | "share" | "people" | "download" | "album" | "offline" | "fav" | "cover" | "archive" | "immich"
  | "rename" | "move" | "lock" | "unlock" | "ask" | "details" | "folder" | "sensitive" | "vision" | "searchable" | "trash";
/** [action, icon, label, allowed] */
export type Entry = [MenuAct, string, string, boolean];
/** What a page does itself for a line of the menu, in place of the usual button */
export type Own = Partial<Record<MenuAct, () => unknown>>;

/** What a file's menu needs to know of it. No path: one that's only lent to this account, or not on the NAS */
export interface FileFacts { path: string | null | undefined; kind?: string | null | undefined }
/** What the page it's met on adds to it. A line that's left undefined isn't there */
export interface Here {
  select?: boolean;
  slides?: boolean;
  /** For a file without a path that can be fetched all the same, or one with a path that can't */
  download?: boolean;
  /** Browse already shows the folder the file is in */
  inFolder?: boolean;
  fav?: boolean | undefined;
  archived?: boolean | undefined;
  cover?: boolean;
  immich?: boolean;
  sensitive?: boolean | undefined;
  vision?: string | undefined;
  searchable?: boolean;
}

const shown = (list: Entry[][]) => list.map(g => g.filter(e => e[3])).filter(g => g.length);

export function fileMenu(f: FileFacts, here: Here = {}): Entry[][] {
  const path = f.path, media = f.kind === "image" || f.kind === "video";
  const may = (right: "share" | "organize" | "delete") => !!path && can(right, path);
  return shown([
    [["select", "check", "Select", !!here.select], ["slides", "play", "Slideshow", !!here.slides]],
    [["share", "link", "Share a link…", may("share")],
      ["download", "download", "Download", here.download ?? !!path],
      ["album", "album", "Add to album", !!path && media && mayOpen("albums")],
      ["offline", "cloud", "Keep offline", !!path && mayOpen("offline")],
      ["fav", "heart", here.fav ? "Not a favorite" : "Favorite", here.fav !== undefined],
      ["cover", "photo", "Use as cover", !!here.cover],
      ["archive", here.archived ? "unarchive" : "archive", here.archived ? "Put back in Photos" : "Archive", here.archived !== undefined],
      ["immich", "link", "Open in Immich", !!here.immich]],
    [["rename", "pen", "Rename…", may("organize")],
      ["move", "folder", "Move to…", may("organize")],
      ["details", "info", "Edit details", may("organize")],
      ["folder", "folder", "Show in folder", !!path && !here.inFolder && mayOpen("browse")],
      ["sensitive", "eye", here.sensitive ? "Not sensitive" : "Mark as sensitive", here.sensitive !== undefined && may("organize")],
      ["vision", "wand", here.vision ?? "", !!here.vision],
      ["searchable", "search", "Make searchable", !!here.searchable]],
    [["trash", "trash", "Move to Trash", may("delete")]],
  ]);
}

/** A locked folder offers nothing but to stop locking it, and only the owner knows of that */
export function folderMenu(path: string, locked: boolean): Entry[][] {
  const may = (right: "share" | "organize" | "delete") => !locked && can(right, path);
  return shown([
    [["share", "link", "Share a link…", may("share")], ["people", "users", "Share with people…", may("share")]],
    [["rename", "pen", "Rename…", may("organize")],
      ["move", "folder", "Move to…", may("organize")],
      ["lock", "lock", "Lock folder…", isOwner() && !locked],
      ["unlock", "lock", "Stop locking", isOwner() && locked],
      ["ask", "ask", "Ask about it", !locked && mayOpen("ask")]],
    [["trash", "trash", "Move to Trash", may("delete")]],
  ]);
}

export const menuHTML = (groups: Entry[][], one: (e: Entry) => string) => groups.map(g => g.map(one).join("")).join('<div class="msep" role="separator"></div>');
export const menuRow = ([act, ic, label]: Entry, attrs: string) => `<button type="button" role="menuitem"${act === "trash" ? ' class="danger"' : ""} ${attrs}>${icon(ic)}<span>${label}</span></button>`;

/** A file's lines with the buttons the pages have already (events.ts) */
export function fileRows(groups: Entry[][], f: { id: number; name: string; path: string | null | undefined; sensitive?: boolean | null | undefined }, own: Own = {}) {
  const id = `data-id="${f.id}"`, named = `${id} data-name="${esc(f.name)}"`;
  const acts: Partial<Record<MenuAct, string>> = {
    share: `data-act="shareItem" ${named}`, album: `data-act="albumAddOne" ${id}`, offline: `data-act="keepOffline" ${named}`,
    rename: `data-act="fsRenameItem" ${named}`, move: `data-act="fsMoveSel" ${named}`, details: `data-act="open" ${id}`,
    folder: `data-act="cd" data-path="${esc(dirOf(f.path ?? ""))}"`, sensitive: `data-act="markSensitive" ${id} data-on="${f.sensitive ? "" : "1"}"`,
    vision: `data-act="vision" title="Read the text with the AI vision model"`, searchable: `data-act="searchable" title="Add a text layer so this scan can be searched and copied from anywhere"`,
    trash: `data-act="fsTrashItem" ${id}`,
  };
  return menuHTML(groups, e => {
    const [act, ic, label] = e;
    if (own[act]) return menuRow(e, `data-menu="${act}"`);
    if (act === "download") return `<a role="menuitem" href="/api/file/${f.id}?download=true" download>${icon(ic)}<span>${label}</span></a>`;
    return menuRow(e, acts[act] ?? "");
  });
}

export function folderRows(groups: Entry[][], path: string) {
  const at = `data-path="${esc(path)}"`;
  const acts: Partial<Record<MenuAct, string>> = { share: "shareFolder", people: "shareFolderHere", rename: "fsRenameFolder", move: "fsMoveFolder", lock: "lockFolder", unlock: "unlockFolder", ask: "askHere", trash: "fsTrashFolder" };
  return menuHTML(groups, e => menuRow(e, `data-act="${acts[e[0]]}" ${at}`));
}

/** Arrows move, Escape and Tab close. Enter is the button's own */
export function menuKeys(menu: HTMLElement, close: () => void) {
  menu.addEventListener("keydown", e => {
    const all = $$("[role=menuitem]:not(:disabled)", menu).filter(x => x.getClientRects().length), at = all.indexOf(document.activeElement as HTMLElement);
    const to = e.key === "ArrowDown" ? at + 1 : e.key === "ArrowUp" ? at - 1 : e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : null;
    if (to !== null) { e.preventDefault(); e.stopPropagation(); all[(to + all.length) % all.length]?.focus(); }
    else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); close(); }
  });
}

let shut: (() => void) | null = null;

/** The menu over the page: under what opened it, or where the pointer is. Its rows are markup, or what a component puts there, which says
 *  how it ends (ui/PageHead.svelte). What comes back closes it */
export function popMenu(rows: string | ((into: HTMLElement) => () => void), label: string, at: { x: number; y: number } | Element, opener: HTMLElement | null, own: Own = {}): (() => void) | undefined {
  shut?.(); document.querySelector(".popmenu")?.remove();
  if (!rows) return undefined;
  const m = document.createElement("div"); m.className = "popmenu"; m.setAttribute("role", "menu"); m.setAttribute("aria-label", label);
  let gone = () => {};
  if (typeof rows === "string") m.innerHTML = rows; else gone = rows(m);
  m.style.cssText = "position:fixed;left:0;top:0;z-index:60";
  document.body.appendChild(m);
  // A phone's tabs lie along the foot: the menu stays above them
  const tabs = document.getElementById("tabbar")?.getBoundingClientRect(), floor = tabs?.height ? tabs.top : innerHeight;
  m.style.maxHeight = `${floor - 16}px`;
  const w = m.offsetWidth, h = m.offsetHeight, b = at instanceof Element ? at.getBoundingClientRect() : null;
  const x = b ? b.left : (at as { x: number }).x, below = b ? b.bottom + 4 : (at as { y: number }).y, above = (b ? b.top - 4 : below) - h;
  m.style.left = `${Math.max(8, Math.min(x, innerWidth - w - 8))}px`;
  m.style.top = `${below + h > floor - 8 ? (above >= 8 ? above : Math.max(8, floor - 8 - h)) : below}px`;
  const end = new AbortController();
  const close = (back: boolean) => {
    if (end.signal.aborted) return;
    // Not taken from a box that has opened meanwhile
    const mine = !document.activeElement || document.activeElement === document.body || m.contains(document.activeElement);
    end.abort(); m.remove(); gone(); if (shut === mine_) shut = null;
    if (back && mine) opener?.focus({ preventScroll: true });
  };
  const mine_ = () => close(false);
  shut = mine_;
  menuKeys(m, () => close(true));
  m.addEventListener("click", e => {
    const row = (e.target as Element).closest<HTMLElement>("[role=menuitem]"); if (!row) return;
    void own[row.dataset.menu as MenuAct]?.();
    // Once the page's own handler (events.ts) has had the press
    setTimeout(() => close(true), 0);
  });
  // A press beside it closes it: not the one that opened it, which is still on its way
  setTimeout(() => {
    if (end.signal.aborted) return;
    for (const type of ["click", "contextmenu"] as const) addEventListener(type, e => { if (!m.contains(e.target as Node)) close(false); }, { signal: end.signal });
  }, 0);
  const offline = m.querySelector<HTMLElement>('[data-act="keepOffline"]');
  if (offline) void keptButton(offline);
  m.querySelector<HTMLElement>("[role=menuitem]:not(:disabled)")?.focus({ preventScroll: true });
  return mine_;
}

/** The menu of a file in Browse, Search or Home's recent ones */
function listedMenu(id: number, at: { x: number; y: number } | Element, opener: HTMLElement) {
  const it: Item | undefined = S.byId.get(id); if (!it) return;
  const route = parseHash().route, inList = (route === "browse" || route === "search") && S.results.some(r => r.id === id);
  const groups = fileMenu(it, { select: inList, inFolder: route === "browse" && dirOf(it.path) === S.browsePath });
  const own: Own = inList ? { select: () => { S.selecting = true; S.sel.add(id); rerenderItems(); updateBulk(); } } : {};
  popMenu(fileRows(groups, it, own), `More for ${it.name}`, at, opener, own);
}

function openFrom(b: HTMLElement, at: { x: number; y: number } | Element) {
  if (b.dataset.act === "fileMenu") return listedMenu(Number(b.dataset.id), at, b);
  const path = b.dataset.path ?? "";
  popMenu(folderRows(folderMenu(path, !!b.dataset.locked), path), b.getAttribute("aria-label") ?? "", at, b);
}

// Right-click on what has three dots opens the same menu. With Shift, and in a box one types in, it's the browser's own
document.addEventListener("contextmenu", e => {
  if (e.shiftKey) return;
  const t = e.target as Element;
  if (t.closest("input:not([type=checkbox]), textarea, select, [contenteditable]")) return;
  // A finger held on a Live Photo or a video plays it
  if ((e as PointerEvent).pointerType === "touch" && t.closest(".islive, .hoverplay")) return;
  const b = t.closest(".it, .hfile, .folder")?.querySelector<HTMLElement>(":scope > .fmenu"); if (!b) return;
  e.preventDefault();
  openFrom(b, e.clientX || e.clientY ? { x: e.clientX, y: e.clientY } : b);
});

// What this page's buttons and links do (see events.ts)
export const actions = {
  fileMenu: (el, e) => { e.stopPropagation(); openFrom(el, el); },
  folderMenu: (el, e) => { e.stopPropagation(); openFrom(el, el); },
  // A page's three dots: its rows lie beside the button (dom.ts), and say what's so at the moment they're opened
  pageMenu: el => {
    popMenu(el.nextElementSibling?.innerHTML ?? "", "More", el, el);
    const select = $maybe(".popmenu [data-act=selecting] span"); if (select) select.textContent = S.selecting ? "Done" : "Select";
  },
} satisfies Actions;
