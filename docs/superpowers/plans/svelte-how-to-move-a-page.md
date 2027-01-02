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
  and being left while it loads are the host's and the router's: write none of it. A page with nothing to ask has a `loadX` that gives `null` (Scan).
  One whose `load` leads elsewhere calls `go()` and returns a promise that never settles, or the host draws it (`drive.ts`).
- After something was done: `guard(async () => { await doIt(); await again(); })`. `again()` loads anew and gives the same component new data, so focus and
  scroll stay. It does nothing once the page was left. By the clock: an `$effect` that starts the
  timer and gives back what stops it, with `again().catch(...)`, so that a NAS that's away for a moment isn't a message every few seconds.
  While the NAS is at work on what's shown, that's `askAgain` (`poll.ts`).
- What's kept while other pages are open lives in the component's module script or in the `.ts`, not in the component (Scan, Analytics' network card).
- State that belongs to a list starts anew with each list: `let picked = $derived.by(() => { void d; return new Set<string>(); })`, and it's replaced, never
  changed in place. What should outlive new data is a plain `$state`. Derived from `d` it starts anew on every `again()`, also with the same
  answer: where it mustn't, derive it from a value of `d` that only changes when it should (`LineChart`).
- Another address of the same page gives the component new `params`; the same address drawn again (an option was changed) starts a new component.
- Lists are keyed by something the server never sends twice (a path, an id), never by their place. A key that comes twice stops the page: where
  one can, `keyed` (`keyed.ts`) gives the second its own.
- Rights and options: `const admin = $derived(now("cfg") && runsIt());` (`now` from `shared.svelte.ts`). Anything else of `S` that a component has to follow needs a
  counter there and a setter in `state.ts`, and every old write goes through the setter (`test_svelte_rules.py` counts them). Options are read with `pref()`: a change draws the page again.
- Parts in `ui/`: `PageHead` (title, note, `route` for Options, `rows` for the three dots, buttons as children), `Empty`, `Chip`, `Progress`, `Wait`, `Icon`. Each draws
  what the string function of `dom.ts` draws, and `test_web_parts.py` holds the two together. A new part only for what two pages use.
  A top line with more in it than `PageHead` takes (boxes beside the title, another kind of note) is the page's own, with `Dots` for the three
  dots. A row behind them can be a link (`href`, `download`, `title`).
- `ui/OldHtml.svelte` shows a string that a module which hasn't moved yet puts together (Search's photo tiles): `{@html html}` and nothing else, each use in the ledger.
- A page that keeps its component across addresses (another folder, another search) keeps everything drawn with it. What must start anew with new data goes in
  `{#key data}`: what's typed or opened in a box, and a `select` whose chosen value may not change with the data.
- The three dots: `PageHead` has them. A page whose top line says more than PageHead's can puts `ui/Dots` (`route`, `rows`) in its own.
- Everything in `app.css` stays. Same classes, ids and nesting. `data-act` only for an action that still lives in old code, never with a handler on the same element.

## A page with a file list
- **Loading**: `setLayout(pref("x.layout"))`, then `if (here()) setResults(files)` with `here = onPage("x")`. `setResults` lists a file once and fills `S.byId`, which
  the file menu, the details and the offline copy read. What changes later comes through `patchItem(id, {...})`, never through the component.
- **The list**: `{#key whichList}<ItemList items={now("results")} route="browse" />{/key}` in `<div id="results">`. `route` decides the look and what a row says. The key is
  the folder or the search: another one begins at its top, and new data of the same one leaves the list as long as it has grown. `ListOrGrid` is the control over it.
- **Another kind of row**: `<GrowingList {items}>{#snippet row(x)}...{/snippet}</GrowingList>`, for anything with a number as its `id`. `Thumb` is the picture with its badge;
  `FilePicture` also plays. Chips, dates and lines come from `chipsOf`, `dueOf`, `factsOf` in `items.ts`: words there, markup in the part.
- **Ticking**: `setSelecting`, `setSel(ids)`, `pickItem(id)`. Never `S.sel.add(...)`: nothing is told of it, and `test_svelte_rules.py` counts them. Opening a page unticks all.
  After a tick call `updateBulk()`, or for other buttons `selBar({...})`, a line being `{ act, data }` (an old action by name) or `{ press }`. `noBar()` takes it away.
  A page's own Select is a row of `PageHead` with `actions.selecting` from `items.ts`. Long work goes in `atWork("Moving...", run)`: a line says so and the bar is away.
- **A row's menu** is `data-act="fileMenu" data-id`, and works once the file is in `S.byId`. A menu of your own: `popMenu(fileRows(fileMenu(f, here), f, own), label, at, button)`.
- **A box over the page**: a component around `<Dialog {title} {close}>`, opened by `openDialog(Box, { ids })` from `dialog.ts`. Focus, Tab, Escape, a press beside it, Back and sign-out
  are seen to. What's typed first gets its `focus()` in the box's own `onMount`. Put no `autofocus` and no Escape of your own in it.
