# Photos page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** the timeline, viewer and selecting of the approved mockup, on the web and in the apps.
**Architecture:** the server gives counts per month and a month's photos by position (not by page number), backed by an index on the date taken. The web lays out months from the counts and loads the ones near the screen. The viewer is a module of its own that knows only a list of shots. The apps use the same two addresses.
**Tech Stack:** FastAPI, psycopg, Postgres 16; strict TypeScript without a framework; SwiftUI (iOS 18, macOS 15).
**Spec:** `docs/superpowers/specs/2026-12-30-photos-page-design.md`

## Global Constraints
- AGENTS.md, all of it: "What must never break", the look, the way of testing on the owner's Mac.
- No `any`, `@ts-ignore`, `@ts-nocheck`. Type and corner variables from `app.css`. Tap targets at least 44 px on touch.
- Favorites, archive, rating and editing of date or place are NOT shown.
- Words: "Photos", "Select", "Details", "Slideshow", "Move to Trash". Never "asset".

## The addresses (Task 1 makes them; 2, 3 and 4 use them)
`kind` = `photos` | `videos` | empty, as today. `after` is opaque: send back what came.

| Address | Reply |
|---|---|
| `GET /api/photos/nas/months?kind=&screenshots=1&exclude=` | `{"months": [{"month": "2026-12", "n": 214}, …]}` newest first |
| `GET /api/photos/nas?month=2026-12&after=&kind=&screenshots=&exclude=` | `{"items": [NasPhoto…], "next": null, "after": "…" or null}`; `after` null: the month is complete |
| `GET /api/photos/timeline/months?kind=` (Immich) | `{"enabled": true, "months": […], "error"?: "…"}` |
| `GET /api/photos/timeline?month=2026-12&after=&kind=` (Immich) | `{"enabled": true, "items": [Photo…], "next": null, "after": …, "error"?}` |

`NasPhoto` gains `ratio` (width ÷ height as shown, or null) and `length` ("0:34", or null). `Photo` gains `ratio`. Without `month` both work by `page` as before.

## Review Focus
1. A photo whose camera clock was never set, or that has no date: under its file's date, and never an error for the page.
2. An account kept to one folder, a locked folder, a sensitive photo with "hide": not in a month's count either.
3. Thousands of photos in one month, or with the same second: none twice, none missing across `after`.
4. A photo trashed or added while the page is open: counts and grid go on working.
5. A MOV or MP4 the browser can't play (HEVC): the viewer turns to the converting player, not a black box.

### Task 1: Date taken, months, position (server) — Opus
**Files:** `schema.sql`, `routes/common.py`, `routes/photos.py`, `routes/search.py`, `albums.py`, `faces.py`, `connectors/immich.py`, `schemas.py`, `rights.py`, `tests/test_photo_months.py`, `tests/bench.py`, `tests/conftest.py`; then `gen_api_types.py`.
- `camera_moment(meta jsonb) → text` and `photo_taken(meta jsonb, mtime timestamptz) → timestamp` in the database, both IMMUTABLE; `_camera_sql` and `_taken_sql` call them. Partial index `items_taken_idx (photo_taken(meta, mtime) DESC, id DESC) WHERE kind IN ('image','video')`.
- Albums, people, picture search by ending, and search's date filters and years use it for pictures and videos; other files keep the file's date.
- Tests: the addresses above; the five lines of Review Focus 1–4; months add up to what the timeline lists; old `page` calls answer as before.
- Measure with 200,000 photos before and after; the numbers go in the pull request.

### Task 2: Web timeline and selecting — Sonnet
**Files:** create `app/web/src/timeline.ts`, `app/web/src/shots.ts`; modify `photos.ts`, `router.ts`, `app.css`, `prefs.ts`, settings for `media_tabs`.
### Task 3: Web viewer — Sonnet
**Files:** create `app/web/src/viewer.ts`; modify `albums.ts`, `people.ts`, `map.ts`, `photos.ts` (the old `lightbox` goes).
**Interface between 2 and 3:** `shots.ts`
```ts
export interface Shot { key: string; home: "nas" | "immich"; id: string; name: string; taken: string | null; video: boolean; length: string | null;
  ratio: number | null; live: string | null /* address of the motion */; sensitive: boolean; path: string | null; place: string | null; photo: Photo | null }
export function openViewer(o: { shots: () => Shot[]; at: string; more?: () => Promise<boolean>; closed?: (key: string) => void; gone?: (key: string) => void }): void   // viewer.ts
```
### Task 4: Apps — Sonnet
**Files:** `ios/Nasby/Screens/PhotosView.swift`, `ios/Shared/API/NasbyClient+Photos.swift`, `ios/Shared/API/` models, thumbnails, new parts, tests.
- Months and position when the NAS has them (404: as today). Date on each day's first photo. Handle at the right edge to jump by month. The original when zoomed in. Thumbnails kept on the device, per account, gone at sign-out.
### Task 5: Everything together — Opus
Run it with made-up files, as owner, Admin, Editor and an account kept to one folder, with a locked folder and a sensitive photo. Look at light, dark, desktop, phone, iPhone, Duo, iPad, Mac. README, changelog, release.
