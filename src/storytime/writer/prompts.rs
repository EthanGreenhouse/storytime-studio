//! Prompt assembly for the storytime writer. The system prompts are stable (same text every time for one series bible);
//! everything that changes per episode goes in the request. The texts are in `prompts/` and are read when a brief is
//! printed, so editing them needs no rebuild.

use super::draft::{EXTENDED_SHOTS, EXTENDED_WORDS, LONG_WORDS, SHORT_WORDS};
use super::ideas::Idea;
use super::structures::{self, Structure};
use crate::core::error::{Result, SvpError};
use crate::core::num::{float_repr, round_int, squash};
use crate::core::paths::repo_text;
use crate::storytime::catalog as c;
use crate::storytime::models::{Episode, SeriesBible};

/// sw-15: hardly any RA (2026-12-29); cold open: line 0 is the "wait, WHAT?", shown as text from frame 0; every beat
/// breaks a norm, not a record; crowd_look clones; roommate-first premises (2026-12-28); one narrator voice when the
/// bible says one_voice ("Brody says,"); outlandish on screen; per-character head tags; one short version (40-45 s)
/// unless long_cut; rotating structures; varied outcomes
pub const PROMPT_VERSION: &str = "sw-15";

macro_rules! prompt {
    ($name:literal) => {
        repo_text(concat!("prompts/", $name), include_str!(concat!("../../../prompts/", $name))).trim().to_string()
    };
}

fn list(d: c::Described) -> String {
    c::names(d).join(", ")
}

