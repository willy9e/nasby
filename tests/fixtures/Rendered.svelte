<script lang="ts">
  // For tests/test_svelte_rules.py only: it shows that web_render.py draws a component. No page uses it
  import { fmtBytes } from "@core/dom";

  let { title, files = [] }: { title: string; files?: { name: string; size: number }[] } = $props();
  let open = $state(true);
  const total = $derived(files.reduce((n, f) => n + f.size, 0));
</script>

<h2>{title}</h2>
{#if files.length}
  <button aria-expanded={open} onclick={() => { open = !open; }}>{files.length} files, {fmtBytes(total)}</button>
  <ul>{#each files as f (f.name)}<li class="it" class:big={f.size > 1e6}>{f.name}</li>{/each}</ul>
{:else}
  <p class="muted">Nothing here</p>
{/if}
