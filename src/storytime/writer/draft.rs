//! The loose draft the writer fills in, its deterministic normalisation, and full validation.
//!
//! The draft is flatter than [`Episode`]: no indexes, no schema fields, empty string instead of null, the guest look
//! inlined. [`to_episode`] fills what code can fill; [`find_problems`] lists only what would break the render or the data
//! (it blocks); [`style_notes`] gives advice that never blocks.

use std::collections::BTreeSet;
use std::sync::LazyLock;

use regex::Regex;
use serde_json::Value;

use super::structures;
use crate::core::num::{char_len, first_chars, int_list, quoted, round_int, squash, str_list};
use crate::core::validate::{Errors, Fields, Len, Model, Range, parse_model};
use crate::storytime::catalog as c;
use crate::storytime::models::{
    CharacterLook, CharacterSpec, Episode, FACINGS, Line, Overlay, SeriesBible, Shot, ShotCharacter, in_order, validate_cast,
};

const DEFAULT_HASHTAGS: [&str; 4] = ["#storytime", "#college", "#comedy", "#animation"];
/// Kokoro at the narrator speed, pauses excluded (a rough planning figure)
const WORDS_PER_S: f64 = 2.7;
/// one shot longer than this is a talking slideshow, not a new beat
const SHOT_MAX_S: f64 = 7.0;
/// the format wants ultra-short flat lines (2-8 words); over this gets a note
const LINE_MAX_WORDS: usize = 14;
/// floor = half the ceiling
const MIN_WORD_SHARE: f64 = 0.5;
// The posted video is the short version: every shot not marked extended, about 40-45 s (owner 2026-12-27: one short
// version everywhere). Measured: 117 words ran 47.9 s, 120 ran 43.3 s. With long_cut on, the shots marked extended are
// bonus beats that make a 61-75 s TikTok cut (Creator Rewards pays only over a minute).
/// spoken words of the posted short version -> about 40-45 s
pub const SHORT_WORDS: (usize, usize) = (100, 115);
/// long_cut only: every shot -> 61-75 s
pub const LONG_WORDS: (usize, usize) = (175, 190);
/// long_cut only: bonus-beat shots per episode (advice)
pub const EXTENDED_SHOTS: (usize, usize) = (3, 10);
/// long_cut only: spoken words inside the extended shots together
pub const EXTENDED_WORDS: (usize, usize) = (55, 80);
/// extended shots are never among the first 3 (the hook) or the last 2 (the payoff)
const EXTENDED_HEAD: i64 = 3;
const EXTENDED_TAIL: i64 = 2;
const SEND_TO_PREFIX: &str = "Send this to the friend who";

/// Unknown name -> the catalog name it means.
type Synonyms = c::Described;

#[derive(Debug, Clone)]
pub struct DraftLine {
    pub speaker: String,
    pub text: String,
    pub emphasis: Vec<String>,
    pub pause_after_s: f64,
}

#[derive(Debug, Clone)]
pub struct DraftChar {
    pub id: String,
    pub pose: String,
    pub expression: String,
    pub position: String,
    pub facing: String,
    pub prop: String,
    pub emote: String,
    pub motion: String,
    pub tag: String,
}

#[derive(Debug, Clone)]
pub struct DraftShot {
    pub lines: Vec<i64>,
    pub set: String,
    pub camera: String,
    pub characters: Vec<DraftChar>,
    pub props: Vec<String>,
    pub crowd: bool,
    pub crowd_look: String,
    pub focus: String,
    pub header: String,
    pub overlay_kind: String,
    pub overlay_label: String,
    pub overlay_value: String,
    pub effect: String,
    pub sfx: String,
    pub camera_move: String,
    pub extended: bool,
}

#[derive(Debug, Clone)]
pub struct DraftGuest {
    pub id: String,
    pub name: String,
    pub role: String,
    pub voice: String,
    pub skin: String,
    pub hair: String,
    pub hair_color: String,
    pub top: String,
    pub top_color: String,
    pub bottom: String,
    pub bottom_color: String,
    pub accessory: String,
    pub build: String,
    pub height: f64,
    /// e.g. "greek letters on the tank top" (a cast lookalike)
    pub signature: String,
}

