"""The sample bible and episode validate; bad names and broken coverage are rejected."""

from __future__ import annotations

import json

import pytest
import yaml
from pydantic import ValidationError

from svp.core.paths import REPO_ROOT, STUDIO_CONFIG
from svp.storytime import catalog as C
from svp.storytime.models import Episode, SeriesBible, ShotCharacter, validate_cast

FIX = REPO_ROOT / "tests" / "fixtures" / "storytime" / "episode_sample.json"
BIBLE = STUDIO_CONFIG / "storytime_bible.yaml"


def bible() -> SeriesBible:
    return SeriesBible.model_validate(yaml.safe_load(BIBLE.read_text(encoding="utf-8")))


def sample() -> dict:
    return json.loads(FIX.read_text(encoding="utf-8"))


def test_sample_bible_and_episode_validate():
    b, ep = bible(), Episode.model_validate(sample())
    assert validate_cast(ep, b) == []
    assert ep.hook == ep.lines[0].text and len(ep.shots) >= 20


@pytest.mark.parametrize("path,value", [
    (("shots", 0, "set"), "moon_base"),
    (("shots", 1, "characters", 0, "pose"), "moonwalk"),
    (("shots", 1, "characters", 0, "expression"), "smirk"),
    (("shots", 1, "overlay", "kind"), "banner"),
    (("shots", 0, "sfx"), "airhorn"),
    (("guests", 0, "voice"), "elevenlabs_adam"),
])
def test_unknown_catalog_names_are_rejected(path, value):
    d = sample()
    node = d
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = value
    with pytest.raises(ValidationError):
        Episode.model_validate(d)


def test_shots_must_cover_every_line_once_in_order():
    d = sample()
    d["shots"][1]["lines"] = [1, 2]  # line 2 now covered twice
    with pytest.raises(ValidationError):
        Episode.model_validate(d)


def test_hook_must_be_first_line():
    d = sample()
    d["hook"] = "something else entirely"
    with pytest.raises(ValidationError):
        Episode.model_validate(d)


def test_validate_cast_flags_unknown_speakers_and_characters():
    d = sample()
    d["lines"][2]["speaker"] = "chad"
    d["shots"][2]["characters"][0]["id"] = "chad"
    probs = validate_cast(Episode.model_validate(d), bible())
    assert any("speaker 'chad'" in p for p in probs) and any("character 'chad'" in p for p in probs)


def test_catalog_has_no_overlaps_or_empties():
    for table in (C.SETS, C.POSES, C.EXPRESSIONS, C.PROPS, C.CAMERAS, C.OVERLAY_KINDS, C.EFFECTS, C.VOICES):
        assert table and all(k == k.lower() and " " not in k for k in table)
    assert "none" in C.SFX and "none" in C.ACCESSORIES


def test_d26_header_variants_and_week_sample():
    import json
    from pathlib import Path

    import pytest
    from pydantic import ValidationError

    from svp.storytime import catalog as C
    from svp.storytime.models import Episode, ShotFrames

    ep = Episode.model_validate_json(Path("tests/fixtures/storytime/episode_week.json").read_text(encoding="utf-8"))
    assert ep.shots[4].header == "MONDAY" and ep.shots[0].header is None
    assert {s.overlay.kind for s in ep.shots} <= set(C.OVERLAY_KINDS)
    assert "phone_call" in C.OVERLAY_KINDS and "elapsed" in C.OVERLAY_KINDS
    ok = ShotFrames(index=0, frames=["scenes/shot_00_a.png"],
                    variants={"brody:half": "a.png", "brody:open": "b.png", "blink": "c.png"})
    assert ok.variants["blink"] == "c.png"
    with pytest.raises(ValidationError):
        ShotFrames(index=0, frames=["x.png"], variants={"brody:wide": "a.png"})
    data = json.loads(Path("tests/fixtures/storytime/episode_week.json").read_text(encoding="utf-8"))
    data["shots"][0]["header"] = "X" * 19
    with pytest.raises(ValidationError):
        Episode.model_validate(data)


def test_d28_motion_fields():
    import pytest
    from pydantic import ValidationError

    from svp.storytime.models import ShotCharacter, ShotFrames

    c = ShotCharacter(id="dev", emote="hearts", motion="nod")
    assert (c.emote, c.motion) == ("hearts", "nod")
    with pytest.raises(ValidationError):
        ShotCharacter(id="dev", emote="lasers")
    with pytest.raises(ValidationError):
        ShotFrames(index=0, frames=["scenes/a.png"], sequence="scenes/shot_00/f_%04d.png")
    f = ShotFrames(index=0, frames=["scenes/a.png"], sequence="scenes/shot_00/f_%04d.png", sequence_fps=15,
                   frame_count=40, anchors={"dev": {"x": 0.5, "y": 0.3, "r": 0.2}})
    assert f.anchors["dev"].r == 0.2


def test_shot_character_tag():
    assert ShotCharacter(id="dev", tag="3.2").tag == "3.2"
    assert ShotCharacter(id="dev").tag == ""
    with pytest.raises(ValidationError):
        ShotCharacter(id="dev", tag="x" * 13)
