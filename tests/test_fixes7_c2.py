"""The web app's lists, and what is done to many things at once: a page that was opened while thousands of files were
on their way, a button pressed twice before the NAS has answered, one Undo for what was moved with one press, a
playlist that two people change at the same time, and a Map that is too wide for a small phone."""
import json
import os
import re
import shutil

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as h:
        return h.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


def _file(rel, body=b"x"):
    """A file on the NAS and in the index. Returns its number."""
    from nasby import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as h:
        h.write(body)
    with db.connect() as c:
        return c.execute("INSERT INTO items (path, name, ext, status, size) VALUES (%s, %s, %s, 'done', %s) RETURNING id",
                         (rel, os.path.basename(rel), os.path.splitext(rel)[1], len(body))).fetchone()["id"]


def _songs(*titles, at="C2/Music"):
    """Songs in the index. Their rows are all a playlist needs. Returns their numbers."""
    from nasby import db
    with db.connect() as c:
        return [c.execute("INSERT INTO items (path, name, ext, status, meta) VALUES (%s, %s, '.mp3', 'done', %s) RETURNING id",
                          (f"{at}/{t}.mp3", f"{t}.mp3", json.dumps({"Artist": "Band", "Album": "LP", "Title": t}))).fetchone()["id"] for t in titles]


def _account(cl, name):
    """Somebody else with an account, signed in on a page of their own."""
    from fastapi.testclient import TestClient
    from nasby import api, auth
    assert cl.post("/api/accounts", json={"name": name, "password": OTHER, "role": "editor"}).status_code == 200
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _actions(name):
    """What each of a page's buttons does (its `actions`), by the button's name."""
    src = _src(name)
    parts = re.split(r"\n  (?=\w+: )", src[src.index("\nexport const actions = {"):])
    return {p[:p.index(":")]: p for p in parts[1:]}


# ---------------------------------------------------------------- a page opened while many files are on their way
def test_a_page_opened_while_files_are_moved_isnt_drawn_again_when_they_are_there():
    """Moving three thousand files takes the NAS a quarter of a minute, and putting them in the Trash half a minute. Whatever
    page was open when it had answered was drawn again, with empty boxes where somebody had been typing meanwhile: only the
    page it was pressed on is, as after an upload. (Tried in a browser, with an answer that took four seconds.)"""
    browse, music = _actions("browse.ts"), _actions("music.ts")
    late = {f"browse.ts {a}": browse[a] for a in ("fsNewFolder", "fsRenameItem", "fsRenameFolder", "fsMoveFolder", "fsMoveSel", "fsTrashItem",
                                                  "fsTrashSel", "fsTrashFolder", "lockFolder", "unlockFolder", "lockClose")}
    late |= {f"music.ts {a}": music[a] for a in ("plRename", "plMove", "plRemove")}
    late["items.ts"] = _part(_src("items.ts"), "export async function bulkEdit(", "\n}\n")
    late["rename.ts"] = _part(_src("rename.ts"), '$("#rngo").onclick = ', "\n  });")
    for name, part in late.items():
        # which page it is, is noted as it's pressed: before the NAS is asked, and before a box that asks where to or who it is
        noted = part.index("here = sameAddress()")
        assert noted < min(part.index(x) for x in ('"/api/', "`/api/", "await pickFolder(", "await askPassword(") if x in part), name
        assert part.count("render()") == part.count("if (here()) render();") == 1, name
        # the ticks that are there by then are the open page's own: drawing a page again unticks its files (router.ts), nothing else does
        assert "S.sel.clear()" not in part and "updateBulk()" not in part, name
    assert "S.sel.clear(); S.selecting = false; updateBulk();" in _part(_src("router.ts"), "export async function render() {", "\n}\n")
    # what's sent, and counted in what is said after, is what was ticked when it was pressed ("Updated 0 files", on another page)
    for name in ("browse.ts fsMoveSel", "browse.ts fsTrashSel", "items.ts"):
        # (from one file's own menu it's that file, whatever is ticked)
        picked = "const ids = one ? [one] : [...S.sel]" if name == "browse.ts fsMoveSel" else "const ids = [...S.sel]"
        assert late[name].index(picked) < late[name].index('"/api/') and "S.sel" not in late[name][late[name].index('"/api/'):], name