/// `draft.json`. Unknown keys are ignored. Its JSON schema (shown in the brief) is `prompts/episode_draft.schema.json`.
#[derive(Debug, Clone)]
pub struct EpisodeDraft {
    pub title: String,
    pub rule: String,
    pub caption: String,
    pub hashtags: Vec<String>,
    pub guests: Vec<DraftGuest>,
    pub lines: Vec<DraftLine>,
    pub shots: Vec<DraftShot>,
    pub send_to_friend_who: String,
    pub structure: String,
}

impl Model for DraftLine {
    const NAME: &'static str = "DraftLine";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            speaker: f.str("speaker"),
            text: f.str("text"),
            emphasis: f.strings("emphasis", false, Len::ANY),
            pause_after_s: f.float("pause_after_s", Some(0.15), Range::ANY),
        };
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for DraftChar {
    const NAME: &'static str = "DraftChar";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            id: f.str("id"),
            pose: f.str_or("pose", "stand"),
            expression: f.str_or("expression", "neutral"),
            position: f.str_or("position", "center"),
            facing: f.str_or("facing", "camera"),
            prop: f.str_or("prop", ""),
            emote: f.str_or("emote", "none"),
            motion: f.str_or("motion", "idle"),
            tag: f.str_or("tag", ""),
        };
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for DraftShot {
    const NAME: &'static str = "DraftShot";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            lines: f.ints("lines", true, Len::ANY),
            set: f.str("set"),
            camera: f.str_or("camera", "medium"),
            characters: f.list("characters", false, Len::ANY),
            props: f.strings("props", false, Len::ANY),
            crowd: f.bool_or("crowd", false),
            crowd_look: f.str_or("crowd_look", ""),
            focus: f.str_or("focus", ""),
            header: f.str_or("header", ""),
            overlay_kind: f.str_or("overlay_kind", "none"),
            overlay_label: f.str_or("overlay_label", ""),
            overlay_value: f.str_or("overlay_value", ""),
            effect: f.str_or("effect", "none"),
            sfx: f.str_or("sfx", "none"),
            camera_move: f.str_or("move", "auto"),
            extended: f.bool_or("extended", false),
        };
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for DraftGuest {
    const NAME: &'static str = "DraftGuest";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            id: f.str("id"),
            name: f.str("name"),
            role: f.str("role"),
            voice: f.str("voice"),
            skin: f.str("skin"),
            hair: f.str("hair"),
            hair_color: f.str("hair_color"),
            top: f.str("top"),
            top_color: f.str("top_color"),
            bottom: f.str("bottom"),
            bottom_color: f.str("bottom_color"),
            accessory: f.str_or("accessory", "none"),
            build: f.str_or("build", "average"),
            height: f.float("height", Some(1.0), Range::ANY),
            signature: f.str_or("signature", ""),
        };
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for EpisodeDraft {
    const NAME: &'static str = "EpisodeDraft";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            title: f.str("title"),
            rule: f.str("rule"),
            caption: f.str("caption"),
            hashtags: f.strings("hashtags", true, Len::ANY),
            guests: f.list("guests", false, Len::ANY),
            lines: f.list("lines", true, Len::ANY),
            shots: f.list("shots", true, Len::ANY),
            send_to_friend_who: f.str_or("send_to_friend_who", ""),
            structure: f.str_or("structure", ""),
        };
        f.done(|| out, |_| Ok(()))
    }
}

// -- normalisation (free fixes so they never cost a repair) ---------------------------------------------------------------

/// The finished caption line, or "" when the writer left it empty. Accepts the bare ending ("is locking in again") or the
/// whole sentence.
pub fn normalize_send_to(text: &str) -> String {
    let text = squash(text);
    let mut t = text.trim_matches('"');
    for lead in ["send this to the friend who", "send this to the friend", "the friend who", "who "] {
        if t.get(..lead.len()).is_some_and(|head| head.eq_ignore_ascii_case(lead)) {
            t = t[lead.len()..].trim();
        }
    }
    let t = t.trim_end_matches([' ', '.', '!']);
    if t.is_empty() { String::new() } else { clip(&format!("{SEND_TO_PREFIX} {t}."), 140) }
}

