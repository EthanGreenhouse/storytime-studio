//! Storytime voice: one Kokoro synth per script line -> `voice.wav` + `voice.json` ([`VoiceTrack`]).
//!
//! Each line is spoken in its speaker's voice (narrator = bible narrator voice, characters and guests = their
//! CharacterSpec), or with `bible.one_voice` every line in the narrator's voice, storytime style. Lines play back to back
//! with `pause_after_s` of silence between them, after a short lead-in of silence. Word timings come from the engine
//! (Kokoro KPipeline); without them the line is aligned with whisper, and if that is unavailable too the words are spread
//! evenly. Every line and the whole track are loudness-normalised (~-16 LUFS).

use std::path::{Path, PathBuf};

use crate::audio::align::{Timed, align_to_script};
use crate::audio::levels::integrated_lufs;
use crate::audio::normalize::{Pronunciations, load_pronunciations, spoken_text, to_spoken};
use crate::audio::postprocess::{TARGET_LUFS, normalize_loudness, trim_silence, write_wav};
use crate::audio::speech::TtsEngine;
use crate::core::error::{Result, SvpError};
use crate::core::io::write_json_atomic;
use crate::core::logging;
use crate::core::num::{first_chars, quoted, round_to};
use crate::core::tools::Tools;
use crate::storytime::catalog as c;
use crate::storytime::models::{Episode, LineTime, SeriesBible, VoiceTrack, WordTime};

pub const SAMPLE_RATE: u32 = 24000;
const RATE: f64 = SAMPLE_RATE as f64;
pub const LEAD_IN_S: f64 = 0.25;
const SAMPLE_TEXT: &str = "At Hollis State, every time you lie, your GPA drops a tenth of a point. Brody has a 0.3.";
const SAMPLE_SPEED: f64 = 1.08;

/// One spoken line: mono audio at [`SAMPLE_RATE`] and the time of every script word in it.
pub struct Piece {
    pub audio: Vec<f32>,
    pub words: Vec<Timed>,
}

/// `(kokoro voice, speed)` for a line speaker. With `bible.one_voice` the narrator voices every line; the speaker must still
/// be known (it drives the mouths).
pub fn voice_for<'a>(speaker: &str, episode: &'a Episode, bible: &'a SeriesBible) -> Result<(&'a str, f64)> {
    let narrator = (bible.narrator_voice.as_str(), bible.narrator_speed);
    if speaker == "narrator" {
        return Ok(narrator);
    }
    match bible.cast.iter().chain(&episode.guests).find(|c| c.id == speaker) {
        Some(_) if bible.one_voice => Ok(narrator),
        Some(c) => Ok((&c.voice, c.speed)),
        None => Err(SvpError::Permanent(format!(
            "line speaker {} is not the narrator, in the cast or a guest", quoted(speaker)
        ))),
    }
}

/// Word times of a line the engine gave none for (empty when recognition is unavailable).
fn recognize(engine: &mut dyn TtsEngine, audio: &[f32]) -> Result<Vec<Timed>> {
    let tmp = tempfile::Builder::new().prefix("svp_story_voice_").tempdir()?;
    let wav = tmp.path().join("line.wav");
    write_wav(&wav, audio, SAMPLE_RATE)?;
    Ok(engine.recognize(&wav))
}

/// One line: trimmed, loudness-normalised audio and its word times.
pub fn synth_line(engine: &mut dyn TtsEngine, pron: &Pronunciations, text: &str, voice: &str, speed: f64) -> Result<Piece> {
    let script = to_spoken(text, pron);
    if script.is_empty() {
        return Err(SvpError::Permanent(format!("line has no speakable words: {}", quoted(text))));
    }
    let speech = engine.synthesize(&spoken_text(&script), voice, speed)?;
    if speech.sample_rate != SAMPLE_RATE {
        return Err(SvpError::Permanent(format!("the speech engine gave {} Hz audio, not {SAMPLE_RATE}", speech.sample_rate)));
    }
    let (trimmed, offset) = trim_silence(&speech.samples, SAMPLE_RATE);
    let audio = normalize_loudness(trimmed, SAMPLE_RATE, TARGET_LUFS);
    if audio.is_empty() {
        return Err(SvpError::Permanent(format!("TTS produced silence for {}", quoted(first_chars(text, 60)))));
    }
    let timed = match speech.words {
        Some(words) => words.into_iter().map(|(w, s, e)| (w, s - offset, e - offset)).collect(),
        None => recognize(engine, &audio)?,
    };
    let words = align_to_script(&script, &timed, audio.len() as f64 / RATE);
    Ok(Piece { audio, words })
}

