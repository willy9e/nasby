"""The rules the web page keeps while it moves to Svelte (docs/superpowers/plans/2027-01-01-svelte.md). Each rule says how much it
looked at, so that none goes on passing because what it reads has moved elsewhere."""
import glob
import os
import re
from collections import Counter

import pytest
from conftest import ROOT
from web_render import node, render

SWIFT = os.path.join(ROOT, "ios", "Nasby", "Parts", "WebPage.swift")


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def _web():
    """{path from the top of the repository: text} of the page's and the add-ons' source, old and new"""
    paths = [p for top in ("app/web/src", "addons/*/web") for kind in ("ts", "svelte") for p in glob.glob(f"{top}/**/*.{kind}", root_dir=ROOT, recursive=True)]
    return {p: _read(p) for p in sorted(paths)}


def _folder(path):
    return re.match(r"app/web/src|addons/[^/]+/web", path)[0]


WEB = _web()


def test_these_rules_see_the_whole_page():
    """What the rules below read: the page and every add-on that has one. A page that moves to Svelte stays in the count."""
    here = Counter(_folder(p) for p in WEB)
    assert here["app/web/src"] >= 80 and len(here) == 17 and len(WEB) >= 130, here


# ---------------------------------------------------------------- drawn without a browser (web_render.py)
def test_a_component_is_drawn_from_made_up_data():
    html = render("tests/fixtures/Rendered.svelte", {"title": "Bills <b>2026</b>", "files": [{"name": "a&b.pdf", "size": 2_000_000}, {"name": "c.txt", "size": 100}]})
    assert "<h2>Bills &lt;b>2026&lt;/b></h2>" in html                          # what it's given is text, never markup
    assert '<button aria-expanded="true">2 files, 1.9 MB</button>' in html     # worked out by the page's own module (dom.ts)
    assert '<li class="it big">a&amp;b.pdf</li><li class="it">c.txt</li>' in html
    assert "Nothing here" not in html and "<!--" not in html
    assert "Nothing here" in render("tests/fixtures/Rendered.svelte", {"title": "Bills"})


def test_a_component_that_cant_be_drawn_fails_its_test(tmp_path):
    (tmp_path / "Broken.svelte").write_text("<p>{#if}</p>")
    with pytest.raises(AssertionError, match="wasn't drawn"):
        render(str(tmp_path / "Broken.svelte"))
    (tmp_path / "Asks.svelte").write_text('<script lang="ts">const a = await fetch("/api/trash");</script><p>{a.status}</p>')
    with pytest.raises(AssertionError, match="wasn't drawn"):
        render(str(tmp_path / "Asks.svelte"))


def test_without_node_its_a_failure_where_tests_count(monkeypatch):
    import web_render
    monkeypatch.setattr(web_render, "_found", lambda: ([], {}, "no Node"))
    for name in ("CI", "NASBY_TESTS"):
        monkeypatch.delenv("CI", raising=False)
        monkeypatch.delenv("NASBY_TESTS", raising=False)
        with pytest.raises(pytest.skip.Exception):
            node()
        monkeypatch.setenv(name, "1")
        with pytest.raises(pytest.fail.Exception):
            node()


# ---------------------------------------------------------------- what a component may hold
# Everywhere else Svelte writes text as text. These three take markup, each from one place that's known (the plan, "Text into markup")
RAW = {f"app/web/src/ui/{n}.svelte" for n in ("Icon", "ServerSvg", "OldHtml")}


def _faults(path, text):
    """What's in a component that may not be"""
    out = []
    if re.search(r"<style\b", text):
        out.append("a <style>: its rules go in static/app.css")
    if re.search(r"\{\s*@html\b", text) and path not in RAW:
        out.append("{@html}: only " + ", ".join(sorted(os.path.basename(p) for p in RAW)) + " may")
    # (the words of one tag, where "=>" doesn't end it)
    for tag in re.findall(r"<[a-z](?:=>|[^<>])*>", text):
        if "data-act" in tag and re.search(r"\son[a-z]+=|\{on[a-z]+\}", tag):
            out.append(f"data-act and a handler on one element, so a press counts twice: {tag}")
    return out


