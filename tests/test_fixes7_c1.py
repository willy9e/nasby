"""What the last look at the web app before 0.27.0 left as older: its pages, boxes and keys. The web app has no tests of its own, so
what only a browser runs is pinned here by reading its source (as test_last_look_web.py does), and whatever it leans on at the NAS
is run for real."""
import os
import re
import zipfile

import pytest
from conftest import ROOT, client, reset_db
from test_accounts_admin import _lock, nas  # noqa: F401
from test_last_look_eyes import _holds


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own."""
    from nasby import config, memo
    reset_db()
    t = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    memo.forget()
    yield t
    memo.forget()


def _file(rel, body=b"a letter"):
    """A file on the NAS that Nasby knows. Its number."""
    from nasby import config, db, scanner
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    with db.connect() as c:
        scanner.index_one(c, rel)
        return c.execute("SELECT id FROM items WHERE path = %s", (rel,)).fetchone()["id"]


def _ok(r):
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _css():
    with open(os.path.join(ROOT, "app", "nasby", "static", "app.css"), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


# ---------------------------------------------------------------- Settings
def test_what_is_typed_while_settings_are_being_saved_stays_in_its_box():
    """Save sends what the page holds as it's pressed, and draws the page again once the NAS has answered. On a slow NAS that takes a
    while: a line added to the categories meanwhile was gone with the old page, and the message said “Saved”. What a box holds at the
    press is noted, and a box that holds something else when the page is drawn again keeps it, as a part that's drawn again by itself
    keeps what's typed in it. Whoever is still typing goes on typing: the box drawn in that one's place has the cursor where it was."""
    st, sec = _src("settings.ts"), _src("security.ts")
    save = _part(sec, "  wzSave: el => ", "\n  }),")
    # noted as it's pressed, before anything is sent, and handed to the page that's drawn again
    assert re.search(r"\bsince = typedSince\(\)", save) and save.index("typedSince()") < save.index("await ")
    assert "viewSettings({}, S.step, since)" in save
    assert re.search(r"export async function viewSettings\(params: Params, rest\?: string, since\?: \(\) => Box\[\]\) \{\n  if \(parseHash\(\)\.route === \"settings\"\) return viewSettingsGroup\(rest, params, since\);", st)
    # what counts as typed since: a box of the page that holds something else than at the press; one that was drawn after it, than it was drawn with
    since = _part(st, "export function typedSince()", "\n}\n")
    assert "const sent = new Map(pageBoxes().map(b => [b, held(b)]));" in since
    assert "return () => pageBoxes().filter(b => sent.has(b) ? held(b) !== sent.get(b) : typedIn(b));" in since
    group = _part(st, "export async function viewSettingsGroup(", "\n}\n")
    draw = group.index("view().innerHTML = `<div class=\"setwrap\">\n    ${setNavHTML(gk)}\n    <div class=\"setmain\">${searchBoxHTML()}")
    # read before the page goes, and put into the boxes that are drawn in their places: as a part that's drawn again by itself does it
    assert 0 < group.index("const typed = since?.() ?? [], twin = sameBox(), typing = since ? typingAt(twin) : null;") < draw
    back = group.index("const kept = typed.map(was => { const now = twin(was); if (now instanceof HTMLInputElement && was instanceof HTMLInputElement "
                       "&& now.type === \"checkbox\") now.checked = was.checked; else if (now) now.value = was.value; return now; });")
    # "More options" is folded away as the page is drawn: what was typed in there is in sight again, and the cursor is back
    assert draw < back < group.index("tuck()", draw) < group.index("for (const now of kept) if (now) unfold(now);") < group.index("typing?.();")
    typing = _part(st, "function typingAt(", "\n}\n")
    assert "b === document.activeElement" in typing and "unfold(now); now.focus();" in typing and "now.setSelectionRange(sel[0], sel[1])" in typing
    # of two boxes with one name (where the off-site copy goes) each is itself again
    assert "`${nameOf(b)} ${all.filter(x => nameOf(x) === nameOf(b)).indexOf(b)}`" in _part(st, "function sameBox()", "\n}\n")


def test_a_setting_that_isnt_shown_yet_is_found_where_it_is_chosen():
    """“Find a setting” finds the off-site copy's bucket, a chat's number or a settings file's passphrase also while they're folded away,
    until a place, an app or a tick says that they're needed. The hit opened the right part of Settings and pointed at nothing. Each of
    those parts names the choice that shows it, and that's what is brought into sight and pointed out. (So it is when Save refuses what's
    in such a box.) What nothing can show, as the mail account for an Admin, leads to the top of its part."""
    find = _src("settings-search.ts")
    sight = _part(find, "function inSight(box: HTMLElement) {", "\n}\n")
    assert 'const unseen = (e: Element) => e.closest<HTMLElement>("[hidden], .hidden");' in find
    assert "const away = unseen(box); if (!away) return box;" in sight
    assert '$maybe(`[data-k="${by}"], #${by}`, sec)?.closest<HTMLElement>(".field, label")' in sight and "return choice && !unseen(choice) ? choice : sec ?? box;" in sight
    up = _part(find, "export function bringUp(", "\n}\n")
    assert up.index("const at = inSight(box)") < up.index("p instanceof HTMLDetailsElement") < up.index("at.scrollIntoView(") and "box." not in up
    assert ".field.found,label.found,h3.found," in _css()                 # a tick is pointed out by its label
    # each part that's folded away until something is chosen, and that choice
    conn, sec, st = _src("connections.ts"), _src("security.ts"), _src("settings.ts")
    alerts = re.findall(r'<div class="field \$\{[^}]*\}" data-for="[^"]*"([^>]*)>', conn)
    assert alerts == [' data-by="notify_provider"'] * 3 and conn.count("data-for=") == 3 and '<select data-k="notify_provider" ' in conn
    for part in ("offS3", "offSftp", "offCommon"):
        assert re.search(rf'<div \$\{{[^}}]*\}} id="{part}" data-by="offsite_kind">', sec), part
    assert '<select data-k="offsite_kind" ' in sec
    assert '<div id="cfgPhrase" data-by="cfgSecrets" hidden ' in st and '<input type="checkbox" id="cfgSecrets">' in st


# ---------------------------------------------------------------- a file's details
def test_two_tags_typed_one_right_after_the_other_both_stay():
    """A file's tags go to the NAS all together. A second tag typed before the NAS had answered the first went out with the list from
    before the first, and took that one off again, though both said “Saved”. Each change is made to what the file has by then, read
    again first, and is through before the next begins, as the options are saved. It's for the file it was typed at, whichever is
    open by its turn. The box is empty for the next one as soon as Enter is pressed, and what's typed there meanwhile stays when the
    details are drawn again with the new tag."""
    web = _src("preview.ts")
    assert re.search(r"^import \{[^}]*\binTurn\b[^}]*\} from \"./prefs\";$", web, re.M)
    change = _part(web, "const changeTags = ", "\n\n")
    assert "guard(() => inTurn(async () =>" in change
    # read again, changed, sent to that file: in that order, inside the one turn
    assert re.search(r"saveItem\(\{ tags: how\(\(await api<Item>\(\"/api/items/\" \+ id\)\)\.tags \?\? \[\]\) \}, true, id\)", change)
    save = _part(web, "export async function saveItem(", "\n}\n")
    assert 'await api<Item>("/api/items/" + (id ?? need(S.current).id), { method: "PATCH", body: patch });' in save
    opened = _part(web, "export async function openPreview(", "\n}\n")
    box = _part(opened, '$("#pvtag").onkeydown = e => {', "\n  };")
    # the file whose details these are, not whichever is open when the NAS gets to it
    assert "changeTags(it.id, now => [...now, v])" in box and "S.current" not in box
    assert box.index('box.value = "";') < box.index("changeTags(")
    assert "if (!ok && box.isConnected && !box.value) box.value = v;" in box          # it wasn't saved: the word is back, to try again
    assert "rmTag: el => { const id = S.current?.id; if (id) changeTags(id, now => now.filter(t => t !== el.dataset.v)); }," in web
    # the same file's details drawn again: the tag that's being typed is in the new box
    typing = 'const typing = stillOpen(id) ? $maybe<HTMLInputElement>("#pvtag")?.value : "";'
    assert opened.index("if (n !== asked) return;") < opened.index(typing) < opened.index("S.current = it;") < opened.index("pv.innerHTML = `")
    assert opened.index('$("#pvtag").onkeydown = e => {') < opened.index('if (typing) $<HTMLInputElement>("#pvtag").value = typing;')


def test_a_file_pressed_while_the_open_one_is_being_deleted_opens():
    """The open file was deleted, and another one pressed before the NAS had answered. When the answer came the details were closed, as
    they are for a file that's gone, and that counted against the file that was on its way: it didn't open, and had to be pressed
    again. The same after a rename, and after anything else that draws the details again (a tag, a password, “Make searchable”):
    that asked for the first file once more, and the one pressed since never came. While another file's details are on their way,
    the ones on the screen aren't the open ones any more: they are left alone, and the others come in their place."""
    web = _src("preview.ts")
    opened = _part(web, "export async function openPreview(", "\n}\n")
    # which file is on its way is known from the press until its answer, or until the next press
    ask = opened.index("coming = id;")
    assert ask < opened.index("const n = ++asked, it = await api<Item>(\"/api/items/\" + id).finally(() => { if (n === asked) coming = null; });")
    assert 'export const stillOpen = (id: number) => $("#pv").classList.contains("open") && S.current?.id === id && (coming ?? id) === id;' in web
    # closed by hand, or with the page: nothing is on its way any more
    assert "export function closePreview() { asked++; coming = null;" in web
    # what closes the details of a file that's gone, and what draws them again, asks first
    for button, after in (("fsRenameItem", "fsRenameFolder"), ("fsTrashItem", "fsTrashSel")):
        assert "if (stillOpen(id)) closePreview();" in _part(_src("browse.ts"), f"  {button}:", f"  {after}:")
    assert "if (reopen && stillOpen(it.id)) { await openPreview(it.id);" in _part(web, "export async function saveItem(", "\n}\n")


