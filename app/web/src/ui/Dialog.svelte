<script lang="ts">
  // A box over the page: its heading, which is also its name when it's read out, and what's in it. dialog.ts opens one. The focus goes into it, and back
  // to what had it. It's marked data-dialog for that: boxes.ts gives the focus back for the boxes that are still put together as text. Escape, and
  // another page that opens, press beside it (events.ts, main.ts), and Tab goes round in it (boxes.ts), as in every box
  import { onMount, type Snippet } from "svelte";
  import { giveBack, whence } from "../boxes";
  let { title, width, look = "", close, children }: { title: string; width?: number; look?: string; close: () => void; children: Snippet } = $props();

  let box: HTMLElement;
  const was = whence(document.activeElement);
  onMount(() => {
    if (!box.contains(document.activeElement)) box.focus({ preventScroll: true });       // unless what's in it has taken it
    return () => giveBack(was);
  });
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions (Escape does the same) -->
<div class="modal-bg" data-dialog onclick={e => { if (e.target === e.currentTarget) close(); }}>
  <div class="modal{look ? ` ${look}` : ""}" role="dialog" aria-modal="true" aria-label={title} tabindex="-1" style:max-width={width ? `${width}px` : undefined} bind:this={box}>
    <h3 style="margin-top:0">{title}</h3>
    {@render children()}
  </div>
</div>
