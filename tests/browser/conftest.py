"""The page in a real browser, against a trial NAS with made-up files (ios/dev/test_server.py with PEOPLE=1), which is started here on ports,
in a folder and with a database of its own, and is gone again afterwards.

    cd app/web && node build.mjs                 first: nothing is built here
    pytest tests/browser -q                      one run at a time
    pytest tests/browser -q -m bench             the speed of the busiest pages (test_bench.py), only when it's asked for

It uses the Chrome of this computer, and in CI (or with BROWSERS="chromium firefox webkit") the browsers that Playwright brings. No
browser is downloaded here. `pytest tests` leaves this folder out: name it."""
import ast
import base64
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlsplit, urlunsplit

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "ios", "dev", "test_server.py")
BROWSERS = (os.environ.get("BROWSERS") or ("chromium firefox webkit" if os.environ.get("CI") else "chrome")).split()
ADDONS = sorted(x for x in os.listdir(os.path.join(ROOT, "addons")) if os.path.isdir(os.path.join(ROOT, "addons", x, "web")))
# who the trial NAS has, by what they are: the name to sign in with
PEOPLE = {"owner": "sam", "admin": "alex", "editor": "kim", "contributor": "mira", "viewer": "tax"}


def _said(name):
    """A constant of test_server.py, read and not imported: as it's imported it makes itself ready to wipe a database."""
    with open(SERVER, encoding="utf-8") as f:
        return next(ast.literal_eval(n.value) for n in ast.parse(f.read()).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == name)


def _names():
    """{"locked": [...], ...}: of what the trial NAS hides, the words that are nowhere else, in small letters"""
    def word(path):
        return path.rsplit("/", 1)[-1].split(" ")[0].lower()
    return {what: [w for w in (word(folder), word(file)) if not w.isdigit()] for what, (folder, file) in _said("HIDDEN").items()}


HIDDEN = _names()


# ---------------------------------------------------------------- which tests are run
def pytest_ignore_collect(collection_path, config):
    """These start a server and a browser: only for who names this folder, and not along with all the others."""
    return None if any("browser" in str(a) for a in config.args) else True


def pytest_configure(config):
    config.addinivalue_line("markers", "bench: the speed of the busiest pages, for some minutes. Only with -m bench")


def pytest_collection_modifyitems(config, items):
    if "bench" not in config.option.markexpr:
        items[:] = [i for i in items if not i.get_closest_marker("bench")]


def pytest_generate_tests(metafunc):
    if "engine" in metafunc.fixturenames:
        metafunc.parametrize("engine", BROWSERS, scope="session")


# What tests/conftest.py does around every other test, for a server that runs inside the test: this one runs by itself
@pytest.fixture(scope="session", autouse=True)
def fake_servers():
    yield


@pytest.fixture(autouse=True)
def _replies_match_schemas():
    yield


@pytest.fixture(autouse=True)
def _os_rename_can_be_stood_in_for():
    yield


@pytest.fixture(autouse=True)
def _sleep_can_be_stood_in_for():
    yield


# ---------------------------------------------------------------- the trial NAS
def only_here(url):
    """The address, when it's this computer's. Nothing here may ever look at a real NAS: these tests walk through everything that's on
    it, delete files, and take pictures that end up in a public place."""
    at = urlsplit(url)
    if at.scheme != "http" or at.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError(f"{url} isn't this computer. The browser tests only ever open a trial NAS on 127.0.0.1")
    return f"http://{at.netloc}"


def _free_ports(n):
    held = [socket.socket() for _ in range(n)]
    try:
        for s in held:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in held]
    finally:
        for s in held:
            s.close()


