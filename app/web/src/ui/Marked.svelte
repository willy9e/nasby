<script lang="ts">
  // Words of a file with what was found in them marked. The NAS sends them with <mark> around it: they're taken apart, and the rest stays text
  import { foundIn } from "../items";
  let { text }: { text: string } = $props();
</script>

{#each foundIn(text) as p}{#if p.hit}<mark>{p.text}</mark>{:else}{p.text}{/if}{/each}