/// The parenthesised meaning of a catalog description, or the text before it (keeps the prompt compact).
fn short(desc: &'static str) -> &'static str {
    if let (Some(open), Some(close)) = (desc.find('('), desc.rfind(')'))
        && desc.trim_end().ends_with(')')
    {
        return &desc[open + 1..close];
    }
    let head = desc.split(" (").next().unwrap_or(desc);
    head.strip_prefix("default: ").unwrap_or(head)
}

fn pairs(d: c::Described, skip_none: bool, meaning: fn(&'static str) -> &'static str) -> String {
    let items: Vec<String> =
        d.iter().filter(|(k, _)| !(skip_none && *k == "none")).map(|(k, v)| format!("{k} = {}", meaning(v))).collect();
    items.join("; ")
}

/// Compact vocabulary: names only, a few words where the name alone is not enough.
pub fn catalog_block() -> String {
    let full = |v| v;
    let poses: Vec<&str> = c::names(c::POSES).into_iter().filter(|p| !c::has(c::RETIRED_POSES, p)).collect();
    let voices: Vec<String> = c::VOICES.iter().map(|(k, v)| format!("{k} ({v})")).collect();
    [
        format!("sets: {}", list(c::SETS)),
        format!("poses: {}  (hold = holds the prop; phone/typing/drink need the matching prop)", poses.join(", ")),
        format!("expressions: {}", list(c::EXPRESSIONS)),
        format!("props: {}", list(c::PROPS)),
        format!("cameras: {}", pairs(c::CAMERAS, false, full)),
        format!("positions: {}; facing: camera, left, right, away", c::POSITIONS.join(", ")),
        format!("overlay kinds: {}; none. Label max 24 chars, value max 32 chars.", pairs(c::OVERLAY_KINDS, true, full)),
        format!(
            "header: optional yellow chapter title at the top of the frame, upper case, at most {} characters (2 AM, 3 DAYS \
             EARLIER, THE PANICKER, MONDAY); every shot of a chapter carries the same header",
            c::HEADER_MAX
        ),
        format!("effects: {}", pairs(c::EFFECTS, false, full)),
        format!("sfx: {}", c::SFX.join(", ")),
        format!("emotes (per character): {}; none", pairs(c::EMOTES, true, short)),
        format!(
            "tag (per character, optional): text floating above that character's head for the whole shot, at most {} \
             characters (3.2, $40, #1, 14 HRS); for rules that put a visible number on people; skip the above-head emotes \
             (exclaim, question, zzz, blah, steam, music) on a tagged character",
            c::TAG_MAX
        ),
        format!("motions (per character): {}", pairs(c::MOTIONS, false, short)),
        format!("moves (per shot, camera): {}", pairs(c::CAMERA_MOVES, false, short)),
        format!("guest voices: {}", voices.join("; ")),
        format!(
            "guest look: skin {}; hair {}; hair_color {}; top {}; bottom {}; accessory {}; build {}; colors {}; height 0.8-1.2",
            c::SKIN_TONES.join(", "),
            c::HAIR_STYLES.join(", "),
            c::HAIR_COLORS.join(", "),
            c::TOPS.join(", "),
            c::BOTTOMS.join(", "),
            c::ACCESSORIES.join(", "),
            c::BUILDS.join(", "),
            c::COLORS.join(", ")
        ),
    ]
    .join("\n")
}

pub fn bible_block(bible: &SeriesBible) -> String {
    let mut out = vec![
        format!("# SERIES BIBLE: {}", bible.name),
        format!("Premise: {}", squash(&bible.premise)),
        format!("Format: {}", squash(&bible.format)),
        "Tone:".into(),
    ];
    out.extend(bible.tone.iter().map(|t| format!("- {t}")));
    out.push("Avoid:".into());
    out.extend(bible.avoid.iter().map(|a| format!("- {a}")));
    out.push("Cast (use these ids as speakers and in shots; the narrator is \"narrator\"):".into());
    out.extend(bible.cast.iter().map(|c| format!("- {}: {}, {}", c.id, c.name, c.role)));
    out.push(format!("Default set: {}", bible.default_set));
    out.join("\n")
}

fn shot_line(ep: &Episode, i: usize) -> String {
    let s = &ep.shots[i];
    let lines: Vec<_> = s.lines.iter().map(|j| &ep.lines[*j as usize]).collect();
    let say: Vec<String> = lines.iter().map(|l| format!("{}: \"{}\"", l.speaker, l.text)).collect();
    let people: Vec<String> = s
        .characters
        .iter()
        .map(|c| {
            let mut t = format!("{} {},{},{}", c.id, c.pose, c.expression, c.position);
            if let Some(p) = c.prop.as_deref().filter(|p| !p.is_empty()) {
                t += &format!(",{p}");
            }
            if c.emote != "none" {
                t += &format!(" emote={}", c.emote);
            }
            if c.motion != "idle" {
                t += &format!(" motion={}", c.motion);
            }
            if !c.tag.is_empty() {
                t += &format!(" tag={}", c.tag);
            }
            t
        })
        .collect();
    let mut bits = vec![s.set.clone(), s.camera.clone()];
    if let Some(h) = s.header.as_deref().filter(|h| !h.is_empty()) {
        bits.push(format!("header {h}"));
    }
    if s.effect != "none" {
        bits.push(s.effect.clone());
    }
    if s.sfx != "none" {
        bits.push(format!("sfx {}", s.sfx));
    }
    if s.camera_move != "auto" {
        bits.push(format!("move {}", s.camera_move));
    }
    if s.extended {
        bits.push("EXTENDED".into());
    }
    if !s.props.is_empty() {
        bits.push(format!("props {}", s.props.join(",")));
    }
    if s.crowd {
        let of = s.crowd_look.as_deref().filter(|l| !l.is_empty()).map(|l| format!(" of {l}")).unwrap_or_default();
        bits.push(format!("crowd{of}"));
    }
    if let Some(f) = s.focus.as_deref().filter(|f| !f.is_empty()) {
        bits.push(format!("focus {f}"));
    }
    if s.overlay.kind != "none" {
        let o = &s.overlay;
        bits.push(format!("overlay {} {}={}", o.kind, o.label, o.value).replace(" =", "="));
    }
    let emphasis: Vec<&str> = lines.iter().flat_map(|l| l.emphasis.iter().map(String::as_str)).collect();
    if !emphasis.is_empty() {
        bits.push(format!("emphasis {}", emphasis.join(",")));
    }
    let people = if people.is_empty() { "(no characters)".to_string() } else { people.join(" + ") };
    format!("{}. {}\n   [{}] {people}", s.index, say.join(" / "), bits.join(" | "))
}

/// Script-like text of an episode (worked example and remake input).
pub fn render_episode(ep: &Episode) -> String {
    let guests: Vec<String> = ep
        .guests
        .iter()
        .map(|g| {
            let l = &g.look;
            format!(
                "{} ({}, voice {}, {} skin, {} {} hair, {} {}, {} {}, {}, {}, height {})",
                g.id, g.role, g.voice, l.skin, l.hair, l.hair_color, l.top, l.top_color, l.bottom, l.bottom_color,
                l.accessory, l.build, float_repr(l.height)
            )
        })
        .collect();
    let mut out = vec![
        format!("title: {}", ep.title),
        format!("rule: {}", ep.rule),
        format!("caption: {}", ep.caption),
        format!("hashtags: {}", ep.hashtags.join(" ")),
    ];
    if !ep.send_to.is_empty() {
        out.push(format!("send_to: {}", ep.send_to));
    }
    if !guests.is_empty() {
        out.push(format!("guests: {}", guests.join("; ")));
    }
    out.push(String::new());
    out.extend((0..ep.shots.len()).map(|i| shot_line(ep, i)));
    out.join("\n")
}

/// The full writer system prompt for one bible. With `one_voice` the narrated-dialogue rules (`one_voice.md`) go in just
/// before the vocabulary; without it the prompt is exactly the cast-of-voices one.
pub fn system_prompt(bible: &SeriesBible) -> Result<String> {
    const VOCAB: &str = "\n\n# VOCABULARY";
    let mut body = prompt!("system.md");
    if bible.one_voice {
        if body.matches(VOCAB).count() != 1 {
            return Err(SvpError::permanent(
                "prompts/system.md needs exactly one '# VOCABULARY' heading to put the one-voice rules before",
            ));
        }
        body = body.replace(VOCAB, &format!("\n\n{}{VOCAB}", prompt!("one_voice.md")));
    }
    let body = body.replace("{CATALOG}", &catalog_block()).replace("{EXAMPLE}", &prompt!("example.txt"));
    Ok(format!("{body}\n\n{}", bible_block(bible)))
}

pub fn ideas_system_prompt(bible: &SeriesBible) -> String {
    let body = prompt!("ideas_system.md").replace("{STRUCTURES}", &structures::menu());
    format!("{body}\n\n{}", bible_block(bible))
}

pub fn ideas_user(n: i64, avoid_rules: &[String]) -> String {
    let avoid = if avoid_rules.is_empty() {
        "(none yet)".to_string()
    } else {
        avoid_rules.iter().map(|r| format!("- {r}")).collect::<Vec<_>>().join("\n")
    };
    format!(
        "Pitch {n} new setups.\n\nSetups already used recently (do not repeat or paraphrase; every pitch needs a different \
         gag engine):\n{avoid}"
    )
}

/// The JSON schema of `draft.json`, on one line.
pub fn draft_schema() -> Result<String> {
    let schema: serde_json::Value = serde_json::from_str(&prompt!("episode_draft.schema.json"))
        .map_err(|e| SvpError::Permanent(format!("prompts/episode_draft.schema.json is not valid JSON: {e}")))?;
    Ok(crate::core::io::to_json_compact(&schema))
}

fn structure_block(st: &Structure) -> Vec<String> {
    let headers = if st.min_chapters > 0 {
        format!("Chapter headers: at least {} chapters, as the beats show.", st.min_chapters)
    } else {
        "Chapter headers: optional; use none, or at least 2 chapters if the story really has stages.".into()
    };
    vec![
        format!("# Structure: {} ({})", st.name, st.label),
        st.shape.into(),
        format!("Beats: {}", st.beats),
        headers,
        format!("Set \"structure\": \"{}\" in the draft.", st.name),
    ]
}

/// How long to write: one short version (default), or a short version plus bonus beats for a TikTok long cut.
pub fn length_rules(long_cut: bool) -> Vec<String> {
    let (lo, hi) = SHORT_WORDS;
    if !long_cut {
        return vec![format!(
            "Spoken words: {lo}-{hi} in total, so the video runs about 40-45 s; it is posted as is on TikTok, Reels and \
             Shorts. Aim for roughly {} shots. Mark no shot extended.",
            round_int(hi as f64 / 6.0)
        )];
    }
    let ((lw, hw), (le, he), (ls, hs)) = (LONG_WORDS, EXTENDED_WORDS, EXTENDED_SHOTS);
    vec![
        format!(
            "Spoken words: {lw}-{hw} over all shots, {le}-{he} of them in {ls}-{hs} extended shots, so the short version \
             keeps {lo}-{hi}."
        ),
        format!(
            "Two cuts: the SHORT version drops every shot marked extended and goes to Reels and Shorts at about 40-45 s; the \
             FULL cut (every shot) goes to TikTok at 61-75 s (TikTok pays only for videos over a minute). Write the short \
             version first, complete on its own; then add extended shots: extra beats and side gags the story does not need, \
             in the middle (never among the first 3 shots or the last 2), with nothing unmarked depending on them (no later \
             line calls back to an extended shot). Aim for roughly {} shots.",
            round_int(hw as f64 / 6.5)
        ),
    ]
}

/// What varies in an episode request.
#[derive(Default)]
pub struct Request<'a> {
    pub previous: Option<&'a Episode>,
    pub note: Option<&'a str>,
    pub recent: &'a [String],
    pub long_cut: bool,
}

pub fn episode_user(idea: &Idea, req: &Request<'_>) -> String {
    let mut parts = vec![
        "# Episode request".to_string(),
        format!("Setup: {}", idea.rule),
        format!("Logline: {}", idea.logline),
        format!("Working title (improve it if you can): {}", idea.title),
    ];
    parts.extend(length_rules(req.long_cut));
    parts.push("Line 0 is the one-sentence setup. Write the episode now.".into());
    parts.push(String::new());
    parts.extend(structure_block(structures::choose(&[], &idea.structure)));
    if !req.recent.is_empty() {
        parts.push(String::new());
        parts.push(
            "Recent episodes and their last lines (end this one differently: a different twist, and vary who wins, Brody, you, \
             or nobody):"
                .into(),
        );
        parts.extend(req.recent.iter().map(|r| format!("- {r}")));
    }
    if let Some(previous) = req.previous {
        parts.extend([
            String::new(),
            "# Remake".into(),
            "The owner rejected this earlier version and asked for a remake. Keep what works (the setup, the best jokes, the \
             cast) and fix what the note says."
                .into(),
            "Previous version:".into(),
            render_episode(previous),
        ]);
    }
    if let Some(note) = req.note.filter(|n| !n.is_empty()) {
        parts.push(String::new());
        parts.push(format!("Owner's note: {}", note.trim()));
    }
    parts.join("\n")
}
