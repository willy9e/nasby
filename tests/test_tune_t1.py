"""Pages that follow something (measuring, an import, a download) go on following it: after an answer that didn't come, and after
their tab was out of sight. The page has no tests of its own, so what it does is read from its source."""
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(*parts):
    with open(os.path.join(ROOT, *(parts if len(parts) > 1 else ("app", "web", "src", *parts))), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end="\n}\n"):
    return src[src.index(start):].split(end)[0]


AI, REMOTE = ("addons", "ai", "web", "ai.ts"), ("addons", "remote", "web", "remote.ts")

# the file, what asks again, what draws, and the one timer it asks with
PAGES = [(("analytics.ts",), "const again = ", "viewAnalytics()", "S.anPoll"),
         (("recycle.ts",), "const again = ", "viewRecycle()", "S.anPoll"),
         (("import.ts",), "const again = ", "viewImport()", "timer"),
         (AI, "function again()", "draw(true)", "timer"),
         (REMOTE, "function again()", "draw(true)", "timer")]


@pytest.mark.parametrize("page,start,draws,timer", PAGES, ids=[p[0][-1] for p in PAGES])
def test_a_page_goes_on_asking_after_a_missed_answer_and_a_hidden_tab(page, start, draws, timer):
    src = _src(*page)
    again = _part(src, start, "\n};\n" if start.startswith("const") else "\n}\n")
    assert "document.hidden" in again and again.index("document.hidden") < again.index(draws), "a hidden tab asks nothing, and carries on later"
    assert re.search(re.escape(draws) + r"\.catch\(\(\) => later\(", again), "an answer that didn't come ends the asking"
    assert "guard(" not in again, "a line at the bottom for every answer that didn't come"
    # one timer to a page: whatever sets it takes the one that's waiting away first
    assert src.count(f"{timer} = setTimeout(") + src.count(f"{timer} = window.setTimeout(") == 1
    later = _part(src, "const later = ", "\n")
    assert later.index(f"clearTimeout({timer})") < later.index("setTimeout(again")


def test_analytics_stays_on_the_screen_while_the_nas_is_measured():
    """Every 15 seconds the page went blank for the squid and came back at the top."""
    js = _part(_src("analytics.ts"), "export async function viewAnalytics()")
    assert 'if (!open) view().innerHTML = squidWait();' in js and js.count("squidWait()") == 1
    assert "if (poll && open && text === drawn) return;" in js                       # the same answer: left as it is
    assert js.index("if (a.running) later(") < js.index("text === drawn")            # and asked again all the same
    assert '<div class="toolbar" id="anpage">' in js


def test_status_goes_on_after_its_tab_was_hidden():
    js = _part(_src("status.ts"), "export async function viewStatus()")
    again = _part(js, "const again = ", "\n  };")
    assert re.search(r"if \(document\.hidden\) \{ statusTimer = setTimeout\(again, \d+\); return; \}", again)
    assert "guard(" not in again
    assert 'lastKnown<Storage>("/api/storage")]);' in js and "const stor = await" not in js       # asked along with the rest


def test_a_download_of_smart_features_is_followed_past_a_missed_answer():
    src = _src("settings.ts")
    for name, box in (("smart", "#smart"), ("chip", "#smart")):
        later = _part(src, f"const {name}Later = ", "\n};\n")
        assert later.index(f"clearTimeout({name}Timer)") < later.index(f"{name}Timer = setTimeout(")
        assert f'if (!$maybe("{box}")) return;' in later and "document.hidden" in later
    smart, chip = _part(src, "async function smartDraw()"), _part(src, "async function chipDraw()")
    assert "setTimeout(" not in smart + chip
    assert 'if (!m || !p || !n) { smartLater(5000); if (!(m || p || n) || box.querySelector(".it")) return; }' in smart
    assert "if (!c) return chipLater();" in chip


def test_a_download_on_the_other_computer_is_followed_past_a_missed_answer():
    js = _part(_src(*AI), "async function pulls()")
    assert "document.hidden ? null :" in js and "if (st) el.innerHTML" in js
    assert "if (!st || " in js and js.index("clearTimeout(pullTimer)") < js.index("pullTimer = window.setTimeout(pulls")


@pytest.mark.parametrize("page,fields", [(AI, "#aipage input, #aipage select"), (REMOTE, "#remote input")], ids=["ai", "remote"])
def test_nothing_is_drawn_over_a_box_somebody_is_in(page, fields):
    draw = _part(_src(*page), "async function draw(poll: boolean)")
    assert f'poll && document.activeElement?.matches("{fields}")' in draw
    assert draw.index("document.activeElement") < draw.index("view().innerHTML =")


def test_what_was_typed_on_the_ai_page_stays_while_it_sets_up():
    draw = _part(_src(*AI), "async function draw(poll: boolean)")
    kept = 'document.querySelectorAll<HTMLInputElement>("#aipage input, #aiMany")'
    assert draw.index(kept) < draw.index("view().innerHTML =") < draw.index("for (const [id, v] of typed)")
