"""Procedural music bed for storytime episodes (numpy only, deterministic, no samples, no licences).

``python -m svp.storytime.assemble.music_gen`` writes ``assets/music/storytime/soft_bed.mp3``: a calm lo-fi pad that
sits under the narrator. Slow four-chord progression (Fmaj7 - Em7 - Dm7 - Cmaj7, two bars each at 72 BPM), soft
detuned sine/triangle pads with long attacks and releases, a quiet sine bass per chord, a gentle low-pass. No drums,
no melody: nothing percussive or tuneful competes with a speaking voice.

The loop is 80 s (12 chords = 3 rounds of the progression; rounds 2 and 3 add a soft 9th on top), exactly 2400 video
frames at 30 fps, so Remotion's ``<Html5Audio loop>`` restarts it on a frame boundary. Every note is written into a
circular buffer (a release that runs past the end wraps round to the start) and the low-pass is a circular FFT filter,
so the last sample flows straight into the first: the seam has no click and no gap. Peak -3 dBFS; the mix gain
(``storytime.music_volume_db``) sets the level under the voice.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from svp.core.paths import REPO_ROOT
from svp.render.runner import _find_tool

SR = 44100
BPM = 72.0
BARS_PER_CHORD = 2
CHORD_S = BARS_PER_CHORD * 4 * 60.0 / BPM          # 6.667 s = 294000 samples = 200 frames at 30 fps
PEAK_DBFS = -3.0
OUT = REPO_ROOT / "assets" / "music" / "storytime" / "soft_bed.mp3"

# (bass, pad voicing, soft colour note) as MIDI numbers; descending, smooth voice leading, all in C major.
# The colour note sounds an octave up, from the second round on.
PROGRESSION: list[tuple[int, tuple[int, ...], int]] = [
    (41, (53, 57, 60, 64), 67),   # Fmaj7  (+ G4, the 9th)
    (40, (52, 55, 59, 62), 67),   # Em7   (+ G4: the 9th, F#, is out of key; the 3rd stays open)
    (38, (50, 53, 57, 60), 64),   # Dm7   (+ E4, the 9th)
    (36, (48, 55, 59, 64), 62),   # Cmaj7 (+ D4, the 9th)
]


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _triangle(phase: np.ndarray) -> np.ndarray:
    """Triangle wave, phase in cycles."""
    return 4 * np.abs((phase % 1.0) - 0.5) - 1


def _envelope(n: int, attack: int, release: int, *, equal_power: bool = False) -> np.ndarray:
    """Attack, flat hold, release (``n`` samples in all). Raised-cosine ramps, or quarter-sine ramps when
    ``equal_power`` (an attack and a release of the same length then crossfade at constant power: no dip)."""
    env = np.ones(n)
    a, r = np.arange(attack) / attack, np.arange(release) / release
    if equal_power:
        env[:attack] = np.sin(0.5 * np.pi * a)
        env[n - release:] *= np.cos(0.5 * np.pi * r)
    else:
        env[:attack] = 0.5 - 0.5 * np.cos(np.pi * a)
        env[n - release:] *= 0.5 + 0.5 * np.cos(np.pi * r)
    return env


def _add_circular(buf: np.ndarray, sig: np.ndarray, start: int) -> None:
    """Add ``sig`` (n, 2) into ``buf`` from sample ``start``, wrapping round the end (the loop is circular)."""
    idx = (start + np.arange(len(sig))) % len(buf)
    np.add.at(buf, idx, sig)


def _pad_note(midi: float, n: int, rng: np.random.Generator, level: float) -> np.ndarray:
    """One pad note, stereo: three slightly detuned voices (sine + a little triangle) spread left/right."""
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    for cents, pan in ((-4.0, 0.25), (0.0, 0.5), (4.0, 0.75)):
        ph = _hz(midi + cents / 100) * t + rng.random()
        v = 0.75 * np.sin(2 * np.pi * ph) + 0.25 * _triangle(ph)
        out[:, 0] += v * np.cos(pan * np.pi / 2)
        out[:, 1] += v * np.sin(pan * np.pi / 2)
    return out * level / 3


def _bass_note(midi: float, n: int, rng: np.random.Generator, level: float) -> np.ndarray:
    """Round sine bass (plus a touch of 2nd harmonic so small speakers hint at it), centred, slowly fading."""
    t = np.arange(n) / SR
    ph = _hz(midi) * t + rng.random()
    v = np.sin(2 * np.pi * ph) + 0.25 * np.sin(4 * np.pi * ph)
    v *= 0.85 + 0.15 * np.exp(-t / 3.0)
    return np.stack([v, v], axis=1) * level * np.sqrt(0.5)


def _filter_circular(x: np.ndarray, lowpass_hz: float, highpass_hz: float) -> np.ndarray:
    """Gentle 2nd-order-like low-pass and high-pass magnitude shaping in the frequency domain (circular)."""
    spec = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    lp = 1 / np.sqrt(1 + (f / lowpass_hz) ** 4)
    with np.errstate(divide="ignore"):
        hp = 1 / np.sqrt(1 + (highpass_hz / np.maximum(f, 1e-9)) ** 4)
    return np.fft.irfft(spec * (lp * hp)[:, None], n=len(x), axis=0)


def make_bed(chords: int = 12, seed: int = 7) -> np.ndarray:
    """The loop as float stereo (n, 2), peak at ``PEAK_DBFS``; ``chords`` x 6.667 s long."""
    rng = np.random.default_rng(seed)
    chord_n = round(CHORD_S * SR)
    total = chord_n * chords
    buf = np.zeros((total, 2))
    xfade = round(2.0 * SR)      # chord-to-chord crossfade, centred on the bar line, constant power
    for i in range(chords):
        bass, voicing, colour = PROGRESSION[i % len(PROGRESSION)]
        rnd = i // len(PROGRESSION)
        start = i * chord_n - xfade // 2
        n = chord_n + xfade          # this chord's release overlaps the next chord's attack exactly
        env = _envelope(n, xfade, xfade, equal_power=True)[:, None]
        for k, midi in enumerate(voicing):
            _add_circular(buf, _pad_note(midi, n, rng, 0.22 if k else 0.26) * env, start)
        if rnd >= 1:  # later rounds open up with a soft 9th on top
            _add_circular(buf, _pad_note(colour + 12, n, rng, 0.07 if rnd == 1 else 0.055) * env, start)
        bx = round(0.6 * SR)         # the bass changes quicker, but also at constant power
        benv = _envelope(chord_n + bx, bx, bx, equal_power=True)[:, None]
        _add_circular(buf, _bass_note(bass, chord_n + bx, rng, 0.30) * benv, i * chord_n - bx // 2)
    x = _filter_circular(buf, lowpass_hz=1500.0, highpass_hz=45.0)
    return x * (10 ** (PEAK_DBFS / 20) / np.max(np.abs(x)))


def write_wav(path: Path, x: np.ndarray) -> None:
    pcm = (np.clip(x, -1, 1) * 32767).round().astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def write_mp3(path: Path, x: np.ndarray, bitrate: str = "160k") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "bed.wav"
        write_wav(wav, x)
        subprocess.run([_find_tool("SVP_FFMPEG", "ffmpeg"), "-y", "-v", "error", "-i", str(wav), "-c:a", "libmp3lame",
                        "-b:a", bitrate, "-map_metadata", "-1", str(path)], check=True)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--chords", type=int, default=12, help="loop length in chords (6.667 s each)")
    args = ap.parse_args(argv)
    x = make_bed(args.chords)
    if args.out.suffix.lower() == ".wav":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        write_wav(args.out, x)
    else:
        write_mp3(args.out, x)
    print(f"wrote {args.out} ({len(x) / SR:.2f} s)")


if __name__ == "__main__":
    main()
