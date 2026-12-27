"""timeutil, paths, io, config, errors, testing helpers, context/bootstrap."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import BaseModel

import svp.core
from svp.core import InvalidTransition, PermanentError, RetryableError, make_item_id
from svp.core.config import load_settings
from svp.core.context import bootstrap
from svp.core.io import read_json, read_model, write_json_atomic
from svp.core.models import QAReport
from svp.core.paths import STUDIO_CONFIG, Paths
from svp.core.testing import (
    FIXED_NOW,
    FixedClock,
    make_context,
)
from svp.core.timeutil import to_iso

# -- timeutil -------------------------------------------------------------------------------


def test_to_iso_utc_z_second_precision():
    assert to_iso(datetime(2026, 12, 11, 15, 0, 0, 999999, tzinfo=UTC)) == "2026-12-11T15:00:00Z"
    est = timezone(timedelta(hours=-5))
    assert to_iso(datetime(2026, 12, 11, 10, 0, 0, tzinfo=est)) == "2026-12-11T15:00:00Z"


def test_to_iso_rejects_naive():
    with pytest.raises(ValueError):
        to_iso(datetime(2026, 1, 1))


# -- errors ----------------------------------------------------------------------------------


def test_error_hierarchy():
    from svp.core.errors import SvpError

    assert issubclass(RetryableError, SvpError)
    assert issubclass(PermanentError, SvpError) and issubclass(InvalidTransition, SvpError)


# -- models helpers -----------------------------------------------------------------------------


def test_make_item_id():
    assert make_item_id("Sample-Episode-01") == "story_sample-episode-01"
    assert make_item_id("Brave Lazy.Otter/abc_123") == "story_brave-lazy-otter-abc_123"


# -- paths ------------------------------------------------------------------------------------------


def test_paths_layout_and_item_dir(tmp_path):
    p = Paths(tmp_path)
    assert p.root == tmp_path and p.data == tmp_path / "data" and p.items == tmp_path / "data" / "items"
    assert p.logs == tmp_path / "data" / "logs" and p.config == tmp_path / "config"
    assert p.db_path == tmp_path / "data" / "svp.db"
    code = Paths(tmp_path, code_root=tmp_path / "repo")  # the schema comes from the code root
    assert code.schema_sql == tmp_path / "repo" / "svp" / "core" / "schema.sql"
    assert not p.items.exists()  # properties never create anything
    d = p.item_dir("twitch_x")
    assert d == p.items / "twitch_x" and d.is_dir()
    assert p.item_dir("twitch_x") == d  # idempotent


# -- io -------------------------------------------------------------------------------------------------


def test_write_json_atomic_dict_and_model(tmp_path):
    path = tmp_path / "sub" / "a.json"
    write_json_atomic(path, {"name": "café", "n": [1, 2]})
    text = path.read_text(encoding="utf-8")
    assert "café" in text and '  "n"' in text  # utf-8, not escaped; indent=2
    assert not list(path.parent.glob("*.tmp"))
    assert read_json(path) == {"name": "café", "n": [1, 2]}

    class M(BaseModel):
        a: int = 1
        b: str | None = None

    write_json_atomic(path, M())
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1, "b": None}  # exclude_none=False


def test_write_json_atomic_replace_retries_on_permission_error(tmp_path, monkeypatch):
    import os

    import svp.core.io as io_mod

    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("locked")
        return real(src, dst)

    monkeypatch.setattr(io_mod.os, "replace", flaky)
    monkeypatch.setattr(io_mod.sys, "platform", "win32")
    monkeypatch.setattr(io_mod.time, "sleep", lambda s: None)
    write_json_atomic(tmp_path / "x.json", {"ok": True})
    assert calls["n"] == 3 and read_json(tmp_path / "x.json") == {"ok": True}


def test_read_model_errors_mention_path(tmp_path):
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{nope", encoding="utf-8")
    with pytest.raises(PermanentError, match="bad.json"):
        read_model(bad_json, QAReport)
    invalid = tmp_path / "invalid.json"
    invalid.write_text('{"schema_version": "1.0"}', encoding="utf-8")
    with pytest.raises(PermanentError, match="invalid.json"):
        read_model(invalid, QAReport)
    with pytest.raises(PermanentError, match="missing.json"):
        read_json(tmp_path / "missing.json")


# -- config -------------------------------------------------------------------------------------------------


def test_load_the_studio_settings():
    s = load_settings(STUDIO_CONFIG)
    assert s.timezone == "America/New_York"
    assert "llm" not in s.model_dump() and "llm" not in (s.model_extra or {})  # no API settings
    assert s.storytime.bible_file == "storytime_bible.yaml" and s.storytime.min_episode_s == 30
    assert s.render.timeout_s == 1500


def test_load_settings_deep_merges_overrides_and_keeps_unknown_keys(tmp_path):
    (tmp_path / "settings.yaml").write_text("timezone: UTC\nrender: {timeout_s: 2, zzz: x}\n", encoding="utf-8")
    s = load_settings(tmp_path)
    assert s.timezone == "UTC" and s.render.timeout_s == 2 and s.render.crf == 20
    s = load_settings(tmp_path, {"render": {"timeout_s": 3}, "custom": {"a": 1}})
    assert s.render.timeout_s == 3 and s.render.model_extra["zzz"] == "x" and s.model_extra["custom"] == {"a": 1}


def test_load_settings_missing_files(tmp_path):
    with pytest.raises(PermanentError):
        load_settings(tmp_path)


# -- testing helpers ----------------------------------------------------------------------------------------------------


def test_fixed_clock():
    c = FixedClock()
    assert c() == FIXED_NOW == datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC)
    assert c.advance(hours=2, minutes=30) == FIXED_NOW + timedelta(hours=2, minutes=30)
    c.set(datetime(2027, 1, 1, tzinfo=UTC))
    assert c().year == 2027


def test_make_context_defaults(tmp_path):
    ctx = make_context(tmp_path)
    try:
        assert ctx.log.name == "svp.test"
        assert isinstance(ctx.now, FixedClock) and not hasattr(ctx, "llm")
        assert ctx.now() == FIXED_NOW
        assert ctx.paths.db_path.exists() and (tmp_path / "config" / "settings.yaml").exists()
    finally:
        ctx.db.close()


# -- context / bootstrap ------------------------------------------------------------------------------------------------------


def _close_svp_handlers():
    lg = logging.getLogger("svp")
    for h in list(lg.handlers):
        if getattr(h, "_svp_bootstrap_handler", False):
            lg.removeHandler(h)
            h.close()
    lg.propagate = True


@pytest.fixture
def bootstrap_root(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text((STUDIO_CONFIG / "settings.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    yield tmp_path
    _close_svp_handlers()


def test_bootstrap_needs_no_secrets(bootstrap_root, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    ctx = bootstrap(bootstrap_root)
    try:
        assert ctx.paths.root == bootstrap_root
        assert ctx.paths.db_path.exists()
        assert ctx.now().tzinfo is not None
        ctx.log.info("hello from test")
        assert (bootstrap_root / "data" / "logs" / "svp.log").exists()
    finally:
        ctx.db.close()


def test_bootstrap_logging_is_idempotent(bootstrap_root):
    for _ in range(3):
        bootstrap(bootstrap_root).db.close()
    handlers = [h for h in logging.getLogger("svp").handlers if getattr(h, "_svp_bootstrap_handler", False)]
    assert len(handlers) == 2  # one console + one rotating file
    from logging.handlers import RotatingFileHandler

    rot = next(h for h in handlers if isinstance(h, RotatingFileHandler))
    assert rot.maxBytes == 5 * 1024 * 1024 and rot.backupCount == 5
    assert "%(name)s" in rot.formatter._fmt and "%(levelname)" in rot.formatter._fmt


def test_core_package_exports():
    for name in ("Context", "StageResult", "ItemStatus", "ItemRow", "bootstrap", "make_item_id", "RetryableError",
                 "PermanentError", "InvalidTransition"):
        assert hasattr(svp.core, name), name


def test_importing_core_has_no_side_effects(tmp_path):
    """Import every svp.core module in a fresh interpreter: no files, no logging config, no handlers."""
    code = (
        "import logging, os, sys, importlib\n"
        "before = set(os.listdir('.'))\n"
        "for m in ['svp.core','svp.core.errors','svp.core.timeutil','svp.core.models','svp.core.paths','svp.core.io',"
        "'svp.core.config','svp.core.db','svp.core.testing','svp.core.context']:\n"
        "    importlib.import_module(m)\n"
        "assert set(os.listdir('.')) == before, 'files created on import'\n"
        "assert logging.getLogger('svp').handlers == [], 'svp logger configured on import'\n"
        "assert logging.getLogger().handlers == [], 'root logger configured on import'\n"
        "print('clean')\n"
    )
    res = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert res.returncode == 0 and "clean" in res.stdout, res.stderr


# -- run_awake: render timeouts count only awake time ---------------------------------------------------------------


def test_run_awake_returns_the_output_like_subprocess_run():
    import sys
    from svp.render.runner import run_awake

    p = run_awake([sys.executable, "-c", "print('hi'); import sys; sys.stderr.write('err')"], timeout=30, poll_s=0.2)
    assert p.returncode == 0 and p.stdout.strip() == "hi" and p.stderr == "err"


def test_run_awake_times_out_on_awake_time():
    import subprocess
    import sys
    from svp.render.runner import run_awake

    with pytest.raises(subprocess.TimeoutExpired):
        run_awake([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5, poll_s=0.1)


def test_run_awake_ignores_time_the_machine_slept():
    """A clock that jumps 10 minutes between polls (the laptop slept) must not count those minutes."""
    import sys
    from svp.render.runner import run_awake

    t = [0.0]

    def jumping_clock():
        t[0] += 600.0
        return t[0]

    p = run_awake([sys.executable, "-c", "import time; time.sleep(1.0); print('done')"], timeout=5, poll_s=0.1,
                  clock=jumping_clock)
    assert p.stdout.strip() == "done"
