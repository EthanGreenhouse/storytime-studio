"""PLAN D25/D26/D57 episode writer (week format): draft.json -> validated Episode or a problem list, prompts, briefs.

Claude Code writes the drafts; nothing here calls a model."""

from __future__ import annotations

import json

import pytest
import yaml

from svp.core.errors import PermanentError
from svp.core.paths import REPO_ROOT, STUDIO_CONFIG
from svp.storytime import catalog as C
from svp.storytime.models import Episode, SeriesBible, validate_cast
from svp.storytime.writer import DraftProblems, Idea, episode_brief, episode_from_draft, prompts
from svp.storytime.writer.draft import EpisodeDraft

BIBLE = STUDIO_CONFIG / "storytime_bible.yaml"
SAMPLE = REPO_ROOT / "tests" / "fixtures" / "storytime" / "episode_week.json"
IDEA = Idea(rule="Your roommate Brody says he's locking in for finals.", logline="Brody studies for fourteen minutes",
            title="Your roommate says he's locking in for finals")


def bible() -> SeriesBible:
    return SeriesBible.model_validate(yaml.safe_load(BIBLE.read_text(encoding="utf-8")))


EXTENDED = (9, 20)  # D56 bonus beats in the sample draft (TUESDAY and FRIDAY, 10 words together)


def draft_dict() -> dict:
    """The sample episode, written the way the model would (loose draft: no indexes, flat overlay and guest look)."""
    ep = json.loads(SAMPLE.read_text(encoding="utf-8"))
    return {
        "title": ep["title"], "rule": ep["rule"], "caption": ep["caption"], "hashtags": ep["hashtags"],
        "guests": [{"id": g["id"], "name": g["name"], "role": g["role"], "voice": g["voice"], **{
            k: v for k, v in g["look"].items() if k != "signature"}} for g in ep["guests"]],
        "lines": [{k: v for k, v in ln.items() if k != "index"} for ln in ep["lines"]],
        "shots": [{
            "lines": s["lines"], "set": s["set"], "camera": s["camera"], "crowd": s["crowd"], "props": s["props"],
            "focus": s["focus"] or "", "header": s["header"] or "", "effect": s["effect"], "sfx": s["sfx"],
            "overlay_kind": s["overlay"]["kind"], "overlay_label": s["overlay"]["label"],
            "overlay_value": s["overlay"]["value"],
            "characters": [{**c, "prop": c["prop"] or ""} for c in s["characters"]],
            "extended": s["index"] in EXTENDED,
        } for s in ep["shots"]],
        "send_to_friend_who": "says he's locking in every single week",
        "structure": "week",
    }


def build(d: dict, item_id: str = "story_x", **kw) -> Episode:
    """The Episode for a draft that must pass."""
    return episode_from_draft(d, item_id, bible(), **kw)[0]


def problems(d: dict) -> str:
    """The problem list (one per line) for a draft that must fail."""
    with pytest.raises(DraftProblems) as ei:
        episode_from_draft(d, "story_x", bible())
    assert ei.value.problems and isinstance(ei.value, PermanentError)
    return "\n".join(ei.value.problems)


def test_valid_draft_becomes_episode():
    d = draft_dict()
    d["lines"][0]["text"] = "  Your roommate Brody  says he's locking in for finals. "
    d["hashtags"] = ["storytime", "#College", "fratlife!", "#college", "bad tag"]
    d["lines"][3]["pause_after_s"] = 9
    d["title"] = "x" * 120
    ep = build(d)
    assert isinstance(ep, Episode)
    assert [ln.index for ln in ep.lines] == list(range(28)) and [s.index for s in ep.shots] == list(range(27))
    assert ep.hook == ep.lines[0].text == "Your roommate Brody says he's locking in for finals."
    assert ep.hashtags == ["#storytime", "#College", "#fratlife", "#badtag"]
    assert ep.lines[3].pause_after_s == 1.5 and len(ep.title) <= 90
    assert ep.item_id == "story_x" and ep.series == "Hollis State" and ep.revision == 0
    assert ep.model == "claude-code" and ep.prompt_version == prompts.PROMPT_VERSION
    assert validate_cast(ep, bible()) == []
    assert ep.shots[5].overlay.value == "4" and ep.shots[4].characters[0].prop == "energy_drink"
    assert ep.shots[2].characters[0].prop is None and ep.shots[0].focus is None
    assert ep.shots[0].header is None and ep.shots[4].header == "MONDAY"


