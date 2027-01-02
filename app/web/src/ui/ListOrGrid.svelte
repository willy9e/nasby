<script lang="ts">
  // Browse's and Search's two views, as one control: layoutButtons (items.ts) for what hasn't moved
  import { now } from "../shared.svelte";
  import Icon from "./Icon.svelte";
</script>

<span class="viewseg">{#each ["list", "grid"] as v}<button class={now("layout") === v ? "on" : ""} data-act="layout" data-v={v} aria-label={v === "list" ? "List" : "Grid"} aria-pressed={now("layout") === v}><Icon name={v} /></button>{/each}</span>
