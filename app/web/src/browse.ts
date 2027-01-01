import type { Actions, BrowseResult, FsResult, LockedFile, LockedList, Params, Uploaded } from "./types";
import { $, $$, $maybe, SORT_LABEL, api, dirOf, esc, emptyHTML, fmtBytes, fmtDate, guard, icon, ls, refusal, toast } from "./dom";
import { rerenderItems } from "./events";
import { folderMenu } from "./filemenu";
import { atWork, itemsHTML, layoutButtons, nFiles } from "./items";
import { closePreview, stillOpen } from "./preview";
import { can, canAll, go, mayOpen, parseHash, render, runsIt } from "./router";
import { optsButton, pref, setPrefs } from "./prefs";
import type { PrefValues } from "./prefs-types";
import { askPassword } from "./security";
import { toSignIn } from "./signed-out";
import { S, onPage, sameAddress, view } from "./state";

export async function viewBrowse(params: Params, rest?: string) {
  const path = rest || "";
  const sort = params.sort || pref("browse.sort");
  S.layout = pref("browse.layout");
  const here = onPage("browse");
  const d = await api<BrowseResult>(`/api/browse?path=${encodeURIComponent(path)}&sort=${sort}${pref("browse.hidden") ? "&hidden=1" : ""}`);
  if (!here()) return;
  if (d.locked) return viewLocked(path);
  S.results = d.files; S.browsePath = path;
  const sizes = pref("browse.sizes"), drives = new Set(!path && pref("browse.drives") === "group" ? S.cfg.drives ?? [] : []);
  const folderHTML = (f: BrowseResult["folders"][number]) => {
    const fp = (path ? path + "/" : "") + f.name;
    return `<div class="folder ${f.locked ? "locked" : ""}" data-act="cd" data-path="${esc(fp)}">${icon(f.locked ? "lock" : drives.has(f.name) ? "drive" : "folder")}<div class="grow"><div>${esc(f.name)}</div>${sizes || f.locked ? `<div class="meta">${f.locked ? "Locked" : `${f.files.toLocaleString()} files · ${fmtBytes(f.bytes)}`}</div>` : ""}</div>
      ${folderMenu(fp, !!f.locked).length ? `<button class="x fmenu" data-act="folderMenu" data-path="${esc(fp)}" data-locked="${f.locked ? 1 : ""}" aria-haspopup="menu" aria-label="More for ${esc(f.name)}">⋯</button>` : ""}</div>`;
  };
  const dfold = d.folders.filter(f => drives.has(f.name)), rest2 = d.folders.filter(f => !drives.has(f.name));
  const parts = path ? path.split("/") : [];
  const crumbs = [`<a href="#/browse">Browse</a>`].concat(parts.map((p, i) =>
    `<span class="muted">/</span><a href="#/browse/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</a>`)).join("");
  view().innerHTML = `
    <div class="crumbs">${crumbs}</div>
    <div class="toolbar"><span class="muted pcount">${sizes ? `<span>${d.folders.length} folders</span><span class="sep"> · </span><span>${d.files.length}${d.more ? "+" : ""} files</span>` : ""}</span>
      <select data-act="bsort" aria-label="Sort">${["name", "newest", "oldest", "largest"].map(k => `<option value="${k}" ${sort === k ? "selected" : ""}>${SORT_LABEL[k]}</option>`).join("")}</select>
      <span class="right row">${layoutButtons()}${moreMenu(path)}${can("add", path) ? `<button class="sm" data-act="fsNewFolder" title="New folder" aria-label="New folder">${icon("plus")}<span class="hide-sm">New folder</span></button><button class="sm primary" data-act="fsUpload" title="Upload" aria-label="Upload">${icon("upload")}<span class="hide-sm">Upload</span></button>` : ""}</span></div>
    ${dfold.length ? `<h3 class="sect">Drives</h3><div class="folders">${dfold.map(folderHTML).join("")}</div>` : ""}
    ${rest2.length ? `<h3 class="sect">Folders</h3><div class="folders">${rest2.map(folderHTML).join("")}</div>` : ""}
    ${d.more ? `<div class="note small">This folder has more files than the ${d.files.length.toLocaleString()} shown here. Search to find the others.</div>` : ""}
    ${d.files.length && d.folders.length ? `<h3 class="sect">Files</h3>` : ""}
    <div id="results">${d.files.length ? itemsHTML(d.files) : d.folders.length ? "" : d.missing ? `<div class="empty">${GONE}</div>` : can("add", path) ? emptyHTML("folder", "Nothing here yet", "Drop files on this page to upload them.") : emptyHTML("folder", "Nothing indexed here yet")}</div>
    <input type="file" id="fsFiles" multiple hidden>`;
  if (can("add", path)) dropUpload(view(), () => S.browsePath || "");
}

