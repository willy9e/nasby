<script lang="ts">
  // A string of markup from code that hasn't moved yet, shown as that code made it. Never with what somebody typed in it unescaped
  let { html }: { html: string } = $props();
</script>

{@html html}
