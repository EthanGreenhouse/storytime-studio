"""Episode writer: draft.json -> validated Episode or a problem list, prompts, briefs.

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


EXTENDED = (9, 20)  # bonus beats in the sample draft (TUESDAY and FRIDAY, 10 words together)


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


def notes(d: dict) -> str:
    """The notes (one per line) for a draft that must pass."""
    return "\n".join(episode_from_draft(d, "story_x", bible())[1])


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
        s["focus"] = ""        # a closeup on someone who is not there is a hard problem (tested separately)


def _break_closeup_without_its_character(d):
    s = next(s for s in d["shots"] if s["camera"] in ("closeup", "extreme_closeup") and s["characters"])
    s["focus"] = s["characters"][0]["id"]
    s["characters"] = []


@pytest.mark.parametrize("breaker, expect", [
    (_break_closeup_without_its_character, ["is not in the shot's characters"]),
    (_break_catalog, ["unknown set 'moon_base'", "unknown pose 'moonwalk'"]),
    (_break_speaker, ["unknown speaker 'chad'", "unknown character 'chad'"]),
    (_break_coverage, ["lines not covered by any shot: [8]"]),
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
            if n in C.RETIRED_POSES:
                continue
            assert n in system, n
    assert "phone_call" in system and "elapsed" in system and f"at most {C.HEADER_MAX} characters" in system
    # the worked example is the week sample, rendered with its headers and overlays
    assert "WORKED EXAMPLE" in system and "Your roommate Brody says he's locking in for finals." in system
    assert "header MONDAY" in system and "header GRADES" in system and "overlay phone_call" in system
    assert "overlay elapsed" in system and "You've never been angrier." in system
    # the old lie/GPA sample is gone
    assert "every time you lie" not in system and "At Hollis State, every time you lie" not in system
    assert "title: Every time you lie" not in system and "prof (tired english professor" not in system
    assert idea.rule in user and "100-115" in user and "40-45 s" in user and "Mark no shot extended" in user
    long = prompts.episode_user(bible(), idea, long_cut=True)          # the TikTok long cut, when switched on
    assert "61-75 s" in long and "175-190" in long and "Mark no shot extended" not in long
    assert "{CATALOG}" not in system and "{EXAMPLE}" not in system
    # per-episode variables stay out of the stable system prompt
    assert idea.rule not in system and idea.logline not in system


def test_example_txt_is_the_rendered_week_fixture():
    ep = Episode.model_validate(json.loads(SAMPLE.read_text(encoding="utf-8")))
    assert prompts._read("example.txt") == prompts.render_episode(ep).strip()


def test_system_prompt_is_stable_across_episodes():
    assert prompts.system_prompt(bible()) == prompts.system_prompt(bible())
    for flag in (False, True):
        b = bible().model_copy(update={"one_voice": flag})
        assert prompts.system_prompt(b) == prompts.system_prompt(b)


def test_one_voice_prompt_asks_for_narrated_dialogue_only_when_on():
    cast = prompts.system_prompt(bible().model_copy(update={"one_voice": False}))
    one = prompts.system_prompt(bible().model_copy(update={"one_voice": True}))
    rule = prompts._read("one_voice.md")
    assert "One narrator voice" in rule and '"Brody says,"' in rule and "Brody says he's locking in." in rule
    assert "2-8 word" in rule
    assert rule not in cast and "One narrator voice" not in cast and "Brody says," not in cast
    assert rule in one and one.index(rule) < one.index("# VOCABULARY")  # before the vocabulary and the example
    assert one.replace("\n\n" + rule, "", 1) == cast  # the only difference is the block
    assert prompts.PROMPT_VERSION == "sw-16"


def test_brief_carries_the_one_voice_rule_only_when_on(tmp_path):
    path = tmp_path / "draft.json"
    rule = prompts._read("one_voice.md")
    assert rule in episode_brief(bible().model_copy(update={"one_voice": True}), IDEA, path)
    assert rule not in episode_brief(bible().model_copy(update={"one_voice": False}), IDEA, path)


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


def test_motion_fields_round_trip():
    d = draft_dict()
    d["shots"][1]["characters"][0].update(emote="question", motion="tilt")
    d["shots"][3]["move"] = "push_in"
    ep = build(d)
    assert (ep.shots[1].characters[0].emote, ep.shots[1].characters[0].motion) == ("question", "tilt")
    assert ep.shots[3].move == "push_in" and ep.shots[0].move == "auto"
    assert ep.shots[0].characters[0].emote == "none" and ep.shots[0].characters[0].motion == "idle"


def test_head_tags_reach_the_episode_clipped():
    d = draft_dict()
    d["shots"][1]["characters"][0]["tag"] = " 3.2 "
    d["shots"][2]["characters"][0]["tag"] = "GPA 0.3 FOREVER"
    ep = build(d)
    assert ep.shots[1].characters[0].tag == "3.2" and ep.shots[0].characters[0].tag == ""
    assert len(ep.shots[2].characters[0].tag) <= C.TAG_MAX
    assert "tag (per character" in prompts.catalog_block()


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


# -- two cuts -------------------------------------------------------------------------------------------------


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


# -- structures ----------------------------------------------------------------------------------------------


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


# -- style advice: never blocks a draft ------------------------------------------------------------------------------


def _long_shot(d):
    for i in (3, 4):
        d["lines"][i]["text"] = " ".join(["word"] * 10)  # ~7.4 s of speech in one shot


def _chapter_comes_back(d):
    d["shots"][5]["header"] = ""   # MONDAY, (none), MONDAY


def _two_chapters(d):
    for sh in d["shots"]:
        if sh["header"] in ("WEDNESDAY", "THURSDAY", "FRIDAY", "GRADES"):
            sh["header"] = "TUESDAY"


def _long_line(d):
    d["lines"][9]["text"] = " ".join(["word"] * 15)


def _new_structure(d):
    d["structure"] = "montage"


@pytest.mark.parametrize("breaker, expect", [
    (_break_empty_sets, "have nobody on screen"),
    (_break_budget, "long: "),
    (_break_short, "short: "),
    (_long_shot, "shot 3 holds about"),
    (_chapter_comes_back, "chapter header 'MONDAY' comes back"),
    (_two_chapters, "2 chapter header(s); the week structure usually has 3"),
    (_long_line, "lines over 14 words: [9]"),
    (_new_structure, "structure 'montage' is not in the menu"),
    (_no_extended, None),                                   # no bonus shots: fine, the two cuts are the same
    (_extended_hook, "hook or the payoff"),
    (_extended_whole_chapter, "the short version (without extended shots) has"),   # a whole bonus chapter is fine
    (_no_send_to, "send_to_friend_who is empty"),
])
def test_style_issues_are_notes_not_problems(breaker, expect):
    d = draft_dict()
    breaker(d)
    found = notes(d)                    # builds: the draft is not blocked
    assert expect is None or expect in found, found


def test_structure_spelling_is_forgiven_and_optional_headers_can_be_absent():
    d = draft_dict()
    d["structure"] = "Flash Forward"
    assert build(d).structure == "flash_forward"
    d["structure"] = "escalation"
    for sh in d["shots"]:
        sh["header"] = ""
    assert build(d).structure == "escalation" and "chapter" not in notes(d)


def test_crowd_look_turns_the_crowd_on_and_shows_in_the_remake_render():
    d = draft_dict()
    d["shots"][1]["crowd_look"] = "brody"
    ep = build(d)
    assert ep.shots[1].crowd is True and ep.shots[1].crowd_look == "brody"
    assert ep.shots[0].crowd_look is None
    assert "crowd of brody" in prompts.render_episode(ep)


def test_guest_signature_passes_through_for_lookalikes():
    d = draft_dict()
    d["guests"] = [{"id": "brody2", "name": "Brody 2", "role": "the new Brody", "voice": "am_eric",
                    "skin": "medium_light", "hair": "swoop", "hair_color": "blonde", "top": "tank_top",
                    "top_color": "red", "bottom": "shorts", "bottom_color": "navy", "height": 1.05,
                    "signature": "greek letters on the tank top"}]
    ep = build(d)
    assert ep.guests[0].look.signature == "greek letters on the tank top"


def test_retired_pose_is_swapped_and_left_out_of_the_vocabulary():
    d = draft_dict()
    d["shots"][0]["characters"][0]["pose"] = "arms_crossed"
    ep, notes = episode_from_draft(d, "story_x", bible())
    assert ep.shots[0].characters[0].pose == "hands_on_hips"
    assert any("arms_crossed" in n for n in notes)
    assert "arms_crossed" not in prompts.catalog_block()


def test_sleep_pose_becomes_holding_a_pillow():
    """The sleep pose hid the shot behind a desk and a giant pillow; asleep is now hold + pillow."""
    d = draft_dict()
    ch = d["shots"][0]["characters"][0]
    ch.update(pose="sleep", prop="")
    ep, notes = episode_from_draft(d, "story_x", bible())
    c = ep.shots[0].characters[0]
    assert (c.pose, c.prop) == ("hold", "pillow") and any("sleep" in n for n in notes)
    poses = next(ln for ln in prompts.catalog_block().splitlines() if ln.startswith("poses:"))
    assert "sleep" not in poses.split("(")[0]
