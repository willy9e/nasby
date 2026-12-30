# Nasby Everywhere Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Do only the task you were given.

**Goal:** The name OneNAS is gone from everything but the repository's own name: code, folders, containers, database, backups, settings, the iPhone app and the computer it's developed on.

**Architecture:** 0.35.0 renamed what people read. This does the rest, in three parts that each work by themselves. Part 1 (0.40.0) renames the code and everything Nasby makes from now on, and still finds what was made under the old name. Part 2 (0.41.0) moves an install that's already there: its folder, containers and database. Part 3 is the computer it's developed on.

**Tech stack:** Python 3.12, TypeScript with esbuild, Swift 6, POSIX sh, Docker Compose, Postgres 16.

**Spec:** the owner, 29 December 2026: "scrub the OneNAS name from everywhere but the repo". It replaces `2026-12-28-rename-nasby.md`, whose list of names "kept on purpose" no longer holds.

## Global constraints

- `willy9e/onenas` stays wherever it's the repository's address. It's the only place where the name stays for good.
- An install updates in place: nothing is lost, nobody is signed out, no backup becomes unreadable.
- An update that fails goes back to 0.39.0, which must still run. So nothing on the NAS is renamed while an update is being built: only by a version that's already running. `.env` keeps its `ONENAS_*` lines beside the new ones until Part 2 is through.
- Old names that must still be understood stand in one file per language and nowhere else: `app/nasby/before.py`, `app/web/src/before.ts`, `ios/Shared/Before.swift`.
- Never overwrite: if both the old and the new name exist, leave both, say so in the log, and go on.
- A drive that's away isn't renamed and isn't forgotten. It's done when it's back.
- The repository is public: no names, addresses, server details or real files.
- Commits say what changed for the person using it.

## The names

| Now | Becomes | The old one is still |
|---|---|---|
| `app/onenas/`, `python -m onenas.x`, loggers `onenas.x` | `app/nasby/`, `python -m nasby.x`, `nasby.x` | `app/onenas/__init__.py` stays with only `__version__`: installs up to 0.39.0 look there for a new version |
| `window.OneNAS` | `window.Nasby` | not needed: add-ons always have Nasby's own version |
| `onenas-<date>.dump`, `.env`, `.settings.json` | `nasby-<date>…` | listed, restored, checked, kept off-site and cleared out by date |
| `.onenas-versions` | `.nasby-versions` | renamed when Nasby runs and the drive is there |
| `.onenas-*` unfinished files | `.nasby-*` | left out of scans and cleaned up |
| `state/onenas-settings.json`, format `onenas-settings`, its key `onenas` | `nasby-…`, `nasby` | read |
| cookie `onenas_session` | `nasby_session` | accepted; sent to iPhone apps before 0.3.0 |
| headers `X-OneNAS-State`, `X-OneNAS-By-Itself` | `X-Nasby-State`, `X-Nasby-By-Itself` | sent to and read from iPhone apps before 0.3.0 |
| browser storage `onenas.*`, `onenas-*` | `nasby.*`, `nasby-*` | carried over once, then removed |
| setting `onenas_url`, option `apps.hide_onenas` | `nasby_url`, `apps.hide_nasby` | renamed in the database once; accepted from older apps and settings files |
| salts `onenas-recovery:`, `onenas-reset:` | `nasby-…` | recovery codes already handed out keep working |
| `ONENAS_*` in `.env` | `NASBY_*` | read when the new one isn't there |
| mail folder `OneNAS`, off-site folder `onenas`, Tailscale machine `onenas` as defaults | `Nasby`, `nasby`, `nasby` | an install that uses one gets it written down as its choice first, so mail, off-site copies and its address stay where they are |
| Home Assistant `onenas_*`, calendar `@onenas` | `nasby_*`, `@nasby` | what people pasted before keeps working |
| `APPDATA/onenas`, project and containers `onenas`, database and user `onenas` | `nasby` | new installs: Part 1. Existing ones: Part 2 |
| `onenas-install.yml` | `nasby-install.yml` | not needed: people paste its text |

## Review focus

1. **Backups are cleared out in name order.** `sort -r` puts every `onenas-…` before every `nasby-…`, so the newest backups would go first. The same in `offsite.prune()`. (Task 4)
2. **An iPhone with the old app** signs in, stays signed in, and saves an edited file on the new server. (Task 5)
3. **The new app with a server from before 0.40.0** does the same. (Task 2)
4. **`.onenas-versions` on a drive that's unplugged during the update:** the versions are still listed, and there again when the drive is. (Task 4)
5. **The power goes out in the middle of moving an install.** It carries on by itself or goes back, and is never left without a page. (Task 7)

