# Phone backup you can rely on: design and plan

> **For agentic workers:** read AGENTS.md whole first, above all "What must never break". Work on one task, in its own worktree.

**Goal:** every photo on the phone arrives on the NAS whole, once, and checked. After a week's trial nobody needs a second backup beside it.
**Approach:** the phone says what it has (content, size, date); the server decides what's missing, where it goes and what it's called; big files go in pieces; a photo appears only when all of its parts are there.
**Considered:** the phone decides by names, as before (can't know what another program copied); iOS's own resumable uploads (need answers uvicorn can't give). Both dropped.

## A photo and its parts
`photo` (or `video`), and any of `motion` (a Live Photo's clip), `raw`, `edit`, `edit_motion`. In one folder, by name:

| Part | Name |
|---|---|
| photo, motion, raw | `IMG_0001.HEIC`, `IMG_0001.MOV`, `IMG_0001.DNG` |
| edit, edit_motion | `IMG_E0001.HEIC`, `IMG_E0001.MOV` (as iPhones name them). Any other name `X`: `X-edited.JPG` |

A number for a taken name goes on all of them: `IMG_0001 (2).HEIC`, `IMG_E0001 (2).HEIC`.

## Addresses (Task 1 makes them, Task 3 uses them)
**`POST /api/photos/backup`**
`{"folder": "Photos", "pattern": "{year}/{year}-{month}", "device": "iPhone", "again": false, "photos": [{"id": "<the phone's>", "taken": "2026-12-24T18:03:11+01:00", "parts": [{"kind": "photo", "name": "IMG_0001.HEIC", "size": 1, "hash": "<extract.file_hash>", "sha256": "<of every byte>"}]}]}`, at most 50 photos.
→ `{"piece": 67108864, "photos": [{"id", "state": "there" | "send" | "later" | "no", "why"?, "send"?, "parts"?: [{"kind", "missing": [0, 1]}]}]}`
- `there`: every part is on the NAS now. `send`: these pieces are missing; asking again about the same photo gives the same `send` and what is still missing, which is how it resumes. `later`: the NAS is still comparing a large file, ask again. `no`: with why (too large, no room).
- `again`: make the folder if it isn't there. Without it a missing or empty folder that photos were sent to is 409, as nothing may be sent again by itself. A 409 to this question has `gone` beside `detail`: true for that folder (the app says it isn't there, and offers to choose one or to send everything again), false for a drive that isn't there just now (the app waits).

**`PUT /api/photos/backup/{send}/{kind}/{n}`**, the piece as the body → `{"left": 3, "done": false}`; the last one `{"left": 0, "done": true, "items": [ids], "path": "…"}`. In any order, two at once, the same twice.
**`DELETE /api/photos/backup/{send}`** gives up on one.

**Pattern:** folders of `{year}`, `{month}`, `{day}`, `{device}` and plain words, by the date as the phone's clock had it. The default is as today. No `..`, no hidden or reserved names, at most 6 deep and 200 letters. A change is for new photos; what's there stays.

## Rules
1. "There" means: listed with the same `hash` and size, still on the disk with the size and date the index has, and for files over 64 MB (whose `hash` is only of samples) the same `sha256`, worked out on the NAS and remembered. A link isn't a copy.
2. It counts only what the account may open, never what's in the Trash, in a locked folder, in somebody else's private folder (also not for an Admin or the owner), put back from off-site, or hidden as sensitive. Such a file is answered exactly as one that isn't there.
3. If the photo itself is there and only other parts are missing, they go beside it under its name when the account may add there; else the whole photo goes to the backup folder.
4. Parts wait in hidden `.nasby-upload-…` files in the folder they're for. When all have arrived and each has the right `sha256`, they get their names together, their folder's owner, and the date taken as the file's date. Halfway through a power cut: carried on or taken back, never half a photo shown.
5. An edit made later goes over the earlier edit through `versions`, so that one stays as an earlier version. The original is never touched.
6. Each piece is asked again who may add where: rights, lock and folder can have changed.
7. Sends nobody added to for 7 days are cleared, with their hidden files; a drive that's away is left alone. Room is checked before, for all that's still open.

## Shown as one (Task 2)
The photo's own row stays the one that's shown, so hearts, albums, people and tags stay with it. New beside `live_id`: `edit_id` (its picture is shown instead) and `parts` (`[{"kind", "id", "name", "size"}]`, in the details only). Hidden wherever a Live Photo's clip is hidden: motion, raw, edit, edit_motion. Browse goes on listing every file.
What is done to a photo is done to its parts: move, rename, Trash, put back, archive, sensitive, albums' downloads. Similar photos and Duplicates never offer a part of a photo against the photo. A RAW alone is a photo as before; an edit without its original is a photo.

## Tasks
1. **Server, sending** (Opus), branch `phone-backup`: `app/nasby/photo_backup.py`, `schema.sql`, `rights.py`, `schemas.py`, generated types, `tests/test_photo_backup.py`.
2. **Server and web, shown as one** (Opus), branch `one-photo`: one place for the rule (`routes/common.py`), everything that uses `_live_pairs`, `_live_halves` and `_clips`, the web's tiles, viewer and details, `tests/test_one_photo.py`.
3. **Apps, engine** (Opus): what belongs to a photo, `hash` in Swift with the same test values as the server's, pieces written while reading, a new list of what's done that notes the edit, asking and resuming. A NAS before this version goes on as today, and isn't offered what it can't do.
4. **Apps, page** (Sonnet): the approved mockup, albums, folder pattern, failures; `edit_id` in Photos.
5. **A week on a real iPhone:** the owner's, with their yes.

## Review focus
1. The answer to the last piece gets lost: asked again it's `there`, and nothing is stored twice.
2. Two phones, both with another `IMG_0001`, sending at the same time.
3. The drive is unplugged, or the folder locked, in the middle of a photo.
4. A photo edited while it's being sent, and one edited again a year later.
5. An account kept to one folder asks for a photo that only somebody else has: it must learn nothing, also not by how long the answer takes in the plain case.
