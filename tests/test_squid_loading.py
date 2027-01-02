"""While something is on its way the web app shows the squid from the logo, swimming (docs/superpowers/specs/2026-12-28-squid-loading-design.md).
What only a browser runs is pinned by reading its source."""
import glob
import os
import re

from conftest import ROOT


def _read(*path):
    with open(os.path.join(ROOT, "app", *path), encoding="utf-8") as f:
        return f.read()


def _src(name):
    return _read("web", "src", name)


def test_the_squid_is_an_element_of_its_own_that_stops_when_it_is_gone():
    squid = _src("squid.ts")
    assert 'customElements.define("nas-squid", NasSquid)' in squid
    assert "disconnectedCallback()" in squid and "cancelAnimationFrame(frame)" in squid
    assert 'import "./squid";' in _src("main.ts")
    assert '<div class="content" id="view"><div class="sqwait sqboot" role="status"><nas-squid></nas-squid>' in _read("nasby", "static", "index.html")


def test_it_does_not_swim_where_motion_is_to_be_reduced():
    squid = _src("squid.ts")
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in squid and 'dataset.motion === "reduce"' in squid


def test_the_squid_over_an_opening_page_lies_beside_the_page_not_in_it():
    load = _src("pageload.ts")
    assert '$(".main").appendChild(el);' in load
    assert '.sqold{visibility:hidden!important}' in _read("nasby", "static", "app.css")


def test_a_nas_that_did_not_answer_is_told_apart_and_asked_again():
    assert "throw new NoAnswer(" in _src("dom.ts")
    load = _src("pageload.ts")
    assert "e instanceof NoAnswer" in load and 'fetch("/api/health"' in load and "document.hidden" in load
    # being sent to sign in is not a page that failed
    assert "if (!here() || turnedAway || !load.nothing()) throw e;" in _src("router.ts")


def test_no_page_waits_in_words_only():
    files = [f for x in ("*.ts", "*.svelte") for f in glob.glob(os.path.join(ROOT, "app", "web", "src", "**", x), recursive=True)]
    assert len(files) >= 75, f"only {len(files)} files of the page: the sweep looks in the wrong place"
    every = "".join(open(f, encoding="utf-8").read() for f in files)
    assert not re.search(r"Crunching numbers|Loading map…|>Searching…<|Asking for the log…", every)
    assert '<div class="vpspin" role="status"><nas-squid class="onfilm">' in _src("player.ts")


def test_photos_and_videos_wait_with_the_squid_under_their_heading():
    first = _src("timeline.ts").split("async function first(quiet = false) {", 1)[1]
    # before anything is asked for: the months, and what a search finds
    assert first.index("if (!quiet) body.innerHTML = squidWait();") < first.index("await ")
    assert "\n  await first();" in _src("timeline.ts")            # quiet only when a filter changes what's there already


def test_the_open_page_drawn_again_stays_readable():
    """After a delete, a page is drawn again over itself: a slow answer doesn't hide it."""
    assert "else if (!own && from !== drawnAt) timers.push(setTimeout(hide, WAIT));" in _src("pageload.ts")
