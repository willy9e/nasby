# iPhone Accounts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The iPhone app offers each account exactly what the NAS lets it do, and manages accounts as the web app does.

**Architecture:** `Me` learns `rights`, `level`, `login` and `admin`, and answers every "may this person…" question in one
place (`Rights.swift`), mirroring `can`, `canAll`, `opens` and `runsIt` in `app/web/src/router.ts`. `canEdit` is deleted, so
the compiler finds every place that has to choose a switch. A NAS that sends no `rights` gets today's rules.

**Tech Stack:** Swift, SwiftUI, XCTest, File Provider; no new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-26-iphone-accounts-design.md` (and `2026-12-25-accounts-design.md` for the server)

## Global Constraints

- Coordinate with the session "OneNAS iPhone app build" before the first edit to `ios/`. Work on a new branch `accounts-ios`
  in its own worktree. Never touch `ios-app`, `merge/all`, their worktrees, simulators or databases.
- Ask the owner before every push, merge, release or install. The repo is public: made-up names only, no NAS addresses.
- At most five agents and four test runs at once on this Mac.
- Works with OneNAS 0.23.4 and later. New behavior depends on `me.rights != nil`, never on a version number.
- iOS 18 is the oldest supported. Copy that the web has (`accounts-page.ts`, `profile.ts`, `login.ts`) is used word for word.
- The NAS has the last word: when it refuses, the app shows the NAS's own sentence.
- Tests: `cd ios && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild -project OneNAS.xcodeproj -scheme OneNAS
  -destination 'platform=iOS Simulator,name=<own simulator>' -derivedDataPath build test -only-testing:OneNASTests/<Class>`,
  run in the background. Below, "run X" means this with that class; a new test fails first, then passes.
- Each task ends with all of `OneNASTests` passing and one commit named "iPhone app: …".

## Review Focus

1. A folder that only starts like the private one (`Users/mira` and `Users/miranda`): no rights leak across (Task 1).
2. A newer NAS sends a right or level this app doesn't know: signing in still works, the unknown one is ignored (Task 1).
3. Rights change while the app is open: the NAS ends the session; after signing in again the backup choice is still there and
   the new rights hold (Task 2).
4. A mix of own and other files is picked: only what's allowed for all of them is offered (Task 3).
5. The NAS is updated, or put back to 0.26.0, under a signed-in app: the next config switches the rules, no restart (Tasks 1, 6).

## Files

| File | Holds |
|---|---|
| Create `ios/Shared/Models/Rights.swift` | `Right`, `Level`, `Me`'s questions. Compiled into the app and both extensions |
| Create `ios/OneNAS/Screens/MyAccountView.swift` | Your account, own details, where you're signed in |
| Create `ios/OneNAS/Screens/FinishAccountView.swift` | the one-time question and the shared name fields |
| Create `ios/OneNAS/Screens/PeopleAccountsView.swift` | Other people, one person, Add someone |
| Create `ios/OneNASTests/RightsTests.swift`, `AccountsTests.swift` | tests for the above |
| Modify `Models.swift`, `SharedStore.swift`, `OneNASClient+Settings.swift`, `+Door.swift`, `+Addons.swift` | shapes and calls |
| Modify the screens that use `canEdit`, `me.owner`, `isLimited` | which switch each thing needs |

---

### Task 1: A branch, and what an account may do

**Files:** Create `ios/Shared/Models/Rights.swift`, `ios/OneNASTests/RightsTests.swift`; modify `ios/Shared/Models/Models.swift`, `ios/dev/test_server.py`

**Produces:**
```swift
enum Right: String, CaseIterable, Codable, Sendable { case add, organize, delete, share, ask, addons }
enum Level: String, CaseIterable, Codable, Sendable { case viewer, contributor, editor, admin
    var starts: Set<Right> { get } }          // viewer: ask; contributor: add, ask; editor and admin: all