# ---------------------------------------------------------------- the search box
def test_the_suggestions_go_when_the_search_is_sent():
    """Enter in the search box opened the results, and the list of suggestions stayed lying over them until something was clicked.
    Typed fast, the list even came after the results: suggestions that were still on their way were drawn when they arrived. The
    list goes as the search is sent, and what closes it also drops what's on its way: after Escape or a click elsewhere too."""
    search, events = _src("search.ts"), _src("events.ts")
    sent = _part(events, '$("#qform").addEventListener("submit", e => {', "\n});")
    assert "closeSuggest();" in sent and re.search(r"^import \{[^}]*\bcloseSuggest\b[^}]*\} from \"./search\";$", events, re.M)
    # the ones that are being waited for (the NAS hasn't answered), and the ones that are about to be asked for (the last letter was just typed)
    assert 'export function closeSuggest() { clearTimeout(sugT); sugSeq++; document.getElementById("sugbox")?.remove(); sugIdx = -1; }' in search
    suggest = _part(search, "async function suggest(", "\n}\n")
    assert suggest.index("const seq = ++sugSeq;") < suggest.index("await api<Suggestions>(") < suggest.index("seq !== sugSeq") < suggest.index("sugBox().innerHTML = `${files")
    assert "sugT = setTimeout(() => guard(() => suggest(q))" in search


