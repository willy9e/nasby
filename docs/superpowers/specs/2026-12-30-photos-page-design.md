# Photos: timeline, viewer, selecting

Approved by the owner on 30 December 2026 from a clickable mockup. First of the stages that let Nasby take Immich's place.

**Why:** Photos on the web has no viewer for the NAS's own photos, no way to jump to a date and nothing to select with, and each page of the timeline sorts the whole library again.

**Goals**
- A timeline that opens at once with 200,000 photos, and jumps to any month.
- A full-screen viewer with previous and next, zoom, swipe, details and slideshow.
- Selecting in Photos, with what can be done to files elsewhere in Nasby.
- One date taken everywhere: timeline, albums, people, date filters and years in search.
- The same in the iPhone, iPad and Mac apps.

**Not in this one:** favorites, archive, ratings, place names worked out on the NAS, changing a date or place. Their buttons aren't there, not greyed out. Nothing changes in Immich.

**The look**
- One line above the photos: the month being looked at with its count, All / Photos / Videos, size, Select, More. It sticks. While selecting, the same line holds what can be done.
- On this page the box at the top searches photos. There's no second search box.
- Each day's first photo carries its date (and its place, where Immich knows it). No headings per day; one small heading per month.
- Photos keep their shape on a wide screen and are square on a phone.
- Years stand down the right edge; dragging there jumps, with the month in a bubble. On a phone it's a small handle.
- Videos is a filter, not a menu item. Old links to it still work.
- Viewer: dark in both modes. Top: back, date and time; share, details, more. A strip of neighbours at the foot. Details beside it on a wide screen, over the lower part on a phone.

**Approaches to the date**
1. A column, filled in for every file: rewrites every row and its search indexes at the update, an hour on a big NAS. No.
2. Worked out in each request, as now: slow, and slower with each photo. No.
3. **An index on the worked-out date** (chosen): made once at the update, kept right by the database itself, and an older version of Nasby runs on beside it.

**Rules that hold throughout**
- Each new address: `rights.TABLE`, `accounts.scope_sql`, `sensitive.sql`, excluded folders, screenshots. Counts too: a month's number never counts a photo the account can't see.
- Older apps go on asking by page. The apps go on working with a NAS from 0.40.0.
- Nothing hangs: a wait has a limit and then says what's wrong and offers Try again.
