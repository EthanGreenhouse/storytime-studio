"""The loose draft the model fills in, its deterministic normalisation, and full validation.

The draft is flatter than :class:`svp.storytime.models.Episode`: no indexes, no schema fields, empty string instead of
null, the guest look inlined. ``to_episode`` fills what code can fill; ``find_problems`` lists only what would break
the render or the data (it blocks); ``style_notes`` gives advice that never blocks.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ValidationError

from svp.storytime.catalog import CAMERA_MOVES, EMOTES, HEADER_MAX, MOTIONS, RETIRED_POSE_PROPS, RETIRED_POSES, TAG_MAX
from svp.storytime.models import Episode, SeriesBible, validate_cast

from . import structures

DEFAULT_HASHTAGS = ["#storytime", "#college", "#comedy", "#animation"]
WORDS_PER_S = 2.7        # Kokoro at the narrator speed, pauses excluded (a rough planning figure)
SHOT_MAX_S = 7.0         # one shot longer than this is a talking slideshow, not a new beat
LINE_MAX_WORDS = 14      # the format wants ultra-short flat lines (2-8 words); over this gets a note
MIN_WORD_SHARE = 0.5     # floor = half the ceiling (about 45 s when the ceiling is 230)
# The posted video is the short version: every shot not marked extended, about 40-45 s (owner 2026-12-27: one short
# version everywhere). Measured: 117 words ran 47.9 s, 120 ran 43.3 s. With settings.storytime.long_cut on, the shots
# marked extended are bonus beats that make a 61-75 s TikTok cut (Creator Rewards pays only over a minute).
SHORT_WORDS = (100, 115)    # the posted short version -> about 40-45 s
LONG_WORDS = (175, 190)     # long_cut only: every shot -> 61-75 s
EXTENDED_SHOTS = (3, 10)    # long_cut only: bonus-beat shots per episode (advice)
EXTENDED_WORDS = (55, 80)   # long_cut only: spoken words inside the extended shots together
EXTENDED_HEAD, EXTENDED_TAIL = 3, 2  # never among the first 3 shots (the hook) or the last 2 (the payoff)
SEND_TO_PREFIX = "Send this to the friend who"


class DraftLine(BaseModel):
    speaker: str
    text: str
    emphasis: list[str] = []
    pause_after_s: float = 0.15


class DraftChar(BaseModel):
    id: str
    pose: str = "stand"
    expression: str = "neutral"
    position: str = "center"
    facing: str = "camera"
    prop: str = ""
    emote: str = "none"
    motion: str = "idle"
    tag: str = ""


class DraftShot(BaseModel):
    lines: list[int]
    set: str
    camera: str = "medium"
    characters: list[DraftChar] = []
    props: list[str] = []
    crowd: bool = False
    crowd_look: str = ""
    focus: str = ""
    header: str = ""
    overlay_kind: str = "none"
    overlay_label: str = ""
    overlay_value: str = ""
    effect: str = "none"
    sfx: str = "none"
    move: str = "auto"
    extended: bool = False


class DraftGuest(BaseModel):
    id: str
    name: str
    role: str
    voice: str
    skin: str
    hair: str
    hair_color: str
    top: str
    top_color: str
    bottom: str
    bottom_color: str
    accessory: str = "none"
    build: str = "average"
    height: float = 1.0
    signature: str = ""   # e.g. "greek letters on the tank top" (a cast lookalike)


class EpisodeDraft(BaseModel):
    title: str
    rule: str
    caption: str
    hashtags: list[str]
    guests: list[DraftGuest] = []
    lines: list[DraftLine]
    shots: list[DraftShot]
    send_to_friend_who: str = ""
    structure: str = ""


# -- normalisation (free fixes so they never cost a repair call) ------------------------------------------------


def normalize_send_to(text: str) -> str:
    """The finished caption line, or "" when the model left it empty. Accepts the bare ending ("is locking in again")
    or the whole sentence."""
    t = " ".join(text.split()).strip().strip('"')
    low = t.lower()
    for lead in (SEND_TO_PREFIX.lower(), "send this to the friend", "the friend who", "who "):
        if low.startswith(lead):
            t = t[len(lead):].strip(); low = t.lower()
    t = t.rstrip(" .!")
    return _clip(f"{SEND_TO_PREFIX} {t}.", 140) if t else ""


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut or text[: limit - 1]


def normalize_hashtags(tags: list[str]) -> list[str]:
    """``#[A-Za-z0-9_]+``, deduped, at most 8; padded to 3 from the defaults so a thin list never costs a repair."""
    out: list[str] = []
    for t in tags:
        body = re.sub(r"[^A-Za-z0-9_]", "", t.replace(" ", ""))
        tag = "#" + body
        if body and tag.lower() not in {o.lower() for o in out}:
            out.append(tag)
    for d in DEFAULT_HASHTAGS:
        if len(out) >= 3:
            break
        if d.lower() not in {o.lower() for o in out}:
            out.append(d)
    return out[:8]


