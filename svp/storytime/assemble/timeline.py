"""Pure timeline math: shots, captions, SFX cues -> ``story_spec.json`` for the Remotion ``StoryShort`` composition.

Time base: seconds on the voice track (``voice.wav`` starts with a short lead-in of silence, so shot 0 begins at 0).
A shot is on screen from the start of its first line to the start of the next shot's first line; the last shot runs to
the end of the voice plus :data:`TAIL_S`.
"""

from __future__ import annotations

import math
import random
import re
import zlib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from svp.core.config import StorytimeSettings
from svp.core.errors import PermanentError
from svp.core.paths import REPO_ROOT
from svp.storytime.models import Episode, SceneManifest, Shot, VoiceTrack

from .sfx_gen import sfx_path

TAIL_S = 0.6
WORD_HOLD_S = 0.12      # a caption stays this long past its last word
MAX_JOIN_GAP_S = 0.35   # a caption holds until the next one starts when the gap is at most this
MUSIC_DIR = REPO_ROOT / "assets" / "music" / "storytime"   # optional bed: any *.wav / *.mp3 here

# Lip-sync: a word opens the mouth half-open / open / half-open, ~0.1 s per state, closed between words.
MOUTH_STEP_S = 0.22      # target length of one mouth state inside a long word
MOUTH_SHORT_S = 0.40     # a word shorter than this is one "half" state (the usual, understated talking shape)
MOUTH_MEDIUM_S = 0.65    # shorter than this: half / open / half (30 / 40 / 30 %); longer: alternating half/open steps
MOUTH_MIN_STATE_S = 2 / 15   # no mouth state shorter than 2 frames at 15 fps (scaled to the render fps)
# Blinks: the first one 0.5-3.5 s into the shot, then every 2.5-5 s, each 3-4 frames on the "blink" variant.
BLINK_FIRST_S = (0.5, 3.5)
BLINK_EVERY_S = (2.5, 5.0)
BLINK_FRAMES = (3, 4)
BLINK_KEY = "blink"

_STRIP = ".,!?;:\"'()[]{}-—–…"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpecOverlay(_M):
    kind: str
    label: str = ""
    value: str = ""
    # kind "elapsed": the readout ticks from elapsed_from to elapsed_to (both in elapsed_unit) over the shot; None =
    # the value could not be parsed and is shown as is.
    elapsed_from: float | None = None
    elapsed_to: float | None = None
    elapsed_unit: str = ""


class SpecSegment(_M):
    """``[start_s, end_s)`` on the voice timeline during which ``image`` (a key of the shot's ``variants``) is shown."""

    start_s: float
    end_s: float
    image: str


class SpecEmote(_M):
    """A looping emote sprite at one character's head. ``x``/``y`` = head centre as a fraction of the frame,
    ``r`` = head radius as a fraction of the frame width (the head anchor of the shot, at rest)."""

    kind: str
    char: str
    x: float
    y: float
    r: float


class SpecTag(_M):
    """Short text floating above one character's head for the whole shot (a GPA, a price). Same anchor as an emote."""

    text: str
    char: str
    x: float
    y: float
    r: float


class SpecShot(_M):
    index: int
    start_s: float
    end_s: float
    frames: list[str]            # absolute image paths (1 or 2)
    switch_s: float | None = None  # when the second frame replaces the first (absolute, on the voice timeline)
    effect: str = "none"
    overlay: SpecOverlay | None = None
    header: str | None = None
    variants: dict[str, str] = Field(default_factory=dict)   # key -> absolute image path ("<id>:half", "<id>:open", "blink")
    segments: list[SpecSegment] = Field(default_factory=list)  # non-overlapping, sorted; outside them frames[0]/[1] show
    # Motion (animated manifests only; stills shots keep the defaults and so look exactly as before)
    move: str = "none"           # resolved camera move: none|push_in|pull_out|pan_left|pan_right|drift_up (never "auto")
    sequence: str | None = None  # absolute printf pattern ("C:/.../f_%04d.png"), frames numbered from 0
    sequence_fps: int | None = None
    frame_count: int | None = None
    emotes: list[SpecEmote] = Field(default_factory=list)
    tags: list[SpecTag] = Field(default_factory=list)


class SpecHeader(_M):
    """A yellow chapter title on screen from ``start_s`` to ``end_s`` (consecutive shots with the same header)."""

    text: str
    start_s: float
    end_s: float


class SpecMusic(_M):
    path: str
    gain_db: float