def test_a_line_says_that_the_nas_is_at_work_on_many_files():
    """Nothing said that the files were on their way: the page stood as it was for half a minute, with the same buttons to press
    again. Now a line says so until the NAS has answered, as for an upload, in the place of the bar over the ticked files. (Tried
    in a browser.)"""
    items, browse = _src("items.ts"), _actions("browse.ts")
    work = _part(items, "export async function atWork<T>(", "\n}\n")
    at = [work.index(x) for x in ('t.className = "toast"; t.textContent = what; document.body.appendChild(t);', 'busy++; showBar($maybe<HTMLElement>(".bulkbar"));',
                                  'try { return await run(); } finally { busy--; t.remove(); showBar($maybe<HTMLElement>(".bulkbar")); }')]
    assert at == sorted(at)                 # the line goes however it ends, and the bar is back when files are still ticked
    # The bar isn't made by that, only shown where there is one: the ticks in an album are the album's own, and have no bar
    assert 'const showBar = (bar: HTMLElement | null) => { if (bar) bar.style.display = busy ? "none" : ""; };' in items
    bar = _part(items, "export function selBar(", "\n}\n")
    assert bar.index("bar.innerHTML = ") < bar.index("showBar(bar);")           # one that's made meanwhile, for files ticked on another page, waits too
    assert "selBar({" in _part(items, "export function updateBulk() {", "\n}\n")
    said = {"fsMoveSel": "atWork(`Moving ${nFiles(ids.length)}…`, () => api<FsResult>(\"/api/fs/move\"",
            "fsTrashSel": "atWork(`Moving ${nFiles(ids.length)} to the Trash…`, () => api<FsResult>(\"/api/fs/trash\"",
            # a folder with thousands of files in it takes as long
            "fsMoveFolder": "atWork(`Moving ${name}…`, () => api<FsResult>(\"/api/fs/move\"",
            "fsTrashFolder": "atWork(`Moving ${name} to the Trash…`, () => api<FsResult>(\"/api/fs/trash\""}
    for name, line in said.items():
        assert line in browse[name], name
    assert "atWork(`Updating ${nFiles(ids.length)}…`, () => api(\"/api/items/bulk\"" in _part(items, "export async function bulkEdit(", "\n}\n")
    assert 'export const nFiles = (n: number) => `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;' in items
    # Rename's window stays until the files have their names: its button waits, and so does what would change the names meanwhile
    rename = _src("rename.ts")
    go = _part(rename, '$("#rngo").onclick = ', "\n  });")
    at = [go.index(x) for x in ("going = go.disabled = pat.disabled = true;", "atWork(`Renaming ${nFiles(ids.length)}…`, () => api<",
                                "bg.remove();", "} catch (e) { going = go.disabled = pat.disabled = false; throw e; }")]
    assert at == sorted(at)                 # when the NAS says no, the window is as it was, to try again
    assert "if (going) return;" in _part(rename, 'bg.addEventListener("click", e => {', "\n  });")


# ---------------------------------------------------------------- pressed twice before the NAS has answered
def test_a_button_pressed_twice_before_the_nas_has_answered_sends_once():
    """ "New playlist", and "Make" in the box a song is added from, made a second playlist by the same name when they were pressed
    again before the NAS had answered. "Save rule" sent the rule twice. And "+" beside a song or "Move to…", pressed again while the
    list for its box was on its way, brought up a second box over the first. (Tried in a browser, with answers that took a second.)"""
    music = _actions("music.ts")
    new = music["plNew"]
    # (a press on something inside a button that waits still reaches the page in some browsers: the button is asked whether it waits)
    at = [new.index(x) for x in ("plNew: el => guard(async () => { if (el.disabled) return;", "el.disabled = true;", '"/api/music/playlists"', "} finally { el.disabled = false; }")]
    assert at == sorted(at)                 # and it can be pressed again when the NAS said no
    pick = music["plPick"]
    # a row of the box is no button and can't look it: it waits all the same
    at = [pick.index(x) for x in ("if (el.disabled) return;", "el.disabled = true;", '"/api/music/playlists"', "/add`", "} finally { el.disabled = false; }")]
    assert at == sorted(at)
    # One box: the answer to the second press finds the first one's open
    box = _part(_src("music.ts"), "export function pickPlaylist(", "\n}\n")
    assert box.index("if (!here()) return;") < box.index('if ($maybe("#plname")) return;') < box.index('bg.className = "modal-bg"') < box.index('<input id="plname"')
    box = _part(_src("browse.ts"), "export async function pickFolder(", "\n}\n")
    assert box.index("if (!here()) return null;") < box.index('if ($maybe("#pfq")) return null;') < box.index('bg.className = "modal-bg"') < box.index('<input id="pfq"')
    form = _part(_src("review.ts"), "export function ruleForm(", "\n}\n")
    send = form[form.index("form.onsubmit = "):]
    at = [send.index(x) for x in ('const save = $<HTMLButtonElement>("button.primary", form); save.disabled = true;', "await guard(async () => {",
                                  'await api(r.id ? `/api/rules/${r.id}` : "/api/rules"', "save.disabled = false;")]
    assert at == sorted(at) and form.count('<button class="primary">') == 1
    # "Make account" waits already: pressed twice, it had ended with "there's already one"
    make = _actions("accounts-page.ts")["acSave"]
    assert make.index("el.disabled = true;") < make.index('await api<Account>("/api/accounts", { method: "POST"') < make.index("} catch (e) { say(errText(e)); el.disabled = false; }")


