//! Post-render QA for storytime episodes.
//!
//! [`check`] writes `<item>/qa.json` and returns the report; `svp make` runs it after the render. Checks (all local):
//! final.mp4 probes (h264, 1080x1920, fps), duration within storytime.min_episode_s..max_episode_s (a warning) and within 1 s
//! of voice.json duration, audio present and not clipped (peak <= -0.5 dBFS, integrated loudness -18..-10 LUFS), no long
//! black/frozen stretch (> 2 s), thumb.jpg present.

use std::path::Path;

use regex::Regex;

use crate::core::error::{Result, SvpError};
use crate::core::io::{read_json, write_json_atomic};
use crate::core::logging;
use crate::core::models::{QaCheck, QaReport, QaStatus};
use crate::core::num::{last_chars, round_to};
use crate::core::process::{duration_s, ffmpeg_log, number, probe_json, rate, stream};
use crate::core::time::to_iso_micros;
use crate::core::Context;
use QaStatus::{Fail, Pass, Warn};

const DURATION_TOLERANCE_S: f64 = 1.0;
const PEAK_MAX_DBFS: f64 = -0.5;
const LUFS_MIN: f64 = -18.0;
const LUFS_MAX: f64 = -10.0;
/// loudness this far outside the band fails instead of warning
const LUFS_FAIL_MARGIN: f64 = 4.0;
/// integrated loudness below this counts as silence
const SILENT_LUFS: f64 = -60.0;
/// black / frozen stretches at least this long are flagged
const STRETCH_S: f64 = 2.0;
const FPS_TOLERANCE: f64 = 1.0;

/// What one ffmpeg pass measured; stretches are `(start, length)` in seconds.
#[derive(Debug, Default, PartialEq)]
struct Analysis {
    lufs: Option<f64>,
    peak: Option<f64>,
    black: Vec<(f64, f64)>,
    frozen: Vec<(f64, f64)>,
}

fn parse_log(log: &str) -> Analysis {
    let re = |p: &str| Regex::new(p).expect("valid regex");
    let level = |p: &str| {
        let text = re(p).captures(log)?[1].to_string();
        Some(match text.as_str() {
            "-inf" => -1e9,
            "inf" => 1e9,
            t => t.parse().ok()?,
        })
    };
    let seconds = |p: &str| -> Vec<f64> { re(p).captures_iter(log).filter_map(|m| m[1].parse().ok()).collect() };
    let stretches = |start: &str, length: &str| seconds(start).into_iter().zip(seconds(length)).collect();
    Analysis {
        lufs: level(r"Integrated loudness:\s*\n\s*I:\s*(-?[0-9]+(?:\.[0-9]+)?|-inf|inf)\s*LUFS"),
        peak: level(r"True peak:\s*\n\s*Peak:\s*(-?[0-9]+(?:\.[0-9]+)?|-inf|inf)\s*dBFS"),
        black: stretches(r"black_start:(\S+)", r"black_duration:(\S+)"),
        frozen: stretches(r"lavfi\.freezedetect\.freeze_start:\s*(\S+)", r"lavfi\.freezedetect\.freeze_duration:\s*(\S+)"),
    }
}

/// One ffmpeg pass: ebur128 loudness + true peak, blackdetect, freezedetect.
fn analyze(path: &Path) -> Result<Analysis> {
    let video = format!("blackdetect=d={STRETCH_S}:pic_th=0.98,freezedetect=n=-60dB:d={STRETCH_S}");
    let src = path.to_string_lossy();
    let args = ["-hide_banner", "-nostats", "-loglevel", "info", "-i", &src, "-vf", &video, "-af", "ebur128=peak=true", "-f",
                "null", "-"];
    let done = ffmpeg_log(&args.map(String::from))?;
    if done.code != 0 {
        let tail = last_chars(done.stderr.trim(), 300);
        return Err(SvpError::Permanent(format!("ffmpeg analysis failed for {}: {tail}", path.display())));
    }
    Ok(parse_log(&done.stderr))
}

fn result(name: &'static str, status: QaStatus, detail: impl Into<String>, value: Option<f64>) -> QaCheck {
    QaCheck { name, status, detail: detail.into(), at_s: None, value }
}

fn pass_if(ok: bool) -> QaStatus {
    if ok { Pass } else { Fail }
}

fn loudness(lufs: Option<f64>) -> QaCheck {
    let Some(lufs) = lufs.filter(|l| *l >= SILENT_LUFS) else { return result("loudness", Fail, "audio is silent", lufs) };
    let outside = (LUFS_MIN - lufs).max(lufs - LUFS_MAX);
    let status = if outside > LUFS_FAIL_MARGIN {
        Fail
    } else if outside > 0.0 {
        Warn
    } else {
        Pass
    };
    result("loudness", status, format!("{lufs:.1} LUFS (want {LUFS_MIN:.0} to {LUFS_MAX:.0})"), Some(lufs))
}

fn stretch(name: &'static str, what: &str, found: &[(f64, f64)]) -> QaCheck {
    let long: Vec<_> = found.iter().filter(|(_, length)| *length >= STRETCH_S).collect();
    if long.is_empty() {
        return result(name, Pass, format!("no {what} stretch"), None);
    }
    let longest = long.iter().map(|s| s.1).fold(0.0, f64::max);
    let at_s = Some(long.iter().map(|s| round_to(s.0, 2)).collect());
    QaCheck { at_s, ..result(name, Fail, format!("{what} for {longest:.1}s"), None) }
}

