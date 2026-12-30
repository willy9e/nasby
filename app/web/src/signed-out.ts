// What a browser forgets once nobody is signed in on it: after Sign out here, after being signed out from
// somewhere else, and after a sign-in that ran out; and again as somebody signs in. This file uses nothing else of the
// app but before.ts, so the sign-in page (a small bundle of its own) can use it too.
import { FORGET, dropOld, oldSignedOut, tellOld } from "./before";

// What someone left in this browser for themselves, and the next person to sign in here shouldn't find: the
// recent searches, the saved signature and the last name typed in Rename. (How the app looks here, its colours,
// layouts and sizes, stays.)
const THEIRS = ["recentSearches", "sign", "renamePattern"];

/** Whether this page has forgotten already. An answer in Ask may still be arriving then: some browsers break it off as
 *  the page is left, and Ask would keep the conversation once more (ask.ts). */
export let forgotten = false;

/** What this browser keeps for whoever is signed in: the Ask conversation, the recent searches and the signature, the
 *  files kept offline, and the last copies of the binder and the settings (static/sw.js would go on serving them when
 *  there's no connection). */
async function forget() {
  // (and what the NAS was told of this browser for notifications, which was for that sign-in: push.ts)
  try { sessionStorage.removeItem("nasby.chat"); localStorage.removeItem("nasby-push-at"); for (const k of THEIRS) localStorage.removeItem("nasby." + k);
    const now = String(Date.now()); localStorage.setItem("nasby-signed-out", now); tellOld(now); } catch { /* storage is blocked: nothing was kept */ }
  await dropOld(THEIRS);             // by their old names too: a page from before may have kept more since
  try { await caches.delete("nasby-offline"); await caches.delete("nasby-pages-v1"); } catch { /* none, or not over HTTPS */ }
}

/** Forget it all, once nobody is signed in any more. */
export async function signedOut() {
  forgotten = true;
  await forget();
  // The service worker also ends this browser's notifications, and finishes that though the page is left. One that doesn't
  // look after this page (a forced reload) is asked for. Signing out waits for none of it.
  const worker = navigator.serviceWorker?.controller;
  if (worker) worker.postMessage("signed-out");
  else void navigator.serviceWorker?.getRegistration?.().then(r => r?.active?.postMessage("signed-out")).catch(() => {});
}

/** Somebody has just signed in on the sign-in page, which starts the browser clean for them. That page forgot as it was
 *  opened, but may have stood open since, while somebody else signed in and used another tab without signing out. */
export const signedIn = () => signedOut();

/** Somebody signed out on a page from before the update: this browser forgets now what that page didn't know of. */
export const forgetting: Promise<void> = (async () => {
  try {
    if (!localStorage.getItem(FORGET)) return;
    await forget();
    localStorage.removeItem(FORGET);
  } catch { /* storage is blocked */ }
})();

/** When this browser last forgot, for the pages that were opened before (leaveNothing, below). Not by a name with
 *  "nasby." in front: those are choices, which a settings file carries (browserPrefs in security.ts). */
const lastOut = () => { try { return `${localStorage.getItem("nasby-signed-out")} ${oldSignedOut()}`; } catch { return null; } };
const opened = lastOut();

/** From now on: has anybody signed out since? */
export function sinceNow(): () => boolean {
  const at = lastOut();
  return () => forgotten || lastOut() !== at;
}

// What's still running in a page that was open while somebody signed out, or in, would be done as whoever is signed in by
// now: the rest of an upload, or where a video has got to. So such a page sends nothing more; what it asks is left waiting
// until it loads anew. (Not the sign-in page, which signs in after it has forgotten.)
if (location.pathname !== "/login") {
  const send = window.fetch.bind(window);
  window.fetch = (input, init) => forgotten || lastOut() !== opened ? new Promise<Response>(() => {}) : send(input, init);
}

// Back, after signing out. The NAS asks browsers not to keep the app's page (NOT_KEPT in api.py), but Safari does all the
// same over plain http, and shows it again just as it was: with the pictures of whoever signed out, also to who has signed
// in since. So a page that's over is put away empty, and loads anew when somebody comes back to it: this one once it has
// forgotten, one that was left before another page did, and the sign-in page, with what was typed in it.
const over = () => forgotten || lastOut() !== opened || location.pathname === "/login";
const leaveNothing = (e: PageTransitionEvent) => {
  if (!e.persisted || !over()) return;
  document.body.replaceChildren();
  if (e.type === "pageshow") location.reload();
};
window.addEventListener("pagehide", leaveNothing); window.addEventListener("pageshow", leaveNothing);

// Another tab that was open while somebody signed out in this one is over too. It shows nothing from then on, also where
// it stands beside this one, and loads anew once it's looked at, for whoever is signed in by then. (Not the sign-in page:
// somebody may be typing there.)
const lookedAt = () => { if (!document.hidden && !forgotten && lastOut() !== opened && location.pathname !== "/login") location.reload(); };
document.addEventListener("visibilitychange", lookedAt); window.addEventListener("focus", lookedAt);
// Said to the other tabs at once. A tab's address goes too, as Sign out does with its own (security.ts): a search or a
// folder named in it isn't for whoever signs in next, who'd have that search run again as theirs. (A tab that was turned
// away itself is on its way to the sign-in page, and takes its address along: toSignIn.)
window.addEventListener("storage", e => {
  if (e.key !== "nasby-signed-out" || turnedAway || location.pathname === "/login") return;
  document.body.replaceChildren(); history.replaceState(null, "", "/"); lookedAt();
});

/** A request was turned away (401): on to the sign-in page, taking along the page this happened on, so that
 *  signing in comes back to it. When it's the NAS that says nobody is signed in (needs_password: false, api.py's
 *  Guard), this browser forgets first. Something in front of the NAS that wants a sign-in of its own doesn't say it:
 *  whoever is signed in to Nasby still is, and nothing is forgotten. "true" isn't enough either: that is also what a NAS
 *  that has just started says when it couldn't read its settings yet (the sign-in page asks again, and forgets if so). */
export let turnedAway = false;                  // on the way to the sign-in page: a page that fails now doesn't say so (router.ts)
export async function toSignIn(r: Response) {
  turnedAway = true;
  const d = (await r.json().catch(() => null)) as { needs_password?: unknown } | null;
  if (d?.needs_password === false) await signedOut();
  location.href = "/login" + (location.hash.startsWith("#/") ? location.hash : "");
}
