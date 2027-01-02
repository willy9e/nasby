<script lang="ts">
  // One drive in full: what its health means, its numbers and how they've changed, its self-tests, and every reading it
  // reports. What it asks of the NAS and works out is in drive.ts
  import { ST, charts, days, selfTest, trend } from "../drive";
  import { fmtBytes, fmtDateTime, guard } from "../dom";
  import type { PageProps } from "../host.svelte";
  import type { DriveDetail } from "../types";

  let { data: d }: PageProps<DriveDetail> = $props();
  const r = $derived(d.readings);
  const state = $derived(ST[d.status]);
  const nums = $derived<[name: string, value: string][]>([["Powered on", days(r.hours)], ["Power cycles", d.power_cycles != null ? d.power_cycles.toLocaleString() : "–"],
    ["Written over its life", r.written != null ? fmtBytes(r.written) : "–"],
    ...(r.wear != null ? [["Rated life used", `${r.wear}%`] as [string, string]] : []),
    ...(d.unsafe_shutdowns != null ? [["Power lost without shutting down", d.unsafe_shutdowns.toLocaleString()] as [string, string]] : []),
    ["Errors it has logged", d.errors_logged != null ? d.errors_logged.toLocaleString() : "0"]]);
  const range = $derived(d.temp_min != null && d.temp_max != null ? `(${d.temp_min}–${d.temp_max}°C over its life)` : "");

  /** A test that was asked for here: of this report, so that a newer one, or another drive's, starts without it */
  let asked = $derived.by(() => { void d; return false; });
  const testing = $derived(d.test_running || asked);
  const test = () => guard(async () => {
    const of = d;
    await selfTest(of.key);
    if (d === of) asked = true;                          // not on the page of another drive, opened while the NAS answered
  });
</script>

<div class="toolbar"><a href="#/status" class="small">‹ Status</a></div>
<div class="toolbar"><h2 style="margin:0">{d.name}</h2><span class="chip {state[1]}">{state[0]}</span><span class="muted">{[d.device, d.size && fmtBytes(d.size)].filter(Boolean).join(" · ")}</span></div>
<div class="card note {d.status === "fail" ? "bad" : ""}" style="margin-bottom:12px">{#if d.status !== "ok"}<b>{d.notes.join(" · ")}</b><br>{/if}{d.advice}</div>
{#if d.issues.length}
  <div class="card proprep"><h3 style="margin-top:0">What to look at</h3>{#each d.issues as i}{const change = $derived(trend(d.history, i.name))}<div style="padding:6px 0;border-bottom:1px solid var(--line)"><div class="row"><b class="grow">{i.name}: {i.value}</b>{#if change}<span class={change.look}>{change.words}</span>{/if}</div><div class="small muted">{i.what}</div></div>{/each}</div>
{/if}
<div class="dnums">
  <div class="card"><div class="muted small">Temperature</div><b>{r.temp != null ? `${r.temp}°C` + (range ? " " : "") : "–"}{#if r.temp != null && range}<span class="muted small">{range}</span>{/if}</b></div>
  {#each nums as [name, value] (name)}<div class="card"><div class="muted small">{name}</div><b>{value}</b></div>{/each}
</div>
{#if d.history.length >= 2}
  <div class="card proprep"><h3 style="margin-top:0">Over time</h3>{#each charts(d.history) as c (c.label)}<div class="dspark"><div class="row small"><b class="grow">{c.label}</b><span class="muted">{c.range}</span></div>
        <svg viewBox={c.size} preserveAspectRatio="none" role="img" aria-label="{c.label} over time"><polyline points={c.points} fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg></div>{/each}</div>
{:else}
  <p class="small muted">Nasby starts keeping this drive's readings day by day now; charts of how they change show up after a couple of days.</p>
{/if}
<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Self-tests</h3>{#if d.can_test}<button class="sm" disabled={testing} onclick={test}>{testing ? "Testing…" : "Run a short self-test"}</button>{/if}</div>
  <p class="small muted">The drive checks itself (about two minutes; your files aren't touched, and the drive keeps working). The result shows here when it's done.</p>
  {#if d.tests.length}
    <table class="small"><tbody><tr class="muted"><td>Test</td><td>Result</td><td class="num">At</td></tr>{#each d.tests as t}<tr><td>{t.kind}</td><td class={t.passed === false ? "err" : ""}>{t.result}</td><td class="num">{t.hours != null ? days(t.hours) : ""}</td></tr>{/each}</tbody></table>
  {:else}
    <p class="small muted">No tests on record.</p>
  {/if}</div>
<div class="card proprep"><h3 style="margin-top:0">About this drive</h3><table class="small"><tbody>{#each d.facts as f}<tr><td class="muted" style="padding-right:16px">{f.label}</td><td>{f.value}</td></tr>{/each}</tbody></table></div>
{#if d.attributes.length || d.nvme.length}
  <!-- Another drive's starts folded -->
  {#key d.key}
    <details class="card proprep"><summary><b>Every reading it reports</b> <span class="muted small">(SMART)</span></summary>
      {#if d.attributes.length}
        <p class="small muted">“Value” counts down from 100 or more as a part wears; the drive is in trouble when it reaches “Limit”. “Raw” is the actual count or measurement.</p>
        <div class="tablewrap"><table class="small dattr"><tbody><tr class="muted"><td>ID</td><td>Reading</td><td class="num">Value</td><td class="num">Worst</td><td class="num">Limit</td><td class="num">Raw</td></tr>
          {#each d.attributes as a}<tr class={a.failing ? "err" : a.watch ? "warnt" : ""}><td>{a.id ?? ""}</td><td>{a.name}</td><td class="num">{a.value ?? ""}</td><td class="num">{a.worst ?? ""}</td><td class="num">{a.thresh ?? ""}</td><td class="num">{a.raw}</td></tr>{/each}</tbody></table></div>
      {:else}
        <table class="small"><tbody>{#each d.nvme as n}<tr><td class="muted" style="padding-right:16px">{n.name}</td><td class="num">{n.raw}</td></tr>{/each}</tbody></table>
      {/if}</details>
  {/key}
{/if}
<!-- The click listener of events.ts knows a link of old code by this very address, and "read it now" is Status's button -->
<!-- svelte-ignore a11y_invalid_attribute -->
<p class="small muted">{(d.checked ? `Read ${fmtDateTime(d.checked)}. ` : "") + "Read once an hour; "}<a href="javascript:void 0" data-act="healthNow">read it now</a>.</p>
