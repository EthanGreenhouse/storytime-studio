"""Storytime data contracts. Files per episode live in the item dir (``ctx.paths.item_dir(item_id)``):

- ``episode.json``   :class:`Episode`        writer (W-SW): script lines + shot list, validated against the catalog
- ``voice.json``     :class:`VoiceTrack`     voice (W-SA): ``voice.wav`` + per-line and per-word timings
- ``scenes.json``    :class:`SceneManifest`  Blender (W-SB): one or two PNG frames per shot under ``scenes/``
- ``final.mp4`` + ``thumb.jpg``              assembly (W-SA): the FULL cut, every shot (the TikTok cut with long_cut)

The posted video is one short version, about 40-45 s. With ``settings.storytime.long_cut`` on, shots marked ``extended``
are bonus beats: the full render keeps them (61-75 s, TikTok) and the short version cuts their time windows out
(``svp.storytime.package``).

The series bible is ``config/storytime_bible.yaml`` in the storytime instance (:class:`SeriesBible`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import catalog as C

Name = str  # a catalog key; checked by validators


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check(value: str, allowed, what: str) -> str:
    if value not in allowed:
        raise ValueError(f"unknown {what} {value!r}")
    return value


# -- series -------------------------------------------------------------------------------------------------------


class CharacterLook(_Strict):
    skin: str
    hair: str
    hair_color: str
    top: str
    top_color: str
    bottom: str
    bottom_color: str
    accessory: str = "none"
    build: str = "average"
    height: float = Field(1.0, ge=0.8, le=1.2)  # relative to the default character
    signature: str | None = Field(None, max_length=120)  # free note for the asset library (e.g. "greek letters on top")

    @model_validator(mode="after")
    def _known(self) -> CharacterLook:
        _check(self.skin, C.SKIN_TONES, "skin tone")
        _check(self.hair, C.HAIR_STYLES, "hair style")
        _check(self.hair_color, C.HAIR_COLORS, "hair colour")
        _check(self.top, C.TOPS, "top")
        _check(self.bottom, C.BOTTOMS, "bottom")
        _check(self.accessory, C.ACCESSORIES, "accessory")
        _check(self.build, C.BUILDS, "build")
        _check(self.top_color, C.COLORS, "colour")
        _check(self.bottom_color, C.COLORS, "colour")
        return self


class CharacterSpec(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,23}$")  # used in shot lists and dialogue, e.g. "brody"
    name: str
    role: str = Field(max_length=200)  # one line: who they are, what's funny about them
    voice: str  # catalog.VOICES key
    speed: float = Field(1.0, ge=0.7, le=1.4)
    look: CharacterLook
    recurring: bool = True

    @model_validator(mode="after")
    def _voice(self) -> CharacterSpec:
        _check(self.voice, C.VOICES, "voice")
        return self


class SeriesBible(_Strict):
    name: str                      # channel / series name
    premise: str                   # the world in two sentences
    format: str                    # the episode shape, e.g. "At <school>, every time X, Y. ..."
    narrator_voice: str
    narrator_speed: float = Field(1.08, ge=0.7, le=1.4)
    one_voice: bool = False        # the narrator voices every line (speakers still drive mouths and captions)
    series_hashtag: str = ""       # the show's own tag, first on every caption (like a series name), e.g. #yourroommate
    caption_cta: list[str] = []    # closing caption lines (share / comment prompts); empty = the episode's send-to line
    tone: list[str]                # do's
    avoid: list[str]               # don'ts (real people, slurs, minors in sexual or violent jokes, ...)
    cast: list[CharacterSpec] = Field(min_length=1)
    default_set: str = "dorm_room"
    max_words: int = Field(230, ge=60, le=400)  # spoken words per episode (~75-90 s at narrator speed)

    @model_validator(mode="after")
    def _known(self) -> SeriesBible:
        _check(self.narrator_voice, C.VOICES, "voice")
        _check(self.default_set, C.SETS, "set")
        ids = [c.id for c in self.cast]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate cast ids")
        return self


# -- episode ------------------------------------------------------------------------------------------------------


class Line(_Strict):
    """One spoken line. ``speaker`` is "narrator" or a cast/guest id. Lines play back to back in order."""

    index: int = Field(ge=0)
    speaker: str
    text: str = Field(min_length=1, max_length=240)
    emphasis: list[str] = Field(default_factory=list)  # words to pop in the captions (colour + scale)
    pause_after_s: float = Field(0.15, ge=0.0, le=1.5)


class ShotCharacter(_Strict):
    id: str                  # cast/guest id
    pose: Name = "stand"
    expression: Name = "neutral"
    position: str = "center"
    facing: Literal["camera", "left", "right", "away"] = "camera"
    prop: Name | None = None  # held prop (pose "hold", "phone", "drink", ... use it)
    emote: Name = "none"      # catalog.EMOTES sprite floating at this character's head
    motion: Name = "idle"     # catalog.MOTIONS animation for this shot
    tag: str = Field("", max_length=C.TAG_MAX)  # short text floating above the head all shot (a GPA, a price); "" = none

    @model_validator(mode="after")
    def _known(self) -> ShotCharacter:
        _check(self.emote, C.EMOTES, "emote")
        _check(self.motion, C.MOTIONS, "motion")
        _check(self.pose, C.POSES, "pose")
        _check(self.expression, C.EXPRESSIONS, "expression")
        _check(self.position, C.POSITIONS, "position")
        if self.prop is not None:
            _check(self.prop, C.PROPS, "prop")
        return self


class Overlay(_Strict):
    kind: str = "none"
    label: str = Field("", max_length=24)
    value: str = Field("", max_length=32)

    @model_validator(mode="after")
    def _known(self) -> Overlay:
        _check(self.kind, C.OVERLAY_KINDS, "overlay")
        return self


class Shot(_Strict):
    """One visual beat, 1.5-4 s on screen, covering one or more consecutive lines (``lines`` = their indexes)."""

    index: int = Field(ge=0)
    lines: list[int] = Field(min_length=1)
    set: Name
    camera: Name = "medium"
    characters: list[ShotCharacter] = Field(default_factory=list, max_length=4)
    props: list[Name] = Field(default_factory=list, max_length=4)  # props placed in the scene (not held)
    crowd: bool = False                    # background extras (party, lecture, stadium)
    crowd_look: str | None = None          # cast/guest id: every extra wears that character's look (clones)
    focus: str | None = None               # character id or prop the camera frames (closeups)
    overlay: Overlay = Field(default_factory=Overlay)
    effect: Name = "none"
    sfx: str = "none"
    second_frame: ShotCharacter | None = None  # optional end pose for the focus character (assembly cross-cuts)
    header: str | None = Field(None, max_length=18)  # yellow chapter title at the top ("MONDAY"); persists across
                                                     # consecutive shots with the same header
    move: Name = "auto"  # catalog.CAMERA_MOVES slow camera move over the shot
    extended: bool = False  # long_cut bonus beat: in the full (TikTok) cut only, cut out of the short version

    @model_validator(mode="after")
    def _known(self) -> Shot:
        _check(self.set, C.SETS, "set")
        _check(self.camera, C.CAMERAS, "camera")
        _check(self.effect, C.EFFECTS, "effect")
        _check(self.move, C.CAMERA_MOVES, "move")
        _check(self.sfx, C.SFX, "sfx")
        for p in self.props:
            _check(p, C.PROPS, "prop")
        if self.camera == "prop_closeup" and not (self.props or any(c.prop for c in self.characters)):
            raise ValueError(f"shot {self.index}: prop_closeup needs a prop")
        return self


class Episode(_Strict):
    schema_version: Literal["1.0"] = "1.0"
    item_id: str
    series: str
    title: str = Field(min_length=6, max_length=90)       # post title / headline
    rule: str = Field(max_length=160)                      # the world rule, e.g. "every time you lie, your GPA drops"
    hook: str = Field(max_length=140)                      # the first line people hear (index 0 text)
    caption: str = Field(max_length=1500)                  # post caption
    hashtags: list[str] = Field(min_length=3, max_length=8)
    guests: list[CharacterSpec] = Field(default_factory=list, max_length=3)  # one-off characters for this episode
    lines: list[Line] = Field(min_length=4, max_length=60)
    shots: list[Shot] = Field(min_length=6, max_length=60)
    model: str = ""
    prompt_version: str = ""
    revision: int = 0
    send_to: str = Field("", max_length=140)  # caption line "Send this to the friend who ..." ("" = old episode)
    structure: str = Field("", max_length=40)  # writer.structures name ("" = made before structures existed, a week)

    @model_validator(mode="after")
    def _consistent(self) -> Episode:
        if [ln.index for ln in self.lines] != list(range(len(self.lines))):
            raise ValueError("line indexes must be 0..n-1 in order")
        if [s.index for s in self.shots] != list(range(len(self.shots))):
            raise ValueError("shot indexes must be 0..n-1 in order")
        covered = [i for s in self.shots for i in s.lines]
        if covered != list(range(len(self.lines))):
            raise ValueError("shots must cover every line exactly once, in order")
        if self.lines[0].text.strip() != self.hook.strip():
            raise ValueError("hook must be the first line's text")
        return self

    def speakers(self) -> set[str]:
        return {ln.speaker for ln in self.lines}


def validate_cast(episode: Episode, bible: SeriesBible) -> list[str]:
    """Problems with names the catalog can't check alone (speakers / shot characters not in cast + guests)."""
    known = {c.id for c in bible.cast} | {g.id for g in episode.guests}
    problems = [f"line {ln.index}: unknown speaker {ln.speaker!r}" for ln in episode.lines
                if ln.speaker != "narrator" and ln.speaker not in known]
    for s in episode.shots:
        for ch in s.characters + ([s.second_frame] if s.second_frame else []):
            if ch.id not in known:
                problems.append(f"shot {s.index}: unknown character {ch.id!r}")
        if s.focus and s.focus not in known and s.focus not in C.PROPS:
            problems.append(f"shot {s.index}: focus {s.focus!r} is neither a character nor a prop")
        if s.crowd_look and s.crowd_look not in known:
            problems.append(f"shot {s.index}: crowd_look {s.crowd_look!r} is not a character")
    return problems


