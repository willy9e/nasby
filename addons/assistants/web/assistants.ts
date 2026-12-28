// Assistants: the AI apps that may look and suggest, what each has read, and connecting one (see addon_assistants/)
import type { Actions } from "@core/types";
import { $, $$, $maybe, api, emptyHTML, esc, fmtDate, fmtDateTime, fmtTime, guard, icon, localDay, toast } from "@core/dom";
import { pickFolder } from "@core/browse";
import { onPage } from "@core/state";

type App = "claude" | "code" | "ollama" | "lm" | "other";
interface Read { id: number | null; path: string | null; at: string }
interface Assistant {
  id: number; name: string; app: App; folders: string[]; created_at: string; last_used: string | null; off_at: string | null;
  read_today: number; waiting: number; reads: Read[];
}
interface List { url: string; assistants: Assistant[] }
interface Made { id: number; key: string; url: string }

/** For each app: what it's called, the name offered for it, and where the text of the files goes, in short and in full */
const APPS: Record<App, { label: string; name: string; goes: string; row: string; says: string }> = {
  claude: { label: "Claude on a computer", name: "Claude on my Mac", goes: "goes to Anthropic", row: "what it reads goes to Anthropic",
    says: "What it reads goes to Anthropic, the company behind Claude. Nasby can't take that back." },
  code: { label: "Claude Code", name: "Claude Code", goes: "goes to Anthropic", row: "what it reads goes to Anthropic",
    says: "What it reads goes to Anthropic, the company behind Claude. Nasby can't take that back." },
  ollama: { label: "Ollama", name: "Ollama on my Mac", goes: "depends on the model", row: "stays on that computer, unless you pick a cloud model",
    says: "With a model you downloaded, what it reads stays on that computer. With one of Ollama's cloud models, it goes to Ollama." },
  lm: { label: "LM Studio", name: "LM Studio", goes: "stays on that computer", row: "stays on that computer, while the model runs there",
    says: "What it reads stays on that computer, as long as the model runs there too." },
  other: { label: "Another app", name: "My assistant", goes: "depends on the app", row: "where what it reads goes depends on the app",
    says: "Where the text of your files goes depends on the app. Check that before you connect it." },
};

/** Whether this page was opened at an address that only home or one's own devices can reach. Anywhere else, only the key stands between the internet and the files */
function privateAddress(host = location.hostname): boolean {
  const h = host.toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
  if (h.includes(":")) return h === "::1" || /^f[cd][0-9a-f]{2}:/.test(h) || /^fe[89ab][0-9a-f]:/.test(h);
  const ip = /^(\d+)\.(\d+)\.\d+\.\d+$/.exec(h);
  if (ip) { const a = Number(ip[1]), b = Number(ip[2]); return a === 10 || a === 127 || (a === 172 && b >= 16 && b < 32) || (a === 192 && b === 168) || (a === 100 && b >= 64 && b < 128); }
  return !h.includes(".") || /\.(localhost|local|lan|home\.arpa|internal|ts\.net)$/.test(h);
}
const openWarning = () => privateAddress() ? "" : `<p class="small warn-note">This address can be reached from the internet, where only the key protects your files.</p>`;

const isToday = (at: string) => localDay(new Date(at)) === localDay();
const when = (at: string) => isToday(at) ? fmtTime(at) : fmtDateTime(at);
const used = (at: string) => isToday(at) ? fmtTime(at) : localDay(new Date(at)) === localDay(new Date(Date.now() - 864e5)) ? "yesterday" : fmtDate(at);
const many = (n: number, one: string) => `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`;

function sees(folders: string[]): string {
  if (!folders.length) return "all your files";
  if (folders.length === 1) return folders[0];
  if (folders.length > 3) return `${folders.slice(0, 2).join(", ")} and ${folders.length - 2} more folders`;
  return `${folders.slice(0, -1).join(", ")} and ${folders[folders.length - 1]}`;
}

// ---------------------------------------------------------------- the list
let list: List = { url: "", assistants: [] };
/** The whole lists of what was read, for the rows where all of it was asked for */
const full = new Map<number, { reads: Read[]; total: number }>();

