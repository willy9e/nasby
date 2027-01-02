<script lang="ts">
  // The one empty state of a whole page: emptyHTML (dom.ts) for the pages that have moved
  import Icon from "./Icon.svelte";
  let { icon, title }: { icon: string; title: string } = $props();
</script>

<div class="empty es"><span class="es-ic"><Icon name={icon} /></span><h3>{title}</h3></div>
