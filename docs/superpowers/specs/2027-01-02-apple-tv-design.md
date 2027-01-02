# Nasby on Apple TV: design

## What it's for

The owner wants their movies, photos and music on the big screen: an Apple TV app for watching and listening,
not for managing files. Two cases count. On their own Apple TV they watch as themselves. On a shared one, a
"Streaming" account that they made shows only what they gave it.

## Goals

- **Watch and listen:** movies and shows with resume and subtitles, photos and home videos, music.
- **Accounts come from the NAS.** A TV shows a "who's watching" row of the accounts approved onto it. What an
  account sees on the TV is what the NAS lets that account see. The TV has no permission system of its own.
- **No password on a remote.** A TV is approved from the iPhone app or the web page with a short code. So is
  each account that is added to it.
- **A PIN if the account wants one,** between the "who's watching" row and its things.
- **It says why.** NAS away, NAS too old, account turned off: each has its own words and choices.

## Not part of this

- Anything that changes files: upload, move, rename, trash, share, tags, albums, settings, add-ons, Ask.
- Per-device limits, children's profiles, age ratings. Rights are set on the account, in Accounts, as today.
- Locked folders and sensitive photos. They are never shown on a TV, for any account, the owner included.
- Other TV systems, the App Store, outside testers. TestFlight for the owner only, as with the iPhone app.
- The system screensaver. Apple doesn't let an app supply it; a slideshow runs inside the app instead.

## What would make it a failure

- A TV that nobody approved learns anything: an account name, a count, a file name, whether a folder exists.
- A TV sign-in can do more than watch, on this version or after the NAS went back to an older one.
- A removed TV, a turned-off account or "sign out everywhere" leaves a TV still playing.
- A screen that spins without saying what is wrong.

## Approaches that were considered

1. **A separate account only.** Sign the TV in with a limited account and its password. Nothing new on the
   server, but a password typed with a remote, and no way to be yourself on your own TV without typing yours.
2. **The TV signs in as the owner, with limits kept per device.** Adjustable per TV, but a second permission
   system beside accounts, which has to be checked in every list the way accounts already are.
3. **Accounts from the NAS, approved onto a TV, optional PIN** (chosen by the owner). Rights stay with the
   account, where Nasby already checks them. The new part is only how a TV gets in, and that it may only watch.

A PIN kept only on the TV was ruled out: the hiding would be on the surface.

## How a TV gets in

**Words used below.** A *TV* is one Apple TV that was approved. A *TV account* is one account approved onto one
TV. A *TV sign-in* is what the app holds while somebody is watching.

1. **Finding the NAS.** The TV shows "Approve this Apple TV" and announces itself on the home network. In the
   iPhone app, Settings › Devices › Add an Apple TV lists the TVs it hears and sends the chosen one the NAS's
   address (the one the phone itself uses; Nasby keeps one address) straight over the home network. Nothing goes through a service outside. If the
   phone can't hear the TV, the TV offers "Type the NAS's address" (Apple TV lets the iPhone's keyboard do it).
   *Tried on 2 January 2027 between an iPhone and an Apple TV simulator: the phone hears the TV within a
   tenth of a second and the address arrives. Not yet tried on a real iPhone and Apple TV, where the phone
   asks for leave to use the local network and a router may keep the two apart: the first build for real
   devices tries that, and typing the address stays as the other way.* What the trial settled:
   - The TV announces itself with Bonjour, with a short code in its name that it also shows, so that two
     TVs can be told apart. It announces only while "Approve this Apple TV" is in front, and stops when
     the app leaves the screen: a TV in the background was still heard, and took an address minutes later.
   - The phone counts an address as sent only when the TV has answered, within a time limit. A connection
     alone says nothing.
   - The TV shows the address it received and uses it after one press, and the phone says which address
     the TV should be showing. Anything on the home network could otherwise send a TV a false address.
     A key typed from the TV's screen would close that too, but the design has nothing typed here.
   - A phone that was refused the local network says so, and doesn't say that no TV was found.
2. **Approving the TV.** The TV asks the NAS for a code: six characters, good for 10 minutes, one use. The NAS
   answers any device here, so it answers with a code and nothing else. The owner or an Admin enters the code
   in the app or on the web page (Settings › Devices) and gives the TV a name. The TV, which has been asking
   every few seconds, then receives its own key. Guessing is limited the way wrong passwords are.
