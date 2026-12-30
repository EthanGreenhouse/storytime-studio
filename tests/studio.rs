//! The studio: stages, `make`, premises.md, QA and packaging, on throwaway data roots with every heavy tool faked.

mod common;

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicI64, Ordering};

use chrono::{DateTime, TimeDelta, Utc};
use common::*;
use serde_json::{Value, json};
use svp::core::context::Context;
use svp::core::error::SvpError;
use svp::core::io::{read_json, read_model, write_json_atomic};
use svp::core::models::{QaReport, QaStatus};
use svp::core::process::ffprobe;
use svp::storytime::models::{Episode, SceneManifest, SeriesBible, VoiceTrack};
use svp::storytime::package::{caption_text, extended_windows, keep_segments, output_dir, package_episode};
use svp::storytime::premises::{self, Premise};
use svp::storytime::studio::{self, MakeResult, Outcome};
use svp::storytime::writer::ideas::Idea;
use svp::storytime::{qa, stages};

fn rule(n: usize) -> String {
    format!("every time you lie, thing number {n} appears")
}

/// A new item whose title is "Title n".
fn item(ctx: &Context, n: usize) -> String {
    let path = ctx.paths.root().join("one.md");
    std::fs::write(&path, format!("- [x] **Title {n}**\n  Rule: {}\n", rule(n))).unwrap();
    let mut premise = premises::read(&path).unwrap().remove(0);
    studio::ensure_item(ctx, &path, &mut premise, &mut HashSet::new()).unwrap()
}

fn status(ctx: &Context, item_id: &str) -> String {
    ctx.db.get_item(item_id).unwrap().unwrap().status
}

fn item_dir(ctx: &Context, item_id: &str) -> PathBuf {
    ctx.paths.item_dir(item_id).unwrap()
}

// -- stages ---------------------------------------------------------------------------------------------------------------

#[test]
fn an_item_goes_from_draft_to_video() {
    if !has_ffmpeg() {
        return;
    }
    let (_dir, ctx) = studio();
    let id = item(&ctx, 1);
    let d = item_dir(&ctx, &id);
    let e = stages::write(&id, &ctx).unwrap_err();
    assert!(matches!(e, SvpError::NeedsScript(_)));
    has(&e.to_string(), &["svp brief title-1"]);
    give_draft(&ctx, &id, &draft());
    stages::write(&id, &ctx).unwrap();
    let ep: Episode = read_model(&d.join("episode.json")).unwrap();
    assert_eq!((status(&ctx, &id).as_str(), &ep.item_id, ep.revision), ("scripted", &id, 0));
    assert!(matches!(stages::write(&id, &ctx), Err(e) if e.is_permanent()), "only a discovered item is written");
    assert!(stages::write("story_nope", &ctx).unwrap_err().is_permanent());
    stages::voice(&id, &ctx).unwrap();
    assert!(d.join("voice.wav").is_file() && read_model::<VoiceTrack>(&d.join("voice.json")).unwrap().duration_s > 3.0);
    stages::scenes(&id, &ctx).unwrap();
    let scenes: SceneManifest = read_model(&d.join("scenes.json")).unwrap();
    assert!(scenes.shots.iter().flat_map(|s| &s.frames).all(|f| d.join(f).is_file()));
    assert!(d.join("scenes/shot_00/f_0000.png").is_file());
    has(&stages::render(&id, &ctx).unwrap(), &["final.mp4", "dropped"]);
    assert_eq!(status(&ctx, &id), "rendered");
    assert!(["final.mp4", "thumb.jpg", "story_spec.json"].iter().all(|f| d.join(f).is_file()));
    // the image sequences are gone, the stills stay
    assert!(!d.join("scenes/shot_00").exists() && d.join(&scenes.shots[0].frames[0]).is_file());

    // a remake: next revision, nothing stale left, and a bad draft touches nothing
    ctx.db.transition(&id, "rendered", "discovered", "again", "test").unwrap();
    std::fs::write(d.join("qa.json"), "old").unwrap();
    let mut bad = draft();
    bad["shots"][3]["set"] = json!("moon_base");
    give_draft(&ctx, &id, &bad);
    let e = stages::write(&id, &ctx).unwrap_err();
    has(&e.to_string(), &["moon_base"]);
    assert_eq!(status(&ctx, &id), "discovered");
    assert!(d.join("final.mp4").is_file());
    std::fs::write(d.join("draft.json"), "{not json").unwrap();
    has(&stages::write(&id, &ctx).unwrap_err().to_string(), &["not valid JSON"]);
    give_draft(&ctx, &id, &draft());
    stages::write(&id, &ctx).unwrap();
    assert_eq!(read_model::<Episode>(&d.join("episode.json")).unwrap().revision, 1);
    for gone in ["voice.wav", "voice.json", "scenes.json", "final.mp4", "thumb.jpg", "qa.json", "story_spec.json", "scenes"] {
        assert!(!d.join(gone).exists(), "{gone}");
    }
    assert!(d.join("idea.json").is_file());
}

