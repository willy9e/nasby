"""Uploads in pieces, with progress: what the page does (upload.ts, browse.ts, drop.js). The web app has no tests of its own, so
what only a browser runs is pinned here by reading the page's source. The NAS's side is test_upload_pieces.py."""
import os

from conftest import ROOT


def _file(*path):
    with open(os.path.join(ROOT, "app", *path), encoding="utf-8") as f:
        return f.read()


def _between(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at + len(start))]


def test_only_a_big_file_goes_in_pieces_and_never_whole_into_memory():
    up = _file("web", "src", "upload.ts")
    assert "export const PIECE = 64 * 1024 * 1024;" in up
    assert "await (f.size <= PIECE ? this.whole(f) : this.pieces(f));" in up
    assert "f.slice(n * piece, n * piece + long(n))" in up and "arrayBuffer" not in up
    drop = _file("nasby", "static", "drop.js")
    assert "const PIECE = 64 * 1048576," in drop and "await (f.size > PIECE ? sendPieces : send)(f, st);" in drop
    assert "f.slice(n * s.piece, n * s.piece + long(n))" in drop
    # what's sent as a sentence is said to be JSON: without that the NAS turns the question down
    assert 'setRequestHeader("Content-Type", "application/json")' in drop
    assert 'x.setRequestHeader("Content-Type", file ? "application/octet-stream" : "application/json")' in up


def test_what_the_connection_broke_is_tried_three_times_and_no_other_no_is():
    up, drop = _file("web", "src", "upload.ts"), _file("nasby", "static", "drop.js")
    for page in (up, drop):
        assert "TRIES = 3, WAIT = 3000" in page
        again = _between(page, "const again = ", ";\n")
        assert "x.status === 0" in again and "x.status >= 500" in again and "being sent a second time" in again
        assert "Waiting for the connection…" in page
        assert "What had arrived of that file" in page        # lost on the way: asked again which pieces to send
        assert "round === TRIES" in page                      # and not for ever
    assert "n === TRIES || !again(x)" in up and "n === TRIES || !again(x)" in drop
    # nor does a connection that says nothing hang the upload
    assert "SILENT = 60_000" in up and "SILENT = 60000" in drop


def test_stopping_asks_once_and_takes_away_what_had_arrived():
    up = _file("web", "src", "upload.ts")
    ask = _between(up, "  private ask() {", "\n  }\n")
    assert ask.count("askAnyway(") == 1 and ask.index("askAnyway(") < ask.index("this.stopped = true;")
    assert "this.request(\"DELETE\", `/api/fs/upload/pieces/${encodeURIComponent(id)}`, null, 0, true)" in up
    assert "if (this.stopped) return this.giveUp(id, f);" in up
    browse = _between(_file("web", "src", "browse.ts"), "export async function uploadFiles(", "\n}\n")
    assert "if (up.stopped) break;" in browse and "if (up.stopped && !r.ok) break;" in browse
    assert "`Upload stopped: ${done} of ${fs.length} file" in browse


def test_leaving_is_asked_about_only_while_an_upload_runs():
    up = _file("web", "src", "upload.ts")
    assert up.count('window.addEventListener("beforeunload", leaving)') == 1
    assert up.count('window.removeEventListener("beforeunload", leaving)') == 1
    assert "if (!running.size) {" in _between(up, "  constructor(", "running.add(this);")
    assert "if (!running.size) {" in _between(up, "  end() {", "\n  }\n")
    # not of somebody who has signed out, and nothing more of theirs is sent, as with fetch (signed-out.ts)
    assert "return this.asks && !this.over();" in up and "if (this.over()) return new Promise(() => {});" in up


def test_the_card_is_on_browse_and_the_sidebars_line_everywhere_else():
    up = _file("web", "src", "upload.ts")
    assert 'const away = () => parseHash().route !== "browse";' in up
    assert "if (u && away() && row) {" in up and "} else line?.a.remove();" in up and "row.after(l.a);" in up
    # a phone, a folded menu and an account with no status card have no line to show it in: the card stays
    assert "stack.hidden = !!line?.a.getClientRects().length;" in up
    css = _file("nasby", "static", "app.css")
    assert ".upstack[hidden]{display:none}" in css and "background:var(--fill)" in _between(css, ".upbar i{", "}")
    assert ".sfcard:has(>.sfup)>.sftask{display:none}" in css


def test_stopping_is_asked_also_where_only_deleting_is():
    """As Nasby comes, a question that says nothing of deleting is answered yes without being shown: ✕ stopped at once."""
    up = _file("web", "src", "upload.ts")
    assert 'askAnyway("Stop the upload?' in up and "confirm(" not in up
