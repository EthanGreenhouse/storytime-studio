"""Storytime timeline math, spec shape, SFX map, render error mapping; one slow real render."""

from __future__ import annotations

import json
import shutil

import pytest

from svp.core.config import RenderSettings, StorytimeSettings
from svp.core.errors import PermanentError, RetryableError
from svp.render.runner import RenderFailure
from svp.storytime import catalog as C
from svp.storytime.assemble import render as R
from svp.storytime.assemble import sfx_gen, timeline, voice
from svp.storytime.models import Episode, SceneManifest

from test_assemble_helpers import FakeEngine, load_bible, load_episode, write_placeholder_scenes


@pytest.fixture()
def built(tmp_path):
    ep, bible = load_episode(), load_bible()
    vt = voice.synthesize(tmp_path, ep, bible, engine=FakeEngine())
    write_placeholder_scenes(tmp_path, ep)
    scenes = SceneManifest.model_validate_json((tmp_path / "scenes.json").read_text())
    return tmp_path, ep, bible, vt, scenes


# -- timeline -------------------------------------------------------------------------------------------------------


def test_shot_windows_contiguous_and_sum_to_total(built):
    _, ep, _, vt, _ = built
    w = timeline.shot_windows(ep, vt)
    assert w[0][0] == 0.0
    assert all(a[1] == pytest.approx(b[0]) for a, b in zip(w, w[1:], strict=False))
    assert w[-1][1] == pytest.approx(vt.duration_s + timeline.TAIL_S)
    assert sum(e - s for s, e in w) == pytest.approx(vt.duration_s + timeline.TAIL_S)


def test_shot_boundaries_are_first_line_starts(built):
    _, ep, _, vt, _ = built
    w = timeline.shot_windows(ep, vt)
    for shot, (start, _) in list(zip(ep.shots, w, strict=True))[1:]:
        assert start == vt.lines[shot.lines[0]].start_s


def test_multi_line_shot_spans_its_lines():
    ep = load_episode()
    # merge shots 0 and 1 into one shot of two lines
    merged = ep.shots[0].model_copy(update={"lines": [0, 1]})
    shots = [merged] + [s.model_copy(update={"index": s.index - 1}) for s in ep.shots[2:]]
    ep2 = ep.model_copy(update={"shots": shots})
    vt = voice.build_track([(__import__("numpy").zeros(24000, dtype="float32"),
                             [("w", 0.0, 1.0)]) for _ in ep2.lines], ep2)[1]
    w = timeline.shot_windows(ep2, vt)
    assert w[0] == (0.0, vt.lines[2].start_s)


@pytest.mark.parametrize("n", [1, 2, 3])
def test_caption_grouping(built, n):
    _, ep, _, vt, _ = built
    caps = timeline.build_captions(ep, vt, n)
    words = [w.text for c in caps for w in c.words]
    assert words == [w.word for lt in vt.lines for w in lt.words]
    assert all(1 <= len(c.words) <= n for c in caps)
    for c in caps:
        assert c.end_s > c.start_s
        assert c.start_s == c.words[0].start_s
    for a, b in zip(caps, caps[1:], strict=False):
        assert b.start_s >= a.start_s
        assert a.end_s <= b.start_s + 1e-6 or a.words[0].start_s == b.words[0].start_s


def test_caption_never_runs_into_next_line(built):
    _, ep, _, vt, _ = built
    caps = timeline.build_captions(ep, vt, 1)
    for lt, nxt in zip(vt.lines, vt.lines[1:], strict=False):
        last = [c for c in caps if lt.start_s <= c.start_s < lt.end_s][-1]
        assert last.end_s <= nxt.start_s + 1e-6


def test_emphasis_flags_only_named_words(built):
    _, ep, _, vt, _ = built
    caps = timeline.build_captions(ep, vt, 1)
    line0 = [c for c in caps if c.start_s < vt.lines[1].start_s]
    flagged = {c.words[0].text.strip(".,!?").lower() for c in line0 if c.words[0].emphasis}
    assert flagged == {"lie", "gpa"}
    assert not any(w.emphasis for c in caps for w in c.words
                   if w.text.strip(".,!?").lower() == "brody" and c.start_s < vt.lines[2].start_s)


# -- spec -----------------------------------------------------------------------------------------------------------


def test_spec_shape(built):
    d, ep, _, vt, scenes = built
    st = StorytimeSettings()
    spec = timeline.build_spec(d, ep, vt, scenes, st)
    data = json.loads(spec.model_dump_json())
    assert data["fps"] == 30 and (data["width"], data["height"]) == (1080, 1920)
    assert data["duration_s"] == pytest.approx(vt.duration_s + timeline.TAIL_S, abs=1e-3)
    assert len(data["shots"]) == len(ep.shots)
    assert all(s["frames"] and s["effect"] in C.EFFECTS for s in data["shots"])
    assert {s["overlay"]["kind"] for s in data["shots"] if s["overlay"]} <= set(C.OVERLAY_KINDS) - {"none"}
    assert all(c["gain_db"] == st.sfx_volume_db for c in data["sfx"])
    assert [c["at_s"] for c in data["sfx"]] == sorted(c["at_s"] for c in data["sfx"])
    assert [c["name"] for c in data["sfx"]] == [s.sfx for s in ep.shots if s.sfx != "none"]
    assert 0 <= data["thumbnail"]["shot"] < len(ep.shots) and data["thumbnail"]["title"] == ep.title


