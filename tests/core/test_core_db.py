"""Database: items, transitions, concurrency, transactions, migrate (incl. the v1 -> v2 upgrade)."""

from __future__ import annotations

import sqlite3
import threading

import pytest

from svp.core.db import Database
from svp.core.errors import InvalidTransition
from svp.core.models import ItemRow
from svp.core.paths import REPO_ROOT
from svp.core.testing import FixedClock, make_context

SCHEMA = REPO_ROOT / "contracts" / "db" / "schema.sql"


def make_item(slug="c1", status="discovered", **kw) -> ItemRow:
    return ItemRow(item_id=f"story_{slug}", slug=slug, series="hollis_state", status=status, **kw)


@pytest.fixture
def ctx(tmp_path):
    c = make_context(tmp_path)
    yield c
    c.db.close()


def test_create_and_get_item_fills_timestamps(ctx):
    assert ctx.db.create_item(make_item()) is True
    row = ctx.db.get_item("story_c1")
    assert row is not None
    assert row.created_at == "2026-12-11T15:00:00Z" == row.updated_at
    assert row.status == "discovered" and row.slug == "c1" and row.series == "hollis_state"
    assert ctx.db.get_item("nope") is None
    ev = ctx.db.query("SELECT * FROM events WHERE item_id='story_c1'")
    assert [(e["stage"], e["to_status"]) for e in ev] == [("create", "discovered")]


def test_duplicate_id_or_slug_returns_false(ctx):
    assert ctx.db.create_item(make_item()) is True
    assert ctx.db.create_item(make_item()) is False  # same item_id
    other_id = make_item().model_copy(update={"item_id": "story_other"})
    assert ctx.db.create_item(other_id) is False  # same slug, different item_id
    assert ctx.db.query("SELECT COUNT(*) AS n FROM items")[0]["n"] == 1
    # a failed insert must not leave an orphan event
    assert ctx.db.query("SELECT COUNT(*) AS n FROM events")[0]["n"] == 1


def test_transition_happy_path_and_event(ctx):
    ctx.db.create_item(make_item())
    ctx.db.transition("story_c1", "discovered", "scripted", "written", stage="write")
    row = ctx.db.get_item("story_c1")
    assert row.status == "scripted" and row.last_error is None
    ev = ctx.db.query("SELECT * FROM events WHERE stage='write'")[0]
    assert (ev["from_status"], ev["to_status"], ev["message"]) == ("discovered", "scripted", "written")


def test_skip_keeps_the_reason_and_moving_on_clears_it(ctx):
    ctx.db.create_item(make_item())
    ctx.db.transition("story_c1", "discovered", "skipped", "meh")
    assert ctx.db.get_item("story_c1").last_error == "meh"
    ctx.db.transition("story_c1", "skipped", "discovered", "back")
    assert ctx.db.get_item("story_c1").last_error is None


def test_transition_accepts_list_of_from_statuses(ctx):
    ctx.db.create_item(make_item(status="voiced"))
    ctx.db.transition("story_c1", ["scripted", "voiced"], "discovered")
    assert ctx.db.get_item("story_c1").status == "discovered"


def test_invalid_transition_messages(ctx):
    with pytest.raises(InvalidTransition, match="not found"):
        ctx.db.transition("ghost", "discovered", "scripted")
    ctx.db.create_item(make_item())
    with pytest.raises(InvalidTransition) as ei:
        ctx.db.transition("story_c1", "voiced", "assembled")
    msg = str(ei.value)
    assert "story_c1" in msg and "'discovered'" in msg and "'voiced'" in msg
    # a failed transition changes nothing and logs nothing
    assert ctx.db.get_item("story_c1").status == "discovered"
    assert ctx.db.query("SELECT COUNT(*) AS n FROM events")[0]["n"] == 1
    with pytest.raises(ValueError):
        ctx.db.transition("story_c1", "discovered", "posted")


def test_concurrent_transition_exactly_one_wins(ctx):
    ctx.db.create_item(make_item())
    barrier = threading.Barrier(8)
    results: list[object] = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        try:
            ctx.db.transition("story_c1", "discovered", "scripted", "race")
            out: object = "ok"
        except InvalidTransition as exc:
            out = exc
        finally:
            ctx.db.close()
        with lock:
            results.append(out)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(results) == 8
    assert results.count("ok") == 1
    assert sum(isinstance(r, InvalidTransition) for r in results) == 7
    assert len(ctx.db.query("SELECT * FROM events WHERE to_status='scripted'")) == 1


