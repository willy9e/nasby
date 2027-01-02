<script lang="ts">
  // Offline: the files kept on this phone or computer, to open without a connection or to take off it again. Keeping them is offline.ts
  import { fmtBytes, fmtDateTime, guard } from "../dom";
  import type { PageProps } from "../host.svelte";
  import { forget, type OfflinePage } from "../offline";
  import Empty from "../ui/Empty.svelte";
  import Icon from "../ui/Icon.svelte";
  import PageHead from "../ui/PageHead.svelte";

  let { data: d, again }: PageProps<OfflinePage> = $props();
  // A file can be on the list twice (kept from two tabs at once), and a key that comes twice stops the page: the second one gets a key of its own
  const listed = $derived.by(() => {
    const times = new Map<number, number>();
    return d.kept.map(f => { const nth = times.get(f.id) ?? 0; times.set(f.id, nth + 1); return { f, key: nth ? `${nth}:${f.id}` : f.id }; });
  });
  const remove = (id: number) => guard(async () => { await forget(id); await again(); });
</script>

<PageHead title="Offline" note={(d.online ? "Connected" : "No connection right now") + (d.used ? ` · ${fmtBytes(d.used)} used on this device` : "")} route="offline" />
{#if !d.ready}<div class="card" style="padding:14px">This browser can only keep files when Nasby is opened over HTTPS (the Remote access add-on sets that up), or added to the home screen from there.</div>{/if}
<p class="muted small">Files kept here open without a connection, on this device only (each phone or computer keeps its own). Choose Keep offline in a file's details, or select several. The emergency binder (if you use it) is kept too, as it was the last time you opened it.</p>
{#if d.kept.length}
  <div class="list">
    {#each listed as { f, key } (key)}
      <div class="it row"><span class="tn"><Icon name={f.kind === "image" ? "photo" : "file"} /></span>
        <a class="grow" href="/api/file/{f.id}" target="_blank" rel="noopener">{f.name}</a><span class="muted small">{(f.size ? fmtBytes(f.size) + " · " : "") + "kept " + fmtDateTime(f.at)}</span>
        <button class="sm ghost" onclick={() => remove(f.id)}>Remove</button></div>
    {/each}
  </div>
{:else}
  <Empty icon="offline" title="Nothing kept offline on this device yet" />
{/if}