def test_unrelated_emphasis_is_dropped_for_free():
    d = draft_dict()
    d["lines"][5]["emphasis"] = ["four", "nonsense"]
    ep, notes = episode_from_draft(d, "story_x", bible())
    assert ep.lines[5].emphasis == ["four"] and isinstance(notes, list)


def _break_catalog(d):
    d["shots"][3]["set"] = "moon_base"
    d["shots"][4]["characters"][0]["pose"] = "moonwalk"


def _break_speaker(d):
    d["lines"][5]["speaker"] = "chad"
    d["shots"][4]["characters"][0]["id"] = "chad"


def _break_coverage(d):
    d["shots"][7]["lines"] = []


def _break_budget(d):
    for i in range(4, 15):
        d["lines"][i]["text"] = " ".join(["word"] * 14)  # 154 + the rest > 230


def _break_short(d):
    d["lines"] = d["lines"][:20]
    d["shots"] = [s for s in d["shots"] if s["lines"][0] < 20]
    for ln in d["lines"][6:20]:
        ln["text"] = "ok"


def _break_empty_sets(d):
    for s in d["shots"][1:]:
        s["characters"] = []
        s["crowd"] = False


def _break_closeup_without_its_character(d):
    s = next(s for s in d["shots"] if s["camera"] in ("closeup", "extreme_closeup") and s["characters"])
    s["focus"] = s["characters"][0]["id"]
    s["characters"] = []


@pytest.mark.parametrize("breaker, expect", [
    (_break_empty_sets, ["have nobody on screen"]),
    (_break_closeup_without_its_character, ["is not in the shot's characters"]),
    (_break_catalog, ["unknown set 'moon_base'", "unknown pose 'moonwalk'"]),
    (_break_speaker, ["unknown speaker 'chad'", "unknown character 'chad'"]),
    (_break_coverage, ["lines not covered by any shot: [8]"]),
    (_break_budget, ["too long", "at most 230"]),
    (_break_short, ["too short", "at least 115"]),
])
def test_bad_draft_lists_the_problems(breaker, expect):
    bad = draft_dict()
    breaker(bad)
    found = problems(bad)
    for needle in expect:
        assert needle in found, needle


def test_unknown_catalog_name_is_reported_with_cast_problem_together():
    bad = draft_dict()
    _break_catalog(bad)
    _break_speaker(bad)
    found = problems(bad)
    assert "moon_base" in found and "chad" in found
    assert "draft.json needs fixes" in str(DraftProblems(["x"]))


def test_draft_that_is_not_a_draft_is_one_problem():
    found = problems({"title": "only a title"})
    assert "does not match the EpisodeDraft schema" in found


def test_overlong_shot_is_a_problem():
    bad = draft_dict()
    for i in (3, 4):
        bad["lines"][i]["text"] = " ".join(["word"] * 10)  # ~7.4 s of speech in one shot
    assert "shot 3 holds about" in problems(bad)


