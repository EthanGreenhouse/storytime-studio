//! Pure timeline math: shots, captions, SFX cues -> `story_spec.json` for the Remotion `StoryShort` composition.
//!
//! Time base: seconds on the voice track (`voice.wav` starts with a short lead-in of silence, so shot 0 begins at 0). A
//! shot is on screen from the start of its first line to the start of the next shot's first line; the last shot runs to the
//! end of the voice plus [`TAIL_S`].

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use indexmap::IndexMap;
use regex::Regex;
use serde::Serialize;

use super::sfx_gen::{sfx_dir, sfx_path};
use crate::core::config::StorytimeSettings;
use crate::core::error::{Result, SvpError};
use crate::core::num::{int_list, quoted, round_int, round_to, str_list};
use crate::core::paths::{repo_root, resolved_str};
use crate::core::pyrandom::Random;
use crate::storytime::models::{Episode, HeadAnchor, SceneManifest, Shot, ShotFrames, VoiceTrack};

pub const TAIL_S: f64 = 0.6;
/// a caption stays this long past its last word
const WORD_HOLD_S: f64 = 0.12;
/// a caption holds until the next one starts when the gap is at most this
const MAX_JOIN_GAP_S: f64 = 0.35;
/// the hook card stays this long after line 0 ends (never into line 1)
const HOOK_HOLD_S: f64 = 0.25;

// Lip-sync: a word opens the mouth half-open / open / half-open, ~0.1 s per state, closed between words.
/// target length of one mouth state inside a long word
const MOUTH_STEP_S: f64 = 0.22;
/// a word shorter than this is one "half" state (the usual, understated talking shape)
const MOUTH_SHORT_S: f64 = 0.40;
/// shorter than this: half / open / half (30 / 40 / 30 %); longer: alternating half/open steps
const MOUTH_MEDIUM_S: f64 = 0.65;
/// no mouth state shorter than 2 frames at 15 fps (scaled to the render fps)
const MOUTH_MIN_STATE_S: f64 = 2.0 / 15.0;
// Blinks: the first one 0.5-3.5 s into the shot, then every 2.5-5 s, each 3-4 frames on the "blink" variant.
const BLINK_FIRST_S: (f64, f64) = (0.5, 3.5);
const BLINK_EVERY_S: (f64, f64) = (2.5, 5.0);
const BLINK_FRAMES: [i64; 2] = [3, 4];
const BLINK_KEY: &str = "blink";

/// `(start_s, end_s)`
pub type Span = (f64, f64);

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecOverlay {
    pub kind: String,
    pub label: String,
    pub value: String,
    /// kind "elapsed": the readout ticks from elapsed_from to elapsed_to (both in elapsed_unit) over the shot; none = the
    /// value could not be parsed and is shown as is.
    pub elapsed_from: Option<f64>,
    pub elapsed_to: Option<f64>,
    pub elapsed_unit: &'static str,
}

/// `[start_s, end_s)` on the voice timeline during which `image` (a key of the shot's `variants`) is shown.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecSegment {
    pub start_s: f64,
    pub end_s: f64,
    pub image: String,
}

/// A looping emote sprite at one character's head. `x`/`y` = head centre as a fraction of the frame, `r` = head radius as a
/// fraction of the frame width (the head anchor of the shot, at rest).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecEmote {
    pub kind: String,
    pub char: String,
    #[serde(flatten)]
    pub head: HeadAnchor,
}

