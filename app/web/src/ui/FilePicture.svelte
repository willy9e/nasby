<script lang="ts">
  // The picture at the front of a file's row or card. One that can move plays in it, under the mouse or a finger that stays: photos.ts puts the
  // video in and takes it out again, by data-live-src
  import { movingOf } from "../items";
  import { now } from "../shared.svelte";
  import type { Item } from "../types";
  import Thumb from "./Thumb.svelte";
  let { it }: { it: Item } = $props();
  const moving = $derived((now("cfg"), movingOf(it)));
</script>

<div class="tn{moving ? ` ${moving.look}` : ""}" data-live-src={moving?.src}><Thumb {it} />{#if moving?.look === "islive"}<span class="livebadge">LIVE</span>{/if}</div>