def test_new_album_pressed_twice_makes_one_album():
    """ "New album" pressed again before the NAS had answered made two albums by one name. So did "Add" in the box that puts files
    into a new album, and that box came up twice when "Add to album" was pressed twice. (Tried in a browser.)"""
    albums, acts = _src("albums.ts"), _actions("albums.ts")
    new = acts["albumNew"]
    # "New album" has a plus sign in it, and a press on that still reaches the page in some browsers while the button waits
    at = [new.index(x) for x in ("albumNew: el => guard(async () => { if (el.disabled) return;", "el.disabled = true;", 'await api<{ id: number }>("/api/albums", { method: "POST"',
                                 "if (here()) location.hash = `#/albums/${r.id}`;", "} finally { el.disabled = false; }")]
    assert at == sorted(at)
    smart = acts["saveSmart"]
    at = [smart.index(x) for x in ("saveSmart: el => guard(async () => { if (el.disabled) return;", "el.disabled = true;", "await saveSmart(", "} finally { el.disabled = false; }")]
    assert at == sorted(at)
    box = _part(albums, "export async function addToAlbum(", "\n}\n")
    at = [box.index(x) for x in ("if (!here()) return;", 'if ($maybe("#albPick")) return;', 'bg.className = "modal-bg"', '<select id="albPick"')]
    assert at == sorted(at)                 # one box: the answer to the second press finds the first one's open
    add = box[box.index("bg.onclick = "):]
    at = [add.index(x) for x in ('if (m !== "ok" || !ok) return;', "ok.disabled = true;", '"/api/albums", { method: "POST"', '{ method: "PUT", body: { add: ids } }',
                                 "} finally { ok.disabled = false; }")]
    assert at == sorted(at) and """ok = bg.querySelector<HTMLButtonElement>('[data-m="ok"]')""" in box
    # and the box to share with: the accounts are asked for the first time only
    who = _part(albums, "function pickUsers(", "\n}\n")
    assert who.index('if ($maybe("#shwho")) { done(null); return; }') < who.index('bg.className = "modal-bg"') < who.index('<div class="modal" id="shwho">')


