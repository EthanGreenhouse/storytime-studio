//! Shared by the integration tests: the fixtures, a throwaway studio, and fakes for Blender, the renderer and Kokoro.
#![allow(dead_code)]

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use chrono::{DateTime, TimeZone, Utc};
use serde_json::{Value, json};
use svp::audio::align::Timed;
use svp::audio::speech::{Speech, TtsEngine};
use svp::core::context::Context;
use svp::core::error::Result;
use svp::core::io::{parse_yaml, read_json, write_json_atomic};
use svp::core::process::{Finished, RunError, ffmpeg, find_media_tool};
use svp::core::tools::Tools;
use svp::core::validate::{Model, parse_model};
use svp::storytime::models::{Episode, SeriesBible};
use tempfile::TempDir;

pub const RATE: u32 = 24000;

pub fn repo(rel: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join(rel)
}

pub fn text(path: impl AsRef<Path>) -> String {
    std::fs::read_to_string(path.as_ref()).unwrap_or_else(|e| panic!("{}: {e}", path.as_ref().display()))
}

pub fn parse<T: Model>(v: &Value) -> T {
    parse_model(v).unwrap_or_else(|e| panic!("{e:?}"))
}

pub fn problems<T: Model>(v: &Value) -> String {
    match parse_model::<T>(v) {
        Ok(_) => panic!("{v} was accepted"),
        Err(e) => e.join("\n"),
    }
}

// -- fixtures -------------------------------------------------------------------------------------------------------------

pub fn week_json() -> Value {
    read_json(&repo("tests/fixtures/storytime/episode_week.json")).unwrap()
}

pub fn sample_json() -> Value {
    read_json(&repo("tests/fixtures/storytime/episode_sample.json")).unwrap()
}

pub fn week() -> Episode {
    parse(&week_json())
}

pub fn sample() -> Episode {
    parse(&sample_json())
}

pub fn bible_json() -> Value {
    parse_yaml(&text(repo("config/storytime_bible.yaml"))).unwrap()
}

pub fn bible() -> SeriesBible {
    parse(&bible_json())
}

/// The shots of the draft that are bonus beats (TUESDAY and FRIDAY, 10 words together).
pub const EXTENDED: [i64; 2] = [9, 20];

/// The week episode, written the way the model would: no indexes, flat overlay, "" instead of null.
pub fn draft() -> Value {
    let ep = week_json();
    let or_empty = |v: &Value| if v.is_null() { json!("") } else { v.clone() };
    let lines: Vec<Value> = ep["lines"].as_array().unwrap().iter().map(|l| {
        json!({"speaker": l["speaker"], "text": l["text"], "emphasis": l["emphasis"], "pause_after_s": l["pause_after_s"]})
    }).collect();
    let shots: Vec<Value> = ep["shots"].as_array().unwrap().iter().map(|s| {
        let mut characters = s["characters"].clone();
        for c in characters.as_array_mut().unwrap() {
            c["prop"] = or_empty(&c["prop"]);
        }
        json!({
            "lines": s["lines"], "set": s["set"], "camera": s["camera"], "crowd": s["crowd"], "props": s["props"],
            "focus": or_empty(&s["focus"]), "header": or_empty(&s["header"]), "effect": s["effect"], "sfx": s["sfx"],
            "overlay_kind": s["overlay"]["kind"], "overlay_label": s["overlay"]["label"],
            "overlay_value": s["overlay"]["value"], "characters": characters,
            "extended": EXTENDED.contains(&s["index"].as_i64().unwrap()),
        })
    }).collect();
    json!({
        "title": ep["title"], "rule": ep["rule"], "caption": ep["caption"], "hashtags": ep["hashtags"], "guests": [],
        "lines": lines, "shots": shots, "send_to_friend_who": "says he's locking in every single week", "structure": "week",
    })
}

// -- fakes ----------------------------------------------------------------------------------------------------------------

/// One tone per word (pitch by voice), with word times like Kokoro's.
pub struct FakeEngine {
    pub with_times: bool,
    pub word_s: f64,
    /// what `recognize` hears
    pub heard: Vec<Timed>,
    pub calls: Arc<Mutex<Vec<(String, String, f64)>>>,
}