/// Short text floating above one character's head for the whole shot (a GPA, a price). Same anchor as an emote.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecTag {
    pub text: String,
    pub char: String,
    #[serde(flatten)]
    pub head: HeadAnchor,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecShot {
    pub index: i64,
    pub start_s: f64,
    pub end_s: f64,
    /// absolute image paths (1 or 2)
    pub frames: Vec<String>,
    /// when the second frame replaces the first (absolute, on the voice timeline)
    pub switch_s: Option<f64>,
    pub effect: String,
    pub overlay: Option<SpecOverlay>,
    pub header: Option<String>,
    /// key -> absolute image path ("<id>:half", "<id>:open", "blink")
    pub variants: IndexMap<String, String>,
    /// non-overlapping, sorted; outside them frames[0]/[1] show
    pub segments: Vec<SpecSegment>,
    // Motion (animated manifests only)
    /// resolved camera move: none|push_in|pull_out|pan_left|pan_right|drift_up (never "auto")
    #[serde(rename = "move")]
    pub camera_move: String,
    /// absolute printf pattern ("C:/.../f_%04d.png"), frames numbered from 0
    pub sequence: Option<String>,
    pub sequence_fps: Option<i64>,
    pub frame_count: Option<i64>,
    pub emotes: Vec<SpecEmote>,
    pub tags: Vec<SpecTag>,
}

