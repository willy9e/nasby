<script lang="ts">
  // Analytics: how full the NAS is and what's using the space, its backups, and what Nasby sends and receives. What it asks of the
  // NAS and works out is in analytics.ts
  import { BACKUP_ICON, BACKUP_SAID, ago, askNet, byItself, chartsOf, diskParts, forecastSaid, freeable, measureAgain, net, pct, tiles, type AnalyticsPage, type NetShown, type Range } from "../analytics";
  import { dirOf, fmtBytes, guard } from "../dom";
  import type { PageProps } from "../host.svelte";
  import { hiddenPart } from "../prefs";
  import { hideTip, keyed, tipped } from "../ui/charts/chart";
  import Columns from "../ui/charts/Columns.svelte";
  import HBars from "../ui/charts/HBars.svelte";
  import LineChart from "../ui/charts/LineChart.svelte";
  import SegBar from "../ui/charts/SegBar.svelte";
  import VizCard from "../ui/charts/VizCard.svelte";
  import Icon from "../ui/Icon.svelte";
  import PageHead from "../ui/PageHead.svelte";
  import AnalyticsNetwork from "./AnalyticsNetwork.svelte";

  let { data: d, again }: PageProps<AnalyticsPage> = $props();
  const a = $derived(d.a), v = $derived(a.volume), disk = $derived(v?.disk);
  const used = $derived(disk ? pct(disk.used, disk.total) : 0);
  const charts = $derived(chartsOf(a)), cleanup = $derived(freeable(a));
  const forecast = $derived(a.forecast && a.forecast.used != null ? forecastSaid(a.forecast) : null);
  const hidden = (part: string) => hiddenPart("analytics.hidden", part);
  /** The address of a file's row: events.ts opens the file and stops the link by these very words */
  const nowhere = "javascript:void 0";

  // While the NAS is being measured it's asked again by itself. A tab that's out of sight asks nothing until it's shown, and after a
  // missed answer the page stays as it is
  $effect(() => {
    if (!d.a.running) return;
    let timer: ReturnType<typeof setTimeout>, over = false;
    // Asked for again whatever came of it: when the page was drawn anew meanwhile, the answer is dropped and no new numbers come.
    // New numbers end this timer's run before it gets here (`over`)
    const later = (ms: number) => { if (!over) timer = setTimeout(look, ms); };
    const look = () => {
      if (document.hidden) { later(4000); return; }
      byItself(again).then(() => later(15000), () => later(15000));
    };
    later(15000);
    return () => { over = true; clearTimeout(timer); };
  });

  // The network card's numbers come by themselves, before or after the page's
  let shown: NetShown = $state.raw({ ...net });
  const showNet = (newest: boolean) => { if (newest) { shown = { ...net }; hideTip(); } };
  $effect(() => { void d.network?.then(showNet); });
  function pick(range: Range) {
    const asked = askNet(range);
    shown = { ...net };                  // the choice is marked at once
    void asked.then(showNet);
  }

  const measure = () => guard(async () => { await measureAgain(); await again(); });
</script>

