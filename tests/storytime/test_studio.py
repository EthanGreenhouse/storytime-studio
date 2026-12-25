"""``svp make`` (D56/D57): only [x] premises with a script, once each; failures don't stop the others."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from svp.core.models import QAReport
from svp.storytime import premises as P
from svp.storytime import stages, studio
from svp.storytime.package import PackageResult

from stage_fakes import give_draft, install_fakes, rule_for, story_ctx

FILE = """# Premises

- [x] **First one** `first-one`
  Rule: {r1}
  Week: week one
- [ ] **Not wanted** `not-wanted`
  Rule: {r2}
  Week: week two
- [x] **Hand written**
  Rule: {r3}
"""


@pytest.fixture
def setup(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    ctx = story_ctx(tmp_path / "root")
    path = tmp_path / "premises.md"
    path.write_text(FILE.format(r1=rule_for(1), r2=rule_for(2), r3=rule_for(3)), encoding="utf-8")
    packaged: list[str] = []

    def fake_package(ctx_, item_id, out_root):
        packaged.append(item_id)
        d = Path(out_root) / "2026-12-25" / ctx_.db.get_item(item_id).slug
        d.mkdir(parents=True, exist_ok=True)
        return PackageResult(item_id=item_id, dir=d, main_s=55.0, tiktok_s=66.0, notes=["a note"])

    monkeypatch.setattr(studio, "package_episode", fake_package)
    monkeypatch.setattr(studio.qa, "check", lambda item_id, ctx_: QAReport(
        item_id=item_id, created_at=datetime(2026, 12, 25, tzinfo=UTC), verdict="pass", checks=[]))
    return ctx, path, packaged


def script_all(ctx, path):
    """Stand in for Claude Code after ``svp brief``: every marked premise gets its item and a draft.json."""
    ps = P.read(path)
    taken = {p.slug for p in ps if p.slug}
    for p in ps:
        if p.marked and not p.made:
            give_draft(ctx, studio.ensure_item(ctx, path, p, taken))


def test_make_runs_only_marked_premises_and_tags_them(setup, tmp_path):
    ctx, path, packaged = setup
    script_all(ctx, path)
    lines: list[str] = []
    results = studio.make(ctx, path, tmp_path / "output", out=lines.append)
    assert [r.ok for r in results] == [True, True]
    assert packaged == ["story_first-one", "story_hand-written"]
    assert all(ctx.db.get_item(i).status == "rendered" for i in packaged)
    ps = P.read(path)
    assert [(p.slug, p.made) for p in ps] == [("first-one", True), ("not-wanted", False), ("hand-written", True)]
    assert "a note" in "\n".join(lines) and "made 2 of 2" in lines[-1]
    # nothing left: a second run makes nothing
    assert studio.make(ctx, path, tmp_path / "output", out=lines.append) == []


def test_only_picks_one_slug(setup, tmp_path):
    ctx, path, packaged = setup
    script_all(ctx, path)
    studio.make(ctx, path, tmp_path / "output", only="first-one", out=lambda _: None)
    assert packaged == ["story_first-one"]


def test_premises_without_a_script_wait_for_one(setup, tmp_path):
    ctx, path, packaged = setup
    lines: list[str] = []
    results = studio.make(ctx, path, tmp_path / "output", out=lines.append)
    assert [(r.slug, r.ok, r.needs_script) for r in results] == [("first-one", False, True), ("hand-written", False, True)]
    assert packaged == [] and not any(p.made for p in P.read(path))
    assert ctx.db.get_item("story_first-one").status == "discovered"   # the item exists, so `svp brief` can name its folder
    out = "\n".join(lines)
    assert "svp brief first-one" in out and "svp brief hand-written" in out and "2 waiting for a script" in out


def test_a_failure_is_reported_and_the_next_premise_still_runs(setup, tmp_path, monkeypatch):
    ctx, path, packaged = setup
    script_all(ctx, path)
    real = stages.episode_from_draft

    def flaky(raw, item_id, bible, **kw):
        if item_id == "story_first-one":
            raise RuntimeError("draft said no")
        return real(raw, item_id, bible, **kw)

    monkeypatch.setattr(stages, "episode_from_draft", flaky)
    results = studio.make(ctx, path, tmp_path / "output", out=lambda _: None)
    assert [(r.slug, r.ok) for r in results] == [("first-one", False), ("hand-written", True)]
    assert "draft said no" in results[0].error
    assert ctx.db.get_item("story_first-one").status == "discovered"   # resumes on the next make
    assert not P.read(path)[0].made


def test_edited_premise_rewrites_idea_before_writing(setup, tmp_path):
    ctx, path, _ = setup
    from svp.storytime.studio import create_item
    from svp.storytime.writer.ideas import Idea

    item_id = create_item(ctx, Idea(rule="old rule", logline="old", title="First one"), slug="first-one")
    give_draft(ctx, item_id)
    studio.make(ctx, path, tmp_path / "output", only="first-one", out=lambda _: None)
    from svp.core.io import read_model

    assert read_model(ctx.paths.item_dir(item_id) / "idea.json", Idea).rule == rule_for(1)
