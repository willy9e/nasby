// Sends the files of an upload, and shows how far it is. A file over 64 MB goes up in pieces (upload_pieces.py): a tunnel
// takes no more than 100 MB in a request, and a connection that breaks doesn't start a film over. XMLHttpRequest, as fetch
// can't say how much has gone.
import type { UploadPiece, UploadStart } from "./api-types";
import { $maybe, fmtBytes, icon } from "./dom";
import { askAnyway } from "./prefs";
import { parseHash } from "./router";
import { sinceNow } from "./signed-out";

export const PIECE = 64 * 1024 * 1024;          // bytes: a bigger file goes in pieces
const TRIES = 3, WAIT = 3000;                   // what the connection or the NAS broke is tried again, a few seconds apart
const SILENT = 60_000;                          // nothing of it has gone for this long: the connection is taken for broken
const AVERAGE = 8000, ENOUGH = 3000;            // speed is that of the last seconds, and isn't said before there's enough to go by

const running = new Set<Upload>();
let clock: ReturnType<typeof setInterval> | undefined;

const answer = (status: number, text: string) => status ? new Response(status === 204 || status === 205 || status === 304 ? null : text, { status }) : Response.error();
function read<T>(x: XMLHttpRequest): Partial<T> & { detail?: unknown } {
  try { return (JSON.parse(x.responseText) ?? {}) as Partial<T>; } catch { return {}; }
}
/** What's worth another try: no answer, the NAS or what's in between failing, and a piece that's still on its way from before.
 *  Any other no is said as it comes. (507, and NO_ROOM's 413: there's no room, and trying doesn't make any.) */
const again = (x: XMLHttpRequest) => x.status === 0 || (x.status >= 500 && x.status !== 507) || (x.status === 409 && /being sent a second time/.test(x.responseText));
const lost = (x: XMLHttpRequest) => x.status === 409 && /What had arrived of that file/.test(x.responseText);

// The card and the sidebar's line are built as elements, with no markup put together here (tests/test_svelte_rules.py)
function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, ...inside: (Node | string)[]) {
  const e = document.createElement(tag); e.className = cls; e.append(...inside); return e;
}
const drawn = (name: string) => document.createRange().createContextualFragment(icon(name));      // one of Nasby's own icons

/** One call of uploadFiles (browse.ts): its files, one after another, and where they are */
export class Upload {
  /** Which file of how many, its name, and how many bytes of all of them have gone */
  i = 0;
  name: string;
  sent = 0;
  total: number;
  waiting = false;
  stopped = false;
  /** A file that was stopped, whose half the NAS couldn't be told to take away */
  half = "";
  private done = 0;                     // bytes of the files that are there
  private moved = 0;                    // bytes that went just now, for the speed: not what was on the NAS before
  private seen: [number, number][] = [];
  private x: XMLHttpRequest | null = null;
  private gone = false;                 // all of that request's body has left: the NAS can be putting it in place
  private wake: (() => void) | null = null;
  private asks = true;                  // whether leaving the page is asked about
  // Somebody signed out, or in: nothing more goes, as with fetch (signed-out.ts), or it would be sent as whoever is signed in now
  private over = sinceNow();
  private title = el("span", "ellip upname");
  private count = el("span", "muted upof");
  private stop = el("button", "upx", drawn("x"));
  private fillBar = el("i", "");
  private bar = el("span", "upbar", this.fillBar);
  private bytes = el("span", "upbytes");
  private time = el("span", "upleft");
  private card = el("div", "upcard", el("div", "uphead", drawn("upload"), this.title, this.count, this.stop), this.bar, el("div", "upfoot muted", this.bytes, this.time));

  constructor(private files: File[], public path: string) {
    this.name = files[0]?.name ?? "";
    this.total = files.reduce((n, f) => n + f.size, 0);
    this.stop.type = "button"; this.stop.title = "Stop"; this.stop.setAttribute("aria-label", "Stop the upload");
    this.stop.onclick = () => this.ask();
    this.bar.setAttribute("role", "progressbar"); this.bar.setAttribute("aria-label", "Uploaded");
    this.bar.setAttribute("aria-valuemin", "0"); this.bar.setAttribute("aria-valuemax", "100");
    if (!running.size) {
      window.addEventListener("beforeunload", leaving);
      window.addEventListener("hashchange", draw); window.addEventListener("resize", draw);
      clock = setInterval(draw, 1000);         // also while nothing goes: "Waiting", and the sidebar drawn anew
    }
    running.add(this);
    ($maybe(".upstack") ?? document.body.appendChild(el("div", "upstack"))).appendChild(this.card);
    draw();
  }

  /** However it ended: the card and the sidebar's line go */
  end() {
    running.delete(this); this.card.remove();
    if (!running.size) {
      clearInterval(clock);
      window.removeEventListener("beforeunload", leaving);
      window.removeEventListener("hashchange", draw); window.removeEventListener("resize", draw);
      $maybe(".upstack")?.remove();
    }
    draw();
  }

