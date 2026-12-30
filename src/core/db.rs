//! SQLite: one row per episode, every status change logged as an event.

use std::path::Path;
use std::time::Duration;

use rusqlite::{Connection, OptionalExtension, Row, Transaction, TransactionBehavior, params};

use super::context::Clock;
use super::error::{Result, SvpError};
use super::models::{ITEM_STATUSES, ItemRow};
use super::num::quoted;
use super::time::to_iso;

const SCHEMA: &str = include_str!("schema.sql");

/// v1 (clip era) -> v2: rebuild items without the clip columns, drop the clip tables. Statuses v2 doesn't know become
/// 'skipped'. Runs once, only when items still has the v1 column clip_id.
const UPGRADE_V1: &str = "
CREATE TABLE items_v2 (
  item_id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, series TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('discovered','scripted','voiced','assembled','rendered','skipped')),
  last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
INSERT INTO items_v2 (item_id, slug, series, status, last_error, created_at, updated_at)
  SELECT item_id, clip_id, broadcaster_login,
         CASE WHEN status IN ('discovered','scripted','voiced','assembled','rendered','skipped') THEN status ELSE 'skipped' END,
         last_error, created_at, updated_at
  FROM items;
DROP INDEX IF EXISTS idx_items_broadcaster_vod;
DROP INDEX IF EXISTS idx_items_status;
DROP TABLE items;
ALTER TABLE items_v2 RENAME TO items;
DROP TABLE IF EXISTS streamers;
DROP TABLE IF EXISTS fingerprints;
DROP TABLE IF EXISTS reviews;
DROP TABLE IF EXISTS posts;
DROP TABLE IF EXISTS metrics;
DROP TABLE IF EXISTS llm_calls;
DROP TABLE IF EXISTS kv;
DROP TABLE IF EXISTS schema_meta;
";

/// One status change, as `svp item` shows it.
#[derive(Debug, Clone, PartialEq)]
pub struct Event {
    pub item_id: Option<String>,
    pub ts: String,
    pub stage: String,
    pub from_status: Option<String>,
    pub to_status: Option<String>,
    pub level: String,
    pub message: String,
}

pub struct Database {
    conn: Connection,
    now: Clock,
}

fn item_row(r: &Row<'_>) -> rusqlite::Result<ItemRow> {
    Ok(ItemRow {
        item_id: r.get("item_id")?,
        slug: r.get("slug")?,
        series: r.get("series")?,
        status: r.get("status")?,
        last_error: r.get("last_error")?,
        created_at: r.get("created_at")?,
        updated_at: r.get("updated_at")?,
    })
}

fn event_row(r: &Row<'_>) -> rusqlite::Result<Event> {
    Ok(Event {
        item_id: r.get("item_id")?,
        ts: r.get("ts")?,
        stage: r.get("stage")?,
        from_status: r.get("from_status")?,
        to_status: r.get("to_status")?,
        level: r.get("level")?,
        message: r.get("message")?,
    })
}

