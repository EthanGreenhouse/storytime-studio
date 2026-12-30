//! Render an episode's shots to PNG frames with Blender.
//!
//! [`render_scenes`] resolves every shot's characters (series cast + episode guests), writes `scenes/job.json`, runs ONE
//! Blender process (EEVEE) for the whole episode under the machine-wide GPU lock, checks the PNGs, and writes
//! `scenes/shot_XX_a.png` (+ `_b` for shots with a `second_frame`) plus `scenes.json` (a [`SceneManifest`]).
//!
//! talk/blink variants: for every shot Blender also renders, from the same camera/layout/lights, `shot_XX_<id>_half.png` and
//! `shot_XX_<id>_open.png` for each on-screen character who speaks one of the shot's lines, and `shot_XX_blink.png` (all
//! eyes closed); they are listed in `ShotFrames.variants` as `"<id>:half"`, `"<id>:open"`, `"blink"`.

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use regex::Regex;
use serde::Serialize;

use super::anim_plan::{ShotPlan, shot_plan};
use crate::core::config::StorytimeSettings;
use crate::core::error::{Result, SvpError};
use crate::core::io::{read_json, write_json_atomic};
use crate::core::num::quoted;
use crate::core::paths::{repo_root, resolved_str};
use crate::core::process::RunError;
use crate::core::tools::Tools;
use crate::storytime::assemble::timeline::shot_windows;
use crate::storytime::catalog as c;
use crate::storytime::models::{
    AnchorsFile, CharacterLook, Episode, SceneManifest, SeriesBible, Shot, ShotCharacter, ShotFrames, VoiceTrack,
    parse_anchors, validate_cast,
};

/// an empty/black render compresses far below this
const MIN_PNG_BYTES: u64 = 2000;

struct Quality {
    width: i64,
    height: i64,
    samples: i64,
    /// Animated sequences: many frames per shot, so fewer samples.
    anim_samples: i64,
    raytracing: bool,
}

const DRAFT: Quality = Quality { width: 540, height: 960, samples: 4, anim_samples: 4, raytracing: false };
const FINAL: Quality = Quality { width: 1080, height: 1920, samples: 64, anim_samples: 24, raytracing: true };
/// Blender 5 maps PNG "compression" 0-100 to zlib levels: values below ~12 write RAW 6 MB frames, 15 gives ~2 MB for +0.06
/// s/frame (measured), 75 is 2x slower for 17% less.
const ANIM_PNG_COMPRESSION: i64 = 15;

// -- job.json -------------------------------------------------------------------------------------------------------------

/// The catalog names written into the job so Blender can verify it handles every one of them.
#[derive(Serialize)]
pub struct CatalogNames {
    sets: Vec<&'static str>,
    poses: Vec<&'static str>,
    expressions: Vec<&'static str>,
    props: Vec<&'static str>,
    cameras: Vec<&'static str>,
    positions: c::Names,
    looks: LookNames,
}

/// Look vocabulary by the name of the literal in `sb_*.py` that must define it.
#[derive(Serialize)]
#[allow(non_snake_case)]
struct LookNames {
    HANDLED_TOPS: c::Names,
    HANDLED_BOTTOMS: c::Names,
    HANDLED_HAIR_STYLES: c::Names,
    HANDLED_ACCESSORIES: c::Names,
    BUILD: c::Names,
    SKIN: c::Names,
    HAIR: c::Names,
    PALETTE: c::Names,
}

pub fn catalog_names() -> CatalogNames {
    CatalogNames {
        sets: c::names(c::SETS),
        poses: c::names(c::POSES),
        expressions: c::names(c::EXPRESSIONS),
        props: c::names(c::PROPS),
        cameras: c::names(c::CAMERAS),
        positions: c::POSITIONS,
        looks: LookNames {
            HANDLED_TOPS: c::TOPS,
            HANDLED_BOTTOMS: c::BOTTOMS,
            HANDLED_HAIR_STYLES: c::HAIR_STYLES,
            HANDLED_ACCESSORIES: c::ACCESSORIES,
            BUILD: c::BUILDS,
            SKIN: c::SKIN_TONES,
            HAIR: c::HAIR_COLORS,
            PALETTE: c::COLORS,
        },
    }
}

/// Character-look vocabulary (the Blender side builds random crowd extras from it).
#[derive(Serialize)]
pub struct Vocab {
    skin: c::Names,
    hair: Vec<&'static str>,
    hair_color: c::Names,
    top: c::Names,
    bottom: c::Names,
    build: c::Names,
    color: Vec<&'static str>,
}

