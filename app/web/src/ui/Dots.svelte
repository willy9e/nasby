<script lang="ts">
  // A page's three dots: their rows open in the one pop-up menu (filemenu.ts), which shuts when the page is left. PageHead draws them,
  // and a page whose top line says more than PageHead's can puts them in its own
  import { mount, unmount } from "svelte";
  import { popMenu } from "../filemenu";
  import type { MenuRow } from "../types";
  import Menu from "./Menu.svelte";
  let { route, rows = [] }: { route: string; rows?: MenuRow[] } = $props();

  let shut: (() => void) | undefined;
  const open = (by: HTMLElement) => {
    shut = popMenu(into => { const menu = mount(Menu, { target: into, props: { get rows() { return rows; }, route } }); return () => void unmount(menu); }, "More", by, by);
  };
  $effect(() => () => shut?.());
</script>

<button type="button" class="pdots" aria-haspopup="menu" title="More" aria-label="More" onclick={e => open(e.currentTarget)}>⋯</button>
