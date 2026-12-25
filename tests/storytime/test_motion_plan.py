"""Animation plan (PLAN D28): pure Python, no Blender."""

from __future__ import annotations

import json
import math
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from svp.core.config import StorytimeSettings
from svp.core.paths import REPO_ROOT, STUDIO_CONFIG
from svp.storytime import catalog as C
from svp.storytime.assemble import timeline
from svp.storytime.blender import anim_plan, render
from svp.storytime.models import Episode, SceneManifest, SeriesBible, VoiceTrack

WEEK = REPO_ROOT / "tests" / "fixtures" / "storytime" / "episode_week.json"
BIBLE = STUDIO_CONFIG / "storytime_bible.yaml"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 4000


def week() -> Episode:
    return Episode.model_validate(json.loads(WEEK.read_text(encoding="utf-8")))


def bible() -> SeriesBible:
    return SeriesBible.model_validate(yaml.safe_load(BIBLE.read_text(encoding="utf-8")))


def make_voice(ep: Episode) -> VoiceTrack:
    """Synthetic voice track: every line 2.0 s of words 0.3 s long, 0.2 s gaps between lines."""
    lines, t = [], 0.3
    for ln in ep.lines:
        words, w0 = [], t
        for i, w in enumerate(ln.text.split()[:6]):
            words.append({"word": w, "start_s": w0 + i * 0.32, "end_s": w0 + i * 0.32 + 0.3})
        end = words[-1]["end_s"]
        lines.append({"index": ln.index, "speaker": ln.speaker, "start_s": t, "end_s": end, "words": words})
        t = end + 0.2
    return VoiceTrack.model_validate({"duration_s": t, "lines": lines})


def shot_with(ep, **kw):
    sh = ep.shots[1].model_copy(deep=True)
    sh.characters[0] = sh.characters[0].model_copy(update=kw)
    return sh


def plan_for(ep, voice, shot, fps=15):
    wins = timeline.shot_windows(ep, voice)
    return anim_plan.shot_plan(ep.item_id, shot, ep, voice, wins[shot.index], fps), wins[shot.index]


def test_frame_count_matches_shot_windows():
    ep = week()
    v = make_voice(ep)
    for shot, win in zip(ep.shots, timeline.shot_windows(ep, v)):
        p = anim_plan.shot_plan(ep.item_id, shot, ep, v, win, 15)
        assert p["frame_count"] == math.ceil(round((win[1] - win[0]) * 15, 6))
        for ch in p["chars"].values():
            for name in anim_plan.CHANNELS:
                if name != "motion":
                    assert len(ch[name]) == p["frame_count"], name


def test_plan_deterministic_and_seeded():
    ep = week()
    v = make_voice(ep)
    a, _ = plan_for(ep, v, ep.shots[2])
    b, _ = plan_for(ep, v, ep.shots[2])
    assert a == b
    other = ep.model_copy(update={"item_id": "other_item"})
    c, _ = plan_for(other, v, other.shots[2])
    assert c != a


def test_mouth_lines_up_with_word_times():
    ep = week()
    v = make_voice(ep)
    shot = ep.shots[1]                       # dev speaks line 1
    sid = shot.characters[0].id
    assert ep.lines[1].speaker == sid
    p, win = plan_for(ep, v, shot)
    mouth = p["chars"][sid]["mouth"]
    words = [(w.start_s, w.end_s) for w in v.lines[1].words]
    for k, m in enumerate(mouth):
        t = win[0] + k / 15
        inside = any(a <= t < b for a, b in words)
        if m:
            assert inside, (k, t)
    assert any(mouth) and 1 in mouth          # calm talking: half is the usual shape
    first = next(k for k, m in enumerate(mouth) if m)
    assert win[0] + first / 15 >= words[0][0] - 1e-6


def test_narrator_shots_have_closed_mouths():
    ep = week()
    v = make_voice(ep)
    shot = next(s for s in ep.shots if ep.lines[s.lines[0]].speaker == "narrator" and s.characters)
    p, _ = plan_for(ep, v, shot)
    for ch in p["chars"].values():
        assert not any(ch["mouth"])


def test_blink_spacing():
    ep = week()
    v = make_voice(ep)
    p, _ = plan_for(ep, v, ep.shots[0])
    n = p["frame_count"]
    rng_ep = ep
    # long synthetic run: spacing between blink starts is 2.5-5 s, each blink 2-3 frames
    import random
    b = anim_plan.blink_track(random.Random(5), 15 * 60, 15)
    starts = [k for k in range(len(b)) if b[k] and not (k and b[k - 1])]
    assert len(starts) >= 8
    gaps = [(y - x) / 15 for x, y in zip(starts, starts[1:])]
    assert all(2.3 <= g <= 5.3 for g in gaps), gaps
    runs, k = [], 0
    while k < len(b):
        if b[k]:
            j = k
            while j < len(b) and b[j]:
                j += 1
            runs.append(j - k)
            k = j
        else:
            k += 1
    assert set(runs[:-1]) <= {2, 3} and n > 0 and rng_ep


@pytest.mark.parametrize("motion", sorted(C.MOTIONS))
def test_every_motion_bounded_smooth_and_zero_at_start(motion):
    ep = week()
    v = make_voice(ep)
    shot = shot_with(ep, motion=motion)
    shot = shot.model_copy(update={"lines": [1, 2, 3]})
    long_win = (0.0, 6.0)
    p = anim_plan.shot_plan(ep.item_id, shot, ep, v, long_win, 15)
    ch = p["chars"][shot.characters[0].id]
    for name, lim in anim_plan.BOUNDS.items():
        rows = ch[name] if name != "breath" else [[x] for x in ch[name]]
        for r in rows:
            assert all(abs(x) <= lim + 1e-6 for x in r), (name, r)
    for name in ("head", "torso", "body", "arm"):
        assert all(abs(x) < 1e-6 for x in ch[name][0]), name
    assert abs(ch["breath"][0]) < 1e-6
    if motion != "tremble":                      # tremble shivers on purpose; everything else must not jump
        steps = {"head": 9.0, "torso": 5.0, "body": 0.05, "arm": 30.0}
        for name, lim in steps.items():
            for a, b in zip(ch[name], ch[name][1:]):
                assert all(abs(x - y) <= lim for x, y in zip(a, b)), (name, a, b)


