CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;

CREATE OR REPLACE FUNCTION tags_text(text[]) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT coalesce(array_to_string($1, ' '), '') $$;

CREATE TABLE IF NOT EXISTS items (
    id            BIGSERIAL PRIMARY KEY,
    path          TEXT NOT NULL,                    -- relative to DATA_ROOT (the NAS folder)
    name          TEXT NOT NULL,
    ext           TEXT,
    size          BIGINT,
    mtime         TIMESTAMPTZ,
    hash          TEXT,
    mime          TEXT,
    text_content  TEXT,
    meta          JSONB,
    summary       TEXT,
    category      TEXT,
    tags          TEXT[] NOT NULL DEFAULT '{}',
    embedding     vector({EMBED_DIM}),
    status        TEXT NOT NULL DEFAULT 'new',      -- new | extracted | done | error
    error         TEXT,
    seen_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    tsv tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(name, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(summary, '') || ' ' || tags_text(tags)), 'B') ||
        setweight(to_tsvector('english', left(coalesce(text_content, ''), 200000)), 'C')
    ) STORED,
    UNIQUE (path)
);

CREATE INDEX IF NOT EXISTS items_tsv_idx      ON items USING gin (tsv);
CREATE INDEX IF NOT EXISTS items_status_idx   ON items (status);
CREATE INDEX IF NOT EXISTS items_hash_idx     ON items (hash);
CREATE INDEX IF NOT EXISTS items_category_idx ON items (category);
CREATE INDEX IF NOT EXISTS items_embed_idx    ON items USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS suggestions (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    from_path   TEXT NOT NULL,
    to_path     TEXT NOT NULL,
    reason      TEXT,
    confidence  REAL,
    status      TEXT NOT NULL DEFAULT 'pending',    -- pending | approved | rejected | failed
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ
);
-- What films.py found: "movie" or "show". folder: from_path and to_path are a whole folder's, and item_id is the biggest video in it
ALTER TABLE suggestions ADD COLUMN IF NOT EXISTS folder BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE suggestions ADD COLUMN IF NOT EXISTS found TEXT;
CREATE INDEX IF NOT EXISTS suggestions_status_idx ON suggestions (status);
CREATE INDEX IF NOT EXISTS suggestions_item_idx ON suggestions (item_id);   -- they go with their file into the Trash, and come back with it: for each file of a folder

CREATE TABLE IF NOT EXISTS moves (
    id             BIGSERIAL PRIMARY KEY,
    suggestion_id  BIGINT REFERENCES suggestions(id) ON DELETE SET NULL,
    item_id        BIGINT,
    from_path      TEXT NOT NULL,
    to_path        TEXT NOT NULL,
    moved_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    undone_at      TIMESTAMPTZ
);

ALTER TABLE moves ADD COLUMN IF NOT EXISTS folder BOOLEAN NOT NULL DEFAULT false;   -- a whole folder that was renamed or moved, in Browse or by Review (item_id is empty)
ALTER TABLE moves ADD COLUMN IF NOT EXISTS batch TEXT;   -- one bulk rename's moves share it
CREATE INDEX IF NOT EXISTS moves_to_path_idx ON moves (to_path);   -- has anything been moved here before? (organize.trash_place)
CREATE INDEX IF NOT EXISTS moves_suggestion_idx ON moves (suggestion_id) WHERE suggestion_id IS NOT NULL;   -- the move of a decision: for each one in Review's history

CREATE TABLE IF NOT EXISTS state (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

-- ---- manual edits, kinds, rules, saved searches ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS locked BOOLEAN NOT NULL DEFAULT false;
-- New file types (RAW, 3D, design, …); rebuild 'kind' once if it predates them
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'items' AND column_name = 'kind'
             AND generation_expression NOT LIKE '%.jxl%') THEN   -- marker: the newest list (0.17: AVIF, JPEG XL...)
    ALTER TABLE items DROP COLUMN kind;
  END IF;
END $$;
ALTER TABLE items ADD COLUMN IF NOT EXISTS kind TEXT GENERATED ALWAYS AS (
    CASE
      WHEN ext IN ('.jpg','.jpeg','.jpe','.jfif','.png','.apng','.heic','.heif','.hif','.heics','.avif','.avifs','.jxl','.gif','.webp','.tif','.tiff','.bmp','.dib','.ico','.tga','.qoi','.jp2','.j2k','.svg','.arw','.srf','.sr2','.cr3','.cr2','.crw','.nef','.nrw','.raf','.orf','.ori','.rw2','.raw','.pef','.ptx','.rwl','.dng','.srw','.3fr','.fff','.iiq','.mos','.mef','.x3f','.dcr','.kdc','.dcs','.mrw','.erf','.gpr') THEN 'image'
      WHEN ext IN ('.mp4','.mov','.m4v','.mkv','.avi','.wmv','.webm','.mts','.m2ts','.3gp','.3g2','.mpg','.mpeg','.mpe','.m1v','.m2v','.mpv','.flv','.f4v','.vob','.ogv','.ogm','.mxf','.asf','.divx','.xvid','.dv','.rm','.rmvb','.qt','.mod','.tod','.wtv','.insv','.lrv','.360','.hevc','.h264','.y4m','.avchd') THEN 'video'
      WHEN ext IN ('.mp3','.m4a','.m4b','.flac','.wav','.aac','.ogg','.opus','.wma','.aiff','.alac') THEN 'audio'
      WHEN ext IN ('.3mf','.stl','.obj','.step','.stp','.gcode','.bgcode') THEN 'model3d'
      WHEN ext IN ('.psd','.psb','.ai','.afdesign','.afphoto','.afpub','.sketch') THEN 'design'
      WHEN ext IN ('.epub','.mobi','.azw','.azw3') THEN 'ebook'
      WHEN ext = '.ics' THEN 'calendar'
      WHEN ext = '.vcf' THEN 'contact'
      WHEN ext IN ('.gpx','.kml','.kmz') THEN 'track'
      WHEN ext IN ('.ofx','.qfx','.qbo') THEN 'finance'
      WHEN ext IN ('.mbox','.pst','.ost') THEN 'email'
      WHEN ext = '.xmp' THEN 'sidecar'
      WHEN ext = '.pdf' THEN 'pdf'
      WHEN ext IN ('.doc','.docx','.odt','.rtf','.txt','.md','.pages') THEN 'document'
      WHEN ext IN ('.xls','.xlsx','.xlsm','.csv','.tsv','.ods','.numbers') THEN 'spreadsheet'
      WHEN ext IN ('.ppt','.pptx','.key','.odp') THEN 'presentation'
      WHEN ext IN ('.zip','.rar','.7z','.tar','.gz','.tgz','.bz2','.xz','.dmg','.iso') THEN 'archive'
      WHEN ext IN ('.py','.js','.ts','.json','.yaml','.yml','.html','.css','.sh','.sql','.go','.rs','.java','.c','.cpp','.h','.swift','.toml','.ini') THEN 'code'
      WHEN ext IN ('.eml','.msg') THEN 'email'
      ELSE 'other'
    END) STORED;
CREATE INDEX IF NOT EXISTS items_path_prefix_idx ON items (path text_pattern_ops);
CREATE INDEX IF NOT EXISTS items_mtime_idx ON items (mtime);
CREATE INDEX IF NOT EXISTS items_size_idx ON items (size);
CREATE INDEX IF NOT EXISTS items_kind_idx ON items (kind);
CREATE INDEX IF NOT EXISTS items_tags_idx ON items USING gin (tags);

