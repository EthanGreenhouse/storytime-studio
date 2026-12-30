//! Procedural storytime sound effects (deterministic, no samples, no licences).
//!
//! `svp sfx-gen` writes every generated catalog SFX into `assets/sfx/<name>.wav`: mono, 48 kHz, 16-bit, peak -1 dBFS
//! (`whoosh.wav` is a recorded file, not generated).

use std::f64::consts::PI;
use std::path::{Path, PathBuf};

use rustfft::FftPlanner;
use rustfft::num_complex::Complex;

use super::nprandom::Generator;
use crate::audio::postprocess::write_pcm16;
use crate::core::error::{Result, SvpError};
use crate::core::num::str_list;
use crate::core::paths::repo_root;
use crate::storytime::catalog as c;

const SR: u32 = 48000;
const RATE: f64 = SR as f64;

type Sound = Vec<f64>;

fn samples(dur: f64) -> usize {
    (RATE * dur) as usize
}

/// A signal computed from time in seconds.
fn wave(dur: f64, f: impl Fn(f64) -> f64) -> Sound {
    (0..samples(dur)).map(|i| f(i as f64 / RATE)).collect()
}

fn noise(dur: f64, seed: u32) -> Sound {
    Generator::new(seed).standard_normal(samples(dur))
}

/// Scale the spectrum of a real signal by `gain(frequency in Hz)` (zero phase, circular).
pub(super) fn shape_spectrum(x: &[f64], rate: f64, gain: impl Fn(f64) -> f64) -> Sound {
    let n = x.len();
    let mut planner = FftPlanner::new();
    let mut spec: Vec<Complex<f64>> = x.iter().map(|v| Complex::new(*v, 0.0)).collect();
    planner.plan_fft_forward(n).process(&mut spec);
    for (k, v) in spec.iter_mut().enumerate() {
        *v *= gain(k.min(n - k) as f64 * rate / n as f64);
    }
    planner.plan_fft_inverse(n).process(&mut spec);
    spec.iter().map(|v| v.re / n as f64).collect()
}

/// Zero-phase band-pass (smooth skirts).
fn band(x: &[f64], lo: f64, hi: f64) -> Sound {
    shape_spectrum(x, RATE, |f| 1.0 / (1.0 + (lo / f.max(1.0)).powi(4)) / (1.0 + (f / hi).powi(4)))
}

fn lowpass(x: &[f64], hz: f64) -> Sound {
    band(x, 1.0, hz)
}

/// `x - floor(x)`, in `[0, 1)`.
pub(super) fn frac(x: f64) -> f64 {
    x.rem_euclid(1.0)
}

fn saw(phase: f64) -> f64 {
    2.0 * frac(phase) - 1.0
}

fn sin_cycles(phase: f64) -> f64 {
    (2.0 * PI * phase).sin()
}

/// Running phase (in cycles) of a frequency curve.
fn phase(freq: impl IntoIterator<Item = f64>) -> Sound {
    let mut sum = 0.0;
    freq.into_iter()
        .map(|f| {
            sum += f;
            sum / RATE
        })
        .collect()
}

fn env(t: f64, attack: f64, decay: f64) -> f64 {
    (t / attack.max(1e-4)).min(1.0) * (-t / decay).exp()
}

/// Multiply by a curve of time.
fn times(mut x: Sound, f: impl Fn(f64) -> f64) -> Sound {
    x.iter_mut().enumerate().for_each(|(i, v)| *v *= f(i as f64 / RATE));
    x
}

fn add(mut x: Sound, y: &[f64], gain: f64) -> Sound {
    x.iter_mut().zip(y).for_each(|(a, b)| *a += b * gain);
    x
}

/// Layered noise bands.
fn layers(dur: f64, seeds: std::ops::Range<u32>, lo: impl Fn(u32) -> f64, hi: f64) -> Sound {
    seeds.fold(vec![0.0; samples(dur)], |sum, s| add(sum, &band(&noise(dur, s), lo(s), hi), 1.0))
}

