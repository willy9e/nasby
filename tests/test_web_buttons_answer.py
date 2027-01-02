"""Two things on the page that looked as if they worked and did nothing: the help under the kind of alert in Settings never changed,
and "Use my details" on a form spoke of a box that had just opened when none had."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "app", "web", "src")


def _src(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


def test_no_handler_written_into_the_page_asks_for_what_the_page_cant_see():
    """The page is built into one closed bundle: a handler written into its HTML sees the browser's names and `this`, and none of the
    code's own. One that names a constant of the code ends in an error when it runs."""
    found = []
    paths = [p for top in (WEB, os.path.join(ROOT, "addons", "*", "web")) for x in ("*.ts", "*.svelte") for p in glob.glob(os.path.join(top, "**", x), recursive=True)]
    assert len(paths) >= 130, f"only {len(paths)} files: the sweep looks in the wrong place"
    for path in paths:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        found += [(os.path.basename(path), h) for h in re.findall(r' on[a-z]+="([^"]*)"', text) if re.search(r"\b[A-Z][A-Z_]{2,}\b", h)]
    assert not found, found


def test_picking_another_kind_of_alert_shows_its_help_and_its_boxes():
    assert '<select data-k="notify_provider" data-act="alertKind">' in _src("connections.ts")
    assert 'if (act === "alertKind") alertKind(el.value);' in _src("events.ts")
    body = _src("connections.ts").split("export function alertKind(kind: string) {")[1].split("\n}\n")[0]
    assert '"[data-for]"' in body and "NOTIFY_HELP[kind]" in body


def test_use_my_details_opens_the_box_it_speaks_of():
    form = _src("form.ts")
    mine = form.split("fmMine: ")[1].split("fmSign: ")[0]
    opens = form.split("function openDetails(")[1].split("\n}\n")[0]
    assert "openDetails(e)" in mine and ".optbtn" not in form
    assert '"#view .pdots"' in opens and 'dataset.route = "form"' in opens and "prefsActions.pageOpts" in opens