class SpecWord(_M):
    text: str
    emphasis: bool = False
    start_s: float
    end_s: float


class SpecCaption(_M):
    start_s: float
    end_s: float
    words: list[SpecWord]


class SpecHook(_M):
    """The whole first line as a text card from frame 0 until line 0 has been spoken; replaces its word captions."""

    text: str
    start_s: float
    end_s: float
    # vertical band of shot 0's heads in px of the 1080x1920 frame (hair to chin); the card keeps clear of it.
    heads_top: float | None = None
    heads_bottom: float | None = None


class SpecSfx(_M):
    name: str
    path: str
    at_s: float
    gain_db: float


class SpecThumb(_M):
    shot: int
    title: str


class StorySpec(_M):
    version: str = "1.0"
    fps: int
    width: int = 1080
    height: int = 1920
    duration_s: float
    title: str
    voice_path: str
    shots: list[SpecShot] = Field(min_length=1)
    captions: list[SpecCaption]
    sfx: list[SpecSfx]
    headers: list[SpecHeader] = Field(default_factory=list)
    music: SpecMusic | None = None
    watermark: str | None = None  # channel handle shown small at the top of the video (never on the thumbnail)
    hook: SpecHook | None = None  # the opening line as on-screen text (sound-off viewers decide in the first second)
    thumbnail: SpecThumb


def _norm(word: str) -> str:
    return word.strip(_STRIP).lower()


def shot_windows(episode: Episode, voice: VoiceTrack) -> list[tuple[float, float]]:
    """``(start_s, end_s)`` for every shot; contiguous, starting at 0, ending at voice end + TAIL_S."""
    first_line = {ln.index: ln for ln in voice.lines}
    starts = [0.0]
    for shot in episode.shots[1:]:
        starts.append(first_line[shot.lines[0]].start_s)
    end = voice.duration_s + TAIL_S
    return [(s, starts[i + 1] if i + 1 < len(starts) else end) for i, s in enumerate(starts)]


HOOK_HOLD_S = 0.25  # the hook card stays this long after line 0 ends (never into line 1)


def heads_band(anchors: dict, width: int = 1080, height: int = 1920) -> tuple[float, float] | None:
    """(top, bottom) px of all heads in a shot, hair to chin, from the scene's head anchors; None without anchors."""
    if not anchors:
        return None
    tops = [a.y * height - 1.3 * a.r * width for a in anchors.values()]
    bottoms = [a.y * height + 1.1 * a.r * width for a in anchors.values()]
    return round(min(tops), 1), round(max(bottoms), 1)


def build_hook(episode: Episode, voice: VoiceTrack, heads: tuple[float, float] | None = None) -> SpecHook | None:
    """The hook card: line 0's text on screen from 0 s until just after it is spoken."""
    lines = sorted(voice.lines, key=lambda x: x.index)
    if not lines or lines[0].index != 0 or not episode.hook.strip():
        return None
    end = lines[0].end_s + HOOK_HOLD_S
    if len(lines) > 1:
        end = min(end, lines[1].start_s)
    top, bottom = heads if heads else (None, None)
    return SpecHook(text=episode.hook.strip(), start_s=0.0, end_s=round(max(end, 1.0), 4), heads_top=top,
                    heads_bottom=bottom)


def build_captions(episode: Episode, voice: VoiceTrack, words_per_caption: int,
                   skip_lines: frozenset[int] = frozenset()) -> list[SpecCaption]:
    """Group each line's words ``words_per_caption`` at a time, timed to the spoken words; emphasis words flagged.
    Lines in ``skip_lines`` get no captions (the hook card already shows line 0)."""
    n = max(1, words_per_caption)
    caps: list[SpecCaption] = []
    emphasis_by_line = {ln.index: {_norm(w) for phrase in ln.emphasis for w in phrase.split()} for ln in episode.lines}
    for lt in voice.lines:
        if lt.index in skip_lines:
            continue
        emph = emphasis_by_line.get(lt.index, set())
        groups = [lt.words[i:i + n] for i in range(0, len(lt.words), n)]
        next_line_start = next((x.start_s for x in voice.lines if x.index == lt.index + 1), None)
        for gi, g in enumerate(groups):
            start = g[0].start_s
            if gi + 1 < len(groups):
                nxt = groups[gi + 1][0].start_s
                end = nxt if nxt - g[-1].end_s <= MAX_JOIN_GAP_S else g[-1].end_s + WORD_HOLD_S
            else:
                end = g[-1].end_s + WORD_HOLD_S
                if next_line_start is not None:
                    end = min(end, next_line_start)
            end = max(end, start + 0.05)
            caps.append(SpecCaption(
                start_s=round(start, 4), end_s=round(end, 4),
                words=[SpecWord(text=w.word, emphasis=_norm(w.word) in emph, start_s=w.start_s, end_s=w.end_s)
                       for w in g]))
    return caps


