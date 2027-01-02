# Network analytics: design

## What it's for

Analytics shows what fills the NAS. It says nothing about what Nasby sends and receives. The owner wants to
see how much data Nasby is passing over the network right now, how much it passed before, and why.

## Goals

- **Now:** Nasby's up and down speed, and what causes it.
- **Past:** totals and a chart for the last day, week, month and year.
- **Why:** every byte is filed under a reason.
- **Where:** at home or from outside.

## Not part of this

- The NAS's whole network card, other apps, or file sharing from Finder. Only what Nasby itself sends and receives.
- Which file or which person. No file name, folder, account, device or address is stored. Per-person and
  per-link numbers belong to other pages (shared links get theirs in separate work).
- Traffic before the version that brings this. History starts then.
- What the updater downloads, and what Nasby sends to a connected AI or email service. The card says that
  these aren't counted.

## What would make it a failure

- A count that leaks a name: a reason, a label or a row that tells somebody of a locked or private folder.
- Counting that slows a big download or a stream.
- A table that grows with use instead of with time.

## Approaches

1. **Count at the gate, keep totals (chosen).** One layer in the server measures each reply and upload and adds it
   to a total per reason, hour and place. Small, fast, and holds nothing private. It can't say which file or who.
2. **A line per transfer.** Gives "most downloaded" and per-person figures, but grows fast and every list made
   from it needs the hiding rules for locked and private folders. Not now.
3. **Read the network counters of Nasby's containers.** Exact totals, no reasons. Doesn't do what was asked.

The owner picked 1 on 1 January 2027: "Count totals per reason and hour; no file names or people stored".

## How it works

### Counting

- A plain ASGI layer, the outermost one, so it counts bytes as they leave (after compression) and as they arrive.
  It adds up the body of each request and reply and changes nothing else. Plain ASGI like `Guard`, for the
  same reason: big files must not pass through a queue.
- The reason comes from the address alone, from one table of patterns in the new module `traffic.py`:

  | Reason | What counts |
  |---|---|
  | Streaming | video and music played from Nasby |
  | Downloads | files opened or downloaded, zip downloads |
  | Uploads | files sent to Nasby, from the web and the apps |
  | Shared links | everything through a shared link or an upload link |
  | Pictures and previews | small pictures and previews |
  | Pages and lists | everything else: the page, lists, search |
  | Cloud drives | what rclone brought in, from its own figures |

  A shared link wins over the other reasons. An address no pattern knows is "Pages and lists", so a new route
  is never lost.
  One exception to "the address alone": the players ask for a film or a song by the same address as a download,
  so a file reply that is audio or video and wasn't asked for as a download counts as Streaming.
  What an open page asks by itself is counted in the totals but is no part of the speed shown now.
- The place is "home" or "outside", by the rule `public.reach` already uses for an address (private, loopback,
  link-local and Tailscale are home), applied to the real client behind a proxy as `clients.real` gives it.
- Counts are kept in memory and written every 30 seconds and when the server stops, with one
  `INSERT … ON CONFLICT … DO UPDATE SET sent = sent + …`. A crash loses at most 30 seconds of counting.
  The write runs off the request, so no request waits for the database.
- Cloud drives: the worker adds what each rclone run transferred, as "received", place "outside".
  rclone reports its totals once a minute, so a copy that's cut off can count up to a minute short, and
  cloud drives never show in the speed now (another process).

### Kept

```sql
CREATE TABLE IF NOT EXISTS traffic_hours (
  hour     timestamptz NOT NULL,
  reason   text NOT NULL,
  place    text NOT NULL,          -- 'home' or 'outside'
  sent     bigint NOT NULL DEFAULT 0,
  received bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (hour, reason, place)
);
CREATE TABLE IF NOT EXISTS traffic_days ( day date NOT NULL, … same … , PRIMARY KEY (day, reason, place) );
```

Hours older than 35 days are added into `traffic_days` and deleted, in one transaction, by the daily upkeep.
Days are kept. That's at most 14 rows a day.

### Asking

- `GET /api/analytics/network?range=day|week|month|year`: totals sent and received, per reason, per place, and
  the points for the chart (hours for day and week, days for month and year, in the NAS's time zone).
- `GET /api/analytics/network/now`: the speed over the last few seconds, up and down, and the reasons behind it.
  The page asks every 5 seconds while the card is on screen and the tab is in front, and stops otherwise.
- Both go into `rights.TABLE` beside `/api/analytics`, for the same accounts. There are only totals in them, so
  no filtering by folder is needed. Replies go into `schemas.py`.

### Shown

One card, "Network", in Analytics on the web, and the same in the iPhone, iPad and Mac apps' Analytics, for a
NAS that has it.

- Top line: down and up speed now, and the reason ("Streaming"), or "Quiet" when nothing moves.
- Day, Week, Month, Year. Sent and received totals for the range.
- A stacked column chart by reason, with the table behind the card's table button as the other cards have.
- One bar: at home against outside.
- Empty: "Builds up from now: Nasby started counting on <date>."
- The card can be hidden like the others (`analytics.hidden`, part `network`).

## Left to the builder

- Whether the live figure comes from memory or from a short-lived row, given how many server processes run.
- The exact address patterns per reason, checked against the routes.
- How the chart is drawn, following `columns()` in `analytics.ts`.

## Tests

- A reply of a known size adds exactly that to the right reason, hour and place, also when compressed or cut off.
- Each reason's pattern, a shared link winning, an unknown address.
- Home and outside, directly and behind a proxy.
- The roll-up into days loses nothing and can run twice.
- Owner, Admin, Editor and an account kept to one folder, with a locked folder present: the replies hold
  nothing but reasons, places and numbers.