def test_nothing_is_asked_for_that_an_account_kept_to_folders_cant_have():
    """The lists of the filters, Immich's photos, the saved searches and what waits in Review come from everybody's files, and the NAS
    refuses them to an account that's kept to some folders. The page asked for them all the same: two of them with every search, two as
    it opened, and one of those again every minute. Nobody saw any of it. Search still has its boxes for a date, a size and a folder."""
    from nasby import rights
    kept = {p: rights.need_for("GET", p).limited for p in ("/api/facets", "/api/photos", "/api/saved", "/api/stats", "/api/search", "/api/suggest", "/api/folders")}
    assert [p for p, may in kept.items() if not may] == ["/api/facets", "/api/photos", "/api/saved", "/api/stats"]
    search, main = _src("search.ts"), _src("main.ts")
    assert search.count('"/api/photos?q="') == 1 == search.count("loadPhotoStrip(q)") and "photos: q && S.cfg.immich && !limited() ? loadPhotoStrip(q) : null," in search
    assert "const q = params.q;" in _part(search, "export async function loadSearch(", "\n}\n")
    facets = _part(search, "export async function loadFacets() {", "\n}\n")
    assert 'const f = limited() ? none : await api<Facets>("/api/facets?" + qs(p)).catch(() => none);' in facets and search.count('"/api/facets?"') == 1
    boxes = _src("pages/Search.svelte")          # drawn whatever lists there are, so also with none
    assert all(f'data-k="{k}"' in boxes for k in ("date_from", "date_to", "size_min", "size_max", "folder")) and "ensureFolderList();" in facets
    assert 'S.saved = limited() ? [] : await api<SavedSearch[]>("/api/saved")' in main and main.count('("/api/saved")') == 1
    pending = _part(main, "export async function refreshPending() {", "\n")
    assert pending.index("if (limited()) return;") < pending.index('"/api/stats"') and main.count('"/api/stats"') == 1


# ---------------------------------------------------------------- a page's own buttons
def test_a_pages_options_button_is_back_when_the_page_has_drawn_itself_again():
    """The button is put into a page's bar once the page has opened. A page draws itself again after much that's done on it (an
    option changed in that very box, an Undo in History, a page of a PDF ticked, a file put back from the Trash), and the button
    went with what was there before: it was gone until the page was opened again. It's put back whenever what the page shows was
    replaced. Not while a page is still opening: what it draws first may be no more than “Loading…”."""
    web = _src("router.ts")
    assert 'new MutationObserver(() => { if (optsFor) addOptsButton(optsFor); }).observe($("#view"), { childList: true });' in web
    assert re.search(r'^let optsFor = "";', web, re.M)
    render = _part(web, "export async function render() {", "\n}\n")
    # from the moment another page begins to open the old one's button isn't put anywhere, and the new one's from when it has opened
    start, opened = render.index('optsFor = "";'), render.index("addOptsButton(route); optsFor = route;")
    assert start < render.index("asksProfile()") < render.index("await guard(() => fn(params, rest));") < render.index("if (!here()) return;") < opened
    assert render.count("optsFor = ") == 2
    # a page that draws its own button doesn't get a second
    assert 'if (!PAGE_SECTION[route] || $maybe("#view .pdots, #view .optbtn")) return;' in _part(web, "export function addOptsButton(", "\n}\n")


# ---------------------------------------------------------------- boxes and keys
def test_escape_takes_the_box_on_top_and_what_was_put_on_a_pdfs_page_stays():
    """“Type on the page” and “Sign” lie over the box of a PDF's page. Escape took that one away, the lower of the two: “Add it” then
    put the words on a page that wasn't shown any more, and Save stayed off until something else was changed. Escape takes the one on
    top. When it's the page's own box that goes, by Escape or by Back, what was put on the page is on it, and can be saved, as with
    Done."""
    events, pdf = _src("events.ts"), _src("pdf.ts")
    # the last one on the page lies on top (they're put at its end), and goes as a click beside it would take it: its question gets a no
    escape = _part(events, "const escapeBox = () => {", "\n};\n")
    assert "const box = onTop()" in escape and 'export const onTop = () => $$(SHUT).pop();' in _src("boxes.ts") and "if (box.dataset.once === undefined) { box.click(); box.remove(); }\n  return true;" in escape
    keys = _part(events, 'document.addEventListener("keydown", e => {', "\n});")
    # one thing at a time, with keyboard shortcuts on or off: what's under a box waits for the next Escape
    assert 'if (!pref("ui.shortcuts")) { if (e.key === "Escape" && !escapeBox() && $("#pv").classList.contains("open")) closePreview(); return; }' in keys
    assert 'if (e.key === "Escape" && !escapeBox()) { if ($("#pv").classList.contains("open")) closePreview(); else closeFacets(); }' in keys
    assert ".modal-bg" not in keys
    page = _part(pdf, "function markPage(i: number) {", "\n}\n")
    assert "const done = () => { bg.remove(); if (JSON.stringify([p.turn, p.marks]) !== before) changed = true; redraw(); };" in page
    assert '$("#pmOk", bg).onclick = done;' in page
    # pressed by Escape or by Back only: a mark that's dragged past the page's edge ends in a real click beside the box
    assert "bg.onclick = e => { if (e.target === bg && !e.isTrusted) done(); };" in page
    assert "b.click(); b.remove();" in _part(_src("main.ts"), "function closeBoxes() {", "\n}\n")


