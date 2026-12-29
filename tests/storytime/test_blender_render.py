"""Blender scene renderer: job resolution, catalog coverage, manifest, error mapping (no Blender needed)."""

from __future__ import annotations

import json
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from svp.core.config import StorytimeSettings
from svp.core.errors import PermanentError, RetryableError
from svp.core.paths import REPO_ROOT, STUDIO_CONFIG
from svp.storytime import catalog as C
from svp.storytime.blender import registry, render
from svp.storytime.models import Episode, SceneManifest, SeriesBible

FIX = REPO_ROOT / "tests" / "fixtures" / "storytime" / "episode_sample.json"
WEEK = REPO_ROOT / "tests" / "fixtures" / "storytime" / "episode_week.json"
BIBLE = STUDIO_CONFIG / "storytime_bible.yaml"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 4000


def bible() -> SeriesBible:
    return SeriesBible.model_validate(yaml.safe_load(BIBLE.read_text(encoding="utf-8")))


def sample_dict() -> dict:
    return json.loads(FIX.read_text(encoding="utf-8"))


def episode(**shot0) -> Episode:
    d = sample_dict()
    d["shots"][1].update(shot0)
    return Episode.model_validate(d)


@pytest.fixture(autouse=True)
def _no_gpu_lock(monkeypatch):
    @contextmanager
    def free():
        yield

    monkeypatch.setattr(render, "gpu_lock", free)


# -- catalog coverage ---------------------------------------------------------------------------------------------


def test_library_handles_every_catalog_key():
    assert registry.missing() == {}


def test_library_has_no_stale_handlers():
    assert registry.unknown() == {}


def test_registry_scan_finds_the_decorators():
    have = registry.registered()
    assert set(C.SETS) <= have["set"]
    assert "stand" in have["pose"] and "shocked" in have["expression"] and "trophy" in have["prop"]
    assert set(C.POSITIONS) <= have["position"]


def test_missing_reports_an_uncovered_key(monkeypatch):
    monkeypatch.setitem(registry.CATALOG_KINDS, "set", {**C.SETS, "moon_base": "x"})
    assert registry.missing() == {"set": ["moon_base"]}


# -- job resolution -----------------------------------------------------------------------------------------------


def test_job_has_one_frame_per_shot_with_filenames(tmp_path):
    ep = Episode.model_validate(sample_dict())
    job = render.build_job(ep, bible(), tmp_path, "final")
    assert [f["file"] for f in job["frames"]] == [f"shot_{i:02d}_a.png" for i in range(24)]
    assert (job["width"], job["height"]) == (1080, 1920)
    assert job["catalog"]["sets"] == list(C.SETS) and "looks" in job["catalog"]
    assert Path(job["output_dir"]).is_absolute()


def test_draft_quality_is_small_and_cheap(tmp_path):
    job = render.build_job(Episode.model_validate(sample_dict()), bible(), tmp_path, "draft")
    assert (job["width"], job["height"]) == (540, 960)
    assert job["quality"]["samples"] < render.QUALITY["final"]["samples"]


def test_cast_and_guest_looks_are_resolved(tmp_path):
    ep = Episode.model_validate(sample_dict())
    b = bible()
    job = render.build_job(ep, b, tmp_path)
    by_shot = {f["shot_index"]: f for f in job["frames"]}
    brody = by_shot[1]["characters"][0]
    assert brody["id"] == "brody" and brody["look"] == b.cast[0].look.model_dump()
    assert brody["look"]["accessory"] == "none" and brody["pose"] == "flex"  # cap removed (owner 2026-12-20)
    prof = next(c for c in by_shot[9]["characters"] if c["id"] == "prof")
    assert prof["look"] == ep.guests[0].look.model_dump()
    assert by_shot[14]["camera"] == "prop_closeup" and by_shot[14]["props"] == ["robot"] and by_shot[14]["focus"] == "robot"
    assert by_shot[0]["crowd"] is True and by_shot[0]["characters"] == []


def test_second_frame_replaces_the_character_pose_and_adds_a_b_file(tmp_path):
    second = {"id": "brody", "pose": "arms_up", "expression": "happy", "position": "center", "facing": "camera",
              "prop": None}
    ep = episode(second_frame=second)
    job = render.build_job(ep, bible(), tmp_path)
    names = [f["file"] for f in job["frames"]]
    assert names.count("shot_01_a.png") == 1 and "shot_01_b.png" in names
    a = next(f for f in job["frames"] if f["file"] == "shot_01_a.png")
    b = next(f for f in job["frames"] if f["file"] == "shot_01_b.png")
    assert a["characters"][0]["pose"] == "flex" and b["characters"][0]["pose"] == "arms_up"
    assert b["characters"][0]["look"] == a["characters"][0]["look"]
    assert (a["set"], a["camera"], a["seed"]) == (b["set"], b["camera"], b["seed"])  # same crowd, same set


