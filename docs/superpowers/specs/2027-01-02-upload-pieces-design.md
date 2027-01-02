# Uploads in pieces, with progress

Approved by the owner on 2 January 2027.

## Why

A 14 GB film uploaded in Browse through a Cloudflare tunnel was turned away: the tunnel takes 100 MB a request, and an
upload is one request. A connection that breaks after an hour also means starting over. And while a file goes up the page
shows one line, "Uploading 1 of 1: name", with nothing about how far it is.

## What changes for the person

- A file over 64 MB goes up in pieces of 64 MB, on every route: at home, over Tailscale, through a tunnel. Smaller files
  go as before, in one request.
- A piece that fails is tried again (three times, a few seconds apart). If it still fails the closing line says why.
  The same file dropped into the same folder again within a week goes on where it stopped.
- Progress: how much of how much, speed, time left, a way to stop.
  - On Browse: a card where the line is now (look A).
  - On any other page: in the sidebar's status card, where "Nothing running" stands (look B); a press opens Browse.
  - At phone width the sidebar is hidden, so the card (A) stays on every page. (Builder's call.)
  - Speed and time left are an average of the last seconds, and only shown once there's enough to go by.
  - With no answer: "Waiting for the connection…", and it goes on by itself.
  - Stop (✕) asks once, then takes away the half that arrived.
  - Closing the tab in the middle: the browser asks first.
- The page behind a "Get files" link sends pieces the same way and shows speed and time left under its bar.
- The iPhone, iPad and Mac apps follow in a pull request of their own, for a NAS with this version or later.

## Rules that stay

- Never overwrites: a taken name gets (2). 20 GB a file at most. A link's room and number of files count as before.
- The half waits under a hidden name (`.nasby-upload-…`) in the folder it's for, so no list, scan, copy or archive has it.
- Every request is judged afresh: the account's right to add there, locks, folders it's kept to, the drive being there.
  A piece for an upload that isn't this account's (or this link's) is answered like one that doesn't exist.
- A half nobody sent a piece of for a week is cleared, with its row. Not while its drive is away or its folder is locked.
- The hidden half is not put into the Trash as "unfinished" while its upload waits (files.clear_unfinished).

## Approaches

1. **Like the phone's photo backup** (chosen): a row per upload, pieces written at their place into one hidden file,
   the last one gives it its name. Nasby does this once already; nothing new to install.
2. A ready-made resumable-upload protocol (tus): a new dependency on the server and the page for the same thing.
3. Only the clearer message (0.58.3): honest, but a film still can't be uploaded away from home.

## The NAS

New module `app/nasby/upload_pieces.py`, its table in `schema.sql`:

```
upload_sends: id TEXT PK (random, in the address) · who TEXT ('owner' | 'user:<id>' | 'link:<id>') · link_id BIGINT NULL
  · sender TEXT (the name typed on a link's page) · folder TEXT · name TEXT · size BIGINT · modified BIGINT (the sender's
  own stamp for the file, ms) · tmp TEXT NULL · got INTEGER[] · state TEXT (open | done) · path TEXT NULL · item_id BIGINT NULL
  · at TIMESTAMPTZ (when the last piece came)
```

Signed in (all in `rights.TABLE`):

- `POST /api/fs/upload/pieces` `{path, name, size, modified}` → `{id, piece, left: [n, …]}`. The checks of
  `files.upload` before anything is written, plus size (1 … 20 GB) and room on the disk. An open upload of the same
  account, folder, name, size and stamp is answered again (that's how it goes on).
- `PUT /api/fs/upload/pieces/{id}/{n}`, the piece as the body, exactly its length → `{done: false, left: k}`, or with the
  last one what `POST /api/fs/upload` answers plus `done: true`. A piece that's there already is heard out and not written.
- `DELETE /api/fs/upload/pieces/{id}` → the half and the row go.

Behind a link (and through the links-only door): `POST /u/{token}/pieces` `{name, who, size, modified}`,
`PUT /u/{token}/pieces/{id}/{n}`, `DELETE /u/{token}/pieces/{id}`. The link's checks of `uploads.receive`; room is
looked at when it starts and counted, in one step, when the file gets its name.

The last piece: under a lock on the row, the file gets its folder's owner, is placed with `organize.place` (as
`files.upload` and `uploads.receive` do, Live Photo spot and all), indexed, noted in `file_events`, logged, and the row
is `done`. Two last pieces at once place it once. A hidden half that's gone (Nasby stopped between placing and writing
it down, or somebody deleted it) starts that upload from nothing.

## The page

- `app/web/src/upload.ts` (new): sends one file, whole or in pieces, and reports bytes as they go (XMLHttpRequest for
  progress), with the retries. `browse.ts` keeps `uploadFiles`, which draws with it.
- The card and the sidebar line read one state; `app.css` gets their rules from the variables at its top.
- `drop.js` sends pieces the same way.

## Left to the builder

Names inside the modules, the exact retry waits, how the average is taken, wording of refusals in the house style
("That piece has to be N bytes").
