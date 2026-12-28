# The app is now called Nasby

Everything a person reads says Nasby. What an existing install depends on keeps its old `onenas` name, so it
updates in place with nothing lost and nobody signed out. This lists what was kept on purpose.

## Kept: changes when the repository is renamed

| What | Where | At the rename |
|---|---|---|
| Repository `willy9e/onenas` | `install.sh`, `onenas-install.yml`, `README.md`, `.env.example`, `app/onenas/config.py`, `docker-compose.yml`, `updater/updater.sh`, `scripts/` | Change the default. Installs that have `UPDATE_REPO` in `.env` or in the updater (`ALLOWED_REPO`) still name the old one: accept both for a few versions. GitHub redirects the old address |
| Installer file `onenas-install.yml`, its project `onenas-install` | README, people's Docker apps | Can get a new name; keep a file under the old one |
| The `onenas` folder in a fresh clone or download (`cd /opt/onenas`, `-willy9e/onenas` in archive names) | `install.sh`, README | Follows the repository name |

## Kept: stays, also after the repository is renamed

| Kind | Names | Why |
|---|---|---|
| Database | name and user `onenas` | The data is in it |
| Docker | project `onenas`, containers `onenas-*`, images built by CI, volumes, `ONENAS_FOLDER` | A new name would start an empty second install |
| Folders and files on the NAS | `APPDATA/onenas`, `.onenas-versions`, `.onenas-*` unfinished files, `state/onenas-settings.json`, `onenas.conf` for Ollama | State and history; scans leave them out by name |
| Backups | `onenas-<date>.dump`, `.settings.json`, the format `onenas-settings` and its `onenas` key, off-site folders `onenas` and `onenas-backups` | Old backups and settings files must restore |
| Environment variables | `ONENAS_*` | In people's `.env` files |
| Sign-in | cookie `onenas_session`, the salts `onenas-recovery:` and `onenas-reset:` | Nobody is signed out; recovery codes keep working |
| Browser storage | `onenas.*`, `onenas-shell-*`, `onenas-pages-v1`, `onenas-offline`, `onenas-signed-out` | Look, offline files and sign-out keep working |
| Apps and Home Assistant | headers `X-OneNAS-State`, `x-onenas-by-itself`; user agent `OneNAS-iOS/` (read beside `Nasby-iOS/`); keys such as `onenas_url`, `apps.hide_onenas`; `unique_id: onenas_*`; calendar ids `@onenas` | Phones and automations match on them |
| Code | the Python package `app/onenas`, its loggers, `window.OneNAS` for add-ons | The updater reads `app/onenas/__init__.py` to find a release, and going back a version needs it |
| Defaults that name a place | mail folder `OneNAS`, Tailscale machine `onenas` | Changing them would move mail, or change the address of an install that never set one |
| Password check | `onenas` stays refused, `nasby` is added | |
| Old records | `CHANGELOG.md` entries of released versions; tests' own names | History |
