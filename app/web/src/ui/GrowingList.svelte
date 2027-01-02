<script lang="ts" generics="T extends { id: number }">
  // A long list, a screenful at a time: the first CHUNK now, the next when the reader gets near the end. Other data of the same list leaves it as long
  // as it has grown. Another list begins at its top again: the page puts it in a {#key}
  import type { Snippet } from "svelte";
  import { CHUNK } from "../items";
  let { items, row }: { items: T[]; row: Snippet<[T]> } = $props();
  let size = $state(CHUNK);
  const shown = $derived(items.length <= size + CHUNK / 2 ? items : items.slice(0, size));

  // The last one is watched from a distance, and anew each time the list has grown: it may still be in view
  const end = (mark: HTMLElement) => {
    const near = new IntersectionObserver(seen => { if (seen.some(x => x.isIntersecting)) { size += CHUNK; near.unobserve(mark); near.observe(mark); } }, { rootMargin: "1200px 0px" });
    near.observe(mark);
    return () => near.disconnect();
  };
</script>

{#each shown as it (it.id)}{@render row(it)}{/each}
<!-- data-w: one that items.ts doesn't have to watch -->
{#if shown.length < items.length}<div class="growmark" data-w="1" aria-hidden="true" {@attach end}></div>{/if}
