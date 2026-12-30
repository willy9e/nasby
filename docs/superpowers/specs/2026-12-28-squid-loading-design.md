# The squid shows that Nasby is loading

**Asked for (28 December 2026):** loading states on the web and in the iPhone app with the squid from the logo, without its tile, in place of the
spinning circle: when a list is pulled down, while a page loads, and on pages that won't load. Its tentacles move and it swims back and forth.

## What it looks like

- The logo's own shapes (`static/brand/mark.svg`), no tile. Body in the accent (`--fill`, `Theme.fill`), eyes in the color of the page under it. The arms
  fade from the body into the accent's hue and the hues 55 degrees to either side: lightness .68, chroma .14 in light; .86 and .12 in dark.
  Over a film or a photo the body is white.
- It leans into the way it swims, rises a little in the middle, and turns at each end. A wave runs down every arm; the arms trail behind, lie close
  together when it's fast and open at the turn. At rest it is exactly the logo.
- Moods: **swimming** (something is on its way, 4.2 s there and back), **drifting** (8.5 s, less movement: the NAS is away and is being asked
  for), **still** (it failed and nothing is being tried).

## When it shows

1. **Not at once.** Nothing for the first 0.3 s, so a quick page never flickers. Then it fades in, never on top of the old content.
2. **After 5 s** it says "Still loading. This is taking longer than usual." On the web "Try again" joins after 30 s.
3. **Pulled down:** it comes out from the top as far as the pull goes, its arms stretching. Let go past the point, it swims until the answer is in, then
   leaves. The system's own pull stays underneath (its feel, its point, VoiceOver); only the circle is replaced. If the system's control
   can't be found, its circle shows as before.
4. **It won't load:** the squid stands where the warning sign stood, over what went wrong and "Try again". It drifts only while Nasby really keeps
   asking by itself, swims while "Try again" is at it, and is still for a fault that waiting doesn't mend.

## Where it doesn't

Inside buttons, rows, chips and toolbars the small circle stays: at that size a squid is a blot. Bars that know how far they are stay bars.

## Always

- Reduce Motion: it doesn't swim. It stands still and its brightness goes slowly up and down.
- A screen reader hears "Loading" once, not the movement.
- It draws only while it's on the screen.
- Words, menus and layout don't jump when it comes or goes.

## Ways considered

- *A film or GIF:* can't take the accent or follow the pull. *Fading grey boxes in place of rows:* a set for every page, and not what was asked.
- *Picked:* the same few lines of arithmetic on both sides, bending the logo's own arms, so color, size and pull all work.
