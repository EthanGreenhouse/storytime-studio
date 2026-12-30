//! Assemble a storytime episode: `voice.json` + `scenes.json` -> `story_spec.json` -> `final.mp4` + `thumb.jpg`.
//!
//! The render runs `renderer/src/storytime/render.mjs` (Remotion `StoryShort` + `StoryThumb`) holding the GPU lock. A bad
//! spec or missing asset is a permanent error; a render failure is retryable the first time and permanent when the same
//! failure repeats (its signature is kept in `<item_dir>/render_fail.txt`).

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use regex::Regex;
use serde_json::Value;

use super::timeline::{Sounds, StorySpec, build_spec};
use crate::core::config::{RenderSettings, Settings};
use crate::core::error::{Result, SvpError};
use crate::core::io::{read_model, write_json_atomic};
use crate::core::logging;
use crate::core::num::{first_chars, last_chars};
use crate::core::paths::resolve;
use crate::core::process::{MediaInfo, RunError, STDERR_TAIL_CHARS, ffprobe, node_bin, reencode};
use crate::core::tools::Tools;
use crate::storytime::models::{Episode, SceneManifest, SeriesBible, VoiceTrack, validate_cast};

const LOG: &str = "svp.storytime.assemble";
const MAX_BYTES: u64 = 45 * 1024 * 1024;
const DURATION_TOLERANCE_S: f64 = 0.25;

fn no_digits(text: &str, digits: &str) -> String {
    Regex::new(digits).expect("valid regex").replace_all(text, "#").into_owned()
}

/// Run the storytime Remotion script.
fn run_renderer(spec: &Path, out: &Path, thumb: &Path, settings: &RenderSettings, tools: &Tools) -> Result<()> {
    let dir = &tools.renderer_dir;
    if !dir.join("node_modules").is_dir() {
        return Err(SvpError::permanent("run: cd renderer && npm ci"));
    }
    let script = dir.join("src").join("storytime").join("render.mjs");
    if !script.is_file() {
        return Err(SvpError::Permanent(format!("storytime renderer entry point missing: {}", script.display())));
    }
    let mut cmd = Command::new(node_bin(settings)?);
    cmd.current_dir(dir).arg(&script).arg("--spec").arg(spec).arg("--out").arg(out).arg("--thumb").arg(thumb);
    cmd.args(["--concurrency", &settings.concurrency.to_string(), "--crf", &settings.crf.to_string()]);
    let timeout = Duration::from_secs(settings.timeout_s.max(0) as u64);
    let done = (tools.run)(&mut cmd, timeout).map_err(|e| match e {
        RunError::Timeout { .. } => SvpError::render("timeout", format!("renderer timed out after {}s", settings.timeout_s)),
        RunError::NotFound => SvpError::permanent("node could not be started; install Node or set SVP_NODE"),
        RunError::Start(e) => SvpError::Other(format!("the renderer could not be started: {e}")),
    })?;
    // the last line that is a JSON object is the result
    let is_object = |l: &str| serde_json::from_str::<Value>(l.trim()).ok().filter(Value::is_object);
    let result = done.stdout.lines().rev().find_map(is_object).unwrap_or_default();
    if done.code == 0 && result["ok"] == true {
        return Ok(());
    }
    let error = match &result["error"] {
        Value::Null => "no result line from renderer".to_string(),
        Value::String(s) => s.clone(),
        other => other.to_string(),
    };
    let signature = format!("node:{}:{}", done.code, first_chars(&no_digits(&error, "[0-9]+"), 160));
    let tail = last_chars(&done.stderr, STDERR_TAIL_CHARS).trim();
    Err(SvpError::render(signature, format!("renderer exit {}: {error}\n--- stderr tail ---\n{tail}", done.code)))
}

/// Check the render against the spec (duration, size, fps, codecs, thumbnail).
pub fn verify(spec: &StorySpec, video: &Path, thumb: &Path) -> Result<MediaInfo> {
    for (file, signature) in [(video, "missing-output"), (thumb, "missing-thumb")] {
        if !file.is_file() {
            let name = file.file_name().unwrap_or_default().to_string_lossy();
            return Err(SvpError::render(signature, format!("renderer did not produce {name}")));
        }
    }
    let info = ffprobe(video)?;
    let mut problems = Vec::new();
    if (info.duration_s - spec.duration_s).abs() > DURATION_TOLERANCE_S {
        problems.push(format!("duration {:.2}s != spec {:.2}s", info.duration_s, spec.duration_s));
    }
    if (info.width, info.height) != (spec.width, spec.height) {
        problems.push(format!("size {}x{}", info.width, info.height));
    }
    if (info.fps - spec.fps as f64).abs() > 0.01 {
        problems.push(format!("fps {:.3} != {}", info.fps, spec.fps));
    }
    if info.video_codec != "h264" {
        problems.push(format!("video codec {}", info.video_codec));
    }
    if info.audio_codec.as_deref() != Some("aac") {
        problems.push(format!("audio codec {}", info.audio_codec.as_deref().unwrap_or("None")));
    }
    if !problems.is_empty() {
        let signature = format!("verify:{}", no_digits(&problems.join(";"), r"[0-9.]+"));
        return Err(SvpError::render(signature, format!("output verification failed: {}", problems.join("; "))));
    }
    let t = ffprobe(thumb)?;
    if (t.width, t.height) != (1080, 1920) {
        return Err(SvpError::render("thumb-size", format!("thumbnail is {}x{}, expected 1080x1920", t.width, t.height)));
    }
    Ok(info)
}

