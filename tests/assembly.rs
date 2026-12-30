//! Voice, timeline, render spec, generated sounds, and the Remotion step.

mod common;

use std::collections::BTreeSet;
use std::path::Path;
use std::sync::{Arc, Mutex};

use common::*;
use indexmap::IndexMap;
use serde_json::json;
use svp::audio::align::align_to_script;
use svp::audio::levels::integrated_lufs;
use svp::audio::normalize::{int_to_words, load_pronunciations, to_spoken};
use svp::audio::postprocess::{normalize_loudness, to_pcm16, trim_silence};
use svp::core::config::{Settings, StorytimeSettings};
use svp::core::error::SvpError;
use svp::core::io::{read_model, write_json_atomic};
use svp::core::paths::resolve;
use svp::core::process::{RunError, ffprobe};
use svp::storytime::assemble::render::assemble_episode;
use svp::storytime::assemble::timeline::{self as t, Sounds, StorySpec, Talk, build_spec};
use svp::storytime::assemble::{music_gen, sfx_gen, voice};
use svp::storytime::catalog as c;
use svp::storytime::models::{Episode, HeadAnchor, SceneManifest, SeriesBible, VoiceTrack};

fn close(a: f64, b: f64, by: f64) {
    assert!((a - b).abs() <= by, "{a} is not {b}");
}

// -- text and audio -------------------------------------------------------------------------------------------------------

fn spoken(text: &str) -> Vec<String> {
    to_spoken(text, &load_pronunciations().unwrap()).into_iter().map(|w| w.spoken).collect()
}

#[test]
fn numbers_and_initials_are_spelled_out() {
    assert_eq!(int_to_words(1_234), "one thousand two hundred thirty four");
    assert_eq!(spoken("the 3rd $5 deal"), ["the", "third", "five dollars", "deal"]);
    assert_eq!(spoken("The RA says, the RA's rule. Ask the RAs."), ["The", "R A", "says,", "the", "R A's", "rule.", "Ask", "the", "R A's."]);
}

#[test]
fn unmatched_words_get_times_in_between() {
    let script = |s: &str| to_spoken(s, &load_pronunciations().unwrap());
    let heard = [("hello".to_string(), 0.1, 0.5), ("world".to_string(), 1.5, 2.0)];
    let out = align_to_script(&script("hello brave new world"), &heard, 2.2);
    assert!(out.iter().map(|w| w.0.as_str()).eq(["hello", "brave", "new", "world"]));
    assert!(out[1].1 >= 0.5 && out[2].2 <= 1.5 + 1e-9);
    let nothing_heard = align_to_script(&script("a b c"), &[], 1.0);
    assert_eq!(nothing_heard.len(), 3);
    for (_, start, end) in out.iter().chain(&nothing_heard) {
        assert!(0.0 <= *start && start < end && *end <= 2.2);
    }
}

#[test]
fn silence_is_trimmed_and_loudness_set() {
    let second = RATE as usize;
    let mut audio = vec![0.0f32; second];
    audio.extend((0..second).map(|i| (0.05 * (std::f64::consts::TAU * 300.0 * i as f64 / 24000.0).sin()) as f32));
    audio.extend(vec![0.0; second]);
    let (trimmed, offset) = trim_silence(&audio, RATE);
    close(offset, 0.95, 0.01);
    close(trimmed.len() as f64 / 24000.0, 1.1, 0.02);
    close(integrated_lufs(&normalize_loudness(trimmed, RATE, -16.0), RATE), -16.0, 0.5);
    // libsndfile's rounding: down, with the ends clipped
    assert_eq!([1.0, -1.0, 0.5, 1.9 / 32768.0, -0.1 / 32768.0, 0.0].map(to_pcm16), [32767, -32768, 16384, 1, -1, 0]);
}

// -- voice ----------------------------------------------------------------------------------------------------------------

type Calls = Vec<(String, String, f64)>;

fn say(dir: &Path, ep: &Episode, b: &SeriesBible, engine: FakeEngine) -> (Result<VoiceTrack, SvpError>, Calls) {
    let calls = Arc::clone(&engine.calls);
    let mut tools = tools();
    tools.engine = Some(Mutex::new(Box::new(engine)));
    let track = voice::synthesize(dir, ep, b, &tools);
    let calls = calls.lock().unwrap().clone();
    (track, calls)
}