def test_what_lies_over_the_page_says_so_and_takes_the_focus_and_gives_it_back():
    """With the keyboard alone, or with the page read out, a box over the page was as good as not there: it wasn't said to be one, the
    focus stayed on the page behind it, and was lost once it closed. Boxes are made in some thirty places, so it's done for all of them
    in one, as they come onto the page and go. The focus isn't given back over another page (Back, an entry of the palette): the search
    box would have opened its list there."""
    boxes = _src("boxes.ts")
    assert 'import "./boxes";' in _src("main.ts")
    assert 'const OVER = ".modal-bg, .vw, .optpop, .popmenu, .themepop";' in boxes
    came = _part(boxes, "function comes(over: HTMLElement) {", "\n}\n")
    assert 'box.setAttribute("role", "dialog");' in came and 'if (over.matches(SHUT)) box.setAttribute("aria-modal", "true");' in came
    assert 'box.querySelector("h1, h2, h3, b")' in came and 'box.setAttribute("aria-label", name);' in came
    # not when its maker has put the focus into its first field already
    assert came.index("if (over.contains(document.activeElement)) return;") < came.index("box.tabIndex = -1; box.focus({ preventScroll: true });")
    # what had it is known from the moment it went in, whoever put it there
    into = _part(boxes, 'document.addEventListener("focusin", e => {', "\n});")
    assert "if (!over || from.has(over)) return;" in into and "from.set(over, whence(e.relatedTarget));" in into
    whence = _part(boxes, "export function whence(", "\n}\n")
    assert ": el, at: location.hash }" in whence
    # what was pressed in Browse's or Search's More is hidden once that has closed: back to More itself
    assert 'el.closest(".bmore")' in whence and 'more ? more.querySelector("summary")' in whence
    assert 'el.closest(".popmenu")' in whence and "(menu && from.get(menu)) ||" in whence       # its entry's gone with it: back to the menu's own button
    # a box that opened from a folder's menu came before the menu went: the menu has to give the focus back first, or nobody knows where it was
    assert boxes.index("x.matches(OVER) && !x.isConnected) goes(x);") < boxes.index("for (const x of m.addedNodes) {") < boxes.index("if (x.matches(OVER)) comes(x);")
    gone = _part(boxes, "export function giveBack(was: Was) {", "\n}\n")
    # a box that a component draws does both by itself (tests/browser/test_rename_box.py): here it isn't done once more
    assert 'if (was && !over.matches("[data-dialog]")) giveBack(was);' in _part(boxes, "function goes(over: HTMLElement) {", "\n}\n")
    dialog = _src("ui/Dialog.svelte")
    assert "const was = whence(document.activeElement);" in dialog and "return () => giveBack(was);" in dialog and dialog.count("data-dialog onclick") == 1
    assert "was.at !== location.hash || (document.activeElement && document.activeElement !== document.body)" in gone
    # the page behind an options box is drawn again with every change: its button is another one by the time the box closes
    assert "(was.el.isConnected ? was.el : twin(was.el))?.focus({ preventScroll: true });" in gone
    assert re.search(r'const twin = \(b: HTMLElement\) => b\.dataset\.act \? .*Object\.entries\(b\.dataset\)\.every\(\(\[k, v\]\) => x\.dataset\[k\] === v\)\) : ', boxes)
    # three dots that a component draws have no name to go by, and there's one of them on a page (tests/browser/test_trash.py changes an option)
    assert ': b.matches(".pdots") ? $$("#view .pdots")[0] : undefined;' in boxes
    # the two that have no heading, or one that isn't theirs
    assert 'pop.setAttribute("aria-label", "Appearance");' in _src("appearance.ts") and '<div class="modal moremenu" aria-label="More">' in _src("events.ts")
    # Tab stays in the one that has to be closed first, and "/" doesn't lead out of it into the search box behind
    assert 'const SHUT = ".modal-bg, .vw";\nexport const onTop = () => $$(SHUT).pop();' in boxes
    assert re.search(r'if \(e\.key !== "Tab"\) return;\n  const over = onTop\(\); if \(!over\) return;', boxes)
    assert re.search(r'if \(e\.key === "/" && .* && !onTop\(\)\) \{ e\.preventDefault\(\); \$\("#q"\)\.focus\(\); \}', _src("events.ts"))
    assert "new MutationObserver(" in boxes and ".observe(document.body, { childList: true, subtree: true });" in boxes
    # Escape closes a folder's menu, a page's options and the colors too, with keyboard shortcuts on or off (both ask escapeBox), and a photo
    # on the whole screen before the file's details that stand open beside the page: it took both
    events = _src("events.ts")
    escape = _part(events, "const escapeBox = () => {", "\n};\n")
    assert 'const box = onTop() ?? $maybe<HTMLElement>(".popmenu, .optpop, .themepop"); if (!box) return false;' in escape
    assert 'if (box.matches(".themepop")) themeMenu();' in escape           # its button is lit while it's open
    assert '$maybe(".themepop")' not in _part(events, 'document.addEventListener("keydown", e => {', "\n});")
    # a folder's menu near the foot of the window opens over its button, not past the edge, and says whose it is
    menu = _part(_src("filemenu.ts"), "export function popMenu(", "\n}\n")
    assert menu.index("document.body.appendChild(m);") < menu.index("m.offsetHeight") < menu.index("m.style.top = ")
    assert "below + h > floor - 8 ? (above >= 8 ? above : Math.max(8, floor - 8 - h)) : below" in menu
    assert 'm.setAttribute("role", "menu"); m.setAttribute("aria-label", label);' in menu
    assert 'b.getAttribute("aria-label") ?? ""' in _part(_src("filemenu.ts"), "function openFrom(", "\n}\n")