- **While pages of both kinds are there**: `rerenderItems`, `patchItem`, `pickItem` write into `#results` only where `isComponent()` says no. An old module that writes into a row asks the same.
  `thumbHTML`, `itemsHTML`, `growingHTML` and `layoutButtons` go with the last page that calls them, and their test in `test_file_list_parts.py` too.
- **Files and `data`**: in `load` the page is told of `setResults` a moment before it gets its new `data`, so `now("results")` alone draws the next folder's files twice. Browse keeps
  the files in its `data` and takes `S.results` only while they're the same list's (`filesOf` in `browse.ts`), with `{#key d}`: another order begins at its top too.
- **Tests**: `tests/browser/test_file_lists.py` tries all of this on Browse.
- **Traps**: a handler and `data-act` on one element count twice, so a row has none of its own. The mark at a list's end carries `data-w`, or `items.ts` watches it too.

## Opening the drawer from a page
- A file's details (`#pv`) open by `data-act="open" data-id={f.id}`, by `openPreview(id)` (it throws when the file is gone or may not be seen, so inside `guard`), or by
  `?open=ID` in an address. Your page does nothing else: another page closes them, Escape and their own button too.
- The row of the open file follows `now("openItem")` (`ItemRow` and `ItemCard` do it). What's saved in the details comes to the list through `patchItem`.
- After something was done to a file: `if (stillOpen(id)) closePreview()` when it's gone or has another name. Ask `stillOpen` only once the NAS has answered.
- Each opening is a new component (`ui/drawer/Drawer.svelte`), the same file's too: nothing in it outlives that but the tab and what's typed as a tag.
- **Never write into `#pv`.** Whoever changes something that's shown there says so: `detailsChanged(id, { reminders: true })`. Another thing to tell is a field of `Told`
  (`preview.ts`) and a line in the drawer's `changed()`. It's only heard by that file's details, so it can be said always.
- A picture marked as sensitive: `now("marked").get(id)`, which says it for files marked since the page was opened, over what the NAS said (Search's strip).
- Of an add-on, of `people.ts`, `automations.ts` and `photos.ts` the drawer shows strings through `ui/OldHtml`. Moving one of them: give the drawer a component and take its `OldHtml` out.

## Tests
- Find the old ones: `grep` the ledger (`tests/web_ledger.json`) for your file. Each keeps guarding the same thing in one of three ways:
  words and who sees what → `render(component, props, me)` (which can't see a menu's rows: those are pressed in the browser); clicks, focus, timers, late answers → `tests/browser`; a sweep over all files → see that it still finds something.
- A new test that reads or renders the page's source needs its own line in the ledger. Update `reads`, `state` and the next `stage` of the lines you touched.
- Say in `ASKS` in `tests/browser/test_moved_pages.py` what the page loads: it's then tried there for late answers, a broken answer, sign-out and old code writing into it.
  The query is part of what's asked, and `None` says nothing is. A page with a word more in its address goes in `ADDRESS`. `{}` doesn't break
  every page: one that draws it as "nothing there" gets another answer in `UNDRAWABLE`.
- In a browser test, `tab.go()` to another address of the moved page that's open says "drew nothing", as it's changed in place: use `tab.peek()`.
- `pictures.py` holds a made-up answer against the trial NAS's own where the path has fewer than three names (`/api/x`, also with a query): the
  NAS needs such a thing to ask about (`made_up_drive.py`), and what a shot asks beyond its list it routes itself. A full-page phone picture
  now and then has its lower rows blank: take it again.
- Lower the numbers in `LINES` (`test_svelte_rules.py`); they never go up. Lists by file name (`UNSEEN` in `test_last_look_eyes.py`, `owners` in `test_fixes_x9.py`) get the new name.
- Take your repair out once and see that its test fails.

## Traps met
- Svelte also drops a leading space inside an element (`<span> · x</span>`): keep it in the expression.
- Svelte drops a space beside `{#if}` and may split a text in two, which moves letters by a fraction of a pixel. Keep words and their space in one expression:
  `{name + (folder ? " " : "")}`.
- Names with `$` can't be imported: `one`, `maybe`, `all` from `dom.ts`.
- Nothing old may write into the page: no `innerHTML` in `#view`, no `outerHTML` on its rows. Old boxes over the page (`popMenu`, dialogs) are fine.
- The focus comes back to the button a box was opened from. If your page is drawn anew meanwhile, `twin` in `boxes.ts` has to know how to find the new one.
- `toLocaleDateString` for each of 5,000 rows took a quarter of a second: format through `fmtDate`. Measure with `tests/browser -s -m bench`, both builds side by side.
- `*.svelte.ts` can't be loaded by the tests that run old modules in Node: only `state.ts` and `router.ts` import one.
- The repository is public: made-up names in every test and picture.
