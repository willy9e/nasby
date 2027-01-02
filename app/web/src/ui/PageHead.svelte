<script lang="ts">
  // A page's top line: its name, a few words beside it, and at the right its three dots and then its buttons (children). The dots are there
  // where the page has rows for them, or options (PAGE_SECTION in prefs.ts). `wide` is the larger kind, .phead in app.css
  import type { Snippet } from "svelte";
  import { PAGE_SECTION } from "../prefs";
  import Dots from "./Dots.svelte";
  import type { MenuRow } from "../types";
  let { title, note, route, rows = [], wide = false, rightStyle, children }: { title: string; note?: string; route: string; rows?: MenuRow[]; wide?: boolean; rightStyle?: string; children?: Snippet } = $props();
  const dots = $derived(rows.length > 0 || route in PAGE_SECTION);
</script>

<div class={wide ? "toolbar phead" : "toolbar"}><h2 style={wide ? undefined : "margin:0"}>{title}</h2>{#if note !== undefined}<span class="muted {wide ? "count" : "small"}">{note}</span>{/if}
  {#if dots || children}
    <span class="right row" style={rightStyle}>{#if dots}<Dots {route} {rows} />{/if}{@render children?.()}</span>
  {/if}</div>
