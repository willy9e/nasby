"""The System check's page as it's drawn (app/web/src/pages/Check.svelte). What its buttons do is in tests/browser/test_check.py."""
import glob
import os
import re

from conftest import ROOT
from web_render import render


def _row(key, state=None, **more):
    return {"key": key, "name": f"Check {key}", "icon": "file", "state": state, "said": "", "fix": "", "link": "", "at": "2026-03-09T12:00:00+00:00" if state else None,
            "seconds": None, **more}


def page(*checks):
    return render("app/web/src/pages/Check.svelte", {"params": {}, "rest": "", "data": {"version": "0.0.0", "checks": list(checks)}})


def _head(html):
    return re.sub(r"<[^>]*>", "", re.search(r'<div class="card" id="ckhead" role="status">(.*?)</div>', html, re.S)[1])


def _rows(html):
    return re.findall(r'<div class="it ckrow .*?(?=<div class="it ckrow |</div>$)', html.split('id="cklist">')[1], re.S)


def test_the_top_card_says_where_things_stand():
    assert _head(page(_row("a"), _row("b"))) == "Not run yet Takes about a minute. It sends one test alert, and changes nothing."
    assert _head(page(_row("a", "fail"), _row("b", "warn"), _row("c", "ok"), _row("d", "off"))).startswith("1 thing doesn't work 1 working, 1 not set up · last checked Mar 9, 2026")
    assert _head(page(_row("a", "fail"), _row("b", "fail"))).startswith("2 things don't work 0 working · last checked ")
    assert _head(page(_row("a", "warn"), _row("b", "ok"))).startswith("Everything works, 1 thing to look at 1 working · ")
    assert _head(page(_row("a", "warn"), _row("b", "warn"))).startswith("Everything works, 2 things to look at ")
    assert _head(page(_row("a", "ok"), _row("b"))).startswith("Everything works 1 working · ")


def test_each_row_says_how_it_went_and_what_to_do():
    html = page(_row("ok", "ok", said="All <b>&fine", link="#/apps"), _row("warn", "warn", said="Hm", fix="Do <i>this", link="#/apps"),
                _row("fail", "fail", fix="Mend it"), _row("off", "off", fix="Set one", link="#/settings/backups"), _row("new"))
    rows = _rows(html)
    assert len(rows) == 5 and "<b>&" not in html and "<i>" not in html                      # what the NAS says is text
    for row, look, mark, chip, button in zip(rows, ("ok", "warn", "fail", "off", ""), ("✓", "!", "×", "–", ""),
                                             ('good">Works', 'warn">Look at this', 'warn">Doesn\'t work', 'off">Not set up', 'off">Not checked yet'), ("Again",) * 4 + ("Check",)):
        assert row.startswith(f'<div class="it ckrow {look}') and f'<span class="ckmark" aria-hidden="true">{mark}</span>' in row
        assert f'<span class="state {chip}</span>' in row and f'<button class="sm ghost">{button}</button>' in row
    assert '<div class="name">Check ok <span' in rows[0] and "All &lt;b>&amp;fine</div>" in rows[0]
    assert "<b>What to do:</b> Do &lt;i>this" in rows[1] and "<b>What to do:</b> Mend it" in rows[2] and "<b>To use it:</b> Set one" in rows[3]
    assert "ckfix" not in rows[0] + rows[4]
    # a page to open: not for one that works
    assert "<a " not in rows[0] + rows[2] + rows[4]
    assert '<a class="btn sm" href="#/apps">Open</a>' in rows[1] and '<a class="btn sm" href="#/settings/backups">Set it up</a>' in rows[3]


def test_a_fix_that_the_server_names_is_a_button_also_on_a_check_that_works():
    said = [open(p, encoding="utf-8").read() for p in [os.path.join(ROOT, "app", "nasby", "selfcheck.py"), *glob.glob(os.path.join(ROOT, "addons", "*", "addon_*", "*.py"))]]
    names = {n for text in said for n in re.findall(r'"act:(\w+)"', text)}
    assert "dbCompact" in names, names
    for name in names:
        # one that this page doesn't know gets a button that says no more than this
        assert "Do it" not in page(_row("database", "ok", link=f"act:{name}")), name
    assert '<button class="sm">Compact</button>' in page(_row("database", "ok", link="act:dbCompact"))
    assert '<button class="sm" data-act="madeUp">Do it</button>' in page(_row("x", "warn", link="act:madeUp"))          # old code's, by its name


def test_the_top_line():
    html = page(_row("a"))
    assert '<h2 style="margin:0">System check</h2>' in html and 'class="muted small"></span><span class="right row"' not in html
    top = re.search(r'<span class="right row" style="flex-wrap:wrap;justify-content:flex-end">(.*?)</span></div>', html, re.S)[1]
    assert 'class="pdots"' in top and 'id="ckall"' in top and '<span class="lword">Check everything</span>' in top
    assert top.index('class="pdots"') < top.index('id="ckall"') and "Copy report" not in html and "Download diagnostics" not in html
