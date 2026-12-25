"""SQLite wrapper: one connection per thread, explicit transactions, state-machine transitions."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from .errors import InvalidTransition
from .models import ITEM_STATUSES, ItemRow
from .timeutil import to_iso

_ITEM_COLUMNS = tuple(ItemRow.model_fields)

# v1 (clip era) -> v2: rebuild items without the clip columns, drop the clip tables. Statuses v2 doesn't know become
# 'skipped'. Runs once, inside migrate(), only when items still has the v1 column clip_id.
_DEAD_TABLES = ("streamers", "fingerprints", "reviews", "posts", "metrics", "llm_calls", "kv", "schema_meta")
_UPGRADE_V1 = """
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
"""


def _as_list(value: str | Sequence[str]) -> list[str]:
    return [value] if isinstance(value, str) else list(value)


class Database:
    """Thread-safe (connection-per-thread) SQLite access for the pipeline."""

    def __init__(self, path: Path | str, now: Callable[[], datetime]) -> None:
        self.path = str(path)
        self.now = now
        self._local = threading.local()

    # -- connections -----------------------------------------------------

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, isolation_level=None, timeout=10)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=10000")
            self._local.conn = conn
            self._local.depth = 0
        return conn

    def close(self) -> None:
        """Close the current thread's connection (if any)."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None
            self._local.depth = 0

    def migrate(self, schema_sql: Path | str) -> None:
        """Upgrade a v1 database if needed, then apply the schema script (idempotent)."""
        conn = self._conn()
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(items)")}
        if "clip_id" in columns:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.executescript("BEGIN IMMEDIATE;" + _UPGRADE_V1
                               + "".join(f"DROP TABLE IF EXISTS {t};" for t in _DEAD_TABLES) + "COMMIT;")
        script = Path(schema_sql).read_text(encoding="utf-8")
        conn.executescript(script)
        # executescript may reset connection pragmas it touched; re-assert ours.
        self._conn().execute("PRAGMA foreign_keys=ON")

    def _ts(self) -> str:
        return to_iso(self.now())

    # -- raw access --------------------------------------------------------

    def execute(self, sql: str, params: Sequence[Any] | dict = ()) -> sqlite3.Cursor:
        """Run one statement (autocommit unless inside ``transaction()``)."""
        return self._conn().execute(sql, params)

    def query(self, sql: str, params: Sequence[Any] | dict = ()) -> list[sqlite3.Row]:
        """Run a SELECT and return all rows."""
        return self._conn().execute(sql, params).fetchall()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """``BEGIN IMMEDIATE`` ... commit, or roll back on exception. Re-entrant per thread."""
        conn = self._conn()
        if self._local.depth > 0:
            self._local.depth += 1
            try:
                yield conn
            finally:
                self._local.depth -= 1
            return
        conn.execute("BEGIN IMMEDIATE")
        self._local.depth = 1
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
        finally:
            self._local.depth = 0

    # -- items ---------------------------------------------------------------

    def create_item(self, item: ItemRow) -> bool:
        """Insert an item; ``False`` if its ``item_id`` or ``slug`` already exists."""
        ts = self._ts()
        data = item.model_dump()
        data["created_at"] = data["created_at"] or ts
        data["updated_at"] = data["updated_at"] or ts
        cols = ", ".join(_ITEM_COLUMNS)
        marks = ", ".join("?" for _ in _ITEM_COLUMNS)
        try:
            with self.transaction() as conn:
                conn.execute(
                    f"INSERT INTO items ({cols}) VALUES ({marks})",
                    [data[c] for c in _ITEM_COLUMNS],
                )
                conn.execute(
                    "INSERT INTO events (item_id, ts, stage, from_status, to_status, level, message) "
                    "VALUES (?, ?, 'create', NULL, ?, 'info', ?)",
                    (item.item_id, ts, item.status, "item created"),
                )
        except sqlite3.IntegrityError:
            return False
        return True

    def get_item(self, item_id: str) -> ItemRow | None:
        rows = self.query("SELECT * FROM items WHERE item_id = ?", (item_id,))
        return ItemRow(**dict(rows[0])) if rows else None

    def transition(
        self,
        item_id: str,
        from_status: str | Sequence[str],
        to_status: str,
        message: str = "",
        stage: str | None = None,
    ) -> None:
        """Atomically move an item between statuses and log an event.

        Raises ``InvalidTransition`` if the item does not exist or is not in ``from_status``
        (a single status or a list/tuple of allowed statuses).
        """
        allowed = _as_list(from_status)
        if to_status not in ITEM_STATUSES:
            raise ValueError(f"unknown status {to_status!r}")
        ts = self._ts()
        with self.transaction() as conn:
            row = conn.execute("SELECT status FROM items WHERE item_id = ?", (item_id,)).fetchone()
            if row is None:
                raise InvalidTransition(f"cannot move item {item_id!r} to {to_status!r}: item not found")
            current = row["status"]
            marks = ", ".join("?" for _ in allowed)
            cur = conn.execute(
                "UPDATE items SET status=?, updated_at=?, "
                "last_error=CASE WHEN ? = 'skipped' THEN ? ELSE NULL END "
                f"WHERE item_id=? AND status IN ({marks})",
                [to_status, ts, to_status, message, item_id, *allowed],
            )
            if cur.rowcount == 0:
                raise InvalidTransition(
                    f"cannot move item {item_id!r} to {to_status!r}: "
                    f"it is in status {current!r}, expected {'|'.join(allowed)!r}"
                )
            conn.execute(
                "INSERT INTO events (item_id, ts, stage, from_status, to_status, level, message) "
                "VALUES (?, ?, ?, ?, ?, 'info', ?)",
                (item_id, ts, stage or to_status, current, to_status, message),
            )
