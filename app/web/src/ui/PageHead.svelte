<script lang="ts">
  // A page's top line: its name, a few words beside it, and at the right its three dots and then its buttons (children). The dots are there
  // where the page has rows for them, or options (PAGE_SECTION in prefs.ts). `wide` is the larger kind, .phead in app.css
  import { mount, unmount, type Snippet } from "svelte";
  import { popMenu } from "../filemenu";
  import { PAGE_SECTION } from "../prefs";
  import Menu, { type Row } from "./Menu.svelte";
  let { title, note, route, rows = [], wide = false, rightStyle, children }: { title: string; note?: string; route: string; rows?: Row[]; wide?: boolean; rightStyle?: string; children?: Snippet } = $props();
  const dots = $derived(rows.length > 0 || route in PAGE_SECTION);

  let shut: (() => void) | undefined;
  const open = (by: HTMLElement) => {
    shut = popMenu(into => { const menu = mount(Menu, { target: into, props: { get rows() { return rows; }, route } }); return () => void unmount(menu); }, "More", by, by);
  };
  $effect(() => () => shut?.());
</script>

<div class={wide ? "toolbar phead" : "toolbar"}><h2 style={wide ? undefined : "margin:0"}>{title}</h2>{#if note !== undefined}<span class="muted {wide ? "count" : "small"}">{note}</span>{/if}
  {#if dots || children}
    <span class="right row" style={rightStyle}>{#if dots}<button type="button" class="pdots" aria-haspopup="menu" title="More" aria-label="More" onclick={e => open(e.currentTarget)}>⋯</button>{/if}{@render children?.()}</span>
  {/if}</div>
