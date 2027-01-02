<script lang="ts">
  // Browse: a folder's folders and files, or a locked one's page. What it asks of the NAS, and uploading, is in browse.ts; the list is ui/ItemList.svelte
  import { GONE, closeLocked, dropUpload, filesOf, newFolder, openLocked, showing, sortOf, uploadFiles, type Place } from "../browse";
  import { SORT_LABEL, fmtBytes, fmtDate, guard } from "../dom";
  import { folderMenu, popMenu } from "../filemenu";
  import type { PageProps } from "../host.svelte";
  import { actions } from "../items";
  import { pref } from "../prefs";
  import { can, go, mayOpen, parseHash, runsIt } from "../router";
  import { now } from "../shared.svelte";
  import { view } from "../state";
  import type { BrowseFolder } from "../api-types";
  import type { LockedFile } from "../types";
  import Icon from "../ui/Icon.svelte";
  import ItemList from "../ui/ItemList.svelte";
  import ListOrGrid from "../ui/ListOrGrid.svelte";
  import type { Row } from "../ui/Menu.svelte";

  let { params, rest: path, data: d, again }: PageProps<Place> = $props();
  const SORTS = ["name", "newest", "oldest", "largest"];
  const sort = $derived(sortOf(params)), sizes = $derived((now("cfg"), pref("browse.sizes"))), add = $derived(now("cfg") && can("add", path));
  const files = $derived((now("results"), filesOf(d)));
  const parts = $derived(path ? path.split("/") : []);
  const pathOf = (f: { name: string }) => (path ? path + "/" : "") + f.name;
  const drives = $derived(new Set(!path && pref("browse.drives") === "group" ? now("cfg").drives ?? [] : []));
  const groups = $derived([["Drives", d.folders.filter(f => drives.has(f.name))], ["Folders", d.folders.filter(f => !drives.has(f.name))]] as const);

  // Dropped files go into the folder that's on the screen. A locked one takes them too, and the NAS says no to that: they don't go anywhere else
  $effect(() => showing(() => path));
  $effect(() => { if (add) dropUpload(view()); });

  let picker = $state<HTMLInputElement>();
  const picked = (i: HTMLInputElement) => { const fs = [...(i.files ?? [])]; i.value = ""; if (fs.length) void uploadFiles(fs, path); };

  // What can be done with a folder beyond Upload, and the page's options. ui/PageHead.svelte has these dots for a page with a title of its own
  const options: Row = { icon: "gear", label: "Options", act: "pageOpts", data: { "data-route": "browse" } };
  const rows = $derived.by((): Row[] => {
    const share = !!path && now("cfg") && can("share", path), data = { "data-path": path };
    return [
      ...(add ? [{ icon: "plus", label: "New folder", press: () => newFolder(path) }] : []),
      { icon: "check", label: now("selecting") ? "Done" : "Select", press: actions.selecting },
      ...(path ? [{ icon: "search", label: "Search here", press: () => go("search", { folder: path }) }] : []),
      ...(share ? [{ icon: "users", label: "Share with people…", title: "Share this folder with other accounts on this NAS", act: "shareFolderHere", data }] : []),
      ...(path && mayOpen("ask") ? [{ icon: "ask", label: "Ask about this folder", act: "askHere", data }] : []),
      ...(share ? [{ icon: "link", label: "Share a link…", act: "shareFolder", data }] : []),
      ...(share && add ? [{ icon: "download", label: "Get files", title: "Get files from someone: a link for adding files to this folder", act: "ulHere", data }] : []),
      ...(!path && runsIt() ? [{ icon: "download", label: "Import", title: "Import from Immich, Google or iCloud", act: "goImport", data }] : []),
      options,
    ];
  });
  let shut: (() => void) | undefined;
  $effect(() => () => shut?.());

  const fileOf = (f: LockedFile) => `/api/locked/file?path=${encodeURIComponent(f.path)}`;
</script>

