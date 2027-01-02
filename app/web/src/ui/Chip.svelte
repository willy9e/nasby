<script lang="ts">
  // A part's state: the words say it, the colour only helps. stateChip (dom.ts) for the pages that have moved
  let { look, text }: { look: "good" | "warn" | "off"; text: string } = $props();
</script>

<span class="state {look}">{text}</span>
