//! Storytime data contracts. Files per episode live in the item dir (`data/items/<item_id>/`):
//!
//! - `episode.json`  [`Episode`]        script lines + shot list, validated against the catalog
//! - `voice.json`    [`VoiceTrack`]     `voice.wav` + per-line and per-word timings
//! - `scenes.json`   [`SceneManifest`]  PNG frames per shot under `scenes/`
//! - `final.mp4` + `thumb.jpg`          the FULL cut, every shot
//!
//! The posted video is one short version, about 40-45 s. With `long_cut` on, shots marked `extended` are bonus beats: the
//! full render keeps them (61-75 s, TikTok) and the short version cuts them out ([`super::package`]).
//!
//! The series bible is `config/storytime_bible.yaml` ([`SeriesBible`]). Unknown keys are errors everywhere here.

use std::collections::BTreeSet;

use indexmap::IndexMap;
use serde::Serialize;
use serde_json::Value;

use super::catalog as c;
use crate::core::num::quoted;
use crate::core::validate::{Errors, Fields, Len, Model, Range, Text, as_float, as_str};

fn known_name(value: &str, ok: bool, what: &str) -> Result<(), String> {
    if ok { Ok(()) } else { Err(format!("Value error, unknown {what} {}", quoted(value))) }
}

fn in_names(value: &str, allowed: c::Names, what: &str) -> Result<(), String> {
    known_name(value, allowed.contains(&value), what)
}

fn in_catalog(value: &str, allowed: c::Described, what: &str) -> Result<(), String> {
    known_name(value, c::has(allowed, value), what)
}

const fn up_to(max: usize) -> Text {
    Text { min: 0, max: Some(max) }
}

// -- series ---------------------------------------------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct CharacterLook {
    pub skin: String,
    pub hair: String,
    pub hair_color: String,
    pub top: String,
    pub top_color: String,
    pub bottom: String,
    pub bottom_color: String,
    pub accessory: String,
    pub build: String,
    /// relative to the default character
    pub height: f64,
    /// free note for the asset library (e.g. "greek letters on top")
    pub signature: Option<String>,
}

impl Model for CharacterLook {
    const NAME: &'static str = "CharacterLook";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            skin: f.str("skin"),
            hair: f.str("hair"),
            hair_color: f.str("hair_color"),
            top: f.str("top"),
            top_color: f.str("top_color"),
            bottom: f.str("bottom"),
            bottom_color: f.str("bottom_color"),
            accessory: f.str_or("accessory", "none"),
            build: f.str_or("build", "average"),
            height: f.float("height", Some(1.0), Range::between(0.8, 1.2)),
            signature: f.opt_text("signature", up_to(120)),
        };
        f.no_extras();
        f.done(|| out, |l| {
            in_names(&l.skin, c::SKIN_TONES, "skin tone")?;
            in_names(&l.hair, c::HAIR_STYLES, "hair style")?;
            in_names(&l.hair_color, c::HAIR_COLORS, "hair colour")?;
            in_names(&l.top, c::TOPS, "top")?;
            in_names(&l.bottom, c::BOTTOMS, "bottom")?;
            in_names(&l.accessory, c::ACCESSORIES, "accessory")?;
            in_names(&l.build, c::BUILDS, "build")?;
            in_names(&l.top_color, c::COLORS, "colour")?;
            in_names(&l.bottom_color, c::COLORS, "colour")
        })
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct CharacterSpec {
    /// used in shot lists and dialogue, e.g. "brody"
    pub id: String,
    pub name: String,
    /// one line: who they are, what's funny about them
    pub role: String,
    /// a `catalog::VOICES` key
    pub voice: String,
    pub speed: f64,
    pub look: CharacterLook,
    pub recurring: bool,
}

fn is_character_id(s: &str) -> bool {
    let mut b = s.bytes();
    (2..=24).contains(&s.len())
        && b.next().is_some_and(|c| c.is_ascii_lowercase())
        && b.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_')
}

