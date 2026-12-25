"""The studio ``svp`` CLI (D56/D57): wiring of every command, with a test Context (no model, GPU or network)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from svp import cli

sys.path.insert(0, str(Path(__file__).parent / "storytime"))
from stage_fakes import give_draft, make_idea_item, story_ctx  # noqa: E402


@pytest.fixture
def ctx(tmp_path):
    return story_ctx(tmp_path / "root")


def test_status_and_item(ctx, capsys):
    item_id = make_idea_item(ctx, 1)
    assert cli.main(["status"], ctx=ctx) == 0
    out = capsys.readouterr().out
    assert "discovered" in out and "spend" not in out
    assert cli.main(["item", item_id], ctx=ctx) == 0
    assert item_id in capsys.readouterr().out
    assert cli.main(["item", "story_nope"], ctx=ctx) == 1


def test_retry_moves_back_and_skip_drops(ctx, capsys):
    item_id = make_idea_item(ctx, 1, status="voiced")
    assert cli.main(["retry", item_id, "--from", "rendered", "--yes"], ctx=ctx) == 1   # forward is not a retry
    assert cli.main(["retry", item_id, "--from", "scripted", "--yes"], ctx=ctx) == 0
    assert ctx.db.get_item(item_id).status == "scripted"
    assert cli.main(["skip", item_id, "--reason", "meh"], ctx=ctx) == 0
    assert ctx.db.get_item(item_id).status == "skipped"
    assert cli.main(["skip", item_id], ctx=ctx) == 1


def test_premises_command_prints_the_brief(ctx, tmp_path, capsys):
    path = tmp_path / "premises.md"
    assert cli.main(["premises", "-n", "2", "--file", str(path)], ctx=ctx) == 0
    out = capsys.readouterr().out
    assert "Premise brief: pitch 2 premises" in out and str(path.resolve()) in out
    assert path.read_text(encoding="utf-8").startswith("# Premises")


def test_brief_command_scripts_marked_premises_once(ctx, tmp_path, capsys):
    path = tmp_path / "premises.md"
    path.write_text("# Premises\n\n- [x] **Dog vote**\n  Rule: Dogs can vote.\n  Week: w\n"
                    "- [ ] **Not wanted**\n  Rule: Cats can fly.\n", encoding="utf-8")
    assert cli.main(["brief", "--file", str(path)], ctx=ctx) == 0
    out = capsys.readouterr().out
    draft = ctx.paths.item_dir("story_dog-vote") / "draft.json"
    assert "Episode brief: Dog vote" in out and str(draft.resolve()) in out and "Cats can fly" not in out
    assert "`dog-vote`" in path.read_text(encoding="utf-8")            # the slug is written back
    give_draft(ctx, "story_dog-vote")
    assert cli.main(["brief", "--file", str(path)], ctx=ctx) == 0
    assert "nothing to script" in capsys.readouterr().out
    assert cli.main(["brief", "dog-vote", "--note", "meaner ending", "--file", str(path)], ctx=ctx) == 0
    assert "meaner ending" in capsys.readouterr().out
    assert cli.main(["brief", "nope", "--file", str(path)], ctx=ctx) == 1


def test_brief_for_an_item_not_in_premises(ctx, tmp_path, capsys):
    item_id = make_idea_item(ctx, 1)
    slug = item_id.removeprefix("story_")
    assert cli.main(["brief", "--file", str(tmp_path / "none.md")], ctx=ctx) == 0
    assert "no premise in" in capsys.readouterr().out
    assert cli.main(["brief", slug, "--file", str(tmp_path / "none.md")], ctx=ctx) == 0
    out = capsys.readouterr().out
    assert str((ctx.paths.item_dir(item_id) / "draft.json").resolve()) in out and "svp make" in out
    ctx.db.transition(item_id, "discovered", "rendered", "made")
    assert cli.main(["brief", slug, "--file", str(tmp_path / "none.md")], ctx=ctx) == 0
    assert f"svp retry {item_id} --from discovered --yes" in capsys.readouterr().out   # a remake


def test_brief_rotates_structures_and_keeps_the_choice(ctx, tmp_path, capsys):
    """D59: each marked premise gets the least recently used structure (or its own Shape:), saved in idea.json."""
    from svp.core.io import read_model
    from svp.storytime.writer import Idea, structures

    path = tmp_path / "premises.md"
    path.write_text("# Premises\n\n- [x] **One**\n  Rule: Dogs can vote.\n"
                    "- [x] **Two**\n  Rule: Cats can fly.\n"
                    "- [x] **Three**\n  Rule: Rain is free.\n  Shape: one night\n", encoding="utf-8")
    assert cli.main(["brief", "--file", str(path)], ctx=ctx) == 0
    out = capsys.readouterr().out
    got = [read_model(ctx.paths.item_dir(f"story_{s}") / "idea.json", Idea).structure for s in ("one", "two", "three")]
    first, second = structures.DEFAULT_ORDER[:2]
    assert got == [first, second, "one_night"]
    assert f"# Structure: {first} (" in out and f'Set "structure": "{second}"' in out
    assert cli.main(["brief", "one", "--file", str(path)], ctx=ctx) == 0     # a second brief keeps the choice
    assert f"# Structure: {first} (" in capsys.readouterr().out


def test_make_with_nothing_marked_is_ok(ctx, tmp_path, capsys):
    path = tmp_path / "premises.md"
    path.write_text("# Premises\n", encoding="utf-8")
    assert cli.main(["make", "--file", str(path), "--out", str(tmp_path / "out")], ctx=ctx) == 0
    assert "nothing to make" in capsys.readouterr().out


def test_package_unrendered_item_is_an_error(ctx, tmp_path, capsys):
    item_id = make_idea_item(ctx, 1)
    assert cli.main(["package", item_id, "--out", str(tmp_path / "out")], ctx=ctx) == 2
    assert "render it first" in capsys.readouterr().err
