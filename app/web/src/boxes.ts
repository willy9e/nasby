// For whoever uses the keyboard alone, or has the page read out: the boxes that lie over the page, and the names of the ones one types in.
// Both are made in many places, the add-ons' pages among them, each in its own way. So what they have in common is done here, for all of
// them, as they come onto the page and leave it.
import { $$ } from "./dom";

/** What lies over the page: a box, a photo on the whole screen (viewer.ts), a page's options, a folder's menu, the colors */
const OVER = ".modal-bg, .vw, .optpop, .popmenu, .themepop";
/** The ones that have to be closed before anything behind them can be pressed, and the one on top, where one lies over another */
const SHUT = ".modal-bg, .vw";
export const onTop = () => $$(SHUT).pop();

/** Where the focus was before it went into each of them, and the page's address then */
interface Was { el: EventTarget | null; at: string }
const from = new WeakMap<Element, Was>();
document.addEventListener("focusin", e => {
  const over = (e.target as Element).closest(OVER); if (!over || from.has(over)) return;
  from.set(over, whence(e.relatedTarget));
});

/** Where the focus goes back to, from a box that it goes into from `el` */
export function whence(el: EventTarget | null): Was {
  // A folder's menu is gone as soon as one of its entries is pressed: from the box that opens, the focus goes back to the menu's own button
  const menu = el instanceof Element ? el.closest(".popmenu") : null;
  // The same with Browse's and Search's More, which closes over what was pressed in it: back to More itself
  const more = el instanceof Element ? el.closest(".bmore") : null;
  return (menu && from.get(menu)) || { el: more ? more.querySelector("summary") : el, at: location.hash };
}

/** It's said to be a box, and by its heading which one, and the focus goes into it. A box to type in puts that into its first field itself. Any other
 *  gets it as a whole: no phone opens its keyboard for that, and nothing is ringed that nobody chose. The next Tab is its first button. */
function comes(over: HTMLElement) {
  const box = over.matches(".modal-bg") ? over.firstElementChild : over; if (!(box instanceof HTMLElement)) return;
  if (!box.hasAttribute("role")) { box.setAttribute("role", "dialog"); if (over.matches(SHUT)) box.setAttribute("aria-modal", "true"); }
  const name = box.querySelector("h1, h2, h3, b")?.textContent?.trim();
  if (name && !box.hasAttribute("aria-label")) box.setAttribute("aria-label", name);
  if (over.contains(document.activeElement)) return;
  box.tabIndex = -1; box.focus({ preventScroll: true });
}

/** The same button on a page that was drawn again meanwhile: a page is, behind its options, with every change that's made in them */
const twin = (b: HTMLElement) => b.dataset.act ? $$(`[data-act="${b.dataset.act}"]`).find(x => Object.entries(b.dataset).every(([k, v]) => x.dataset[k] === v)) : b.matches(".pdots") ? $$("#view .pdots")[0] : undefined;

/** It's closed */
function goes(over: HTMLElement) {
  const was = from.get(over); from.delete(over);
  if (was && !over.matches("[data-dialog]")) giveBack(was);          // ui/Dialog.svelte does it itself
}
/** The focus goes back to what had it, unless something else has it by now or another page is being opened */
export function giveBack(was: Was) {
  if (was.at !== location.hash || (document.activeElement && document.activeElement !== document.body)) return;
  if (was.el instanceof HTMLElement) (was.el.isConnected ? was.el : twin(was.el))?.focus({ preventScroll: true });
}

// Tab goes round in a box: what's behind it can't be seen, or pressed
const STOPS = "a[href], button, input, select, textarea, summary, video[controls], audio[controls], [tabindex]";
document.addEventListener("keydown", e => {
  if (e.key !== "Tab") return;
  const over = onTop(); if (!over) return;
  const stops = $$(STOPS, over).filter(x => x.tabIndex >= 0 && !x.matches(":disabled") && x.getClientRects().length > 0);
  const at = document.activeElement, first = stops[0], last = stops[stops.length - 1];
  if (stops.length && over.contains(at) && at !== (e.shiftKey ? first : last) && !(e.shiftKey && at?.matches("[tabindex='-1']"))) return;
  e.preventDefault(); (e.shiftKey ? last : first)?.focus();
});

/** A box to type in is named by the label it stands under. In a .field the two stand together without being tied to each other, and read out the
 *  box was “edit text” and no more. */
let labels = 0;
function nameFields(root: Element) {
  for (const label of root.querySelectorAll<HTMLLabelElement>(".field > label:not([for])")) {
    if (label.control) continue;
    for (const c of label.parentElement?.querySelectorAll<HTMLInputElement>("input, select, textarea") ?? []) {
      if (c.closest(".field") === label.parentElement && !c.labels?.length && !c.matches("[aria-label], [aria-labelledby], [title], [type=hidden]")) {
        label.id ||= `label${++labels}`; c.setAttribute("aria-labelledby", label.id);
      }
    }
  }
}

new MutationObserver(seen => {
  // First what's gone: a folder's menu gives the focus back to its button, and the box that opened from it (Share) takes it from there
  for (const m of seen) for (const x of m.removedNodes) if (x instanceof HTMLElement && x.matches(OVER) && !x.isConnected) goes(x);
  for (const m of seen) {
    for (const x of m.addedNodes) {
      if (!(x instanceof HTMLElement) || !x.isConnected) continue;
      if (x.firstElementChild) nameFields(x);
      if (x.matches(OVER)) comes(x);
    }
  }
}).observe(document.body, { childList: true, subtree: true });