def test_second_frame_for_a_character_not_yet_in_the_shot_is_added(tmp_path):
    second = {"id": "dev", "pose": "wave", "expression": "happy", "position": "right", "facing": "left", "prop": None}
    job = render.build_job(episode(second_frame=second), bible(), tmp_path)
    b = next(f for f in job["frames"] if f["file"] == "shot_01_b.png")
    assert [c["id"] for c in b["characters"]] == ["brody", "dev"]


def test_unknown_character_is_a_permanent_error(tmp_path):
    ep = episode(characters=[{"id": "zed", "pose": "stand", "expression": "happy", "position": "left",
                              "facing": "camera", "prop": None}])
    with pytest.raises(PermanentError, match="zed"):
        render.build_job(ep, bible(), tmp_path)


def test_crowd_look_dresses_every_extra_as_that_character(tmp_path):
    ep = episode(crowd=True, crowd_look="brody")
    job = render.build_job(ep, bible(), tmp_path)
    f = next(f for f in job["frames"] if f["shot_index"] == 1)
    assert f["crowd"] is True
    assert f["crowd_look"] == next(c.look.model_dump() for c in bible().cast if c.id == "brody")
    plain = next(f for f in job["frames"] if f["shot_index"] == 0)
    assert plain["crowd_look"] is None


def test_crowd_look_of_an_unknown_character_is_a_permanent_error(tmp_path):
    with pytest.raises(PermanentError, match="crowd_look"):
        render.build_job(episode(crowd=True, crowd_look="zed"), bible(), tmp_path)


def test_unknown_quality_is_a_permanent_error(tmp_path):
    with pytest.raises(PermanentError):
        render.build_job(Episode.model_validate(sample_dict()), bible(), tmp_path, "ultra")


# -- render_scenes with a fake Blender ---------------------------------------------------------------------------


def settings(**kw) -> StorytimeSettings:
    return StorytimeSettings(blender_exe="fake-blender.exe", scene_timeout_s=5.0, **kw)


def fake_runner(*, skip=(), tiny=(), code=0, stdout="SB: blender 5.3.1 frames 24\nSB: done 3.0s\n", calls=None):
    def run(cmd, **kw):
        if calls is not None:
            calls.append((cmd, kw))
        job = json.loads(Path(cmd[cmd.index("--") + 1]).read_text(encoding="utf-8"))
        out = Path(job["output_dir"])
        for fr in job["frames"]:
            for name in [fr["file"], *(v["file"] for v in fr.get("variants", []))]:
                if name in skip:
                    continue
                (out / name).write_bytes(b"x" * 10 if name in tiny else PNG)
        return subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr="")

    return run


def test_render_scenes_writes_frames_and_manifest(tmp_path):
    calls: list = []
    ep = episode(second_frame={"id": "brody", "pose": "wave", "expression": "happy", "position": "center",
                               "facing": "camera", "prop": None})
    m = render.render_scenes(tmp_path, ep, bible(), settings(), runner=fake_runner(calls=calls))
    assert isinstance(m, SceneManifest) and (m.width, m.height) == (1080, 1920)
    assert m.renderer == "blender 5.3.1 eevee"
    assert [s.index for s in m.shots] == list(range(24))
    assert m.shots[1].frames == ["scenes/shot_01_a.png", "scenes/shot_01_b.png"]
    assert m.shots[0].frames == ["scenes/shot_00_a.png"]
    saved = SceneManifest.model_validate_json((tmp_path / "scenes.json").read_text(encoding="utf-8"))
    assert saved == m
    cmd, kw = calls[0]
    assert cmd[0] == "fake-blender.exe" and "-b" in cmd and "--factory-startup" in cmd and "--python-exit-code" in cmd
    assert Path(cmd[cmd.index("-P") + 1]).name == "scene_builder.py" and Path(cmd[cmd.index("-P") + 1]).is_file()
    assert kw["timeout"] == 5.0
    assert (tmp_path / "scenes" / "job.json").is_file()


def test_quality_argument_overrides_the_setting(tmp_path):
    render.render_scenes(tmp_path, Episode.model_validate(sample_dict()), bible(), settings(scene_quality="final"),
                         quality="draft", runner=fake_runner())
    job = json.loads((tmp_path / "scenes" / "job.json").read_text(encoding="utf-8"))
    assert job["width"] == 540


def test_stale_frames_do_not_hide_a_failed_render(tmp_path):
    (tmp_path / "scenes").mkdir()
    (tmp_path / "scenes" / "shot_03_a.png").write_bytes(PNG)
    with pytest.raises(RetryableError, match="shot_03_a.png"):
        render.render_scenes(tmp_path, Episode.model_validate(sample_dict()), bible(), settings(),
                             runner=fake_runner(skip={"shot_03_a.png"}))


def test_trivial_png_is_retryable(tmp_path):
    with pytest.raises(RetryableError, match="shot_00_a.png"):
        render.render_scenes(tmp_path, Episode.model_validate(sample_dict()), bible(), settings(),
                             runner=fake_runner(tiny={"shot_00_a.png"}))