const readRow = (r: Read) => `<div class="asread"><span>${r.path === null ? `<span class="muted">A file that isn't here any more</span>` : esc(r.path)}</span><span class="muted">${esc(when(r.at))}</span></div>`;

function inside(a: Assistant): string {
  const all = full.get(a.id), reads = all?.reads ?? a.reads;
  const more = all ? (all.reads.length < all.total ? `<div class="asread"><a href="javascript:void 0" data-act="asMore" data-id="${a.id}">Show more (${(all.total - all.reads.length).toLocaleString()} left)</a></div>` : "")
    : reads.length ? `<div class="asread"><a href="javascript:void 0" data-act="asMore" data-id="${a.id}">Show all it has read</a></div>` : "";
  const today = a.off_at ? "" : a.read_today ? `Read today: ${many(a.read_today, "file")}` : reads.length ? "Read nothing today." : "";
  const none = reads.length ? "" : `<div class="small muted">It hasn't read any file${a.off_at ? "" : " yet"}.${a.last_used || a.off_at ? "" : " The key was shown only when you added it: if you didn't keep it, turn this off and connect again."}</div>`;
  const review = a.waiting ? `<a class="small right" href="#/review">${many(a.waiting, "suggestion")} in Review</a>` : "";
  const acts = a.off_at ? `<button class="sm" data-act="asRemove" data-id="${a.id}">Remove from list</button>`
    : `<button class="sm" data-act="asChange" data-id="${a.id}">Change what it sees</button><button class="sm danger" data-act="asOff" data-id="${a.id}">Turn off</button>`;
  return `${today ? `<div class="small muted astoday">${today}</div>` : ""}${none}${reads.map(readRow).join("")}${more}<div class="row wrap asacts">${acts}${review}</div>`;
}

function row(a: Assistant, open: boolean): string {
  const app = APPS[a.app] ?? APPS.other;
  const sub = a.off_at ? `Turned off ${fmtDate(a.off_at)}` : `Sees ${sees(a.folders)} · ${app.row}`;
  const state = a.off_at ? "" : a.last_used ? `<span class="small muted hide-sm">used ${esc(used(a.last_used))}</span>` : `<span class="small muted">Not connected yet</span>`;
  return `<details data-id="${a.id}"${a.off_at ? ` class="off"` : ""}${open ? " open" : ""}><summary><span class="tn">${icon("bot")}</span><span class="grow"><span class="name">${esc(a.name)}</span><span class="small muted assub">${esc(sub)}</span></span>${state}<span class="chev muted">▾</span></summary><div class="asin">${inside(a)}</div></details>`;
}

function draw() {
  if (!location.hash.startsWith("#/assistants")) return;
  const open = new Set($$<HTMLDetailsElement>("#assistants details[open]").map(d => Number(d.dataset.id)));
  const any = list.assistants.length > 0;
  view().innerHTML = `<div id="assistants" class="asst"><div class="toolbar phead"><h2>Assistants</h2>${any ? `<span class="right"><button class="sm primary asgo" data-act="asConnect">Connect</button></span>` : ""}</div>
    <p class="muted asintro">Let Claude or another AI app search and read your files, and suggest where they belong. Nothing moves until you approve it.</p>
    ${any ? list.assistants.map(a => row(a, open.has(a.id))).join("")
      : emptyHTML("bot", "No assistant connected", "Connect one, then ask it things like “list my insurance policies and what each costs”.", `<button class="primary" data-act="asConnect">Connect an assistant</button>`)}
    <p class="never small muted">${icon("shield")}<span>No assistant sees locked folders, other people's private folders or pictures marked sensitive. None can move, change, delete or share anything.</span></p></div>`;
}
const view = () => $("#view");

const load = async () => { list = await api<List>("/api/assistants"); };
const refresh = async () => { await load(); draw(); };

export async function viewAssistants() {
  const here = onPage("assistants");
  if (!$maybe("#assistants")) full.clear();          // opened anew: what was read since is asked for again
  await load();
  if (here()) draw();
}