def test_a_component_has_no_style_of_its_own_and_no_raw_markup():
    assert {p: f for p, text in WEB.items() if p.endswith(".svelte") and (f := _faults(p, text))} == {}
    # there were none when this was written, so that it can tell is shown on made-up ones
    assert _faults("app/web/src/pages/A.svelte", "<p>x</p>\n<style>\np { color: red }</style>") and _faults("addons/a/web/A.svelte", "<p>{@html name}</p>")
    assert _faults("app/web/src/pages/A.svelte", '<button data-act="a" onclick={() => b()}>x</button>') and not _faults("app/web/src/pages/A.svelte", '<a data-act="a">x</a><b onclick={b}>y</b>')
    assert _faults("app/web/src/ui/Icon.svelte", "<svg>{@html path}</svg>") == [] and _faults("app/web/src/pages/A.svelte", _read("tests/fixtures/Rendered.svelte")) == []


WRITES = r"\bS\.cfg(?:\.(?:me|ui|ui_locked))? = "                          # the whole of it
PARTS = r"\bS\.cfg(?:\.(?:me|ui))?(?:\[[^\]]*\]|\.(?!me\b|ui\b|ui_locked\b)\w+) = "      # one field. No component reads any of these yet
WRITES_A_PART = {"app/web/src/main.ts": 2, "app/web/src/tips.ts": 2, "app/web/src/changes.ts": 2, "app/web/src/photos.ts": 1, "app/web/src/profile.ts": 1}


def test_who_is_signed_in_and_the_options_are_written_where_components_are_told():
    """S is a plain object: a component isn't told when it changes, and would go on showing what an account may do no longer. So it's
    written in state.ts alone, whose setters tell (shared.svelte.ts). A field on its own gets a setter with the first component that reads it."""
    state = "app/web/src/state.ts"
    assert [p for p, text in WEB.items() if re.search(WRITES, text)] == [state]
    assert len(re.findall(WRITES, WEB[state])) == 4 and WEB[state].count('; changed("cfg"); };') == 3
    assert {p: n for p, text in WEB.items() if (n := len(re.findall(PARTS, text)))} == WRITES_A_PART, "through a setter in state.ts, if a component reads it"
    assert re.search(WRITES, "S.cfg.me = m;") and not re.search(WRITES, "if (S.cfg === c) x = S.cfg.me;")
    # old modules reach the counters through state.ts alone: tests run them in Node, where a *.svelte.ts can't be loaded
    assert [p for p, text in WEB.items() if p.endswith(".ts") and '/shared.svelte"' in text] == [state]


LISTS = r"\bS\.(?:results|layout|sel|selecting|openItem|bar|atWork) = |\bS\.sel\.(?:add|delete|clear)\("
# An album and the photos tick their own pictures, which no component follows yet: with the stage that moves them they go through setSel and setSelecting
LISTS_OLD = {"app/web/src/albums.ts": 10, "app/web/src/timeline.ts": 10}


def test_a_list_is_told_of_whats_ticked_open_and_found():
    """The lists of files (ui/ItemList.svelte) and the bar for what's ticked follow S through the counters alone: what's written past the setters
    of state.ts isn't shown."""
    state = "app/web/src/state.ts"
    assert {p: n for p, text in WEB.items() if p != state and (n := len(re.findall(LISTS, text)))} == LISTS_OLD
    for name in ("results", "layout", "sel", "selecting", "openItem", "bar", "atWork"):
        setter = re.search(rf"^export const set\w+ = [^\n]*(?:\n  [^\n]*)*\bS\.{name} = [^\n]*(?:\n  [^\n]*)*", WEB[state], re.M)
        assert len(re.findall(rf"\bS\.{name} = ", WEB[state])) == 1 and setter and f'changed("{name}")' in setter[0], name


