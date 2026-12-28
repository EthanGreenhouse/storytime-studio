"""The generated music bed: frame-aligned, seamless loop, steady level, no clipping (numpy only, no ffmpeg)."""

from __future__ import annotations

import numpy as np

from svp.storytime.assemble import music_gen as M


def test_bed_loops_seamlessly():
    x = M.make_bed(chords=4)
    assert x.shape == (round(4 * M.CHORD_S * M.SR), 2)
    assert (len(x) / M.SR * 30) == round(len(x) / M.SR * 30)  # whole video frames at 30 fps
    assert abs(np.max(np.abs(x)) - 10 ** (M.PEAK_DBFS / 20)) < 1e-9  # peak -3 dBFS: headroom, no clipping
    steps = np.abs(np.diff(x, axis=0))
    assert np.all(np.abs(x[0] - x[-1]) <= np.percentile(steps, 99.9, axis=0))  # the seam is an ordinary step
    sec = x[: len(x) // M.SR * M.SR].reshape(-1, M.SR, 2)
    rms_db = 10 * np.log10((sec ** 2).mean(axis=(1, 2)))
    assert rms_db.max() - rms_db.min() < 3.5  # no swells or holes


def test_bed_is_deterministic():
    assert np.array_equal(M.make_bed(chords=1), M.make_bed(chords=1))
