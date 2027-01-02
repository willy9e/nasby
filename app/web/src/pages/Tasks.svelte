<script lang="ts">
  // Tasks: what Nasby is doing, what's waiting and why, and what it uses. What it asks of the NAS and works out is in tasks.ts
  import { fmtBytes, guard } from "../dom";
  import type { PageProps } from "../host.svelte";
  import { HOURS, SHARES, backupNow, hour, lookOf, memoryBar, n, pausedUntil, pct, progressWords, scanNow, setControl, share, usualGB } from "../tasks";
  import type { Task, Tasks } from "../types";
  import Chip from "../ui/Chip.svelte";
  import Icon from "../ui/Icon.svelte";
  import PageHead from "../ui/PageHead.svelte";
  import Progress from "../ui/Progress.svelte";

  let { data: d, again }: PageProps<Tasks> = $props();
  const c = $derived(d.control);

  const by = (...states: string[]) => d.tasks.filter(t => states.includes(t.state));
  const run = $derived(by("running")), wait = $derived(by("waiting", "paused", "failed"));
  const idle = $derived(by("idle").filter(t => t.key !== "update")), off = $derived(by("off"));

  /** The numbers move by themselves: 4 s after the ones that are shown came, they're asked for again. Not while nobody looks, nor
   *  while a choice is being made in one of the boxes. A NAS that's away for a moment isn't said: it's asked again, later */
  $effect(() => {
    void d;
    let timer: ReturnType<typeof setTimeout>, over = false;
    const look = () => {
      if (document.hidden || document.activeElement?.tagName === "SELECT") { timer = setTimeout(look, 4000); return; }
      // Asked for again whatever came of it: when the page was drawn anew meanwhile, the answer is dropped and no new numbers come.
      // New numbers end this timer's run before it gets here (`over`)
      const later = (ms: number) => { if (!over) timer = setTimeout(look, ms); };
      again().then(() => later(4000), () => later(15000));
    };
    timer = setTimeout(look, 4000);
    return () => { over = true; clearTimeout(timer); };
  });

  /** A choice or a button: told to the NAS, and what it makes of it is shown. The box it was made in is let go of, as the page waits while one has the focus */
  const choose = (body: Record<string, unknown>, box?: HTMLElement) => guard(async () => { await setControl(body); await again(); box?.blur(); });
  /** Both hours as they stand in their boxes, also one whose answer isn't there yet */
  const night = (box: HTMLSelectElement) => choose({ night: [...box.parentElement!.querySelectorAll("select")].map(x => Number(x.value)) }, box);

  // All of the NAS's memory as one bar, drawn once its width is known. Each time new numbers come it's measured anew
  let bar: HTMLElement | undefined = $state(), wide = $state(0);
  $effect(() => { void d; wide = bar?.clientWidth ?? 0; });
  const memory = $derived(wide ? memoryBar(d, wide) : null);
  const looks = $derived(lookOf(d));
  const used = $derived(d.mem ?? d.containers.reduce((t, x) => t + (x.mem ?? 0), 0));
  const nas = $derived(`this NAS, ${d.cores} ${d.cores === 1 ? "core" : "cores"}${d.mem_total ? ` and ${usualGB(d.mem_total)} GB` : ""}`);
</script>