def test_a_box_one_types_in_has_a_name_and_the_window_the_pages():
    """Some 150 boxes of Settings, a file's details, forms and the add-ons' pages stand under a label that isn't tied to them: read out,
    they were “edit text” one after the other. Each is named by its label as it comes onto the page. The ones without a label say
    themselves what they are. And the window's title was “Nasby” on every page: it's the open page's name now."""
    boxes = _src("boxes.ts")
    named = _part(boxes, "function nameFields(root: Element) {", "\n}\n")
    assert '".field > label:not([for])"' in named and "if (label.control) continue;" in named          # one that has its box inside is tied to it
    assert 'c.closest(".field") === label.parentElement' in named and "!c.labels?.length" in named
    assert '!c.matches("[aria-label], [aria-labelledby], [title], [type=hidden]")' in named
    assert 'c.setAttribute("aria-labelledby", label.id);' in named
    assert "if (x.firstElementChild) nameFields(x);" in boxes                    # whatever is drawn, also a part that's drawn again by itself
    # the ones that stand on their own
    review, search = _src("review.ts"), _src("pages/Search.svelte")
    with open(os.path.join(ROOT, "app", "nasby", "static", "index.html"), encoding="utf-8") as f:
        page = f.read()
    assert '<input id="q" type="search" aria-label="Search everything" ' in page
    assert 'el.setAttribute("aria-label", on ? "Search photos" : "Search everything");' in _src("timeline.ts") and 'data-act="actQ" aria-label="Filter by file, address or browser" ' in _src("security.ts")
    assert '<input type="checkbox" class="ck rvck" value="${s.id}" aria-label="Select ${esc(' in review
    assert re.search(r'<input class="grow rvto" aria-label="Where it goes" ', review)
    for at, name in (("size_min", "Size in MB, at least"), ("size_max", "Size in MB, at most"), ("folder", "Folder")):
        assert re.search(rf'<input [^\n]*data-k="{at}" [^\n]*aria-label="{name}"', search), at
    assert '<button class="ghost" aria-label="Close the filters" ' in search
    assert '<select id="albPick" aria-label="Album" ' in _src("albums.ts") and '<select id="bcat" aria-label="Category" ' in _src("items.ts")
    conn = _src("connections.ts")
    assert 'export function copyBox(id: string, text: string, rotate?: string, name = "Link") {' in conn and 'aria-label="${esc(name)}"' in conn
    # the title: every page of the menu by its name there, the others by one of their own
    router = _src("router.ts")
    assert 'document.title = name ? `${name} · Nasby` : "Nasby";' in router
    render = _part(router, "export async function render() {", "\n}\n")
    assert render.index("!mayOpen(route)") < render.index("nameWindow(name);") < render.index("await guard(() => fn(params, rest));")
    pages = _part(render, "const pages: Record<", ";\n")
    menu = set(re.findall(r'\["(\w+)", "', _part(router, "export const NAV = [", "\n];")))
    own = set(re.findall(r"(\w+): \"", _part(router, "const PAGE_NAME: Record<string, string> = {", "};")))
    assert len(menu) > 25 and set(re.findall(r"[{,] (\w+): ", pages)) - {"kind"} <= menu | own


# ---------------------------------------------------------------- on a phone
def test_on_a_phone_the_open_tab_is_in_sight_and_a_tick_stands_beside_its_words():
    """Photos, Videos, Map, People and Albums share one item of the menu. On a phone their tabs are a row that's wider than the screen: with
    Albums open, its own tab was cut off at the edge. The open one is brought into the row when a page opens, before the page is put at its
    top (a page that's being read would jump), as Settings does it with its groups. In a page's options and in “Tell me about” every tick was
    as wide as its words and stood over them. And on the narrowest phones Home's cards were a little wider than the page."""
    web, css = _src("router.ts"), _css()
    assert 'const tabInRow = () => $maybe("#mergetabs .on")?.scrollIntoView({ inline: "center", block: "nearest" });' in web
    render = _part(web, "export async function render() {", "\n}\n")
    assert render.index("renderNav(route); tabInRow();") < render.index("window.scrollTo(0, 0);")
    assert web.count("tabInRow()") == 1                         # not whenever the menu is drawn, as it is every minute: the row may have been moved by hand
    # a box to type in is as wide as its field, and its label a line of its own above it. A tick is neither
    assert ".field label{display:block;" in css and ".field select,.field input,.field textarea{width:100%}" in css
    assert ".field input:is([type=checkbox],[type=radio]){width:auto}.field label:is(.chip,.chk,.row){display:flex}" in css
    assert "\ninput:is([type=checkbox],[type=radio]){flex:none}" in css          # nor does it get smaller where its words take two lines
    prefs, conn, form = _src("prefs.ts"), _src("connections.ts"), _src("form.ts")
    assert '<label class="chip check"><input type="checkbox" data-pref=' in prefs and '<label class="chk"><input type="checkbox" value=' in conn
    assert '<label class="row"><input type="checkbox" ' in form and '<label class="row"><input type="radio" ' in form
    # columns that are wider than the narrowest phone's page are no wider than that
    assert ".hgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));" in css


def test_a_long_name_in_homes_greeting_goes_on_a_line_of_its_own():
    """Beside “Good afternoon, Maximiliana-Alexandrina” there's little room left in a narrower window. Such a name goes on a line of its own,
    as on a phone. The search box is a round button beside it, which no rule makes wider."""
    css = _css()
    lines = ".hello h2{white-space:normal;text-wrap:balance;overflow-wrap:anywhere}"
    for width in (375, 521, 600, 768, 821, 834, 900, 1100):
        now = _holds(css, width)
        assert lines in now and ".top.greets .q{min-width:" not in now, width
    assert lines not in _holds(css, 1280)              # there's room for it