## Who does what

| # | Task | Agent | Why this one | After |
|---|---|---|---|---|
| 1 | The code's own name | Sonnet | Mechanical, but 380 files and generated ones among them | – |
| 2 | iPhone app | Sonnet | Clear list, needs simulator tests | – |
| 3 | Words: readme, changelog, plans | Haiku | Only wording, by the table | – |
| 4 | Files Nasby writes | Sonnet | Cause and place are written down | 1 |
| 5 | Sign-in, browser, settings | Sonnet | Cause and place are written down | 1 |
| 6 | New installs | Sonnet | Shell and Compose, checked by CI's real Docker | 1 |
| 7 | Moving an install that's there | Opus | The only hard one: the data itself, and power cuts | Part 1 is out |
| 8 | Second look at 4, 5 and 7 | Opus | Files and sign-in are at stake | 4, 5; then 7 |
| 9 | Putting it together, releasing, that computer | main session | Few commands, needs the whole picture | all |

Never more than three at once. Server tests go through the queue.

---

## Part 1: 0.40.0

### Task 1: The code's own name (Sonnet)

**Files:** `git mv app/onenas app/nasby`; create `app/onenas/__init__.py`; every Python import in `app/`, `addons/*/addon_*`, `tests/`, `ios/dev/`; `app/Dockerfile`, `app/web/build.mjs`, `app/web/package*.json`, `app/web/tools/*`, `app/web/src/{main,addons}.ts`, `scripts/{build_addons.py,release.sh}`, `.github/workflows/ci.yml`, `.gitignore`; comments that name `app/onenas/…`, also in `ios/` and `addons/`. Generated: `api-types.ts`, `prefs-types.ts`, `settings-types.ts`, `addons/*/web.js`, `addons/*/addon.json`, `addons/index.json`.

**Leave alone:** strings that are stored, sent or written to disk (Tasks 4 and 5), Compose and shell files other than those above (Task 6), `README.md`, `CHANGELOG.md`, `docs/` (Task 3), Swift code other than comments (Task 2).

**Produces:** package `nasby`; `window.Nasby.mods` and `window.Nasby.register`; `app/nasby/__init__.py` and `app/onenas/__init__.py` with the same `__version__`, both set by `scripts/release.sh`; `updates.check` reads `app/nasby/__init__.py`.

- [ ] Test first, `tests/test_old_name.py::test_older_installs_still_find_the_version`: `app/onenas/` holds only `__init__.py`, and its `__version__` equals `nasby.__version__`.
- [ ] Move and rename. CI's image names become `nasby:ci`, `nasby-updater:ci`, `nasby-health:ci`; its test database, user and password `nasby`.
- [ ] Run the three generators, `node build.mjs`, `scripts/build_addons.py`. A second run changes nothing.
- [ ] `mypy`, the type check compared with `main`, and `tests/test_{addons,updates,accounts,organize}*.py` pass.
- [ ] `git grep -nE '(from|import) onenas|app/onenas|OneNAS\.(mods|register)|"onenas\.' -- app addons tests ios scripts .github` shows only the stub, `release.sh` and tests about the stub.
- [ ] Commit.

### Task 2: iPhone app (Sonnet)

**Files:** `ios/` only. Create `ios/Shared/Before.swift`; modify `Shared/API/NasbyClient*.swift`, `Shared/FilesSaving.swift`, `FilesExtension/FileProviderExtension.swift`, `Nasby/Parts/{Options,OptionsList,Pieces+Insight,WebPage}.swift`, `Nasby/Screens/{NASSettingsView,NasAppsView,SecurityViews,SettingsFileView,SignInPasswordViews}.swift`, `ios/PLAN.md`, `ios/dev/{test_server,work_folder}.py`, tests; `ios/Config/Base.xcconfig` to 0.3.0.

**Produces:** `enum Before` with the old cookie, headers, storage prefix, setting, option and file format, each used only to talk to a server from before 0.40.0 or to read an old file.

- [ ] Tests first, `NasbyTests/BeforeTests.swift`: signing in takes the token from `nasby_session` and from `onenas_session`; a request carries the token under both names; the state is read from `X-Nasby-State`, else `X-OneNAS-State`; `nasby_url` and `apps.hide_nasby` are shown and saved under the name the server itself sent; settings files of both formats open; the reset command shown fits the server's version.
- [ ] Implement. What's kept on the phone (Keychain, saved options, files) must be there after the update.
- [ ] `-only-testing:NasbyTests` passes on an iPhone 18 Pro Max simulator of its own.
- [ ] `git grep -il onenas -- ios` shows only `Before.swift`, its tests and comments with `app/onenas/` (Task 1 has those).
- [ ] Commit.

