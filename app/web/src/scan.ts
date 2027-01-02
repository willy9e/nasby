// Scan: photos of paper made into one PDF. What its page (pages/Scan.svelte) asks of the NAS, and what it works out
import { $maybe, api, need, noAnswer, toast } from "./dom";
import { pref, scanName } from "./prefs";
import { toSignIn } from "./signed-out";

type Point = [number, number];
/** A page of the scan: its photo's size, its corners (as parts of that size) and how far it has been turned */
export interface ScanPage { id: string; w: number; h: number; corners: Point[]; found: boolean; rotate: number }
/** The scan in progress. It has a name once somebody typed one, and a look once somebody chose one. Until then both boxes are
 *  filled in from Scan's options as they're drawn: the next scan is started as soon as one is saved, so in an app that stays
 *  open a {date} filled in here would be the day of the scan before, and a look that was changed in the options since would
 *  only count for the scan after it. */
export interface ScanState { pages: ScanPage[]; cur: number; look?: string; name?: string }

/** The page has nothing to ask the NAS for before it's drawn */
export const loadScan = async () => null;

export const noScan = (): ScanState => ({ pages: [], cur: -1 });
export const lookOf = (sc: ScanState) => sc.look ?? pref("scan.color");

/** Sends the photos one after the other, and puts each page the NAS made of one into the scan. false once the sign-in has run
 *  out. Draw the scan however this ends: pages that were read before the connection broke are in it, and unseen their photos
 *  would be picked again, and be in the PDF twice */
export async function readPhotos(sc: ScanState, files: File[]): Promise<boolean> {
  for (const f of files) {
    toast(`Reading ${files.length > 1 ? "photos" : "the photo"}…`, 1500);
    const r = await fetch("/api/capture/page", { method: "POST", headers: { "Content-Type": f.type || "application/octet-stream" }, body: f }).catch(noAnswer);
    if (r.status === 401) { await toSignIn(r); return false; }
    if (!r.ok) { let m = "Couldn't read that photo"; try { m = ((await r.json()) as { detail?: string }).detail || m; } catch { } toast(m, 4000); continue; }
    const d = (await r.json()) as { id: string; width: number; height: number; corners: Point[]; found: boolean };
    const whole: Point[] = [[0, 0], [1, 0], [1, 1], [0, 1]];
    sc.pages.push({ id: d.id, w: d.width, h: d.height, corners: pref("scan.enhance") ? d.corners : whole, found: pref("scan.enhance") ? d.found : true, rotate: 0 });
    sc.cur = sc.pages.length - 1;
  }
  return true;
}

/** Makes the PDF, as the name and look boxes say where they're on the screen, and says where it went */
export async function savePdf(sc: ScanState) {
  const r = await api<{ pages: number; path: string; inbox: boolean }>("/api/capture/save", { method: "POST", body: { pages: sc.pages.map(p => ({ id: p.id, corners: p.corners, rotate: p.rotate || 0 })),
    name: ($maybe<HTMLInputElement>("#scanName")?.value ?? sc.name ?? scanName()).trim(), look: $maybe<HTMLSelectElement>("#scanColor")?.value ?? lookOf(sc),
    folder: pref("scan.folder") || undefined, review: pref("scan.review") } });
  toast(`Saved ${r.pages} page${r.pages === 1 ? "" : "s"} to ${r.path}${r.inbox ? ". Nasby will make it searchable and suggest where it goes." : ""}`, 5000);
}

export function turnPage(sc: ScanState) {
  const p = sc.pages[sc.cur];
  p.rotate = ((p.rotate || 0) + 90) % 360;
  toast(`Turned to ${p.rotate}°`, 1200);
}

export function removePage(sc: ScanState) {
  sc.pages.splice(sc.cur, 1);
  sc.cur = Math.min(sc.cur, sc.pages.length - 1);
}

// The corners, on the photo

const within = (x: number) => Math.min(1, Math.max(0, x));

/** The corners in the photo's own points */
export const cornersOf = (p: ScanPage) => p.corners.map(([x, y]): Point => [x * p.w, y * p.h]);

/** Where on the photo the pointer is */
export function pointOn(svg: SVGSVGElement, p: ScanPage, e: PointerEvent): Point {
  const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
  const q = pt.matrixTransform(need(svg.getScreenCTM(), "The page").inverse());
  return [within(q.x / p.w), within(q.y / p.h)];
}

/** Moves a corner a little by an arrow key, further with Shift. false for another key */
export function nudge(p: ScanPage, i: number, key: string, far: boolean): boolean {
  const d = far ? 0.02 : 0.005;
  const m = ({ ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, -d], ArrowDown: [0, d] } as Record<string, Point>)[key];
  if (!m) return false;
  p.corners[i] = [within(p.corners[i][0] + m[0]), within(p.corners[i][1] + m[1])];
  return true;
}
