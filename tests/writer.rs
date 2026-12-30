//! The writing side: drafts, their problems and notes, prompts and briefs, structures, the data contracts.

mod common;

use std::path::Path;

use common::*;
use serde_json::{Value, json};
use svp::core::error::SvpError;
use svp::core::io::read_model;
use svp::storytime::catalog as c;
use svp::storytime::models::{Episode, SeriesBible, ShotCharacter, ShotFrames, validate_cast};
use svp::storytime::writer::draft::{emote_notes, normalize_header, normalize_send_to};
use svp::storytime::writer::episode::{MAKE_STEP, episode_brief, episode_from_draft};
use svp::storytime::writer::ideas::Idea;
use svp::storytime::writer::prompts::{self, Request};
use svp::storytime::writer::structures::{self, STRUCTURES, choose};

fn build(d: &Value) -> Episode {
    episode_from_draft(d, "story_x", &bible(), 0).unwrap().0
}

fn notes(d: &Value) -> String {
    episode_from_draft(d, "story_x", &bible(), 0).unwrap().1.join("\n")
}

fn found_problems(d: &Value) -> String {
    match episode_from_draft(d, "story_x", &bible(), 0) {
        Err(SvpError::DraftProblems(p)) => p.join("\n"),
        other => panic!("{other:?}"),
    }
}

fn draft_with(change: impl FnOnce(&mut Value)) -> Value {
    let mut d = draft();
    change(&mut d);
    d
}

fn each(v: &mut Value, change: impl FnMut(&mut Value)) {
    v.as_array_mut().unwrap().iter_mut().for_each(change);
}

fn idea() -> Idea {
    Idea {
        rule: "Your roommate Brody says he's locking in for finals.".into(),
        logline: "Brody studies for fourteen minutes".into(),
        title: "Your roommate says he's locking in for finals".into(),
        structure: String::new(),
    }
}

// -- drafts ---------------------------------------------------------------------------------------------------------------

#[test]
fn a_valid_draft_becomes_an_episode() {
    let ep = build(&draft_with(|d| {
        d["lines"][0]["text"] = json!("  Your roommate Brody  says he's locking in for finals. ");
        d["hashtags"] = json!(["storytime", "#College", "fratlife!", "#college", "bad tag"]);
        d["lines"][3]["pause_after_s"] = json!(9);
        d["lines"][5]["emphasis"] = json!(["four", "nonsense"]);
        d["title"] = json!("x".repeat(120));
    }));
    assert!(ep.lines.iter().map(|l| l.index).eq(0..28) && ep.shots.iter().map(|s| s.index).eq(0..27));
    assert_eq!(ep.hook, "Your roommate Brody says he's locking in for finals.");
    assert_eq!(ep.lines[0].text, ep.hook);
    assert_eq!(ep.hashtags, ["#storytime", "#College", "#fratlife", "#badtag"]);
    assert_eq!(ep.lines[3].pause_after_s, 1.5);
    assert_eq!(ep.lines[5].emphasis, ["four"], "a word that is not in the line is dropped");
    assert!(ep.title.len() <= 90);
    assert_eq!((ep.item_id.as_str(), ep.series.as_str(), ep.revision), ("story_x", "Hollis State", 0));
    assert_eq!((ep.model.as_str(), ep.prompt_version.as_str()), ("claude-code", prompts::PROMPT_VERSION));
    assert!(validate_cast(&ep, &bible()).is_empty());
    assert_eq!(ep.shots[5].overlay.value, "4");
    assert_eq!(ep.shots[4].characters[0].prop.as_deref(), Some("energy_drink"));
    assert_eq!((&ep.shots[2].characters[0].prop, &ep.shots[0].focus, &ep.shots[0].header), (&None, &None, &None));
    assert_eq!(ep.shots[4].header.as_deref(), Some("MONDAY"));
    assert!(ep.shots.iter().filter(|s| s.extended).map(|s| s.index).eq(EXTENDED));
    assert_eq!(ep.send_to, "Send this to the friend who says he's locking in every single week.");
    assert_eq!(episode_from_draft(&draft(), "story_x", &bible(), 1).unwrap().0.revision, 1);
}

