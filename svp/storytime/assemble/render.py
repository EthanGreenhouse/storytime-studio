"""Assemble a storytime episode: ``voice.json`` + ``scenes.json`` -> ``story_spec.json`` -> ``final.mp4`` + ``thumb.jpg``.

The render runs ``renderer/src/storytime/render.mjs`` (Remotion ``StoryShort`` + ``StoryThumb``) inside ``gpu_lock()``.
Errors follow ``svp/render/runner.py``: a bad spec or missing asset is a ``PermanentError``; a render failure is a
``RetryableError`` the first time and a ``PermanentError`` when the same failure repeats (signature kept in
``<item_dir>/render_fail.txt``).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from svp.core.config import RenderSettings, StorytimeSettings
from svp.core.errors import PermanentError, RetryableError
from svp.core.gpu_lock import gpu_lock
from svp.core.io import write_json_atomic
from svp.core.paths import REPO_ROOT
from svp.render.runner import STDERR_TAIL_CHARS, MediaInfo, RenderFailure, _node_bin, ffprobe, reencode
from svp.storytime.models import Episode, SceneManifest, SeriesBible, VoiceTrack, validate_cast

from . import timeline

log = logging.getLogger("svp.storytime.assemble")

MAX_BYTES = 45 * 1024 * 1024
DURATION_TOLERANCE_S = 0.25

# render(spec_path, out, thumb, *, renderer_dir, render_settings) -> None; raises RenderFailure / PermanentError
RenderFn = Callable[..., None]


def run_node_render(spec_path: Path, out: Path, thumb: Path, *, renderer_dir: Path,
                    render_settings: RenderSettings) -> None:
    """Run the storytime Remotion script. Raises ``PermanentError`` (setup) or ``RenderFailure`` (the run)."""
    if not (renderer_dir / "node_modules").is_dir():
        raise PermanentError("run: cd renderer && npm ci")
    script = renderer_dir / "src" / "storytime" / "render.mjs"
    if not script.is_file():
        raise PermanentError(f"storytime renderer entry point missing: {script}")
    cmd = [_node_bin(render_settings), str(script), "--spec", str(spec_path), "--out", str(out), "--thumb", str(thumb),
           "--concurrency", str(render_settings.concurrency), "--crf", str(render_settings.crf)]
    try:
        proc = subprocess.run(cmd, cwd=renderer_dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=render_settings.timeout_s)
    except subprocess.TimeoutExpired as exc:
        raise RenderFailure("timeout", f"renderer timed out after {render_settings.timeout_s}s") from exc
    result: dict | None = None
    for line in reversed((proc.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                result = json.loads(line)
            except json.JSONDecodeError:
                continue
            break
    if proc.returncode != 0 or not result or not result.get("ok"):
        err = (result or {}).get("error") or "no result line from renderer"
        tail = (proc.stderr or "")[-STDERR_TAIL_CHARS:].strip()
        raise RenderFailure(f"node:{proc.returncode}:{re.sub(r'[0-9]+', '#', str(err))[:160]}",
                            f"renderer exit {proc.returncode}: {err}\n--- stderr tail ---\n{tail}")


def verify(spec: timeline.StorySpec, video: Path, thumb: Path) -> MediaInfo:
    """Check the render against the spec (duration, size, fps, codecs, thumbnail)."""
    if not video.is_file():
        raise RenderFailure("missing-output", f"renderer did not produce {video.name}")
    if not thumb.is_file():
        raise RenderFailure("missing-thumb", f"renderer did not produce {thumb.name}")
    info = ffprobe(video)
    problems = []
    if abs(info.duration_s - spec.duration_s) > DURATION_TOLERANCE_S:
        problems.append(f"duration {info.duration_s:.2f}s != spec {spec.duration_s:.2f}s")
    if (info.width, info.height) != (spec.width, spec.height):
        problems.append(f"size {info.width}x{info.height}")
    if abs(info.fps - spec.fps) > 0.01:
        problems.append(f"fps {info.fps:.3f} != {spec.fps}")
    if info.video_codec != "h264":
        problems.append(f"video codec {info.video_codec}")
    if info.audio_codec != "aac":
        problems.append(f"audio codec {info.audio_codec}")
    if problems:
        raise RenderFailure("verify:" + ";".join(re.sub(r"[\d.]+", "#", p) for p in problems),
                            "output verification failed: " + "; ".join(problems))
    t = ffprobe(thumb)
    if (t.width, t.height) != (1080, 1920):
        raise RenderFailure("thumb-size", f"thumbnail is {t.width}x{t.height}, expected 1080x1920")
    return info


def _load(path: Path, model):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PermanentError(f"{path.name} not found in {path.parent}") from exc
    except ValidationError as exc:
        raise PermanentError(f"{path.name} invalid: {exc}") from exc


def assemble_episode(item_dir: Path, episode: Episode, bible: SeriesBible, settings: StorytimeSettings, *,
                     render: RenderFn | None = None, render_settings: RenderSettings | None = None,
                     renderer_dir: Path | None = None, lock: bool | None = None) -> Path:
    """Render ``<item_dir>/final.mp4`` + ``thumb.jpg`` from ``voice.json`` and ``scenes.json``; returns the video path.

    ``render`` defaults to the real Remotion run (inside ``gpu_lock()``); a custom function (tests) is not locked unless
    ``lock=True``.
    """
    item_dir = Path(item_dir).resolve()
    problems = validate_cast(episode, bible)
    if problems:
        raise PermanentError("episode does not match the cast: " + "; ".join(problems))
    voice = _load(item_dir / "voice.json", VoiceTrack)
    scenes = _load(item_dir / "scenes.json", SceneManifest)
    spec = timeline.build_spec(item_dir, episode, voice, scenes, settings)
    if not settings.min_episode_s <= spec.duration_s <= settings.max_episode_s:
        log.warning("episode runs %.1fs, outside %.0f-%.0fs", spec.duration_s, settings.min_episode_s,
                    settings.max_episode_s)
    spec_path = item_dir / "story_spec.json"
    write_json_atomic(spec_path, spec.model_dump(mode="json"))

    rs = render_settings or RenderSettings()
    rdir = renderer_dir or REPO_ROOT / "renderer"
    fn = render or run_node_render
    out, thumb = item_dir / "final.mp4", item_dir / "thumb.jpg"
    out_tmp, thumb_tmp = out.with_name("final.tmp.mp4"), thumb.with_name("thumb.tmp.jpg")
    for p in (out_tmp, thumb_tmp):
        p.unlink(missing_ok=True)
    try:
        use_lock = (render is None) if lock is None else lock
        if use_lock:
            with gpu_lock():
                fn(spec_path, out_tmp, thumb_tmp, renderer_dir=rdir, render_settings=rs)
        else:
            fn(spec_path, out_tmp, thumb_tmp, renderer_dir=rdir, render_settings=rs)
        info = verify(spec, out_tmp, thumb_tmp)
        if info.size_bytes > MAX_BYTES:
            small = out_tmp.with_name("final.small.mp4")
            try:
                reencode(out_tmp, small, rs.crf + 4)
                os.replace(small, out_tmp)
            finally:
                small.unlink(missing_ok=True)
            info = verify(spec, out_tmp, thumb_tmp)
            if info.size_bytes > MAX_BYTES:
                raise RenderFailure("oversize", f"output is {info.size_bytes / 1e6:.1f} MB; limit 45 MB")
        os.replace(out_tmp, out)
        os.replace(thumb_tmp, thumb)
    except RenderFailure as failure:
        _fail(item_dir, failure)
    finally:
        for p in (out_tmp, thumb_tmp):
            p.unlink(missing_ok=True)
    (item_dir / "render_fail.txt").unlink(missing_ok=True)
    log.info("assembled %s: %.1fs %.1f MB", item_dir.name, info.duration_s, info.size_bytes / 1e6)
    return out


def _fail(item_dir: Path, failure: RenderFailure):
    """First failure -> RetryableError; the same failure again -> PermanentError."""
    marker = item_dir / "render_fail.txt"
    previous = marker.read_text(encoding="utf-8").strip() if marker.is_file() else None
    marker.write_text(failure.signature, encoding="utf-8")
    if previous == failure.signature:
        raise PermanentError(f"render failed twice with the same error: {failure.detail}") from failure
    raise RetryableError(failure.detail) from failure
