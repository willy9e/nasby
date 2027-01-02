// Albums (picked by hand, or smart: a saved search that fills itself) and what's shared between
// the accounts on this NAS (albums.py)
import type { Actions, AlbumCard, AlbumPage, Item, SharedPage } from "./types";
import { fileMenu, fileRows, popMenu, type Own } from "./filemenu";
import { noBar, selBar, type Bar } from "./items";
import { canMark, setMarks } from "./marks";
import { dateBox, editable, placeBox, ratingBox, type Editing, type Target } from "./details";
import { $maybe, api, errText, esc, emptyHTML, guard, icon, tgtEl, toast, pageDots, pageRow } from "./dom";
import { pref } from "./prefs";
import { can, parseHash, runsIt } from "./router";
import { shareDialog } from "./security";
import { asShown, nasShot, takenAt, thumbAt, type Shot } from "./shots";
import { S, onPage, sameAddress, view } from "./state";
import { backTo, openViewer } from "./viewer";

const browseLink = (p: string) => `#/browse/${p.split("/").map(encodeURIComponent).join("/")}`;
const A: { page?: AlbumPage; shown: number; users?: { id: number; name: string }[] } = { shown: 0 };
// Every filter of the Search page (FILTER_KEYS in search.ts) is here, as in the NAS's SMART_KEYS: one that's missing is
// left out of the album without a word (the sizes were: "Large videos" kept as an album held every video)
const SMART_LABEL: Record<string, string> = { q: "words", kind: "kind", category: "category", tag: "tag", folder: "folder", ext: "type", date_from: "from",
  date_to: "to", size_min: "at least", size_max: "at most", doc_type: "document type", correspondent: "from", person: "person", sort: "order" };

function cover(a: AlbumCard) {
  // Through the album's own address: the cover of one's own album can be somebody else's photo, which this account can't open
  const src = a.cover ? `/api/albums/${a.id}/thumb/${a.cover}` : "";
  // A sensitive cover is blurred for an account that blurs them. Not with Photos' "tap to show": a tap on the card opens the album.
  const blur = a.cover_sensitive && pref("photos.sensitive") === "blur";
  return src ? `<img src="${src}" alt="" loading="lazy" decoding="async" onerror="this.remove()"${blur ? ' class="blurred"' : ""}>` : `<span class="albumicon">${icon(a.smart ? "search" : "album")}</span>`;
}
const albumCard = (a: AlbumCard) => `<a class="albumcard" href="#/albums/${a.id}"><div class="acover">${cover(a)}</div>
  <b>${esc(a.name)}</b><span class="muted small">${a.smart ? "Smart album" : `${a.files.toLocaleString()} file${a.files === 1 ? "" : "s"}`}${a.shared_by ? ` · from ${esc(a.shared_by)}` : a.shared_with.length ? ` · shared with ${esc(a.shared_with.join(", "))}` : ""}</span></a>`;

export async function viewAlbums(_p: unknown, rest?: string) {
  if (rest) return viewAlbum(Number(rest));
  const here = onPage("albums"), list = await api<AlbumCard[]>("/api/albums");
  if (!here()) return;
  const mine = list.filter(a => a.mine), shared = list.filter(a => !a.mine);
  view().innerHTML = `<div class="toolbar phead"><h2>Albums</h2><span class="muted count">${list.length.toLocaleString()} album${list.length === 1 ? "" : "s"}</span><span class="right row">${pageDots(pageRow("albumNewSmart", "search", "New smart album"))}<button class="sm primary" data-act="albumNew">${icon("plus")} <span class="lword">New album</span></button></span></div>
    <p class="muted small">Pick photos and files for an album from Photos, Search or Browse (Select, then Add to album), or make a smart album: a search that keeps itself up to date ("receipts this year", "Anna at the beach"). Share an album with the other accounts on this NAS.</p>
    <div id="albumform"></div>
    ${mine.length ? `<div class="albumgrid">${mine.map(albumCard).join("")}</div>` : emptyHTML("album", "No albums yet")}
    ${shared.length ? `<h3>Shared with you</h3><div class="albumgrid">${shared.map(albumCard).join("")}</div>` : ""}`;
}

/** Shown through the album's own addresses: everything of an album shared with this account, and in one's own what somebody
 *  else added and this account can't open itself (the NAS leaves its path blank) */
