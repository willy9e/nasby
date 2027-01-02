<script lang="ts">
  // New names for many files at once: a pattern, what each becomes, and the button that does it (rename.ts)
  import { onMount, tick } from "svelte";
  import { errText, guard } from "../dom";
  import { RENAME_PRESETS, giveNames, lastPattern, newNames, type RenamePreview } from "../rename";
  import Dialog from "./Dialog.svelte";
  let { ids, close }: { ids: number[]; close: () => void } = $props();

  let pattern = $state(lastPattern()), names = $state.raw<RenamePreview | null>(null), err = $state("");
  // The button waits until the names for what stands there have come: pressed at once it gave names other than the ones that stood there.
  // And while the files are getting their names nothing in this box changes them, or sends them again
  let ready = $state(false), going = $state(false);
  const skipped = $derived(names?.rows.filter(x => x.error).length ?? 0);
  const title = $derived(`Rename ${ids.length.toLocaleString()} file${ids.length === 1 ? "" : "s"}`);
  const last = (path: string | null) => (path ?? "").split("/").pop();

  let box: HTMLInputElement;
  onMount(() => { box.focus(); box.select(); });

  // The names come a moment after the typing. By then more may be typed, or this box may be closed: what came for that isn't shown
  $effect(() => {
    const p = pattern; let late = false; ready = false;
    const t = setTimeout(async () => {
      try { const r = await newNames(ids, p); if (late) return; names = r; err = ""; ready = r.changes > 0; }
      catch (e) { if (!late) err = errText(e); }
    }, 200);
    return () => { late = true; clearTimeout(t); };
  });

  const add = async (token: string) => {
    if (going) return;
    const at = box.selectionStart ?? pattern.length, to = box.selectionEnd ?? at;
    pattern = `${pattern.slice(0, at)}{${token}}${pattern.slice(to)}`;
    await tick(); box.focus();
  };
  const rename = () => guard(async () => { going = true; try { await giveNames(ids, pattern, close); } finally { going = false; } });
</script>

<Dialog {title} width={820} look="rnm" {close}>
  <div class="field"><label for="rnpat">New name</label><input id="rnpat" bind:this={box} bind:value={pattern} disabled={going} autocomplete="off" spellcheck="false">
    <div class="small muted" style="margin-top:4px">Files stay in their folders and keep their extension. Click to add:</div>
    <div class="chips" id="rntok" style="margin-top:6px">{#each Object.entries(names?.tokens ?? {}) as [k, what] (k)}<button class="chip" title={what} onclick={() => add(k)}>{`{${k}}`}</button>{/each}</div>
    <!-- svelte-ignore a11y_invalid_attribute -->
    <div class="small muted" style="margin-top:8px">{"Or start from: "}{#each RENAME_PRESETS as p, i}{i ? " · " : ""}<a href="javascript:void 0" class="rnpre" onclick={() => { if (!going) pattern = p; }}>{p}</a>{/each}</div></div>
  <div id="rnprev" class="rnprev">
    {#if err}
      <div class="err small">{err}</div>
    {:else if names}
      <div class="small" style="margin-bottom:6px"><b>{names.changes.toLocaleString()}</b>{` of ${names.rows.length.toLocaleString()} will change${skipped ? `, ${skipped} skipped` : ""}. You can undo the whole rename in History.`}</div>
      <div class="tablewrap"><table class="small"><tbody><tr><th>Now</th><th>Becomes</th></tr>
        {#each names.rows.slice(0, 200) as x (x.id)}
          <tr><td>{last(x.from)}</td><td>{#if x.error}<span class="muted">skipped: {x.error}</span>{:else if x.same}<span class="muted">no change</span>{:else}<b>{last(x.to)}</b>{/if}</td></tr>
        {/each}</tbody></table></div>
      {#if names.rows.length > 200}<div class="muted small">…and {names.rows.length - 200} more</div>{/if}
    {:else}
      <div class="muted small">Working out the new names…</div>
    {/if}</div>
  <div class="row" style="justify-content:flex-end;margin-top:12px"><button onclick={close}>Cancel</button><button class="primary" id="rngo" disabled={!ready || going} onclick={rename}>{names?.changes ? `Rename ${names.changes.toLocaleString()}` : "Rename"}</button></div>
</Dialog>