fn place(buf: &mut [f64], sig: &[f64], at_s: f64) {
    let i = (at_s * RATE) as usize;
    buf.iter_mut().skip(i).zip(sig).for_each(|(b, s)| *b += s);
}

/// Remove DC, fade the ends, peak at -1 dBFS.
fn finish(mut x: Sound) -> Vec<f32> {
    let mean = x.iter().sum::<f64>() / x.len() as f64;
    x.iter_mut().for_each(|v| *v -= mean);
    let (n_in, n_out) = ((0.002 * RATE) as usize, (0.008 * RATE) as usize);
    for (i, v) in x.iter_mut().take(n_in).enumerate() {
        *v *= i as f64 / (n_in - 1) as f64;
    }
    for (i, v) in x.iter_mut().rev().take(n_out).enumerate() {
        *v *= i as f64 / (n_out - 1) as f64;
    }
    let peak = x.iter().fold(1e-9f64, |m, v| m.max(v.abs()));
    let top = 10f64.powf(-1.0 / 20.0);
    x.iter().map(|v| (v / peak * top) as f32).collect()
}

/// Decaying partials: `(frequency, level, decay)`.
fn bell(dur: f64, partials: &[(f64, f64, f64)]) -> Sound {
    wave(dur, |t| partials.iter().map(|(f, a, d)| a * sin_cycles(f * t) * (-t / d).exp()).sum())
}

fn ding() -> Sound {
    bell(1.0, &[(1320.0, 1.0, 0.30), (2640.0, 0.35, 0.18), (3960.0, 0.12, 0.10), (1330.0, 0.5, 0.32)])
}

fn boing() -> Sound {
    let freq = wave(0.75, |t| 190.0 + 170.0 * sin_cycles(6.5 * t) * (-3.2 * t).exp() + 90.0 * (-6.0 * t).exp());
    let x = phase(freq).iter().map(|p| sin_cycles(*p) + 0.4 * sin_cycles(2.0 * p) + 0.15 * sin_cycles(3.0 * p)).collect();
    times(x, |t| (-2.6 * t).exp())
}

fn record_scratch() -> Sound {
    let voice = phase(wave(0.7, |t| 900.0 * (-t * 5.5).exp() + 60.0)).iter().map(|p| saw(*p)).collect();
    let voice = times(voice, |t| 0.6 * env(t, 0.005, 0.28));
    let hiss = times(band(&noise(0.7, 3), 500.0, 6000.0), |t| (0.55 + 0.45 * sin_cycles(38.0 * t)) * (-t / 0.3).exp());
    add(voice, &band(&hiss, 300.0, 7000.0), 0.9)
}

fn crowd_gasp() -> Sound {
    let n = layers(1.2, 1..5, |s| f64::from(450 + 40 * s), 2600.0);
    times(n, |t| {
        (t / 0.22).min(1.0).powf(1.5) * (-(t - 0.25).max(0.0) / 0.35).exp() * (0.6 + 0.4 * sin_cycles(2.0 * t))
    })
}

fn crowd_cheer() -> Sound {
    const DUR: f64 = 2.0;
    let mut rng = Generator::new(21);
    let bed = layers(DUR, 10..14, |_| 400.0, 3800.0);
    let mut claps = vec![0.0; samples(DUR)];
    let mut at: Vec<f64> = (0..70).map(|_| rng.uniform(0.1, DUR - 0.2)).collect();
    at.sort_by(f64::total_cmp);
    for at in at {
        let clap = times(band(&noise(0.03, (at * 1000.0) as u32), 1500.0, 6500.0), |t| (-t / 0.006).exp());
        place(&mut claps, &clap, at);
    }
    let mix = add(bed.iter().map(|v| v * 0.8).collect(), &claps, 1.6);
    times(mix, |t| (t / 0.35).min(1.0) * ((DUR - t) / 0.7).min(1.0))
}