#[test]
fn a_bad_draft_lists_every_problem_at_once() {
    let found = found_problems(&draft_with(|d| {
        d["shots"][3]["set"] = json!("moon_base");
        d["shots"][4]["characters"][0]["pose"] = json!("moonwalk");
        d["lines"][9]["speaker"] = json!("chad");
        d["shots"][7]["lines"] = json!([]);
        d["shots"][14]["overlay_kind"] = json!("ringtone");
    }));
    has(&found, &["unknown set 'moon_base'", "unknown pose 'moonwalk'", "unknown speaker 'chad'", "ringtone",
        "lines not covered by any shot: [8]"]);
    let stranger = draft_with(|d| d["shots"][4]["characters"][0]["id"] = json!("chad"));
    has(&found_problems(&stranger), &["unknown character 'chad'"]);
    let empty_closeup = draft_with(|d| {
        d["shots"][1]["focus"] = json!("dev");
        d["shots"][1]["characters"] = json!([]);
    });
    has(&found_problems(&empty_closeup), &["is not in the shot's characters"]);
    has(&found_problems(&json!({"title": "only a title"})), &["does not match the EpisodeDraft schema"]);
    has(&SvpError::DraftProblems(vec!["x".into()]).to_string(), &["draft.json needs fixes", "x"]);
}

#[test]
fn style_issues_are_notes_and_never_block() {
    let words = |n: usize| json!(vec!["word"; n].join(" "));
    let extended = |d: &mut Value, pick: &dyn Fn(&Value) -> bool| each(&mut d["shots"], |s| s["extended"] = json!(pick(s)));
    let note = |change: &dyn Fn(&mut Value)| notes(&draft_with(change));
    has(&note(&|d| each(&mut d["shots"], |s| {
        if s["lines"][0] != 0 {
            (s["characters"], s["crowd"], s["focus"]) = (json!([]), json!(false), json!(""));
        }
    })), &["have nobody on screen"]);
    has(&note(&|d| (4..15).for_each(|i| d["lines"][i]["text"] = words(14))), &["long: "]);
    has(&note(&|d| {
        d["lines"].as_array_mut().unwrap().truncate(20);
        d["shots"].as_array_mut().unwrap().retain(|s| s["lines"][0].as_i64().unwrap() < 20);
        (6..20).for_each(|i| d["lines"][i]["text"] = json!("ok"));
    }), &["short: "]);
    has(&note(&|d| [3, 4].iter().for_each(|i| d["lines"][*i]["text"] = words(10))), &["shot 3 holds about"]);
    has(&note(&|d| d["shots"][5]["header"] = json!("")), &["chapter header 'MONDAY' comes back"]);
    has(&note(&|d| each(&mut d["shots"], |s| {
        if ["WEDNESDAY", "THURSDAY", "FRIDAY", "GRADES"].iter().any(|h| s["header"] == *h) {
            s["header"] = json!("TUESDAY");
        }
    })), &["2 chapter header(s); the week structure usually has 3"]);
    has(&note(&|d| d["lines"][9]["text"] = words(15)), &["lines over 14 words: [9]"]);
    has(&note(&|d| d["structure"] = json!("montage")), &["structure 'montage' is not in the menu"]);
    has(&note(&|d| d["shots"][1]["extended"] = json!(true)), &["hook or the payoff"]);
    has(&note(&|d| extended(d, &|s| s["header"] == "WEDNESDAY")), &["the short version (without extended shots) has"]);
    has(&note(&|d| d["send_to_friend_who"] = json!("")), &["send_to_friend_who is empty"]);
    note(&|d| extended(d, &|_| false)); // no bonus shots is fine
}

