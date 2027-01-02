<script lang="ts">
  // A string of markup that code which hasn't moved puts together, as it is. Its texts are escaped where it's made
  let { html }: { html: string } = $props();
</script>

{@html html}
