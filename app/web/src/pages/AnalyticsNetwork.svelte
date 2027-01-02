<script lang="ts">
  // Analytics' network card: what Nasby itself sends and receives, and how fast right now
  import { NET_RANGES, netChart, watchSpeed, type NetShown, type Range } from "../analytics";
  import type { NetworkNow } from "../api-types";
  import { fmtBytes, fmtDate } from "../dom";
  import { keyed } from "../keyed";
  import { tipped } from "../ui/charts/chart";
  import VizCard from "../ui/charts/VizCard.svelte";
  import Icon from "../ui/Icon.svelte";

  let { shown, pick }: { shown: NetShown; pick: (range: Range) => void } = $props();
  const n = $derived(shown.found);
  const chart = $derived(n?.since ? netChart(n) : null);

  let speed: NetworkNow | null = $state.raw(null);
  const speeds = (line: Element) => watchSpeed(line.closest("#netcard") ?? line, said => { speed = said; });
  const why = $derived(n?.reasons.find(r => r.key === speed?.reasons[0])?.label);
</script>

{#snippet rate(icon: string, bytes: number, said: string)}
  <span class="net-rate" title={said}><Icon name={icon} /><b>{fmtBytes(bytes)}/s</b><span class="sr">{said}</span></span>
{/snippet}

{#snippet now()}
  <div class="net-now" id="netnow" {@attach speeds}>{#if !speed}—{:else if !speed.sent_per_s && !speed.received_per_s}Quiet{:else}{@render rate("download", speed.received_per_s, "down")}{@render rate("upload", speed.sent_per_s, "up")}{#if why}<span>· {why}</span>{/if}{/if}</div>
{/snippet}

{#snippet ranges()}
  <div class="seg" role="group" aria-label="Range">{#each NET_RANGES as [k, l] (k)}<button data-v={k} class={k === shown.range ? "on" : ""} aria-pressed={k === shown.range} onclick={() => pick(k)}>{l}</button>{/each}</div>
{/snippet}

<div class="netw" id="netcard">
  {#if !n}
    <VizCard title="Network"><div class="small muted">{shown.why || "Loading…"}</div></VizCard>
  {:else}
    <VizCard title="Network" sub={now} rows={chart?.rows ?? null} cols={chart?.cols} tools={n.since ? ranges : undefined}>
      {#if !chart}
        <div class="small muted net-foot">Builds up from now: Nasby started counting today.</div>
      {:else}
        <div class="net-sums"><div><div class="small muted">Sent</div><div class="net-n">{fmtBytes(n.sent)}</div></div><div><div class="small muted">Received</div><div class="net-n">{fmtBytes(n.received)}</div></div></div>
        {#if chart.legend.length}
          <div class="seglegend net-legend">{#each chart.legend as r (r.key)}<span><b class="sw n-{r.key}"></b>{r.label} <span class="muted">{fmtBytes(r.bytes)}</span></span>{/each}</div>
          <div class="cols net-cols">{#each keyed(chart.columns, c => c.t) as { x: c, key } (key)}
              <!-- svelte-ignore a11y_no_noninteractive_tabindex (the focus is how the keyboard gets the tooltip) -->
              <div class="col" tabindex="0" data-tip={c.tip} {@attach tipped}><div class="col-t">{#if c.sum}<span class="stk" style="height:{c.height}%">{#each c.parts as p (p.key)}<i class="n-{p.key}" style="flex-grow:{p.grow}"></i>{/each}</span>{/if}</div>
              <div class="col-l">{c.label}</div></div>{/each}</div>
          <div class="segbar net-where">{#each chart.places.filter(p => p.bytes > 0) as p (p.key)}
              <!-- svelte-ignore a11y_no_noninteractive_tabindex (the focus is how the keyboard gets the tooltip) -->
              <i class="n-{p.key}" style="flex-grow:{p.bytes}" tabindex="0" data-tip="{p.name}: {fmtBytes(p.bytes)}" {@attach tipped}></i>{/each}</div>
          <div class="seglegend">{#each chart.places as p (p.key)}<span><b class="sw n-{p.key}"></b>{p.name} <span class="muted">{fmtBytes(p.bytes)}</span></span>{/each}</div>
        {/if}
        <div class="small muted net-foot">Counts what Nasby itself sends and receives since {fmtDate(n.since)}. Updates, and a connected AI or email service, aren't counted.</div>
      {/if}
    </VizCard>
  {/if}
</div>