/// A yellow chapter title on screen from `start_s` to `end_s` (consecutive shots with the same header).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecHeader {
    pub text: String,
    pub start_s: f64,
    pub end_s: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecMusic {
    pub path: String,
    pub gain_db: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecWord {
    pub text: String,
    pub emphasis: bool,
    pub start_s: f64,
    pub end_s: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecCaption {
    pub start_s: f64,
    pub end_s: f64,
    pub words: Vec<SpecWord>,
}

/// The whole first line as a text card from frame 0 until line 0 has been spoken; replaces its word captions.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecHook {
    pub text: String,
    pub start_s: f64,
    pub end_s: f64,
    /// vertical band of shot 0's heads in px of the 1080x1920 frame (hair to chin); the card keeps clear of it
    pub heads_top: Option<f64>,
    pub heads_bottom: Option<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecSfx {
    pub name: String,
    pub path: String,
    pub at_s: f64,
    pub gain_db: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SpecThumb {
    pub shot: i64,
    pub title: String,
}

/// `story_spec.json` (mirrored by `renderer/src/storytime/types.ts`)
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct StorySpec {
    pub version: &'static str,
    pub fps: i64,
    pub width: i64,
    pub height: i64,
    pub duration_s: f64,
    pub title: String,
    pub voice_path: String,
    pub shots: Vec<SpecShot>,
    pub captions: Vec<SpecCaption>,
    pub sfx: Vec<SpecSfx>,
    pub headers: Vec<SpecHeader>,
    pub music: Option<SpecMusic>,
    /// channel handle shown small at the top of the video (never on the thumbnail)
    pub watermark: Option<String>,
    /// the opening line as on-screen text (sound-off viewers decide in the first second)
    pub hook: Option<SpecHook>,
    pub thumbnail: SpecThumb,
}

fn norm(word: &str) -> String {
    word.trim_matches(|c| ".,!?;:\"'()[]{}-—–…".contains(c)).to_lowercase()
}

/// `(start_s, end_s)` for every shot; contiguous, starting at 0, ending at voice end + [`TAIL_S`].
pub fn shot_windows(episode: &Episode, voice: &VoiceTrack) -> Result<Vec<Span>> {
    let mut starts = vec![0.0];
    for shot in episode.shots.iter().skip(1) {
        let line = voice.line(shot.lines[0]);
        let missing = || SvpError::Permanent(format!("voice.json has no line {}", shot.lines[0]));
        starts.push(line.ok_or_else(missing)?.start_s);
    }
    let ends = starts.iter().skip(1).copied().chain([voice.duration_s + TAIL_S]);
    Ok(starts.iter().copied().zip(ends).collect())
}

/// (top, bottom) px of all heads in a shot, hair to chin, from the scene's head anchors; `None` without anchors.
pub fn heads_band(anchors: &IndexMap<String, HeadAnchor>) -> Option<Span> {
    if anchors.is_empty() {
        return None;
    }
    let (width, height) = (1080.0, 1920.0);
    let top = anchors.values().map(|a| a.y * height - 1.3 * a.r * width).fold(f64::INFINITY, f64::min);
    let bottom = anchors.values().map(|a| a.y * height + 1.1 * a.r * width).fold(f64::NEG_INFINITY, f64::max);
    Some((round_to(top, 1), round_to(bottom, 1)))
}

/// The hook card: line 0's text on screen from 0 s until just after it is spoken.
pub fn build_hook(episode: &Episode, voice: &VoiceTrack, heads: Option<Span>) -> Option<SpecHook> {
    let text = episode.hook.trim();
    let first = voice.lines.iter().min_by_key(|l| l.index).filter(|l| l.index == 0 && !text.is_empty())?;
    let mut end = first.end_s + HOOK_HOLD_S;
    if let Some(next) = voice.lines.iter().filter(|l| l.index != 0).min_by_key(|l| l.index) {
        end = end.min(next.start_s);
    }
    Some(SpecHook {
        text: text.into(),
        start_s: 0.0,
        end_s: round_to(end.max(1.0), 4),
        heads_top: heads.map(|h| h.0),
        heads_bottom: heads.map(|h| h.1),
    })
}

/// Group each line's words `words_per_caption` at a time, timed to the spoken words; emphasis words flagged. With
/// `skip_first` line 0 gets no captions (the hook card already shows it).
pub fn build_captions(episode: &Episode, voice: &VoiceTrack, words_per_caption: i64, skip_first: bool) -> Vec<SpecCaption> {
    let n = words_per_caption.max(1) as usize;
    let mut caps = Vec::new();
    for lt in voice.lines.iter().filter(|lt| !(skip_first && lt.index == 0)) {
        let emphasis: HashSet<String> = episode
            .lines
            .iter()
            .filter(|l| l.index == lt.index)
            .flat_map(|l| l.emphasis.iter().flat_map(|p| p.split_whitespace()).map(norm))
            .collect();
        let next_line_start = voice.lines.iter().find(|x| x.index == lt.index + 1).map(|x| x.start_s);
        let mut groups = lt.words.chunks(n).peekable();
        while let Some(g) = groups.next() {
            let (start, last_end) = (g[0].start_s, g[g.len() - 1].end_s);
            let end = match groups.peek() {
                Some(next) if next[0].start_s - last_end <= MAX_JOIN_GAP_S => next[0].start_s,
                Some(_) => last_end + WORD_HOLD_S,
                None => (last_end + WORD_HOLD_S).min(next_line_start.unwrap_or(f64::INFINITY)),
            };
            let word = |w: &crate::storytime::models::WordTime| SpecWord {
                text: w.word.clone(),
                emphasis: emphasis.contains(&norm(&w.word)),
                start_s: w.start_s,
                end_s: w.end_s,
            };
            caps.push(SpecCaption {
                start_s: round_to(start, 4),
                end_s: round_to(end.max(start + 0.05), 4),
                words: g.iter().map(word).collect(),
            });
        }
    }
    caps
}

/// One cue per shot with a catalog SFX other than "none", at the shot start; the file must exist.
pub fn build_sfx(episode: &Episode, windows: &[Span], gain_db: f64, dir: &Path) -> Result<Vec<SpecSfx>> {
    let mut cues = Vec::new();
    for (shot, (start, _)) in episode.shots.iter().zip(windows) {
        let Some(p) = sfx_path(&shot.sfx, dir) else { continue };
        if !p.is_file() {
            return Err(SvpError::Permanent(format!(
                "sfx file missing for {}: {} (run `svp sfx-gen`)", quoted(&shot.sfx), p.display()
            )));
        }
        let path = p.to_string_lossy().into_owned();
        cues.push(SpecSfx { name: shot.sfx.clone(), path, at_s: round_to(*start, 4), gain_db });
    }
    Ok(cues)
}

// -- headers, elapsed readouts, music -------------------------------------------------------------------------------------

/// A shot's header as shown: trimmed, upper case; `None` when empty.
fn header_text(shot: &Shot) -> Option<String> {
    shot.header.as_deref().map(|h| h.trim().to_uppercase()).filter(|h| !h.is_empty())
}

/// One run per stretch of consecutive shots with the same (case-insensitive) header; no header ends a run.
pub fn header_runs(episode: &Episode, windows: &[Span]) -> Vec<SpecHeader> {
    let mut runs: Vec<SpecHeader> = Vec::new();
    let mut current: Option<String> = None;
    for (shot, (start, end)) in episode.shots.iter().zip(windows) {
        let header = header_text(shot);
        if let Some(text) = &header {
            match runs.last_mut() {
                Some(run) if current == header => run.end_s = round_to(*end, 4),
                _ => runs.push(SpecHeader { text: text.clone(), start_s: round_to(*start, 4), end_s: round_to(*end, 4) }),
            }
        }
        current = header;
    }
    runs
}

static ELAPSED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)^\s*([0-9]+(?:[.,][0-9]+)?)\s*([a-z]+)\s*$").expect("valid regex"));

/// `'40 min'` -> `(40.0, "min", 60.0)`, `'3 hrs'` -> `(3.0, "hrs", 3600.0)`: the number, the unit as shown, the unit in
/// seconds. `None` when it isn't a number + time unit.
pub fn parse_elapsed(value: &str) -> Option<(f64, &'static str, f64)> {
    let m = ELAPSED.captures(value)?;
    let num = m[1].replace(',', ".").parse().ok()?;
    let (unit, seconds) = match m[2].to_lowercase().as_str() {
        "s" | "sec" | "secs" | "second" | "seconds" => ("sec", 1.0),
        "m" | "min" | "mins" | "minute" | "minutes" => ("min", 60.0),
        "h" | "hr" | "hrs" | "hour" | "hours" => ("hrs", 3600.0),
        "d" | "day" | "days" => ("days", 86400.0),
        _ => return None,
    };
    Some((num, unit, seconds))
}

/// For the `elapsed` values in shot order (`None` = that shot has no elapsed overlay), the `(from, to, unit)` of each:
/// ticking from the previous shot's value when it directly precedes (same run) and is not larger, else from 0.
pub fn elapsed_ticks(values: &[Option<&str>]) -> Vec<Option<(f64, f64, &'static str)>> {
    let mut previous_s: Option<f64> = None; // previous shot's end value in seconds, while the run continues
    values
        .iter()
        .map(|v| {
            let Some((num, unit, seconds)) = v.and_then(parse_elapsed) else {
                previous_s = None;
                return None;
            };
            let to_s = num * seconds;
            let start = previous_s.filter(|p| *p <= to_s).map_or(0.0, |p| p / seconds);
            previous_s = Some(to_s);
            Some((round_to(start, 4), num, unit))
        })
        .collect()
}

/// A music bed (any `*.wav` / `*.mp3` in `dir`), the same one every time for an item; `None` when the folder has none.
pub fn pick_music(item_id: &str, dir: &Path) -> Option<PathBuf> {
    let is_audio = |p: &PathBuf| p.extension().is_some_and(|e| e.eq_ignore_ascii_case("wav") || e.eq_ignore_ascii_case("mp3"));
    let mut files: Vec<PathBuf> = std::fs::read_dir(dir).ok()?.flatten().map(|e| e.path()).filter(is_audio).collect();
    files.sort();
    let pick = crc32fast::hash(item_id.as_bytes()) as usize;
    (!files.is_empty()).then(|| files.swap_remove(pick % files.len()))
}

// -- lip-sync + blinks ----------------------------------------------------------------------------------------------------

/// Mouth of one frame.
pub const CLOSED: u8 = 0;
pub const HALF: u8 = 1;
pub const OPEN: u8 = 2;

/// `(start, end, state)` for one spoken word, in order.
///
/// Calm talking: half is the usual shape and open is reserved for longer (stressed) words. A short word is one half state; a
/// medium word is half / open / half (30 / 40 / 30 %); a long word alternates half, open, half, ... in ~0.22 s steps (an odd
/// count, so it starts and ends half-open). The short close between words and the 2-frame minimum are applied per frame by
/// [`mouth_frames`].
pub fn word_mouth_states(start_s: f64, end_s: f64) -> Vec<(f64, f64, u8)> {
    let d = end_s - start_s;
    let state = |i: i64| if i % 2 == 1 { OPEN } else { HALF };
    if d <= 0.0 {
        Vec::new()
    } else if d < MOUTH_SHORT_S {
        vec![(start_s, end_s, HALF)]
    } else if d < MOUTH_MEDIUM_S {
        let cuts = [0.0, 0.3, 0.7, 1.0];
        (0..3).map(|i| (start_s + cuts[i] * d, start_s + cuts[i + 1] * d, state(i as i64))).collect()
    } else {
        let k = round_int(d / MOUTH_STEP_S).max(3);
        let k = k + 1 - k % 2; // odd
        let step = d / k as f64;
        (0..k).map(|i| (start_s + i as f64 * step, start_s + (i + 1) as f64 * step, state(i))).collect()
    }
}

/// Every non-closed run shorter than `min_run` frames takes its neighbour's state, or (`stretch`) grows into the closed
/// frames after it when it is isolated.
fn merge_short_runs(out: &mut [u8], min_run: usize, stretch: bool) {
    let n = out.len();
    for _ in 0..4 {
        let mut changed = false;
        let mut k = 0;
        while k < n {
            if out[k] == CLOSED {
                k += 1;
                continue;
            }
            let end = (k..n).find(|j| out[*j] != out[k]).unwrap_or(n);
            if end - k < min_run {
                let neighbour = if end < n && out[end] != CLOSED {
                    Some(out[end])
                } else if k > 0 && out[k - 1] != CLOSED {
                    Some(out[k - 1])
                } else {
                    None
                };
                if let Some(v) = neighbour {
                    out[k..end].fill(v);
                    changed = true;
                } else if stretch {
                    let v = out[k];
                    out[end..n.min(k + min_run).max(end)].fill(v);
                    changed = true;
                }
            }
            k = end;
        }
        if !changed {
            break;
        }
    }
}

/// Mouth state of `n` frames, frame `k` at time `t0 + k / fps`.
///
/// Samples [`word_mouth_states`], then (1) merges any non-closed run shorter than 2 frames at 15 fps into its neighbour, or
/// stretches an isolated one into the following closed frames, and (2) puts a one-frame close between two words that would
/// otherwise run together (when that leaves the earlier word at least 2 frames).
pub fn mouth_frames(words: &[Span], t0: f64, n: usize, fps: f64) -> Vec<u8> {
    let mut out = vec![CLOSED; n];
    let min_run = round_int(fps * MOUTH_MIN_STATE_S).max(1) as usize;
    let frame = |t: f64| (((t - t0) * fps - 1e-6).ceil().max(0.0) as usize).min(n);
    let mut spans: Vec<(usize, usize)> = Vec::new(); // first and last frame of each word
    for (start, end) in words {
        let mut span: Option<(usize, usize)> = None;
        for (a, b, state) in word_mouth_states(*start, *end) {
            let (from, to) = (frame(a), frame(b));
            if from < to {
                out[from..to].fill(state);
                span = Some((span.map_or(from, |s| s.0), to - 1));
            }
        }
        spans.extend(span);
    }
    merge_short_runs(&mut out, min_run, true);
    for pair in spans.windows(2) {
        let ((_, last), (next, _)) = (pair[0], pair[1]);
        if next <= last + 1 && last >= 2 && last + 1 < n && out[last - 2..=last + 1].iter().all(|s| *s != CLOSED) {
            out[last] = CLOSED;
        }
    }
    merge_short_runs(&mut out, min_run, false);
    out
}

/// What [`shot_segments`] needs to know about a shot.
pub struct Talk<'a> {
    pub window: Span,
    /// `(start, end)` of every word spoken by the on-screen `speaker` within the shot
    pub words: &'a [Span],
    pub speaker: Option<&'a str>,
    /// the shot's variant keys
    pub variants: &'a IndexMap<String, String>,
    pub seed: u32,
}

/// Which variant image shows when, for one shot (everything not covered shows the base frame).
///
/// Mouth states use `<speaker>:half|open` (a missing state falls back to the other one, neither = no mouth movement). Blinks
/// use the `blink` variant: deterministic from `seed`, never overlapping an open mouth. Boundaries snap to the frame grid, so
/// the result is exactly what the renderer shows.
pub fn shot_segments(talk: &Talk<'_>, fps: i64) -> Vec<SpecSegment> {
    let rate = fps as f64;
    let (start_s, end_s) = talk.window;
    let (f0, f1) = (round_int(start_s * rate), round_int(end_s * rate));
    if f1 <= f0 {
        return Vec::new();
    }
    let key = |first: &str, second: &str| {
        let who = talk.speaker?;
        [first, second].into_iter().map(|s| format!("{who}:{s}")).find(|k| talk.variants.contains_key(k))
    };
    let (half, open) = (key("half", "open"), key("open", "half"));
    let mouth = mouth_frames(talk.words, f0 as f64 / rate, (f1 - f0) as usize, rate);
    let mut paint: Vec<Option<&str>> = mouth
        .iter()
        .map(|state| match *state {
            CLOSED => None,
            OPEN => open.as_deref(),
            _ => half.as_deref(),
        })
        .collect();
    if talk.variants.contains_key(BLINK_KEY) {
        let mouth_is_open = |f: i64| {
            open.is_some() && usize::try_from(f - f0).ok().and_then(|i| mouth.get(i)).is_some_and(|s| *s == OPEN)
        };
        let mut rng = Random::new(talk.seed);
        let mut t = start_s + rng.uniform(BLINK_FIRST_S.0, BLINK_FIRST_S.1);
        while t < end_s - 0.2 {
            let n = rng.choice(&BLINK_FRAMES);
            let mut from = round_int(t * rate);
            for _ in 0..8 {
                // slide past any open-mouth frame
                let Some(hit) = (from..from + n).rfind(|f| mouth_is_open(*f)) else { break };
                from = hit + 1;
            }
            if from + n < f1 {
                let at = (from - f0).max(0) as usize;
                paint[at..(from + n - f0).max(0) as usize].fill(Some(BLINK_KEY));
            }
            t = from as f64 / rate + rng.uniform(BLINK_EVERY_S.0, BLINK_EVERY_S.1);
        }
    }
    let mut segments = Vec::new();
    let mut at = f0;
    for run in paint.chunk_by(|a, b| a == b) {
        let end = at + run.len() as i64;
        if let Some(image) = run[0] {
            let time = |f: i64| round_to(f as f64 / rate, 4);
            segments.push(SpecSegment { start_s: time(at), end_s: time(end), image: image.into() });
        }
        at = end;
    }
    segments
}

// -- camera moves + image sequences ---------------------------------------------------------------------------------------

const AUTO_MOVES: [&str; 8] = ["push_in", "push_in", "pan_left", "push_in", "pan_right", "drift_up", "push_in", "pull_out"];

/// The camera move behind `auto`: a subtle one picked from (item, shot index), mostly push-ins, now and then a drift.
pub fn auto_move(item_id: &str, index: i64) -> &'static str {
    AUTO_MOVES[crc32fast::hash(format!("{item_id}:move:{index}").as_bytes()) as usize % AUTO_MOVES.len()]
}

