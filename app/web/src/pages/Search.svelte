<script lang="ts">
  // Search: the results with their filters, counts and sorting, and the saved and recent searches. What it asks of the NAS, and the box in the top
  // line with its suggestions, are in search.ts
  import { mount, unmount } from "svelte";
  import { SORT_LABEL, guard } from "../dom";
  import { popMenu } from "../filemenu";
  import type { PageProps } from "../host.svelte";
  import { pref } from "../prefs";
  import { canAll, setParams } from "../router";
  import {
    chooseMode, chooseSort, chooseYear, clearFilters, csvValues, facetWord, filterChips, forgetSearches, holdDrawer, loadResults, removeFilter,
    setFilter, toggleCsv, usualMode, usualSort, yearChosen, type Filters, type Found, type SearchData,
  } from "../search";
  import { now } from "../shared.svelte";
  import Icon from "../ui/Icon.svelte";
  import ItemList from "../ui/ItemList.svelte";
  import ListOrGrid from "../ui/ListOrGrid.svelte";
  import Menu, { type Row } from "../ui/Menu.svelte";
  import OldHtml from "../ui/OldHtml.svelte";
  import Wait from "../ui/Wait.svelte";

  let { data: d }: PageProps<SearchData> = $props();

  interface Got { result?: Found; failed?: string; filters?: Filters; photos?: string; pictures?: string; named?: boolean; recent: string[] }
  /** The NAS's answers to this search, as they come: another search starts without any */
  const got = $derived.by(() => {
    const g = $state<Got>({ recent: d.recent });
    // (as promises whatever they are: a render test has none, and the page is then the one that's waiting)
    void Promise.resolve(d.results).then(r => { Object.assign(g, r); });
    void Promise.resolve(d.filters).then(filters => { if (filters) g.filters = filters; });
    void Promise.resolve(d.photos).then(photos => { if (photos) g.photos = photos; });
    void Promise.resolve(d.pictures).then(pictures => { if (pictures) g.pictures = pictures; });
    void Promise.resolve(d.named).then(() => { g.named = true; });
    return g;
  });
  const p = $derived(d.params);
  /** Drawn again once the people's names have come */
  const chips = $derived((void got.named, filterChips(d.params)));
  const chosen = (key: string, v: string) => csvValues(p[key]).includes(v);
  const total = $derived(got.result ? `${got.result.total.toLocaleString()} ${got.result.total === 1 ? "file" : "files"}` : "");
  const more = () => guard(async () => { const result = await loadResults(true); if (result) got.result = result; });

  // What a search can do beyond the buttons beside it; the page's options come last (ui/Menu.svelte)
  const rows = $derived<Row[]>([
    { icon: "check", label: now("selecting") ? "Done" : "Select", act: "selecting" },
    ...(now("cfg") && canAll("organize") ? [{ icon: "star", label: "Save", act: "saveSearch" }] : []),
    { icon: "album", label: "Smart album", title: "Save as a smart album: an album that keeps itself up to date", act: "saveSmart" },
  ]);
  let shut: (() => void) | undefined;
  const open = (by: HTMLElement) => {
    shut = popMenu(into => { const menu = mount(Menu, { target: into, props: { get rows() { return rows; }, route: "search" } }); return () => void unmount(menu); }, "More", by, by);
  };
  $effect(() => () => shut?.());

  /** The filters, where they lie over the results (a narrow window): closed until asked for */
  let drawn = $state(false);
  let filters = $state<HTMLElement>();
  $effect(() => holdDrawer({ toggle: () => { drawn = !drawn; }, close: () => { drawn = false; } }));
  $effect(() => {
    if (!drawn) return;
    const shade = document.createElement("div"); shade.className = "drawer-bg"; shade.onclick = () => { drawn = false; };
    document.body.appendChild(shade);
    // Left for another page, what's drawn stays until that one has come: the filters don't stay over it
    return () => { shade.remove(); filters?.classList.remove("open"); };
  });
</script>

