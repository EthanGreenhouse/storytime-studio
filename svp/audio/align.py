"""Align TTS output timings to the known script words."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from .normalize import SpokenWord

MIN_WORD_S = 0.02


def _key(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def align_to_script(
    script: list[SpokenWord],
    timed: list[tuple[str, float, float]],
    duration: float,
) -> list[tuple[str, float, float]]:
    """Return ``(original_word, start, end)`` for every script word, in order, within ``duration``.

    ``timed`` holds ``(word, start, end)`` tokens from the TTS engine or ASR. Each script word is
    split into its spoken words; those are matched to ``timed`` with ``difflib`` and unmatched
    spoken words are linearly interpolated between their matched neighbours (or the audio bounds).
    A script word spans from its first to its last spoken word.
    """
    ref: list[str] = []
    owner: list[int] = []
    for idx, sw in enumerate(script):
        parts = sw.spoken_words or [sw.original]
        for p in parts:
            ref.append(_key(p))
            owner.append(idx)
    n = len(ref)
    starts: list[float | None] = [None] * n
    ends: list[float | None] = [None] * n

    hyp_keys = [_key(w) for w, _, _ in timed]
    matcher = SequenceMatcher(a=ref, b=hyp_keys, autojunk=False)
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            _, s, e = timed[block.b + k]
            starts[block.a + k], ends[block.a + k] = s, e

    _interpolate(starts, ends, duration, ref)

    out: list[tuple[str, float, float]] = []
    cursor = 0.0
    for idx, sw in enumerate(script):
        sel = [i for i in range(n) if owner[i] == idx]
        s = min(starts[i] for i in sel)  # type: ignore[type-var]
        e = max(ends[i] for i in sel)    # type: ignore[type-var]
        s = max(s, cursor)
        e = max(e, s + MIN_WORD_S)
        out.append((sw.original, s, e))
        cursor = e
    return _clamp(out, duration)


def _interpolate(starts: list[float | None], ends: list[float | None], duration: float, ref: list[str]) -> None:
    """Fill gaps in place, distributing time proportionally to word length."""
    n = len(starts)
    i = 0
    while i < n:
        if starts[i] is not None:
            i += 1
            continue
        j = i
        while j < n and starts[j] is None:
            j += 1
        left = ends[i - 1] if i > 0 else 0.0
        right = starts[j] if j < n else duration
        left = float(left)  # type: ignore[arg-type]
        right = float(max(right, left))  # type: ignore[arg-type]
        weights = [max(len(ref[k]), 1) for k in range(i, j)]
        total = sum(weights)
        t = left
        for k, w in zip(range(i, j), weights, strict=True):
            span = (right - left) * w / total
            starts[k], ends[k] = t, t + span
            t += span
        i = j


def _clamp(words: list[tuple[str, float, float]], duration: float) -> list[tuple[str, float, float]]:
    """Force ``0 <= start < end <= duration`` and monotonic order."""
    n = len(words)
    if n == 0:
        return words
    min_w = min(MIN_WORD_S, duration / (2 * n))
    out: list[tuple[str, float, float]] = []
    prev_end = 0.0
    for i, (w, s, e) in enumerate(words):
        latest_start = duration - min_w * (n - i)  # leave room for the remaining words
        s = min(max(s, prev_end, 0.0), max(latest_start, 0.0))
        e = min(max(e, s + min_w), duration - min_w * (n - i - 1))
        e = max(e, s + min_w * 0.5)
        out.append((w, round(s, 4), round(e, 4)))
        prev_end = out[-1][2]
    return out