def build_sfx(episode: Episode, windows: list[tuple[float, float]], settings: StorytimeSettings,
              sfx_base: Path | None = None) -> list[SpecSfx]:
    """One cue per shot with a catalog SFX other than "none", at the shot start; the file must exist."""
    cues: list[SpecSfx] = []
    for shot, (start, _) in zip(episode.shots, windows, strict=True):
        p = sfx_path(shot.sfx, base=sfx_base)
        if p is None:
            continue
        if not p.is_file():
            raise PermanentError(f"sfx file missing for {shot.sfx!r}: {p} (run python -m svp.storytime.assemble.sfx_gen)")
        cues.append(SpecSfx(name=shot.sfx, path=str(p), at_s=round(start, 4), gain_db=settings.sfx_volume_db))
    return cues


def pick_thumbnail(episode: Episode) -> int:
    """Shot index for the thumbnail: the base frame of shot 0 (the title is drawn over it in the header style)."""
    return 0


# -- headers, elapsed readouts, music ----------------------------------------------------------------------------------


def header_runs(episode: Episode, windows: list[tuple[float, float]]) -> list[SpecHeader]:
    """One run per stretch of consecutive shots with the same (case-insensitive) header; ``None`` ends a run."""
    runs: list[SpecHeader] = []
    cur: str | None = None
    for shot, (start, end) in zip(episode.shots, windows, strict=True):
        text = (shot.header or "").strip().upper()
        if not text:
            cur = None
            continue
        if cur == text and runs:
            runs[-1].end_s = round(end, 4)
        else:
            runs.append(SpecHeader(text=text, start_s=round(start, 4), end_s=round(end, 4)))
            cur = text
    return runs


_UNITS = (  # (regex alternative, canonical display unit, seconds)
    (r"s|secs?|seconds?", "sec", 1.0),
    (r"m|mins?|minutes?", "min", 60.0),
    (r"h|hrs?|hours?", "hrs", 3600.0),
    (r"d|days?", "days", 86400.0),
)
_ELAPSED_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*([a-z]+)\s*$", re.I)


def parse_elapsed(value: str) -> tuple[float, str] | None:
    """``'40 min'`` -> ``(40.0, 'min')``, ``'3 hrs'`` -> ``(3.0, 'hrs')``; ``None`` when it isn't a number + time unit."""
    m = _ELAPSED_RE.match(value or "")
    if not m:
        return None
    num = float(m.group(1).replace(",", "."))
    word = m.group(2).lower()
    for pattern, unit, _ in _UNITS:
        if re.fullmatch(pattern, word):
            return num, unit
    return None


def _unit_seconds(unit: str) -> float:
    return next(sec for _, u, sec in _UNITS if u == unit)


def elapsed_ticks(values: list[str]) -> list[tuple[float, float, str] | None]:
    """For a list of ``elapsed`` values in shot order (``None`` = that shot has no elapsed overlay), the
    ``(from, to, unit)`` of each: ticking from the previous shot's value when it directly precedes (same run) and is not
    larger, else from 0. Unparseable values give ``None``."""
    out: list[tuple[float, float, str] | None] = []
    prev_s: float | None = None  # previous shot's end value in seconds, while the run continues
    for v in values:
        if v is None:
            prev_s = None
            out.append(None)
            continue
        parsed = parse_elapsed(v)
        if parsed is None:
            prev_s = None
            out.append(None)
            continue
        num, unit = parsed
        to_s = num * _unit_seconds(unit)
        start = prev_s / _unit_seconds(unit) if prev_s is not None and prev_s <= to_s else 0.0
        out.append((round(start, 4), num, unit))
        prev_s = to_s
    return out


def pick_music(item_id: str, music_dir: Path | None = None) -> Path | None:
    """A music bed from ``assets/music/storytime`` (deterministic per item), or ``None`` when the folder has none."""
    d = MUSIC_DIR if music_dir is None else Path(music_dir)
    files = sorted(p for p in d.glob("*") if p.suffix.lower() in (".wav", ".mp3")) if d.is_dir() else []
    return files[zlib.crc32(item_id.encode()) % len(files)] if files else None