def test_prompts_carry_bible_catalog_and_week_example():
    idea = Idea(rule="Your roommate says he's starting a podcast.", logline="a loud week", title="Podcast week")
    system, user = prompts.system_prompt(bible()), prompts.episode_user(bible(), idea)
    b = bible()
    assert b.name in system and "Brody" in system and "engineering" in system and b.avoid[0] in system
    assert b.tone[0] in system and "id: brody" not in system and "- brody:" in system
    assert " ".join(b.format.split()) in system  # the bible's own format text drives the prompt
    for names in (C.SETS, C.POSES, C.EXPRESSIONS, C.PROPS, C.CAMERAS, C.EFFECTS, C.SFX, C.VOICES, C.OVERLAY_KINDS,
                  C.EMOTES, C.MOTIONS, C.CAMERA_MOVES):
        for n in names:
            assert n in system, n
    assert "phone_call" in system and "elapsed" in system and f"at most {C.HEADER_MAX} characters" in system
    # the worked example is the week sample, rendered with its headers and overlays
    assert "WORKED EXAMPLE" in system and "Your roommate Brody says he's locking in for finals." in system
    assert "header MONDAY" in system and "header GRADES" in system and "overlay phone_call" in system
    assert "overlay elapsed" in system and "You've never been angrier." in system
    # the old lie/GPA sample is gone
    assert "every time you lie" not in system and "At Hollis State, every time you lie" not in system
    assert "title: Every time you lie" not in system and "prof (tired english professor" not in system
    assert idea.rule in user and "between 115 and 230" in user and "61-75 s" in user and "extended" in user
    assert "{CATALOG}" not in system and "{EXAMPLE}" not in system
    # per-episode variables stay out of the stable system prompt
    assert idea.rule not in system and idea.logline not in system


def test_example_txt_is_the_rendered_week_fixture():
    ep = Episode.model_validate(json.loads(SAMPLE.read_text(encoding="utf-8")))
    assert prompts._read("example.txt") == prompts.render_episode(ep).strip()


def test_system_prompt_is_stable_across_episodes():
    assert prompts.system_prompt(bible()) == prompts.system_prompt(bible())


def test_brief_has_rules_request_schema_and_the_draft_path(tmp_path):
    path = tmp_path / "items" / "story_x" / "draft.json"
    text = episode_brief(bible(), IDEA, path)
    assert str(path) in text and "svp make" in text
    assert prompts.system_prompt(bible()) in text and prompts.episode_user(bible(), IDEA) in text
    assert '"send_to_friend_who"' in text and '"extended"' in text  # the EpisodeDraft JSON schema
    assert "Remake" not in text


def test_remake_brief_includes_previous_and_note_and_revision_is_kept():
    previous = Episode.model_validate(json.loads(SAMPLE.read_text(encoding="utf-8")))
    text = episode_brief(bible(), IDEA, REPO_ROOT / "draft.json", previous=previous, note="funnier ending, no grandma")
    assert "funnier ending, no grandma" in text and "Remake" in text
    assert "He drew the professor a horse" in text or "I drew the professor a horse." in text  # previous script shown
    assert build(draft_dict(), revision=1).revision == 1
    text = episode_brief(bible(), IDEA, REPO_ROOT / "draft.json", note="shorter")
    assert "Owner's note: shorter" in text and "Remake" not in text


# -- header / chapters / long lines / overlays -------------------------------------------------------------------


@pytest.mark.parametrize("raw, want", [
    ("  monday ", "MONDAY"), ("Finals   Week", "FINALS WEEK"), ("", None), ("   ", None), ("-", None),
    ("the longest chapter title ever", None),   # replaced below: only the length contract is checked
])
def test_header_normalisation(raw, want):
    from svp.storytime.writer.draft import normalize_header

    got = normalize_header(raw)
    if raw.startswith("the longest"):
        assert got is not None and len(got) <= C.HEADER_MAX and got == got.upper()
    else:
        assert got == want


def test_header_is_normalised_in_the_episode():
    d = draft_dict()
    for sh in d["shots"]:
        if sh["header"] == "TUESDAY":
            sh["header"] = "  tuesday "
        if sh["header"] == "GRADES":
            sh["header"] = "grades  of the whole terrible finals week"
    d["shots"][0]["header"] = "   "
    ep = build(d)
    assert ep.shots[0].header is None and ep.shots[7].header == "TUESDAY"
    assert all(len(s.header) <= C.HEADER_MAX for s in ep.shots if s.header)
    assert ep.shots[22].header == ep.shots[26].header  # the clipped header is identical across the chapter


def test_chapter_that_disappears_and_reappears_is_a_problem():
    bad = draft_dict()
    bad["shots"][5]["header"] = ""   # MONDAY, (none), MONDAY
    assert "chapter header 'MONDAY' comes back" in problems(bad)


