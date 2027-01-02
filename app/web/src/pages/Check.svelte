<script lang="ts">
  // System check: each part of Nasby tried for real, what it says and how to fix it. The run and what's asked of the NAS are in check.ts
  import { SAY, askToCompact, awaitCompacted, busy, checkAll, checkOne, copyReport, follow, runOn, summary } from "../check";
  import { guard } from "../dom";
  import type { PageProps } from "../host.svelte";
  import type { SelfCheck } from "../types";
  import Chip from "../ui/Chip.svelte";
  import Icon from "../ui/Icon.svelte";
  import PageHead from "../ui/PageHead.svelte";

  let { data: d }: PageProps<SelfCheck> = $props();

  /** Counts what the run has said since this page was drawn. What's below is read anew each time */
  let said = $state(0);
  /** Compact was pressed and its button waits, until the database's row is drawn anew, or all of them */
  let compacting = $state(false);
  $effect.pre(() => runOn(d));
  $effect(() => follow(key => { said++; if (!key || key === "database") compacting = false; }));

  const checks = $derived.by(() => { void said; return d.checks; });
  const running = $derived.by(() => { void said; return busy(); });
  const head = $derived(summary(checks, running));

  const compact = () => guard(async () => {
    if (!confirm("Compact the database?\n\nIt gives the empty room in it back to the drive. Search and the lists pause for a few minutes while it runs. Nothing is lost.")) return;
    compacting = true;
    try { await askToCompact(); } catch (e) { compacting = false; throw e; }
    await awaitCompacted();
  });

  const rows = $derived([
    { icon: "download", label: "Download diagnostics", href: "/api/diagnostics", download: true,
      title: "One text file to send along with a problem: versions, containers, what's indexed and what failed, the last scans, the drives, and the last warnings. No file contents, passwords or keys; it does name files that couldn't be read." },
    { icon: "copy", label: "Copy report", press: () => copyReport(d) },
  ]);
</script>

<PageHead title="System check" route="check" {rows} rightStyle="flex-wrap:wrap;justify-content:flex-end">
  <!-- A page drawn while a run is under way says Stop from the run's next step on -->
  <button class="primary" id="ckall" onclick={() => guard(checkAll)}><Icon name="shield" /> <span class="lword">{said && running ? "Stop" : "Check everything"}</span></button>
</PageHead>
<div class="card" id="ckhead" role="status"><b>{head.title}</b> <span class="muted small">{head.more}</span></div>
<div class="list" id="cklist">
  {#each checks as c (c.key)}
    {const waits = $derived(running === c.key)}
    <div class="it ckrow {waits ? 'busy' : c.state ?? ''}" data-key={c.key}><span class="ckmark" aria-hidden="true">{#if waits}<Icon name="spin" />{:else}{SAY[c.state ?? ""]?.[1] ?? ""}{/if}</span>
      <div class="grow"><div class="name">{c.name + " "}{#if waits}<Chip look="off" text="Checking…" />{:else}<Chip look={c.state === "ok" ? "good" : c.state === "warn" || c.state === "fail" ? "warn" : "off"} text={SAY[c.state ?? ""]?.[0] ?? "Not checked yet"} />{/if}</div>
        {#if !waits && c.said}<div class="small">{c.said}</div>{/if}
        {#if !waits && c.fix}<div class="small ckfix"><b>{c.state === "off" ? "To use it:" : "What to do:"}</b> {c.fix}</div>{/if}</div>
      <div class="row">{#if !waits && c.link && (c.state !== "ok" || c.link.startsWith("act:"))}{#if c.link.startsWith("act:")}{const act = $derived(c.link.slice(4))}<!-- A fix that's a button, not a page to open. The server names it: one that isn't this page's is old code's (events.ts) -->{#if act === "dbCompact"}<button class="sm" disabled={compacting} onclick={compact}>{compacting ? "Compacting…" : "Compact"}</button>{:else}<button class="sm" data-act={`${act}`}>Do it</button>{/if}{:else}<a class="btn sm" href={c.link}>{c.state === "off" ? "Set it up" : "Open"}</a>{/if}{/if}<button class="sm ghost" disabled={!!running} onclick={() => guard(() => checkOne(c.key))}>{c.state ? "Again" : "Check"}</button></div></div>
  {/each}
</div>
