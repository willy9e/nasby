# How to move a page to Svelte

The Trash is the example: `app/web/src/pages/Trash.svelte`, `trash.ts`, `tests/test_trash_page.py`, `tests/browser/test_trash.py`. The why is in
`2027-01-01-svelte.md`. The page looks and does exactly what it did. What could be better is one line in your report.

## Steps
1. **Pictures of the old page first**: add its name and made-up answers to `tests/browser/pictures.py`, then
   `~/.venvs/nasby/bin/python tests/browser/pictures.py take <folder> <names>`. Take them twice and `compare`: what differs then is noise.
2. **Split the module.** `x.ts` keeps what asks the NAS and works things out: `loadX(params, rest)`, and functions that do one thing and throw.
   No `view()`, no markup, no `actions`. `pages/X.svelte` draws, asks "are you sure?", and holds what's ticked, open or typed.
3. **Wire it** in `router.ts`, in the `pages` map: `x: sveltePage("x", X, loadX)`. Route and name are the same word. Take the page's `actions` and its lines
   in `events.ts` out (`TICKS` and the change chain too), its fields out of `S`, and its side-effect import out of `main.ts`.
4. **Tests** (below), then `svelte-check`, build, pictures compared, and the whole of `tests/browser`.

## The pattern
- `let { data: d, again }: PageProps<XList> = $props();` The host has loaded `data` before the page is drawn. Loader, "This page didn't open", Try again
  and being left while it loads are the host's and the router's: write none of it.
- After something was done: `guard(async () => { await doIt(); await again(); })`. `again()` loads anew and gives the same component new data, so focus and
  scroll stay. It does nothing once the page was left. By the clock: an `$effect` that starts the
  timer and gives back what stops it, with `again().catch(...)`, so that a NAS that's away for a moment isn't a message every few seconds.
- State that belongs to a list starts anew with each list: `let picked = $derived.by(() => { void d; return new Set<string>(); })`, and it's replaced, never
  changed in place. What should outlive new data is a plain `$state`.
- Another address of the same page gives the component new `params`; the same address drawn again (an option was changed) starts a new component.
- Lists are keyed by something the server never sends twice (a path, an id), never by their place. A key that comes twice stops the page.
- Rights and options: `const admin = $derived(now("cfg") && runsIt());` (`now` from `shared.svelte.ts`). Anything else of `S` that a component has to follow needs a
  counter there and a setter in `state.ts`, and every old write goes through the setter (`test_svelte_rules.py` counts them). Options are read with `pref()`: a change draws the page again.
- Parts in `ui/`: `PageHead` (title, note, `route` for Options, `rows` for the three dots, buttons as children), `Empty`, `Chip`, `Progress`, `Wait`, `Icon`. Each draws
  what the string function of `dom.ts` draws, and `test_web_parts.py` holds the two together. A new part only for what two pages use.
- `OldHtml.svelte` isn't there yet, as nothing needed it. The first page that shows a string of old code makes it: `{@html html}` and nothing else, each use in the ledger.
- Everything in `app.css` stays. Same classes, ids and nesting. `data-act` only for an action that still lives in old code, never with a handler on the same element.

## Tests
- Find the old ones: `grep` the ledger (`tests/web_ledger.json`) for your file. Each keeps guarding the same thing in one of three ways:
  words and who sees what → `render(component, props, me)`; clicks, focus, timers, late answers → `tests/browser`; a sweep over all files → see that it still finds something.
- A new test that reads or renders the page's source needs its own line in the ledger. Update `reads`, `state` and the next `stage` of the lines you touched.
- Say in `ASKS` in `tests/browser/test_moved_pages.py` what the page loads: it's then tried there for late answers, a broken answer, sign-out and old code writing into it.
- Lower the numbers in `LINES` (`test_svelte_rules.py`); they never go up. Lists by file name (`UNSEEN` in `test_last_look_eyes.py`, `owners` in `test_fixes_x9.py`) get the new name.
- Take your repair out once and see that its test fails.

## Traps met
- Svelte drops a space beside `{#if}` and may split a text in two, which moves letters by a fraction of a pixel. Keep words and their space in one expression:
  `{name + (folder ? " " : "")}`.
- Names with `$` can't be imported: `one`, `maybe`, `all` from `dom.ts`.
- Nothing old may write into the page: no `innerHTML` in `#view`, no `outerHTML` on its rows. Old boxes over the page (`popMenu`, dialogs) are fine.
- The focus comes back to the button a box was opened from. If your page is drawn anew meanwhile, `twin` in `boxes.ts` has to know how to find the new one.
- `toLocaleDateString` for each of 5,000 rows took a quarter of a second: format through `fmtDate`. Measure with `tests/browser -s -m bench`, both builds side by side.
- `*.svelte.ts` can't be loaded by the tests that run old modules in Node: only `state.ts` and `router.ts` import one.
- The repository is public: made-up names in every test and picture.