// Me gains: login, email, level: String?; rights: [String]?; admin, needsProfile, twofa: Bool?
extension Me {
    var hasSwitches: Bool { get }             // rights != nil
    var runsIt: Bool { get }                  // admin ?? owner
    var isLimited: Bool { get }               // !runsIt && folders not empty
    var key: String { get }                   // Task 2
    func may(_ right: Right, at paths: [String] = []) -> Bool
    func mayEverywhere(_ right: Right) -> Bool    // may && !isLimited
    func placeToAdd(_ usual: String) -> String?   // usual, else the private folder, else nil
}
// Session gains the same `may`, `mayEverywhere` and `runsIt`; before the NAS has said who this is they answer true
```

- [ ] **Step 1: Branch.** From `ios-app`: `git worktree add .claude/worktrees/accounts-ios -b accounts-ios ios-app`, then merge
  `origin/main` there. The one conflict is `app/onenas/static/app.css`, a built file: take `origin/main`'s. `app/` must end
  up equal to `origin/main`'s: `git diff origin/main -- app` prints nothing, or only what `ios-app` added on purpose; list that in the commit.
- [ ] **Step 2: Room for a second test server.** In `test_server.py`, `WORK`, `TIKA_PORT` and `IMMICH_PORT` come from the
  environment with today's values as defaults. Use a database `onenas_test_accounts`, `PORT=8494`,
  `WORK=/tmp/onenas-accounts`, `TIKA_PORT=19999`, `IMMICH_PORT=12284`, and `ONENAS_TEST_URL=http://localhost:8494` for the tests.
- [ ] **Step 3: Write the failing tests** in `RightsTests`:
```swift
private func me(_ rights: [String]?, folders: [String] = [], home: String? = "Users/mira", role: String = "viewer", admin: Bool? = false) -> Me
func testInOnesOwnFolderEverythingGoes() {
    let mira = me(["add", "ask"])
    XCTAssertTrue(mira.may(.delete, at: ["Users/mira/a.pdf"]))
    XCTAssertTrue(mira.may(.organize, at: ["Users/mira"]))
    XCTAssertFalse(mira.may(.delete, at: ["House/a.pdf"]))
    XCTAssertFalse(mira.may(.delete, at: ["Users/miranda/a.pdf"]))
    XCTAssertFalse(mira.may(.delete, at: ["Users/mira/a.pdf", "House/a.pdf"]))
}
func testWhatSomebodySharedFromTheirsIsForLooking() {
    XCTAssertFalse(me(Right.allCases.map(\.rawValue)).may(.organize, at: ["Users/kim/a.pdf"]))
}
func testKeptToFolders() {
    let kept = me(["add", "organize"], folders: ["House"])
    XCTAssertTrue(kept.may(.organize, at: ["House/a.pdf"])); XCTAssertFalse(kept.mayEverywhere(.organize))
    XCTAssertEqual(kept.placeToAdd("Inbox"), "Users/mira")       // Inbox isn't one of theirs
    XCTAssertEqual(me(["add"]).placeToAdd("Inbox"), "Inbox")
}
func testAnAdminRunsIt() {
    let alex = me([], role: "editor", admin: true)
    XCTAssertTrue(alex.runsIt); XCTAssertFalse(alex.owner); XCTAssertTrue(alex.may(.delete, at: ["Users/kim/a.pdf"]))
}
func testAnOlderNASHasItsOldRules() {
    XCTAssertTrue(me(nil, role: "editor", admin: nil).may(.share))
    XCTAssertFalse(me(nil, folders: ["House"], role: "editor", admin: nil).may(.organize, at: ["House/a.pdf"]))
    XCTAssertFalse(me(nil, role: "viewer", admin: nil).may(.delete, at: ["Users/mira/a.pdf"]))
    XCTAssertTrue(me(nil, role: "viewer", admin: nil).may(.ask))
    XCTAssertNil(me(nil, role: "viewer", admin: nil).placeToAdd("Inbox"))
}
func testWhatThisAppDoesNotKnowIsLeftOut() throws   // decode /api/me with "rights": ["add", "fly"], "level": "guest": may(.add), no throw
func testTheRulesFollowTheNAS() async                // one Session: config without rights, then with ["add"], then without: may(.add) false, true, false
```
- [ ] **Step 4: Implement.** `rights` and `level` are decoded as plain strings so an unknown one can't fail. Without
  switches: owner everything; an unlimited editor everything; an unlimited viewer `ask` and `addons`; limited nothing. Paths
  compare by whole parts and bytes, as `onDisk` does elsewhere. Keep `canEdit` until Task 3 removes it.
- [ ] **Step 5: Run `RightsTests` and all of `OneNASTests`; commit.**

### Task 2: A person is known by the name they sign in with