impl Default for FakeEngine {
    fn default() -> Self {
        Self { with_times: true, word_s: 0.3, heard: Vec::new(), calls: Arc::default() }
    }
}

impl TtsEngine for FakeEngine {
    fn synthesize(&mut self, text: &str, voice: &str, speed: f64) -> Result<Speech> {
        self.calls.lock().unwrap().push((text.into(), voice.into(), speed));
        let rate = f64::from(RATE);
        let pitch = f64::from(180 + 7 * (voice.bytes().map(u32::from).sum::<u32>() % 40));
        let n = (self.word_s / speed * rate) as usize;
        let tau = std::f64::consts::TAU;
        let tone = (0..n).map(|i| {
            let hann = 0.5 - 0.5 * (tau * i as f64 / (n - 1) as f64).cos();
            (0.3 * (tau * pitch * i as f64 / rate).sin() * hann) as f32
        });
        let quiet = vec![0.0f32; RATE as usize / 10];
        let words: Vec<&str> = text.split_whitespace().collect();
        let mut samples = quiet.clone();
        words.iter().for_each(|_| samples.extend(tone.clone()));
        samples.extend(&quiet);
        let d = n as f64 / rate;
        let time = |(i, w): (usize, &&str)| (w.to_string(), 0.1 + i as f64 * d, 0.1 + (i + 1) as f64 * d);
        let times = self.with_times.then(|| words.iter().enumerate().map(time).collect());
        Ok(Speech { samples, sample_rate: RATE, words: times })
    }

    fn recognize(&mut self, _wav: &Path) -> Vec<Timed> {
        self.heard.clone()
    }
}

/// A PNG as far as the pipeline looks: the signature and enough bytes.
pub fn png() -> Vec<u8> {
    let mut v = b"\x89PNG\r\n\x1a\n".to_vec();
    v.resize(4008, 0);
    v
}

pub fn args(cmd: &Command) -> Vec<String> {
    cmd.get_args().map(|a| a.to_string_lossy().into_owned()).collect()
}

fn after(args: &[String], flag: &str) -> PathBuf {
    args[args.iter().position(|a| a == flag).unwrap() + 1].clone().into()
}

pub fn finished(code: i32, stdout: &str, stderr: &str) -> std::result::Result<Finished, RunError> {
    Ok(Finished { code, stdout: stdout.into(), stderr: stderr.into() })
}

/// Blender: writes every picture the job asks for, except the ones in `skip`.
pub fn fake_blender(cmd: &Command, skip: &[&str]) -> std::result::Result<Finished, RunError> {
    let job = read_json(&after(&args(cmd), "--")).unwrap();
    let out = PathBuf::from(job["output_dir"].as_str().unwrap());
    let save = |rel: &str| {
        if !skip.contains(&rel) {
            std::fs::create_dir_all(out.join(rel).parent().unwrap()).unwrap();
            std::fs::write(out.join(rel), png()).unwrap();
        }
    };
    let mut anchors = serde_json::Map::new();
    for f in job["frames"].as_array().unwrap() {
        save(f["file"].as_str().unwrap());
        f["variants"].as_array().unwrap().iter().for_each(|v| save(v["file"].as_str().unwrap()));
        if let Some(n) = f["anim"]["frame_count"].as_u64() {
            (0..n).for_each(|k| save(&format!("{}/f_{k:04}.png", f["anim"]["dir"].as_str().unwrap())));
            let head = |c: &Value| (c["id"].as_str().unwrap().to_string(), json!({"x": 0.5, "y": 0.4, "r": 0.2}));
            let heads: serde_json::Map<_, _> = f["characters"].as_array().unwrap().iter().map(head).collect();
            anchors.insert(f["shot_index"].to_string(), heads.into());
        }
    }
    if !anchors.is_empty() {
        write_json_atomic(&out.join("anchors.json"), &anchors).unwrap();
    }
    finished(0, "SB: blender 5.3.1 frames 27\nSB: done 3.0s\n", "")
}

/// False (after saying so) where FFmpeg is not installed.
pub fn has_ffmpeg() -> bool {
    let ok = find_media_tool("ffmpeg").is_ok() && find_media_tool("ffprobe").is_ok();
    if !ok {
        eprintln!("skipped: needs ffmpeg and ffprobe");
    }
    ok
}