impl Model for CharacterSpec {
    const NAME: &'static str = "CharacterSpec";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let id = f.matching("id", "^[a-z][a-z0-9_]{1,23}$", is_character_id);
        let name = f.str("name");
        let role = f.text("role", up_to(200));
        let voice = f.str("voice");
        let speed = f.float("speed", Some(1.0), Range::between(0.7, 1.4));
        let look = f.model("look");
        let recurring = f.bool_or("recurring", true);
        f.no_extras();
        f.done(
            || Self { id, name, role, voice, speed, look: look.expect("checked"), recurring },
            |s| in_catalog(&s.voice, c::VOICES, "voice"),
        )
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SeriesBible {
    /// channel / series name
    pub name: String,
    /// the world in two sentences
    pub premise: String,
    /// the episode shape
    pub format: String,
    pub narrator_voice: String,
    pub narrator_speed: f64,
    /// the narrator voices every line (speakers still drive mouths and captions)
    pub one_voice: bool,
    /// the show's own tag, first on every caption, e.g. #yourroommate
    pub series_hashtag: String,
    /// closing caption lines (share / comment prompts); empty = the episode's send-to line
    pub caption_cta: Vec<String>,
    /// do's
    pub tone: Vec<String>,
    /// don'ts
    pub avoid: Vec<String>,
    pub cast: Vec<CharacterSpec>,
    pub default_set: String,
    /// spoken words per episode
    pub max_words: i64,
}

impl Model for SeriesBible {
    const NAME: &'static str = "SeriesBible";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            name: f.str("name"),
            premise: f.str("premise"),
            format: f.str("format"),
            narrator_voice: f.str("narrator_voice"),
            narrator_speed: f.float("narrator_speed", Some(1.08), Range::between(0.7, 1.4)),
            one_voice: f.bool_or("one_voice", false),
            series_hashtag: f.str_or("series_hashtag", ""),
            caption_cta: f.strings("caption_cta", false, Len::ANY),
            tone: f.strings("tone", true, Len::ANY),
            avoid: f.strings("avoid", true, Len::ANY),
            cast: f.list("cast", true, Len { min: 1, max: None }),
            default_set: f.str_or("default_set", "dorm_room"),
            max_words: f.int("max_words", Some(230), Range::between(60.0, 400.0)),
        };
        f.no_extras();
        f.done(|| out, |b| {
            in_catalog(&b.narrator_voice, c::VOICES, "voice")?;
            in_catalog(&b.default_set, c::SETS, "set")?;
            let ids: BTreeSet<_> = b.cast.iter().map(|c| &c.id).collect();
            if ids.len() == b.cast.len() { Ok(()) } else { Err("Value error, duplicate cast ids".into()) }
        })
    }
}

// -- episode --------------------------------------------------------------------------------------------------------------

/// One spoken line. `speaker` is "narrator" or a cast/guest id. Lines play back to back in order.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Line {
    pub index: i64,
    pub speaker: String,
    pub text: String,
    /// words to pop in the captions (colour + scale)
    pub emphasis: Vec<String>,
    pub pause_after_s: f64,
}

impl Model for Line {
    const NAME: &'static str = "Line";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            index: f.int("index", None, Range::at_least(0.0)),
            speaker: f.str("speaker"),
            text: f.text("text", Text { min: 1, max: Some(240) }),
            emphasis: f.strings("emphasis", false, Len::ANY),
            pause_after_s: f.float("pause_after_s", Some(0.15), Range::between(0.0, 1.5)),
        };
        f.no_extras();
        f.done(|| out, |_| Ok(()))
    }
}

pub const FACINGS: [&str; 4] = ["camera", "left", "right", "away"];

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ShotCharacter {
    /// cast/guest id
    pub id: String,
    pub pose: String,
    pub expression: String,
    pub position: String,
    pub facing: String,
    /// held prop (pose "hold", "phone", "drink", ... use it)
    pub prop: Option<String>,
    /// sprite floating at this character's head
    pub emote: String,
    /// animation for this shot
    pub motion: String,
    /// short text floating above the head all shot (a GPA, a price); "" = none
    pub tag: String,
}

impl Model for ShotCharacter {
    const NAME: &'static str = "ShotCharacter";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            id: f.str("id"),
            pose: f.str_or("pose", "stand"),
            expression: f.str_or("expression", "neutral"),
            position: f.str_or("position", "center"),
            facing: f.literal("facing", "camera", &FACINGS),
            prop: f.opt_text("prop", Text::default()),
            emote: f.str_or("emote", "none"),
            motion: f.str_or("motion", "idle"),
            tag: f.text_or("tag", "", up_to(c::TAG_MAX)),
        };
        f.no_extras();
        f.done(|| out, |s| {
            in_catalog(&s.emote, c::EMOTES, "emote")?;
            in_catalog(&s.motion, c::MOTIONS, "motion")?;
            in_catalog(&s.pose, c::POSES, "pose")?;
            in_catalog(&s.expression, c::EXPRESSIONS, "expression")?;
            in_names(&s.position, c::POSITIONS, "position")?;
            s.prop.as_deref().map_or(Ok(()), |p| in_catalog(p, c::PROPS, "prop"))
        })
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Overlay {
    pub kind: String,
    pub label: String,
    pub value: String,
}