3. **Adding an account.** On an approved TV, "Add an account" shows a new code. The person approves it in their
   own app or web page, which adds *their* account. The owner may instead pick any account to add, and an
   Admin any account but the owner's: that is how "Streaming", which has no phone, gets onto a TV.
   Approving from a signed-in app counts as the second step for an account with two-step sign-in.
4. **Who's watching.** The TV asks the NAS, with its key, for its TV accounts: display name, colour, whether a
   PIN is set. Nothing else, and no account that wasn't approved onto this TV.
5. **Opening an account.** The TV sends the account and, if set, the PIN. The NAS answers with a TV sign-in.
   With one account and no PIN the app opens straight into it.
6. **The PIN.** Four to six digits, set or removed on the TV from inside the account, kept per TV account and
   only as a hash, checked by the NAS. Five wrong tries shut that TV account until it is approved from a phone
   or the web again (which also clears the PIN). "Forgotten it?" leads to the same approval.

## What a TV sign-in may do

- Read what its account may see, through the same filters as everywhere else (`accounts.scope_sql`,
  `scope_items`, `visible`, `seen`, `need`).
- Save its place: movie and show progress, seen marks, music position. These are the account's own, so
  Continue watching is the same on the phone.
- Nothing else. Every address is closed to a TV sign-in unless `rights.TABLE` opens it for TVs; a new address
  is closed until somebody opens it. A refused call says "An Apple TV can only watch".
- Locked folders stay shut: a TV sign-in can't unlock one and is told nothing about them (`locked.is_locked`,
  `unsaid`). Sensitive photos are treated as hidden whatever the account's own switch says: in lists, thumbnails,
  files and in an item's details, which today go by the owner's lock only (`sensitive.sql`, `check_item`,
  `check_details`). A photo counts as sensitive only once it was checked or marked by hand; with the AI
  add-on off, nothing is marked by itself, and the TV then shows what the account's folders hold.
- Files reach the TV only through `delivery.file_reply` and `delivery.shown`, like every other client.

**Kept apart from ordinary sessions.** TVs, TV accounts, codes and TV sign-ins have tables of their own. An
older Nasby doesn't know those tables, so after an update that went back, a TV simply can't get in. It must
never be read as a full session. `schema.sql` creates them with statements that can be repeated.

**When access ends.** Removing a TV ends its key and every sign-in on it. Removing one account from a TV ends
that account's sign-ins there. An account that is turned off, expired or deleted, a changed password, and "sign
out everywhere" end that account's TV accounts on every TV. A playing TV notices at its next request and goes
back to "who's watching", or to "Approve this Apple TV" if the TV itself went.

**Where the owner sees it.** Settings › Devices, on the web page and in the iPhone app: each TV with its name,
when it was last used, the accounts on it, and Remove for the TV or for one account. An Admin sees the TVs, but not
whether the owner's account is on one. The activity log notes: TV approved, account
added, TV or account removed, a PIN shut after wrong tries.

**The Streaming account.** Accounts already has the level Viewer and "kept to some folders". Making an account
gains a shortcut, "For a TV": Viewer, choose folders. It still gets a password, as every account does; the TV never asks for it.

## The app

A third app in the same Xcode project, `NasbyTV`, for tvOS 18 and later, added in `ios/dev/make_project.py`.
It uses the shared connection and data code in `ios/Shared/`; what only the TV has lives in `ios/NasbyTV/`.
iPhone and Mac code is not changed for it beyond what sharing needs.

The look is the approved mockup ("Nasby on Apple TV", six screens): dark, Nasby's own colours and type from
`app.css`, name, sections and account on one line, no hero band, focus shown by a light ring. Light mode
follows the Apple TV's setting and is built and looked at too.

**Screens**

- **Approve this Apple TV**, **Who's watching**, **PIN**: as drawn.
- **Home:** Continue watching (movies, shows, home videos), Recently added, then a row of photos from this day
  in earlier years when there are any.
- **Movies:** the Library's movies and shows with posters; a movie's page with Resume, Start over, Subtitles,
  Sound; a show's page with seasons and episodes, the next one first.
- **Player:** Apple's own player for tvOS with Nasby's stream: scrubbing, subtitles, sound tracks, resume.
  It reports progress as the iPhone app does. What the server gains for the iPhone player (frame previews,
  subtitle reading) is used when it has landed, not rebuilt.
- **Photos:** the timeline, albums, people, places as lists of pictures; a picture or home video opens full
  screen; any list can play as a slideshow. Live Photos play.
