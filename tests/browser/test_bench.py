"""How fast the busiest pages are, with a lot on them. A page that moves to Svelte has to stay within what it took before (the limits in
docs/superpowers/plans/2027-01-01-svelte.md), on the same computer with nothing else running on it.

    pytest tests/browser -q -s -m bench          BENCH=numbers.json keeps the numbers as well

It makes what it opens itself, in the trial NAS that's thrown away afterwards."""
import io
import json
import os
import statistics

import pytest

RUNS = 5
FILES, PICTURES, TRASHED, REVIEWS = 5000, 3000, 5000, 500
# name: its address, and what there has to be on it: a page that came up empty is quick and tells nothing. Nearly all show a first
# screenful (150 rows) of what they have, and more as somebody scrolls
PAGES = {
    "Home": ("home", ".content h3", 1),
    "Browse": ("browse/Bench/Files", '.item, [data-act="open"]', 100),
    "Photos": ("photos", "#view img", 20),
    "Search": ("search?q=bench", '.item, [data-act="open"]', 40),
    "Settings": ("settings", ".wsec", 2),
    "Review": ("review", "#view [data-id], #view [data-sid]", REVIEWS),
    "Trash": ("trash", "#view input[type=checkbox]", TRASHED),
    "Tasks": ("tasks", "#view button", 3),
    "Apps": ("apps", "#view button, #view .empty", 1),
}
SCROLLED = ("Browse", "Photos", "Review", "Trash")

# Three seconds of steady scrolling: so far per second, however long a frame takes
SCROLL = """() => new Promise(done => {
  const el = document.scrollingElement, t0 = performance.now(), out = { frames: 0, slow: 0, worst: 0 };
  let before = t0;
  const step = now => {
    if (out.frames++) { const took = now - before; if (took > 33) out.slow++; out.worst = Math.max(out.worst, took); }
    before = now;
    if (now - t0 >= 3000) { out.far = el.scrollTop; scrollTo(0, 0); return done(out); }
    scrollTo(0, Math.max(0, now - t0) * 8);
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
})"""


def _picture(n):
    """A small one of its own colours"""
    from PIL import Image
    out = io.BytesIO()
    Image.linear_gradient("L").resize((320, 240)).convert("RGB").point([(i * (n % 7 + 1) // 7 + n * k) % 256 for k in (1, 3, 5) for i in range(256)]).save(out, "JPEG")
    return out.getvalue()


def _paper():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (600, 800), "white").save(out, "PDF")
    return out.getvalue()


@pytest.fixture(scope="session")
def full_nas(nas):
    import psycopg
    owner = nas.cookies["owner"]
    nas.add({f"Bench/Files/Bench note {i:04}.txt": f"Made-up note {i}".encode() for i in range(FILES)})
    nas.add({f"Photos/Bench/{2015 + i % 10}/IMG_{i:04}.jpg": _picture(i) for i in range(PICTURES)})
    gone = nas.add({f"Bench/Gone/Gone {i:04}.txt": f"Made-up file {i}".encode() for i in range(TRASHED)})
    for i in range(0, TRASHED, 500):            # as somebody does who selects them
        nas.call("POST", "/api/fs/trash", {"item_ids": gone[i:i + 500]}, owner)
    ask = nas.add({f"Bench/Inbox/Scan {i:03}.pdf": b"%PDF-1.4\n%made up " + str(i).encode() for i in range(REVIEWS)})
    with psycopg.connect(nas.db) as c:
        c.cursor().executemany("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) SELECT id, path, %s, 'A made-up reason', 0.9 FROM items WHERE id = %s",
                               [(f"Documents/Bench {n % 20}/Bill {n:03}.pdf", item) for n, item in enumerate(ask)])
        c.execute("ANALYZE")
    nas.call("PUT", "/api/prefs", {"review.batch": REVIEWS}, owner)        # all of them at once, and not 50
    return nas


@pytest.mark.bench
def test_how_fast_the_busiest_pages_are(full_nas, sign_in, engine):
    tab, got = sign_in("owner"), {}
    for name, (route, what, least) in PAGES.items():
        runs, scrolled = [], []
        for _ in range(RUNS):
            start = "home" if name != "Home" else "browse"
            if tab.at() != start:
                tab.go(start)
            runs.append(tab.go(route))
            if name in SCROLLED:
                scrolled.append(tab.page.evaluate(SCROLL))
                tab.quiet()
        there = tab.page.locator(what).count()
        assert there >= least, f"{name} has only {there} of {what}"
        got[name] = {k: round(statistics.median(r[k] for r in runs)) for k in ("first", "settle", "long", "nodes")}
        if scrolled:
            # where the browser doesn't really draw, no frame is slow: 60 a second it draws, and half of them it may miss here
            assert min(s["frames"] for s in scrolled) >= 90 and min(s["far"] for s in scrolled) > 5000, scrolled
            got[name] |= {"frames": statistics.median(s["frames"] for s in scrolled), "slow": statistics.median(s["slow"] for s in scrolled),
                          "worst": round(statistics.median(s["worst"] for s in scrolled))}
        print(f"\n{name:9} {got[name]}  {[round(r['first']) for r in runs]} {[round(r['settle']) for r in runs]} there: {there}", end="", flush=True)
    if out := os.environ.get("BENCH"):
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"browser": f"{engine} {tab.page.context.browser.version}", "runs": RUNS, "pages": got}, f, indent=1)


