//! NumPy's `default_rng(seed)` (SeedSequence + PCG64), so generated sounds match the committed files.

use super::ziggurat::{FI, KI, WI};

const NOR_R: f64 = 3.654_152_885_361_009;
const NOR_INV_R: f64 = 0.273_661_237_329_758_3;
const MULTIPLIER: u128 = 0x2360_ED05_1FC6_5DA4_4385_DF64_9FCC_F645;

pub struct Generator {
    state: u128,
    inc: u128,
}

/// `SeedSequence(seed).generate_state(4, uint64)`
fn seed_words(seed: u32) -> [u64; 4] {
    let mut hash_const = 0x43b0_d7e5u32;
    let mut hash = |value: u32| {
        let v = value ^ hash_const;
        hash_const = hash_const.wrapping_mul(0x931e_8875);
        let v = v.wrapping_mul(hash_const);
        v ^ (v >> 16)
    };
    let mix = |x: u32, y: u32| {
        let r = x.wrapping_mul(0xca01_f9dd).wrapping_sub(y.wrapping_mul(0x4973_f715));
        r ^ (r >> 16)
    };
    let mut pool = [seed, 0, 0, 0].map(&mut hash);
    for src in 0..4 {
        for dst in 0..4 {
            if src != dst {
                pool[dst] = mix(pool[dst], hash(pool[src]));
            }
        }
    }
    let mut hash_const = 0x8b51_f9ddu32;
    let mut out = [0u64; 4];
    for i in 0..8 {
        let v = pool[i % 4] ^ hash_const;
        hash_const = hash_const.wrapping_mul(0x58f3_8ded);
        let v = v.wrapping_mul(hash_const);
        out[i / 2] |= u64::from(v ^ (v >> 16)) << (32 * (i % 2));
    }
    out
}

impl Generator {
    pub fn new(seed: u32) -> Self {
        let [s_hi, s_lo, i_hi, i_lo] = seed_words(seed).map(u128::from);
        let mut g = Self { state: 0, inc: (((i_hi << 64) | i_lo) << 1) | 1 };
        g.step();
        g.state = g.state.wrapping_add((s_hi << 64) | s_lo);
        g.step();
        g
    }

    fn step(&mut self) {
        self.state = self.state.wrapping_mul(MULTIPLIER).wrapping_add(self.inc);
    }

    fn next_u64(&mut self) -> u64 {
        self.step();
        (((self.state >> 64) as u64) ^ (self.state as u64)).rotate_right((self.state >> 122) as u32)
    }

    /// A float in `[0, 1)`.
    pub fn random(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 * (1.0 / 9_007_199_254_740_992.0)
    }

    pub fn uniform(&mut self, lo: f64, hi: f64) -> f64 {
        lo + (hi - lo) * self.random()
    }

    /// One standard normal sample (256-level ziggurat).
    fn normal(&mut self) -> f64 {
        loop {
            let r = self.next_u64();
            let idx = (r & 0xff) as usize;
            let r = r >> 8;
            let rabs = (r >> 1) & 0x000f_ffff_ffff_ffff;
            let x = rabs as f64 * WI[idx];
            let x = if r & 1 == 1 { -x } else { x };
            if rabs < KI[idx] {
                return x;
            }
            if idx == 0 {
                loop {
                    let xx = -NOR_INV_R * (-self.random()).ln_1p();
                    let yy = -(-self.random()).ln_1p();
                    if yy + yy > xx * xx {
                        return if (rabs >> 8) & 1 == 1 { -(NOR_R + xx) } else { NOR_R + xx };
                    }
                }
            } else if (FI[idx - 1] - FI[idx]) * self.random() + FI[idx] < (-0.5 * x * x).exp() {
                return x;
            }
        }
    }

    pub fn standard_normal(&mut self, n: usize) -> Vec<f64> {
        (0..n).map(|_| self.normal()).collect()
    }
}
