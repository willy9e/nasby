<script lang="ts">
  // How far something is, as the thin bar that the sidebar has too
  let { done, of }: { done: number; of: number } = $props();
</script>

<span class="sfbar"><i style="width:{Math.min(100, done / of * 100).toFixed(1)}%"></i></span>
