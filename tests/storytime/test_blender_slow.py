"""Real Blender render of two shots at draft quality (slow; skipped when Blender is not installed)."""

from __future__ import annotations

import json
import subprocess
import struct
from pathlib import Path

import pytest
import yaml

from svp.core.config import StorytimeSettings
from svp.core.paths import REPO_ROOT, STUDIO_CONFIG
from svp.storytime.blender import render
from svp.storytime.models import Episode, SeriesBible

EXE = StorytimeSettings().blender_exe
pytestmark = [pytest.mark.slow, pytest.mark.skipif(not Path(EXE).is_file(), reason="Blender is not installed")]


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", head[16:24])


def test_draft_render_of_two_shots(tmp_path):
    ep = Episode.model_validate(json.loads((REPO_ROOT / "tests/fixtures/storytime/episode_sample.json").read_text("utf-8")))
    bible = SeriesBible.model_validate(yaml.safe_load((STUDIO_CONFIG / "storytime_bible.yaml").read_text("utf-8")))
    job = render.build_job(ep, bible, tmp_path / "scenes", "draft")
    job["only"] = ["shot_01_a.png", "shot_03_a.png"]  # medium + extreme close-up
    (tmp_path / "scenes").mkdir()
    job_path = tmp_path / "scenes" / "job.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    proc = subprocess.run(render.blender_command(EXE, job_path), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=300)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    for name in job["only"]:
        p = tmp_path / "scenes" / name
        assert p.stat().st_size > render.MIN_PNG_BYTES
        assert png_size(p) == (540, 960)
    assert not (tmp_path / "scenes" / "shot_00_a.png").exists()
