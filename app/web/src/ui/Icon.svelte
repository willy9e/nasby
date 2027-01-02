<script lang="ts">
  // The markup is from dom.ts's own list, or an add-on's: never what somebody typed
  import { icon } from "../dom";
  let { name }: { name: string } = $props();
</script>

{@html icon(name)}
