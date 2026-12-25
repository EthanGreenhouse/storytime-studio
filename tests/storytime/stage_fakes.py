"""Fakes shared by the storytime stage and runner tests: no GPU, Blender, Node, Kokoro or network."""

from __future__ import annotations

import json
import subprocess
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from svp.core.io import write_json_atomic
from svp.core.testing import make_context
from svp.storytime import stages
from svp.storytime.assemble import render as assemble_render
from svp.storytime.assemble import voice as assemble_voice
from svp.storytime.blender import render as blender_render
from svp.storytime.models import Episode
from svp.storytime.writer.ideas import Idea

from test_assemble_helpers import WEEK, FakeEngine

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 4000


def story_ctx(tmp_path, **storytime):
    overrides = {"runner": {"pipeline": "storytime"}, "storytime": {"scene_quality": "draft", **storytime}}
    return make_context(tmp_path, settings_overrides=overrides)


_WORDS = ["pizza", "elevator", "umbrella", "hiccup", "guitar", "lizard", "pillow", "trumpet", "ladder", "cactus",
          "blender", "kayak", "hammock", "walrus", "trombone", "sandwich", "marble", "turnip", "scooter", "pigeon"]


def rule_for(n: int) -> str:
    return f"every time you lie a {_WORDS[n % 20]} {_WORDS[(n * 7 + 3) % 20]} {_WORDS[(n * 3 + 11) % 20]} {n} appears"


def idea(n: int = 1, title: str | None = None) -> dict:
    return {"rule": rule_for(n), "logline": f"escalation {n}",
            "title": title or f"Your roommate lies, part {n}"}


def week_episode(item_id: str, revision: int = 0) -> Episode:
    ep = Episode.model_validate(json.loads(Path(WEEK).read_text(encoding="utf-8")))
    return ep.model_copy(update={"item_id": item_id, "revision": revision})


def fake_episode_from_draft(calls: list | None = None):
    """An ``episode_from_draft`` that accepts any draft and returns the week fixture at the given revision."""
    def fake(raw, item_id, bible, *, revision=0):
        if calls is not None:
            calls.append({"raw": raw, "item_id": item_id, "revision": revision})
        return week_episode(item_id, revision), []
    return fake


def give_draft(ctx, item_id: str, draft: dict | None = None) -> None:
    """Stand in for Claude Code: save a draft.json for the item (any dict passes the faked validation)."""
    write_json_atomic(ctx.paths.item_dir(item_id) / "draft.json", draft if draft is not None else {"fake": True})


def blender_fake(cmd, **kw):
    job = json.loads(Path(cmd[cmd.index("--") + 1]).read_text(encoding="utf-8"))
    out = Path(job["output_dir"])
    anchors: dict = {}
    for fr in job["frames"]:
        for name in [fr["file"], *(v["file"] for v in fr.get("variants", []))]:
            (out / name).write_bytes(PNG)
        anim = fr.get("anim")
        if anim:      # D28 animated mode: image sequence + head anchors
            (out / anim["dir"]).mkdir(parents=True, exist_ok=True)
            for k in range(anim["frame_count"]):
                (out / anim["dir"] / f"f_{k:04d}.png").write_bytes(PNG)
            anchors[str(fr["shot_index"])] = {c["id"]: {"x": 0.5, "y": 0.4, "r": 0.2} for c in fr["characters"]}
    if anchors:
        (out / "anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
    return subprocess.CompletedProcess(cmd, 0, stdout="SB: blender 5.3.1 frames 1\n", stderr="")


def remotion_fake(spec_path, out, thumb, **kw):
    out.write_bytes(b"video")
    thumb.write_bytes(b"thumb")


def install_fakes(monkeypatch, write_calls: list | None = None) -> None:
    """Route every heavy storytime step to a fake (module attributes the stages call)."""
    @contextmanager
    def free():
        yield

    monkeypatch.setattr(stages, "episode_from_draft", fake_episode_from_draft(write_calls))
    monkeypatch.setattr(stages, "synthesize", partial(assemble_voice.synthesize, engine=FakeEngine(word_s=0.25)))
    monkeypatch.setattr(stages, "render_scenes", partial(blender_render.render_scenes, runner=blender_fake))
    monkeypatch.setattr(blender_render, "gpu_lock", free)
    monkeypatch.setattr(stages, "assemble_episode", partial(assemble_render.assemble_episode, render=remotion_fake))
    monkeypatch.setattr(assemble_render, "verify", lambda spec, v, t: type(
        "I", (), {"size_bytes": 10, "duration_s": spec.duration_s})())


def make_idea_item(ctx, n: int = 1, status: str = "discovered", draft: bool = True) -> str:
    from svp.storytime.studio import create_item

    item_id = create_item(ctx, Idea.model_validate(idea(n)))
    if draft:
        give_draft(ctx, item_id)
    if status != "discovered":
        ctx.db.transition(item_id, "discovered", status)
    return item_id