/// The on-screen character who speaks in this shot, and the word times of their lines (one speaker per shot is the norm; if
/// two on-screen characters speak, the first speaker is animated).
fn speaker_words<'a>(shot: &Shot, voice: &'a VoiceTrack) -> (Option<&'a str>, Vec<Span>) {
    let on_screen = |id: &str| shot.characters.iter().any(|c| c.id == id);
    let mut speaker: Option<&str> = None;
    let mut words = Vec::new();
    for lt in shot.lines.iter().filter_map(|i| voice.line(*i)).filter(|lt| on_screen(&lt.speaker)) {
        if *speaker.get_or_insert(&lt.speaker) == lt.speaker {
            words.extend(lt.words.iter().map(|w| (w.start_s, w.end_s)));
        }
    }
    (speaker, words)
}

/// Path of frame `k` of a sequence pattern (`scenes/shot_03/f_%04d.png`).
fn sequence_frame(pattern: &str, k: i64) -> String {
    pattern.replacen("%04d", &format!("{k:04}"), 1)
}

/// Folders with the sounds.
pub struct Sounds {
    pub sfx: PathBuf,
    /// optional bed: any *.wav / *.mp3 here
    pub music: PathBuf,
}

impl Default for Sounds {
    fn default() -> Self {
        Self { sfx: sfx_dir(), music: repo_root().join("assets").join("music").join("storytime") }
    }
}

