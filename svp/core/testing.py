"""Test helpers: fixed clock and ``make_context``.

Imported only by tests; importing it has no side effects.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import load_settings
from .context import Context
from .db import Database
from .paths import REPO_ROOT, STUDIO_CONFIG, Paths

FIXED_NOW = datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC)


class FixedClock:
    """Callable clock that only moves when told to."""

    def __init__(self, start: datetime = FIXED_NOW) -> None:
        self._now = start

    def __call__(self) -> datetime:
        return self._now

    def advance(self, **timedelta_kwargs: float) -> datetime:
        self._now = self._now + timedelta(**timedelta_kwargs)
        return self._now

    def set(self, dt: datetime) -> None:
        if dt.tzinfo is None:
            raise ValueError("FixedClock.set requires an aware datetime")
        self._now = dt


def make_context(
    tmp_path: Path,
    *,
    settings_overrides: dict | None = None,
    now: Callable[[], datetime] | None = None,
) -> Context:
    """Context on a temp dir: the real studio settings and bible, migrated DB, fixed clock."""
    tmp_path = Path(tmp_path)
    paths = Paths(tmp_path)
    paths.config.mkdir(parents=True, exist_ok=True)
    for name in ("settings.yaml", "storytime_bible.yaml"):
        shutil.copyfile(STUDIO_CONFIG / name, paths.config / name)
    settings = load_settings(paths.config, settings_overrides)
    clock = now if now is not None else FixedClock()
    db = Database(paths.db_path, clock)
    db.migrate(REPO_ROOT / "contracts" / "db" / "schema.sql")
    return Context(
        settings=settings,
        db=db,
        paths=paths,
        log=logging.getLogger("svp.test"),
        now=clock,
    )

