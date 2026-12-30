//! Real Blender and real Remotion. Both are slow and need those tools: `cargo test --test slow -- --ignored`.

mod common;

use std::path::Path;

use common::*;
use serde_json::{Value, json};
use svp::core::config::{Settings, load_settings};
use svp::core::context::Context;
use svp::core::io::{read_json, write_json_atomic};
use svp::core::process::ffprobe;
use svp::core::tools::Tools;
use svp::storytime::assemble::{render::assemble_episode, voice};
use svp::storytime::blender::render::{Options, Output, blender_command, build_job, render_scenes};
use svp::storytime::models::Episode;

#[test]
#[ignore = "needs Blender"]
fn blender_renders_two_draft_shots() {
    let exe = load_settings(&repo("config")).unwrap().storytime.blender_exe;
    assert!(Path::new(&exe).is_file(), "no Blender at {exe}");
    let dir = tempfile::tempdir().unwrap();
    let (ep, b) = (sample(), bible());
    let output = Output { quality: "draft", variants: true, voice: None, anim_fps: 30 };
    let mut job = build_job(&ep, &b, dir.path(), &output).unwrap();
    let only = ["shot_01_a.png", "shot_03_a.png"]; // medium and extreme close-up
    job.only = Some(only.map(String::from).to_vec());
    let path = dir.path().join("job.json");
    write_json_atomic(&path, &job).unwrap();
    let done = blender_command(&exe, "scene_builder.py", &path).output().unwrap();
    assert!(done.status.success(), "{}", String::from_utf8_lossy(&done.stdout));
    for name in only {
        assert_eq!(image::image_dimensions(dir.path().join(name)).unwrap(), (540, 960));
    }
    assert!(!dir.path().join("shot_00_a.png").exists());
}

/// The first six shots of the sample episode, one line each.
fn six_shots() -> Episode {
    let mut ep = sample_json();
    for list in ["lines", "shots"] {
        ep[list].as_array_mut().unwrap().truncate(6);
    }
    for (i, s) in ep["shots"].as_array_mut().unwrap().iter_mut().enumerate() {
        s["lines"] = json!([i]);
    }
    parse(&ep)
}

#[test]
#[ignore = "needs Node, `npm ci` in renderer/ and FFmpeg 7"]
fn remotion_renders_a_short_episode() {
    let dir = studio_root();
    let ctx = Context::open(dir.path(), noon).unwrap();
    let (d, ep, b) = (ctx.paths.item_dir("story_mini").unwrap(), six_shots(), bible());
    let settings = Settings::default();
    voice::synthesize(&d, &ep, &b, &tools()).unwrap();
    render_scenes(&d, &ep, &b, &settings.storytime, None, &Options::default(), &tools()).unwrap();
    // the fake Blender leaves empty pictures; the browser needs real ones
    let manifest: Value = read_json(&d.join("scenes.json")).unwrap();
    for s in manifest["shots"].as_array().unwrap() {
        let pictures = s["frames"].as_array().unwrap().iter().chain(s["variants"].as_object().unwrap().values());
        pictures.for_each(|p| image::RgbImage::from_pixel(540, 960, image::Rgb([40, 90, 160])).save(d.join(p.as_str().unwrap())).unwrap());
    }
    let real = Tools { lock_gpu: false, ..Tools::default() };
    let video = assemble_episode(&d, &ep, &b, &settings, &real).unwrap();
    let info = ffprobe(&video).unwrap();
    assert_eq!((info.width, info.height, info.video_codec.as_str(), info.audio_codec.as_deref()), (1080, 1920, "h264", Some("aac")));
    assert_eq!(ffprobe(&d.join("thumb.jpg")).unwrap().width, 1080);
}