const lent = (a: AlbumPage["album"], it: Item) => !a.mine || !it.path;

function tileFor(a: AlbumPage["album"], file: Item) {
  const it = asShown(file);
  const src = lent(a, it) ? `/api/albums/${a.id}/thumb/${it.id}` : thumbAt(it.pic, it.edit_v);
  // A sensitive picture is blurred until tapped, for an account that blurs them, as in Photos. While choosing
  // files a tap ticks it, so there it's blurred and nothing more.
  const blur = !!it.sensitive && pref("photos.sensitive") === "blur";
  // A Live Photo says so and plays its few seconds, as in Photos. Not while files are chosen: the tick box sits where LIVE does
  const live = it.live_id && pref("photos.live") && !S.selecting ? it.live_id : null;
  return `<a href="javascript:void 0" data-act="albumOpen" data-id="${it.id}" class="${it.kind === "video" ? "isvid" : ""}${live ? " islive" : ""}${blur && !S.selecting ? " sens" : ""}" ${live ? `data-live-src="/api/file/${live}"` : ""} aria-label="${esc(it.name)}">
    ${S.selecting ? `<input type="checkbox" class="ck" data-act="albumPick" data-id="${it.id}" ${S.sel.has(it.id) ? "checked" : ""}>` : ""}
    <img loading="lazy" decoding="async" src="${src}" alt=""${blur && S.selecting ? ' class="blurred"' : ""} onerror="this.parentNode.classList.add('nothumb');this.remove()">${it.kind === "video" ? `<span class="vid">${icon("play")}</span>` : ""}${live ? `<span class="livebadge">LIVE</span>` : ""}</a>`;
}

/** The page of a smart album that can't be opened: one kept with a day or a size the NAS can't read, from before it
 *  refused those, answers every opening with the reason. Its name, the reason and the two buttons that are nowhere but
 *  on an album's page: it could neither be put right nor be got rid of. */
function unread(a: AlbumCard, why: string) {
  // what Rename offers is this album's name, not the one of the album that was open before
  A.page = { album: { id: a.id, name: a.name, smart: {}, mine: a.mine, others_add: a.others_add, cover: a.cover, shared_by: a.shared_by }, items: [], total: 0, shared_with: [] };
  A.shown = 0;
  view().innerHTML = `<div class="toolbar"><a href="#/albums"><button class="sm ghost">${icon("back")} <span class="lword">Albums</span></button></a><h2 class="cut" style="margin:0">${esc(a.name)}</h2>
      <span class="muted small">Smart album${a.shared_by ? ` · shared by ${esc(a.shared_by)}` : ""}</span>
      ${a.mine ? `<span class="right row">${pageDots(pageRow("albumDelete", "trash", "Delete album", ` data-id="${a.id}" class="danger"`))}<button class="sm" data-act="albumRename" data-id="${a.id}">${icon("pen")} <span class="lword">Rename…</span></button></span>` : ""}</div>
    <div class="empty">This smart album can't be opened: ${esc(why)}.<br>
      ${a.mine ? "Delete it and make it again: search for what the album should hold, then choose Save as smart album." : `Only ${esc(a.shared_by ?? "whoever made it")} can delete it and make it again.`}</div>`;
}

const UNREAD: Record<string, string> = { date_from: "its first day", date_to: "its last day", size_min: "its smallest size", size_max: "its largest size" };
/** What the NAS can't read of the search an album was kept with ("date_from isn't a date (YYYY-MM-DD)", routes/common.py), with the filter in
 *  words. "" for anything else that went wrong: no answer, or a mistake of the NAS's, is over the next time the album is opened. */