#[test]
fn the_bible_is_read_from_the_data_root() {
    let (dir, ctx) = studio();
    assert_eq!(stages::load_bible(&ctx).unwrap().name, "Hollis State");
    let path = dir.path().join("config/storytime_bible.yaml");
    std::fs::write(&path, text(&path).replace("name: \"Hollis State\"", "name: \"Other U\"")).unwrap();
    assert_eq!(stages::load_bible(&ctx).unwrap().name, "Other U");
}

#[test]
fn past_rules_are_those_of_the_last_60_items() {
    static MINUTES: AtomicI64 = AtomicI64::new(0);
    fn ticking() -> DateTime<Utc> {
        noon() + TimeDelta::minutes(MINUTES.fetch_add(1, Ordering::Relaxed))
    }
    let dir = studio_root();
    let ctx = Context::open(dir.path(), ticking).unwrap();
    (0..65).for_each(|n| _ = item(&ctx, n));
    let rules = stages::past_rules(&ctx).unwrap();
    assert_eq!(rules.len(), 60);
    assert!(rules.contains(&rule(64)) && !rules.contains(&rule(0)));
}

// -- svp make -------------------------------------------------------------------------------------------------------------

struct Shop {
    dir: tempfile::TempDir,
    ctx: Context,
    path: PathBuf,
    said: String,
}

impl Shop {
    /// Two wanted premises (one by hand, without a slug) and one that is not.
    fn new() -> Self {
        let (dir, ctx) = studio();
        let path = dir.path().join("premises.md");
        std::fs::write(&path, format!(
            "# Premises\n\n- [x] **First one** `first-one`\n  Rule: {}\n  Week: week one\n\n- [ ] **Not wanted** `not-wanted`\n  \
             Rule: {}\n\n- [x] **Hand written**\n  Rule: {}\n", rule(1), rule(2), rule(3)
        )).unwrap();
        Self { dir, ctx, path, said: String::new() }
    }

    fn make(&mut self, only: Option<&str>) -> Vec<MakeResult> {
        self.said.clear();
        let said = &mut self.said;
        studio::make(&self.ctx, &self.path, &self.dir.path().join("finished"), only, &mut |l| *said += &format!("{l}\n")).unwrap()
    }

    fn premises(&self) -> Vec<Premise> {
        premises::read(&self.path).unwrap()
    }
}

fn made(r: &MakeResult) -> bool {
    matches!(r.outcome, Outcome::Made(_))
}

#[test]
fn premises_without_a_script_wait_for_one() {
    let mut shop = Shop::new();
    let results = shop.make(None);
    assert!(results.iter().map(|r| r.slug.as_str()).eq(["first-one", "hand-written"]));
    assert!(results.iter().all(|r| matches!(r.outcome, Outcome::NeedsScript(_))));
    assert!(!shop.premises().iter().any(|p| p.made));
    assert_eq!(status(&shop.ctx, "story_first-one"), "discovered", "the item exists, so its brief can name the folder");
    has(&shop.said, &["svp brief first-one", "svp brief hand-written", "2 waiting for a script"]);
}

