<script lang="ts">
  // Home: what waits for the person first ("Needs you"), then its cards and what was added last. What it asks of the NAS, and which cards
  // an account gets, is in home.ts. The greeting and the search box are the frame's (router.ts)
  import { carryOn, mayCarryOn } from "../changes";
  import { dueData } from "../deadlines";
  import { fmtBytes, guard } from "../dom";
  import { pickGroup, skipLocked, spaceByKind, type HomeData, type SpaceBar } from "../home";
  import type { PageProps } from "../host.svelte";
  import { rvKeyLabel } from "../review";
  import { found } from "../safety";
  import { now } from "../shared.svelte";
  import HoldNotice from "../ui/HoldNotice.svelte";
  import HomeCard from "../ui/HomeCard.svelte";
  import Icon from "../ui/Icon.svelte";
  import OldHtml from "../ui/OldHtml.svelte";
  import Thumb from "../ui/Thumb.svelte";

  let { data: d, again }: PageProps<HomeData> = $props();

  const oneWaiting = $derived(d.g.total === 1);
  const locked = $derived(d.locked.length);
  const oneLocked = $derived(locked === 1);
  const needs = $derived([d.hold, d.hero, locked].filter(Boolean).length);
  const drives = $derived(d.health?.drives || []);
  const bad = $derived(drives.filter(x => x.status !== "ok").length);
  const disk = $derived(d.side?.disk);
  const pct = $derived(disk ? disk.used / disk.total * 100 : 0);
  const backup = $derived(d.side?.backup);

  /** Space by kind of file, filled in once Home is showing */
  let space = $state.raw<SpaceBar[]>([]);
  $effect(() => {
    if (!d.bars || !d.grid.includes("storage")) return;
    let live = true;
    void spaceByKind().then(bars => { if (live) space = bars; });
    return () => { live = false; };
  });

  /** A file that's been marked as sensitive, or as not, since Home was asked for is shown as it's marked now */
  const covered = (it: HomeData["recent"][number]) => { const on = now("marked").get(it.id); return on === undefined ? it : { ...it, sensitive: on }; };

  const fine = () => guard(async () => { if (!mayCarryOn()) return; await carryOn(); await again(); });
  const skip = () => guard(async () => { await skipLocked(); await again(); });
</script>