/** What Browse can do with a folder beyond the buttons beside it, and the page's options */
function moreMenu(path: string) {
  const item = (act: string, ic: string, label: string, more = "") => `<button data-act="${act}" data-path="${esc(path)}"${more}>${icon(ic)}<span>${label}</span></button>`;
  const share = !!path && can("share", path);
  return `<details class="bmore"><summary title="More" aria-label="More">⋯</summary><span>
    ${item("selecting", "check", S.selecting ? "Done" : "Select")}
    ${path ? item("searchHere", "search", "Search here") : ""}
    ${share ? item("shareFolderHere", "users", "Share with people…", ' title="Share this folder with other accounts on this NAS"') : ""}
    ${path && mayOpen("ask") ? item("askHere", "ask", "Ask about this folder") : ""}
    ${share ? item("shareFolder", "link", "Share a link…") : ""}
    ${share && can("add", path) ? item("ulHere", "download", "Get files", ' title="Get files from someone: a link for adding files to this folder"') : ""}
    ${!path && runsIt() ? item("goImport", "download", "Import", ' title="Import a Google Takeout or iCloud export"') : ""}
    ${optsButton("browse")}</span></details>`;
}

// The More menu closes once something in it is chosen, and on a click elsewhere (Escape: events.ts)
document.addEventListener("click", e => {
  const pressed = (e.target as Element).closest(".bmore>summary")?.parentElement;
  for (const m of $$<HTMLDetailsElement>(".bmore[open]")) if (m !== pressed) m.open = false;
});

// Upload: the Upload button, or files dropped anywhere on the Browse page. The place that pages are drawn in stays when another one is
// opened, and this with it: a file dropped on Photos went into the folder that was seen last
export function dropUpload(el: HTMLElement, where: () => string) {
  // Its address is Browse's as soon as it's pressed: the page before is on the screen until the folder has come, or for good when it couldn't be read
  const browsing = () => onPage("browse")() && !!$maybe(".crumbs, .lockgate", el);
  el.ondragover = e => { if ([...(e.dataTransfer?.types ?? [])].includes("Files")) { e.preventDefault(); if (browsing()) el.classList.add("dropping"); } };
  el.ondragleave = e => { if (e.target === el) el.classList.remove("dropping"); };
  el.ondrop = e => {
    el.classList.remove("dropping");
    const files = [...(e.dataTransfer?.files ?? [])];
    if (!files.length) return;           // words dragged into a box are the box's
    e.preventDefault();
    if (browsing()) uploadFiles(files, where());
    else toast("Files are uploaded in Browse: open the folder they should go into and drop them there.", 5000);
  };
}

/** Why sending a file got no answer. The browser says no more than that it failed, also when it's the file that couldn't be
 *  read: a folder was dropped on the page, or the file was moved away since it was picked */
const unsent = (f: File) => (f.size ? f.slice(0, 1) : f).arrayBuffer().then(() => "The NAS didn't answer. Check the connection and try again.",
  () => "The browser couldn't read it. If it's a folder, make one here with New folder and drop its files in there.");

export async function uploadFiles(fs: File[], path: string) {
  let done = 0; const failed: string[] = [], unlisted: string[] = [], here = sameAddress();
  const t = document.createElement("div"); t.className = "toast"; document.body.appendChild(t);
  try {
    for (const [i, f] of fs.entries()) {
      t.textContent = `Uploading ${i + 1} of ${fs.length}: ${f.name}`;        // its place among them, also after one that wasn't taken
      // A request that gets no answer (the Wi-Fi dropped, the NAS is restarting) is a file that wasn't uploaded, like one the
      // NAS refuses: the next one is tried, and the end says how many went and why the first of the others didn't
      const r = await fetch(`/api/fs/upload?path=${encodeURIComponent(path)}&name=${encodeURIComponent(f.name)}`, { method: "POST", body: f, headers: { "Content-Type": "application/octet-stream" } }).catch(() => Response.error());
      if (r.status === 401) { await toSignIn(r); return; }           // the next one would be turned away too
      if (r.ok) done++; else { let m = r.status ? r.statusText : await unsent(f); try { m = refusal(((await r.json()) as { detail?: unknown }).detail, m); } catch { } failed.push(`${f.name}: ${m}`); }
      if (r.ok && ((await r.json().catch(() => null)) as Uploaded | null)?.id === null) unlisted.push(f.name);
    }
  } finally { t.remove(); }            // however it ends: the line doesn't stay as if the upload were still going
  // One that scans leave out isn't in the folder's list, which is drawn next: it would look lost
  const aside = unlisted.length ? ` ${unlisted.length === 1 ? `${unlisted[0]} is` : `${unlisted.length} of them are`} on the NAS, but not in the list here: Nasby leaves out programs' own files, and what's left out in Settings.` : "";
  toast((failed.length ? `Uploaded ${done}; couldn't upload ${failed.length} (${failed[0]})${aside && "."}` : `Uploaded ${done} file${done === 1 ? "" : "s"}.`) + aside, 5000);
  if (here()) render();        // not another page, opened during a long upload: drawn again, it would lose what's half done there
}