/// At most `limit` characters, cut at a word.
pub fn clip(text: &str, limit: usize) -> String {
    let text = squash(text);
    if char_len(&text) <= limit {
        return text;
    }
    let head = first_chars(&text, limit - 1);
    let cut = head.rsplit_once(' ').map_or(head, |(a, _)| a).trim_end_matches([' ', ',', ';', ':', '-']);
    if cut.is_empty() { head } else { cut }.to_string()
}

/// `#[A-Za-z0-9_]+`, deduped, at most 8; padded to 3 from the defaults so a thin list never costs a repair.
pub fn normalize_hashtags(tags: &[String]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let has = |out: &[String], tag: &str| out.iter().any(|o| o.eq_ignore_ascii_case(tag));
    for t in tags {
        let body: String = t.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '_').collect();
        let tag = format!("#{body}");
        if !body.is_empty() && !has(&out, &tag) {
            out.push(tag);
        }
    }
    for d in DEFAULT_HASHTAGS {
        if out.len() >= 3 {
            break;
        }
        if !has(&out, d) {
            out.push(d.into());
        }
    }
    out.truncate(8);
    out
}

/// Chapter title: whitespace collapsed, upper case, clipped to `HEADER_MAX`, empty -> None.
pub fn normalize_header(text: &str) -> Option<String> {
    let t = clip(text, c::HEADER_MAX).to_uppercase();
    let t = t.trim_matches([' ', ',', ';', ':', '-', '.']);
    (!t.is_empty()).then(|| t.to_string())
}

const EMOTE_SYN: Synonyms = &[
    ("heart", "hearts"),
    ("love", "hearts"),
    ("crush", "hearts"),
    ("sparkle", "sparkles"),
    ("sparkly", "sparkles"),
    ("shine", "sparkles"),
    ("smug", "sparkles"),
    ("sleep", "zzz"),
    ("sleeping", "zzz"),
    ("asleep", "zzz"),
    ("snore", "zzz"),
    ("z", "zzz"),
    ("zz", "zzz"),
    ("cry", "tears"),
    ("crying", "tears"),
    ("tear", "tears"),
    ("sad", "tears"),
    ("sweating", "sweat"),
    ("sweatdrop", "sweat"),
    ("nervous", "sweat"),
    ("angry", "anger"),
    ("mad", "anger"),
    ("furious", "anger"),
    ("confused", "question"),
    ("huh", "question"),
    ("question_mark", "question"),
    ("surprise", "exclaim"),
    ("surprised", "exclaim"),
    ("exclamation", "exclaim"),
    ("shock", "exclaim"),
    ("puff", "steam"),
    ("puffs", "steam"),
    ("fume", "steam"),
    ("fuming", "steam"),
    ("note", "music"),
    ("notes", "music"),
    ("music_notes", "music"),
    ("humming", "music"),
    ("dollar", "money"),
    ("dollars", "money"),
    ("cash", "money"),
    ("rich", "money"),
    ("bubble", "blah"),
    ("bubbles", "blah"),
    ("blah_blah", "blah"),
    ("talking", "blah"),
    ("nothing", "none"),
    ("null", "none"),
];
const MOTION_SYN: Synonyms = &[
    ("idle_breathe", "idle"),
    ("none", "idle"),
    ("stand", "idle"),
    ("nodding", "nod"),
    ("yes", "nod"),
    ("shake", "shake_head"),
    ("no", "shake_head"),
    ("headshake", "shake_head"),
    ("head_shake", "shake_head"),
    ("shaking_head", "shake_head"),
    ("tilted", "tilt"),
    ("head_tilt", "tilt"),
    ("bouncing", "bounce"),
    ("excited", "bounce"),
    ("sad", "slump"),
    ("slumped", "slump"),
    ("droop", "slump"),
    ("shiver", "tremble"),
    ("shake_scared", "tremble"),
    ("trembling", "tremble"),
    ("shaking", "tremble"),
    ("look", "look_around"),
    ("looking_around", "look_around"),
    ("search", "look_around"),
    ("lean", "lean_in"),
    ("lean_forward", "lean_in"),
    ("gesturing", "gesture"),
    ("gestures", "gesture"),
    ("talk", "gesture"),
];
const MOVE_SYN: Synonyms = &[
    ("push", "push_in"),
    ("pushin", "push_in"),
    ("zoom_in", "push_in"),
    ("zoom", "push_in"),
    ("dolly_in", "push_in"),
    ("pull", "pull_out"),
    ("pullout", "pull_out"),
    ("zoom_out", "pull_out"),
    ("dolly_out", "pull_out"),
    ("left", "pan_left"),
    ("pan", "pan_right"),
    ("right", "pan_right"),
    ("up", "drift_up"),
    ("tilt_up", "drift_up"),
    ("static", "none"),
    ("locked", "none"),
    ("still", "none"),
    ("off", "none"),
    ("default", "auto"),
    ("", "auto"),
];

