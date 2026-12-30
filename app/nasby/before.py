"""The names from before Nasby was called Nasby (OneNAS, up to 0.39.0).

An install keeps what it made under them: files, backups, sign-ins, settings. This is the one place in the server
that knows them, so that they're found, and can all go together once no such install is left."""
import hashlib
import json
import logging
import os
import re
from typing import Any

log = logging.getLogger("nasby.before")

# --- Nasby's own containers ------------------------------------------------------------------------------------------
PROJECT = "onenas"           # the Docker project, and so the images it builds, of an install from before 0.40.0

# --- files on the NAS -------------------------------------------------------------------------------------------------

# What Nasby writes under a hidden name, today's prefix first. Both are left out of scans, lists, copies and archives.
HIDDEN = (".nasby-", ".onenas-")
# A backup's database (backup/backup.sh): its .env and settings lie beside it under the same name
BACKUP = re.compile(r"^(?:nasby|onenas)-(?P<when>\d{4}-\d{2}-\d{2}_\d{4})\.dump$")
VERSIONS, OLD_VERSIONS = ".nasby-versions", ".onenas-versions"      # the folder of kept versions of documents (versions.py)
# Said where somebody looks for a backup to hand over, after its name of today
OLD_BACKUP_SAID = "onenas-….dump from before 0.40.0"

_said: set[str] = set()          # the folders about which it has been said that they couldn't be renamed


def backup_order(name: str) -> tuple[str, bool]:
    """What backups are sorted by, to have the newest last: the date in the name, and never the name itself, by which
    every old one would come after every new one. Two of the same minute: the new name's was made later."""
    m = BACKUP.match(name)
    return (m["when"] if m else "", name.startswith("nasby-"))


def rename_versions(root: str) -> bool:
    """The folder of kept versions gets its new name. True when it did just now.

    Only when the old one is there (with the drive away it isn't, and nothing is made), and never onto something that
    has the new name. Where it can't, the old one stays in use (versions.py) and it's tried again, said once. The web
    pages and a second process may both be at it: who comes second finds nothing to do."""
    old, new = os.path.join(root, OLD_VERSIONS), os.path.join(root, VERSIONS)
    if not os.path.lexists(old):
        return False
    why = f"there's a {VERSIONS} beside it. Copies in either one are still found"
    if not os.path.lexists(new):
        try:
            os.rename(old, new)
            return True
        except FileNotFoundError:
            return False
        except OSError as e:
            why = f"{e.strerror or e}. It goes on being used"
    if root not in _said:
        _said.add(root)
        log.warning("didn't rename %s to %s: %s", old, VERSIONS, why)
    return False


# --- sign-in, settings and older apps ---------------------------------------------------------------------------------
COOKIE = "onenas_session"
USER_AGENT = "OneNAS-iOS"
APP_WITH_NEW_NAMES = (0, 3, 0)              # the first iPhone app that knows the new cookie, headers, setting and file
BY_ITSELF = "x-onenas-by-itself"
STATE_HEADER = "X-OneNAS-State"
PASSWORD_WORD = "onenas"                    # as easy to guess as it was (auth.check_strength)
APP_FOLDER = "onenas"                       # inside APPDATA, when .env names none
SETTINGS = {"nasby_url": "onenas_url"}      # the new name: the old one
OPTIONS = {"apps.hide_nasby": "apps.hide_onenas"}
SETTINGS_FORMAT = "onenas-settings"
SETTINGS_SNAPSHOT = "onenas-settings.json"
SETTINGS_VERSION_KEY = "onenas"             # which version made a settings file
BROWSER = "onenas."                         # what a browser's own keys started with
MAIL_FOLDER, OFFSITE_FOLDER, SFTP_FOLDER, TAILSCALE_NAME = "OneNAS", "onenas", "onenas-backups", "onenas"


def env_name(name: str) -> str:
    """What NASBY_X was called in .env."""
    return "ONENAS_" + name.removeprefix("NASBY_")


