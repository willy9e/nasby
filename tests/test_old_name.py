"""Nasby had another name until December 2026. Nothing says it any more, and it doesn't come back."""
import subprocess

from conftest import ROOT

OLD = "one" + "nas"            # in two pieces, or this file would be the one place


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()


def test_the_old_name_is_nowhere():
    slips = [line[:160] for line in _git("grep", "-inI", OLD)] + [n for n in _git("ls-files") if OLD in n.lower()]
    assert not slips, "the old name is back:\n" + "\n".join(slips)
    assert _git("grep", "-il", "nasby"), "git found nothing at all, so this looked at nothing"