# ---------------------------------------------------------------- a playlist that two people change
def test_a_song_moved_on_a_playlist_keeps_what_was_added_meanwhile(cl):
    """A playlist is everybody's. Its page sent the songs as it had listed them, in their new order, and the NAS took off every
    song that wasn't among them: one that somebody else had added since the page was opened was gone when a song was moved up
    there. The page says now which songs it listed (`shown`). A song that is in neither list was put on meanwhile, and stays where
    it is. (Tried in a browser.)"""
    a, b, c, d, e = _songs("a", "b", "c", "d", "e")
    pid = cl.post("/api/music/playlists", json={"name": "Mix", "ids": [a, b, c]}).json()["id"]
    at = f"/api/music/playlists/{pid}"
    tracks = lambda who=cl: [t["id"] for t in who.get(at).json()["tracks"]]
    assert cl.post(f"{at}/add", json={"ids": [d]}).json() == {"added": 1} and tracks() == [a, b, c, d]         # on somebody else's page
    # the first page still lists three, and its second song goes up
    assert [t["id"] for t in cl.put(at, json={"ids": [b, a, c], "shown": [a, b, c]}).json()["tracks"]] == [b, a, c, d]
    # a song taken off there is the only one that comes off
    assert cl.put(at, json={"ids": [b, c], "shown": [b, a, c]}).status_code == 200 and tracks() == [b, c, d]
    # The other page has the new one moved up between these two. The first page still lists the two alone: they change places
    # around it
    assert cl.put(at, json={"ids": [b, d, c], "shown": [b, c, d]}).status_code == 200 and tracks() == [b, d, c]
    assert cl.put(at, json={"ids": [c, b], "shown": [b, c]}).status_code == 200 and tracks() == [c, d, b]
    # what a page lists and sends back is put in order as ever, and a song isn't put on by being named
    assert cl.put(at, json={"ids": [d, e, c, b], "shown": [c, d, b]}).status_code == 200 and tracks() == [d, c, b]
    # nor does one come back that somebody else took off meanwhile
    assert cl.put(at, json={"ids": [d, c], "shown": [d, c, b]}).status_code == 200 and tracks() == [d, c]
    assert cl.put(at, json={"ids": [c, b, d], "shown": [d, c, b]}).status_code == 200 and tracks() == [c, d]
    # `shown` is a list of songs' numbers, as `ids` is: anything else changes nothing
    for wrong in ("all", [True], [1.5], {"1": 2}, list(range(20001))):
        r = cl.put(at, json={"ids": [d], "shown": wrong})
        assert r.status_code == 400 and r.json() == {"detail": "send up to 20000 song ids"} and tracks() == [c, d], wrong
    assert cl.put(at, json={"name": "Mix 2", "shown": [c]}).json()["name"] == "Mix 2" and tracks() == [c, d]              # no order asked for
    # Without `shown` it's as it was, which the iPhone app goes by: every song that isn't sent comes off
    assert [t["id"] for t in cl.put(at, json={"ids": [c]}).json()["tracks"]] == [c]
    # A song in somebody's private folder isn't on the list that another account gets. It stays, whatever that account sends
    ann, _ = _account(cl, "Ann"), _account(cl, "Bob")
    memo, = _songs("memo", at="Users/Bob")
    assert cl.post(f"{at}/add", json={"ids": [memo]}).json() == {"added": 1} and tracks() == [c, memo] and tracks(ann) == [c]
    assert ann.put(at, json={"ids": [], "shown": [c, memo]}).json()["tracks"] == [] and tracks() == [memo]
    # and that's what the page sends: the songs as they are to be, and as it listed them
    music = _actions("music.ts")
    assert "const shown = S.muList.map(x => x.id), ids = [...shown]," in music["plMove"] and "body: { ids, shown } }" in music["plMove"]
    assert "const shown = S.muList.map(x => x.id), ids = shown.filter(" in music["plRemove"] and "body: { ids, shown } }" in music["plRemove"]


# ---------------------------------------------------------------- one Undo for what one press moved
@pytest.fixture()
def out(cl):
    """Three files in C2/In, by their numbers, and an empty folder beside it, C2/Out. With what lists the files in one of them."""
    from nasby import config
    shutil.rmtree(f"{config.DATA_ROOT}/C2", ignore_errors=True)
    ids = [_file(f"C2/In/{n}.txt") for n in "abc"]
    os.makedirs(f"{config.DATA_ROOT}/C2/Out")
    return ids, lambda folder: sorted(os.listdir(f"{config.DATA_ROOT}/C2/{folder}"))


def _history(cl, **more):
    """The moves as History's page asks for them, the newest first."""
    return cl.get("/api/moves", params={"whole": 1, **more}).json()