/// `reserved_colors` (the cast's signature shirt colours) never appear on extras, so the cast stays easy to spot.
pub fn vocab(reserved_colors: &[&str]) -> Vocab {
    Vocab {
        skin: c::SKIN_TONES,
        hair: c::HAIR_STYLES.iter().copied().filter(|h| *h != "bald").collect(),
        hair_color: c::HAIR_COLORS,
        top: c::TOPS,
        bottom: c::BOTTOMS,
        build: c::BUILDS,
        color: c::COLORS.iter().copied().filter(|col| !reserved_colors.contains(col)).collect(),
    }
}

#[derive(Clone, Serialize)]
pub struct JobCharacter<'a> {
    id: &'a str,
    look: &'a CharacterLook,
    pose: &'a str,
    expression: &'a str,
    position: &'a str,
    facing: &'a str,
    prop: Option<&'a str>,
}

/// One extra picture of a frame: a mouth state of one character, or everyone's eyes closed.
#[derive(Clone, Serialize)]
pub struct Variant {
    pub key: String,
    pub file: String,
    pub state: &'static str,
    pub char: Option<String>,
}

#[derive(Clone, Serialize)]
pub struct Anim {
    #[serde(flatten)]
    pub plan: ShotPlan,
    /// folder of the image sequence, under `scenes/`
    pub dir: String,
}

#[derive(Clone, Serialize)]
pub struct JobFrame<'a> {
    pub shot_index: i64,
    pub set: &'a str,
    pub camera: &'a str,
    pub props: &'a [String],
    pub crowd: bool,
    pub focus: Option<&'a str>,
    pub seed: i64,
    pub crowd_look: Option<&'a CharacterLook>,
    pub characters: Vec<JobCharacter<'a>>,
    pub frame: &'static str,
    pub file: String,
    pub variants: Vec<Variant>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub anim: Option<Anim>,
}

impl JobFrame<'_> {
    /// The stills this frame writes.
    fn files(&self) -> impl Iterator<Item = &String> {
        std::iter::once(&self.file).chain(self.variants.iter().map(|v| &v.file))
    }
}

#[derive(Serialize)]
pub struct JobQuality {
    samples: i64,
    raytracing: bool,
}

/// `job.json`: everything `scene_builder.py` needs, fully resolved.
#[derive(Serialize)]
pub struct Job<'a> {
    pub output_dir: String,
    pub width: i64,
    pub height: i64,
    pub quality: JobQuality,
    pub draft: bool,
    pub catalog: CatalogNames,
    pub vocab: Vocab,
    pub frames: Vec<JobFrame<'a>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub png_compression: Option<i64>,
    /// render only these files (previews)
    #[serde(skip_serializing_if = "Option::is_none")]
    pub only: Option<Vec<String>>,
}

/// Ids of the on-screen characters (in shot order) who speak one of the shot's lines.
fn shot_speakers<'a>(episode: &Episode, shot: &'a Shot) -> Vec<&'a str> {
    let mut out: Vec<&str> = Vec::new();
    for ch in &shot.characters {
        if !out.contains(&ch.id.as_str()) && shot.lines.iter().any(|i| episode.lines[*i as usize].speaker == ch.id) {
            out.push(&ch.id);
        }
    }
    out
}

fn variant_entries(shot_index: i64, speakers: &[&str]) -> Vec<Variant> {
    let mouth = |who: &str, state: &'static str| Variant {
        key: format!("{who}:{state}"),
        file: format!("shot_{shot_index:02}_{who}_{state}.png"),
        state,
        char: Some(who.into()),
    };
    let blink = Variant { key: "blink".into(), file: format!("shot_{shot_index:02}_blink.png"), state: "blink", char: None };
    speakers.iter().flat_map(|who| c::MOUTH_STATES.iter().map(|s| mouth(who, s))).chain([blink]).collect()
}

/// What kind of frames to render.
pub struct Output<'a> {
    /// "draft" or "final"
    pub quality: &'a str,
    /// talk/blink variants (stills only)
    pub variants: bool,
    /// animated mode: every shot becomes an image sequence timed to this track, with talk and blinks baked in
    pub voice: Option<&'a VoiceTrack>,
    pub anim_fps: i64,
}

