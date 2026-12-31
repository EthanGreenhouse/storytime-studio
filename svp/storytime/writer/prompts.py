"""Prompt assembly for the storytime writer. The system prompts are stable (same text every call for one series bible,
so a provider-side prompt cache can reuse them); everything that changes per episode goes in the user message."""

from __future__ import annotations

from pathlib import Path

from svp.storytime import catalog as C
from svp.storytime.models import Episode, SeriesBible

from . import structures
from .draft import EXTENDED_SHOTS, EXTENDED_WORDS, LONG_WORDS, SHORT_WORDS

PROMPT_VERSION = "sw-16"  # sleep pose retired: asleep = hold a pillow (2026-12-30); hardly any RA (2026-12-29); cold open: line 0 is the "wait, WHAT?", shown as text from frame 0 (2026-12-29); every beat breaks a norm, not a record (2026-12-29); crowd_look clones (2026-12-29); roommate-first premises (2026-12-28); one narrator voice when the bible says one_voice ("Brody says,"); outlandish on screen (2026-12-28); per-character head tags; one short version (40-45 s) unless long_cut; rotating structures; varied outcomes
_DIR = Path(__file__).parent / "prompts"


def _read(name: str) -> str:
    return (_DIR / name).read_text(encoding="utf-8").strip()


def _names(d) -> str:
    return ", ".join(d)


def _short(desc: str) -> str:
    """The parenthesised meaning of a catalog description, or the text before it (keeps the prompt compact)."""
    if "(" in desc and desc.rstrip().endswith(")"):
        return desc[desc.index("(") + 1:desc.rindex(")")]
    return desc.split(" (")[0].removeprefix("default: ")


def catalog_block() -> str:
    """Compact vocabulary: names only, a few words where the name alone is not enough."""
    return "\n".join([
        f"sets: {_names(C.SETS)}",
        f"poses: {_names(p for p in C.POSES if p not in C.RETIRED_POSES)}  (hold = holds the prop; phone/typing/drink need the matching prop)",
        f"expressions: {_names(C.EXPRESSIONS)}",
        f"props: {_names(C.PROPS)}",
        "cameras: " + "; ".join(f"{k} = {v}" for k, v in C.CAMERAS.items()),
        f"positions: {_names(C.POSITIONS)}; facing: camera, left, right, away",
        "overlay kinds: " + "; ".join(f"{k} = {v}" for k, v in C.OVERLAY_KINDS.items() if k != "none")
        + "; none. Label max 24 chars, value max 32 chars.",
        f"header: optional yellow chapter title at the top of the frame, upper case, at most {C.HEADER_MAX} characters "
        "(2 AM, 3 DAYS EARLIER, THE PANICKER, MONDAY); every shot of a chapter carries the same header",
        "effects: " + "; ".join(f"{k} = {v}" for k, v in C.EFFECTS.items()),
        f"sfx: {_names(C.SFX)}",
        "emotes (per character): " + "; ".join(f"{k} = {_short(v)}" for k, v in C.EMOTES.items() if k != "none") + "; none",
        f"tag (per character, optional): text floating above that character's head for the whole shot, at most "
        f"{C.TAG_MAX} characters (3.2, $40, #1, 14 HRS); for rules that put a visible number on people; skip "
        "the above-head emotes (exclaim, question, zzz, blah, steam, music) on a tagged character",
        "motions (per character): " + "; ".join(f"{k} = {_short(v)}" for k, v in C.MOTIONS.items()),
        "moves (per shot, camera): " + "; ".join(f"{k} = {_short(v)}" for k, v in C.CAMERA_MOVES.items()),
        "guest voices: " + "; ".join(f"{k} ({v})" for k, v in C.VOICES.items()),
        f"guest look: skin {_names(C.SKIN_TONES)}; hair {_names(C.HAIR_STYLES)}; hair_color {_names(C.HAIR_COLORS)}; "
        f"top {_names(C.TOPS)}; bottom {_names(C.BOTTOMS)}; accessory {_names(C.ACCESSORIES)}; build {_names(C.BUILDS)}; "
        f"colors {_names(C.COLORS)}; height 0.8-1.2",
    ])