def test_chapter_that_returns_after_another_is_a_problem():
    bad = draft_dict()
    bad["shots"][9]["header"] = "MONDAY"   # TUESDAY ... MONDAY ... TUESDAY
    assert "comes back" in problems(bad)


def test_fewer_than_three_chapters_is_a_problem():
    bad = draft_dict()
    for sh in bad["shots"]:
        if sh["header"] in ("WEDNESDAY", "THURSDAY", "FRIDAY", "GRADES"):
            sh["header"] = "TUESDAY"
    found = problems(bad)
    assert "only 2 chapter header(s)" in found and "at least 3" in found


def test_no_headers_at_all_is_a_problem_for_the_week():
    bad = draft_dict()
    for sh in bad["shots"]:
        sh["header"] = ""
    assert "only 0 chapter header(s)" in problems(bad) and "the week structure" in problems(bad)


def test_a_structure_with_optional_headers_needs_none_but_never_just_one():
    d = draft_dict()
    d["structure"] = "escalation"
    for sh in d["shots"]:
        sh["header"] = ""
    assert build(d).structure == "escalation"
    for sh in d["shots"][5:]:
        sh["header"] = "LATER"
    assert "one chapter header ('LATER') alone" in problems(d)


def test_the_structure_must_be_a_known_one():
    d = draft_dict()
    d["structure"] = "Flash Forward"           # spelling is forgiven
    for sh in d["shots"]:
        sh["header"] = {"MONDAY": "3 DAYS EARLIER", "GRADES": "NOW"}.get(sh["header"], sh["header"])
    assert build(d).structure == "flash_forward"
    d["structure"] = "montage"
    assert "structure 'montage' is not one of" in problems(d)
    d.pop("structure")
    assert "structure '' is not one of" in problems(d)


def test_long_lines_are_a_problem_and_short_ones_are_not():
    build(draft_dict())  # the sample's longest line is 9 words
    bad = draft_dict()
    bad["lines"][9]["text"] = " ".join(["word"] * 15)
    bad["lines"][10]["text"] = " ".join(["word"] * 14)   # at the limit: fine
    user = problems(bad)
    assert "lines too long (more than 14 words): [9]" in user and "2-8 words" in user


def test_new_overlay_kinds_pass_through_and_unknown_ones_are_problems():
    ep = build(draft_dict())
    kinds = {s.overlay.kind: s.overlay for s in ep.shots}
    assert kinds["phone_call"].label == "Brody's Mom" and kinds["phone_call"].value == "incoming call..."
    assert kinds["elapsed"].value in ("0 min", "14 min", "40 min") or kinds["elapsed"].value.endswith("min")
    bad = draft_dict()
    bad["shots"][14]["overlay_kind"] = "ringtone"
    assert "ringtone" in problems(bad)


def test_remake_render_shows_headers_and_overlays():
    ep = Episode.model_validate(json.loads(SAMPLE.read_text(encoding="utf-8")))
    text = prompts.render_episode(ep)
    assert "header MONDAY" in text and "overlay phone_call" in text and "overlay elapsed" in text


def test_draft_schema_is_loose_and_round_trips():
    EpisodeDraft.model_validate(draft_dict())


def test_system_prompt_stays_compact():
    """Keeps the cacheable system prompt from silently ballooning (tokens ~ chars / 4)."""
    assert len(prompts.system_prompt(bible())) / 4 < 4800
    assert len(prompts.ideas_system_prompt(bible())) / 4 < 2000   # D59: includes the structure menu


def test_motion_fields_round_trip():
    d = draft_dict()
    d["shots"][1]["characters"][0].update(emote="question", motion="tilt")
    d["shots"][3]["move"] = "push_in"
    ep = build(d)
    assert (ep.shots[1].characters[0].emote, ep.shots[1].characters[0].motion) == ("question", "tilt")
    assert ep.shots[3].move == "push_in" and ep.shots[0].move == "auto"
    assert ep.shots[0].characters[0].emote == "none" and ep.shots[0].characters[0].motion == "idle"


