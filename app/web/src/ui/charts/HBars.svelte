<script lang="ts">
  // Ranked bars, the longest of them full width
  import { keyed } from "../../keyed";
  import { tipped, type BarRow } from "./chart";
  let { rows }: { rows: BarRow[] } = $props();
  const max = $derived(Math.max(1, ...rows.map(r => r.value)));
</script>

<div class="hbars">{#each keyed(rows, r => r.href ?? r.label) as { x: r, key } (key)}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex (the focus is how the keyboard gets the tooltip) -->
    <div class="hb" tabindex="0" data-tip={r.tip ?? ""} {@attach tipped}>
      <div class="hb-l" title={r.label}>{#if r.href}<a href={r.href}>{r.label}</a>{:else}{r.label}{/if}</div>
      <div class="hb-t"><i style="width:{Math.max(0.6, r.value / max * 100)}%"></i><span>{r.text}</span></div></div>{/each}</div>
