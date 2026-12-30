//! `svp preview`: render an episode's shot frames outside the pipeline, usually a few of them in draft quality.

use std::path::PathBuf;
use std::time::Instant;

use super::render::{Options, Output, blender_command, build_job, count_frames, render_scenes};
use crate::core::config::StorytimeSettings;
use crate::core::error::{Result, SvpError};
use crate::core::io::{read_model, write_json_atomic};
use crate::core::num::str_list;
use crate::core::tools::Tools;
use crate::storytime::models::{Episode, VoiceTrack};
use crate::storytime::stages::read_bible;

#[derive(clap::Args)]
pub struct Args {
    /// episode.json
    episode: PathBuf,
    /// series bible yaml
    bible: PathBuf,
    out_dir: PathBuf,
    /// 540x960, very few samples
    #[arg(long)]
    draft: bool,
    /// skip the talk/blink variant frames
    #[arg(long)]
    no_variants: bool,
    /// voice.json: render animated image sequences
    #[arg(long)]
    voice: Option<PathBuf>,
    /// animation fps
    #[arg(long, default_value_t = StorytimeSettings::default().anim_fps)]
    fps: i64,
    /// path to blender.exe
    #[arg(long, default_value_t = StorytimeSettings::default().blender_exe)]
    blender: String,
    /// render only these frame filenames
    #[arg(long, num_args = 0..)]
    only: Vec<String>,
}

pub fn run(args: &Args) -> Result<()> {
    let episode: Episode = read_model(&args.episode)?;
    let bible = read_bible(&args.bible)?;
    let voice = args.voice.as_deref().map(read_model::<VoiceTrack>).transpose()?;
    let quality = if args.draft { "draft" } else { "final" };
    let scenes = args.out_dir.join("scenes");
    let t0 = Instant::now();
    if !args.only.is_empty() {
        std::fs::create_dir_all(&scenes)?;
        let output = Output { quality, variants: !args.no_variants, voice: voice.as_ref(), anim_fps: args.fps };
        let mut job = build_job(&episode, &bible, &scenes, &output)?;
        job.only = Some(args.only.clone());
        let job_path = scenes.join("job.json");
        write_json_atomic(&job_path, &job)?;
        let status = blender_command(&args.blender, "scene_builder.py", &job_path)
            .status()
            .map_err(|e| SvpError::Permanent(format!("Blender could not be started ({}): {e}", args.blender)))?;
        if !status.success() {
            return Err(SvpError::Other(format!("Blender failed ({status}); see its output above")));
        }
        println!("rendered {} in {:.1}s -> {}", str_list(&args.only), t0.elapsed().as_secs_f64(), scenes.display());
        return Ok(());
    }
    let settings =
        StorytimeSettings { blender_exe: args.blender.clone(), anim_fps: args.fps, ..StorytimeSettings::default() };
    let options = Options { quality: Some(quality), no_variants: args.no_variants };
    let manifest = render_scenes(&args.out_dir, &episode, &bible, &settings, voice.as_ref(), &options, &Tools::default())?;
    println!("{} frames in {:.1}s -> {}", count_frames(&manifest), t0.elapsed().as_secs_f64(), scenes.display());
    let log = std::fs::read_to_string(scenes.join("blender.log")).unwrap_or_default();
    log.lines().filter(|l| l.starts_with("SB: frame")).for_each(|l| println!("{l}"));
    Ok(())
}