**Files:** Modify `Session.swift` (`account(of:)`), `Parts/Offline.swift` (`belong`), `Parts/Pieces+Pdf.swift` (`whose`), `Screens/AskView.swift:41`; test `AccountsTests.swift`

**Produces:** `Me.key`: `"owner"`, or `"account " + (login ?? name)`.

- [ ] **Step 1: Failing tests:** the key is the same for `{name: "Mira", login: "mira"}` and `{name: "Mira Vale", login: "mira"}`;
  it's `"account mira"` for an older NAS's `{name: "mira"}`; `PdfTools.whose` of the owner is `"Owner"` whatever their name;
  an account named "Owner" still gets another key than the owner; `PhotoBackup.Choices` and `Offline` keep what `mira` had
  after signing out, a new display name and a new token, and `Offline.others` (what "Remove" there deletes) is empty then.
- [ ] **Step 2: Implement.** All four use `Me.key`. `whose` returns the fixed word `"Owner"` for the owner: that's the key
  signatures are under today, so nothing has to be moved. An account's old name equals its `login`, so that needs no move either.
  Exception: an app from before this that already met a named owner has the signature under that name. When there's none under
  `"Owner"`, the owner's is taken over from their name's key. Not for other accounts: a name shown can be somebody else's sign-in name.
- [ ] **Step 3: Run `AccountsTests` and all; commit.**

### Task 3: Each action goes by its own switch

**Files:** Modify every user of `canEdit` in `ios/OneNAS` (list: `git grep -n canEdit -- ios`); test `RightsTests.swift`, `PhotosMoreTests.swift`

**Consumes:** `Session.may(_:at:)`, `mayEverywhere(_:)`, `placeToAdd(_:)`.

| Needs | Where |
|---|---|
| `add`, at the folder | + and new folder, upload and scan in `BrowseView`, `FolderPicker`; Home's + goes to `placeToAdd(inbox)`; PDF split and combine, for the folder the new file lands in |
| `organize`, at the files | rename, move (both ends), details, tags, category, sensitive, reminders, earlier versions, PDF pages, form and password, `RenameView`, `MapView`, Photos' marks; undo in `MovesView` of a move between two live places |
| `delete`, at the files | Move to Trash everywhere, `TrashView`'s putting back; undo of a move into or out of the Trash |
| `share` on its own and also at the files | Share a link, upload links: the own private folder is no exception here |
| `share`, at the files or folder | giving a folder or an album's files to other accounts |
| `organize` everywhere | `ReviewScreen`, `ReviewHistoryView`, `PeopleView`'s names and merges, playlists, saved searches, locked PDFs' skip, marking Immich's pictures sensitive |
| `organize` and `delete` everywhere | `DuplicatesView`, `SimilarPhotosView` |
| `ask` | Ask; a change by asking also takes that change's own switch |
| none | albums of one's own, own options, sharing a copy, keeping on this iPhone, own place in a film or book |

- [ ] **Step 1: Failing tests:** `ShotPowers(_:me:album:)` replaces the `canEdit:` one and splits `changes` into `organizes`
  and `deletes`; with `["organize"]` a file has `organizes` and not `deletes`; one shot from the own folder plus one from
  `House` with `["ask"]` has neither; `anywhere` still finds the one that can. Port the existing `canEdit` cases with an
  older NAS's `Me`: same results as before.
- [ ] **Step 2: Delete `Me.canEdit` and `Session.canEdit`** and fix what the compiler reports by the table. A menu with nothing
  left in it isn't shown. Text like "Your account can only look" goes by the switch it's about.
- [ ] **Step 3: On an older NAS nothing moves:** `testAnOlderNASHasItsOldRules`, the ported cases and the older `ServerTests` pass.
- [ ] **Step 4: Commit.**

### Task 4: Pages, Admins, and what stays the owner's

**Files:** Modify `Screens/MoreView.swift` (`Page.isOpen`), `Shared/API/OneNASClient+Addons.swift` (`Entry.isOpen`), `Parts/MenuPlan.swift`,
`Screens/AccountOptionsView.swift:48`, `NASSettingsView.swift`, `SettingsFileView.swift`, and every user of `me.owner`; test `ModelTests.swift`, `AccountsTests.swift`

**Produces:** `SettingGroup.shown(to me: Me?) -> [SettingGroup]`, used by the settings pages and by "Find a setting".