struct ShotTiming<'a> {
    window: Span,
    tick: Option<(f64, f64, &'static str)>,
    voice: &'a VoiceTrack,
    animated: bool,
}

fn must_exist(paths: &[&String], what: &str) -> Result<()> {
    let absent: Vec<&&String> = paths.iter().filter(|p| !Path::new(p).is_file()).collect();
    if absent.is_empty() { Ok(()) } else { Err(SvpError::Permanent(format!("{what} missing: {}", str_list(&absent)))) }
}

fn build_shot(
    item_dir: &Path, item_id: &str, shot: &Shot, scene: &ShotFrames, at: &ShotTiming<'_>, settings: &StorytimeSettings,
) -> Result<SpecShot> {
    let absolute = |rel: &str| resolved_str(&item_dir.join(rel));
    let (start, end) = at.window;
    let frames: Vec<String> = scene.frames.iter().map(|f| absolute(f)).collect();
    let mut variants: IndexMap<String, String> = scene.variants.iter().map(|(k, v)| (k.clone(), absolute(v))).collect();
    must_exist(&frames.iter().chain(variants.values()).collect::<Vec<_>>(), "scene frames")?;
    let switch_s = (frames.len() == 2).then(|| round_to((start + end) / 2.0, 4));
    let overlay = &shot.overlay;
    let phone = overlay.kind == "phone_call"; // a phone call replaces the picture
    let sequence = scene.sequence.as_deref().filter(|s| at.animated && !s.is_empty());

    let mut segments = Vec::new();
    if !phone && !variants.is_empty() && sequence.is_none() {
        let (speaker, words) = speaker_words(shot, at.voice);
        let seed = crc32fast::hash(format!("{item_id}:{}", shot.index).as_bytes());
        let window = (start, switch_s.unwrap_or(end));
        segments = shot_segments(&Talk { window, words: &words, speaker, variants: &variants, seed }, settings.fps);
    }

    let mut out = SpecShot {
        index: shot.index,
        start_s: round_to(start, 4),
        end_s: round_to(end, 4),
        frames,
        switch_s,
        effect: shot.effect.clone(),
        overlay: None,
        header: header_text(shot),
        variants: IndexMap::new(),
        segments,
        camera_move: "none".into(),
        sequence: None,
        sequence_fps: None,
        frame_count: None,
        emotes: Vec::new(),
        tags: Vec::new(),
    };
    if at.animated && !phone {
        if let Some(pattern) = sequence {
            let last = scene.frame_count.unwrap_or(1) - 1;
            let ends = [0, last].map(|k| absolute(&sequence_frame(pattern, k)));
            must_exist(&ends.iter().collect::<Vec<_>>(), "scene sequence frames")?;
            out.sequence = Some(absolute(pattern));
            out.sequence_fps = scene.sequence_fps;
            out.frame_count = scene.frame_count;
            variants.clear(); // the sequence already has mouths and blinks baked in
        }
        for c in &shot.characters {
            let Some(head) = scene.anchors.get(&c.id).copied() else { continue };
            if c.emote != "none" {
                out.emotes.push(SpecEmote { kind: c.emote.clone(), char: c.id.clone(), head });
            }
            if !c.tag.is_empty() {
                out.tags.push(SpecTag { text: c.tag.clone(), char: c.id.clone(), head });
            }
        }
        if settings.camera_moves {
            // off = every shot is a static cut, so the frame is never upscaled
            out.camera_move =
                if shot.camera_move == "auto" { auto_move(item_id, shot.index).into() } else { shot.camera_move.clone() };
        }
    }
    out.variants = variants;
    if overlay.kind != "none" {
        let tick = at.tick;
        out.overlay = Some(SpecOverlay {
            kind: overlay.kind.clone(),
            label: overlay.label.clone(),
            value: overlay.value.clone(),
            elapsed_from: tick.map(|t| t.0),
            elapsed_to: tick.map(|t| t.1),
            elapsed_unit: tick.map_or("", |t| t.2),
        });
    }
    if shot.index == 0 && out.effect == "none" && settings.open_punch && !phone {
        out.effect = "zoom_out".into(); // a short settle so the first second moves (static cuts otherwise)
    }
    Ok(out)
}