def test_sfx_cue_at_shot_start(built):
    d, ep, _, vt, scenes = built
    spec = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings())
    cued = [s for s in spec.shots if ep.shots[s.index].sfx != "none"]
    assert [c.at_s for c in spec.sfx] == [s.start_s for s in cued]


def test_caption_words_setting_changes_grouping(built):
    d, ep, _, vt, scenes = built
    one = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings(caption_words=1))
    three = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings(caption_words=3))
    assert len(three.captions) < len(one.captions)


def test_thumbnail_is_shot_zero():
    assert timeline.pick_thumbnail(load_episode()) == 0


def test_missing_scene_frame_is_permanent(built):
    d, ep, _, vt, scenes = built
    (d / "scenes" / "shot_03_a.png").unlink()
    with pytest.raises(PermanentError):
        timeline.build_spec(d, ep, vt, scenes, StorytimeSettings())


def test_second_frame_switches_mid_shot(built):
    d, ep, _, vt, scenes = built
    scenes.shots[2].frames.append(scenes.shots[2].frames[0])
    spec = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings())
    s = spec.shots[2]
    assert s.switch_s == pytest.approx((s.start_s + s.end_s) / 2, abs=1e-3)


# -- sfx ------------------------------------------------------------------------------------------------------------


def test_every_catalog_sfx_has_a_file():
    assert sfx_gen.sfx_path("none") is None
    for name in C.SFX:
        if name != "none":
            p = sfx_gen.sfx_path(name)
            assert p is not None and p.is_file(), name


def test_generated_sfx_are_short_and_peak_at_minus_one_db():
    import numpy as np
    import soundfile as sf

    for name in sfx_gen.GENERATORS:
        data, sr = sf.read(sfx_gen.sfx_path(name))
        assert sr == 48000 and data.ndim == 1
        assert 0.2 <= len(data) / sr <= 2.5, name
        assert np.isfinite(data).all()
        assert abs(data).max() == pytest.approx(10 ** (-1 / 20), abs=0.01), name


def test_generators_are_deterministic():
    import numpy as np

    for name, gen in sfx_gen.GENERATORS.items():
        assert np.array_equal(gen(), gen()), name


def test_ensure_sfx_fills_missing(tmp_path):
    shutil.copy(sfx_gen.BASE_DIR / "whoosh.wav", tmp_path / "whoosh.wav")
    sfx_gen.ensure_sfx(tmp_path)
    assert all(sfx_gen.sfx_path(n, base=tmp_path).is_file() for n in C.SFX if n != "none")


# -- render + error mapping -----------------------------------------------------------------------------------------


def _fake_ok(spec_path, out, thumb, **kw):
    out.write_bytes(b"v")
    thumb.write_bytes(b"t")


def test_assemble_writes_spec_and_maps_retry_then_permanent(built, monkeypatch):
    d, ep, bible, *_ = built
    calls = []

    def boom(spec_path, out, thumb, **kw):
        calls.append(spec_path)
        raise RenderFailure("node:1:oops", "renderer exit 1: oops")

    with pytest.raises(RetryableError):
        R.assemble_episode(d, ep, bible, StorytimeSettings(), render=boom)
    assert (d / "story_spec.json").is_file() and calls
    with pytest.raises(PermanentError, match="twice"):
        R.assemble_episode(d, ep, bible, StorytimeSettings(), render=boom)
    assert not (d / "final.mp4").exists()


def test_different_failure_stays_retryable(built):
    d, ep, bible, *_ = built

    def mk(sig):
        def f(*a, **k):
            raise RenderFailure(sig, sig)
        return f

    with pytest.raises(RetryableError):
        R.assemble_episode(d, ep, bible, StorytimeSettings(), render=mk("a"))
    with pytest.raises(RetryableError):
        R.assemble_episode(d, ep, bible, StorytimeSettings(), render=mk("b"))


def test_permanent_errors_pass_through(built):
    d, ep, bible, *_ = built

    def bad(*a, **k):
        raise PermanentError("run: cd renderer && npm ci")

    with pytest.raises(PermanentError, match="npm ci"):
        R.assemble_episode(d, ep, bible, StorytimeSettings(), render=bad)


def test_missing_voice_or_scenes_is_permanent(built):
    d, ep, bible, *_ = built
    (d / "scenes.json").unlink()
    with pytest.raises(PermanentError, match="scenes.json"):
        R.assemble_episode(d, ep, bible, StorytimeSettings(), render=_fake_ok)
    (d / "voice.json").unlink()
    with pytest.raises(PermanentError, match="voice.json"):
        R.assemble_episode(d, ep, bible, StorytimeSettings(), render=_fake_ok)