/// Run ffmpeg with the arguments in `spec` (no spaces inside one), writing `out`.
pub fn make_media(spec: &str, out: &Path) {
    let mut a: Vec<String> = format!("-y -v error {spec}").split_whitespace().map(String::from).collect();
    a.push(out.to_string_lossy().into_owned());
    ffmpeg(&a).unwrap().unwrap();
}

/// The Remotion renderer: a plain picture of the right shape and length. One length is encoded once per test binary.
pub fn fake_renderer(cmd: &Command) -> std::result::Result<Finished, RunError> {
    static MADE: OnceLock<(TempDir, Mutex<Vec<String>>)> = OnceLock::new();
    let (dir, made) = MADE.get_or_init(|| (tempfile::tempdir().unwrap(), Mutex::default()));
    let a = args(cmd);
    let seconds = read_json(&after(&a, "--spec")).unwrap()["duration_s"].to_string();
    let (video, thumb) = (dir.path().join(format!("{seconds}.mp4")), dir.path().join("t.jpg"));
    let mut made = made.lock().unwrap();
    if !made.contains(&seconds) {
        make_media(&format!("-f lavfi -i color=c=teal:s=1080x1920:r=30:d={seconds} -f lavfi -i sine=f=440:r=48000:d={seconds} \
             -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac"), &video);
        make_media("-f lavfi -i color=c=teal:s=1080x1920 -frames:v 1", &thumb);
        made.push(seconds);
    }
    std::fs::copy(&video, after(&a, "--out")).unwrap();
    std::fs::copy(&thumb, after(&a, "--thumb")).unwrap();
    finished(0, "{\"ok\":true}\n", "")
}

/// Every heavy step faked; `run` handles Blender and the renderer.
pub fn tools_with(run: impl Fn(&Command) -> std::result::Result<Finished, RunError> + 'static) -> Tools {
    Tools {
        run: Box::new(move |cmd, _timeout: Duration| run(cmd)),
        engine: Some(Mutex::new(Box::new(FakeEngine::default()))),
        lock_gpu: false,
        renderer_dir: repo("renderer"),
    }
}

pub fn tools() -> Tools {
    tools_with(|cmd| if args(cmd).iter().any(|a| a == "--spec") { fake_renderer(cmd) } else { fake_blender(cmd, &[]) })
}

/// A Remotion project folder that looks installed.
pub fn renderer_dir(root: &Path) -> PathBuf {
    let dir = root.join("renderer");
    std::fs::create_dir_all(dir.join("node_modules")).unwrap();
    std::fs::create_dir_all(dir.join("src/storytime")).unwrap();
    std::fs::write(dir.join("src/storytime/render.mjs"), "").unwrap();
    dir
}

// -- a throwaway studio ---------------------------------------------------------------------------------------------------

pub fn noon() -> DateTime<Utc> {
    Utc.with_ymd_and_hms(2026, 12, 25, 17, 0, 0).unwrap()
}

/// A data root with the real settings and bible.
pub fn studio_root() -> TempDir {
    let dir = tempfile::tempdir().unwrap();
    std::fs::create_dir(dir.path().join("config")).unwrap();
    for f in ["settings.yaml", "storytime_bible.yaml"] {
        std::fs::copy(repo("config").join(f), dir.path().join("config").join(f)).unwrap();
    }
    dir
}

/// A studio with every tool faked.
pub fn studio() -> (TempDir, Context) {
    let dir = studio_root();
    let mut ctx = Context::open(dir.path(), noon).unwrap();
    ctx.tools = tools();
    ctx.tools.renderer_dir = renderer_dir(dir.path());
    ctx.settings.storytime.scene_quality = "draft".into();
    ctx.settings.render.node_bin = std::env::current_exe().unwrap().to_string_lossy().into_owned();
    (dir, ctx)
}

pub fn give_draft(ctx: &Context, item_id: &str, draft: &Value) {
    write_json_atomic(&ctx.paths.item_dir(item_id).unwrap().join("draft.json"), draft).unwrap();
}

/// Assert that `haystack` has every needle.
#[track_caller]
pub fn has(haystack: &str, needles: &[&str]) {
    needles.iter().for_each(|n| assert!(haystack.contains(n), "no {n:?} in:\n{haystack}"));
}
