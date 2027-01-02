<script module lang="ts">
  /** A button, or with `href` a link */
  export interface Row { icon: string; label: string; press?: () => unknown; danger?: boolean; disabled?: boolean; href?: string; download?: boolean; title?: string }
</script>

<script lang="ts">
  // The rows behind a page's three dots: its own, and its options last where it has some. PageHead opens it in the one pop-up menu (filemenu.ts)
  import { PAGE_SECTION } from "../prefs";
  import Icon from "./Icon.svelte";
  let { rows, route }: { rows: Row[]; route: string } = $props();
</script>

{#each rows as r}
  {#if r.href}
    <a role="menuitem" href={r.href} download={r.download ? "" : undefined} title={r.title}><Icon name={r.icon} /><span>{r.label}</span></a>
  {:else}
    <button type="button" role="menuitem" class={r.danger ? "danger" : undefined} disabled={r.disabled} onclick={r.press}><Icon name={r.icon} /><span>{r.label}</span></button>
  {/if}
{/each}
{#if PAGE_SECTION[route]}
  <button type="button" role="menuitem" data-act="pageOpts" data-route={route}><Icon name="gear" /><span>Options</span></button>
{/if}