const found = (id: string | undefined) => list.assistants.find(a => a.id === Number(id));

// ---------------------------------------------------------------- what it sees, in both dialogs
const seesHTML = (folders: string[]) => `<div class="field"><label>What it sees</label><select class="assees"><option value="">All your files</option><option value="1"${folders.length ? " selected" : ""}>Only some folders</option></select>
  <div class="chips asfolders"${folders.length ? "" : " hidden"}></div></div>`;

/** Makes the field work, and says what it holds: [] for all files, null when "some folders" has none yet (which mustn't pass for all) */
function seesField(box: HTMLElement, folders: string[]): () => string[] | null {
  const pick = [...folders], some = $<HTMLSelectElement>(".assees", box), chips = $(".asfolders", box);
  const chipsDraw = () => {
    chips.hidden = !some.value;
    chips.innerHTML = `${pick.map((f, i) => `<span class="chip">${esc(f)} <button type="button" data-drop="${i}" aria-label="Remove ${esc(f)}">×</button></span>`).join("")}<button type="button" class="sm asadd">Add a folder</button>`;
  };
  some.onchange = chipsDraw;
  chips.onclick = e => {
    const b = (e.target as HTMLElement).closest("button"); if (!b) return;
    if (b.dataset.drop !== undefined) { pick.splice(Number(b.dataset.drop), 1); chipsDraw(); return; }
    void guard(async () => {
      const f = await pickFolder("Which folder may it see?");
      if (f === null || !box.isConnected) return;
      if (f === "") { toast("Pick a folder, not the top of the NAS"); return; }
      if (!pick.includes(f)) pick.push(f);
      chipsDraw();
    });
  };
  chipsDraw();
  return () => !some.value ? [] : pick.length ? [...pick] : null;
}
const NO_FOLDER = "Add a folder, or choose All your files.";

function dialog(html: string): HTMLElement {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal asmodal">${html}</div>`;
  document.body.appendChild(bg);
  return bg;
}

function change(a: Assistant) {
  const bg = dialog(`<h3 style="margin-top:0">What ${esc(a.name)} sees</h3>${seesHTML(a.folders)}
    <div class="asfoot"><button data-x="cancel">Cancel</button><button class="primary" data-x="save">Save</button></div>`);
  const value = seesField(bg, a.folders);
  bg.onclick = e => {
    const x = e.target === bg ? "cancel" : (e.target as HTMLElement).closest<HTMLElement>("[data-x]")?.dataset.x;
    if (x === "cancel") bg.remove();
    if (x === "save") void guard(async () => {
      const folders = value();
      if (!folders) { toast(NO_FOLDER); return; }
      await api(`/api/assistants/${a.id}`, { method: "PUT", body: { folders } });
      bg.remove(); toast("Saved");
      await refresh();
    });
  };
}

// ---------------------------------------------------------------- connecting, in two steps
interface Draft { app: App; name: string; folders: string[]; made?: Made & { app: App; name: string; folders: string[] } }

/** The name offered for an app, with a number when another assistant has it */
function freeName(app: App, own?: number): string {
  const taken = new Set(list.assistants.filter(a => a.id !== own).map(a => a.name.toLowerCase())), base = APPS[app].name;
  let name = base, n = 2;
  while (taken.has(name.toLowerCase())) name = `${base} ${n++}`;
  return name;
}

