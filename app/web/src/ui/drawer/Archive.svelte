<script lang="ts">
  // What's in a compressed file, in its details: its list, one file out of it, the password it may want, and how unpacking goes. archive.ts does it all,
  // and has this drawn again through `c.drawn`, which counts `n`
  import { TEXT_MAX, atWork, baseName, cancel, closeShown, openFile, pick, saveShown, unlock, unpackPicked, unpacking, type Open } from "../../archive";
  import { dirOf, fmtBytes } from "../../dom";
  import { can } from "../../router";
  import type { Item } from "../../types";
  import Icon from "../Icon.svelte";
  let { it, c, n }: { it: Item; c: Open; n: number } = $props();

  const shown = $derived((void n, c.shown)), ask = $derived((void n, c.ask)), d = $derived((void n, c.inside)), picked = $derived((void n, c.picked)), busy = $derived((void n, c.busy));
  const held = $derived((void n, atWork(c))), now = $derived((void n, unpacking(c))), job = $derived(now.job);
  const add = $derived(can("add", dirOf(it.path)));
  let filter = $derived((void d, c.filter));
  const wanted = $derived(filter.trim().toLowerCase());

  let password = $derived((void ask, "")), sent = $state.raw<typeof ask>(null);
  const use = async (e: SubmitEvent & { currentTarget: HTMLFormElement }) => {
    e.preventDefault();
    if (!password) { e.currentTarget.querySelector("input")?.focus(); return; }
    sent = ask;
    await unlock(c, password);
    sent = null;
  };
  const inFolder = (path: string) => path.slice(0, path.length - baseName(path).length);
</script>

<div id="pvarc">
  <div id="arcview">{#if shown}
    <div class="arcview"><div class="row"><b class="grow small">{shown.name}</b><button class="sm" onclick={() => saveShown(c)}>Save</button><button class="sm" onclick={() => closeShown(c)}>Close</button></div>
      {#if shown.look === "img"}<img src={shown.url} alt={shown.name}>{:else if shown.look === "pdf"}<iframe src={shown.url} title={shown.name}></iframe>{:else}<pre>{shown.text}</pre>{#if shown.blob.size > TEXT_MAX}<div class="small muted">Only the first 1 MB is shown</div>{/if}{/if}</div>{/if}</div>
  <div id="arcpw">{#if ask}{#key ask}
    <form class="note small" id="arcpwform" onsubmit={use}><div><Icon name="lock" />{" "}<b>This file needs a password.</b></div>
      <div class="row wrap" style="margin-top:8px"><input id="arcpwbox" type="password" autocomplete="off" maxlength="1024" placeholder="Its password" aria-label="Its password" aria-describedby="arcpwerr" style="flex:1;min-width:140px" bind:value={password}><button class="primary sm" type="submit" disabled={sent === ask}>Use it</button></div>
      <div class="err" id="arcpwerr" role="alert" style="margin-top:6px">{ask.wrong}</div>
      <div class="muted" style="margin-top:6px">The password is used to open it and isn't saved.</div></form>{/key}{/if}</div>
  <div id="arclist">{#if d}
    <div class="small arcsum"><b>{`${d.count.toLocaleString()} ${d.count === 1 ? "file" : "files"}`}</b>{(d.size != null ? ` · ${fmtBytes(d.size)}` : "") + (d.locked ? " · " : "")}{#if d.locked}<Icon name="lock" />{" needs a password"}{/if}</div>
    {#if d.cut}<div class="small muted">The first {d.files.length.toLocaleString()} are shown</div>{/if}
    {#if d.files.length > 12}<input type="search" id="arcfilter" placeholder="Filter" aria-label="Filter the files inside" value={filter} oninput={e => { filter = c.filter = e.currentTarget.value; }}>{/if}
    {#if d.files.length}
      <div class="arcfiles">{#each d.files as f, i}<div class="arcrow" hidden={!!wanted && !f.path.toLowerCase().includes(wanted)}>{#if add}<label class="arctick"><input type="checkbox" class="ck" checked={picked.has(i)} aria-label="Unpack {f.path}" onchange={e => pick(c, i, e.currentTarget.checked)}></label>{/if}<button class="arcname" aria-label={f.locked ? `${f.path}, needs a password` : undefined} onclick={() => openFile(c, i)}>{#if inFolder(f.path)}<span class="muted">{inFolder(f.path)}</span>{/if}{baseName(f.path)}</button><span class="muted arcsize" title={f.locked ? "Needs a password" : undefined}>{#if f.locked}<Icon name="lock" />{" "}{/if}{f.size != null ? fmtBytes(f.size) : ""}</span></div>{/each}</div>
    {/if}
    {#if add && d.count}<div class="arcfoot"><button id="arcgo" disabled={held} onclick={() => unpackPicked(c)}>{picked.size ? `Unpack ${picked.size.toLocaleString()} ${picked.size === 1 ? "file" : "files"}` : "Unpack all"}</button><div class="small muted">Goes into {dirOf(it.path) || "the top folder"}. The archive stays as it is.</div></div>{/if}
  {:else if busy}<div class="small muted" role="status">Looking inside…</div>{/if}</div>
  <!-- (the line is there before there's anything to say in it, or it wouldn't be read out) -->
  <div id="arcjob"><div class="small" id="arcjobtext" aria-live="polite">{#if !job}{:else if job.state === "waiting"}Waiting to unpack…
    {:else if job.state === "running"}{`Unpacking… ${fmtBytes(job.written)}${job.total ? ` of ${fmtBytes(job.total)}` : ""}`}
    {:else if job.state === "done"}{job.path === null ? "Unpacked" : job.is_folder ? "Unpacked into " : "Unpacked: "}{#if job.path !== null}<b>{baseName(job.path)}</b>{/if}{job.left_out ? `. ${job.left_out === 1 ? "A link in it was" : `${job.left_out.toLocaleString()} links in it were`} left out.` : ""}
    {:else if job.state === "cancelled"}Unpacking was cancelled
    {:else if !job.password}<span class="err">{job.error || "It couldn't be unpacked"}</span>{/if}</div><div class="arcbar" hidden={now.percent === null}><i style:width="{now.percent ?? 0}%"></i></div><div id="arcjobdo">{#if now.cancel}<button class="sm" onclick={() => cancel(c)}>Cancel</button>{:else if now.show}<button class="sm" data-act="cd" data-path={now.show.folder}><Icon name="folder" /> Show it</button>{/if}</div></div>
</div>
