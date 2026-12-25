"""The loose draft the model fills in, its deterministic normalisation, and full validation (PLAN D25).

The draft is flatter than :class:`svp.storytime.models.Episode`: no indexes, no schema fields, empty string instead of
null, the guest look inlined. ``to_episode`` fills what code can fill; ``find_problems`` lists everything that is
still wrong, worded so it can be pasted into a repair prompt.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ValidationError

from svp.storytime.catalog import CAMERA_MOVES, EMOTES, HEADER_MAX, MOTIONS
from svp.storytime.models import Episode, SeriesBible, validate_cast

from . import structures

DEFAULT_HASHTAGS = ["#storytime", "#college", "#comedy", "#animation"]
WORDS_PER_S = 2.7        # Kokoro at the narrator speed, pauses excluded (a rough planning figure)
SHOT_MAX_S = 7.0         # one shot longer than this is a talking slideshow, not a new beat
LINE_MAX_WORDS = 14      # the format wants ultra-short flat lines (2-8 words); over this is a problem
MIN_WORD_SHARE = 0.5     # floor = half the ceiling (about 45 s when the ceiling is 230)
# D56 two cuts: the full cut (every shot, TikTok) runs 61-75 s; the main cut drops the extended shots.
TARGET_WORDS = (175, 190)   # all shots; measured 2.54-2.74 spoken words/s with pauses (3 renders, Dec 25) -> 61-75 s
EXTENDED_SHOTS = (1, 2)     # bonus beats per episode
EXTENDED_WORDS = (8, 35)    # spoken words inside the extended shots together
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


class DraftShot(BaseModel):
    lines: list[int]
    set: str
    camera: str = "medium"
    characters: list[DraftChar] = []
    props: list[str] = []
    crowd: bool = False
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


def _char(c: DraftChar, notes: list[str] | None = None) -> dict:
    return {
        "emote": _pick(c.emote, EMOTES, _EMOTE_SYN, "none", "emote", notes),
        "motion": _pick(c.motion, MOTIONS, _MOTION_SYN, "idle", "motion", notes),
        "id": c.id.strip(), "pose": c.pose.strip(), "expression": c.expression.strip(),
        "position": c.position.strip() or "center",
        "facing": c.facing if c.facing in ("camera", "left", "right", "away") else "camera",
        "prop": c.prop.strip() or None,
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
            "crowd": s.crowd, "focus": s.focus.strip() or None,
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
                  "height": min(max(g.height, 0.8), 1.2)},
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


def _chapter_problems(raw: dict) -> list[str]:
    """D59: a known structure; each chapter header one contiguous run of shots; the structure's minimum chapters."""
    problems: list[str] = []
    seen: list[str] = []
    prev: str | None = None
    for s in raw["shots"]:
        h = s.get("header")
        if h and h != prev and h in seen:
            problems.append(f"shot {s['index']}: chapter header {h!r} comes back after other shots; every chapter "
                            f"must be one unbroken run of shots (headers are in order, never repeated)")
        if h and h not in seen:
            seen.append(h)
        prev = h
    name = raw.get("structure", "")
    st = structures.get(name)
    if st is None:
        problems.append(f"structure {name!r} is not one of {list(structures.STRUCTURES)}; use the one the brief names")
    elif len(seen) < st.min_chapters:
        problems.append(f"only {len(seen)} chapter header(s) ({seen}); the {st.name} structure needs at least "
                        f"{st.min_chapters} chapters, each with its own header on every shot of that chapter")
    elif len(seen) == 1:
        problems.append(f"one chapter header ({seen[0]!r}) alone reads as a label, not a structure; use at least 2 "
                        f"chapters or none")
    return problems


def _pydantic_problems(exc: ValidationError) -> list[str]:
    out: list[str] = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e["loc"])
        msg = e["msg"].removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def find_problems(raw: dict, bible: SeriesBible) -> tuple[Episode | None, list[str]]:
    """Validate a normalised episode dict. Returns (episode, []) or (None, problems)."""
    problems: list[str] = []
    if not raw["lines"] or not raw["shots"]:
        return None, ["the draft needs lines and shots"]
    problems += _coverage_problems(raw)

    lo, hi = word_limits(bible)
    words = word_count(raw["lines"])
    if words > hi:
        problems.append(f"too long: {words} spoken words, at most {hi}; cut the weakest beats or tighten lines")
    elif words < lo:
        problems.append(f"too short: {words} spoken words, at least {lo}; add escalation beats (the episode must run about 45-90 s)")

    for s in raw["shots"]:
        idx = [i for i in s["lines"] if 0 <= i < len(raw["lines"])]
        secs = sum(len(raw["lines"][i]["text"].split()) for i in idx) / WORDS_PER_S
        if secs > SHOT_MAX_S:
            problems.append(f"shot {s['index']} holds about {secs:.0f} s of speech (lines {idx}); split it so a new "
                            f"shot appears every 2-4 s")

    problems += _chapter_problems(raw)
    problems += _presence_problems(raw)
    problems += _cut_problems(raw, bible)
    long_lines = [ln["index"] for ln in raw["lines"] if len(ln["text"].split()) > LINE_MAX_WORDS]
    if long_lines:
        problems.append(f"lines too long (more than {LINE_MAX_WORDS} words): {long_lines}; the format wants ultra-short "
                        f"flat lines of 2-8 words that land on the last word; split or cut them")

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
    else:  # same check on the raw dict, so one repair can fix names and catalog slips together
        problems += _cast_problems_raw(raw, bible)
    return (episode if not problems else None), problems


