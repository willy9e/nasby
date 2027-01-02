// Settings → Devices: the Apple TVs (tv.py). Whoever has no Settings finds the same on "Your account", with their own part of it.
import type { Account, TvAccountApproved, TvApproved, TvListed } from "./api-types";
import type { Actions } from "./types";
import { $, $maybe, api, errText, esc, guard, icon, toast, within } from "./dom";
import { runsIt } from "./router";
import { S } from "./state";

/** null: not asked yet, or it couldn't be loaded (`unloaded` says why) */
let tvs: TvListed[] | null = null, unloaded = "", people: Account[] = [];

export async function loadDevices() {
  try {
    [tvs, people] = await within(Promise.all([api<TvListed[]>("/api/tvs"), runsIt() ? api<Account[]>("/api/accounts") : []]));
    unloaded = "";
  } catch (e) { tvs = null; unloaded = errText(e); }
}

const counted = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"} ago`;
function lastUsed(at: string | null): string {
  if (!at) return "Not used yet";
  const s = (Date.now() - new Date(at).getTime()) / 1000;
  return `Last used ${s < 60 ? "just now" : s < 3600 ? counted(Math.floor(s / 60), "minute") : s < 86400 ? counted(Math.floor(s / 3600), "hour") : counted(Math.floor(s / 86400), "day")}`;
}

function tvRow(t: TvListed): string {
  const chip = (a: TvListed["accounts"][number]) => `<span class="chip">${esc(a.display)}${runsIt() || a.mine
    ? `<button type="button" data-act="tvOut" data-tv="${t.id}" data-ta="${a.id}" data-n="${esc(a.display)}" data-on="${esc(t.name)}" aria-label="Remove ${esc(a.display)} from ${esc(t.name)}">${icon("x")}</button>` : ""}</span>`;
  return `<div class="acrow"><div class="grow"><b>${esc(t.name)}</b><div class="small muted">${lastUsed(t.last_seen)}</div>${t.accounts.length ? `<div class="chips tvchips">${t.accounts.map(chip).join("")}</div>` : ""}</div>
    ${runsIt() ? `<button type="button" class="iconbtn" data-act="tvRemove" data-id="${t.id}" data-n="${esc(t.name)}" aria-label="Remove ${esc(t.name)}" title="Remove">${icon("trash")}</button>` : ""}</div>`;
}

/** "Add me" is one's own account, so an Admin's own name isn't listed with the others */
function choicesHTML(): string {
  const others = people.filter(u => !u.disabled && !u.ended && u.id !== S.cfg.me?.id);
  return `<option value="new">A new Apple TV</option><option value="me">Add me to this TV</option>${others.map(u => `<option value="${u.id}">Add ${esc(u.display || u.name)} to this TV</option>`).join("")}`;
}

/** One box for a code. Whoever runs Nasby says what it's for once there's a TV to add an account to: a TV shows the same
 *  kind of code for both, and a wrong guess at which would count as a wrong code */
function formHTML(): string {
  const runs = runsIt(), title = runs ? "Add an Apple TV" : "Add my account to an Apple TV";
  return `<form id="tvform" class="acrow"><div class="field grow"><label for="tvcode">${title}</label><input id="tvcode" name="code" required maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="Enter the code shown on the TV"></div>
    ${runs ? `<div class="field" id="tvwhobox" ${tvs?.length ? "" : "hidden"}><label for="tvwho">It's for</label><select id="tvwho" name="who">${choicesHTML()}</select></div>` : ""}
    ${runs ? `<div class="field" id="tvnamebox"><label for="tvname">Name</label><input id="tvname" name="name" maxlength="60" autocomplete="off" value="Apple TV"></div>` : ""}
    <button class="primary">Add</button><div class="small tverr" role="alert"></div></form>`;
}

function rowsHTML(): string {
  return unloaded ? `<div class="acrow"><span class="grow small err">Couldn't load your Apple TVs. ${esc(unloaded)}</span><button type="button" class="sm" data-act="tvRetry">Retry</button></div>`
    : !tvs ? "" : tvs.length ? tvs.map(tvRow).join("") : `<div class="acrow"><span class="small muted">No Apple TV yet. Open Nasby on an Apple TV to get a code.</span></div>`;
}

export const devicesHTML = (): string => `<div id="tvbox" class="tvlist"><div class="tvrows">${rowsHTML()}</div>${formHTML()}</div>`;

