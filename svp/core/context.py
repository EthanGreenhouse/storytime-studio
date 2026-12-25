"""Context object and ``bootstrap()``."""

from __future__ import annotations

import logging
import logging.handlers
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .config import Settings, load_settings
from .db import Database
from .paths import Paths, default_root


@dataclass
class Context:
    """Everything a stage function needs (contracts/STUDIO.md section 6)."""

    settings: Settings
    db: Database
    paths: Paths
    log: logging.Logger
    now: Callable[[], datetime]



_HANDLER_TAG = "_svp_bootstrap_handler"
_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def _configure_logging(paths: Paths, verbose: bool) -> logging.Logger:
    """Attach console + rotating file handlers to the ``svp`` logger (idempotent)."""
    logger = logging.getLogger("svp")
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_TAG, False):
            logger.removeHandler(handler)
            handler.close()
    level = logging.DEBUG if verbose else logging.INFO
    logger.setLevel(level)
    logger.propagate = False
    formatter = logging.Formatter(_LOG_FORMAT)
    paths.logs.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.StreamHandler(),
        logging.handlers.RotatingFileHandler(
            paths.logs / "svp.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        ),
    ]
    for handler in handlers:
        handler.setLevel(level)
        handler.setFormatter(formatter)
        setattr(handler, _HANDLER_TAG, True)
        logger.addHandler(handler)
    return logger


def bootstrap(root: Path | None = None, *, verbose: bool = False) -> Context:
    """Build a real Context: load settings, migrate the DB, configure logging. No secrets are needed (D57)."""
    paths = Paths(root if root is not None else default_root())
    settings = load_settings(paths.config)
    logger = _configure_logging(paths, verbose)

    def now() -> datetime:
        return datetime.now(UTC)

    db = Database(paths.db_path, now)
    db.migrate(paths.schema_sql)
    return Context(settings=settings, db=db, paths=paths, log=logger, now=now)
