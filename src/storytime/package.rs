//! Package a rendered episode for hand posting: `finished/NNN-<slug>/` with
//!
//! - `video.mp4`   the short version, about 40-45 s, posted on every platform (the render minus any shots marked `extended`)
//! - `cover.png`   the cover frame (the rendered thumbnail, 1080x1920)
//! - `caption.txt` the short caption, the "Send this to the friend who ..." line, the hashtags
//!
//! With `settings.storytime.long_cut` on (for TikTok Creator Rewards, which pays only over a minute) the short version is
//! `main.mp4` (Reels / Shorts) and `tiktok.mp4` is the full render, every shot, 61-75 s.
//!
//! The short version drops the extended shots' time windows (the same windows the render used, `timeline::shot_windows`);
//! every seam sits at a shot change and a line start, with a 20 ms audio fade so the music bed does not click.
//!
//! NNN is the episode number, so the folders sort in the order they were made and are easy to track while posting. A
//! re-package (a remake) keeps the number the episode already has; a new episode gets the next one.

use std::path::{Path, PathBuf};

use image::codecs::png::{CompressionType, FilterType, PngEncoder};

use super::assemble::timeline::{Span, shot_windows};
use super::models::{Episode, SeriesBible, VoiceTrack};
use super::stages::load_bible;
use crate::core::error::{Result, SvpError};
use crate::core::io::read_model;
use crate::core::num::{round_int, round_to};
use crate::core::process::{ffmpeg, ffprobe};
use crate::core::Context;

/// long_cut only
const TIKTOK_RANGE_S: (f64, f64) = (61.0, 75.0);
/// the short version aims for 40-45 s
const SHORT_MAX_S: f64 = 50.0;
const SEAM_FADE_S: f64 = 0.02;
/// every name a package may write
const FILES: [&str; 5] = ["video.mp4", "main.mp4", "tiktok.mp4", "cover.png", "caption.txt"];

#[derive(Debug)]
pub struct Package {
    pub dir: PathBuf,
    /// length of the short version (video.mp4, or main.mp4 with long_cut)
    pub main_s: f64,
    /// long_cut only
    pub tiktok_s: Option<f64>,
    /// anything the owner should know
    pub notes: Vec<String>,
}

/// Time windows of the extended shots in the full render, merged when adjacent.
pub fn extended_windows(episode: &Episode, voice: &VoiceTrack) -> Result<Vec<Span>> {
    let mut out: Vec<Span> = Vec::new();
    for (_, (a, b)) in episode.shots.iter().zip(shot_windows(episode, voice)?).filter(|(s, _)| s.extended) {
        match out.last_mut() {
            Some(last) if (last.1 - a).abs() < 1e-6 => last.1 = b,
            _ => out.push((a, b)),
        }
    }
    Ok(out)
}

/// The complement of `cuts` (in time order) in `[0, duration_s]`, snapped to frame boundaries, empty pieces dropped.
pub fn keep_segments(duration_s: f64, cuts: &[Span], fps: i64) -> Vec<Span> {
    let rate = fps as f64;
    let snap = |t: f64| round_to(round_int(t * rate) as f64 / rate, 6);
    let end = snap(duration_s);
    let mut keep = Vec::new();
    let mut t = 0.0f64;
    let cuts = cuts.iter().map(|(a, b)| (snap(a.max(0.0)), snap(b.min(duration_s))));
    for (a, b) in cuts.chain([(end, end)]) {
        if a - t >= 1.0 / rate {
            keep.push((t, a));
        }
        t = t.max(b);
    }
    keep
}

/// ffmpeg filter_complex that concatenates `segments` of input 0 (video + audio) into `[v][a]`.
pub fn cut_filter(segments: &[Span]) -> String {
    let mut parts = Vec::new();
    let mut labels = String::new();
    for (k, (a, b)) in segments.iter().enumerate() {
        let d = b - a;
        let fade = if d > 4.0 * SEAM_FADE_S {
            format!(",afade=t=in:st=0:d={SEAM_FADE_S},afade=t=out:st={:.6}:d={SEAM_FADE_S}", d - SEAM_FADE_S)
        } else {
            String::new()
        };
        parts.push(format!("[0:v]trim=start={a:.6}:end={b:.6},setpts=PTS-STARTPTS[v{k}]"));
        parts.push(format!("[0:a]atrim=start={a:.6}:end={b:.6},asetpts=PTS-STARTPTS{fade}[a{k}]"));
        labels += &format!("[v{k}][a{k}]");
    }
    parts.push(format!("{labels}concat=n={}:v=1:a=1[v][a]", segments.len()));
    parts.join(";")
}

/// Write `dst` = the `segments` of `src` back to back (H.264 CRF 18, AAC 192k).
fn cut_video(src: &Path, dst: &Path, segments: &[Span], fps: i64) -> Result<()> {
    if segments.is_empty() {
        return Err(SvpError::permanent("nothing left to keep in the main cut"));
    }
    let tmp = dst.with_extension("tmp.mp4");
    let (src, out, filter, fps) = (src.to_string_lossy(), tmp.to_string_lossy(), cut_filter(segments), fps.to_string());
    let args = [
        "-i", &src, "-filter_complex", &filter, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-profile:v", "high",
        "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium", "-r", &fps, "-c:a", "aac", "-b:a", "192k", "-movflags",
        "+faststart", &out,
    ];
    if let Err(e) = ffmpeg(&args.map(String::from))? {
        let _ = std::fs::remove_file(&tmp);
        return Err(SvpError::render("cut", format!("ffmpeg main cut failed: {e}")));
    }
    Ok(std::fs::rename(tmp, dst)?)
}