# ---------------------------------------------------------------- markup put together by hand: only ever less of it
KINDS = {
    "markup": r"\b(?:innerHTML|outerHTML|insertAdjacentHTML)\b",
    "inline handler": r"""(?<![\w.-])on[a-z]+=\\?["']""",
    "javascript:": r"javascript:",
    "bindPopup": r"\bbindPopup\(",
    "divIcon": r"\bdivIcon\(\{\s*html\b",
}
# How many lines there are of each, in each file, at the last stage of the move (a line per file, so that two changes at once don't meet)
LINES = {
    "addons/ai/web/ai.ts": {"markup": 11},
    "addons/assistants/web/assistants.ts": {"markup": 4, "inline handler": 1, "javascript:": 2},
    "addons/binder/web/binder.ts": {"markup": 7, "javascript:": 4},
    "addons/business/web/business.ts": {"markup": 6, "javascript:": 3},
    "addons/docedit/web/docedit.ts": {"markup": 2, "inline handler": 1},
    "addons/family/web/family.ts": {"markup": 9, "javascript:": 2},
    "addons/household/web/inventory.ts": {"markup": 5, "javascript:": 3},
    "addons/household/web/upkeep.ts": {"markup": 7, "javascript:": 1},
    "addons/recipes/web/recipes.ts": {"markup": 5},
    "addons/remote/web/remote.ts": {"markup": 1},
    "addons/rentals/web/bank.ts": {"markup": 4, "javascript:": 5},
    "addons/rentals/web/properties.ts": {"markup": 9, "javascript:": 1},
    "addons/resumes/web/resumes.ts": {"markup": 10, "javascript:": 1},
    "addons/shipping/web/shipping.ts": {"markup": 3, "javascript:": 1},
    "addons/subscriptions/web/subscriptions.ts": {"markup": 2, "javascript:": 1},
    "addons/taxes/web/taxes.ts": {"markup": 1, "javascript:": 1},
    "addons/travel/web/travel.ts": {"markup": 8, "javascript:": 2},
    "addons/vehicles/web/vehicles.ts": {"markup": 9, "javascript:": 3},
    "app/web/src/accounts-page.ts": {"markup": 8},
    "app/web/src/addons-page.ts": {"markup": 4, "javascript:": 1},
    "app/web/src/albums.ts": {"markup": 6, "inline handler": 2, "javascript:": 1},
    "app/web/src/analytics.ts": {"markup": 4, "javascript:": 1},
    "app/web/src/appearance.ts": {"markup": 4},
    "app/web/src/archive.ts": {"markup": 8},
    "app/web/src/ask.ts": {"markup": 4, "javascript:": 5},
    "app/web/src/automations.ts": {"markup": 6, "javascript:": 1},
    "app/web/src/browse.ts": {"markup": 2, "javascript:": 2},
    "app/web/src/changes.ts": {"markup": 1, "javascript:": 2},
    "app/web/src/check.ts": {"markup": 3},
    "app/web/src/cleanup.ts": {"markup": 1, "javascript:": 1},
    "app/web/src/connections.ts": {"markup": 7, "inline handler": 1},
    "app/web/src/deadlines.ts": {"markup": 2, "javascript:": 1},
    "app/web/src/details.ts": {"markup": 4, "divIcon": 1},
    "app/web/src/dom.ts": {"markup": 1},
    "app/web/src/drive.ts": {"markup": 1, "javascript:": 1},
    "app/web/src/events.ts": {"markup": 1, "javascript:": 2},
    "app/web/src/filemenu.ts": {"markup": 2},
    "app/web/src/filters.ts": {"markup": 2},
    "app/web/src/form.ts": {"markup": 3},
    "app/web/src/home.ts": {"markup": 2, "javascript:": 3},
    "app/web/src/immich-import.ts": {"markup": 2},
    "app/web/src/import.ts": {"markup": 1},
    "app/web/src/items.ts": {"markup": 6},
    "app/web/src/library.ts": {"markup": 4, "inline handler": 3, "javascript:": 5},
    "app/web/src/movein.ts": {"markup": 2, "javascript:": 1},
    "app/web/src/music.ts": {"markup": 11, "javascript:": 4},
    "app/web/src/offfiles.ts": {"markup": 3},
    "app/web/src/offline.ts": {"markup": 1},
    "app/web/src/pageload.ts": {"markup": 3},
    "app/web/src/palette.ts": {"markup": 2},
    "app/web/src/pdf.ts": {"markup": 9, "javascript:": 2},
    "app/web/src/people.ts": {"markup": 3, "javascript:": 1},
    "app/web/src/phone.ts": {"markup": 6},
    "app/web/src/photos.ts": {"markup": 7, "inline handler": 5, "javascript:": 2, "bindPopup": 3, "divIcon": 2},
    "app/web/src/player.ts": {"markup": 6},
    "app/web/src/prefs.ts": {"markup": 2},
    "app/web/src/preview.ts": {"markup": 8, "inline handler": 1, "javascript:": 1},
    "app/web/src/profile.ts": {"markup": 1, "javascript:": 1},
    "app/web/src/push.ts": {"markup": 1},
    "app/web/src/reader.ts": {"markup": 1},
    "app/web/src/recycle.ts": {"markup": 2},
    "app/web/src/review.ts": {"markup": 15, "javascript:": 9},
    "app/web/src/router.ts": {"markup": 17, "javascript:": 3},
    "app/web/src/safety.ts": {"markup": 2, "javascript:": 1},
    "app/web/src/scan.ts": {"markup": 3},
    "app/web/src/search.ts": {"markup": 4, "javascript:": 1},
    "app/web/src/security.ts": {"markup": 13, "inline handler": 1, "javascript:": 2},
    "app/web/src/settings-search.ts": {"markup": 3},
    "app/web/src/settings.ts": {"markup": 12, "inline handler": 2, "javascript:": 1},
    "app/web/src/signin-service.ts": {"markup": 2},
    "app/web/src/similar.ts": {"markup": 2, "javascript:": 1},
    "app/web/src/squid.ts": {"markup": 2},
    "app/web/src/status.ts": {"markup": 2, "javascript:": 2},
    "app/web/src/tasks.ts": {"markup": 1},
    "app/web/src/timeline.ts": {"markup": 16, "inline handler": 1, "javascript:": 1},
    "app/web/src/tips.ts": {"markup": 2},
    "app/web/src/ui/RenameBox.svelte": {"javascript:": 1},
    "app/web/src/updates.ts": {"markup": 4},
    "app/web/src/viewer.ts": {"markup": 13, "inline handler": 1},
}


