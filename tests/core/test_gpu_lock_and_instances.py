"""PLAN D25: the machine-wide GPU lock and instance roots (SVP_HOME)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from svp.core.gpu_lock import GpuBusy, gpu_lock
from svp.core.paths import REPO_ROOT, Paths, default_root

HOLDER = """
import sys, time
sys.path.insert(0, {repo!r})
from svp.core.gpu_lock import gpu_lock
with gpu_lock(path={path!r}):
    print("held", flush=True)
    time.sleep(3)
"""


def test_second_process_waits_then_times_out(tmp_path: Path):
    lock = tmp_path / "gpu.lock"
    p = subprocess.Popen([sys.executable, "-c", HOLDER.format(repo=str(REPO_ROOT), path=str(lock))],
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "held"
        with pytest.raises(GpuBusy):
            with gpu_lock(timeout_s=0.5, poll_s=0.1, path=lock):
                pass
        p.wait(timeout=10)
        with gpu_lock(timeout_s=2, poll_s=0.1, path=lock):  # free again once the holder exits
            pass
    finally:
        p.kill()


def test_lock_is_reentrant_across_sequential_blocks(tmp_path: Path):
    lock = tmp_path / "gpu.lock"
    for _ in range(3):
        with gpu_lock(timeout_s=1, path=lock):
            pass


def test_default_root_and_code_root(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("SVP_HOME", raising=False)
    assert default_root() == REPO_ROOT / "instances" / "storytime"
    monkeypatch.setenv("SVP_HOME", "instances/storytime")
    assert default_root() == REPO_ROOT / "instances" / "storytime"
    monkeypatch.setenv("SVP_HOME", str(tmp_path))
    assert default_root() == tmp_path
    assert default_root("instances/other") == REPO_ROOT / "instances" / "other"   # a --root flag wins
    paths = Paths(tmp_path)
    assert paths.db_path == tmp_path / "data" / "svp.db" and paths.config == tmp_path / "config"
    assert paths.code == REPO_ROOT and paths.schema_sql == REPO_ROOT / "contracts" / "db" / "schema.sql"