function connect(d: Draft = { app: "claude", name: freeName("claude"), folders: [] }) {
  const bg = dialog(`<h3 style="margin-top:0">Connect an assistant</h3>
    <div class="aspick" role="radiogroup" aria-label="App">${(Object.keys(APPS) as App[]).map(k => `<label><input type="radio" name="asapp" value="${k}"${k === d.app ? " checked" : ""}>${APPS[k].label}<span class="small muted">${APPS[k].goes}</span></label>`).join("")}</div>
    <div class="field" style="margin-top:16px"><label>Name</label><input class="asname" maxlength="60" value="${esc(d.name)}"></div>
    ${seesHTML(d.folders)}<p class="small assays"></p>${openWarning()}
    <div class="asfoot"><button data-x="cancel">Cancel</button><button class="primary" data-x="next">Next</button></div>`);
  const value = seesField(bg, d.folders), name = $<HTMLInputElement>(".asname", bg);
  let app = d.app, offered = freeName(app, d.made?.id);
  const says = () => { const p = $(".assays", bg); p.textContent = APPS[app].says; p.className = `small assays ${app === "lm" ? "muted" : "warn-note"}`; };
  says();
  bg.addEventListener("change", e => {
    const r = e.target as HTMLInputElement; if (r.name !== "asapp") return;
    app = r.value as App; says();
    const next = freeName(app, d.made?.id);
    if (name.value === offered || !name.value.trim()) name.value = next;          // a name that was typed stays
    offered = next;
  });
  let busy = false;
  bg.onclick = e => {
    const x = e.target === bg ? "cancel" : (e.target as HTMLElement).closest<HTMLElement>("[data-x]")?.dataset.x;
    if (x === "cancel") { bg.remove(); if (d.made) void guard(refresh); }
    if (x === "next" && !busy) void guard(async () => {
      const folders = value(), typed = name.value.trim();
      if (!typed) { toast("Give it a name"); name.focus(); return; }
      if (!folders) { toast(NO_FOLDER); return; }
      busy = true;
      try { await make(d, app, typed, folders); }
      finally { busy = false; }
      if (!bg.isConnected) { await refresh(); return; }          // left while the key was being made: the row is there, not connected
      bg.remove();
      steps(d);
      await refresh();
    });
  };
}

/** Adds the assistant, or after Back keeps the one that was added, with its key. Another app is another assistant: the one that
 *  never connected goes, so it isn't left behind with a key nobody has. */
async function make(d: Draft, app: App, name: string, folders: string[]) {
  const was = d.made;
  if (was && was.app === app) {
    if (was.name !== name || was.folders.join("\n") !== folders.join("\n")) await api(`/api/assistants/${was.id}`, { method: "PUT", body: { name, folders } });
    d.made = { ...was, name, folders };
  } else {
    if (was) {
      await load();
      const old = list.assistants.find(a => a.id === was.id);
      if (old && !old.last_used) {
        if (!old.off_at) await api(`/api/assistants/${was.id}/off`, { method: "POST" });
        await api(`/api/assistants/${was.id}`, { method: "DELETE" });
      }
      delete d.made;
    }
    const made = await api<Made>("/api/assistants", { method: "POST", body: { name, app, folders } });
    d.made = { ...made, app, name, folders };
  }
  Object.assign(d, { app, name, folders });
}

const copy = (id: string, value: string, name: string) => `<div class="copybox"><input readonly id="${id}" value="${esc(value)}" aria-label="${name}" onclick="this.select()"><button class="sm" data-act="copyText" data-t="${id}">Copy</button></div>`;
const header = (key: string) => ({ Authorization: `Bearer ${key}` });
const keyed = (key: string) => `<li>Paste this as the key. It's shown only now.${copy("askey", key, "Key")}</li>`;