def test_files_moved_with_one_press_are_one_row_of_history_with_one_undo(cl, out):
    """ "Moved 3. Undo it from History", says Browse, and History had three rows for them, each with an Undo of its own: after
    three thousand files there was nothing else on its first pages. What one press moves is one row now, as what Rename and Ask
    do in one go is, and its Undo takes all of it back. (Tried in a browser.)"""
    ids, inside = out
    assert cl.post("/api/fs/move", json={"item_ids": ids, "to": "C2/Out"}).json() == {"moved": 3, "errors": []}
    moves = _history(cl)
    assert sorted((m["from_path"], m["to_path"]) for m in moves) == [(f"C2/In/{n}.txt", f"C2/Out/{n}.txt") for n in "abc"]
    batch = moves[0]["batch"]
    assert {m["batch"] for m in moves} == {batch} and re.fullmatch(r"move-\d{8}-\d{6}-[0-9a-f]{6}", batch or ""), batch
    assert len(_history(cl, limit=1)) == 3                                  # they count as one row: asked for the newest one, History gets all three
    assert cl.post(f"/api/moves/batch/{batch}/undo").json() == {"done": 3, "skipped": []}
    assert inside("In") == ["a.txt", "b.txt", "c.txt"] and inside("Out") == [] and all(m["undone_at"] for m in _history(cl))
    # A file moved by itself is a row with an Undo as it was, and so is each of two that are moved one after the other
    for i in ids[:2]:
        assert cl.post("/api/fs/move", json={"item_ids": [i], "to": "C2/Out"}).json() == {"moved": 1, "errors": []}
    alone = [m for m in _history(cl) if not m["undone_at"]]
    assert [m["batch"] for m in alone] == [None, None]
    assert cl.post(f"/api/moves/{alone[0]['id']}/undo").json() == {"path": "C2/In/b.txt"} and inside("Out") == ["a.txt"]
    # and the next press is the next row
    assert cl.post("/api/fs/move", json={"item_ids": ids[1:], "to": "C2/Out"}).json() == {"moved": 2, "errors": []}
    newest = [m["batch"] for m in _history(cl)[:2]]
    assert newest[0] == newest[1] and newest[0] not in (None, batch)


def test_one_of_the_files_moved_with_one_press_can_be_undone_by_itself(cl, out):
    """Each of them had an Undo of its own as long as it was a row of its own, for the one that should have stayed where it was. It
    has that in the list of the row's files now, and the row's Undo takes back the others. (Tried in a browser.)"""
    ids, inside = out
    assert cl.post("/api/fs/move", json={"item_ids": ids, "to": "C2/Out"}).json()["moved"] == 3
    moves = _history(cl)
    b = next(m["id"] for m in moves if m["from_path"] == "C2/In/b.txt")
    assert cl.post(f"/api/moves/{b}/undo").json() == {"path": "C2/In/b.txt"} and inside("In") == ["b.txt"]
    assert [m["id"] for m in _history(cl) if m["undone_at"]] == [b]
    assert cl.post(f"/api/moves/batch/{moves[0]['batch']}/undo").json() == {"done": 2, "skipped": []} and inside("Out") == []
    # The page has it beside each file that isn't back yet. (When one is left, the row's own Undo is for that one)
    row, draw = (_part(_src("status.ts"), f"function {name}(", "\n}\n") for name in ("batchRow", "drawHistory"))
    assert """${x.undone_at ? ' <span class="muted">(undone)</span>' : open > 1 ? ` <a href="javascript:void 0" data-act="undo" data-id="${x.id}">Undo</a>` : ""}</div>`""" in row
    # An Undo draws the page again: a list that was open is open after it, for the next one to put back
    assert '<details class="small" data-b="${esc(m.batch)}"${shown ? " open" : ""}>' in row
    assert draw.index('new Set($$<HTMLDetailsElement>("details[data-b]").filter(d => d.open).map(d => d.dataset.b))') < draw.index("view().innerHTML = ")
    assert 'shown.has(m.batch ?? "")' in draw


def test_a_line_says_that_the_nas_is_putting_many_files_back():
    """To put a thousand files back takes the NAS as long as it took to move them, and nothing said that it was at it."""
    undo = _actions("status.ts")["undoBatch"]
    at = [undo.index(x) for x in ("if (!confirm(", "await atWork(`Putting ${nFiles(n)} back…`, () => api<", "/api/moves/batch/", "toast(")]
    assert at == sorted(at)


# ---------------------------------------------------------------- the Map on a small phone
def test_the_maps_choices_fit_a_small_phone():
    """On a phone 320 points wide the Map's page was 367: "Everything", "Photos & videos" and "Other files" stand in one row over
    the map, which didn't break, and the whole page could be pushed sideways. They go on to a second line where the screen is too
    narrow for the three. (Measured in a browser: two lines at 320 and 360 points, one from 375 on, and no page wider than the
    screen.)"""
    assert '<div class="segl" id="mapseg" style="flex-wrap:wrap;gap:4px 0">' in _part(_src("photos.ts"), "export async function viewMap(", "\n}\n")