def _lines():
    have = {}
    for path, text in WEB.items():
        for kind, sign in KINDS.items():
            if n := sum(1 for line in text.splitlines() if re.search(sign, line)):
                mine = have.setdefault(path, {})
                mine[kind] = mine.get(kind, 0) + n
    return have


def test_markup_written_by_hand_only_gets_less():
    have = _lines()
    now = {(f, k): have.get(f, {}).get(k, 0) for f in {*have, *LINES} for k in KINDS}
    was = {(f, k): LINES.get(f, {}).get(k, 0) for f, k in now}
    # Less of it passes: each stage of the move writes the lower numbers in. More of it on a page that has moved is built in its
    # component; on a page that hasn't moved yet, raise its number here, so that whoever reads the change sees it
    assert {at: f"{n}, and {was[at]} before" for at, n in now.items() if n > was[at]} == {}, \
        "more markup written by hand than before (the page is moving to Svelte): build it in a component or as elements, or raise the number in LINES"


# ---------------------------------------------------------------- every button does something
# A name that markup gives a button itself, or through one of the small functions that write one
NAMED = [r"""data-act=\{?\\?["']?(\w+)""", r"""data-act="\$\{[^}"]*\?\s*"(\w+)"\s*:\s*"(\w+)"\}""", r'\bpageRow\("(\w+)"', r'\bbutton\([^"]{0,40}"(imm\w+)"', r'\bpick\([^,]+, "(ac\w+)"', r'\bact: "(\w+)"']
# And where the name comes from a variable: what fills it is read above, or in the test
BY_VARIABLE = {"app/web/src/accounts-page.ts": 2, "app/web/src/check.ts": 1, "app/web/src/dom.ts": 1, "app/web/src/immich-import.ts": 1}
NAMES = 500        # a little under today's 530; it goes down as pages move


def _handled(text):
    """What a file does when a button is pressed or a box changes: the keys of its `actions` (in events.ts, of build()) and of an add-on's
    `change`, and the names that its own listeners look for."""
    out = set(re.findall(r"""\bact === "(\w+)\"""", text)) | set(re.findall(r"^  (?:change|actions): \{ (\w+): ", text, re.M))      # (in register() itself)
    for what in re.finditer(r"^(?:export const (?:actions|change)\b[^\n]*? = |const build = \(\) => \()\{(?:\n(.*?)^\}| ([^\n]*)\};?$)", text, re.S | re.M):
        out |= set(re.findall(r"^  (?:async )?(\w+)(?=[:,(])", what[1], re.M) if what[1] else re.findall(r"^(\w+):", what[2]))
    return out