def normalize_header(text: str) -> str | None:
    """Chapter title: whitespace collapsed, upper case, clipped to HEADER_MAX, empty -> None."""
    text = _clip(text, HEADER_MAX).upper().strip(" ,;:-.")
    return text or None


_EMOTE_SYN = {
    "heart": "hearts", "love": "hearts", "crush": "hearts", "sparkle": "sparkles", "sparkly": "sparkles",
    "shine": "sparkles", "smug": "sparkles", "sleep": "zzz", "sleeping": "zzz", "asleep": "zzz", "snore": "zzz",
    "z": "zzz", "zz": "zzz", "cry": "tears", "crying": "tears", "tear": "tears", "sad": "tears", "sweating": "sweat",
    "sweatdrop": "sweat", "nervous": "sweat", "angry": "anger", "mad": "anger", "furious": "anger",
    "confused": "question", "huh": "question", "question_mark": "question", "surprise": "exclaim",
    "surprised": "exclaim", "exclamation": "exclaim", "shock": "exclaim", "puff": "steam", "puffs": "steam",
    "fume": "steam", "fuming": "steam", "note": "music", "notes": "music", "music_notes": "music", "humming": "music",
    "dollar": "money", "dollars": "money", "cash": "money", "rich": "money", "bubble": "blah",
    "bubbles": "blah", "blah_blah": "blah", "talking": "blah", "nothing": "none", "null": "none",
}
_MOTION_SYN = {
    "idle_breathe": "idle", "none": "idle", "stand": "idle", "nodding": "nod", "yes": "nod", "shake": "shake_head",
    "no": "shake_head", "headshake": "shake_head", "head_shake": "shake_head", "shaking_head": "shake_head",
    "tilted": "tilt", "head_tilt": "tilt", "bouncing": "bounce", "excited": "bounce", "sad": "slump",
    "slumped": "slump", "droop": "slump", "shiver": "tremble", "shake_scared": "tremble", "trembling": "tremble",
    "shaking": "tremble", "look": "look_around", "looking_around": "look_around", "search": "look_around",
    "lean": "lean_in", "lean_forward": "lean_in", "gesturing": "gesture", "gestures": "gesture", "talk": "gesture",
}
_MOVE_SYN = {
    "push": "push_in", "pushin": "push_in", "zoom_in": "push_in", "zoom": "push_in", "dolly_in": "push_in",
    "pull": "pull_out", "pullout": "pull_out", "zoom_out": "pull_out", "dolly_out": "pull_out",
    "left": "pan_left", "pan": "pan_right", "right": "pan_right", "up": "drift_up", "tilt_up": "drift_up",
    "static": "none", "locked": "none", "still": "none", "off": "none", "default": "auto", "": "auto",
}


def _pick(value: str, valid, syn: dict[str, str], default: str, what: str, notes: list[str] | None) -> str:
    """A catalog value, or its closest synonym, or ``default``; a fix is noted but never costs a repair call."""
    v = re.sub(r"[\s\-]+", "_", value.strip().lower())
    if v in valid:
        return v
    out = syn.get(v, default)
    if notes is not None:
        notes.append(f"{what} {value!r} is not in the catalog; used {out!r}")
    return out


