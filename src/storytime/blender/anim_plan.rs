//! Animation plan for one shot. `blender/scene_builder.py` only applies the numbers.
//!
//! For every frame of a shot (`frame_count = ceil(window * fps)`, frame k at `start + k / fps`) and every character in it:
//!
//! * `mouth`  0 closed | 1 half | 2 open, from the character's own words ([`mouth_frames`]); narrator lines never move a
//!   mouth,
//! * `blink`  0/1, every 2.5-5 s, 2-3 frames,
//! * `head`   `[pitch, roll, yaw]` degrees ADDED to the pose's neck rotation (+pitch = chin down),
//! * `torso`  `[pitch, roll, yaw]` degrees added to the torso (+pitch = leans toward the camera),
//! * `body`   `[dx, dy, dz]` metres added to the body (character space; dz up),
//! * `breath` fractional chest scale added to 1,
//! * `arm`    `[shoulder, elbow]` degrees swing of one arm (`arm_side` -1/+1, 0 = none) for the gesture motion.
//!
//! Every channel is exactly 0 at frame 0, so frame 0 looks like the still, and every signal is smooth (eased starts, no
//! steps), so nothing pops. Randomness is deterministic: `crc32(item_id, shot, char)`.

use std::f64::consts::{PI, TAU};

use indexmap::IndexMap;
use serde::Serialize;

use crate::core::num::{round_int, round_to};
use crate::core::pyrandom::Random;
use crate::storytime::assemble::timeline::{Span, mouth_frames};
use crate::storytime::models::{Episode, Shot, VoiceTrack};

const BLINK_FIRST_S: (f64, f64) = (0.6, 2.8);
const BLINK_EVERY_S: (f64, f64) = (2.5, 5.0);

const SEATED: [&str; 5] = ["sit", "typing", "sleep", "kneel", "cower"];
/// arms hang free (an arm swing would not drag a held prop along)
const GESTURE_POSES: [&str; 2] = ["stand", "sit"];
/// gaps between words shorter than this keep the head bob going
const SPEAK_HOLD_S: f64 = 0.14;

// bounds the tests (and the Blender side) rely on
pub const HEAD_MAX: f64 = 35.0;
pub const TORSO_MAX: f64 = 16.0;
pub const BODY_MAX: f64 = 0.14;
pub const BREATH_MAX: f64 = 0.03;
pub const ARM_MAX: f64 = 70.0;

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct CharPlan {
    pub motion: String,
    pub arm_side: i32,
    pub mouth: Vec<u8>,
    pub blink: Vec<u8>,
    pub head: Vec<[f64; 3]>,
    pub torso: Vec<[f64; 3]>,
    pub body: Vec<[f64; 3]>,
    pub breath: Vec<f64>,
    pub arm: Vec<[f64; 2]>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ShotPlan {
    pub fps: i64,
    pub frame_count: usize,
    pub start_s: f64,
    pub chars: IndexMap<String, CharPlan>,
}

pub fn frame_count(window: Span, fps: i64) -> usize {
    round_to((window.1 - window.0) * fps as f64, 6).ceil().max(1.0) as usize
}

// -- easing helpers -------------------------------------------------------------------------------------------------------

/// 0 before `t0`, eases to 1 over `dur` seconds.
fn ramp(t: f64, t0: f64, dur: f64) -> f64 {
    let x = ((t - t0) / dur).clamp(0.0, 1.0);
    x * x * (3.0 - 2.0 * x)
}

/// Eased 0 -> 1 -> hold -> 0 window starting at `t0`.
fn pulse(t: f64, t0: f64, rise: f64, hold: f64, fall: f64) -> f64 {
    ramp(t, t0, rise) * (1.0 - ramp(t, t0 + rise + hold, fall))
}

/// `sin(w t + p) - sin(p)`: a random-phase oscillation that is exactly 0 at t=0 (so frame 0 is the rest pose).
fn wave(t: f64, freq: f64, phase: f64) -> f64 {
    (TAU * freq * t + phase).sin() - phase.sin()
}

// -- channel builders -----------------------------------------------------------------------------------------------------

/// The channel values of one frame of one character, summed up over the motions.
#[derive(Default, Clone)]
struct Frame {
    head: [f64; 3],
    torso: [f64; 3],
    body: [f64; 3],
    breath: f64,
    arm: [f64; 2],
}

fn add<const N: usize>(channel: &mut [f64; N], values: [f64; N]) {
    channel.iter_mut().zip(values).for_each(|(c, v)| *c += v);
}

/// One shot's frames for a character, and what the motions need to know.
struct Track<'a> {
    frames: Vec<Frame>,
    times: &'a [f64],
    /// shot length in seconds
    length: f64,
    seated: bool,
    rng: Random,
}

