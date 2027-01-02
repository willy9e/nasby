<script lang="ts">
  // Markup that a module which hasn't moved yet puts together as text (a photo's tile). It does its own escaping. Each use has its line in
  // tests/web_ledger.json, with the stage that ends it
  let { html }: { html: string } = $props();
</script>

{@html html}
