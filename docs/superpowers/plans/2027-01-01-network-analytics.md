# Network analytics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Analytics gets a Network card: what Nasby sends and receives now and in the past, by reason and by place.

**Architecture:** One plain ASGI layer, outermost in `api.py`, adds the size of every request and reply body to in-memory totals keyed by (hour, reason, place). A background task writes them to Postgres every 30 seconds. Two read-only addresses serve the card on the web and in the apps.

**Tech Stack:** Python 3.12, FastAPI/Starlette (plain ASGI), psycopg 3, strict TypeScript without a framework, SwiftUI.

**Spec:** `docs/superpowers/specs/2027-01-01-network-analytics-design.md`

## Global Constraints

- Read `AGENTS.md` first, above all "What must never break" and "If you change this, do that too".
- Nothing but reason, place, hour/day and two numbers is stored or sent: no path, file name, account, device or address.
- Reasons, exactly these keys and labels: `stream` Streaming, `download` Downloads, `upload` Uploads, `share` Shared links, `picture` Pictures and previews, `page` Pages and lists, `cloud` Cloud drives. Places: `home`, `outside`.
- `schema.sql` runs at every start: `CREATE TABLE IF NOT EXISTS` only.
- No `any`, `@ts-ignore`; CSS uses the variables at the top of `app.css`; things to tap are at least 44 px on touch.
- On the owner's Mac server tests run only through the queue (`nas_pytest.py`, see AGENTS.md), never plain `pytest`. No Node: type check with `tscheck.js`, try the page with `build_web.py`.
- Commit as the author of the last commit on `origin/main`. The repository is public: no real names, addresses or files anywhere.
- The apps only show the card when the NAS answers `/api/analytics/network`; an older NAS shows nothing in its place.

## Review Focus

1. A download that's cut off halfway: only the bytes that went are counted (test in Task 2).
2. A reply that's compressed: the compressed size is counted, since that's what went over the network (Task 2).
3. The database is away when the totals are to be written: they're kept and added at the next try, no request fails, nothing is counted twice (Task 1).
4. The hour changes between two writes: each byte lands in the hour it was sent in (Task 1).
5. A range with no readings, and a NAS that started counting an hour ago: the card says when counting began and draws no broken chart (Tasks 3 and 5).

---

### Task 1: Totals and the table (`traffic.py`)

**Files:**
- Create: `app/nasby/traffic.py`
- Modify: `app/nasby/schema.sql` (after `storage_history`)
- Test: `tests/test_traffic.py`

**Interfaces — produces:**
- `REASONS: dict[str, str]` (key → label, in the order of Global Constraints)
- `reason(method: str, path: str) -> str` — from the address alone. `/s/…` and `/u/…` → `share` (wins over all). `/api/play/…` → `stream`. `GET /api/file/{id}`, `/api/albums/{id}/file/{id}`, `/api/items/{id}/versions/{id}/file`, `/api/items/{id}/archive/file`, `/api/locked/file`, `/api/recycle/file`, `/api/move/file`, any path ending `/zip` or `.zip`, `/api/…/export…` → `download`. `/api/fs/upload`, `/api/move/upload`, `/api/send`, `/api/photos/backup…` → `upload`. Paths with a `/thumb` or `/cover` part, `/api/pictures/…` → `picture`. Everything else → `page`. Check the list against every route in `app/nasby/routes/` and `addons/` that sends or takes a file, and add what's missing.
- `place(host: str | None) -> str` — `home` for private, loopback, link-local and Tailscale addresses (reuse the rule in `public.reach`; move it into one shared function rather than copying), `home` for `None` or a Unix socket, else `outside`.
- `add(reason: str, place: str, sent: int = 0, received: int = 0, now: float | None = None) -> None` — thread-safe; also feeds the last-60-seconds window.
- `flush(conn=None) -> int` — writes and empties the totals with `INSERT … ON CONFLICT (hour, reason, place) DO UPDATE SET sent = traffic_hours.sent + EXCLUDED.sent, received = …`. On any database error the totals are put back and 0 is returned.
- `now(seconds: int = 10) -> dict` — `{"sent_per_s": int, "received_per_s": int, "reasons": [key, …]}` (reasons by bytes, largest first, empty when quiet).
- `roll_up(conn) -> None` — hours older than 35 days are added into `traffic_days` and deleted, in one transaction; safe to run twice.
- `report(conn, range: str, tz) -> dict` — see Task 3's reply.

Tables as in the spec: `traffic_hours(hour timestamptz, reason text, place text, sent bigint, received bigint, PK(hour, reason, place))`, `traffic_days(day date, …, PK(day, reason, place))`.

