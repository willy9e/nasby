// Opens a box over the page: a component that draws itself into a ui/Dialog.svelte, and is given `close`. From old code as from a component
import { flushSync, mount, unmount, type Component } from "svelte";
import { endsWith } from "./signed-out";

const open = new Set<() => void>();
endsWith(() => open.forEach(close => close()));

export function openDialog<P extends { close: () => void }>(what: Component<P>, props: Omit<P, "close">) {
  const close = () => { if (open.delete(close)) void unmount(box); };
  const box: Record<string, unknown> = mount(what, { target: document.body, props: { ...props, close } as P });
  open.add(close);
  flushSync();          // the focus is in it at once: a phone brings its keyboard only for what's done within the press
  return close;
}