### Task 3: Words (Haiku)

**Files:** `README.md`, `CHANGELOG.md`, `docs/`.

- [ ] README: every name by the table, new installs being called `nasby`. `willy9e/onenas` stays, with `git clone … /opt/nasby && cd /opt/nasby`. The clean-up, backup and restore passages say once that backups from before 0.40.0 are called `onenas-…` and restore just the same.
- [ ] CHANGELOG, released versions: the product is called Nasby. Commands, file names and addresses in them stay as they were then, or somebody on that version is told something wrong.
- [ ] `docs/`: the product is called Nasby. Delete the plan of 28 December.
- [ ] Commit.

### Task 4: Files Nasby writes (Sonnet)

**Files:** create `app/nasby/before.py`; modify `backup/backup.sh`, `app/nasby/{backups,offsite,offsite_files,movein,versions,scanner,archives,capture,files,intake,mail,importer,organize,pdf_tools,phone,uploads,selfcheck,extract,alive}.py`, `routes/duplicates.py`, `addons/{binder,docedit,rentals}/addon_*`; test `tests/test_before_files.py`.

**Produces:** `before.HIDDEN = (".nasby-", ".onenas-")`; `before.BACKUP: re.Pattern` matching both names with the date as group `when`; `before.rename_versions(root: str) -> bool`.

- [ ] Tests first:
  - with 3 `onenas-` and 3 `nasby-` backups and `KEEP=3`, the three newest **by date** stay, on the NAS (`backup.sh`) and off-site (`offsite.prune`);
  - both kinds are listed, checked, restored and downloaded; the settings beside a backup are `state/nasby-settings.json`, or the old file if that's all there is;
  - `rename_versions` moves the folder and its copies open; with both folders there, nothing is overwritten and copies from both open; with the drive away, nothing is made or forgotten;
  - a scan leaves out `.onenas-*` and `.nasby-*`, and cleans up unfinished ones of both.
- [ ] Implement. Backups that exist keep their names.
- [ ] The tests pass, and so do the existing ones for backups, off-site, versions, scanning and moving in.
- [ ] Commit.

### Task 5: Sign-in, browser and settings (Sonnet)

**Files:** `app/nasby/{auth,setup,accounts,locked,reset,twofa,clients,config,configbackup,db,prefs,connections,api,files,mailer,own}.py`, `routes/items.py`; create `app/web/src/before.ts`, modify `app/web/src/{dom,theme-early,ask,offline,signed-out,security,profile,settings,connections,apps,prefs}.ts` and the service worker; `addons/remote/`; test `tests/test_before_names.py`.

**Consumes:** Task 4's `before.py` is written at the same time: put these names in their own block at its end.

**Produces:** `clients.old_app(request) -> bool` (user agent `OneNAS-iOS/…`, or `Nasby-iOS/` below 0.3.0); `auth.token(request) -> str`, used instead of every `request.cookies.get(COOKIE)`; `config.env(name)` falls back from `NASBY_X` to `ONENAS_X`.

- [ ] Tests first:
  - a browser signed in under the old cookie stays signed in and gets the new one; signing out removes both and ends the session;
  - an iPhone app 0.2.0 signs in, renews, and saves an edited file; a 0.3.0 one never sees an old name;
  - recovery codes from before still work, once;
  - `onenas_url` and `apps.hide_onenas` are renamed once with their values kept, also when run twice, and still accepted from outside;
  - an install that uses mail, off-site or Tailscale without a name of its own keeps the old one as its choice; a new install gets the new one.
  - settings files of both formats load; new ones have the new names throughout, and `state/onenas-settings.json` goes once the new one is written.
- [ ] Implement; run the generators. In the browser, look, offline files and options are there after the update, and nothing of one account shows for another.
- [ ] The tests pass, and so do the existing ones for signing in, accounts, two-step, options and remote access.
- [ ] Commit.

### Task 6: New installs (Sonnet)

