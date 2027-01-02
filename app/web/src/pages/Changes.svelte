<script lang="ts">
  // What changed on the NAS: files added, changed, gone and moved, by day, by folder and the latest of them, and the hold that follows
  // when a lot changed at once. What it asks of the NAS and how it says it is in changes.ts
  import { KINDS, WORD, asked, carryOn, dayName, folderAddress, mayCarryOn, putOnHold, realFolder, whereAndWhen } from "../changes";
  import { guard } from "../dom";
  import type { PageProps } from "../host.svelte";
  import { go, parseHash, runsIt } from "../router";
  import { now } from "../shared.svelte";
  import { pathText } from "../trash";
  import type { ChangeCounts, Changes } from "../types";
  import Dots from "../ui/Dots.svelte";
  import Empty from "../ui/Empty.svelte";
  import HoldNotice from "../ui/HoldNotice.svelte";
  import Icon from "../ui/Icon.svelte";

  let { params, data: d, again }: PageProps<Changes> = $props();
  const admin = $derived(now("cfg") && runsIt());
  const q = $derived(asked(params));
  // What's chosen is said on the box, not on its options: `selected` on an option is only its default, which Firefox doesn't show
  // once the box has been used. An address with something the box doesn't have shows its first
  const DAYS = [1, 7, 30, 90];

  // `params` is what was last loaded. A choice starts from the address as it is now, or one made while another loads would undo it
  let address = $state.raw(parseHash().params);
  const choose = (patch: Record<string, string>) => go("changes", { ...parseHash().params, ...patch });
  /** A folder is a link to the page kept to it. The press goes by go(), which draws the page again when that's where it is already */
  const into = (e: Event, folder: string) => { e.preventDefault(); choose({ folder }); };
  const fine = () => guard(async () => { if (!mayCarryOn()) return; await carryOn(); await again(); });
  const stop = () => guard(async () => { await putOnHold(); await again(); });
  // Not PageHead: the boxes to choose in stand beside the title
  const rows = [{ icon: "history", label: "Moves and approvals", href: "#/history" }];
</script>

<svelte:window onhashchange={() => { address = parseHash().params; }} />

{#snippet counts(x: ChangeCounts)}
  {#each ["added", "changed", "deleted", "moved"] as const as k}{#if x[k]}<span class="chip {k === 'deleted' ? 'due' : ''}">{x[k].toLocaleString() + " " + WORD[k]}</span>{/if}{/each}
{/snippet}

<div class="toolbar phead"><h2>What changed</h2>
  <select aria-label="Period" value={String(DAYS.includes(q.days) ? q.days : DAYS[0])} onchange={e => choose({ days: e.currentTarget.value })}>{#each DAYS as v}<option value={String(v)}>{v === 1 ? "Today" : `Last ${v} days`}</option>{/each}</select>
  <select aria-label="Kind" value={KINDS.some(([v]) => v === q.kind) ? q.kind : ""} onchange={e => choose({ kind: e.currentTarget.value })}>{#each KINDS as [v, l]}<option value={v}>{l}</option>{/each}</select>
  {#if q.folder}<span class="chip"><Icon name="folder" /> {pathText(q.folder)} <a href={folderAddress(address, "")} onclick={e => into(e, "")}>✕</a></span>{/if}
  <span class="right row"><Dots route="changes" {rows} />{#if !d.hold && admin}<button class="sm" title="Stop the off-site copy and clean-ups until you say" onclick={stop}><Icon name="pause" /> <span class="lword">Put on hold</span></button>{/if}</span></div>
{#if d.hold}<HoldNotice hold={d.hold} {fine} />{/if}
{#if d.alert && !d.hold}<div class="card note bad" style="margin-bottom:12px"><b><Icon name="shield" /> Lots changed at once.</b> {d.alert}</div>{/if}
<p class="muted small">Files added, changed, gone or moved on the NAS, as Nasby saw them on its scans (every few minutes). A burst of changes you didn't make can be ransomware or a sync gone wrong: Nasby alerts you when it sees one.</p>
{#if d.total}
  <div class="grid2 chgrid"><div class="card"><h3 style="margin-top:0">By day</h3>{#each d.days as x (x.day)}<div class="row chrow"><span class="grow">{dayName(x.day)}</span>{@render counts(x)}</div>{/each}</div>
    <div class="card"><h3 style="margin-top:0">By folder</h3>{#each d.folders as x (x.folder)}<a href={folderAddress(address, realFolder(x.folder))} class="row chrow" onclick={e => into(e, realFolder(x.folder))}><span class="grow">{pathText(x.folder)}</span>{@render counts(x)}</a>{/each}</div></div>
  <h3>Latest</h3>
  <div class="list">
    <!-- Nothing here is kept from one answer to the next, and a file can be listed twice in the very same way: by their place -->
    {#each d.events as e}<div class="it"><div class="grow"><div class="name"><span class="chip {e.kind === 'deleted' ? 'due' : ''}">{WORD[e.kind]}</span> {e.path.split("/").pop() || e.path}</div>
      <div class="path">{whereAndWhen(e)}</div></div></div>{/each}
    {#if d.total > d.events.length}<div class="muted small">{`…and ${(d.total - d.events.length).toLocaleString()} more`}</div>{/if}
  </div>
{:else}
  <Empty icon="history" title={"Nothing changed in this period" + (q.folder ? " in this folder" : "")} />
{/if}