# -- lip-sync + blinks ------------------------------------------------------------------------------------------------


def word_mouth_states(start_s: float, end_s: float) -> list[tuple[float, float, str]]:
    """``(start, end, "half"|"open")`` states for one spoken word, in order.

    Calm talking: "half" is the usual shape and "open" is reserved for longer (stressed) words. A short word is one half
    state; a medium word is half / open / half (30 / 40 / 30 %); a long word alternates half, open, half, ... in ~0.22 s
    steps (an odd count, so it starts and ends half-open). The short close between words and the 2-frame minimum are
    applied per frame by ``mouth_frames``."""
    d = end_s - start_s
    if d <= 0:
        return []
    if d < MOUTH_SHORT_S:
        return [(start_s, end_s, "half")]
    if d < MOUTH_MEDIUM_S:
        cuts = (0.0, 0.3, 0.7, 1.0)
        return [(start_s + cuts[i] * d, start_s + cuts[i + 1] * d, "open" if i == 1 else "half") for i in range(3)]
    k = max(3, round(d / MOUTH_STEP_S))
    k += 1 - k % 2  # odd
    step = d / k
    return [(start_s + i * step, start_s + (i + 1) * step, "open" if i % 2 else "half") for i in range(k)]


def _merge_short_runs(out: list[int], min_run: int, *, stretch: bool) -> None:
    """In place: every non-closed run shorter than ``min_run`` frames takes its neighbour's state, or (``stretch``) grows
    into the closed frames after it when it is isolated."""
    n = len(out)
    for _ in range(4):
        changed = False
        k = 0
        while k < n:
            if out[k] == 0:
                k += 1
                continue
            j = k
            while j < n and out[j] == out[k]:
                j += 1
            if j - k < min_run:
                if j < n and out[j] != 0:
                    v = out[j]
                elif k > 0 and out[k - 1] != 0:
                    v = out[k - 1]
                else:
                    v = None
                if v is not None:
                    for q in range(k, j):
                        out[q] = v
                    changed = True
                elif stretch:
                    for q in range(j, min(n, k + min_run)):
                        out[q] = out[k]
                    changed = True
                j = max(j, k + 1)
            k = j
        if not changed:
            break


def mouth_frames(words: list[tuple[float, float]], t0: float, n: int, fps: float) -> list[int]:
    """Mouth state (0 closed / 1 half / 2 open) of ``n`` frames, frame ``k`` at time ``t0 + k / fps``.

    Samples ``word_mouth_states``, then (1) merges any non-closed run shorter than ``MOUTH_MIN_STATE_S`` (2 frames at
    15 fps) into its neighbour, or stretches an isolated one into the following closed frames, and (2) puts a one-frame
    close between two words that would otherwise run together (when that leaves the earlier word at least 2 frames)."""
    out = [0] * n
    min_run = max(1, round(fps * MOUTH_MIN_STATE_S))
    spans: list[tuple[int, int]] = []
    for ws, we in words:
        first = last = None
        for a, b, name in word_mouth_states(ws, we):
            for k in range(max(0, math.ceil((a - t0) * fps - 1e-6)), min(n, math.ceil((b - t0) * fps - 1e-6))):
                out[k] = 2 if name == "open" else 1
                first = k if first is None else first
                last = k
        if first is not None:
            spans.append((first, last))
    _merge_short_runs(out, min_run, stretch=True)
    for (f0, l0), (f1, _l1) in zip(spans, spans[1:], strict=False):  # a one-frame close between running-together words
        if f1 <= l0 + 1 and l0 >= 2 and out[l0] != 0 and out[l0 - 1] != 0 and out[l0 - 2] != 0 and l0 + 1 < n and out[l0 + 1] != 0:
            out[l0] = 0
    _merge_short_runs(out, min_run, stretch=False)
    return out


