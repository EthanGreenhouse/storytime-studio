//! Procedural music bed for storytime episodes (deterministic, no samples, no licences).
//!
//! `svp music-gen` writes `assets/music/storytime/soft_bed.mp3`: a calm lo-fi pad that sits under the narrator. Slow
//! four-chord progression (Fmaj7 - Em7 - Dm7 - Cmaj7, two bars each at 72 BPM), soft detuned sine/triangle pads with long
//! attacks and releases, a quiet sine bass per chord, a gentle low-pass. No drums, no melody: nothing percussive or tuneful
//! competes with a speaking voice.
//!
//! The loop is 80 s (12 chords = 3 rounds of the progression; rounds 2 and 3 add a soft 9th on top), exactly 2400 video
//! frames at 30 fps, so Remotion's `<Html5Audio loop>` restarts it on a frame boundary. Every note is written into a
//! circular buffer (a release that runs past the end wraps round to the start) and the low-pass is a circular FFT filter, so
//! the last sample flows straight into the first: the seam has no click and no gap. Peak -3 dBFS; the mix gain
//! (`storytime.music_volume_db`) sets the level under the voice.

use std::f64::consts::{FRAC_PI_2, PI};
use std::path::{Path, PathBuf};

use super::nprandom::Generator;
use super::sfx_gen::{frac, shape_spectrum};
use crate::audio::postprocess::write_pcm16;
use crate::core::error::{Result, SvpError};
use crate::core::num::round_int;
use crate::core::paths::repo_root;
use crate::core::process::ffmpeg;

pub const SR: u32 = 44100;
const RATE: f64 = SR as f64;
const BPM: f64 = 72.0;
const BARS_PER_CHORD: f64 = 2.0;
/// 6.667 s = 294000 samples = 200 frames at 30 fps
pub const CHORD_S: f64 = BARS_PER_CHORD * 4.0 * 60.0 / BPM;
pub const PEAK_DBFS: f64 = -3.0;

/// (bass, pad voicing, soft colour note) as MIDI numbers; descending, smooth voice leading, all in C major. The colour note
/// sounds an octave up, from the second round on.
const PROGRESSION: [(i32, [i32; 4], i32); 4] = [
    (41, [53, 57, 60, 64], 67), // Fmaj7  (+ G4, the 9th)
    (40, [52, 55, 59, 62], 67), // Em7   (+ G4: the 9th, F#, is out of key; the 3rd stays open)
    (38, [50, 53, 57, 60], 64), // Dm7   (+ E4, the 9th)
    (36, [48, 55, 59, 64], 62), // Cmaj7 (+ D4, the 9th)
];

/// Left and right channels.
pub type Stereo = [Vec<f64>; 2];

fn hz(midi: f64) -> f64 {
    440.0 * 2f64.powf((midi - 69.0) / 12.0)
}

/// Triangle wave, phase in cycles.
fn triangle(phase: f64) -> f64 {
    4.0 * (frac(phase) - 0.5).abs() - 1.0
}

/// Fade in, hold, fade out over `n` samples: quarter-sine ramps, so an attack and a release of the same length crossfade at
/// constant power (no dip).
fn envelope(i: usize, n: usize, ramp: usize) -> f64 {
    let at = |k: usize| FRAC_PI_2 * k as f64 / ramp as f64;
    let rise = if i < ramp { at(i).sin() } else { 1.0 };
    if i >= n - ramp { rise * at(i - (n - ramp)).cos() } else { rise }
}

/// Add a note of `n` samples from sample `start`, wrapping round the end (the loop is circular).
fn add_note(buf: &mut Stereo, start: i64, n: usize, ramp: usize, note: impl Fn(f64) -> (f64, f64)) {
    let total = buf[0].len();
    let mut at = start.rem_euclid(total as i64) as usize;
    for i in 0..n {
        let (left, right) = note(i as f64 / RATE);
        let e = envelope(i, n, ramp);
        buf[0][at] += left * e;
        buf[1][at] += right * e;
        at = if at + 1 == total { 0 } else { at + 1 };
    }
}

/// One pad note, stereo: three slightly detuned voices (sine + a little triangle) spread left/right.
fn pad_note(midi: i32, rng: &mut Generator, level: f64) -> impl Fn(f64) -> (f64, f64) + use<> {
    let voices = [(-4.0, 0.25), (0.0, 0.5), (4.0, 0.75)]
        .map(|(cents, pan): (f64, f64)| (hz(f64::from(midi) + cents / 100.0), rng.random(), (pan * FRAC_PI_2).sin_cos()));
    move |t| {
        let (mut left, mut right) = (0.0, 0.0);
        for (f, offset, (sin, cos)) in voices {
            let ph = f * t + offset;
            let v = 0.75 * (2.0 * PI * ph).sin() + 0.25 * triangle(ph);
            left += v * cos;
            right += v * sin;
        }
        (left * level / 3.0, right * level / 3.0)
    }
}