impl Track<'_> {
    /// Breathing, slow sway, and an occasional head tilt (2-5 deg, eased in, held, eased out).
    fn idle(&mut self) {
        let amp = if self.seated { 0.6 } else { 1.0 };
        let rng = &mut self.rng;
        let (pb, ps, py) = (rng.uniform(3.0, 4.0), rng.uniform(4.4, 6.2), rng.uniform(5.5, 8.0));
        let ph: [f64; 3] = std::array::from_fn(|_| rng.uniform(0.0, TAU));
        let mut tilts = Vec::new();
        let mut t = rng.uniform(0.5, 1.6);
        let horizon = self.times.last().map_or(0.0, |t| t + 1.0);
        while t < horizon {
            let dur = rng.uniform(1.4, 2.3);
            let angle = rng.choice(&[-1.0, 1.0]) * rng.uniform(2.0, 5.0);
            tilts.push((t, dur, angle));
            t += rng.uniform(2.6, 4.6);
        }
        for (f, &t) in self.frames.iter_mut().zip(self.times) {
            f.breath += 0.011 * amp * (wave(t, 1.0 / pb, ph[0]) * 0.5);
            let sway = wave(t, 1.0 / ps, ph[1]);
            add(&mut f.torso, [0.5 * amp * wave(t, 1.0 / (ps * 0.8), ph[2]), 1.1 * amp * sway, 0.0]);
            add(&mut f.body, [0.012 * amp * sway, 0.0, 0.004 * amp * wave(t, 1.0 / pb, ph[0])]);
            add(&mut f.head, [0.5 * amp * wave(t, 1.0 / py, ph[1]), 0.0, 1.2 * amp * wave(t, 1.0 / py, ph[2])]);
            for (t0, dur, a) in &tilts {
                let e = pulse(t, *t0, dur * 0.35, dur * 0.3, dur * 0.35);
                add(&mut f.head, [0.0, a * e * amp, 0.45 * a * e * amp]);
            }
        }
    }

    /// Head bob while the character speaks.
    fn talk_bob(&mut self, words: &[Span]) {
        let speaking = speaking_envelope(self.times, words);
        let rate = self.rng.uniform(2.3, 3.0);
        for ((f, &t), e) in self.frames.iter_mut().zip(self.times).zip(speaking) {
            if e <= 1e-4 {
                continue;
            }
            let w = (TAU * rate * t).sin();
            let (roll, yaw) = ((TAU * rate * 0.5 * t).sin(), (TAU * 0.45 * rate * t).sin());
            add(&mut f.head, [1.44 * e * w, 0.6 * e * roll, 0.96 * e * yaw]);
            add(&mut f.body, [0.0, 0.0, 0.0042 * e * w]);
            add(&mut f.torso, [0.3 * e * w, 0.0, 0.0]);
        }
    }

    /// Add a catalog motion (`idle` adds nothing); `false` when the name has no animation.
    fn motion(&mut self, name: &str) -> bool {
        let (seated, length) = (self.seated, self.length);
        let rng = &mut self.rng;
        let frames = self.frames.iter_mut().zip(self.times.iter().copied());
        match name {
            "idle" => {}
            "nod" => {
                let t0 = rng.uniform(0.25, 0.5);
                for (f, t) in frames {
                    let mut v = 0.0f64;
                    for j in 0..=(length / 2.6) as i32 {
                        for n in 0..2 {
                            let s = t0 + f64::from(j) * 2.6 + f64::from(n) * 0.62;
                            if (s..=s + 0.52).contains(&t) {
                                v = v.max(0.5 - 0.5 * (TAU * (t - s) / 0.52).cos());
                            }
                        }
                    }
                    add(&mut f.head, [11.0 * v, 0.0, 0.0]);
                    add(&mut f.torso, [1.4 * v, 0.0, 0.0]);
                }
            }
            "shake_head" => {
                let t0 = rng.uniform(0.2, 0.4);
                for (f, t) in frames {
                    let mut v = 0.0;
                    for j in 0..=(length / 2.8) as i32 {
                        let s = t0 + f64::from(j) * 2.8;
                        if (s..=s + 1.7).contains(&t) {
                            let u = (t - s) / 1.7;
                            v += (TAU * 2.5 * u).sin() * (PI * u).sin(); // 2.5 swings, faded at both ends
                        }
                    }
                    add(&mut f.head, [0.0, 2.0 * v, 15.0 * v]);
                    add(&mut f.torso, [0.0, 0.0, 2.0 * v]);
                }
            }
            "tilt" => {
                let sign = rng.choice(&[-1.0, 1.0]);
                for (f, t) in frames {
                    let e = ramp(t, 0.15, 0.5);
                    add(&mut f.head, [1.5 * e, sign * 11.0 * e, sign * 3.0 * e]);
                    add(&mut f.torso, [0.0, sign * 1.5 * e, 0.0]);
                }
            }
            "bounce" => {
                let rate = rng.uniform(1.6, 1.9);
                let amp = if seated { 0.4 } else { 1.0 };
                for (f, t) in frames {
                    let e = ramp(t, 0.0, 0.35);
                    let hop = (PI * rate * t).sin().abs();
                    add(&mut f.body, [0.0, 0.0, 0.055 * amp * e * hop]);
                    add(&mut f.torso, [1.5 * e * (TAU * rate * t).sin(), 0.0, 0.0]);
                    add(&mut f.head, [0.0, 2.5 * e * (PI * rate * t).sin(), 0.0]);
                    f.breath += 0.008 * e * (hop - 0.64);
                }
            }
            "slump" => {
                for (f, t) in frames {
                    let e = ramp(t, 0.1, 0.9);
                    add(&mut f.head, [21.0 * e, 0.0, 0.0]);
                    add(&mut f.torso, [7.0 * e, 0.0, 0.0]);
                    add(&mut f.body, [0.0, 0.0, if seated { -0.03 } else { -0.055 } * e]);
                    f.breath += -0.006 * e;
                }
            }
            "tremble" => {
                for (k, (f, t)) in frames.enumerate() {
                    let e = ramp(t, 0.0, 0.3);
                    let side = if k % 2 == 1 { 1.0 } else { -1.0 };
                    let a = side * rng.uniform(0.6, 1.0) * e;
                    let b = rng.uniform(-1.0, 1.0) * e;
                    add(&mut f.body, [0.007 * a, 0.0, 0.003 * b]);
                    add(&mut f.torso, [0.0, 0.7 * a, 0.0]);
                    add(&mut f.head, [0.4 * b, -a, 0.5 * b]);
                }
            }
            "look_around" => {
                let sign = rng.choice(&[-1.0, 1.0]);
                let period = rng.uniform(3.0, 3.6);
                for (f, t) in frames {
                    let e = ramp(t, 0.0, 0.6);
                    let w = (TAU * t / period).sin();
                    add(&mut f.head, [-e * w.abs(), 0.0, sign * 24.0 * e * w]);
                    add(&mut f.torso, [0.0, 0.0, sign * 4.0 * e * w]);
                }
            }
            "lean_in" => {
                for (f, t) in frames {
                    let e = ramp(t, 0.1, 0.9);
                    add(&mut f.torso, [8.0 * e, 0.0, 0.0]);
                    add(&mut f.head, [-3.0 * e, 0.0, 0.0]);
                    add(&mut f.body, [0.0, -0.07 * e, 0.0]);
                }
            }
            "gesture" => {
                let period = rng.uniform(1.5, 1.9);
                let t0 = rng.uniform(0.2, 0.5);
                for (f, t) in frames {
                    // one gesture per period: swing up, flick, settle
                    let u = if t >= t0 { ((t - t0) % period) / period } else { 1.0 };
                    let v = if u < 0.8 { (PI * (u / 0.8).min(1.0)).sin().powi(2) } else { 0.0 };
                    let flick = (TAU * 2.0 * (t - t0).max(0.0)).sin() * v;
                    add(&mut f.arm, [36.0 * v + 6.0 * flick, 40.0 * v + 10.0 * flick]);
                    add(&mut f.torso, [0.0, 0.0, 2.5 * v]);
                    add(&mut f.head, [2.0 * v, 0.0, 0.0]);
                }
            }
            _ => return false,
        }
        true
    }
}

