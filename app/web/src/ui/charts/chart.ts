// What the charts share: their rows, keys that a list can be drawn by, and the one tooltip they have

/** One ranked bar (HBars) */
export interface BarRow { label: string; value: number; text: string; tip?: string; href?: string }

/** Each with a key that comes once, as a key that comes twice stops the page: the second of a name gets one of its own */
export function keyed<T>(list: T[], of: (x: T) => string) {
  const times = new Map<string, number>();
  return list.map(x => { const name = of(x), nth = times.get(name) ?? 0; times.set(name, nth + 1); return { x, key: nth ? `${nth}\n${name}` : name }; });
}

// The tooltip hangs on the body, outside the page: main.ts hides it there when another page opens
const tip = () => {
  let box = document.querySelector<HTMLElement>("#vtip");
  if (!box) { box = document.createElement("div"); box.id = "vtip"; box.className = "vtip hidden"; document.body.appendChild(box); }
  return box;
};
export const hideTip = () => { document.querySelector("#vtip")?.classList.add("hidden"); };

/** Says this in the tooltip, and gives it, to be put where it belongs */
export function sayTip(text: string) {
  const box = tip();
  box.textContent = text; box.classList.remove("hidden");
  return box;
}

/** {@attach tipped}: the element's data-tip is said beside the pointer, and over the element while it has the focus */
export function tipped(el: HTMLElement) {
  const show = (x: number, y: number) => {
    const text = el.dataset.tip; if (!text) return;
    const box = sayTip(text), r = box.getBoundingClientRect();
    box.style.left = Math.min(innerWidth - r.width - 8, x + 12) + "px"; box.style.top = Math.max(8, y - r.height - 12) + "px";
  };
  el.onmousemove = e => show(e.clientX, e.clientY);
  el.onmouseleave = el.onblur = hideTip;
  el.onfocus = () => { const r = el.getBoundingClientRect(); show(r.left + r.width / 2, r.top); };
  return () => { el.onmousemove = el.onmouseleave = el.onblur = el.onfocus = null; };
}