def _named():
    out = {}
    for path, text in WEB.items():
        for sign in NAMED:
            for m in re.finditer(sign, text):
                for name in filter(None, m.groups()):
                    out.setdefault(name, set()).add(path)
    menu = re.search(r"const acts: Partial<Record<MenuAct, string>> = \{ (share: \"\w+\".*?) \};", WEB["app/web/src/filemenu.ts"])
    for name in re.findall(r': "(\w+)"', menu[1]):                              # a folder's menu
        out.setdefault(name, set()).add("app/web/src/filemenu.ts")
    for name in re.findall(r'"act:(\w+)"', _read("app/nasby/selfcheck.py")):    # the System check's, by the server
        out.setdefault(name, set()).add("app/nasby/selfcheck.py")
    return out


def test_every_button_has_something_that_it_does():
    """A page's old button is pressed by name: where nothing goes by that name any more, it does nothing and says nothing."""
    names, does = _named(), set().union(*map(_handled, WEB.values()))
    assert len(names) >= NAMES and len(does) >= NAMES, (len(names), len(does))
    assert {"dupResolve", "fmKind", "cuPick", "fsTrashFolder", "bulkAddTag", "fsRenameItem", "immCopy", "dbCompact", "acAll", "albumNewSmart"} <= set(names), "a way of naming one isn't seen any more"
    assert {n: sorted(at) for n, at in names.items() if n not in does} == {}
    filled = Counter(p for p, text in WEB.items() for _ in re.finditer(r'(?<!\[)data-act=(?:"\$|\{)(?!\{[^}"]*\?)', text))
    assert filled == BY_VARIABLE, "a name that comes from a variable: see that NAMED finds what fills it"


# ---------------------------------------------------------------- what the apps on people's phones go by
def _apps():
    """What the apps' web view names of the page, out of the Swift that puts it there: {what: the ways one looks for it}"""
    swift = _read(SWIFT)
    styles = re.search(r'var styles: String \{\s*"""\n(.*?)"""', swift, re.S)[1]
    picked = [rule.split("{")[0] for rule in styles.splitlines()] + re.findall(r"querySelector\('([^']+)'\)", swift)
    named = {m[0] for s in picked for m in re.finditer(r"[#.][a-z][\w-]*|\[[^\]]+\]", s)} | {f"#{i}" for i in re.findall(r"getElementById\('([^']+)'\)", swift)}
    kept = set(re.findall(r'Storage\.setItem\("([^"]+)"', swift))
    # the colors: the web's own names, which the app gives its values
    colors = {f"--{n}" for n in re.findall(r'\("([a-z]+)", all\.', swift)} | set(re.findall(r'setProperty\("(--[a-z-]+)"', swift)) | set(re.findall(r"var\((--[a-z]+)\)", styles))
    return named, kept, colors


def test_what_the_apps_name_is_still_there():
    """The iPhone, iPad and Mac apps show the add-ons' pages and some settings in a web view, and hide the page's menu and bars in it by
    these names. An app that's on a phone already can't be changed. tests/browser/ looks for them on the page as it's drawn."""
    named, kept, colors = _apps()
    assert len(named) >= 30 and len(kept) == 4 and len(colors) >= 9, (named, kept, colors)
    assert {"#view", "#youbox", ".acrow", '[data-act="mePw"]', '[data-act="meKeys"]', '[onclick="history.back()"]', ".toolbar", ".toast"} <= named
    css, source = _read("app/nasby/static/app.css"), "\n".join(WEB.values())
    markup = _read("app/nasby/static/index.html") + source

    def there(name):
        if name[0] == "[":                                       # an attribute, as it's written on the element
            return name[1:-1] in markup + css
        word = re.escape(name[1:])
        if name[0] == "#":
            return re.search(rf"""\bid=\\?["']{word}["'\\]|\.id = "{word}\"""", markup)
        # a class: on an element, and not in app.css alone, where a rule can outlive what it was for
        return re.search(rf"""\bclass(?:Name)?\s?=\s?\\?["'`{{][^"'`>]*(?<![\w-]){word}(?![\w-])|classList\.\w+\("{word}"|class:{word}\b|["'`\s]{word}["'`\s]""", markup)
    assert sorted(n for n in named if not there(n)) == []
    assert sorted(c for c in colors if not re.search(rf"{c}\s*:", css)) == []
    early = source + _read("app/web/src/dom.ts")
    assert sorted(k for k in kept if k not in early and not re.search(rf"""\bls\("{k.removeprefix("nasby.")}\"""", early)) == []