{#snippet row(t: Task)}
  {const words = $derived(progressWords(t))}
  <div class="taskrow {t.state}"><span class="tico"><Icon name={t.icon} /></span><div class="grow" style="min-width:0">
      <div class="row"><b>{t.name}</b>{#if t.state === "failed"}<Chip look="warn" text="Failed" />{:else if t.state === "paused"}<Chip look="off" text="Paused" />{/if}</div>
      <div class="small muted">{#if t.state === "running" && t.detail}<span class="ellip" title={t.detail}>{t.detail}</span>{:else}{t.why || t.what}{/if}</div>
      {#if t.left || words.length}<div class="small">{#if t.left}<b>{n(t.left)}</b>{/if}{(t.left ? " waiting" + (words.length ? " · " : "") : "") + words.join(" · ")}</div>{/if}
      {#if t.progress && t.progress[1]}<Progress done={t.progress[0]} of={t.progress[1]} />{/if}</div>
    {#if t.mode}<select class="tmode" data-job={t.key} aria-label="When {t.name} runs" bind:value={() => t.mode, () => {}} onchange={e => choose({ jobs: { [t.key]: e.currentTarget.value } }, e.currentTarget)}><option value="auto">Any time</option><option value="night">At night</option><option value="off">Paused</option></select>{/if}
    {#if t.key === "scan" && t.state !== "running"}<button class="sm" onclick={() => guard(scanNow)}>Scan now</button>{:else if t.key === "backup" && t.state !== "running"}<button class="sm" onclick={() => guard(backupNow)}>Back up now</button>{/if}</div>
{/snippet}

{#snippet card(title: string, list: Task[], none = "")}
  {#if list.length || none}
    <h3>{title}</h3><div class="card tasklist">{#each list as t (t.key)}{@render row(t)}{:else}<div class="muted small" style="padding:12px 14px">{none}</div>{/each}</div>
  {/if}
{/snippet}

{#snippet hours(at: number, id: string)}
  <select {id} aria-label="Hour" bind:value={() => String(c.night[at]), () => {}} onchange={e => night(e.currentTarget)}>{#each HOURS as h (h)}<option value={String(h)}>{hour(h)}</option>{/each}</select>
{/snippet}

<PageHead title="Tasks" note="Updates by itself" route="tasks" wide />
{#if !d.worker_ok}<div class="note"><Chip look="warn" text="needs attention" /> The part that does the background work hasn't answered for a while. It may just be restarting.<details class="howfix" id="wfix"><summary>How to fix</summary><div>If this stays, check the background worker on <a href="#/apps">Apps</a>.</div></details></div>{/if}
{#if !d.ai_ok}<div class="note">The AI isn't answering, so reading new files is waiting. Everything else carries on, and Nasby looks for it again every minute. See <a href="#/ai">AI</a>.</div>{/if}
<div class="stats tasknums"><div class="stat"><div class="small muted">CPU</div><div class="v">{pct(d.cpu) || "–"}</div><div class="small muted">of this NAS's {d.cores} cores, by Nasby</div></div>
  <div class="stat"><div class="small muted">Memory</div><div class="v">{d.mem != null ? fmtBytes(d.mem) : "–"}</div><div class="small muted">{d.mem_total ? `of ${fmtBytes(d.mem_total)}, by Nasby` : "used by Nasby"}</div></div>
  <div class="stat"><div class="small muted">Running</div><div class="v">{run.length}</div><div class="small muted">{wait.length} waiting</div></div>
  {#if d.errors}<div class="stat"><div class="small muted">Couldn't be read</div><div class="v">{n(d.errors)}</div><div class="small"><a href="#/status">See which files</a></div></div>{/if}</div>

<div class="card taskctl">
  {#if c.paused}
    <div class="row wrap"><b class="grow"><Icon name="pause" /> {"Background work is paused" + pausedUntil(c.paused_until)}</b><button class="primary sm" onclick={() => choose({ pause: 0 })}>Carry on now</button></div>
    <div class="small muted">New files are still found, and backups and email still run.</div>
  {:else}
    <div class="row wrap"><span class="grow">Background work</span><button class="sm" onclick={() => choose({ pause: 60 })}>Pause for an hour</button><button class="sm" onclick={() => choose({ pause: "morning" })}>Until morning</button><button class="sm" onclick={() => choose({ pause: "on" })}>Until I say</button></div>
  {/if}
  <div class="row wrap tctl2"><label>Runs <select id="tcNight" bind:value={() => c.night_all ? "1" : "", () => {}} onchange={e => choose({ night_all: !!e.currentTarget.value }, e.currentTarget)}><option value="">at any hour</option><option value="1">only at night</option></select></label>
    <label>Night is {@render hours(0, "tcA")} to {@render hours(1, "tcB")}</label>
    <label>May use <select id="tcCpu" bind:value={() => !c.cpu_auto && SHARES.includes(c.cpu) ? String(c.cpu) : "auto", () => {}}
      onchange={e => { const v = e.currentTarget.value; void choose({ cpu: v === "auto" ? v : Number(v) }, e.currentTarget); }}><option value="auto">Automatic: {share(c.cpu_fit)}</option>{#each SHARES as v (v)}<option value={String(v)}>{share(v)}</option>{/each}</select></label></div>
  <div class="small muted tcown">{#if c.cpu_auto}{`Set for ${nas}: reads ${c.files === 1 ? "one file at a time" : `${c.files} files at once`}.`}{:else}{`You chose ${share(c.cpu)}. For ${nas}, Nasby would take ${share(c.cpu_fit)}. `}<button onclick={() => choose({ cpu: "auto" })}>Use Automatic</button>{/if}</div>
</div>

{@render card("Working on now", run, "Nothing right now. Nasby looks for new files on its own.")}
{@render card("Waiting", wait)}
{#if d.containers.length}
  <h3>CPU and memory by part</h3><div class="card taskbox">
    <div class="row"><span class="grow"><b>{fmtBytes(used)}</b> <span class="muted">{d.mem_total ? `of ${fmtBytes(d.mem_total)}, by Nasby` : "used by Nasby"}</span></span>{#if d.mem_total}<span class="muted">{pct(used / d.mem_total * 100)}</span>{/if}</div>
    <div class="segbar" role="img" aria-label={memory?.label} bind:this={bar}>{#if memory}{#each memory.pieces as p}<i class={p.look} style={p.style} title={p.title}></i>{/each}{#if memory.free}<i class="free" style="flex:1;min-width:0" title="Free, or used by other things"></i>{/if}{/if}</div>
    <div class="memlist small">{#each d.containers as x, i (x.name)}<div class="row">{#if !memory?.plain}<b class="sw {looks[i]}"></b>{/if}<span class="grow">{x.name}</span><span class="tnum">{x.mem != null ? fmtBytes(x.mem) : "–"}</span><span class="tnum muted">{x.cpu != null ? pct(x.cpu) + " CPU" : "–"}</span></div>{/each}</div>
    <div class="small muted">{(d.mem_total ? "The whole bar is this NAS's memory. The gray end is free or used by other things." : "The whole bar is the memory Nasby uses.") + " CPU is per core: 100% is one core fully busy. Parts that don't report themselves are up to a minute old."}</div></div>
{/if}
{@render card("Done for now", idle)}
{#if off.length}<p class="small muted">Turned off or not set up: {off.map(t => t.name).join(", ") + "."}</p>{/if}
