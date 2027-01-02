"""One menu for a file wherever it's met, and one bar for what's ticked (docs/superpowers/specs: one menu everywhere)."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


def _entries(fn):
    """[action, allowed] of each line of a menu, in the order written."""
    body = _part(_src("filemenu.ts"), f"export function {fn}(", "\n}\n")
    return re.findall(r'\["(\w+)", [^\[\]\n]+, ([^\[\]\n,]+)\](?=[,\]])', body)


def test_a_files_menu_has_one_order_with_move_to_trash_last():
    acts = [a for a, _ in _entries("fileMenu")]
    assert acts == ["select", "slides", "share", "download", "album", "offline", "fav", "cover", "archive", "immich",
                    "rename", "move", "details", "folder", "sensitive", "vision", "searchable", "trash"]
    assert [a for a, _ in _entries("folderMenu")] == ["share", "people", "rename", "move", "lock", "unlock", "ask", "trash"]
    # Move to Trash stands by itself, and is red
    for fn in ("fileMenu", "folderMenu"):
        assert '[["trash", "trash", "Move to Trash", may("delete")]],\n  ]);' in _part(_src("filemenu.ts"), f"export function {fn}(", "\n}\n")
    assert 'act === "trash" ? \' class="danger"\'' in _src("filemenu.ts")


def test_every_line_of_a_menu_is_asked_for():
    """No line is there for everybody by being written: each says when it is."""
    rights = {"share": 'may("share")', "rename": 'may("organize")', "move": 'may("organize")', "details": 'may("organize")', "trash": 'may("delete")'}
    got = dict(_entries("fileMenu"))
    assert all(allowed not in ("true", "") for allowed in got.values())
    assert all(got[a] == r for a, r in rights.items())
    assert 'may("organize")' in got["sensitive"] and "!!path" in got["download"]
    assert "!!path" in got["album"] and "media" in got["album"] and "!!path" in got["offline"]
    assert "const may = (right: \"share\" | \"organize\" | \"delete\") => !!path && can(right, path);" in _src("filemenu.ts")
    folder = dict(_entries("folderMenu"))
    assert folder["share"] == folder["people"] == 'may("share")' and folder["rename"] == folder["move"] == 'may("organize")'
    assert folder["trash"] == 'may("delete")' and "isOwner()" in folder["lock"] and "isOwner()" in folder["unlock"] and "!locked" in folder["ask"]
    assert "=> !locked && can(right, path);" in _src("filemenu.ts")


def test_every_place_builds_its_menu_from_the_one_list():
    menu = _src("filemenu.ts")
    # Browse and Search (the rows and tiles), Home's recent files, and folders
    assert 'data-act="fileMenu"' in _src("items.ts") and _src("items.ts").count("${dots(it)}") == 3       # tiles, rows and cards
    assert 'data-act="fileMenu"' in _src("home.ts")
    assert "const groups = fileMenu(it, {" in _part(menu, "function listedMenu(", "\n}\n")
    assert "folderMenu(fp, !!f.locked).length" in _src("browse.ts") and "...fileMenuActions, " in _src("events.ts")
    # a file's details, the photo viewer, and the tiles of Photos and of an album
    assert "const groups = fileMenu(it, {" in _src("preview.ts") and "${fileRows(groups, it, own)}</div></details>" in _src("preview.ts")
    assert "const groups = fileMenu({ path, kind:" in _part(_src("viewer.ts"), "function openMenu()", "\n  }\n")
    for name, part in (("timeline.ts", "  function tileMenu("), ("albums.ts", "function tileMenu(")):
        assert "fileMenu(" in _part(_src(name), part, "\n  }\n" if name == "timeline.ts" else "\n}\n"), name
    # nobody writes the lines out again
    for name in ("preview.ts", "viewer.ts", "security.ts", "albums.ts", "timeline.ts"):
        assert "<button" in _src(name), f"{name} draws no buttons any more: point this at where they went"
        assert 'data-act="fsRenameItem"' not in _src(name) and '"Use as cover"' not in _src(name), name


def test_right_click_and_the_keyboard():
    menu = _src("filemenu.ts")
    right = _part(menu, 'document.addEventListener("contextmenu"', "\n});")
    assert "if (e.shiftKey) return;" in right and "textarea" in right
    keys = _part(menu, "export function menuKeys(", "\n}\n")
    assert all(k in keys for k in ("ArrowDown", "ArrowUp", "Escape"))
    assert 'm.setAttribute("role", "menu")' in menu and "opener?.focus(" in menu


def test_one_bar_for_whats_ticked():
    items = _src("items.ts")
    bar = _part(items, "export function selBar(", "\n}\n")
    at = [bar.index(x) for x in ('" selected', 'button(o.move, ', "button(o.album, ", "button(o.offline, ", "button(o.share, ", "button(o.trash, ",
                                 'aria-label="More"', "button(o.done, ") if x in bar]
    assert len(at) == 7 and at == sorted(at)
    assert "selBar({" in _part(items, "export function updateBulk() {", "\n}\n")
    for name in ("timeline.ts", "albums.ts"):
        assert "selBar({" in _src(name), name
    # what Browse's bar had beside them is under More
    more = _part(items, "export function updateBulk() {", "\n}\n")
    for act in ("bulkAddTag", "bulkRmTag", "bulkCat", "bulkRename", "pdSel", "selAll", "selClear"):
        assert f'data-act="{act}"' in more, act
    photos = _part(_src("timeline.ts"), "  function pickBar() {", "\n  }\n")
    for act in ("fav", "download", "arch", "date", "place", "rating"):
        assert f'data-sel="{act}"' in photos, act
    album = _part(_src("albums.ts"), "function albumBar() {", "\n}\n")
    for act in ("albumRemove", "albumDate", "albumPlace", "albumRating"):
        assert f'data-act="{act}"' in album, act


def test_keep_offline_doesnt_look_like_download():
    menu, items = _src("filemenu.ts"), _src("items.ts")
    assert '["offline", "cloud", "Keep offline",' in menu and 'button(o.offline, "cloud", ' in items
    assert '["download", "download", "Download",' in menu


def test_a_menu_stays_above_a_phones_tabs():
    menu = _part(_src("filemenu.ts"), "export function popMenu(", "\n}\n")
    assert 'getElementById("tabbar")' in menu and "m.style.maxHeight = `${floor - 16}px`;" in menu
    assert menu.index("m.style.maxHeight") < menu.index("m.offsetHeight") and "below + h > floor - 8" in menu


def test_an_albums_document_is_offered_no_favorite_as_in_the_viewer():
    """The viewer marks only photos and videos: a tile's menu offered it for any file in an album."""
    assert "const marked = !only && media && canMark() && " in _part(_src("albums.ts"), "function tileMenu(", "\n}\n")