const cantRead = (e: unknown) => { const m = /^(\w+) (isn't .+)$/.exec(errText(e)); return m && UNREAD[m[1]] ? `${UNREAD[m[1]]} ${m[2]}` : ""; };

async function viewAlbum(id: number, more = false) {
  const here = onPage("albums"), off = more ? A.shown : 0;
  let d: AlbumPage;
  try { d = await api<AlbumPage>(`/api/albums/${id}?offset=${off}&limit=200`); }
  catch (e) {
    // The list of albums doesn't run their searches: a smart album whose search can't be read is on it, and gets a page from there. One that
    // couldn't be opened just now doesn't: that page says to delete it.
    const why = more ? "" : cantRead(e), a = why ? (await api<AlbumCard[]>("/api/albums").catch(() => [])).find(x => x.id === id && x.smart) : undefined;
    if (!a) throw e;
    if (here()) unread(a, why);
    return;
  }
  if (!here()) return;
  if (!more) { A.page = d; A.shown = 0; } else if (A.page) A.page.items.push(...d.items);
  A.shown += d.items.length;
  drawAlbum(id, d);
}

/** `d`: what the NAS said last; all that has been fetched is in A.page */
function drawAlbum(id: number, d: AlbumPage) {
  const a = d.album, p = A.page ?? d;
  const smart = a.smart ? Object.entries(a.smart).filter(([k]) => k !== "sort").map(([k, v]) => `<span class="chip">${esc(SMART_LABEL[k] ?? k)}: ${esc(k === "person" ? "someone" : k === "size_min" || k === "size_max" ? `${v} MB` : v)}</span>`).join(" ") : "";
  view().innerHTML = `<div class="toolbar"><a href="#/albums"><button class="sm ghost">${icon("back")} <span class="lword">Albums</span></button></a><h2 class="cut" style="margin:0">${esc(a.name)}</h2>
      <span class="muted small">${d.total.toLocaleString()} file${d.total === 1 ? "" : "s"}${a.shared_by ? ` · shared by ${esc(a.shared_by)}` : ""}</span>
      <span class="right row">${pageDots(`${a.mine ? pageRow("albumRename", "pen", "Rename…", ` data-id="${id}"`) : ""}
      ${!a.smart && (a.mine || a.others_add) ? pageRow("albumSelect", "check", S.selecting ? "Done" : "Select", ` data-id="${id}"`) : ""}
      ${a.mine ? pageRow("albumDelete", "trash", "Delete album", ` data-id="${id}" class="danger"`) : ""}`)}
      ${a.mine ? `<button class="sm" data-act="albumShare" data-id="${id}">${icon("users")} <span class="lword">Share with people…${d.shared_with.length ? ` (${d.shared_with.length})` : ""}</span></button>` : ""}</span></div>
    ${smart ? `<p class="small">Smart album: ${smart} <a href="#/search?${new URLSearchParams(a.smart ?? {}).toString()}">Open as a search</a></p>` : ""}
    ${d.shared_with.length && a.mine ? `<p class="muted small">Shared with ${esc(d.shared_with.map(u => u.name).join(", "))}.</p>` : ""}
    <div id="albumform"></div>
    ${p.items.length ? `<div class="pgrid">${p.items.map(it => tileFor(a, it)).join("")}</div>` : emptyHTML("album", "Nothing in this album yet", a.smart ? "Nothing matches this search yet." : "Select photos or files elsewhere and choose Add to album.")}
    ${A.shown < d.total ? `<div style="text-align:center;margin:14px"><button class="sm" data-act="albumMore" data-id="${id}">Show more</button></div>` : ""}`;
  // The bar and the menus find a file's name here (one that's only lent has no path, and nothing is done to it by name)
  for (const it of p.items) if (it.path) S.byId.set(it.id, it);
  albumBar();
}

/** The bar for what's ticked in the album that's open */
function albumBar() {
  const p = A.page; if (!p || p.album.smart) return;
  if (!S.selecting) { noBar(); return; }
  const id = p.album.id, n = S.sel.size, picked = p.items.filter(it => S.sel.has(it.id)), paths = picked.map(it => it.path);
  // (a lent one has no path: nothing is offered for it that goes by one)
  const may = (right: "share" | "organize" | "delete") => picked.every(it => it.path) && can(right, ...paths);
  const edits: Bar["more"] = S.cfg.photo_details && can("organize") ? [{ act: "albumDate", icon: "cal", label: "Date and time…" }, { act: "albumPlace", icon: "map", label: "Place…" }, { act: "albumRating", icon: "star", label: "Rating…" }] : [];
  selBar({
    n, done: { act: "albumSelect", data: { "data-id": id } }, album: { act: "albumAddSel" }, offline: { act: "keepOfflineSel" },
    move: may("organize") ? { act: "fsMoveSel" } : null, share: may("share") ? { act: "shareSel" } : null, trash: may("delete") ? { act: "fsTrashSel" } : null,
    more: [{ act: "albumRemove", data: { "data-id": id }, icon: "x", label: "Take out of the album" }, ...edits],
  });
}

/** The menu of a picture or file in an album. One that's only lent is offered what the album's own addresses give */
function tileMenu(id: number, at: { x: number; y: number }, tile: HTMLElement) {
  const p = A.page, it = p?.items.find(x => x.id === id); if (!p || !it) return;
  const a = p.album, media = it.kind === "image" || it.kind === "video", only = lent(a, it), how = pref("photos.sensitive");
  const marked = !only && media && canMark() && typeof it.favorite === "boolean", choose = !a.smart && (a.mine || a.others_add);
  const groups = fileMenu({ path: only ? null : it.path, kind: it.kind }, {
    select: choose, download: true, cover: a.mine && media, fav: marked ? !!it.favorite : undefined, archived: marked ? !!it.archived : undefined,
    sensitive: media && !(it.sensitive && how === "hide") ? !!it.sensitive : undefined,
  });
  const mark = (field: "favorite" | "archived") => () => setMarks([it.id], field, !it[field], { show: (_ids, f, value) => { it[f] = value; } }, () => field === "favorite" ? it[field] ? "Added to Favorites" : "Taken out of Favorites" : it[field] ? "Archived" : "Back in Photos");
  const own: Own = {
    cover: () => guard(async () => { await api(`/api/albums/${a.id}`, { method: "PUT", body: { cover: it.id } }); toast(`It's the cover of ${a.name} now`); }),
    fav: mark("favorite"), archive: mark("archived"),
    // Both as the album shows it: with the edit, and not the original with what was cropped away
    share: () => shareDialog({ item_id: it.edit_id ?? it.id, label: it.name }),
    download: () => { const l = document.createElement("a"); l.href = only ? `/api/albums/${a.id}/file/${it.id}?download=true` : `/api/file/${it.edit_id ?? it.id}?download=true`; l.download = ""; document.body.appendChild(l); l.click(); l.remove(); },
  };
  if (choose) own.select = () => { const y = scrollY; S.selecting = true; S.sel.add(it.id); drawAlbum(a.id, p); scrollTo(0, y); };
  popMenu(fileRows(groups, it, own), `More for ${it.name}`, at, tile);
}

document.addEventListener("contextmenu", e => {
  if (e.shiftKey) return;
  const tile = (e.target as Element).closest<HTMLElement>('[data-act="albumOpen"]'); if (!tile) return;
  // A finger held on a Live Photo plays it
  if ((e as PointerEvent).pointerType === "touch" && tile.matches(".islive")) return;
  e.preventDefault();
  tileMenu(Number(tile.dataset.id), { x: e.clientX, y: e.clientY }, tile);
});

/** Dates changed: all that was on the page is asked for again, in its new order, and the page stays where it is */
async function redated(id: number) {
  const open = () => parseHash().route === "albums" && parseHash().rest === String(id) && A.page?.album.id === id;
  if (!open()) return;
  const want = A.shown, items: Item[] = [];
  let d: AlbumPage;
  do { d = await api<AlbumPage>(`/api/albums/${id}?offset=${items.length}&limit=200`); items.push(...d.items); } while (items.length < want && d.items.length);
  if (!open()) return;
  const y = scrollY;
  A.page = { ...d, items }; A.shown = items.length;
  drawAlbum(id, d); scrollTo(0, y);
}
const edited = (id: number) => (_ids: number[], field: string) => field === "rating" ? undefined : guard(() => redated(id));

/** What's ticked of it that this account may change */
function editTicked(run: (list: Target[], ed: Editing) => unknown) {
  const id = A.page?.album.id; if (id === undefined) return;
  const list = (A.page?.items ?? []).filter(it => S.sel.has(it.id) && (it.kind === "image" || it.kind === "video") && editable(it.path))
    .map(it => ({ id: it.id, video: it.kind === "video", taken: takenAt(nasShot(it)) }));
  $maybe<HTMLDetailsElement>(".bmore[open]")?.removeAttribute("open");
  if (!list.length) { toast("Of what's ticked, there's no photo or video you may change"); return; }
  const left = S.sel.size - list.length;
  void run(list, { changed: edited(id), saved: () => { S.sel.clear(); S.selecting = false; again(id); if (left) toast(`${left} of the ticked ones stay as they were`, 6000); } });
}

/** An album drawn again after a change to it, if it's still the one that's open: not over the list, or over another album */
const again = (id: number) => { const at = parseHash(); if (at.route === "albums" && at.rest === String(id)) viewAlbum(id); };

/** What the album holds, as the viewer goes through it. One shared with this account lends its pictures through the album's own
 *  addresses, and nothing more of them is told than the album says: no path, so no details are asked for and nothing is offered that changes them */
function shots(): Shot[] {
  const p = A.page; if (!p) return [];
  const a = p.album;
  return p.items.map(it => {
    const s: Shot = { ...nasShot(it), album: { id: a.id, name: a.name, mine: a.mine } };
    if (lent(a, it)) Object.assign(s, { path: null, thumb: `/api/albums/${a.id}/thumb/${it.id}`, large: `/api/albums/${a.id}/thumb/${it.id}?size=large`, file: `/api/albums/${a.id}/file/${it.id}` });
    if (it.kind !== "image" && it.kind !== "video") s.open = s.file ?? `/api/file/${it.id}`;
    return s;
  });
}

function show(id: number) {
  const aid = A.page?.album.id; if (aid === undefined) return;
  openViewer({
    shots, at: `n${id}`, edited: edited(aid),
    more: async () => { const p = A.page; if (!p || p.album.id !== aid || A.shown >= p.total) return false; const n = p.items.length; await viewAlbum(aid, true); return (A.page?.items.length ?? 0) > n; },
    closed: key => backTo(`.pgrid a[data-id="${key.slice(1)}"]`),
    // It stays in the album, marked or not
    marks: { show: (ids, field, value) => { for (const it of A.page?.items ?? []) if (ids.includes(it.id)) it[field] = value; } },
    gone: key => {
      const p = A.page, at = p?.items.findIndex(x => `n${x.id}` === key) ?? -1; if (!p || at < 0) return;
      $maybe(`.pgrid a[data-id="${p.items[at].id}"]`)?.remove(); p.items.splice(at, 1); p.total--; A.shown--;
    },
  });
}

async function users() {
  if (!A.users) A.users = (await api<SharedPage>("/api/shared")).users;
  return A.users;
}

function pickUsers(title: string, chosen: number[], note: string): Promise<number[] | null> {
  const here = sameAddress("over");
  return users().then(us => !here() ? null : new Promise(done => {
    if ($maybe("#shwho")) { done(null); return; }            // pressed twice before the accounts had come: its box is open already
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" id="shwho"><h2>${esc(title)}</h2><p class="muted small">${note}</p>
      ${us.length ? us.map(u => `<label class="row"><input type="checkbox" value="${u.id}" ${chosen.includes(u.id) ? "checked" : ""}> ${esc(u.name)}</label>`).join("") : `<p>There are no other accounts on this NAS yet. ${runsIt() ? 'Add them in <a href="#/settings/accounts">Settings → Accounts</a>.' : "The owner adds them."}</p>`}
      <div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button>${us.length ? `<button class="primary" data-m="ok">Save</button>` : ""}</div></div>`;
    bg.onclick = e => {
      const m = tgtEl(e).dataset.m;
      if (e.target === bg || m === "cancel") { bg.remove(); done(null); }
      if (m === "ok") { const ids = [...bg.querySelectorAll<HTMLInputElement>("input:checked")].map(i => Number(i.value)); bg.remove(); done(ids); }
    };
    document.body.appendChild(bg);
  }));
}

/** Choose an album (or a new one) for these files */
export async function addToAlbum(ids: number[]) {
  const here = sameAddress("over"), list = (await api<AlbumCard[]>("/api/albums")).filter(a => !a.smart && (a.mine || a.others_add));
  if (!here()) return;
  if ($maybe("#albPick")) return;          // pressed twice before the albums had come: its box is open already, not a second one over it
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal"><h2>Add ${ids.length} to an album</h2>
    <select id="albPick" aria-label="Album" style="width:100%">${list.map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join("")}<option value="">A new album…</option></select>
    <input id="albNew" placeholder="New album's name" style="width:100%;margin-top:8px;${list.length ? "display:none" : ""}">
    <div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button><button class="primary" data-m="ok">Add</button></div></div>`;
  const sel = bg.querySelector<HTMLSelectElement>("#albPick"), nw = bg.querySelector<HTMLInputElement>("#albNew"), ok = bg.querySelector<HTMLButtonElement>('[data-m="ok"]');
  sel?.addEventListener("change", () => { if (nw) nw.style.display = sel.value ? "none" : ""; });
  bg.onclick = e => guard(async () => {
    const m = tgtEl(e).dataset.m;
    if (e.target === bg || m === "cancel") { bg.remove(); return; }
    if (m !== "ok" || !ok) return;
    let aid = Number(sel?.value || 0);
    ok.disabled = true;                 // until the NAS has answered: pressed again, it made a second album by that name
    try {
      if (!aid) {
        const name = (nw?.value ?? "").trim(); if (!name) { toast("Give the new album a name"); return; }
        aid = (await api<{ id: number }>("/api/albums", { method: "POST", body: { name, items: ids } })).id;
        bg.remove(); toast(`Made the album ${name}`); return;
      }
      const r = await api<{ added: number }>(`/api/albums/${aid}`, { method: "PUT", body: { add: ids } });
      bg.remove(); toast(`Added ${r.added} to ${list.find(a => a.id === aid)?.name ?? "the album"}`);
    } finally { ok.disabled = false; }
  });
  document.body.appendChild(bg);
}

/** Turn the search on screen into a smart album */
export async function saveSmart(params: Record<string, string>) {
  const keep = Object.fromEntries(Object.entries(params).filter(([k, v]) => v && k in SMART_LABEL));
  // An order alone is nothing to look for: the album would hold every file, and the NAS says no to that
  if (!Object.keys(keep).some(k => k !== "sort")) { toast("Search for something first, then save it as a smart album"); return; }
  const name = prompt("Name this smart album:", keep.q || ""); if (!name?.trim()) return;
  const here = sameAddress(), r = await api<{ id: number }>("/api/albums", { method: "POST", body: { name: name.trim(), smart: keep } });
  toast(`Made the smart album ${name.trim()}`); if (here()) location.hash = `#/albums/${r.id}`;
}

export async function viewShared() {
  const here = onPage("shared"), d = await api<SharedPage>("/api/shared");
  if (!here()) return;
  A.users = d.users;
  const byPath = new Map<string, string[]>();
  for (const m of d.mine) byPath.set(m.path, [...(byPath.get(m.path) ?? []), m.user_name ?? ""]);
  // Both sections empty: each says so with its picture, smaller than a page's (.shnone) so both are seen at once
  const bare = !d.folders.length && !d.albums.length && !d.mine.length;
  const none = (title: string, text = "") => bare ? `<div class="shnone">${emptyHTML("link", title, text)}</div>` : `<div class="empty">${title}. ${text}</div>`;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Shared</h2></div>
    <p class="muted small">Folders and albums the accounts on this NAS share with each other. A shared folder shows in Browse and search as if it were yours; a shared album shows here and in Albums. (To send a link to someone without an account, use “Share a link…” in a file's details.)</p>
    <h3>Shared with you</h3>
    ${d.folders.length || d.albums.length ? `<div class="list">${d.folders.map(f => `<div class="it row"><span>${icon("folder")}</span><a class="grow" href="${browseLink(f.path)}">${esc(f.path)}</a><span class="muted small">from ${esc(f.shared_by ?? "")}</span></div>`).join("")}
      ${d.albums.map(a => `<div class="it row"><span>${icon("album")}</span><a class="grow" href="#/albums/${a.id}">${esc(a.name)}</a><span class="muted small">from ${esc(a.shared_by ?? "")}</span></div>`).join("")}</div>` : none("Nothing shared with you yet")}
    <h3>You've shared</h3>
    ${d.mine.length ? `<div class="list">${[...byPath].map(([path, who]) => `<div class="it row"><span>${icon("folder")}</span><a class="grow" href="${browseLink(path)}">${esc(path)}</a><span class="muted small">with ${esc(who.join(", "))}</span>
        ${d.mine.filter(m => m.path === path).map(m => `<button class="sm ghost" data-act="unshareFolder" data-id="${m.id}" title="Stop sharing with ${esc(m.user_name ?? "")}">Stop (${esc(m.user_name ?? "")})</button>`).join("")}</div>`).join("")}</div>` : none("You haven't shared a folder", "Open one in Browse and choose “Share with people…”.")}`;
}

export async function shareFolder(path: string) {
  const ids = await pickUsers(`Share “${path || "the top folder"}”`, [], "They'll see this folder (and what's inside it) in Browse and search. What they can change depends on their account.");
  if (!ids) return;
  if (!ids.length) { toast("Nobody picked"); return; }
  await api("/api/shared/folders", { method: "POST", body: { path, users: ids } }); toast("Shared");
}

/** A file in the album ticked, or its tick taken away: the count in the bar goes along */
const tick = (id: number, on: boolean) => {
  if (on) S.sel.add(id); else S.sel.delete(id);
  albumBar();
};

export const actions = {
  // A button that makes an album waits until the NAS has answered: pressed again meanwhile, it made a second one by the same name.
  // (Asked here too whether it waits: a press on the sign inside a button that waits still gets here in some browsers)
  albumNew: el => guard(async () => { if (el.disabled) return; const name = prompt("Album name:"); if (!name?.trim()) return; el.disabled = true;
    try { const here = sameAddress(), r = await api<{ id: number }>("/api/albums", { method: "POST", body: { name: name.trim() } }); if (here()) location.hash = `#/albums/${r.id}`; } finally { el.disabled = false; } }),
  albumNewSmart: () => { toast("Search for what the album should hold, then choose Save as smart album"); location.hash = "#/search"; },
  albumOpen: el => {
    const a = A.page?.album, it = A.page?.items.find(x => x.id === Number(el.dataset.id)); if (!a || !it) return;
    if (S.selecting) { const ck = el.querySelector<HTMLInputElement>(".ck"); if (ck) { ck.checked = !ck.checked; tick(it.id, ck.checked); } return; }
    show(it.id);
  },
  albumDate: () => editTicked(dateBox),
  albumPlace: () => editTicked(placeBox),
  albumRating: () => editTicked(ratingBox),
  albumPick: (el, e) => { e.stopPropagation(); tick(Number(el.dataset.id), el.checked); },
  albumSelect: el => { S.selecting = !S.selecting; S.sel.clear(); viewAlbum(Number(el.dataset.id)); },
  // What's ticked is noted as it's pressed: by the time the NAS has answered, another page may be open, with ticks of its own
  albumRemove: el => guard(async () => { if (!S.sel.size) return; const ids = [...S.sel], here = sameAddress(); await api(`/api/albums/${el.dataset.id}`, { method: "PUT", body: { remove: ids } }); toast(`Took out ${ids.length}`);
    if (here()) { S.sel.clear(); S.selecting = false; again(Number(el.dataset.id)); } }),
  albumMore: el => guard(() => viewAlbum(Number(el.dataset.id), true)),
  albumRename: el => guard(async () => { const name = prompt("New name:", A.page?.album.name ?? ""); if (!name?.trim()) return; await api(`/api/albums/${el.dataset.id}`, { method: "PUT", body: { name: name.trim() } }); again(Number(el.dataset.id)); }),
  albumDelete: el => guard(async () => { if (!confirm("Delete this album? The files in it stay where they are.")) return; const here = sameAddress(); await api(`/api/albums/${el.dataset.id}`, { method: "DELETE" });
    if (here()) location.hash = "#/albums"; else $maybe(`a.albumcard[href="#/albums/${el.dataset.id}"]`)?.remove(); }),        // back at the list by then: its card goes
  albumShare: el => guard(async () => {
    const ids = await pickUsers("Share this album", (A.page?.shared_with ?? []).map(u => u.id), "They'll see it under Shared and Albums, with its photos, even ones outside their own folders."); if (!ids) return;
    await api(`/api/albums/${el.dataset.id}/share`, { method: "PUT", body: { users: ids } }); toast(ids.length ? "Shared" : "Not shared with anyone now"); again(Number(el.dataset.id));
  }),
  albumAddOne: el => guard(() => addToAlbum([Number(el.dataset.id)])),
  albumAddSel: () => guard(() => addToAlbum([...S.sel])),
  saveSmart: el => guard(async () => { if (el.disabled) return; el.disabled = true; try { await saveSmart(S.params as unknown as Record<string, string>); } finally { el.disabled = false; } }),
  shareFolderHere: el => guard(() => shareFolder(el.dataset.path ?? "")),
  unshareFolder: el => guard(async () => { await api(`/api/shared/folders/${el.dataset.id}`, { method: "DELETE" }); toast("Stopped sharing"); viewShared(); }),
} satisfies Actions;
