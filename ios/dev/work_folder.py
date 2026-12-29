"""Which folder the test server may wipe. By itself, so that it can be tried without starting anything:

    python ios/dev/work_folder.py
"""
import os
import re


def may_wipe(folder: str) -> bool:
    """Only one directly in /tmp that's called nasby-something, wherever a link or ".." in the path leads,
    and never one with a repository in it."""
    real = os.path.realpath(folder)
    parent, name = os.path.split(real)
    return bool(parent == os.path.realpath("/tmp") and re.fullmatch(r"nasby-[\w.-]+", name)
                and not os.path.lexists(os.path.join(real, ".git")))


if __name__ == "__main__":
    import tempfile
    for path in ("/tmp/nasby-ios", "/private/tmp/nasby-accounts", "/tmp/nasby-ios/"):
        assert may_wipe(path), path
    for path in ("", ".", "/", "/tmp", "/tmp/", "/tmp/nasby-", "/tmp/other", "/tmp/my-nasby-ios", "/tmp/nasby-ios/nas",
                 "/tmp/nasby-ios/../other", "/tmp/nasby-ios/../../home/kim", "/home/kim/nasby-ios", "/home/kim", "tmp/nasby-ios"):
        assert not may_wipe(path), path
    with tempfile.TemporaryDirectory(prefix="nasby-check-", dir="/tmp") as made:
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
