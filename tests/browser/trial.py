"""app.js with one page drawn by a component of the tests' own (app/web/tools/trial.mjs), for parts that no page uses yet:

    tab = sign_in("owner", "browse/Documents", app=trial("browse", "TrialBrowse"))

Once the page itself has moved it's tried as it is: its trial, tests/fixtures/Trial*.svelte, goes."""
import functools
import os
import subprocess
import tempfile

from web_render import WEB, node

from .conftest import ROOT


@functools.cache
def trial(route, component):
    argv, env = node()
    with tempfile.TemporaryDirectory(prefix="nasby-trial-") as folder:
        out = os.path.join(folder, "app.js")
        r = subprocess.run([*argv, "--no-warnings", os.path.join(WEB, "tools", "trial.mjs"), route, os.path.join(ROOT, "tests", "fixtures", component + ".svelte"), out],
                           cwd=WEB, text=True, capture_output=True, timeout=120, env=env)
        assert r.returncode == 0, f"{component} wasn't built:\n{r.stderr}"
        with open(out, encoding="utf-8") as f:
            return f.read()
