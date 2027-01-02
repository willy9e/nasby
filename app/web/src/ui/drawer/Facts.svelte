<script lang="ts">
  // What a file says of itself: where it is, its size and dates, its camera. Who may only look reads here too what the others have in boxes. What a
  // camera and the special formats say is photos.ts's (Stage 5)
  import { KIND_LABEL, fmtBytes, fmtDateTime } from "../../dom";
  import { cameraRows, detailRows } from "../../photos";
  import { extOf, knownOf, statusOf } from "../../preview";
  import { partsOf } from "../../shots";
  import type { Item } from "../../types";
  import OldHtml from "../OldHtml.svelte";
  let { it, edit }: { it: Item; edit: boolean } = $props();
  const parts = $derived(partsOf(it));
</script>

<div class="kv">
  {#if !edit}{#each knownOf(it) as [k, v] (k)}<div>{k}</div><div>{v}</div>{/each}{/if}
  <div>Location</div><div>{it.path}</div>
  <div>Type</div><div>{(KIND_LABEL[it.kind ?? ""] || it.kind || "") + " " + extOf(it)}</div>
  <div>Size</div><div>{fmtBytes(it.size)}</div>
  {#if parts.length}<div>Photo's files</div><div>{#each parts as p, i}{i ? ", " : ""}<a href="/api/file/{p.id}" target="_blank" rel="noopener" title={p.title}>{p.label}</a>{/each}</div>{/if}
  <div>Modified</div><div>{it.mtime ? fmtDateTime(it.mtime) : ""}</div>
  <OldHtml html={cameraRows(it.meta) + detailRows(it.meta)} />
  <div>Status</div><div>{(statusOf(it) ?? "") + (it.ocr_source === "vision" ? " · text read by AI vision" : "") + (it.error ? " · " : "")}{#if it.error}<span class="err">{it.error}</span>{/if}</div>
</div>
