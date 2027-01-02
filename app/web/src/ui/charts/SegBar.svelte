<script lang="ts">
  // One whole in one bar, its parts named under it
  import { fmtBytes } from "../../dom";
  import { tipped } from "./chart";
  let { parts, total }: { parts: { name: string; bytes: number; look: string }[]; total: number } = $props();
  const share = (bytes: number) => total ? bytes / total * 100 : 0;
</script>

<div class="segbar">{#each parts as g (g.name)}
    {const p = $derived(share(g.bytes))}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex (the focus is how the keyboard gets the tooltip) -->
    <i class={g.look} style="flex-grow:{g.bytes}" tabindex="0" data-tip="{g.name}: {fmtBytes(g.bytes)} ({p.toFixed(1)}%)" {@attach tipped}>{#if p >= 9}<span>{Math.round(p)}%</span>{/if}</i>{/each}</div>
<div class="seglegend">{#each parts as g (g.name)}<span><b class="sw {g.look}"></b>{g.name} <span class="muted">{fmtBytes(g.bytes)}</span></span>{/each}</div>