def test_unknown_cast_is_permanent(built):
    d, ep, bible, *_ = built
    ep2 = ep.model_copy(update={"lines": [ep.lines[0].model_copy(update={"speaker": "ghost"}), *ep.lines[1:]]})
    with pytest.raises(PermanentError, match="cast"):
        R.assemble_episode(d, ep2, bible, StorytimeSettings(), render=_fake_ok)


def test_success_clears_failure_marker_and_verifies(built, monkeypatch):
    d, ep, bible, *_ = built
    (d / "render_fail.txt").write_text("old")
    monkeypatch.setattr(R, "verify", lambda spec, v, t: type("I", (), {"size_bytes": 10, "duration_s": spec.duration_s})())
    out = R.assemble_episode(d, ep, bible, StorytimeSettings(), render=_fake_ok)
    assert out == d.resolve() / "final.mp4" and out.is_file() and (d / "thumb.jpg").is_file()
    assert not (d / "render_fail.txt").exists()


def test_verify_rejects_wrong_output(built, monkeypatch):
    d, ep, _, vt, scenes = built
    spec = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings())
    (d / "a.mp4").write_bytes(b"v")
    (d / "a.jpg").write_bytes(b"t")
    monkeypatch.setattr(R, "ffprobe", lambda p: type("I", (), {
        "duration_s": 5.0, "width": 1080, "height": 1920, "fps": 30.0, "video_codec": "h264",
        "audio_codec": "aac", "size_bytes": 1})())
    with pytest.raises(RenderFailure, match="duration"):
        R.verify(spec, d / "a.mp4", d / "a.jpg")


def test_default_runner_requires_node_modules(built, tmp_path):
    d, *_ = built
    with pytest.raises(PermanentError, match="npm ci"):
        R.run_node_render(d / "story_spec.json", d / "o.mp4", d / "t.jpg", renderer_dir=tmp_path,
                          render_settings=RenderSettings())


# -- real render (slow) ---------------------------------------------------------------------------------------------


@pytest.mark.slow
def test_real_render_six_shot_mini_episode(tmp_path):
    from svp.render.runner import ffprobe

    base = load_episode()
    shots = [s.model_copy(update={"lines": [i]}) for i, s in enumerate(base.shots[:6])]
    shots = [s.model_copy(update={"index": i}) for i, s in enumerate(shots)]
    lines = [ln.model_copy(update={"index": i}) for i, ln in enumerate(base.lines[:6])]
    ep: Episode = base.model_copy(update={"lines": lines, "shots": shots, "hook": lines[0].text})
    bible = load_bible()
    voice.synthesize(tmp_path, ep, bible, engine=FakeEngine(word_s=0.25))
    write_placeholder_scenes(tmp_path, ep, size=(540, 960))
    out = R.assemble_episode(tmp_path, ep, bible, StorytimeSettings(caption_words=2),
                             render_settings=RenderSettings(concurrency=2))
    info = ffprobe(out)
    assert (info.width, info.height, info.video_codec, info.audio_codec) == (1080, 1920, "h264", "aac")
    assert info.duration_s > 3
    assert ffprobe(tmp_path / "thumb.jpg").width == 1080


# -- opening (hook card, first-second motion) ------------------------------------------------------------------------


def test_hook_card_shows_line0_from_frame0_and_replaces_its_captions(built):
    d, ep, _, vt, scenes = built
    spec = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings())
    assert spec.hook is not None
    assert spec.hook.text == ep.hook.strip()
    assert spec.hook.start_s == 0.0
    assert vt.lines[0].end_s <= spec.hook.end_s <= vt.lines[1].start_s + 1e-6
    # no word captions while the card shows line 0; line 1 onwards still captioned word by word
    assert all(c.start_s >= vt.lines[1].start_s - 1e-6 for c in spec.captions)
    assert [w.text for c in spec.captions for w in c.words] == [w.word for lt in vt.lines[1:] for w in lt.words]


def test_hook_card_off_keeps_line0_captions(built):
    d, ep, _, vt, scenes = built
    spec = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings(hook_card=False))
    assert spec.hook is None
    assert spec.captions[0].start_s == vt.lines[0].words[0].start_s


def test_open_punch_moves_shot0_only_when_it_has_no_effect(built):
    d, ep, _, vt, scenes = built
    on = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings())
    off = timeline.build_spec(d, ep, vt, scenes, StorytimeSettings(open_punch=False))
    assert off.shots[0].effect == ep.shots[0].effect
    assert on.shots[0].effect == ("zoom_out" if ep.shots[0].effect == "none" else ep.shots[0].effect)
    assert [s.effect for s in on.shots[1:]] == [s.effect for s in off.shots[1:]]


def test_heads_band_spans_hair_to_chin_of_all_heads():
    from svp.storytime.models import HeadAnchor
    band = timeline.heads_band({"a": HeadAnchor(x=0.3, y=0.3, r=0.1), "b": HeadAnchor(x=0.7, y=0.5, r=0.1)})
    assert band == (round(0.3 * 1920 - 1.3 * 108, 1), round(0.5 * 1920 + 1.1 * 108, 1))
    assert timeline.heads_band({}) is None
