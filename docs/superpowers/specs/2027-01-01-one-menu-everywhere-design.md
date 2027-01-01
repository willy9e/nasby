# One menu everywhere: design

2027-01-01. Based on `origin/main` after 0.52.0. Approved by the owner on 1 January 2027: "All five steps as shown,
each its own release, starting with the words".

## Why

The side menu and Settings have the same groups, names and order on the web, iPhone, iPad and Mac. Below them
things drifted: a file offers a different list depending on where it's met, the same action has up to three
names, selecting looks different on every page, and the button for a page's options has four forms.

**Not part of this:** new features, the side menu's order, Settings' sections.
**It has failed if** an action can no longer be reached, a menu someone arranged is rearranged, an old address
breaks, or an account sees an action it may not use.

## 1 · One name per thing

| Today | Becomes | Note |
|---|---|---|
| Delete, Trash (for what goes to the Trash) | Move to Trash | "Delete for good" stays for what can't come back; "Delete album", "Delete playlist" and records in add-ons are deleted, so they say Delete |
| Move, Move to | Move to… | |
| Share, Share a link (a link anyone can open) | Share a link… | |
| Share, Share folder, Share… (with accounts) | Share with people… | |
| Offline, On this iPhone, On this Mac (the page) | Offline | "Keep offline" stays the action |
| What changed, Activity (the page of changes on the NAS) | What changed | Settings' "Activity" keeps its name |
| History (Review's tab and its page in the apps) | Decisions | Files' History keeps its name |
| Files (Browse's title) | Browse | |
| Stop selecting, Done selecting | Done | |
| Add-ons (NAS settings in the apps) | Manage add-ons | The menu's name; "Add-ons" is its heading |
| Save, Cancel (add-on forms) | Cancel, Save | As in every dialog |
| Remove, × (a record in an add-on) | Delete | At the far left of its form |

Saved names underneath (addresses, page ids, settings) don't change.

## 2 · A file's menu

One list in one order, wherever a file appears: three dots and right-click on the web and the Mac, a hold on the
iPhone and iPad; the same list in a file's details and in the photo viewer.

    Select
    ---
    Share a link…
    Download            ("Share or save a copy" on the iPhone and iPad)
    Add to album        (pictures and videos)
    Keep offline
    ---
    Rename
    Move to…
    Edit details
    Show in folder      (not in Browse)
    ---
    Move to Trash       (red, last)

A folder: Share a link…, Share with people… | Rename, Move to…, Lock folder…, Ask about it | Move to Trash.
What a page has beyond this (Archive, Use as cover, Favorite, PDF tools, add-on errands, Open in Immich) sits in
the group it belongs to; lines that don't apply or that the account may not use are left out, never reordered.

## 3 · Several selected

One bar in Browse, Search, Photos and albums, on the web and in the apps: count, Move, Album, Offline, Share,
Trash, More, Done. More holds the rest (tags, category, rename, combine; for photos date, place, stars).

## 4 · A page's top line

Browse's line on every page and add-on page: name as in the menu, count, sort; at the right the view switch,
three dots for the page's options, and at most one button with a word. No second search field: the one at the
top searches the page that's open. Less-used buttons go into the three dots.

## 5 · The Mac's gaps

The account button opens the web's menu; the search field is always there; Rename, Move to Trash, Open and
Quick Look in the menu bar work on every page with files; the extra Videos row goes.

## Approaches

1. **One shared list per kind of thing, built once per platform (picked).** The web's photo viewer already has a
   list of [action, icon, label, allowed]; the apps' photo menu is already one builder. Both are widened to files.
2. **Only rename.** Cheapest, but the lists keep drifting apart with every feature.
3. **A menu defined by the server and drawn by each platform.** One source, but a new reply, and older apps and
   NASes would each need a fallback.

## Building it

Five pull requests in the order above, each released by itself. Each is tried as the owner, an Admin, an Editor
and an account kept to one folder, with a locked folder present, and looked at in light and dark, desktop and
phone width; the apps on the iPhone 18 Pro Max, the iPhone Duo, the iPad and the Mac.