def _cut_problems(raw: dict, bible: SeriesBible) -> list[str]:
    """D56: 1-2 extended shots in the middle of the episode, inside a chapter that keeps an unmarked shot, and the
    main cut still long enough. Also the send-to-a-friend line."""
    problems: list[str] = []
    shots, lines = raw["shots"], raw["lines"]
    ext = [s for s in shots if s.get("extended")]
    lo_n, hi_n = EXTENDED_SHOTS
    if not lo_n <= len(ext) <= hi_n:
        problems.append(f"{len(ext)} shots are marked extended; mark {lo_n}-{hi_n} bonus-beat shots extended (the TikTok "
                        f"cut keeps them, the main cut drops them)")
    n = len(shots)
    edge = [s["index"] for s in ext if s["index"] < EXTENDED_HEAD or s["index"] >= n - EXTENDED_TAIL]
    if edge:
        problems.append(f"extended shots {edge} sit in the hook or the payoff; never mark the first {EXTENDED_HEAD} "
                        f"or the last {EXTENDED_TAIL} shots extended")
    kept_headers = {s["header"] for s in shots if not s.get("extended")}
    whole = sorted({s["header"] for s in ext if s["header"] not in kept_headers})
    if whole:
        problems.append(f"chapter(s) {whole} would vanish from the main cut; an extended shot must share its chapter "
                        f"header with at least one shot that is not extended")
    ext_words = sum(len(lines[i]["text"].split()) for s in ext for i in s["lines"] if 0 <= i < len(lines))
    lo_w, hi_w = EXTENDED_WORDS
    if ext and not lo_w <= ext_words <= hi_w:
        problems.append(f"the extended shots hold {ext_words} spoken words; they should hold {lo_w}-{hi_w} together")
    main_words = word_count(lines) - ext_words
    lo, _ = word_limits(bible)
    if ext and main_words < lo:
        problems.append(f"the main cut (without extended shots) has only {main_words} spoken words, at least {lo}")
    if not raw.get("send_to"):
        problems.append("send_to_friend_who is empty; finish 'Send this to the friend who ...' with the kind of friend "
                        "this episode is about (4-12 words)")
    return problems


def _presence_problems(raw: dict) -> list[str]:
    """The cast must be on screen: a character closeup shows that character, and most shots show someone.

    An episode of empty sets reads as a slideshow (owner, 2026-12-20: the wilder lock-in remake had 17 of 18 empty
    shots)."""
    out: list[str] = []
    for s in raw["shots"]:
        ids = {c["id"] for c in s["characters"]}
        if s["camera"] in ("closeup", "extreme_closeup") and s.get("focus") and s["focus"] not in s.get("props", []) \
                and s["focus"] not in ids:
            out.append(f"shot {s['index']}: {s['camera']} on {s['focus']!r} but {s['focus']!r} is not in the shot's "
                       f"characters; add them with a pose and expression")
    people = [s for s in raw["shots"] if s["camera"] != "prop_closeup"]
    empty = [s["index"] for s in people if not s["characters"] and not s.get("crowd")]
    if people and len(empty) > max(2, len(people) // 4):
        out.append(f"{len(empty)} shots have nobody on screen ({empty}); put the speaker or the one being talked "
                   f"about in nearly every shot, an empty set at most a couple of times")
    return out


def _cast_problems_raw(raw: dict, bible: SeriesBible) -> list[str]:
    known = {c.id for c in bible.cast} | {g["id"] for g in raw["guests"]}
    out = [f"line {ln['index']}: unknown speaker {ln['speaker']!r}" for ln in raw["lines"]
           if ln["speaker"] != "narrator" and ln["speaker"] not in known]
    for s in raw["shots"]:
        out += [f"shot {s['index']}: unknown character {c['id']!r}" for c in s["characters"] if c["id"] not in known]
    return out
