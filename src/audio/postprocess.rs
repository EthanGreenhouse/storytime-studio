//! Clean-up for narration lines: silence trim, loudness normalisation, WAV output.

use std::io::Write;
use std::path::Path;

use super::levels::loudness;

/// leave 50 ms (<= 80 ms) of lead/tail
const KEEP_PAD_S: f64 = 0.05;
pub const TARGET_LUFS: f64 = -16.0;

fn db(x: f64) -> f64 {
    10f64.powf(x / 20.0)
}

fn peak(audio: &[f32]) -> f32 {
    audio.iter().fold(0.0, |m, v| m.max(v.abs()))
}

/// Trim leading/trailing silence (below about -48 dBFS) down to 50 ms: `(audio, seconds removed at the start)`.
pub fn trim_silence(audio: &[f32], sr: u32) -> (&[f32], f64) {
    let rate = f64::from(sr);
    let win = ((0.005 * rate) as usize).max(1);
    let threshold = db(-48.0) as f32;
    let is_loud = |frame: &[f32]| peak(frame) > threshold;
    let Some(first) = audio.chunks_exact(win).position(is_loud) else { return (audio, 0.0) };
    let last = audio.chunks_exact(win).rposition(is_loud).expect("there is a loud frame");
    let pad = (KEEP_PAD_S * rate) as usize;
    let start = (first * win).saturating_sub(pad);
    let end = ((last + 1) * win + pad).min(audio.len());
    (&audio[start..end], start as f64 / rate)
}

/// Scale to `target` LUFS, peak-limited to -1 dBFS. Silence is returned as is.
pub fn normalize_loudness(audio: &[f32], sr: u32, target: f64) -> Vec<f32> {
    let block = (0.4 * f64::from(sr)) as usize;
    let measured = if audio.len() < block {
        // too short to measure: pad with silence, then compensate for it diluting the result
        let mut padded = audio.to_vec();
        padded.resize(block, 0.0);
        loudness(&padded, sr).map(|l| l + 10.0 * (block as f64 / audio.len().max(1) as f64).log10())
    } else {
        loudness(audio, sr)
    };
    let Some(loudness) = measured.filter(|l| l.is_finite()) else { return audio.to_vec() };
    let gain = db(target - loudness) as f32;
    let mut out: Vec<f32> = audio.iter().map(|v| v * gain).collect();
    let (top, ceiling) = (f64::from(peak(&out)), db(-1.0));
    if top > ceiling {
        let limit = (ceiling / top) as f32;
        out.iter_mut().for_each(|v| *v *= limit);
    }
    out
}

/// Write 16-bit PCM WAV; `samples` are interleaved.
pub fn write_pcm16(path: &Path, samples: &[i16], channels: u16, sr: u32) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let bytes = (samples.len() * 2) as u32;
    let mut out = Vec::with_capacity(44 + samples.len() * 2);
    out.extend(b"RIFF");
    out.extend((36 + bytes).to_le_bytes());
    out.extend(b"WAVEfmt ");
    out.extend(16u32.to_le_bytes());
    out.extend(1u16.to_le_bytes()); // PCM
    out.extend(channels.to_le_bytes());
    out.extend(sr.to_le_bytes());
    out.extend((sr * u32::from(channels) * 2).to_le_bytes());
    out.extend((channels * 2).to_le_bytes());
    out.extend(16u16.to_le_bytes());
    out.extend(b"data");
    out.extend(bytes.to_le_bytes());
    samples.iter().for_each(|s| out.extend(s.to_le_bytes()));
    std::fs::File::create(path)?.write_all(&out)
}

/// One float sample as 16-bit PCM, the way libsndfile does it: scale to 32 bits, clip, keep the top half.
pub fn to_pcm16(v: f32) -> i16 {
    ((v * 2_147_483_648.0).round_ties_even() as i32 >> 16) as i16
}

/// Write mono float audio as 16-bit PCM WAV.
pub fn write_wav(path: &Path, audio: &[f32], sr: u32) -> std::io::Result<()> {
    let pcm: Vec<i16> = audio.iter().map(|v| to_pcm16(*v)).collect();
    write_pcm16(path, &pcm, 1, sr)
}