def test_connections_are_per_thread(ctx):
    main_conn = ctx.db._conn()
    seen = []
    t = threading.Thread(target=lambda: seen.append(ctx.db._conn()))
    t.start()
    t.join()
    assert seen[0] is not main_conn
    assert main_conn.row_factory is sqlite3.Row
    assert ctx.db.query("PRAGMA foreign_keys")[0][0] == 1
    assert ctx.db.query("PRAGMA busy_timeout")[0][0] == 10000


def test_migrate_twice_is_idempotent_and_has_only_the_v2_tables(tmp_path):
    db = Database(tmp_path / "x" / "t.db", FixedClock())
    db.migrate(SCHEMA)
    db.create_item(make_item())
    db.migrate(SCHEMA)
    assert db.get_item("story_c1") is not None
    tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables - {"sqlite_sequence"} == {"items", "events"}
    db.close()


V1 = """
CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE items (
  item_id TEXT PRIMARY KEY, platform TEXT NOT NULL, clip_id TEXT NOT NULL, broadcaster_login TEXT NOT NULL,
  vod_id TEXT, vod_offset_s INTEGER, clip_created_at TEXT NOT NULL, clip_view_count INTEGER NOT NULL DEFAULT 0,
  virality_score REAL NOT NULL DEFAULT 0, priority REAL NOT NULL DEFAULT 0, status TEXT NOT NULL, format TEXT,
  hook_style TEXT, regen_count INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at TEXT,
  last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (platform, clip_id));
CREATE INDEX idx_items_broadcaster_vod ON items(broadcaster_login, vod_id, vod_offset_s);
CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, ts TEXT NOT NULL, stage TEXT NOT NULL,
  from_status TEXT, to_status TEXT, level TEXT NOT NULL DEFAULT 'info', message TEXT NOT NULL DEFAULT '',
  FOREIGN KEY (item_id) REFERENCES items(item_id) ON DELETE CASCADE);
CREATE TABLE llm_calls (id INTEGER PRIMARY KEY, ts TEXT);
CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT);
INSERT INTO items (item_id, platform, clip_id, broadcaster_login, clip_created_at, status, last_error, created_at, updated_at)
  VALUES ('story_a', 'story', 'a', 'hollis_state', 't', 'rendered', NULL, 't1', 't2'),
         ('story_b', 'story', 'b', 'hollis_state', 't', 'needs_edit', 'old note', 't1', 't2');
INSERT INTO events (item_id, ts, stage, to_status) VALUES ('story_a', 't', 'create', 'discovered');
INSERT INTO llm_calls (ts) VALUES ('t');
"""


def test_a_v1_database_is_upgraded_in_place(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(V1)
    db = Database(path, FixedClock())
    db.migrate(SCHEMA)
    a, b = db.get_item("story_a"), db.get_item("story_b")
    assert (a.slug, a.series, a.status, a.created_at) == ("a", "hollis_state", "rendered", "t1")
    assert (b.status, b.last_error) == ("skipped", "old note")  # a status v2 doesn't know
    assert db.query("SELECT COUNT(*) AS n FROM events WHERE item_id='story_a'")[0]["n"] == 1
    tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables - {"sqlite_sequence"} == {"items", "events"}
    assert db.query("PRAGMA foreign_keys")[0][0] == 1
    db.transition("story_a", "rendered", "discovered", "remake")  # the upgraded tables work
    with pytest.raises(sqlite3.IntegrityError):  # and the events -> items foreign key still holds
        db.execute("INSERT INTO events (item_id, ts, stage) VALUES ('missing', 't', 'x')")
    db.migrate(SCHEMA)  # a second start is a no-op
    db.close()


def test_transaction_commit_rollback_and_reentrancy(ctx):
    def add(slug):
        ctx.db.execute("INSERT INTO items (item_id, slug, series, status, created_at, updated_at) "
                       "VALUES (?, ?, 's', 'discovered', 't', 't')", (f"story_{slug}", slug))

    with ctx.db.transaction():
        add("a")
        with ctx.db.transaction():  # nested joins the outer transaction
            add("b")
    assert ctx.db.get_item("story_a") and ctx.db.get_item("story_b")
    with pytest.raises(RuntimeError):
        with ctx.db.transaction():
            add("c")
            raise RuntimeError("boom")
    assert ctx.db.get_item("story_c") is None


def test_itemrow_accepts_datetime_and_validates():
    from datetime import UTC, datetime

    row = make_item(created_at=datetime(2026, 1, 2, 3, 4, 5, 999, tzinfo=UTC))
    assert row.created_at == "2026-01-02T03:04:05Z"
    with pytest.raises(Exception):
        make_item(status="posted")
    with pytest.raises(Exception):
        ItemRow(item_id="x", slug="x", series="s", status="discovered", platform="twitch")
