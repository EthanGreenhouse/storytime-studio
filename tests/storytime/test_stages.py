"""Storytime stages: past rules, write (draft.json, D57) / rewrite, voice, scenes, render (all faked)."""

from __future__ import annotations

import pytest

from svp.core.paths import STUDIO_CONFIG
from svp.core.errors import PermanentError
from svp.storytime import stages
from svp.storytime.models import Episode, SceneManifest, VoiceTrack
from svp.storytime.writer import DraftProblems, NeedsScript

from stage_fakes import give_draft, install_fakes, make_idea_item, rule_for, story_ctx


# -- bible ------------------------------------------------------------------------------------------------------


def test_load_bible_reads_the_instance_file(tmp_path):
    ctx = story_ctx(tmp_path)
    assert stages.load_bible(ctx).name == "Hollis State"
    (ctx.paths.config / "storytime_bible.yaml").write_text(
        (STUDIO_CONFIG / "storytime_bible.yaml").read_text(encoding="utf-8")
        .replace('name: "Hollis State"', 'name: "Other U"'), encoding="utf-8")
    assert stages.load_bible(ctx).name == "Other U"


# -- past rules -----------------------------------------------------------------------------------------------------


def test_ideate_avoid_window_is_the_last_60_items(tmp_path):
    ctx = story_ctx(tmp_path)
    for n in range(65):
        make_idea_item(ctx, n)
        ctx.now.advance(minutes=1)
    rules = stages._past_rules(ctx)
    assert len(rules) == 60
    assert rule_for(64) in rules and rule_for(0) not in rules


# -- write / remake ---------------------------------------------------------------------------------------------


def test_write_creates_episode_json_and_moves_to_scripted(tmp_path, monkeypatch):
    calls: list = []
    install_fakes(monkeypatch, calls)
    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx)
    res = stages.write(item_id, ctx)
    assert res.outcome == "ok" and ctx.db.get_item(item_id).status == "scripted"
    ep = Episode.model_validate_json((ctx.paths.items / item_id / "episode.json").read_text("utf-8"))
    assert ep.item_id == item_id and ep.revision == 0
    assert calls[0] == {"raw": {"fake": True}, "item_id": item_id, "revision": 0}


def test_write_validates_a_real_draft(tmp_path):
    from test_writer import draft_dict

    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx, draft=False)
    give_draft(ctx, item_id, draft_dict())
    stages.write(item_id, ctx)
    ep = Episode.model_validate_json((ctx.paths.items / item_id / "episode.json").read_text("utf-8"))
    assert ep.item_id == item_id and ep.model == "claude-code" and ep.send_to.startswith("Send this to the friend who")


def test_write_without_a_draft_asks_for_a_script(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx, draft=False)
    with pytest.raises(NeedsScript, match=f"svp brief {item_id.removeprefix('story_')}"):
        stages.write(item_id, ctx)
    assert ctx.db.get_item(item_id).status == "discovered"


def test_bad_or_broken_draft_lists_problems_and_keeps_the_status(tmp_path):
    from test_writer import draft_dict

    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx, draft=False)
    (ctx.paths.items / item_id / "draft.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(DraftProblems, match="not valid JSON"):
        stages.write(item_id, ctx)
    bad = draft_dict()
    bad["shots"][3]["set"] = "moon_base"
    give_draft(ctx, item_id, bad)
    with pytest.raises(DraftProblems, match="moon_base"):
        stages.write(item_id, ctx)
    assert ctx.db.get_item(item_id).status == "discovered"
    assert not (ctx.paths.items / item_id / "episode.json").exists()


def test_write_rejects_wrong_status_and_missing_idea(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx, status="scripted")
    with pytest.raises(PermanentError):
        stages.write(item_id, ctx)
    with pytest.raises(PermanentError):
        stages.write("story_nope", ctx)


def test_rewrite_bumps_revision_and_removes_stale_files(tmp_path, monkeypatch):
    calls: list = []
    install_fakes(monkeypatch, calls)
    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx)
    stages.write(item_id, ctx)
    d = ctx.paths.items / item_id
    for name in ("voice.wav", "voice.json", "scenes.json", "final.mp4", "thumb.jpg", "qa.json", "story_spec.json"):
        (d / name).write_bytes(b"old")
    (d / "scenes").mkdir()
    (d / "scenes" / "shot_00_a.png").write_bytes(b"old")
    ctx.db.transition(item_id, "scripted", "discovered", "manual retry from scripted")
    give_draft(ctx, item_id, {"fake": 2})

    res = stages.write(item_id, ctx)

    assert res.outcome == "ok" and ctx.db.get_item(item_id).status == "scripted"
    assert calls[1] == {"raw": {"fake": 2}, "item_id": item_id, "revision": 1}
    assert Episode.model_validate_json((d / "episode.json").read_text("utf-8")).revision == 1
    for name in ("voice.wav", "voice.json", "scenes.json", "final.mp4", "thumb.jpg", "qa.json", "story_spec.json", "scenes"):
        assert not (d / name).exists(), name
    assert (d / "episode.json").is_file() and (d / "idea.json").is_file()


def test_failed_rewrite_keeps_the_old_artifacts(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx)
    stages.write(item_id, ctx)
    d = ctx.paths.items / item_id
    (d / "final.mp4").write_bytes(b"old")
    ctx.db.transition(item_id, "scripted", "discovered", "x")

    def boom(*a, **k):
        raise DraftProblems(["bad"])

    monkeypatch.setattr(stages, "episode_from_draft", boom)
    with pytest.raises(DraftProblems):
        stages.write(item_id, ctx)
    assert (d / "final.mp4").exists() and ctx.db.get_item(item_id).status == "discovered"


# -- voice / scenes / render ------------------------------------------------------------------------------------


def test_voice_scenes_render_chain(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    ctx = story_ctx(tmp_path)
    item_id = make_idea_item(ctx)
    d = ctx.paths.items / item_id
    stages.write(item_id, ctx)

    assert stages.voice(item_id, ctx).to_status == "voiced"
    assert ctx.db.get_item(item_id).status == "voiced"
    vt = VoiceTrack.model_validate_json((d / "voice.json").read_text("utf-8"))
    assert (d / "voice.wav").is_file() and vt.duration_s > 3

    assert stages.scenes(item_id, ctx).to_status == "assembled"
    manifest = SceneManifest.model_validate_json((d / "scenes.json").read_text("utf-8"))
    assert manifest.shots and all((d / f).is_file() for s in manifest.shots for f in s.frames)

    assert stages.render(item_id, ctx).to_status == "rendered"
    assert ctx.db.get_item(item_id).status == "rendered"
    assert (d / "final.mp4").is_file() and (d / "thumb.jpg").is_file() and (d / "story_spec.json").is_file()
