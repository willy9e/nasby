<script lang="ts">
  // Apps: whether each container is running and healthy, its CPU and memory, whether a newer image is out, a restart button and its
  // log. What it asks of the NAS, and how it says it, is in apps.ts
  import { flushSync } from "svelte";
  import { ago, appGroups, appState, askForLog, awaitLog, imageName, memory, refreshApps, restartApp } from "../apps";
  import { fmtDate, fmtDateTime, guard, toast } from "../dom";
  import type { PageProps } from "../host.svelte";
  import type { Apps as AppList } from "../types";
  import Icon from "../ui/Icon.svelte";
  import PageHead from "../ui/PageHead.svelte";
  import Wait from "../ui/Wait.svelte";

  interface Log { name: string; text: string | null }      // null while it's waited for

  let { data: d, again }: PageProps<AppList> = $props();
  const groups = $derived(appGroups(d));
  const read = $derived((d.checked ? `Read ${fmtDateTime(d.checked)}. ` : "") + (d.updates_checked ? `Image updates checked ${fmtDate(d.updates_checked)}. ` : ""));
  /** The apps whose restart is being asked for, and the log that's open: both of this list, so a new one starts without them */
  let asking: ReadonlySet<string> = $derived.by(() => { void d; return new Set<string>(); });
  let log: Log | null = $derived.by((): Log | null => { void d; return null; });
  let logBox: HTMLElement;
  let left = false;
  const timers: ReturnType<typeof setTimeout>[] = [];
  $effect(() => () => { left = true; timers.forEach(clearTimeout); });

  // Not once the page was left: opened again within those seconds, it would be read once more by the timer of the one before
  const later = (ms: number) => { if (!left) timers.push(setTimeout(() => guard(again), ms)); };
  const refresh = () => guard(async () => { await refreshApps(); toast("Refreshing…"); later(4000); });
  const restart = (name: string) => guard(async () => {
    if (!confirm(`Restart ${name}? It stops for a few seconds.`)) return;
    // The NAS takes up to ten seconds to answer while the updater is still on the request before this one
    asking = new Set([...asking, name]);
    try { await restartApp(name); }
    finally { if (!left) asking = new Set([...asking].filter(x => x !== name)); }
    toast(`Restarting ${name}…`); later(6000);
  });
  const showLog = (name: string) => guard(async () => {
    const mine: Log = { name, text: null };
    const wanted = () => !left && log === mine;            // until it's closed, another one is asked for, or the page is left
    log = mine; flushSync();
    logBox.scrollIntoView({ block: "start" });
    try { await askForLog(name); } catch (e) { if (wanted()) log = null; throw e; }
    const text = await awaitLog(name, wanted);
    if (text === null || !wanted()) return;
    log = { name, text }; flushSync();
    const pre = logBox.querySelector("pre");
    if (pre) pre.scrollTop = pre.scrollHeight;
  });
</script>

<PageHead title="Apps" note="{d.apps.length} containers on this NAS" route="apps">
  <button class="sm" onclick={refresh}><Icon name="history" /><span class="lword">Refresh</span></button>
</PageHead>
{#if !d.online}<div class="card warn-note small">Nasby's updater service isn't running, and it's what reads Docker. Run install.sh on the NAS once (or update Nasby) to add it.</div>{/if}
{#if d.problems.length}<div class="card small"><b class="err">Needs a look:</b> {d.problems.join(", ")}</div>{/if}
{#if d.updates.length}<div class="card small"><b>Newer images published:</b> {d.updates.join(", ")}. Update them the way you installed them (UGOS's Docker app, Portainer, or <code>docker compose pull && docker compose up -d</code>). Nasby updates itself in Settings → Updates.</div>{/if}
{#each groups as [group, apps] (group)}
  <!-- The same column widths in every table, so they line up from one app to the next -->
  <div class="card"><b>{group}</b><div class="tablewrap"><table class="apps"><colgroup><col><col style="width:150px"><col style="width:100px"><col style="width:70px"><col style="width:100px"><col style="width:120px"><col style="width:170px"></colgroup><thead><tr><th>App</th><th>State</th><th>Up for</th><th>CPU</th><th>Memory</th><th>Ports</th><th></th></tr></thead><tbody>
    {#each apps as a (a.name)}
      <tr><td><b>{a.service || a.name}</b><div class="small muted ellip" title={a.image}>{imageName(a.image)}</div></td>
        <td><span class={appState(a).look}>{appState(a).text}</span>{a.update ? " " : ""}{#if a.update}<span class="chip due soon" title="A newer image is published for this tag">Update</span>{/if}</td>
        <td class="small">{a.up_seconds != null ? ago(a.up_seconds) : ""}{#if a.restarts}<div class={a.restarts > 5 ? "err" : "muted"}>{a.restarts} restart{a.restarts === 1 ? "" : "s"}</div>{/if}</td>
        <td class="small">{a.cpu != null ? `${a.cpu.toFixed(1)}%` : ""}</td>
        <td class="small">{memory(a.mem)}</td>
        <td class="small">{#each a.ports.map(p => p.split("→")[0]) as port, i}{i ? " " : ""}<a href="{location.protocol}//{location.hostname}:{port}" target="_blank" rel="noopener">{port}</a>{/each}</td>
        <td><div class="row" style="justify-content:flex-end"><button class="sm" onclick={() => showLog(a.name)}>Log</button>{#if a.can_restart}<button class="sm" disabled={asking.has(a.name)} onclick={() => restart(a.name)}>{asking.has(a.name) ? "Asking…" : "Restart"}</button>{/if}</div></td></tr>
    {/each}
  </tbody></table></div></div>
{/each}
{#if !d.apps.length && d.online}<div class="empty">No containers reported yet. Give it a minute.</div>{/if}
<div id="applog" bind:this={logBox}>
  {#if log}
    <div class="card"><div class="row"><b class="grow">{log.name}: recent log</b><button class="sm" onclick={() => { log = null; }}>Close</button></div><pre class="applogpre small">{#if log.text === null}<Wait />{:else}{log.text}{/if}</pre></div>
  {/if}
</div>
<p class="muted small">{read}Refreshed every minute; newer images are looked up once a day. Images built on this NAS (like Nasby's) aren't checked.</p>