impl Default for Overlay {
    fn default() -> Self {
        Self { kind: "none".into(), label: String::new(), value: String::new() }
    }
}

impl Model for Overlay {
    const NAME: &'static str = "Overlay";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            kind: f.str_or("kind", "none"),
            label: f.text_or("label", "", up_to(24)),
            value: f.text_or("value", "", up_to(32)),
        };
        f.no_extras();
        f.done(|| out, |o| in_catalog(&o.kind, c::OVERLAY_KINDS, "overlay"))
    }
}

/// One visual beat, 1.5-4 s on screen, covering one or more consecutive lines (`lines` = their indexes).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Shot {
    pub index: i64,
    pub lines: Vec<i64>,
    pub set: String,
    pub camera: String,
    pub characters: Vec<ShotCharacter>,
    /// props placed in the scene (not held)
    pub props: Vec<String>,
    /// background extras (party, lecture, stadium)
    pub crowd: bool,
    /// cast/guest id: every extra wears that character's look (clones)
    pub crowd_look: Option<String>,
    /// character id or prop the camera frames (closeups)
    pub focus: Option<String>,
    pub overlay: Overlay,
    pub effect: String,
    pub sfx: String,
    /// optional end pose for the focus character (assembly cross-cuts)
    pub second_frame: Option<ShotCharacter>,
    /// yellow chapter title at the top ("MONDAY"); persists across consecutive shots with the same header
    pub header: Option<String>,
    /// slow camera move over the shot
    #[serde(rename = "move")]
    pub camera_move: String,
    /// long_cut bonus beat: in the full (TikTok) cut only
    pub extended: bool,
}

impl Model for Shot {
    const NAME: &'static str = "Shot";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            index: f.int("index", None, Range::at_least(0.0)),
            lines: f.ints("lines", true, Len { min: 1, max: None }),
            set: f.str("set"),
            camera: f.str_or("camera", "medium"),
            characters: f.list("characters", false, Len { min: 0, max: Some(4) }),
            props: f.strings("props", false, Len { min: 0, max: Some(4) }),
            crowd: f.bool_or("crowd", false),
            crowd_look: f.opt_text("crowd_look", Text::default()),
            focus: f.opt_text("focus", Text::default()),
            overlay: f.opt_model("overlay", false).unwrap_or_default(),
            effect: f.str_or("effect", "none"),
            sfx: f.str_or("sfx", "none"),
            second_frame: f.opt_model("second_frame", true),
            header: f.opt_text("header", up_to(c::HEADER_MAX)),
            camera_move: f.str_or("move", "auto"),
            extended: f.bool_or("extended", false),
        };
        f.no_extras();
        f.done(|| out, |s| {
            in_catalog(&s.set, c::SETS, "set")?;
            in_catalog(&s.camera, c::CAMERAS, "camera")?;
            in_catalog(&s.effect, c::EFFECTS, "effect")?;
            in_catalog(&s.camera_move, c::CAMERA_MOVES, "move")?;
            in_names(&s.sfx, c::SFX, "sfx")?;
            s.props.iter().try_for_each(|p| in_catalog(p, c::PROPS, "prop"))?;
            if s.camera == "prop_closeup" && s.props.is_empty() && s.characters.iter().all(|c| c.prop.is_none()) {
                return Err(format!("Value error, shot {}: prop_closeup needs a prop", s.index));
            }
            Ok(())
        })
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Episode {
    pub schema_version: String,
    pub item_id: String,
    pub series: String,
    /// post title / headline
    pub title: String,
    /// the world rule, e.g. "every time you lie, your GPA drops"
    pub rule: String,
    /// the first line people hear (line 0's text)
    pub hook: String,
    /// post caption
    pub caption: String,
    pub hashtags: Vec<String>,
    /// one-off characters for this episode
    pub guests: Vec<CharacterSpec>,
    pub lines: Vec<Line>,
    pub shots: Vec<Shot>,
    pub model: String,
    pub prompt_version: String,
    pub revision: i64,
    /// caption line "Send this to the friend who ..." ("" = old episode)
    pub send_to: String,
    /// a `writer::structures` name ("" = made before structures existed, a week)
    pub structure: String,
}