CREATE TABLE IF NOT EXISTS rules (
    id            BIGSERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    enabled       BOOLEAN NOT NULL DEFAULT true,
    field         TEXT NOT NULL DEFAULT 'any',       -- name | path | text | any
    match_type    TEXT NOT NULL DEFAULT 'contains',  -- contains | regex | ext
    pattern       TEXT NOT NULL,
    set_category  TEXT,
    add_tags      TEXT[] NOT NULL DEFAULT '{}',
    target_folder TEXT,
    priority      INT NOT NULL DEFAULT 100,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS saved_searches (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    params      JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- key details, vision OCR, settings ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS title TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS doc_type TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS correspondent TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS amount NUMERIC(14,2);
ALTER TABLE items ADD COLUMN IF NOT EXISTS doc_date DATE;
ALTER TABLE items ADD COLUMN IF NOT EXISTS expires DATE;
ALTER TABLE items ADD COLUMN IF NOT EXISTS ocr_source TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS vision_requested BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE items ADD COLUMN IF NOT EXISTS meta_tsv tsvector GENERATED ALWAYS AS (
    to_tsvector('english', coalesce(title, '') || ' ' || coalesce(correspondent, '') || ' ' || coalesce(doc_type, ''))
) STORED;
CREATE INDEX IF NOT EXISTS items_meta_tsv_idx ON items USING gin (meta_tsv);
CREATE INDEX IF NOT EXISTS items_expires_idx ON items (expires) WHERE expires IS NOT NULL;
CREATE INDEX IF NOT EXISTS items_doc_type_idx ON items (doc_type);
-- "Missing details", counted for every open page each minute (routes/status.py): without reading the whole table
CREATE INDEX IF NOT EXISTS items_no_doc_type_idx ON items (kind) WHERE status = 'done' AND doc_type IS NULL;
CREATE INDEX IF NOT EXISTS items_correspondent_idx ON items (correspondent);

CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- inbox, email import, searchable PDFs ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS ocr_state TEXT;   -- queued | done | skipped | failed
ALTER TABLE items ADD COLUMN IF NOT EXISTS ocr_error TEXT;
CREATE INDEX IF NOT EXISTS items_ocr_queue_idx ON items (id) WHERE ocr_state = 'queued';

-- Files the intake has already looked at (so failures aren't retried forever)
CREATE TABLE IF NOT EXISTS intake_seen (
    path    TEXT PRIMARY KEY,
    size    BIGINT,
    mtime   DOUBLE PRECISION,
    result  TEXT,
    at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Emails whose attachments were imported
CREATE TABLE IF NOT EXISTS mail_imports (
    message_id  TEXT PRIMARY KEY,
    sender      TEXT,
    subject     TEXT,
    files       JSONB NOT NULL DEFAULT '[]',
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Searchable-PDF conversions (original kept in _originals/)
CREATE TABLE IF NOT EXISTS conversions (
    id        BIGSERIAL PRIMARY KEY,
    item_id   BIGINT,
    path      TEXT NOT NULL,
    original  TEXT NOT NULL,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    restored_at TIMESTAMPTZ
);
ALTER TABLE conversions ADD COLUMN IF NOT EXISTS size BIGINT;     -- of the searchable copy, which another file can take the name of later (NULL: from before this was kept)

-- ---- camera RAW files are photos; retry the ones that failed as "documents", once ----
-- (It used to run on every start, so a RAW file that really can't be read was retried forever.)
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_raw_v07') THEN
    UPDATE items SET status = 'new', error = NULL
     WHERE status = 'error' AND ext IN ('.arw','.srf','.sr2','.cr3','.cr2','.crw','.nef','.nrw','.raf','.orf','.ori','.rw2','.raw','.pef','.ptx','.rwl','.dng','.srw','.3fr','.fff','.iiq','.mos','.mef','.x3f','.dcr','.kdc','.dcs','.mrw','.erf','.gpr');
    INSERT INTO state (key, value) VALUES ('migrated_raw_v07', '1');
  END IF;
END $$;

-- ---- analytics (one row per day: used space on the volume) ----
CREATE TABLE IF NOT EXISTS storage_history (
    day    DATE PRIMARY KEY,
    used   BIGINT NOT NULL,
    total  BIGINT NOT NULL,
    files  BIGINT
);

-- What Nasby itself sent and received (traffic.py): numbers for each reason and place ('home' or 'outside'), by the hour,
-- and by the day once they're old. Nothing of a file, folder, account or address.
CREATE TABLE IF NOT EXISTS traffic_hours (
    hour     TIMESTAMPTZ NOT NULL,
    reason   TEXT NOT NULL,
    place    TEXT NOT NULL,
    sent     BIGINT NOT NULL DEFAULT 0,
    received BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (hour, reason, place)
);
CREATE TABLE IF NOT EXISTS traffic_days (
    day      DATE NOT NULL,
    reason   TEXT NOT NULL,
    place    TEXT NOT NULL,
    sent     BIGINT NOT NULL DEFAULT 0,
    received BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (day, reason, place)
);

-- ---- read files of newly supported types again, once (3D, video, audio, calendar, …) ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_formats_v09') THEN
    UPDATE items SET status = 'new' WHERE status IN ('done', 'extracted', 'error') AND ext IN (
      '.3mf','.stl','.obj','.step','.stp','.gcode','.bgcode','.xmp','.mp4','.mov','.m4v','.mkv','.avi','.wmv','.webm',
      '.mts','.m2ts','.3gp','.mp3','.m4a','.flac','.wav','.aac','.ogg','.opus','.wma','.aiff','.ics','.vcf','.psd','.psb',
      '.afdesign','.afphoto','.afpub','.sketch','.epub','.gpx','.kml','.kmz','.ofx','.qfx','.qbo','.mbox','.pst','.ost');
    INSERT INTO state (key, value) VALUES ('migrated_formats_v09', '1');
  END IF;
END $$;

-- ---- connections ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS transcript_state TEXT;   -- done | skipped | failed
CREATE TABLE IF NOT EXISTS photo_captions (
    asset_id  TEXT PRIMARY KEY,
    caption   TEXT NOT NULL,
    type      TEXT,
    taken     TEXT,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    tsv       tsvector GENERATED ALWAYS AS (to_tsvector('english', caption)) STORED
);
CREATE INDEX IF NOT EXISTS photo_captions_tsv_idx ON photo_captions USING gin (tsv);
-- Those of Immich's photos that couldn't be described when it was their turn: Immich had no preview of one, or the AI
-- no words for it. They're tried again later (media_text.AGAIN), and the others don't wait for them.
CREATE TABLE IF NOT EXISTS photo_captions_aside (
    asset_id  TEXT PRIMARY KEY,
    type      TEXT,
    taken     TEXT,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),       -- when it was set aside
    tried     TIMESTAMPTZ NOT NULL DEFAULT now()        -- when it was last tried
);
CREATE TABLE IF NOT EXISTS notify_log (
    key   TEXT PRIMARY KEY,
    at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- typo-tolerant search (word list) and reading inside zip files ----
CREATE TABLE IF NOT EXISTS search_words (
    word  TEXT PRIMARY KEY,
    ndoc  INT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS search_words_trgm_idx ON search_words USING gin (word gin_trgm_ops);
CREATE INDEX IF NOT EXISTS items_updated_idx ON items (updated_at, id);
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_zip_v011') THEN
    UPDATE items SET status = 'new' WHERE status IN ('done', 'extracted', 'error') AND lower(ext) = '.zip';
    INSERT INTO state (key, value) VALUES ('migrated_zip_v011', '1');
  END IF;
END $$;

-- ---- a password is required; sign-ins are server-side sessions ----
-- Only a SHA-256 of each session token is stored, so a copy of the database can't be used to sign in.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expires_idx ON sessions (expires_at);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS ip TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS agent TEXT;

-- ---- what happened, and from where: sign-ins, downloads, moves, settings (kept a year) ----
CREATE TABLE IF NOT EXISTS activity (
    id      BIGSERIAL PRIMARY KEY,
    at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind    TEXT NOT NULL,          -- signin | signin_failed | signout | security | download | move | delete | settings | system
    detail  TEXT NOT NULL DEFAULT '',
    ip      TEXT,
    agent   TEXT
);
CREATE INDEX IF NOT EXISTS activity_at_idx ON activity (at DESC);

-- ---- music: playlists, and where you stopped in long audio (audiobooks, podcasts) ----
CREATE TABLE IF NOT EXISTS playlists (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id BIGINT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    pos         INT NOT NULL,
    PRIMARY KEY (playlist_id, item_id)
);
CREATE TABLE IF NOT EXISTS play_positions (
    item_id    BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    position   REAL NOT NULL,
    duration   REAL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- audiobooks (.m4b) are audio now: read their tags once ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_m4b_v06') THEN
    UPDATE items SET status = 'new' WHERE ext = '.m4b';
    INSERT INTO state (key, value) VALUES ('migrated_m4b_v06', '1');
  END IF;
END $$;

-- ---- every indexed file is on the NAS: drop the `source` column left from the old
-- paperless connector (it was always 'nas'), and `external_url`, which nothing wrote ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_drop_source_v012') THEN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'items' AND column_name = 'source') THEN
      DELETE FROM items WHERE source <> 'nas';
      ALTER TABLE items DROP CONSTRAINT IF EXISTS items_source_path_key;
      ALTER TABLE items DROP COLUMN source;
    END IF;
    ALTER TABLE items DROP COLUMN IF EXISTS external_url;
    INSERT INTO state (key, value) VALUES ('migrated_drop_source_v012', '1');
  END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS items_path_key ON items (path);

-- ---- every common video format is a video (thumbnails, length, playback); read those once ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_video_exts_v02') THEN
    UPDATE items SET status = 'new', error = NULL
     WHERE ext IN ('.3g2','.mpg','.mpeg','.mpe','.m1v','.m2v','.mpv','.flv','.f4v','.vob','.ogv','.ogm','.mxf','.asf',
                   '.divx','.xvid','.dv','.rm','.rmvb','.qt','.mod','.tod','.wtv','.insv','.lrv','.360','.hevc','.h264',
                   '.y4m','.avchd') AND status IN ('done', 'extracted', 'error');
    INSERT INTO state (key, value) VALUES ('migrated_video_exts_v02', '1');
  END IF;
END $$;

-- ---- 0.8: watched searches, share links, more accounts, passkeys ----
ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS watch BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS watch_last_id BIGINT;

-- Links that open one file or folder without signing in, until they expire or are turned off
CREATE TABLE IF NOT EXISTS shares (
    id          BIGSERIAL PRIMARY KEY,
    token       TEXT NOT NULL UNIQUE,
    path        TEXT NOT NULL,
    is_dir      BOOLEAN NOT NULL DEFAULT false,
    note        TEXT NOT NULL DEFAULT '',
    download    BOOLEAN NOT NULL DEFAULT true,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  TEXT NOT NULL DEFAULT '',
    expires_at  TIMESTAMPTZ,
    revoked_at  TIMESTAMPTZ,
    views       INT NOT NULL DEFAULT 0,
    last_used   TIMESTAMPTZ
);
-- Who used a link (visits.py). downloads is empty for a link from before they were counted: then it isn't known
ALTER TABLE shares ADD COLUMN IF NOT EXISTS downloads INT;
ALTER TABLE shares ADD COLUMN IF NOT EXISTS visitors INT NOT NULL DEFAULT 0;
-- One visit: forgotten after share_visit_days. addr is the front of the address only; visitor tells one from another
CREATE TABLE IF NOT EXISTS share_visits (
    id          BIGSERIAL PRIMARY KEY,
    share_id    BIGINT NOT NULL REFERENCES shares(id) ON DELETE CASCADE,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind        TEXT NOT NULL,                       -- open | download (a preview is only counted: share_days)
    item_id     BIGINT,
    visitor     TEXT NOT NULL DEFAULT '',
    addr        TEXT NOT NULL DEFAULT '',
    country     TEXT NOT NULL DEFAULT '',            -- two letters, '-' your own network, '' not known
    place       TEXT NOT NULL DEFAULT '',            -- the city, when it's looked up (share_place)
    came        TEXT NOT NULL DEFAULT '',
    device      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS share_visits_share ON share_visits (share_id, at);
CREATE INDEX IF NOT EXISTS share_visits_at ON share_visits (at);
CREATE INDEX IF NOT EXISTS share_visits_who ON share_visits (share_id, visitor, kind, at);
-- What a link adds up to, by the day: this stays
CREATE TABLE IF NOT EXISTS share_days (
    share_id    BIGINT NOT NULL REFERENCES shares(id) ON DELETE CASCADE,
    day         DATE NOT NULL,
    opens       INT NOT NULL DEFAULT 0,
    downloads   INT NOT NULL DEFAULT 0,
    previews    INT NOT NULL DEFAULT 0,
    sent        BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (share_id, day)
);

-- People other than the owner (whose password is in settings) who can sign in
CREATE TABLE IF NOT EXISTS users (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    pw_hash     TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'viewer',      -- viewer | editor
    folders     TEXT[] NOT NULL DEFAULT '{}',        -- empty = every folder
    disabled    BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login  TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS users_name_key ON users (lower(name));
-- What counts since 0.28 (rights.py). `role` and `disabled` above are what an older Nasby goes by, kept in step (accounts.reconcile)
ALTER TABLE users ADD COLUMN IF NOT EXISTS display TEXT NOT NULL DEFAULT '';           -- shown for the name one signs in with, when there is one
ALTER TABLE users ADD COLUMN IF NOT EXISTS level TEXT;                                 -- viewer | contributor | editor | admin; NULL: made by an older Nasby
ALTER TABLE users ADD COLUMN IF NOT EXISTS rights TEXT[] NOT NULL DEFAULT '{}';        -- rights.RIGHTS
ALTER TABLE users ADD COLUMN IF NOT EXISTS ends_on DATE;                               -- its last day
ALTER TABLE users ADD COLUMN IF NOT EXISTS turned_off BOOLEAN NOT NULL DEFAULT false;
-- An Admin's two-step sign-in (twofa.py); the owner's is among the settings
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_recovery TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_last BIGINT NOT NULL DEFAULT 0;        -- the last code that was used
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS user_id BIGINT REFERENCES users(id) ON DELETE CASCADE;
ALTER TABLE activity ADD COLUMN IF NOT EXISTS who TEXT NOT NULL DEFAULT '';

-- Passkeys (Face ID, Touch ID, Windows Hello, a security key); only work over https
CREATE TABLE IF NOT EXISTS passkeys (
    id            BIGSERIAL PRIMARY KEY,
    user_id       BIGINT REFERENCES users(id) ON DELETE CASCADE,   -- NULL = the owner
    cred_id       TEXT NOT NULL UNIQUE,
    public_key    TEXT NOT NULL,
    sign_count    BIGINT NOT NULL DEFAULT 0,
    rp_id         TEXT NOT NULL,
    name          TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used     TIMESTAMPTZ
);

-- Sign-in alerts are on by default for installs that chose their alerts before they existed
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_signin_alert_v08') THEN
    UPDATE settings SET value = value || '["signin"]'::jsonb
     WHERE key = 'notify_events' AND jsonb_typeof(value) = 'array' AND NOT value ? 'signin';
    INSERT INTO state (key, value) VALUES ('migrated_signin_alert_v08', '1');
  END IF;
END $$;

-- ---- 0.10: similar photos, locked folders ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS phash BIGINT;     -- what a photo looks like, for near-duplicates
ALTER TABLE items ADD COLUMN IF NOT EXISTS sharp REAL;       -- how sharp it is, to pick the best of a burst
CREATE INDEX IF NOT EXISTS items_phash_idx ON items (phash) WHERE phash IS NOT NULL;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS unlocked_until TIMESTAMPTZ;
ALTER TABLE items ADD COLUMN IF NOT EXISTS px INTEGER;                       -- width × height, for the best of a burst
ALTER TABLE items ADD COLUMN IF NOT EXISTS expiry_checked BOOLEAN NOT NULL DEFAULT false;
-- What the worker's idle rounds ask for (expiry.py): only what's still to be done is in it, so a round with nothing waiting
-- reads one page of it instead of the whole table
CREATE INDEX IF NOT EXISTS items_expiry_todo_idx ON items (id) WHERE expires IS NULL AND NOT expiry_checked AND text_content IS NOT NULL;
-- The same for photos without a fingerprint (similar.py). The endings are similar.EXTS, as a RAW stays without one for
-- ever and would fill it. A change to that list needs this index under a new name
CREATE INDEX IF NOT EXISTS items_phash_todo_idx ON items (id)
    WHERE kind = 'image' AND phash IS NULL AND ext IN ('.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp', '.tif', '.tiff', '.avif', '.jxl', '.jfif');
ALTER TABLE items ADD COLUMN IF NOT EXISTS added_at TIMESTAMPTZ;     -- when Nasby first saw it (NULL for files from before 0.10)
ALTER TABLE items ALTER COLUMN added_at SET DEFAULT now();

-- The bit-rot check: when each file's contents were last confirmed unchanged, and what it found
ALTER TABLE items ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
ALTER TABLE items ADD COLUMN IF NOT EXISTS verify_tried TIMESTAMPTZ;     -- when it last couldn't be checked, or didn't match: it's looked at again a day later
CREATE TABLE IF NOT EXISTS integrity_issues (
    id        BIGSERIAL PRIMARY KEY,
    item_id   BIGINT REFERENCES items(id) ON DELETE CASCADE,       -- none: it's a whole drive that gives nothing back, and path is the folder it shows as
    path      TEXT NOT NULL,
    expected  TEXT NOT NULL,                 -- the checksum from when it was read
    found     TEXT NOT NULL,                 -- the checksum now, with the same size and date ('': it couldn't be read at all)
    size      BIGINT,
    found_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved  TEXT,                          -- 'restored', 'accepted' (you changed it), 'sound' (the check found it as it was again) or 'gone'
    resolved_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS integrity_open_idx ON integrity_issues (item_id) WHERE resolved IS NULL;
-- Problems found before the bit-rot check looked at them again a day later: those files are due now, not at their normal turn.
-- The problem stays open until the file has been read
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_integrity_open') THEN
    UPDATE items SET verified_at = '2000-01-01'
     WHERE verify_tried IS NULL AND id IN (SELECT item_id FROM integrity_issues WHERE resolved IS NULL);
    INSERT INTO state (key, value) VALUES ('migrated_integrity_open', '1');
  END IF;
END $$;

-- Earlier versions of documents (the copies are in .nasby-versions/ on the share, stored once per content)
CREATE TABLE IF NOT EXISTS file_versions (
    id        BIGSERIAL PRIMARY KEY,
    item_id   BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    hash      TEXT NOT NULL,
    size      BIGINT NOT NULL,
    mtime     TIMESTAMPTZ,                  -- the file's date when this version was saved
    saved_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (item_id, hash)
);
CREATE INDEX IF NOT EXISTS file_versions_hash_idx ON file_versions (hash);

-- 0.14: tidy names, file changes, photo text
ALTER TABLE items ADD COLUMN IF NOT EXISTS tidy_checked BOOLEAN NOT NULL DEFAULT false;
-- The same for names still to be looked at (tidy.py). The kinds are tidy.KINDS: the others stay unmarked for ever.
-- A change to that list needs this index under a new name
CREATE INDEX IF NOT EXISTS items_tidy_todo_idx ON items (id)
    WHERE status = 'done' AND NOT tidy_checked AND kind IN ('pdf', 'document', 'spreadsheet', 'presentation', 'image', 'email');
ALTER TABLE items ADD COLUMN IF NOT EXISTS photo_text_checked BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE items ADD COLUMN IF NOT EXISTS changed_at TIMESTAMPTZ;     -- when the scanner last saw its size or date change
CREATE TABLE IF NOT EXISTS file_events (
    id      BIGSERIAL PRIMARY KEY,
    at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind    TEXT NOT NULL,                -- added, changed, deleted, moved
    path    TEXT NOT NULL,
    to_path TEXT,                         -- moved: where it went
    size    BIGINT
);
CREATE INDEX IF NOT EXISTS file_events_at_idx ON file_events (at DESC);
CREATE TABLE IF NOT EXISTS ask_actions (
    id         BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    request    TEXT NOT NULL,
    kind       TEXT NOT NULL,             -- move, tag, category
    target     TEXT NOT NULL,
    items      JSONB NOT NULL,            -- [{id, path, before}] what it changed, to undo
    batch      TEXT,                      -- the moves' batch id
    undone_at  TIMESTAMPTZ
);

-- 0.16: each drive's readings by day (Status → a drive), to see whether they're growing
CREATE TABLE IF NOT EXISTS drive_history (
    key           TEXT NOT NULL,           -- the drive's serial number
    day           DATE NOT NULL,
    temp          INTEGER,
    hours         INTEGER,
    reallocated   BIGINT,
    pending       BIGINT,
    uncorrectable BIGINT,
    wear          INTEGER,
    written       BIGINT,                  -- bytes written over its life
    PRIMARY KEY (key, day)
);

-- 0.17: each account's interface options (prefs.py); who = owner, user:<id>, or lock:user:<id>
-- for what the owner locked on another account
CREATE TABLE IF NOT EXISTS ui_prefs (
    who        TEXT PRIMARY KEY,
    prefs      JSONB NOT NULL DEFAULT '{}',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 0.17: photos and videos with nudity or sexual content (sensitive.py). NULL: not checked yet.
-- sensitive_by: ai, or you (marked by hand, which the AI never overrides); unreadable (it couldn't be looked at);
-- changed (marked, and saved over since: it's asked about again, and stays marked until it has been)
ALTER TABLE items ADD COLUMN IF NOT EXISTS sensitive BOOLEAN;
ALTER TABLE items ADD COLUMN IF NOT EXISTS sensitive_by TEXT;
CREATE INDEX IF NOT EXISTS items_sensitive_idx ON items (id) WHERE sensitive;
CREATE TABLE IF NOT EXISTS immich_sensitive (
    asset_id   TEXT PRIMARY KEY,
    sensitive  BOOLEAN NOT NULL,
    by         TEXT NOT NULL DEFAULT 'ai',      -- ai, or you
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- The pictures that this check couldn't do when it was their turn: the AI failed at one and not at others, or Immich had no
-- preview of one. They're tried again later (sensitive.AGAIN), and the others don't wait for them. One that's set aside has
-- no answer: it isn't checked, and counts as one that's still to be looked at.
CREATE TABLE IF NOT EXISTS sensitive_aside (
    item_id  BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    at       TIMESTAMPTZ NOT NULL DEFAULT now(),        -- when it was set aside
    tried    TIMESTAMPTZ NOT NULL DEFAULT now()         -- when it was last tried
);
CREATE TABLE IF NOT EXISTS immich_sensitive_aside (
    asset_id  TEXT PRIMARY KEY,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    tried     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 0.18: the Home counts read this small index instead of the table (routes/status.py _counts)
CREATE INDEX IF NOT EXISTS items_counts_idx ON items (kind, category, status) INCLUDE (size);
-- 0.18: one folder's files (routes/search.py PARENT), and name/path/title matches while typing
CREATE INDEX IF NOT EXISTS items_parent_idx ON items ((CASE WHEN strpos(path, '/') > 0 THEN regexp_replace(path, '/[^/]*$', '') ELSE '' END));
CREATE INDEX IF NOT EXISTS items_name_trgm_idx ON items USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS items_path_trgm_idx ON items USING gin (path gin_trgm_ops);
CREATE INDEX IF NOT EXISTS items_title_trgm_idx ON items USING gin (title gin_trgm_ops);
-- "newest" and "largest" sort with NULLs last, which the plain indexes can't serve backwards
CREATE INDEX IF NOT EXISTS items_mtime_desc_idx ON items (mtime DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS items_size_desc_idx ON items (size DESC NULLS LAST);
-- 0.18: a counter that moves with every change to items, so totals worked out from the whole
-- library can be kept until it moves (memo.py)
CREATE SEQUENCE IF NOT EXISTS items_changes;
CREATE OR REPLACE FUNCTION items_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM nextval('items_changes'); RETURN NULL; END $$;
DROP TRIGGER IF EXISTS items_changed_trg ON items;
CREATE TRIGGER items_changed_trg AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON items
    FOR EACH STATEMENT EXECUTE FUNCTION items_changed();
CREATE INDEX IF NOT EXISTS items_hash_size_idx ON items (hash) INCLUDE (size) WHERE hash IS NOT NULL AND size > 0;

-- 0.18: People (faces.py): the faces in photos, grouped by person
ALTER TABLE items ADD COLUMN IF NOT EXISTS faces_checked BOOLEAN NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS items_faces_todo_idx ON items (id) WHERE kind = 'image' AND NOT faces_checked;
CREATE TABLE IF NOT EXISTS people (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT,
    hidden      BOOLEAN NOT NULL DEFAULT false,
    cover_face  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS faces (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    box         REAL[] NOT NULL,                  -- x, y, width, height, as fractions of the photo
    score       REAL,
    embedding   vector(128) NOT NULL,
    person_id   BIGINT REFERENCES people(id) ON DELETE SET NULL,
    manual      BOOLEAN NOT NULL DEFAULT false,   -- someone set its person by hand
    rejected    BOOLEAN NOT NULL DEFAULT false    -- not a face, or not anyone to group
);
CREATE INDEX IF NOT EXISTS faces_item_idx ON faces (item_id);
CREATE INDEX IF NOT EXISTS faces_person_idx ON faces (person_id);
CREATE INDEX IF NOT EXISTS faces_embed_idx ON faces USING hnsw (embedding vector_cosine_ops);
-- A face somebody marked by hand. Where none can be made out its numbers are all zero, not empty: a version from
-- before this compares them all the same, and can't with none. before: how a face the detector had was before it was
-- marked, for Undo: {"person", "manual", "rejected", "named": the name the mark gave its unnamed group}.
ALTER TABLE faces ADD COLUMN IF NOT EXISTS by_hand BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE faces ADD COLUMN IF NOT EXISTS before JSONB;
ALTER TABLE people ADD COLUMN IF NOT EXISTS birthday DATE;

-- 0.18: albums (picked or smart) and sharing between accounts (albums.py)
CREATE TABLE IF NOT EXISTS albums (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    owner       TEXT NOT NULL,                    -- owner | user:<id>
    smart       JSONB,                            -- a saved search, for a smart album
    cover       BIGINT,
    others_add  BOOLEAN NOT NULL DEFAULT false,   -- those it's shared with may add to it
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS album_items (
    album_id    BIGINT NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    added_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (album_id, item_id)
);
CREATE INDEX IF NOT EXISTS album_items_item_idx ON album_items (item_id);
CREATE TABLE IF NOT EXISTS album_shares (
    album_id    BIGINT NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (album_id, user_id)
);
CREATE TABLE IF NOT EXISTS folder_shares (
    id          BIGSERIAL PRIMARY KEY,
    path        TEXT NOT NULL,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    from_who    TEXT NOT NULL,                    -- owner | user:<id>
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (path, user_id)
);

-- 0.19: how many each background job finished, by ten minutes (tasks.py)
CREATE TABLE IF NOT EXISTS task_counts (
    key   TEXT NOT NULL,
    slot  TIMESTAMPTZ NOT NULL,
    n     BIGINT NOT NULL,
    at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (key, slot)
);

-- 0.20: photos by what's in them (pictures.py); NULL embedding: it couldn't be read
CREATE TABLE IF NOT EXISTS image_vectors (
    item_id    BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    embedding  vector(512),
    mtime      TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS image_vectors_idx ON image_vectors USING hnsw (embedding vector_cosine_ops);

-- 0.20: links that let someone without an account add files to one folder (uploads.py)
CREATE TABLE IF NOT EXISTS upload_links (
    id          BIGSERIAL PRIMARY KEY,
    token       TEXT NOT NULL UNIQUE,
    folder      TEXT NOT NULL,
    title       TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    ask_name    BOOLEAN NOT NULL DEFAULT true,
    max_bytes   BIGINT NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL,
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at  TIMESTAMPTZ,
    files       INT NOT NULL DEFAULT 0,
    bytes       BIGINT NOT NULL DEFAULT 0,
    last_used   TIMESTAMPTZ
);
-- 0.20: phones and other devices that may send files here (phone.py)
CREATE TABLE IF NOT EXISTS device_keys (
    id          BIGSERIAL PRIMARY KEY,
    who         TEXT NOT NULL,                    -- owner | user:<id>
    name        TEXT NOT NULL,
    folder      TEXT NOT NULL,
    key_hash    TEXT NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used   TIMESTAMPTZ,
    files       INT NOT NULL DEFAULT 0
);
-- What each of them sent within the last day: a second try of the same send, because the answer got lost, is known by it
CREATE TABLE IF NOT EXISTS device_sent (
    device      BIGINT NOT NULL,                  -- of device_keys
    want        TEXT NOT NULL,                    -- where it was to go: its folder, a slash, and the name it was sent with, if any
    size        BIGINT NOT NULL,
    hash        TEXT NOT NULL,                    -- sha256 of every byte
    mtime       BIGINT NOT NULL,                  -- of the file it became, in nanoseconds
    item_id     BIGINT NOT NULL,                  -- that file, wherever it is by now
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS device_sent_idx ON device_sent (device, hash);

-- 0.20: "when this arrives, do that" (automations.py)
CREATE TABLE IF NOT EXISTS automations (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    enabled     BOOLEAN NOT NULL DEFAULT true,
    match       JSONB NOT NULL,                   -- {field, match_type, pattern, folder, category}
    actions     JSONB NOT NULL,                   -- {folder, category, add_tags, remind_before, remind_after, note, notify}
    since       TIMESTAMPTZ NOT NULL DEFAULT now(),   -- files that arrived after this
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS automation_runs (
    automation_id BIGINT NOT NULL REFERENCES automations(id) ON DELETE CASCADE,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    matched     BOOLEAN NOT NULL,
    said        TEXT NOT NULL DEFAULT '',
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (automation_id, item_id)
);
CREATE INDEX IF NOT EXISTS automation_runs_item_idx ON automation_runs (item_id);
CREATE INDEX IF NOT EXISTS automation_runs_at_idx ON automation_runs (automation_id, at DESC) WHERE matched;
CREATE TABLE IF NOT EXISTS reminders (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    text        TEXT NOT NULL DEFAULT '',
    on_date     DATE,                             -- a day, or...
    before_days INT,                              -- ...this many days before the file's end date
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at     TIMESTAMPTZ,
    dismissed   BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS reminders_item_idx ON reminders (item_id);

-- 0.20: the Library (library.py)
CREATE TABLE IF NOT EXISTS library (
    item_id     BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,                    -- movie | episode | book | audiobook
    path        TEXT NOT NULL,                    -- as it was when sorted: a moved file is sorted again
    mtime       TIMESTAMPTZ,
    title       TEXT NOT NULL,
    year        INT,
    series      TEXT,                             -- the show, or the book series
    season      INT,
    episode     NUMERIC,
    author      TEXT,
    grp         TEXT NOT NULL,                    -- the movie, show, book or audiobook this file belongs to
    overview    TEXT,
    genres      TEXT[] NOT NULL DEFAULT '{}',
    rating      REAL,
    duration    REAL,
    cover       TEXT,                             -- a picture beside the file, or a downloaded poster's name
    looked_up   TIMESTAMPTZ,                      -- asked themoviedb.org
    added_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS library_kind_idx ON library (kind, grp);
CREATE TABLE IF NOT EXISTS library_progress (
    who         TEXT NOT NULL,                    -- owner | user:<id>
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    position    REAL NOT NULL DEFAULT 0,          -- seconds, or how far through a book (0 to 1)
    duration    REAL,
    place       TEXT NOT NULL DEFAULT '',         -- a book's chapter or page
    done        BOOLEAN NOT NULL DEFAULT false,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (who, item_id)
);

-- Add-ons were called "extras" in the code until 0.21.0. Their list is copied, not moved, so going
-- back to that version still finds it.
INSERT INTO state (key, value) SELECT 'addons' || substr(key, 7), value FROM state
 WHERE key IN ('extras', 'extras_pending', 'extras_adopted') ON CONFLICT (key) DO NOTHING;

-- 0.23: who read a file ("rules" or "ai"; one read by rules is read again once there's an AI), and photo tags
ALTER TABLE items ADD COLUMN IF NOT EXISTS read_by TEXT;
-- The Map asks for every file with a place: found through this, instead of by reading every file's details
CREATE INDEX IF NOT EXISTS items_geo_idx ON items (id) WHERE meta ? 'geo:lat' AND meta ? 'geo:long';
ALTER TABLE items ADD COLUMN IF NOT EXISTS tries SMALLINT NOT NULL DEFAULT 0;      -- times a failed file was tried again by itself (extract.retry_failed)
ALTER TABLE image_vectors ADD COLUMN IF NOT EXISTS tagged BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE image_vectors ADD COLUMN IF NOT EXISTS paper BOOLEAN;             -- could it be a paper, for the AI to read? (photo_tags.papers) NULL: not looked at
CREATE INDEX IF NOT EXISTS items_read_by_rules ON items (id) WHERE read_by = 'rules';

-- ---- the last warnings from each process, for Download diagnostics (keeplog.py; a few hundred lines) ----
CREATE TABLE IF NOT EXISTS log_lines (
    id    BIGSERIAL PRIMARY KEY,
    at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    proc  TEXT NOT NULL,
    level TEXT NOT NULL,
    name  TEXT NOT NULL,
    text  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS log_lines_proc_idx ON log_lines (proc, id DESC);

-- 0.23.14: PDFs that need a password (pdf_password.py): 'ask', 'skip' or 'open'. NULL: it doesn't need one.
ALTER TABLE items ADD COLUMN IF NOT EXISTS pdf_lock TEXT;
CREATE INDEX IF NOT EXISTS items_pdf_lock_idx ON items (id) WHERE pdf_lock = 'ask';
-- PDFs found locked while being made searchable, before that asked for their password: ask now, once
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'ocr_locked_asked') THEN
    UPDATE items SET pdf_lock = 'ask' WHERE ocr_state = 'failed' AND ocr_error = 'the PDF is password protected' AND pdf_lock IS NULL;
    INSERT INTO state (key, value) VALUES ('ocr_locked_asked', '1') ON CONFLICT DO NOTHING;
  END IF;
END $$;
-- They were errors before ("Command '['pdftoppm', ..."): done once more
UPDATE items SET status = 'extracted', error = NULL, tries = 0 WHERE status = 'error' AND error LIKE 'ai: Command%pdftoppm%';

-- ---- where each person stopped in an audiobook or a long recording (music.py) ----
-- It was one place for the whole household (play_positions). Those are copied, once and to everybody, so that nobody
-- loses theirs; the old table stays as it was, for going back to the version before.
CREATE TABLE IF NOT EXISTS listen_progress (
    who         TEXT NOT NULL,                    -- owner | user:<id>
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    position    REAL NOT NULL,                    -- seconds
    duration    REAL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (who, item_id)
);
CREATE INDEX IF NOT EXISTS listen_progress_item_idx ON listen_progress (item_id);
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_listen_progress') THEN
    INSERT INTO listen_progress (who, item_id, position, duration, updated_at)
      SELECT w.who, p.item_id, p.position, p.duration, p.updated_at FROM play_positions p,
             (SELECT 'owner' AS who UNION ALL SELECT 'user:' || id FROM users) w
      ON CONFLICT (who, item_id) DO NOTHING;
    INSERT INTO state (key, value) VALUES ('migrated_listen_progress', '1');
  END IF;
END $$;

-- ---- which files a watched search has told of (notify.watch_alerts), so that none is told of twice ----
-- Kept for as long as a file has to match. The file comes first in the key: a folder of thousands that goes looks for each.
CREATE TABLE IF NOT EXISTS watch_told (
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    search_id   BIGINT NOT NULL REFERENCES saved_searches(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, search_id)
);

-- ---- a Live Photo's video is as sensitive as its photo (sensitive.py) ----
-- The video is a file with a row of its own (routes/common.py _live_pairs: the short one of the same name beside the
-- photo). Marking the photo left it as it was: in Browse and Search, and playing, also for an account made to hide such
-- pictures. Both are marked now (the video's sensitive_by is 'photo': marked with its photo, and unmarked with it); the
-- videos of the photos marked before are marked here, once. Not one that somebody said something of by itself, and not
-- a film beside its poster.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_live_sensitive') THEN
    UPDATE items v SET sensitive = true, sensitive_by = 'photo'
      FROM (SELECT DISTINCT ON (p.id) m.id
              FROM items p
              CROSS JOIN LATERAL (SELECT left(p.path, length(p.path) - length(p.ext)) AS stem) s
              JOIN items m ON m.path IN (s.stem || '.mov', s.stem || '.MOV', s.stem || '.mp4', s.stem || '.MP4')
             WHERE p.sensitive AND p.ext IN ('.heic', '.heif', '.jpg', '.jpeg', '.avif')
               AND (m.size IS NULL OR m.size < 50000000) AND coalesce(m.meta->>'Length', '0:00') LIKE '0:0%'
             ORDER BY p.id, lower(m.path), m.path) h
     WHERE v.id = h.id AND v.sensitive_by IS DISTINCT FROM 'you';
    INSERT INTO state (key, value) VALUES ('migrated_live_sensitive', '1');
  END IF;
END $$;

-- Up to 0.26.0 only the first 80 letters of where the private folders are to be (homes_folder) were gone by, so that's where they are.
-- By all of it, as now, they'd be somewhere else, and what's in them open to everybody. (A space at its end stays between slashes.)
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_homes_folder') THEN
    UPDATE settings SET value = to_jsonb('/' || left(btrim(btrim(value #>> '{}'), '/'), 80) || '/')
     WHERE key = 'homes_folder' AND length(btrim(btrim(value #>> '{}'), '/')) > 80;
    INSERT INTO state (key, value) VALUES ('migrated_homes_folder', '1');
  END IF;
END $$;

-- Files read at once go by the NAS now (sizing.py) unless somebody chose a number. A 4 from before was the usual one, which
-- Settings saved along with whatever else was changed there. One chosen from here on stays.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_workers_auto') THEN
    DELETE FROM settings WHERE key = 'extract_workers' AND value #>> '{}' = '4';       -- what .env says counts again
    INSERT INTO state (key, value) VALUES ('migrated_workers_auto', '1');
  END IF;
END $$;

-- What Nasby knows about the files in the Trash, kept until they're put back or deleted for good (organize.keep)
CREATE TABLE IF NOT EXISTS trash_kept (
    path     TEXT PRIMARY KEY,                    -- its place in the Trash, or where it's back until its row is in items again
    item_id  BIGINT NOT NULL,                     -- the number it had, and gets back
    item     JSONB NOT NULL,                      -- its row of items
    linked   JSONB NOT NULL DEFAULT '{}',         -- the rows that went with it, by their table: {"faces": [...], "album_items": [...]}
    at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS trash_kept_prefix_idx ON trash_kept (path text_pattern_ops);
CREATE INDEX IF NOT EXISTS trash_kept_out_idx ON trash_kept (path) WHERE NOT starts_with(path, '_to_delete/');
CREATE INDEX IF NOT EXISTS trash_kept_item_idx ON trash_kept (item_id);

-- Where a file was that's gone (in the Trash, deleted, or in a folder that's locked now), for what add-ons made of it: a
-- trip's booking, a recipe. That still points to it by its number, and is for those who could see the file (addon_kit.seen_sql).
-- An add-on's schema says so of its table, whose item_id it is: SELECT keep_where_from('recipes');
CREATE TABLE IF NOT EXISTS gone_files (
    item_id   BIGINT PRIMARY KEY,
    path      TEXT NOT NULL,                      -- its place before it went, not the one in the Trash
    sensitive BOOLEAN NOT NULL DEFAULT false
);
CREATE OR REPLACE FUNCTION items_gone() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF to_regclass(TG_ARGV[0]) IS NOT NULL THEN     -- the add-on may have been removed, with its tables
    EXECUTE format('INSERT INTO gone_files (item_id, path, sensitive)
                      SELECT g.id, g.path, coalesce(g.sensitive, false) FROM gone g WHERE g.id IN (SELECT item_id FROM %I) AND NOT starts_with(g.path, ''_to_delete/'')
                      ON CONFLICT (item_id) DO UPDATE SET path = EXCLUDED.path, sensitive = EXCLUDED.sensitive', TG_ARGV[0]);
  END IF;
  RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION keep_where_from(tab TEXT) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'items'::regclass AND tgname = tab || '_gone_trg') THEN
    RETURN;
  END IF;
  EXECUTE format('CREATE OR REPLACE TRIGGER %I AFTER DELETE ON items REFERENCING OLD TABLE AS gone
                    FOR EACH STATEMENT EXECUTE FUNCTION items_gone(%L)', tab || '_gone_trg', tab);
  -- What went before that is known of what's in the Trash, or was put there by Nasby
  EXECUTE format('INSERT INTO gone_files (item_id, path, sensitive)
                    SELECT DISTINCT ON (r.item_id) r.item_id, w.path, w.sensitive
                    FROM %I r JOIN (SELECT item_id, item->>''path'' AS path, coalesce((item->>''sensitive'')::boolean, false) AS sensitive, 1 AS n, at FROM trash_kept
                                    UNION ALL SELECT item_id, from_path, false, 2, moved_at FROM moves WHERE starts_with(to_path, ''_to_delete/'')) w
                              ON w.item_id = r.item_id
                    WHERE w.path IS NOT NULL AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = r.item_id)
                    ORDER BY r.item_id, w.n, w.at DESC
                    ON CONFLICT (item_id) DO NOTHING', tab);
END $$;

-- And where a sensitive picture was that's gone for good: History and What changed still name it, and an account that's made
-- to hide such pictures isn't told (sensitive.moves_sql). What was known of it goes when the Trash is emptied.
CREATE OR REPLACE FUNCTION sensitive_gone() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO gone_files (item_id, path, sensitive)
    SELECT g.id, g.path, coalesce(g.sensitive, false) FROM gone g
     WHERE (g.sensitive OR EXISTS (SELECT 1 FROM gone_files f WHERE f.item_id = g.id)) AND NOT starts_with(g.path, '_to_delete/')
    ON CONFLICT (item_id) DO UPDATE SET path = EXCLUDED.path, sensitive = EXCLUDED.sensitive;
  RETURN NULL;
END $$;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'items'::regclass AND tgname = 'sensitive_gone_trg') THEN
    CREATE TRIGGER sensitive_gone_trg AFTER DELETE ON items REFERENCING OLD TABLE AS gone
      FOR EACH STATEMENT EXECUTE FUNCTION sensitive_gone();
    INSERT INTO gone_files (item_id, path, sensitive)        -- what's in the Trash already
      SELECT DISTINCT ON (item_id) item_id, item->>'path', true FROM trash_kept
       WHERE (item->>'sensitive')::boolean AND item->>'path' IS NOT NULL ORDER BY item_id, at DESC
      ON CONFLICT (item_id) DO UPDATE SET sensitive = true;
  END IF;
END $$;

-- What an import couldn't bring together. The parts of a Google export can be imported one after another, and the record of
-- when a photo was taken is often in another part than the photo. Kept for the import of that part (importer.py), for a year.
CREATE TABLE IF NOT EXISTS import_left (
    export   TEXT NOT NULL,                       -- which export it's from (importer._which)
    path     TEXT NOT NULL,                       -- the photo's, in the export
    taken    DOUBLE PRECISION,                    -- its record came without it: when it was taken
    dest     TEXT,                                -- it came without a date: where it went, in the month of the export
    given    DOUBLE PRECISION,                    -- and the date it got there
    at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (export, path)
);
CREATE INDEX IF NOT EXISTS import_left_name_idx ON import_left ((regexp_replace(path, '^.*/', ''))) WHERE dest IS NOT NULL;
CREATE INDEX IF NOT EXISTS import_left_place_idx ON import_left (dest) WHERE dest IS NOT NULL;
INSERT INTO state (key, value) VALUES ('import_left_since', now()::text) ON CONFLICT DO NOTHING;     -- what came before that is in none of it

-- 0.23.18: who put a file in an album (empty: the album's owner), so it leaves when they may no longer see it
ALTER TABLE album_items ADD COLUMN IF NOT EXISTS added_by TEXT;

-- 0.23.18: moves being done right now (organize.py): written before a file moves and cleared when it's recorded,
-- so one that a crash cut short can be settled
CREATE TABLE IF NOT EXISTS moving (
    id             SERIAL PRIMARY KEY,
    what           TEXT NOT NULL,        -- how to record it: organize.DID, or 'renamed' (a private folder whose new name has to be said elsewhere too)
    from_path      TEXT NOT NULL,
    to_path        TEXT NOT NULL,
    item_id        BIGINT,
    suggestion_id  BIGINT,
    ref            BIGINT,               -- the move it undoes, or the conversion it takes back
    batch          TEXT,
    target         TEXT,                 -- 'original': where its replacement goes; 'unconvert': that one; 'trash': the file that stays, of two that are the same
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE moving ADD COLUMN IF NOT EXISTS size BIGINT;          -- 'original': of its replacement (NULL: from before this was kept)

-- Files about a package (shipping.py): few, and the Shipping page asks for just those
CREATE INDEX IF NOT EXISTS items_shipping_idx ON items (id) WHERE meta ? 'shipping';

-- Since when the hourly look has found each thing in the Trash there (files._look): what's emptied goes by this. Neither a date
-- on the disk nor a move's row can tell it later on (files._since). Both are seconds, as the disk has them
CREATE TABLE IF NOT EXISTS trash_seen (
    place    BYTEA PRIMARY KEY,               -- where it is: files._place
    changed  DOUBLE PRECISION NOT NULL,       -- the disk's own date of it: with another one it's something else
    since    DOUBLE PRECISION NOT NULL
);

-- The details of a file that somebody set or emptied by hand ('expires', 'amount', 'summary'...): the reading leaves exactly those
-- as they are, and fills the other blanks (reading._read). `locked` says only that something of the file was edited
ALTER TABLE items ADD COLUMN IF NOT EXISTS by_hand TEXT[] NOT NULL DEFAULT '{}';

-- Files that came with the sender's own key (files.upload): the same key again within a day stores nothing
CREATE TABLE IF NOT EXISTS upload_keys (
    who      TEXT NOT NULL,             -- 'owner' or 'user:<id>'
    key      TEXT NOT NULL,
    path     TEXT NOT NULL,
    item_id  BIGINT,
    bytes    BIGINT NOT NULL,
    at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (who, key)
);

-- A number for each folder that goes along when Nasby renames or moves it (folders.py). `ino` tells a folder that was made
-- again by the same name from the one before
CREATE TABLE IF NOT EXISTS folder_numbers (
    id    BIGSERIAL PRIMARY KEY,
    path  TEXT NOT NULL UNIQUE,
    ino   NUMERIC NOT NULL
);

-- ---- notifications in the browser and the app (push.py). A device goes with the session it was registered with, so it
-- gets nothing after a sign-out, a changed role or a removed account ----
CREATE TABLE IF NOT EXISTS push_devices (
    id BIGSERIAL PRIMARY KEY,
    who TEXT NOT NULL,                 -- 'owner' or 'user:<id>'
    kind TEXT NOT NULL,                -- 'web' or 'apns'
    name TEXT NOT NULL DEFAULT '',     -- "Safari on Mac", "iPhone": made by the server from the User-Agent, at most 80 letters
    endpoint TEXT NOT NULL UNIQUE,     -- web: the push service's URL; apns: the device token, hex
    p256dh TEXT, auth TEXT,            -- web: the browser's keys, base64url
    key TEXT,                          -- apns: 32 bytes, base64, AES-256-GCM
    env TEXT,                          -- apns: 'production' or 'sandbox'
    session TEXT NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_ok TIMESTAMPTZ, last_error TEXT
);
CREATE INDEX IF NOT EXISTS push_devices_who ON push_devices (who);
CREATE INDEX IF NOT EXISTS push_devices_session ON push_devices (session);

-- ---- when a photo or video was taken: Photos, albums, People and search go by it, and the index has them in that order ----
-- The moment a camera wrote down, as the index keeps it: "2024-05-01T10:20:00", and only one that there is. A camera whose clock
-- was never set writes zeros, and a file can say a day the calendar hasn't got, like a 30th of February: asked to make a time
-- of such a one, the database gives up the whole page. A year under 1000 is no camera's either. (A video that names no zone
-- can have a space where the T is: formats._clock.)
-- The usual pictures (JPEG, HEIC) have it under the document reader's name for it; RAW pictures and videos, which Nasby reads
-- itself, under its own (raw.py, formats.read_video). No file has both. The reader's is asked first: most photos have that one.
-- To change what either of these two answers, give the index a new name too: it holds what they said when a file was written.
CREATE OR REPLACE FUNCTION camera_moment(meta jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT coalesce(substring($1->>'exif:DateTimeOriginal' FROM '^(?:[1-9]\d{3}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\d|30)|02-(?:0[1-9]|1\d|2[0-8]))|(?:[1-9]\d(?:0[48]|[2468][048]|[13579][26])|(?:[2468][048]|[13579][26])00)-02-29)[T ](?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d'),
                substring($1->>'DateTimeOriginal' FROM '^(?:[1-9]\d{3}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\d|30)|02-(?:0[1-9]|1\d|2[0-8]))|(?:[1-9]\d(?:0[48]|[2468][048]|[13579][26])|(?:[2468][048]|[13579][26])00)-02-29)[T ](?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d')) $$;
-- Without one: the date of its file. (With its schema named: a backup is put back with none to look in)
CREATE OR REPLACE FUNCTION photo_taken(meta jsonb, mtime timestamptz) RETURNS timestamp LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT coalesce(public.camera_moment($1)::timestamp, $2 AT TIME ZONE 'UTC') $$;
CREATE INDEX IF NOT EXISTS items_taken_idx ON items (photo_taken(meta, mtime) DESC NULLS LAST, id DESC) WHERE kind IN ('image', 'video');

-- ---- which camera and lens a photo was taken with, and its stars: what Photos is filtered by (routes/common.py: GEAR) ----
-- The document reader says "tiff:Make", and for the lens "Exif SubIFD:Lens Model" or what an editor wrote; RAW pictures and videos
-- are read by Nasby itself, under "Make", "Model" and "Lens" (raw.py, formats.read_video). One name per camera, as the details
-- show it: the maker before the model, unless the model begins with it. Cut short, as an index can't hold any length, and every
-- comma with a space behind it, as a bare one parts two names where several are asked for (_csv). None of these may fail on any
-- text a file holds, or the file couldn't be saved. To change what one answers, give its index a new name too.
CREATE OR REPLACE FUNCTION gear_word(v text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT nullif(btrim(left(regexp_replace(regexp_replace($1, '[[:cntrl:][:space:]]+', ' ', 'g'), ' ?,[ ,]*', ', ', 'g'), 100), ' ,'), '') $$;
CREATE OR REPLACE FUNCTION camera_name(meta jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT CASE WHEN x.make IS NULL OR x.model IS NULL OR starts_with(lower(x.model), rtrim(lower(split_part(x.make, ' ', 1)), ','))
            THEN coalesce(x.model, x.make) ELSE rtrim(left(x.make || ' ' || x.model, 100), ' ,') END
FROM (SELECT coalesce(public.gear_word($1->>'Make'), public.gear_word($1->>'tiff:Make'), public.gear_word($1->>'Exif IFD0:Make'), public.gear_word($1->>'exif:Make')) AS make,
             coalesce(public.gear_word($1->>'Model'), public.gear_word($1->>'tiff:Model'), public.gear_word($1->>'Exif IFD0:Model'), public.gear_word($1->>'exif:Model')) AS model
      OFFSET 0) x $$;
CREATE OR REPLACE FUNCTION lens_name(meta jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT coalesce(public.gear_word($1->>'Lens'), public.gear_word($1->>'Exif SubIFD:Lens Model'), public.gear_word($1->>'Lens Model'),
                public.gear_word($1->>'exifEX:LensModel'), public.gear_word($1->>'exif:LensModel'), public.gear_word($1->>'aux:Lens')) $$;
-- 1 to 5, whether a number or text. "Rejected", -1, 0 and anything else are no stars
CREATE OR REPLACE FUNCTION star_rating(meta jsonb) RETURNS int LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT substring($1->>'Rating' FROM '^\s*([1-5])(?:\.\d*)?\s*$')::int $$;
CREATE INDEX IF NOT EXISTS items_camera_idx ON items (camera_name(meta)) WHERE kind IN ('image', 'video') AND camera_name(meta) IS NOT NULL;
CREATE INDEX IF NOT EXISTS items_lens_idx ON items (lens_name(meta)) WHERE kind IN ('image', 'video') AND lens_name(meta) IS NOT NULL;
CREATE INDEX IF NOT EXISTS items_rating_idx ON items (star_rating(meta)) WHERE kind IN ('image', 'video') AND star_rating(meta) IS NOT NULL;

-- Of which photo a file is one, by its name: the path without its ending, of the photo that it's the clip, the RAW or the edit of. An
-- iPhone calls the edit of IMG_0001 IMG_E0001, others X-edited, and a number for a taken name comes behind either. A clip can be
-- marked IMG_0001_HEVC.MOV, with the number behind the mark. What with
-- that name does belong to the photo is told in one place (routes/common.py: _belong, and photo_name for a file not listed yet).
-- To change what this answers, give its index a new name too: it holds what this said when a file was written. The index is in the
-- order of the letters' codes, COLLATE "C", and has to be asked so: finding some thousands of photos in it takes a third of the time.
CREATE OR REPLACE FUNCTION photo_name(path text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT CASE WHEN $1 LIKE '%IMG\_E%' OR $1 LIKE '%-edited%' OR $1 LIKE '%\_HEVC%'
            THEN regexp_replace(regexp_replace(regexp_replace(
                     regexp_replace($1, '_HEVC((?:-[0-9]+)?(?: \([0-9]+\))?)(\.(?:[Mm][Oo][Vv]|[Mm][Pp]4))$', '\1\2'),
                     '\.[^./]*$', ''), '(^|/)IMG_E([0-9]+(?: \([0-9]+\))?)$', '\1IMG_\2'), '-edited((?: \([0-9]+\))?)$', '\1')
            ELSE regexp_replace($1, '\.[^./]*$', '') END $$;
-- (The index from before the clip's mark was read goes: it holds what this said then)
DROP INDEX IF EXISTS items_photo_name_idx;
CREATE INDEX IF NOT EXISTS items_photo_clip_idx ON items (photo_name(path) COLLATE "C") WHERE kind IN ('image', 'video');

-- ---- favorites and the archive of Photos, each account's own (marks.py) ----
CREATE TABLE IF NOT EXISTS photo_marks (
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    who         TEXT NOT NULL,                    -- owner | user:<id>
    favorite    BOOLEAN NOT NULL DEFAULT false,
    archived    BOOLEAN NOT NULL DEFAULT false,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, who)
);
CREATE INDEX IF NOT EXISTS photo_marks_who_idx ON photo_marks (who, item_id);

-- ---- when and where a photo was taken, and its stars, as somebody set them by hand (photo_details.py) ----
-- An older version leaves this as it is, and shows what it finds in meta. What it reads again meanwhile is seen to at the next start.
ALTER TABLE items ADD COLUMN IF NOT EXISTS photo_set JSONB;
CREATE INDEX IF NOT EXISTS items_photo_set_idx ON items (id) WHERE photo_set IS NOT NULL;

-- ---- a phone's photo backup (photo_backup.py) ----
-- A photo that's on its way here, or came: its parts wait under hidden names until all are there. No row here points to a file's
-- row, nor does one there to these: an older version knows nothing of them, and needn't
CREATE TABLE IF NOT EXISTS photo_sends (
    id        TEXT PRIMARY KEY,                 -- a random one, in the address its pieces go to
    who       TEXT NOT NULL,                    -- owner | user:<id>
    device    TEXT NOT NULL,
    photo     TEXT NOT NULL,                    -- the phone's own id for it
    root      TEXT NOT NULL,                    -- the backup folder
    folder    TEXT NOT NULL,                    -- where this photo goes: in there, or beside the photo that's there already
    name      TEXT NOT NULL,                    -- its name without the ending, before any number
    main_id   BIGINT,                           -- the photo that these parts go beside, when that one is there already
    taken     TIMESTAMPTZ,
    state     TEXT NOT NULL DEFAULT 'open',     -- open, placing (the names are chosen, and being given), done
    tries     INTEGER NOT NULL DEFAULT 0,       -- how often what had arrived wasn't what the phone had said
    path      TEXT,                             -- done: where the photo is, and its files in the index, the photo first
    items     BIGINT[] NOT NULL DEFAULT '{}',
    at        TIMESTAMPTZ NOT NULL DEFAULT now()        -- when the last piece came
);
CREATE INDEX IF NOT EXISTS photo_sends_photo_idx ON photo_sends (who, device, photo);
CREATE INDEX IF NOT EXISTS photo_sends_state_idx ON photo_sends (state, at) WHERE state <> 'done';
CREATE TABLE IF NOT EXISTS photo_send_parts (
    send      TEXT NOT NULL REFERENCES photo_sends(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL,                    -- photo, video, motion, raw, edit, edit_motion
    ending    TEXT NOT NULL,                    -- ".HEIC"
    size      BIGINT NOT NULL,
    hash      TEXT NOT NULL,                    -- as the index has it (extract.file_hash)
    sha256    TEXT NOT NULL,
    tmp       TEXT,                             -- the hidden file it waits in
    got       INTEGER[] NOT NULL DEFAULT '{}',  -- the pieces that are written
    checked   BOOLEAN NOT NULL DEFAULT false,   -- all of it is there, and it's what the phone said
    path      TEXT,                             -- the name it gets, or has
    replaces  BIGINT,                           -- the earlier edit that this one goes over
    item_id   BIGINT,
    mtime     TIMESTAMPTZ,
    PRIMARY KEY (send, kind)
);
CREATE INDEX IF NOT EXISTS photo_send_parts_hash_idx ON photo_send_parts (hash) WHERE path IS NOT NULL;
-- The SHA-256 of files that a phone asked about, as long as they have this size and date. '' for one that couldn't be read
CREATE TABLE IF NOT EXISTS photo_sums (
    item_id   BIGINT PRIMARY KEY,
    size      BIGINT NOT NULL,
    mtime     TIMESTAMPTZ NOT NULL,
    sha256    TEXT NOT NULL
);
-- The folders that an account's photos were sent to: one that's gone or empty since isn't filled again without being asked for
CREATE TABLE IF NOT EXISTS photo_backup_folders (
    who       TEXT NOT NULL,
    folder    TEXT NOT NULL,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (who, folder)
);

-- ---- signing in with another service (oidc.py) ----
-- Which account there is whose here, by the service's own number for it. One each, and nobody else's. The version before
-- doesn't look at either: to it, a session with a `via` is one like any other, and ends as they do.
CREATE TABLE IF NOT EXISTS signin_links (
    user_id    BIGINT REFERENCES users(id) ON DELETE CASCADE,          -- NULL = the owner
    iss        TEXT NOT NULL,
    sub        TEXT NOT NULL,
    label      TEXT NOT NULL DEFAULT '',                               -- to show, never to go by
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (iss, sub)
);
-- Of which password it was made with (accounts.print_sql): one that was changed since ends it, also when the version before
-- did that, which doesn't know of connections and leaves them
ALTER TABLE signin_links ADD COLUMN IF NOT EXISTS pw TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS signin_links_user ON signin_links (coalesce(user_id, 0));
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS via TEXT;                -- 'signin': came in by it, and ends with it

-- ---- where photos were taken (places.py) ----
-- `lat` and `lon` are the file's position as its details said it when the name was looked up: with another one there, the
-- row no longer counts and is made anew. NULL town: no town anywhere near. The version before doesn't look at this table.
CREATE TABLE IF NOT EXISTS photo_places (
    item_id  BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    lat      TEXT NOT NULL,
    lon      TEXT NOT NULL,
    town     TEXT,
    region   TEXT,
    country  TEXT,
    town_lat DOUBLE PRECISION,                 -- where the town itself is, to set another photo there
    town_lon DOUBLE PRECISION,
    keys     TEXT[] NOT NULL DEFAULT '{}'      -- what search finds it by (places.keys)
);
CREATE INDEX IF NOT EXISTS photo_places_keys_idx ON photo_places USING gin (keys);

-- ---- a library that comes over from Immich (immich_import.py) ----
-- One row for each photo or video there, by Immich's number for it. It stays once the photo is here: what was deleted in Nasby since
-- isn't brought again. No row here points to a file's: that one goes when the file does, and this is to outlive it.
CREATE TABLE IF NOT EXISTS immich_assets (
    who       TEXT NOT NULL,                    -- owner | user:<id>, whose it becomes
    asset     TEXT NOT NULL,
    round     TEXT NOT NULL,                    -- the last time that Immich listed it
    kind      TEXT NOT NULL,                    -- photo, video, clip (the moving half of a Live Photo)
    state     TEXT NOT NULL DEFAULT 'new',      -- new, out (it stays there: why), failed (why), came (it's here, and was cut off before the rest was seen to), part (not all of it came: why), done, there (it was on the NAS)
    why       TEXT,
    name      TEXT,                             -- these only until it's here
    size      BIGINT,
    sha1      TEXT,
    library   BOOLEAN NOT NULL DEFAULT false,   -- in a folder that Immich only looks at: its checksum can be one of the path
    clip      TEXT,                             -- a Live Photo: the number of its moving half
    edited    BOOLEAN NOT NULL DEFAULT false,
    lies      TEXT[] NOT NULL DEFAULT '{}',     -- what the path of its file ends with, in Immich's own storage
    brought   BOOLEAN NOT NULL DEFAULT false,   -- this import put it on the NAS
    item_id   BIGINT,
    known     JSONB,                            -- what Immich knows of it and isn't laid yet: {"taken", "place", "rating", "text", "tags"}
    faces     JSONB,                            -- who is where in it, until Nasby has looked for faces itself: [{"person", "name", "born", "hidden", "box"}]
    albums    TEXT[] NOT NULL DEFAULT '{}',     -- Immich's numbers of the albums it was put into: taken out of one here, it stays out
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (who, asset)
);
CREATE INDEX IF NOT EXISTS immich_assets_state_idx ON immich_assets (who, state, asset);
CREATE INDEX IF NOT EXISTS immich_assets_known_idx ON immich_assets (item_id) WHERE known IS NOT NULL;
CREATE INDEX IF NOT EXISTS immich_assets_faces_idx ON immich_assets (item_id) WHERE faces IS NOT NULL;
-- Which album and which person here came of which there. They stay when that one is deleted here: an album isn't made a second time
CREATE TABLE IF NOT EXISTS immich_albums (
    who       TEXT NOT NULL,
    album     TEXT NOT NULL,
    album_id  BIGINT NOT NULL,
    covered   BOOLEAN NOT NULL DEFAULT false,   -- it was given Immich's cover
    PRIMARY KEY (who, album)
);
CREATE TABLE IF NOT EXISTS immich_folders (
    who       TEXT NOT NULL,
    folder    TEXT NOT NULL,
    what      TEXT NOT NULL,                    -- brought (photos came into it), unsure (the last count couldn't tell whose it is), mine (the person said that it's theirs)
    PRIMARY KEY (who, folder, what)
);
CREATE TABLE IF NOT EXISTS immich_people (
    who       TEXT NOT NULL,
    person    TEXT NOT NULL,
    person_id BIGINT NOT NULL,
    made      BOOLEAN NOT NULL,                 -- the import gave them their name. Otherwise somebody here did
    PRIMARY KEY (who, person)
);
-- The SHA-1 of files that were compared with Immich's, as long as they have this size and date. '' for one that couldn't be read
CREATE TABLE IF NOT EXISTS immich_sums (
    item_id   BIGINT PRIMARY KEY,
    size      BIGINT NOT NULL,
    mtime     TIMESTAMPTZ NOT NULL,
    sha1      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS items_size_idx ON items (size);

-- ---- files that come in pieces (upload_pieces.py) ----
-- One that's on its way waits in a hidden file in the folder it's for. No row here points to a file's row: an older version
-- knows nothing of them, and needn't
CREATE TABLE IF NOT EXISTS upload_sends (
    id        TEXT PRIMARY KEY,                 -- a random one, in the address its pieces go to
    who       TEXT NOT NULL,                    -- owner | user:<id> | link:<id>
    link_id   BIGINT,
    sender    TEXT NOT NULL DEFAULT '',         -- the name typed on a link's page
    folder    TEXT NOT NULL,
    name      TEXT NOT NULL,
    size      BIGINT NOT NULL,
    modified  BIGINT NOT NULL,                  -- the sender's own stamp for the file, in ms: another stamp is another file
    tmp       TEXT,                             -- the hidden file it waits in
    got       INTEGER[] NOT NULL DEFAULT '{}',  -- the pieces that are written
    state     TEXT NOT NULL DEFAULT 'open',     -- open, done
    path      TEXT,                             -- done: where it is, and its file in the index
    item_id   BIGINT,
    at        TIMESTAMPTZ NOT NULL DEFAULT now()        -- when the last piece came
);
CREATE INDEX IF NOT EXISTS upload_sends_who_idx ON upload_sends (who, name);
-- Apple TVs (tv.py). Tables of their own, which an older Nasby doesn't know: after going back, no TV gets in.
-- Codes, waiting tokens, keys and sign-ins are kept only as hashes
CREATE TABLE IF NOT EXISTS tvs (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    key_hash    TEXT UNIQUE,                    -- empty from the approval until the TV comes for its key
    approved_by BIGINT,                         -- the account; empty: the owner
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen   TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS tv_codes (
    code_hash  TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('tv', 'account')),
    tv_id      BIGINT REFERENCES tvs(id) ON DELETE CASCADE,     -- 'account': the TV that asks; 'tv': what approving made
    wait_hash  TEXT,                            -- 'tv': the token the TV asks with until it's approved
    expires_at TIMESTAMPTZ NOT NULL,
    used_at    TIMESTAMPTZ,
    ip         TEXT
);
-- One account approved onto one TV
CREATE TABLE IF NOT EXISTS tv_accounts (
    id        BIGSERIAL PRIMARY KEY,
    tv_id     BIGINT NOT NULL REFERENCES tvs(id) ON DELETE CASCADE,
    user_id   BIGINT,                           -- empty: the owner
    pin_hash  TEXT,
    pin_fails INT NOT NULL DEFAULT 0,
    shut      BOOLEAN NOT NULL DEFAULT false,   -- too many wrong PINs, until it's approved again
    pw_mark   TEXT NOT NULL,                    -- of the password it was approved with: a changed one ends this
    added_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS tv_accounts_once_idx ON tv_accounts (tv_id, (COALESCE(user_id, 0)));
CREATE TABLE IF NOT EXISTS tv_sessions (
    token_hash TEXT PRIMARY KEY,
    ta_id      BIGINT NOT NULL REFERENCES tv_accounts(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);
-- What's in the activity log about the owner's account and Apple TVs: only the owner may read it, and an older Nasby shows an
-- Admin every line of "activity" it has no filter for. Numbered along with those, so that a number means one line
CREATE TABLE IF NOT EXISTS tv_activity (
    id      BIGINT PRIMARY KEY DEFAULT nextval('activity_id_seq'),
    at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind    TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT '',
    ip      TEXT,
    agent   TEXT,
    who     TEXT NOT NULL DEFAULT ''
);
