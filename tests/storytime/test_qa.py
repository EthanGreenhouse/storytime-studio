"""Storytime QA on tiny lavfi-generated 1080x1920 videos (needs ffmpeg + ffprobe on PATH)."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from svp.core.models import QAReport
from svp.core.testing import make_context
from svp.storytime import qa

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not on PATH")

ITEM = "story_qa-test"


def make_video(path, *, seconds=4.0, audio="sine", volume=2.4, black=False, fps=30, size="1080x1920"):
    """A moving test pattern (or black) with a sine tone (or silence)."""
    src = f"color=c=black:s={size}:r={fps}" if black else f"testsrc2=s={size}:r={fps}"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{src}:d={seconds}"]
    if audio == "sine":
        cmd += ["-f", "lavfi", "-i", f"sine=f=440:d={seconds}", "-af", f"volume={volume}"]
    elif audio == "silent":
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono:d={seconds}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio != "none":
        cmd += ["-c:a", "aac", "-shortest"]
    subprocess.run([*cmd, str(path)], check=True)


@pytest.fixture()
def ctx(tmp_path):
    return make_context(tmp_path, settings_overrides={
        "runner": {"pipeline": "storytime"}, "storytime": {"min_episode_s": 3.0, "max_episode_s": 6.0}})


def setup_item(ctx, **video):
    d = ctx.paths.item_dir(ITEM)
    make_video(d / "final.mp4", **video)
    (d / "thumb.jpg").write_bytes(b"\xff\xd8jpg")
    (d / "voice.json").write_text(json.dumps({"audio": "voice.wav", "duration_s": video.get("seconds", 4.0), "lines": []}))
    return d


def statuses(report: QAReport) -> dict[str, str]:
    return {c.name: c.status for c in report.checks}


def test_good_video_passes_and_qa_json_is_written(ctx):
    d = setup_item(ctx)
    report = qa.check(ITEM, ctx)
    assert report.verdict == "pass", [c for c in report.checks if c.status != "pass"]
    assert {"video_format", "fps", "duration", "voice_duration", "audio_present", "loudness", "clipping",
            "black_frames", "frozen_frames", "thumbnail"} <= set(statuses(report))
    assert QAReport.model_validate_json((d / "qa.json").read_text("utf-8")) == report


def test_unusual_length_only_warns(ctx):
    setup_item(ctx, seconds=1.5)
    report = qa.check(ITEM, ctx)
    assert statuses(report)["duration"] == "warn"   # length is a creative choice, not a broken file


def test_silent_video_fails(ctx):
    setup_item(ctx, audio="silent")
    report = qa.check(ITEM, ctx)
    assert report.verdict == "fail" and statuses(report)["loudness"] == "fail"
    assert "silent" in next(c for c in report.checks if c.name == "loudness").detail


def test_missing_audio_stream_fails(ctx):
    setup_item(ctx, audio="none")
    assert statuses(qa.check(ITEM, ctx))["audio_present"] == "fail"


def test_clipped_audio_fails(ctx):
    setup_item(ctx, volume=8.5)
    report = qa.check(ITEM, ctx)
    assert statuses(report)["clipping"] == "fail"


def test_black_video_fails(ctx):
    setup_item(ctx, black=True)
    report = qa.check(ITEM, ctx)
    assert statuses(report)["black_frames"] == "fail"


def test_wrong_size_and_voice_mismatch_and_missing_thumb(ctx):
    d = setup_item(ctx, size="540x960")
    (d / "voice.json").write_text(json.dumps({"audio": "voice.wav", "duration_s": 9.0, "lines": []}))
    (d / "thumb.jpg").unlink()
    s = statuses(qa.check(ITEM, ctx))
    assert s["video_format"] == "fail" and s["voice_duration"] == "fail" and s["thumbnail"] == "fail"


def test_missing_final_mp4_fails(ctx):
    ctx.paths.item_dir(ITEM)
    report = qa.check(ITEM, ctx)
    assert report.verdict == "fail" and report.checks[0].name == "final_mp4"
