"""The old name, OneNAS: what has to stay of it, and why."""
import os, re, subprocess

from conftest import ROOT


def test_older_installs_still_find_the_version():
    """Installs up to 0.39.0 learn of a new version by reading app/onenas/__init__.py from GitHub. Nothing else
    is left of that folder, and it says the same version as the code itself."""
    import nasby

    kept = subprocess.run(["git", "ls-files", "app/onenas"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    assert kept == ["app/onenas/__init__.py"]
    with open(os.path.join(ROOT, kept[0]), encoding="utf-8") as f:
        assert re.search(r'__version__ = "([^"]+)"', f.read()).group(1) == nasby.__version__       # read as 0.39.0 reads it

# Where the old name has to stay, and why. Everywhere else it's a slip: write Nasby, or put it into one of the three "before" files.
ALLOWED = {
    "app/onenas/__init__.py": "installs up to 0.39.0 read the version there",
    "app/nasby/before.py": "what the server knows of the old name",
    "app/web/src/before.ts": "what the page knows of it",
    "ios/Shared/Before.swift": "what the iPhone app knows of it",
    "app/web/src/movein.ts": "tells what a backup from before is called",
    "docker-compose.yml": "an install from before keeps its .env, folder, project and database",
    "addons/ai/compose.local.json": "the same",
    "addons/remote/compose.cloudflare.json": "the same",
    "addons/remote/compose.pangolin.json": "the same",
    "addons/remote/compose.tailscale.json": "the same",
    "install.sh": "the same",
    "updater/updater.sh": "the same",
    "updater/rename.sh": "gives such an install the new name",
    "scripts/upgrade-env.sh": "the same",
    "backup/backup.sh": "backups from before are cleaned up and restored too",
    "scripts/setup-ollama.sh": "takes away the file it made under the old name",
    "scripts/release.sh": "writes the version into app/onenas too",
    "README.md": "tells people with an install from before what theirs is called",
    "CHANGELOG.md": "the same",
    "docs/superpowers/plans/2026-12-29-nasby-everywhere.md": "the plan of this very change",
}
REPOSITORY = "willy9e/onenas"                # its address, which hasn't changed


def test_the_old_name_is_only_where_it_must_be():
    out = subprocess.run(["git", "grep", "-inI", "onenas"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    slips, found = [], set()
    for line in out.splitlines():
        path, _, text = line.split(":", 2)
        if "onenas" not in text.lower().replace(REPOSITORY, ""):
            continue
        found.add(path)
        ours = path.startswith(("tests/", "ios/NasbyTests/"))                # they try what came from before, so they may say it
        if path not in ALLOWED and not ours or ours and re.search(r"def test_\w*onenas", text):
            slips.append(line[:160])
    assert not slips, "the old name is back:\n" + "\n".join(slips)
    assert not set(ALLOWED) - found - {"app/onenas/__init__.py"}, f"no longer needed on the list: {set(ALLOWED) - found}"
    names = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    assert [n for n in names if "onenas" in n.lower()] == ["app/onenas/__init__.py"]