{#snippet crumbs()}<a href="#/browse">Browse</a>{#each parts as p, i}<span class="muted">/</span><a href="#/browse/{parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">{p}</a>{/each}{/snippet}

{#snippet dots(has: Row[])}<button type="button" class="pdots" aria-haspopup="menu" title="More" aria-label="More" onclick={e => { shut = popMenu(has, "More", e.currentTarget, e.currentTarget); }}>⋯</button>{/snippet}

{#snippet folder(f: BrowseFolder)}
  <div class="folder {f.locked ? "locked" : ""}" data-act="cd" data-path={pathOf(f)}><Icon name={f.locked ? "lock" : drives.has(f.name) ? "drive" : "folder"} /><div class="grow"><div>{f.name}</div>{#if sizes || f.locked}<div class="meta">{f.locked ? "Locked" : `${f.files.toLocaleString()} files · ${fmtBytes(f.bytes)}`}</div>{/if}</div>
    {#if now("cfg") && folderMenu(pathOf(f), !!f.locked).length}<button class="x fmenu" data-act="folderMenu" data-path={pathOf(f)} data-locked={f.locked ? 1 : ""} aria-haspopup="menu" aria-label="More for {f.name}">⋯</button>{/if}</div>
{/snippet}

{#if d.inside === "asks"}
  <div class="toolbar"><span class="right">{@render dots([options])}</span></div>
  {#key d}
    <div class="lockgate"><Icon name="lock" /><h2>{parts.at(-1)} is locked</h2>
      <p class="muted">Enter your password to open locked folders in this browser for 10 minutes. What's inside isn't indexed, searched or shared.</p>
      <form id="lkf" class="row" style="justify-content:center" onsubmit={e => { e.preventDefault(); const password = e.currentTarget.querySelector("input")?.value ?? ""; void guard(async () => { await openLocked(password); await again(); }); }}>
        <input type="password" id="lkpw" autocomplete="current-password" placeholder="Password" style="max-width:260px" {@attach el => el.focus()}><button class="primary">Open</button></form></div>
  {/key}
{:else if d.inside === "gone"}
  <div class="toolbar"><span class="right">{@render dots([options])}</span></div>
  <div class="crumbs"><Icon name="lock" />{@render crumbs()}</div><div class="empty">{GONE}</div>
{:else if d.inside}
  <div class="crumbs"><Icon name="lock" />{@render crumbs()}</div>
  <div class="toolbar"><span class="muted">{d.inside.folders.length} folders · {d.inside.files.length} files · open for 10 minutes</span><span class="right">{@render dots([options])}<button class="sm" onclick={() => guard(async () => { await closeLocked(); await again(); })}>Lock now</button></span></div>
  {#if d.inside.folders.length}<div class="folders">{#each d.inside.folders as f (f.name)}<div class="folder" data-act="cd" data-path={pathOf(f)}><Icon name="folder" /><div class="grow">{f.name}</div></div>{/each}</div>{/if}
  <div class="list">
    {#each d.inside.files as f (f.path)}
      <div class="it"><div class="grow"><a class="name" href={fileOf(f)} target="_blank" rel="noopener">{f.name}</a><div class="path">{fmtBytes(f.size)} · {fmtDate(f.mtime * 1000)}</div></div>
        <a class="small" href="{fileOf(f)}&download=true">Download</a></div>
    {:else}<div class="empty">Nothing here.</div>{/each}</div>
{:else}
  <div class="crumbs">{@render crumbs()}</div>
  <div class="toolbar"><span class="muted pcount">{#if sizes}<span>{d.folders.length} folders</span><span class="sep">{" · "}</span><span>{d.files.length}{d.more ? "+" : ""} files</span>{/if}</span>
    <select aria-label="Sort" value={SORTS.includes(sort) ? sort : "name"} onchange={e => go("browse", { sort: e.currentTarget.value }, parseHash().rest)}>{#each SORTS as k}<option value={k}>{SORT_LABEL[k]}</option>{/each}</select>
    <span class="right row"><ListOrGrid />{@render dots(rows)}{#if add}<button class="sm primary" title="Upload" aria-label="Upload" onclick={() => picker?.click()}><Icon name="upload" /><span class="hide-sm">Upload</span></button>{/if}</span></div>
  {#each groups as [name, list]}
    {#if list.length}<h3 class="sect">{name}</h3><div class="folders">{#each list as f (f.name)}{@render folder(f)}{/each}</div>{/if}
  {/each}
  {#if d.more}<div class="note small">This folder has more files than the {d.files.length.toLocaleString()} shown here. Search to find the others.</div>{/if}
  {#if d.files.length && d.folders.length}<h3 class="sect">Files</h3>{/if}
  <div id="results">
    {#if files.length}{#key d}<ItemList items={files} route="browse" />{/key}
    {:else if !d.folders.length}{#if d.missing}<div class="empty">{GONE}</div>{:else}<div class="empty es"><span class="es-ic"><Icon name="folder" /></span><h3>{add ? "Nothing here yet" : "Nothing indexed here yet"}</h3>{#if add}<p>Drop files on this page to upload them.</p>{/if}</div>{/if}{/if}</div>
  <input type="file" id="fsFiles" multiple hidden bind:this={picker} onchange={e => picked(e.currentTarget)}>
{/if}
