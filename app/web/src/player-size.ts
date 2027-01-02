// What a video's size is called. A film is named by the screen it's made for, not by its own height: a wide
// one for a 4K screen is 3840 across and only 1608 tall, its black bars aren't in the file, and it's 2160p all the same.
const SIZES = [480, 720, 1080, 1440, 2160, 4320];

/** The size a picture goes by: as tall as a 16:9 screen that it fills, and a usual size when it's nearly one */
export function sizeName(width: number | null | undefined, height: number | null | undefined): number {
  const tall = Math.max(height ?? 0, Math.round((width ?? 0) * 9 / 16));
  return SIZES.find(s => Math.abs(tall - s) <= s * 0.07) ?? tall;
}

/** The Quality menu: what the first line is called, and the smaller sizes under it. Converted, a video
 *  can't be sharper than the NAS manages (`most`: 4K only with a graphics chip). */
export function qualities(video: { width: number | null; height: number | null }, most: number, asIs: boolean): { top: string; smaller: number[] } {
  const tall = video.height ?? 0, named = sizeName(video.width, tall);
  const made = asIs ? tall : Math.min(tall, most), says = asIs ? named : Math.min(named, most);
  return { top: (asIs ? "Original" : "Best") + (says ? ` (${says}p)` : ""), smaller: [2160, 1080, 720, 480].filter(h => h < made && h < says && h <= most) };
}