{#snippet empty(icon: string, said: string)}
  <div class="hempty"><Icon name={icon} /><span>{said}</span></div>
{/snippet}

<div class="home">
  <!-- Drawn anew with each answer: a row that was opened is closed again -->
  {#key d}
    {#if needs}
      <!-- A hold on the off-site copies first, then what's waiting for a yes, then the PDFs that need a password -->
      <section class="hneed"><h3>Needs you <span>{needs}</span></h3>
        {#if d.hold}<HoldNotice hold={d.hold} row {fine} />{/if}
        {#if d.hero}
          <details class="hneed-r"><summary><Icon name="review" /><b class="grow">{`${d.g.total.toLocaleString()} file${oneWaiting ? " is" : "s are"} waiting for your yes`}</b><a class="btn sm" href="#/review">{`Review ${oneWaiting ? "it" : "them"}`}</a><Icon name="chevl" /></summary>
            <div class="hneed-d"><p>{`Nasby worked out where ${oneWaiting ? "it belongs" : "they belong"}. Nothing moves until you approve it.`}</p>{#each d.g.groups.slice(0, 4) as x}<a href="#/review" onclick={() => pickGroup(x.key)}><span class="grow">{rvKeyLabel(x.key)}</span><b>{x.n.toLocaleString()}</b></a>{/each}</div></details>
        {/if}
        {#if locked}
          <details class="hneed-r"><summary><Icon name="lock" /><b class="grow">{`${locked === 200 ? "200 or more" : locked} PDF${oneLocked ? " needs" : "s need"} a password`}</b><button class="sm" onclick={skip}>{`Skip ${oneLocked ? "it" : "all"}`}</button><Icon name="chevl" /></summary>
            <div class="hneed-d"><p>{`Open ${oneLocked ? "it" : "one"} to type it, or skip ${oneLocked ? "it" : "them"} to leave ${oneLocked ? "it" : "them"} filed by name.`}</p>{#each d.locked.slice(0, 5) as f}<!-- svelte-ignore a11y_invalid_attribute --><a href="javascript:void 0" data-act="open" data-id={f.id} title={f.path}><span class="grow">{f.name}</span></a>{/each}{#if locked > 5}<p>{`and ${locked - 5} more`}</p>{/if}</div></details>
        {/if}
      </section>
    {/if}
  {/key}
  <div class="hgrid">
    {#each d.grid as card}
      {#if card === "review"}
        <HomeCard title="Review" href="#/review">
          {#if d.g.total}
            <div class="hbig">{d.g.total.toLocaleString()}<span>{`filing suggestion${oneWaiting ? "" : "s"} waiting`}</span></div>
            <div class="hlist">{#each d.g.groups.slice(0, 3) as x}<a href="#/review" onclick={() => pickGroup(x.key)}><span class="grow">{rvKeyLabel(x.key)}</span><span class="muted small">{x.n.toLocaleString() + (x.avg_conf === null ? "" : ` · ${Math.round(x.avg_conf * 100)}% sure`)}</span></a>{/each}</div>
          {:else if d.lost.review}
            {@render empty("cloudoff", d.lost.review)}
          {:else}
            {@render empty("review", "All caught up. New files get a suggestion as the AI reads them.")}
          {/if}
        </HomeCard>
      {:else if card === "due"}
        <HomeCard title="Coming up" href="#/deadlines">
          {#if d.due.length}
            <div class="hlist">{#each d.due as x}<!-- svelte-ignore a11y_invalid_attribute --><a href="javascript:void 0" {...dueData(x.row)}><span class="hdate"><b>{x.day}</b>{x.month}</span><span class="grow">{x.row.title || x.row.name}</span>{#if x.chip}<span class={x.chip.look}>{x.chip.text}</span>{/if}</a>{/each}</div>
          {:else if d.lost.due}
            {@render empty("cloudoff", d.lost.due)}
          {:else}
            {@render empty("cal", `Nothing in the next ${d.dueDays} days.`)}
          {/if}
        </HomeCard>
      {:else if card === "storage"}
        <HomeCard title="Storage & backups" href="#/status" cls={bad || d.ig?.issues.length ? "warn" : ""}>
          <div class="hstore">
            {#if d.lost.storage && !d.side}{@render empty("cloudoff", d.lost.storage)}{/if}
            {#if d.bars}<div id="hspace">
              {#if space.length}
                <div class="segbar" role="img" aria-label={`Space by kind of file: ${space.map(x => `${x.label} ${fmtBytes(x.bytes)}`).join(", ")}`}>{#each space as x}<i class={x.look} style="flex-grow:{x.bytes}" title={`${x.label}: ${fmtBytes(x.bytes)}, ${x.share.toFixed(1)}% of your files`}></i>{/each}</div>
                <div class="seglegend">{#each space as x}<span><b class="sw {x.look}"></b>{x.label} <span class="muted">{fmtBytes(x.bytes)}</span></span>{/each}</div>
              {/if}</div>{/if}
            {#if disk}<div><div class="row small"><b class="grow" style="font-weight:500">Storage</b><span class="muted">{`${fmtBytes(disk.used)} of ${fmtBytes(disk.total)}`}</span></div><span class="sfbar {pct > 90 ? 'full' : ''}"><i style="width:{pct.toFixed(1)}%"></i></span></div>{/if}
            {#if backup}<div class="hrow"><Icon name={backup.state === "off" || backup.state === "failed" ? "cloudoff" : "cloud"} /><span class="grow">{backup.label}</span>{#if backup.verified}<span class="chip {backup.verified.ok ? '' : 'due over'}">{backup.verified.ok ? "restore checked" : "restore check failed"}</span>{/if}</div>{/if}
            {#if drives.length}
              <div class="hrow"><Icon name="drive" /><span class="grow">{#if bad}<b class="warnt">{`${bad} drive${bad === 1 ? "" : "s"} need${bad === 1 ? "s" : ""} attention`}</b>{:else}{`${drives.length} drive${drives.length === 1 ? "" : "s"} healthy`}{/if}</span></div>
            {:else if d.health?.note}
              <div class="hrow muted small"><Icon name="drive" /><span class="grow">{d.health.note}</span></div>
            {/if}
            {#if d.ig?.issues.length}<div class="hrow"><Icon name="shield" /><span class="grow"><b class="warnt">{found(d.ig)}</b></span><a class="small" href="#/status">See</a></div>{/if}
          </div>
        </HomeCard>
      {:else if card === "addons"}
        <OldHtml html={d.addons} />
      {/if}
    {/each}
  </div>
  {#if d.wide}
    <section class="hrecent"><a class="hhead" href="#/search?sort=newest"><h3>Recently added</h3><Icon name="arrow" /></a>
      {#if d.recent.length}
        <div class="hthumbs">{#each d.recent as it}<div class="hfile"><!-- svelte-ignore a11y_invalid_attribute --><a href="javascript:void 0" data-act="open" data-id={it.id} title={it.name}><span class="tn"><Thumb it={covered(it)} /></span><span class="small">{it.title || it.name}</span></a><button type="button" class="x fmenu" data-act="fileMenu" data-id={it.id} aria-haspopup="menu" aria-label={`More for ${it.name}`}>⋯</button></div>{/each}</div>
      {:else if d.lost.recent}
        {@render empty("cloudoff", d.lost.recent)}
      {:else}
        {@render empty("folder", "Nothing indexed yet. Nasby looks for new files every few minutes.")}
      {/if}
    </section>
  {/if}
  <div class="hfoot">{#if d.tip}<span class="muted small">Tip: press <kbd>{`${d.tip} K`}</kbd> to jump anywhere or run an action.</span>{/if}<button class="sm ghost optbtn" data-act="pageOpts" data-route="home"><Icon name="gear" />Customize Home</button></div>
</div>