/** Asks the NAS again. The rows and the menu's choices are drawn anew; a half-typed code, name or choice stays */
async function again() {
  await loadDevices();
  const box = $maybe("#tvbox"); if (!box) return;
  $(".tvrows", box).innerHTML = rowsHTML();
  const menu = $maybe<HTMLSelectElement>("[name=who]", box); if (!menu) return;
  const was = menu.value;
  menu.innerHTML = choicesHTML(); menu.value = was;
  if (!menu.value) menu.value = "new";          // that account is gone
  $("#tvwhobox", box).hidden = !tvs?.length && menu.value === "new";
  $("#tvnamebox", box).hidden = menu.value !== "new";
}

/** An approved TV is listed once it has fetched its key, which it does within seconds: looked for a few times */
async function appear(id: number) {
  for (let i = 0; i < 6 && $maybe("#tvbox") && !tvs?.some(t => t.id === id); i++) {
    await new Promise(r => setTimeout(r, 2000));
    if ((await api<TvListed[]>("/api/tvs").catch(() => null))?.some(t => t.id === id)) await again();
  }
  if ($maybe("#tvbox") && !tvs?.some(t => t.id === id)) toast("It's approved. It shows here once the TV has connected.", 5000);
}

const OF_AN_ACCOUNT = "That code adds an account to an Apple TV", OF_A_NEW_TV = "That code is for a new Apple TV";

/** Puts the menu on what a code turned out to be for, when it was typed under the other choice, and shows it. Nothing is
 *  sent: whose account goes onto a TV is said by whoever presses Add */
function choose(f: HTMLFormElement, who: "new" | "me") {
  const menu = $<HTMLSelectElement>("[name=who]", f);
  menu.value = who;
  $("#tvwhobox", f).hidden = false;          // also when no TV was listed yet when the page was drawn
  $("#tvnamebox", f).hidden = who !== "new";
}

async function add(f: HTMLFormElement) {
  const button = $<HTMLButtonElement>("button.primary", f), err = $(".tverr", f);
  if (button.disabled) return;
  const say = (words: string, tone: "err" | "muted") => { err.className = `small tverr ${tone}`; err.textContent = words; };
  button.disabled = true; say("", "muted");
  const code = $<HTMLInputElement>("[name=code]", f).value.trim();
  const who = $maybe<HTMLSelectElement>("[name=who]", f)?.value ?? (runsIt() ? "new" : "me");
  let approved: number | undefined;
  try {
    if (who === "new") {
      const tv = await within(api<TvApproved>("/api/tvs/approve", { method: "POST", body: { code, name: $<HTMLInputElement>("[name=name]", f).value } }));
      approved = tv.id;
      toast(`${tv.name} is approved. Add an account on the TV to start watching.`, 6000);
    } else {
      const r = await within(api<TvAccountApproved>("/api/tvs/accounts/approve", { method: "POST", body: who === "me" ? { code } : { code, account: Number(who) } }));
      toast(`${r.account.display} can now watch on ${r.tv.name}.`, 5000);
    }
  } catch (e) {
    const why = errText(e);
    button.disabled = false;
    if (why === OF_AN_ACCOUNT && runsIt()) {
      choose(f, "me"); say(`${why}. Choose whose, then press Add.`, "muted"); $("[name=who]", f).focus();
      return;
    }
    if (why === OF_A_NEW_TV && runsIt()) {          // a new TV gets a name first
      choose(f, "new"); say(`${why}. Give it a name, then press Add.`, "muted"); $<HTMLInputElement>("[name=name]", f).select();
      return;
    }
    if (why === OF_A_NEW_TV) say(`${why}. Ask whoever runs Nasby to approve it.`, "muted");
    else say(why === "No such code" ? "No such code. Codes work for 10 minutes." : why, "err");
    return;
  }
  f.reset(); button.disabled = false;          // this one is done with: the form as it began
  await again();
  if (approved !== undefined) await appear(approved);
}

document.addEventListener("submit", e => { const f = e.target as HTMLFormElement; if (f.id === "tvform") { e.preventDefault(); void add(f); } });
// A name is only for a new TV
document.addEventListener("change", e => { const el = e.target as HTMLSelectElement; if (el.id === "tvwho") $("#tvnamebox").hidden = el.value !== "new"; });

// What this page's buttons do (see events.ts)
export const actions = {
  tvRetry: () => guard(again),
  tvRemove: el => guard(async () => { if (!confirm(`Remove ${el.dataset.n}? Everyone watching on it is signed out.`)) return;
    await within(api(`/api/tvs/${el.dataset.id}`, { method: "DELETE" })).finally(again); }),
  tvOut: el => guard(async () => { if (!confirm(`Remove ${el.dataset.n} from ${el.dataset.on}? They're signed out on that TV.`)) return;
    await within(api(`/api/tvs/${el.dataset.tv}/accounts/${el.dataset.ta}`, { method: "DELETE" })).finally(again); }),
} satisfies Actions;