class Nas:
    """The trial NAS: its address, its database, its folder, and the environment that its own functions need in another process"""

    def __init__(self, log):
        self.log, self.work = log, f"/tmp/nasby-browser-{os.getpid()}"
        self.port, tika, immich = _free_ports(3)
        self.base = only_here(f"http://127.0.0.1:{self.port}")
        at = urlsplit(os.environ.get("DATABASE_URL") or "postgresql://nasby:nasby@localhost:5432/nasby_test")
        self.name = f"nasby_browser_test_{os.getpid()}"
        self.admin, self.db = (urlunsplit(at._replace(path="/" + n)) for n in ("postgres", self.name))
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")}
        self.env = {**keep, "DATABASE_URL": self.db, "WORK": self.work, "PORT": str(self.port), "TIKA_PORT": str(tika), "IMMICH_PORT": str(immich),
                    "PEOPLE": "1", "NASBY_ADDONS_SRC": os.path.join(ROOT, "addons"), "GITHUB_API": "http://127.0.0.1:9", "PYTHONDONTWRITEBYTECODE": "1"}
        self.process = None

    def _sql(self, what):
        import psycopg
        with psycopg.connect(self.admin, autocommit=True) as c:
            c.execute(what)

    def start(self):
        self._sql(f'DROP DATABASE IF EXISTS "{self.name}" WITH (FORCE)')
        self._sql(f'CREATE DATABASE "{self.name}"')
        with open(self.log, "w") as out:
            self.process = subprocess.Popen([sys.executable, SERVER], env=self.env, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        until = time.time() + 300
        while True:
            with contextlib.suppress(OSError), urllib.request.urlopen(self.base + "/api/health", timeout=5) as r:
                if r.status == 200:
                    return
            if self.process.poll() is not None or time.time() > until:
                raise RuntimeError("The trial NAS didn't start:\n" + self.said())
            time.sleep(0.5)

    def said(self):
        with open(self.log, encoding="utf-8", errors="replace") as f:
            return f.read()[-4000:]

    def stop(self):
        if self.process and self.process.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGTERM)
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait(10)
        self._sql(f'DROP DATABASE IF EXISTS "{self.name}" WITH (FORCE)')
        sys.path.insert(0, os.path.dirname(SERVER))
        from work_folder import may_wipe
        if may_wipe(self.work):
            shutil.rmtree(self.work, ignore_errors=True)

    def add(self, files):
        """Puts files there, {path: what's in it}, and into the index the way the scanner leaves them once they've been read: through the
        scanner itself 8,000 take over 20 minutes. Gives their numbers, in the same order."""
        import mimetypes

        import psycopg
        rows = []
        for path, data in files.items():
            full = os.path.join(self.work, "nas", path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "xb") as f:             # never over one that's there
                f.write(data)
            name = os.path.basename(path)
            rows.append((path, name, os.path.splitext(name)[1], len(data), os.stat(full).st_mtime, mimetypes.guess_type(name)[0]))
        with psycopg.connect(self.db) as c:
            c.cursor().executemany("INSERT INTO items (path, name, ext, size, mtime, mime, status) VALUES (%s, %s, %s, %s, to_timestamp(%s), %s, 'done')", rows)
            c.execute("ANALYZE items")
            ids = dict(c.execute("SELECT path, id FROM items WHERE path = ANY(%s)", (list(files),)).fetchall())
        return [ids[path] for path in files]

    def call(self, method, path, body=None, cookie=""):
        r = urllib.request.Request(self.base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                   headers={"Content-Type": "application/json", "Cookie": cookie})
        with urllib.request.urlopen(r, timeout=300) as got:
            return json.loads(got.read() or b"null"), (got.headers.get("Set-Cookie") or "").split(";")[0]


@pytest.fixture(scope="session")
def nas(tmp_path_factory):
    built = [os.path.join(ROOT, "app", "nasby", "static", n) for n in ("app.js", "login.js", "theme.js")]
    if not all(map(os.path.exists, built)):
        pytest.exit("The page isn't built, and nothing is built here: run node build.mjs in app/web first", returncode=2)
    it = Nas(str(tmp_path_factory.mktemp("nas") / "server.log"))
    try:
        it.start()
        it.cookies = {who: it.call("POST", "/api/login", {"name": name, "password": _said("PASSWORD" if who == "owner" else "PEOPLES_PASSWORD")})[1]
                      for who, name in PEOPLE.items()}
        # All but the owner hide sensitive photos. An Admin's is the Admin's own choice: nobody sets it for them
        for x in it.call("GET", "/api/accounts", cookie=it.cookies["owner"])[0]:
            if x["level"] not in ("owner", "admin"):
                it.call("PUT", f"/api/accounts/{x['id']}/prefs", {"locked": {"photos.sensitive": "hide"}}, it.cookies["owner"])
        it.call("PUT", "/api/prefs", {"photos.sensitive": "hide"}, it.cookies["admin"])
        for x in ADDONS:                            # all of them, so that their pages are walked through as well
            it.call("POST", f"/api/addons/{x}", {}, it.cookies["owner"])
        yield it
    finally:
        it.stop()


# ---------------------------------------------------------------- the browser
@pytest.fixture(scope="session")
def browser(engine):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        # Nothing leaves this computer: what isn't for it goes to a proxy that isn't there
        nowhere = {"server": "http://127.0.0.1:9", "bypass": "127.0.0.1"}
        b = p.chromium.launch(channel="chrome", proxy=nowhere) if engine == "chrome" else getattr(p, engine).launch(proxy=nowhere)
        yield b
        b.close()


