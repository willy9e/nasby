"""Settings → Updates → Rename Nasby's folder: what a second pair of eyes found in it (updater/rename.sh, install.sh). With the NAS, the
stand-in for Docker and the real Postgres of test_rename.py."""
import copy
import json
import os
import re
import shutil
import signal
import time

import pytest

import stand_in_docker
from conftest import ROOT
from test_nasby_install import code, old_install  # noqa: F401  (a fixture)
from test_nasby_install import nas as installer  # noqa: F401
from test_rename import ENV, MOVED, clusters, nas_of, real, tree, updater, when  # noqa: F401  (fixtures too)
from test_rename_page import renaming


# ---------------------------------------------------------------- what somebody set themselves
@real
def test_a_longer_path_with_the_old_one_in_it_isnt_the_old_folder(nas_of):  # noqa: F811
    """With APPDATA=/opt, backups in /mnt/usb/opt/onenas aren't in Nasby's folder. Changed along, Docker would have made an empty folder for
    them, and every backup there was would have been gone from Nasby's list."""
    line, theirs = "BACKUP_DIR=@IN@/onenas/backups", "BACKUP_DIR=@IN@/../usb@IN@/onenas/backups\nMIRROR=file://@IN@/onenas/x sftp://nas/mirror@IN@/onenas/x\nTWICE=@IN@//onenas:@IN@/onenas"
    nas = nas_of(env=ENV.replace(line, theirs))
    nas.go()
    nas.moved(env=MOVED.replace("BACKUP_DIR=@IN@/nasby/backups", theirs.replace("file://@IN@/onenas", "file://@IN@/nasby").replace("TWICE=@IN@//onenas:@IN@/onenas", "TWICE=@IN@//nasby:@IN@/nasby")))


@real
def test_a_disk_with_a_space_in_its_name_has_room_too(nas_of):  # noqa: F811
    """The backups are on another computer's share called "My Backups": df's columns are one further along then."""
    nas = nas_of()
    nas.change(lambda s: s["df"].update(backups="//nas/My Backups 9000000 1 8000000 1% /backups"))
    nas.go()
    nas.moved()


# ---------------------------------------------------------------- it ends
@real
@pytest.mark.parametrize("again", ["", "again"])
@pytest.mark.parametrize("link", ["", "/postgres"])
def test_a_folder_thats_a_link_is_said_to_be_one(nas_of, link, again):  # noqa: F811
    """Taken for a disk that isn't there yet it was waited for without end, and the updater did nothing else for as long."""
    nas = nas_of()
    os.rename(nas.old + link, nas.top + "/elsewhere")
    os.symlink(nas.top + ("/elsewhere" if not link else "/not in this container"), nas.old + link)
    try:
        for _ in range(3):
            if nas.there():
                nas.go(again=again)
        assert not nas.there(), nas.said
        got = nas.json("rename-status.json")
        assert got["state"] == "failed" and got["message"].endswith("Nothing was changed."), got
        assert again or "isn't a plain folder" in got["message"], got
        assert os.listdir(nas.into) == ["onenas"]
    finally:
        os.unlink(nas.old + link)
        os.rename(nas.top + "/elsewhere", nas.old + link)


@real
def test_going_back_needs_no_room_on_the_disk(nas_of, when):  # noqa: F811
    """What Docker says of everything that's running was written down first. On a full disk it couldn't be, and Nasby stayed away."""
    nas = nas_of()
    nas.go(kill=f"{when(nas, 'docker compose up nasby')}:after")
    os.mkdir(nas.into + "/.nasby-rename/running.json")
    nas.to_the_end()
    nas.back("The NAS was turned off")


@real
def test_an_app_that_ends_in_that_moment_isnt_on_the_database(nas_of):  # noqa: F811
    """Between Docker's list of what's running and the look at each of them, one was through and gone."""
    nas = nas_of()
    os.rename(nas.stand + "/bin/docker", nas.stand + "/bin/docker-itself")
    nas.tool("docker", f'"{nas.stand}/bin/docker-itself" "$@"; r=$?\n'
                       f'[ "$*" != "ps -q --no-trunc" ] || [ -e "{nas.stand}/once" ] || {{ : > "{nas.stand}/once"; echo {"d" * 64}; }}\nexit $r')
    nas.go()
    nas.moved()