/// Round sine bass (plus a touch of 2nd harmonic so small speakers hint at it), centred, slowly fading.
fn bass_note(midi: i32, rng: &mut Generator, level: f64) -> impl Fn(f64) -> (f64, f64) + use<> {
    let (f, offset) = (hz(f64::from(midi)), rng.random());
    move |t| {
        let ph = f * t + offset;
        let v = ((2.0 * PI * ph).sin() + 0.25 * (4.0 * PI * ph).sin()) * (0.85 + 0.15 * (-t / 3.0).exp());
        let v = v * level * 0.5f64.sqrt();
        (v, v)
    }
}

/// The loop, peak at [`PEAK_DBFS`]; `chords` x 6.667 s long.
pub fn make_bed(chords: usize) -> Stereo {
    let mut rng = Generator::new(7);
    let chord_n = round_int(CHORD_S * RATE) as usize;
    let mut buf = [vec![0.0; chord_n * chords], vec![0.0; chord_n * chords]];
    let xfade = 2 * SR as usize; // chord-to-chord crossfade, centred on the bar line
    let bass_xfade = round_int(0.6 * RATE) as usize; // the bass changes quicker
    for i in 0..chords {
        let (bass, voicing, colour) = PROGRESSION[i % PROGRESSION.len()];
        let round = i / PROGRESSION.len();
        let bar = (i * chord_n) as i64;
        let n = chord_n + xfade; // this chord's release overlaps the next chord's attack exactly
        let start = bar - (xfade / 2) as i64;
        for (k, midi) in voicing.into_iter().enumerate() {
            add_note(&mut buf, start, n, xfade, pad_note(midi, &mut rng, if k > 0 { 0.22 } else { 0.26 }));
        }
        if round >= 1 {
            // later rounds open up with a soft 9th on top
            add_note(&mut buf, start, n, xfade, pad_note(colour + 12, &mut rng, if round == 1 { 0.07 } else { 0.055 }));
        }
        let note = bass_note(bass, &mut rng, 0.30);
        add_note(&mut buf, bar - (bass_xfade / 2) as i64, chord_n + bass_xfade, bass_xfade, note);
    }
    // gentle second-order-like low-pass at 1500 Hz and high-pass at 45 Hz
    let tone = |f: f64| (1.0 / (1.0 + (f / 1500.0).powi(4)).sqrt()) * (1.0 / (1.0 + (45.0 / f.max(1e-9)).powi(4)).sqrt());
    let mut bed = buf.map(|ch| shape_spectrum(&ch, RATE, tone));
    let peak = bed.iter().flatten().fold(0.0f64, |m, v| m.max(v.abs()));
    let gain = 10f64.powf(PEAK_DBFS / 20.0) / peak;
    bed.iter_mut().flatten().for_each(|v| *v *= gain);
    bed
}

fn write_bed_wav(path: &Path, bed: &Stereo) -> Result<()> {
    let to_i16 = |v: f64| (v.clamp(-1.0, 1.0) * 32767.0).round_ties_even() as i16;
    let pcm: Vec<i16> = bed[0].iter().zip(&bed[1]).flat_map(|(l, r)| [to_i16(*l), to_i16(*r)]).collect();
    Ok(write_pcm16(path, &pcm, 2, SR)?)
}

pub fn default_out() -> PathBuf {
    repo_root().join("assets/music/storytime/soft_bed.mp3")
}

/// `svp music-gen`: write the bed to `out` (`.wav`, or anything ffmpeg encodes as MP3).
pub fn generate(out: &Path, chords: usize) -> Result<()> {
    let bed = make_bed(chords);
    if out.extension().is_some_and(|e| e.eq_ignore_ascii_case("wav")) {
        write_bed_wav(out, &bed)?;
    } else {
        if let Some(parent) = out.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let tmp = tempfile::tempdir()?;
        let wav = tmp.path().join("bed.wav");
        write_bed_wav(&wav, &bed)?;
        let mut args = vec!["-i".to_string(), wav.to_string_lossy().into_owned()];
        args.extend(["-c:a", "libmp3lame", "-b:a", "160k", "-map_metadata", "-1"].map(String::from));
        args.push(out.to_string_lossy().into_owned());
        ffmpeg(&args)?.map_err(|e| SvpError::Other(format!("ffmpeg could not write {}: {e}", out.display())))?;
    }
    println!("wrote {} ({:.2} s)", out.display(), bed[0].len() as f64 / RATE);
    Ok(())
}