/** How many of the files somebody picked stay where they are, and why the first one does. The NAS names 20 of them at most */
const stayed = (errors: string[], why: string) => errors.length ? `${errors.length < 20 ? errors.length : "20 or more"} ${why}: ${errors[0]}` : "";

/** For add-ons from before there were switches: the pages here ask can() for the right itself */
export const canManage = () => canAll("organize");

// A folder picker: type to filter every folder Nasby knows. scanned: only those that scans look into, to move a file to.
// In one of the folders to leave out (Settings) it would drop out of Nasby, and the NAS says no to that
type FolderEntry = string | { path?: string; name?: string };
export async function pickFolder(title: string, start = "", scanned = false): Promise<string | null> {
  const here = sameAddress("over"), all = await api<FolderEntry[] | { folders?: FolderEntry[] }>("/api/folders?depth=4" + (scanned ? "&scanned=1" : ""));
  if (!here()) return null;            // the page was left while it was on its way: a box doesn't go along (main.ts)
  if ($maybe("#pfq")) return null;         // pressed twice before the folders had come: its box is open already, not a second one over it
  const list = (Array.isArray(all) ? all : all.folders) || [];
  const names = list.map(f => typeof f === "string" ? f : f.path || f.name || "").filter(Boolean);
  // The NAS lists 1,000 folders at most, the ones nearest the top. A list that long may not be all of them:
  // the picker says so, and offers a path typed in full though it isn't listed (the NAS refuses one that isn't there).
  const cut = names.length >= 1000;
  return new Promise<string | null>(resolve => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:480px"><h3 style="margin-top:0">${esc(title)}</h3>
      <input id="pfq" placeholder="Type to find a folder" value="${esc(start)}" autocomplete="off">${cut ? `<div class="small muted" style="margin-top:6px">Only 1,000 folders are listed, the ones nearest the top. To use one that isn't here, type its full path, like Photos/2019/Rome.</div>` : ""}<div class="list pflist" id="pfl"></div>
      <div class="row" style="justify-content:flex-end;margin-top:10px"><button id="pfx">Cancel</button></div></div>`;
    document.body.appendChild(bg);
    const draw = () => { const q = $<HTMLInputElement>("#pfq").value.trim().toLowerCase();
      const hits = ["", ...names].filter(n => !q || n.toLowerCase().includes(q)).slice(0, 60);
      const typed = $<HTMLInputElement>("#pfq").value.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
      const own = cut && typed && !names.some(n => n.toLowerCase() === typed.toLowerCase())
        ? `<a class="it" href="javascript:void 0" data-p="${esc(typed)}">${icon("folder")}<span class="grow">${esc(typed)}</span><span class="small muted">as you typed it</span></a>` : "";
      $("#pfl").innerHTML = hits.map(n => `<a class="it" href="javascript:void 0" data-p="${esc(n)}">${icon("folder")}<span class="grow">${esc(n || "Top of the NAS")}</span></a>`).join("") + own; };
    draw(); $("#pfq").oninput = draw; $("#pfq").focus();
    $("#pfl").onclick = e => { const a = (e.target as HTMLElement).closest<HTMLElement>("[data-p]"); if (!a) return; bg.remove(); resolve(a.dataset.p ?? ""); };
    $("#pfx").onclick = () => { bg.remove(); resolve(null); };
  });
}

const GONE = "This folder isn't on the NAS. It may have been moved, renamed or deleted.";

export async function viewLocked(path: string) {
  const here = onPage("browse");
  dropUpload(view(), () => path);        // the NAS says no to that. It used to go into the folder seen before this one, for all to find
  const parts = path.split("/");
  const crumbs = [`<a href="#/browse">Browse</a>`].concat(parts.map((p, i) => `<span class="muted">/</span><a href="#/browse/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</a>`)).join("");
  let d: LockedList;
  try { d = await api<LockedList>(`/api/locked/list?path=${encodeURIComponent(path)}`); }
  catch (e) {
    const open = await api<{ open: boolean }>("/api/locked").then(l => l.open).catch(() => false);
    if (!here()) return;
    // With the lock open it isn't the password that's missing: it was asked for again after each try
    if (open) { view().innerHTML = `<div class="crumbs">${icon("lock")}${crumbs}</div><div class="empty">${GONE}</div>`; return; }
    view().innerHTML = `<div class="lockgate">${icon("lock")}<h2>${esc(path.split("/").pop())} is locked</h2>
      <p class="muted">Enter your password to open locked folders in this browser for 10 minutes. What's inside isn't indexed, searched or shared.</p>
      <form id="lkf" class="row" style="justify-content:center"><input type="password" id="lkpw" autocomplete="current-password" placeholder="Password" style="max-width:260px"><button class="primary">Open</button></form></div>`;
    $("#lkpw").focus();
    $("#lkf").onsubmit = ev => { ev.preventDefault(); guard(async () => { await api("/api/locked/open", { method: "POST", body: { password: $<HTMLInputElement>("#lkpw").value } }); if (here()) viewLocked(path); }); };
    return;
  }
  if (!here()) return;
  const url = (f: LockedFile) => `/api/locked/file?path=${encodeURIComponent(f.path)}`;
  view().innerHTML = `<div class="crumbs">${icon("lock")}${crumbs}</div>
    <div class="toolbar"><span class="muted">${d.folders.length} folders · ${d.files.length} files · open for 10 minutes</span><span class="right"><button class="sm" data-act="lockClose">Lock now</button></span></div>
    ${d.folders.length ? `<div class="folders">${d.folders.map(f => `<div class="folder" data-act="cd" data-path="${esc(path + "/" + f.name)}">${icon("folder")}<div class="grow">${esc(f.name)}</div></div>`).join("")}</div>` : ""}
    <div class="list">${d.files.map(f => `<div class="it"><div class="grow"><a class="name" href="${url(f)}" target="_blank" rel="noopener">${esc(f.name)}</a><div class="path">${fmtBytes(f.size)} · ${fmtDate(f.mtime * 1000)}</div></div>
      <a class="small" href="${url(f)}&download=true">Download</a></div>`).join("") || `<div class="empty">Nothing here.</div>`}</div>`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  layout: el => {
    S.layout = el.dataset.v === "grid" ? "grid" : "list"; ls("layout", S.layout); rerenderItems();
    const r = parseHash().route;
    if (r === "search" || r === "browse") guard(() => setPrefs({ [`${r}.layout`]: S.layout } as Partial<PrefValues>));
  },
  cd: el => { closePreview(); go("browse", {}, el.dataset.path); },
  searchHere: el => go("search", { folder: el.dataset.path }),
  fsNewFolder: () => guard(async () => { const n = prompt("Name the new folder"); if (!n || !n.trim()) return;
    const here = sameAddress(); await api("/api/fs/folder", { method: "POST", body: { path: S.browsePath || "", name: n.trim(), there: true } }); if (here()) render(); }),
  fsUpload: () => { const i = $<HTMLInputElement>("#fsFiles"); i.onchange = () => { const fs = [...(i.files ?? [])]; i.value = ""; if (fs.length) uploadFiles(fs, S.browsePath || ""); }; i.click(); },
  // Pressing OK without changing the name asks for nothing, also when it ends in a space (what's typed is sent without it)
  fsRenameItem: el => guard(async () => { const id = Number(el.dataset.id), old = el.dataset.name, n = prompt("Rename to", old); if (!n || n === old || n.trim() === old) return;
    const here = sameAddress(); await api("/api/fs/rename", { method: "POST", body: { item_id: id, name: n.trim() } }); toast(`Renamed. ${mayOpen("history") ? "Undo it from History." : "Whoever runs Nasby can undo it in History."}`); if (stillOpen(id)) closePreview(); if (here() && S.photosMoved) { S.photosMoved([id]); return; } if (here()) render(); }),
  fsRenameFolder: el => guard(async () => { const old = (el.dataset.path ?? "").split("/").pop(), n = prompt("Rename the folder to", old); if (!n || n === old || n.trim() === old) return;
    const here = sameAddress(); await api("/api/fs/rename", { method: "POST", body: { path: el.dataset.path, name: n.trim() } }); if (here()) render(); }),
  // Which page it is, is noted as it's pressed (here), and what's ticked on it once it's sure (ids): by the time the NAS has answered,
  // another page may be open, with ticks of its own. That one isn't drawn again, which would lose what's typed or half done there
  fsMoveFolder: el => guard(async () => { const here = sameAddress(), name = (el.dataset.path ?? "").split("/").pop(), to = await pickFolder(`Move ${name} to…`, "", true); if (to === null) return;
    const r = await atWork(`Moving ${name}…`, () => api<FsResult>("/api/fs/move", { method: "POST", body: { folders: [el.dataset.path], to } })); toast(r.errors.length ? r.errors[0] : r.moved ? "Moved" : r.missing ? "It isn't there any more" : "It's in that folder already"); if (here()) render(); }),
  // From a file's menu it's that one file, whatever is ticked. Its folder is where the picker begins
  fsMoveSel: el => guard(async () => { const one = Number(el.dataset.id) || 0, here = sameAddress(), to = await pickFolder(one ? `Move ${el.dataset.name} to…` : `Move ${S.sel.size} file${S.sel.size === 1 ? "" : "s"} to…`, one ? dirOf(S.byId.get(one)?.path ?? "") : S.browsePath || "", true); if (to === null) return;
    const ids = one ? [one] : [...S.sel], r = await atWork(`Moving ${nFiles(ids.length)}…`, () => api<FsResult>("/api/fs/move", { method: "POST", body: { item_ids: ids, to } })), left = stayed(r.errors, "couldn't be moved");
    toast(r.moved ? `Moved ${r.moved}. ${mayOpen("history") ? "Undo it from History." : "Whoever runs Nasby can undo it in History."} ${left}` : left || "Nothing was moved: it's in that folder already, or isn't there any more", left ? 6000 : 4000); if (here() && S.photosMoved) { S.photosMoved(ids); return; } if (here()) render(); }),
  fsTrashItem: el => guard(async () => { const id = Number(el.dataset.id); if (!confirm("Move this file to the Trash? You can put it back from the Trash.")) return;
    const here = sameAddress(), r = await api<FsResult>("/api/fs/trash", { method: "POST", body: { item_ids: [id] } });
    if (r.errors.length) { toast(r.errors[0], 6000); return; }            // it stays where it is, and its details open
    if (stillOpen(id)) closePreview(); if (here() && S.photosTrashed) { S.photosTrashed([id], r); return; }
    toast(r.trashed ? "In the Trash" : "It isn't there any more"); if (here()) render(); }),
  fsTrashSel: () => guard(async () => { if (!confirm(`Move ${S.sel.size} file${S.sel.size === 1 ? "" : "s"} to the Trash? You can put them back from the Trash.`)) return;
    const ids = [...S.sel], here = sameAddress(), r = await atWork(`Moving ${nFiles(ids.length)} to the Trash…`, () => api<FsResult>("/api/fs/trash", { method: "POST", body: { item_ids: ids } })), left = stayed(r.errors, "couldn't go there");
    if (here() && S.photosTrashed) { S.photosTrashed(ids, r); return; }
    toast(`${r.trashed} in the Trash${left && `; ${left}`}`, left ? 6000 : undefined); if (here()) render(); }),
  fsTrashFolder: el => guard(async () => { if (!confirm(`Move the folder ${el.dataset.path} and everything in it to the Trash? You can put it back from the Trash.`)) return;
    const here = sameAddress(), name = (el.dataset.path ?? "").split("/").pop(), r = await atWork(`Moving ${name} to the Trash…`, () => api<FsResult>("/api/fs/trash", { method: "POST", body: { folders: [el.dataset.path] } }));
    toast(r.errors.length ? r.errors[0] : r.trashed ? "In the Trash" : "It isn't there any more"); if (here()) render(); }),
  lockFolder: el => guard(async () => {
    if (!confirm(`Lock ${el.dataset.path}?\n\nNasby will forget what it knows of the files inside: they won't be in search, Ask, Home or alerts. The tags, details and reminders you gave them, their places in albums and their earlier versions are gone for good, also if you stop locking the folder later.\n\nIts share links are turned off, and opening it asks for your password. The files themselves don't change.`)) return;
    const here = sameAddress(), n = (await api<{ forgot?: number }>("/api/locked", { method: "POST", body: { path: el.dataset.path } })).forgot;
    toast(n === undefined ? "It was locked already" : `Locked. Nasby forgot ${n} indexed file${n === 1 ? "" : "s"} inside.`, 4500); if (here()) render(); }),
  unlockFolder: el => guard(async () => { const here = sameAddress(), pw = await askPassword(`Stop locking ${el.dataset.path}? Nasby will index it again, as new files.`); if (!pw) return;
    await api("/api/locked/remove", { method: "POST", body: { path: el.dataset.path, password: pw } }); if (here()) render(); }),
  lockClose: () => guard(async () => { const here = sameAddress(); await api("/api/locked/close", { method: "POST" }); if (here()) render(); }),
} satisfies Actions;