/// Assemble the full render spec (absolute paths; every referenced image must exist).
pub fn build_spec(
    item_dir: &Path, episode: &Episode, voice: &VoiceTrack, scenes: &SceneManifest, settings: &StorytimeSettings,
    sounds: &Sounds,
) -> Result<StorySpec> {
    let scene_by_shot: HashMap<i64, &ShotFrames> = scenes.shots.iter().map(|s| (s.index, s)).collect();
    let missing: Vec<i64> = episode.shots.iter().map(|s| s.index).filter(|i| !scene_by_shot.contains_key(i)).collect();
    if !missing.is_empty() {
        return Err(SvpError::Permanent(format!("scenes.json has no frames for shots {}", int_list(&missing))));
    }
    let windows = shot_windows(episode, voice)?;
    let animated = scenes.mode == "animated";
    let elapsed: Vec<Option<&str>> =
        episode.shots.iter().map(|s| (s.overlay.kind == "elapsed").then_some(s.overlay.value.as_str())).collect();
    let mut shots = Vec::new();
    for ((shot, window), tick) in episode.shots.iter().zip(&windows).zip(elapsed_ticks(&elapsed)) {
        let at = ShotTiming { window: *window, tick, voice, animated };
        shots.push(build_shot(item_dir, &episode.item_id, shot, scene_by_shot[&shot.index], &at, settings)?);
    }
    let heads = heads_band(&scene_by_shot[&episode.shots[0].index].anchors);
    let hook = if settings.hook_card { build_hook(episode, voice, heads) } else { None };
    let music = pick_music(&episode.item_id, &sounds.music)
        .filter(|_| settings.music_volume_db.is_finite())
        .map(|p| SpecMusic { path: resolved_str(&p), gain_db: settings.music_volume_db });
    let watermark = settings.watermark.trim();
    Ok(StorySpec {
        version: "1.0",
        fps: settings.fps,
        width: 1080,
        height: 1920,
        duration_s: round_to(windows[windows.len() - 1].1, 4),
        title: episode.title.clone(),
        voice_path: resolved_str(&item_dir.join(&voice.audio)),
        shots,
        captions: build_captions(episode, voice, settings.caption_words, hook.is_some()),
        sfx: build_sfx(episode, &windows, settings.sfx_volume_db, &sounds.sfx)?,
        headers: header_runs(episode, &windows),
        music,
        watermark: (!watermark.is_empty()).then(|| watermark.into()),
        hook,
        // the base frame of shot 0 (the title is drawn over it in the header style)
        thumbnail: SpecThumb { shot: 0, title: episode.title.clone() },
    })
}
