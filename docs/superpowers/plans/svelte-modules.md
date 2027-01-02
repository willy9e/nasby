# The web page, module by module (appendix of the move to Svelte)

The appendix of [the plan](2027-01-01-svelte.md). One section for every module in `app/web/src` and every add-on with a web part, read from the code at version 0.56.0 (nothing was run to make it). A stage's writer checks its modules against the code again before starting: this goes stale.

**Fields.** *stage*: when it moves ("stays": it stays plain TypeScript). *needs*: what it takes from other modules, with their stage; **LATER** marks markup or a call from a module that moves later. *gives*: what others take from it, HTML strings named as such. *at import*: listeners and observers set up when it loads. *writes outside*: where it writes into markup it didn't draw. *keeps*: what it holds, and its live regions. *apps*: what the released iPhone, iPad and Mac apps name. A field that is left out means none. "(box)" means a function that only opens its own box, which a moved page may call. `dom.ts` (icons, the empty state, the three dots, toasts, chips) is used almost everywhere; `ui/` has its twins from stage 1.

Without a section, because they hold types only and stay: `api-types.ts`, `prefs-types.ts`, `settings-types.ts` (generated), `leaflet-global.d.ts`.

## Classes beside data-act in app.css

Six rules in `static/app.css` picked elements by `data-act`. Each now names a class too, so that markup which no longer has `data-act` keeps its look by carrying the class. The old selectors stay until nothing draws them (stage 12).

| Class | Beside | The element | Drawn by | Moves in |
|---|---|---|---|---|
| `selbtn` | `[data-act=selecting]` (two rules: the row doesn't shrink; the photo count hides) | the "Select" button of a toolbar | `items.ts` (selBar's button) and the pages that use it | 3 |
| `pshuf` | `[data-act="muShufToggle"]` (hidden while a book plays) | the player's shuffle button | `music.ts` | 6 |
| `meact` | `.mepop button[data-act]` (two rules: a row of the account menu; 44px on touch) | every button in the account menu | `accounts-page.ts` (meMenu) | 9 |
| `rvall` | `#rvlist>[data-act="rvAll"]` (on a phone, at the right) | Review's "Select all" | `review.ts` | 7 |

## Stage 1