# ---------------------------------------------------------------- History
def test_a_deletion_that_was_put_back_has_no_undo_left(cl):
    """Putting something back from the Trash is a line of its own in History, with an Undo of its own. The line of the deletion kept its
    Undo beside it, which could only say that there's nothing there any more. It's undone by then, and says so, as if its own Undo had
    been pressed, whenever that was: also what was put back before Nasby knew this."""
    def past(**more):
        return [(m["from_path"], m["to_path"], bool(m["undone_at"])) for m in _ok(cl.get("/api/moves", params={"days": 90, **more}))]

    def undo(n):
        return _ok(cl.post(f"/api/moves/{_ok(cl.get('/api/moves'))[n]['id']}/undo"))["path"]
    at, there = "C1/Docs/a.txt", "_to_delete/C1/Docs/a.txt"
    gone, back = (at, there), (there, at)
    _ok(cl.post("/api/fs/trash", json={"item_ids": [_file("C1/Docs/stays.txt")]}))
    stays = ("C1/Docs/stays.txt", "_to_delete/C1/Docs/stays.txt", False)                # one that's still in there can be taken back
    letter = _file(at)
    _ok(cl.post("/api/fs/trash", json={"item_ids": [letter]}))
    assert past() == [(*gone, False), stays]
    _ok(cl.post("/api/trash/restore", json={"paths": [there]}))
    assert past() == past(whole=1) == [(*back, False), (*gone, True), stays]            # as the page asks, and as the iPhone app does
    rows = _ok(cl.get("/api/moves"))
    assert rows[1]["undone_at"] == rows[0]["moved_at"]                                  # since then
    # the putting back undone: a file goes into the Trash by a new line, and the first deletion stays done with
    assert undo(0) == there and past() == [(*gone, False), (*back, True), (*gone, True), stays]
    assert undo(0) == at and past() == [(*gone, True), (*back, True), (*gone, True), stays]
    # another file of that name, deleted from the same place, is one of its own
    _ok(cl.post("/api/fs/trash", json={"item_ids": [_file(at, b"another")]}))
    assert past() == [(*gone, False), (*gone, True), (*back, True), (*gone, True), stays]


def test_a_folder_that_goes_into_the_trash_again_can_be_taken_back_by_its_first_line(cl):
    """Undone, the putting back of a whole folder writes no new line: the one that took it to the Trash first says again that it's one
    thing, and where it was. So that one has its Undo again too, or History would have none for a folder that's in the Trash."""
    def past():
        return [(m["to_path"], bool(m["undone_at"])) for m in _ok(cl.get("/api/moves"))]
    _file("C1/Box/a.txt"), _file("C1/Box/Deep/b.txt")
    _ok(cl.post("/api/fs/trash", json={"folders": ["C1/Box"]}))
    first = _ok(cl.get("/api/moves"))[0]["id"]
    _ok(cl.post("/api/trash/restore", json={"paths": ["_to_delete/C1/Box"]}))
    assert past() == [("C1/Box", False), ("_to_delete/C1/Box", True)]
    _ok(cl.post(f"/api/moves/{_ok(cl.get('/api/moves'))[0]['id']}/undo"))
    assert past() == [("C1/Box", True), ("_to_delete/C1/Box", False)]
    assert _ok(cl.post(f"/api/moves/{first}/undo")) == {"path": "C1/Box"}
    assert past() == [("C1/Box", True), ("_to_delete/C1/Box", True)]
    # deleted once more, it's put back a second time by the Trash page, after a first time that was undone
    _ok(cl.post("/api/fs/trash", json={"folders": ["C1/Box"]}))
    _ok(cl.post("/api/trash/restore", json={"paths": ["_to_delete/C1/Box"]}))
    _ok(cl.post(f"/api/moves/{_ok(cl.get('/api/moves'))[0]['id']}/undo"))
    _ok(cl.post("/api/trash/restore", json={"paths": ["_to_delete/C1/Box"]}))
    assert past()[:3] == [("C1/Box", False), ("C1/Box", True), ("_to_delete/C1/Box", True)]


def test_an_empty_history_says_what_it_lists_and_how_far_back():
    """“No files moved yet” stood there also when files had been moved, only longer ago than History goes back, and right after a folder had
    been given another name. It says for how long nothing was moved, and what is listed: the iPhone app's words, for the same list."""
    draw = _part(_src("status.ts"), "function drawHistory() {", "\n}\n")
    assert 'const list = past.list, days = pref("history.days");' in draw
    assert ('emptyHTML("history", days >= 3650 ? "No files moved yet" : `No files moved in the last ${days.toLocaleString()} days`, '
            '"Files that are moved, renamed or deleted show here, and can be put back.")') in draw
    assert "/api/moves?days=${pref(\"history.days\")}&" in _part(_src("status.ts"), "async function historyPart(", "\n}\n")


