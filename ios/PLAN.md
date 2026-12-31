# Nasby for iPhone, iPad and Mac: plan and notes

Where the app stands and what was decided, so work can continue from here.

**Where it stands** (2026-12-27, version 0.2.0): the app does what the web app does, page for page, in a look of its
own. It works with server 0.40.0 and later; what a NAS is too old for isn't offered. All of it
was run in the iPhone 18 Pro and iPhone Duo simulators (iOS 27.3; the Duo open and closed) against
`dev/test_server.py` and practice NASes with made-up files; nothing below was tried on a real iPhone since the rebuild.

## The Mac

The target `NasbyMac` is the same app, built from the same sources for macOS 15 and later (the plan:
`docs/superpowers/plans/2026-12-29-mac-app.md`). The frame is the Mac's own: one window with the account's menu as
a sidebar, a toolbar, compact file rows, a menu bar with keyboard shortcuts, a Settings window (⌘,), and dragging
files in from Finder, out to it and onto a folder. What only the Mac does is in `NasbyMac/`; what stands in for the
iPhone's own frameworks is in `Shared/OnAMac.swift`. iPhone-only code sits behind `#if os(iOS)`.

To build it, open `Nasby.xcodeproj`, choose the `NasbyMac` scheme and press Run, or from `ios/`:

    xcodebuild -project Nasby.xcodeproj -scheme NasbyMac -destination 'platform=macOS,arch=arm64' CODE_SIGN_IDENTITY=- build

`dev/typecheck_mac.sh` says in about a minute what in the shared code the Mac doesn't know. A Debug build can be
started signed in, on a chosen page and size, and draw its own picture (the arguments are at the head of
`NasbyMac/TryOut.swift`; the sidebar stays blank in such a picture).

Later: the NAS in Finder and sharing into Nasby from other apps (both need an app group, which needs a signing
profile from Apple), backing up this Mac's photos, and TestFlight.

**The look.** Native SwiftUI, dark unless you choose otherwise (Settings, Appearance: Light, Dark or System, and
the web app's accent colors). The colors and the shared pieces (cards, buttons, chips, the mark) are in
`Shared/Look.swift` and `Nasby/Parts/Theme.swift`, `Pieces*.swift`. It follows Increase Contrast and the
largest text sizes. What keeps it calm:
- The accent is only for what can be tapped or was chosen. Chips, a row's icon, a file's sign and a card's title are
  in ink. Yellow and red are for what needs somebody.
- What a page is for is said once, at its foot, and not again where a row or a title already says it.
- A thing stands in one place: no second card with the same number, no name under itself.
- Shelves of films, books and music stand on the page itself, not in cards.
- There are no scroll bars, on any page, list or sheet (`themed` and `bareSheet` in `Parts/Theme.swift`).

**How it's laid out.** Five tabs (Home, Browse, Photos, Movies & books, Search; which ones is yours to choose).
At the top left of Home one block holds the web app's menu (Files, Media, Add-ons, System), + and Settings; beside it
stands the greeting, with the account's name where the NAS has one. Under them are cards: Review, Coming up, Carry
on, Recent photos, Storage and backups, the add-ons' cards, Shortcuts, Recently added. Files are moved or put in the
Trash from the menu that opens when one is held, not by a swipe. The tabs, shortcuts, Home's cards, the photo tile size,
the appearance and the readers' looks belong to the iPhone. Everything else that can be chosen is **the account's
option, the same one the web app goes by** (`GET/PUT /api/prefs`, `Parts/Options.swift`): the menu's order, hidden
pages, headings and what's folded, each page's options, spacing, dates, times and currency. A change on the phone
shows on the web and the other way round; it's kept while the NAS is away and sent later. The owner or an Admin can
set another account's menu and options and lock some (NAS settings, Accounts).

**The folding iPhone** (iPhone Duo; the same goes for every iPhone on its side). Its screen is for what's on the
page: as little as possible around it, as many items as possible at once. An ordinary iPhone held upright keeps its
measures (`Space` in `Parts/Theme.swift` says which it is).
- The tabs are one low row, each word beside its icon, under the camera and not next to it (`Parts/TabRow.swift`).
  Folded and on its side, Back stands in that row and the bar at the top goes away while a page is scrolled down.
- A page's name, its tabs, its search field and its buttons share the one line beside the clock (`Parts/PageBar.swift`).
  There are no large titles. A film's or an album's name stands there too, where all of it fits.
- Lists and settings stand in two or three columns (`CardList`, `CardForm`, `CardPair`), cards beside each other
  (`CardColumns`), and the rest of a page beside its picture (`TwoParts`); rows of a long list too (`Upkeep.Rows`).
  Folding or turning the iPhone lays it all out anew, on the page that's open.

**The iPad.** The same app, not one of its own: full screen, held any way, and in a window beside another app. An iPad
has the open iPhone Duo's layout with more columns, as the layout goes by how wide a page is (`Space.widest` at the
most) and not by which device it is. There's one window, of any size: the app keeps its width once. The device in the
hand is called by its name (`Shared/ThisDevice.swift`), and the NAS is told when the app is on an iPad. It's looked at
and tested on the largest and the smallest, the 13-inch Pro and the mini.