# Opens an address the way a person's click does, and answers once the page has drawn and has been quiet for a while. What counts as
# drawn is what the loader goes by (app/web/src/pageload.ts): the first thing that's put straight into #view. A page's own waiting line
# (.sqwait) isn't yet the page. first, settle: milliseconds from the click until then, and until the last change before the quiet
OPEN = r"""async ([hash, quiet, limit]) => {
  const v = document.querySelector("#view"), t0 = performance.now();
  let first = 0, last = t0, long = 0;
  // A Svelte page that's left has its old nodes put back into #view (leavePage): those being added again draws nothing
  const was = new Set(v.childNodes);
  const drew = new MutationObserver(r => { if (!first && r.some(x => [...x.addedNodes].some(n => !was.has(n))) && !v.querySelector(":scope > .sqwait:only-child")) first = performance.now(); });
  const any = new MutationObserver(() => { last = performance.now(); });
  const tasks = new PerformanceObserver(l => { for (const e of l.getEntries()) long += e.duration; });
  drew.observe(v, { childList: true }); any.observe(v, { childList: true, subtree: true, characterData: true });
  if (PerformanceObserver.supportedEntryTypes.includes("longtask")) tasks.observe({ entryTypes: ["longtask"] });       // Chrome only
  location.hash = hash;
  while ((!first || performance.now() - last < quiet) && performance.now() - t0 < limit) await new Promise(r => setTimeout(r, 20));
  drew.disconnect(); any.disconnect(); tasks.disconnect();
  return { first: first ? first - t0 : null, settle: last - t0, long, nodes: v.querySelectorAll("*").length, failed: v.querySelector(".sqfail")?.innerText ?? "" };
}"""


TILE = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGO4CwAA3wDeKXlwtgAAAABJRU5ErkJggg==")       # one grey point


# Console warnings that aren't what these tests are about. Each is one whole sentence of one browser about one address or one file
# ({base} is the trial NAS), so that no other warning gets by, and nothing about another file.
KNOWN_WARNINGS = [
    # Firefox and WebKit: index.html preloads /api/config, and they say that the page didn't take that answer. It isn't only late (main.ts
    # asks for it at once). Whether they also say so outside these tests isn't known. Chrome says nothing
    r'\[JavaScript Warning: "The resource at “{base}/api/config” preloaded with link preload was not used within a few seconds\. '
    r'Make sure all attributes of the preload tag are set correctly\." \{{file: "[^"]*" line: 0\}}\]',
    r"The resource {base}/api/config was preloaded using link preload but not used within a few seconds from the window's load event\. "
    r"Please make sure it wasn't preloaded for nothing\.",
    # Firefox, about the script that Playwright puts into it to drive it (juggler), which measures the page while it's still loading.
    # The page's own files aren't named, so the same said of one of them still fails
    r'\[JavaScript Warning: "Layout was forced before the page was fully loaded\. If stylesheets are not yet loaded this may cause a flash of '
    r'unstyled content\." \{{file: "chrome://juggler/content/content/main\.js" line: \d+\}}\]',
    # Firefox, as the details frame a PDF: the NAS says who may frame it both ways, for old browsers too (api.py), and Firefox goes by the
    # newer one. It names no file
    r'\[JavaScript Warning: "Content-Security-Policy: Ignoring ‘x-frame-options’ because of ‘frame-ancestors’ directive\."\]',
]