def bible_block(bible: SeriesBible) -> str:
    cast = "\n".join(f"- {c.id}: {c.name}, {c.role}" for c in bible.cast)
    return "\n".join([
        f"# SERIES BIBLE: {bible.name}",
        f"Premise: {' '.join(bible.premise.split())}",
        f"Format: {' '.join(bible.format.split())}",
        "Tone:", *[f"- {t}" for t in bible.tone],
        "Avoid:", *[f"- {a}" for a in bible.avoid],
        "Cast (use these ids as speakers and in shots; the narrator is \"narrator\"):", cast,
        f"Default set: {bible.default_set}",
    ])


def _shot_line(ep: Episode, i: int) -> str:
    s = ep.shots[i]
    ls = [ep.lines[j] for j in s.lines]
    say = " / ".join(f'{ln.speaker}: "{ln.text}"' for ln in ls)
    ch = " + ".join(f"{c.id} {c.pose},{c.expression},{c.position}" + (f",{c.prop}" if c.prop else "")
                    + (f" emote={c.emote}" if c.emote != "none" else "")
                    + (f" motion={c.motion}" if c.motion != "idle" else "")
                    + (f" tag={c.tag}" if c.tag else "")
                    for c in s.characters) or "(no characters)"
    bits = [s.set, s.camera]
    if s.header:
        bits.append("header " + s.header)
    if s.effect != "none":
        bits.append(s.effect)
    if s.sfx != "none":
        bits.append("sfx " + s.sfx)
    if s.move != "auto":
        bits.append("move " + s.move)
    if s.extended:
        bits.append("EXTENDED")
    if s.props:
        bits.append("props " + ",".join(s.props))
    if s.crowd:
        bits.append("crowd" + (f" of {s.crowd_look}" if s.crowd_look else ""))
    if s.focus:
        bits.append("focus " + s.focus)
    if s.overlay.kind != "none":
        bits.append(f"overlay {s.overlay.kind} {s.overlay.label}={s.overlay.value}".replace(" =", "="))
    em = [w for ln in ls for w in ln.emphasis]
    if em:
        bits.append("emphasis " + ",".join(em))
    return f"{s.index}. {say}\n   [{' | '.join(bits)}] {ch}"


def render_episode(ep: Episode) -> str:
    """Script-like text of an episode (worked example and remake input)."""
    guests = "; ".join(f"{g.id} ({g.role}, voice {g.voice}, {g.look.skin} skin, {g.look.hair} {g.look.hair_color} hair, "
                       f"{g.look.top} {g.look.top_color}, {g.look.bottom} {g.look.bottom_color}, {g.look.accessory}, "
                       f"{g.look.build}, height {g.look.height})" for g in ep.guests)
    head = [f"title: {ep.title}", f"rule: {ep.rule}", f"caption: {ep.caption}", f"hashtags: {' '.join(ep.hashtags)}"]
    if ep.send_to:
        head.append(f"send_to: {ep.send_to}")
    if guests:
        head.append("guests: " + guests)
    return "\n".join([*head, "", *(_shot_line(ep, i) for i in range(len(ep.shots)))])


_VOCAB = "\n\n# VOCABULARY"


def system_prompt(bible: SeriesBible) -> str:
    """The full writer system prompt for one bible. With ``bible.one_voice`` the narrated-dialogue rules
    (``one_voice.md``) go in just before the vocabulary; without it the prompt is exactly the cast-of-voices one."""
    body = _read("system.md")
    if bible.one_voice:
        if body.count(_VOCAB) != 1:
            raise RuntimeError("system.md needs exactly one '# VOCABULARY' heading to put the one-voice rules before")
        body = body.replace(_VOCAB, "\n\n" + _read("one_voice.md") + _VOCAB)
    body = body.replace("{CATALOG}", catalog_block()).replace("{EXAMPLE}", _read("example.txt"))
    return body + "\n\n" + bible_block(bible)


