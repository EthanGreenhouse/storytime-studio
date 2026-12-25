"""Core models: the ``items`` row, stage results and the QA report. ``extra="forbid"`` everywhere."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict

from .timeutil import to_iso


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Item statuses / DB row / stage result
# ---------------------------------------------------------------------------

ItemStatus = Literal["discovered", "scripted", "voiced", "assembled", "rendered", "skipped"]
ITEM_STATUSES: tuple[str, ...] = ("discovered", "scripted", "voiced", "assembled", "rendered", "skipped")
ITEM_PREFIX = "story_"


def _coerce_iso(value: Any) -> Any:
    if isinstance(value, datetime):
        return to_iso(value)
    return value


IsoStr = Annotated[str, BeforeValidator(_coerce_iso)]
"""Timestamp stored as an ISO-8601 UTC string; aware datetimes are converted on input."""


class ItemRow(BaseModel):
    """One row of the ``items`` table (one episode)."""

    model_config = ConfigDict(extra="forbid")

    item_id: str
    slug: str
    series: str
    status: ItemStatus
    last_error: str | None = None
    created_at: IsoStr | None = None
    updated_at: IsoStr | None = None


class StageResult(BaseModel):
    """Return value of every stage function (a failing stage raises instead)."""

    item_id: str
    stage: str
    outcome: Literal["ok"] = "ok"
    to_status: ItemStatus | None = None
    message: str = ""


_ID_BAD = re.compile(r"[^a-z0-9_-]")


def make_item_id(slug: str) -> str:
    """``story_<slug>``, lowercased, with illegal characters replaced by ``-``."""
    return _ID_BAD.sub("-", f"{ITEM_PREFIX}{slug}".lower())


# ---------------------------------------------------------------- qa.json (post-render QA)


class QACheck(_Strict):
    name: str
    status: Literal["pass", "warn", "fail"]
    detail: str
    at_s: list[float] | None = None
    value: float | None = None


class QAReport(_Strict):
    schema_version: Literal["1.0"] = "1.0"
    item_id: str
    created_at: datetime
    verdict: Literal["pass", "warn", "fail"]
    checks: list[QACheck]
    contact_sheet_path: str | None = None
