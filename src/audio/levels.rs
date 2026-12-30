//! Integrated loudness (ITU-R BS.1770: K-weighting, 400 ms blocks with 75 % overlap, gated at -70 LUFS and -10 LU).

use std::f64::consts::{FRAC_1_SQRT_2, PI};

const BLOCK_S: f64 = 0.4;
const STEP: f64 = 0.25;
const SILENCE_LUFS: f64 = -70.0;

/// A second-order filter, coefficients normalised to a0 = 1.
struct Biquad {
    b: [f64; 3],
    a: [f64; 2],
}

impl Biquad {
    fn new(b: [f64; 3], a: [f64; 3]) -> Self {
        Self { b: b.map(|x| x / a[0]), a: [a[1] / a[0], a[2] / a[0]] }
    }

    fn high_shelf(gain_db: f64, q: f64, fc: f64, rate: f64) -> Self {
        let a = 10f64.powf(gain_db / 40.0);
        let w0 = 2.0 * PI * (fc / rate);
        let alpha = w0.sin() / (2.0 * q);
        let (cos, root) = (w0.cos(), a.sqrt());
        Self::new(
            [
                a * ((a + 1.0) + (a - 1.0) * cos + 2.0 * root * alpha),
                -2.0 * a * ((a - 1.0) + (a + 1.0) * cos),
                a * ((a + 1.0) + (a - 1.0) * cos - 2.0 * root * alpha),
            ],
            [
                (a + 1.0) - (a - 1.0) * cos + 2.0 * root * alpha,
                2.0 * ((a - 1.0) - (a + 1.0) * cos),
                (a + 1.0) - (a - 1.0) * cos - 2.0 * root * alpha,
            ],
        )
    }

    fn high_pass(q: f64, fc: f64, rate: f64) -> Self {
        let w0 = 2.0 * PI * (fc / rate);
        let alpha = w0.sin() / (2.0 * q);
        let cos = w0.cos();
        Self::new([(1.0 + cos) / 2.0, -(1.0 + cos), (1.0 + cos) / 2.0], [1.0 + alpha, -2.0 * cos, 1.0 - alpha])
    }

    fn run(&self, x: &mut [f64]) {
        let (mut z0, mut z1) = (0.0, 0.0);
        for v in x {
            let y = z0 + self.b[0] * *v;
            z0 = z1 + self.b[1] * *v - self.a[0] * y;
            z1 = self.b[2] * *v - self.a[1] * y;
            *v = y;
        }
    }
}

/// Sum with pairwise splitting (small rounding error on long signals).
fn pairwise_sum(x: &[f64]) -> f64 {
    if x.len() > 128 {
        let mid = x.len() / 2;
        let (a, b) = x.split_at(mid - mid % 8);
        return pairwise_sum(a) + pairwise_sum(b);
    }
    let (chunks, rest) = x.as_chunks::<8>();
    let mut r = [0.0f64; 8];
    for c in chunks {
        for (acc, v) in r.iter_mut().zip(c) {
            *acc += v;
        }
    }
    let head = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
    rest.iter().fold(head, |s, v| s + v)
}

/// Loudness of a mono signal in LUFS: `None` when it is shorter than one block, `-inf` when no block passes the gates.
pub fn loudness(audio: &[f32], sr: u32) -> Option<f64> {
    let rate = f64::from(sr);
    let n = audio.len();
    if (n as f64) < BLOCK_S * rate {
        return None;
    }
    let mut x: Vec<f64> = audio.iter().map(|v| f64::from(*v)).collect();
    Biquad::high_shelf(4.0, FRAC_1_SQRT_2, 1500.0, rate).run(&mut x);
    Biquad::high_pass(0.5, 38.0, rate).run(&mut x);
    let squares: Vec<f64> = x.iter().map(|v| v * v).collect();
    let blocks = ((n as f64 / rate - BLOCK_S) / (BLOCK_S * STEP)).round_ties_even() as usize + 1;
    let power: Vec<f64> = (0..blocks)
        .map(|j| {
            let from = ((BLOCK_S * (j as f64 * STEP) * rate) as usize).min(n);
            let to = ((BLOCK_S * (j as f64 * STEP + 1.0) * rate) as usize).min(n);
            (1.0 / (BLOCK_S * rate)) * pairwise_sum(&squares[from..to])
        })
        .collect();
    let lufs = |p: f64| -0.691 + 10.0 * p.log10();
    let mean_above = |gates: &[f64]| {
        let kept: Vec<f64> =
            power.iter().copied().filter(|p| lufs(*p) >= SILENCE_LUFS && gates.iter().all(|g| lufs(*p) > *g)).collect();
        if kept.is_empty() { 0.0 } else { pairwise_sum(&kept) / kept.len() as f64 }
    };
    let relative = lufs(mean_above(&[])) - 10.0;
    Some(lufs(mean_above(&[relative, SILENCE_LUFS])))
}

/// Integrated loudness in LUFS (-70 for silence / very short audio).
pub fn integrated_lufs(audio: &[f32], sr: u32) -> f64 {
    loudness(audio, sr).filter(|v| v.is_finite()).unwrap_or(SILENCE_LUFS)
}
