"""Which folder the test server may wipe. By itself, so that it can be tried without starting anything:

    python ios/dev/work_folder.py
"""
import os
import re


def may_wipe(folder: str) -> bool:
    """Only one directly in /tmp that's called onenas-something, wherever a link or ".." in the path leads,
    and never one with a repository in it."""
    real = os.path.realpath(folder)
    parent, name = os.path.split(real)
    return bool(parent == os.path.realpath("/tmp") and re.fullmatch(r"onenas-[\w.-]+", name)
                and not os.path.lexists(os.path.join(real, ".git")))


if __name__ == "__main__":
    import tempfile
    for path in ("/tmp/onenas-ios", "/private/tmp/onenas-accounts", "/tmp/onenas-ios/"):
        assert may_wipe(path), path
    for path in ("", ".", "/", "/tmp", "/tmp/", "/tmp/onenas-", "/tmp/other", "/tmp/my-onenas-ios", "/tmp/onenas-ios/nas",
                 "/tmp/onenas-ios/../other", "/tmp/onenas-ios/../../home/kim", "/home/kim/onenas-ios", "/home/kim", "tmp/onenas-ios"):
        assert not may_wipe(path), path
    with tempfile.TemporaryDirectory(prefix="onenas-check-", dir="/tmp") as made:
        assert may_wipe(made)
        with tempfile.TemporaryDirectory() as elsewhere:
            link = made + "-link"
            os.symlink(elsewhere, link)
            try:
                assert not may_wipe(link), "a link out of /tmp"
            finally:
                os.unlink(link)
        os.mkdir(os.path.join(made, ".git"))
        assert not may_wipe(made), "a repository"
    print("ok")
