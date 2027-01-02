<script lang="ts">
  // Off-site copies and clean-ups are on hold: why, and the way on. As the card on "What changed", or with `row` as the row of Home's
  // "Needs you" card, which leads it and is never folded away: it is the one row where waiting can cost files
  import { holdWhy, type Held } from "../changes";
  import Icon from "./Icon.svelte";
  let { hold: h, row = false, fine }: { hold: Held; row?: boolean; fine: () => unknown } = $props();
  const why = $derived(holdWhy(h));
</script>

{#snippet buttons()}
  {#if h.by === "move"}<a class="btn sm" href="#/settings/move">Finish the move</a>{:else}<button class="primary sm" onclick={fine}>{(h.by === "main" ? "I took them out" : "These changes were mine") + ": carry on"}</button><a class="btn sm" href="#/changes?days=1">See what changed</a>{/if}
{/snippet}

{#if row}
  <div class="hneed-r hold"><Icon name="shield" /><div class="grow"><b>Off-site copies and clean-ups are on hold.</b> {h.text}<div class="small">{#if why}{why}{/if}</div></div><div class="row wrap">{@render buttons()}</div></div>
{:else}
  <div class="card note bad" style="margin-bottom:12px"><b><Icon name="shield" /> Off-site copies and clean-ups are on hold.</b> {h.text}
    {#if why}<div class="small" style="margin:6px 0">{why}</div><div class="row wrap">{@render buttons()}</div>{:else}<div style="margin-top:8px">{@render buttons()}</div>{/if}</div>
{/if}
