<script lang="ts">
  // A chart's card. With rows for a table, a Table button shows the same numbers as a table. `tools` stands before that button
  import type { Snippet } from "svelte";
  let { title, sub = "", rows = null, cols = [], tools, children }:
    { title: string; sub?: string | Snippet; rows?: (string | number)[][] | null; cols?: string[]; tools?: Snippet; children: Snippet } = $props();
  const id = $props.id();
  // Shut until it's asked for, and again once there's been nothing to show in it
  const listed = $derived(rows !== null);
  let open = $derived.by(() => { void listed; return false; });
</script>

{#snippet button()}
  {#if rows}<button class={["sm ghost", { on: open }]} onclick={() => { open = !open; }}>Table</button>{/if}
{/snippet}

<div class="card viz"><div class="viz-head"><div><b>{title}</b>{#if sub}<div class="small muted">{#if typeof sub === "string"}{sub}{:else}{@render sub()}{/if}</div>{/if}</div>
    {#if tools}<div class="viz-tools">{@render tools()}{@render button()}</div>{:else}{@render button()}{/if}</div>{@render children()}
  {#if rows}<div class={["viz-table", { hidden: !open }]} {id}><table><tbody><tr>{#each cols as c}<th>{c}</th>{/each}</tr>{#each rows as r}<tr>{#each r as v, i}<td class={i ? "num" : ""}>{v}</td>{/each}</tr>{/each}</tbody></table></div>{/if}</div>
