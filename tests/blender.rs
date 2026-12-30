//! Blender jobs, the catalog coverage of the Blender library, the scenes step, and the motion plan.

mod common;

use std::cell::RefCell;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use std::rc::Rc;

use common::*;
use regex::Regex;
use serde_json::{Value, json};
use svp::core::config::StorytimeSettings;
use svp::core::error::SvpError;
use svp::core::io::{read_json, read_model, to_json_compact};
use svp::core::process::RunError;
use svp::core::tools::Tools;
use svp::storytime::assemble::timeline::shot_windows;
use svp::storytime::blender::anim_plan::{self as plan, CharPlan, shot_plan};
use svp::storytime::blender::render::{Options, Output, build_job, library_script, render_scenes, vocab};
use svp::storytime::catalog as c;
use svp::storytime::models::{Episode, SceneManifest, VoiceTrack};

// -- the library handles the catalog --------------------------------------------------------------------------------------

/// `kind -> names` of every `@register("kind", "name", ...)` in the Blender library.
fn registered() -> BTreeMap<String, BTreeSet<String>> {
    let decorator = Regex::new(r#"(?s)@register\((.*?)\)"#).unwrap();
    let quoted = Regex::new(r#"["']([^"']+)["']"#).unwrap();
    let mut out: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for file in ["sb_chars.py", "sb_props.py", "sb_sets.py", "sb_frame.py"] {
        for m in decorator.captures_iter(&text(repo("blender").join(file))) {
            let mut names = quoted.captures_iter(&m[1]).map(|q| q[1].to_string());
            let kind = names.next().unwrap();
            out.entry(kind).or_default().extend(names);
        }
    }
    out
}

/// The keys of a dict, or the items of a tuple, assigned to `name` at the top level of a library file.
fn literal(name: &str) -> BTreeSet<String> {
    let assign = Regex::new(&format!(r"(?m)^{name}\b[^=\n]*=\s*(?:\w+\()?([({{])")).unwrap();
    let source = ["sb_core.py", "sb_chars.py", "sb_props.py", "sb_sets.py", "sb_frame.py"].map(|f| text(repo("blender").join(f))).join("\n");
    let m = assign.captures(&source).unwrap_or_else(|| panic!("no {name}"));
    let body = &source[m.get(1).unwrap().end()..];
    let (close, item) = if &m[1] == "{" { ("}", r#""(\w+)"\s*:"#) } else { (")", r#""(\w+)""#) };
    // the literals hold no nested dict; a palette value is a tuple or a string
    let body = &body[..body.find(close).unwrap()];
    Regex::new(item).unwrap().captures_iter(body).map(|k| k[1].to_string()).collect()
}

fn set(names: &[&str]) -> BTreeSet<String> {
    names.iter().map(|n| n.to_string()).collect()
}

#[test]
fn the_blender_library_handles_exactly_the_catalog() {
    let have = registered();
    for (kind, list) in [("set", c::names(c::SETS)), ("pose", c::names(c::POSES)), ("expression", c::names(c::EXPRESSIONS)),
        ("prop", c::names(c::PROPS)), ("camera", c::names(c::CAMERAS)), ("position", c::POSITIONS.to_vec())] {
        assert_eq!(have[kind], set(&list), "{kind}");
    }
    for (name, list) in [("HANDLED_TOPS", c::TOPS), ("HANDLED_BOTTOMS", c::BOTTOMS), ("HANDLED_HAIR_STYLES", c::HAIR_STYLES),
        ("HANDLED_ACCESSORIES", c::ACCESSORIES), ("BUILD", c::BUILDS), ("SKIN", c::SKIN_TONES), ("HAIR", c::HAIR_COLORS),
        ("PALETTE", c::COLORS)] {
        let gone: Vec<_> = set(list).difference(&literal(name)).cloned().collect();
        assert!(gone.is_empty(), "{name} lacks {gone:?}");
    }
}

// -- the job --------------------------------------------------------------------------------------------------------------

fn sample_with(change: impl FnOnce(&mut Value)) -> Episode {
    let mut ep = sample_json();
    change(&mut ep["shots"][1]);
    parse(&ep)
}

fn try_job(ep: &Episode, quality: &str, variants: bool) -> Result<Value, SvpError> {
    let output = Output { quality, variants, voice: None, anim_fps: 30 };
    build_job(ep, &bible(), Path::new("scenes"), &output).map(|j| serde_json::to_value(&j).unwrap())
}

fn job(ep: &Episode) -> Value {
    try_job(ep, "final", true).unwrap()
}

fn frame<'a>(job: &'a Value, file: &str) -> &'a Value {
    job["frames"].as_array().unwrap().iter().find(|f| f["file"] == file).unwrap()
}

fn keys(frame: &Value, field: &str) -> Vec<String> {
    frame["variants"].as_array().unwrap().iter().map(|v| v[field].as_str().unwrap().to_string()).collect()
}

#[test]
fn a_job_has_one_resolved_frame_per_shot() {
    let (ep, b) = (sample(), bible());
    let j = job(&ep);
    let files = j["frames"].as_array().unwrap().iter().map(|f| f["file"].as_str().unwrap().to_string());
    assert!(files.eq((0..24).map(|i| format!("shot_{i:02}_a.png"))));
    assert_eq!((&j["width"], &j["height"]), (&json!(1080), &json!(1920)));
    assert_eq!(j["catalog"]["sets"], json!(c::names(c::SETS)));
    assert!(Path::new(j["output_dir"].as_str().unwrap()).is_absolute());
    let brody = &frame(&j, "shot_01_a.png")["characters"][0];
    assert_eq!((&brody["id"], &brody["pose"], &brody["look"]), (&json!("brody"), &json!("flex"), &json!(b.cast[0].look)));
    let prof = frame(&j, "shot_09_a.png")["characters"].as_array().unwrap().iter().find(|x| x["id"] == "prof").unwrap();
    assert_eq!(prof["look"], json!(ep.guests[0].look));
    let robot = frame(&j, "shot_14_a.png");
    assert_eq!((&robot["camera"], &robot["props"], &robot["focus"]), (&json!("prop_closeup"), &json!(["robot"]), &json!("robot")));
    let small = try_job(&ep, "draft", true).unwrap();
    assert_eq!((&small["width"], &small["height"]), (&json!(540), &json!(960)));
    assert!(small["quality"]["samples"].as_i64() < j["quality"]["samples"].as_i64());
    assert!(try_job(&ep, "ultra", true).unwrap_err().is_permanent());
}

#[test]
fn a_second_frame_changes_one_pose_and_nothing_else() {
    let pose = |id: &str, pose: &str| json!({"id": id, "pose": pose, "expression": "happy", "position": "center"});
    let j = job(&sample_with(|s| s["second_frame"] = pose("brody", "arms_up")));
    let (a, b) = (frame(&j, "shot_01_a.png"), frame(&j, "shot_01_b.png"));
    assert_eq!((&a["characters"][0]["pose"], &b["characters"][0]["pose"]), (&json!("flex"), &json!("arms_up")));
    ["set", "camera", "seed"].iter().for_each(|k| assert_eq!(a[k], b[k]));
    let j = job(&sample_with(|s| s["second_frame"] = pose("dev", "wave")));
    assert_eq!(frame(&j, "shot_01_b.png")["characters"].as_array().unwrap().len(), 2, "Dev joins the shot");
}

#[test]
fn a_crowd_can_be_clones_and_never_wears_the_casts_colours() {
    let j = job(&sample_with(|s| (s["crowd"], s["crowd_look"]) = (json!(true), json!("brody"))));
    let brody = bible().cast.into_iter().find(|x| x.id == "brody").unwrap().look;
    assert_eq!(frame(&j, "shot_01_a.png")["crowd_look"], json!(brody));
    assert_eq!(frame(&j, "shot_00_a.png")["crowd_look"], Value::Null);
    let colors = |v: &Value| v["color"].as_array().unwrap().iter().map(|x| x.as_str().unwrap().to_string()).collect::<BTreeSet<_>>();
    assert!(bible().cast.iter().all(|x| !colors(&j["vocab"]).contains(&x.look.top_color)));
    assert_eq!(colors(&json!(vocab(&[]))), set(c::COLORS));
}

#[test]
fn someone_unknown_is_a_permanent_error() {
    let bad = [("characters", json!([{"id": "zed"}])), ("crowd_look", json!("zed"))];
    for (key, value) in bad {
        let e = try_job(&sample_with(|s| s[key] = value), "final", true).unwrap_err();
        assert!(e.is_permanent());
        has(&e.to_string(), &["zed"]);
    }
}

#[test]
fn stills_get_mouths_for_who_speaks_and_a_blink() {
    let j = job(&week());
    assert_eq!(keys(frame(&j, "shot_01_a.png"), "key"), ["dev:half", "dev:open", "blink"]);
    assert_eq!(keys(frame(&j, "shot_01_a.png"), "file"), ["shot_01_dev_half.png", "shot_01_dev_open.png", "shot_01_blink.png"]);
    assert_eq!(keys(frame(&j, "shot_00_a.png"), "key"), ["blink"]);
    let mut ep = week();
    ep.shots[1].characters[0].id = "brody".into(); // Dev speaks off screen
    assert_eq!(keys(frame(&job(&ep), "shot_01_a.png"), "key"), ["blink"]);
    let none = try_job(&week(), "final", false).unwrap();
    assert!(none["frames"].as_array().unwrap().iter().all(|f| f["variants"] == json!([])));
}

// -- running Blender ------------------------------------------------------------------------------------------------------

fn settings() -> StorytimeSettings {
    StorytimeSettings { blender_exe: "fake-blender.exe".into(), ..Default::default() }
}

fn scenes(dir: &Path, ep: &Episode, tools: &Tools) -> Result<SceneManifest, SvpError> {
    render_scenes(dir, ep, &bible(), &settings(), None, &Options::default(), tools)
}

#[test]
fn the_scenes_step_writes_frames_and_a_manifest() {
    let dir = tempfile::tempdir().unwrap();
    let seen = Rc::new(RefCell::new(Vec::new()));
    let log = Rc::clone(&seen);
    let tools = tools_with(move |cmd| {
        log.borrow_mut().push((cmd.get_program().to_string_lossy().into_owned(), args(cmd)));
        fake_blender(cmd, &[])
    });
    let ep = sample_with(|s| s["second_frame"] = json!({"id": "brody", "pose": "wave"}));
    let m = scenes(dir.path(), &ep, &tools).unwrap();
    assert_eq!((m.width, m.height, m.renderer.as_str(), m.mode.as_str()), (1080, 1920, "blender 5.3.1 eevee", "stills"));
    assert!(m.shots.iter().map(|s| s.index).eq(0..24));
    assert_eq!(m.shots[1].frames, ["scenes/shot_01_a.png", "scenes/shot_01_b.png"]);
    assert_eq!(m.shots[0].variants["blink"], "scenes/shot_00_blink.png");
    assert_eq!(read_model::<SceneManifest>(&dir.path().join("scenes.json")).unwrap(), m);
    let (exe, a) = seen.borrow()[0].clone();
    assert_eq!(exe, "fake-blender.exe");
    ["-b", "--factory-startup", "--python-exit-code"].iter().for_each(|f| assert!(a.iter().any(|x| x == f), "{f}"));
    let script = Path::new(&a[a.iter().position(|x| x == "-P").unwrap() + 1]);
    assert_eq!(script, library_script("scene_builder.py"));
    assert!(script.is_file());
    let quick = Options { quality: Some("draft"), no_variants: true };
    render_scenes(dir.path(), &ep, &bible(), &settings(), None, &quick, &tools).unwrap();
    assert_eq!(read_json(&dir.path().join("scenes/job.json")).unwrap()["width"], 540);
}

#[test]
fn blender_failures_say_what_happened() {
    let dir = tempfile::tempdir().unwrap();
    std::fs::create_dir(dir.path().join("scenes")).unwrap();
    std::fs::write(dir.path().join("scenes/shot_03_a.png"), png()).unwrap(); // from an earlier run
    let fail = |tools: Tools| scenes(dir.path(), &week(), &tools).unwrap_err();
    for skipped in ["shot_03_a.png", "shot_01_dev_open.png"] {
        let e = fail(tools_with(move |cmd| fake_blender(cmd, &[skipped])));
        assert!(e.is_retryable(), "{e}");
        has(&e.to_string(), &[skipped]);
    }
    let long = (0..100).map(|i| format!("line {i}\n")).collect::<String>() + "Traceback: boom";
    let crash = fail(tools_with(move |_| finished(1, &long, "")));
    assert!(crash.is_retryable() && !crash.to_string().contains("line 0"));
    has(&crash.to_string(), &["code 1", "boom"]);
    let slow = fail(tools_with(|_| Err(RunError::Timeout { stdout: "rendering frame 3".into(), stderr: String::new() })));
    assert!(slow.is_retryable());
    has(&slow.to_string(), &["timed out"]);
    let gap = fail(tools_with(|_| finished(1, "RuntimeError: catalog keys not handled by the Blender library: set:moon_base", "")));
    assert!(gap.is_permanent());
    has(&gap.to_string(), &["moon_base"]);
    let missing = fail(tools_with(|_| Err(RunError::NotFound)));
    assert!(missing.is_permanent());
    has(&missing.to_string(), &["not found"]);
    let mut bad = week();
    bad.shots[1].characters[0].id = "zed".into();
    assert!(scenes(dir.path(), &bad, &tools_with(|_| panic!("Blender started"))).unwrap_err().is_permanent());
}

// -- animated shots -------------------------------------------------------------------------------------------------------

/// Every line is a few words 0.3 s long, 0.2 s of silence between lines.
fn voice_for(ep: &Episode) -> VoiceTrack {
    let mut at = 0.3;
    let lines: Vec<Value> = ep.lines.iter().map(|l| {
        let start = at;
        let words: Vec<Value> = l.text.split_whitespace().take(6).enumerate().map(|(i, w)| {
            let s = start + i as f64 * 0.32;
            at = s + 0.3;
            json!({"word": w, "start_s": s, "end_s": at})
        }).collect();
        let end = at;
        at += 0.2;
        json!({"index": l.index, "speaker": l.speaker, "start_s": start, "end_s": end, "words": words})
    }).collect();
    parse(&json!({"duration_s": at, "lines": lines}))
}

#[test]
fn animated_scenes_are_sequences_timed_to_the_voice() {
    let dir = tempfile::tempdir().unwrap();
    let (ep, st) = (week(), StorytimeSettings { anim_fps: 15, ..settings() });
    let v = voice_for(&ep);
    let run = |voice, st: &StorytimeSettings, skip: &'static [&'static str]| {
        let tools = tools_with(move |cmd| fake_blender(cmd, skip));
        render_scenes(dir.path(), &ep, &bible(), st, voice, &Options::default(), &tools)
    };
    let m = run(Some(&v), &st, &[]).unwrap();
    assert_eq!(m.mode, "animated");
    for ((shot, asked), (start, end)) in m.shots.iter().zip(&ep.shots).zip(shot_windows(&ep, &v).unwrap()) {
        assert_eq!(shot.sequence, Some(format!("scenes/shot_{:02}/f_%04d.png", shot.index)));
        assert_eq!((shot.sequence_fps, shot.frame_count), (Some(15), Some(((end - start) * 15.0 - 1e-6).ceil() as i64)));
        assert!(shot.variants.is_empty() && dir.path().join(&shot.frames[0]).is_file());
        assert!(shot.anchors.keys().collect::<BTreeSet<_>>() == asked.characters.iter().map(|x| &x.id).collect());
    }
    assert!(run(Some(&v), &st, &["shot_02/f_0003.png"]).unwrap_err().is_retryable());
    // stills when asked for, or without a voice
    let stills = StorytimeSettings { motion: "stills".into(), ..settings() };
    for m in [run(Some(&v), &stills, &[]), run(None, &st, &[])].map(Result::unwrap) {
        assert_eq!(m.mode, "stills");
        assert!(m.shots.iter().all(|s| s.sequence.is_none()));
        let job = read_json(&dir.path().join("scenes/job.json")).unwrap();
        assert!(job["frames"].as_array().unwrap().iter().all(|f| f.get("anim").is_none()) && job.get("png_compression").is_none());
    }
}

/// One character's plan for `motion` over a window of a shot that speaks `lines`.
fn moving(motion: &str, pose: Option<&str>, lines: &[i64], seconds: f64) -> CharPlan {
    let ep = week();
    let mut shot = ep.shots[1].clone();
    shot.lines = lines.to_vec();
    let who = &mut shot.characters[0];
    who.motion = motion.into();
    who.pose = pose.map_or_else(|| who.pose.clone(), String::from);
    shot_plan(&ep.item_id, &shot, &ep, &voice_for(&ep), (0.0, seconds), 15).chars[0].clone()
}

/// How far column `i` of a channel swings.
fn span<const N: usize>(rows: &[[f64; N]], i: usize) -> f64 {
    let (low, high) = rows.iter().fold((f64::MAX, f64::MIN), |(l, h), r| (l.min(r[i]), h.max(r[i])));
    high - low
}

#[test]
fn every_motion_starts_at_rest_stays_in_bounds_and_does_not_jump() {
    fn check<const N: usize>(what: &str, rows: &[[f64; N]], limit: f64, step: Option<f64>) {
        assert!(rows.iter().flatten().all(|x| x.abs() <= limit + 1e-6), "{what} out of bounds");
        assert!(rows[0].iter().all(|x| x.abs() < 1e-6), "{what} does not start at rest");
        let jump = rows.windows(2).flat_map(|p| (0..N).map(|i| (p[1][i] - p[0][i]).abs())).fold(0.0, f64::max);
        assert!(step.is_none_or(|s| jump <= s), "{what} jumps by {jump}");
    }
    for motion in c::names(c::MOTIONS) {
        let p = moving(motion, None, &[1, 2, 3], 6.0);
        let step = |s| (motion != "tremble").then_some(s); // a tremble shivers on purpose
        check(&format!("{motion} head"), &p.head, plan::HEAD_MAX, step(9.0));
        check(&format!("{motion} torso"), &p.torso, plan::TORSO_MAX, step(5.0));
        check(&format!("{motion} body"), &p.body, plan::BODY_MAX, step(0.05));
        check(&format!("{motion} arm"), &p.arm, plan::ARM_MAX, step(30.0));
        check(&format!("{motion} breath"), &p.breath.iter().map(|b| [*b]).collect::<Vec<_>>(), plan::BREATH_MAX, None);
    }
}

#[test]
fn motions_are_big_enough_to_see() {
    let p = |motion| moving(motion, None, &[2], 4.0);
    for (what, got, least) in [
        ("nod", span(&p("nod").head, 0), 8.0), ("shake_head", span(&p("shake_head").head, 2), 20.0),
        ("tilt", span(&p("tilt").head, 1), 8.0), ("bounce", span(&p("bounce").body, 2), 0.03),
        ("slump", span(&p("slump").head, 0), 15.0), ("look_around", span(&p("look_around").head, 2), 30.0),
        ("lean_in", span(&p("lean_in").torso, 0), 6.0), ("gesture", span(&p("gesture").arm, 0), 25.0),
    ] {
        assert!(got > least, "{what}: {got}");
    }
    let idle = p("idle");
    assert!(span(&idle.head, 1) < 12.0 && span(&idle.torso, 1) > 0.3, "idle is small but never still");
    assert_eq!(moving("gesture", Some("phone"), &[1], 4.0).arm_side, 0, "no free arm");
}

#[test]
fn mouths_follow_the_words_and_plans_are_seeded() {
    let ep = week();
    let v = voice_for(&ep);
    let windows = shot_windows(&ep, &v).unwrap();
    let plan_of = |ep: &Episode, i: usize| shot_plan(&ep.item_id, &ep.shots[i], ep, &v, windows[i], 15);
    let words = &v.lines[1].words;
    let dev = &plan_of(&ep, 1).chars["dev"];
    assert!(dev.mouth.contains(&1));
    for (k, _) in dev.mouth.iter().enumerate().filter(|(_, m)| **m > 0) {
        let at = windows[1].0 + k as f64 / 15.0;
        assert!(words.iter().any(|w| w.start_s <= at + 1e-9 && at < w.end_s), "talks at {at}");
    }
    for (i, shot) in ep.shots.iter().enumerate() {
        let p = plan_of(&ep, i);
        let narrated = shot.lines.iter().all(|l| ep.lines[*l as usize].speaker == "narrator");
        for ch in p.chars.values() {
            assert!([ch.mouth.len(), ch.blink.len(), ch.head.len(), ch.breath.len(), ch.arm.len()].iter().all(|n| *n == p.frame_count));
            assert!(!narrated || ch.mouth.iter().all(|m| *m == 0));
        }
    }
    assert_eq!(plan_of(&ep, 2), plan_of(&ep, 2));
    let other = Episode { item_id: "other_item".into(), ..ep.clone() };
    assert_ne!(plan_of(&other, 2), plan_of(&ep, 2));
}

/// The plan of every shot, in one number: the same as the Python version's, so a refactoring cannot shift a movement
/// unnoticed. Change it when a motion is meant to change.
#[test]
fn the_motion_plan_is_unchanged() {
    let ep = week();
    let v = voice_for(&ep);
    let windows = shot_windows(&ep, &v).unwrap();
    let plans: Vec<_> = ep.shots.iter().zip(&windows).map(|(s, w)| shot_plan(&ep.item_id, s, &ep, &v, *w, 15)).collect();
    assert_eq!(crc32fast::hash(to_json_compact(&plans).as_bytes()), GOLDEN_PLANS);
}

const GOLDEN_PLANS: u32 = 1_722_354_224;
