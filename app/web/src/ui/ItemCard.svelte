<script lang="ts">
  // A file as a tile (`grid`), or as a roomy card with its summary and chips. Pressed like a row (ItemRow.svelte)
  import { chipsOf, lineOf } from "../items";
  import { now } from "../shared.svelte";
  import type { Item } from "../types";
  import FilePicture from "./FilePicture.svelte";
  import Icon from "./Icon.svelte";
  import Marked from "./Marked.svelte";
  let { it, grid }: { it: Item; grid: boolean } = $props();
  const picked = $derived(now("sel").has(it.id)), chips = $derived(chipsOf(it));
</script>

<div class="it {picked ? "sel" : ""}{now("openItem") === it.id ? " on" : ""}" data-act="open" data-id={it.id}>
  {#if now("selecting")}<input type="checkbox" class="ck" data-act="pick" data-id={it.id} checked={picked}>{/if}
  <FilePicture {it} />
  {#if grid}
    <div class="cap" title={it.name}>{it.title || it.name}</div>
  {:else}
    <div class="grow"><div class="name">{it.title || it.name}</div>
      <div class="path">{lineOf(it)}</div>
      {#if it.summary}<div class="sum">{it.summary}</div>{/if}
      {#if it.snippet}<div class="snip"><Marked text={`…${it.snippet}…`} /></div>{/if}
      {#if chips.length || it.locked}
        <div class="chips">{#each chips as c}<span class={c.look}>{c.text}</span>{/each}{#if it.locked}<span class="chip lock" title="Edited by you; the AI won't change it"><Icon name="lock" />edited</span>{/if}</div>
      {/if}</div>
  {/if}
  <button type="button" class="x fmenu" data-act="fileMenu" data-id={it.id} aria-haspopup="menu" aria-label="More for {it.name}">⋯</button>
</div>
