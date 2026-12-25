"""Atomic JSON writing and validated reading."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .errors import PermanentError

M = TypeVar("M", bound=BaseModel)


def write_json_atomic(path: Path | str, obj: BaseModel | dict) -> None:
    """Write ``obj`` as UTF-8 JSON (indent=2) via ``<name>.tmp`` + ``os.replace``."""
    path = Path(path)
    data = obj.model_dump(mode="json", exclude_none=False) if isinstance(obj, BaseModel) else obj
    text = json.dumps(data, indent=2, ensure_ascii=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    attempts = 5 if sys.platform == "win32" else 1
    for attempt in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1)


def read_json(path: Path | str) -> dict[str, Any]:
    """Load a JSON file (raises ``PermanentError`` on missing file or invalid JSON)."""
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PermanentError(f"cannot read JSON from {path}: {exc}") from exc


def read_model(path: Path | str, model_cls: type[M]) -> M:
    """Load and validate a JSON artifact; ``PermanentError`` (with path) on any problem."""
    path = Path(path)
    data = read_json(path)
    try:
        return model_cls.model_validate(data)
    except ValidationError as exc:
        raise PermanentError(f"{path} failed {model_cls.__name__} validation: {exc}") from exc
