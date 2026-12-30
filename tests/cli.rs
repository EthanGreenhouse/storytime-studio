//! The `svp` program itself, on a throwaway data root.

mod common;

use std::path::Path;
use std::process::Command;

use common::*;
use svp::core::context::Context;

struct Ran {
    code: i32,
    out: String,
    err: String,
}

fn svp(root: &Path, args: &[&str]) -> Ran {
    let done = Command::new(env!("CARGO_BIN_EXE_svp"))
        .arg("--root").arg(root).args(args)
        .env_remove("SVP_HOME")
        .stdin(std::process::Stdio::null())
        .output().unwrap();
    let text = |b: &[u8]| String::from_utf8_lossy(b).replace("\r\n", "\n");
    Ran { code: done.status.code().unwrap(), out: text(&done.stdout), err: text(&done.stderr) }
}

#[test]
fn briefs_create_items_and_rotate_structures() {
    let dir = studio_root();
    let root = dir.path();
    let file = root.join("premises.md");
    let on_file = |args: &[&str]| svp(root, &[args, &["--file", file.to_str().unwrap()]].concat());
    let pitch = on_file(&["premises", "-n", "2"]);
    assert_eq!(pitch.code, 0, "{}", pitch.err);
    has(&pitch.out, &["# Premise brief: pitch 2 premises"]);
    has(&on_file(&["brief"]).out, &["nothing to script"]);
    std::fs::write(&file, "- [x] **One**\n  Rule: rule one.\n\n- [x] **Two**\n  Rule: rule two.\n  Shape: week\n\n- [ ] **Three**\n  Rule: no.\n").unwrap();
    let brief = on_file(&["brief", "--note", "keep it short"]);
    assert_eq!(brief.code, 0, "{}", brief.err);
    has(&brief.out, &["rule one.", "rule two.", "draft.json", "keep it short", "\"structure\": \"escalation\"", "\"structure\": \"week\""]);
    assert!(!brief.out.contains("Rule: no."));
    has(&text(root.join("data/items/story_one/idea.json")), &["\"structure\": \"escalation\""]);
    let ctx = Context::open(root, noon).unwrap();
    give_draft(&ctx, "story_two", &draft());
    let rest = on_file(&["brief"]);
    assert!(rest.out.contains("rule one.") && !rest.out.contains("Setup: rule two."), "two has its script");
    let missing = on_file(&["brief", "nope"]);
    assert_eq!(missing.code, 1);
    has(&missing.err, &["error: no premise or item with slug 'nope'"]);
    let waiting = on_file(&["make", "--out", root.join("finished").to_str().unwrap(), "--only", "one"]);
    assert_eq!(waiting.code, 1);
    has(&waiting.out, &["needs a script: run `svp brief one`"]);
    let unrendered = svp(root, &["package", "story_one"]);
    assert_eq!(unrendered.code, 2, "something has to be fixed first");
    has(&unrendered.err, &["render it first"]);
}

#[test]
fn items_can_be_shown_moved_back_and_dropped() {
    let dir = studio_root();
    let root = dir.path();
    let ctx = Context::open(root, noon).unwrap();
    ctx.db.create_item(&svp::core::models::ItemRow::new("story_a", "a", "hollis")).unwrap();
    ctx.db.transition("story_a", "discovered", "scripted", "written", "write").unwrap();
    has(&svp(root, &["status"]).out, &["Items by status:", "scripted     1"]);
    has(&svp(root, &["item", "story_a"]).out, &["\"slug\": \"a\"", "Events:", "discovered -> scripted written"]);
    let retry = |args: &[&str]| svp(root, &[&["retry", "story_a", "--from"], args].concat());
    has(&retry(&["discovered"]).out, &["aborted"]); // nobody there to say yes
    assert_eq!(retry(&["rendered", "--yes"]).code, 1);
    let back = retry(&["discovered", "--yes"]);
    assert_eq!((back.code, back.out.trim()), (0, "story_a: scripted -> discovered"));
    assert_eq!(svp(root, &["skip", "story_a", "--reason", "dull"]).code, 0);
    assert_eq!(ctx.db.get_item("story_a").unwrap().unwrap().last_error.as_deref(), Some("dull"));
    assert_eq!(svp(root, &["skip", "story_a"]).code, 1);
    has(&svp(root, &["item", "ghost"]).err, &["no such item 'ghost'"]);
}

#[test]
fn a_wrong_command_or_root_is_an_error() {
    let dir = tempfile::tempdir().unwrap();
    let no_config = svp(dir.path(), &["status"]);
    assert_eq!(no_config.code, 2);
    has(&no_config.err, &["no settings.yaml"]);
    assert_eq!(svp(dir.path(), &["dance"]).code, 2);
    assert_eq!(svp(dir.path(), &["voice"]).code, 2);
}

#[test]
fn sounds_are_generated_to_any_folder() {
    let dir = tempfile::tempdir().unwrap();
    let bed = dir.path().join("bed.wav");
    let made = svp(dir.path(), &["music-gen", "--chords", "1", "--out", bed.to_str().unwrap()]);
    assert_eq!(made.code, 0, "{}", made.err);
    assert_eq!(std::fs::metadata(&bed).unwrap().len(), 44 + 4 * 294_000);
}