/// 0..1, smoothed: 1 while the character is mid-speech (short gaps bridged), eases in/out over ~0.15 s.
fn speaking_envelope(times: &[f64], words: &[Span]) -> Vec<f64> {
    let mut level = 0.0;
    let mut previous: Option<f64> = None;
    times
        .iter()
        .map(|&t| {
            let on = words.iter().any(|(s, e)| s - 0.04 <= t && t <= e + SPEAK_HOLD_S);
            let dt = previous.map_or(0.0, |p| t - p);
            let step = if dt > 0.0 { 1.0 - (-dt / 0.09).exp() } else { 0.0 };
            level += (f64::from(u8::from(on)) - level) * step;
            previous = Some(t);
            level
        })
        .collect()
}

// -- mouths and blinks ----------------------------------------------------------------------------------------------------

/// `(start, end)` of every word `char_id` speaks in this shot's lines (absolute voice-track seconds).
fn char_words(shot: &Shot, episode: &Episode, voice: &VoiceTrack, char_id: &str) -> Vec<Span> {
    shot.lines
        .iter()
        .filter(|i| episode.lines[**i as usize].speaker == char_id)
        .filter_map(|i| voice.line(*i))
        .flat_map(|lt| lt.words.iter().map(|w| (w.start_s, w.end_s)))
        .collect()
}

