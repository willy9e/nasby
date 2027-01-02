<script lang="ts">
  // Bytes over days, as a line. The day under the pointer gets a cross line, a dot and its number
  import { fmtBytes } from "../../dom";
  import { hideTip, sayTip } from "./chart";
  let { points }: { points: { x: Date; y: number }[] } = $props();      // two of them at least
  const W = 600, H = 180, P = { l: 52, r: 12, t: 10, b: 22 };
  const drawn = $derived.by(() => {
    const xs = points.map(p => +p.x), ys = points.map(p => p.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y1 = Math.max(...ys) * 1.05, y0 = 0;
    const X = (v: number) => P.l + (v - x0) / Math.max(1, x1 - x0) * (W - P.l - P.r), Y = (v: number) => H - P.b - (v - y0) / Math.max(1, y1 - y0) * (H - P.t - P.b);
    const d = points.map((p, i) => `${i ? "L" : "M"}${X(+p.x).toFixed(1)},${Y(p.y).toFixed(1)}`).join("");
    return {
      d, area: `${d}L${X(x1)},${Y(0)}L${X(x0)},${Y(0)}Z`,
      ticks: [0, 0.5, 1].map(f => y0 + f * (y1 - y0)).map(t => ({ at: Y(t), text: fmtBytes(t) })),
      points: points.map(p => ({ x: X(+p.x), y: Y(p.y), day: p.x.toLocaleDateString(), used: fmtBytes(p.y) })),
    };
  });
  /** The day the pointer is nearest to: of this line, so another line starts without. The same one come again keeps it */
  const line = $derived(drawn.d);
  let at: { x: number; y: number } | null = $derived.by((): { x: number; y: number } | null => { void line; return null; });

  function move(e: MouseEvent & { currentTarget: SVGSVGElement }) {
    const b = e.currentTarget.getBoundingClientRect(), x = (e.clientX - b.left) / b.width * W;
    const p = drawn.points.reduce((m, q) => Math.abs(q.x - x) < Math.abs(m.x - x) ? q : m);
    at = p;
    const box = sayTip(`${p.day}: ${p.used} used`);
    box.style.left = Math.min(innerWidth - 180, e.clientX + 12) + "px"; box.style.top = (e.clientY - 40) + "px";
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions (the pointer reads off what the Table button gives to everybody) -->
<svg class="line" viewBox="0 0 {W} {H}" preserveAspectRatio="none" onmousemove={move} onmouseleave={() => { at = null; hideTip(); }}>
  {#each drawn.ticks as t}<line class="grid" x1={P.l} x2={W - P.r} y1={t.at} y2={t.at} /><text class="ax" x={P.l - 6} y={t.at + 4} text-anchor="end">{t.text}</text>{/each}
  <path class="area" d={drawn.area} /><path class="ln" d={drawn.d} />
  <text class="ax" x={P.l} y={H - 4}>{drawn.points[0].day}</text><text class="ax" x={W - P.r} y={H - 4} text-anchor="end">{drawn.points[drawn.points.length - 1].day}</text>
  <line class={["xh", { hidden: !at }]} y1={P.t} y2={H - P.b} x1={at?.x} x2={at?.x} /><circle class={["dot", { hidden: !at }]} r="4.5" cx={at?.x} cy={at?.y} /></svg>
