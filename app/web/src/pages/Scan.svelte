<script module lang="ts">
  import { noScan, type ScanState } from "../scan";

  // The scan in progress: it stays while other pages are open, until it's saved. It's a plain object, drawn when somebody says so:
  // what's read from the NAS is in it before it's shown. The count is here, not in the page, so that photos still being read when the
  // page is left are shown by the one that's open then
  let kept: ScanState | null = null;
  const held = () => kept ??= noScan();
  let drawings = $state(0), moves = $state(0);
  const draw = () => { drawings++; };
</script>

<script lang="ts">
  // Scan: photograph paper, set each page's corners, and save them as one PDF. What it asks of the NAS is in scan.ts
  import { mount, unmount } from "svelte";
  import { fmtDate, guard } from "../dom";
  import { popMenu } from "../filemenu";
  import type { PageProps } from "../host.svelte";
  import { pref, scanName } from "../prefs";
  import { cornersOf, lookOf, nudge, pointOn, readPhotos, removePage, savePdf, turnPage } from "../scan";
  import { now } from "../shared.svelte";
  import Icon from "../ui/Icon.svelte";
  import Menu from "../ui/Menu.svelte";

  let {}: PageProps<null> = $props();
  const cfg = $derived(now("cfg"));
  /** The scan as it was when last drawn: a copy, so that what has changed in it is seen */
  const sc = $derived.by(() => { void drawings; const s = held(); return { ...s, pages: s.pages.map(p => ({ ...p })) }; });
  const p = $derived(sc.pages[sc.cur]);
  const pts = $derived.by(() => { void moves; return p ? cornersOf(p) : []; });
  /** While Save PDF is under way. Drawn again, the button can be pressed again */
  let saving = $derived.by(() => { void drawings; return false; });

  const LOOKS = [["bw", "Clean black and white (best for text)"], ["gray", "Grayscale"], ["color", "Color, as photographed"]];

  let cam: HTMLInputElement, pick: HTMLInputElement;

  async function save(s: ScanState) {
    await savePdf(s);
    kept = null; draw();              // also on a Scan page opened since; another page isn't touched
  }
  async function upload(files: File[]) {
    const s = held();
    try { if (!await readPhotos(s, files)) return; } finally { draw(); }
    if (!pref("scan.multipage") && s.pages.length) await save(s);     // Scan's options: save each photo right away
  }
  const picked = (box: HTMLInputElement) => {
    if (!box.files?.length) return;
    const files = [...box.files]; box.value = "";
    void guard(() => upload(files));
  };
  const press = () => guard(async () => { saving = true; try { await save(held()); } finally { saving = false; } });
  const go = (i: number) => { held().cur = i; draw(); };
  const turn = () => { turnPage(held()); draw(); };
  const remove = () => { removePage(held()); draw(); };

  // A corner is dragged, or moved with the arrow keys. Only the outline and the corners move along
  let drag: number | null = null;
  const corner = (e: Event) => (e.target as Element).closest<SVGCircleElement>("circle");
  const moved = () => { moves++; };
  function down(e: PointerEvent & { currentTarget: SVGSVGElement }) {
    const c = corner(e); if (!c) return;
    drag = Number(c.dataset.i); e.currentTarget.setPointerCapture(e.pointerId); e.preventDefault();
  }
  function move(e: PointerEvent & { currentTarget: SVGSVGElement }) {
    const s = held(), page = s.pages[s.cur]; if (drag === null || !page) return;
    page.corners[drag] = pointOn(e.currentTarget, page, e); moved();
  }
  function key(e: KeyboardEvent) {
    const c = corner(e), s = held(), page = s.pages[s.cur]; if (!c || !page || !nudge(page, Number(c.dataset.i), e.key, e.shiftKey)) return;
    e.preventDefault(); moved();
  }

  // The three dots, as PageHead has them: Scan's top line says more than PageHead's can
  let shut: (() => void) | undefined;
  const more = (by: HTMLElement) => {
    shut = popMenu(into => { const menu = mount(Menu, { target: into, props: { rows: [], route: "scan" } }); return () => void unmount(menu); }, "More", by, by);
  };
  $effect(() => () => shut?.());
