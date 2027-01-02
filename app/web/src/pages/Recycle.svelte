<script lang="ts">
  // The Recycle bin: the NAS's own recycle folders as last measured, and what's inside them. Look and open only. What it asks of the
  // NAS is in recycle.ts
  import { ago } from "../analytics";
  import { dirOf, fmtBytes, fmtDate, guard, pageDots, pageLink } from "../dom";
  import type { PageProps } from "../host.svelte";
  import { count, fileAddress, inside, keyed, measure, type Bin } from "../recycle";
  import type { BinFile, BinFolder } from "../types";
  import Empty from "../ui/Empty.svelte";
  import Icon from "../ui/Icon.svelte";
  import OldHtml from "../ui/OldHtml.svelte";

  let { data: d, again }: PageProps<Bin> = $props();

  /** While the NAS is being measured, what's shown is asked for again every 15 s, and not while nobody looks. A NAS that's away for a
   *  moment isn't said: the page stays as it is, and it's asked again later */
  $effect(() => {
    if (d.at !== "all" || !d.page.running) return undefined;
    let timer: ReturnType<typeof setTimeout>, over = false;
    const look = () => {
      if (document.hidden) { timer = setTimeout(look, 4000); return; }
      // Asked for again whatever came of it, as on Tasks: a new answer ends this timer's run before it gets here (`over`)
      const later = () => { if (!over) timer = setTimeout(look, 15000); };
      again().then(later, later);
    };
    timer = setTimeout(look, 15000);
    return () => { over = true; clearTimeout(timer); };
  });

  /** What follows the folder's name in the line about the measurement */
  const about = (cutShort: boolean) => `. Other volumes and drives aren't included. Dates are when a file was last changed, not when it was deleted.${cutShort ? " The measurement stopped early because there is so much to go through, so some files may be missing." : ""}`;

  const measureAgain = () => guard(async () => { await measure(); await again(); });
  /** The three dots as dom.ts writes them: their one row is a link, which PageHead has no row for */
  const dots = pageDots(pageLink("#/analytics", "chart", "Analytics"));
</script>

