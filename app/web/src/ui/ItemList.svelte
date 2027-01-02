<script lang="ts">
  // Browse's and Search's files, as rows, tiles or roomy cards: itemsHTML (items.ts) for what hasn't moved. It follows what's ticked, which file is
  // open and the options by itself
  import { lookOf } from "../items";
  import { now } from "../shared.svelte";
  import type { Item } from "../types";
  import GrowingList from "./GrowingList.svelte";
  import ItemCard from "./ItemCard.svelte";
  import ItemRow from "./ItemRow.svelte";
  let { items, route }: { items: Item[]; route: "browse" | "search" } = $props();
  const look = $derived((now("cfg"), lookOf(route, now("layout"))));
</script>

{#if look === "rows"}
  <div class="list rows{now("selecting") ? " picking" : ""}">
    <div class="rowhd"><span></span><span>Name</span><span class="c-due">Needs you by</span><span class="c-size">Size</span><span class="c-date">Changed</span><span></span></div>
    <GrowingList {items}>{#snippet row(it)}<ItemRow {it} searched={route === "search"} />{/snippet}</GrowingList>
  </div>
{:else}
  <div class={look === "grid" ? "grid" : "list"}>
    <GrowingList {items}>{#snippet row(it)}<ItemCard {it} grid={look === "grid"} />{/snippet}</GrowingList>
  </div>
{/if}