def shot_segments(*, start_s: float, end_s: float, fps: int, words: list[tuple[float, float]], variants: set[str],
                  speaker: str | None, seed: int) -> list[SpecSegment]:
    """Which variant image shows when, for one shot (everything not covered shows the base frame).

    ``words`` are the ``(start, end)`` of every word spoken by the on-screen ``speaker`` within the shot; mouth states
    use ``<speaker>:half|open`` (a missing state falls back to the other one, neither = no mouth movement). Blinks use
    the ``blink`` variant: deterministic from ``seed``, never overlapping an open mouth. Boundaries snap to the frame
    grid, so the result is exactly what the renderer shows."""
    f0, f1 = round(start_s * fps), round(end_s * fps)
    if f1 <= f0:
        return []
    keys: dict[str, str | None] = {}
    if speaker:
        half, opn = f"{speaker}:half", f"{speaker}:open"
        keys = {"half": half if half in variants else (opn if opn in variants else None),
                "open": opn if opn in variants else (half if half in variants else None)}
    paint: list[str | None] = [None] * (f1 - f0)

    def put(sf: int, ef: int, key: str) -> None:
        for f in range(max(sf, f0), min(ef, f1)):
            paint[f - f0] = key

    open_frames: set[int] = set()
    for i, st in enumerate(mouth_frames(words, f0 / fps, f1 - f0, fps)):
        key = keys.get("open" if st == 2 else "half") if st else None
        if key:
            paint[i] = key
            if st == 2:
                open_frames.add(f0 + i)
    if BLINK_KEY in variants:
        rng = random.Random(seed)
        t = start_s + rng.uniform(*BLINK_FIRST_S)
        while t < end_s - 0.2:
            n = rng.choice(BLINK_FRAMES)
            sf = round(t * fps)
            for _ in range(8):  # slide past any open-mouth frame
                hit = [f for f in range(sf, sf + n) if f in open_frames]
                if not hit:
                    break
                sf = max(hit) + 1
            if sf + n <= f1 - 1:
                put(sf, sf + n, BLINK_KEY)
            t = sf / fps + rng.uniform(*BLINK_EVERY_S)
    segs: list[SpecSegment] = []
    i = 0
    while i < len(paint):
        if paint[i] is None:
            i += 1
            continue
        j = i
        while j < len(paint) and paint[j] == paint[i]:
            j += 1
        segs.append(SpecSegment(start_s=round((f0 + i) / fps, 4), end_s=round((f0 + j) / fps, 4), image=paint[i]))
        i = j
    return segs


# -- camera moves + image sequences --------------------------------------------------------------------------------

AUTO_MOVES = ("push_in", "push_in", "pan_left", "push_in", "pan_right", "drift_up", "push_in", "pull_out")


def resolve_move(move: str, *, item_id: str, index: int, phone: bool, animated: bool, enabled: bool = True) -> str:
    """The concrete camera move of a shot. ``auto`` picks a subtle move deterministically from (item, shot index)
    (mostly push-ins, now and then a drift). Phone-call shots are always locked; stills manifests never move; with
    moves disabled (``settings.camera_moves`` off) every shot is a static cut, so the frame is never upscaled."""
    if phone or not animated or not enabled:
        return "none"
    if move != "auto":
        return move
    return AUTO_MOVES[zlib.crc32(f"{item_id}:move:{index}".encode()) % len(AUTO_MOVES)]


def sequence_frame_at(t_in_shot_s: float, sequence_fps: int, frame_count: int) -> int:
    """Sequence frame shown ``t_in_shot_s`` seconds into the shot: frame k from k / fps on, held between, clamped.
    (Mirrored by ``sequenceFrame`` in ``renderer/src/storytime/motion.ts``.)"""
    return min(frame_count - 1, max(0, math.floor(t_in_shot_s * sequence_fps + 1e-6)))


def _words_of_speaker(shot: Shot, speaker_ids: set[str], voice: VoiceTrack) -> tuple[str | None, list[tuple[float, float]]]:
    """The on-screen character who speaks in this shot, and the word times of their lines (one speaker per shot is the
    norm; if two on-screen characters speak, the first speaker is animated)."""
    by_index = {lt.index: lt for lt in voice.lines}
    speaker: str | None = None
    words: list[tuple[float, float]] = []
    for li in shot.lines:
        lt = by_index.get(li)
        if lt is None or lt.speaker not in speaker_ids:
            continue
        if speaker is None:
            speaker = lt.speaker
        if lt.speaker == speaker:
            words.extend((w.start_s, w.end_s) for w in lt.words)
    return speaker, words