fn laugh_track() -> Sound {
    const DUR: f64 = 1.9;
    let mut buf = vec![0.0; samples(DUR)];
    for k in 0..9u32 {
        let n = f64::from(k);
        let f0 = 205.0 - 7.0 * n + 10.0 * n.sin();
        let voiced: Sound = phase(wave(0.14, |t| f0 + 25.0 * (-t * 20.0).exp())).iter().map(|p| saw(*p)).collect();
        let ha = add(band(&voiced, 450.0, 1800.0), &band(&noise(0.14, 40 + k), 800.0, 3000.0), 0.5);
        place(&mut buf, &times(ha, |t| env(t, 0.012, 0.06) * (1.0 - 0.07 * n)), 0.08 + n * 0.17);
    }
    let crowd = times(band(&noise(DUR, 9), 350.0, 3000.0), |t| (t / 0.2).min(1.0) * (-(t - 0.5).max(0.0) / 0.9).exp());
    add(buf, &crowd, 0.18)
}

fn punch() -> Sound {
    let thump = phase(wave(0.35, |t| 40.0 + 130.0 * (-t * 28.0).exp())).iter().map(|p| sin_cycles(*p)).collect();
    let slap = times(band(&noise(0.35, 5), 300.0, 4500.0), |t| (-t / 0.025).exp());
    add(times(thump, |t| (-t / 0.09).exp()), &slap, 0.7)
}

fn glass_break() -> Sound {
    const DUR: f64 = 1.1;
    let mut rng = Generator::new(31);
    let mut x = times(band(&noise(DUR, 6), 2500.0, 14000.0), |t| (-t / 0.05).exp());
    let mut at: Vec<f64> = (0..38).map(|_| rng.uniform(0.0, 0.5)).collect();
    at.sort_by(f64::total_cmp);
    for at in at {
        let f = rng.uniform(2800.0, 9500.0);
        let decay = rng.uniform(0.02, 0.07);
        let level = rng.uniform(0.15, 0.5);
        place(&mut x, &bell(0.25, &[(f, level, decay)]), at);
    }
    x
}

fn siren() -> Sound {
    const DUR: f64 = 1.6;
    let ph = phase(wave(DUR, |t| 800.0 + 220.0 * sin_cycles(1.25 * t)));
    let x = ph.iter().map(|p| sin_cycles(*p) + 0.35 * sin_cycles(2.0 * p) + 0.12 * sin_cycles(3.0 * p)).collect();
    times(x, |t| (t / 0.08).min(1.0) * ((DUR - t) / 0.25).min(1.0))
}

fn cash_register() -> Sound {
    let mut buf = vec![0.0; samples(1.3)];
    place(&mut buf, &times(band(&noise(0.1, 8), 200.0, 2500.0), |t| 0.9 * (-t / 0.02).exp()), 0.0); // the "ka" clunk
    for (at, level) in [(0.14, 0.9), (0.30, 0.7)] {
        // the double bell
        let ring = bell(0.9, &[(2350.0, 1.0, 0.25), (3150.0, 0.6, 0.18), (4700.0, 0.3, 0.10)]);
        place(&mut buf, &times(ring, |_| level), at);
    }
    buf
}

fn fart() -> Sound {
    const DUR: f64 = 0.6;
    let freq = wave(DUR, |t| 95.0 - 38.0 * t / DUR + 9.0 * sin_cycles(23.0 * t) + 4.0 * sin_cycles(61.0 * t));
    let buzz = times(phase(freq).iter().map(|p| saw(*p)).collect(), |t| 0.7 + 0.3 * sin_cycles(31.0 * t));
    let x = lowpass(&add(buzz, &band(&noise(DUR, 13), 80.0, 900.0), 0.35), 1100.0);
    times(x, |t| (t / 0.03).min(1.0) * ((DUR - t) / 0.12).min(1.0))
}