**Files:** `docker-compose.yml`, `install.sh`, `git mv onenas-install.yml nasby-install.yml`, `.env.example`, `scripts/{upgrade-env,setup-ollama}.sh`, `updater/updater.sh`, `addons/*/compose*.json`, and where Nasby tells its own containers from others by the name in the image (`app/nasby/{apps,tasks,diagnostics}.py`, `app/web/src/apps.ts`, `updater.sh`: found by Task 1's agent), `tests/*_smoke.sh`, `tests/updater_dockers.sh`, and tests of the installer.

- [ ] Tests first: a new install goes in `APPDATA/nasby` with project, database and user `nasby`; `install.sh` run again on an install in `APPDATA/onenas` updates that one and makes no second; `upgrade-env.sh` adds `NASBY_*` with the same values, keeps `ONENAS_*`, and changes nothing the second time; 0.39.0's `docker-compose.yml` starts with that `.env`; an install on database `hub` or `onenas` keeps it; Nasby's own containers are known as its own under either name, and nobody else's are.
- [ ] Compose reads `${NASBY_X:-${ONENAS_X:-default}}`. The folder and project of an existing install stay as they are in this part.
- [ ] `tests/update_smoke.sh` updates a 0.39.0 install to this version and back.
- [ ] Commit.

### Task 9a: Release (main session)

- [ ] Merge 1 to 6. Task 8 (Opus) reviews 4 and 5 and tries to break them; what it finds goes back to the same agent.
- [ ] `tests/test_old_name.py::test_the_old_name_is_only_where_it_must_be`: `git grep -il onenas` lists only the stub, the three `before` files, the shell files that handle existing installs, tests about the old name, and files with the repository's address.
- [ ] Look at the pages in light and dark, desktop and phone width; a page opened on 0.39.0 first, then updated.
- [ ] CI green, merge, release 0.40.0. TestFlight only after the owner's yes.

## Part 2: 0.41.0

### Task 7: Moving an install that's there (Opus)

**Files:** create `updater/rename.sh` (does it) and `updater/start_up.sh` (how Nasby is started, shared with `updater.sh`); modify `updater/updater.sh`, `install.sh`, `app/nasby/{updates,backups,movein,pictures,rights,activity}.py`, the Updates page on web and iPhone; tests `tests/test_rename.py` (the script itself, with a stand-in Docker and a real Postgres), `tests/test_rename_page.py`, `tests/rename_smoke.sh` with real Docker, as a CI job of its own.

**What the person sees:** one row in Settings → Updates, in the pattern of "Restart Nasby": *Nasby's folder on your NAS is still called onenas. Nasby is away for about a minute.* Only for the owner, and only as long as it's true. A button and not automatic, because backup jobs or proxies that somebody set up themselves may point at the old folder; the row names those it can see.

**How it goes:** a container of its own (`nasby-rename`), which has `APPDATA` and Docker's socket and starts again by itself after a power cut, writes each step into a journal beside the folder (`APPDATA/.nasby-rename`) before it begins it. The order is not the one first planned: a database can only be renamed once nobody else is connected, so everything but the database stops before that.

1. Check, while Nasby runs: healthy, enough room, no `APPDATA/nasby`, nothing else under way, and the new settings, written beside the old ones, come to the same thing for Docker. Otherwise say why, and change nothing.
2. Make a backup, wait until it's whole, and have it read back.
3. `stop`: every container but the database.
4. `names`: database, what a restore kept of the one before, and user, in one transaction, as a temporary superuser that's removed afterwards.
5. `remove`: the containers, the database's too. They're seen to be gone.
6. `folder`: one step on the same disk, or none.
7. `files`: `.env`, `docker-compose.override.yml` and the lists of drives and add-ons change places with the prepared ones. The old ones stay beside them until the end.
8. `images`: they get their new names as well, so nothing has to be built.
9. `start` as project `nasby`; wait for the page, and see that it's the same database.
10. `moved`. From here on it only finishes: the old names of the images and the old files go, and a new backup is asked for.

If a step before `moved` fails, or it's cut short there, it goes back: what's called `nasby` is removed and seen to be gone, the old files, folder and database names come back, and the old one starts. Going back goes by what's there, not by how far a step came, so it can be cut short as well.

- [x] Tests: `test_rename.py` cuts it short before, in and after every single command, on the way there and on the way back, and has every step fail.
- [ ] `rename_smoke.sh` with real Docker, in CI: a start that fails, killed at `remove`, `files` and `start`, and then it works.
- [ ] Review by Task 8, release 0.41.0.
- [ ] The owner presses the button on their own NAS, or says that we may.

## Part 3: the computer it's developed on (main session)

Folders, tools and the test database there get the new name. Nothing is deleted, only renamed. The list is kept with the private notes.

## Together with the repository, later

The address `willy9e/onenas`, GitHub's "About" line, `app/onenas/__init__.py` and the `before` files, once no install is older than 0.41.0.
