<script lang="ts">
  // Columns side by side, with a label under about a dozen of them and under the last
  import { keyed } from "../../keyed";
  import { tipped } from "./chart";
  let { rows }: { rows: { label: string; value: number; tip: string }[] } = $props();
  const max = $derived(Math.max(1, ...rows.map(r => r.value)));
  const every = $derived(Math.ceil(rows.length / 12));
</script>

<div class="cols">{#each keyed(rows, r => r.label) as { x: r, key }, i (key)}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex (the focus is how the keyboard gets the tooltip) -->
    <div class="col" tabindex="0" data-tip={r.tip} {@attach tipped}><div class="col-t"><i style="height:{Math.max(1, r.value / max * 100)}%"></i></div>
    <div class="col-l">{i % every === 0 || i === rows.length - 1 ? r.label : ""}</div></div>{/each}</div>