<PageHead title="Analytics" note="" route="analytics" />
{#if !hidden("forecast") && forecast}
  <div class="card forecast"><div class="row"><Icon name="chart" /><b class="grow">{forecast.head}</b></div>
    <div class="small muted">{forecast.more}</div></div>
{/if}
{#if !hidden("hero")}
  {#if v && disk}
    <div class="card viz hero"><div class="row wrap" style="justify-content:space-between;align-items:flex-end;gap:12px">
        <div><div class="muted small">Used on this NAS</div><div class="hero-n">{fmtBytes(disk.used)}</div>
          <div class="muted">of {fmtBytes(disk.total)} · <b>{fmtBytes(disk.free)}</b> free</div></div>
        <div class="small muted" style="text-align:right">{a.running ? "Measuring now…" : `Measured ${ago(v.at)}${v.seconds ? ` in ${Math.round(v.seconds / 60) || "<1"} min` : ""}`}<br>
          <button class="sm" disabled={a.running} onclick={measure}>Measure again</button></div></div>
        <!-- svelte-ignore a11y_no_noninteractive_tabindex (the focus is how the keyboard gets the tooltip) -->
        <div class="meter {used > 90 ? 'serious' : used > 80 ? 'warning' : ''}" tabindex="0" data-tip="{used.toFixed(1)}% used" {@attach tipped}><i style="width:{used}%"></i></div>
        {#if used > 80}<div class="small" style="margin-top:6px"><span class="chipst {used > 90 ? 'serious' : 'warning'}"><b>!</b>{used > 90 ? "Almost full" : "Getting full"}</span></div>{/if}
        <h3 style="margin:18px 0 8px">What's using the space</h3><SegBar parts={diskParts(v.groups, disk)} total={disk.total} />
        {#if !v.whole_volume}<div class="small muted" style="margin-top:8px">Only your Nasby folder is measured. Update Nasby (it adds a read-only view of the whole volume) to include Immich, apps and backups stored elsewhere.</div>{/if}
        {#if v.truncated}<div class="small muted" style="margin-top:8px">The volume is very large, so this measurement stopped early; numbers are a lower bound.</div>{/if}</div>
  {:else}
    <div class="card viz hero"><b>Measuring your NAS…</b><div class="small muted" style="margin-top:4px">The first full measurement runs in the background and can take a while on a big NAS. Indexed files are shown below in the meantime.</div>
        <button class="sm" style="margin-top:8px" disabled={a.running} onclick={measure}>{a.running ? "Measuring…" : "Measure now"}</button></div>
  {/if}
{/if}
{#if !hidden("tiles")}
  <div class="stats two">{#each tiles(a) as t (t.name)}<div class="card stat"><div class="muted">{t.name}</div><div class="v">{t.value}</div><div class="muted small">{#if t.href}<a href={t.href}>{t.sub}</a>{:else}{t.sub}{/if}</div></div>{/each}</div>
{/if}
<div class="vgrid">
  {#if !hidden("network")}<AnalyticsNetwork {shown} {pick} />{/if}
  {#if !hidden("backups") && v}
    {#if v.backups.length}
      <div class="card viz"><div class="viz-head"><div><b>Backups</b><div class="small muted">Found on the NAS. Scheduled backups older than {a.backup_warn_days} days are flagged.</div></div></div>
        {#each keyed(v.backups, b => b.path) as { x: b, key } (key)}
          <div class="bk"><div class="bk-i">{BACKUP_ICON[b.kind] || "🗂️"}</div><div class="grow" style="min-width:0"><b>{b.name}</b> <span class="muted small">{b.kind + (b.snapshots ? ` · ${b.snapshots} backups kept` : "")}</span>
            <div class="small muted ellip" title={b.path}>{b.path}</div></div><div style="text-align:right"><div><b>{fmtBytes(b.bytes)}</b></div>{#if b.status}<span class="chipst {b.status}"><b>{BACKUP_SAID[b.status][0]}</b>{BACKUP_SAID[b.status][1]} · last {ago(b.last)}</span>{:else}<span class="small muted">changed {ago(b.last)}</span>{/if}</div></div>
        {/each}</div>
    {:else}
      <div class="card viz"><b>Backups</b><div class="small muted" style="margin-top:4px">No backups found on this NAS. Mac Time Machine, Windows File History, iPhone backups and folders named "Backup" show up here automatically. To back up a Mac: on the NAS, turn on Time Machine for a shared folder; on the Mac, System Settings → General → Time Machine → Add Backup Disk.</div></div>
    {/if}
  {/if}
  {#if !hidden("cleanup") && cleanup.length}
    <div class="card viz"><div class="viz-head"><div><b>Where you could free space</b><div class="small muted">Nothing is deleted from here; this just points the way.</div></div><a class="btn sm primary" href="#/cleanup">Make a clean-up plan</a></div>
      {#each cleanup as r (r.title)}<div class="bk"><div class="grow" style="min-width:0"><b>{r.title}</b><div class="small muted">{r.sub}</div></div><div style="text-align:right"><b>{fmtBytes(r.bytes)}</b>{#if r.href}<div class="small"><a href={r.href}>{r.cta}</a></div>{/if}</div></div>{/each}</div>
  {/if}
  {#if !hidden("types")}<VizCard title="By file type" sub="Space used by each kind of file Nasby has indexed" rows={charts.kinds.map(k => [k.label, k.text])} cols={["Type", "Size"]}><HBars rows={charts.kinds} /></VizCard>{/if}
  {#if !hidden("folders")}<VizCard title="Biggest folders" sub={charts.wholeNas ? "Across the whole NAS" : "In your Nasby folder"} rows={charts.folders.map(f => [f.label, f.text])} cols={["Folder", "Size"]}><HBars rows={charts.folders} /></VizCard>{/if}
  {#if !hidden("exts")}<VizCard title="By file extension" sub="Top 15 by size" rows={charts.exts.map(e => [e.label, e.text])} cols={["Extension", "Size"]}><HBars rows={charts.exts} /></VizCard>{/if}
  {#if charts.years.length && !hidden("age")}<VizCard title="By age" sub="Size of files by the year they were last changed" rows={charts.years.map(y => [y.label, fmtBytes(y.value)])} cols={["Year", "Size"]}><Columns rows={charts.years} /></VizCard>{/if}
  {#if !hidden("history")}
    {const h = $derived(charts.history)}
    <VizCard title="Used space over time" sub={h.length < 2 ? "Builds up as Nasby measures once a day" : `${h[0].x.toLocaleDateString()} to today`} rows={h.length ? h.map(p => [p.x.toLocaleDateString(), fmtBytes(p.y)]) : null} cols={["Day", "Used"]}>
      {#if h.length >= 2}<LineChart points={h} />{:else}<div class="small muted" style="padding:20px 0">Check back tomorrow: the line starts once there are two days of measurements.</div>{/if}
    </VizCard>
  {/if}
  {#if charts.cameras.length && !hidden("cameras")}<VizCard title="Cameras" sub="Photos with camera details, by camera" rows={charts.cameras.map(k => [k.label, k.text])} cols={["Camera", "Photos"]}><HBars rows={charts.cameras} /></VizCard>{/if}
  {#if !hidden("largest")}
    <VizCard title="Largest files"><div class="lf">{#each a.index.largest as f (f.id)}<a href={nowhere} data-act="open" data-id={f.id} class="lf-r"><span class="ellip" title={f.path}>{f.name}<span class="muted small">{" · " + (dirOf(f.path) || "/")}</span></span><b>{fmtBytes(f.size)}</b></a>{/each}</div></VizCard>
  {/if}
</div>
