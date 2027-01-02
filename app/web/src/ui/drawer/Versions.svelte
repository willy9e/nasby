<script lang="ts">
  // The earlier versions Nasby kept of a document, in its details: asked for when somebody wants to see them
  import type { FileVersion } from "../../api-types";
  import { fmtBytes, fmtDateTime, guard } from "../../dom";
  import { putBack, versionsOf } from "../../preview";
  import { can } from "../../router";
  import type { Item } from "../../types";
  import Icon from "../Icon.svelte";
  let { it }: { it: Item } = $props();
  const n = $derived(it.versions ?? 0);
  let kept = $state.raw<FileVersion[]>();
  const show = () => guard(async () => { kept = await versionsOf(it.id); });
</script>

{#if n > 1}
  <h3>Earlier versions <span class="muted small">{n - 1}</span></h3>
  <div id="pvver">
    {#if kept}
      <div class="list verlist">{#each kept as v (v.id)}<div class="it"><div class="grow"><div class="name small">{#if v.current}<b>Now</b>{:else}Saved {fmtDateTime(v.saved_at)}{/if}</div>
        <div class="path">{fmtBytes(v.size) + (v.mtime ? ` · dated ${fmtDateTime(v.mtime)}` : "")}</div></div>
        {#if !v.current}<a class="btn sm" href="/api/items/{it.id}/versions/{v.id}/file" target="_blank" rel="noopener"><Icon name="eye" /> Open</a>{#if can("organize", it.path)}<button class="sm" onclick={() => putBack(it.id, v.id)}>Put back</button>{/if}{/if}</div>{/each}</div>
    {:else}<button class="sm" onclick={show}>Show them</button>{/if}
  </div>
{/if}