#[test]
fn every_line_is_spoken_once_in_its_speakers_voice() {
    let dir = tempfile::tempdir().unwrap();
    let (ep, b) = (sample(), SeriesBible { one_voice: false, ..bible() });
    let (track, calls) = say(dir.path(), &ep, &b, FakeEngine::default());
    let track = track.unwrap();
    assert_eq!(calls.len(), ep.lines.len());
    for (line, (_, name, speed)) in ep.lines.iter().zip(&calls) {
        assert_eq!((name.as_str(), *speed), voice::voice_for(&line.speaker, &ep, &b).unwrap());
    }
    assert!(calls.iter().map(|c| &c.1).collect::<BTreeSet<_>>().len() > 2);
    // files, order, pauses, loudness
    assert_eq!(read_model::<VoiceTrack>(&dir.path().join("voice.json")).unwrap(), track);
    let wav = std::fs::read(dir.path().join("voice.wav")).unwrap();
    close((wav.len() - 44) as f64 / 2.0 / 24000.0, track.duration_s, 1e-3);
    let audio: Vec<f32> = wav[44..].chunks(2).map(|b| f32::from(i16::from_le_bytes([b[0], b[1]])) / 32768.0).collect();
    close(integrated_lufs(&audio, RATE), -16.0, 1.0);
    close(track.lines[0].start_s, voice::LEAD_IN_S, 1e-3);
    for (i, pair) in track.lines.windows(2).enumerate() {
        close(pair[1].start_s - pair[0].end_s, ep.lines[i].pause_after_s, 2e-3);
    }
    let pron = load_pronunciations().unwrap();
    for (line, timed) in ep.lines.iter().zip(&track.lines) {
        assert!(to_spoken(&line.text, &pron).iter().map(|w| &w.original).eq(timed.words.iter().map(|w| &w.word)));
        assert!(timed.words.windows(2).all(|w| w[0].start_s <= w[1].start_s));
        assert!(timed.words.iter().all(|w| w.start_s < w.end_s && w.end_s <= timed.end_s + 0.01));
    }
}

#[test]
fn one_voice_narrates_everything_but_keeps_the_speakers() {
    let dir = tempfile::tempdir().unwrap();
    let (ep, b) = (sample(), SeriesBible { one_voice: true, ..bible() });
    let (track, calls) = say(dir.path(), &ep, &b, FakeEngine::default());
    assert!(calls.iter().all(|(_, v, s)| (v, *s) == (&b.narrator_voice, b.narrator_speed)));
    assert!(track.unwrap().lines.iter().map(|l| &l.speaker).eq(ep.lines.iter().map(|l| &l.speaker)));
}

#[test]
fn without_engine_times_recognition_or_an_even_spread_fills_in() {
    let dir = tempfile::tempdir().unwrap();
    let ep = sample();
    let first = |heard| {
        let track = say(dir.path(), &ep, &bible(), FakeEngine { with_times: false, heard, ..FakeEngine::default() }).0.unwrap();
        track.lines[0].clone()
    };
    let even = first(Vec::new());
    assert!(even.words.len() > 3 && even.words.iter().all(|w| w.end_s > w.start_s));
    let word = even.words[1].word.clone();
    let heard = first(vec![(word, 0.5, 0.75)]);
    close(heard.words[1].start_s, voice::LEAD_IN_S + 0.5, 1e-3);
}

#[test]
fn an_unknown_speaker_is_permanent() {
    let mut ep = sample();
    ep.lines[3].speaker = "ghost".into();
    let e = say(tempfile::tempdir().unwrap().path(), &ep, &bible(), FakeEngine::default()).0.unwrap_err();
    assert!(e.is_permanent());
    has(&e.to_string(), &["'ghost'"]);
}

#[test]
fn samples_cover_every_catalog_voice() {
    let dir = tempfile::tempdir().unwrap();
    let made = voice::render_samples(dir.path(), &tools()).unwrap();
    assert!(made.iter().all(|p| p.is_file()));
    assert!(made.iter().map(|p| p.file_stem().unwrap().to_str().unwrap()).eq(c::names(c::VOICES)));
}

// -- an episode ready to assemble -----------------------------------------------------------------------------------------

struct Built {
    dir: tempfile::TempDir,
    ep: Episode,
    voice: VoiceTrack,
    scenes: SceneManifest,
}

