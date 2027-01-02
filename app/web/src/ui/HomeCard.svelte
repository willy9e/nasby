<script lang="ts">
  // A card on Home, its title leading to its page: homeCard (home.ts) for the add-ons' cards, which are still strings
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";
  let { title, href, cls = "", children }: { title: string; href: string; cls?: string; children: Snippet } = $props();
</script>

<section class="hcard {cls}"><a class="hhead" {href}><h3>{title}</h3><Icon name="arrow" /></a>{@render children()}</section>
