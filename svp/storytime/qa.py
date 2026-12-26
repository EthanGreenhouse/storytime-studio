"""Post-render QA for storytime episodes.

``check(item_id, ctx) -> QAReport`` writes ``<item>/qa.json`` and returns the report; ``svp make`` runs it after the
render (studio mode). Checks (all local, no LLM): final.mp4 probes (h264, 1080x1920, fps), duration within
storytime.min_episode_s..max_episode_s (a warning) and within 1 s of voice.json duration, audio present and not clipped
(peak <= -0.5 dBFS, integrated loudness -18..-10 LUFS), no long black/frozen stretch (> 2 s), thumb.jpg present.

ffmpeg / ffprobe come from PATH (``shutil.which``) or the ``SVP_FFMPEG`` / ``SVP_FFPROBE`` env overrides.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from svp.core import Context
from svp.core.errors import PermanentError
from svp.core.io import read_json, write_json_atomic
from svp.core.models import QACheck, QAReport

W, H = 1080, 1920
DURATION_TOLERANCE_S = 1.0
PEAK_MAX_DBFS = -0.5
LUFS_MIN, LUFS_MAX = -18.0, -10.0
LUFS_FAIL_MARGIN = 4.0           # loudness this far outside the band fails instead of warning
SILENT_LUFS = -60.0              # integrated loudness below this counts as silence
STRETCH_S = 2.0                  # black / frozen stretches at least this long are flagged
FPS_TOLERANCE = 1.0

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_Status = Literal["pass", "warn", "fail"]


def _binary(name: str, env_var: str) -> str:
    override = os.environ.get(env_var)
    found = override or shutil.which(name)
    if not found:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            hits = sorted(Path(local, "Microsoft", "WinGet", "Packages").glob(f"Gyan.FFmpeg*/*/bin/{name}.exe"))
            found = str(hits[-1]) if hits else None
    if not found:
        raise PermanentError(f"{name} not found; install FFmpeg or set {env_var}")
    return found


def _probe(path: Path) -> dict:
    cmd = [_binary("ffprobe", "SVP_FFPROBE"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
           str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=_NO_WINDOW)
    if proc.returncode != 0:
        raise PermanentError(f"ffprobe failed for {path}: {proc.stderr.strip()[-300:]}")
    return json.loads(proc.stdout or "{}")


def _fps(video: dict) -> float:
    num, _, den = str(video.get("avg_frame_rate", "0/1")).partition("/")
    try:
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


_FLOAT = r"(-?\d+(?:\.\d+)?|-inf|inf)"


def _num(text: str) -> float:
    if text.endswith("inf"):
        return -1e9 if text.startswith("-") else 1e9
    return float(text)


def _analyze(path: Path) -> dict:
    """One ffmpeg pass: ebur128 loudness + true peak, blackdetect, freezedetect."""
    cmd = [_binary("ffmpeg", "SVP_FFMPEG"), "-hide_banner", "-nostats", "-loglevel", "info", "-i", str(path),
           "-vf", f"blackdetect=d={STRETCH_S}:pic_th=0.98,freezedetect=n=-60dB:d={STRETCH_S}",
           "-af", "ebur128=peak=true", "-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=_NO_WINDOW)
    err = proc.stderr or ""
    if proc.returncode != 0:
        raise PermanentError(f"ffmpeg analysis failed for {path}: {err.strip()[-300:]}")
    out: dict = {"lufs": None, "peak": None, "black": [], "frozen": []}
    m = re.search(r"Integrated loudness:\s*\n\s*I:\s*" + _FLOAT + r"\s*LUFS", err)
    if m:
        out["lufs"] = _num(m.group(1))
    m = re.search(r"True peak:\s*\n\s*Peak:\s*" + _FLOAT + r"\s*dBFS", err)
    if m:
        out["peak"] = _num(m.group(1))
    for m in re.finditer(r"black_start:(\S+)\s+black_end:(\S+)\s+black_duration:(\S+)", err):
        out["black"].append((float(m.group(1)), float(m.group(3))))
    starts = [float(x) for x in re.findall(r"lavfi\.freezedetect\.freeze_start:\s*(\S+)", err)]
    durs = [float(x) for x in re.findall(r"lavfi\.freezedetect\.freeze_duration:\s*(\S+)", err)]
    out["frozen"] = list(zip(starts, durs, strict=False))
    return out


def _check(name: str, ok: bool, detail: str, *, bad: _Status = "fail", at: list[float] | None = None,
           value: float | None = None) -> QACheck:
    return QACheck(name=name, status="pass" if ok else bad, detail=detail, at_s=at, value=value)


def check(item_id: str, ctx: Context) -> QAReport:
    """Run every storytime QA check on ``<item>/final.mp4``; writes and returns ``qa.json``."""
    d = ctx.paths.items / item_id
    cfg = ctx.settings.storytime
    video = d / "final.mp4"
    checks: list[QACheck] = []
    if not video.is_file():
        checks.append(QACheck(name="final_mp4", status="fail", detail="final.mp4 is missing"))
        return _finish(ctx, d, item_id, checks)

    info = _probe(video)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    if v is None:
        checks.append(QACheck(name="video", status="fail", detail="no video stream"))
        return _finish(ctx, d, item_id, checks)
    duration = float(info.get("format", {}).get("duration") or v.get("duration") or 0.0)
    width, height, codec, fps = int(v.get("width", 0)), int(v.get("height", 0)), v.get("codec_name", "?"), _fps(v)

    checks.append(_check("video_format", codec == "h264" and (width, height) == (W, H),
                         f"{codec} {width}x{height} (want h264 {W}x{H})"))
    checks.append(_check("fps", abs(fps - cfg.fps) <= FPS_TOLERANCE, f"{fps:.2f} fps (want {cfg.fps})", value=fps))
    checks.append(_check("duration", cfg.min_episode_s <= duration <= cfg.max_episode_s,
                         f"{duration:.1f}s (usual {cfg.min_episode_s:.0f}-{cfg.max_episode_s:.0f}s)", bad="warn", value=duration))
    try:
        voice_s = float(read_json(d / "voice.json")["duration_s"])
    except (PermanentError, KeyError, TypeError, ValueError):
        voice_s = None
    if voice_s is not None:
        gap = duration - voice_s
        checks.append(_check("voice_duration", abs(gap) <= DURATION_TOLERANCE_S,
                             f"video {duration:.1f}s vs voice {voice_s:.1f}s ({gap:+.1f}s)", value=gap))
    checks.append(_check("audio_present", has_audio, "audio stream present" if has_audio else "no audio stream"))

    stats = _analyze(video)
    if has_audio:
        lufs, peak = stats["lufs"], stats["peak"]
        if lufs is None or lufs < SILENT_LUFS:
            checks.append(QACheck(name="loudness", status="fail", detail="audio is silent", value=lufs))
        else:
            if lufs < LUFS_MIN - LUFS_FAIL_MARGIN or lufs > LUFS_MAX + LUFS_FAIL_MARGIN:
                status: _Status = "fail"
            elif lufs < LUFS_MIN or lufs > LUFS_MAX:
                status = "warn"
            else:
                status = "pass"
            checks.append(QACheck(name="loudness", status=status, value=lufs,
                                  detail=f"{lufs:.1f} LUFS (want {LUFS_MIN:.0f} to {LUFS_MAX:.0f})"))
        if peak is not None:
            checks.append(_check("clipping", peak <= PEAK_MAX_DBFS, f"true peak {peak:.1f} dBFS (max {PEAK_MAX_DBFS})",
                                 value=peak))
    black = [(s, dur) for s, dur in stats["black"] if dur >= STRETCH_S]
    checks.append(_check("black_frames", not black,
                         "no black stretch" if not black else f"black for {max(x[1] for x in black):.1f}s",
                         at=[round(s, 2) for s, _ in black] or None))
    frozen = [(s, dur) for s, dur in stats["frozen"] if dur >= STRETCH_S]
    checks.append(_check("frozen_frames", not frozen,
                         "no frozen stretch" if not frozen else f"frozen for {max(x[1] for x in frozen):.1f}s",
                         at=[round(s, 2) for s, _ in frozen] or None))
    thumb = d / "thumb.jpg"
    checks.append(_check("thumbnail", thumb.is_file() and thumb.stat().st_size > 0,
                         "thumb.jpg present" if thumb.is_file() else "thumb.jpg missing"))
    return _finish(ctx, d, item_id, checks)


def _finish(ctx: Context, item_dir: Path, item_id: str, checks: list[QACheck]) -> QAReport:
    statuses = {c.status for c in checks}
    verdict: _Status = "fail" if "fail" in statuses else "warn" if "warn" in statuses else "pass"
    report = QAReport(item_id=item_id, created_at=ctx.now(), verdict=verdict, checks=checks)
    item_dir.mkdir(parents=True, exist_ok=True)
    write_json_atomic(item_dir / "qa.json", report)
    ctx.log.info("storytime QA %s: %s", item_id, verdict)
    return report