# ---------------------------------------------------------------- words
def test_a_file_thats_kept_offline_isnt_offered_as_if_it_werent():
    """“Keep offline” in a file's details said the same once the file was kept on this device, so nobody could tell there. Pressed again it
    fetches the file as it is on the NAS by now, and that's what it says then: as the details open, and right after it was kept."""
    off, details = _src("offline.ts"), _src("preview.ts")
    kept = _part(off, "export async function keptButton(b: HTMLElement) {", "\n}\n")
    assert 'keptWords = async (id: number) => (await list()).some(k => k.id === id) ? "Update the offline copy" : null;' in off
    assert "const words = await keptWords(Number(b.dataset.id)); if (words)" in kept and '$("span", b).textContent = words;' in kept
    press = _part(off, "  keepOffline: el =>", "\n")
    assert press.index("await keep([{ id: Number(el.dataset.id)") < press.index("await keptButton(el);")
    # the line is the file menu's, and its words stand in a span of their own
    assert 'offline: { act: "keepOffline", data: named, later: () => keptWords(f.id) }' in _src("filemenu.ts") and "`${icon(r.icon)}<span>${esc(r.label)}</span>`" in _src("filemenu.ts")
    assert details.index("pv.innerHTML = `<header>") < details.index("void keptButton(kept);")
    # in the menu over a list it's ui/Menu.svelte that says it, when it's known (tests/browser/test_file_lists.py opens one)
    assert "r.later?.().then(" in _src("ui/Menu.svelte") and "<span>{words[i] ?? r.label}</span>" in _src("ui/Menu.svelte")


def test_a_date_in_a_list_isnt_broken_in_the_middle():
    """The line under a file's name was broken wherever it was full, in the middle of a word or a year (“Dec 25, 20” and “26” below it).
    Only what's longer than a whole line is broken inside, as a long file name without a space."""
    assert ".it .path{color:var(--muted);font-size:var(--t-m);overflow-wrap:anywhere}" in _css()


# ---------------------------------------------------------------- the last group's words, boxes and keys (C1, round 8)
def test_a_long_folder_name_breaks_inside_its_card_its_crumbs_and_the_share_box():
    """A folder's name of many letters without a space ran out of its card in Browse, pushed the crumbs past the page's edge and made
    the Share box scroll sideways. Names break where they must now, as file names already do."""
    css = _css()
    assert ".folder .grow{min-width:0;overflow-wrap:anywhere}" in css
    assert ".crumbs a{padding:2px 5px;border-radius:var(--r-s);color:var(--muted);min-width:0;overflow-wrap:anywhere}" in css
    assert ".modal h3{overflow-wrap:anywhere}" in css


def test_an_account_kept_to_folders_is_not_told_to_undo_in_history_when_it_cant_open_it():
    """Ask and the rename toast said 'Undo it in History' to an account that has no History page. With the page it keeps the old
    words; without it, it says whoever runs Nasby can undo it in History."""
    ask, rename = _src("ask.ts"), _src("rename.ts")
    assert 'import { can, go, mayOpen, parseHash, runsIt } from "./router";' in ask
    assert '"You can undo it here or in History." : "You can undo it here. Whoever runs Nasby can undo it in History."' in ask
    assert 'import { mayOpen, render } from "./router";' in rename
    assert 'mayOpen("history") ? "Undo it in History." : "Whoever runs Nasby can undo it in History."' in rename


def test_an_account_kept_to_folders_sees_add_on_pages_under_what_it_cant_do():
    """The NAS refuses every add-on page to an account kept to some folders, so the page lists that switch with what it can't do."""
    accounts = _src("accounts-page.ts")
    assert 'const cant = (r: Right) => !me.rights.includes(r) || (r === "addons" && me.folders.length > 0);' in accounts
    assert "SWITCHES.filter(([r]) => cant(r)).map" in accounts


def test_the_private_folder_note_says_the_switches_still_apply_there():
    accounts = _src("accounts-page.ts")
    assert "You can do everything there" not in accounts
    assert "There you can do whatever the switches above allow." in accounts


def test_a_code_is_said_to_go_to_an_address_only_when_email_can_send_it():
    accounts = _src("accounts-page.ts")
    assert "(reset.can_send ? `A code goes to ${esc(reset.email)}` : \"Nasby has no email account to send a code with yet\")" in accounts


def test_a_press_on_a_disabled_button_does_nothing_also_on_the_icon_inside_it():
    """The page's click handler ran a button's action for a press on its icon even when the button was disabled."""
    events = _src("events.ts")
    assert 'if ((e.target as Element).closest("button")?.disabled) return;' in events
    assert events.index('?.disabled) return;') < events.index("const fn: Action | undefined")


def test_the_reminder_dialog_says_everybody_who_sees_the_file_sees_the_reminder():
    assert "Everybody who can see this file sees the reminder." in _src("automations.ts")


def test_a_playlist_can_be_rearranged_and_cut_with_up_to_20000_songs():
    """The list a playlist is sent back in was limited to 2,000 song ids, so a bigger playlist couldn't be rearranged or cut."""
    from fastapi import HTTPException
    from nasby import music
    assert music._ids(list(range(20000))) == list(range(20000))
    with pytest.raises(HTTPException):
        music._ids(list(range(20001)))