def renamed(values: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """What was sent or written under old names, under the new ones. Where both are there the new one counts."""
    out = dict(values)
    for new, old in names.items():
        if old in out:
            value = out.pop(old)
            out.setdefault(new, value)
    return out


def also_old(values: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """For an older app, which knows them by their old names only: those are there too."""
    return {**values, **{old: values[new] for new, old in names.items() if new in values}}


def settings_sent(body: dict[str, Any], old_app: bool) -> dict[str, Any]:
    """What's sent to be saved as settings. A web page that was opened before the update is told no old name any more: its field for the
    address is empty then, and Save would clear the address with it. An older app has the value, and may clear it."""
    if not old_app:
        body = {k: v for k, v in body.items() if not (k in SETTINGS.values() and v in ("", None))}
    return renamed(body, SETTINGS)


def recovery_hash(code: str) -> str:
    return hashlib.sha256(f"onenas-recovery:{code}".encode()).hexdigest()


def reset_hash(salt: str, code: str) -> str:
    return hashlib.sha256(f"onenas-reset:{salt}:{code}".encode()).hexdigest()


def browser_keys(browser: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in browser.items() if not k.startswith(BROWSER)}
    for k, v in browser.items():
        if k.startswith(BROWSER):
            out.setdefault("nasby." + k.removeprefix(BROWSER), v)
    return out


def settings_file(f: dict[str, Any]) -> dict[str, Any]:
    """A settings file with its names as they are now. It keeps its format: the passwords in it are sealed with that."""
    out = dict(f)
    if f.get("format") == SETTINGS_FORMAT and SETTINGS_VERSION_KEY in out:
        out["nasby"] = out.pop(SETTINGS_VERSION_KEY)
    if isinstance(out.get("settings"), dict):
        out["settings"] = renamed(out["settings"], SETTINGS)
    if isinstance(out.get("browser"), dict):
        out["browser"] = browser_keys(out["browser"])
    return out


def old_file(out: dict[str, Any]) -> dict[str, Any]:
    """A settings file for an older app, which keeps only one it knows. Where such a file names no folder for mail or off-site copies, the
    old default is meant (old_file_places): so today's is written into it."""
    from . import config
    out = {(SETTINGS_VERSION_KEY if k == "nasby" else k): v for k, v in out.items()}
    out["format"] = SETTINGS_FORMAT
    said = out["settings"] = {SETTINGS.get(k, k): v for k, v in out["settings"].items()}
    if said.get("mail_host") and not str(said.get("mail_move_to") or "").strip():
        said["mail_move_to"] = config.MAIL_MOVE_TO
    if said.get("offsite_kind") in ("s3", "sftp"):
        said["offsite_path"] = config.OFFSITE_PATH or ("nasby-backups" if said["offsite_kind"] == "sftp" else "")
    return out


def old_file_places(conn: Any, settings: dict[str, Any]) -> dict[str, Any]:
    """A file from before that sets up mail or off-site copies and names no folder for them: they're where the old name put them.
    A folder that was chosen on this NAS stays."""
    from . import config
    here = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    both, out = {**here, **settings}, dict(settings)
    if settings.get("mail_host") and settings.get("mail_user") and not str(both.get("mail_move_to") or "").strip() and not config.env("MAIL_MOVE_TO"):
        out["mail_move_to"] = MAIL_FOLDER
    if settings.get("offsite_kind") in ("s3", "sftp"):
        if "offsite_path" not in both and not config.env("OFFSITE_PATH"):
            out["offsite_path"] = OFFSITE_FOLDER
        elif settings["offsite_kind"] == "sftp" and both.get("offsite_path") == "":
            out["offsite_path"] = SFTP_FOLDER
    return out


def rename_in_database(conn: Any) -> None:
    """The setting's row and the option in what every account chose or had fixed, at each start (db.init). This version writes neither old
    name, so one that's there was written by an older version: also after going back to it. The newer of the two rows counts. The old one
    stays while an update may still go back: that version would have no address for its links and alerts."""
    from . import updates
    with conn.transaction():
        for new, old in SETTINGS.items():
            if conn.execute("SELECT 1 FROM settings WHERE key = %s", (old,)).fetchone() is None:
                continue
            conn.execute("INSERT INTO settings (key, value, updated_at) SELECT %s, value, updated_at FROM settings WHERE key = %s "
                         "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at "
                         "WHERE EXCLUDED.updated_at >= settings.updated_at", (new, old))
            if not updates.running():
                conn.execute("DELETE FROM settings WHERE key = %s", (old,))
                log.info("the setting %s is called %s now", old, new)
        for new, old in OPTIONS.items():
            conn.execute("UPDATE ui_prefs SET prefs = (prefs - %s::text) || jsonb_build_object(%s::text, prefs -> %s::text) WHERE prefs ? %s",
                         (old, new, old, old))


def keep_names(conn: Any) -> None:
    """Once: an install that already uses mail, off-site copies or Tailscale and never chose a name has the one it's been using written down
    as its choice, before the new default counts. Without it, copies wouldn't be found there, mail would go to another folder and the NAS
    would get another address (and passkeys made for the old one wouldn't work). When this fails, db.init fails, and it's tried again."""
    from . import db
    if db.get_state(conn, "kept_names"):
        return
    with conn.transaction():
        rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
        if rows.get("password_hash"):          # a new install has none yet at its first start
            _keep_mail(conn, rows)
            _keep_offsite(conn, rows)
            _keep_tailscale(conn)
        db.set_state(conn, "kept_names", "1")


def _value(rows: dict[str, Any], key: str) -> Any:
    """What a setting is on this install: from the table, else from .env or the usual."""
    from . import config
    attr, conv, _ = config.SETTINGS[key]
    if key in rows:
        try:
            return conv(rows[key])
        except (TypeError, ValueError):
            pass
    return config._START[attr]


def _keep_mail(conn: Any, rows: dict[str, Any]) -> None:
    from . import config, setup
    if not all(_value(rows, k) for k in ("mail_host", "mail_user", "mail_password")):
        return
    if str(rows.get("mail_move_to") or "").strip() or "mail_move_to" not in rows and config.env("MAIL_MOVE_TO"):
        return
    setup._save(conn, "mail_move_to", MAIL_FOLDER)


def _keep_offsite(conn: Any, rows: dict[str, Any]) -> None:
    from . import config, db, setup
    kind = _value(rows, "offsite_kind")
    needs = {"s3": ("offsite_bucket", "offsite_key_id", "offsite_secret"), "sftp": ("offsite_host", "offsite_user", "offsite_secret")}
    set_up = kind in needs and len(_value(rows, "offsite_passphrase") or "") >= 10 and all(_value(rows, k) for k in needs[kind])
    if not (set_up or db.get_state(conn, "offsite_last")):            # or something was sent there once
        return
    if "offsite_path" in rows:
        if kind == "sftp" and not _value(rows, "offsite_path"):        # an emptied field meant this folder. In a bucket it means its top
            setup._save(conn, "offsite_path", SFTP_FOLDER)
    elif not config.env("OFFSITE_PATH"):
        setup._save(conn, "offsite_path", OFFSITE_FOLDER)


def _keep_tailscale(conn: Any) -> None:
    """The Remote access add-on's own record (addons/remote), which is there whether or not the add-on is loaded yet."""
    from . import db
    try:
        remote = json.loads(db.get_state(conn, "remote") or "{}")
        way = remote["on"]["tailscale"]
    except (ValueError, KeyError, TypeError):
        return
    if isinstance(way, dict) and not way.get("name"):
        way["name"] = TAILSCALE_NAME
        db.set_state(conn, "remote", json.dumps(remote))