fn heartbeat() -> Sound {
    let mut buf = vec![0.0; samples(1.7)];
    for base in [0.0, 0.85] {
        for (off, f, level) in [(0.0, 62.0, 1.0), (0.22, 52.0, 0.75)] {
            let beat = phase(wave(0.25, |t| f + 40.0 * (-t * 30.0).exp())).iter().map(|p| sin_cycles(*p)).collect();
            place(&mut buf, &times(beat, |t| (-t / 0.07).exp() * level), base + off);
        }
    }
    buf
}

fn dramatic_sting() -> Sound {
    const DUR: f64 = 1.8;
    let mut x = vec![0.0; samples(DUR)];
    for (f, level) in [(55.0, 1.0), (110.0, 0.9), (164.8, 0.6), (220.0, 0.6), (277.2, 0.35)] {
        for detune in [0.996, 1.004] {
            let ph = phase(std::iter::repeat_n(f * detune, samples(DUR)));
            x = add(x, &ph.iter().map(|p| saw(*p)).collect::<Sound>(), level);
        }
    }
    let hit = times(band(&noise(DUR, 17), 100.0, 3000.0), |t| (-t / 0.06).exp());
    add(times(lowpass(&x, 2400.0), |t| env(t, 0.01, 0.55)), &hit, 1.5)
}

fn phone_buzz() -> Sound {
    const DUR: f64 = 0.85;
    let gate = |t: f64| if t % 0.4 < 0.26 && t < 0.8 { 1.0 } else { 0.0 };
    let x = wave(DUR, |t| {
        (sin_cycles(165.0 * t) + 0.5 * saw(165.0 * t) + 0.25 * sin_cycles(330.0 * t))
            * (0.75 + 0.25 * sin_cycles(55.0 * t))
            * gate(t)
            * env(t % 0.4, 0.008, 5.0)
    });
    add(lowpass(&x, 1800.0), &times(band(&noise(DUR, 19), 800.0, 3000.0), gate), 0.15)
}

type MakeSound = fn() -> Sound;

pub const GENERATORS: [(&str, MakeSound); 14] = [
    ("ding", ding),
    ("boing", boing),
    ("record_scratch", record_scratch),
    ("crowd_gasp", crowd_gasp),
    ("crowd_cheer", crowd_cheer),
    ("laugh_track", laugh_track),
    ("punch", punch),
    ("glass_break", glass_break),
    ("siren", siren),
    ("cash_register", cash_register),
    ("fart", fart),
    ("heartbeat", heartbeat),
    ("dramatic_sting", dramatic_sting),
    ("phone_buzz", phone_buzz),
];

pub fn sfx_dir() -> PathBuf {
    repo_root().join("assets").join("sfx")
}

/// File for a catalog SFX name (`None` for `"none"`); the file may not exist.
pub fn sfx_path(name: &str, dir: &Path) -> Option<PathBuf> {
    (name != "none").then(|| dir.join(format!("{name}.wav")))
}

/// Write one generated sound.
pub fn write_sfx(make: MakeSound, path: &Path) -> Result<()> {
    let pcm: Vec<i16> = finish(make()).iter().map(|v| (v.clamp(-1.0, 1.0) * 32767.0) as i16).collect();
    Ok(write_pcm16(path, &pcm, 1, SR)?)
}

/// `svp sfx-gen`: write every generated sound into `dir`.
pub fn generate_all(dir: &Path) -> Result<()> {
    for (name, make) in GENERATORS {
        let path = dir.join(format!("{name}.wav"));
        write_sfx(make, &path)?;
        println!("wrote {}", path.display());
    }
    let missing: Vec<&&str> = c::SFX.iter().filter(|n| sfx_path(n, dir).is_some_and(|p| !p.is_file())).collect();
    if missing.is_empty() { Ok(()) } else { Err(SvpError::Permanent(format!("catalog SFX without a file: {}", str_list(&missing)))) }
}
