"""Assembly: lip-sync / blink segment scheduler, header runs, elapsed readouts, phone_call shots, music bed."""

from __future__ import annotations

import pytest

from svp.core.config import StorytimeSettings
from svp.storytime.assemble import timeline as T
from svp.storytime.assemble import voice
from svp.storytime.models import SceneManifest

from test_assemble_helpers import FakeEngine, load_bible, load_week, write_placeholder_scenes

FPS = 30
VARS = {"brody:half", "brody:open", "blink"}


def _segs(words, *, start=0.0, end=6.0, variants=VARS, speaker="brody", seed=1):
    return T.shot_segments(start_s=start, end_s=end, fps=FPS, words=words, variants=set(variants), speaker=speaker,
                           seed=seed)


def _frame_images(segs):
    """Image shown in each frame, 'base' where no segment covers it."""
    out = {}
    for s in segs:
        for f in range(round(s.start_s * FPS), round(s.end_s * FPS)):
            assert f not in out, "segments overlap"
            out[f] = s.image
    return out


# -- mouth states ---------------------------------------------------------------------------------------------------


def test_word_states_by_length():
    # calm talking: short words are one half state, open is for longer / stressed words
    assert [s for *_, s in T.word_mouth_states(0, 0.1)] == ["half"]
    assert [s for *_, s in T.word_mouth_states(0, 0.3)] == ["half"]
    assert [s for *_, s in T.word_mouth_states(0, 0.5)] == ["half", "open", "half"]
    long = T.word_mouth_states(0, 1.1)
    states = [s for *_, s in long]
    assert states[0] == states[-1] == "half" and "open" in states
    assert all(a != b for a, b in zip(states, states[1:], strict=False))  # alternates
    assert all(e - s >= 0.2 for s, e, _ in long)
    assert long[0][0] == 0 and long[-1][1] == pytest.approx(1.1)


def test_mouth_frames_calm_at_15fps():
    words = [(0.1 + i * 0.45, 0.1 + i * 0.45 + 0.4 + (i % 3) * 0.15) for i in range(12)]
    n = 90
    track = T.mouth_frames(words, 0.0, n, 15)
    runs, k = [], 0
    while k < n:
        j = k
        while j < n and track[j] == track[k]:
            j += 1
        runs.append((track[k], j - k))
        k = j
    assert all(length >= 2 for v, length in runs if v), runs            # no non-closed state shorter than 2 frames
    assert sum(v == 2 for v, _ in runs) < sum(v == 1 for v, _ in runs)  # half is the usual shape
    assert 2 in track and 1 in track
    flips = sum(a != b for a, b in zip(track, track[1:], strict=False))
    assert flips / (n / 15) < 7                                         # calm: a flip every ~7 frames at most


def test_mouth_closes_between_adjacent_words():
    track = T.mouth_frames([(0.0, 0.5), (0.5, 1.0)], 0.0, 15, 15)
    assert 0 in track[4:11]


def test_mouth_open_only_during_words_closed_between():
    words = [(1.0, 1.5), (2.0, 2.3)]
    segs = _segs(words, variants={"brody:half", "brody:open"})
    imgs = _frame_images(segs)
    assert set(imgs.values()) == {"brody:half", "brody:open"}
    for f, key in imgs.items():
        t = f / FPS
        assert any(ws - 1 / FPS <= t < we + 1 / FPS for ws, we in words), (t, key)
    assert "brody:open" in imgs.values()
    assert not any(1.55 < f / FPS < 1.95 for f in imgs)  # the pause is closed (base frame)


def test_other_speaker_or_narrator_gets_no_mouth():
    assert _segs([(1.0, 1.4)], variants={"brody:half", "brody:open"}, speaker=None) == []
    assert _segs([(1.0, 1.4)], variants={"dev:half", "dev:open"}, speaker="brody") == []


def test_missing_state_falls_back_to_the_other():
    segs = _segs([(1.0, 1.7)], variants={"brody:open"})
    assert {s.image for s in segs} == {"brody:open"}


# -- blinks ---------------------------------------------------------------------------------------------------------


def test_blinks_deterministic_and_spaced():
    a = _segs([], end=30.0, seed=7)
    b = _segs([], end=30.0, seed=7)
    c = _segs([], end=30.0, seed=8)
    assert a == b and a != c
    assert len(a) >= 5
    assert {s.image for s in a} == {"blink"}
    for s in a:
        assert round((s.end_s - s.start_s) * FPS) in (3, 4)
    gaps = [y.start_s - x.start_s for x, y in zip(a, a[1:], strict=False)]
    assert all(2.4 <= g <= 5.3 for g in gaps)