impl Database {
    /// Open the database at `path` (created if missing), upgrading a v1 file in place.
    pub fn open(path: &Path, now: Clock) -> Result<Self> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let conn = Connection::open(path)?;
        conn.busy_timeout(Duration::from_secs(10))?;
        let mut db = Self { conn, now };
        db.migrate()?;
        Ok(db)
    }

    fn migrate(&mut self) -> Result<()> {
        let is_v1 = |c: &Connection| -> rusqlite::Result<bool> {
            c.prepare("SELECT 1 FROM pragma_table_info('items') WHERE name = 'clip_id'")?.exists([])
        };
        if is_v1(&self.conn)? {
            self.conn.execute_batch("PRAGMA foreign_keys=OFF")?;
            let tx = self.conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
            if is_v1(&tx)? {
                tx.execute_batch(UPGRADE_V1)?;
            }
            tx.commit()?;
        }
        self.conn.execute_batch(SCHEMA)?;
        self.conn.execute_batch("PRAGMA foreign_keys=ON")?;
        Ok(())
    }

    /// Raw access (tests and one-off queries).
    pub fn conn(&self) -> &Connection {
        &self.conn
    }

    fn begin(&self) -> Result<Transaction<'_>> {
        Ok(Transaction::new_unchecked(&self.conn, TransactionBehavior::Immediate)?)
    }

    /// Insert an item; `false` if its `item_id` or `slug` already exists.
    pub fn create_item(&self, item: &ItemRow) -> Result<bool> {
        let ts = to_iso((self.now)());
        let tx = self.begin()?;
        let inserted = tx.execute(
            "INSERT INTO items (item_id, slug, series, status, last_error, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            params![
                item.item_id, item.slug, item.series, item.status, item.last_error,
                item.created_at.as_ref().unwrap_or(&ts), item.updated_at.as_ref().unwrap_or(&ts)
            ],
        );
        match inserted {
            Err(rusqlite::Error::SqliteFailure(e, _)) if e.code == rusqlite::ErrorCode::ConstraintViolation => return Ok(false),
            other => other?,
        };
        tx.execute(
            "INSERT INTO events (item_id, ts, stage, from_status, to_status, level, message)
             VALUES (?, ?, 'create', NULL, ?, 'info', 'item created')",
            params![item.item_id, ts, item.status],
        )?;
        tx.commit()?;
        Ok(true)
    }

    pub fn get_item(&self, item_id: &str) -> Result<Option<ItemRow>> {
        Ok(self.conn.query_row("SELECT * FROM items WHERE item_id = ?", [item_id], item_row).optional()?)
    }

    /// Atomically move an item from `from_status` to `to_status` and log an event. Fails when the item does not exist or
    /// is in another status.
    pub fn transition(&self, item_id: &str, from_status: &str, to_status: &str, message: &str, stage: &str) -> Result<()> {
        if !ITEM_STATUSES.contains(&to_status) {
            return Err(SvpError::Other(format!("unknown status {}", quoted(to_status))));
        }
        let ts = to_iso((self.now)());
        let tx = self.begin()?;
        let current: Option<String> =
            tx.query_row("SELECT status FROM items WHERE item_id = ?", [item_id], |r| r.get(0)).optional()?;
        let what = || format!("cannot move item {} to {}", quoted(item_id), quoted(to_status));
        let Some(current) = current else {
            return Err(SvpError::InvalidTransition(format!("{}: item not found", what())));
        };
        if current != from_status {
            return Err(SvpError::InvalidTransition(format!(
                "{}: it is in status {}, expected {}", what(), quoted(&current), quoted(from_status)
            )));
        }
        tx.execute(
            "UPDATE items SET status = ?, updated_at = ?, last_error = ? WHERE item_id = ?",
            params![to_status, ts, (to_status == "skipped").then_some(message), item_id],
        )?;
        tx.execute(
            "INSERT INTO events (item_id, ts, stage, from_status, to_status, level, message) VALUES (?, ?, ?, ?, ?, 'info', ?)",
            params![item_id, ts, stage, current, to_status, message],
        )?;
        tx.commit()?;
        Ok(())
    }

    pub fn slug_exists(&self, slug: &str) -> Result<bool> {
        Ok(self.conn.prepare_cached("SELECT 1 FROM items WHERE slug = ?")?.exists([slug])?)
    }

    /// Ids of the most recent items, newest first.
    pub fn recent_items(&self, limit: usize, with_skipped: bool) -> Result<Vec<String>> {
        let mut q = self.conn.prepare(
            "SELECT item_id FROM items WHERE ?1 OR status != 'skipped' ORDER BY created_at DESC, item_id DESC LIMIT ?2",
        )?;
        let rows = q.query_map(params![with_skipped, limit as i64], |r| r.get(0))?;
        Ok(rows.collect::<rusqlite::Result<_>>()?)
    }

    pub fn status_counts(&self) -> Result<Vec<(String, i64)>> {
        let mut q = self.conn.prepare("SELECT status, COUNT(*) FROM items GROUP BY status ORDER BY status")?;
        let rows = q.query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?;
        Ok(rows.collect::<rusqlite::Result<_>>()?)
    }

    /// The last `limit` warnings and errors, newest first.
    pub fn recent_errors(&self, limit: usize) -> Result<Vec<Event>> {
        let mut q = self.conn.prepare("SELECT * FROM events WHERE level IN ('warn','error') ORDER BY id DESC LIMIT ?")?;
        let rows = q.query_map([limit as i64], event_row)?;
        Ok(rows.collect::<rusqlite::Result<_>>()?)
    }

    pub fn events(&self, item_id: &str) -> Result<Vec<Event>> {
        let mut q = self.conn.prepare("SELECT * FROM events WHERE item_id = ? ORDER BY id")?;
        let rows = q.query_map([item_id], event_row)?;
        Ok(rows.collect::<rusqlite::Result<_>>()?)
    }
}
