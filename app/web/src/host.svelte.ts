// A Svelte component as one of the router's pages, beside the pages that still write #view themselves (router.ts).
import { flushSync, mount, unmount, type Component } from "svelte";
import type { Params } from "./types";
import { endsWith } from "./signed-out";
import { onPage, view } from "./state";

export interface PageProps<T> {
  params: Params;
  rest: string;
  /** What the page's `load` brought */
  data: T;
  /** Asks the NAS for it once more, after something was done here or because time has passed. The page stays as it is, with the new
   *  data in it. One that was left meanwhile asks nothing, and draws nothing. */
  again: () => Promise<void>;
}

/** The component that's on the page now, if the page is one */
let live: { name: string; address: string; app: Record<string, unknown>; give: (params: Params, rest: string, data: unknown) => void } | null = null;

/** Whether the open page is a component: it draws its own three dots (ui/PageHead.svelte), and nobody else writes into it */
export const isComponent = () => live !== null;

/** render() says which page comes next. A component of another page ends here: its effects, its timers, its listeners.
 *  What it drew stays where it is until the next page has something to show, as with any page (pageload.ts). */
export function leavePage(next = "") {
  if (!live || live.name === next) return;
  const { app } = live, left = [...view().childNodes];
  live = null;
  void unmount(app);
  view().replaceChildren(...left);
}
endsWith(leavePage);

/** `load` asks the NAS for what the page shows, before it's drawn: while it does, the loader and "This page didn't open" are the router's.
 *  The same page at another address gets its new params in place. Drawn again at the same address (another option was chosen), it starts anew. */
export function sveltePage<T>(name: string, what: Component<PageProps<T>>, load: (params: Params, rest: string) => Promise<T>) {
  const open = async (params: Params, rest: string, stays: boolean) => {
    const here = onPage(name), address = location.hash, data: T = await load(params, rest);
    if (!here()) return;
    if (live?.name === name && (stays || live.address !== address)) { live.address = address; live.give(params, rest, data); flushSync(); return; }
    leavePage();
    let now = $state.raw({ params, rest, data });
    const again = async () => { if (live?.name === name && live.address === location.hash) await open(now.params, now.rest, true); };
    view().replaceChildren();
    try {
      const app = mount(what, { target: view(), props: { get params() { return now.params; }, get rest() { return now.rest; }, get data() { return now.data; }, again } });
      live = { name, address, app, give: (params, rest, data) => { now = { params, rest, data: data as T }; } };
    } catch (e) { view().replaceChildren(); throw e; }          // nothing half drawn: the router says that it didn't open
    flushSync();
  };
  return (params: Params, rest = "") => open(params, rest, false);
}