/// A catalog value, or its closest synonym, or `default`; a fix is noted but never costs a repair.
fn pick(value: &str, valid: c::Described, syn: Synonyms, default: &str, what: &str, notes: &mut Vec<String>) -> String {
    static SEPARATORS: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[\s\-]+").unwrap());
    let v = SEPARATORS.replace_all(&value.trim().to_lowercase(), "_").into_owned();
    if c::has(valid, &v) {
        return v;
    }
    let out = c::describe(syn, &v).unwrap_or(default);
    notes.push(format!("{what} {} is not in the catalog; used {}", quoted(value), quoted(out)));
    out.to_string()
}

/// The draft's pose, with a retired one swapped for its replacement (noted).
fn pose(pose: &str, notes: &mut Vec<String>) -> String {
    let p = pose.trim();
    let Some(new) = c::describe(c::RETIRED_POSES, p) else { return p.to_string() };
    notes.push(format!("pose {} is retired; used {}", quoted(p), quoted(new)));
    new.to_string()
}

fn non_empty(s: &str) -> Option<String> {
    let t = s.trim();
    (!t.is_empty()).then(|| t.to_string())
}

fn character(ch: &DraftChar, notes: &mut Vec<String>) -> ShotCharacter {
    let emote = pick(&ch.emote, c::EMOTES, EMOTE_SYN, "none", "emote", notes);
    let motion = pick(&ch.motion, c::MOTIONS, MOTION_SYN, "idle", "motion", notes);
    ShotCharacter {
        id: ch.id.trim().into(),
        pose: pose(&ch.pose, notes),
        expression: ch.expression.trim().into(),
        position: non_empty(&ch.position).unwrap_or_else(|| "center".into()),
        facing: if FACINGS.contains(&ch.facing.as_str()) { ch.facing.clone() } else { "camera".into() },
        prop: non_empty(&ch.prop),
        emote,
        motion,
        tag: clip(&ch.tag, c::TAG_MAX),
    }
}