def ideas_system_prompt(bible: SeriesBible) -> str:
    body = _read("ideas_system.md").replace("{STRUCTURES}", structures.menu())
    return body + "\n\n" + bible_block(bible)


def ideas_user(n: int, avoid_rules: list[str]) -> str:
    avoid = "\n".join(f"- {r}" for r in avoid_rules) if avoid_rules else "(none yet)"
    return (f"Pitch {n} new setups.\n\nSetups already used recently (do not repeat or paraphrase; every pitch needs a "
            f"different gag engine):\n{avoid}")


def structure_block(st: structures.Structure) -> list[str]:
    headers = (f"Chapter headers: at least {st.min_chapters} chapters, as the beats show." if st.min_chapters else
               "Chapter headers: optional; use none, or at least 2 chapters if the story really has stages.")
    return [f"# Structure: {st.name} ({st.label})", st.shape, f"Beats: {st.beats}", headers,
            f"Set \"structure\": \"{st.name}\" in the draft."]


def length_rules(long_cut: bool) -> list[str]:
    """How long to write: one short version (default), or a short version plus bonus beats for a TikTok long cut."""
    lo, hi = SHORT_WORDS
    if not long_cut:
        return [f"Spoken words: {lo}-{hi} in total, so the video runs about 40-45 s; it is posted as is on TikTok, "
                f"Reels and Shorts. Aim for roughly {round(hi / 6)} shots. Mark no shot extended."]
    (lw, hw), (le, he), (ls, hs) = LONG_WORDS, EXTENDED_WORDS, EXTENDED_SHOTS
    return [f"Spoken words: {lw}-{hw} over all shots, {le}-{he} of them in {ls}-{hs} extended shots, so the short "
            f"version keeps {lo}-{hi}.",
            "Two cuts: the SHORT version drops every shot marked extended and goes to Reels and Shorts at about "
            "40-45 s; the FULL cut (every shot) goes to TikTok at 61-75 s (TikTok pays only for videos over a minute). "
            "Write the short version first, complete on its own; then add extended shots: extra beats and side gags "
            "the story does not need, in the middle (never among the first 3 shots or the last 2), with nothing "
            "unmarked depending on them (no later line calls back to an extended shot). "
            f"Aim for roughly {round(hw / 6.5)} shots."]


def episode_user(bible: SeriesBible, idea, *, feedback: str = "", previous: Episode | None = None,
                 revision_note: str | None = None, recent: list[str] | None = None, long_cut: bool = False) -> str:
    st = structures.choose([], getattr(idea, "structure", ""))
    parts = [
        "# Episode request",
        f"Setup: {idea.rule}",
        f"Logline: {idea.logline}",
        f"Working title (improve it if you can): {idea.title}",
        *length_rules(long_cut),
        "Line 0 is the one-sentence setup. Write the episode now.",
        "",
        *structure_block(st),
    ]
    if recent:
        parts += ["", "Recent episodes and their last lines (end this one differently: a different twist, and vary who "
                  "wins, Brody, you, or nobody):", *(f"- {r}" for r in recent)]
    if feedback:
        parts += ["", feedback]
    if previous is not None:
        parts += ["", "# Remake", "The owner rejected this earlier version and asked for a remake. Keep what works "
                  "(the setup, the best jokes, the cast) and fix what the note says.",
                  "Previous version:", render_episode(previous)]
        if revision_note:
            parts += ["", f"Owner's note: {revision_note.strip()}"]
    elif revision_note:
        parts += ["", f"Owner's note: {revision_note.strip()}"]
    return "\n".join(parts)