/// Lay synthesized lines on a timeline (lead-in, line, `pause_after_s`, ...) and normalise the whole track.
pub fn build_track(pieces: &[Piece], episode: &Episode) -> (Vec<f32>, VoiceTrack) {
    let mut track = vec![0.0f32; (LEAD_IN_S * RATE) as usize];
    let mut lines = Vec::new();
    for (i, (line, piece)) in episode.lines.iter().zip(pieces).enumerate() {
        if i > 0 {
            let pause = episode.lines[i - 1].pause_after_s;
            track.resize(track.len() + (pause * RATE) as usize, 0.0);
        }
        let start = track.len() as f64 / RATE;
        track.extend(&piece.audio);
        let word = |(w, s, e): &Timed| WordTime {
            word: w.clone(),
            start_s: round_to(start + s, 4),
            end_s: round_to(start + e, 4),
        };
        lines.push(LineTime {
            index: line.index,
            speaker: line.speaker.clone(),
            start_s: round_to(start, 4),
            end_s: round_to(track.len() as f64 / RATE, 4),
            words: piece.words.iter().map(word).collect(),
        });
    }
    let track = normalize_loudness(&track, SAMPLE_RATE, TARGET_LUFS);
    let duration_s = round_to(track.len() as f64 / RATE, 4);
    (track, VoiceTrack { audio: "voice.wav".into(), duration_s, lines })
}

/// Write `voice.wav` and `voice.json` into `item_dir`.
pub fn synthesize(item_dir: &Path, episode: &Episode, bible: &SeriesBible, tools: &Tools) -> Result<VoiceTrack> {
    let plan: Vec<_> = episode
        .lines
        .iter()
        .map(|l| voice_for(&l.speaker, episode, bible).map(|(voice, speed)| (&l.text, voice, speed)))
        .collect::<Result<_>>()?;
    let pron = load_pronunciations()?;
    let pieces: Vec<Piece> = tools.on_gpu(|| {
        tools.speak(|e| plan.iter().map(|(text, voice, speed)| synth_line(e, &pron, text, voice, *speed)).collect::<Result<_>>())
    })??;
    let (track, voice) = build_track(&pieces, episode);
    write_wav(&item_dir.join(&voice.audio), &track, SAMPLE_RATE)?;
    write_json_atomic(&item_dir.join("voice.json"), &voice)?;
    logging::info("svp.storytime.voice", &format!(
        "voice: {} lines, {:.1}s, {:.1} LUFS", voice.lines.len(), voice.duration_s, integrated_lufs(&track, SAMPLE_RATE)
    ));
    Ok(voice)
}

/// Say the sample text in every catalog voice: `<out_dir>/<voice>.wav` (the owner picks a narrator from these).
pub fn render_samples(out_dir: &Path, tools: &Tools) -> Result<Vec<PathBuf>> {
    let pron = load_pronunciations()?;
    let sample = |engine: &mut dyn TtsEngine, voice: &str, about: &str| {
        let audio = synth_line(engine, &pron, SAMPLE_TEXT, voice, SAMPLE_SPEED)?.audio;
        let path = out_dir.join(format!("{voice}.wav"));
        write_wav(&path, &audio, SAMPLE_RATE)?;
        println!("{voice:10} {about:22} {:.1}s -> {}", audio.len() as f64 / RATE, path.display());
        Ok(path)
    };
    tools.on_gpu(|| tools.speak(|e| c::VOICES.iter().map(|(voice, about)| sample(e, voice, about)).collect()))?
}