# ------------------------------------------------------------- an e-book's title and author, as they are written
def _book(path):
    opf = ('<package xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>Tom &amp; Jerry&#39;s Day</dc:title>'
           "<dc:creator>Smith &amp; Sons</dc:creator></metadata></package>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfile full-path="book.opf"/></container>')
        z.writestr("book.opf", opf)


def test_an_ebooks_title_and_author_show_their_ampersand(tmp_path):
    from nasby import formats
    _book(tmp_path / "b.epub")
    r = formats.read_epub(str(tmp_path / "b.epub"))
    assert r["meta"] == {"Title": "Tom & Jerry's Day", "Author": "Smith & Sons"}
    assert r["fields"]["title"] == "Tom & Jerry's Day by Smith & Sons"


def test_ebooks_read_before_are_put_right_once():
    from psycopg.types.json import Jsonb
    from nasby import db, formats
    reset_db()
    db.init()
    old = {"Title": "Tom &amp; Jerry", "Author": "Smith &amp; Sons"}
    with db.connect() as c:
        ids = []
        for name, title in (("a.epub", "Tom &amp; Jerry by Smith &amp; Sons"), ("b.epub", "My own &amp; title")):
            ids.append(c.execute("INSERT INTO items (path, name, ext, size, mtime, title, meta, status) VALUES (%s, %s, '.epub', 1, now(), %s, %s, 'done') RETURNING id",
                                 (f"Books/{name}", name, title, Jsonb(old))).fetchone()["id"])
        c.execute("INSERT INTO library (item_id, kind, path, mtime, title, grp) VALUES (%s, 'book', 'Books/a.epub', now(), 'Tom &amp; Jerry', 'a')", (ids[0],))
        assert formats.unescape_book_names(c) == 2
        rows = c.execute("SELECT title, meta FROM items ORDER BY path").fetchall()
        # a title that isn't the one made from the book is somebody's own, and stays
        assert [r["title"] for r in rows] == ["Tom & Jerry by Smith & Sons", "My own &amp; title"]
        assert rows[0]["meta"] == {"Title": "Tom & Jerry", "Author": "Smith & Sons"}
        # Movies & books sorts it again, from what's right now
        assert c.execute("SELECT mtime FROM library WHERE item_id = %s", (ids[0],)).fetchone()["mtime"] is None
        assert formats.unescape_book_names(c) == 0


def test_leaving_settings_with_something_not_saved_asks_first():
    assert "if (keptHere(e.oldURL)) return;" in _src("main.ts")
    settings = _src("settings.ts")
    assert "Leave this page? What you changed on it hasn't been saved." in settings
    assert "if (held(b) === was) nowSaved(b);" in settings         # what Save sent asks nothing afterwards


def test_the_recovery_address_starts_with_the_owners_own_while_none_is_set():
    assert 'value="${esc(r.pending || (r.email ? "" : S.cfg.me?.email ?? ""))}"' in _src("security.ts")


# ---------------------------------------------------------------- switching a rule or an automation on or off
def test_switching_a_filing_rule_leaves_the_rest_as_it_is_now(cl):
    rule = _ok(cl.post("/api/rules", json={"name": "Bills", "pattern": "invoice", "target_folder": "Bills"}))
    _ok(cl.put(f"/api/rules/{rule['id']}", json={**rule, "pattern": "receipt", "add_tags": ["money"]}))        # changed elsewhere
    assert _ok(cl.put(f"/api/rules/{rule['id']}", json={"enabled": False})) == {**rule, "pattern": "receipt", "add_tags": ["money"], "enabled": False}
    assert _ok(cl.put(f"/api/rules/{rule['id']}", json={"enabled": True}))["pattern"] == "receipt"
    assert cl.put("/api/rules/999999", json={"enabled": True}).status_code == 404


def test_switching_an_automation_leaves_the_rest_as_it_is_now(cl):
    one = {"name": "Bills", "match": {"pattern": "invoice"}, "actions": {"add_tags": ["money"]}}
    aid = _ok(cl.post("/api/automations", json=one))["id"]
    _ok(cl.put(f"/api/automations/{aid}", json={**one, "name": "Receipts", "match": {"pattern": "receipt"}}))
    _ok(cl.put(f"/api/automations/{aid}", json={"enabled": False}))
    [a] = _ok(cl.get("/api/automations"))
    assert (a["name"], a["match"]["pattern"], a["actions"]["add_tags"], a["enabled"]) == ("Receipts", "receipt", ["money"], False)
    assert cl.put("/api/automations/999999", json={"enabled": True}).status_code == 404


def test_an_admin_cannot_switch_what_names_a_locked_folder(nas):
    rule = _ok(nas.api.post("/api/rules", json={"pattern": "deed", "target_folder": "Zvault"}))
    aid = _ok(nas.api.post("/api/automations", json={"name": "Deeds", "match": {"folder": "Zvault"}, "actions": {"add_tags": ["deed"]}}))["id"]
    _lock("Zvault")
    assert nas.admin.put(f"/api/rules/{rule['id']}", json={"enabled": False}).status_code == 404
    assert nas.admin.put(f"/api/automations/{aid}", json={"enabled": False}).status_code == 404
    assert _ok(nas.api.get("/api/rules"))[0]["enabled"] and _ok(nas.api.get("/api/automations"))[0]["enabled"]
    _ok(nas.api.put(f"/api/rules/{rule['id']}", json={"enabled": False}))        # the owner still can


# ---------------------------------------------------------------- a button's answer draws the page it was pressed on, no other
def test_a_page_opened_meanwhile_is_left_as_it_is():
    library, changes, albums = _src("library.ts"), _src("changes.ts"), _src("albums.ts")
    for js, start in ((library, "const seen = "), (library, "libForget: "), (changes, "chFine: "), (changes, "chHold: ")):
        line = js[js.index(start):].split("\n")[0]
        assert "here = sameAddress()" in line and "if (here()) render()" in line, start
    take = albums[albums.index("albumRemove: el"):albums.index("albumMore: el")]
    assert "const ids = [...S.sel], here = sameAddress()" in take and "toast(`Took out ${ids.length}`)" in take
    assert "if (here()) { S.sel.clear();" in take                     # ticks of another page stay
    assert 'at.route === "albums" && at.rest' in albums               # a PDF or a collection of the same number isn't the album


# ---------------------------------------------------------------- remote access goes by the owner's two-step sign-in
def test_an_admins_two_step_card_says_whose_remote_access_goes_by():
    """The add-on's "Turn it on" brings an Admin to their own card, and turning that on changes nothing for the add-on."""
    js = _src("accounts-page.ts")
    assert 'me.admin && !me.owner && hasAddon("remote")' in js
    assert "Remote access from the internet goes by the owner's two-step sign-in, not yours" in js
