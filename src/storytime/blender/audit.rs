//! `svp audit`: find flickering surfaces in the Blender library.
//!
//! Builds a case per prop (placed and held), hair style, accessory, top, bottom, expression, pose and set, renders each with
//! a sub-pixel camera creep (`blender/audit_flicker.py`) and reports cases whose consecutive frames differ in more than a
//! few pixels by a lot: that is z-fighting (two faces in the same place), not motion.

use std::path::{Path, PathBuf};

use image::{GrayImage, Luma, RgbImage};
use serde_json::{Value, json};

use super::render::{blender_command, catalog_names, vocab};
use crate::core::config::StorytimeSettings;
use crate::core::error::{Result, SvpError};
use crate::core::io::write_json_atomic;
use crate::core::num::last_chars;
use crate::core::paths::resolve;
use crate::core::process::{self, RunError};
use crate::storytime::catalog as c;
use crate::storytime::models::SeriesBible;
use crate::storytime::stages::read_bible;

const WIDTH: u32 = 540;
const HEIGHT: u32 = 960;
/// per-channel difference that counts as "flipped"
const DIFF_LEVEL: u8 = 60;
/// flipped pixels (after a 3x3 opening that removes 1-px edge lines) per frame pair that flag a case
const MAX_PIXELS: usize = 25;

#[derive(clap::Args)]
pub struct Args {
    /// series bible yaml (its first cast member is the model)
    bible: PathBuf,
    out_dir: PathBuf,
    /// only cases whose name contains this
    #[arg(long, default_value = "")]
    only: String,
    #[arg(long, default_value_t = 6)]
    steps: usize,
    #[arg(long, default_value_t = 0.0004)]
    jitter: f64,
    /// path to blender.exe
    #[arg(long, default_value_t = StorytimeSettings::default().blender_exe)]
    blender: String,
}

/// Lay `changes` over an object.
fn with(mut base: Value, changes: Value) -> Value {
    if let (Some(b), Value::Object(new)) = (base.as_object_mut(), changes) {
        b.extend(new);
    }
    base
}

/// `(name, frame)` of every case.
fn cases(bible: &SeriesBible) -> Vec<(String, Value)> {
    let model = serde_json::to_value(&bible.cast[0].look).expect("plain data serializes");
    let look = |changes: Value| with(model.clone(), changes);
    let who = |changes: Value| {
        let base = json!({"id": "a", "look": model, "pose": "stand", "expression": "neutral", "position": "center",
                          "facing": "camera", "prop": null});
        with(base, changes)
    };
    let mut out: Vec<(String, Value)> = Vec::new();
    let mut case = |name: String, camera: &str, characters: Vec<Value>, changes: Value| {
        let base = json!({"name": name, "shot_index": out.len(), "set": "dorm_room", "camera": camera, "props": [],
                          "crowd": false, "focus": null, "seed": 3, "characters": characters});
        out.push((name, with(base, changes)));
    };
    let none = || json!({});
    for p in c::names(c::PROPS) {
        case(format!("prop_placed_{p}"), "prop_closeup", vec![], json!({"props": [p], "focus": p}));
        case(format!("prop_held_{p}"), "medium", vec![who(json!({"pose": "hold", "prop": p}))], none());
        case(format!("prop_stand_{p}"), "closeup", vec![who(json!({"prop": p}))], none());
    }
    for h in c::HAIR_STYLES {
        case(format!("hair_{h}"), "closeup", vec![who(json!({"look": look(json!({"hair": h, "accessory": "none"}))}))], none());
    }
    for a in c::ACCESSORIES {
        for h in ["swoop", "short"] {
            let l = look(json!({"hair": h, "accessory": a}));
            case(format!("acc_{a}_{h}"), "closeup", vec![who(json!({"look": l}))], none());
        }
    }
    for t in c::TOPS {
        case(format!("top_{t}"), "medium", vec![who(json!({"look": look(json!({"top": t}))}))], none());
    }
    for b in c::BOTTOMS {
        case(format!("bottom_{b}"), "wide", vec![who(json!({"look": look(json!({"bottom": b}))}))], none());
    }
    for b in c::BUILDS {
        case(format!("build_{b}"), "medium", vec![who(json!({"look": look(json!({"build": b, "top": "tank_top"}))}))], none());
    }
    for e in c::names(c::EXPRESSIONS) {
        case(format!("expr_{e}"), "extreme_closeup", vec![who(json!({"expression": e}))], none());
    }
    let right = || who(json!({"id": "b", "position": "right"}));
    for p in c::names(c::POSES) {
        case(format!("pose_{p}"), "medium", vec![who(json!({"pose": p}))], none());
        case(format!("pose_wide_{p}"), "wide", vec![who(json!({"pose": p, "position": "left"})), right()], none());
    }
    for s in c::names(c::SETS) {
        case(format!("set_{s}"), "wide", vec![who(json!({"position": "left"})), right()], json!({"set": s, "crowd": true}));
        case(format!("set_empty_{s}"), "wide", vec![], json!({"set": s}));
    }
    out
}