**What's in it**
- Sign-in with a name, password and two-step code; "Forgot password?"; a new NAS's first password and its owner's
  name, which an owner without one is asked for. An address that can be changed, a question before anybody signs in
  to another Nasby at an address the app knows, and choices instead of a wait when the NAS doesn't answer (it's
  asked after 8 seconds).
- Search with every filter the web has, saved searches with alerts, smart albums, several results at once.
- Files: list or grid, sorting, several files at once (move, album, keep, trash, rename, combine into a PDF,
  make searchable, details, tags, category, sensitive), upload, new folder, sharing a folder with accounts, share
  links, upload links, locked folders, the Trash, History with undo.
- A file's page: open, share, details, rename, move, reminders, earlier versions; for a PDF: edit pages, split,
  fill in a form, sign, make searchable.
- Scanning: from the camera (a real iPhone only) or from photos; pages are cut out, turned and looked over before
  they're saved, and a scan is kept on the iPhone until the NAS has all of it.
- Photos (Immich's or the NAS's own folders), picking many, albums (shared and smart), People, Map, sensitive
  photos blurred or hidden everywhere, Live Photos.
- Library: movies and shows (the NAS converts what iOS can't play; subtitles, languages, quality, speed, next
  episode), books (EPUB and comics in the app's reader), audiobooks. Music with playlists, background playback,
  speed and a sleep timer.
- Review with filters, saved views, rules made from a suggestion, and its history; Rules; Automations; Coming up
  with a calendar; Duplicates, Similar photos and Free up space, which never let go of the last copy.
- Status, Storage pools, Tasks, Apps, Activity, Analytics, Import, Add-ons, a system check, Updates (also
  restarting Nasby), Move to a new NAS.
- NAS settings: every group of the web's Settings under the same names and in the web's
  order: under Security, Accounts, Sharing (with phones that send files) and Activity; under System, Connections
  (Immich, inbox and email, alerts, the calendar's and Home Assistant's private links, cloud drives) and Backups
  (the off-site copies with their state, "send now" and putting a folder back; the settings file). Signing in
  (password, two-step sign-in, passkeys, where you're signed in, the recovery email address) is on "Your account".
  Also accounts and private folders, the volumes Nasby indexes, search by meaning and photo search. A connection can be tried before it's saved. "Find a
  setting" finds the NAS's settings and the account's own options.
- Ask, when the AI add-on is on (not tried: the test NAS has no add-ons).
- Outside the app: "Nasby" in other apps' share sheet (`ShareExtension`), the NAS in Apple's Files app
  (`FilesExtension`: list, open, add, copy, rename, move and delete files; make, rename and delete folders; an
  open folder follows the NAS within about 20 seconds; an app can save over a file there,
  and what was there is kept), files kept on the iPhone (`Parts/Offline.swift`, each
  account's own), and the photo backup (`Parts/PhotoBackup.swift`, each account's own choice).

**Not native, on purpose:** the steps that set up a new NAS and the add-ons' own pages (the AI add-on's "Run it
on this NAS" among them) open as the web's pages inside the app (`Parts/WebPage.swift`). **Not there:** passkeys
(Apple ties them to domains the app would have to list; the row for them on "Your account" leads to the web). What the NAS has no call for: sharing an album by a link, the originals of Immich's photos
(previews are shared), Live Photo marks in folder lists, renaming a saved search, moving something to the top of
the NAS (the server refuses it, also from the web's own "Top of the NAS", so the app's folder chooser leaves it out).

**Different from the web, on purpose:** the app asks before it deletes, replaces, restarts or signs something
out, whatever the account's "Ask 'are you sure?'" says (the web's usual setting asks only before deleting; the
option is listed under "Only in the web app"). Which way it should be on a phone is still open.

**Only on a real iPhone, so untried:** the document camera, the photo backup's nightly run and uploads that end
while the app is closed, the lock screen's playback buttons, AirPlay, waiting for Wi-Fi, the Files app there (also
as a Contributor in House and Users, and as a Viewer in any folder).
Also untried: add-ons' cards and pages and Ask (no add-ons on the test NAS), an iOS 18 simulator (it's been tried
with 27.3; the app needs iOS 18).

