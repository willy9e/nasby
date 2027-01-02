<script lang="ts">
  // The Trash: what was deleted, to be put back or to go for good. What it asks of the NAS is in trash.ts
  import { fmtBytes, fmtDate, guard } from "../dom";
  import type { PageProps } from "../host.svelte";
  import { pref } from "../prefs";
  import { runsIt } from "../router";
  import { now } from "../shared.svelte";
  import { forGood, putBack, putOneBack } from "../trash";
  import type { TrashList } from "../types";
  import Empty from "../ui/Empty.svelte";
  import Icon from "../ui/Icon.svelte";
  import PageHead from "../ui/PageHead.svelte";

  let { data: d, again }: PageProps<TrashList> = $props();
  const admin = $derived(now("cfg") && runsIt());
  /** What's ticked, by its path: of this list, so a new one starts with nothing ticked */
  let picked: ReadonlySet<string> = $derived.by(() => { void d; return new Set<string>(); });
  const tick = (path: string, on: boolean) => { const all = new Set(picked); on ? all.add(path) : all.delete(path); picked = all; };
  const n = $derived(picked.size);
  // A path can be listed twice, and a key that comes twice stops the page: the second one gets a key of its own
  const listed = $derived.by(() => {
    const times = new Map<string, number>();
    return d.items.map(e => { const nth = times.get(e.path) ?? 0; times.set(e.path, nth + 1); return { e, key: nth ? `${nth}\n${e.path}` : e.path }; });
  });

  const items = (x: number) => `${x.toLocaleString()} item${x === 1 ? "" : "s"}`;
  const back = (put: () => Promise<void>) => guard(async () => { await put(); await again(); });
  const gone = (what: Parameters<typeof forGood>[0]) => guard(async () => { try { await forGood(what); } finally { await again(); } });      // also when it's a no: of a folder, what could go has gone
  const rows = $derived(d.items.length && admin ? [
    { icon: "trash", label: n ? `Delete ${n} for good` : "Delete for good", danger: true, disabled: !n,
      press: () => { if (confirm(`Delete ${n} item${n === 1 ? "" : "s"} for good? This can't be undone.`)) void gone({ paths: [...picked] }); } },
    { icon: "trash", label: "Empty Trash", danger: true,
      press: () => { if (!pref("trash.confirm") || confirm(`Empty the Trash? Everything in it (${items(d.total)}) is deleted for good. This can't be undone.`)) void gone({ all: true }); } },
  ] : []);
</script>

<PageHead title="Trash" note="{items(d.total)} · {fmtBytes(d.bytes)}" route="trash" {rows}>
  {#if d.items.length}<button class="sm" disabled={!n} onclick={() => back(() => putBack([...picked]))}><Icon name="unarchive" /> <span class="lword">{n ? `Put back ${n}` : "Put back"}</span></button>{/if}
</PageHead>
<p class="muted small">Things you deleted, duplicates set aside, and originals Nasby replaced. {d.days ? `Each is deleted for good ${d.days} days after it came in${admin ? " (change it in Settings → Drives & folders)" : ""}.` : `Nothing is deleted automatically${admin ? " (Settings → Drives & folders)" : ""}.`}</p>
{#if d.more}<p class="muted small">Showing the newest {d.items.length.toLocaleString()}; {d.more.toLocaleString()} more {d.more === 1 ? "is" : "are"} in the Trash too.</p>{/if}
{#if d.items.length}
  <div class="list">
    {#each listed as { e, key } (key)}
      <label class="it trit"><input type="checkbox" checked={picked.has(e.path)} onchange={x => tick(e.path, x.currentTarget.checked)}><div class="tn"><span class="tnicon"><Icon name={e.folder ? "folder" : "file"} /></span></div>
        <div class="grow"><div class="name">{e.from.split("/").pop() + (e.folder ? " " : "")}{#if e.folder}<span class="muted small">· folder, {e.files} file{e.files === 1 ? "" : "s"}</span>{/if}</div>
          <div class="path">was in {e.from.split("/").slice(0, -1).join("/") || "the top folder"} · {fmtBytes(e.bytes)} · {fmtDate(e.at)}{e.empties ? ` · deleted ${fmtDate(e.empties)}` : ""}</div></div>
        <button class="sm" onclick={x => { x.preventDefault(); void back(() => putOneBack(e.path)); }}>Put back</button></label>
    {/each}
  </div>
{:else}
  <Empty icon="trash" title="The Trash is empty" />
{/if}