def test_blinks_never_overlap_open_mouth():
    words = [(i * 0.5, i * 0.5 + 0.45) for i in range(60)]  # near-continuous speech
    for seed in range(30):
        segs = _segs(words, end=30.0, seed=seed)
        imgs = _frame_images(segs)
        open_frames = {f for f in imgs if imgs[f] == "brody:open"}
        blink_frames = {f for f in imgs if imgs[f] == "blink"}
        assert not open_frames & blink_frames
        # and a blink never *removed* an open frame: every word still opens the mouth
        for ws, we in words:
            assert any(round(ws * FPS) <= f < round(we * FPS) + 1 for f in open_frames)


def test_blink_needs_variant_and_stays_inside_shot():
    assert _segs([], variants={"brody:open"}, end=30.0) == []
    for seed in range(20):
        for s in _segs([], start=10.0, end=12.0, seed=seed):
            assert 10.0 <= s.start_s and s.end_s <= 12.0


def test_segments_snap_to_frame_grid_and_sorted():
    segs = _segs([(0.51, 0.93), (1.2, 1.31)], end=8.0, seed=3)
    assert segs == sorted(segs, key=lambda s: s.start_s)
    for s in segs:
        for t in (s.start_s, s.end_s):
            assert t * FPS == pytest.approx(round(t * FPS), abs=0.01)
        assert s.end_s > s.start_s


# -- headers --------------------------------------------------------------------------------------------------------


def test_header_runs_group_consecutive_same_header():
    ep = load_week()
    windows = [(float(i), float(i + 1)) for i in range(len(ep.shots))]
    runs = T.header_runs(ep, windows)
    assert [r.text for r in runs] == ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "GRADES"]
    monday = runs[0]
    assert (monday.start_s, monday.end_s) == (4.0, 7.0)  # shots 4, 5, 6
    assert all(a.end_s <= b.start_s for a, b in zip(runs, runs[1:], strict=False))


def test_header_none_ends_a_run_and_repeat_starts_a_new_one():
    ep = load_week()
    shots = [s.model_copy(update={"header": h}) for s, h in zip(ep.shots, ["A", "a", None, "A"] + ["B"] * 23, strict=True)]
    ep = ep.model_copy(update={"shots": shots})
    runs = T.header_runs(ep, [(float(i), float(i + 1)) for i in range(len(shots))])
    assert [(r.text, r.start_s, r.end_s) for r in runs] == [("A", 0, 2), ("A", 3, 4), ("B", 4, 27)]


# -- elapsed --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text,want", [("40 min", (40, "min")), ("3 hrs", (3, "hrs")), ("12 min", (12, "min")),
                                       ("1 hour", (1, "hrs")), ("90 seconds", (90, "sec")), ("2 days", (2, "days")),
                                       ("1.5 hrs", (1.5, "hrs")), ("45m", (45, "min"))])
def test_parse_elapsed(text, want):
    assert T.parse_elapsed(text) == want


@pytest.mark.parametrize("text", ["", "soon", "min", "40", "40 parsecs", "about 40 min"])
def test_parse_elapsed_rejects(text):
    assert T.parse_elapsed(text) is None


def test_elapsed_runs_continue_and_reset():
    ticks = T.elapsed_ticks(["0 min", "14 min", "3 hrs", None, "12 min", "5 min", "xx"])
    assert ticks[0] == (0, 0, "min")
    assert ticks[1] == (0, 14, "min")
    frm, to, unit = ticks[2]
    assert unit == "hrs" and to == 3 and frm == pytest.approx(14 / 60, abs=1e-3)  # continues from 14 min
    assert ticks[3] is None
    assert ticks[4] == (0, 12, "min")        # not consecutive: from 0
    assert ticks[5] == (0, 5, "min")         # went down: restart at 0
    assert ticks[6] is None


# -- full spec ------------------------------------------------------------------------------------------------------


@pytest.fixture()
def week(tmp_path):
    ep, bible = load_week(), load_bible()
    vt = voice.synthesize(tmp_path, ep, bible, engine=FakeEngine(word_s=0.3))
    write_placeholder_scenes(tmp_path, ep, variants=True)
    scenes = SceneManifest.model_validate_json((tmp_path / "scenes.json").read_text())
    return tmp_path, ep, vt, scenes