@real
def test_cut_short_while_it_clears_up_on_a_full_disk(nas_of):  # noqa: F811
    """"end" couldn't be written any more, and of what it goes by a part was gone already. It began again without end then."""
    nas = nas_of()
    j = nas.into + "/.nasby-rename"
    os.rename(nas.stand + "/bin/rm", nas.stand + "/bin/rm-itself")
    nas.tool("rm", f'if [ ! -e "{nas.stand}/once" ] && grep -q done "{nas.new}/state/rename-status.json" 2>/dev/null; then case "$*" in\n'
                   f'  *.nasby-rename-try) chmod 400 "{j}/journal" ;;\n'
                   f'  "-rf {j}") : > "{nas.stand}/once"; /bin/rm -f "{j}/names"; kill -9 $PPID; exit 1 ;;\nesac; fi\nexec "{nas.stand}/bin/rm-itself" "$@"')
    assert nas.go() == -signal.SIGKILL and os.path.isdir(j)
    nas.to_the_end()
    nas.moved()


# ---------------------------------------------------------------- something else gets in between
@real
@pytest.mark.parametrize("files", [False, True])
def test_the_old_project_started_from_the_nas_own_app_meanwhile(nas_of, clusters, when, files):  # noqa: F811
    """Nasby is away, and somebody presses Start on it in the NAS's Docker app, which has kept the old project (and maybe writes its files anew).
    Docker makes the old folder for it, with a new and empty database in it. That one isn't Nasby's, though it's called the same."""
    nas = nas_of()
    db = copy.deepcopy(next(c for c in nas.state()["containers"] if c["Name"] == "/onenas-db-1"))
    nas.go(kill=f"{when(nas, 'docker compose up nasby')}:before")
    nas.power_cut()
    os.makedirs(nas.old + "/state")
    tree(clusters("onenas", "onenas", ("another",)), nas.old + "/postgres")
    if files:
        shutil.copy(ROOT + "/docker-compose.yml", nas.old)
    d = stand_in_docker.Docker(nas.stand)
    db.update(Id="a" * 64, State={"Running": False})
    d.s["containers"].append(db)
    d.start(db)
    d.save()
    d.lock.close()
    nas.to_the_end()
    aside = [f for f in os.listdir(nas.into) if f.startswith("onenas-")]
    assert len(aside) == 1 and os.path.exists(f"{nas.into}/{aside[0]}/postgres/PG_VERSION")
    shutil.rmtree(f"{nas.into}/{aside[0]}")
    nas.back("The NAS was turned off")


@real
@pytest.mark.parametrize("way", ["there", "back"])
def test_a_folder_made_in_the_very_moment_of_the_move(nas_of, way):  # noqa: F811
    """mv puts Nasby's folder into it then."""
    nas = nas_of()
    at = nas.new if way == "there" else nas.old
    if way == "back":
        nas.fails({"match": "nasby: up", "times": 1})
    os.rename(nas.stand + "/bin/mv", nas.stand + "/bin/mv-itself")
    nas.tool("mv", f'[ "$2" != "{at}" ] || [ -e "{nas.stand}/once" ] || {{ : > "{nas.stand}/once"; /bin/mkdir "{at}"; }}\nexec "{nas.stand}/bin/mv-itself" "$@"')
    nas.go()
    assert os.path.exists(nas.stand + "/once") and not nas.there()
    if way == "there":
        os.rmdir(nas.new)                      # somebody's, so it's left there
    nas.back()