{#snippet values(key: string, list: Filters["boxes"][number]["parts"][number]["rows"])}
  {#each list as r}
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
    <div class="fv {chosen(key, String(r.v)) ? "on" : ""}" data-k={key} data-v={r.v} onclick={() => toggleCsv(key, String(r.v))}>{facetWord(key, r.v)}<span class="n">{r.n.toLocaleString()}</span></div>
  {/each}
{/snippet}

{#key d}
<div class="split">
  <div class={["facets", drawn && "open"]} id="facets" bind:this={filters}>
    {#if !got.filters}
      <div class="muted small">Loading filters…</div>
    {:else}
      <div class="row mobile-only" style="margin-bottom:10px"><strong class="grow">Filters</strong><button class="ghost" aria-label="Close the filters" onclick={() => { drawn = false; }}><Icon name="x" /></button></div>
      {#each got.filters.boxes as box}
        <div class="facet"><h5>{box.label}</h5>{#each box.parts as part}{#if part.head}<h6>{part.head}</h6>{/if}{@render values(box.key, part.rows)}{/each}</div>
      {/each}
      {#if got.filters.tags.length}
        <div class="facet"><h5>Tags</h5><div class="chips">
          {#each got.filters.tags as r}
            <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
            <span class="chip" style="cursor:pointer;{chosen("tag", r.v) ? "background:var(--fill);color:var(--accent-ink)" : ""}" data-k="tag" data-v={r.v} onclick={() => toggleCsv("tag", r.v)}>{r.v + " "}<span class={chosen("tag", r.v) ? undefined : "muted"}>{r.n}</span></span>
          {/each}
        </div></div>
      {/if}
      {#if got.filters.years.length}
        <div class="facet"><h5>Year</h5>
          {#each got.filters.years as r}
            <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
            <div class="fv {yearChosen(p, r.v) ? "on" : ""}" data-v={r.v} onclick={() => chooseYear(r.v)}>{r.v}<span class="n">{r.n.toLocaleString()}</span></div>
          {/each}
        </div>
      {/if}
      <div class="facet"><h5>Date</h5><div class="two">
        <input type="date" data-k="date_from" value={p.date_from || ""} aria-label="From" onchange={e => setFilter("date_from", e.currentTarget.value)}>
        <input type="date" data-k="date_to" value={p.date_to || ""} aria-label="To" onchange={e => setFilter("date_to", e.currentTarget.value)}></div></div>
      <div class="facet"><h5>Size (MB)</h5><div class="two">
        <input inputmode="decimal" placeholder="min" data-k="size_min" value={p.size_min || ""} aria-label="Size in MB, at least" onchange={e => setFilter("size_min", e.currentTarget.value)}>
        <input inputmode="decimal" placeholder="max" data-k="size_max" value={p.size_max || ""} aria-label="Size in MB, at most" onchange={e => setFilter("size_max", e.currentTarget.value)}></div></div>
      <div class="facet"><h5>Folder</h5><input list="folderlist" placeholder="e.g. Documents/Taxes" data-k="folder" value={p.folder || ""} style="width:100%" aria-label="Folder" onchange={e => setFilter("folder", e.currentTarget.value)}></div>
    {/if}
  </div>
  <div class="grow">
    <div class="toolbar shead"><strong id="total" class="muted">{total}</strong>
      {#if p.q}
        <select aria-label="Search mode" onchange={e => chooseMode(e.currentTarget.value)}>
          {#each [["hybrid", "Smart + keyword"], ["keyword", "Keyword"], ["semantic", "Smart only"]] as [v, l]}<option value={v} selected={(now("cfg"), p.mode || usualMode(p)) === v}>{l}</option>{/each}
        </select>
      {/if}
      <select aria-label="Sort" onchange={e => chooseSort(e.currentTarget.value)}>
        {#each Object.entries(SORT_LABEL).filter(([k]) => p.q || k !== "relevance") as [k, l]}<option value={k} selected={(now("cfg"), p.sort || usualSort(p)) === k}>{l}</option>{/each}
      </select>
      <span class="right row"><ListOrGrid /><button type="button" class="pdots" aria-haspopup="menu" title="More" aria-label="More" onclick={e => open(e.currentTarget)}>⋯</button></span>
    </div>
    <div class="chips active-filters" id="activef" style="margin-bottom:10px">{#each chips as c}<span class="chip">{c.label}<button data-k={c.k} data-v={c.v} aria-label="Remove" onclick={() => removeFilter(c.k, c.v)}><Icon name="x" /></button></span>{/each}{#if chips.length > 1}<button class="sm ghost" onclick={clearFilters}>Clear all</button>{/if}</div>
    <div id="note">
      {#if got.result?.corrected}
        <!-- svelte-ignore a11y_invalid_attribute -->
        <div class="note">Nothing matched <b>{got.result.original}</b>, so these are results for <b>{got.result.corrected}</b>. <a href="#" onclick={e => { e.preventDefault(); setParams({ exact: "1" }); }}>Search for {got.result.original} exactly</a></div>
      {/if}
      {#if got.result?.note}<div class="note">{got.result.note}</div>{/if}
    </div>
    <div id="photostrip">{#if got.photos}<h3>Photos in Immich</h3><div class="pgrid" style="margin-bottom:14px"><OldHtml html={got.photos} /></div><h3>Files</h3>{/if}</div>
    <div id="picstrip">{#if got.pictures}<a class="hhead" href="#/photos?q={encodeURIComponent(p.q ?? "")}"><h3>Photos that look like this</h3><Icon name="arrow" /></a><div class="pgrid" style="margin-bottom:14px"><OldHtml html={got.pictures} /></div>{/if}</div>
    {#if got.recent.length}
      <div class="chips recent" style="margin-bottom:10px"><span class="small muted">Recent:</span>{#each got.recent as q}<a class="chip" href="#/search?q={encodeURIComponent(q)}">{q}</a>{/each}<button class="sm ghost" onclick={() => { forgetSearches(); got.recent = []; }}>Clear</button></div>
    {/if}
    <div id="results" class={(now("cfg"), pref("search.snippets")) ? "" : "nosnip"}>
      {#if got.failed !== undefined}
        <div class="empty">{got.failed}</div>
      {:else if !got.result}
        <Wait />
      {:else if now("results").length}
        <ItemList items={now("results")} route="search" />
      {:else}
        <div class="empty">No matches. Try fewer filters or different words.</div>
      {/if}
    </div>
    <div class="more" id="more">{#if got.result?.more}<button onclick={more}>Load more</button>{/if}</div>
  </div>
</div>
{/key}