# A file pressed in a list, until its name stands in its details (drawn) and until nothing in them changes any more (settle). `answer`: what the
# NAS says of the file is there already, so that what's left is the page's own work
PRESS = """([id, name, answer]) => new Promise(done => {
  const pv = document.querySelector("#pv"), send = window.fetch;
  if (answer) window.fetch = (at, how) => at === `/api/items/${id}` ? Promise.resolve(new Response(answer, { headers: { "Content-Type": "application/json" } })) : send(at, how);
  let drawn = 0, last = 0, t0 = 0;
  const seen = new MutationObserver(() => { last = performance.now(); if (!drawn && pv.querySelector(".pvtitle")?.textContent === name) { pv.offsetHeight; drawn = performance.now(); } });
  seen.observe(pv, { childList: true, subtree: true, characterData: true, attributes: true });
  t0 = performance.now();
  document.querySelector(`#results [data-act="open"][data-id="${id}"]`).click();
  const over = setInterval(() => {
    if (!drawn || performance.now() - last < 250) return;
    clearInterval(over); seen.disconnect(); window.fetch = send;
    done({ drawn: drawn - t0, settle: last - t0 });
  }, 20);
})"""


@pytest.mark.bench
def test_how_fast_a_files_details_open(nas, sign_in):
    names = ("Bench garden.jpg", "Bench paper.pdf")
    ids = nas.add({"Bench/Details/Bench garden.jpg": _picture(1), "Bench/Details/Bench paper.pdf": _paper(), **{f"Bench/Details/Note {i:03}.txt": b"Made-up note %d" % i for i in range(150)}})
    tab = sign_in("owner", "browse/Bench/Details")
    for file, name in zip(ids, names, strict=False):
        said = tab.page.evaluate("id => fetch(`/api/items/${id}`).then(r => r.text())", file)
        for what, answer in (("with the NAS", None), ("the page alone", said)):
            runs = []
            for _ in range(15):
                runs.append(tab.page.evaluate(PRESS, [file, name, answer]))
                tab.quiet()
                tab.page.locator("#pv header button").click()           # not Escape: the browser's PDF viewer has the keys by now
                tab.page.wait_for_function("() => !document.querySelector('#pv').firstElementChild")
            print(f"\n{name:17} {what:14} " + "  ".join(f"{k} {statistics.median(r[k] for r in runs):.1f} ms ({min(r[k] for r in runs):.1f} to {max(r[k] for r in runs):.1f})" for k in ("drawn", "settle")), end="", flush=True)
    tab.wrong = [x for x in tab.wrong if "chrome-extension://" not in x]          # the PDF viewer, closed while it was still loading
