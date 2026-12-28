"""Storytime voice: per-speaker voices, pauses, word timings, loudness, samples CLI (fake engine, no GPU)."""

from __future__ import annotations

import json

import pytest
import soundfile as sf

from svp.audio.levels import integrated_lufs
from svp.core.config import StorytimeSettings
from svp.core.errors import PermanentError
from svp.storytime import catalog as C
from svp.storytime.assemble import voice
from svp.storytime.models import SeriesBible, VoiceTrack

from test_assemble_helpers import FakeEngine, load_bible, load_episode


@pytest.fixture()
def synthesized(tmp_path):
    ep, bible, eng = load_episode(), load_bible().model_copy(update={"one_voice": False}), FakeEngine()
    vt = voice.synthesize(tmp_path, ep, bible, StorytimeSettings(), engine=eng)
    return tmp_path, ep, bible, eng, vt


def test_one_synth_per_line_with_speaker_voice(synthesized):
    _, ep, bible, eng, _ = synthesized
    assert len(eng.calls) == len(ep.lines)
    expect = {"narrator": (bible.narrator_voice, bible.narrator_speed),
              **{c.id: (c.voice, c.speed) for c in [*bible.cast, *ep.guests]}}
    for ln, (_, v, sp) in zip(ep.lines, eng.calls, strict=True):
        assert (v, sp) == expect[ln.speaker]
    assert {v for _, v, _ in eng.calls} >= {bible.narrator_voice, "am_puck", "am_liam"}


def test_voice_for_per_speaker_without_one_voice():
    ep, bible = load_episode(), load_bible().model_copy(update={"one_voice": False})
    brody = next(c for c in bible.cast if c.id == "brody")
    assert voice.voice_for("narrator", ep, bible) == (bible.narrator_voice, bible.narrator_speed)
    assert voice.voice_for("brody", ep, bible) == (brody.voice, brody.speed)
    g = ep.guests[0]
    assert voice.voice_for(g.id, ep, bible) == (g.voice, g.speed)


def test_one_voice_narrates_every_line_and_keeps_speakers(tmp_path):
    ep, eng = load_episode(), FakeEngine()
    bible = load_bible().model_copy(update={"one_voice": True})
    narrator = (bible.narrator_voice, bible.narrator_speed)
    for sp in ["narrator", *(c.id for c in bible.cast), *(g.id for g in ep.guests)]:
        assert voice.voice_for(sp, ep, bible) == narrator
    with pytest.raises(PermanentError):  # an unknown speaker is still an error: speakers drive the mouths
        voice.voice_for("ghost", ep, bible)
    vt = voice.synthesize(tmp_path, ep, bible, engine=eng)
    assert {(v, sp) for _, v, sp in eng.calls} == {narrator}
    assert len({ln.speaker for ln in ep.lines}) > 1  # the fixture has several speakers ...
    assert [lt.speaker for lt in vt.lines] == [ln.speaker for ln in ep.lines]  # ... and they stay as written


def test_one_voice_defaults_off():
    raw = load_bible().model_dump()
    raw.pop("one_voice")
    assert SeriesBible.model_validate(raw).one_voice is False


def test_files_and_voicetrack_roundtrip(synthesized):
    d, ep, _, _, vt = synthesized
    data, sr = sf.read(d / "voice.wav")
    assert data.ndim == 1 and sr == 24000
    assert abs(len(data) / sr - vt.duration_s) < 0.01
    assert VoiceTrack.model_validate(json.loads((d / "voice.json").read_text())) == vt
    assert [ln.index for ln in vt.lines] == list(range(len(ep.lines)))


def test_pauses_and_order(synthesized):
    _, ep, _, _, vt = synthesized
    assert vt.lines[0].start_s == pytest.approx(voice.LEAD_IN_S, abs=1e-3)
    for prev, nxt, ln in zip(vt.lines, vt.lines[1:], ep.lines, strict=False):
        assert nxt.start_s - prev.end_s == pytest.approx(ln.pause_after_s, abs=2e-3)
    assert vt.duration_s == pytest.approx(vt.lines[-1].end_s, abs=1e-3)


def test_word_timings_cover_script_words_monotonic(synthesized):
    _, ep, _, _, vt = synthesized
    for ln, lt in zip(ep.lines, vt.lines, strict=True):
        assert [w.word for w in lt.words] == ln.text.split()
        prev = lt.start_s - 1e-3
        for w in lt.words:
            assert w.start_s >= prev and w.end_s > w.start_s
            prev = w.end_s
        assert lt.words[0].start_s >= lt.start_s - 1e-3 and lt.words[-1].end_s <= lt.end_s + 1e-3


def test_loudness_normalised(synthesized):
    d, *_ = synthesized
    data, sr = sf.read(d / "voice.wav")
    assert integrated_lufs(data.astype("float32"), sr) == pytest.approx(voice.TARGET_LUFS, abs=1.5)
    assert abs(data).max() <= 0.9


def test_even_spread_when_engine_has_no_timings(tmp_path):
    eng = FakeEngine(with_times=False)
    vt = voice.synthesize(tmp_path, load_episode(), load_bible(), engine=eng, aligner=lambda *a: [])
    lt = vt.lines[0]
    assert len(lt.words) == len(load_episode().lines[0].text.split())
    assert lt.words[0].start_s >= lt.start_s - 1e-3 and lt.words[-1].end_s <= lt.end_s + 1e-3
    assert all(b.start_s >= a.start_s for a, b in zip(lt.words, lt.words[1:], strict=False))


def test_aligner_fallback_used_when_no_engine_timings(tmp_path):
    seen = []
    eng = FakeEngine(with_times=False)

    def aligner(audio, sr, text):
        seen.append(text)
        return [(w, 0.05 + i * 0.2, 0.05 + (i + 1) * 0.2) for i, w in enumerate(text.split())]

    voice.synthesize(tmp_path, load_episode(), load_bible(), engine=eng, aligner=aligner)
    assert len(seen) == len(load_episode().lines)


def test_unknown_speaker_is_permanent(tmp_path):
    ep = load_episode()
    ep2 = ep.model_copy(update={"lines": [ep.lines[0].model_copy(update={"speaker": "ghost"}), *ep.lines[1:]]})
    with pytest.raises(PermanentError):
        voice.synthesize(tmp_path, ep2, load_bible(), engine=FakeEngine())


def test_samples_cover_every_catalog_voice(tmp_path):
    eng = FakeEngine()
    paths = voice.render_samples(tmp_path, engine=eng)
    assert {p.stem for p in paths} == set(C.VOICES)
    assert {v for _, v, _ in eng.calls} == set(C.VOICES)
    from svp.audio import normalize

    spoken = normalize.spoken_text(normalize.to_spoken(voice.SAMPLE_TEXT))
    assert all(t == spoken for t, _, _ in eng.calls)