### app/web/src/apps.ts
- stage: 1
- what: #/apps page. 88 lines.
- needs: squidWait HTML (squid.ts; stays; used at 75: no ui/ part named for it). pref (prefs) is data.
- gives: viewApps (router.ts, 9).
- at import: none (squid.ts, imported, defines <nas-squid>).
- writes outside: none (#applog and button text are own, 68-87).
- actions: appsRefresh, appRestart, appLogs, appLogClose (none elsewhere).
- keeps: S.apps. No storage, no live region except squid's role=status.
- apps: .card (53-56).
- hard: log polled 30 s into its own node (79-85); the two setTimeout reloads (63, 71) redraw even after the page was left unless onPage stops them (viewApps calls onPage anew: guess that it pulls the person back nowhere but overwrites #view).

### app/web/src/tasks.ts
- stage: 1 ((page); the row 9. Split off and keep: tasksRowHTML, refreshTasks, last)
- what: page #/tasks and the sidebar's task row. 149 lines.
- needs: dom strings only (icon, stateChip, howFix, toast); runsIt logic.
- gives: tasksRowHTML (router 9), refreshTasks (main 9), viewTasks (router).
- at import: none (main.ts:90 runs refreshTasks every 8 s).
- writes outside: "#sftask".outerHTML and class busy (:25) into router's sidebar card.
- actions: taskAuto, taskPause, taskScan, taskBackup. Not emitted elsewhere.
- keeps: no storage; last, timer. Bar is role=img; no live region.
- apps: .card, .toolbar, #view.
- hard: a redraw every 4 s that keeps #wfix open and waits while a select has focus; fillBar measures the drawn width.

### app/web/src/trash.ts
- stage: 1 (pathText and trButtons go to plain .ts)
- what: page #/trash. 70 lines.
- needs: dom.emptyHTML/pageRow/icon (1); Options row (ui/PageHead, 1); pageOpts pop-up (prefs, 9, call).
- gives: viewTrash -> router; trButtons -> filemenu.ts:192 (3); pathText -> changes (2), status (5), text only.
- writes outside: trButtons sets disabled/text on every `[data-act=trRestoreSel|trDelSel]` in the document, including filemenu's `.popmenu` copy.
- actions: trPick (also in events.ts TICKS) trRestore trRestoreSel trDelSel trEmpty; filemenu.ts:192 selects `trDelSel`.
- keeps: `total`; S.trash, S.trashSel (row numbers, which the plan says must become ids). No live region.
- apps: `#view>*` only.
- hard: 5,000 rows; trButtons as plain .ts would still write into the component, so the new page must not call it.

## Stage 2

### app/web/src/analytics.ts
- stage: 2 (Split off to plain .ts: ago (used by recycle, safety, connections, router), pct, GROUP_SLOT, BACKUP_ICON)
- what: page #/analytics; also shared chart strings and ago/pct. 201 lines.
- needs: renderNav (router, 9) LATER (redraws the frame only); squidWait (squid; string, element stays); hiddenPart is data; dom strings.
- gives: vizCard, hbars, segbar, columns, lineChart, statusChip, wireViz: called only inside analytics.ts. home.ts/tasks.ts use the CSS class "segbar", not the function.
- writes outside: appends div#vtip to body (wireViz); main.ts:66 hides #vtip from outside.
- actions: anScan, vizTable. Neither emitted elsewhere. Emits core "open".
- keeps: no storage; polling, drawn, S.anPoll (the same field recycle.ts uses). No live regions.
- apps: .card, .toolbar, #view.
- hard: redraw only when the reply changed, so open tables and the chart under the pointer stay; pointer handlers set on nodes after drawing.

### app/web/src/changes.ts
- stage: 2 (holdRowHTML (home, 4) needs the string form until 4)
- what: page #/changes, plus the "on hold" banner and Home row. 51 lines.
- needs: pathText (trash, 1; plain .ts by then); emptyHTML/pageDots/pageLink/icon (dom); render (router, 9; redraw).
- gives: viewChanges (router, 9); holdRowHTML (home, 4); holdHTML (exported, used only here).
- actions: chFine chHold chFolder; change chDays chKind (called from events.ts change chain). chFine is emitted inside Home's card via holdRowHTML. Emits pageMenu.
- keeps: no storage; writes S.cfg.hold. No live regions.
- apps: .toolbar, .card.
- hard: chFine is pressed on Home (4) and on this page; S.cfg.hold needs the `cfg` counter.

### app/web/src/check.ts
- stage: 2
- what: page #/check. 86 lines.
- needs: dom.pageDots/pageLink/pageRow/stateChip/icon (1: PageHead, Menu, Chip, Icon).
- gives: viewCheck -> router.
- writes outside: none (paint replaces its own `.ckrow` by outerHTML, line 47).
- actions: ckAll ckOne ckCopy dbCompact; dbCompact arrives as a server link `act:dbCompact`, so the name stays a lookup.
- keeps: `d`, `running`, `stop` (last run stays on the page). Live: `#ckhead` role=status.
- apps: `.card`, `.toolbar`.
- hard: a running check continues while painting is skipped off-page.

### app/web/src/drive.ts
- stage: 2
- what: page #/drives/<key>. 71 lines.
- needs: dom strings; go is logic. Its button healthNow is an action in status.ts (5): stays a data-act.
- gives: viewDrive (router).
- actions: driveTest. Emits healthNow (status).
- keeps: module cur. SVG charts role=img; no live region.
- apps: .card, .toolbar, #view.
- hard: none. Note healthNow redraws only #/status or Settings, so this page does not refresh after it.

### app/web/src/offline.ts
- stage: 2 ((page). Split off plain .ts: offlineReady, startOffline, keep, keptButton, keepOffline* actions)
- what: #/offline page + keep-offline logic and service worker start. 93 lines.
- gives: viewOffline (router, 9); keep (timeline, viewer: 5); keptButton (filemenu 3, preview 4; writes a button's words); startOffline (main 9).
- at import: none (SW registered when main calls startOffline).
- writes outside: keptButton sets span text of a button drawn by filemenu/preview (63).
- actions: keepOffline, keepOfflineSel, offlineForget. Emitted by others: keepOffline (filemenu, preview), keepOfflineSel (albums, items).
- keeps: Cache "nasby-offline": /offline/list.json, /api/file/<id>, /api/thumb/<id>. No live region.
- apps: .card (78).
- hard: keptButton must become state in the button's owner at stages 3 and 4.

### app/web/src/recycle.ts
- stage: 2
- what: page #/recycle, ?folder&path. 81 lines.
- needs: dom strings (pageDots, pageLink, emptyHTML); ago (analytics, 2, logic).
- gives: viewRecycle (router).
- actions: rbScan. Not emitted elsewhere.
- keeps: no storage; S.anPoll (shared with analytics). No live regions.
- apps: .card, .toolbar, #view.
- hard: a poll while measuring keeps which <details> are open.

### app/web/src/scan.ts
- stage: 2
- what: page #/scan. 99 lines.
- needs: dom strings only; scanName/pref and toSignIn logic.
- gives: viewScan (router); scanUpload (events.ts change handler), scanRender, scanState (own).
- at import: none; scanDrag adds pointer/key listeners to its own svg.
- writes outside: none. From outside: events.ts:119-121 handles #scanCam, #scanPick, #scanName, #scanColor by id (must move with the page).
- actions: scanCam, scanPick, scanGo, scanRot, scanDel, scanSave. Not emitted elsewhere.
- keeps: no storage; S.scan (pages, name, look) survives leaving. No live regions.
- apps: .card, .toolbar, #view; file inputs with capture.
- hard: corner dragging writes SVG attributes directly.

## Stage 3

### app/web/src/browse.ts
- stage: 3 (Split off to plain .ts: pickFolder (box), uploadFiles, dropUpload, canManage, fs*/lock* actions)
- what: #/browse[/path] and locked-folder view; also upload, folder picker and all fs* file actions. 220 lines.
- needs: itemsHTML, layoutButtons (items, 3); folderMenu (filemenu, 3, data); atWork (items, toast); rerenderItems (events, 9, LATER); Options row (ui/PageHead, 1); closePreview, stillOpen (preview, 4, LATER, no markup); askPassword (security, 8, box).
- gives: viewBrowse, viewLocked (router.ts, 9); pickFolder (accounts-page 8, ask 5, phone 8, viewer 5, add-on assistants 10); canManage (add-ons docedit, household, recipes, rentals, travel, vehicles: 10); dropUpload, uploadFiles (own only).
- at import: document click closes .bmore[open] (63).
- writes outside: ondragover/ondragleave/ondrop and class "dropping" on #view (73-82; stays after leaving); closes any .bmore[open] (65; items' bar too); .toast on body (92).
- actions: layout, cd, searchHere, fsNewFolder, fsUpload, fsRenameItem, fsRenameFolder, fsMoveFolder, fsMoveSel, fsTrashItem, fsTrashSel, fsTrashFolder, lockFolder, unlockFolder, lockClose. Emitted by others: layout (items), cd (archive, filemenu), fsRename*/fsMoveFolder/fsTrashItem/fsTrashFolder/lockFolder/unlockFolder (filemenu), fsMoveSel (albums, filemenu, items, timeline), fsTrashSel (albums, items, timeline). It emits selecting, shareFolderHere, shareFolder, askHere, goImport, folderMenu, bsort (events change).
- keeps: ls "nasby.layout" (179); prefs browse.layout. S.results, S.browsePath, S.layout. No live region.
- apps: .toast.
- hard: fs* actions serve Photos, albums and the drawer through S.photosMoved/photosTrashed; upload outlives the page.

### app/web/src/filemenu.ts
- stage: 3 (fileMenu/folderMenu lists, menuKeys: plain .ts (plan: "data stays"))
- what: shared part: the file/folder menu and the page three-dots popup. 194 lines.
- needs: rerenderItems (events, 9, LATER); updateBulk (items, 3); keptButton (offline, 2); trButtons (trash, 1).
- gives: menuHTML, menuRow (viewer, 5); fileRows (albums 5, preview 4, timeline 5); folderRows (own); popMenu (albums, timeline: 5; pageMenu action for every page until 12); menuKeys (preview, 4). fileMenu/folderMenu are data (albums, preview, timeline, viewer, browse).
- at import: document contextmenu (173) on .it/.hfile/.folder with :scope>.fmenu (browse, search, home).
- writes outside: appends .popmenu to body (123), removes any .popmenu (119); reads #tabbar (125); writes .popmenu [data-act=selecting] span (191) from another page's template; trButtons writes trash's buttons (192); keptButton writes a span in the menu (153).
- actions: fileMenu, folderMenu, pageMenu. Emitted by others: fileMenu (items, home), folderMenu (browse), pageMenu (dom.pageDots: every page). fileRows emits shareItem, albumAddOne, keepOffline, fsRenameItem, fsMoveSel, open, cd, markSensitive, vision, searchable, fsTrashItem.
- keeps: module state shut. No storage; role=menu, no live region.
- apps: none (#tabbar is only read).
- hard: rows are strings of data-act pressed by events.ts; pageMenu copies a <template> as a string (drops Svelte handlers).

### app/web/src/items.ts
- stage: 3 (Plain .ts: money, nFiles, atWork, bulkEdit; chooseCategory is a box)
- what: shared part: rows/cards/thumbnails, growing list, selection bar, bulk boxes. 238 lines.
- needs: rerenderItems (events, 9, LATER).
- gives: extBadge (preview 4); thumbHTML (deadlines 5, home 4, review 7, search 3, add-ons household, rentals, resumes 10); dueChip (deadlines, home, preview); chipsHTML, where, tnHTML (own); itemHTML (preview 4); growingHTML (library 6); itemsHTML, layoutButtons (browse, search 3; events 9); selBar (albums, timeline 5); updateBulk (filemenu, preview, router 9); atWork (browse, rename, status, viewer); money is plain text (ask, preview, deadlines, add-ons binder, business, household, rentals, shipping, subscriptions, taxes, vehicles). Latest caller: 10.
- at import: capture "error" listener on document, every img[data-fallback] (22-28); IntersectionObserver (114); MutationObserver on <html> for .growmark (125-126).
- writes outside: img.outerHTML in anyone's markup (26); data-w and insertAdjacentHTML before any .growmark (121, 125: library, add-ons); .bulkbar on body, shared with albums/timeline (173-179, 206-207); toggles .sel on the closest .it of whatever drew it (231); reads #pv class (85); toast on body (205).
- actions: pick, selecting, selAll, selClear, bulkAddTag, bulkRmTag, bulkCat. Emitted by others: selecting (browse, search), pick (events.ts also calls A.pick). selBar emits fsMoveSel, albumAddSel, keepOfflineSel, shareSel, fsTrashSel, bulkRename, pdSel, and data-sel.
- keeps: module LATER, laterN, busy. No storage. Live: .bulkbar strong role=status (177), made with its text on every redraw.
- apps: .bulkbar, .toast.
- hard: thumbHTML/dueChip strings needed until 10; three global watchers must stay until the last string list is gone. .bulkbar's count region must become a lasting node. Writer that was not on the plan's first list: line 231 ticks any row. thumbHTML and money keep string forms until 10.

### app/web/src/rename.ts
- stage: 3
- what: overlay: rename many files. 65 lines.
- needs: atWork, nFiles (items, 3; atWork draws a toast and updates .bulkbar); render (router, 9).
- gives: openRename (palette, 9). RENAME_PRESETS exported, unused outside.
- writes outside: appends .modal-bg to body only.
- actions: bulkRename (emitted by items' selection bar). Emits closeModal.
- keeps: ls renamePattern. No live regions.
- hard: palette (old until 9) must still be able to open the new dialog.

### app/web/src/search.ts
- stage: 3 ((page); the box's suggestions 9. ensureFolderList (rentals, automations, immich-import, review), megabytes, usualSort/Mode, toggleCsv split to plain .ts)
- what: page #/search, filter drawer, suggestions under the top search box. 265 lines.
- needs: itemsHTML, layoutButtons, thumbHTML (items, 3); nasTile, photoTile (photos, 5) LATER; Options row (ui/PageHead, 1); squidWait (squid, no stage).
- gives: viewSearch (router, 9); closeSuggest (events, 9); closeFacets (events, router, 9); ensureFolderList (rentals, 10; immich-import, 11).
- at import: 114 input, 119 focus, 120 keydown on #q; 129 document click (close suggestions).
- writes outside: appends #sugbox to #qform; sets #q.value; datalist #folderlist and .drawer-bg onto body; runSaved removes .modal-bg (events'/router's); detect writes #detectMsg and [data-k=immich_*] boxes in Settings.
- actions: clearRecent detect more exactSearch facet year rmFilter clearFilters toggleFacets runSaved; change sort/mode/fin in events. By others: detect (settings svcStep), toggleFacets (index.html), runSaved (router sidebar, events More). Emits selecting, saveSearch, saveSmart, open.
- keeps: ls recentSearches; module `whose`, sugT/sugSeq/sugIdx. #sugbox role=listbox; no live region.
- apps: .facets, .toolbar.
- hard: old suggestions (9) need thumbHTML's string form after items moves (3); page state is shared S (params, results, layout).

## Stage 4

### app/web/src/archive.ts
- stage: 4
- what: shared part of the details drawer (look inside / unpack). 274 lines.
- needs: dom.icon (1); preview.stillOpen (4, logic); router.render (call).
- gives: archiveButtons, archiveDrawn, archiveClosed, isArchive -> preview (4). isArchive is logic.
- writes outside: fills `#pvarc` drawn by preview.ts:101 and sets box.onchange/oninput/onsubmit on it; holdUnpack disables `#pv [data-act=arcUnpack]` (button inside preview's action row); appends a download `<a>` to body (line 148).
- actions: arcLook arcUnpack arcFile arcSave arcCloseView arcCancel; all in its own markup (arcLook/arcUnpack placed in preview's row by archiveButtons). Emits core `cd`.
- keeps: `cur` (open archive, password only here), `jobs` (unpackings polled after the drawer or page is left; toast/redraw when done). Live: `#arcjobtext` aria-live=polite; `#arcpwerr` role=alert; "Looking inside…" role=status is created with its text (not a standing region).
- hard: job polling outlives the component, so it stays in plain .ts; password lifetime tied to the drawer.

### app/web/src/details.ts
- stage: 4 (takenOf spotOf starsOf coords ageAt placeName editable change setStars are logic for plain .ts)
- what: overlay (date, place, rating boxes), star row, photo-detail logic. 310 lines.
- needs: loadMapLib, streetTiles (photos, 5) LATER (map); counted (marks, 4; text); toast/undoToast/icon (dom).
- gives: starRow -> HTML (filters, 4; viewer, 5); dateBox/placeBox (albums, timeline, viewer, 5); ratingBox (albums, timeline, 5); setStars (viewer, 5).
- at import: none (popstate listener only while a box is open).
- writes outside: appends .modal-bg.edbg to body; Leaflet draws into .edmap. Nothing in others' markup.
- actions: no data-act (data-m/data-v/data-step/data-way handlers of its own).
- keeps: localStorage "nasby-places"; module `names` cache, `busy` set. .edwhy role=alert; .edsub aria-live (no ids).
- apps: none of the named ones (modal inputs under the 16px rule).
- hard: Leaflet map and HTML divIcon inside a dialog; starRow string lives on until viewer (5).

### app/web/src/filters.ts
- stage: 4 (in the plan; only photos.ts and timeline.ts (5) use it. NONE, filtersFrom, filtering, filterParams, canFilter: plain .ts)
- what: overlay: Photos' filter box and chips. 79 lines.
- needs: starRow HTML (details, 4).
- gives: filterChips (HTML string), filterBox (draws box): timeline.ts, 5.
- at import: none (popstate listener only while open, 49).
- writes outside: appends .modal-bg.fbg to body (76). Chips are placed by timeline.
- actions: none (own data-tl="unfilter", data-k; events.ts closes it on Escape).
- keeps: module Map called (place names). Live: p role=status (63), no id, made with its text.
- hard: redraw keeps focus by dataset (53, 65).

### app/web/src/home.ts
- stage: 4 (homeCard's string form stays exported (add-ons))
- what: page #/home. 116 lines.
- needs: dom.icon (1); changes.holdRowHTML (2); items.thumbHTML/dueChip (3); safety.integrityHomeRow (4); deadlines.dueAct (plain logic before 4); addons.addonHome (10) LATER (ui/OldHtml); router.render (call).
- gives: homeCard -> add-ons business, rentals, shipping, subscriptions, vehicles (10); viewHome -> router.
- writes outside: `#hello`/menu through renderNav (line 78); S.byId filled for the drawer.
- actions: homeSkipLocked homeGroup; own markup only. Emits `open`, `fileMenu` (filemenu, 3), `pageOpts` (prefs, 9).
- keeps: writes S.pending, S.rv. `.segbar` role=img. No storage.
- apps: `#view>*` only.
- hard: mixes strings from five modules, two from later stages. homeCard keeps its string form until 10.

### app/web/src/preview.ts
- stage: 4
- what: overlay: the file details drawer in #pv (?open=). 283 lines.
- needs: fileMenu, fileRows, menuKeys (filemenu, 3); dueChip, extBadge, itemHTML, money, updateBulk (items, 3); keptButton (offline, 2); archiveButtons, archiveDrawn, archiveClosed (archive, 4); versionsHTML, damagedHTML (safety, 4); partsHTML (shots, 4); LATER: facesInPhoto (people, 5, HTML), remindersHTML (automations, 5, HTML), cameraRows, detailRows (photos, 5, HTML), markInChat (ask, 5, data), inPlace, openPlayer (player, 6, UI), addonDrawer (addons, 10, HTML), rerenderItems (events, 9).
- gives: openPreview (form 6, palette 9, router 9, safety); closePreview (browse, events, main, pdf, add-on household 10); stillOpen (archive, automations, browse, safety, household); showMarked (viewer, 5); saveItem (own).
- writes outside: #pv innerHTML, class open, aria-hidden, onclick (index.html aside; 93, 142, 151, 257); .pgrid a in Photos/albums remove and classes (224-226); #results .it outerHTML (227, 241); .it.on in #results and class pvdock on <html> (249-254). Own slots filled late: #pvrem, #pvform, #pvfaces (156-160).
- actions: pvTab, pvPlay, pdfSkip, searchable, restoreOrig, markSensitive, open, rmTag. Emitted by others: searchable, markSensitive (filemenu), open (nearly every list, page and add-on). It emits closePv, arcLook/arcUnpack (via archive), shareItem, pdOpen.
- keeps: module asked, coming, video, lastTab (tab survives closing); S.current. No storage. Live: .pvsay role=status (69), in the markup before its text.
- apps: .pv (#pv; ".pv:not(.open)").
- hard: most LATER needs of any module here; typed tag kept by hand (59, 171); video driven by player. Five slots are filled by later stages, each through ui/OldHtml until then: faces and camera rows (5), reminders (5), the video player (6), add-ons' parts (10). From 4, people.ts, automations.ts and showMarked stop writing into the drawer or into others' tiles and call instead. closePreview and stillOpen stay exported.

### app/web/src/safety.ts
- stage: 4 (three things: earlier versions in the drawer 4 (and integrityHomeRow with Home), the card on Status 5, the part of Settings 8)
- what: shared parts: bit-rot card (Status), Home row, versions and damage notes (drawer), a Settings -> Backups part. 89 lines.
- needs: V, yesNo HTML (settings, 8, LATER, only safetyHTML); openPreview, stillOpen (preview, 4); ago (analytics, 2, text).
- gives: integrityCard (status, 5); integrityHomeRow (home, 4); versionsHTML, damagedHTML (preview, 4); safetyHTML (settings, 8).
- writes outside: #pvver innerHTML (preview's, 66); #intgcard outerHTML on Status (88).
- actions: verShow, verRestore, intgRestore, intgAccept (none elsewhere). Emits open.
- keeps: nothing. No live region.
- apps: .card.
- hard: one file serves three stages.

## Stage 5

### app/web/src/albums.ts
- stage: 5 (Box openers addToAlbum, saveSmart, shareFolder (used by viewer, search, browse actions) could be plain .ts)
- what: #/albums, #/albums/<id>, #/shared pages, plus add-to-album and share-with-people boxes. 347 lines.
- needs: fileMenu, fileRows (filemenu, 3, HTML), popMenu (3, box); selBar (items, 3); dateBox, placeBox, ratingBox (details, 4, box); shareDialog (security, 8, box, LATER(box)); openViewer, backTo (viewer, 5); setMarks (marks, 4, toast).
- gives: viewAlbums, viewShared (router.ts, 9); addToAlbum (viewer.ts, 5); saveSmart (own action, button drawn by search.ts); shareFolder (own action shareFolderHere).
- at import: document contextmenu on [data-act=albumOpen] (155).
- writes outside: removes .bulkbar (122) and .bmore[open] attribute (183), both items.selBar's; temporary <a> on body (149); removes own .pgrid tile / album card (215, 337); appends boxes to body.
- actions: albumNew, albumNewSmart, albumOpen, albumDate, albumPlace, albumRating, albumPick, albumSelect, albumRemove, albumMore, albumRename, albumDelete, albumShare, albumAddOne, albumAddSel, saveSmart, shareFolderHere, unshareFolder. Emitted by others: albumAddOne (filemenu), albumAddSel (items, timeline), saveSmart (search), shareFolderHere (browse, filemenu); events.ts lists albumPick as a tick.
- keeps: module state A {page, shown, users}; S.sel, S.selecting, S.byId. No storage. No live region of its own.
- apps: none (toolbar has no named selector; .bulkbar is items').
- hard: viewer edits/removes tiles under the page (212-216); scroll kept by hand (151, 172-174).

### app/web/src/ask.ts
- stage: 5 (restoreChat, markInChat and the chat store (main.ts, preview.ts) split into .ts)
- what: page #/ask. 210 lines.
- needs: dom.emptyHTML/icon (1); browse.pickFolder (3, own box); photos.nasTile (5, same stage).
- gives: viewAsk -> router; sendAsk -> palette (9, call, draws into `#chatlog`); actionHTML/fmtAnswer/totalsHTML/renderChat are exported but used only here. markInChat -> preview (4).
- at import: `S.chat = []` (line 12) only.
- writes outside: window.scrollTo to the foot (line 136).
- actions: askEx askApply askCancel askUndo askClear askAll askPick askHere; askHere is emitted by browse.ts:56 and filemenu.ts:101. Emits core `open`.
- keeps: sessionStorage `nasby.chat`; S.chat, S.askFolder, S.askVisited, S.asking, `whose`, `working`. No live region (streamed answers are not announced).
- apps: `.askbar`.
- hard: streaming redraws the whole log; answer text must be parsed into pieces (plan).

### app/web/src/automations.ts
- stage: 5 (remindersHTML/rmAdd/rmDrop/showReminders serve preview (4): split off, or keep the string form 4->5)
- what: page #/automations, two dialogs, reminders block for the file drawer. 108 lines.
- needs: ensureFolderList (search, 3; appends datalist to body); stillOpen (preview, 4; boolean); icon (dom).
- gives: viewAutomations (router, 9); remindersHTML -> HTML (preview.ts:156, stage 4).
- writes outside: showReminders line 87 sets #pvrem innerHTML (preview's drawer, Svelte from 4). Dialogs appended to body.
- actions: auNew auIdea auEdit auToggle auDel auRun rmAdd rmDrop. Own HTML only, but rm* is shown inside preview's drawer. Emits open, closeModal.
- keeps: no storage; module `list`. No live regions.
- apps: .toolbar, .card.
- hard: drawer moves before this page; the rule form's live match count guards against stale answers. Its write into the drawer (#pvrem) ends in stage 4, by a call; the reminders block is a drawer slot until 5.

### app/web/src/deadlines.ts
- stage: 5 (dueAct and dlRow keep string forms (home 4, add-on rentals 10))
- what: #/deadlines page (list + calendar). 104 lines.
- needs: thumbHTML, dueChip (items, 3, HTML); money (3, text).
- gives: dueAct (home.ts, 4: EARLIER than this move, fine), dlRow (add-on rentals/properties.ts, 10), calendarHTML (own), viewDeadlines (router, 9).
- at import: document change on input[data-lead] (82).
- writes outside: none (#calbox own, 102).
- actions: calNav (none elsewhere). Emits open, goto, ddays (events), calSub (handled by connections.ts:138, stage 8: the data-act stays until then).
- keeps: S.cal (month survives leaving), S.calEvents, S.byId. No live region.
- apps: none of mine.
- hard: dlRow must exist as a string until stage 10. dueAct becomes plain logic; dlRow keeps its string form until 10.

### app/web/src/people.ts
- stage: 5 (facesInPhoto is needed at 4 (preview))
- what: page #/people, #/people/<id>; plus "In this photo" in the drawer. 138 lines.
- needs: dom.emptyHTML/pageDots/pageLink/icon (1); photos.nasTile (5); viewer.openViewer/backTo (5).
- gives: viewPeople -> router; facesInPhoto(id) -> preview.ts:160 (stage 4, before this module: old-HTML double).
- writes outside: faceName replaces `.pvfaces` by outerHTML (133) and faceWrong removes `.facechip`, both inside preview's `#pvfaces` (a stage-4 component); rewrites data-act on nasTile's links (63). Inbound: preview.showMarked (preview.ts:219-227) sets classes/removes `.pgrid a` on this page.
- actions: personOpen personName personMerge personHide personMore faceName faceWrong; face* live in the drawer.
- keeps: `P` (list, page, shown). No storage.
- apps: `.card`.
- hard: drawer part and page in one module, needed at two stages. Its writes into the drawer (#pvfaces) end in stage 4, by a call.

### app/web/src/photos.ts
- stage: 5 (Split into .ts: loadMapLib, streetTiles (details, 4), detailRows, cameraRows (preview, 4), livePlay/liveStop, tileSize)
- what: pages #/photos, #/videos, #/map; shared tiles, live-photo motion, detail rows. 279 lines.
- needs: dom.icon (1); Options row (ui/PageHead, 1); squid.squidWait; timeline.showTimeline/photoBox (5); viewer.openViewer/backTo (5); router.renderNav (9).
- gives: nasTile -> ask (5), people (5), search (3); photoTile -> search (3) (plan: OldHtml until 5); detailRows/cameraRows -> preview.ts:134 (4); photoInfo inside photoTile; viewPhotos/viewMap -> router.
- at import: capture click on `.sens` (46); liveEvents IIFE (213-234): mouseover, mouseout, pointerdown/up/cancel, capture click, contextmenu on document.
- writes outside: `.sens` -> `.unsens` class on any module's tile; livePlay appends `<video>` and adds `liveon` to tiles of items, timeline, ask, people, albums (188-210); pictureNote inserts `#picnote` before timeline's `#pbody` (41); photoBox changes the top search box (22); `--ptile` on documentElement (171); head link/script for Leaflet.
- actions: picOn picNo lightbox mapPhoto; lightbox is also on tiles drawn by search (through photoTile). Map pop-ups emit `open`. events.ts handles `ptile` input.
- keeps: localStorage `nasby.picno`, `nasby.ptile`; S.photoList; S.cleanup (map.remove). squidWait role=status.
- apps: `#view>*` only.
- hard: global listeners mutate component tiles from stage 3 on; Leaflet takes strings and owns `#map`.

### app/web/src/similar.ts
- stage: 5 (moves with Photos: its listeners add classes and video to these tiles)
- what: page #/similar. 78 lines.
- needs: no markup imports (asShown/thumbAt are data). Behaviour by class from photos.ts (same stage): its document listeners on .sens (swaps the class to .unsens) and .islive (plays a video into it).
- gives: viewSimilar (router, 9).
- writes outside: none (simNext appends into view(), its own).
- actions: simPick simKeep simSkip. None by others. Emits open.
- keeps: no storage; module simNow, simLeft; S.sim. No live regions.
- apps: .toolbar, .card.
- hard: cards are removed and edited by hand; photos' listeners change classes and children of its tiles.

### app/web/src/status.ts
- stage: 5 (History and Status are one file: it is split and both move in 5; backupCard and drivesCard 8)
- what: pages #/status and #/history (two pages in one file) plus backup/drive/inbox cards. 227 lines.
- needs: History: atWork, nFiles (items, 3); pathText (plain .ts from 1). Status: integrityCard (safety, its Status card, 5); poolsCard (storage, 8) LATER; backupsReload (settings, 8; call) LATER; renderNav, renderSideFoot (router, 9; calls); Options row (ui/PageHead, 1); dom strings.
- gives: backupCard, drivesCard (status; settings 8); intakeCard (own); viewHistory, viewStatus (router).
- at import: none (statusTimer at runtime).
- writes outside: S.pending then renderNav; through backupsReload it redraws Settings' backups section.
- actions: searchableAll, mailCheck, reprocess, verifyNow, healthNow (emitted by drive.ts:62; also on Settings via the cards), backupNow (cards on Settings), undoBatch, undo, historyOlder. Emits scan (events.ts), open.
- keeps: no storage; past (History rows), known (last answers per card), statusTimer. No live regions.
- apps: .card, .toolbar, #view.
- hard: card strings are patched by regex (aged() inserts before the last </div>); actions shared with Settings redraw whichever page is open.

### app/web/src/timeline.ts
- stage: 5 (Layout/loading/anchoring to timeline-engine.ts (plan))
- what: the Photos grid for #/photos and #/videos (called by photos.ts), and the top search box on Photos. 892 lines.
- needs: fileMenu, fileRows, popMenu (filemenu, 3); selBar (items, 3); filterBox, filterChips (filters, 4); dateBox, placeBox, ratingBox (details, 4, box); openViewer, slideshow (viewer, 5); shareDialog (security, 8, box); Options row (ui/PageHead, 1); squidWait (squid, stays); keep (offline); setMarks (marks, 4, toast).
- gives: showTimeline (photos.ts, 5); photoBox (photos, router 9); photoSubmit (events.ts 9).
- at import: #q focus, input, keydown listeners (884-890; needs index.html's #q); document click and focusin close .find (891-892). The box-at-top part (851-892) belongs with search box, stage 9.
- writes outside: #q dataset, aria-label, placeholder, maxLength, value (856-862); appends .find to #qform (882); removes .bulkbar (82, 746); temporary <a> on body (471); sets S.cleanup, S.photosTrashed, S.photosMoved; document click on .popmenu [data-tl] (682). Reads .top height, html.viewing.
- actions: no actions object. data-act ptile (own 728 and events.ts); data-tl own; selBar's data-act albumAddSel, fsMoveSel, fsTrashSel.
- keeps: ls "nasby.ptile" read; S.sel; module now. Live: .tlfail role=alert (238), made with its text; squid role=status; rail role=slider.
- apps: none of its own (.bulkbar is items').
- hard: hand-virtualised rows with scroll anchoring; popup rows lie outside the component.

### app/web/src/viewer.ts
- stage: 5
- what: overlay: photo and video viewer. 773 lines.
- needs: addToAlbum (albums, 5); pickFolder (browse, 3); starRow, setStars, dateBox, placeBox (details, 4); atWork (items, 3); fileMenu/menuHTML/menuRow (filemenu, 3); keep (offline, 2); setMarks (marks, 4); inPlace (player, 6) LATER (drives a <video> the viewer passes in; appends <track>, no page markup); showMarked (preview, 4); shareDialog (security, 8) LATER; partsHTML (shots, 4); render, mayOpen logic; undoToast, toast (dom).
- gives: openViewer (albums, photos, people, timeline: 5), slideshow (timeline 5), backTo (albums, photos, people: 5).
- at import: none; per opening: window keydown capture, popstate, hashchange, ResizeObserver, history.scrollRestoration and pushState.
- writes outside: appends .vw and .vwsay to body; class viewing on <html>; backTo focuses/scrolls the caller's tile. From outside: boxes.ts gives .vw focus handling; dom.ts:97 removes .vwsay.
- actions: none (own data-v clicks, not data-act). Handles its own key map.
- keeps: localStorage nasby.vinfo; module "open". Live: .vwzoom aria-live=polite, .vwnote role=status, .vwsay role=status (made with its text), face marking p role=alert (set on failure). No ids.
- apps: none of WebPage.swift's names.
- hard: about 700 lines in one closure: gestures, zoom, history entry, strip reuse and focus restoring, all by hand on nodes.

## Stage 6

### app/web/src/form.ts
- stage: 6 (chipsHTML keeps a string form until pdf.ts moves (also 6); guess: plain .ts)
- what: #/form/<id> page + save box. 225 lines.
- needs: signature (pdf, 6, box); Options row (ui/PageHead, 1); openPreview (preview, 4).
- gives: viewForm (router, 9); chipsHTML (pdf.ts, 6).
- at import: none (ResizeObserver made on draw, 126; window pointer listeners during a drag, 166).
- writes outside: appends box to body (182); clicks .optbtn outside itself (191).
- actions: fmView, fmMine, fmSign, fmSignAt, formSave (none elsewhere).
- keeps: module drafts Map (answers survive leaving), D, list, last, placing, watch. No storage, no live region.
- apps: .fmbar, .card.
- hard: direct style writes while dragging signatures. Existing fault (from code, not run): 191 looks for .optbtn, but optsButton draws .pdots (dom.ts:261), so "Use my details" with no details says a box opened and opens none.

### app/web/src/library.ts
- stage: 6
- what: pages #/library, #/library/<tab>?q&sort&genre, #/library/<tab>/<id>. 199 lines.
- needs: growingHTML (items, 3); openPlayer (player, 6); openReader (reader, 6); playQueue/playOn (music, 6); Options row (ui/PageHead, 1); pageSearch (frame #q); dom strings.
- gives: viewLibrary (router); playVideo (own actions only).
- writes outside: frame #q via pageSearch; window.scrollTo; coverImg has inline onerror that edits its parent; items.ts:129 growing list observes the grid.
- actions: libPlay, libListen, libRead, libGo, libSeen, libSeenOne, libSeenSeason, libRandom, libForget (no emitter found anywhere: looks dead). Emits core "open".
- keeps: no storage; one, going, left (list position for Back), random. No live regions.
- apps: .card, .toolbar, #view.
- hard: Back restores how far the growing grid was drawn and scrolled; player/reader callbacks call render() again.

### app/web/src/music.ts
- stage: 6 (Split off to plain .ts: shuffled, hms (library), isLong, LONG_GENRES, savePos/marked/playOn logic)
- what: page #/music?tab|album|artist|playlist, and the player bar #player that outlives pages. 285 lines.
- needs: Options row (ui/PageHead, 1); refreshPending (main, 9) LATER (frame badge); dom strings (pageRow, pageSearch, emptyHTML). Events' A is logic.
- gives: playQueue, playOn, marked, hms (library 6); playBtns, albumCards, continueHTML, coverHTML, tracksHTML, muTabs, muEmpty, pickPlaylist (own only); viewMusic (router).
- at import: none (audio, select and mediaSession handlers are added at first playQueue).
- writes outside: appends #player and .modal-bg to body; body.classList hasplayer; ".mutracks tr" class "on" (:171). From outside: player.ts:101 pauses #player audio; items.ts:25 global error listener replaces its img[data-fallback] by outerHTML.
- actions: muPlay, muNext, muShuffle, muShufToggle, muResume, plAdd, plPick, plNew, plRename, plDelete, plMove, plRemove, muPrev, muSkip, muClose, muOrganize. None emitted elsewhere.
- keeps: localStorage nasby.bookrate; S.player, S.muList, S.muPl, S.muCont, S.plPending. No live regions.
- apps: .card, .toolbar, #view.
- hard: the player's state machine (place kept, books, sleep timer) is tied to its DOM; app.css hides .player.book [data-act="muShufToggle"] (line 1080).

### app/web/src/pdf.ts
- stage: 6 (textPic and signature (form.ts) move or stay with it)
- what: page #/pdf/<ids> plus boxes (signature, type, mark page, pick file, name). 232 lines.
- needs: dom.icon (1); preview.closePreview (4, call); form.chipsHTML (6, same).
- gives: viewPdf -> router; signature() opens a box -> form (6); textPic is logic.
- writes outside: appends `.toast` "Saving…" and five `.modal-bg` boxes to body (78-204); scrollTo.
- actions: pdOpen pdSel pdAdd pdAll pdTurn pdDrop pdMove pdMark pdTake pdSave pdReplace pdSplit; pdOpen emitted by preview.ts:98, pdSel by items.ts:189 (selection bar). Emits nothing of others.
- keeps: localStorage `nasby.sign` (ls "sign"); `files pages sel changed opened` keep unsaved edits across leaving and coming back.
- apps: `.toast`, `.toolbar`.
- hard: pointer drawing and drag reorder write style directly; unsaved state must outlive the component.

### app/web/src/player.ts
- stage: 6 (inPlace and playsHere (preview 4, viewer 5) stay plain .ts)
- what: overlay video player (`#vp`), plus in-place playback on a given `<video>`. 261 lines.
- needs: dom.icon (1). `<nas-squid>` custom element (squid.ts).
- gives: openPlayer -> library (6), preview (4, opens own overlay); inPlace -> preview (4), viewer (5); closePlayer, seekTo internal.
- at import: addEventListener pagehide (260) and hashchange (261). Per use: capture keydown while open, pagehide per inPlace.
- writes outside: pauses `#player audio` (music's element, line 101); inPlace sets src, preload, on* handlers on a video drawn by preview/viewer; body class `playing`; head script for hls.
- actions: none (pvPlay is preview's).
- keeps: localStorage `nasby.vheight`; `P`, `hide`. Live: `.vpspin` role=status (no id); `#vp` role=dialog.
- hard: hls.js and beat timers; the caller's component must not re-set the video's src.

### app/web/src/reader.ts
- stage: 6 ((`readable` is logic))
- what: overlay #rd (EPUB, comics, PDF). 91 lines.
- needs: icon (dom).
- gives: openReader (library, 6).
- at import: line 91 window "hashchange" closes the reader.
- writes outside: appends #rd to body, body.classList "playing"; keydown(capture) while open.
- actions: none (ids #rdx #rdn #rdp ... with onclick).
- keeps: ls rdsize, rdlook, rdrtl, rdwide; module `R`; saves progress to server. #rd role=dialog; no live region.
- hard: styles and scrolls an iframe document from outside, polls it.

## Stage 7

### app/web/src/cleanup.ts
- stage: 7 (moves with Review: comparing() rewrites its button)
- what: page #/cleanup. 55 lines.
- needs: comparing (review, same stage); Options row (ui/PageHead, 1); pageLink/emptyHTML/icon (dom).
- gives: viewCleanup (router, 9).
- at import: line 38 document "change" listener on [data-act=cuPick]/[data-act=cuGroup] (writes #cubar, #cusum, the boxes).
- writes outside: none (document-wide selectors, own markup). The listener must go with the move.
- actions: cuTrash (+cuPick, cuGroup through its own listener). None by others. Emits open, pageMenu.
- keeps: no storage; module `plan`, `picked`. No live regions.
- apps: .toolbar, .card (.cubar.card).
- hard: comparing() from unmoved review writes into this page's button.

### app/web/src/review.ts
- stage: 7 (rvKeyLabel (home, 4) and comparing (cleanup, 2) split into .ts first)
- what: pages #/review, #/dupes, #/rules; rule box. 678 lines.
- needs: dom.emptyHTML/icon/pageSearch (1); items.thumbHTML (3); search.ensureFolderList (3, writes datalist `#folderlist`); router.renderNav (9).
- gives: viewReview -> router, events; viewDupes, viewRules -> router; rvhBar -> events; rvKeyLabel -> home (text); comparing(el) -> cleanup.ts:51 (stage 2, writes the button's text and disabled). ruleForm is not used elsewhere.
- at import: document input for `.rvto` (153), change for `.rvck` (166), capture toggle for `.rvfilt` (171). First view adds a media-query listener (229).
- writes outside: pageSearch takes over the top box `#q` (42, 246); `#folderlist` on body; appends the rule box to body (513). Inbound: events.ts:111-118 and 139-142 handle rv* selects and set `.rvck` checked. Own outerHTML/insertAdjacentHTML at 359, 439, 453.
- actions: rvAll rvTab rvhMore rvhUndoSel rvhUndoAll rvUndo rvShow rvToList rvGroup rvFound rvEverything rvOne rvRule rvMakeRule rvLearnNo rvView rvViewSave rvViewDel rvBulk fpKeep dupResolve dupAuto ruleEdit ruleToggle ruleDel addExclude (no emitter found); events.ts: rvBy rvSure rvKind rvSrc rvhStatus rvhPick rvhAll. None emitted by other modules. Emits `ruleApply` (main, 9), `open`.
- keeps: rvAsked rvShown rvStarted rvDrawn rvCounts rvPlaces rvFiltOpen dupNow pairsSoon; S.rv, S.rvh, S.rvViews, S.dupes, S.rules. Live: `#rvseln` aria-live=polite (drawn with the page, text changes).
- apps: `.card`, `.toolbar`.
- hard: rows are removed and counts patched by hand so nothing moves under the mouse; typed places kept outside the DOM.

## Stage 8

### app/web/src/accounts-page.ts
- stage: 8 (the account button and its menu (drawMe, closeMe, meMenu, their listeners) 9)
- what: #/me page; Settings -> Accounts and one person (#/settings/accounts[?person=]); plus the top-bar account button and its menu (frame). 334 lines.
- needs: pickFolder (browse, 3, box); wireDrag (menu-settings, 8); WZ.menu, WZ.uiopts HTML (settings, 8); signinRow, signinSection HTML, connectBox, setupBox, turnOff (signin-service, 8); askPassword, showCodes (security, 8, box); passkeysHTML (security, 8, HTML); themeMenu by data-act (appearance, 8). None LATER.
- gives: youHTML, accountsHTML, personHTML, wirePerson, signinArrived, loadMine, loadPerson (settings.ts, 8); viewMe, drawMe (router.ts, 9); closeMe (main.ts, 9).
- at import: document click (142) and capture keydown Escape (143): close .mepop.
- writes outside: #meBtn (index.html) text/innerHTML, title, aria-label, class, aria-expanded (120-122, 127, 140); appends .mepop to .top-actions (index.html, 140); outerHTML of #youbox/#acctbox (98, 107, 114), drawn inside Settings' string.
- actions: meMenu (also index.html #meBtn), meEdit, mePw, me2fa, me2faCodes, me2faOff, meConnect, meDisconnect, svcSetup, svcOff, svcRetry, meKeys, meSignins, meEnd, acLevel, acAll, acSome, acDrop, acPick, acSave, acName, acPw, acOut, ac2fa, acOff, acDelete. Emitted by others: meConnect, meDisconnect, svcSetup, svcOff, svcRetry (signin-service.ts). It emits signOut, themeMenu, closeModal.
- keeps: module state mine, draft, was, person, signins, sens (an unsaved draft survives leaving). S.pk, S.accts. No storage. Live: #acErr role=alert (218), box .err role=alert (148).
- apps: #youbox, .acrow, data-act="mePw" and "meKeys" (55-60; must stay), .card.
- hard: outerHTML redraws with focus put back by hand (233-237); ask() is a dialog of its own for ui/Dialog.

### app/web/src/addons-page.ts
- stage: 8
- what: #/addons page, Settings part and setup step. 60 lines.
- gives: viewAddons (router.ts, 9), addonsHTML (settings.ts, 8), loadAddonsList (settings.ts).
- at import: a ResizeObserver is made (33); observes .xdesc only after addonsHTML (rAF, 20, 37).
- writes outside: #xbox innerHTML (39; inside own page; inside Settings only if it has #xbox, not checked); document-wide .xdesc query (37).
- actions: xAdd, xRemove, xMore, xRetry (none elsewhere).
- keeps: S.xs. No storage, no live region.
- apps: .card (22-24).
- hard: -

### app/web/src/appearance.ts
- stage: 8 (Split off to plain .ts: ACCENTS, OLD_THEMES, HEX, accentPick, accentColors, tameAccent, trackOf, applyTheme, pickAccent (main.ts, events.ts use them))
- what: shared part (Settings → Appearance, Set-up, the themepop overlay) plus theme logic. 178 lines.
- needs: runsIt is logic. No markup imports.
- gives: appearanceHTML (settings 8); refreshAppearance (palette 9); themeMenu (events 9; data-act themeMenu from accounts-page 8). Latest 9.
- at import: matchMedia change listener :86; document click :170 and keydown capture :171 (close .themepop, focus #meBtn).
- writes outside: <html> data-mode/ink/sideInk, style vars, class recolor; meta[theme-color]; appends .themepop into the frame's .top-actions; markAccent writes every .appear .sw/.swcustom/.appear-chips (:96-98); "#wz .appear".outerHTML :154 (settings' container). main.ts:67 and boxes.ts act on .themepop.
- actions: themeMenu (emitted by accounts-page), setMode, setAccent; accentPick is handled in events.ts.
- keeps: localStorage nasby.mode, nasby.accent, nasby.accentCss, reads nasby.theme; nextAccent, calm. themepop is role=dialog; no live region.
- apps: the app writes nasby.mode/accent/accentCss and the same <html> data-mode, data-ink, --accent, --fill, --accent-ink.
- hard: the colour input must not be replaced while open (marks are changed in place); two copies of the markup can be on screen.

### app/web/src/connections.ts
- stage: 8 (`failed` (push, settings) and EVENTS/NOTIFY_HELP are plain data)
- what: shared part: Settings' Alerts, Connections and Cloud drives parts; calendar dialog. 157 lines.
- needs: ago (analytics, 2; text); V (settings, 8); A.wzSaveQuiet (events, 9; action).
- gives: alertsHTML, connectHTML, cloudHTML (settings WZ, 8); copyBox (exported, used only here).
- writes outside: answers into #mailMsg and #svcMsg (settings.ts markup) and #ntMsg/#sttMsg/#wkPrev (own); reads [data-k] boxes drawn by settings. Inline onchange (alertsHTML) toggles document-wide [data-for] and #nhelp.
- actions: testMail vision testSvc notifyTest sttTest cloudTest calSub weeklyPreview weeklySend. By others: testMail/testSvc (settings), vision (filemenu, 3), calSub (deadlines, 5). Emits copyText, closeModal, rotate/cloudAdd/cloudRemove/cloudSync (handled by settings).
- keeps: no storage; S.conn. No live regions.
- apps: inside .wsec; its inputs fall under the 16px rule.
- hard: inline onchange reads NOTIFY_HELP as a global, which nothing puts on window (read, not run: help text likely never changes today).

### app/web/src/mail-guide.ts
- stage: 8
- what: shared part: Cloudflare mail steps. 27 lines.
- needs: box, entry, open, picture, plain, press (sketch, 8). addons/remote/web/guide.ts also uses sketch, so its string form stays to 10.
- gives: mailSteps -> HTML (security, 8). CF is data.
- keeps: nothing; pictures are role=img (from sketch).

### app/web/src/menu-settings.ts
- stage: 8 (Split off: loadTarget, leaveTarget (router) and the save logic (changeList, lockSave))
- what: shared part: Settings → Menu and Pages (#/settings/menu, /pages ?account=), also the menu card on #/me. 262 lines.
- needs: fieldHTML, sectionHTML (prefs, 9) LATER; setPrefs/inTurn logic; drawPart (settings, 8); addonNav, router lists are data; dom strings.
- gives: menuHTML (settings 8, accounts-page via WZ 8), pagesWrapHTML, lockSensitiveHTML, wireDrag (settings, accounts-page 8), loadTarget (settings), leaveTarget (router 9). Re-exports sectionHTML.
- at import: setFormOpens() :55 registers a callback in prefs; document "change" listener :180.
- writes outside: leaveTarget sets inert on #ws-menu/#ws-pages (settings' sections); its change listener also acts on [data-pref] inside #ws-menu, which prefs.ts draws and saves.
- actions: menuUp, menuDown, menuDefaults. Not emitted elsewhere.
- keeps: no storage; S.prefTarget. No live regions.
- apps: .whobar (named by WebPage.swift), .card.
- hard: saves re-read the server's list before each change; drag and drop plus redraw of one section while typing elsewhere.

### app/web/src/movein.ts
- stage: 8
- what: shared part of Settings -> Backups and the setup wizard (#/settings/move, #/setup); two own boxes. 111 lines.
- needs: dom.icon (1); router.render (call).
- gives: moveHTML, followMove, loadMove -> settings (8). loadMove is logic.
- writes outside: redraw replaces `#mvbox` by outerHTML (58) inside Settings' page; askPw appends `.modal-bg` to body (18); reads `.wizard`. Settings inserts a `details.mvwiz` into `#wz`.
- actions: mvGet mvPick mvPut mvUndo mvLook mvReady; own markup only.
- keeps: `mv`, `timer` (3 s poll while restoring), `telling`, `sending` (upload goes on after leaving). No live region.
- apps: `.card`.
- hard: upload and poll must live outside the component.

### app/web/src/offfiles.ts
- stage: 8
- what: shared part of Settings -> Backups: your files off-site. 83 lines.
- needs: sendingHTML (security, 8); V (settings, 8).
- gives: offFilesHTML (settings, 8); followOffsite (security, settings, 8; redraws).
- writes outside: line 55 backup.outerHTML into #offst (security's); own #offfst and #offfback.
- actions: offfRun offfNights offfFollow offfRestore. None by others. Emits wzSave.
- keeps: no storage; module timer; S.off/offf/offNights. No live regions.
- apps: .card inside .wsec.
- hard: the poll redraws security's box too, so the two move together.

### app/web/src/phone.ts
- stage: 8
- what: Settings → Sharing parts "uploads" and "phones", and the upload-link dialog used from Browse. 77 lines.
- needs: pickFolder (browse, 3); sayReach, madeReach (security, 8); dom strings.
- gives: uploadsHTML, phonesHTML (settings 8); uploadDialog (own actions ulNew, ulHere).
- writes outside: #ulbox, #phbox outerHTML (own, inside settings' sections); appends .modal-bg to body; sayReach/madeReach (security) write into its #ulWho.
- actions: ulNew, ulHere (emitted by browse.ts:58), ulEnd, phNew, phDel. Emits copyText, closeModal (events).
- keeps: module ups, ph. No live regions.
- apps: .card (dialog content is not named).
- hard: the phone key is shown once: the dialog carries data-once and is re-appended if Back took it.

### app/web/src/profile.ts
- stage: 8
- what: full-page "Finish your account" form, before any other page. 50 lines.
- needs: suggestName (signin-name, wires inputs; logic).
- gives: asksProfile (router), viewProfile (router.ts, 9).
- writes outside: class "alone" on body (21, 46).
- actions: profileLater (none elsewhere).
- keeps: sessionStorage nasby.profileLater; module then. Live: #prErr role=alert.
- apps: .card.
- hard: skips if #prform is already there (19): a component must keep that across router redraws.

### app/web/src/push.ts
- stage: 8 (turnOn/turnOff/state/cannot/askOnce/signedInAnew/hearTaps are logic for plain .ts)
- what: logic (Web Push) plus Settings "On this device" part and the ask line. 215 lines.
- needs: drawPart (settings, 8); setAsk (tips, 9) LATER (takes an HTML string).
- gives: pushHTML (settings WZ, 8); loadPush (settings); askOnce -> ask-line HTML into tips (main, 9; accounts-page via signedInAnew, 8).
- at import: none (hearTaps adds a serviceWorker message listener when main calls it).
- writes outside: #pushMsg is own; ask line goes to index.html's #tip through setAsk.
- actions: pushSwitch pushRemove pushTest pushYes pushNo. pushYes/pushNo are shown in tips' #tip bar. pushSwitch is in events' TICKS list.
- keeps: localStorage nasby-push-at, nasby-push-off, nasby.pushLater; module `shown`, `line`. No live regions (#pushMsg has none).
- apps: .card (.aclist.pushcard), .acrow (not in #youbox).
- hard: pushYes/No markup stays old (tips, 9) while the actions live here.

### app/web/src/security.ts
- stage: 8 (Split off: askPassword, showCodes, shareDialog, reachHTML/sayReach/madeReach, credJSON, browserPrefs, ACT_KINDS/ACT_LABEL)
- what: parts of Settings (activity, reset/sending email, links + address, offsite, passkeys box, settings-file plan) and shared dialogs (password, recovery codes, share). 435 lines.
- needs: mailSteps (mail-guide, 8); followOffsite (offfiles, 8); V, WZ, drawPart, settle, saveSettings, typedSince, viewSettings, wzCollect (settings, 8); saveDrivesIfChanged (storage, 8); renderNav (router, 9) LATER; hasAddon, b64 logic.
- gives: actHTML, linksHTML, offsiteHTML, resetHTML, shareAddressHTML (settings 8; offsiteHTML also events 9); sendingHTML (offfiles 8); passkeysHTML, showCodes (accounts-page 8); askPassword (browse 3, archive 4, accounts-page 8); shareDialog (albums 5, timeline 5, viewer 5); sayReach, madeReach (phone 8). Latest 9.
- at import: none (askPassword adds a capture keydown while open).
- writes outside: #actbox, #pkbox, #linkbox outerHTML; drawPart into settings' sections; appends .modal-bg and a download <a> to body; reads/writes #wz boxes, #cfgPlan/#cfgFile (drawn by settings). Into its markup from outside: offfiles.ts:55 "#offst".outerHTML = sendingHTML(); events.ts:123-133 (offKind, rsVia, cfgFile, cfgMode, cfgSecrets→#cfgPhrase, actKind, actQ).
- actions: wzGo, wzSaveQuiet (called as A.wzSaveQuiet by connections), wzSave (settings, offfiles), wzLater, wzFinish (settings), signOut (router, accounts-page), rsSend, rsConfirm, rsRemove, shareItem (filemenu, preview), shareSel (albums, items), shareFolder (filemenu, browse, binder add-on), shMake, shSave, shTest, linkEnd, pkAdd, pkRemove, offTest, offSend, cfgExport, cfgPick (settings), cfgUnlock, cfgCancel, cfgLoad, sesEnd, sesOthers (settings), actMore, actFails.
- keeps: reads all localStorage nasby.* (browserPrefs), writes them on cfgLoad; S.act, S.sec, S.pk, S.rs, S.off, S.links, S.shTarget, S.cfgFile; rsVia, shAddr, actAsked, cfgAsked. No live regions.
- apps: .card; askPassword is a form box, which the web view shows as is.
- hard: half of wz* is the Settings frame's logic; redraws must keep typed secrets, late answers are counted.

### app/web/src/settings-search.ts
- stage: 8
- what: shared part of Settings: find a setting, "More options" folding. 107 lines.
- needs: WZ (settings, 8; renders every part to HTML), groups/SET_SUB/STEP_LABEL (data).
- gives: tuck, searchBoxHTML, wireSearch, showField, bringUp, closeFound (settings, 8).
- writes outside: tuck moves fields of every part into a new <details>; wireSearch toggles .setmain.finding; bringUp opens details and adds .found on others' fields.
- keeps: module `index`. No live regions.
- apps: .setfind, .wsec.
- hard: rearranges and reads DOM drawn by a dozen parts; needs the word lists the plan names.

### app/web/src/settings.ts
- stage: 8 (V/isSet/groups/STEP_LABEL/IMMICH_KEY_HELP/PRIVACY data for plain .ts; yesNo/V are used by safety (4))
- what: page #/settings[/part] and #/setup[/step]: frame and many parts. 614 lines.
- needs: safetyHTML (safety, 4); backupCard, drivesCard (status, 5); appearanceHTML, alertsHTML/connectHTML/cloudHTML, accountsHTML/personHTML, actHTML/linksHTML/offsiteHTML/resetHTML/shareAddressHTML, addonsHTML, moveHTML, phonesHTML/uploadsHTML, offFilesHTML, drivesHTML, menuHTML/pagesWrapHTML/lockSensitiveHTML, updatesHTML, pushHTML (all 8); pagesHTML, sectionHTML, askAnyway (prefs, 9) LATER.
- gives: viewSettings (router, security); drawPart (events, menu-settings, push, security, storage, updates; 9); WZ (accounts-page, security, settings-search; 8); yesNo (safety, 4); backupsReload (status, 5); settle, typedSince, keptHere (main, 9).
- at import: none (only SET_SUB entries filled in).
- writes outside: drawPart rewrites #ws-<part>/#wz; welcome step inserts into #wz; tabInView scrolls; cloudAdd/rotate redraw connections' part; smart/chip draws in #smart.
- actions: chipSet smartOn smartOff rotate cloudAdd cloudRemove cloudSync. By others: rotate, cloud* (connections' HTML). Emits wz* (security), detect (search), testSvc/testMail (connections), tipsAgain (tips), sesEnd/sesOthers, cfgExport/cfgPick (security).
- keeps: no storage; S.st/step and many S fields; `shown`, smartTimer, chipTimer. No live regions.
- apps: .setnav, .setjump a, .setwrap, .wsec, .setfind, .card.
- hard: string/DOM keeping of typed values, focus and caret; parts owned by modules of stages 4, 5, 8 and 9.

### app/web/src/signin-service.ts
- stage: 8 (Split off: loadSignin, cameBack, disconnect, turnOff, mayDisconnect)
- what: shared part of Accounts and one's own account card (#/me, Settings → Accounts), with two dialogs. 195 lines.
- needs: askAnyway (prefs; a window.confirm, logic); copyText, dom strings. No LATER.
- gives: signinRow, signinSection, connectBox, setupBox, turnOff, cameBack (all accounts-page, 8).
- at import: none; box() adds a one-time window pageshow.
- writes outside: appends .modal-bg to body; history.replaceState strips ?signin=.
- actions: none handled here; emits svcRetry, svcSetup, svcOff, meConnect, meDisconnect, all handled by accounts-page.
- keeps: sessionStorage nasby.signin.flow; went. Live: .err role=alert in the row and in both boxes (the row's is made with its text).
- apps: .acrow rows go into #youbox/Accounts cards; .card.
- hard: setupBox redraws itself while typing and restores focus and caret.

### app/web/src/sketch.ts
- stage: 8 ((plan), but the string form must stay to 10)
- what: shared part: drawings of the setup guides, string helpers. 12 lines.
- needs: esc only.
- gives: press, plain, box, entry, picture, open: mail-guide.ts (8), addons/remote/web/guide.ts (10); also exposed as window.Nasby.mods.sketch (main.ts).
- keeps: nothing. picture() is role=img.
- apps: none (inline styles with CSS variables).
- hard: none. The helpers keep their string forms until 10 (the Remote add-on).

### app/web/src/storage.ts
- stage: 8
- what: shared part of Settings -> Drives and the wizard; pools card on Status. 273 lines.
- needs: dom.icon/stateChip (1); settings.drawPart (8).
- gives: drivesHTML, loadStorage, drivesTyped -> settings (8); saveDrivesIfChanged -> security (8); poolsCard -> status (5; OldHtml until 8, as the plan says).
- at import: change on document for `#drvtable input[data-drv]` (270).
- writes outside: drawPart redraws Settings' part and `replaceWith` puts the old `#exclf` back (169); drvKeep/drvExclude write `#appkeep`/`#exclf` values.
- actions: drvKeep drvApply drvOther drvDetails drvSys drvRefresh drvExclude; own markup only.
- keeps: `wait`, `ranOut`, `drawn`, `folders`; S.stor, S._drvSys. Wait for restart polls after leaving and may location.reload().
- apps: `.card`.
- hard: "was something typed" reads defaultValue/defaultChecked, and redraw moves typed values by hand.

### app/web/src/updates.ts
- stage: 8 (the update pill (refreshUpdatePill) 9; updProgress is plain logic)
- what: Settings -> Updates part, plus the top bar's update pill (frame). 180 lines.
- needs: V, drawPart (settings, 8).
- gives: updatesHTML, watchSystem, pollUpdate (settings, 8); refreshUpdatePill (palette, router: 9); mdLite, systemHTML, updStatusHTML, renderUpdStatus (own).
- at import: capture "toggle" listener on document for details.upd-log (175).
- writes outside: #updPill class and innerHTML (index.html, 10-12); #updStatus, #sysbox innerHTML (69, 118, 164) and select defaultSelected (60) inside Settings' drawn string.
- actions: updCheck, updRestart, sysNow, updApply (none elsewhere).
- keeps: S.upd, S.updStart, S.updPct, S.updLogOpen; module sysPoll. No storage, no live region (progress is not announced).
- apps: .card (28).
- hard: this is the way back after a bad update: polls through a restart and reloads; mdLite renders release notes as HTML (needs pieces or a listed {@html}).

## Stage 9

### app/web/src/events.ts
- stage: 9 (rerenderItems moves in 3; Review's filter handlers in 7)
- what: frame: the one click/change/input/keydown dispatcher, More menu. 195 lines.
- needs: itemsHTML, layoutButtons (items, 3); closePalette/openPalette (palette, 9); themeMenu (appearance, 8); closePreview (preview, 4); viewReview, rvhBar (review, 7); drawPart (settings, 8); offsiteHTML, rsChoose, cfgPreview, actReload (security, 8); scanUpload (scan, 2); applyTileSize (photos, 5); closeFacets/closeSuggest (search, 3); addonChange, XA (addons, 10) LATER; moreGroups (router, 9).
- gives: rerenderItems (browse, filemenu, items 3; preview 4); A proxy (connections, music, palette).
- at import: 81 click, 92 input, 101 input(capture), 102 change(capture), 107 change, 142 #qform submit, 160 keydown; all on document except #qform (index.html).
- writes outside: rerenderItems 70-76 rewrites #results and every `.toolbar .right` (Browse/Search); change handler sets #cfgPhrase hidden, .rvck checked (74-140); Escape clicks and removes .popmenu/.optpop, closes .bmore; click toggles a row's .ck.
- actions: closePv (preview), copyText (assistants, remote, connections, phone, security), closeModal (accounts-page, automations, connections, music, phone, rename, security, signin-service), goto (business, deadlines), scan (status), moreMenu (router's tab bar). Merges every module's `actions`.
- keeps: ls "ptile"; `typedAt`, `built`.
- apps: none named (More menu is .modal.moremenu).
- hard: its change chain names controls of pages moving in 2-8; each move must delete its lines or they fire twice.

### app/web/src/main.ts
- stage: 9 (loadSaved and refreshPending (music.ts uses the latter) stay logic in .ts)
- what: frame (start-up, global wiring). 124 lines.
- needs: router.render/renderNav/renderSaved/renderSideFoot (9); preview.closePreview (4); accounts-page.closeMe (8).
- gives: no markup.
- at import: hashchange (70: closeBoxes, S.cleanup, closePreview, render); `window.Nasby` = mods+register (73); boot IIFE (75-): setInterval refreshPending 60 s, renderSideFoot 120 s, refreshTasks 8 s, visibilitychange.
- writes outside: closeBoxes clicks and removes every `.modal-bg:not([data-once])`, `.optpop`, `.themepop`, hides `#vtip` (62-68); navGroup sets hidden/class/aria-expanded on router's sidebar nodes (104).
- actions: navFold (index.html:31), navGroup (router.ts:284), saveSearch (search.ts:72), watchSaved/delSaved (router.ts:351), ruleApply (review.ts:494, stage 7 page).
- keeps: intervals for the session; server prefs menu.compact/collapsed.
- apps: none directly.
- hard: `mods` exposes browse, deadlines, home, items, prefs, preview, search: their add-on exports must stay in .ts while those move before 10. closeBoxes removes nodes that ui/Dialog must instead be asked to close (plan, stage 3).

### app/web/src/pageload.ts
- stage: 9
- what: frame: page loader and "This page didn't open". 125 lines.
- needs: errText, NoAnswer logic. Uses <nas-squid> element.
- gives: loadPage, pageFailed (router 9).
- at import: none; per load: MutationObserver on #view, timers; window resize/scroll while the loader shows; visibilitychange while a failure is up.
- writes outside: appends .sqpage into .main; adds/removes class sqold on every child of #view, whoever drew it (:40, :53); pageFailed sets view().innerHTML, replacing a page's nodes; removes index.html's .sqboot. router.ts:406 removes #view > .sqfail.
- actions: none (buttons use onclick).
- keeps: loader, drop, asking, drawnAt. Live: span.vh role=status (text set 50 ms later), p.sqsay role=status, p[role=alert] in .sqfail; index.html .sqboot role=status. No ids.
- apps: #view>* is what hasDrawn waits for; the sqpage is outside #view.
- hard: it decides "drawn" from childList changes of #view, and it writes into Svelte pages (sqold class, failure innerHTML) from stage 1.

### app/web/src/palette.ts
- stage: 9 (ACTIONS and paletteItems: plain .ts)
- what: overlay: Cmd/Ctrl+K palette. 86 lines.
- needs: openRename (rename, 3, box); openPreview (preview, 4); sendAsk (ask, 5); refreshAppearance (appearance, 8); refreshUpdatePill (updates, 8); groups, STEP_LABEL (settings, data); addonPalette, addonNav (addons, data); A (events, 9).
- gives: openPalette, closePalette, paletteKey (events.ts, 9); drawPalette, runPalette (own).
- at import: none (keys come from events.ts).
- writes outside: appends .modal-bg.palette to body (55); removes .palette (79).
- keeps: S.pal; ls "nasby.mode" written (21-22). No live region (role=dialog, listbox).
- hard: add-ons' palette entries stay data; list redrawn on mouse move.

### app/web/src/prefs.ts
- stage: 9 (pop-ups and auto-save; fieldHTML, sectionHTML, pagesHTML and prefReset 8 with Settings; optsButton is ui/PageHead's Options row from 1; logic stays .ts)
- what: logic (pref, setPrefs, applyUi) + option form fields + the "Options" pop-up. 393 lines.
- needs: dom.pageDots/pageRow/icon (1); router.renderNav/renderSaved/renderSideFoot (9, dynamic import).
- gives: optsButton -> trash (1), cleanup (2), browse, search (3), photos, timeline, status (5), form, library, music (6), router (9); sectionHTML -> settings, menu-settings (8); fieldHTML -> menu-settings (8); pagesHTML -> settings (8; form.ts has its own pagesHTML).
- at import: change on document for `[data-pref]` (316-343); click closing `.optpop` (384-387). window.confirm is replaced in applyUi (61), not at import.
- writes outside: sets checked/value on `[data-pref]` boxes in Settings' or the menu editor's markup (putBack, showTicks 281-295); documentElement datasets/classes (52-55); appends `.optpop` to body (359); prefReset replaces `.prefsec` by outerHTML (378), inside Settings.
- actions: pageOpts pageOptsClose prefReset; pageOpts also emitted by home.ts:107 and every optsButton user; prefReset inside Settings.
- keeps: `rerender`, `saves`, `pend changed ticked turns`, `formOpens`, `confirmWrapped`; prefs on the server.
- apps: `.card` (`.optpop card`).
- hard: Svelte PageHead/Menu (stage 1) must still call pageOpts, which positions itself from the pressed element; auto-save writes DOM values that a stage-8 component owns.

### app/web/src/router.ts
- stage: 9 ((two calls added in 1). can/isOwner/runsIt/mayOpen/parseHash/go/nav lists are logic for plain .ts)
- what: frame: menu, tab bar, sidebar foot, greeting, page list and render(). 409 lines.
- needs: tasksRowHTML (tasks, 1); drawMe/viewMe (accounts-page, 8); Options row (ui/PageHead, 1); showTip (tips, 9); refreshUpdatePill (updates, 8); updateBulk (items, 3); photoBox (timeline, 5); openPreview (preview, 4); closeFacets (search, 3); loadPage/pageFailed (pageload, 9); every view*; viewImport (import, 11) LATER; addonPages/addonNav (addons, 10) LATER.
- gives: render (latest caller main, 9; also archive browse changes items library movein music photos rename timeline viewer); renderNav (analytics home main photos review security status); renderSideFoot (main, status); renderSaved (main).
- at import: line 329 MutationObserver on #view childList -> addOptsButton.
- writes outside: #sidefoot #nav #saved #savedh .sidescroll #tabbar #mergetabs #hello .top #filterBtn #navFold (index.html); addOptsButton 310-321 inserts into #view's .toolbar (page markup); render removes .popmenu, sets #q.value, removes #view>.sqfail.
- actions: none of its own. Emits signOut, navGroup, runSaved, watchSaved, delSaved, moreMenu (handled by security, main, search, events); index.html carries navFold, meMenu, toggleFacets.
- keeps: no storage; sideNow, retrying, optsFor; document.title. No live regions.
- apps: #view>*, .app>.side, .main>.top, .navfold, #tabbar, #mergetabs, .toolbar.
- hard: addOptsButton writes into pages from stage 1 on; its sidebar task row comes from a module moved in 1.

### app/web/src/tips.ts
- stage: 9
- what: frame: the one-line tip/question in #tip (index.html). 73 lines.
- needs: setPrefs/inTurn logic; setAsk receives an HTML string from push.ts (8, moves earlier: OldHtml or a string until 9).
- gives: showTip (router 9), setAsk (push 8).
- writes outside: innerHTML, hidden, classes of the frame's #tip.
- actions: tipClose, tipMore, tipsAgain (button emitted by settings.ts:362).
- keeps: no storage; now, asking; S.cfg.ui["tips.seen"]. #tip has no aria-live or role.
- apps: .tip (named by WebPage.swift).
- hard: one line shared by tips and push's question.

## Stage 10

### addons/ai/web
- stage: 10
- what: page #/ai (owner). 145 lines (ai.ts 140, index.ts 5).
- needs: dom strings only (esc, icon, toast; @core/dom). No LATER.
- gives: viewAI (page, via register); no HTML-string export used elsewhere.
- at import: register() index.ts:5 (nav, page, actions, change). Runtime timers only (timer, pullTimer), not ended on leave (they test location.hash / element).
- writes outside: none; all in own #aipage. draw() moves its own old nodes into the new page with replaceWith (ai.ts carried()).
- actions: aiLocal, aiSpeed, aiCheck, aiRetry, aiTest, aiPull, aiSave; change: aiScans. None emitted elsewhere.
- keeps: no storage; module S0, timer, pullTimer. No live regions.
- apps: #view, .card, .toolbar (its markup; add-on pages show in the web view).
- hard: a redraw every 3 s keeps typed boxes, an open <details> and a running speed test's nodes by hand.

### addons/assistants/web
- stage: 10
- what: page #/assistants + its dialogs. 307 lines (assistants.ts 297, index.ts 10).
- needs: pickFolder (browse, 3, box); askAnyway (prefs, 9, confirm only); register (addons, 10); emptyHTML (dom).
- gives: viewAssistants (router, via register; 10). Internal string builders only.
- at import: register() (index.ts:5); const COMPUTER reads navigator.platform (assistants.ts:17).
- writes outside: appends .modal-bg to body (134), download <a> (244). All other writes are into own #view content.
- actions: asConnect, asChange, asMore, asOff, asRemove (none emitted elsewhere). It emits copyText (events.ts) at 225.
- keeps: module state list, full (reads shown in full; cleared on a fresh open, 96). Live: .aswait role=status (251), no id.
- apps: none (dialog and rows use no named selector).
- hard: key shown once: dialog has data-once (253), polls every 3 s, Back keeps the made assistant. Inline onclick="this.select()" (225) counts against the inline-handler ledger.

### addons/binder/web
- stage: 10
- what: page #/binder. 86 lines.
- needs: dom.icon/pageDots/pageLink (ui/*, 1); items.money is text only.
- gives: nothing to others (viewBinder registered in index.ts).
- at import: register() only (index.ts:5).
- writes outside: none (own `#bdform-*`, `#bdHits`, `#bdDoc`).
- actions: bdNew bdEdit bdCancel bdUnlink bdFindGo bdPick bdSaveEntry bdDel bdUseDoc bdSave; none emitted elsewhere. Emits core `shareFolder` (filemenu/browse) and `pageMenu` via pageDots.
- keeps: module `B` (last data, linked file). No storage, no live region.
- apps: `.card`, `.toolbar`.
- hard: entry forms are injected strings read back by id.

### addons/business/web
- stage: 10
- what: page #/business, Home card, drawer button. 146 lines.
- needs: homeCard (home, 4); money (items, 3; text only); pageDots/pageRow/pageLink/icon (dom, stays; ui/ twins from 1). None later than 10.
- gives: viewBusiness (router via register, 9); businessHome -> HTML (home, 4); drawerButton -> HTML (preview drawer, 4). Core hosts at 4 must take strings until 10.
- at import: index.ts:5 register({nav, pages, actions, change, home, drawer}). No listeners.
- writes outside: none (#bizform, #bizinv, #biztrip, #bizclient are its own).
- actions: bizCancel bizInvNew bizInvSave bizPaid bizInvDel bizTripNew bizTripSave bizTripDel bizClientNew bizClientEdit bizClientSave bizClientDel bizSet bizSetSave; change bizYear. None emitted by others. Emits open, goto, pageMenu.
- keeps: no storage; module `B`. No live regions.
- apps: .toolbar, .card.
- hard: reads form values by id ($maybe); inline forms overwrite parts of the page by innerHTML.

### addons/docedit/web
- stage: 10
- what: page #/edit/<id> plus a drawer button. 91 lines.
- needs: dom.icon (ui/Icon, 1); browse.canManage, router.meRole are logic.
- gives: drawerButton(it) -> preview via addons.addonDrawer (preview, stage 4; string through OldHtml until 10).
- at import: register() only.
- writes outside: appends a `<script>` to head (loadScript). ONLYOFFICE replaces `#ooEditor` with its own nodes (a component must leave that box alone).
- actions: docOpen docRetry docConvert; docOpen is emitted by its own drawer button inside the core drawer.
- keeps: module `editor`; adds a `once` hashchange listener per view (destroy editor, clear 8 s retry timer). No storage.
- apps: `.toolbar [onclick="history.back()"]` (the app hides it; the inline handler must stay on the element), `.card`, `.toolbar`.
- hard: third-party editor owns a node; the Back marker must survive.

### addons/family/web
- stage: 10
- what: pages #/family, #/family/<id>(?print=1) (owner). 123 lines.
- needs: dom strings only (pageDots, pageRow, icon). go/onPage are logic. No LATER.
- gives: viewFamily/viewPerson (page). Registers icon "paw" (raw SVG path string, index.ts).
- at import: register() index.ts:5 (nav, icons, page, actions, change).
- writes outside: none (#fmform, #fmsug, #fmrec, .propgrid are own; .propgrid/.propcard class names are shared with rentals).
- actions: fmNew, fmNewPet, fmEdit, fmCancel, fmSave, fmDel, fmPrint, fmFind, fmUse, fmRecCancel, fmRecNew, fmRecSave, fmRecDel; change: fmKind. Emits core "open".
- keeps: no storage; module F {page, sug}, asked counter. No live regions.
- apps: .card, .toolbar, #view; fmPrint calls window.print(), which WebPage.swift replaces (nasby-app:print).
- hard: forms are filled and cleared by innerHTML; late answers are checked against the page still open.

### addons/household/web
- stage: 10
- what: pages #/inventory, #/upkeep, drawer button. 180 lines.
- needs: dom.icon/pageDots/pageLink (1); items.thumbHTML (3); preview.closePreview/stillOpen (4, calls); upkeep.homeTabs is internal.
- gives: drawerButton(it) -> preview via addons.addonDrawer (4; OldHtml until 10).
- at import: register() only.
- writes outside: none (invFrom closes the core drawer by call).
- actions: invNew invEdit invCancel ivUnlink ivFindGo ivLink invSave invDelete invFrom; upNew upStarter upEdit upCancel upSave upDel upDone upDoneSave upHist upLogDel. invFrom sits inside the core drawer. Emits core `open`.
- keeps: module `S` (inv, invDraft, ivFiles), `U.d`. No storage.
- apps: `.card`, `.toolbar`.
- hard: invDraft hands a form across a route change; forms are read back by id.

### addons/recipes/web
- stage: 10
- what: page #/recipes, #/recipes/<id>, #/recipes/plan. 116 lines.
- needs: canManage (browse, 3; boolean); pageDots/pageRow/icon/pageSearch (dom; pageSearch drives index.html's #q). None later.
- gives: viewRecipes (router via register, 9).
- at import: index.ts:5 register(...). No listeners.
- writes outside: pageSearch sets #q's placeholder/value/oninput (index.html, via dom); rcDel removes its own list row after leaving (`a.it[href=...]`, document-wide selector).
- actions: rcNew rcEdit rcCancel rcSave rcDel rcScan; change mpSet. None by others. Emits open, pageMenu.
- keeps: no storage; module `all`, `saving`, `asked` survive leaving. No live regions.
- apps: .toolbar, .card.
- hard: rcScan/rcDel change the pressed button's textContent/disabled and read it (`el.textContent === "Delete"`).

### addons/remote/web
- stage: 10
- what: page #/remote. 210 lines (remote.ts 152, guide.ts 48, index.ts 10).
- needs: box, entry, open, picture, plain, press (sketch, 8); askAnyway (prefs, 9, confirm only); register (addons, 10).
- gives: viewRemote (router, 10); steps() HTML (own remote.ts only).
- at import: register() (index.ts:5). Timer starts only on draw (101).
- writes outside: none (querySelectorAll at 136 is over own details[data-way]). Draws server QR SVG as a string (46, 80): needs ui/ServerSvg.
- actions: raOn, raOff, raShare, raLinks (none elsewhere). Emits copyText (guide.ts:15, remote.ts:59,79).
- keeps: module state timer, drawn, every, LINKS, ALERTS. No storage. No live region.
- apps: .card (89, 93).
- hard: poll redraw keeps open <details> and typed boxes by hand (116-127).

### addons/rentals/web
- stage: 10
- what: pages #/properties, #/properties/<id>?year=, #/bank?filters; Home card. 509 lines (properties 178, bank 153, api-types 153, index 16, types 9).
- needs: homeCard (home, 4, string form kept); dlRow (deadlines, 5); thumbHTML (items, 3); ensureFolderList (search, 3: appends datalist#folderlist to body); pageSearch (dom, writes the frame's #q). money (items) and canManage (browse), meRole are logic. None LATER, but thumbHTML, money, dlRow and homeCard must survive stages 3 to 9 for this add-on.
- gives: propertiesHome (Home card, called by addons.ts); bankCardHTML (bank.ts, used by properties.ts); propFormHTML, repHTML (own).
- at import: register() index.ts:7; document "submit" listener properties.ts:45 (.propedit); document "change" listener bank.ts:96 (data-act bkFilter, bkSet, bkAcct).
- writes outside: S.byId filled (properties.ts). All DOM writes are own (#propform, #unitbox, #unitfound, #unitform, #bkrows tr outerHTML/insertAdjacentHTML).
- actions: unitNew, unitEdit, unitCancel, unitSave, unitDelete, unitFind, unitUse, propNew, propEdit, propCancel, propDel; bkReread, bkMore, bkFind, bkPick, bkUnpair, bkNone; change: propYear. Emits core "open". None emitted elsewhere.
- keeps: no storage; module R, bv, props, list. No live regions.
- apps: .card, .toolbar, #view.
- hard: two document listeners and row-level outerHTML in the bank table; a property page starts unitsLoad() by setTimeout after drawing.

### addons/resumes/web
- stage: 10
- what: page #/resumes (?tab=apps), drawer button. 178 lines.
- needs: thumbHTML (items, 3) -> old string form must survive to 10; pageDots/pageRow/icon (dom).
- gives: viewResumes (router, 9); drawerButton -> HTML (preview drawer, 4).
- at import: index.ts:5 register(...); resumes.ts:83 document "change" listener for [data-rspick] and [data-jastatus] (also writes #jaStatus).
- writes outside: that listener uses document-wide `input[data-rspick]` selectors (own markup only).
- actions: rsCompare rsClose rsCheckOpen rsCheck rsMenu rsSaveMark rsCurrent rsHide rsAdd jaNew jaEdit jaCancel jaSave jaDel. None by others (rsAdd is its own HTML, shown inside preview's drawer). Emits open, pageMenu.
- keeps: no storage; module `R` (list, apps, picks). No live regions.
- apps: .toolbar, .card.
- hard: #rsout is reused by four different panels; checkboxes are kept in step by hand.

### addons/shipping/web
- stage: 10
- what: page #/shipping plus a Home card. 116 lines.
- needs: dom.icon (1); home.homeCard (4, must stay an export on `window.Nasby.mods.home`); items.money is text.
- gives: shippingHome() -> home via addons.addonHome (4; OldHtml until 10).
- at import: register() only.
- actions: shipDone shipWay shipNote shipHide shipAdd shipCopy shipMine; change: shipYear shipShow (run by events.ts through addonChange). Emits core `open`.
- keeps: module `D`, `show` (filter survives leaving the page). No storage.
- apps: `.card`, `.toolbar`.
- hard: `change` handlers depend on the events.ts change chain (stage 9 shrinks it).

### addons/subscriptions/web
- stage: 10
- what: page #/subscriptions + Home card. 83 lines.
- needs: homeCard (home, 4); money (items, 3; plain text); register (addons, 10).
- gives: viewSubscriptions (router), subscriptionsHome() HTML string (addons.addonHome -> home.ts; Home stage 4, add-on registered 10): string Home card must stay accepted until 10.
- at import: register() (index.ts:5).
- writes outside: none (#subform is own, 48).
- actions: subTrial, subTrialSave; change handler subMark (dispatched by events.ts addonChange). Emits open (26).
- keeps: module counter asked (9). No storage, no live region.
- apps: .card (25-27).
- hard: -

### addons/taxes/web
- stage: 10
- what: page #/taxes. 40 lines.
- needs: money (items, 3; text); icon (dom).
- gives: viewTaxes (router, 9).
- at import: index.ts:6 register(...) with inline change.taxYear.
- actions: change taxYear only. Emits open.
- apps: .toolbar, .card.

### addons/travel/web
- stage: 10
- what: pages #/trips, #/trips/<id>. 127 lines.
- needs: dom.icon (1); browse.canManage is logic.
- gives: nothing to others.
- at import: register() only.
- writes outside: none (own `#trform`, `#trbkform`, `#trfound`, `.propgrid`).
- actions: trNew trEdit trCancel trSave trDel trFind trUse trBkCancel trBkNew trBkSave trBkDel; change: trKind. Names start `tr` like trash's (trRestore, trPick...): no clash today. Emits core `open`.
- keeps: module `T`, `asked`. No storage.
- apps: `.card`, `.toolbar`.
- hard: late-answer guards (`asked`, sameAddress) must be carried over.

### addons/vehicles/web
- stage: 10
- what: page #/vehicles, #/vehicles/<id>, Home card, palette entry. 140 lines.
- needs: canManage (browse, 3; yes/no only); homeCard (home, 4); money (items, 3); register (addons, 10).
- gives: viewVehicles, viewVehicle (router), vehiclesHome() HTML string (home.ts, via addons).
- at import: register() (index.ts:6); document submit listener for form.vhedit (vehicles.ts:45).
- writes outside: none (all #vh* slots and .propgrid are own).
- actions: vhNew, vhEdit, vhCancel, vhDel, vhSvcNew, vhSvcCancel, vhSvcSave, vhSvcDel, vhFind, vhUse, vhRemNew, vhRemSave, vhRemDel (none elsewhere). Emits open (72, 75).
- keeps: module state V {page, found}. No storage, no live region.
- apps: .card (28, 37, 62-69).
- hard: moves a half-typed form node into the redrawn page (55, 76). ?add=1 calls actions.vhNew (32).

### app/web/src/addons.ts
- stage: 10 (register/hasAddon/addonNav/addonRoles/addonPages/loadAddons stay logic in .ts)
- what: logic (add-on registry) that passes add-ons' HTML strings through. 75 lines.
- gives: addonHome -> home (4); addonDrawer -> preview (4); addonPalette -> palette (9, data); addonNav -> router, menu-settings, palette (data); XICONS -> dom.icon. The add-on strings are OldHtml from 4 until 10.
- at import: nothing (loadAddons appends scripts when called, from main.ts).
- writes outside: `<script>` into head.
- actions: none (holds XA and XCHANGE, read by events.ts).
- keeps: ADDONS, XA, XCHANGE, XICONS (live for the whole session). No storage.
- hard: contract for 16 add-ons; `x.home`/`x.drawer` return strings.

## Stage 11

### app/web/src/immich-import.ts
- stage: 11
- what: page #/import/immich (tab of Import). 370 lines.
- needs: ensureFolderList (search, 3; datalist); IMMICH_KEY_HELP (settings, 8; string); `head` HTML passed in by import.ts (11).
- gives: viewImmich, stopImmich (import, 11).
- at import: none (timer only once opened).
- writes outside: view() only; all else inside #imm.
- actions: immOther immBack immRekey immAnother immCopy immRecount immNew immStop immForget. None by others.
- keeps: no storage; module form, d, editing, said, picks, sending, pausing, timer. #immSay role=status; role=alert lines (no id).
- apps: .card.
- hard: hand-keeps focus, typed boxes (moves DOM nodes over) and open details across each poll.

### app/web/src/import.ts
- stage: 11
- what: #/import[/google|/immich] page (Google/iCloud half; tab choice). 79 lines.
- needs: viewImmich (immich-import, 11; takes the head() HTML string), stopImmich.
- gives: viewImport (router, 9).
- at import: none (timer on draw, 12).
- actions: goImport, impStart, impStartPath, impCancel. Emitted by others: goImport (browse).
- keeps: module timer; S.imp. No storage, no live region (nav has aria-current).
- apps: .card.
- hard: 3 s poll redraws everything; focus restored only for the tabs (45, 64).

## Stays plain TypeScript

### app/web/src/b64.ts
- stage: stays
- what: logic only. 5 lines.
- gives: none (b64u/unb64u are data: login, push, security).

### app/web/src/boxes.ts
- stage: stays (stays plain .ts. The plan gives no stage to its field naming: proposed stage 3, with ui/Dialog)
- what: shared behaviour over overlays and form labels (no markup of its own). 79 lines.
- gives: onTop -> events.ts (9).
- at import: focusin on document (14); keydown Tab trap (46); MutationObserver on body, childList+subtree (69-79).
- writes outside: everything it touches is others': role, aria-modal, aria-label, tabindex and focus on `.modal-bg .vw .optpop .popmenu .themepop` (27-36); label.id and aria-labelledby on every `.field` input (63); returns focus by looking up `data-act` twins (40).
- keeps: WeakMap `from`, `labels` counter.
- hard: from stage 3 ui/Dialog owns focus while this observer also returns it (`.modal-bg` matches); attribute writes land inside components. ui/Dialog (3) marks itself so that boxes.ts does not return focus a second time; each hand-built box converts with its module; one dialog is reached at 10.

### app/web/src/dom.ts
- stage: stays ((looked at in 12); ui/Icon, Empty, PageHead twins from 1)
- what: shared helpers, some draw (icons, toasts, empty state, page dots, page search). 288 lines.
- needs: XICONS (addons; data). No markup imports.
- gives: icon, stateChip, howFix, emptyHTML, pageDots, pageRow, pageLink, snip (HTML; nearly every module and add-on, latest 11); toast, undoToast, copyText, guard (draw into body); pageSearch/pageSearchOff/pageSubmit (write #q). String forms needed by add-ons until 10, immich-import until 11.
- writes outside: toast/undoToast/copyText append to body (copyText into dialog[open]/.modal-bg); undoToast removes .vwsay,.toast.undo; pageSearch* write #q (index.html).
- actions: emits pageMenu (handled by filemenu, 3).
- keeps: ls() = localStorage "nasby.*"; UI format object; `searched` callback. .toast.undo/.vwsay role=status (no ids); plain toast() has no role.
- apps: .toast (toast, undoToast; also "has drawn" check).
- hard: `$`, `$$`, `$maybe` can't be imported into components (plan's second names come in 1).

### app/web/src/login.ts
- stage: stays ((decision 7))
- what: the sign-in page (login.html), own bundle. 260 lines.
- needs: signedIn, signedOut (signed-out), suggestName (signin-name): logic.
- gives: nothing exported.
- at import: whole IIFE (43): fetches, sets handlers on its own ids, may clear cookies (59) and stored data.
- writes outside: none (login.html is its own; replaces #code with a clone, 100).
- keeps: sessionStorage nasby.signin.to (39-41); cookies __Host-nasby_in / nasby_in removed (59). Live: #e role=alert (login.html).
- apps: not in the selector list (no match).
- hard: -

### app/web/src/marks.ts
- stage: stays (no markup)
- what: logic only (favorite/archive calls, toast). 53 lines.
- needs: dom.undoToast/toast (stay).
- gives: no markup (setMarks, canMark, markable, counted).
- keeps: `busy` set.

### app/web/src/shots.ts
- stage: stays ((plan lists it in 4). partsHTML needs a component twin at 4)
- what: logic only (Shot model) plus partsHTML. 83 lines.
- needs: pref logic.
- gives: partsHTML (preview 4, viewer 5). Rest is data: asShown, nasShot, immichShot, thumbAt, thumbOf, takenAt, veiled.

### app/web/src/signed-out.ts
- stage: stays
- what: logic only (forgetting at sign-out; also in the login bundle). 95 lines.
- gives: no HTML. signedOut, signedIn, sinceNow, toSignIn, forgotten, turnedAway.
- at import: replaces window.fetch :54-57 (not on /login); pagehide/pageshow :69; visibilitychange and focus :75; storage :79.
- writes outside: document.body.replaceChildren() (leaveNothing and the storage listener): removes the whole page, a mounted Svelte tree included, without unmounting.
- keeps: removes sessionStorage nasby.chat; localStorage nasby-push-at, nasby-places, *.recentSearches, *.sign, *.renamePattern; sets nasby-signed-out; deletes caches nasby-offline, nasby-pages-v1.
- hard: none to move; it must stay imported first.

### app/web/src/signin-name.ts
- stage: stays ((also in the login bundle))
- what: logic only (two input listeners on given fields). 9 lines.
- gives: no markup (nameFor, suggestName -> accounts-page, profile, login).
- writes outside: suggestName sets `login.value` on the caller's input.
- hard: a bound Svelte input won't see the programmatic value.

### app/web/src/squid.ts
- stage: stays (a custom element that works in any markup; its waiting line becomes ui/Wait in stage 1, which Apps needs)
- what: shared part: <nas-squid> custom element and the waiting block. 116 lines.
- gives: squidWait -> HTML (apps 1, analytics 2, search 3, photos 5, timeline 5); the element (index.html, pageload, player).
- at import: line 28 matchMedia query; line 112 customElements.define("nas-squid"); rAF loop only while one is connected.
- writes outside: only into itself.
- keeps: module `all`, frame, ids. .sqwait role=status (no id).
- apps: .sqwait inside #view counts as "#view>*" (drawn).
- hard: a Svelte component must treat the element's children as its own, not Svelte's.

### app/web/src/state.ts
- stage: stays ((setters and shared.svelte.ts arrive at stage 1))
- what: logic only (S, view(), page-change guards). 152 lines.
- gives: no markup.
- at import: builds S, reads localStorage `nasby.layout`.
- keeps: S for the session; `page opened address before`.
- hard: opening()/stillBefore compare `#view`'s first child; a Svelte page must keep that true.

### app/web/src/theme-early.ts
- stage: stays
- what: logic only, own script in <head>. 17 lines.
- at import: IIFE sets <html> data-mode, data-ink, data-side-ink and colour vars.
- writes outside: <html> only.
- keeps: reads localStorage nasby.mode, nasby.accentCss.
- apps: same keys and attributes the app sets.

### app/web/src/types.ts
- stage: stays
- what: types only. 119 lines.

## Every LATER dependency, and where it ends

Markup that a moved module shows through `ui/OldHtml` (a ledger line each), or a call into a module that is still old.

| Moved module (stage) | Needs | Kind | Ends at stage |
|---|---|---|---|
| analytics (2) | renderNav (router) | call | 9 |
| search (3) | nasTile, photoTile (photos) | markup | 5 |
| preview, the drawer (4) | facesInPhoto (people) | markup | 5 |
| preview (4) | cameraRows, detailRows (photos) | markup | 5 |
| preview (4) | remindersHTML (automations) | markup | 5 |
| preview (4) | inPlace, openPlayer (player) | the video player | 6 |
| preview (4) | addonDrawer (add-ons) | markup | 10 |
| home (4) | addonHome (add-ons' cards) | markup | 10 |
| status, the Status page (5) | poolsCard (storage) | markup | 8 |
| status (5) | backupCard, drivesCard (its own, moved with Settings) | markup | 8 |
| status (5) | backupsReload (settings) | call | 8 |
| status (5), and every moved page that redraws the menu | renderNav, renderSideFoot (router) | call | 9 |
| viewer (5) | inPlace (player): it drives a `<video>` the viewer passes in | call | 6 |
| music (6) | refreshPending (main) | call (stays logic) | 9 |
| connections (8) | A.wzSaveQuiet (events) | call | 9 |
| settings, push (8) | setAsk (tips), which takes a string of HTML | string | 9 |
| router (9) | viewImport; add-ons' pages | pages drawn as strings | 11; 10 |
| events (9) | addonChange, XA (add-ons) | call | 10 |

Settled by moving a stage or splitting, so no longer LATER: History (5, not 2), Cleanup (7), Similar (5), the Options row (ui/PageHead from 1), `rerenderItems` (3), the forms of `prefs.ts` (8), `dueAct` (plain logic).

**The other way round, string forms kept until stage 10** for add-ons (and for old pages until they move), each compared with its component: `thumbHTML` and `money` (items), `dlRow` (deadlines), `homeCard` (home), the `sketch` helpers. `holdRowHTML` (changes) until Home moves in 4. `squidWait` keeps its string; its component twin is `ui/Wait`. `closePreview` and `stillOpen` stay exported.

## Every writer into markup it did not draw

Appending a box of its own to `body` isn't listed: that stays allowed. "Stage" is when this writer has to change.

| Writer | Writes | Stage |
|---|---|---|
| `tasks.ts` | replaces the task row in the router's sidebar card | 1 |
| `trash.ts` trButtons | its buttons wherever they are, filemenu's menu copy too | 1 |
| `router.ts` addOptsButton | the Options button into a page's `.toolbar` | 1 for each moved page (PageHead draws it); gone at 9 |
| `signed-out.ts` | empties the whole page without unmounting anything | 1 (the host unmounts first) |
| `items.ts:26` | replaces a broken `img` in anyone's markup (also music's, by the same listener) | 3 |
| `items.ts` growing list | inserts before any `.growmark`, observes others' grids (Library, add-ons) | 3 (`GrowingList`) |
| `items.ts` selection bar | `.bulkbar` on `body`, shared with Albums and Timeline | 3 (`SelBar`) |
| `items.ts:231` | ticks any row | 3 |
| `events.ts` rerenderItems | rewrites `#results` and every toolbar of Browse and Search | 3 |
| `preview.ts` (also line 219) | replaces rows, tiles and cards of lists when the open file changes | 3 (`patchItem`) |
| `filemenu.ts:191` | a span of the Select button from a page's toolbar | 3 |
| `browse.ts` | drop handlers and a class left on `#view`; closes any `.bmore[open]` | 3 |
| `boxes.ts` | roles, names, `tabindex` and focus on every box and field | 3 proposed (the plan gives none) |
| `preview.ts` showMarked | covers sensitive tiles of others | 4 |
| `people.ts` faceName, faceWrong | the drawer's `#pvfaces` | 4 |
| `automations.ts` showReminders | the drawer's `#pvrem` | 4 |
| `archive.ts` | fills the drawer's `#pvarc`, sets its handlers, disables a button of the drawer | 4 |
| `offline.ts:63` keptButton | the words of a button drawn by the file menu or the drawer | 4 |
| `people.ts` | rewrites `data-act` on photo tiles (line 63) | 5 |
| `photos.ts` | swaps `.sens` for `.unsens` on any tile, appends `video` to tiles of five modules, puts a note before the timeline | 5 (tiles drawn by `ui/` from 3 must stand this until then) |
| `albums.ts`, `timeline.ts` | remove the selection bar, close `.bmore` | 5 |
| `safety.ts` integrity card | replaces `#intgcard` on Status | 5 |
| `status.ts` | `backupsReload` redraws a part of Settings | 8 |
| `player.ts` | pauses music's `audio`; sets source and handlers on a video drawn by the drawer or viewer | 6 |
| `prefs.ts` prefReset, putBack, showTicks | boxes of Settings and of the menu editor | 8 |
| `menu-settings.ts` | `inert` on Settings' sections; listens to `prefs.ts`'s boxes | 8 |
| `settings-search.ts` | moves the fields of every part | 8 |
| `connections.ts` | answers into `#mailMsg`, `#svcMsg`; shows and hides `[data-for]` anywhere | 8 |
| `search.ts` detect | `#detectMsg` and boxes in Settings | 8 |
| `offfiles.ts:55` | replaces a box of security's part | 8 |
| `security.ts` reach lines | into phone's `#ulWho` (and `phone.ts` draws them) | 8 |
| `movein.ts` | replaces `#mvbox` inside Settings; Settings inserts into its wizard | 8 |
| `storage.ts` | puts the old `#exclf` back into a redrawn part | 8 |
| `updates.ts` | `#updStatus`, `#sysbox` inside Settings | 8 |
| `updates.ts` pill | `#updPill` in the top bar | 9 |
| `appearance.ts` (lines 96, 154) | every appearance swatch and `#wz`; the theme box into the top bar | 8 |
| `accounts-page.ts` | the account button's face and its menu in the top bar | 9 |
| `tips.ts`, `push.ts` (through setAsk) | the frame's `#tip` | 9 |
| `events.ts` change and Escape chains | ticks and boxes of pages; clicks and removes menus | 7 (Review), 8 (Settings), 9 (the rest) |
| `main.ts` closeBoxes, navGroup | removes every box by clicking it; folds the sidebar's groups; hides `#vtip` | 9 (boxes: one by one with their modules, done at 10) |
| `pageload.ts` | a class on every child of `#view`; replaces the page with its failure words | 9 (allowed once `leavePage()` has run) |
| `search.ts`, `timeline.ts`, `dom.ts` pageSearch | the top search box `#q` in the frame | 9 |
| `dom.ts` toast | removes the toast before it | stays |
| `recipes` rcDel | removes its own row by a document-wide selector | 10 |

## Every live region

What a screen reader is told. Each must be there, and still be the same element when its words change, after its module moves.

| Where | Region | Stage |
|---|---|---|
| `dom.ts` | the toast (`.toast`, in the viewer `.vwsay`): `role=status` | stays |
| `index.html` | the first wait (`.sqboot`): `role=status` | 9 |
| `squid.ts` squidWait | `.sqwait`: `role=status` | 1 (`ui/Wait`) |
| `check.ts` | `#ckhead`: `role=status` | 2 |
| `items.ts` | the selection bar's count (`.bulkbar strong`): `role=status` | 3 |
| `archive.ts` | `#arcjobtext` (`aria-live`), `#arcpwerr` (`role=alert`), "Looking inside…" (`role=status`) | 4 |
| `preview.ts` | `.pvsay` over the video: `role=status` | 4 |
| `details.ts` | `.edwhy` (`role=alert`), `.edsub` of the place box (`aria-live`) | 4 |
| `filters.ts` | "Looking for what can be chosen…": `role=status` | 4 |
| `viewer.ts` | `.vwzoom` (`aria-live`), `.vwnote` (`role=status`), why a press in one of its panels failed (`role=alert`) | 5 |
| `timeline.ts` | `.tlfail`: `role=alert` | 5 |
| `player.ts` | `.vpspin`: `role=status` | 6 |
| `review.ts` | `#rvseln`: `aria-live` | 7 |
| `accounts-page.ts` | `.err` of a box and `#acErr`: `role=alert` | 8 |
| `signin-service.ts` | `.err` lines: `role=alert` | 8 |
| `profile.ts` | `#prErr`: `role=alert` | 8 |
| `pageload.ts` | the squid's words, "Still loading…" (`role=status`), the failure line (`role=alert`) | 9 |
| `addons/assistants` | "Waiting for it to connect" (`.aswait`): `role=status` | 10 |
| `immich-import.ts` | `#immSay` (`role=status`), two progress bars, two `role=alert` lines | 11 |
| `login.html` | `#e`: `role=alert` (the sign-in page doesn't move) | stays |
