# Tidier menus: design

2026-12-25. Based on the web app at v0.26.0 (`origin/main`) and the iPhone app on `ios-app`.
The layout was agreed in conversation; this document is waiting for approval.

## Why

The menus grew one feature at a time. Organize became a catch-all, add-on setup pages sit among everyday
pages, some items repeat their heading's name, and related pages are apart. The aim is a menu that is quick
to read and stays the same shape as add-ons are added.

**Not part of this:** new features, a new look, or changes to what each page does.
**It has failed if** a page can no longer be reached, a menu someone arranged is rearranged, or an old link breaks.

## Side menu

| Heading | Items | Tabs inside |
|---|---|---|
| (none) | Home, Ask, Coming up, Review | Review: Review, Rules, Automations |
| Files | Browse, Scan, Clean up, History | Browse: Browse, Shared, Offline. Clean up: Duplicates, Similar photos, Free up space, Trash, Recycle bin. History: History, What changed |
| Media | Photos, Music, Movies & books | Photos: Photos, Videos, Map, People, Albums |
| Add-ons | each add-on's pages, then Manage add-ons | |
| (none, last) | System | Status, Tasks, Apps, Analytics |

- **Search** leaves the side menu, because the search box is on every page. It stays on the phone's tab bar.
- **AI** and **Remote access** leave the menu and open from Settings. Their pages and addresses stay the same.
- **Library** is shown as "Movies & books". It still holds TV and audiobooks.
- **Saved searches** only shows when there are some.
- **Ask** and **AI** get different icons.
- **Import** stays a button in Browse.
- Each account sees only what it can open today. Recycle bin, Free up space and What changed stay the owner's.

## Settings

| Heading | Section | What's in it |
|---|---|---|
| You | Personalize | Appearance, Everywhere, Menu, Pages |
| Files | Drives & folders | Volumes and folders; names to skip; how often to look and how many files to read at once; the document reader; emptying the Trash |
| | Filing | About you, categories, how sure to be, tidy names, a link to Review › Rules |
| | Photos & media | Immich, photos and videos, photo folders, words in photos, music, movies & books |
| | AI | Smart features, faces, the nudity check, and the AI add-on's page (or "Add it") |
| Access | Connections | Inbox & email, alerts, calendars and other apps, cloud drives, Remote access (or "Add it") |
| | People & sharing | As now |
| | Security | As now |
| System | Backups | As now |
| | Updates | As now |

Old addresses such as `#/settings/general` and `#/settings/rules` open the section that now has those settings.
Text that sends people to "Settings → Rules" or "Settings → General" is corrected everywhere, alerts included.

## Phones

- **Web app:** More uses the same headings and lists every visible page that isn't on the tab bar. That brings
  Scan back, and Review when it's taken off the bar. The four usual tabs stay the same.
- **iPhone app:** its Menu page and NAS settings get the same headings, names and places. "Files" becomes
  "Browse". Pages only it lists separately (Storage pools, Activity, Import) stay, under System.
  It must keep working with a NAS that hasn't updated yet.

## Menus people have already changed

- Hidden, moved, reordered and locked-off items stay that way.
- The saved group names (`Main`, `Library`, `Organize`, `System`, `Add-ons`) don't change underneath. Only the
  names on screen and the default places do, so nothing needs converting and older iPhone apps keep working.
- An add-on page someone moved to a group stays there. The default becomes "add-ons together"; an account that
  saved the other choice keeps it. "Back to the usual menu" gives the new layout.
- **One visible exception:** Trash moves from History to Clean up for everyone who keeps those tabs merged.
  Someone who turned off Clean up's merging gets Trash as its own item.
- AI, Remote access and Search leave the menu even if someone had reordered them.

## Approaches

1. **Change the default layout and keep the menu machinery (picked).** Groups, tabs and personal choices already
   exist, so this is mostly new defaults and names. The limit: old group names remain in the saved data.
2. **Only rename and reorder.** Smallest change, but AI, Remote access and the scattered Trash stay as they are.
3. **Sort add-ons by subject** (Taxes under Money, Vehicles under Home). Good with many add-ons, but the menu
   changes shape with each one, and most headings would hold one item.

## Building it

1. **Web app:** a branch from `main`, with its own pull request and a line in the changelog. Merging and
   releasing each need the owner's yes.
2. **iPhone app:** on `ios-app`, after the web app's part is settled.

Checks: every page can be reached from the menu, a tab or Settings, for the owner, editor, viewer and limited
accounts; every old settings address opens the right section; a customized menu looks the same before and after,
apart from the exceptions above; and the result is looked at on desktop, phone width and the iPhone simulator.

Left to the builder: the new AI icon, exact spacing, and how the System item sits above the storage card.
