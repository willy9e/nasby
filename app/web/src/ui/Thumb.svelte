<script lang="ts">
  // A file's thumbnail, or a badge with its extension: when it has none, and when the picture didn't come. thumbHTML (items.ts) for the pages that haven't moved
  import { pictureOf, type ThumbOf } from "../items";
  import { now } from "../shared.svelte";
  let { it }: { it: ThumbOf } = $props();
  const p = $derived((now("cfg"), pictureOf(it)));
  /** The one that didn't come: another file's in its place is tried */
  let broken = $state<string | null>(null);
</script>

{#snippet picture()}
  {#if p.src && p.src !== broken}<img class={p.page ? "page" : undefined} loading="lazy" decoding="async" src={p.src} alt="" onerror={() => { broken = p.src; }}>{:else}<span class="badge-ext">{p.badge}</span>{/if}
{/snippet}

{#if p.blurred}<span class="sens">{@render picture()}</span>{:else}{@render picture()}{/if}