/// Voice and placeholder stills (with talk/blink variants) for `ep`.
fn built(ep: Episode) -> Built {
    let dir = tempfile::tempdir().unwrap();
    let voice = say(dir.path(), &ep, &bible(), FakeEngine::default()).0.unwrap();
    let settings = StorytimeSettings::default();
    let scenes = svp::storytime::blender::render::render_scenes(
        dir.path(), &ep, &bible(), &settings, None, &Default::default(), &tools(),
    ).unwrap();
    Built { dir, ep, voice, scenes }
}

/// The same with animated shots (no pictures checked by the caller are missing).
fn animated(ep: Episode) -> Built {
    let mut b = built(ep);
    b.scenes = svp::storytime::blender::render::render_scenes(
        b.dir.path(), &b.ep, &bible(), &StorytimeSettings::default(), Some(&b.voice), &Default::default(), &tools(),
    ).unwrap();
    b
}

impl Built {
    fn try_spec(&self, st: &StorytimeSettings, sounds: &Sounds) -> Result<StorySpec, SvpError> {
        build_spec(self.dir.path(), &self.ep, &self.voice, &self.scenes, st, sounds)
    }

    fn spec(&self, st: &StorytimeSettings) -> StorySpec {
        self.try_spec(st, &Sounds::default()).unwrap()
    }
}

// -- timeline -------------------------------------------------------------------------------------------------------------

#[test]
fn shot_windows_tile_the_whole_track() {
    let b = built(sample());
    let w = t::shot_windows(&b.ep, &b.voice).unwrap();
    assert_eq!(w[0].0, 0.0);
    assert!(w.windows(2).all(|p| p[0].1 == p[1].0));
    close(w.last().unwrap().1, b.voice.duration_s + t::TAIL_S, 1e-9);
    for (shot, (start, _)) in b.ep.shots.iter().zip(&w).skip(1) {
        assert_eq!(*start, b.voice.lines[shot.lines[0] as usize].start_s);
    }
}

#[test]
fn captions_group_words_without_crossing_lines() {
    let b = built(sample());
    let words: Vec<&String> = b.voice.lines.iter().flat_map(|l| &l.words).map(|w| &w.word).collect();
    for n in 1..=3 {
        let caps = t::build_captions(&b.ep, &b.voice, n, false);
        assert!(caps.iter().flat_map(|c| &c.words).map(|w| &w.text).eq(words.iter().copied()));
        assert!(caps.iter().all(|c| (1..=n as usize).contains(&c.words.len()) && c.end_s > c.start_s));
        assert!(caps.windows(2).all(|p| p[0].start_s <= p[1].start_s));
    }
    let one = t::build_captions(&b.ep, &b.voice, 1, false);
    for pair in b.voice.lines.windows(2) {
        let last = one.iter().rfind(|c| pair[0].start_s <= c.start_s && c.start_s < pair[0].end_s).unwrap();
        assert!(last.end_s <= pair[1].start_s + 1e-6);
    }
    let popped: BTreeSet<String> = one.iter().filter(|c| c.start_s < b.voice.lines[1].start_s && c.words[0].emphasis)
        .map(|c| c.words[0].text.trim_matches(['.', ',', '!', '?']).to_lowercase()).collect();
    assert!(popped.iter().eq(["gpa", "lie"]));
}

#[test]
fn the_spec_has_the_shape_the_renderer_reads() {
    let b = built(sample());
    let st = StorytimeSettings::default();
    let s = b.spec(&st);
    assert_eq!((s.fps, s.width, s.height, s.shots.len()), (30, 1080, 1920, b.ep.shots.len()));
    close(s.duration_s, b.voice.duration_s + t::TAIL_S, 1e-3);
    assert_eq!((s.thumbnail.shot, &s.thumbnail.title), (0, &b.ep.title));
    let cued: Vec<_> = b.ep.shots.iter().filter(|x| x.sfx != "none").collect();
    assert!(s.sfx.iter().map(|x| &x.name).eq(cued.iter().map(|x| &x.sfx)));
    assert!(s.sfx.iter().map(|x| x.at_s).eq(cued.iter().map(|x| s.shots[x.index as usize].start_s)));
    assert!(s.sfx.iter().all(|x| x.gain_db == st.sfx_volume_db && Path::new(&x.path).is_file()));
    assert!(s.shots.iter().flat_map(|x| &x.overlay).all(|o| o.kind != "none"));
    // the first line is on screen from frame 0, instead of its captions
    let (hook, lines) = (s.hook.as_ref().unwrap(), &b.voice.lines);
    assert_eq!((hook.text.as_str(), hook.start_s), (b.ep.hook.trim(), 0.0));
    assert!(lines[0].end_s <= hook.end_s && hook.end_s <= lines[1].start_s + 1e-6);
    assert!(s.captions.iter().all(|c| c.start_s >= lines[1].start_s - 1e-6));
    let plain = b.spec(&StorytimeSettings { hook_card: false, open_punch: false, caption_words: 3, ..st });
    assert_eq!((plain.hook, plain.captions[0].start_s), (None, lines[0].words[0].start_s));
    assert!(plain.captions.len() < s.captions.len());
    assert_eq!(plain.shots[0].effect, b.ep.shots[0].effect);
    assert_eq!(s.shots[0].effect, if b.ep.shots[0].effect == "none" { "zoom_out" } else { &b.ep.shots[0].effect });
}

