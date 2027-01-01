import { addonDrawer } from "./addons";
import { archiveButtons, archiveClosed, archiveDrawn, isArchive } from "./archive";
import { markInChat } from "./ask";
import { fileMenu, fileRows, menuKeys, type MenuAct, type Own } from "./filemenu";
import { keptButton } from "./offline";
import { facesInPhoto } from "./people";
import { remindersHTML } from "./automations";
import { inPlace, openPlayer, type InPlace } from "./player";
import { damagedHTML, versionsHTML } from "./safety";
import type { Actions, Address, Item, PdfForm } from "./types";
import { $, $$, $maybe, KIND_LABEL, api, dirOf, esc, fmtBytes, fmtDate, fmtDateTime, guard, icon, isPhone, need, tgt, toast, typeName } from "./dom";
import { dueChip, extBadge, itemHTML, money, updateBulk } from "./items";
import { rerenderItems } from "./events";
import { cameraRows, detailRows } from "./photos";
import { inTurn, pref } from "./prefs";
import { addonRole, can, mayOpen, parseHash, runsIt } from "./router";
import { partsHTML } from "./shots";
import { S, view } from "./state";

/** How far the NAS is with a file, for a person: the NAS's own words for it (items.status) say little. The iPhone app says the same */
const STATUS_WORDS: Record<string, string> = { new: "Waiting to be read", extracted: "Read, waiting for its tags", done: "Fully processed", error: "Couldn't be read" };

/** What is known about a file, as text: for an account that may look but not change it, which the NAS would refuse every box */
const knownRows = (it: Item) => [["Title", esc(it.title)], ["Document type", esc(it.doc_type && typeName(it.doc_type))], ["From", esc(it.correspondent)], ["Amount", money(it.amount)],
  ["Document date", fmtDate(it.doc_date)], ["Ends / due", fmtDate(it.expires)], ["Category", esc(it.category)], ["Tags", esc((it.tags ?? []).join(", "))]]
  .map(([k, v]) => v ? `<div>${k}</div><div>${v}</div>` : "").join("");

let asked = 0;       // goes up with each file that's asked for, and when the details are closed, as they are when a page is left
let coming: number | null = null;       // the file whose details are on their way: from the press until the NAS has answered, or they're closed

/** The document types to pick from, under their headings */
function typeOptions(now: string | null | undefined) {
  const one = (t: string) => `<option value="${esc(t)}" ${now === t ? "selected" : ""}>${esc(typeName(t))}</option>`;
  const groups = S.cfg.doc_type_groups ?? [], had = new Set(groups.flatMap(g => g.types));
  return groups.map(g => `<optgroup label="${esc(g.label)}">${g.types.map(one).join("")}</optgroup>`).join("") + (S.cfg.doc_types ?? []).filter(t => !had.has(t)).map(one).join("");
}

let video: InPlace | null = null;
const stopVideo = () => { video?.stop(); video = null; };
/** A video in the details: as it is, or converted by the NAS where this browser can't play it (player.ts) */
function playHere(v: HTMLVideoElement, id: number, src: string, ext: string) {
  const box = v.parentElement, say = box?.querySelector<HTMLElement>(".pvsay");
  if (!box || !say) return;
  const me = video = inPlace(v, { id, src, ext, say: (s, why) => {
    say.hidden = s === "idle" || s === "playing";
    say.innerHTML = s === "wait" ? `${icon("spin")} Getting this video ready…` : s === "convert" ? `<button class="sm primary">${icon("play")} Play</button><span>The NAS converts it for this browser.</span>`
      : s === "failed" ? `<span>${esc(why)}</span><button class="sm">Try again</button>` : "";
    say.querySelector("button")?.addEventListener("click", () => me?.play());
  } });
}

/** The tab that was open, kept while going from file to file */
let lastTab = "details";

