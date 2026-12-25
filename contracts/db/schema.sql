-- svp SQLite schema v2 (studio mode, PLAN D56/D57). Applied by svp.core.db.Database.migrate() on every start.
-- All timestamps are ISO-8601 UTC strings. A v1 (clip-era) database is upgraded in place by migrate() first.
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- One row per episode.
CREATE TABLE IF NOT EXISTS items (
  item_id     TEXT PRIMARY KEY,               -- story_<slug>
  slug        TEXT NOT NULL UNIQUE,           -- premises.md slug, also the output folder name
  series      TEXT NOT NULL,                  -- hollis_state
  status      TEXT NOT NULL CHECK (status IN ('discovered','scripted','voiced','assembled','rendered','skipped')),
  last_error  TEXT,                           -- the reason given by `svp skip`
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_status ON items(status, created_at);

-- Every status change (svp item ITEM shows them).
CREATE TABLE IF NOT EXISTS events (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id      TEXT,
  ts           TEXT NOT NULL,
  stage        TEXT NOT NULL,
  from_status  TEXT,
  to_status    TEXT,
  level        TEXT NOT NULL DEFAULT 'info' CHECK (level IN ('debug','info','warn','error')),
  message      TEXT NOT NULL DEFAULT '',
  FOREIGN KEY (item_id) REFERENCES items(item_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_events_item ON events(item_id, ts);