/// The episode a draft describes: indexes filled, hook = line 0, text trimmed. NOT validated yet ([`find_problems`]).
pub fn to_episode(
    draft: &EpisodeDraft, item_id: &str, bible: &SeriesBible, model: &str, prompt_version: &str, revision: i64,
    notes: &mut Vec<String>,
) -> Episode {
    let lines: Vec<Line> = draft
        .lines
        .iter()
        .zip(0..)
        .map(|(ln, index)| {
            let speaker = ln.speaker.trim();
            let text = ln.text.to_lowercase();
            Line {
                index,
                speaker: if speaker.eq_ignore_ascii_case("narrator") { "narrator".into() } else { speaker.into() },
                text: squash(&ln.text),
                emphasis: ln
                    .emphasis
                    .iter()
                    .filter(|w| !w.is_empty() && text.contains(&w.to_lowercase()))
                    .take(3)
                    .cloned()
                    .collect(),
                pause_after_s: ln.pause_after_s.clamp(0.0, 1.5),
            }
        })
        .collect();
    let shots = draft
        .shots
        .iter()
        .zip(0..)
        .map(|(s, index)| Shot {
            index,
            lines: s.lines.clone(),
            set: s.set.trim().into(),
            camera: s.camera.trim().into(),
            characters: s.characters.iter().map(|ch| character(ch, notes)).collect(),
            props: s.props.iter().map(|p| p.trim().into()).collect(),
            crowd: s.crowd || !s.crowd_look.trim().is_empty(),
            crowd_look: non_empty(&s.crowd_look),
            focus: non_empty(&s.focus),
            overlay: Overlay {
                kind: non_empty(&s.overlay_kind).unwrap_or_else(|| "none".into()),
                label: first_chars(&s.overlay_label, 24).into(),
                value: first_chars(&s.overlay_value, 32).into(),
            },
            effect: s.effect.trim().into(),
            sfx: s.sfx.trim().into(),
            second_frame: None,
            header: normalize_header(&s.header),
            camera_move: pick(&s.camera_move, c::CAMERA_MOVES, MOVE_SYN, "auto", "move", notes),
            extended: s.extended,
        })
        .collect();
    let guests = draft
        .guests
        .iter()
        .map(|g| CharacterSpec {
            id: g.id.trim().into(),
            name: g.name.clone(),
            role: clip(&g.role, 200),
            voice: g.voice.clone(),
            speed: 1.0,
            look: CharacterLook {
                skin: g.skin.clone(),
                hair: g.hair.clone(),
                hair_color: g.hair_color.clone(),
                top: g.top.clone(),
                top_color: g.top_color.clone(),
                bottom: g.bottom.clone(),
                bottom_color: g.bottom_color.clone(),
                accessory: g.accessory.clone(),
                build: g.build.clone(),
                height: g.height.clamp(0.8, 1.2),
                signature: non_empty(first_chars(g.signature.trim(), 120)),
            },
            recurring: false,
        })
        .collect();
    Episode {
        schema_version: "1.0".into(),
        item_id: item_id.into(),
        series: bible.name.clone(),
        title: clip(&draft.title, 90),
        rule: clip(&draft.rule, 160),
        hook: lines.first().map(|l| l.text.clone()).unwrap_or_default(),
        caption: clip(&draft.caption, 1500),
        hashtags: normalize_hashtags(&draft.hashtags),
        guests,
        lines,
        shots,
        model: model.into(),
        prompt_version: prompt_version.into(),
        revision,
        send_to: normalize_send_to(&draft.send_to_friend_who),
        structure: structures::normalize(&draft.structure),
    }
}

/// Soft check: emote density should sit around a third of the shots.
pub fn emote_notes(episode: &Episode) -> Vec<String> {
    let n = episode.shots.len();
    let with = episode.shots.iter().filter(|s| s.characters.iter().any(|c| c.emote != "none")).count();
    match with {
        _ if n == 0 => vec![],
        0 => vec!["no shot has an emote; aim for about a third of the shots".into()],
        _ if with as f64 / n as f64 > 0.6 => vec![format!("{with}/{n} shots have emotes; aim for about a third")],
        _ => vec![],
    }
}

// -- validation -----------------------------------------------------------------------------------------------------------

fn words(line: &Line) -> usize {
    line.text.split_whitespace().count()
}

pub fn word_count(lines: &[Line]) -> usize {
    lines.iter().map(words).sum()
}

/// (min, max) spoken words.
pub fn word_limits(bible: &SeriesBible) -> (usize, usize) {
    (round_int(bible.max_words as f64 * MIN_WORD_SHARE) as usize, bible.max_words as usize)
}

fn coverage_problems(raw: &Episode) -> Vec<String> {
    let n = raw.lines.len() as i64;
    let seen: Vec<i64> = raw.shots.iter().flat_map(|s| s.lines.iter().copied()).collect();
    let unique = |keep: &dyn Fn(i64) -> bool| -> Vec<i64> {
        seen.iter().copied().filter(|i| keep(*i)).collect::<BTreeSet<_>>().into_iter().collect()
    };
    let mut problems = Vec::new();
    let out_of_range = unique(&|i| i < 0 || i >= n);
    if !out_of_range.is_empty() {
        problems.push(format!(
            "shots reference line indexes that do not exist: {} (lines are 0..{})", int_list(&out_of_range), n - 1
        ));
    }
    let uncovered: Vec<i64> = (0..n).filter(|i| !seen.contains(i)).collect();
    if !uncovered.is_empty() {
        problems.push(format!("lines not covered by any shot: {}; every line must be in exactly one shot", int_list(&uncovered)));
    }
    let dupes = unique(&|i| seen.iter().filter(|x| **x == i).count() > 1);
    if !dupes.is_empty() {
        problems.push(format!("lines covered by more than one shot: {}", int_list(&dupes)));
    }
    if problems.is_empty() && !in_order(seen.iter().copied(), n as usize) {
        problems.push("shots must cover the lines in order (shot 0 starts at line 0, each next shot continues)".into());
    }
    problems
}