  get asksToStay() { return this.asks && !this.over(); }

  /** Bytes a second over the last seconds, and the seconds left at that. null while there isn't enough to go by */
  get speed(): number | null {
    const now = Date.now(), last = this.seen.filter(([at]) => at >= now - AVERAGE), first = last[0];
    if (this.waiting || !first || now - first[0] < ENOUGH) return null;
    return (this.moved - first[1]) / (now - first[0]) * 1000 || null;
  }
  get left(): number | null { const s = this.speed; return s ? (this.total - this.sent) / s : null; }

  private ask() {
    // Asked also where only deleting is asked about (prefs.ts): that would answer this one yes without showing it
    if (this.stopped || !askAnyway("Stop the upload? The files that have arrived stay. The rest aren't sent.")) return;
    if (!running.has(this)) return;             // it ended while this was being asked
    this.stopped = true;
    // What has all gone is waited for: the NAS may have it in place by now, and its answer says which
    if (this.x && !this.gone) this.x.abort();
    this.wake?.();
    draw();
  }

  /** One request. A body's bytes are counted as they go; `keeps` is one that stopping doesn't break off */
  private request(method: string, url: string, body: Blob | string | null, have = 0, keeps = false): Promise<XMLHttpRequest> {
    if (this.over()) return new Promise(() => {});
    return new Promise(res => {
      const x = new XMLHttpRequest(), file = body instanceof Blob;
      let before = 0, quiet: ReturnType<typeof setTimeout> | undefined, gone = false;
      const listen = () => { clearTimeout(quiet); if (!gone) quiet = setTimeout(() => x.abort(), SILENT); };
      x.open(method, url);
      if (body !== null) x.setRequestHeader("Content-Type", file ? "application/octet-stream" : "application/json");
      if (file) {
        x.upload.onprogress = e => {
          this.waiting = false; listen();
          this.moved += Math.max(0, e.loaded - before); before = e.loaded; this.sent = this.done + have + e.loaded;
          this.seen.push([Date.now(), this.moved]); this.seen = this.seen.filter(([at]) => at >= Date.now() - AVERAGE);
          draw();
        };
        // all of it has gone: the NAS can take a while to put a big file in its place, and isn't hurried
        x.upload.onload = () => { gone = true; if (!keeps) this.gone = true; clearTimeout(quiet); };
      }
      x.onloadend = () => {
        clearTimeout(quiet); if (this.x === x) this.x = null;
        if (x.status === 401) this.asks = false;           // on the way to the sign-in page: not a thing to ask about
        res(x);
      };
      if (!keeps) { this.x = x; this.gone = false; }
      listen();
      x.send(body);
    });
  }

  /** The same again while it's the connection's fault */
  private async tried(go: () => Promise<XMLHttpRequest>, have: number): Promise<XMLHttpRequest> {
    for (let n = 0; ; n++) {
      const x = await go();
      if (this.stopped || n === TRIES || !again(x)) { this.waiting = false; return x; }
      this.waiting = true; this.seen = []; this.sent = this.done + have; draw();
      await new Promise<void>(res => { const t = setTimeout(res, WAIT); this.wake = () => { clearTimeout(t); res(); }; });
      this.wake = null;
      if (this.stopped) { this.waiting = false; return x; }
    }
  }

  /** Sends one of the files, and answers as fetch would: the NAS's answer to the last request of it */
  async send(f: File, i: number): Promise<Response> {
    this.i = i; this.name = f.name; this.sent = this.done; draw();
    const r = await (f.size <= PIECE ? this.whole(f) : this.pieces(f));
    if (r.ok) this.done += f.size; else this.total -= f.size;      // one that isn't there isn't part of what's to go
    this.sent = this.done;
    return r;
  }

  private async whole(f: File) {
    const x = await this.request("POST", `/api/fs/upload?path=${encodeURIComponent(this.path)}&name=${encodeURIComponent(f.name)}`, f);
    return answer(x.status, x.responseText);
  }