## Accounts and what they may do

An account has a level (Viewer, Contributor, Editor, Admin) and six switches, may be kept to some folders, and has a
private folder. Where the rules stand in the app: `Shared/Models/Rights.swift`, which answers as the NAS decides
(`accounts.why_not`) and the web app shows it (`router.ts`). Every page, and the Files app, asks there. The NAS has the
last word, and its own sentence is shown when it says no.

- **Everything goes by what `me.rights` says, never by a version.** The one version that counts is the oldest the app
  works with (`ServerConfig.oldest`): with a NAS that runs an older Nasby the app says so, and goes no further.
- One test in `ServerTests` (`WhoMayWhatTests.swift`) asks a real NAS whether it does what the app offers, account
  by account. Where the two differ on purpose, it says so by name.

**Apple's Files, what it can't do** (the reasons are in `FilesPowers.swift` and `FilesMemory.swift`):
- Whoever adds files and moves none (a Contributor) moves nothing in Files, not even in their private folder: they can
  copy there, and move in the app. iOS has one power for moving in and adding, so an account that may organize and not
  add can't move files into another folder in Files either.
- A folder made where they can't rename one waits for its name, up to 30 s, and shows as "Ineligible" meanwhile.
- The owner is offered another name for a private folder, and the NAS turns that down. An Admin isn't offered one for
  anything directly in Users.
- What's shared with somebody who is kept to some folders can be added to, not renamed.
- An account's own folder that the owner has locked is listed on the way down without saying so: adding is offered and
  turned down.
- Only in a simulator, Files lets somebody write to what they may only look at (`FilesItem.shown`): a simulator can't
  lock a file on the disk and would leave it out. Not so on an iPhone.
- `FilesAppUITests` needs a NAS (`NASBY_TEST_URL`) and seven minutes, and goes by the English labels of Files on an
  iPhone 17e.

**Tests:** `NasbyTests` (1195 tests: most play the NAS's replies from a script, `ServerTests` talks to the test
server and expects its data as it is right after a start) and the UI test `NasbyUITests`.

The project file is written by `dev/make_project.py`: change targets and build settings there, not in Xcode.

To build and test from a shell (Xcode is named for a Mac whose selected tools are the command-line ones):

    cd ios && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project Nasby.xcodeproj \
      -scheme Nasby -destination 'platform=iOS Simulator,name=iPhone 18 Pro' -derivedDataPath build test

The bundle ID, team ID and app group are in `Config/Base.xcconfig`. The bundle ID there is a stand-in.

## Decided

- **Fully native** SwiftUI. Web pages inside the app only for a new NAS's setup steps and the add-ons' own pages.
- **The look:** dark by default, and as much the person's own as the web app is.
- **Release:** TestFlight first, then the App Store. GitHub's Macs build and upload it (free for a public
  repo); the project must also open and run in Xcode as it is.
- **First version:** sign-in, home, search, browse, opening files, plus all of:
  1. Send to Nasby: from any app's share menu, and scanning documents with the camera
  2. Automatic photo backup
  3. Photos, music and video
  4. Offline files, and the NAS inside Apple's Files app
- After that, everything else the web app does. That's done; see the top of this file.
- It works with servers from 0.40.0. Later server changes are extras that the app does without when they're missing.

## Suggested layout

    ios/Nasby.xcodeproj   folder-synchronized groups (Xcode 16+), so new files join their target by themselves
    ios/Nasby/            the app
    ios/Shared/            API client, models, Keychain: compiled into the app and both extensions
    ios/ShareExtension/    "Send to Nasby"
    ios/FilesExtension/    File Provider (NSFileProviderReplicatedExtension)
    ios/NasbyTests/  ios/NasbyUITests/
    ios/Config/            Info.plists, entitlements, .xcconfig (bundle ID, team ID, app group)