/// Pixels that flipped between two frames, 1-px lines removed (a 3x3 erosion, then dilation).
fn flipped(a: &RgbImage, b: &RgbImage) -> Vec<bool> {
    let (w, h) = (a.width() as usize, a.height() as usize);
    if a.dimensions() != b.dimensions() {
        return vec![true; w * h];
    }
    let differs = |(p, q): (&image::Rgb<u8>, &image::Rgb<u8>)| p.0.iter().zip(q.0).any(|(x, y)| x.abs_diff(y) > DIFF_LEVEL);
    let mask: Vec<bool> = a.pixels().zip(b.pixels()).map(differs).collect();
    let around = |mask: &[bool], i: usize, all: bool| {
        let (x, y) = ((i % w) as isize, (i / w) as isize);
        let at = |dx: isize, dy: isize| {
            let (x, y) = (x + dx, y + dy);
            (0..w as isize).contains(&x) && (0..h as isize).contains(&y) && mask[y as usize * w + x as usize]
        };
        let mut near = (-1..=1).flat_map(|dy| (-1..=1).map(move |dx| (dx, dy)));
        if all { near.all(|(dx, dy)| at(dx, dy)) } else { near.any(|(dx, dy)| at(dx, dy)) }
    };
    let eroded: Vec<bool> = (0..w * h).map(|i| mask[i] && around(&mask, i, true)).collect();
    (0..w * h).map(|i| around(&eroded, i, false)).collect()
}

/// Cases that flicker, with the most flipped pixels in one step; also writes `<name>__DIFF.png` for each.
fn analyse(dir: &Path, names: &[&str], steps: usize) -> Result<Vec<(String, usize)>> {
    let mut flagged = Vec::new();
    for name in names {
        let load = |k| image::open(dir.join(format!("{name}__{k}.png"))).ok().map(|i| i.to_rgb8());
        let frames: Vec<RgbImage> = (0..steps).filter_map(load).collect();
        let masks = frames.windows(2).rev().map(|p| flipped(&p[0], &p[1])); // rev: the first of equals wins
        let worst = masks.map(|m| (m.iter().filter(|b| **b).count(), m)).max_by_key(|(n, _)| *n);
        if let Some((n, mask)) = worst.filter(|(n, _)| *n > MAX_PIXELS) {
            let w = frames[0].width();
            let pixel = |x, y| Luma([if mask[(y * w + x) as usize] { 255 } else { 0 }]);
            let diff = GrayImage::from_fn(w, frames[0].height(), pixel);
            diff.save(dir.join(format!("{name}__DIFF.png"))).map_err(|e| SvpError::Other(e.to_string()))?;
            flagged.push((name.to_string(), n));
        }
    }
    flagged.sort_by_key(|(_, n)| std::cmp::Reverse(*n));
    Ok(flagged)
}

pub fn run(args: &Args) -> Result<()> {
    let bible = read_bible(&args.bible)?;
    let cases: Vec<_> = cases(&bible).into_iter().filter(|(name, _)| name.contains(&args.only)).collect();
    std::fs::create_dir_all(&args.out_dir)?;
    let out = resolve(&args.out_dir);
    let job = json!({
        "output_dir": out, "width": WIDTH, "height": HEIGHT, "quality": {"samples": 4, "raytracing": true}, "draft": false,
        "catalog": catalog_names(), "vocab": vocab(&[]), "frames": [], "cases": cases.iter().map(|(_, c)| c).collect::<Vec<_>>(),
        "steps": args.steps, "jitter": args.jitter,
    });
    let job_path = out.join("audit_job.json");
    write_json_atomic(&job_path, &job)?;
    let mut cmd = blender_command(&args.blender, "audit_flicker.py", &job_path);
    let done = process::run(&mut cmd, std::time::Duration::MAX).map_err(|e| match e {
        RunError::Start(e) => SvpError::Other(format!("Blender could not be started: {e}")),
        _ => SvpError::Permanent(format!("Blender executable not found: {}", args.blender)),
    })?;
    std::fs::write(out.join("audit.log"), format!("{}{}", done.stdout, done.stderr))?;
    if done.code != 0 {
        let (o, e) = (last_chars(&done.stdout, 2000), last_chars(&done.stderr, 2000));
        return Err(SvpError::Other(format!("Blender exited with code {}:\n{o}\n{e}", done.code)));
    }
    let names: Vec<&str> = cases.iter().map(|(n, _)| n.as_str()).collect();
    let flagged = analyse(&out, &names, args.steps)?;
    println!("{} cases, {} flagged", cases.len(), flagged.len());
    flagged.iter().for_each(|(name, n)| println!("  {name}: {n} flipped px"));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::Rgb;

    #[test]
    fn a_flickering_patch_is_flagged_and_an_edge_line_is_not() {
        let dir = tempfile::tempdir().unwrap();
        let plain = RgbImage::from_pixel(40, 40, Rgb([10, 10, 10]));
        let mut patch = plain.clone();
        let mut line = plain.clone();
        for i in 0..40 {
            line.put_pixel(20, i, Rgb([200, 10, 10]));
        }
        for (x, y) in (5..15).flat_map(|x| (5..15).map(move |y| (x, y))) {
            patch.put_pixel(x, y, Rgb([200, 10, 10]));
        }
        for (name, second) in [("patch", &patch), ("line", &line), ("still", &plain)] {
            plain.save(dir.path().join(format!("{name}__0.png"))).unwrap();
            second.save(dir.path().join(format!("{name}__1.png"))).unwrap();
        }
        let flagged = analyse(dir.path(), &["patch", "line", "still", "never_rendered"], 2).unwrap();
        assert_eq!(flagged, [("patch".to_string(), 100)]);
        assert!(dir.path().join("patch__DIFF.png").is_file());
    }
}