#[test]
fn make_makes_each_wanted_premise_once_and_goes_on_after_a_failure() {
    if !has_ffmpeg() {
        return;
    }
    let mut shop = Shop::new();
    shop.make(None);
    let mut bad = draft();
    bad["lines"][5]["speaker"] = json!("chad");
    give_draft(&shop.ctx, "story_first-one", &bad);
    give_draft(&shop.ctx, "story_hand-written", &draft());
    let results = shop.make(None);
    assert!(results.iter().map(made).eq([false, true]), "{}", shop.said);
    assert!(matches!(&results[0].outcome, Outcome::Failed(e) if e.contains("chad")));
    assert_eq!(status(&shop.ctx, "story_first-one"), "discovered");
    has(&shop.said, &["made 1 of 2", "FAILED (story_first-one)", "done ->"]);
    let made_flags = |s: &Shop| s.premises().iter().map(|p| (p.slug.clone().unwrap(), p.made)).collect::<Vec<_>>();
    let want = |a, b| [("first-one".to_string(), a), ("not-wanted".to_string(), false), ("hand-written".to_string(), b)];
    assert_eq!(made_flags(&shop), want(false, true));

    // the owner's latest edit counts, only the asked-for one runs, and it gets the next number
    std::fs::write(&shop.path, text(&shop.path).replace(&rule(1), "A better rule.")).unwrap();
    give_draft(&shop.ctx, "story_first-one", &draft());
    assert!(shop.make(Some("no-such")).is_empty());
    assert!(shop.make(Some("first-one")).iter().all(made));
    assert_eq!(read_model::<Idea>(&item_dir(&shop.ctx, "story_first-one").join("idea.json")).unwrap().rule, "A better rule.");
    assert_eq!(made_flags(&shop), want(true, true));
    for folder in ["001-hand-written", "002-first-one"] {
        let d = shop.dir.path().join("finished").join(folder);
        assert!(["video.mp4", "cover.png", "caption.txt"].iter().all(|f| d.join(f).is_file()), "{folder}");
    }
    assert!(shop.make(None).is_empty());
    has(&shop.said, &["nothing to make"]);
}

// -- premises.md ----------------------------------------------------------------------------------------------------------

const PREMISES: &str = "# Premises

## 2026-12-25 09:00

- [x] **Name tax town** `name-tax-town`
  Rule: In this town, every time you say someone's name, they earn $1.
  Week: Your roommate learns every name on campus.

- [ ] **Gravity off on Fridays** `gravity-fridays`
  Rule: Gravity switches off every Friday at noon.
  Story: Nobody can find their keys.
  Shape: Flash-Forward

- [X] **My own idea**
  Rule:   The library   charges rent by the minute.
  Logline: You move in.

- [x] **Done already** `done-already` — made → output/2026-12-24/done-already/
  Rule: Done.

- [x] **No rule line** `no-rule`
";

#[test]
fn premises_are_read_with_their_marks_and_edits() {
    let ps = premises::parse(PREMISES);
    assert!(ps.iter().map(|p| p.title.as_str()).eq(["Name tax town", "Gravity off on Fridays", "My own idea", "Done already"]));
    assert!(ps.iter().map(|p| p.marked).eq([true, false, true, true]) && ps.iter().map(|p| p.made).eq([false, false, false, true]));
    assert!(ps.iter().map(|p| p.slug.as_deref()).eq([Some("name-tax-town"), Some("gravity-fridays"), None, Some("done-already")]));
    assert_eq!(ps[0].logline, "Your roommate learns every name on campus.");
    assert_eq!((ps[1].shape.as_str(), ps[1].idea().structure.as_str()), ("Flash-Forward", "Flash-Forward"));
    assert_eq!((ps[2].rule.as_str(), ps[2].logline.as_str()), ("The library charges rent by the minute.", "You move in."));
    assert_eq!(ps[3].idea().logline, "Done.", "no story: the rule stands in");
}

