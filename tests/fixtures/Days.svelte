<script lang="ts">
  // For tests/test_web_parts.py only: a day as the page writes it, and as a date writes itself
  import { fmtDate } from "@core/dom";
  let { days }: { days: string[] } = $props();
  const itself = (d: string) => new Date(d.length === 10 ? d + "T00:00:00" : d).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
</script>

<ul>{#each days as d}<li>{fmtDate(d)}={itself(d)}</li>{/each}</ul>
