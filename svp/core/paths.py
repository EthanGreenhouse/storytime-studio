"""Filesystem layout, always derived from a root directory (no globals)."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
"""Repository root: the code, contracts, renderer and assets."""

STUDIO_ROOT = REPO_ROOT / "instances" / "storytime"
"""The default data root: config/ (settings.yaml + the series bible) and data/ (database, items, logs)."""
STUDIO_CONFIG = STUDIO_ROOT / "config"

INSTANCE_ENV = "SVP_HOME"
"""Env var naming another data root (relative paths are from the repo root)."""


def default_root(arg: str | None = None) -> Path:
    """The data root: ``arg`` (a ``--root`` flag), else ``$SVP_HOME``, else ``instances/storytime``."""
    import os

    raw = (arg or os.environ.get(INSTANCE_ENV, "")).strip()
    if not raw:
        return STUDIO_ROOT
    p = Path(raw)
    return p if p.is_absolute() else REPO_ROOT / p


class Paths:
    """All well-known locations under ``root`` (contracts/STUDIO.md section 1)."""

    def __init__(self, root: Path | str, code_root: Path | str | None = None) -> None:
        self._root = Path(root)
        self._code = Path(code_root) if code_root is not None else REPO_ROOT

    @property
    def code(self) -> Path:
        """The repository (code, contracts, renderer, assets); the same for every instance."""
        return self._code

    @property
    def root(self) -> Path:
        return self._root

    @property
    def data(self) -> Path:
        return self._root / "data"

    @property
    def items(self) -> Path:
        return self.data / "items"

    @property
    def logs(self) -> Path:
        return self.data / "logs"

    @property
    def config(self) -> Path:
        return self._root / "config"

    @property
    def contracts(self) -> Path:
        return self._code / "contracts"

    @property
    def db_path(self) -> Path:
        return self.data / "svp.db"

    @property
    def schema_sql(self) -> Path:
        return self.contracts / "db" / "schema.sql"

    def item_dir(self, item_id: str) -> Path:
        """Directory for one item's artifacts; created on demand."""
        path = self.items / item_id
        path.mkdir(parents=True, exist_ok=True)
        return path