# ---------------------------------------------------------------- the power goes: what wasn't on the disk yet is gone
@real
def test_whats_said_and_the_new_settings_are_on_the_disk_before_its_gone_by(nas_of):  # noqa: F811
    nas = nas_of()
    nas.go()
    nas.moved()
    steps = nas.steps()
    synced = lambda what, until: any(re.search(r"^\d+ sync .*" + re.escape(what), s) for s in steps[:until])
    ends = max(i for i, s in enumerate(steps) if s.endswith("sync |.nasby-rename|journal |.nasby-rename"))
    said = max(i for i, s in enumerate(steps) if " mv " in s and "rename-status.json" in s)
    assert steps[said - 1].endswith("|state|rename-status.json.tmp") and " sync " in steps[said - 1], "what it says, before it takes the old one's place"
    assert any(s.endswith(" sync |nasby|state") for s in steps[said:ends]), "how it ended, before the journal says that it did"
    for f in (".env", "drives.compose.yml", "addons.compose.yml"):
        into = [i for i, s in enumerate(steps) if " mv " in s and ".nasby-new-" + f in s]
        assert not into or synced(".nasby-new-" + f, into[0]), f


@real
def test_how_it_ended_isnt_lost_with_the_power(nas_of):  # noqa: F811
    """"Nothing was changed", it said then, when all of it had been."""
    first = nas_of()
    first.go()
    n = max(i for i, s in enumerate(first.steps(), 1) if s.endswith("sync |.nasby-rename|journal |.nasby-rename"))
    nas = nas_of()
    running = nas.read("state/rename-status.json")
    assert nas.go(kill=f"{n}:after") == -signal.SIGKILL
    if not any("sync" in s and "rename-status.json" in s for s in nas.steps()):
        nas.write("state/rename-status.json", running)
    nas.power_cut()
    nas.to_the_end()
    if nas.json("rename-status.json")["state"] == "running":            # then the updater has another one look (hold)
        nas.press()
        nas.go(again="again")
    nas.moved()


@real
def test_what_was_asked_for_is_on_the_disk_before_its_container_is_there(updater):  # noqa: F811
    """Docker writes its container down for good at once. Without this file next to it, that one would wait for the disk without end."""
    nas = updater
    os.rename(nas.stand + "/bin/docker", nas.stand + "/bin/docker-itself")
    nas.tool("docker", f'[ "$1" != run ] || ls "{nas.stand}/steps" > "{nas.stand}/by-then"\nexec "{nas.stand}/bin/docker-itself" "$@"')
    nas.write("state/rename-request", str(int(time.time())))
    nas.updater()
    assert nas.mover()
    with open(nas.stand + "/by-then") as f:
        assert re.search(r" sync .*\|state\|rename-status\.json", f.read())


# ---------------------------------------------------------------- the database
@real
@pytest.mark.parametrize("fail", [(), ({"match": "nasby-web-1 answers"},)])
def test_the_user_that_was_made_for_it_doesnt_stay(nas_of, fail):  # noqa: F811
    """It may do anything in the database. When it couldn't be removed at once, nobody tried again."""
    nas = nas_of()
    nas.fails({"match": "^psql DROP ROLE", "times": 1}, *fail)
    nas.go()
    (nas.back if fail else nas.moved)()


# ---------------------------------------------------------------- install.sh
def test_install_sh_repairs_nasby_when_nothing_was_begun(installer):  # noqa: F811
    """It had only been asked for, and both the updater and the container that does it are gone: nobody else would go on with it."""
    d = old_install(installer.app, "onenas")
    renaming(installer, "2026-12-29T00:00:00Z asked\n")
    (installer.stub / "docker").write_text((installer.stub / "docker").read_text().replace('case "$*" in', 'case "$*" in\n  "start "*) exit 1 ;;', 1))
    rc, out = installer()
    assert rc == 0 and f"Existing install found at {d}" in out, out


def test_install_sh_doesnt_promise_what_nobody_does(installer):  # noqa: F811
    old_install(installer.app, "nasby")
    renaming(installer, "2026-12-29T00:00:00Z stop\n", "@\nonenas\nnasby\nx\nx\nx\nx\nx\n")
    (installer.stub / "docker").write_text((installer.stub / "docker").read_text().replace('case "$*" in', 'case "$*" in\n  "start "*|"image inspect "*) exit 1 ;;', 1))
    rc, out = installer()
    assert rc and "in a few minutes" not in out and "can't go on" in out, out