#[test]
fn small_slips_are_fixed_without_asking() {
    let ep = build(&draft_with(|d| {
        let set = |d: &mut Value, i: usize, k: &str, v: &str| d["shots"][i]["characters"][0][k] = json!(v);
        set(d, 1, "emote", "Heart");
        set(d, 1, "motion", "head tilt");
        set(d, 1, "tag", " 3.2 ");
        set(d, 2, "emote", "sleeping");
        set(d, 2, "motion", "moonwalk");
        set(d, 2, "tag", "GPA 0.3 FOREVER");
        set(d, 4, "emote", "crying");
        set(d, 5, "emote", "wat");
        d["shots"][3]["move"] = json!("zoom in");
        d["shots"][6]["move"] = json!("barrel roll");
        d["structure"] = json!("Flash Forward");
        d["shots"][1]["crowd_look"] = json!("brody");
    }));
    let who = |i: usize| &ep.shots[i].characters[0];
    assert_eq!((who(1).emote.as_str(), who(1).motion.as_str()), ("hearts", "tilt"));
    assert_eq!((who(2).emote.as_str(), who(2).motion.as_str()), ("zzz", "idle"));
    assert_eq!((who(4).emote.as_str(), who(5).emote.as_str()), ("tears", "none"));
    assert_eq!((ep.shots[3].camera_move.as_str(), ep.shots[6].camera_move.as_str()), ("push_in", "auto"));
    assert_eq!((who(1).tag.as_str(), who(0).tag.as_str()), ("3.2", ""));
    assert!(who(2).tag.chars().count() <= c::TAG_MAX);
    assert_eq!(ep.structure, "flash_forward");
    assert!(ep.shots[1].crowd, "a crowd look turns the crowd on");
    has(&prompts::render_episode(&ep), &["crowd of brody"]);
    // a retired pose is swapped, and says so
    let old = draft_with(|d| d["shots"][0]["characters"][0]["pose"] = json!("arms_crossed"));
    assert_eq!(build(&old).shots[0].characters[0].pose, "hands_on_hips");
    has(&notes(&old), &["arms_crossed"]);
    assert!(!prompts::catalog_block().contains("arms_crossed"));
}

#[test]
fn a_lookalike_guest_keeps_its_signature() {
    let ep = build(&draft_with(|d| d["guests"] = json!([{
        "id": "brody2", "name": "Brody 2", "role": "the new Brody", "voice": "am_eric", "skin": "medium_light",
        "hair": "swoop", "hair_color": "blonde", "top": "tank_top", "top_color": "red", "bottom": "shorts",
        "bottom_color": "navy", "height": 1.05, "signature": "greek letters on the tank top"}])));
    assert_eq!(ep.guests[0].look.signature.as_deref(), Some("greek letters on the tank top"));
}

#[test]
fn headers_are_normalised() {
    for (raw, want) in [("  monday ", Some("MONDAY")), ("Finals   Week", Some("FINALS WEEK")), ("", None), ("   ", None), ("-", None)] {
        assert_eq!(normalize_header(raw).as_deref(), want, "{raw:?}");
    }
    let ep = build(&draft_with(|d| {
        each(&mut d["shots"], |s| {
            if s["header"] == "GRADES" {
                s["header"] = json!("grades  of the whole terrible finals week");
            }
        });
        d["shots"][0]["header"] = json!("   ");
    }));
    assert_eq!(ep.shots[0].header, None);
    assert!(ep.shots.iter().flat_map(|s| &s.header).all(|h| h.chars().count() <= c::HEADER_MAX && *h == h.to_uppercase()));
    assert_eq!(ep.shots[22].header, ep.shots[26].header, "clipped the same way across the chapter");
    let no_headers = draft_with(|d| {
        d["structure"] = json!("escalation");
        each(&mut d["shots"], |s| s["header"] = json!(""));
    });
    assert!(!notes(&no_headers).contains("chapter"));
}

#[test]
fn the_send_to_line_accepts_any_phrasing() {
    for (raw, want) in [
        ("is always locking in", "Send this to the friend who is always locking in."),
        ("Send this to the friend who naps in lectures!", "Send this to the friend who naps in lectures."),
        ("who owes you $40", "Send this to the friend who owes you $40."),
        ("   ", ""),
    ] {
        assert_eq!(normalize_send_to(raw), want);
    }
}

#[test]
fn emote_density_gets_a_note() {
    let with = |emote: &str| {
        let mut ep = week();
        ep.shots.iter_mut().flat_map(|s| &mut s.characters).for_each(|c| c.emote = emote.into());
        emote_notes(&ep).join("\n")
    };
    assert!(emote_notes(&week()).is_empty());
    has(&with("none"), &["no shot has an emote"]);
    has(&with("hearts"), &["aim for about a third"]);
}

// -- prompts and briefs ---------------------------------------------------------------------------------------------------

