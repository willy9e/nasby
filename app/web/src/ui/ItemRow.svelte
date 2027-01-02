<script lang="ts">
  // A file in Browse's or Search's list, in columns. What's pressed on it (open, pick, fileMenu) goes by its name to events.ts, as on every page
  import { dueOf, factsOf, tagOf, whyOf } from "../items";
  import { fmtBytes, fmtDate } from "../dom";
  import { now } from "../shared.svelte";
  import type { Item } from "../types";
  import FilePicture from "./FilePicture.svelte";
  import Marked from "./Marked.svelte";
  let { it, searched }: { it: Item; searched: boolean } = $props();
  const picked = $derived(now("sel").has(it.id)), tag = $derived(tagOf(it)), due = $derived(dueOf(it.expires)), why = $derived(whyOf(it, searched));
</script>

<div class="it {picked ? "sel" : ""}{now("openItem") === it.id ? " on" : ""}" data-act="open" data-id={it.id}>
  {#if now("selecting")}<input type="checkbox" class="ck" data-act="pick" data-id={it.id} checked={picked}>{/if}
  <span class="tnbox"><FilePicture {it} />{#if tag}<em class={tag.look}>{tag.text}</em>{/if}</span>
  <div class="grow"><div class="name" title={searched ? it.path : it.name}>{it.title || it.name}</div><div class="path">{#if why}<Marked text={why} />{:else}{factsOf(it, searched)}{/if}</div></div>
  {#if due}<span class="c-due"><span class={due.look}>{due.text}</span></span>{:else}<span class="c-due none" aria-hidden="true">–</span>{/if}
  <span class="c-size">{fmtBytes(it.size)}</span><span class="c-date">{fmtDate(it.mtime)}</span><button type="button" class="x fmenu" data-act="fileMenu" data-id={it.id} aria-haspopup="menu" aria-label="More for {it.name}">⋯</button>
</div>