def test_blender_crash_is_retryable_with_the_output_tail(tmp_path):
    out = "\n".join(f"line {i}" for i in range(100)) + "\nTraceback: boom"
    with pytest.raises(RetryableError, match="boom") as ei:
        render.render_scenes(tmp_path, Episode.model_validate(sample_dict()), bible(), settings(),
                             runner=fake_runner(code=1, stdout=out))
    assert "code 1" in str(ei.value) and "line 0" not in str(ei.value)


def test_missing_catalog_keys_are_permanent(tmp_path):
    out = "RuntimeError: catalog keys not handled by the Blender library: set:moon_base"
    with pytest.raises(PermanentError, match="moon_base"):
        render.render_scenes(tmp_path, Episode.model_validate(sample_dict()), bible(), settings(),
                             runner=fake_runner(code=1, stdout=out))


def test_timeout_is_retryable(tmp_path):
    def run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 5.0, output=b"rendering frame 3", stderr=b"")

    with pytest.raises(RetryableError, match="timed out"):
        render.render_scenes(tmp_path, Episode.model_validate(sample_dict()), bible(), settings(), runner=run)


def test_missing_executable_is_permanent(tmp_path):
    def run(cmd, **kw):
        raise FileNotFoundError(cmd[0])

    with pytest.raises(PermanentError, match="not found"):
        render.render_scenes(tmp_path, Episode.model_validate(sample_dict()), bible(), settings(), runner=run)


def test_bad_episode_never_launches_blender(tmp_path):
    ep = episode(characters=[{"id": "zed", "pose": "stand", "expression": "happy", "position": "left",
                              "facing": "camera", "prop": None}])

    def run(cmd, **kw):  # pragma: no cover - must not be called
        raise AssertionError("blender launched")

    with pytest.raises(PermanentError):
        render.render_scenes(tmp_path, ep, bible(), settings(), runner=run)


# -- talk / blink variants ------------------------------------------------------------------------------------


def week() -> Episode:
    return Episode.model_validate(json.loads(WEEK.read_text(encoding="utf-8")))


def test_variants_cover_speaking_characters_and_blink(tmp_path):
    job = render.build_job(week(), bible(), tmp_path, "final")
    by = {f["shot_index"]: f for f in job["frames"]}
    # shot 1: Dev speaks line 1; shot 0: narrator only (nobody on screen speaks) -> blink only
    assert [v["key"] for v in by[1]["variants"]] == ["dev:half", "dev:open", "blink"]
    assert [v["file"] for v in by[1]["variants"]] == ["shot_01_dev_half.png", "shot_01_dev_open.png", "shot_01_blink.png"]
    assert [v["key"] for v in by[0]["variants"]] == ["blink"]
    assert [v["key"] for v in by[10]["variants"]] == ["brody:half", "brody:open", "blink"]


def test_variants_can_be_switched_off(tmp_path):
    job = render.build_job(week(), bible(), tmp_path, "final", variants=False)
    assert all(f["variants"] == [] for f in job["frames"])


def test_speaker_not_on_screen_gets_no_mouth_variants(tmp_path):
    ep = week()
    ep.shots[1].characters = [c for c in ep.shots[1].characters if c.id != "dev"] or ep.shots[1].characters
    ep.shots[1].characters[0].id = "brody"      # Dev (the speaker) is not in the shot any more
    job = render.build_job(ep, bible(), tmp_path)
    assert [v["key"] for v in next(f for f in job["frames"] if f["shot_index"] == 1)["variants"]] == ["blink"]


def test_manifest_lists_variants(tmp_path):
    m = render.render_scenes(tmp_path, week(), bible(), settings(), runner=fake_runner())
    assert m.shots[1].variants == {"dev:half": "scenes/shot_01_dev_half.png", "dev:open": "scenes/shot_01_dev_open.png",
                                   "blink": "scenes/shot_01_blink.png"}
    assert m.shots[0].variants == {"blink": "scenes/shot_00_blink.png"}
    saved = SceneManifest.model_validate_json((tmp_path / "scenes.json").read_text(encoding="utf-8"))
    assert saved == m


def test_missing_variant_frame_is_retryable(tmp_path):
    with pytest.raises(RetryableError, match="shot_01_dev_open.png"):
        render.render_scenes(tmp_path, week(), bible(), settings(), runner=fake_runner(skip={"shot_01_dev_open.png"}))


def test_crowd_extras_never_wear_the_cast_colours(tmp_path):
    """The cast's shirt colours (Dev's yellow, Brody's red) are reserved: crowd extras pick from the rest."""
    job = render.build_job(week(), bible(), tmp_path, "draft")
    reserved = {c.look.top_color for c in bible().cast}
    assert reserved and not reserved & set(job["vocab"]["color"])
    assert set(render.vocab_payload()["color"]) == set(C.COLORS)