def test_week_spec(week):
    d, ep, vt, scenes = week
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings(), music_dir=d / "nomusic")
    assert spec.music is None
    assert [h.text for h in spec.headers] == ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "GRADES"]
    assert spec.thumbnail.shot == 0
    # shot 1 = dev speaks line 1 on a closeup: dev's mouth moves, brody (not on screen) never does
    shot1 = spec.shots[1]
    assert {"dev:half", "dev:open"} <= set(shot1.variants) and shot1.segments
    assert {s.image for s in shot1.segments} <= {"dev:half", "dev:open", "blink"}
    # narrator-only shot: only blinks at most
    assert {s.image for s in spec.shots[5].segments} <= {"blink"}
    # shot 2: narrator speaks nothing there but brody speaks? line 2 is the narrator
    for sh in spec.shots:
        assert all(sh.start_s <= s.start_s and s.end_s <= sh.end_s + 1e-6 for s in sh.segments)
        assert all(s.image in sh.variants for s in sh.segments)


def test_week_spec_elapsed_and_phone_call(week):
    d, ep, vt, scenes = week
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings(), music_dir=d / "nomusic")
    el = [(s.overlay.elapsed_from, s.overlay.elapsed_to, s.overlay.elapsed_unit) for s in spec.shots[11:14]]
    assert el[0] == (0, 0, "min") and el[1] == (0, 14, "min")
    assert el[2][1] == 3 and el[2][2] == "hrs" and el[2][0] == pytest.approx(14 / 60, abs=1e-3)
    assert spec.shots[19].overlay.elapsed_from == 0  # Friday exam: new run
    call = spec.shots[14]
    assert call.overlay.kind == "phone_call" and call.overlay.label == "Brody's Mom"
    assert call.segments == []  # the call screen replaces the picture: no lip-sync / blinks


def test_second_frame_cuts_off_segments(week):
    d, ep, vt, scenes = week
    scenes.shots[1].frames.append(scenes.shots[1].frames[0])
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings(), music_dir=d / "nomusic")
    s = spec.shots[1]
    assert s.switch_s and all(round(seg.end_s * FPS) <= round(s.switch_s * FPS) for seg in s.segments)


def test_missing_variant_file_is_permanent(week):
    from svp.core.errors import PermanentError

    d, ep, vt, scenes = week
    next(iter(scenes.shots[1].variants.values()))
    (d / next(iter(scenes.shots[1].variants.values()))).unlink()
    with pytest.raises(PermanentError):
        T.build_spec(d, ep, vt, scenes, StorytimeSettings())


def test_music_bed_optional(week, tmp_path):
    d, ep, vt, scenes = week
    m = tmp_path / "music"
    m.mkdir()
    assert T.pick_music(ep.item_id, m) is None
    (m / "a.wav").write_bytes(b"x")
    (m / "b.mp3").write_bytes(b"x")
    (m / "c.txt").write_bytes(b"x")
    assert T.pick_music(ep.item_id, m) == T.pick_music(ep.item_id, m) and T.pick_music(ep.item_id, m).suffix in (".wav", ".mp3")
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings(music_volume_db=-30), music_dir=m)
    assert spec.music and spec.music.gain_db == -30
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings(music_volume_db=float("-inf")), music_dir=m)
    assert spec.music is None


def test_music_pick_spreads_and_is_stable(tmp_path):
    m = tmp_path / "music"
    m.mkdir()
    for name in ("b.mp3", "a.wav", "c.mp3"):
        (m / name).write_bytes(b"x")
    picks = {f"story_ep{i}": T.pick_music(f"story_ep{i}", m).name for i in range(30)}
    assert picks == {k: T.pick_music(k, m).name for k in picks}  # same item -> same bed, every time
    assert len(set(picks.values())) > 1                             # different items get different beds


def test_repo_music_bed_is_found():
    bed = T.pick_music("story_anything")
    assert bed is not None and bed.parent == T.MUSIC_DIR and bed.stat().st_size > 100_000


def test_watermark_in_spec(week):
    d, ep, vt, scenes = week
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings(watermark=" @yourroommatetv "), music_dir=d / "nomusic")
    assert spec.watermark == "@yourroommatetv"
    assert spec.model_dump()["watermark"] == "@yourroommatetv"
    for blank in ("", "   "):
        assert T.build_spec(d, ep, vt, scenes, StorytimeSettings(watermark=blank), music_dir=d / "nomusic").watermark is None
    assert StorytimeSettings().watermark == ""