impl Model for Episode {
    const NAME: &'static str = "Episode";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            schema_version: f.literal("schema_version", "1.0", &["1.0"]),
            item_id: f.str("item_id"),
            series: f.str("series"),
            title: f.text("title", Text { min: 6, max: Some(90) }),
            rule: f.text("rule", up_to(160)),
            hook: f.text("hook", up_to(140)),
            caption: f.text("caption", up_to(1500)),
            hashtags: f.strings("hashtags", true, Len { min: 3, max: Some(8) }),
            guests: f.list("guests", false, Len { min: 0, max: Some(3) }),
            lines: f.list("lines", true, Len { min: 4, max: Some(60) }),
            shots: f.list("shots", true, Len { min: 6, max: Some(60) }),
            model: f.str_or("model", ""),
            prompt_version: f.str_or("prompt_version", ""),
            revision: f.int("revision", Some(0), Range::ANY),
            send_to: f.text_or("send_to", "", up_to(140)),
            structure: f.text_or("structure", "", up_to(40)),
        };
        f.no_extras();
        f.done(|| out, |e| {
            let bad = |msg: &str| Err(format!("Value error, {msg}"));
            if !in_order(e.lines.iter().map(|l| l.index), e.lines.len()) {
                return bad("line indexes must be 0..n-1 in order");
            }
            if !in_order(e.shots.iter().map(|s| s.index), e.shots.len()) {
                return bad("shot indexes must be 0..n-1 in order");
            }
            if !in_order(e.shots.iter().flat_map(|s| s.lines.iter().copied()), e.lines.len()) {
                return bad("shots must cover every line exactly once, in order");
            }
            if e.lines[0].text.trim() != e.hook.trim() {
                return bad("hook must be the first line's text");
            }
            Ok(())
        })
    }
}

/// True when `items` is exactly 0, 1, ... n-1.
pub(crate) fn in_order(items: impl Iterator<Item = i64>, n: usize) -> bool {
    items.eq(0..n as i64)
}

/// Problems with names the catalog can't check alone (speakers / shot characters not in cast + guests).
pub fn validate_cast(episode: &Episode, bible: &SeriesBible) -> Vec<String> {
    let known = |id: &str| bible.cast.iter().chain(&episode.guests).any(|c| c.id == id);
    let mut problems: Vec<String> = episode
        .lines
        .iter()
        .filter(|l| l.speaker != "narrator" && !known(&l.speaker))
        .map(|l| format!("line {}: unknown speaker {}", l.index, quoted(&l.speaker)))
        .collect();
    for s in &episode.shots {
        for ch in s.characters.iter().chain(&s.second_frame).filter(|ch| !known(&ch.id)) {
            problems.push(format!("shot {}: unknown character {}", s.index, quoted(&ch.id)));
        }
        if let Some(f) = s.focus.as_deref().filter(|f| !f.is_empty() && !known(f) && !c::has(c::PROPS, f)) {
            problems.push(format!("shot {}: focus {} is neither a character nor a prop", s.index, quoted(f)));
        }
        if let Some(l) = s.crowd_look.as_deref().filter(|l| !l.is_empty() && !known(l)) {
            problems.push(format!("shot {}: crowd_look {} is not a character", s.index, quoted(l)));
        }
    }
    problems
}

// -- voice ----------------------------------------------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct WordTime {
    pub word: String,
    pub start_s: f64,
    pub end_s: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct LineTime {
    pub index: i64,
    pub speaker: String,
    pub start_s: f64,
    pub end_s: f64,
    pub words: Vec<WordTime>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct VoiceTrack {
    /// relative to the item dir
    pub audio: String,
    pub duration_s: f64,
    pub lines: Vec<LineTime>,
}

impl VoiceTrack {
    pub fn line(&self, index: i64) -> Option<&LineTime> {
        self.lines.iter().rfind(|l| l.index == index)
    }
}

impl Model for WordTime {
    const NAME: &'static str = "WordTime";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            word: f.str("word"),
            start_s: f.float("start_s", None, Range::ANY),
            end_s: f.float("end_s", None, Range::ANY),
        };
        f.no_extras();
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for LineTime {
    const NAME: &'static str = "LineTime";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            index: f.int("index", None, Range::ANY),
            speaker: f.str("speaker"),
            start_s: f.float("start_s", None, Range::ANY),
            end_s: f.float("end_s", None, Range::ANY),
            words: f.list("words", true, Len::ANY),
        };
        f.no_extras();
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for VoiceTrack {
    const NAME: &'static str = "VoiceTrack";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            audio: f.str_or("audio", "voice.wav"),
            duration_s: f.float("duration_s", None, Range::ANY),
            lines: f.list("lines", true, Len::ANY),
        };
        f.no_extras();
        f.done(|| out, |_| Ok(()))
    }
}

// -- scenes ---------------------------------------------------------------------------------------------------------------

