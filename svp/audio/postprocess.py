"""Audio post-processing for narration lines: silence trim, loudness normalisation, WAV output."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
import soxr

SILENCE_THRESHOLD = 10 ** (-48 / 20)   # about -48 dBFS
KEEP_PAD_S = 0.05                      # leave 50 ms (<= 80 ms) of lead/tail
TARGET_LUFS = -16.0
PEAK_CEILING = 10 ** (-1 / 20)          # -1 dBFS


def resample(audio: np.ndarray, sr: int, target_sr: int) -> np.ndarray:
    """Resample mono float audio."""
    if sr == target_sr:
        return audio
    return soxr.resample(audio, sr, target_sr).astype(np.float32)


def trim_silence(audio: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    """Trim leading/trailing silence down to ``KEEP_PAD_S``. Returns ``(audio, seconds_removed_at_start)``."""
    win = max(1, int(0.005 * sr))
    n = len(audio) // win
    if n == 0:
        return audio, 0.0
    frames = np.abs(audio[: n * win]).reshape(n, win).max(axis=1)
    loud = np.flatnonzero(frames > SILENCE_THRESHOLD)
    if len(loud) == 0:
        return audio, 0.0
    pad = int(KEEP_PAD_S * sr)
    start = max(0, int(loud[0] * win) - pad)
    end = min(len(audio), int((loud[-1] + 1) * win) + pad)
    return audio[start:end], start / sr


def normalize_loudness(audio: np.ndarray, sr: int, target: float = TARGET_LUFS) -> np.ndarray:
    """Scale to ``target`` LUFS (skipped for audio too short to measure), peak-limited to -1 dBFS."""
    if len(audio) < int(0.4 * sr):
        padded = np.concatenate([audio, np.zeros(int(0.4 * sr) - len(audio), dtype=audio.dtype)])
    else:
        padded = audio
    try:
        loudness = pyln.Meter(sr).integrated_loudness(padded.astype(np.float64))
    except (ValueError, RuntimeError):
        return audio
    if not np.isfinite(loudness):
        return audio
    if len(audio) < int(0.4 * sr):
        # padding dilutes the measurement; compensate for the added silence
        loudness += 10 * np.log10(len(padded) / max(len(audio), 1))
    out = audio * float(10 ** ((target - loudness) / 20))
    peak = float(np.abs(out).max()) if len(out) else 0.0
    if peak > PEAK_CEILING:
        out = out * (PEAK_CEILING / peak)
    return out.astype(np.float32)


def write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    """Write mono PCM16 WAV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(audio, -1.0, 1.0), sr, subtype="PCM_16")
