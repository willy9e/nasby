<script lang="ts">
  // For tests/test_changes_page.py only: Home's row as the old page puts it together, to hold ui/HoldNotice.svelte against
  import { holdRowHTML, type Held } from "@core/changes";
  let { hold }: { hold: Held } = $props();
</script>

{@html holdRowHTML(hold)}