#[test]
fn the_pitch_brief_lists_known_rules_and_the_entry_shape() {
    let (dir, ctx) = studio();
    item(&ctx, 1);
    let path = dir.path().join("premises.md");
    std::fs::write(&path, PREMISES).unwrap();
    let brief = premises::premise_brief(&ctx, &path, 3).unwrap();
    assert_eq!(text(&path), PREMISES, "the brief only reads the file");
    has(&brief, &["Pitch 3 new setups", "3 entries", "Gravity switches off every Friday at noon.", &rule(1), "## 2026-12-25 12:00",
        "- [ ] **<title>**", "  Rule: <rule>", "  Story: <", "  Shape: <", "- flash_forward:"]);
    assert!(!brief.contains("{STRUCTURES}"));
    std::fs::remove_file(&path).unwrap();
    premises::premise_brief(&ctx, &path, 1).unwrap();
    has(&text(&path), &["# Premises", "[x]"]);
    assert!(premises::read(&path).unwrap().is_empty());
}

#[test]
fn slugs_and_made_tags_change_one_line_and_keep_line_endings() {
    let (dir, ctx) = studio();
    item(&ctx, 0); // story_title-0
    let path = dir.path().join("premises.md");
    std::fs::write(&path, "- [x] **Title 0**\n  Rule: Dogs can vote.\n").unwrap();
    let mut p = premises::read(&path).unwrap().remove(0);
    assert_eq!(premises::assign_slug(&ctx, &path, &mut p, &HashSet::new()).unwrap(), "title-0-2");
    assert_eq!(premises::read(&path).unwrap()[0].slug.as_deref(), Some("title-0-2"));

    let windows = PREMISES.replace('\n', "\r\n");
    std::fs::write(&path, &windows).unwrap();
    let mut mine = premises::read(&path).unwrap().remove(2);
    assert_eq!(premises::assign_slug(&ctx, &path, &mut mine, &HashSet::new()).unwrap(), "my-own-idea");
    premises::mark_made(&path, &mine, "finished/001-my-own-idea/").unwrap();
    let want = windows.replace("[X] **My own idea**", "[x] **My own idea** `my-own-idea` — made → finished/001-my-own-idea/");
    assert_eq!(text(&path), want);
}

// -- packaging ------------------------------------------------------------------------------------------------------------

fn close(a: f64, b: f64, by: f64) {
    assert!((a - b).abs() <= by, "{a} is not {b}");
}

/// Every line lasts `line_s` seconds, back to back.
fn even_voice(ep: &Episode, line_s: f64) -> VoiceTrack {
    let line = |(i, l): (usize, &svp::storytime::models::Line)| {
        json!({"index": l.index, "speaker": l.speaker, "start_s": i as f64 * line_s, "end_s": (i + 1) as f64 * line_s, "words": []})
    };
    let lines: Vec<Value> = ep.lines.iter().enumerate().map(line).collect();
    parse(&json!({"duration_s": ep.lines.len() as f64 * line_s, "lines": lines}))
}

fn week_with(extended: &[i64]) -> Episode {
    let mut ep = week();
    ep.shots.iter_mut().for_each(|s| s.extended = extended.contains(&s.index));
    ep.send_to = "Send this to the friend who locks in weekly.".into();
    ep
}

/// Give the item a small test video of the right length; returns that length.
fn give_render(ctx: &Context, id: &str, ep: &Episode, line_s: f64) -> f64 {
    let d = item_dir(ctx, id);
    let voice = even_voice(ep, line_s);
    let seconds = voice.duration_s + 0.6;
    make_media(&format!("-f lavfi -i testsrc=size=216x384:rate=30:duration={seconds} -f lavfi -i sine=frequency=440:duration={seconds} \
        -shortest -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac"), &d.join("final.mp4"));
    make_media("-f lavfi -i color=c=red:s=108x192 -frames:v 1", &d.join("thumb.jpg"));
    write_json_atomic(&d.join("episode.json"), ep).unwrap();
    write_json_atomic(&d.join("voice.json"), &voice).unwrap();
    seconds
}

fn files(dir: &Path) -> Vec<String> {
    let mut v: Vec<_> = std::fs::read_dir(dir).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect();
    v.sort();
    v
}