# -- voice ------------------------------------------------------------------------------------------------------


class WordTime(_Strict):
    word: str
    start_s: float
    end_s: float


class LineTime(_Strict):
    index: int
    speaker: str
    start_s: float
    end_s: float
    words: list[WordTime]


class VoiceTrack(_Strict):
    audio: str = "voice.wav"   # relative to the item dir
    duration_s: float
    lines: list[LineTime]


# -- scenes -----------------------------------------------------------------------------------------------------


class ShotFrames(_Strict):
    index: int
    frames: list[str] = Field(min_length=1, max_length=2)  # relative to the item dir, e.g. "scenes/shot_03_a.png"
    # talk/blink variants of frames[0] (same camera and layout, only mouths/eyes differ), relative paths.
    # Keys: "<char_id>:half", "<char_id>:open" for every character in the shot who speaks one of its lines, and
    # "blink". Missing keys = that state isn't animated (assembly falls back to frames[0]).
    variants: dict[str, str] = Field(default_factory=dict)
    # animated mode: printf pattern relative to the item dir ("scenes/shot_03/f_%04d.png"), numbered from 0;
    # frame k is shown at shot_start + k / sequence_fps. frame_count covers the whole shot window (timeline.shot_windows).
    sequence: str | None = None
    sequence_fps: int | None = Field(None, ge=6, le=60)
    frame_count: int | None = Field(None, ge=1)
    anchors: dict[str, HeadAnchor] = Field(default_factory=dict)  # character id -> head position (emote placement)

    @model_validator(mode="after")
    def _variant_keys(self) -> ShotFrames:
        if self.sequence is not None and (self.sequence_fps is None or self.frame_count is None):
            raise ValueError("sequence needs sequence_fps and frame_count")
        for key in self.variants:
            who, _, state = key.partition(":")
            if key != "blink" and not (who and state in C.MOUTH_STATES):
                raise ValueError(f"bad variant key {key!r} (want 'blink' or '<char_id>:half|open')")
        return self


class HeadAnchor(_Strict):
    """Where a character's head sits in the shot's frame at rest, normalised to the frame (0..1, origin top-left).
    ``r`` = head radius as a fraction of the frame WIDTH. Emote sprites are placed from it."""

    x: float
    y: float
    r: float = Field(gt=0)


class SceneManifest(_Strict):
    width: int = 1080
    height: int = 1920
    renderer: str = ""        # e.g. "blender 4.x eevee"
    # "stills" = frames + talk/blink variants (assembly flips them); "animated" = every shot also has an image
    # sequence with mouths, blinks, head motion and sway baked in (frames[0] stays its first frame, for thumbnails).
    mode: Literal["stills", "animated"] = "stills"
    shots: list[ShotFrames]