/// Advice: headers in one run each, and as many chapters as the structure's beats use.
fn chapter_notes(raw: &Episode) -> Vec<String> {
    let mut notes = Vec::new();
    let mut seen: Vec<&str> = Vec::new();
    let mut prev: Option<&str> = None;
    for s in &raw.shots {
        let h = s.header.as_deref();
        if let Some(h) = h {
            if !seen.contains(&h) {
                seen.push(h);
            } else if prev != Some(h) {
                notes.push(format!("shot {}: chapter header {} comes back after other shots", s.index, quoted(h)));
            }
        }
        prev = h;
    }
    if raw.structure.is_empty() {
        notes.push("the draft names no structure (set the one the brief gives, so rotation can count it)".into());
        return notes;
    }
    match structures::get(&raw.structure) {
        None => notes.push(format!(
            "structure {} is not in the menu {} (fine for an experiment; add it to structures.rs to rotate it)",
            quoted(&raw.structure),
            str_list(&structures::names())
        )),
        Some(st) if seen.len() < st.min_chapters => notes.push(format!(
            "{} chapter header(s); the {} structure usually has {} or more", seen.len(), st.name, st.min_chapters
        )),
        _ => {}
    }
    notes
}

/// Hard checks only: what would break the render or the data model. The episode, or every problem.
///
/// Style advice (length, pacing, chapters, extended shots, the send-to line) is in [`style_notes`] and never blocks.
pub fn find_problems(raw: &Episode, bible: &SeriesBible) -> Result<Episode, Vec<String>> {
    if raw.lines.is_empty() || raw.shots.is_empty() {
        return Err(vec!["the draft needs lines and shots".into()]);
    }
    let mut problems = coverage_problems(raw);
    problems.extend(focus_problems(raw));
    if raw.guests.len() > 3 {
        problems.push(format!("{} guests, at most 3", raw.guests.len()));
    }
    for ln in &raw.lines {
        let n = char_len(&ln.text);
        if n > 240 {
            problems.push(format!("line {}: {n} characters, at most 240; shorten or split it", ln.index));
        }
    }
    let n = char_len(&raw.hook);
    if n > 140 {
        problems.push(format!("hook (line 0) is {n} characters, at most 140; the first line must be a quick read"));
    }
    match parse_model::<Episode>(&serde_json::to_value(raw).expect("plain data serializes")) {
        Ok(episode) => {
            problems.extend(validate_cast(&episode, bible));
            if problems.is_empty() { Ok(episode) } else { Err(problems) }
        }
        Err(found) => {
            // coverage, hook and length are already reported above in plainer words
            let said = ["cover every line", "hook must", "should have at most 240", "should have at most 140", "at most 3 items"];
            problems.extend(
                found.into_iter().map(|p| p.replacen("Value error, ", "", 1)).filter(|p| !said.iter().any(|k| p.contains(k))),
            );
            // names too, so one pass can fix names and catalog slips together
            problems.extend(cast_problems(raw, bible));
            Err(problems)
        }
    }
}