- [ ] **Step 1: Failing tests** for a NAS with switches (the older cases in `ModelTests` stay as they are):
```swift
XCTAssertEqual(pages(limited(["add"])), [.files, .library, .albums, .shared, .offline, .trash, .settings, .menu])
XCTAssertEqual(pages(limited(["ask"])).contains(.ask), true)
XCTAssertEqual(pages(full([])), [.files, .photos, .map, .people, .library, .music, .due, .albums, .shared, .offline, .moves, .trash, .settings, .menu])
XCTAssertTrue(pages(full(["organize"])).contains(.review)); XCTAssertFalse(pages(full(["organize"])).contains(.dupes))
XCTAssertTrue(pages(full(["organize", "delete"])).isSuperset(of: [.dupes, .similar]))
XCTAssertEqual(pages(admin), Set(Page.allCases))
```
  An add-on's page takes `addons` and no folder limit; with `organize` it's the list's "editor", without it "viewer". An Admin's
  settings have no password, reset, two-step, passkeys, signed-in browsers, off-site copy, move, or any `mail_`, `smtp_` or
  `offsite_` field, also not by "Find a setting".
- [ ] **Step 2: Change `me.owner` to `runsIt`**, except here, where it stays the owner's: locked folders (`BrowseView`,
  `LockedFolderView`), `RecoveryEmailView`, `SecurityView` (an Admin's Security group has only Activity), `OffsiteViews`,
  `MoveInView`, first setup (`SetUp.isNew`), the owner's password call, the mail fields of Inbox & email and "Test connection", and in
  `SettingsFileView` loading a file and "Include passwords and keys".
- [ ] **Step 3:** With switches, texts that send somebody to "the owner" for what an Admin can do too say "whoever runs OneNAS".
  `AccountOptions.me` is made with the account's level, rights and folders.
- [ ] **Step 4: Run all; commit.**

### Task 5: Outside the app

**Files:** Modify `Shared/SharedStore.swift`, `Session.swift` (`shareSignIn`), `FilesExtension/FileProviderExtension.swift`, `Parts/PhotoBackup.swift`,
`Screens/SettingsView.swift` (backup section), `Screens/AddPhoneView.swift` (`ownFolder`); test `RightsTests.swift`, `BackupTests.swift`

**Produces:** `SharedStore.Account.me: Me` in place of `canEdit`, kept as JSON under `account.me`. Without that key, an old
`account.canEdit` of false reads as an older NAS's viewer, true or missing as an older NAS's editor.
`Me.filesPowers(file path: String) -> NSFileProviderItemCapabilities` and `filesPowers(folder path: String)`, in a file the tests compile too.

- [ ] **Step 1: Failing tests:** a Contributor's file in `House` is read-only, the folder takes sub-items and can't be renamed
  or deleted; in `Users/mira/…` everything goes; `organize` alone gives renaming and moving, not deleting; a top folder is
  never renamed; a locked folder has nothing. Both old `account.canEdit` values read as above. `ownFolder` is nil with
  `add` and no folder limit, and the private folder without `add`.
- [ ] **Step 2: Implement.** The capabilities' raw value goes into `metadataVersion`, or iOS keeps showing the old ones.
- [ ] **Step 3: Backup** can be turned on when `placeToAdd` isn't nil, and its folder has to pass `may(.add, at:)`. When it no longer
  does, the backup stops with "Your account can't add files to that folder any more. Choose another." and keeps its list.
- [ ] **Step 4: Run all; commit.**

### Task 6: Signing in, a new NAS, and the question asked once

**Files:** Create `Screens/FinishAccountView.swift`; modify `Models.swift` (`AuthState.named: Bool?`), `SignInView.swift`,
`SignInPasswordViews.swift`, `OneNASClient+Door.swift`, `OneNASClient+Settings.swift`, `OneNASApp.swift`, `Session.swift`; test `AccountsTests.swift`

**Produces:**
```swift
struct Profile: Equatable, Sendable { var name = "", login = "", email = ""
    static func login(for name: String) -> String }      // nameFor in signin-name.ts
func createPassword(_ password: String, profile: Profile?) async throws -> String   // client; Session's takes the same
func change(me: Profile) async throws -> Me                                        // PUT /api/me, all three
func change(myName: String) async throws -> Me                                     // PUT /api/me {name}, for everybody else
var Session.asksProfile: Bool                                                      // needsProfile, not away, not put off
```

- [ ] **Step 1: Failing tests:** `Profile.login(for: "Zoë van Dam") == "zoe"`, `(for: "  ") == ""`, at most 40 characters. The name box shows for
  `accounts` or `named`. `/api/setup/password` gets name, login and email only when the NAS's state has `named` at all. `asksProfile` is
  false with `needs_profile` missing, false while away, true once a later config says so, false after saving; after
  "Continue for now" it's false until the next sign-in, also when the config is asked for again.
- [ ] **Step 2: Sign-in:** label "Name", hint "The owner can leave this empty."; fill in the name last used on this NAS
  (kept in `UserDefaults`, nothing else is).
- [ ] **Step 3: "Create your account"** with the name fields above the password when `named` isn't nil; button "Create account and continue".
- [ ] **Step 4: `FinishAccountView`** replaces `MainView` in `RootView` while `asksProfile` was true as the app came in or to the front; it never
  covers something already being done. Words from `profile.ts`. "Continue for now" appears after a failed save.
- [ ] **Step 5: Run all; try it on the test server in the simulator (name asked once, then never again); commit.**

### Task 7: Your account

**Files:** Create `Screens/MyAccountView.swift` (moved out of `NASSettingsView.swift`); modify `SettingsView.swift`, `SecurityViews.swift`,
`OneNASClient+Settings.swift`, `Pieces+Settings.swift` (`AccountWords`); test `AccountsTests.swift`

**Produces:** client calls `mySessions() -> [Security.Row]` (`/api/me/sessions`), `endMySession(_ id: String) -> Int` (`"others"` for all but this one);
the two-step calls take `/api/me/2fa/…` when `me.hasSwitches`, else `/api/security/2fa/…`. `AccountWords.level(_ level: String, rights: [String]) -> String`
gives "Editor" or "Editor, changed"; `AccountWords.may(_ me: Me) -> (can: String, cannot: String?, home: String?)`.

- [ ] **Step 1: Failing tests:** the words for Mira of the mockup (`Photos`, `House`; add, ask) are: "You can open and search Photos and House. There
  you can also add files and use Ask."; "You can't organize and edit, delete, share or open add-on pages there. Ask whoever runs
  OneNAS if you need it."; "Users/mira is your private folder. You can do everything there, and only you and whoever runs OneNAS can open it."
  An Admin: "You run this OneNAS along with its owner." Two-step addresses for both kinds of NAS.
- [ ] **Step 2: The page** as in mockups 3 and 4; Settings' profile row opens it. Two-step shows for `runsIt` or `twofa == true`. Everybody but the
  owner edits only the name shown, with "You sign in as mira. Whoever runs OneNAS can change that."
- [ ] **Step 3: An older NAS** keeps today's page: no sessions, no Edit.
- [ ] **Step 4: Run all; look at it as owner, Admin and Contributor; commit.**

### Task 8: Other people

**Files:** Create `Screens/PeopleAccountsView.swift` (moves `AccountsView` and `AccountEditor` there; the old form stays for older NASes); modify
`OneNASClient+Settings.swift` (`Account`), `SecurityViews.swift`; test `AccountsTests.swift`

**Produces:** `Account` gains `display: String?`, `level: String?`, `rights: [String]?`, `endsOn: String?` (as sent, YYYY-MM-DD), `ended`, `twofa: Bool?`, `shownName`. Client:
`accountSessions(_ id:) -> [Security.Row]`, `signOutAccount(_ id:) -> Int`.
```swift
struct AccountDraft: Equatable {
    var display = "", name = "", password = "", again = ""
    var everything: Bool?; var folders: [String] = []; var level: Level?; var rights: Set<Right> = []; var lastDay: String?
    init(_ account: Account?)
    mutating func choose(_ level: Level)         // sets rights to its starts; Admin: everything, no folders
    func trouble(isNew: Bool) -> String?
    func body(isNew: Bool) -> [String: J]
}
```

- [ ] **Step 1: Failing tests:** a new draft has neither `everything` nor `level`; `trouble` says, in this order, "Fill in their name", "The two passwords
  don't match", "Choose which folders they can see", "Choose at least one folder, or Everything", "Choose what they can do". The body of an
  edit has exactly `level, rights, folders, everything, ends_on` (null for no end), never a password or name; a new one also `name, display,
  password`, with `display` "" when it equals the name. (Names, password, off and two-step off go by themselves, through `editAccount`.) Choosing Contributor and then switching Delete on reads "Contributor, changed". A
  row reads "Photos, House · signed in Dec 20". An unknown level opens read-only with "Change this account in the web app."
- [ ] **Step 2: List and person page** as in mockups 6 and 7, in the order and words of `accounts-page.ts`: role texts, the Admin note, "When what they can do or
  see changes, they sign in again.", and its questions before making an Admin, turning off, signing out, two-step off and deleting. The
  last day is picked in a calendar and sent as the day on it, whatever the time zone. Leaving with unsaved changes asks first.
- [ ] **Step 3: An Admin** sees no Admin role to give, and another Admin's page says "Alex is an Admin. Only the owner can change an Admin's account."
- [ ] **Step 4: Private folders:** with switches the list ends with a row for the setting `homes`, as on the web's Accounts page. (Settings' own list is Task 10's.)
- [ ] **Step 5: Run all; add, change, end and delete a made-up account on the test server; commit.**

### Task 10: Settings in the web's new order (before Task 9)

**Files:** Modify `NASSettingsView.swift`, `SecurityViews.swift`, `MyAccountView.swift`, `RecoveryEmailView.swift`, `SettingsView.swift`,
`SignInPasswordViews.swift`, `Pieces+Files.swift`; test `SettingsFixTests.swift`, `AccountsTests.swift`, `AccountsUITests.swift`

**Produces:** "NAS settings" with switches, the same for the owner and an Admin. Without switches the list, its pages and words stay as they are.

| Heading | Rows |
|---|---|
| on top, without one | Your account |
| Files | Drives & folders, Filing, Photos & media, AI |
| Security | Accounts, Sharing, Activity |
| System | Connections, Backups, Updates |

- [ ] **Step 1: Failing tests:** both lists, for the owner and for an Admin. "Find a setting" finds "password", "two-step" and "passkeys" on Your
  account and not on Activity. Links: `accounts`; `sharing` and `people` (Sharing); `security` (Activity); `password`, `twofa`, `passkeys` (Your account);
  `reset` (the page for the recovery address); `homes`.
- [ ] **Step 2: The list**, with the web's lines (`GROUP_SUB` in `settings.ts`). Sharing holds share links, upload links and phones.
- [ ] **Step 3: Activity:** the owner's has "Signed-in browsers", everyone's, each with whose it is and "Sign out", then "What happened", which opens the log.
  An Admin's is the log itself. No password, reset, two-step sign-in or passkeys there.
- [ ] **Step 4: What that page alone had** is on Your account now: the owner's row for two-step sign-in reads "8 recovery codes left", and the page for the
  recovery address always leads to the email account that sends the codes.
- [ ] **Step 5: Words** that name a place in Settings name the new one.
- [ ] **Step 6: Run all; look at it as the owner and as an Admin, and on 0.26.0; commit.**

### Task 9: Tried as everybody, on both kinds of NAS

**Files:** Modify `OneNASTests/ServerTests.swift`, `ios/PLAN.md`, `CHANGELOG.md`

- [ ] **Step 1: Server tests** that make an Admin, a Contributor, an Editor without Delete, and one kept to `Documents`, then sign in as each. For
  every action in Task 3's table, compare `may` with what the NAS answers for one file in `Documents`, one in the own folder and one
  shared from somebody's private folder: allowed and offered must agree both ways.
- [ ] **Step 2: The same app against 0.26.0** (`git worktree add … v0.26.0`, its own database and port): the older tests pass and no page shows a switch.
- [ ] **Step 3: Update and go back:** signed in on 0.26.0 with backup, an offline file and a signature; start the new server on that database; all three
  are still there, the owner is asked for a name once; back on 0.26.0 the app works by the old rules.
- [ ] **Step 4: Look** at all seven mockup screens in an own simulator, in light, dark and the largest text, on an iPhone 18 Pro and an iPhone Duo.
- [ ] **Step 5:** `PLAN.md` says how it stands (its "The owner can set another account's menu" and sign-in lines), `CHANGELOG.md` gets one line. Run all, commit, and give
  the owner a list of what was tried and what wasn't. Merging into `ios-app` and pushing wait for the owner's yes.