def build_spec(item_dir: Path, episode: Episode, voice: VoiceTrack, scenes: SceneManifest,
               settings: StorytimeSettings, *, sfx_base: Path | None = None, music_dir: Path | None = None) -> StorySpec:
    """Assemble the full render spec (absolute paths; every referenced image must exist)."""
    item_dir = Path(item_dir)
    scene_by_shot = {s.index: s for s in scenes.shots}
    missing = [s.index for s in episode.shots if s.index not in scene_by_shot]
    if missing:
        raise PermanentError(f"scenes.json has no frames for shots {missing}")
    windows = shot_windows(episode, voice)
    animated = scenes.mode == "animated"
    elapsed = elapsed_ticks([s.overlay.value if s.overlay.kind == "elapsed" else None for s in episode.shots])
    shots: list[SpecShot] = []
    for shot, (start, end), tick in zip(episode.shots, windows, elapsed, strict=True):
        sc = scene_by_shot[shot.index]
        frames = [str((item_dir / f).resolve()) for f in sc.frames]
        variants = {k: str((item_dir / v).resolve()) for k, v in sc.variants.items()}
        absent = [f for f in [*frames, *variants.values()] if not Path(f).is_file()]
        if absent:
            raise PermanentError(f"scene frames missing: {absent}")
        ov = shot.overlay
        switch = round((start + end) / 2, 4) if len(frames) == 2 else None
        segments: list[SpecSegment] = []
        if ov.kind != "phone_call" and variants and not (animated and sc.sequence):  # a phone call replaces the picture
            speaker, words = _words_of_speaker(shot, {c.id for c in shot.characters}, voice)
            segments = shot_segments(
                start_s=start, end_s=switch if switch is not None else end, fps=settings.fps, words=words,
                variants=set(variants), speaker=speaker, seed=zlib.crc32(f"{episode.item_id}:{shot.index}".encode()))
        phone = ov.kind == "phone_call"
        seq_fields: dict = {}
        emotes: list[SpecEmote] = []
        tags: list[SpecTag] = []
        if animated:
            if sc.sequence and not phone:
                first, last = (str((item_dir / (sc.sequence % k)).resolve()) for k in (0, sc.frame_count - 1))
                absent = [f for f in (first, last) if not Path(f).is_file()]
                if absent:
                    raise PermanentError(f"scene sequence frames missing: {absent}")
                seq_fields = {"sequence": str((item_dir / sc.sequence).resolve()), "sequence_fps": sc.sequence_fps,
                              "frame_count": sc.frame_count}
            if not phone:
                emotes = [SpecEmote(kind=c.emote, char=c.id, x=sc.anchors[c.id].x, y=sc.anchors[c.id].y,
                                    r=sc.anchors[c.id].r)
                          for c in shot.characters if c.emote != "none" and c.id in sc.anchors]
                tags = [SpecTag(text=c.tag, char=c.id, x=sc.anchors[c.id].x, y=sc.anchors[c.id].y, r=sc.anchors[c.id].r)
                        for c in shot.characters if c.tag and c.id in sc.anchors]
        if seq_fields:
            variants = {}  # the sequence already has mouths and blinks baked in
        move = resolve_move(shot.move, item_id=episode.item_id, index=shot.index, phone=phone, animated=animated,
                            enabled=settings.camera_moves)
        overlay = None
        if ov.kind != "none":
            overlay = SpecOverlay(kind=ov.kind, label=ov.label, value=ov.value)
            if ov.kind == "elapsed" and tick:
                overlay.elapsed_from, overlay.elapsed_to, overlay.elapsed_unit = tick
        effect = shot.effect
        if shot.index == 0 and effect == "none" and settings.open_punch and not phone:
            effect = "zoom_out"  # a short settle so the first second moves (static cuts otherwise)
        shots.append(SpecShot(
            index=shot.index, start_s=round(start, 4), end_s=round(end, 4), frames=frames, switch_s=switch,
            effect=effect, overlay=overlay, header=(shot.header or "").strip().upper() or None,
            variants=variants, segments=segments, move=move, emotes=emotes, tags=tags, **seq_fields))
    hook = build_hook(episode, voice, heads_band(scene_by_shot[episode.shots[0].index].anchors)) \
        if settings.hook_card else None
    music_file = pick_music(episode.item_id, music_dir)
    music_db = settings.music_volume_db
    music = SpecMusic(path=str(music_file.resolve()), gain_db=music_db) if music_file and math.isfinite(music_db) else None
    return StorySpec(
        fps=settings.fps, width=1080, height=1920,
        duration_s=round(windows[-1][1], 4), title=episode.title,
        voice_path=str((item_dir / voice.audio).resolve()), shots=shots,
        captions=build_captions(episode, voice, settings.caption_words,
                                skip_lines=frozenset({0}) if hook else frozenset()),
        sfx=build_sfx(episode, windows, settings, sfx_base),
        headers=header_runs(episode, windows), music=music, watermark=settings.watermark.strip() or None, hook=hook,
        thumbnail=SpecThumb(shot=pick_thumbnail(episode), title=episode.title))