#[test]
fn the_system_prompt_carries_the_bible_the_catalog_and_the_example() {
    let (b, i) = (bible(), idea());
    let system = prompts::system_prompt(&b).unwrap();
    has(&system, &[&b.name, &b.avoid[0], &b.tone[0], "- brody:", "phone_call", "elapsed", "tag (per character",
        &format!("at most {} characters", c::HEADER_MAX), &b.format.split_whitespace().collect::<Vec<_>>().join(" ")]);
    for list in [c::SETS, c::POSES, c::EXPRESSIONS, c::PROPS, c::CAMERAS, c::EFFECTS, c::VOICES, c::OVERLAY_KINDS, c::EMOTES,
        c::MOTIONS, c::CAMERA_MOVES] {
        c::names(list).iter().filter(|n| !c::has(c::RETIRED_POSES, n)).for_each(|n| has(&system, &[n]));
    }
    has(&system, c::SFX);
    has(&system, &["WORKED EXAMPLE", "header MONDAY", "header GRADES", "overlay phone_call", "overlay elapsed",
        "You've never been angrier."]);
    for gone in ["{CATALOG}", "{EXAMPLE}", &i.logline, "every time you lie"] {
        assert!(!system.contains(gone), "{gone}");
    }
}

#[test]
fn the_example_is_the_rendered_week_episode() {
    assert_eq!(text(repo("prompts/example.txt")).trim(), prompts::render_episode(&week()).trim());
}

#[test]
fn one_voice_adds_exactly_its_rule() {
    let system = |one_voice| prompts::system_prompt(&SeriesBible { one_voice, ..bible() }).unwrap();
    let rule = text(repo("prompts/one_voice.md")).trim().to_string();
    let (cast, one) = (system(false), system(true));
    has(&rule, &["One narrator voice", "\"Brody says,\"", "2-8 word"]);
    assert!(!cast.contains("One narrator voice"));
    assert!(one.find(&rule).unwrap() < one.find("# VOCABULARY").unwrap());
    assert_eq!(one.replacen(&format!("\n\n{rule}"), "", 1), cast);
}

#[test]
fn a_brief_has_the_rules_the_request_the_schema_and_the_path() {
    let b = bible();
    let path = Path::new("items").join("story_x").join("draft.json");
    let brief = |i: &Idea, req: &Request<'_>| episode_brief(&b, i, &path, MAKE_STEP, req).unwrap();
    let none = Request { previous: None, note: None, recent: &[], long_cut: false };
    let plain = brief(&idea(), &none);
    has(&plain, &[&path.to_string_lossy(), "svp make", &prompts::system_prompt(&b).unwrap(), &idea().rule, "100-115", "40-45 s",
        "Mark no shot extended", "\"send_to_friend_who\"", "\"extended\""]);
    assert!(!plain.contains("Remake"));
    let long = brief(&idea(), &Request { long_cut: true, ..none });
    has(&long, &["61-75 s", "175-190"]);
    assert!(!long.contains("Mark no shot extended"));
    // a remake shows the script it replaces
    let week = week();
    let remake = brief(&idea(), &Request { previous: Some(&week), note: Some("funnier ending, no grandma"), ..none });
    has(&remake, &["funnier ending, no grandma", "Remake", "I drew the professor a horse."]);
    let noted = brief(&idea(), &Request { note: Some("shorter"), ..none });
    has(&noted, &["Owner's note: shorter"]);
    assert!(!noted.contains("Remake"));
    // the chosen structure and what recent episodes did
    let recent = ["Dollar names (week): You've never been poorer.".to_string()];
    let typed = brief(&Idea { structure: "types".into(), ..idea() }, &Request { recent: &recent, ..none });
    has(&typed, &["# Structure: types (", "Set \"structure\": \"types\"", "at least 3 chapters", &recent[0], "vary who wins"]);
}

#[test]
fn the_brief_schema_names_every_draft_field() {
    let schema: Value = serde_json::from_str(&prompts::draft_schema().unwrap()).unwrap();
    let keys = |v: &Value| v["properties"].as_object().unwrap().keys().cloned().collect::<Vec<_>>();
    let d = draft();
    let known = |sent: &Value, listed: &[String]| sent.as_object().unwrap().keys().for_each(|k| assert!(listed.contains(k), "{k}"));
    known(&d, &keys(&schema));
    known(&d["lines"][0], &keys(&schema["$defs"]["DraftLine"]));
    known(&d["shots"][0], &keys(&schema["$defs"]["DraftShot"]));
    known(&d["shots"][0]["characters"][0], &keys(&schema["$defs"]["DraftChar"]));
}

