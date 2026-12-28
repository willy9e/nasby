// The squid from the logo, without its tile, swimming: what Nasby shows while something is on its way (docs/superpowers/specs/
// 2026-12-28-squid-loading-design.md). <nas-squid> is an element of its own, so it works inside any innerHTML string, an add-on's too.
// The swim only bends the logo's own arms, so at rest it is the logo. One frame loop draws all of them, and ends when none is left.

const BODY = "M256 38C290 68 340 118 344 158C345 172 330 180 308 182V250C308 286 286 304 256 304C226 304 204 286 204 250V182C182 180 167 172 168 158C172 118 222 68 256 38Z";
const ENDS = [410, 452, 432], FULL = [400, 430, 415], N = 16;
type Point = [number, number];

/** The logo's own arms as points, root to tip */
const REST: Point[][] = [222, 256, 290].map((from, i) => {
  const lane = [154, 256, 358][i] ?? from, end = ENDS[i] ?? 0, side = Math.sign(lane - from), fine: Point[] = [];
  for (let y = 280; y <= (side ? 304 : end); y += 2) fine.push([from, y]);
  if (side) {
    for (let a = 0; a <= 90; a += 5) fine.push([from + side * 34 * (1 - Math.cos(a * Math.PI / 180)), 304 + 34 * Math.sin(a * Math.PI / 180)]);
    for (let a = 0; a <= 90; a += 5) fine.push([from + side * (34 + 34 * Math.sin(a * Math.PI / 180)), 372 - 34 * Math.cos(a * Math.PI / 180)]);
    for (let y = 374; y <= end; y += 2) fine.push([lane, y]);
  }
  const at = [0];
  for (let k = 1; k < fine.length; k++) { const [x, y] = fine[k]!, [px, py] = fine[k - 1]!; at.push(at[k - 1]! + Math.hypot(x - px, y - py)); }
  const length = at[at.length - 1]!;
  return Array.from({ length: N }, (_, n) => fine[at.findIndex(d => d >= length * n / (N - 1) - 1e-6)]!);
});

/** How it moves: swimming while something is on its way, drifting while the NAS is away, still after a failure */
const MOODS = { swim: { want: 1, period: 4.2 }, drift: { want: .7, period: 8.5 }, still: { want: 0, period: 4.2 } };

const all = new Set<NasSquid>();
const reduce = matchMedia("(prefers-reduced-motion: reduce)");
/** The device's setting, or Appearance → Animations → Reduce them (prefs.ts) */
const calm = () => reduce.matches || document.documentElement.dataset.motion === "reduce";
let frame = 0, was = 0, ids = 0;

function tick(now: number) {
  const dt = Math.max(0, Math.min(.05, (now - was) / 1000)), low = calm(); was = now;
  if (!document.hidden) for (const s of all) s.step(dt, now, low);
  frame = all.size ? requestAnimationFrame(tick) : 0;
}

class NasSquid extends HTMLElement {
  static observedAttributes = ["mood"];
  private g: SVGGElement | null = null;
  private arms: SVGPathElement[] = [];
  private tips: SVGCircleElement[] = [];
  private size = 72; private travel = 46;
  private amt = 0; private want = 1; private period = 4.2;
  private phase = Math.PI * 1.5; private beat = 0;

  attributeChangedCallback() {
    const m = this.getAttribute("mood"), mood = m === "drift" || m === "still" ? MOODS[m] : MOODS.swim;
    this.want = mood.want; this.period = mood.period;
  }

  connectedCallback() {
    if (!this.g) { this.attributeChangedCallback(); this.build(); this.amt = this.want; }
    if (calm()) this.amt = 0;
    this.draw();
    all.add(this);
    if (!frame) { was = performance.now(); frame = requestAnimationFrame(tick); }
  }

  disconnectedCallback() {
    all.delete(this);
    if (!all.size && frame) { cancelAnimationFrame(frame); frame = 0; }
  }

