<script module lang="ts">
  /** The tab that was open, kept while going from file to file */
  let last = $state("details");
</script>

<script lang="ts">
  // A file's details, in the panel beside the page (#pv, preview.ts), which is a new one each time they're opened or drawn again. Faces in a photo are
  // people.ts's and the add-ons' buttons their own: markup they put together until they move (Stages 5 and 10)
  import { flushSync, onMount, untrack } from "svelte";
  import { on } from "svelte/events";
  import type { FaceInPhoto } from "../../api-types";
  import { addonDrawer } from "../../addons";
  import { archiveDrawn, atWork, look, unpackPicked } from "../../archive";
  import { remindersHTML } from "../../automations";
  import { dirOf, maybe, one } from "../../dom";
  import { fileMenu, fileRows, menuKeys, type Own } from "../../filemenu";
  import { startPicking } from "../../items";
  import { facesHTML, facesIn } from "../../people";
  import { closePreview, hasForm, hereOf, mediaOf, playIt, playsInIt, textOf, type Told } from "../../preview";
  import { addonRole, can } from "../../router";
  import type { Item } from "../../types";
  import Icon from "../Icon.svelte";
  import Menu from "../Menu.svelte";
  import OldHtml from "../OldHtml.svelte";
  import Archive from "./Archive.svelte";
  import Facts from "./Facts.svelte";
  import Fields from "./Fields.svelte";
  import Media from "./Media.svelte";
  import Notes from "./Notes.svelte";
  import Versions from "./Versions.svelte";
  let { it, typed }: { it: Item; typed: string } = $props();

  const file = $derived(`/api/file/${it.id}`), edit = $derived(can("organize", it.path)), words = $derived(!!mediaOf(it) && !!it.text_preview);
  // Who may only look reads all that's known about it in one place
  const tabs = $derived([["details", "Details"], ...(edit ? [["file", "File info"]] : []), ...(words ? [["text", "Text in it"]] : [])]);
  const tab = $derived(tabs.some(t => t[0] === last) ? last : "details");

  let n = $state(0);
  const arc = untrack(() => archiveDrawn(it, () => { n++; flushSync(); })), held = $derived((void n, !!arc && atWork(arc)));

  // ---- More: the same list as on the file's row, with what only its details have
  let more = $state(false), sensitive = $state(untrack(() => it.sensitive)), kept = $state(0);
  let summary = $state<HTMLElement>(), menu = $state<HTMLElement>();
  const here = untrack(() => hereOf(it));
  const own: Own = {
    details: () => { flushSync(() => { last = "details"; }); maybe("#pvp-details input")?.focus(); },
    ...(here.select ? { select: () => { closePreview(); startPicking(it.id); } } : {}),
  };
  const rows = $derived((void kept, fileRows(fileMenu(it, { ...here, sensitive: here.sensitive === undefined ? undefined : !!sensitive }), { ...it, sensitive }, own)));
  const toggled = (e: Event & { currentTarget: HTMLDetailsElement }) => { if (e.currentTarget.open) { menu?.scrollIntoView({ block: "nearest" }); maybe("[role=menuitem]", menu)?.focus({ preventScroll: true }); } };
  // It closes when something in it is chosen, or on a click elsewhere in the panel
  onMount(() => on(one("#pv"), "click", e => { if (!(e.target as Element).closest(".pvmore>summary")) more = false; }, { capture: true }));

  // ---- what comes a moment later, and again when it's told that it has changed
  let faces = $state.raw<FaceInPhoto[] | null>(null), reminders = $state(""), form = $state(false);
  const loadFaces = async () => { const f = await facesIn(it.id); faces = f.length ? f : null; };
  const loadReminders = async () => { reminders = await remindersHTML(it.id, it.expires); };
  onMount(() => {
    if (edit) void loadReminders();
    if (it.kind === "image") void loadFaces();
    if (it.kind === "pdf" && (edit || can("add", it.path))) void hasForm(it.id).then(has => { form = has; });
  });
  export function changed(what: Told) {
    if (what.reminders) void loadReminders();
    if (what.offline) kept++;
    if (what.sensitive !== undefined) sensitive = what.sensitive;
    const f = what.faces;
    if (f === "again") void loadFaces(); else if (f) faces = (faces ?? []).filter(x => x.id !== f.without);
  }
</script>

<header><div class="t pvwhere" title={it.path}>{dirOf(it.path) || it.name}</div><button class="ghost" aria-label="Close" onclick={closePreview}><Icon name="x" /></button></header>
<div class="body">
  <Media {it} />
  <h2 class="pvtitle">{it.title || it.name}</h2>
  <div class="actions">
    {#if arc}<button class="primary" onclick={() => look(arc)}>Look inside</button>{#if can("add", dirOf(it.path))}<button disabled={held} onclick={() => unpackPicked(arc)}><Icon name="box" /> Unpack</button>{/if}{:else}<a class="btn primary" href={file} target="_blank" rel="noopener">Open</a>{/if}{#if it.kind === "video" && !playsInIt(it)}<button onclick={() => playIt(it)}><Icon name="play" /> Play</button>{/if}{#if can("share", it.path)}<button data-act="shareItem" data-id={it.id} data-name={it.name}><Icon name="link" /> Share a link…</button>{/if}<a class="btn" href="{file}?download=true"><Icon name="download" /> Download</a>{#if it.kind === "pdf" && (edit || can("add", it.path))}<button data-act="pdOpen" data-id={it.id} title="Reorder, remove or turn pages, sign, type, black out"><Icon name="pen" /> Edit pages</button>{#if form}<a class="btn" href="#/form/{it.id}"><Icon name="check" /> Fill in form</a>{/if}{/if}<OldHtml html={addonDrawer(it, addonRole())} />
    <details class="pvmore" bind:open={more} ontoggle={toggled}><summary aria-haspopup="menu" bind:this={summary}>More</summary><div role="menu" aria-label="More" bind:this={menu} {@attach el => menuKeys(el, () => { more = false; summary?.focus(); })}><Menu {rows} /></div></details>
  </div>
  {#if arc}<Archive {it} c={arc} {n} />{/if}
  {#if it.kind === "image"}<div id="pvfaces" data-item={it.id}><OldHtml html={faces ? facesHTML(faces) : ""} /></div>{/if}
  <Notes {it} />
  {#if tabs.length > 1}<div class="pvtabs" role="tablist">{#each tabs as [k, label] (k)}<button role="tab" id="pvtab-{k}" aria-controls="pvp-{k}" aria-selected={k === tab} onclick={() => { last = k; }}>{label}</button>{/each}</div>{/if}
  <div id="pvp-details" role="tabpanel" aria-labelledby="pvtab-details" hidden={tab !== "details"}>
    {#if edit}<Fields {it} {typed} {reminders} />
    {:else}{#if it.summary}<p class="small">{it.summary}</p>{/if}{@render info()}{/if}
  </div>
  {#if edit}<div id="pvp-file" role="tabpanel" aria-labelledby="pvtab-file" hidden={tab !== "file"}>{@render info()}</div>{/if}
  {#if words}<div id="pvp-text" role="tabpanel" aria-labelledby="pvtab-text" hidden={tab !== "text"}><pre>{textOf(it)}</pre></div>{/if}
</div>

{#snippet info()}
  <Facts {it} {edit} />
  <Versions {it} />
  {#if it.copies?.length}<h3>Identical copies ({it.copies.length})</h3>{#each it.copies as c (c.id)}<!-- svelte-ignore a11y_invalid_attribute --><div class="small"><a href="javascript:void 0" data-act="open" data-id={c.id}>{c.path}</a></div>{/each}{/if}
{/snippet}