#[test]
fn the_short_version_leaves_out_the_extended_shots() {
    let ep = week_with(&[9, 10, 20]);
    let w = extended_windows(&ep, &even_voice(&ep, 1.0)).unwrap();
    assert_eq!(w.len(), 2, "9 and 10 are neighbours");
    assert_eq!(w[0], (ep.shots[9].lines[0] as f64, *ep.shots[10].lines.last().unwrap() as f64 + 1.0));
    assert_eq!(keep_segments(10.0, &[(2.01, 3.0), (6.0, 7.5)], 30), [(0.0, 2.0), (3.0, 6.0), (7.5, 10.0)]);
    assert_eq!(keep_segments(10.0, &[(0.0, 2.0)], 30), [(2.0, 10.0)]);
    assert_eq!(keep_segments(10.0, &[], 30), [(0.0, 10.0)]);
}

#[test]
fn a_package_is_one_short_video_a_cover_and_a_caption() {
    if !has_ffmpeg() {
        return;
    }
    let (dir, mut ctx) = studio();
    let out = dir.path().join("out");
    let id = item(&ctx, 1);
    has(&package_episode(&ctx, &id, &out).unwrap_err().to_string(), &["render it first"]);
    let ep = week_with(&[9, 20]);
    let full = give_render(&ctx, &id, &ep, 2.3);
    let cut: f64 = extended_windows(&ep, &even_voice(&ep, 2.3)).unwrap().iter().map(|(a, b)| b - a).sum();
    let short = package_episode(&ctx, &id, &out).unwrap();
    assert_eq!(short.dir, out.join("001-title-1"));
    assert_eq!(files(&short.dir), ["caption.txt", "cover.png", "video.mp4"]);
    close(short.main_s, full - cut, 0.1);
    assert_eq!(short.tiktok_s, None);
    has(&short.notes.join("\n"), &["aims for 40-45 s"]);
    has(&text(short.dir.join("caption.txt")), &["Send this to your roommate.\nComment what your roommate did"]);
    assert!(std::fs::read(short.dir.join("cover.png")).unwrap().starts_with(b"\x89PNG"));
    // with the long cut on, a re-package replaces the files and keeps the number
    ctx.settings.storytime.long_cut = true;
    let long = package_episode(&ctx, &id, &out).unwrap();
    assert_eq!((&long.dir, files(&long.dir)), (&short.dir, ["caption.txt", "cover.png", "main.mp4", "tiktok.mp4"].map(String::from).to_vec()));
    close(long.tiktok_s.unwrap(), full, 0.1);
    close(long.main_s, full - cut, 0.1);
    assert!(long.notes.is_empty(), "{:?}", long.notes);
    assert_eq!(ffprobe(&long.dir.join("main.mp4")).unwrap().audio_codec.as_deref(), Some("aac"));
}

#[test]
fn without_extended_shots_the_render_itself_is_the_video() {
    if !has_ffmpeg() {
        return;
    }
    let (dir, ctx) = studio();
    let id = item(&ctx, 1);
    give_render(&ctx, &id, &week(), 1.5);
    let p = package_episode(&ctx, &id, &dir.path().join("out")).unwrap();
    assert!(std::fs::read(p.dir.join("video.mp4")).unwrap() == std::fs::read(item_dir(&ctx, &id).join("final.mp4")).unwrap());
    assert!(p.notes.is_empty(), "{:?}", p.notes);
}

#[test]
fn captions_end_with_the_shows_lines_and_tags() {
    let ep = Episode { hashtags: ["#storytime", "#YourRoommate", "#college"].map(String::from).to_vec(), ..week_with(&[]) };
    let of = |ep: &Episode, tag: &str, cta: &[&str]| {
        let b = SeriesBible { series_hashtag: tag.into(), caption_cta: cta.iter().map(|s| s.to_string()).collect(), ..bible() };
        caption_text(ep, &b).trim().split("\n\n").map(String::from).collect::<Vec<_>>()
    };
    let shown = of(&ep, "YourRoommate", &["Send this to your roommate.", "Comment what yours did 👇"]);
    assert_eq!(shown, [ep.caption.trim(), "Send this to your roommate.\nComment what yours did 👇", "#yourroommate #storytime #college"]);
    let plain = of(&ep, "", &[]);
    assert_eq!(plain[1..], ["Send this to the friend who locks in weekly.", "#storytime #YourRoommate #college"]);
    assert_eq!(of(&Episode { send_to: String::new(), ..ep }, "", &[]).len(), 2);
}