def _pose(pose: str, notes: list[str] | None) -> str:
    """The draft's pose, with a retired one swapped for its replacement (noted)."""
    p = pose.strip()
    if p in RETIRED_POSES:
        if notes is not None:
            notes.append(f"pose {p!r} is retired; used {RETIRED_POSES[p]!r}")
        return RETIRED_POSES[p]
    return p


def _char(c: DraftChar, notes: list[str] | None = None) -> dict:
    return {
        "emote": _pick(c.emote, EMOTES, _EMOTE_SYN, "none", "emote", notes),
        "motion": _pick(c.motion, MOTIONS, _MOTION_SYN, "idle", "motion", notes),
        "id": c.id.strip(), "pose": _pose(c.pose, notes), "expression": c.expression.strip(),
        "position": c.position.strip() or "center",
        "facing": c.facing if c.facing in ("camera", "left", "right", "away") else "camera",
        "prop": c.prop.strip() or RETIRED_POSE_PROPS.get(c.pose.strip()) or None,
        "tag": _clip(c.tag, TAG_MAX),
    }


def to_episode(draft: EpisodeDraft, item_id: str, bible: SeriesBible, *, model: str = "", prompt_version: str = "",
               revision: int = 0, notes: list[str] | None = None) -> dict:
    """Episode as a plain dict (validate it with ``Episode.model_validate``): indexes filled, hook = line 0, text trimmed."""
    lines = [
        {"index": i, "speaker": ln.speaker.strip().lower() if ln.speaker.strip().lower() == "narrator" else ln.speaker.strip(),
         "text": " ".join(ln.text.split()), "emphasis": [w for w in ln.emphasis if w and w.lower() in ln.text.lower()][:3],
         "pause_after_s": min(max(ln.pause_after_s, 0.0), 1.5)}
        for i, ln in enumerate(draft.lines)
    ]
    shots = []
    for i, s in enumerate(draft.shots):
        shots.append({
            "index": i, "lines": list(s.lines), "set": s.set.strip(), "camera": s.camera.strip(),
            "characters": [_char(c, notes) for c in s.characters], "props": [p.strip() for p in s.props],
            "crowd": s.crowd or bool(s.crowd_look.strip()), "crowd_look": s.crowd_look.strip() or None,
            "focus": s.focus.strip() or None,
            "overlay": {"kind": s.overlay_kind.strip() or "none", "label": s.overlay_label[:24],
                        "value": s.overlay_value[:32]},
            "effect": s.effect.strip(), "sfx": s.sfx.strip(),
            "move": _pick(s.move, CAMERA_MOVES, _MOVE_SYN, "auto", "move", notes), "header": normalize_header(s.header),
            "extended": bool(s.extended),
        })
    guests = [
        {"id": g.id.strip(), "name": g.name, "role": _clip(g.role, 200), "voice": g.voice, "speed": 1.0,
         "look": {"skin": g.skin, "hair": g.hair, "hair_color": g.hair_color, "top": g.top, "top_color": g.top_color,
                  "bottom": g.bottom, "bottom_color": g.bottom_color, "accessory": g.accessory, "build": g.build,
                  "height": min(max(g.height, 0.8), 1.2), "signature": g.signature.strip()[:120] or None},
         "recurring": False}
        for g in draft.guests
    ]
    return {
        "item_id": item_id, "series": bible.name, "title": _clip(draft.title, 90), "rule": _clip(draft.rule, 160),
        "hook": lines[0]["text"] if lines else "", "caption": _clip(draft.caption, 1500),
        "hashtags": normalize_hashtags(draft.hashtags), "guests": guests, "lines": lines, "shots": shots,
        "model": model, "prompt_version": prompt_version, "revision": revision,
        "send_to": normalize_send_to(draft.send_to_friend_who), "structure": structures.normalize(draft.structure),
    }


