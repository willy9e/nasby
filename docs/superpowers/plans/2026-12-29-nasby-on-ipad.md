# Nasby on the iPad

**Goal:** the iPhone app, the same app, also as a real iPad app: full screen, every way of holding it, in a window beside
another app. Same pages, same look, same tabs. Nothing new is added.

**How:** one app for iPhone and iPad, not a second one. The layout already goes by how wide a page is and not by which
device it is, so an iPad gets the open iPhone Duo's layout with more columns. That was tried first, on an iPad Pro 13-inch
in the simulator: Home, Browse, a file beside its folder, Photos, Movies & books, Search, Menu, Settings and the share
sheet all come up right. What's below is what was wrong there.

**Not chosen:** an app of its own for the iPad (two to keep alike, and two to install), and a sidebar in place of the
tabs (another look than the iPhone's; it was asked for "the exact same way").

**What counts:** iPad Pro 13-inch and iPad mini, the largest and the smallest, upright and on their side.

## What to change

1. **Build for both.** `TARGETED_DEVICE_FAMILY = 1,2` in `Config/Base.xcconfig`, and all four orientations for the iPad in
   `dev/make_project.py`. Already done in the working copy.
2. **One window.** The app's state is shared (`Space.shared` alone holds one window's width), so a second window of another
   size would spoil the first one's layout. The generated scene manifest says `UIApplicationSupportsMultipleScenes = true`,
   which an iPhone ignores and an iPad doesn't. Write the manifest in `Config/Nasby-Info.plist` with `false`, and take
   `INFOPLIST_KEY_UIApplicationSceneManifest_Generation` out of `make_project.py`. The one window can still be any size.
3. **The whole width.** `1180` is written in seven places as the most a page is wide. On a 13-inch on its side (1376 points)
   that leaves a band at both sides while the bar above runs to the edge. One constant, `Space.widest` (1400), in all of
   them: `Theme.swift` `pageWidth`, `BrowseView` (three), `SearchView` (two), `Pieces+Upkeep`. The narrower ones that are
   there for reading (420 to 820) stay.
4. **Search before a search.** "File type" takes two columns and leaves the rest of the row empty where nothing stands
   beside it. It takes all the columns that the cards beside it (recent, saved) leave, and never fewer than two.
5. **The iPad is called an iPad.** About 90 texts say "this iPhone". One name for the device in the hand, in `Shared/` so
   that the extensions have it too: `ThisDevice.name`, "iPad" or "iPhone", readable from any thread (from `hw.machine`; in
   the simulator from `SIMULATOR_MODEL_IDENTIFIER`), never used for layout.
   - Where a text means the device in the hand, it uses the name: "On this iPad", "Keep on this iPad", "This iPad can't
     play this file".
   - Where it means any iPhone, it stays: sending from a phone, a phone's backups, "A browser on an iPhone".
   - Where it means the app ("The iPhone app has its own"), it says "This app has its own".
   - The picture beside "App" in Settings is an iPad there.
   - The app tells the NAS `Nasby-iOS/<version> (iPad)` on an iPad, and the list of sign-ins says "Nasby on an iPad" with
     an iPad's picture. On an iPhone it stays as it is, and servers know both (`clients.py` reads only the front of it).
6. **Tests.** New ones for 2 to 5, each failing without its change: the built app's Info.plist (both devices, four
   orientations, one window), the most a page is wide, how many columns "File type" takes, the device's name, the list of
   sign-ins. Tests that compare with "this iPhone" compare with the device's name. No test has an iPhone's width built in.
7. **Words elsewhere.** A paragraph "The iPad" in `ios/PLAN.md` and its title; a line under `## Unreleased` in
   `CHANGELOG.md`: "The iPhone app is an iPad app too: ...".

## Looked at before it's finished

On both iPads, upright and on their side, dark and light: every tab, Menu, Settings and one page inside it, a folder with a
file open, the menu on holding a file, a question before something is deleted, the share sheet, a photo full screen, a film,
music with its player open, a PDF's pages, a book, a page of the web app. Then in a narrow and a middling window, with the
window's own buttons in the corner. Then Home, Browse and Settings once more on the iPhone 18 Pro Max and the iPhone Duo,
which must look as before.