def test_motions_actually_move():
    ep = week()
    v = make_voice(ep)
    def span(motion, name, i):
        sh = shot_with(ep, motion=motion).model_copy(update={"lines": [2]})
        p = anim_plan.shot_plan(ep.item_id, sh, ep, v, (0.0, 4.0), 15)
        col = [r[i] for r in p["chars"][sh.characters[0].id][name]]
        return max(col) - min(col)
    assert span("nod", "head", 0) > 8
    assert span("shake_head", "head", 2) > 20
    assert span("tilt", "head", 1) > 8
    assert span("bounce", "body", 2) > 0.03
    assert span("slump", "head", 0) > 15
    assert span("look_around", "head", 2) > 30
    assert span("lean_in", "torso", 0) > 6
    assert span("gesture", "arm", 0) > 25
    assert span("idle", "head", 1) < 12


def test_idle_never_static_and_small():
    ep = week()
    v = make_voice(ep)
    sh = ep.shots[2].model_copy(update={"lines": [2]})
    p = anim_plan.shot_plan(ep.item_id, sh, ep, v, (0.0, 6.0), 15)
    for ch in p["chars"].values():
        assert max(ch["breath"]) - min(ch["breath"]) > 0.002
        assert max(r[1] for r in ch["torso"]) - min(r[1] for r in ch["torso"]) > 0.3
        assert max(abs(r[1]) for r in ch["head"]) <= 6.0


def test_gesture_falls_back_without_free_arm():
    ep = week()
    v = make_voice(ep)
    sh = shot_with(ep, motion="gesture", pose="phone")
    p, _ = plan_for(ep, v, sh)
    assert p["chars"][sh.characters[0].id]["arm_side"] == 0


@pytest.fixture
def _no_lock(monkeypatch):
    @contextmanager
    def free():
        yield
    monkeypatch.setattr(render, "gpu_lock", free)


def fake_blender(job_holder):
    def run(cmd, **kw):
        job = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
        job_holder.append(job)
        out = Path(job["output_dir"])
        anchors = {}
        for fr in job["frames"]:
            anim = fr.get("anim")
            if anim:
                d = out / anim["dir"]
                d.mkdir(parents=True, exist_ok=True)
                for k in range(anim["frame_count"]):
                    (d / f"f_{k:04d}.png").write_bytes(PNG)
                anchors[str(fr["shot_index"])] = {c["id"]: {"x": 0.5, "y": 0.4, "r": 0.2} for c in fr["characters"]}
            else:
                (out / fr["file"]).write_bytes(PNG)
                for v in fr["variants"]:
                    (out / v["file"]).write_bytes(PNG)
        (out / "anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
        return type("P", (), {"returncode": 0, "stdout": "SB: blender 5.3.1\n", "stderr": ""})()
    return run


def test_animated_manifest_valid(tmp_path, _no_lock):
    ep, v = week(), None
    v = make_voice(ep)
    jobs = []
    st = StorytimeSettings(motion="animated", anim_fps=15)
    m = render.render_scenes(tmp_path, ep, bible(), st, voice=v, runner=fake_blender(jobs))
    assert m.mode == "animated"
    SceneManifest.model_validate_json((tmp_path / "scenes.json").read_text(encoding="utf-8"))
    wins = timeline.shot_windows(ep, v)
    for s, w in zip(m.shots, wins):
        assert s.sequence == f"scenes/shot_{s.index:02d}/f_%04d.png"
        assert s.sequence_fps == 15 and s.frame_count == math.ceil(round((w[1] - w[0]) * 15, 6))
        assert s.variants == {} and s.frames[0] == f"scenes/shot_{s.index:02d}_a.png"
        assert (tmp_path / s.frames[0]).is_file()
        assert set(s.anchors) == {c.id for c in ep.shots[s.index].characters}
    assert jobs[0]["quality"]["samples"] == render.ANIM_QUALITY["final"]["samples"]


def test_missing_frame_is_retryable(tmp_path, _no_lock):
    from svp.core.errors import RetryableError
    ep, v = week(), make_voice(week())
    inner = fake_blender([])

    def run(cmd, **kw):
        r = inner(cmd, **kw)
        job = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
        (Path(job["output_dir"]) / "shot_02" / "f_0003.png").unlink()
        return r
    with pytest.raises(RetryableError):
        render.render_scenes(tmp_path, ep, bible(), StorytimeSettings(), voice=v, runner=run)


@pytest.mark.parametrize("kw", [dict(motion="stills"), dict(motion="animated")])
def test_stills_mode_unchanged(tmp_path, _no_lock, kw):
    ep = week()
    voice = make_voice(ep) if kw["motion"] == "stills" else None   # stills settings with a voice, or animated without
    jobs = []
    m = render.render_scenes(tmp_path, ep, bible(), StorytimeSettings(**kw), voice=voice, runner=fake_blender(jobs))
    assert m.mode == "stills"
    assert all(s.sequence is None and s.variants for s in m.shots if ep.shots[s.index].characters)
    assert all("anim" not in fr for fr in jobs[0]["frames"])
    assert jobs[0]["quality"]["samples"] == render.QUALITY["final"]["samples"]
    assert "png_compression" not in jobs[0]