The app and extensions share an app group and a Keychain group. Accent `#4f5ca7`; the mark is
`app/nasby/static/brand/mark.svg`.

## The API, as the app needs it

Shapes: `app/nasby/schemas.py` (also as TypeScript in `app/web/src/api-types.ts`).

| What | Call |
|---|---|
| Is it Nasby? | `GET /api/health` → `{ok, version}` (no sign-in) |
| Sign-in page's state | `GET /api/auth/state` → `needs_password`, `accounts`, `passkeys` |
| Sign in | `POST /api/login` `{password, name?, code?}` (`name` is the sign-in name; the owner may leave it out). 401 with `needs_code: true` asks for the two-step code; 429 is locked out |
| Who and what | `GET /api/config` → `me` (`name`, `owner`, `home`, `folders`, `login`, `level`, `rights`, `admin`), `immich`, `inbox`, `categories`, `thumb_exts` |
| Home | `/api/sidebar`, `/api/deadlines?days=&past=0`, `/api/suggestions/groups`, `/api/search?sort=newest&limit=` |
| Browse | `GET /api/browse?path=&sort=` → `folders` (some `locked`), `files` (3,000 at most) |
| Search | `/api/search`, `/api/facets`, `/api/suggest` (as you type) |
| A file | `/api/items/{id}`, `/api/file/{id}` (Range works), `/api/thumb/{id}?size=large` (WebP) |
| Change files | `POST /api/fs/folder`, `rename`, `move`, `trash`; `replace?item_id=&state=` saves over a file |
| Upload | `POST /api/fs/upload?path=&name=`, the file as the body. Never overwrites: a taken name gets (2). With the same `key` again within a day nothing is stored |
| Send with a device key | `POST /api/phone` makes a key; `POST /api/send` with `Authorization: Bearer on_…` |
| Photos | with Immich: `/api/photos/timeline?page=`, `/api/photos?q=`, `/api/immich/thumb/{id}?size=preview`, `/api/immich/video/{id}`; without: `/api/photos/nas?page=`; by month (0.46 on) `…/months` and `?month=&after=` of each |
| Music | `/api/music/albums`, `tracks`, `recent`, `playlists`; play from `/api/file/{id}` |
| Video | `GET /api/play/{id}` says what's in it. What iOS can't play as it is: `POST /api/play/{id}/start` → HLS; every 30 s `POST /api/play/s/{sid}` `{paused}`, and `{stop: true}` at the end |

## Things to know

- **Sessions are a cookie** (`nasby_session`, 30 days, renewed by use). Keep the token in the Keychain and send
  it as a `Cookie` header. For video, pass it to `AVURLAsset` with `AVURLAssetHTTPCookiesKey`. Send no `Origin`
  header, or changes are refused as cross-site.
- **The share extension suits a device key:** it can only add files, to one folder, doesn't expire, can be
  turned off alone, and its files are indexed at once. `/api/fs/upload` files show in Browse only after the
  worker's next scan.