fn blink_track(rng: &mut Random, n: usize, fps: f64) -> Vec<u8> {
    let mut out = vec![0; n];
    let mut t = rng.uniform(BLINK_FIRST_S.0, BLINK_FIRST_S.1);
    loop {
        let k = round_int(t * fps) as usize;
        if k >= n {
            return out;
        }
        let frames = rng.randint(2, 3) as usize;
        out[k..(k + frames).min(n)].fill(1);
        t += rng.uniform(BLINK_EVERY_S.0, BLINK_EVERY_S.1);
    }
}

/// Keep a signal inside its bound, smoothly, rounded for the job file.
fn bounded(v: f64, limit: f64, digits: usize) -> f64 {
    round_to(limit * (v / limit).tanh(), digits)
}

/// The whole animation plan of one shot (see the module docs).
pub fn shot_plan(item_id: &str, shot: &Shot, episode: &Episode, voice: &VoiceTrack, window: Span, fps: i64) -> ShotPlan {
    let n = frame_count(window, fps);
    let (start, rate) = (window.0, fps as f64);
    let times: Vec<f64> = (0..n).map(|k| k as f64 / rate).collect();
    let mut chars = IndexMap::new();
    for sc in &shot.characters {
        if chars.contains_key(&sc.id) {
            continue;
        }
        let mut track = Track {
            frames: vec![Frame::default(); n],
            times: &times,
            length: n as f64 / rate,
            seated: SEATED.contains(&sc.pose.as_str()),
            rng: Random::new(crc32fast::hash(format!("{item_id}|{}|{}", shot.index, sc.id).as_bytes())),
        };
        track.idle();
        let words = char_words(shot, episode, voice, &sc.id);
        if !words.is_empty() {
            track.talk_bob(&words.iter().map(|(a, b)| (a - start, b - start)).collect::<Vec<_>>());
        }
        // no free arm in this pose: a small head emphasis instead
        let no_arm = sc.motion == "gesture" && !GESTURE_POSES.contains(&sc.pose.as_str());
        let motion = if no_arm { "nod" } else { &sc.motion };
        let animated = track.motion(motion);
        debug_assert!(animated, "every catalog motion needs an animation: {motion}");
        let arm_side = match motion {
            "gesture" if sc.prop.as_deref().is_some_and(|p| !p.is_empty()) => -1,
            "gesture" => track.rng.choice(&[-1, 1]),
            _ => 0,
        };
        let blink = blink_track(&mut track.rng, n, rate);
        let f = &track.frames;
        chars.insert(sc.id.clone(), CharPlan {
            motion: motion.into(),
            arm_side,
            mouth: mouth_frames(&words, start, n, rate),
            blink,
            head: f.iter().map(|f| f.head.map(|v| bounded(v, HEAD_MAX, 4))).collect(),
            torso: f.iter().map(|f| f.torso.map(|v| bounded(v, TORSO_MAX, 4))).collect(),
            body: f.iter().map(|f| f.body.map(|v| bounded(v, BODY_MAX, 5))).collect(),
            breath: f.iter().map(|f| bounded(f.breath, BREATH_MAX, 5)).collect(),
            arm: f.iter().map(|f| f.arm.map(|v| bounded(v, ARM_MAX, 4))).collect(),
        });
    }
    ShotPlan { fps, frame_count: n, start_s: round_to(start, 4), chars }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::storytime::catalog::MOTIONS;

    #[test]
    fn every_catalog_motion_has_an_animation() {
        for (name, _) in MOTIONS {
            let times = [0.0, 0.5];
            let mut t =
                Track { frames: vec![Frame::default(); 2], times: &times, length: 1.0, seated: false, rng: Random::new(1) };
            assert!(t.motion(name), "{name}");
        }
    }
}
