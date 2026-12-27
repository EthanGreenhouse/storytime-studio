"""Shared media helpers for the storytime render (studio mode): tool lookup, ffprobe, re-encode, failure type.

The clip renderer that used to live here (render_spec.json -> Remotion ``Short``) was removed with the clip pipeline
(studio mode); it is in the ``archive-before-strip`` tag."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from svp.core import PermanentError
from svp.core.config import RenderSettings

STDERR_TAIL_CHARS = 1500


def run_awake(cmd: list[str], *, timeout: float, cwd: Path | str | None = None, poll_s: float = 5.0,
              clock: Callable[[], float] = time.monotonic, **_: object) -> subprocess.CompletedProcess:
    """``subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)``, except that the timeout counts only
    time the computer was awake: a laptop that sleeps mid-render no longer fails the render on wake-up.

    The clock is read every ``poll_s`` seconds; a gap much longer than that means the machine slept, and only one
    poll interval of it is counted. Raises ``subprocess.TimeoutExpired`` (with the output so far) after ``timeout``
    awake seconds. Extra keyword arguments (``capture_output``, ``text``, ...) are accepted for drop-in use."""
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")
    awake, last = 0.0, clock()
    while True:
        try:
            out, err = proc.communicate(timeout=poll_s)
            return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        except subprocess.TimeoutExpired:
            now = clock()
            step, last = now - last, now
            awake += step if step <= poll_s * 4 else poll_s   # a long gap = the machine slept
            if awake > timeout:
                proc.kill()
                out, err = proc.communicate()
                raise subprocess.TimeoutExpired(cmd, timeout, output=out, stderr=err) from None


class RenderFailure(Exception):
    """A render/verification failure. ``signature`` identifies 'the same error' across attempts."""

    def __init__(self, signature: str, detail: str) -> None:
        super().__init__(detail)
        self.signature = signature
        self.detail = detail


@dataclass
class MediaInfo:
    """Subset of ffprobe output the verifier cares about."""

    duration_s: float
    width: int
    height: int
    fps: float
    video_codec: str
    audio_codec: str | None
    audio_sample_rate: int | None
    size_bytes: int


# --------------------------------------------------------------------------- tools


def _find_tool(env_var: str, name: str) -> str:
    override = os.environ.get(env_var)
    if override:
        return override
    found = shutil.which(name)
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:  # winget installs FFmpeg here without always updating the current shell's PATH
        for hit in sorted(Path(local, "Microsoft", "WinGet", "Packages").glob(f"Gyan.FFmpeg*/*/bin/{name}.exe")):
            return str(hit)
    raise PermanentError(f"{name} not found; install FFmpeg or set {env_var}")


def _node_bin(settings: RenderSettings) -> str:
    override = os.environ.get("SVP_NODE")
    if override:
        return override
    found = shutil.which(settings.node_bin)
    if found:
        return found
    default = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe"
    if default.exists():
        return str(default)
    raise PermanentError(f"node not found (settings.render.node_bin={settings.node_bin!r}); install Node or set SVP_NODE")


def ffprobe(path: Path) -> MediaInfo:
    """Probe a media file (video or image) with ffprobe."""
    proc = subprocess.run(
        [_find_tool("SVP_FFPROBE", "ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0:
        raise RenderFailure("ffprobe", f"ffprobe failed on {path.name}: {proc.stderr.strip()[-300:]}")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise RenderFailure("no-video", f"{path.name} has no video stream")
    num, _, den = str(video.get("r_frame_rate", "0/1")).partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    fmt = data.get("format", {})
    return MediaInfo(
        duration_s=float(fmt.get("duration") or video.get("duration") or 0.0),
        width=int(video.get("width", 0)),
        height=int(video.get("height", 0)),
        fps=fps,
        video_codec=str(video.get("codec_name", "")),
        audio_codec=str(audio["codec_name"]) if audio else None,
        audio_sample_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
        size_bytes=int(fmt.get("size") or path.stat().st_size),
    )


def reencode(src: Path, dst: Path, crf: int) -> None:
    """Re-encode ``src`` to ``dst`` (H.264 High, AAC copied) at the given CRF to shrink it."""
    cmd = [
        _find_tool("SVP_FFMPEG", "ffmpeg"), "-y", "-v", "error", "-i", str(src),
        "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-crf", str(crf), "-preset", "medium",
        "-c:a", "copy", "-movflags", "+faststart", str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    if proc.returncode != 0:
        raise RenderFailure("reencode", f"ffmpeg re-encode failed: {proc.stderr.strip()[-STDERR_TAIL_CHARS:]}")
