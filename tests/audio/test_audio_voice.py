"""Audio helpers used by storytime: TTS text normalization, alignment, post-processing."""

from __future__ import annotations

import soundfile as sf
import numpy as np
import pytest

from svp.audio import align, asr, normalize, postprocess, tts

SR = 24000


class FakeEngine(tts.TTSEngine):
    """Returns 0.5 s silence + a tone proportional to text length + 0.5 s silence, no timestamps."""

    name = "fake-tts"
    sample_rate = SR

    def __init__(self, with_times: bool = False) -> None:
        self.with_times = with_times
        self.texts: list[str] = []

    def synthesize(self, text, voice, speed):
        self.texts.append(text)
        words = text.split()
        body_s = 0.25 * len(words)
        t = np.arange(int(body_s * SR)) / SR
        tone = 0.2 * np.sin(2 * np.pi * 220 * t)
        audio = np.concatenate([np.zeros(SR // 2), tone, np.zeros(SR // 2)]).astype(np.float32)
        times = None
        if self.with_times:
            times = [(w, 0.5 + 0.25 * i, 0.5 + 0.25 * (i + 1)) for i, w in enumerate(words)]
        return audio, SR, times


def fake_asr_for(texts_by_len=None):
    """ASR mock that 'hears' the script words, with a dropped word and a misheard one, evenly spaced
    over the audio's non-silent part."""

    def run(wav, model_name, device="auto", **kwargs):
        data, sr = sf.read(str(wav))
        active = np.flatnonzero(np.abs(data) > 1e-3)
        t0, t1 = active[0] / sr, (active[-1] + 1) / sr
        n = int(round((t1 - t0) / 0.25))
        heard = [f"w{i}" for i in range(n)]
        words = [{"word": w, "start": t0 + 0.25 * i, "end": t0 + 0.25 * (i + 1), "prob": 0.9}
                 for i, w in enumerate(heard)]
        return asr.AsrResult(language="en", segments=[{"start": t0, "end": t1, "text": " ".join(heard), "words": words}],
                             engine="fake", text=" ".join(heard))

    return run


def test_number_words():
    assert normalize.int_to_words(0) == "zero"
    assert normalize.int_to_words(1_250_000) == "one million two hundred fifty thousand"
    assert [w.spoken for w in normalize.to_spoken("the 3rd $5 deal")] == ["the", "third", "five dollars", "deal"]


def test_align_interpolates_unmatched_words():
    script = normalize.to_spoken("hello brave new world")
    timed = [("hello", 0.1, 0.5), ("world", 1.5, 2.0)]
    out = align.align_to_script(script, timed, 2.2)
    assert [w for w, _, _ in out] == ["hello", "brave", "new", "world"]
    assert out[1][1] >= 0.5 and out[2][2] <= 1.5 + 1e-9
    assert all(0 <= s < e <= 2.2 for _, s, e in out)


def test_align_with_no_hypothesis():
    out = align.align_to_script(normalize.to_spoken("a b c"), [], 1.0)
    assert len(out) == 3 and all(0 <= s < e <= 1.0 for _, s, e in out)


def test_postprocess_trim_and_loudness():
    t = np.arange(SR) / SR
    audio = np.concatenate([np.zeros(SR), 0.05 * np.sin(2 * np.pi * 300 * t), np.zeros(SR)]).astype(np.float32)
    trimmed, offset = postprocess.trim_silence(audio, SR)
    assert offset == pytest.approx(0.95, abs=0.01)
    assert len(trimmed) / SR == pytest.approx(1.1, abs=0.02)
    import pyloudnorm as pyln

    out = postprocess.normalize_loudness(trimmed, SR)
    assert pyln.Meter(SR).integrated_loudness(out.astype(np.float64)) == pytest.approx(-16.0, abs=0.5)


def test_ra_is_spelled_out():
    spoken = [w.spoken for w in normalize.to_spoken("The RA says, the RA's rule. Ask the RAs.")]
    assert spoken == ["The", "R A", "says,", "the", "R A's", "rule.", "Ask", "the", "R A's."]