- **A Nasby doesn't say which one it is.** The app gives each a number of its own, by its address, and asks when it
  can't tell whether another address is the same NAS. Two homes can have one at the same address: there the device
  key tells them apart, where the iPhone has one. Only the NAS that made the key knows it, and says so when nothing
  is sent with it (`POST /api/send` with an empty body: 401 for a key that isn't its own, 400 for one that is).
- **Passkeys can't work in the app** at an address each person picks (Apple ties them to domains the app lists).
  Password and two-step code instead, with an optional Face ID lock on the app itself.
- **Plain http** is normal at home and over Tailscale, so the app needs `NSAllowsArbitraryLoads` with a reason
  for App Review, `NSLocalNetworkUsageDescription`, and a warning for http on a public address.
- **Photo backup, on a NAS that takes whole photos** (`POST /api/photos/backup`, design in
  `docs/superpowers/plans/2026-12-31-phone-backup.md`): the phone says what it has by content, the NAS what's missing. All
  pieces of a photo are lined up at once in the background session. What it's made of is written down beside the copies, so
  it goes on after the app was closed. Whether the NAS can is found out by asking for no folder: 400 is a yes. The list of what's
  there keeps its file; a line without the photo's state is from before, and is asked about once more if there's more to it.
- **Photo backup, on an older one:** upload into `<chosen folder>/2026/2026-12`, making folders first (409 means it's there). Compare
  name and size with `/api/browse` first, or reinstalling the app sends everything again as (2) copies. Use a
  background `URLSession` from files, plus `BGProcessingTask`. Say plainly that people who use Immich's own app
  don't need both. One file goes for each photo or video, as it was taken: not the motion of a Live Photo, edits,
  hidden photos or the rest of a burst, and Settings says so. "Compare with the NAS again" lets go of the list of what
  was sent, so it first asks whether Browse can be gone by. It tells only the owner of a locked folder; everybody hears
  of one when nothing is moved into it (`POST /api/fs/move` with no files and no folders). And during a scan
  (`scan_running` in `/api/stats`) a folder can be listed in part. What was deleted on the NAS, but not in Nasby, stays
  listed until the next scan, and what's on a drive that isn't connected for as long as it isn't: before a photo counts as
  there, a byte of it is asked for.
- **App Review** needs a server to sign in to: plan a demo server or a built-in demo mode.

## Server changes worth making

- `/api/fs/upload` and `/api/send`: take the file's own date. Today an uploaded video is dated when it was sent.
- The original of an Immich photo through Nasby. Today the app can only get the preview size.
- "Nasby app on iPhone" in the activity log and the list of sign-ins (`activity.agent`).

## The test server

    python ios/dev/test_server.py        # http://localhost:8484, password Correct-Horse-42-Battery

It wipes the database it's pointed at (the name must have "test" in it) and `/tmp/nasby-ios`. Its stand-ins for
Tika and Immich listen on ports 19998 and 12283, not the usual 9998 and 2283, so the server's own tests (`tests/`)
can run beside it. It needs Postgres
with pgvector, ffmpeg, poppler, and `app/requirements.txt` plus `reportlab`. On a Mac (Homebrew's
pgvector only fits Postgres 18 and 19, and Python 3.14 takes the requirements as they are):

    brew install postgresql@18 pgvector ffmpeg poppler && brew services start postgresql@18
    $(brew --prefix postgresql@18)/bin/psql postgres -c "CREATE ROLE nasby SUPERUSER LOGIN PASSWORD 'nasby'" -c "CREATE DATABASE nasby_test OWNER nasby"
    python3 -m venv ~/.venvs/nasby && ~/.venvs/nasby/bin/pip install -r app/requirements.txt -c app/constraints.txt reportlab
    PATH=/opt/homebrew/bin:$PATH ~/.venvs/nasby/bin/python ios/dev/test_server.py

Things the replies do that the shapes don't say: a file's `ext` has its dot (`.pdf`), and so do `thumb_exts`;
`kind` can be `pdf`; `/api/photos/nas` includes videos; `.m4a` files come as `audio/mp4a-latm`, which AVPlayer
won't open, so the app names the type itself (`AVURLAssetOverrideMIMETypeKey`). The NAS draws document thumbnails
as they're asked for, so the app asks for a few at a time.

`NO_IMMICH=1` runs it without the stand-in Immich. It only answers this Mac, and the simulators on it; `LISTEN=0.0.0.0`
lets a real iPhone on the same Wi-Fi in as well. `NO_PASSWORD=1` makes it a Nasby nobody has set up yet. `PEOPLE=1`
gives the owner a name and adds four accounts: an Admin, an Editor who can't open add-on pages, a Contributor and a
Viewer (the file's head says who they are). `PORT`, `WORK`, `TIKA_PORT`, `IMMICH_PORT` and a database of its own let a
second one run beside it.

## Order of work

1. Xcode project, API client and models, with tests against the test server
2. Sign-in, home, search, browse, file viewing
3. Photos, music, video
4. Send, scan, photo backup
5. Offline files and the Files app
6. Every screen checked in the simulator (small and large iPhone, light and dark, large text), then on a real phone.
   Done in the simulator for the iPhone 18 Pro, dark, also at the largest text; then on the iPhone Duo; a real phone is next.
7. GitHub build and TestFlight upload, privacy details, App Store page. `.github/workflows/ios.yml` builds the
   app and runs the tests that need no server. Uploading to TestFlight needs an Apple developer team,
   a real bundle ID in `Config/Base.xcconfig`, and an App Store Connect key as repository secrets.
   The privacy manifest (`Shared/PrivacyInfo.xcprivacy`, in the app and both extensions) and the answer on encryption
   (`Config/Nasby-Info.plist`) are there. Without a paid developer account Xcode puts the
   app on an iPhone for 7 days at a time.