def emote_notes(episode: Episode) -> list[str]:
    """Soft checks (never a repair): emote density should sit around a third of the shots."""
    n = len(episode.shots)
    if not n:
        return []
    with_emote = sum(1 for s in episode.shots if any(c.emote != "none" for c in s.characters))
    if with_emote == 0:
        return ["no shot has an emote; aim for about a third of the shots"]
    if with_emote / n > 0.6:
        return [f"{with_emote}/{n} shots have emotes; aim for about a third"]
    return []


# -- validation ---------------------------------------------------------------------------------------------------


def word_count(lines) -> int:
    return sum(len(ln["text"].split()) if isinstance(ln, dict) else len(ln.text.split()) for ln in lines)


def word_limits(bible: SeriesBible) -> tuple[int, int]:
    """(min, max) spoken words."""
    return round(bible.max_words * MIN_WORD_SHARE), bible.max_words


def _coverage_problems(raw: dict) -> list[str]:
    n = len(raw["lines"])
    seen: list[int] = [i for s in raw["shots"] for i in s["lines"]]
    problems: list[str] = []
    out_of_range = sorted({i for i in seen if i < 0 or i >= n})
    if out_of_range:
        problems.append(f"shots reference line indexes that do not exist: {out_of_range} (lines are 0..{n - 1})")
    uncovered = [i for i in range(n) if i not in seen]
    if uncovered:
        problems.append(f"lines not covered by any shot: {uncovered}; every line must be in exactly one shot")
    dupes = sorted({i for i in seen if seen.count(i) > 1})
    if dupes:
        problems.append(f"lines covered by more than one shot: {dupes}")
    if not uncovered and not dupes and not out_of_range and seen != list(range(n)):
        problems.append("shots must cover the lines in order (shot 0 starts at line 0, each next shot continues)")
    return problems


def _chapter_notes(raw: dict) -> list[str]:
    """Advice: headers in one run each, and as many chapters as the structure's beats use."""
    notes: list[str] = []
    seen: list[str] = []
    prev: str | None = None
    for s in raw["shots"]:
        h = s.get("header")
        if h and h != prev and h in seen:
            notes.append(f"shot {s['index']}: chapter header {h!r} comes back after other shots")
        if h and h not in seen:
            seen.append(h)
        prev = h
    name = raw.get("structure", "")
    st = structures.get(name)
    if not name:
        notes.append("the draft names no structure (set the one the brief gives, so rotation can count it)")
    elif st is None:
        notes.append(f"structure {name!r} is not in the menu {list(structures.STRUCTURES)} (fine for an experiment; "
                     f"add it to structures.py to rotate it)")
    elif len(seen) < st.min_chapters:
        notes.append(f"{len(seen)} chapter header(s); the {st.name} structure usually has {st.min_chapters} or more")
    return notes


def _pydantic_problems(exc: ValidationError) -> list[str]:
    out: list[str] = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e["loc"])
        msg = e["msg"].removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def find_problems(raw: dict, bible: SeriesBible) -> tuple[Episode | None, list[str]]:
    """Hard checks only: what would break the render or the data model. Returns (episode, []) or (None, problems).

    Style advice (length, pacing, chapters, extended shots, the send-to line) is in :func:`style_notes` and never
    blocks a draft."""
    if not raw["lines"] or not raw["shots"]:
        return None, ["the draft needs lines and shots"]
    problems = _coverage_problems(raw) + _focus_problems(raw)
    if len(raw["guests"]) > 3:
        problems.append(f"{len(raw['guests'])} guests, at most 3")
    for ln in raw["lines"]:
        if len(ln["text"]) > 240:
            problems.append(f"line {ln['index']}: {len(ln['text'])} characters, at most 240; shorten or split it")
    if len(raw["hook"]) > 140:
        problems.append(f"hook (line 0) is {len(raw['hook'])} characters, at most 140; the first line must be a quick read")

    episode: Episode | None = None
    try:
        episode = Episode.model_validate(raw)
    except ValidationError as exc:
        # coverage, hook and length are already reported above in plainer words
        skip = ("cover every line", "hook must", "should have at most 240", "should have at most 140", "at most 3 items")
        problems += [p for p in _pydantic_problems(exc) if not any(k in p for k in skip)]
    if episode is not None:
        problems += validate_cast(episode, bible)
    else:  # same check on the raw dict, so one pass can fix names and catalog slips together
        problems += _cast_problems_raw(raw, bible)
    return (episode if not problems else None), problems