/// The job for `scene_builder.py`: every frame fully resolved (cast + guests looks, second frames, filenames).
pub fn build_job<'a>(episode: &'a Episode, bible: &'a SeriesBible, out_dir: &Path, output: &Output<'_>) -> Result<Job<'a>> {
    let q = match output.quality {
        "draft" => DRAFT,
        "final" => FINAL,
        other => return Err(SvpError::Permanent(format!("unknown scene quality {}", quoted(other)))),
    };
    let problems = validate_cast(episode, bible);
    if !problems.is_empty() {
        return Err(SvpError::Permanent(format!("episode does not match the series cast: {}", problems.join("; "))));
    }
    let looks: HashMap<&str, &CharacterLook> =
        bible.cast.iter().chain(&episode.guests).map(|c| (c.id.as_str(), &c.look)).collect();
    let entry = |ch: &'a ShotCharacter| JobCharacter {
        id: &ch.id,
        look: looks[ch.id.as_str()],
        pose: &ch.pose,
        expression: &ch.expression,
        position: &ch.position,
        facing: &ch.facing,
        prop: ch.prop.as_deref(),
    };
    let windows = output.voice.map(|v| shot_windows(episode, v)).transpose()?;
    let mut frames = Vec::new();
    for (i, shot) in episode.shots.iter().enumerate() {
        let name = |frame: &str| format!("shot_{:02}_{frame}.png", shot.index);
        let anim = output.voice.zip(windows.as_ref()).map(|(voice, windows)| Anim {
            plan: shot_plan(&episode.item_id, shot, episode, voice, windows[i], output.anim_fps),
            dir: format!("shot_{:02}", shot.index),
        });
        let first = JobFrame {
            shot_index: shot.index,
            set: &shot.set,
            camera: &shot.camera,
            props: &shot.props,
            crowd: shot.crowd,
            focus: shot.focus.as_deref(),
            seed: shot.index + 1,
            crowd_look: shot.crowd_look.as_deref().and_then(|id| looks.get(id).copied()),
            characters: shot.characters.iter().map(entry).collect(),
            frame: "a",
            file: name("a"),
            variants: if output.variants && anim.is_none() {
                variant_entries(shot.index, &shot_speakers(episode, shot))
            } else {
                Vec::new()
            },
            anim,
        };
        let second = shot.second_frame.as_ref().map(|ch| {
            let new = entry(ch);
            let mut characters = first.characters.clone();
            match characters.iter_mut().find(|c| c.id == new.id) {
                Some(old) => *old = new,
                None => characters.push(new),
            }
            JobFrame { characters, frame: "b", file: name("b"), variants: Vec::new(), anim: None, ..first.clone() }
        });
        frames.push(first);
        frames.extend(second);
    }
    let animated = output.voice.is_some();
    let shirts: Vec<&str> = bible.cast.iter().map(|c| c.look.top_color.as_str()).collect();
    Ok(Job {
        output_dir: resolved_str(out_dir),
        width: q.width,
        height: q.height,
        quality: JobQuality { samples: if animated { q.anim_samples } else { q.samples }, raytracing: q.raytracing },
        draft: output.quality == "draft",
        catalog: catalog_names(),
        vocab: vocab(&shirts),
        frames,
        png_compression: animated.then_some(ANIM_PNG_COMPRESSION),
        only: None,
    })
}

// -- running Blender ------------------------------------------------------------------------------------------------------

/// A script of the Blender library.
pub fn library_script(name: &str) -> PathBuf {
    repo_root().join("blender").join(name)
}

/// `blender -b ... -P <script> -- <job>`
pub fn blender_command(exe: &str, script: &str, job: &Path) -> Command {
    let mut cmd = Command::new(exe);
    cmd.args(["-b", "--factory-startup", "--python-exit-code", "1", "-P"]).arg(library_script(script)).arg("--").arg(job);
    cmd
}

/// The last 30 lines.
fn tail(text: &str) -> String {
    let lines: Vec<&str> = text.trim().lines().collect();
    lines[lines.len().saturating_sub(30)..].join("\n")
}

fn is_picture(path: &Path) -> bool {
    path.metadata().is_ok_and(|m| m.is_file() && m.len() >= MIN_PNG_BYTES)
}

/// Head circles at rest, written by `scene_builder.py`.
fn read_anchors(scenes_dir: &Path) -> Result<AnchorsFile> {
    let unusable = |e: &str| SvpError::Retryable(format!("Blender wrote no usable anchors.json: {e}"));
    let value = read_json(&scenes_dir.join("anchors.json")).map_err(|e| unusable(&e.to_string()))?;
    parse_anchors(&value).ok_or_else(|| unusable("unexpected contents"))
}

