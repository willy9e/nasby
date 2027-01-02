<script module lang="ts">
  /** A line of a menu: a button, or with `href` a link. What it does is its own (`press`), or an action of the old pages by its name (`act`, with what
   *  that reads of the button in `data`): one of the two */
  export interface Row {
    icon: string; label: string; press?: () => unknown; danger?: boolean; disabled?: boolean; href?: string; download?: boolean; title?: string;
    act?: string; data?: Record<`data-${string}`, string | number>;
    /** The first of its group: a line is drawn above it */
    first?: boolean;
    /** Its words, where they're known only a moment after the menu has opened */
    later?: () => Promise<string | null>;
  }
  export const pressed = (r: Pick<Row, "act" | "data" | "press">) => r.act ? { "data-act": r.act, ...r.data } : { onclick: r.press };
</script>

<script lang="ts">
  // The rows of a menu: behind a page's three dots, with its options last where it has some (`route`), and a file's or a folder's. They open in the
  // one pop-up menu (filemenu.ts)
  import { PAGE_SECTION } from "../prefs";
  import Icon from "./Icon.svelte";
  let { rows, route = "" }: { rows: Row[]; route?: string } = $props();

  let words = $state<Record<number, string>>({});
  $effect(() => rows.forEach((r, i) => void r.later?.().then(said => { if (said) words[i] = said; })));
</script>

{#each rows as r, i}
  {#if r.first}<div class="msep" role="separator"></div>{/if}
  {#if r.href}
    <a role="menuitem" href={r.href} download={r.download ? "" : undefined} title={r.title}><Icon name={r.icon} /><span>{r.label}</span></a>
  {:else}
    <button type="button" role="menuitem" class={r.danger ? "danger" : undefined} disabled={r.disabled} title={r.title} {...pressed(r)}><Icon name={r.icon} /><span>{words[i] ?? r.label}</span></button>
  {/if}
{/each}
{#if PAGE_SECTION[route]}
  <button type="button" role="menuitem" data-act="pageOpts" data-route={route}><Icon name="gear" /><span>Options</span></button>
{/if}