#[test]
fn finished_folders_are_numbered() {
    let dir = tempfile::tempdir().unwrap();
    assert_eq!(output_dir(&dir.path().join("none"), "a"), dir.path().join("none/001-a"));
    ["001-first", "007-locking-in", "unnumbered"].iter().for_each(|n| std::fs::create_dir(dir.path().join(n)).unwrap());
    std::fs::write(dir.path().join("099-file"), "x").unwrap();
    assert_eq!(output_dir(dir.path(), "locking-in"), dir.path().join("007-locking-in"));
    assert_eq!(output_dir(dir.path(), "new-one"), dir.path().join("008-new-one"));
}

// -- QA -------------------------------------------------------------------------------------------------------------------

/// The QA report on a 4 s video (`source` for the picture, `audio` for the sound), with `voice_s` seconds of voice.
fn qa_of(source: &str, audio: &str, voice_s: f64) -> QaReport {
    let (_dir, mut ctx) = studio();
    (ctx.settings.storytime.min_episode_s, ctx.settings.storytime.max_episode_s) = (3.0, 6.0);
    let d = item_dir(&ctx, "story_qa");
    make_media(&format!("-f lavfi -i {source} {audio} -c:v libx264 -preset ultrafast -pix_fmt yuv420p"), &d.join("final.mp4"));
    std::fs::write(d.join("thumb.jpg"), "jpg").unwrap();
    write_json_atomic(&d.join("voice.json"), &json!({"audio": "voice.wav", "duration_s": voice_s, "lines": []})).unwrap();
    let report = qa::check("story_qa", &ctx).unwrap();
    assert_eq!(read_json(&d.join("qa.json")).unwrap(), serde_json::to_value(&report).unwrap());
    report
}

fn sine(volume: f64) -> String {
    format!("-f lavfi -i sine=f=440:d=4 -af volume={volume} -c:a aac -shortest")
}

const MOVING: &str = "testsrc2=s=1080x1920:r=30:d=4";

#[track_caller]
fn failed(report: &QaReport, names: &[&str]) {
    let bad: Vec<_> = report.checks.iter().filter(|c| c.status == QaStatus::Fail).map(|c| c.name).collect();
    assert_eq!(bad, names, "{:?}", report.checks);
    assert_eq!(report.verdict, if names.is_empty() { QaStatus::Pass } else { QaStatus::Fail });
}

#[test]
fn a_good_video_passes_qa() {
    if has_ffmpeg() {
        let report = qa_of(MOVING, &sine(2.4), 4.0);
        failed(&report, &[]);
        assert!(report.checks.iter().map(|c| c.name).eq(["video_format", "fps", "duration", "voice_duration", "audio_present",
            "loudness", "clipping", "black_frames", "frozen_frames", "thumbnail"]));
    }
}

#[test]
fn qa_hears_silence_and_clipping() {
    if has_ffmpeg() {
        let silent = qa_of(MOVING, "-f lavfi -i anullsrc=r=44100:cl=mono:d=4 -c:a aac -shortest", 4.0);
        failed(&silent, &["loudness"]);
        failed(&qa_of(MOVING, "", 4.0), &["audio_present"]);
        assert!(qa_of(MOVING, &sine(8.5), 4.0).checks.iter().any(|c| c.name == "clipping" && c.status == QaStatus::Fail));
    }
}

#[test]
fn qa_sees_black_and_wrong_sizes() {
    if has_ffmpeg() {
        failed(&qa_of("color=c=black:s=1080x1920:r=30:d=4", &sine(2.4), 4.0), &["black_frames"]);
        failed(&qa_of("testsrc2=s=540x960:r=30:d=4", &sine(2.4), 9.0), &["video_format", "voice_duration"]);
    }
}

#[test]
fn qa_without_a_video_fails() {
    let (_dir, ctx) = studio();
    failed(&qa::check("story_qa", &ctx).unwrap(), &["final_mp4"]);
}