/// Advice that never blocks: worth fixing before a render, fine to ignore for an experiment.
pub fn style_notes(raw: &Episode, bible: &SeriesBible) -> Vec<String> {
    let mut notes = Vec::new();
    let (lo, hi) = word_limits(bible);
    let total = word_count(&raw.lines);
    if total > hi {
        notes.push(format!("long: {total} spoken words (the usual ceiling is {hi})"));
    } else if total < lo {
        notes.push(format!("short: {total} spoken words (the usual floor is {lo})"));
    }
    for s in &raw.shots {
        let secs = shot_words(raw, s) as f64 / WORDS_PER_S;
        if secs > SHOT_MAX_S {
            notes.push(format!("shot {} holds about {secs:.0} s of speech; a new shot every 2-4 s keeps pace", s.index));
        }
    }
    let long: Vec<i64> = raw.lines.iter().filter(|l| words(l) > LINE_MAX_WORDS).map(|l| l.index).collect();
    if !long.is_empty() {
        notes.push(format!(
            "lines over {LINE_MAX_WORDS} words: {}; short lines that land on the last word read better", int_list(&long)
        ));
    }
    let people: Vec<&Shot> = raw.shots.iter().filter(|s| s.camera != "prop_closeup").collect();
    let empty: Vec<i64> = people.iter().filter(|s| s.characters.is_empty() && !s.crowd).map(|s| s.index).collect();
    if empty.len() > (people.len() / 4).max(2) {
        notes.push(format!(
            "{} shots have nobody on screen ({}); empty sets read as a slideshow", empty.len(), int_list(&empty)
        ));
    }
    notes.extend(chapter_notes(raw));
    notes.extend(cut_notes(raw));
    notes
}

/// Spoken words in a shot (line indexes that do not exist are skipped).
fn shot_words(raw: &Episode, shot: &Shot) -> usize {
    shot.lines.iter().filter_map(|i| raw.lines.get(usize::try_from(*i).ok()?)).map(words).sum()
}

/// Two-cut advice: the extended shots sit in the middle and leave a short cut of about 40-45 s; plus the
/// send-to-a-friend line.
fn cut_notes(raw: &Episode) -> Vec<String> {
    let mut notes = Vec::new();
    let n = raw.shots.len() as i64;
    let ext: Vec<&Shot> = raw.shots.iter().filter(|s| s.extended).collect();
    let edge: Vec<i64> = ext.iter().map(|s| s.index).filter(|i| *i < EXTENDED_HEAD || *i >= n - EXTENDED_TAIL).collect();
    if !edge.is_empty() {
        notes.push(format!("extended shots {} sit in the hook or the payoff, so the short cut loses them", int_list(&edge)));
    }
    let main = word_count(&raw.lines) as i64 - ext.iter().map(|s| shot_words(raw, s) as i64).sum::<i64>();
    let (lo, hi) = SHORT_WORDS;
    if main < lo as i64 || main > hi as i64 {
        notes.push(format!(
            "the short version (without extended shots) has {main} spoken words; about {lo}-{hi} makes it 40-45 s"
        ));
    }
    if raw.send_to.is_empty() {
        notes.push("send_to_friend_who is empty, so caption.txt has no send-to-a-friend line".into());
    }
    notes
}

/// A closeup must show who it is about, or the camera frames nothing.
fn focus_problems(raw: &Episode) -> Vec<String> {
    let mut out = Vec::new();
    for s in raw.shots.iter().filter(|s| s.camera == "closeup" || s.camera == "extreme_closeup") {
        let Some(focus) = &s.focus else { continue };
        if !s.props.contains(focus) && !s.characters.iter().any(|c| c.id == *focus) {
            let f = quoted(focus);
            out.push(format!(
                "shot {}: {} on {f} but {f} is not in the shot's characters; add them with a pose and expression",
                s.index, s.camera
            ));
        }
    }
    out
}

fn cast_problems(raw: &Episode, bible: &SeriesBible) -> Vec<String> {
    let known = |id: &str| bible.cast.iter().chain(&raw.guests).any(|c| c.id == id);
    let speakers = raw
        .lines
        .iter()
        .filter(|l| l.speaker != "narrator" && !known(&l.speaker))
        .map(|l| format!("line {}: unknown speaker {}", l.index, quoted(&l.speaker)));
    let characters = raw.shots.iter().flat_map(|s| {
        s.characters.iter().filter(|c| !known(&c.id)).map(|c| format!("shot {}: unknown character {}", s.index, quoted(&c.id)))
    });
    speakers.chain(characters).collect()
}