fn run_checks(dir: &Path, ctx: &Context) -> Result<Vec<QaCheck>> {
    let cfg = &ctx.settings.storytime;
    let video = dir.join("final.mp4");
    if !video.is_file() {
        return Ok(vec![result("final_mp4", Fail, "final.mp4 is missing", None)]);
    }
    let info = probe_json(&video).map_err(|e| match e {
        SvpError::Render { detail, .. } => SvpError::Permanent(detail),
        e => e,
    })?;
    let Some(v) = stream(&info, "video") else { return Ok(vec![result("video", Fail, "no video stream", None)]) };
    let has_audio = stream(&info, "audio").is_some();
    let duration = duration_s(&info, v);
    let (width, height) = (v["width"].as_i64().unwrap_or(0), v["height"].as_i64().unwrap_or(0));
    let (codec, fps) = (v["codec_name"].as_str().unwrap_or("?"), rate(&v["avg_frame_rate"]));

    let mut checks = vec![
        result(
            "video_format",
            pass_if(codec == "h264" && (width, height) == (1080, 1920)),
            format!("{codec} {width}x{height} (want h264 1080x1920)"),
            None,
        ),
        result(
            "fps",
            pass_if((fps - cfg.fps as f64).abs() <= FPS_TOLERANCE),
            format!("{fps:.2} fps (want {})", cfg.fps),
            Some(fps),
        ),
        result(
            "duration",
            if (cfg.min_episode_s..=cfg.max_episode_s).contains(&duration) { Pass } else { Warn },
            format!("{duration:.1}s (usual {:.0}-{:.0}s)", cfg.min_episode_s, cfg.max_episode_s),
            Some(duration),
        ),
    ];
    if let Some(voice_s) = read_json(&dir.join("voice.json")).ok().and_then(|v| number(&v["duration_s"])) {
        let gap = duration - voice_s;
        checks.push(result(
            "voice_duration",
            pass_if(gap.abs() <= DURATION_TOLERANCE_S),
            format!("video {duration:.1}s vs voice {voice_s:.1}s ({gap:+.1}s)"),
            Some(gap),
        ));
    }
    let audio = if has_audio { "audio stream present" } else { "no audio stream" };
    checks.push(result("audio_present", pass_if(has_audio), audio, None));

    let stats = analyze(&video)?;
    if has_audio {
        checks.push(loudness(stats.lufs));
        if let Some(peak) = stats.peak {
            let detail = format!("true peak {peak:.1} dBFS (max {PEAK_MAX_DBFS})");
            checks.push(result("clipping", pass_if(peak <= PEAK_MAX_DBFS), detail, Some(peak)));
        }
    }
    checks.push(stretch("black_frames", "black", &stats.black));
    checks.push(stretch("frozen_frames", "frozen", &stats.frozen));
    let thumb = std::fs::metadata(dir.join("thumb.jpg")).ok().filter(|m| m.is_file());
    let detail = if thumb.is_some() { "thumb.jpg present" } else { "thumb.jpg missing" };
    checks.push(result("thumbnail", pass_if(thumb.is_some_and(|m| m.len() > 0)), detail, None));
    Ok(checks)
}

/// Run every storytime QA check on `<item>/final.mp4`; writes and returns `qa.json`.
pub fn check(item_id: &str, ctx: &Context) -> Result<QaReport> {
    let dir = ctx.paths.item_dir(item_id)?;
    let checks = run_checks(&dir, ctx)?;
    let verdict = checks.iter().map(|c| c.status).max().unwrap_or(Pass);
    let report = QaReport {
        schema_version: "1.0",
        item_id: item_id.into(),
        created_at: to_iso_micros((ctx.now)()),
        verdict,
        checks,
        contact_sheet_path: None,
    };
    write_json_atomic(&dir.join("qa.json"), &report)?;
    logging::info("svp", &format!("storytime QA {item_id}: {}", verdict.as_str()));
    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_the_ffmpeg_log() {
        let log = "[blackdetect @ 0x1] black_start:0 black_end:2.5 black_duration:2.5\n\
                   [freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 1.5\n\
                   [freezedetect @ 0x2] lavfi.freezedetect.freeze_duration: 3\n\
                   [Parsed_ebur128_0 @ 0x3] Summary:\n\n  Integrated loudness:\n    I:         -16.2 LUFS\n\n\
                   \n  True peak:\n    Peak:       -inf dBFS\n";
        let want = Analysis { lufs: Some(-16.2), peak: Some(-1e9), black: vec![(0.0, 2.5)], frozen: vec![(1.5, 3.0)] };
        assert_eq!(parse_log(log), want);
        assert_eq!(parse_log("nothing"), Analysis::default());
    }

    #[test]
    fn loudness_bands() {
        let status = |l| loudness(l).status;
        assert_eq!([None, Some(-70.0), Some(-22.1)].map(status), [Fail; 3]);
        assert_eq!([Some(-22.0), Some(-18.1), Some(-6.0)].map(status), [Warn; 3]);
        assert_eq!([Some(-18.0), Some(-14.0), Some(-10.0)].map(status), [Pass; 3]);
    }
}
