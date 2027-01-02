<script lang="ts">
  // The one bar for what's ticked: in Browse, Search, Photos and an album. selBar() in items.ts puts it there and says what's in it. While something is
  // being done to the ticked files it's there, but not to be seen or pressed: a line says so in its place (atWork)
  import type { Bar } from "../items";
  import { now } from "../shared.svelte";
  import Icon from "./Icon.svelte";
  import { pressed } from "./Menu.svelte";
  const bar = $derived(now("bar"));
  type Press = Bar["done"];
</script>

{#snippet button(b: Press | null, icon: string, word: string, label: string, look = "", always = false)}
  {#if b}<button type="button" class="selb{look}" {...pressed(b)} aria-label={label} title={label} disabled={!always && !bar?.n}><Icon name={icon} /><span>{word}</span></button>{/if}
{/snippet}

{#if bar}
  <div class="bulkbar" role="toolbar" aria-label="Selected files" style:display={now("atWork") ? "none" : undefined}>
    <strong role="status">{bar.n.toLocaleString()} selected</strong>{@render button(bar.move, "folder", "Move", "Move to…")}{@render button(bar.album, "album", "Album", "Add to album")}{@render button(bar.offline, "cloud", "Offline", "Keep offline")}{@render button(bar.share, "link", "Share", "Share a link…")}{@render button(bar.trash, "trash", "Trash", "Move to Trash", " danger")}{#if bar.more.length}
      <details class="bmore"><summary class="selb" aria-label="More" title="More"><Icon name="more" /><span>More</span></summary><span>{#each bar.more as m}<button type="button" {...pressed(m)} disabled={!m.always && !bar.n}><Icon name={m.icon} /><span>{m.label}</span></button>{/each}</span></details>
    {/if}{@render button(bar.done, "x", "Done", "Done", "", true)}
  </div>
{/if}