#[test]
fn a_missing_picture_is_permanent() {
    let b = built(week());
    let st = StorytimeSettings::default();
    for name in ["shot_03_a.png", "shot_01_dev_half.png"] {
        let path = b.dir.path().join("scenes").join(name);
        std::fs::remove_file(&path).unwrap();
        assert!(b.try_spec(&st, &Sounds::default()).unwrap_err().is_permanent());
        std::fs::write(&path, png()).unwrap();
    }
    let b = animated(week());
    std::fs::remove_file(b.dir.path().join("scenes/shot_01/f_0000.png")).unwrap();
    has(&b.try_spec(&st, &Sounds::default()).unwrap_err().to_string(), &["sequence"]);
}

#[test]
fn the_heads_band_spans_every_head() {
    let head = |x, y| HeadAnchor { x, y, r: 0.1 };
    let band = t::heads_band(&IndexMap::from([("a".to_string(), head(0.3, 0.3)), ("b".to_string(), head(0.7, 0.5))]));
    assert_eq!(band, Some((435.6, 1078.8)));
    assert_eq!(t::heads_band(&IndexMap::new()), None);
}

#[test]
fn chapters_run_while_the_header_stays() {
    let mut ep = week();
    let windows: Vec<_> = (0..ep.shots.len()).map(|i| (i as f64, i as f64 + 1.0)).collect();
    let runs = |ep: &Episode| t::header_runs(ep, &windows).into_iter().map(|h| (h.text, h.start_s, h.end_s)).collect::<Vec<_>>();
    let week = runs(&ep);
    assert!(week.iter().map(|r| r.0.as_str()).eq(["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "GRADES"]));
    assert_eq!((week[0].1, week[0].2), (4.0, 7.0));
    for (i, s) in ep.shots.iter_mut().enumerate() {
        s.header = [Some("A"), Some("a"), None, Some("A")].get(i).copied().unwrap_or(Some("B")).map(String::from);
    }
    assert_eq!(runs(&ep), [("A".to_string(), 0.0, 2.0), ("A".to_string(), 3.0, 4.0), ("B".to_string(), 4.0, 27.0)]);
}

#[test]
fn elapsed_times_parse_and_count_on() {
    for (text, n, unit) in [("40 min", 40.0, "min"), ("3 hrs", 3.0, "hrs"), ("1 hour", 1.0, "hrs"), ("90 seconds", 90.0, "sec"),
        ("2 days", 2.0, "days"), ("1.5 hrs", 1.5, "hrs"), ("45m", 45.0, "min")] {
        let got = t::parse_elapsed(text).unwrap();
        assert_eq!((got.0, got.1), (n, unit), "{text}");
    }
    assert!(["", "soon", "min", "40", "40 parsecs", "about 40 min"].iter().all(|x| t::parse_elapsed(x).is_none()));
    let ticks = t::elapsed_ticks(&[Some("0 min"), Some("14 min"), Some("3 hrs"), None, Some("12 min"), Some("5 min"), Some("xx")]);
    assert_eq!(ticks[..2], [Some((0.0, 0.0, "min")), Some((0.0, 14.0, "min"))]);
    let (from, to, unit) = ticks[2].unwrap();
    close(from, 14.0 / 60.0, 1e-3); // goes on from 14 min
    assert_eq!((to, unit), (3.0, "hrs"));
    assert_eq!(ticks[3..], [None, Some((0.0, 12.0, "min")), Some((0.0, 5.0, "min")), None]);
}

// -- mouths and blinks ----------------------------------------------------------------------------------------------------

fn segments(words: &[t::Span], window: t::Span, keys: &[&str], speaker: Option<&str>, seed: u32) -> Vec<t::SpecSegment> {
    let variants = keys.iter().map(|k| (k.to_string(), "x.png".to_string())).collect();
    t::shot_segments(&Talk { window, words, speaker, variants: &variants, seed }, 30)
}

const FACES: [&str; 3] = ["brody:half", "brody:open", "blink"];

#[test]
fn a_mouth_is_calm_and_closes_between_words() {
    let states = |s, e| t::word_mouth_states(s, e).into_iter().map(|x| x.2).collect::<Vec<_>>();
    assert_eq!((states(0.0, 0.1), states(0.0, 0.3)), (vec![t::HALF], vec![t::HALF]));
    assert_eq!(states(0.0, 0.5), [t::HALF, t::OPEN, t::HALF]);
    let long = t::word_mouth_states(0.0, 1.1);
    assert!(long.iter().all(|(s, e, _)| e - s >= 0.2) && long.windows(2).all(|p| p[0].2 != p[1].2));
    let words: Vec<t::Span> = (0..12).map(|i| (0.1 + f64::from(i) * 0.45, 0.5 + f64::from(i) * 0.45 + f64::from(i % 3) * 0.15)).collect();
    let track = t::mouth_frames(&words, 0.0, 90, 15.0);
    let runs: Vec<&[u8]> = track.chunk_by(|a, b| a == b).collect();
    assert!(runs.iter().all(|r| r[0] == t::CLOSED || r.len() >= 2));
    let count = |state| runs.iter().filter(|r| r[0] == state).count();
    assert!(0 < count(t::OPEN) && count(t::OPEN) < count(t::HALF));
    assert!((runs.len() - 1) as f64 / 6.0 < 7.0, "at most 7 changes a second");
    assert!(t::mouth_frames(&[(0.0, 0.5), (0.5, 1.0)], 0.0, 15, 15.0)[4..11].contains(&t::CLOSED));
}

#[test]
fn only_the_speaker_talks() {
    let words = [(1.0, 1.5), (2.0, 2.3)];
    let talking = segments(&words, (0.0, 6.0), &FACES[..2], Some("brody"), 1);
    assert!(talking.iter().any(|s| s.image == "brody:open"));
    for s in &talking {
        assert!(words.iter().any(|(a, b)| s.start_s >= a - 0.034 && s.end_s <= b + 0.034), "{s:?}");
        close(s.start_s * 30.0, (s.start_s * 30.0).round(), 0.01);
    }
    assert!(segments(&words, (0.0, 6.0), &FACES[..2], None, 1).is_empty());
    assert!(segments(&words, (0.0, 6.0), &["dev:half", "dev:open"], Some("brody"), 1).is_empty());
    let only_open = segments(&[(1.0, 1.7)], (0.0, 6.0), &["brody:open"], Some("brody"), 1);
    assert!(!only_open.is_empty() && only_open.iter().all(|s| s.image == "brody:open"));
}

#[test]
fn blinks_are_spaced_seeded_and_never_hide_an_open_mouth() {
    let blinks = |seed| segments(&[], (0.0, 30.0), &FACES, Some("brody"), seed);
    let a = blinks(7);
    assert_eq!(a, blinks(7));
    assert_ne!(a, blinks(8));
    assert!(a.len() >= 5 && a.iter().all(|s| s.image == "blink" && [3.0, 4.0].contains(&((s.end_s - s.start_s) * 30.0).round())));
    assert!(a.windows(2).all(|p| (2.4..=5.3).contains(&(p[1].start_s - p[0].start_s))));
    assert!(segments(&[], (0.0, 30.0), &["brody:open"], Some("brody"), 1).is_empty());
    let words: Vec<t::Span> = (0..60).map(|i| (f64::from(i) * 0.5, f64::from(i) * 0.5 + 0.45)).collect();
    for seed in 0..30 {
        assert!(segments(&[], (10.0, 12.0), &FACES, Some("brody"), seed).iter().all(|s| 10.0 <= s.start_s && s.end_s <= 12.0));
        let all = segments(&words, (0.0, 30.0), &FACES, Some("brody"), seed);
        assert!(all.windows(2).all(|p| p[0].end_s <= p[1].start_s + 1e-9), "overlap");
        for (from, to) in &words {
            assert!(all.iter().any(|s| s.image == "brody:open" && s.start_s < to + 0.034 && s.end_s > *from), "word at {from}");
        }
    }
}

#[test]
fn the_week_episode_talks_counts_and_takes_a_call() {
    let mut b = built(week());
    let s = b.spec(&StorytimeSettings::default());
    assert_eq!(s.headers.len(), 6);
    let keys = |i: usize| s.shots[i].segments.iter().map(|x| x.image.as_str()).collect::<BTreeSet<_>>();
    assert!(keys(1).contains("dev:half") && keys(1).iter().all(|k| ["dev:half", "dev:open", "blink"].contains(k)));
    assert!(keys(5).iter().all(|k| *k == "blink"), "the narrator has no mouth");
    for shot in &s.shots {
        let inside = |x: &t::SpecSegment| shot.start_s <= x.start_s && x.end_s <= shot.end_s + 1e-6 && shot.variants.contains_key(&x.image);
        assert!(shot.segments.iter().all(inside));
        assert!(shot.camera_move == "none" && shot.sequence.is_none() && shot.emotes.is_empty(), "stills do not move");
    }
    let counter = |i: usize| s.shots[i].overlay.as_ref().map(|o| (o.elapsed_from.unwrap(), o.elapsed_to.unwrap(), o.elapsed_unit));
    assert_eq!((counter(11), counter(12)), (Some((0.0, 0.0, "min")), Some((0.0, 14.0, "min"))));
    assert_eq!(counter(19).unwrap().0, 0.0, "a new run on Friday");
    let call = &s.shots[14];
    assert_eq!(call.overlay.as_ref().map(|o| (o.kind.as_str(), o.label.as_str())), Some(("phone_call", "Brody's Mom")));
    assert!(call.segments.is_empty());
    // a second pose takes over half-way, and talking stops there
    let again = b.scenes.shots[1].frames[0].clone();
    b.scenes.shots[1].frames.push(again);
    let shot = &b.spec(&StorytimeSettings::default()).shots[1];
    let switch = shot.switch_s.unwrap();
    close(switch, (shot.start_s + shot.end_s) / 2.0, 1e-3);
    assert!(shot.segments.iter().all(|x| x.end_s <= switch + 0.017));
}

// -- animated shots -------------------------------------------------------------------------------------------------------

#[test]
fn animated_shots_carry_their_sequence_emotes_and_tags() {
    let mut ep = week();
    ep.shots[0].characters[0].tag = "3.2".into();
    let mut b = animated(ep);
    let s = b.spec(&StorytimeSettings { camera_moves: true, ..Default::default() });
    for (shot, asked) in s.shots.iter().zip(&b.ep.shots) {
        let call = asked.overlay.kind == "phone_call";
        assert_eq!((shot.sequence.is_none(), shot.sequence_fps), (call, (!call).then_some(30)));
        assert!(shot.variants.is_empty() && shot.segments.is_empty() && shot.camera_move != "auto");
        let want = asked.characters.iter().filter(|c| !call && c.emote != "none").map(|c| (&c.id, &c.emote));
        assert!(shot.emotes.iter().map(|e| (&e.char, &e.kind)).eq(want));
    }
    assert_eq!([3, 26, 14].map(|i: usize| s.shots[i].camera_move.as_str()), ["push_in", "push_in", "none"]);
    let tags: Vec<_> = s.shots.iter().flat_map(|x| &x.tags).map(|g| (g.char.as_str(), g.text.as_str(), g.head.x)).collect();
    assert_eq!(tags, [(b.ep.shots[0].characters[0].id.as_str(), "3.2", 0.5)]);
    // moves are off by default: they upscale the frame
    assert!(b.spec(&StorytimeSettings::default()).shots.iter().all(|x| x.camera_move == "none"));
    // nobody's head found: nothing to pin things to
    b.scenes.shots.iter_mut().for_each(|x| x.anchors.clear());
    assert!(b.spec(&StorytimeSettings::default()).shots.iter().all(|x| x.emotes.is_empty() && x.tags.is_empty()));
}

#[test]
fn automatic_moves_are_stable_and_varied() {
    let first: Vec<_> = (0..40).map(|i| t::auto_move("story_x", i)).collect();
    assert!((0..40).map(|i| t::auto_move("story_x", i)).eq(first.iter().copied()));
    assert!(first.iter().all(|m| c::has(c::CAMERA_MOVES, m) && !["auto", "none"].contains(m)));
    assert!(first.iter().collect::<BTreeSet<_>>().len() >= 3 && first.iter().filter(|m| **m == "push_in").count() > 12);
}

// -- sounds ---------------------------------------------------------------------------------------------------------------

#[test]
fn every_catalog_sound_has_a_file_and_the_generators_rebuild_them_exactly() {
    let dir = tempfile::tempdir().unwrap();
    assert_eq!(sfx_gen::sfx_path("none", dir.path()), None);
    for name in c::SFX.iter().filter(|n| **n != "none") {
        assert!(sfx_gen::sfx_path(name, &sfx_gen::sfx_dir()).unwrap().is_file(), "{name}");
    }
    for (name, make) in sfx_gen::GENERATORS {
        let path = dir.path().join(format!("{name}.wav"));
        sfx_gen::write_sfx(make, &path).unwrap();
        assert!(std::fs::read(&path).unwrap() == std::fs::read(sfx_gen::sfx_dir().join(format!("{name}.wav"))).unwrap(), "{name}");
    }
}

#[test]
fn the_music_bed_loops_without_a_seam_or_a_swell() {
    let bed = music_gen::make_bed(4);
    let rate = music_gen::SR as usize;
    let n = bed[0].len();
    assert_eq!(n, (4.0 * music_gen::CHORD_S * rate as f64).round() as usize);
    assert_eq!(n * 30 % rate, 0, "whole video frames at 30 fps");
    let top = bed.iter().flatten().fold(0.0f64, |m, v| m.max(v.abs()));
    close(top, 10f64.powf(music_gen::PEAK_DBFS / 20.0), 1e-9);
    for side in &bed {
        let mut steps: Vec<f64> = side.windows(2).map(|w| (w[1] - w[0]).abs()).collect();
        steps.sort_by(f64::total_cmp);
        assert!((side[0] - side[n - 1]).abs() <= steps[(steps.len() as f64 * 0.999) as usize]);
    }
    let power = |k: usize| (k * rate..(k + 1) * rate).map(|i| bed[0][i].powi(2) + bed[1][i].powi(2)).sum::<f64>();
    let db: Vec<f64> = (0..n / rate).map(|k| 10.0 * power(k).log10()).collect();
    let (low, high) = db.iter().fold((f64::MAX, f64::MIN), |(l, h), v| (l.min(*v), h.max(*v)));
    assert!(high - low < 3.5);
}

#[test]
fn a_music_bed_is_picked_per_item_when_there_is_one() {
    let dir = tempfile::tempdir().unwrap();
    assert_eq!(t::pick_music("story_x", dir.path()), None);
    ["b.mp3", "a.wav", "c.mp3", "notes.txt"].iter().for_each(|n| std::fs::write(dir.path().join(n), "x").unwrap());
    let pick = |i: i32| t::pick_music(&format!("story_ep{i}"), dir.path()).unwrap();
    let picks: Vec<_> = (0..30).map(pick).collect();
    assert!((0..30).map(pick).eq(picks.iter().cloned()));
    assert!(picks.iter().collect::<BTreeSet<_>>().len() == 3 && picks.iter().all(|p| p.extension().unwrap() != "txt"));
    let b = built(week());
    let music = |st: StorytimeSettings| b.try_spec(&st, &Sounds { music: dir.path().into(), ..Default::default() }).unwrap();
    assert_eq!(music(StorytimeSettings { music_volume_db: -30.0, ..Default::default() }).music.unwrap().gain_db, -30.0);
    assert_eq!(music(StorytimeSettings { music_volume_db: f64::NEG_INFINITY, ..Default::default() }).music, None);
    assert!(t::pick_music("story_x", &Sounds::default().music).unwrap().metadata().unwrap().len() > 100_000);
    let mark = |w: &str| b.spec(&StorytimeSettings { watermark: w.into(), ..Default::default() }).watermark;
    assert_eq!((mark(" @yourroommatetv ").as_deref(), mark("  "), mark("")), (Some("@yourroommatetv"), None, None));
}

// -- the render step ------------------------------------------------------------------------------------------------------

fn settings() -> Settings {
    let mut s = Settings::default();
    s.render.node_bin = std::env::current_exe().unwrap().to_string_lossy().into_owned();
    s
}

/// Assemble with a renderer that always fails like this.
fn failing(b: &Built, stdout: &'static str, code: i32) -> SvpError {
    let mut tools = tools_with(move |_| finished(code, stdout, "boom at line 3"));
    tools.renderer_dir = renderer_dir(b.dir.path());
    assemble_episode(b.dir.path(), &b.ep, &bible(), &settings(), &tools).unwrap_err()
}

#[test]
fn the_same_render_failure_twice_is_permanent() {
    let b = built(sample());
    let oops = "{\"ok\":false,\"error\":\"frame 12 oops\"}\n";
    let first = failing(&b, oops, 1);
    assert!(first.is_retryable(), "{first}");
    has(&first.to_string(), &["oops"]);
    assert!(failing(&b, "{\"ok\":false,\"error\":\"other\"}", 1).is_retryable(), "a different failure may be retried");
    failing(&b, oops, 1);
    let again = failing(&b, "{\"ok\":false,\"error\":\"frame 99 oops\"}\n", 1); // numbers do not make it another failure
    assert!(again.is_permanent(), "{again}");
    has(&again.to_string(), &["twice"]);
    assert!(b.dir.path().join("story_spec.json").is_file() && !b.dir.path().join("final.mp4").exists());
    // "ok" without a video is a failure too
    has(&failing(&b, "{\"ok\":true}", 0).to_string(), &["did not produce"]);
}

#[test]
fn what_a_render_needs_is_checked_first() {
    let mut b = built(sample());
    let mut tools = tools_with(|_| Err(RunError::NotFound));
    let mut why = |b: &Built, dir: &Path| {
        tools.renderer_dir = dir.into();
        let e = assemble_episode(b.dir.path(), &b.ep, &bible(), &settings(), &tools).unwrap_err();
        assert!(e.is_permanent(), "{e}");
        e.to_string()
    };
    has(&why(&b, b.dir.path()), &["npm ci"]);
    let dir = renderer_dir(b.dir.path());
    has(&why(&b, &dir), &["node"]);
    let known = std::mem::replace(&mut b.ep.lines[0].speaker, "ghost".into());
    has(&why(&b, &dir), &["cast", "ghost"]);
    b.ep.lines[0].speaker = known;
    std::fs::remove_file(b.dir.path().join("scenes.json")).unwrap();
    has(&why(&b, &dir), &["scenes.json"]);
    std::fs::remove_file(b.dir.path().join("voice.json")).unwrap();
    has(&why(&b, &dir), &["voice.json"]);
}

#[test]
fn a_good_render_is_checked_and_kept() {
    if !has_ffmpeg() {
        return;
    }
    let b = built(sample());
    let dir = b.dir.path();
    let mut tools = tools();
    tools.renderer_dir = renderer_dir(dir);
    std::fs::write(dir.join("render_fail.txt"), "old").unwrap();
    let out = assemble_episode(dir, &b.ep, &bible(), &settings(), &tools).unwrap();
    assert_eq!(out, resolve(dir).join("final.mp4"));
    assert!(out.is_file() && dir.join("thumb.jpg").is_file() && !dir.join("render_fail.txt").exists());
    close(ffprobe(&out).unwrap().duration_s, b.voice.duration_s + t::TAIL_S, 0.2);
    // a render of the wrong length is refused
    let mut short = b.voice.clone();
    short.duration_s += 5.0;
    write_json_atomic(&dir.join("voice.json"), &short).unwrap();
    let old = out.clone();
    tools.run = Box::new(move |cmd, _| {
        let a = args(cmd);
        let to = |flag: &str| a[a.iter().position(|x| x == flag).unwrap() + 1].clone();
        std::fs::copy(&old, to("--out")).unwrap();
        std::fs::copy(old.with_file_name("thumb.jpg"), to("--thumb")).unwrap();
        finished(0, "{\"ok\":true}", "")
    });
    has(&assemble_episode(dir, &b.ep, &bible(), &settings(), &tools).unwrap_err().to_string(), &["duration"]);
}

#[test]
fn a_shot_may_hold_several_lines() {
    let mut ep = sample_json();
    let second = ep["shots"].as_array_mut().unwrap().remove(1);
    ep["shots"][0]["lines"] = json!([0, 1]);
    assert_eq!(second["lines"], json!([1]));
    for (i, s) in ep["shots"].as_array_mut().unwrap().iter_mut().enumerate() {
        s["index"] = json!(i);
    }
    let b = built(parse(&ep));
    assert_eq!(t::shot_windows(&b.ep, &b.voice).unwrap()[0], (0.0, b.voice.lines[2].start_s));
}