/// `yourroommate` / `#YourRoommate` -> `#yourroommate` ("" stays "").
fn series_tag(tag: &str) -> String {
    let t: String = tag.split_whitespace().collect();
    let t = t.trim_start_matches('#').to_lowercase();
    if t.is_empty() { t } else { format!("#{t}") }
}

/// caption.txt: the short caption, the closing lines (the bible's `caption_cta` when set, else the episode's
/// send-to-a-friend line), the hashtags (the bible's `series_hashtag` first, then the episode's, no repeats).
pub fn caption_text(episode: &Episode, bible: &SeriesBible) -> String {
    let cta: Vec<&str> = bible.caption_cta.iter().map(|c| c.trim()).filter(|c| !c.is_empty()).collect();
    let closing = if cta.is_empty() { episode.send_to.trim().to_string() } else { cta.join("\n") };
    let series = series_tag(&bible.series_hashtag);
    let mut tags: Vec<&str> = episode.hashtags.iter().map(String::as_str).filter(|t| t.to_lowercase() != series).collect();
    if !series.is_empty() {
        tags.insert(0, &series);
    }
    let blocks = [episode.caption.trim().to_string(), closing, tags.join(" ")];
    let blocks: Vec<String> = blocks.into_iter().filter(|b| !b.is_empty()).collect();
    blocks.join("\n\n") + "\n"
}

/// `012-my-episode` -> `(12, "my-episode")`
fn numbered(name: &str) -> Option<(u64, &str)> {
    let (digits, slug) = name.split_once('-')?;
    let is_number = digits.len() >= 3 && digits.bytes().all(|b| b.is_ascii_digit());
    if is_number && !slug.is_empty() { Some((digits.parse().ok()?, slug)) } else { None }
}

/// One folder per episode, `NNN-<slug>`: the folder the episode already has (a re-package replaces its files), else the next
/// number after the highest one in `root`.
pub fn output_dir(root: &Path, slug: &str) -> PathBuf {
    let mut top = 0;
    for d in std::fs::read_dir(root).into_iter().flatten().flatten().filter(|d| d.path().is_dir()) {
        if let Some((n, s)) = numbered(&d.file_name().to_string_lossy()) {
            if s == slug {
                return d.path();
            }
            top = top.max(n);
        }
    }
    root.join(format!("{:03}-{slug}", top + 1))
}

fn write_cover(jpeg: &Path, png: &Path) -> Result<()> {
    let bad = |e: image::ImageError| SvpError::Permanent(format!("cannot turn {} into a cover: {e}", jpeg.display()));
    let file = std::io::BufWriter::new(std::fs::File::create(png)?);
    let encoder = PngEncoder::new_with_quality(file, CompressionType::Best, FilterType::Adaptive);
    image::open(jpeg).map_err(bad)?.to_rgb8().write_with_encoder(encoder).map_err(bad)
}

/// Write the files for a rendered item.
pub fn package_episode(ctx: &Context, item_id: &str, out_root: &Path) -> Result<Package> {
    let item = ctx.db.get_item(item_id)?.ok_or_else(|| SvpError::Permanent(format!("unknown item {item_id}")))?;
    let item_dir = ctx.paths.item_dir(item_id)?;
    let (final_mp4, thumb) = (item_dir.join("final.mp4"), item_dir.join("thumb.jpg"));
    if !final_mp4.is_file() || !thumb.is_file() {
        return Err(SvpError::Permanent(format!(
            "{item_id} has no final.mp4 / thumb.jpg yet (status {}); render it first", item.status
        )));
    }
    let episode: Episode = read_model(&item_dir.join("episode.json"))?;
    let voice: VoiceTrack = read_model(&item_dir.join("voice.json"))?;
    let bible = load_bible(ctx)?;
    let settings = &ctx.settings.storytime;

    let out = output_dir(out_root, &item.slug);
    std::fs::create_dir_all(&out)?;
    // a re-package replaces everything, so no stale cut survives
    FILES.iter().for_each(|name| drop(std::fs::remove_file(out.join(name))));

    let mut notes = Vec::new();
    let short = out.join(if settings.long_cut { "main.mp4" } else { "video.mp4" });
    let full_s = ffprobe(&final_mp4)?.duration_s;
    let cuts = extended_windows(&episode, &voice)?;
    if cuts.is_empty() {
        std::fs::copy(&final_mp4, &short)?;
    } else {
        cut_video(&final_mp4, &short, &keep_segments(full_s, &cuts, settings.fps), settings.fps)?;
    }
    let main_s = ffprobe(&short)?.duration_s;
    if settings.long_cut {
        std::fs::copy(&final_mp4, out.join("tiktok.mp4"))?;
        let (lo, hi) = TIKTOK_RANGE_S;
        if !(lo..=hi).contains(&full_s) {
            notes.push(format!("TikTok cut runs {full_s:.1}s, outside {lo:.0}-{hi:.0}s (Creator Rewards needs over 60 s)"));
        }
    } else if main_s > SHORT_MAX_S {
        notes.push(format!("the video runs {main_s:.1}s; the short version aims for 40-45 s"));
    }
    write_cover(&thumb, &out.join("cover.png"))?;
    std::fs::write(out.join("caption.txt"), caption_text(&episode, &bible))?;
    if episode.send_to.is_empty() && bible.caption_cta.is_empty() {
        notes.push("episode has no send-to-a-friend line; caption.txt has none".into());
    }
    Ok(Package { dir: out, main_s, tiktok_s: settings.long_cut.then_some(full_s), notes })
}
