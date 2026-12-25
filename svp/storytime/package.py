"""Package a rendered episode for hand posting (PLAN D56): ``output/<YYYY-MM-DD>/<slug>/`` with

- ``main.mp4``    the main cut (Reels / Shorts): the render minus the shots marked ``extended``
- ``tiktok.mp4``  the full render, every shot, when it runs 61-75 s (TikTok's 1-minute-plus range)
- ``cover.png``   the cover frame (the rendered thumbnail, 1080x1920)
- ``caption.txt`` the short caption, the "Send this to the friend who ..." line, the hashtags

``final.mp4`` in the item dir is the full cut. The main cut drops the extended shots' time windows (the same windows the
render used, ``timeline.shot_windows``); every seam sits at a shot change and a line start, with a 20 ms audio fade so
the music bed does not click. Episodes written before D56 have no extended shots: their main cut is the render itself
and they get a TikTok cut only if the render already runs 61-75 s.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field

from pathlib import Path
from zoneinfo import ZoneInfo

from svp.core import Context
from svp.core.errors import PermanentError
from svp.core.io import read_model
from svp.render.runner import STDERR_TAIL_CHARS, RenderFailure, _find_tool, ffprobe
from svp.storytime.assemble.timeline import shot_windows
from svp.storytime.models import Episode, VoiceTrack

TIKTOK_RANGE_S = (61.0, 75.0)
SEAM_FADE_S = 0.02
FILES = ("main.mp4", "tiktok.mp4", "cover.png", "caption.txt")


@dataclass
class PackageResult:
    item_id: str
    dir: Path
    main_s: float
    tiktok_s: float | None              # None = no TikTok cut was written
    notes: list[str] = field(default_factory=list)


def extended_windows(episode: Episode, voice: VoiceTrack) -> list[tuple[float, float]]:
    """Time windows of the extended shots in the full render, merged when adjacent."""
    out: list[tuple[float, float]] = []
    for shot, (a, b) in zip(episode.shots, shot_windows(episode, voice), strict=True):
        if not shot.extended:
            continue
        if out and abs(out[-1][1] - a) < 1e-6:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def keep_segments(duration_s: float, cuts: list[tuple[float, float]], fps: int) -> list[tuple[float, float]]:
    """The complement of ``cuts`` in ``[0, duration_s]``, snapped to frame boundaries, empty pieces dropped."""
    snap = lambda t: round(round(t * fps) / fps, 6)  # noqa: E731
    keep, t = [], 0.0
    for a, b in sorted(cuts):
        a, b = snap(max(0.0, a)), snap(min(duration_s, b))
        if a - t >= 1.0 / fps:
            keep.append((t, a))
        t = max(t, b)
    end = snap(duration_s)
    if end - t >= 1.0 / fps:
        keep.append((t, end))
    return keep


def cut_filter(segments: list[tuple[float, float]]) -> str:
    """ffmpeg filter_complex that concatenates ``segments`` of input 0 (video + audio) into [v][a]."""
    parts, labels = [], []
    for k, (a, b) in enumerate(segments):
        d = b - a
        fade = SEAM_FADE_S if d > 4 * SEAM_FADE_S else 0.0
        afade = (f",afade=t=in:st=0:d={fade},afade=t=out:st={d - fade:.6f}:d={fade}" if fade else "")
        parts.append(f"[0:v]trim=start={a:.6f}:end={b:.6f},setpts=PTS-STARTPTS[v{k}]")
        parts.append(f"[0:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS{afade}[a{k}]")
        labels.append(f"[v{k}][a{k}]")
    parts.append(f"{''.join(labels)}concat=n={len(segments)}:v=1:a=1[v][a]")
    return ";".join(parts)


def cut_video(src: Path, dst: Path, segments: list[tuple[float, float]], fps: int) -> None:
    """Write ``dst`` = the ``segments`` of ``src`` back to back (H.264 CRF 18, AAC 192k)."""
    if not segments:
        raise PermanentError("nothing left to keep in the main cut")
    tmp = dst.with_name(dst.stem + ".tmp" + dst.suffix)
    cmd = [_find_tool("SVP_FFMPEG", "ffmpeg"), "-y", "-v", "error", "-i", str(src),
           "-filter_complex", cut_filter(segments), "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
           "-r", str(fps), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RenderFailure("cut", f"ffmpeg main cut failed: {proc.stderr.strip()[-STDERR_TAIL_CHARS:]}")
    tmp.replace(dst)


def caption_text(episode: Episode) -> str:
    """caption.txt: the short caption, the send-to-a-friend line (when the episode has one), the hashtags."""
    blocks = [episode.caption.strip()]
    if episode.send_to:
        blocks.append(episode.send_to.strip())
    blocks.append(" ".join(episode.hashtags))
    return "\n\n".join(b for b in blocks if b) + "\n"


def output_dir(ctx: Context, out_root: Path, slug: str) -> Path:
    today = ctx.now().astimezone(ZoneInfo(ctx.settings.timezone)).date()
    return Path(out_root) / today.isoformat() / slug


def package_episode(ctx: Context, item_id: str, out_root: Path) -> PackageResult:
    """Write the four files for a rendered item; returns where and what (``notes`` = anything the owner should know)."""
    item = ctx.db.get_item(item_id)
    if item is None:
        raise PermanentError(f"unknown item {item_id}")
    item_dir = ctx.paths.item_dir(item_id)
    final, thumb = item_dir / "final.mp4", item_dir / "thumb.jpg"
    if not final.is_file() or not thumb.is_file():
        raise PermanentError(f"{item_id} has no final.mp4 / thumb.jpg yet (status {item.status}); render it first")
    episode = read_model(item_dir / "episode.json", Episode)
    voice = read_model(item_dir / "voice.json", VoiceTrack)
    fps = ctx.settings.storytime.fps

    out = output_dir(ctx, out_root, item.slug)
    out.mkdir(parents=True, exist_ok=True)
    for name in FILES:  # a re-package replaces everything, so no stale TikTok cut survives
        (out / name).unlink(missing_ok=True)

    notes: list[str] = []
    full_s = ffprobe(final).duration_s
    lo, hi = TIKTOK_RANGE_S
    cuts = extended_windows(episode, voice)
    tiktok_s: float | None = None
    if cuts:
        cut_video(final, out / "main.mp4", keep_segments(full_s, cuts, fps), fps)
        shutil.copyfile(final, out / "tiktok.mp4")
        tiktok_s = full_s
        if not lo <= full_s <= hi:
            notes.append(f"TikTok cut runs {full_s:.1f}s, outside {lo:.0f}-{hi:.0f}s")
    else:
        shutil.copyfile(final, out / "main.mp4")
        if lo <= full_s <= hi:
            shutil.copyfile(final, out / "tiktok.mp4")
            tiktok_s = full_s
        else:
            notes.append(f"no extended shots (written before the two-cut format) and the render runs {full_s:.1f}s, "
                         f"so there is no {lo:.0f}-{hi:.0f}s TikTok cut")
    main_s = ffprobe(out / "main.mp4").duration_s

    from PIL import Image  # pillow: one 1080x1920 JPEG -> PNG

    with Image.open(thumb) as im:
        im.convert("RGB").save(out / "cover.png", optimize=True)
    (out / "caption.txt").write_text(caption_text(episode), encoding="utf-8")
    if not episode.send_to:
        notes.append("episode has no send-to-a-friend line (written before D56); caption.txt has none")
    return PackageResult(item_id=item_id, dir=out, main_s=main_s, tiktok_s=tiktok_s, notes=notes)
