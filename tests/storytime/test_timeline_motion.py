"""assembly motion: spec carries move / sequence / emotes; stills stay as before; auto move; frame mapping."""

from __future__ import annotations

import json

import pytest
from PIL import Image

from svp.core.config import StorytimeSettings
from svp.core.errors import PermanentError
from svp.storytime import catalog as C
from svp.storytime.assemble import timeline as T
from svp.storytime.assemble import voice
from svp.storytime.models import SceneManifest

from test_assemble_helpers import FakeEngine, load_bible, load_week, write_placeholder_scenes

SEQ_N = 4


@pytest.fixture()
def week(tmp_path):
    ep, bible = load_week(), load_bible()
    vt = voice.synthesize(tmp_path, ep, bible, engine=FakeEngine())
    write_placeholder_scenes(tmp_path, ep, variants=True)
    return tmp_path, ep, vt


def _animate(d, ep, vt, *, skip_anchor: set[str] = frozenset()) -> SceneManifest:
    """Turn the placeholder stills manifest into an animated one (4-frame tiny sequences, anchors for everyone)."""
    data = json.loads((d / "scenes.json").read_text())
    data["mode"] = "animated"
    wins = T.shot_windows(ep, vt)
    for e, shot, (s, t) in zip(data["shots"], ep.shots, wins, strict=True):
        pat = f"scenes/shot_{shot.index:02d}/f_%04d.png"
        (d / (pat % 0)).parent.mkdir(parents=True, exist_ok=True)
        for k in range(SEQ_N):
            Image.new("RGB", (108, 192), (k * 50, 80, 120)).save(d / (pat % k))
        e.update(sequence=pat, sequence_fps=15, frame_count=SEQ_N, variants={},
                 anchors={c.id: {"x": 0.4, "y": 0.3, "r": 0.1} for c in shot.characters if c.id not in skip_anchor})
    return SceneManifest.model_validate(data)


def test_stills_manifest_has_no_motion(week):
    d, ep, vt = week
    scenes = SceneManifest.model_validate_json((d / "scenes.json").read_text())
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings())
    assert all(s.move == "none" and s.sequence is None and s.emotes == [] for s in spec.shots)
    assert any(s.segments for s in spec.shots)  # talk/blink flipping is untouched


def test_animated_spec_carries_sequence_move_emotes(week):
    d, ep, vt = week
    scenes = _animate(d, ep, vt)
    spec = T.build_spec(d, ep, vt, scenes, StorytimeSettings(camera_moves=True))
    for sh, shot in zip(spec.shots, ep.shots, strict=True):
        phone = shot.overlay.kind == "phone_call"
        assert sh.sequence_fps == (None if phone else 15)
        assert (sh.sequence is None) == phone
        assert sh.variants == {} and sh.segments == []
        assert sh.move in C.CAMERA_MOVES and sh.move != "auto"
        want = [] if phone else [(c.id, c.emote) for c in shot.characters if c.emote != "none"]
        assert [(e.char, e.kind) for e in sh.emotes] == want
        if sh.sequence:
            assert sh.sequence % 0 and sh.frame_count == SEQ_N
    assert {e.kind for s in spec.shots for e in s.emotes} == {c.emote for s in ep.shots for c in s.characters} - {"none"}
    by = {s.index: s for s in spec.shots}
    assert by[3].move == "push_in" and by[26].move == "push_in"  # explicit moves survive
    assert by[14].move == "none"  # phone call: always locked
    assert by[2].emotes[0].x == 0.4 and by[2].emotes[0].r == 0.1


def test_emote_without_anchor_is_skipped(week):
    d, ep, vt = week
    spec = T.build_spec(d, ep, vt, _animate(d, ep, vt, skip_anchor={"brody"}), StorytimeSettings())
    assert not any(e.char == "brody" for s in spec.shots for e in s.emotes)
    assert any(e.char == "dev" for s in spec.shots for e in s.emotes)


def test_missing_sequence_frame_is_permanent(week):
    d, ep, vt = week
    scenes = _animate(d, ep, vt)
    (d / (scenes.shots[1].sequence % (SEQ_N - 1))).unlink()
    with pytest.raises(PermanentError, match="sequence"):
        T.build_spec(d, ep, vt, scenes, StorytimeSettings())


def test_auto_move_deterministic_never_on_phone_and_varied():
    kw = {"item_id": "story_x", "phone": False, "animated": True}
    first = [T.resolve_move("auto", index=i, **kw) for i in range(40)]
    assert first == [T.resolve_move("auto", index=i, **kw) for i in range(40)]
    assert set(first) <= set(C.CAMERA_MOVES) - {"auto", "none"}
    assert len(set(first)) >= 3 and first.count("push_in") > 12
    assert all(T.resolve_move("auto", index=i, **{**kw, "phone": True}) == "none" for i in range(40))
    assert T.resolve_move("auto", index=1, **{**kw, "animated": False}) == "none"
    assert T.resolve_move("pull_out", index=1, **kw) == "pull_out"
    assert T.resolve_move("none", index=1, **kw) == "none"
    assert T.resolve_move("pull_out", index=1, **{**kw, "phone": True}) == "none"
    assert T.resolve_move("pull_out", index=1, **kw, enabled=False) == "none"
    assert T.resolve_move("auto", index=1, **kw, enabled=False) == "none"


def test_sequence_frame_mapping():
    f = T.sequence_frame_at
    assert f(0, 15, 10) == 0
    assert f(1 / 30, 15, 10) == 0       # a 30 fps frame between two sequence frames holds the earlier one
    assert f(2 / 30, 15, 10) == 1
    assert f(3 / 15, 15, 10) == 3       # exactly k / fps -> frame k despite float error
    assert f(0.6, 15, 10) == 9 and f(99, 15, 10) == 9   # clamped to the last frame
    assert f(-1, 15, 10) == 0
    # whole 30 fps shot: monotone, every sequence frame shown exactly 2 output frames
    shown = [f(i / 30, 15, 12) for i in range(24)]
    assert shown == sorted(shown) and all(shown.count(k) == 2 for k in range(12))


def test_head_tags_ride_the_head_anchor(week):
    """A character's tag (a GPA over the head) reaches the spec at the head anchor; no anchor, no tag."""
    d, ep, vt = week
    shot = next(s for s in ep.shots if s.overlay.kind != "phone_call" and len(s.characters) >= 1)
    shot.characters[0].tag = "3.2"
    spec = T.build_spec(d, ep, vt, _animate(d, ep, vt), StorytimeSettings())
    tags = {s.index: s.tags for s in spec.shots}
    assert [(g.char, g.text, g.x, g.r) for g in tags[shot.index]] == [(shot.characters[0].id, "3.2", 0.4, 0.1)]
    assert sum(len(v) for v in tags.values()) == 1
    spec = T.build_spec(d, ep, vt, _animate(d, ep, vt, skip_anchor={shot.characters[0].id}), StorytimeSettings())
    assert not any(s.tags for s in spec.shots)


def test_camera_moves_off_by_default_static_cuts(week):
    d, ep, vt = week
    spec = T.build_spec(d, ep, vt, _animate(d, ep, vt), StorytimeSettings())
    assert {s.move for s in spec.shots} == {"none"}  # no move ever upscales the frame