  private build() {
    this.size = Number(this.getAttribute("size")) || 72; this.travel = Number(this.getAttribute("travel") ?? 46);
    const id = "sq" + ids++;
    this.innerHTML = `<svg class="squid" width="${this.size}" height="${this.size}" viewBox="0 0 512 512" aria-hidden="true"><defs>${[0, 1, 2].map(i =>
      `<linearGradient id="${id}a${i}" gradientUnits="userSpaceOnUse" x1="0" y1="296" x2="0" y2="${FULL[i]}"><stop class="s0" offset="0"/><stop class="a${i}" offset="1"/></linearGradient>`).join("")}</defs>
      <g>${[0, 1, 2].map(i => `<path class="arm" stroke="url(#${id}a${i})"/><circle class="tip a${i}" r="25"/>`).join("")}<path class="body" d="${BODY}"/><circle class="eye" cx="229" cy="258" r="15"/><circle class="eye" cx="283" cy="258" r="15"/></g></svg>`;
    this.g = this.querySelector("g");
    this.arms = [...this.querySelectorAll<SVGPathElement>(".arm")]; this.tips = [...this.querySelectorAll<SVGCircleElement>(".tip")];
  }

  step(dt: number, now: number, low: boolean) {
    if (!this.g || this.checkVisibility?.() === false) return;      // not on the screen (the player's, while the film runs)
    if (low) {                                                      // it doesn't swim: its brightness goes slowly up and down
      if (this.amt) { this.amt = 0; this.draw(); }
      this.g.style.opacity = String(.7 + .3 * Math.cos(now / 700));
      return;
    }
    this.g.style.opacity = "";
    if (!this.want && !this.amt) return;
    this.amt += (this.want - this.amt) * Math.min(1, dt * 5);
    if (!this.want && this.amt < .001) this.amt = 0;
    this.phase += dt * 2 * Math.PI / this.period; this.beat += dt * (2.6 + 3.4 * Math.min(1, 4.2 / this.period));
    this.draw();
  }

  private draw() {
    const { amt, phase, beat, size } = this, v = Math.cos(phase) * amt, u2px = 512 / size;
    const x = Math.sin(phase) * this.travel * amt * u2px, y = Math.cos(2 * phase) * -.16 * this.travel * amt * u2px;
    const sy = 1 + .05 * v * v, sx = 1 - .035 * v * v;
    this.g?.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${(v * 24).toFixed(2)} 256 230) translate(256 230) scale(${sx.toFixed(3)} ${sy.toFixed(3)}) translate(-256 -230)`);
    REST.forEach((pts, i) => {
      const p = pts.map(([px, py], n): Point => {
        const u = n / (N - 1), side = i - 1;
        const wave = amt * 30 * u ** 1.2 * Math.sin(beat - 4.2 * u + i * .8);             // runs down the arm
        const drag = -34 * v * u * u;                                                      // trails behind
        const fan = side * u * amt * (20 * (1 - Math.cos(phase) ** 2) - 16);               // together when fast, open at the turn
        return [px + wave + drag + fan, py - Math.abs(wave) * .18 * u];
      });
      const f = (k: number) => `${p[k]![0].toFixed(1)} ${p[k]![1].toFixed(1)}`;
      let d = `M${f(0)}`;
      for (let n = 1; n < N - 1; n++) d += `Q${f(n)} ${((p[n]![0] + p[n + 1]![0]) / 2).toFixed(1)} ${((p[n]![1] + p[n + 1]![1]) / 2).toFixed(1)}`;
      this.arms[i]?.setAttribute("d", d + `L${f(N - 1)}`);
      this.tips[i]?.setAttribute("cx", p[N - 1]![0].toFixed(1)); this.tips[i]?.setAttribute("cy", p[N - 1]![1].toFixed(1));
    });
  }
}
if (!customElements.get("nas-squid")) customElements.define("nas-squid", NasSquid);

/** What stands where a page, or a part of one, is waited for. Nothing shows for the first 0.3 s, and the line about taking long
 *  comes after 5 s (both in app.css). A screen reader hears "Loading", once. index.html has the same, for Nasby's own start. */
export const squidWait = () => `<div class="sqwait" role="status"><nas-squid></nas-squid><span class="vh">Loading</span><p class="sqsay">Still loading. This is taking longer than usual.</p></div>`;
