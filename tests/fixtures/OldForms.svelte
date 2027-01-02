<script lang="ts">
  // For tests/test_web_parts.py only: the markup that old pages still put together as text, to hold a part of app/web/src/ui against
  import { emptyHTML, icon, pageRow, stateChip } from "@core/dom";
  import { homeCard } from "@core/home";
  import { optsButton } from "@core/prefs";
  import { squidWait } from "@core/squid";

  const forms: Record<string, (...args: never[]) => string> = { emptyHTML, icon, pageRow, stateChip, optsButton, squidWait, homeCard };
  let { form, args = [] }: { form: string; args?: never[] } = $props();
</script>

{@html forms[form](...args)}