- [ ] **Step 1: failing tests** in `tests/test_traffic.py`:
  - `test_reason_by_address`: a table of (method, path, expected) covering each rule above, `/s/abc/f/12` → `share`, `/api/nothing/known` → `page`.
  - `test_place`: `192.168.1.5`, `127.0.0.1`, `100.100.1.1`, `fe80::1`, `None` → `home`; `8.8.8.8`, `2001:4860::1` → `outside`.
  - `test_flush_adds_up`: two `add`s for one key, `flush`, one more `add`, `flush` → one row with the sum.
  - `test_hour_boundary`: `add(now=…59:59)` and `add(now=…00:01)` → two rows.
  - `test_flush_keeps_totals_when_db_is_away`: flush with a closed connection returns 0; a later flush writes everything once.
  - `test_roll_up_twice`: hours 40 days old become days with the same sums; second run changes nothing; hours 10 days old stay.
  - `test_now_quiet_and_busy`.
- [ ] **Step 2:** run through the queue; expect failures for the missing module.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** run again, plus `mypy` in `app/`; all pass.
- [ ] **Step 5:** commit "Nasby can add up what it sends and receives, by reason, hour and place".

### Task 2: Counting every request (`api.py`)

**Files:**
- Modify: `app/nasby/api.py` (a class `Count` beside `Guard`; `app.add_middleware(Count)` as the very last `add_middleware`, so it's outermost; start and stop of the writer in `lifespan`), `app/nasby/tasks.py` or wherever the worker's daily upkeep lives (call `traffic.roll_up`)
- Test: `tests/test_traffic_count.py`

**Interfaces — consumes** `traffic.reason`, `place`, `add`, `flush`, `roll_up`.

`Count` is plain ASGI. For `http` scopes it wraps `receive` (adds `len(body)` of each `http.request`) and `send` (adds `len(body)` of each `http.response.body`), and calls `traffic.add` as the pieces pass, not at the end, so a stream shows in "now" while it plays and a cut-off download counts what went. The client address is the real one: apply `clients.forwarded`/`clients.real` as `Guard` does. Replies sent with `http.response.pathsend` or the zero-copy extension, if the server uses either, are counted by the file's size minus what didn't go; check which the server uses and cover it with a test. The writer is an asyncio task in `lifespan`: every 30 seconds `await run_in_threadpool(traffic.flush)`, and once more at shutdown. No exception from counting may reach a request.

- [ ] **Step 1: failing tests:**
  - `test_counts_a_download`: `GET /api/file/{id}` of a 100 000-byte file as the owner → after `flush`, `download`/`home` has `sent == 100000` more than before.
  - `test_counts_compressed_size`: a JSON list reply with `Accept-Encoding: gzip` → `sent` equals the length of the raw bytes on the wire, less than the JSON's length.
  - `test_counts_an_upload`: `POST /api/fs/upload` with a 50 000-byte file → `upload` `received >= 50000`.
  - `test_cut_off_download`: drive `Count` directly with an app that sends two 1000-byte pieces and a `send` that raises on the second → `sent == 1000`.
  - `test_share_link_is_share`: a file through `/s/<token>/f/<id>` → `share`.
  - `test_counting_never_breaks_a_request`: `traffic.add` patched to raise → the reply is still 200.
  - `test_range_request`: `Range: bytes=0-999` → `sent == 1000`.
- [ ] **Steps 2–4:** fail, implement, pass; also run `tests/test_analytics.py` and the tests of `delivery` and the shared-links door, which sit next to the new layer.
- [ ] **Step 5:** commit "Every request and reply is counted as it passes".

### Task 3: The two addresses

**Files:**
- Modify: `app/nasby/routes/status.py`, `app/nasby/rights.py` (add `analytics/network` and `analytics/network/now` to the `GET` line that holds `analytics`, same right), `app/nasby/schemas.py`, then run `python app/web/tools/gen_api_types.py`
- Test: `tests/test_traffic_api.py`

**Interfaces — produces:**
- `GET /api/analytics/network?range=day|week|month|year` (anything else → 422) →
  ```
  {"range": "week", "since": "2027-01-01" | null,        # the first day with a reading; null when there's none
   "sent": int, "received": int,
   "reasons": [{"key": "stream", "label": "Streaming", "sent": int, "received": int}, …],   # all seven, fixed order
   "places": {"home": int, "outside": int},               # sent + received
   "points": [{"t": "2027-01-01T14:00:00+01:00", "by": {"stream": int, …}}, …]}            # sent + received; no gaps: a quiet hour or day is there with zeros
  ```
  day → 24 hours, week → 7 days, month → 30 days, year → 12 months, each ending now, in the NAS's time zone (use what Analytics or the weekly email already uses for the time zone). Totals not yet written are included by calling `traffic.flush` first.
- `GET /api/analytics/network/now` → `{"sent_per_s": int, "received_per_s": int, "reasons": ["stream"]}`.
- Schemas `Network`, `NetworkReason`, `NetworkPoint`, `NetworkNow`.

- [ ] **Step 1: failing tests:** the shape above with seeded rows for each range; an empty database gives `since: null`, zeros and gap-free points; a bad range gives 422; owner, Admin, Editor and an account kept to one folder get the same as they get from `/api/analytics` (same status codes), signed-out gets 401; with a locked folder and a private folder present and files downloaded from them, the reply's text contains none of their names (`assert name not in response.text`).
- [ ] **Steps 2–4:** fail, implement, pass, `mypy`, regenerate the types.
- [ ] **Step 5:** commit "Analytics can be asked what went over the network".

### Task 4: Cloud drives

**Files:** Modify `app/nasby/cloud.py`; test in the cloud drives' test file.

After each `rclone copy` run, read the bytes transferred from rclone's closing `Transferred:` line (find the exact wording in rclone's output for the flags already in use; add no new flag unless it's needed) and call `traffic.add("cloud", "outside", received=n)`, then `traffic.flush(conn)` with the worker thread's own connection. No line found → nothing is added and nothing fails.

- [ ] Test `test_cloud_run_is_counted` with a captured rclone output of a known size, and `test_no_stats_line_counts_nothing`; fail, implement, pass; commit "What a cloud drive brings in is counted".

### Task 5: The card on the web

**Files:** Modify `app/web/src/analytics.ts`, `app/nasby/static/app.css`, `app/nasby/prefs.py` only if the hidden parts are listed there (then `gen_prefs.py`), `CHANGELOG.md` (under `## Unreleased`, New), `README.md` where it describes Analytics.

One card, first in the grid, made with `vizCard` so it has the table button:
- Head: "Network"; under it `↓ 1.2 MB/s ↑ 38.4 MB/s · Streaming`, or "Quiet" when both are 0. Small icons, not arrows typed as text, from the icon set already in use.
- Day, Week, Month, Year as the segmented control other pages use; the choice is kept in the interface options only if neighbouring cards keep theirs.
- "Sent" and "Received" with `fmtBytes`.
- A stacked column chart by reason with a legend (a square, label, total); reasons with nothing in the range are left out of the legend. Build it beside `columns()`; each column has a `data-tip` as the others do. Colours: new variables at the top of `app.css` for the seven reasons, light and dark, that read well next to the "What's using the space" colours.
- One bar: "At home" against "Outside" with their totals.
- Foot, muted: "Counts what Nasby itself sends and receives since <date>. Updates, and a connected AI or email service, aren't counted."
- Nothing yet: "Builds up from now: Nasby started counting today."
- `/api/analytics/network/now` every 5 seconds only while the card is on screen and the tab is in front; stop when the page is left. A failed call changes the line to "—" and tries again; it never toasts.
- Hidden with the part name `network`, as the other cards.
- If the first call is refused or the NAS is away, the card says why in one line; the rest of Analytics still shows.

- [ ] Build it; type check against `main`; build the page with `build_web.py` and look at it with `ios/dev/test_server.py`'s made-up files after downloading, streaming and uploading something: light and dark, desktop and phone width, empty and filled. Commit "Analytics shows what Nasby sends and receives".

### Task 6: The card in the apps

**Files:** Modify `ios/Shared/API/NasbyClient+Insight.swift` (`Insight.Network`, `Insight.NetworkNow`, `func network(range:)`, `func networkNow()`), `ios/Nasby/Screens/AnalyticsView.swift`, the Mac's Analytics in `ios/NasbyMac/` (it follows the web's card and sizes); tests in `ios/NasbyTests/` (decoding both replies; an older NAS that answers 404 → the card is absent).

Same content and words as the web card. On the Duo it follows the Duo rules in AGENTS.md. Use Swift Charts if Analytics already does; otherwise what it uses.

- [ ] Tests first, then build; run `-only-testing:NasbyTests` and `NasbyMacTests` on a simulator no other session uses; look at it on iPhone 18 Pro Max, iPhone Duo folded and open, iPad Pro 13-inch and mini, and the Mac, light and dark. Commit "The apps show what Nasby sends and receives".

### Task 7: Ship

- [ ] Try to break it: as an Editor and as an account kept to one folder, read both addresses and look for any name; hammer `/api/analytics/network/now`; compare a big download's time with and without the layer (curl, three runs each) and note the numbers in the pull request.
- [ ] Follow "Shipping" in AGENTS.md: fetch, pick the number (a new feature raises the middle one), `scripts/release.sh`, wait for every check, merge, wait for the tag.