/// Run the job; Blender's output on success.
fn run_job(scenes_dir: &Path, job: &Job<'_>, settings: &StorytimeSettings, tools: &Tools) -> Result<String> {
    // stale frames from an earlier attempt must not pass the check
    for frame in &job.frames {
        frame.files().for_each(|name| drop(std::fs::remove_file(scenes_dir.join(name))));
        if let Some(anim) = &frame.anim {
            let _ = std::fs::remove_dir_all(scenes_dir.join(&anim.dir));
        }
    }
    let _ = std::fs::remove_file(scenes_dir.join("anchors.json"));
    let job_path = scenes_dir.join("job.json");
    write_json_atomic(&job_path, job)?;

    let mut cmd = blender_command(&settings.blender_exe, "scene_builder.py", &job_path);
    let timeout = Duration::try_from_secs_f64(settings.scene_timeout_s).unwrap_or(Duration::MAX);
    let done = tools.on_gpu(|| (tools.run)(&mut cmd, timeout))?.map_err(|e| match e {
        RunError::NotFound => SvpError::Permanent(format!("Blender executable not found: {}", settings.blender_exe)),
        RunError::Timeout { stdout, stderr } => SvpError::Retryable(format!(
            "Blender timed out after {:.0}s\n{}\n{}", settings.scene_timeout_s, tail(&stdout), tail(&stderr)
        )),
        RunError::Start(e) => SvpError::Retryable(format!("Blender could not be started: {e}")),
    })?;
    let out = format!("{}\n{}", done.stdout, done.stderr);
    let _ = std::fs::write(scenes_dir.join("blender.log"), &out); // only for reading later
    if done.code == 0 {
        Ok(out)
    } else if out.contains("catalog keys not handled") {
        Err(SvpError::Permanent(format!("Blender library lacks catalog keys:\n{}", tail(&out))))
    } else {
        Err(SvpError::Retryable(format!("Blender exited with code {}:\n{}", done.code, tail(&out))))
    }
}

/// What to render, when it isn't what the settings say (previews).
#[derive(Default)]
pub struct Options<'a> {
    /// "draft" or "final"; default: settings
    pub quality: Option<&'a str>,
    pub no_variants: bool,
}

/// Render all frames of `episode` into `item_dir/scenes` and return (and write) the manifest.
///
/// `settings.motion == "animated"` with a `voice` track renders every shot as an image sequence; without a voice track, or
/// with `motion: stills`, the stills + variants are rendered.
pub fn render_scenes(
    item_dir: &Path, episode: &Episode, bible: &SeriesBible, settings: &StorytimeSettings, voice: Option<&VoiceTrack>,
    options: &Options<'_>, tools: &Tools,
) -> Result<SceneManifest> {
    let voice = voice.filter(|_| settings.motion == "animated");
    let scenes_dir = item_dir.join("scenes");
    std::fs::create_dir_all(&scenes_dir)?;
    let output = Output {
        quality: options.quality.unwrap_or(&settings.scene_quality),
        variants: !options.no_variants,
        voice,
        anim_fps: settings.anim_fps,
    };
    let job = build_job(episode, bible, &scenes_dir, &output)?;
    let log = run_job(&scenes_dir, &job, settings, tools)?;

    let anchors = if voice.is_some() { read_anchors(&scenes_dir)? } else { AnchorsFile::new() };
    let mut shots: BTreeMap<i64, ShotFrames> = BTreeMap::new();
    for frame in &job.frames {
        let entry = shots.entry(frame.shot_index).or_insert_with(|| ShotFrames { index: frame.shot_index, ..Default::default() });
        if let Some(Anim { plan, dir }) = &frame.anim {
            for k in 0..plan.frame_count {
                if !is_picture(&scenes_dir.join(dir).join(format!("f_{k:04}.png"))) {
                    let what = format!("f_{k:04}.png of {dir}");
                    return Err(SvpError::Retryable(format!("Blender produced no usable frame {what}:\n{}", tail(&log))));
                }
            }
            std::fs::copy(scenes_dir.join(dir).join("f_0000.png"), scenes_dir.join(&frame.file))?;
            entry.sequence = Some(format!("scenes/{dir}/f_%04d.png"));
            entry.sequence_fps = Some(plan.fps);
            entry.frame_count = Some(plan.frame_count as i64);
            entry.anchors = anchors.get(&frame.shot_index.to_string()).cloned().unwrap_or_default();
        }
        if let Some(name) = frame.files().find(|name| !is_picture(&scenes_dir.join(name))) {
            return Err(SvpError::Retryable(format!("Blender produced no usable frame {name}:\n{}", tail(&log))));
        }
        entry.frames.push(format!("scenes/{}", frame.file));
        entry.variants.extend(frame.variants.iter().map(|v| (v.key.clone(), format!("scenes/{}", v.file))));
    }
    let version = Regex::new(r"SB: blender (\S+)").expect("valid regex");
    let version = version.captures(&log).map_or("?".to_string(), |m| m[1].to_string());
    let manifest = SceneManifest {
        width: job.width,
        height: job.height,
        renderer: format!("blender {version} eevee"),
        mode: if voice.is_some() { "animated" } else { "stills" }.into(),
        shots: shots.into_values().collect(),
    };
    write_json_atomic(&item_dir.join("scenes.json"), &manifest)?;
    Ok(manifest)
}

/// Pictures in a manifest: stills, variants and sequence frames.
pub fn count_frames(manifest: &SceneManifest) -> usize {
    manifest.shots.iter().map(|s| s.frames.len() + s.variants.len() + s.frame_count.unwrap_or(0) as usize).sum()
}