export async function openPreview(id: number) {
  coming = id;
  const n = ++asked, it = await api<Item>("/api/items/" + id).finally(() => { if (n === asked) coming = null; });
  if (n !== asked) return;         // another file was opened since, or another page: this one's details would lie over it
  const typing = stillOpen(id) ? $maybe<HTMLInputElement>("#pvtag")?.value : "";        // the same file's details, drawn again: a tag that's being typed stays
  S.current = it;
  stopVideo();
  const pv = $("#pv");
  const file = `/api/file/${it.id}`, phone = isPhone();
  const ext = (it.ext || "").toLowerCase();
  let media = "";
  if (it.kind === "image") media = [".jpg", ".jpeg", ".png", ".gif", ".webp"].includes(ext) ? `<img src="${file}" alt="">` : `<img src="/api/thumb/${it.id}?size=large" alt="" data-fallback="${esc(ext.slice(1))}">`;
  if (it.kind === "image" && it.live_id && pref("photos.live")) media = `<div class="lbmedia islive" data-live-src="/api/file/${it.live_id}">${media}<span class="livebadge">LIVE</span></div><div class="muted small">Live Photo: press and hold to play.</div>`;
  else if (it.kind === "pdf") media = phone ? `<img src="/api/thumb/${it.id}" alt="" data-fallback="pdf">` : `<iframe src="${file}" title="Preview"></iframe>`;
  else if (it.kind === "video" && [".mp4", ".mov", ".m4v", ".webm"].includes(ext)) media = `<div class="pvvid"><video controls playsinline preload="metadata" poster="/api/thumb/${it.id}?size=large"></video><div class="pvsay" role="status" hidden></div></div>`;
  else if (it.kind === "audio") media = `<div class="audiopv"><img src="/api/thumb/${it.id}?size=large" alt="" onerror="this.remove()"><audio controls preload="none" src="${file}"></audio></div>`;
  else if (it.kind === "video") media = `<img src="/api/thumb/${it.id}?size=large" alt="" data-fallback="${esc(ext.slice(1))}">`;
  else if ((S.cfg.thumb_exts || []).includes(ext)) media = `<img src="/api/thumb/${it.id}?size=large" alt="" data-fallback="${esc(ext.slice(1))}">`;
  // What's in an archive is told by Look inside, not listed a second time above its name
  const text = !media && !isArchive(it) && it.text_preview ? `<pre>${esc(it.text_preview)}${(it.text_len ?? 0) > 8000 ? "\n…" : ""}</pre>` : "";
  const words = !!media && !!it.text_preview;
  const edit = can("organize", it.path);
  // Who may only look reads all that's known about it in one place
  const tabs = [["details", "Details"], ...(edit ? [["file", "File info"]] : []), ...(words ? [["text", "Text in it"]] : [])] as [string, string][];
  const tab = tabs.some(t => t[0] === lastTab) ? lastTab : "details";
  const route = parseHash().route, inList = (route === "browse" || route === "search") && S.results.some(r => r.id === it.id);
  const searchable = runsIt() && ext === ".pdf" && !it.pdf_lock && !it.conversion && !["done", "skipped", "queued"].includes(it.ocr_state ?? "");
  // The same list as on the file's row, with what only its details have
  const groups = fileMenu(it, {
    select: inList, inFolder: route === "browse" && dirOf(it.path) === S.browsePath,
    sensitive: it.kind === "image" || it.kind === "video" ? !!it.sensitive : undefined,
    vision: runsIt() && (it.kind === "pdf" || it.kind === "image") && !it.pdf_lock ? it.ocr_source === "vision" ? "Re-read with AI" : "Read with AI vision" : undefined,
    searchable,
  });
  const own: Own = {
    details: () => { lastTab = "details"; showTab(); $maybe("#pvp-details input", pv)?.focus(); },
    ...(inList ? { select: () => { closePreview(); S.selecting = true; S.sel.add(it.id); rerenderItems(); updateBulk(); } } : {}),
  };
  pv.innerHTML = `<header><div class="t pvwhere" title="${esc(it.path)}">${esc(dirOf(it.path) || it.name)}</div><button class="ghost" data-act="closePv" aria-label="Close">${icon("x")}</button></header>
    <div class="body">
      ${media ? `<div class="media">${media}</div>` : text || `<div class="media">${extBadge(it)}</div>`}
      <h2 class="pvtitle">${esc(it.title || it.name)}</h2>
      <div class="actions">
        ${isArchive(it) ? archiveButtons(it) : `<a class="btn primary" href="${file}" target="_blank" rel="noopener">Open</a>`}${it.kind === "video" && ![".mp4", ".mov", ".m4v", ".webm"].includes(ext) ? `<button data-act="pvPlay" data-id="${it.id}" data-n="${esc(it.title || it.name)}">${icon("play")} Play</button>` : ""}${can("share", it.path) ? `<button data-act="shareItem" data-id="${it.id}" data-name="${esc(it.name)}">${icon("link")} Share a link…</button>` : ""}<a class="btn" href="${file}?download=true">${icon("download")} Download</a>${it.kind === "pdf" && (edit || can("add", it.path)) ? `<button data-act="pdOpen" data-id="${it.id}" title="Reorder, remove or turn pages, sign, type, black out">${icon("pen")} Edit pages</button><span id="pvform" hidden></span>` : ""}${addonDrawer(it, addonRole())}
        <details class="pvmore"><summary aria-haspopup="menu">More</summary><div role="menu" aria-label="More">${fileRows(groups, it, own)}</div></details>
      </div>
      ${isArchive(it) ? `<div id="pvarc"></div>` : ""}
      ${it.kind === "image" ? `<div id="pvfaces" data-item="${it.id}"></div>` : ""}
      ${shippingHTML(it)}
      ${pdfLockHTML(it)}
      ${it.ocr_state === "queued" ? `<div class="note small">Making this a searchable PDF… (a minute or two)</div>` : ""}
      ${it.ocr_state === "failed" && !it.pdf_lock ? `<div class="note small err">Couldn't make it searchable: ${esc(it.ocr_error || "")}</div>` : ""}
      ${it.conversion ? `<div class="note small">Searchable PDF made by Nasby. The original is kept in <code>${esc(it.conversion.original)}</code>. ${runsIt() ? `<button class="sm" data-act="restoreOrig" data-id="${it.conversion.id}">Restore original</button>` : ""}</div>` : ""}
      ${it.suggestion ? `<div class="note small">Suggested move to <b>${esc(it.suggestion.to_path)}</b>, waiting in ${mayOpen("review") ? '<a href="#/review">Review</a>' : "Review"}.</div>` : ""}
      ${damagedHTML(it)}
      ${tabs.length > 1 ? `<div class="pvtabs" role="tablist">${tabs.map(([k, label]) => `<button role="tab" id="pvtab-${k}" aria-controls="pvp-${k}" aria-selected="${k === tab}" data-act="pvTab" data-v="${k}">${label}</button>`).join("")}</div>` : ""}
      <div id="pvp-details" role="tabpanel" aria-labelledby="pvtab-details" ${tab === "details" ? "" : "hidden"}>
      ${edit ? `<div class="details">
        <div class="field span2"><label>Title</label><input data-d="title" value="${esc(it.title || "")}" placeholder="${esc(it.name)}"></div>
        <div class="field"><label>Document type</label><select data-d="doc_type"><option value="">(none)</option>${typeOptions(it.doc_type)}</select></div>
        <div class="field"><label>From</label><input data-d="correspondent" value="${esc(it.correspondent || "")}" placeholder="Company or person"></div>
        <div class="field"><label>Amount</label><input data-d="amount" inputmode="decimal" value="${it.amount != null ? esc(it.amount) : ""}" placeholder="0.00"></div>
        <div class="field"><label>Document date</label><input data-d="doc_date" type="date" value="${esc(it.doc_date || "")}"></div>
        <div class="field span2"><label>Ends / due ${dueChip(it.expires)}</label><input data-d="expires" type="date" value="${esc(it.expires || "")}"></div>
      </div>
      <div id="pvrem" class="pvrem"></div>
      ${it.summary !== undefined ? `<div class="field"><label>Summary ${it.locked ? "· edited" : ""}</label><textarea id="pvsum" rows="3" placeholder="No summary yet">${esc(it.summary || "")}</textarea></div>` : ""}
      <div class="field"><label>Category</label><select id="pvcat"><option value="">(none)</option>${S.cfg.categories.map(c => `<option ${it.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
      <div class="field"><label>Tags</label><div class="tagbox" id="pvtags">${(it.tags || []).map(t => `<span class="chip">${esc(t)}<button data-act="rmTag" data-v="${esc(t)}" aria-label="Remove tag">${icon("x")}</button></span>`).join("")}<input id="pvtag" placeholder="add tag, Enter" enterkeyhint="done"></div></div>
      ${it.locked ? `<div class="small muted">${icon("lock")} You've edited this file, so the AI won't overwrite its tags or category.</div>` : ""}` : it.summary ? `<p class="small">${esc(it.summary)}</p>` : ""}
      ${edit ? `</div>
      <div id="pvp-file" role="tabpanel" aria-labelledby="pvtab-file" ${tab === "file" ? "" : "hidden"}>` : ""}
      <div class="kv">
        ${edit ? "" : knownRows(it)}
        <div>Location</div><div>${esc(it.path)}</div>
        <div>Type</div><div>${esc(KIND_LABEL[it.kind ?? ""] || it.kind || "")} ${esc(ext)}</div>
        <div>Size</div><div>${fmtBytes(it.size)}</div>
        ${it.parts?.length ? `<div>Photo's files</div><div>${partsHTML(it)}</div>` : ""}
        <div>Modified</div><div>${it.mtime ? fmtDateTime(it.mtime) : ""}</div>
        ${cameraRows(it.meta)}${detailRows(it.meta)}
        <div>Status</div><div>${esc(STATUS_WORDS[it.status ?? ""] || it.status)}${it.ocr_source === "vision" ? " · text read by AI vision" : ""}${it.error ? ` · <span class="err">${esc(it.error)}</span>` : ""}</div>
      </div>
      ${versionsHTML(it)}
      ${it.copies && it.copies.length ? `<h3>Identical copies (${it.copies.length})</h3>${it.copies.map(c => `<div class="small"><a href="javascript:void 0" data-act="open" data-id="${c.id}">${esc(c.path)}</a></div>`).join("")}` : ""}
      </div>
      ${words ? `<div id="pvp-text" role="tabpanel" aria-labelledby="pvtab-text" ${tab === "text" ? "" : "hidden"}><pre>${esc(it.text_preview)}${(it.text_len ?? 0) > 8000 ? "\n…" : ""}</pre></div>` : ""}
    </div>`;
  pv.classList.add("open"); pv.setAttribute("aria-hidden", "false");
  const vid = $maybe<HTMLVideoElement>("#pv .pvvid video");
  if (vid) playHere(vid, it.id, file, ext);
  markOpen(it.id);
  archiveDrawn(it);
  const more = $<HTMLDetailsElement>("#pv .pvmore"), rows = more.lastElementChild as HTMLElement;
  more.ontoggle = () => { if (more.open) { rows.scrollIntoView({ block: "nearest" }); $maybe("[role=menuitem]", rows)?.focus({ preventScroll: true }); } };
  menuKeys(rows, () => { more.open = false; $("summary", more).focus(); });
  // More closes when something in it is chosen, or on a click elsewhere in the panel
  pv.onclick = e => {
    const m = $maybe<HTMLDetailsElement>("#pv .pvmore"); if (m?.open && !(e.target as Element).closest(".pvmore>summary")) m.open = false;
    void own[(e.target as Element).closest<HTMLElement>(".pvmore [data-menu]")?.dataset.menu as MenuAct]?.();
  };
  const kept = $maybe('#pv [data-act="keepOffline"]'); if (kept) void keptButton(kept);
  const rem = $maybe("#pvrem"); if (rem) remindersHTML(it.id, it.expires).then(h => { if (rem.isConnected) rem.innerHTML = h; });
  const pf = $maybe("#pvform");
  if (pf) api<PdfForm>(`/api/pdf/${it.id}/form`).then(f => { if (pf.isConnected && f.fields.some(x => !x.readonly)) pf.outerHTML = `<a class="btn" href="#/form/${it.id}">${icon("check")} Fill in form</a>`; }).catch(() => {});
  const fw = $maybe("#pvfaces");
  if (fw) facesInPhoto(it.id).then(h => { if (h && fw.isConnected) fw.innerHTML = h; });
  if (!edit) return;          // the rest is for the boxes
  $("#pvcat").onchange = e => saveItem({ category: tgt(e).value });
  $$<HTMLInputElement>("[data-d]", pv).forEach(el => el.onchange = () => saveItem({ [el.dataset.d ?? ""]: el.value.trim() }));
  const lk = $maybe<HTMLFormElement>("#pvlock"); if (lk) lk.onsubmit = e => { e.preventDefault(); void openLocked(it.id); };
  const sum = $("#pvsum"); if (sum) sum.onchange = e => saveItem({ summary: tgt(e).value });
  $("#pvtag").onkeydown = e => {
    const box = tgt(e), v = box.value.trim(); if (e.key !== "Enter" || !v) return;
    e.preventDefault(); box.value = "";           // the next one can be typed while this one is on its way
    changeTags(it.id, now => [...now, v]).then(ok => { if (!ok && box.isConnected && !box.value) box.value = v; });
  };
  if (typing) $<HTMLInputElement>("#pvtag").value = typing;
}

function showTab() {
  $$("#pv [role=tab]").forEach(t => t.setAttribute("aria-selected", String(t.dataset.v === lastTab)));
  $$("#pv [role=tabpanel]").forEach(p => { p.hidden = p.id !== `pvp-${lastTab}`; });
}

/** A tag is added to a file, or taken off. Its tags go to the NAS all together, so each change is made to what the file has by then, read
 *  again first, and is through before the next begins: a second tag typed before the NAS had answered the first went out with the list from
 *  before, and took the first one off again, though both said "Saved". It's for the file `id`, whichever is open by its turn. */
const changeTags = (id: number, how: (now: string[]) => string[]) => guard(() => inTurn(async () =>
  saveItem({ tags: how((await api<Item>("/api/items/" + id)).tags ?? []) }, true, id)));

/** The package a label or an order email is about, with a link to the carrier's own tracking page */
function shippingHTML(it: Item) {
  const s = it.shipping; if (!s) return "";
  const who = (label: string, a?: Address | null) => a ? `<div><span class="muted">${label}</span> ${[a.name, a.company, a.street, [a.city, a.state, a.zip].filter(Boolean).join(" "), a.country].filter(Boolean).map(esc).join(", ")}</div>` : "";
  return `<div class="note small shipnote"><div class="row"><div class="grow"><b>${esc(s.carrier_name)}${s.service ? ` ${esc(s.service)}` : ""}</b>${s.direction ? ` <span class="chip">${esc(s.direction)}</span>` : ""}${s.number ? `<br><code>${esc(s.number)}</code>` : ""}</div>
    ${s.url ? `<a class="btn primary sm" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer" title="${s.direct ? `Opens ${esc(s.carrier_name)}'s own page with this number` : "Opens 17TRACK, which follows this carrier's packages"}">Track package</a>` : ""}</div>
    ${who("From", s.from)}${who("To", s.to)}${s.weight ? `<div class="muted">${esc(s.weight)}</div>` : ""}</div>`;
}

/** A PDF that needs a password: ask for it, or say what was decided */
function pdfLockHTML(it: Item) {
  if (it.pdf_lock === "open") return `<div class="note small">${icon("lock")} This PDF has a password. Nasby read it with the one you typed, which wasn't saved.</div>`;
  if (!it.pdf_lock) return "";
  if (!can("organize", it.path)) return `<div class="note small">${icon("lock")} This PDF needs a password, so it's filed by its name.</div>`;
  return `<form class="note small" id="pvlock"><div>${icon("lock")} <b>This PDF needs a password.</b> ${it.pdf_lock === "skip" ? "You skipped it, so it's filed by its name. You can still type the password." : "Type it to have the file read and filed, or skip it to leave it filed by its name."}</div>
    <div class="row" style="margin-top:8px"><input id="pvlockpw" type="password" autocomplete="off" maxlength="1024" placeholder="The PDF's password" aria-label="The PDF's password" style="flex:1;min-width:140px"><button class="primary sm" type="submit">Read it</button>${it.pdf_lock === "ask" ? `<button class="sm" type="button" data-act="pdfSkip" data-id="${it.id}">Skip</button>` : ""}</div>
    <div class="muted" style="margin-top:6px">The password is used once and not saved. The file stays locked; its words are kept in Nasby so Search finds them.</div></form>`;
}

async function openLocked(id: number) {
  const box = $<HTMLInputElement>("#pvlockpw"), password = box.value;
  if (!password) { box.focus(); return; }
  const go = $$<HTMLButtonElement>("#pvlock button"); go.forEach(b => { b.disabled = true; });
  await guard(async () => {
    const r = await api<{ words: number; copies: number }>(`/api/items/${id}/pdf-password`, { method: "POST", body: { password } });
    toast((r.words ? "Read. It's filed again in a moment." : "It opened, but there are no words in it to read.") + (r.copies ? ` Its ${r.copies === 1 ? "identical copy was" : `${r.copies} identical copies were`} read too.` : ""), 4500);
    if (stillOpen(id)) await openPreview(id);
  });
  go.forEach(b => { b.disabled = false; });
}

/** Whether these are the details on the screen. Asked once something has been done to the file: they may have been closed since, or be another file's */
/** A picture was marked as sensitive, or isn't any more: what the page behind its details shows of it is covered, or shown,
 *  at once, as it will be when the page is opened again. */
export function showMarked(id: number, on: boolean) {
  const how = pref("photos.sensitive"), kept = S.byId.get(id);
  if (kept) kept.sensitive = on;
  markInChat(id, on);
  if (how === "show") return;
  for (const a of view().querySelectorAll(`.pgrid a[data-id="${id}"]`)) {
    if (on && how === "hide") a.remove(); else { a.classList.remove("unsens"); a.classList.toggle("sens", on && how === "blur"); }
  }
  const card = $maybe(`#results .it[data-id="${id}"]`); if (card && kept) card.outerHTML = itemHTML(kept);
}

// Not while another file's details are on their way: those come in their place. Closed, as they are for a file that was deleted or renamed, or
// drawn again, that would count against the file pressed since: it didn't open, and had to be pressed again.
export const stillOpen = (id: number) => $("#pv").classList.contains("open") && S.current?.id === id && (coming ?? id) === id;

/** Saves edits to the open file, or to the file `id`; reopen redraws the drawer with what came back. It says whether they were saved. */
export async function saveItem(patch: Partial<Record<keyof Item, unknown>>, reopen = false, id?: number) {
  return await guard(async () => {
    const it = await api<Item>("/api/items/" + (id ?? need(S.current).id), { method: "PATCH", body: patch });
    if (S.current?.id === it.id) S.current = it;       // not once another file is open: what's typed there would be saved to this one
    toast("Saved");
    const old = S.byId.get(it.id); if (old) Object.assign(old, { tags: it.tags, category: it.category, summary: it.summary, title: it.title, doc_type: it.doc_type, correspondent: it.correspondent, amount: it.amount, doc_date: it.doc_date, expires: it.expires, locked: true });
    const card = $(`#results .it[data-id="${it.id}"]`); if (card && old) card.outerHTML = itemHTML(old);
    if (reopen && stillOpen(it.id)) { await openPreview(it.id); $("#pvtag")?.focus(); }
    return true;
  });
}

/** Marks the row of the file whose details are open. In a wide window Browse's and Search's lists make room for them (.pvdock in app.css) */
function markOpen(id: number | null) {
  $$("#results .it.on").forEach(x => x.classList.remove("on"));
  if (id !== null) $$(`#results .it[data-id="${id}"]`).forEach(x => x.classList.add("on"));
  const root = document.documentElement, route = parseHash().route;
  // Search has its filters beside the list too: it docks only where the list keeps 420 px (380 + 12 go to the details)
  const room = () => ($maybe("#results")?.clientWidth ?? 0) - (root.classList.contains("pvdock") ? 0 : 392) >= 420;
  root.classList.toggle("pvdock", id !== null && (route === "browse" || route === "search" && room()));
}

export function closePreview() { asked++; coming = null; stopVideo(); archiveClosed(); markOpen(null); const pv = $("#pv"); pv.classList.remove("open"); pv.setAttribute("aria-hidden", "true"); setTimeout(() => { if (!pv.classList.contains("open")) pv.innerHTML = ""; }, 250); }

// What this page's buttons and links do (see events.ts)
export const actions = {
  pvTab: el => { lastTab = el.dataset.v ?? "details"; showTab(); },
  pvPlay: el => guard(() => openPlayer({ id: Number(el.dataset.id), title: el.dataset.n ?? "", at: 0, queue: [] })),
  pdfSkip: el => guard(async () => { const id = Number(el.dataset.id); await api(`/api/items/${id}/pdf-password`, { method: "POST", body: { skip: true } }); toast("Skipped: it stays filed by its name"); if (stillOpen(id)) await openPreview(id); }),
  searchable: () => guard(async () => { const id = need(S.current).id; await api(`/api/items/${id}/searchable`, { method: "POST" }); toast("Queued: it'll be a searchable PDF in a minute or two."); if (stillOpen(id)) await openPreview(id); }),
  restoreOrig: el => guard(async () => {
    if (!confirm("Put the original file back? The searchable copy goes to the Trash.")) return;
    const id = need(S.current).id; await api(`/api/conversions/${el.dataset.id}/restore`, { method: "POST" }); toast("Original restored"); if (stillOpen(id)) await openPreview(id);
  }),
  markSensitive: el => guard(async () => {
    const id = Number(el.dataset.id), on = el.dataset.on === "1";
    await api(`/api/items/${id}/sensitive`, { method: "POST", body: { on } });
    showMarked(id, on);
    S.photosMoved?.([id]);          // on Photos, its month is asked for again
    toast(on ? `Marked as sensitive: ${pref("photos.sensitive") === "show" ? "it's still shown, by your Photos options" : pref("photos.sensitive") === "blur" ? "it's blurred now" : "it's hidden now"}` : "Marked as not sensitive");
    el.dataset.on = on ? "" : "1"; (el.querySelector("span") ?? el).textContent = on ? "Not sensitive" : "Mark as sensitive";
  }),
  open: el => {
    // Browse's options can make clicking a file download it instead
    if (pref("browse.click") === "download" && parseHash().route === "browse" && el.closest("#results")) { location.href = `/api/file/${el.dataset.id}?download=true`; return; }
    guard(() => openPreview(Number(el.dataset.id)));
  },
  rmTag: el => { const id = S.current?.id; if (id) changeTags(id, now => now.filter(t => t !== el.dataset.v)); },
} satisfies Actions;