- **Music:** albums, artists, playlists, recently played; a now-playing screen; play and pause from the remote.
- **Search:** Apple TV's search field, which takes dictation; results grouped as movies, photos, music.
- **Account** (the circle at the right): Switch account, Set or remove PIN, Remove my account from this TV.
- **When something is wrong:** "The NAS isn't answering" (when it last answered; Try now, Change the address,
  Switch account); "This NAS needs Nasby X or later"; "This account was turned off"; "This Apple TV was
  removed". Every wait has a time limit and then these choices.

**Apple TV's home screen.** The top row there can show Continue watching before the app is opened, so before
any PIN. Only a TV account without a PIN feeds it: the one used last. Built last.

**Devices.** Apple TV 4K, looked at in 4K and 1080p in the simulator, light and dark. The owner's real Apple TV
and any upload to Apple need their yes each time.

## Order of work

Each is its own pull request. The server piece is a release with a new middle number; the app works only with
that version or later.

1. Trial: can the iPhone hand the NAS's address to the TV over the home network? Done, see Finding the NAS.
2. Server: TVs, TV accounts, codes, PIN, watch-only sign-ins, Settings › Devices on the web, the "For a TV"
   account shortcut. Tested as the owner, an Admin, an Editor, a Viewer kept to one folder, with a locked
   folder and sensitive photos present, and with attempts to break in (see Testing).
   Released as 0.62.0: the apps offer Apple TVs only to a NAS on that version or later.
3. iPhone app: Settings › Devices with Add an Apple TV.
4. TV app, first part: approve, who's watching, PIN, Home, Movies, player, the "something is wrong" screens.
5. TV app, second part: Photos, Music, Search.
6. Apple TV's home screen row.

## Testing

- **Breaking in, on the server:** an unapproved device asks for accounts, files, counts; codes are guessed,
  reused and used after 10 minutes; a TV key is used after Remove; a TV sign-in calls trash, move, share,
  settings, unlock, upload; a TV sign-in asks for a locked folder's file by its number and for a sensitive
  photo's thumbnail; a Viewer kept to one folder searches for a name outside it; two phones approve the same
  code at once; the NAS restarts between code and approval.
- **Going back:** with TVs set up, start the version before. No TV gets in, nobody has more than before, and
  the newer version starts again afterwards with the TVs still there.
- **The app:** unit tests for the flows' logic beside `NasbyTests`; each screen looked at in the simulator
  against the test server with made-up files, light and dark, 4K and 1080p.

## What an account kept to some folders gets

Today such an account is refused the photo timeline, the map and all of Music, because those work on files
from everywhere (`rights.py`, `accounts.py`). Movies and shows, albums, people and places work for it.
**Decided by the owner, 2 January 2027:** "Streaming" starts with those. Opening the photo timeline and Music
to folder-kept accounts, filtered to their folders, is a later piece of its own. On the TV such an account
sees Movies, and under Photos its albums, people and places; Music and the timeline aren't offered to it.

## Calls made while writing (not the owner's words)

- The owner's own account on a TV sees what the owner sees everywhere, other people's private folders included.
- One address per NAS, as in the iPhone app. No separate away address.
- Photos on the TV include Immich's exactly where the iPhone app's Photos does.
- Books and audiobooks are not on the TV.
- Whether an account is live (turned off, expired, password changed) is checked at every TV request, also for
  changes made while the NAS ran an older version. "Sign out all others" and a password reset end TV accounts.
- Two TVs on one account may play the same movie at once; today a second stream stops the first.
- Starting a stream is open to a TV sign-in, beside saving its place.
- Settings › Devices is a new page on the web and in the iPhone app; adding one's own account to a TV is open
  to every account.

- Owner and Admins may approve a TV. An Admin can't add the owner's account to one, and the list an Admin sees
  doesn't show which TVs the owner's account is on.
- Locked and sensitive things are off every TV, the owner's own included (the owner agreed to this wording on
  the mockup; it is strict on purpose).
- A changed password removes the account from its TVs.
- The PIN is four to six digits; five wrong tries.
- One account with no PIN skips "who's watching".
- The TV app shares the iPhone app's entry at Apple if Apple allows adding tvOS to it; otherwise its own.
  Either way nothing is created at Apple without the owner's yes.
- Dark first; light follows the Apple TV's setting.

## Left to the builder

- The exact addresses and table shapes, following `auth.py` and `phone.py` (keys kept only as hashes).
- How `rights.TABLE` marks an address as open to TVs.
- Which of the existing Library, Photos and Music replies the TV reuses as they are.
