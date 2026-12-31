"""Package a rendered episode for hand posting. ``finished/`` holds only what gets uploaded (owner, 2026-12-30):

- ``NNN-<slug>.mp4``  the short version, about 40-45 s, posted on every platform (the render minus any shots marked
                      ``extended``)
- ``NNN-<slug>.png``  the cover frame (the rendered thumbnail, 1080x1920)
- ``captions.txt``    one file for every episode: a ``=== NNN-<slug> ===`` section each, in episode order, holding
                      the YouTube title, then the short caption, the "Send this to ..." lines and the hashtags

With ``settings.storytime.long_cut`` on (for TikTok Creator Rewards, which pays only over a minute) ``NNN-<slug>.mp4``
is the short version (Reels / Shorts) and ``NNN-<slug>-tiktok.mp4`` is the full render, every shot, 61-75 s.

The short version drops the extended shots' time windows (the same windows the render used,
``timeline.shot_windows``); every seam sits at a shot change and a line start, with a 20 ms audio fade so the music bed
does not click.

NNN is the episode number, so the files sort in the order they were made and are easy to track while posting.
A re-package (a remake) keeps the number the episode already has and replaces its files and caption section; a new
episode gets the next number.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field

from pathlib import Path

from svp.core import Context
from svp.core.errors import PermanentError
from svp.core.io import read_model
from svp.render.runner import STDERR_TAIL_CHARS, RenderFailure, _find_tool, ffprobe
from svp.storytime.assemble.timeline import shot_windows
from svp.storytime.models import Episode, SeriesBible, VoiceTrack

TIKTOK_RANGE_S = (61.0, 75.0)   # long_cut only
SHORT_MAX_S = 50.0              # the short version aims for 40-45 s
SEAM_FADE_S = 0.02
CAPTIONS = "captions.txt"
NUMBERED = re.compile(r"^(\d{3,})-(.+?)(?:-tiktok)?\.(?:mp4|png)$")   # finished/012-<slug>.mp4
SECTION = re.compile(r"^=== (\S+) ===$", re.M)


@dataclass
class PackageResult:
    item_id: str
    video: Path                        # finished/NNN-<slug>.mp4
    main_s: float                      # the short version (video.mp4, or main.mp4 with long_cut)
    tiktok_s: float | None = None      # long_cut only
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


def caption_text(episode: Episode, bible: SeriesBible | None = None) -> str:
    """caption.txt: the short caption, the closing lines (the bible's ``caption_cta`` when set, else the episode's
    send-to-a-friend line), the hashtags (the bible's ``series_hashtag`` first, then the episode's, no repeats)."""
    blocks = [episode.caption.strip()]
    cta = [c.strip() for c in (bible.caption_cta if bible else []) if c.strip()]
    if cta:
        blocks.append("\n".join(cta))
    elif episode.send_to:
        blocks.append(episode.send_to.strip())
    series = series_tag(bible.series_hashtag) if bible else ""
    tags = ([series] if series else []) + [t for t in episode.hashtags if t.lower() != series.lower()]
    blocks.append(" ".join(tags))
    return "\n\n".join(b for b in blocks if b) + "\n"


YT_TITLE_MAX = 100   # YouTube's limit


def post_text(episode: Episode, bible: SeriesBible | None = None) -> str:
    """An episode's section of captions.txt: ``YouTube title: ...`` (the episode title; Shorts need one, the other
    platforms take only the caption), a blank line, then :func:`caption_text`."""
    title = " ".join(episode.title.split())[:YT_TITLE_MAX].rstrip()
    return f"YouTube title: {title}\n\n{caption_text(episode, bible)}"


def series_tag(tag: str) -> str:
    """``yourroommate`` / ``#YourRoommate`` -> ``#yourroommate`` ("" stays "")."""
    t = "".join(tag.split()).lstrip("#").lower()
    return f"#{t}" if t else ""


def episode_stem(out_root: Path, slug: str) -> str:
    """``NNN-<slug>``: the number the episode already has in ``out_root``, else the next after the highest one."""
    root, top = Path(out_root), 0
    if root.is_dir():
        for p in root.iterdir():
            m = NUMBERED.match(p.name)
            if not (p.is_file() and m):
                continue
            if m.group(2) == slug:
                return f"{m.group(1)}-{slug}"
            top = max(top, int(m.group(1)))
    return f"{top + 1:03d}-{slug}"


def read_captions(path: Path) -> dict[str, str]:
    """``captions.txt`` -> {stem: caption}; a missing file is empty."""
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    heads = list(SECTION.finditer(text))
    return {m.group(1): text[m.end():(heads[i + 1].start() if i + 1 < len(heads) else len(text))].strip()
            for i, m in enumerate(heads)}


def write_caption(path: Path, stem: str, caption: str) -> None:
    """Add or replace one episode's section in ``captions.txt``; sections stay in episode order."""
    sections = read_captions(path)
    sections[stem] = caption.strip()
    body = "\n\n".join(f"=== {k} ===\n{v}" for k, v in sorted(sections.items()))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(body + "\n", encoding="utf-8")
    tmp.replace(path)


def package_episode(ctx: Context, item_id: str, out_root: Path) -> PackageResult:
    """Write the video, cover and caption section for a rendered item; returns where and what (``notes`` = anything
    the owner should know)."""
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

    out = Path(out_root)
    out.mkdir(parents=True, exist_ok=True)
    stem = episode_stem(out, item.slug)
    short, tiktok, cover = out / f"{stem}.mp4", out / f"{stem}-tiktok.mp4", out / f"{stem}.png"
    for p in (short, tiktok, cover):  # a re-package replaces everything, so no stale cut survives
        p.unlink(missing_ok=True)

    notes: list[str] = []
    long_cut = ctx.settings.storytime.long_cut
    full_s = ffprobe(final).duration_s
    cuts = extended_windows(episode, voice)
    if cuts:
        cut_video(final, short, keep_segments(full_s, cuts, fps), fps)
    else:
        shutil.copyfile(final, short)
    main_s = ffprobe(short).duration_s
    tiktok_s: float | None = None
    if long_cut:
        shutil.copyfile(final, tiktok)
        tiktok_s = full_s
        lo, hi = TIKTOK_RANGE_S
        if not lo <= full_s <= hi:
            notes.append(f"TikTok cut runs {full_s:.1f}s, outside {lo:.0f}-{hi:.0f}s (Creator Rewards needs over 60 s)")
    elif main_s > SHORT_MAX_S:
        notes.append(f"the video runs {main_s:.1f}s; the short version aims for 40-45 s")

    from PIL import Image  # pillow: one 1080x1920 JPEG -> PNG

    with Image.open(thumb) as im:
        im.convert("RGB").save(cover, optimize=True)
    from svp.storytime.stages import load_bible

    bible = load_bible(ctx)
    write_caption(out / CAPTIONS, stem, post_text(episode, bible))
    if not episode.send_to and not bible.caption_cta:
        notes.append("episode has no send-to-a-friend line; its caption has none")
    return PackageResult(item_id=item_id, video=short, main_s=main_s, tiktok_s=tiktok_s, notes=notes)
