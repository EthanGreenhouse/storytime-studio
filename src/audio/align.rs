//! Align TTS output timings to the known script words.

use std::collections::HashMap;

use super::normalize::SpokenWord;
use crate::core::num::round_to;

const MIN_WORD_S: f64 = 0.02;

/// `(word, start_s, end_s)`
pub type Timed = (String, f64, f64);

fn key(word: &str) -> String {
    word.to_lowercase().chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit()).collect()
}

/// Matching runs `(a, b, size)` between two word lists: the longest run first, then the same on each side of it.
fn matching_blocks(a: &[String], b: &[String]) -> Vec<(usize, usize, usize)> {
    let mut at: HashMap<&str, Vec<usize>> = HashMap::new();
    for (j, w) in b.iter().enumerate() {
        at.entry(w).or_default().push(j);
    }
    let longest = |alo: usize, ahi: usize, blo: usize, bhi: usize| {
        let mut best = (alo, blo, 0);
        let mut runs: HashMap<usize, usize> = HashMap::new(); // end index in b -> run length
        for (i, word) in a.iter().enumerate().take(ahi).skip(alo) {
            let mut next = HashMap::new();
            for &j in at.get(word.as_str()).into_iter().flatten().filter(|j| (blo..bhi).contains(*j)) {
                let k = j.checked_sub(1).and_then(|p| runs.get(&p)).copied().unwrap_or(0) + 1;
                next.insert(j, k);
                if k > best.2 {
                    best = (i + 1 - k, j + 1 - k, k);
                }
            }
            runs = next;
        }
        best
    };
    let mut queue = vec![(0, a.len(), 0, b.len())];
    let mut blocks = Vec::new();
    while let Some((alo, ahi, blo, bhi)) = queue.pop() {
        let (i, j, k) = longest(alo, ahi, blo, bhi);
        if k == 0 {
            continue;
        }
        blocks.push((i, j, k));
        if alo < i && blo < j {
            queue.push((alo, i, blo, j));
        }
        if i + k < ahi && j + k < bhi {
            queue.push((i + k, ahi, j + k, bhi));
        }
    }
    blocks.sort_unstable();
    blocks
}

/// `(original_word, start, end)` for every script word, in order, within `duration`.
///
/// `timed` holds the words the TTS engine or ASR heard. Each script word is split into its spoken words; those are matched
/// to `timed` and unmatched ones are spread between their matched neighbours (or the audio bounds). A script word spans
/// from its first to its last spoken word.
pub fn align_to_script(script: &[SpokenWord], timed: &[Timed], duration: f64) -> Vec<Timed> {
    let mut spoken: Vec<String> = Vec::new();
    let mut ranges = Vec::new(); // each script word's slice of `spoken`
    for sw in script {
        let from = spoken.len();
        let parts = sw.spoken_words();
        if parts.is_empty() {
            spoken.push(key(&sw.original));
        } else {
            spoken.extend(parts.iter().map(|p| key(p)));
        }
        ranges.push(from..spoken.len());
    }
    let heard: Vec<String> = timed.iter().map(|(w, _, _)| key(w)).collect();
    let mut spans: Vec<Option<(f64, f64)>> = vec![None; spoken.len()];
    for (a, b, size) in matching_blocks(&spoken, &heard) {
        for k in 0..size {
            spans[a + k] = Some((timed[b + k].1, timed[b + k].2));
        }
    }
    let spans = interpolate(&spans, duration, &spoken);

    let mut cursor = 0.0f64;
    let words = script
        .iter()
        .zip(ranges)
        .map(|(sw, r)| {
            let start = spans[r.clone()].iter().map(|s| s.0).fold(f64::INFINITY, f64::min).max(cursor);
            let end = spans[r].iter().map(|s| s.1).fold(f64::NEG_INFINITY, f64::max).max(start + MIN_WORD_S);
            cursor = end;
            (sw.original.clone(), start, end)
        })
        .collect();
    clamp(words, duration)
}

/// Fill the gaps, sharing the time in proportion to word length.
fn interpolate(spans: &[Option<(f64, f64)>], duration: f64, spoken: &[String]) -> Vec<(f64, f64)> {
    let mut out: Vec<(f64, f64)> = Vec::with_capacity(spans.len());
    while out.len() < spans.len() {
        let i = out.len();
        if let Some(s) = spans[i] {
            out.push(s);
            continue;
        }
        let j = (i..spans.len()).find(|k| spans[*k].is_some()).unwrap_or(spans.len());
        let left = out.last().map_or(0.0, |s| s.1);
        let right = spans.get(j).copied().flatten().map_or(duration, |s| s.0).max(left);
        let weight = |k: usize| spoken[k].len().max(1) as f64;
        let total: f64 = (i..j).map(weight).sum();
        let mut t = left;
        for k in i..j {
            let span = (right - left) * weight(k) / total;
            out.push((t, t + span));
            t += span;
        }
    }
    out
}

/// Force `0 <= start < end <= duration` and monotonic order.
fn clamp(words: Vec<Timed>, duration: f64) -> Vec<Timed> {
    let n = words.len() as f64;
    let min_w = MIN_WORD_S.min(duration / (2.0 * n));
    let mut prev_end = 0.0f64;
    words
        .into_iter()
        .enumerate()
        .map(|(i, (w, s, e))| {
            let left = n - i as f64;
            let latest = duration - min_w * left; // leave room for the remaining words
            let s = s.max(prev_end).max(0.0).min(latest.max(0.0));
            let e = e.max(s + min_w).min(duration - min_w * (left - 1.0)).max(s + min_w * 0.5);
            let (s, e) = (round_to(s, 4), round_to(e, 4));
            prev_end = e;
            (w, s, e)
        })
        .collect()
}
