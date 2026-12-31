"""Packaging: NNN-<slug>.mp4 (+ -tiktok.mp4 with long_cut), NNN-<slug>.png, one captions.txt for all."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from svp.render.runner import ffprobe
from svp.storytime import package as K
from svp.storytime.models import Episode, LineTime, VoiceTrack

from stage_fakes import make_idea_item, story_ctx, week_episode


def voice_for(ep: Episode, line_s: float = 1.0) -> VoiceTrack:
    """Every line lasts ``line_s`` seconds, back to back."""
    lines = [LineTime(index=ln.index, speaker=ln.speaker, start_s=i * line_s, end_s=(i + 1) * line_s, words=[])
             for i, ln in enumerate(ep.lines)]
    return VoiceTrack(duration_s=len(ep.lines) * line_s, lines=lines)


def with_extended(ep: Episode, idx) -> Episode:
    shots = [s.model_copy(update={"extended": s.index in idx}) for s in ep.shots]
    return ep.model_copy(update={"shots": shots, "send_to": "Send this to the friend who locks in weekly."})


def test_extended_windows_follow_the_shots_and_merge_neighbours():
    ep = with_extended(week_episode("story_x"), (9, 10, 20))
    v = voice_for(ep)
    first = {ln: s.index for s in ep.shots for ln in s.lines}
    w = K.extended_windows(ep, v)
    assert len(w) == 2                                   # 9+10 are neighbours -> one window
    assert w[0][0] == pytest.approx(min(i for i, s in first.items() if s == 9))
    assert w[0][1] == pytest.approx(max(i for i, s in first.items() if s == 10) + 1)


def test_keep_segments_is_the_frame_snapped_complement():
    assert K.keep_segments(10.0, [(2.01, 3.0), (6.0, 7.5)], 30) == [(0.0, 2.0), (3.0, 6.0), (7.5, 10.0)]
    assert K.keep_segments(10.0, [(0.0, 2.0)], 30) == [(2.0, 10.0)]
    assert K.keep_segments(10.0, [], 30) == [(0.0, 10.0)]


def test_caption_has_caption_send_line_and_hashtags():
    ep = with_extended(week_episode("story_x"), ())
    text = K.caption_text(ep)
    parts = text.strip().split("\n\n")
    assert parts[0] == ep.caption.strip()
    assert parts[1] == "Send this to the friend who locks in weekly."
    assert parts[2] == " ".join(ep.hashtags)
    old = ep.model_copy(update={"send_to": ""})
    assert "Send this" not in K.caption_text(old)


needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def _fake_render(item_dir: Path, ep: Episode, voice: VoiceTrack) -> float:
    from PIL import Image

    dur = voice.duration_s + 0.6
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=216x384:rate=30:duration={dur}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(item_dir / "final.mp4")], check=True)
    Image.new("RGB", (108, 192), (200, 30, 30)).save(item_dir / "thumb.jpg")
    (item_dir / "episode.json").write_text(ep.model_dump_json(), encoding="utf-8")
    (item_dir / "voice.json").write_text(voice.model_dump_json(), encoding="utf-8")
    return dur


@needs_ffmpeg
def test_package_short_version_by_default(tmp_path):
    """One video.mp4 for every platform: the render minus any shots marked extended."""
    ctx = story_ctx(tmp_path / "root")
    item_id = make_idea_item(ctx, 1)
    ep = with_extended(week_episode(item_id), (9, 20))
    voice = voice_for(ep, line_s=2.3)
    full = _fake_render(ctx.paths.item_dir(item_id), ep, voice)
    cut = sum(b - a for a, b in K.extended_windows(ep, voice))
    res = K.package_episode(ctx, item_id, tmp_path / "output")
    stem = f"001-{ctx.db.get_item(item_id).slug}"
    assert res.video == tmp_path / "output" / f"{stem}.mp4"
    assert sorted(p.name for p in res.video.parent.iterdir()) == sorted(["captions.txt", f"{stem}.mp4", f"{stem}.png"])
    assert res.tiktok_s is None and res.main_s == pytest.approx(full - cut, abs=0.1)
    assert any("aims for 40-45 s" in n for n in res.notes)   # this fake render runs long


@needs_ffmpeg
def test_package_long_cut(tmp_path):
    ctx = story_ctx(tmp_path / "root", long_cut=True)
    item_id = make_idea_item(ctx, 1)
    ep = with_extended(week_episode(item_id), (9, 20))
    voice = voice_for(ep, line_s=2.3)
    full = _fake_render(ctx.paths.item_dir(item_id), ep, voice)
    cut = sum(b - a for a, b in K.extended_windows(ep, voice))
    res = K.package_episode(ctx, item_id, tmp_path / "output")
    stem = res.video.stem
    out = res.video.parent
    assert sorted(p.name for p in out.iterdir()) == sorted(
        ["captions.txt", f"{stem}-tiktok.mp4", f"{stem}.mp4", f"{stem}.png"])
    assert res.tiktok_s == pytest.approx(full, abs=0.1) and 61 <= full <= 75 and res.notes == []
    assert res.main_s == pytest.approx(full - cut, abs=0.1)
    assert ffprobe(res.video).audio_codec == "aac"
    section = K.read_captions(out / "captions.txt")[stem]
    assert section.startswith("YouTube title: ")
    assert "Send this to your roommate.\nComment what your roommate did" in section
    from PIL import Image

    with Image.open(out / f"{stem}.png") as im:
        assert im.format == "PNG"


@needs_ffmpeg
def test_package_episode_without_extended_shots(tmp_path):
    ctx = story_ctx(tmp_path / "root")
    item_id = make_idea_item(ctx, 1)
    ep = week_episode(item_id)
    _fake_render(ctx.paths.item_dir(item_id), ep, voice_for(ep, line_s=1.5))   # ~42.6 s
    res = K.package_episode(ctx, item_id, tmp_path / "output")
    assert res.video.is_file() and not res.video.with_name(res.video.stem + "-tiktok.mp4").exists()  # the render
    assert res.main_s == pytest.approx(ffprobe(res.video).duration_s) and res.main_s < K.SHORT_MAX_S
    assert not any("send-to" in n for n in res.notes) and not any("40-45" in n for n in res.notes)  # the bible's caption_cta covers it


def test_package_needs_a_render(tmp_path):
    from svp.core.errors import PermanentError

    ctx = story_ctx(tmp_path / "root")
    item_id = make_idea_item(ctx, 1)
    with pytest.raises(PermanentError, match="render it first"):
        K.package_episode(ctx, item_id, tmp_path / "output")


def test_old_episode_json_still_loads():
    raw = json.loads(Path(__file__).parents[1].joinpath("fixtures", "storytime", "episode_week.json").read_text(
        encoding="utf-8"))
    ep = Episode.model_validate(raw)
    assert ep.send_to == "" and not any(s.extended for s in ep.shots)


def test_episode_stem_numbers_episodes(tmp_path):
    """New episodes get the next number; a re-package finds the number the episode already has."""
    assert K.episode_stem(tmp_path / "none", "a") == "001-a"
    for name in ("001-first.mp4", "001-first.png", "007-locking-in.png", "009-long-tiktok.mp4", "unnumbered.mp4",
                 "captions.txt"):
        (tmp_path / name).write_text("x")
    (tmp_path / "012-old-folder").mkdir()   # folders are not episodes
    assert K.episode_stem(tmp_path, "locking-in") == "007-locking-in"
    assert K.episode_stem(tmp_path, "long") == "009-long"
    assert K.episode_stem(tmp_path, "new-one") == "010-new-one"


def test_captions_file_keeps_one_section_per_episode_in_order(tmp_path):
    path = tmp_path / "captions.txt"
    K.write_caption(path, "002-b", "B caption\n\n#b\n")
    K.write_caption(path, "001-a", "A caption\n\nSend this.\n\n#a")
    K.write_caption(path, "002-b", "B again\n\n#b2")   # a remake replaces its section
    text = path.read_text(encoding="utf-8")
    assert text == "=== 001-a ===\nA caption\n\nSend this.\n\n#a\n\n=== 002-b ===\nB again\n\n#b2\n"
    assert K.read_captions(path) == {"001-a": "A caption\n\nSend this.\n\n#a", "002-b": "B again\n\n#b2"}


def test_post_text_leads_with_the_youtube_title():
    ep = with_extended(week_episode("story_x"), ())
    text = K.post_text(ep)
    head, rest = text.split("\n\n", 1)
    assert head == f"YouTube title: {ep.title}" and rest == K.caption_text(ep)
    long = ep.model_copy(update={"title": "word " * 40})
    assert len(K.post_text(long).split("\n", 1)[0]) <= len("YouTube title: ") + K.YT_TITLE_MAX


def test_caption_uses_series_tag_and_bible_cta():
    import yaml

    from svp.storytime.models import SeriesBible
    ep = with_extended(week_episode("story_x"), ())
    ep = ep.model_copy(update={"hashtags": ["#storytime", "#YourRoommate", "#college"]})
    raw = yaml.safe_load((Path(__file__).parents[2] / "config" / "storytime_bible.yaml").read_text(encoding="utf-8"))
    bible = SeriesBible.model_validate(raw).model_copy(update={
        "series_hashtag": "YourRoommate", "caption_cta": ["Send this to your roommate.", "Comment what yours did 👇"]})
    parts = K.caption_text(ep, bible).strip().split("\n\n")
    assert parts[1] == "Send this to your roommate.\nComment what yours did 👇"   # replaces the send-to line
    assert parts[2] == "#yourroommate #storytime #college"                        # series first, no repeat
    plain = K.caption_text(ep, bible.model_copy(update={"series_hashtag": "", "caption_cta": []}))
    assert "Send this to the friend who" in plain and plain.strip().endswith("#storytime #YourRoommate #college")