</script>

<div class="scanwrap"><div class="toolbar"><h2 style="margin:0">Scan</h2><span class="muted small below">Pages go into <code>{cfg.inbox || "Scans"}</code> as one PDF{cfg.inbox_off ? "" : ", made searchable and filed like anything else there"}.</span><span class="right"><button type="button" class="pdots" aria-haspopup="menu" title="More" aria-label="More" onclick={e => more(e.currentTarget)}>⋯</button></span></div>
  <div id="scanbody">
    {#if !p}
      <div class="scanempty"><div class="scanico"><Icon name="camera" /></div><p>Lay the page on a darker surface, fill the screen with it, and take the photo straight on. Nasby finds the edges and flattens it.</p>
        <div class="row wrap" style="justify-content:center"><button class="primary" onclick={() => cam.click()}><Icon name="camera" /> Take a photo</button><button onclick={() => pick.click()}>Choose photos</button></div></div>
    {:else}
      <!-- made anew for another page, so that the one before isn't shown under its corners while its photo comes -->
      {#key p.id}
        <div class="scanstage" style="aspect-ratio:{p.w}/{p.h}"><img src="/api/capture/page/{p.id}" alt="Page {sc.cur + 1}" draggable="false">
          <!-- the corners in it are the things to press -->
          <!-- svelte-ignore a11y_no_static_element_interactions -->
          <svg viewBox="0 0 {p.w} {p.h}" id="scansvg" onpointerdown={down} onpointermove={move} onpointerup={() => { drag = null; }} onkeydown={key}><polygon points={pts.map(q => q.join(",")).join(" ")} />
            <!-- svelte-ignore a11y_role_has_required_aria_props (a point in two directions has no one value) -->
            {#each pts as q, i}<circle cx={q[0]} cy={q[1]} r={Math.max(p.w, p.h) / 34} data-i={i} tabindex="0" role="slider" aria-label="Corner {i + 1}" />{/each}</svg></div>
      {/key}
      <div class="small muted scanhint">{p.found ? "Drag the corners if they're not on the page's edges." : "Couldn't find the page's edges: drag the corners onto them."}</div>
      <div class="row wrap scanbtns"><button class="sm" onclick={turn}>↻ Turn</button><button class="sm" onclick={remove}>Remove page</button>
        <span class="right row"><button class="sm" onclick={() => cam.click()}><Icon name="camera" /> Add a page</button></span></div>
      <div class="scanstrip">{#each sc.pages as q, i (q.id)}<button class={i === sc.cur ? "on" : ""} onclick={() => go(i)}><img src="/api/capture/page/{q.id}" alt="" style="transform:rotate({q.rotate || 0}deg)"><span>{i + 1}</span></button>{/each}</div>
      <!-- svelte-ignore a11y_label_has_associated_control -->
      <div class="card scansave"><div class="grid2"><div class="field"><label>Name</label><input id="scanName" value={sc.name ?? scanName()} placeholder="Scan {fmtDate(Date.now())}" onchange={e => { held().name = e.currentTarget.value; }}></div>
          <div class="field"><label>Look</label><select id="scanColor" value={lookOf(sc)} onchange={e => { held().look = e.currentTarget.value; }}>{#each LOOKS as [v, l] (v)}<option value={v}>{l}</option>{/each}</select></div></div>
        <div class="row"><span class="muted small">{sc.pages.length} page{sc.pages.length === 1 ? "" : "s"}</span><button class="primary right" disabled={saving} onclick={press}>{saving ? "Saving…" : "Save PDF"}</button></div></div>
    {/if}
  </div>
  <input type="file" id="scanCam" accept="image/*" capture="environment" hidden bind:this={cam} onchange={e => picked(e.currentTarget)}><input type="file" id="scanPick" accept="image/*" multiple hidden bind:this={pick} onchange={e => picked(e.currentTarget)}></div>
