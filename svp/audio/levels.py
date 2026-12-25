"""Loudness, short-term energy and energy peaks."""

from __future__ import annotations

import numpy as np
import pyloudnorm as pyln

SILENCE_LUFS = -70.0


def integrated_lufs(audio: np.ndarray, sr: int) -> float:
    """Integrated loudness in LUFS (clamped to -70 for silence / very short audio)."""
    if len(audio) < int(0.4 * sr):
        return SILENCE_LUFS
    try:
        value = float(pyln.Meter(sr).integrated_loudness(audio.astype(np.float64)))
    except (ValueError, RuntimeError):
        return SILENCE_LUFS
    return value if np.isfinite(value) else SILENCE_LUFS

