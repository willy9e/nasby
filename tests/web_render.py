"""Draws a Svelte component to HTML from made-up data, for the tests that used to look for text in a page's source:

    html = render("app/web/src/pages/Trash.svelte", {"params": {}, "rest": "", "data": {"items": []}})
    assert 'data-act="trEmpty"' not in html

It runs app/web/tools/render.mjs in Node, about 0.2 seconds a time. There's no screen: what a click, a timer or an $effect does, where
the focus is and how it looks is for tests/browser/. A component gets its data as props and asks the NAS for nothing.
"""
import functools
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "app", "web")
VSCODE = "/Applications/Visual Studio Code.app/Contents/MacOS/Code"      # a Mac without Node has one in there
OLDEST = 22                                                             # as in app/Dockerfile and ci.yml


def _cannot(why: str):
    """Where the tests count (CI, and the queue on a Mac), not being able to look is a failure: skipped, all of these would pass for ever."""
    if os.environ.get("CI") or os.environ.get("NASBY_TESTS"):
        pytest.fail(why, pytrace=False)
    pytest.skip(why)


@functools.cache
def _found() -> tuple[list[str], dict[str, str], str]:
    """(how to start Node, what it needs in its environment, why it won't do)"""
    node = shutil.which("node")
    argv, env = ([node], {}) if node else ([VSCODE], {"ELECTRON_RUN_AS_NODE": "1"})
    if not node and not os.path.exists(VSCODE):
        return argv, env, "There's no Node here to draw a component with"
    said = subprocess.run([*argv, "--version"], capture_output=True, text=True, timeout=60, env={**os.environ, **env}).stdout.strip()
    has = re.match(r"v(\d+)\.", said)
    if not has or int(has[1]) < OLDEST:
        return argv, env, f"Node {OLDEST} or newer is needed to draw a component, and this one says {said or 'nothing'}"
    return argv, env, ""


def node() -> tuple[list[str], dict[str, str]]:
    """How to start Node, and the environment it needs. Without one that will do, the test fails or is skipped (_cannot)."""
    argv, env, why = _found()
    if why:
        _cannot(why)
    return argv, {**os.environ, **env}


def render(component: str, props: dict | None = None, me: dict | None = None) -> str:
    """The HTML that a component draws. `component`: its path, from the top of the repository. `me`: who is signed in,
    as /api/config says it. Without the comments that Svelte leaves between its parts."""
    argv, env = node()
    r = subprocess.run([*argv, "--no-warnings", os.path.join(WEB, "tools", "render.mjs"), os.path.join(ROOT, component), *([json.dumps(me)] if me else [])], cwd=WEB, text=True, encoding="utf-8",
                       input=json.dumps(props or {}), capture_output=True, timeout=60, env={**env, "TZ": "UTC"})
    if "ERR_MODULE_NOT_FOUND" in r.stderr and re.search(r"Cannot find package '(svelte|esbuild)'", r.stderr):
        _cannot("Svelte and esbuild aren't installed: run npm ci in app/web")
    assert r.returncode == 0, f"{component} wasn't drawn:\n{r.stderr}"
    return re.sub(r"<!--.*?-->", "", r.stdout, flags=re.S)