#[test]
fn the_premise_then_the_least_used_structure_wins() {
    let names = structures::names();
    let pick = |recent: &[&str], preferred: &str| {
        choose(&recent.iter().map(|s| s.to_string()).collect::<Vec<_>>(), preferred).name
    };
    assert_eq!(pick(&[], ""), names[0]);
    assert_eq!(pick(&["week"; 5], ""), names[0]);
    assert_eq!(pick(&[names[0]], ""), names[1], "never used beats used");
    assert_eq!(pick(&names.iter().rev().copied().collect::<Vec<_>>(), ""), names[0], "all used: the oldest");
    assert_eq!(pick(&[names[0]], "One Night"), "one_night");
    assert_eq!(pick(&[names[0]], "montage"), names[1], "an unknown shape is ignored");
    assert_eq!(names.last(), Some(&"week"));
    assert!(STRUCTURES.iter().all(|s| !s.beats.is_empty() && !s.shape.is_empty()));
}

// -- data contracts -------------------------------------------------------------------------------------------------------

#[test]
fn unknown_names_are_rejected_where_they_are() {
    for (path, value, want) in [
        ("/shots/0/set", json!("moon"), "shots.0: Value error, unknown set 'moon'"),
        ("/shots/1/characters/0/pose", json!("floss"), "unknown pose 'floss'"),
        ("/shots/1/characters/0/emote", json!("lasers"), "unknown emote 'lasers'"),
        ("/shots/1/characters/0/tag", json!("x".repeat(13)), "shots.1.characters.0.tag"),
        ("/shots/0/sfx", json!("kazoo"), "unknown sfx 'kazoo'"),
        ("/shots/0/header", json!("X".repeat(19)), "shots.0.header"),
        ("/hook", json!("Something else entirely."), "hook"),
        ("/shots/0/lines", json!([1]), "shots"),
        ("/nonsense", json!(1), "nonsense"),
    ] {
        let mut ep = week_json();
        let (parent, key) = path.rsplit_once('/').unwrap();
        ep.pointer_mut(parent).unwrap()[key] = value;
        has(&problems::<Episode>(&ep), &[want]);
    }
    let mut b = bible_json();
    b["cast"][1]["id"] = b["cast"][0]["id"].clone();
    has(&problems::<SeriesBible>(&b), &["duplicate cast ids"]);
}

#[test]
fn cast_problems_name_the_line_and_the_shot() {
    let mut ep = week();
    ep.lines[2].speaker = "ghost".into();
    ep.shots[1].characters[0].id = "phantom".into();
    has(&validate_cast(&ep, &bible()).join("\n"), &["ghost", "phantom"]);
}

#[test]
fn a_shot_needs_its_sequence_fields_together() {
    let ok = json!({"index": 0, "frames": ["scenes/a.png"], "sequence": "scenes/shot_00/f_%04d.png", "sequence_fps": 15,
        "frame_count": 40, "anchors": {"dev": {"x": 0.5, "y": 0.3, "r": 0.2}}});
    assert_eq!(parse::<ShotFrames>(&ok).anchors["dev"].r, 0.2);
    let mut half = ok;
    half.as_object_mut().unwrap().remove("sequence_fps");
    problems::<ShotFrames>(&half);
    problems::<ShotFrames>(&json!({"index": 0, "frames": ["x.png"], "variants": {"brody:wide": "a.png"}}));
    let c: ShotCharacter = parse(&json!({"id": "dev", "emote": "hearts", "motion": "nod"}));
    assert_eq!((c.pose.as_str(), c.tag.as_str(), c.prop), ("stand", "", None));
}

#[test]
fn an_episode_survives_a_round_trip_and_old_files_still_load() {
    let ep = week();
    assert!(ep.send_to.is_empty() && !ep.shots.iter().any(|s| s.extended));
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("episode.json");
    svp::core::io::write_json_atomic(&path, &ep).unwrap();
    assert_eq!(read_model::<Episode>(&path).unwrap(), ep);
    std::fs::write(&path, "{\"title\": 3}").unwrap();
    has(&read_model::<Episode>(&path).unwrap_err().to_string(), &["episode.json"]);
}