def style_notes(raw: dict, bible: SeriesBible) -> list[str]:
    """Advice that never blocks: worth fixing before a render, fine to ignore for an experiment."""
    notes: list[str] = []
    lo, hi = word_limits(bible)
    words = word_count(raw["lines"])
    if words > hi:
        notes.append(f"long: {words} spoken words (the usual ceiling is {hi})")
    elif words < lo:
        notes.append(f"short: {words} spoken words (the usual floor is {lo})")
    for s in raw["shots"]:
        idx = [i for i in s["lines"] if 0 <= i < len(raw["lines"])]
        secs = sum(len(raw["lines"][i]["text"].split()) for i in idx) / WORDS_PER_S
        if secs > SHOT_MAX_S:
            notes.append(f"shot {s['index']} holds about {secs:.0f} s of speech; a new shot every 2-4 s keeps pace")
    long_lines = [ln["index"] for ln in raw["lines"] if len(ln["text"].split()) > LINE_MAX_WORDS]
    if long_lines:
        notes.append(f"lines over {LINE_MAX_WORDS} words: {long_lines}; short lines that land on the last word read better")
    people = [s for s in raw["shots"] if s["camera"] != "prop_closeup"]
    empty = [s["index"] for s in people if not s["characters"] and not s.get("crowd")]
    if people and len(empty) > max(2, len(people) // 4):
        notes.append(f"{len(empty)} shots have nobody on screen ({empty}); empty sets read as a slideshow")
    return notes + _chapter_notes(raw) + _cut_notes(raw, bible)


def _cut_notes(raw: dict, bible: SeriesBible) -> list[str]:
    """Two-cut advice: the extended shots sit in the middle (the TikTok cut keeps them, the short cut drops them) and
    leave a short cut of about 40-45 s; plus the send-to-a-friend line."""
    notes: list[str] = []
    shots, lines = raw["shots"], raw["lines"]
    ext = [s for s in shots if s.get("extended")]
    n = len(shots)
    edge = [s["index"] for s in ext if s["index"] < EXTENDED_HEAD or s["index"] >= n - EXTENDED_TAIL]
    if edge:
        notes.append(f"extended shots {edge} sit in the hook or the payoff, so the short cut loses them")
    ext_words = sum(len(lines[i]["text"].split()) for s in ext for i in s["lines"] if 0 <= i < len(lines))
    main_words = word_count(lines) - ext_words
    lo, hi = SHORT_WORDS
    if not lo <= main_words <= hi:
        notes.append(f"the short version (without extended shots) has {main_words} spoken words; about {lo}-{hi} "
                     f"makes it 40-45 s")
    if not raw.get("send_to"):
        notes.append("send_to_friend_who is empty, so caption.txt has no send-to-a-friend line")
    return notes


def _focus_problems(raw: dict) -> list[str]:
    """A closeup must show who it is about, or the camera frames nothing."""
    out: list[str] = []
    for s in raw["shots"]:
        ids = {c["id"] for c in s["characters"]}
        if s["camera"] in ("closeup", "extreme_closeup") and s.get("focus") and s["focus"] not in s.get("props", []) \
                and s["focus"] not in ids:
            out.append(f"shot {s['index']}: {s['camera']} on {s['focus']!r} but {s['focus']!r} is not in the shot's "
                       f"characters; add them with a pose and expression")
    return out


def _cast_problems_raw(raw: dict, bible: SeriesBible) -> list[str]:
    known = {c.id for c in bible.cast} | {g["id"] for g in raw["guests"]}
    out = [f"line {ln['index']}: unknown speaker {ln['speaker']!r}" for ln in raw["lines"]
           if ln["speaker"] != "narrator" and ln["speaker"] not in known]
    for s in raw["shots"]:
        out += [f"shot {s['index']}: unknown character {c['id']!r}" for c in s["characters"] if c["id"] not in known]
    return out
