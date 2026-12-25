"""Procedural storytime sound effects (numpy only, deterministic, no licences).

``python -m svp.storytime.assemble.sfx_gen`` writes every generated catalog SFX into ``assets/sfx/<name>.wav``: mono,
48 kHz, 16-bit, peak -1 dBFS (``whoosh.wav`` is a recorded file, not generated). :func:`sfx_path` maps a catalog name
to its file.
"""

from __future__ import annotations

import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from svp.core.paths import REPO_ROOT
from svp.storytime import catalog as C

SR = 48000
PEAK = 10 ** (-1 / 20)
BASE_DIR = REPO_ROOT / "assets" / "sfx"
def _t(dur: float) -> np.ndarray:
    return np.arange(int(SR * dur)) / SR


def _noise(dur: float, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(int(SR * dur))


def _band(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Zero-phase band-pass (smooth skirts) by spectral shaping."""
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    shape = 1 / (1 + (lo / np.maximum(f, 1.0)) ** 4) / (1 + (f / hi) ** 4)
    return np.fft.irfft(spec * shape, len(x))


def _lowpass(x: np.ndarray, hz: float) -> np.ndarray:
    return _band(x, 1.0, hz)


def _saw(phase: np.ndarray) -> np.ndarray:
    return 2 * (phase % 1.0) - 1


def _phase(freq: np.ndarray) -> np.ndarray:
    return np.cumsum(freq) / SR


def _env(t: np.ndarray, attack: float, decay: float) -> np.ndarray:
    return np.minimum(1.0, t / max(attack, 1e-4)) * np.exp(-t / decay)


def _finish(x: np.ndarray) -> np.ndarray:
    x = x - float(np.mean(x))
    n_in, n_out = int(0.002 * SR), int(0.008 * SR)
    x[:n_in] *= np.linspace(0, 1, n_in)
    x[-n_out:] *= np.linspace(1, 0, n_out)
    x = x / max(1e-9, float(np.max(np.abs(x)))) * PEAK
    return x.astype(np.float32)


def _place(buf: np.ndarray, sig: np.ndarray, at_s: float) -> None:
    i = int(at_s * SR)
    n = min(len(sig), len(buf) - i)
    if n > 0:
        buf[i:i + n] += sig[:n]


def make_ding() -> np.ndarray:
    t = _t(1.0)
    x = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t / d)
            for f, a, d in ((1320, 1.0, 0.30), (2640, 0.35, 0.18), (3960, 0.12, 0.10), (1330, 0.5, 0.32)))
    return _finish(x)


def make_boing() -> np.ndarray:
    t = _t(0.75)
    freq = 190 + 170 * np.sin(2 * np.pi * 6.5 * t) * np.exp(-3.2 * t) + 90 * np.exp(-6 * t)
    ph = _phase(freq)
    x = (np.sin(2 * np.pi * ph) + 0.4 * np.sin(4 * np.pi * ph) + 0.15 * np.sin(6 * np.pi * ph)) * np.exp(-2.6 * t)
    return _finish(x)


def make_record_scratch() -> np.ndarray:
    t = _t(0.7)
    freq = 900 * np.exp(-t * 5.5) + 60
    x = _saw(_phase(freq)) * _env(t, 0.005, 0.28)
    scratch = _band(_noise(0.7, 3), 500, 6000) * (0.55 + 0.45 * np.sin(2 * np.pi * 38 * t)) * np.exp(-t / 0.3)
    return _finish(0.6 * x + 0.9 * _band(scratch, 300, 7000))


def make_crowd_gasp() -> np.ndarray:
    t = _t(1.2)
    n = sum(_band(_noise(1.2, s), 450 + 40 * s, 2600) for s in range(1, 5))
    env = np.minimum(1.0, t / 0.22) ** 1.5 * np.exp(-np.maximum(t - 0.25, 0) / 0.35)
    formant = 0.6 + 0.4 * np.sin(2 * np.pi * 2.0 * t)
    return _finish(n * env * formant)


def make_crowd_cheer() -> np.ndarray:
    dur = 2.0
    t = _t(dur)
    rng = np.random.default_rng(21)
    bed = sum(_band(_noise(dur, s), 400, 3800) for s in range(10, 14))
    claps = np.zeros_like(t)
    for at in np.sort(rng.uniform(0.1, dur - 0.2, 70)):
        _place(claps, _band(_noise(0.03, int(at * 1000)), 1500, 6500) * np.exp(-np.arange(int(0.03 * SR)) / SR / 0.006),
               at)
    env = np.minimum(1.0, t / 0.35) * np.minimum(1.0, (dur - t) / 0.7)
    return _finish((bed * 0.8 + claps * 1.6) * env)


def make_laugh_track() -> np.ndarray:
    dur = 1.9
    buf = np.zeros(int(SR * dur))
    for k in range(9):
        at = 0.08 + k * 0.17
        t = _t(0.14)
        f0 = 205 - 7 * k + 10 * np.sin(k)
        voiced = _saw(_phase(f0 + 25 * np.exp(-t * 20)))
        ha = _band(voiced, 450, 1800) + 0.5 * _band(_noise(0.14, 40 + k), 800, 3000)
        _place(buf, ha * _env(t, 0.012, 0.06) * (1.0 - 0.07 * k), at)
    crowd = _band(_noise(dur, 9), 350, 3000) * 0.18
    t = _t(dur)
    crowd *= np.minimum(1.0, t / 0.2) * np.exp(-np.maximum(t - 0.5, 0) / 0.9)
    return _finish(buf + crowd)


def make_punch() -> np.ndarray:
    t = _t(0.35)
    thump = np.sin(2 * np.pi * _phase(40 + 130 * np.exp(-t * 28))) * np.exp(-t / 0.09)
    slap = _band(_noise(0.35, 5), 300, 4500) * np.exp(-t / 0.025)
    return _finish(thump + 0.7 * slap)


def make_glass_break() -> np.ndarray:
    dur = 1.1
    t = _t(dur)
    rng = np.random.default_rng(31)
    x = _band(_noise(dur, 6), 2500, 14000) * np.exp(-t / 0.05)
    for at in np.sort(rng.uniform(0.0, 0.5, 38)):
        f = rng.uniform(2800, 9500)
        tt = _t(0.25)
        _place(x, np.sin(2 * np.pi * f * tt) * np.exp(-tt / rng.uniform(0.02, 0.07)) * rng.uniform(0.15, 0.5), at)
    return _finish(x)


def make_siren() -> np.ndarray:
    dur = 1.6
    t = _t(dur)
    freq = 800 + 220 * np.sin(2 * np.pi * 1.25 * t)
    ph = _phase(freq)
    x = np.sin(2 * np.pi * ph) + 0.35 * np.sin(4 * np.pi * ph) + 0.12 * np.sin(6 * np.pi * ph)
    return _finish(x * np.minimum(1.0, t / 0.08) * np.minimum(1.0, (dur - t) / 0.25))


def make_cash_register() -> np.ndarray:
    dur = 1.3
    buf = np.zeros(int(SR * dur))
    tt = _t(0.1)
    _place(buf, _band(_noise(0.1, 8), 200, 2500) * np.exp(-tt / 0.02) * 0.9, 0.0)  # the "ka" clunk
    for at in (0.14, 0.30):  # the double bell
        tb = _t(0.9)
        bell = sum(a * np.sin(2 * np.pi * f * tb) * np.exp(-tb / d)
                   for f, a, d in ((2350, 1.0, 0.25), (3150, 0.6, 0.18), (4700, 0.3, 0.10)))
        _place(buf, bell * (0.9 if at < 0.2 else 0.7), at)
    return _finish(buf)


def make_fart() -> np.ndarray:
    dur = 0.6
    t = _t(dur)
    freq = 95 - 38 * t / dur + 9 * np.sin(2 * np.pi * 23 * t) + 4 * np.sin(2 * np.pi * 61 * t)
    x = _saw(_phase(freq)) * (0.7 + 0.3 * np.sin(2 * np.pi * 31 * t)) + 0.35 * _band(_noise(dur, 13), 80, 900)
    x = _lowpass(x, 1100)
    return _finish(x * np.minimum(1.0, t / 0.03) * np.minimum(1.0, (dur - t) / 0.12))


def make_heartbeat() -> np.ndarray:
    buf = np.zeros(int(SR * 1.7))
    for base in (0.0, 0.85):
        for off, f, g in ((0.0, 62, 1.0), (0.22, 52, 0.75)):
            tt = _t(0.25)
            _place(buf, np.sin(2 * np.pi * _phase(f + 40 * np.exp(-tt * 30))) * np.exp(-tt / 0.07) * g, base + off)
    return _finish(buf)


def make_dramatic_sting() -> np.ndarray:
    dur = 1.8
    t = _t(dur)
    x = np.zeros_like(t)
    for f, g in ((55, 1.0), (110, 0.9), (164.8, 0.6), (220, 0.6), (277.2, 0.35)):
        for det in (0.996, 1.004):
            x += g * _saw(_phase(np.full_like(t, f * det)))
    x = _lowpass(x, 2400) * _env(t, 0.01, 0.55)
    hit = _band(_noise(dur, 17), 100, 3000) * np.exp(-t / 0.06) * 1.5
    return _finish(x + hit)


def make_phone_buzz() -> np.ndarray:
    dur = 0.85
    t = _t(dur)
    gate = ((t % 0.4) < 0.26) & (t < 0.8)
    x = (np.sin(2 * np.pi * 165 * t) + 0.5 * _saw(165 * t) + 0.25 * np.sin(2 * np.pi * 330 * t)) \
        * (0.75 + 0.25 * np.sin(2 * np.pi * 55 * t))
    x = x * gate * _env(t % 0.4, 0.008, 5.0)
    return _finish(_lowpass(x, 1800) + 0.15 * _band(_noise(dur, 19), 800, 3000) * gate)


GENERATORS: dict[str, Callable[[], np.ndarray]] = {
    "ding": make_ding, "boing": make_boing, "record_scratch": make_record_scratch, "crowd_gasp": make_crowd_gasp,
    "crowd_cheer": make_crowd_cheer, "laugh_track": make_laugh_track, "punch": make_punch,
    "glass_break": make_glass_break, "siren": make_siren, "cash_register": make_cash_register, "fart": make_fart,
    "heartbeat": make_heartbeat, "dramatic_sting": make_dramatic_sting, "phone_buzz": make_phone_buzz,
}


def write_wav(path: Path, x: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def sfx_path(name: str, *, base: Path | None = None) -> Path | None:
    """File for a catalog SFX name (``None`` for ``"none"``); the file may not exist yet, see :func:`ensure_sfx`."""
    if name == "none":
        return None
    root = base or BASE_DIR
    return root / f"{name}.wav"


def ensure_sfx(base: Path | None = None) -> None:
    """Generate any missing storytime SFX file (deterministic)."""
    for name, gen in GENERATORS.items():
        p = sfx_path(name, base=base)
        if p is not None and not p.is_file():
            write_wav(p, gen())


def main() -> None:
    for name, gen in GENERATORS.items():
        write_wav(sfx_path(name), gen())  # type: ignore[arg-type]
        print("wrote", sfx_path(name))
    missing = [n for n in C.SFX if n != "none" and not sfx_path(n).is_file()]  # type: ignore[union-attr]
    if missing:
        raise SystemExit(f"catalog SFX without a file: {missing}")


if __name__ == "__main__":
    main()
