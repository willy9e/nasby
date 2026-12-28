-- The assistants that were connected. Only a hash of each key is kept, and none once one is turned off.
CREATE TABLE IF NOT EXISTS assistants (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    app        TEXT NOT NULL,
    key_hash   TEXT UNIQUE,
    folders    TEXT[] NOT NULL DEFAULT '{}',          -- none: all files
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used  TIMESTAMPTZ,
    off_at     TIMESTAMPTZ
);
-- Which files' text each was given. No path: the name is read from items when it's shown, so a file that's locked
-- or deleted takes its name out of here by itself.
CREATE TABLE IF NOT EXISTS assistant_reads (
    id           BIGSERIAL PRIMARY KEY,
    assistant_id BIGINT NOT NULL REFERENCES assistants(id) ON DELETE CASCADE,
    item_id      BIGINT REFERENCES items(id) ON DELETE SET NULL,
    day          DATE NOT NULL,
    at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (assistant_id, item_id, day)
);
CREATE INDEX IF NOT EXISTS assistant_reads_item_idx ON assistant_reads (item_id);
CREATE TABLE IF NOT EXISTS assistant_suggestions (
    suggestion_id BIGINT PRIMARY KEY REFERENCES suggestions(id) ON DELETE CASCADE,
    assistant_id  BIGINT NOT NULL REFERENCES assistants(id) ON DELETE CASCADE
);
