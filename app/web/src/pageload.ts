// A page that's opening, and one that didn't (router.ts). While the NAS is asked for what a page shows, the one before stays where
// it is, hidden, with the squid swimming over it in the part of the window that's visible: #view isn't emptied or replaced, since
// state.ts tells by what's in it which page is still showing, and some pages measure their width. A page that fails before it has
// drawn anything gets the squid over what went wrong, instead of the page before under its address.
import { $, $maybe, NoAnswer, errText, esc } from "./dom";
import { view } from "./state";

const WAIT = 300, SLOW = 5000, AGAIN = 30000, ASK = 10000;

/** Whether the NAS is there. The one address that answers everybody, so being signed out doesn't come into it. */
const answers = (signal: AbortSignal) => fetch("/api/health", { cache: "no-store", signal }).then(r => r.ok, () => false);

let loader: HTMLElement | null = null;          // the squid over the page, from 0.3 s on
let drop: () => void = () => {};                // lets go of the loading that was going on: its timers and its watch
let asking: () => void = () => {};              // stops asking whether the NAS is back
let drawnAt = "";                               // the address whose page is on the screen

/** In the middle of what's visible of the page */
function place() {
  if (!loader) return;
  const m = $(".main").getBoundingClientRect(), top = Math.max(view().getBoundingClientRect().top, 0);
  const bar = $maybe("#tabbar")?.offsetHeight ?? 0;
  Object.assign(loader.style, { left: `${m.left}px`, width: `${m.width}px`, top: `${top}px`, height: `${Math.max(160, innerHeight - top - bar)}px` });
}

function showLoader() {
  if (loader) { requestAnimationFrame(place); return loader; }
  const el = document.createElement("div"); el.className = "sqpage";
  el.innerHTML = `<nas-squid></nas-squid><span class="vh" role="status"></span>`;
  $(".main").appendChild(el);
  loader = el; place();
  addEventListener("resize", place); addEventListener("scroll", place, { passive: true });
  setTimeout(() => { const s = el.querySelector(".vh"); if (s) s.textContent = "Loading"; }, 50);      // put in after its region, to be read out
  return el;
}

function hideLoader() {
  loader?.remove(); loader = null;
  removeEventListener("resize", place); removeEventListener("scroll", place);
  for (const c of view().children) c.classList.remove("sqold");
}

/** A page starts to open. `open` opens it again; `again` says that this is "Try again" on a page that failed. */
export function loadPage(open: () => unknown, again: boolean) {
  drop(); asking();
  const v = view(), from = location.hash;
  // what is a loader itself stays: index.html's squid while Nasby starts, and a failed page's while Try again is at it
  const own = $maybe(":scope > .sqboot", v) ?? (again ? $maybe(":scope > .sqfail", v) : null);
  if (own) hideLoader();
  const old = own ? [] : [...v.children];
  const timers: ReturnType<typeof setTimeout>[] = [];
  let drew = false, over = false;
  const hide = () => { for (const c of old) c.classList.add("sqold"); return showLoader(); };
  const at = () => own ?? loader;
  if (loader) {                                                     // the next page, while the squid is up: it stays up
    loader.querySelectorAll(".sqsay, button").forEach(e => e.remove());
    hide();
  } else if (!own && from !== drawnAt) timers.push(setTimeout(hide, WAIT));      // the open page drawn again (something was deleted) stays readable
  if (!own?.classList.contains("sqboot")) timers.push(setTimeout(() => {      // index.html's has its own line
    at()?.insertAdjacentHTML("beforeend", `<p class="sqsay" role="status">Still loading. This is taking longer than usual.</p>`);
  }, SLOW));
  timers.push(setTimeout(() => {
    const el = at(); if (!el) return;
    const b = document.createElement("button"); b.type = "button"; b.textContent = "Try again"; b.onclick = () => { open(); };
    el.querySelectorAll("button").forEach(x => x.remove());
    el.appendChild(b);
  }, AGAIN));
  const stop = () => { over = true; watch.disconnect(); timers.forEach(clearTimeout); };
  const done = () => {
    if (over) return;
    stop(); hideLoader();
    $maybe(":scope > .sqboot", v)?.remove();
  };
  // the page's first drawing: the squid goes, whatever is still to come
  const watch = new MutationObserver(r => { if (r.some(x => x.addedNodes.length)) { drew = true; done(); } });
  watch.observe(v, { childList: true });
  drop = stop;
  return {
    done,
    /** Whether nothing of the page is on the screen: only what was waited with, or what was there before. (The same page drawn
     *  again over itself counts as there.) */
    nothing: () => {
      if (watch.takeRecords().some(x => x.addedNodes.length)) drew = true;
      if (!v.firstElementChild) return true;              // a component that failed as it was drawn (host.svelte.ts)
      if (v.firstElementChild?.classList.contains("sqwait") && v.children.length === 1) return true;
      return !drew && from !== drawnAt;
    },
    /** The page is there */
    drawn: () => { drawnAt = from; },
  };
}

/** The squid over what went wrong. When the NAS didn't answer at all it drifts, and `back` is run as soon as it answers again;
 *  for anything else it's still. `retry` is what "Try again" does then. */
export function pageFailed(e: unknown, back: () => unknown, retry: () => unknown) {
  drawnAt = "";
  const away = e instanceof NoAnswer;
  view().innerHTML = `<div class="sqfail"><nas-squid size="84" travel="38" mood="${away ? "drift" : "still"}"></nas-squid>
    <h3>${away ? "Your Nasby isn't answering" : "This page didn't open"}</h3>
    <p class="muted" role="alert">${away ? "It may be off or restarting, or this device may be away from home. This loads by itself when it's back." : esc(errText(e))}</p>
    <button type="button" class="primary">Try again</button></div>`;
  const box = $(".sqfail"), squid = $("nas-squid", box), button = $<HTMLButtonElement>("button", box);
  const trying = () => { squid.setAttribute("mood", "swim"); button.disabled = true; };
  if (!away) { button.onclick = () => { trying(); retry(); }; return; }
  let busy = false, stopped = false;
  const ask = async () => {
    if (!box.isConnected) asking();
    if (stopped || busy || document.hidden) return false;
    busy = true;
    const limit = new AbortController(), t = setTimeout(() => limit.abort(), 8000);
    const there = await answers(limit.signal);
    clearTimeout(t); busy = false;
    if (stopped || !box.isConnected || !there) return false;
    asking(); trying(); back();
    return true;
  };
  const every = setInterval(ask, ASK);
  const shown = () => { if (!document.hidden) ask(); };
  document.addEventListener("visibilitychange", shown);
  asking = () => { stopped = true; clearInterval(every); document.removeEventListener("visibilitychange", shown); };
  button.onclick = async () => {
    trying(); button.textContent = "Looking for it…";
    if (await ask() || !box.isConnected) return;
    setTimeout(() => { squid.setAttribute("mood", "drift"); button.disabled = false; button.textContent = "Try again"; }, 1200);
  };
}