  private async pieces(f: File): Promise<Response> {
    const what = JSON.stringify({ path: this.path, name: f.name, size: f.size, modified: f.lastModified });
    // Asked again, the NAS says which pieces are still missing: also when what had arrived was lost on the way
    for (let round = 0; ; round++) {
      let x = await this.tried(() => this.request("POST", "/api/fs/upload/pieces", what), 0);
      const s = read<UploadStart>(x);
      if (x.status !== 200 || !s.id || !s.piece || !s.left) return answer(x.status, x.responseText);
      const { id, piece, left } = s, long = (n: number) => Math.min(piece, f.size - n * piece);
      let have = f.size - left.reduce((sum, n) => sum + long(n), 0);
      for (const n of left) {
        if (this.stopped) return this.giveUp(id, f);
        this.sent = this.done + have;
        x = await this.tried(() => this.request("PUT", `/api/fs/upload/pieces/${encodeURIComponent(id)}/${n}`, f.slice(n * piece, n * piece + long(n)), have), have);
        if (x.status === 200 && read<UploadPiece>(x).done) return answer(x.status, x.responseText);
        if (this.stopped) return this.giveUp(id, f);
        if (x.status !== 200) break;
        have += long(n);
      }
      // round after round and still not all there: said as that, never as uploaded
      if (round === TRIES && x.status === 200) return answer(500, JSON.stringify({ detail: "The NAS is still missing pieces of it. Send it again" }));
      if (round === TRIES || (x.status !== 200 && !lost(x))) return answer(x.status, x.responseText);
    }
  }

  /** What had arrived of a stopped file is taken away */
  private async giveUp(id: string, f: File) {
    const x = await this.request("DELETE", `/api/fs/upload/pieces/${encodeURIComponent(id)}`, null, 0, true);
    if (x.status === 409) return answer(200, JSON.stringify({ done: true }));       // all of it had arrived by then
    if (x.status !== 200 && x.status !== 404) this.half = f.name;
    return x.status === 401 ? answer(x.status, x.responseText) : Response.error();
  }

  /** The card's words */
  fill() {
    const pct = this.percent;
    this.title.textContent = this.title.title = this.name;
    this.count.textContent = this.files.length > 1 ? `${this.i + 1} of ${this.files.length}` : "";
    this.bar.setAttribute("aria-valuenow", String(pct));
    this.fillBar.style.width = `${pct}%`;
    this.bytes.textContent = bytesOf(this.sent, this.total);
    this.time.textContent = this.words;
    this.stop.disabled = this.stopped;
  }

  get of() { return this.files.length; }
  get percent() { return this.total ? Math.min(100, Math.floor(this.sent / this.total * 100)) : 0; }
  /** "42 MB/s · about 4 min left", or why nothing moves */
  get words() {
    if (this.stopped) return "Stopping…";
    if (this.waiting) return "Waiting for the connection…";
    const s = this.speed, left = this.left;
    return s && left !== null ? `${fmtBytes(s)}/s · ${timeLeft(left)}` : "";
  }
}

/** "5.3 of 14.0 GB": the unit once where both have the same one */
function bytesOf(sent: number, total: number) {
  const a = fmtBytes(sent), b = fmtBytes(total), unit = b.slice(b.indexOf(" "));
  return `${a.endsWith(unit) ? a.slice(0, -unit.length) : a} of ${b}`;
}
function timeLeft(s: number) {
  if (s < 60) return "under a minute left";
  const min = Math.round(s / 60);
  return min < 60 ? `about ${min} min left` : `about ${Math.floor(min / 60)} h ${min % 60} min left`;
}

// Closing or reloading the tab ends the upload: the browser asks first, and only while one runs
function leaving(e: BeforeUnloadEvent) {
  if ([...running].some(u => u.asksToStay)) { e.preventDefault(); e.returnValue = ""; }
}

const away = () => parseHash().route !== "browse";

/** The sidebar's line on the other pages, where "Nothing running" stands. One element, put beside that row (app.css hides
 *  the row while it's there): the sidebar is drawn anew now and then, and it's put back */
let line: { a: HTMLAnchorElement; of: HTMLElement; pct: HTMLElement; bar: HTMLElement; say: HTMLElement } | undefined;
function sidebarLine() {
  if (line) return line;
  const of = el("span", "ellip"), pct = el("span", "muted"), bar = el("i", ""), say = el("span", "muted upsay");
  const a = el("a", "sfbk sfup", drawn("upload"), el("span", "sftxt", el("span", "upttl", of, pct), el("span", "sfbar", bar), say));
  a.title = "Open the folder it's going into";
  return line = { a, of, pct, bar, say };
}

/** The card on Browse, and on every page where the sidebar's line can't be seen (a phone, a folded menu, an account that has
 *  no status card). Only words and widths are changed: a button that's drawn again under a press loses it */
function draw() {
  for (const u of running) u.fill();
  const u = [...running][0], row = $maybe("#sftask");
  if (u && away() && row) {
    const l = sidebarLine();
    if (row.nextElementSibling !== l.a) row.after(l.a);
    l.a.href = `#/browse${u.path ? "/" + u.path.split("/").map(encodeURIComponent).join("/") : ""}`;
    l.of.textContent = `Uploading ${u.i + 1} of ${u.of}`;
    l.pct.textContent = `${u.percent}%`;
    l.bar.style.width = `${u.percent}%`;
    l.say.textContent = u.words;
  } else line?.a.remove();
  const stack = $maybe(".upstack");
  if (stack) stack.hidden = !!line?.a.getClientRects().length;
}
