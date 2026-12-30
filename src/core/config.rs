//! `config/settings.yaml`. Unknown keys are allowed (and ignored).

use std::path::Path;

use super::error::{Result, SvpError};
use super::io::parse_yaml;
use super::validate::{Errors, Fields, Model, Range, parse_model};
use serde_json::Value;

#[derive(Debug, Clone, PartialEq)]
pub struct RenderSettings {
    pub node_bin: String,
    pub concurrency: i64,
    pub timeout_s: i64,
    /// x264 quality (lower = sharper, bigger file)
    pub crf: i64,
}

impl Default for RenderSettings {
    fn default() -> Self {
        Self { node_bin: "node".into(), concurrency: 2, timeout_s: 600, crf: 17 }
    }
}

/// Storytime: the series bible, Blender, render and QA limits.
#[derive(Debug, Clone, PartialEq)]
pub struct StorytimeSettings {
    /// under config/
    pub bible_file: String,
    pub blender_exe: String,
    /// "draft" = 540x960, few samples (tests, previews); "final"
    pub scene_quality: String,
    /// one Blender run (a whole episode's frames)
    pub scene_timeout_s: f64,
    pub fps: i64,
    /// QA warns outside min..max
    pub min_episode_s: f64,
    pub max_episode_s: f64,
    /// words on screen at a time (1 = word by word)
    pub caption_words: i64,
    /// "animated" = Blender renders each shot as a short animation; "stills"
    pub motion: String,
    /// animation frame rate (30 = smooth; 15 halves Blender time)
    pub anim_fps: i64,
    /// bed under the voice; -.inf = no music
    pub music_volume_db: f64,
    pub sfx_volume_db: f64,
    /// slow push/pan on shots; off = static cuts (moves upscale the frame and soften it)
    pub camera_moves: bool,
    /// the whole first line as on-screen text from frame 0 (sound-off viewers get the premise)
    pub hook_card: bool,
    /// shot 0 opens with a short zoom settle, so the first second moves (shots without an effect)
    pub open_punch: bool,
    /// channel handle, small at the top of every video (not the thumbnail); "" = none
    pub watermark: String,
    /// also a 61-75 s TikTok cut from the shots marked extended (Creator Rewards needs >60 s)
    pub long_cut: bool,
}

impl Default for StorytimeSettings {
    fn default() -> Self {
        Self {
            bible_file: "storytime_bible.yaml".into(),
            blender_exe: "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe".into(),
            scene_quality: "final".into(),
            scene_timeout_s: 1800.0,
            fps: 30,
            min_episode_s: 30.0,
            max_episode_s: 100.0,
            caption_words: 1,
            motion: "animated".into(),
            anim_fps: 30,
            music_volume_db: -26.0,
            sfx_volume_db: -8.0,
            camera_moves: false,
            hook_card: true,
            open_punch: true,
            watermark: String::new(),
            long_cut: false,
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct Settings {
    pub timezone: String,
    pub render: RenderSettings,
    pub storytime: StorytimeSettings,
}

impl Default for Settings {
    fn default() -> Self {
        Self { timezone: "America/New_York".into(), render: RenderSettings::default(), storytime: StorytimeSettings::default() }
    }
}

impl Model for RenderSettings {
    const NAME: &'static str = "RenderSettings";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let d = Self::default();
        let out = Self {
            node_bin: f.str_or("node_bin", &d.node_bin),
            concurrency: f.int("concurrency", Some(d.concurrency), Range::ANY),
            timeout_s: f.int("timeout_s", Some(d.timeout_s), Range::ANY),
            crf: f.int("crf", Some(d.crf), Range::ANY),
        };
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for StorytimeSettings {
    const NAME: &'static str = "StorytimeSettings";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let d = Self::default();
        let any = Range::ANY;
        let out = Self {
            bible_file: f.str_or("bible_file", &d.bible_file),
            blender_exe: f.str_or("blender_exe", &d.blender_exe),
            scene_quality: f.literal("scene_quality", &d.scene_quality, &["draft", "final"]),
            scene_timeout_s: f.float("scene_timeout_s", Some(d.scene_timeout_s), any),
            fps: f.int("fps", Some(d.fps), any),
            min_episode_s: f.float("min_episode_s", Some(d.min_episode_s), any),
            max_episode_s: f.float("max_episode_s", Some(d.max_episode_s), any),
            caption_words: f.int("caption_words", Some(d.caption_words), any),
            motion: f.literal("motion", &d.motion, &["stills", "animated"]),
            anim_fps: f.int("anim_fps", Some(d.anim_fps), any),
            music_volume_db: f.float("music_volume_db", Some(d.music_volume_db), any),
            sfx_volume_db: f.float("sfx_volume_db", Some(d.sfx_volume_db), any),
            camera_moves: f.bool_or("camera_moves", d.camera_moves),
            hook_card: f.bool_or("hook_card", d.hook_card),
            open_punch: f.bool_or("open_punch", d.open_punch),
            watermark: f.str_or("watermark", &d.watermark),
            long_cut: f.bool_or("long_cut", d.long_cut),
        };
        f.done(|| out, |_| Ok(()))
    }
}

impl Model for Settings {
    const NAME: &'static str = "Settings";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            timezone: f.str_or("timezone", "America/New_York"),
            render: f.opt_model("render", false).unwrap_or_default(),
            storytime: f.opt_model("storytime", false).unwrap_or_default(),
        };
        f.done(|| out, |_| Ok(()))
    }
}

/// Load and validate `settings.yaml`.
pub fn load_settings(config_dir: &Path) -> Result<Settings> {
    let path = config_dir.join("settings.yaml");
    if !path.exists() {
        return Err(SvpError::Permanent(format!("no settings.yaml in {}", config_dir.display())));
    }
    let raw = parse_yaml(&std::fs::read_to_string(&path)?)
        .map_err(|e| SvpError::Permanent(format!("invalid YAML in {}: {e}", path.display())))?;
    let raw = if raw.is_null() { Value::Object(Default::default()) } else { raw };
    if !raw.is_object() {
        return Err(SvpError::Permanent(format!("{} must contain a mapping at the top level", path.display())));
    }
    parse_model(&raw).map_err(|e| SvpError::Permanent(format!("{} is invalid: {}", path.display(), e.join("; "))))
}