def test_bad_motion_values_are_fixed_without_repair():
    d = draft_dict()
    d["shots"][1]["characters"][0].update(emote="Heart", motion="head tilt")
    d["shots"][2]["characters"][0].update(emote="sleeping", motion="moonwalk")
    d["shots"][4]["characters"][0].update(emote="crying")
    d["shots"][5]["characters"][0].update(emote="wat")
    d["shots"][3]["move"] = "zoom in"
    d["shots"][6]["move"] = "barrel roll"
    ep = build(d)
    c = lambda i: ep.shots[i].characters[0]  # noqa: E731
    assert (c(1).emote, c(1).motion) == ("hearts", "tilt")
    assert (c(2).emote, c(2).motion) == ("zzz", "idle")
    assert c(4).emote == "tears" and c(5).emote == "none"
    assert ep.shots[3].move == "push_in" and ep.shots[6].move == "auto"


def test_emote_density_notes():
    from svp.storytime.writer.draft import emote_notes

    ep = Episode.model_validate(json.loads(SAMPLE.read_text(encoding="utf-8")))
    assert emote_notes(ep) == []
    for s in ep.shots:
        for c in s.characters:
            c.emote = "none"
    assert "no shot has an emote" in emote_notes(ep)[0]
    for s in ep.shots:
        for c in s.characters:
            c.emote = "hearts"
    assert "aim for about a third" in emote_notes(ep)[0]


# -- D56 two cuts -------------------------------------------------------------------------------------------------


def test_extended_shots_and_send_to_reach_the_episode():
    ep = build(draft_dict())
    assert [s.index for s in ep.shots if s.extended] == list(EXTENDED)
    assert ep.send_to == "Send this to the friend who says he's locking in every single week."


@pytest.mark.parametrize("raw, want", [
    ("is always locking in", "Send this to the friend who is always locking in."),
    ("Send this to the friend who naps in lectures!", "Send this to the friend who naps in lectures."),
    ("who owes you $40", "Send this to the friend who owes you $40."),
    ("   ", ""),
])
def test_send_to_normalisation(raw, want):
    from svp.storytime.writer.draft import normalize_send_to
    assert normalize_send_to(raw) == want


def _no_extended(d):
    for s in d["shots"]:
        s["extended"] = False


def _extended_hook(d):
    d["shots"][1]["extended"] = True


def _extended_whole_chapter(d):
    for s in d["shots"]:
        s["extended"] = s["header"] == "WEDNESDAY"


def _no_send_to(d):
    d["send_to_friend_who"] = ""


@pytest.mark.parametrize("breaker, expect", [
    (_no_extended, "0 shots are marked extended"),
    (_extended_hook, "hook or the payoff"),
    (_extended_whole_chapter, "would vanish from the main cut"),
    (_no_send_to, "send_to_friend_who is empty"),
])
def test_cut_problems_are_listed(breaker, expect):
    bad = draft_dict()
    breaker(bad)
    assert expect in problems(bad)


# -- structures (D59) ----------------------------------------------------------------------------------------------


def test_choose_prefers_the_premise_then_the_least_recently_used():
    from svp.storytime.writer import structures as S

    order = S.DEFAULT_ORDER
    assert S.choose([]).name == order[0]                                       # nothing made yet
    assert S.choose(["week"] * 5).name == order[0]                             # old episodes are all weeks
    assert S.choose([order[0]]).name == order[1]                               # never-used beats used
    assert S.choose(list(reversed(order))).name == order[0]                    # all used: the oldest one
    assert S.choose([order[0]], "One Night").name == "one_night"               # the premise's own Shape wins
    assert S.choose([order[0]], "montage").name == order[1]                    # an unknown Shape is ignored
    assert order[-1] == "week" and all(s.beats and s.shape for s in S.STRUCTURES.values())


def test_brief_names_the_structure_and_recent_endings():
    idea = IDEA.model_copy(update={"structure": "types"})
    text = episode_brief(bible(), idea, REPO_ROOT / "draft.json", recent=["Dollar names (week): You've never been poorer."])
    assert "# Structure: types (" in text and 'Set "structure": "types"' in text and "at least 3 chapters" in text
    assert "You've never been poorer." in text and "vary who wins" in text