/// Deletes its files when dropped, so a failed render leaves no temporaries.
struct TempFiles<const N: usize>([PathBuf; N]);

impl<const N: usize> TempFiles<N> {
    fn new(files: [PathBuf; N]) -> Self {
        files.iter().for_each(|p| drop(std::fs::remove_file(p)));
        Self(files)
    }
}

impl<const N: usize> Drop for TempFiles<N> {
    fn drop(&mut self) {
        self.0.iter().for_each(|p| drop(std::fs::remove_file(p)));
    }
}

fn render(item_dir: &Path, spec_path: &Path, spec: &StorySpec, settings: &RenderSettings, tools: &Tools) -> Result<MediaInfo> {
    let tmp = TempFiles::new(["final.tmp.mp4", "thumb.tmp.jpg", "final.small.mp4"].map(|n| item_dir.join(n)));
    let [out, thumb, small] = &tmp.0;
    tools.on_gpu(|| run_renderer(spec_path, out, thumb, settings, tools))??;
    let mut info = verify(spec, out, thumb)?;
    if info.size_bytes > MAX_BYTES {
        reencode(out, small, settings.crf + 4)?;
        std::fs::rename(small, out)?;
        info = verify(spec, out, thumb)?;
        if info.size_bytes > MAX_BYTES {
            let mb = info.size_bytes as f64 / 1e6;
            return Err(SvpError::render("oversize", format!("output is {mb:.1} MB; limit 45 MB")));
        }
    }
    std::fs::rename(out, item_dir.join("final.mp4"))?;
    std::fs::rename(thumb, item_dir.join("thumb.jpg"))?;
    Ok(info)
}

/// First failure: retryable; the same failure again: permanent.
fn remember_failure(item_dir: &Path, error: SvpError) -> SvpError {
    let SvpError::Render { signature, detail } = error else { return error };
    let marker = item_dir.join("render_fail.txt");
    let repeated = std::fs::read_to_string(&marker).is_ok_and(|previous| previous.trim() == signature.trim());
    if let Err(e) = std::fs::write(&marker, &signature) {
        logging::warning(LOG, &format!("could not write {}: {e}", marker.display()));
    }
    if repeated {
        SvpError::Permanent(format!("render failed twice with the same error: {detail}"))
    } else {
        SvpError::Retryable(detail)
    }
}

fn load<T: crate::core::validate::Model>(item_dir: &Path, name: &str) -> Result<T> {
    let path = item_dir.join(name);
    if !path.is_file() {
        return Err(SvpError::Permanent(format!("{name} not found in {}", item_dir.display())));
    }
    read_model(&path)
}

/// Render `<item_dir>/final.mp4` + `thumb.jpg` from `voice.json` and `scenes.json`; returns the video path.
pub fn assemble_episode(
    item_dir: &Path, episode: &Episode, bible: &SeriesBible, settings: &Settings, tools: &Tools,
) -> Result<PathBuf> {
    let item_dir = resolve(item_dir);
    let problems = validate_cast(episode, bible);
    if !problems.is_empty() {
        return Err(SvpError::Permanent(format!("episode does not match the cast: {}", problems.join("; "))));
    }
    let voice: VoiceTrack = load(&item_dir, "voice.json")?;
    let scenes: SceneManifest = load(&item_dir, "scenes.json")?;
    let st = &settings.storytime;
    let spec = build_spec(&item_dir, episode, &voice, &scenes, st, &Sounds::default())?;
    if !(st.min_episode_s..=st.max_episode_s).contains(&spec.duration_s) {
        logging::warning(LOG, &format!(
            "episode runs {:.1}s, outside {:.0}-{:.0}s", spec.duration_s, st.min_episode_s, st.max_episode_s
        ));
    }
    let spec_path = item_dir.join("story_spec.json");
    write_json_atomic(&spec_path, &spec)?;
    let info = render(&item_dir, &spec_path, &spec, &settings.render, tools).map_err(|e| remember_failure(&item_dir, e))?;
    let _ = std::fs::remove_file(item_dir.join("render_fail.txt"));
    let name = item_dir.file_name().unwrap_or_default().to_string_lossy();
    logging::info(LOG, &format!("assembled {name}: {:.1}s {:.1} MB", info.duration_s, info.size_bytes as f64 / 1e6));
    Ok(item_dir.join("final.mp4"))
}
