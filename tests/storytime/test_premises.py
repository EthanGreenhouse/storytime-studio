"""premises.md (D56/D57): parse, the pitch brief, slug assignment, made tags."""

from __future__ import annotations

from svp.storytime import premises as P
from svp.storytime.writer import prompts

from stage_fakes import make_idea_item, story_ctx

SAMPLE = """# Premises

## 2026-12-25 09:00

- [x] **Name tax town** `name-tax-town`
  Rule: In this town, every time you say someone's name, they earn $1.
  Week: Your roommate learns every name on campus.
- [ ] **Gravity off on Fridays** `gravity-fridays`
  Rule: Gravity switches off every Friday at noon.
  Week: Nobody can find their keys.
- [X] **My own idea**
  Rule:   The library   charges rent by the minute.
  Logline: You move in.
- [x] **Done already** `done-already` — made → output/2026-12-24/done-already/
  Rule: Done.
  Week: Done.
- [x] **No rule line** `no-rule`
"""


def test_parse_reads_marks_slugs_edits_and_made_tags():
    ps = P.parse(SAMPLE)
    assert [p.title for p in ps] == ["Name tax town", "Gravity off on Fridays", "My own idea", "Done already"]
    assert [p.marked for p in ps] == [True, False, True, True]
    assert [p.made for p in ps] == [False, False, False, True]
    assert [p.slug for p in ps] == ["name-tax-town", "gravity-fridays", None, "done-already"]
    mine = ps[2]
    assert mine.rule == "The library charges rent by the minute." and mine.logline == "You move in."
    assert P.Premise(**{**mine.__dict__, "logline": ""}).idea().logline == mine.rule


def test_premise_brief_avoids_known_rules_and_shows_the_entry_shape(tmp_path):
    ctx = story_ctx(tmp_path / "root")
    make_idea_item(ctx, 1)
    path = tmp_path / "premises.md"
    path.write_text(SAMPLE, encoding="utf-8")
    brief = P.premise_brief(ctx, path, n=3)
    assert path.read_text(encoding="utf-8") == SAMPLE                    # the brief only reads the file
    assert str(path.resolve()) in brief and "Pitch 3 new setups" in brief and "3 entries" in brief
    assert "Gravity switches off every Friday at noon." in brief          # a rule already in the file
    assert "every time you lie" in brief                                  # a rule of a past episode
    assert prompts.ideas_system_prompt(P.stages.load_bible(ctx)) in brief
    assert "## 2026-" in brief and "- [ ] **<title>**" in brief and "  Rule: <rule>" in brief and "  Story: <" in brief
    assert "  Shape: <" in brief and "- flash_forward:" in brief and "{STRUCTURES}" not in brief   # D59 structure menu


def test_premise_brief_creates_the_file_with_instructions(tmp_path):
    ctx = story_ctx(tmp_path / "root")
    path = tmp_path / "premises.md"
    P.premise_brief(ctx, path, n=1)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Premises") and "[x]" in text and P.read(path) == []


def test_a_section_written_from_the_brief_parses(tmp_path):
    written = SAMPLE + """
## 2026-12-26 10:00

- [ ] **Dogs can vote**
  Rule: At Hollis State, dogs can vote in student elections.
  Story: Your roommate's beagle runs for class president.
  Shape: Flash-Forward

- [ ] **Elevators to the moon**
  Rule: Every elevator on campus goes to the moon.
  Week: Nobody makes it to their 9 a.m.
"""
    ps = P.parse(written)
    assert [p.title for p in ps[-2:]] == ["Dogs can vote", "Elevators to the moon"]
    assert all(not p.marked and p.slug is None and p.logline for p in ps[-2:])
    assert ps[-2].shape == "Flash-Forward" and ps[-2].idea().structure == "Flash-Forward"   # normalised at brief time
    assert ps[-1].shape == "" and ps[0].logline == "Your roommate learns every name on campus."  # old Week: lines read


def test_slugs_skip_ones_already_used_in_the_db(tmp_path):
    ctx = story_ctx(tmp_path / "root")
    from svp.storytime.studio import create_item
    from svp.storytime.writer.ideas import Idea

    create_item(ctx, Idea(rule="x", logline="y", title="Title 0"))
    path = tmp_path / "premises.md"
    path.write_text("- [x] **Title 0**\n  Rule: Dogs can vote.\n", encoding="utf-8")
    assert P.assign_slug(ctx, path, P.read(path)[0], set()) == "title-0-2"
    assert P.read(path)[0].slug == "title-0-2"


def test_assign_slug_and_mark_made_rewrite_only_that_line(tmp_path):
    ctx = story_ctx(tmp_path / "root")
    path = tmp_path / "premises.md"
    path.write_text(SAMPLE.replace("\n", "\r\n"), encoding="utf-8", newline="")
    mine = P.read(path)[2]
    assert P.assign_slug(ctx, path, mine, set()) == "my-own-idea"
    P.mark_made(path, mine, "output/2026-12-25/my-own-idea/")
    ps = P.read(path)
    assert ps[2].slug == "my-own-idea" and ps[2].made and ps[2].rule == "The library charges rent by the minute."
    assert not ps[0].made and ps[1].slug == "gravity-fridays"
    assert path.read_bytes().count(b"\r\n") == SAMPLE.count("\n")  # line endings kept