const STEPS_FOR: Record<App, (m: Made) => string> = {
  claude: m => `<li>Download the extension to that computer.<div class="asbtn"><a class="btn sm" href="/api/assistants/extension" download="nasby.mcpb">Download for Claude</a></div></li>
    <li>In the Claude app, open <b>Settings → Desktop app</b>, press <b>Manage</b> next to <b>Extensions</b>, and drag the file onto the page. Press <b>Install</b>.</li>${keyed(m.key)}`,
  code: m => `<li>Run this on that computer. The key in it is shown only now.${copy("ascmd", `claude mcp add --scope user --transport http nasby ${m.url} --header "Authorization: Bearer ${m.key}"`, "Command")}</li>`,
  ollama: () => `<li>Download this file and put it in your home folder on that computer. The key is in it, so don't pass it on.<div class="asbtn"><button class="sm" data-x="file">Download nasby.json</button></div></li>
    <li>Run this, and pick a model you downloaded that can use tools.${copy("ascmd", "ollama launch claude -- --mcp-config ~/nasby.json", "Command")}<div class="muted asbtn">It opens Claude Code in a terminal, running on Ollama. Ollama's own chat window can't connect to Nasby.</div></li>`,
  lm: m => `<li>On that computer, press this. LM Studio opens and asks whether to add Nasby.<div class="asbtn"><a class="btn sm" href="lmstudio://add_mcp?name=nasby&amp;config=${esc(encodeURIComponent(btoa(JSON.stringify({ url: m.url, headers: header(m.key) }))))}">Add to LM Studio</a></div></li>
    <li>Load a model that can use tools, and turn Nasby on in the chat.</li>`,
  other: m => `<li>Add an MCP server (Streamable HTTP) with this address.${copy("asurl", m.url, "Address")}</li>
    <li>Send the key as a header named <code>Authorization</code>. It's shown only now.${copy("askey", `Bearer ${m.key}`, "Header")}</li>`,
};

/** The file Ollama's Claude Code is started with. Made here, so the key goes nowhere again */
function download(m: Made) {
  const text = JSON.stringify({ mcpServers: { nasby: { type: "http", url: m.url, headers: header(m.key) } } }, null, 2);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "application/json" })); a.download = "nasby.json";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

function steps(d: Draft) {
  const made = d.made; if (!made) return;
  const bg = dialog(`<h3 style="margin-top:0">Set up ${esc(made.name)}</h3><ol class="small astep">${STEPS_FOR[made.app](made)}</ol>${openWarning()}
    <p class="small muted row aswait" role="status"><span class="spin"></span> Waiting for it to connect. It has to be at home or on your Tailscale.</p>
    <div class="asfoot"><button data-x="back">Back</button><button class="primary" data-x="done">Done</button></div>`);
  bg.dataset.once = "";          // the key is shown only now: neither Back nor Escape takes it away (main.ts, events.ts)
  bg.onclick = e => {
    const x = (e.target as HTMLElement).closest<HTMLElement>("[data-x]")?.dataset.x;
    if (x === "file") download(made);
    if (x === "back") { bg.remove(); connect(d); }
    if (x === "done") { bg.remove(); void guard(refresh); }
  };
  const look = async () => {
    if (!bg.isConnected) return;
    try {
      await load();
      if (!bg.isConnected) return;
      if (list.assistants.find(a => a.id === made.id)?.last_used) {
        $(".aswait", bg).innerHTML = `${icon("check")} Connected`;
        $('[data-x="back"]', bg).remove();
        draw();
        return;
      }
    } catch { /* the NAS didn't answer this time: asked again */ }
    setTimeout(look, 3000);
  };
  setTimeout(look, 3000);
}

export const actions: Actions = {
  asConnect: () => connect(),
  asChange: el => { const a = found(el.dataset.id); if (a) change(a); },
  asMore: el => guard(async () => {
    const id = Number(el.dataset.id), have = full.get(id)?.reads ?? [];
    const r = await api<{ reads: Read[]; total: number }>(`/api/assistants/${id}/reads?offset=${have.length}`);
    if ((full.get(id)?.reads.length ?? 0) !== have.length) return;          // pressed twice: they're there already
    full.set(id, { reads: have.concat(r.reads), total: r.reads.length ? r.total : have.length });
    draw();
  }),
  asOff: el => guard(async () => {
    const a = found(el.dataset.id); if (!a || !confirm(`Turn off ${a.name}? It can't look or suggest any more, and to use it again you connect it anew. Its suggestions stay in Review.`)) return;
    await api(`/api/assistants/${a.id}/off`, { method: "POST" });
    toast("Turned off"); await refresh();
  }),
  asRemove: el => guard(async () => {
    const a = found(el.dataset.id); if (!a || !confirm(`Remove ${a.name} from the list? The record of what it read goes with it.`)) return;
    await api(`/api/assistants/${a.id}`, { method: "DELETE" });
    full.delete(a.id); await refresh();
  }),
};