{#snippet file(f: BinFile, sub: string)}
  <span title={f.path}><span class="ellip">{f.path.split("/").pop()}</span>{#if sub}<span class="ellip muted small">{sub}</span>{/if}</span>
  <span class="binf-n"><b>{fmtBytes(f.bytes)}</b><span class="muted small">{f.changed > 0 ? fmtDate(f.changed * 1000) : "no date"}</span></span>
{/snippet}

<!-- A link that opens the file in a new tab (kinds a browser can't show download), or plain text when it can't be opened -->
{#snippet row(folder: string, opens: boolean, f: BinFile, sub: string)}
  {#if opens && !f.path.includes("\ufffd")}
    <a class="lf-r binf" target="_blank" rel="noopener" href={fileAddress(folder, f.path)}>{@render file(f, sub)}</a>
  {:else}
    <div class="lf-r binf">{@render file(f, sub)}</div>
  {/if}
{/snippet}

{#snippet list(title: string, b: BinFolder, files: BinFile[])}
  <div><h3>{title}</h3>
    {#if files.length}
      <div class="lf">{#each files as f}{@render row(b.path, b.opens, f, dirOf(f.path) || "Top of the recycle folder")}{/each}</div>
    {:else}
      <div class="small muted">Nothing to list.</div>
    {/if}</div>
{/snippet}

{#if d.at === "inside"}
  <!-- Another folder is drawn anew: a row that had the focus isn't the next folder's row -->
  {#key d}
    {const parts = $derived(d.at === "inside" && d.path ? d.path.split("/") : [])}
    <div class="toolbar"><h2 style="margin:0">{parts.length ? parts[parts.length - 1] : "Recycle bin"}</h2></div>
    <p class="small binp"><a href="#/recycle">Recycle bin</a>{#each [d.top, ...parts] as p, i}{" "}<span class="muted">›</span>{" "}{#if i === parts.length}<b>{p}</b>{:else}<a href={inside(d.top, parts.slice(0, i).join("/"))}>{p}</a>{/if}{/each}</p>
    <div class="card"><div class="lf">
      {#each d.listing.folders as f}
        {#if f.opens}
          <a class="lf-r binf" href={inside(d.top, f.path)}><span class="ellip"><Icon name="folder" /> {f.name}</span></a>
        {:else}
          <div class="lf-r binf"><span class="ellip"><Icon name="folder" /> {f.name}</span></div>
        {/if}
      {/each}
      {#each d.listing.files as f}{@render row(d.top, f.opens, f, "")}{/each}
      {#if !(d.listing.folders.length + d.listing.files.length)}<div class="empty">Nothing to show in this folder.</div>{/if}</div></div>
    {#if d.listing.more}<p class="small muted">{d.listing.more.toLocaleString()} more aren't shown.</p>{/if}
    <p class="small muted">Files are listed largest first and open in a new tab; kinds your browser can't show are downloaded. Nothing here changes them.</p>
  {/key}
{:else}
  {const b = $derived(d.at === "all" ? d.page.bin : null)}
  <div class="toolbar"><h2 style="margin:0">Recycle bin</h2>{#if b !== null}<span class="muted">{`${fmtBytes(b.bytes)} in ${count(b.files)}`}</span>{/if}
    <span class="right row"><OldHtml html={dots} /><button class="sm" disabled={d.page.running} onclick={measureAgain}><Icon name="repeat" /> <span class="lword">{d.page.running ? "Measuring…" : "Measure again"}</span></button></span></div>
  <p class="muted small">Files deleted outside Nasby, over the network or in your NAS's own file app, can wait in a recycle folder and still take space.
    Nothing can be changed here: to put files back or empty a recycle folder, use your NAS's file app. Things deleted in Nasby are in <a href="#/trash">its own Trash</a>.</p>
  {#if b !== null}
    <!-- Each run of words is one piece of text, as it was: split, its letters move by a fraction of a point -->
    <p class="muted small">{#if b.root}Measured {ago(b.at)}, in <b>{b.root}</b>{about(b.truncated)}{:else}{`Measured ${ago(b.at)}, in your Nasby folder${about(b.truncated)}`}{/if}</p>
    {#if b.locked}<p class="muted small">Recycle folders inside your locked folders hold <b>{fmtBytes(b.locked)}</b>, which isn't counted here. Open a locked folder in <a href="#/browse">Browse</a> with your password, and this page says where they are.</p>{/if}
    <!-- What's open stays open when new numbers come; drawn for the first time, the largest one is -->
    {#each keyed(b.folders) as { f, key }, i (key)}
      <details class="card bin" data-bin={f.path} open={d.open ? d.open.has(f.path) : i === 0}><summary class="row"><b class="grow binp">{f.path}</b>
          <span class="muted small">{count(f.files)} · <b>{fmtBytes(f.bytes)}</b></span></summary>
        {#if f.opens}
          <p style="margin:10px 0 0"><a class="btn sm" href={inside(f.path)}>Look through all of it</a></p>
        {:else}
          <p class="small muted" style="margin:10px 0 0">Nasby can't open these files: it can only open what's in your main folder and the drives added in <a href="#/settings/drives">Settings → Drives & folders</a>.</p>
        {/if}
        <div class="bincols">{@render list("Largest files", f, f.largest)}{@render list("Oldest files", f, f.oldest)}</div></details>
    {:else}
      {#if !b.locked}<Empty icon="trash" title="No files in any recycle folder here" />{/if}
    {/each}
    {#if b.count > b.folders.length}<p class="small muted">Showing the {b.folders.length} largest of {b.count.toLocaleString()} recycle folders.</p>{/if}
  {:else if d.page.running}
    <div class="empty">Measuring your NAS. This can take a while on a big one; the page updates by itself.</div>
  {:else}
    <div class="empty es"><span class="es-ic"><Icon name="trash" /></span><h3>Nothing measured yet</h3><p>Press Measure again to look through the recycle folders.</p></div>
  {/if}
{/if}