/// Where a character's head sits in the shot's frame at rest, normalised to the frame (0..1, origin top-left).
/// `r` = head radius as a fraction of the frame WIDTH. Emote sprites are placed from it.
#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct HeadAnchor {
    pub x: f64,
    pub y: f64,
    pub r: f64,
}

impl Model for HeadAnchor {
    const NAME: &'static str = "HeadAnchor";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            x: f.float("x", None, Range::ANY),
            y: f.float("y", None, Range::ANY),
            r: f.float("r", None, Range { gt: Some(0.0), ..Range::ANY }),
        };
        f.no_extras();
        f.done(|| out, |_| Ok(()))
    }
}

#[derive(Debug, Clone, PartialEq, Default, Serialize)]
pub struct ShotFrames {
    pub index: i64,
    /// one or two paths relative to the item dir, e.g. "scenes/shot_03_a.png"
    pub frames: Vec<String>,
    /// talk/blink variants of frames[0] (same camera and layout, only mouths/eyes differ), relative paths. Keys:
    /// `<char_id>:half`, `<char_id>:open` for every character in the shot who speaks one of its lines, and `blink`.
    /// Missing keys = that state isn't animated (assembly falls back to frames[0]).
    pub variants: IndexMap<String, String>,
    /// animated mode: printf pattern relative to the item dir (`scenes/shot_03/f_%04d.png`), numbered from 0; frame k is
    /// shown at shot_start + k / sequence_fps. frame_count covers the whole shot window.
    pub sequence: Option<String>,
    pub sequence_fps: Option<i64>,
    pub frame_count: Option<i64>,
    /// character id -> head position (emote placement)
    pub anchors: IndexMap<String, HeadAnchor>,
}

impl Model for ShotFrames {
    const NAME: &'static str = "ShotFrames";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            index: f.int("index", None, Range::ANY),
            frames: f.strings("frames", true, Len { min: 1, max: Some(2) }),
            variants: f.map("variants", |v, loc, e| as_str(v).map_err(|m| e.push((loc.into(), m))).ok()),
            sequence: f.opt_text("sequence", Text::default()),
            sequence_fps: f.opt_int("sequence_fps", Range::between(6.0, 60.0)),
            frame_count: f.opt_int("frame_count", Range::at_least(1.0)),
            anchors: f.map("anchors", HeadAnchor::parse),
        };
        f.no_extras();
        f.done(|| out, |s| {
            if s.sequence.is_some() && (s.sequence_fps.is_none() || s.frame_count.is_none()) {
                return Err("Value error, sequence needs sequence_fps and frame_count".into());
            }
            for key in s.variants.keys() {
                let (who, state) = key.split_once(':').unwrap_or((key, ""));
                if key != "blink" && (who.is_empty() || !c::MOUTH_STATES.contains(&state)) {
                    return Err(format!("Value error, bad variant key {} (want 'blink' or '<char_id>:half|open')", quoted(key)));
                }
            }
            Ok(())
        })
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SceneManifest {
    pub width: i64,
    pub height: i64,
    /// e.g. "blender 5.x eevee"
    pub renderer: String,
    /// "stills" = frames + talk/blink variants (assembly flips them); "animated" = every shot also has an image sequence
    /// with mouths, blinks, head motion and sway baked in (frames[0] stays its first frame, for thumbnails).
    pub mode: String,
    pub shots: Vec<ShotFrames>,
}

impl Model for SceneManifest {
    const NAME: &'static str = "SceneManifest";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            width: f.int("width", Some(1080), Range::ANY),
            height: f.int("height", Some(1920), Range::ANY),
            renderer: f.str_or("renderer", ""),
            mode: f.literal("mode", "stills", &["stills", "animated"]),
            shots: f.list("shots", true, Len::ANY),
        };
        f.no_extras();
        f.done(|| out, |_| Ok(()))
    }
}

/// `anchors.json` as Blender writes it: `{shot_index: {char_id: {x, y, r}}}`.
pub type AnchorsFile = IndexMap<String, IndexMap<String, HeadAnchor>>;

/// Read `anchors.json`; `None` when it does not have that shape.
pub fn parse_anchors(value: &Value) -> Option<AnchorsFile> {
    let head = |v: &Value| {
        let get = |k: &str| as_float(v.get(k)?).ok();
        Some(HeadAnchor { x: get("x")?, y: get("y")?, r: get("r").filter(|r| *r > 0.0)? })
    };
    value
        .as_object()?
        .iter()
        .map(|(shot, chars)| {
            let heads = chars.as_object()?.iter().map(|(id, v)| Some((id.clone(), head(v)?))).collect::<Option<_>>()?;
            Some((shot.clone(), heads))
        })
        .collect()
}