class Tab:
    """A signed-in page, and what went wrong on it: every error and warning in the console, and every request that failed"""

    def __init__(self, page, base):
        self.page, self.base, self.wrong, self.answers, self.open, self.held = page, base, [], [], set(), []
        self.pdfs = set()
        page.on("console", self._told)
        page.on("pageerror", lambda e: self.wrong.append(f"error: {e}"))
        page.on("request", lambda r: self.open.add(r))
        page.on("requestfinished", lambda r: self.open.discard(r))
        page.on("requestfailed", self._failed)
        page.on("response", self._answered)

    def _no_picture(self, url):
        """A file that nothing can be drawn of, a song without a cover say: the page puts its icon there"""
        return url.startswith(self.base + "/api/thumb/")

    def _told(self, m):
        if m.text == "Service Worker registration blocked by Playwright":          # our own doing (workers="block")
            return
        if m.type == "warning" and any(re.fullmatch(x.format(base=re.escape(self.base)), m.text) for x in KNOWN_WARNINGS):
            return
        if m.type in ("error", "warning") and not ("404" in m.text and self._no_picture(m.location.get("url", ""))):
            self.wrong.append(f"console {m.type}: {m.text}")

    def _failed(self, r):
        self.open.discard(r)
        # a picture or a film that the page took away while it was still coming isn't a fault. Nor is a film's file that Firefox or
        # WebKit stop fetching by themselves once they have what they need (WebKit calls such a request "other", not "media")
        film = (r.resource_type in ("media", "other") and r.url.startswith(self.base + "/api/file/")
                and r.failure in ("NS_ERROR_PARSED_DATA_CACHED", "Load request cancelled"))
        # nor are the parts of Chrome's own PDF viewer, when a document is closed while that's still coming
        viewer = r.url.startswith("chrome-extension://")
        # Playwright's own Chromium and WebKit have nothing to show a PDF with: in the details' frame it turns into a download, and the
        # frame's request is called failed. Only for an address that did answer with a PDF
        unshown = r.resource_type == "document" and r.url in self.pdfs and r.failure in ("net::ERR_ABORTED", "Frame load interrupted")
        if not (film or viewer or unshown or r.resource_type in ("image", "media") and re.search(r"abort|cancel", r.failure or "", re.I)):
            self.wrong.append(f"failed: {r.method} {r.url.removeprefix(self.base)} {r.failure}")

    def _answered(self, r):
        self.answers.append(r)
        if r.url.startswith(self.base + "/api/file/") and r.headers.get("content-type", "").startswith("application/pdf"):
            self.pdfs.add(r.url)
        if r.status >= 400 and not (r.status == 404 and self._no_picture(r.url)):
            self.wrong.append(f"{r.status}: {r.request.method} {r.url.removeprefix(self.base)}")

    def start(self, route="home"):
        """Loads Nasby anew at this page"""
        self.page.goto(f"{self.base}/#/{route}")
        self.page.wait_for_function("() => window.Nasby && document.querySelector('#view > :not(.sqboot):not(.sqold)') && !document.querySelector('.sqpage')")
        self.quiet()

    def quiet(self, ms=250, limit=15000):
        """Waits until nothing has been asked of the NAS for a moment (but for what a test holds on to: hold)"""
        until, since = time.time() + limit / 1000, time.time()
        while time.time() - since < ms / 1000:
            self.page.wait_for_timeout(25)
            if asking := self.open - {r.request for r in self.held}:
                since = time.time()
            assert time.time() < until, f"still asking: {[r.url for r in asking]}"

    def go(self, route):
        """Goes to a page as a click on a link does, and waits for it. Fails when it doesn't draw, or says that it didn't open"""
        got = self.page.evaluate(OPEN, [f"#/{route}", 150, 20000])
        self.quiet()
        assert got["first"] is not None, f"#/{route} drew nothing"
        assert not got["failed"], f"#/{route}: {got['failed']}"
        return got

    def peek(self, route):
        """Goes to an address that needn't open: it may lead elsewhere, or say no"""
        self.page.evaluate("hash => { location.hash = hash; }", f"#/{route}")
        self.page.wait_for_timeout(100)
        self.quiet()

    @contextlib.contextmanager
    def hold(self, path):
        """Whatever asks the NAS for this path waits in self.held, until it's let go at the end"""
        self.page.route(self.base + path, self.held.append)
        yield self.held
        for r in self.held:
            r.continue_()
        self.page.unroute(self.base + path)
        self.held.clear()

    def at(self):
        """The page that's open, by its address"""
        return urlsplit(self.page.url).fragment.removeprefix("/")

    def routes(self):
        """Every page there is that this account may open (router.ts's own word for it), the add-ons' too"""
        return self.page.evaluate("names => [...names, ...Object.keys(window.Nasby.mods.addons.addonPages())].filter(r => r === 'me' || window.Nasby.mods.router.mayOpen(r))", ROUTES)


def _routes():
    """The names of the pages in router.ts"""
    with open(os.path.join(ROOT, "app", "web", "src", "router.ts"), encoding="utf-8") as f:
        table = re.search(r"const pages: Record<[^\n]*?= \{ \.\.\.addonPages\(\), (.*) \};", f.read())
    names = re.findall(r"(?:^|, )(\w+): (?=\w|\()", table[1])
    assert len(names) >= 35 and {"home", "trash", "videos", "setup"} <= set(names), names
    return names


ROUTES = _routes()


@pytest.fixture
def sign_in(nas, browser):
    """sign_in("editor") gives a Tab of that account, one of PEOPLE, on Home (or `at`), in a browser of its own. What goes wrong on it
    fails the test at the end, unless the test has looked at tab.wrong and emptied it."""
    made = []

    def sign(who, at="home", workers="block", **how):
        ctx = browser.new_context(**{"base_url": only_here(nas.base), "service_workers": workers, "viewport": {"width": 1440, "height": 900},
                                     "locale": "en-US", "timezone_id": "America/New_York", **how})
        name, _, value = nas.cookies[who].partition("=")
        ctx.add_cookies([{"name": name, "value": value, "url": nas.base}])
        tab = Tab(ctx.new_page(), nas.base)
        made.append((who, ctx, tab))
        ctx.route("https://tile.openstreetmap.org/**", lambda r: r.fulfill(content_type="image/png", body=TILE))       # the map's ground
        tab.start(at)
        return tab
    yield sign
    left = {who: tab.wrong for who, _, tab in made if tab.wrong}
    for _, ctx, _ in made:
        ctx.close()
    assert not left, f"{json.dumps(left, indent=1)}\nThe trial NAS's log ends with:\n{nas.said()[-1500:]}"
