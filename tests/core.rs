//! The database, settings, paths and files.

mod common;

use common::*;
use rusqlite::Connection;
use serde_json::json;
use svp::core::config::{Settings, load_settings};
use svp::core::context::Context;
use svp::core::db::Database;
use svp::core::error::SvpError;
use svp::core::io::{read_json, to_json, write_json_atomic};
use svp::core::models::ItemRow;
use svp::core::paths::{default_root, repo_root};

fn open(dir: &tempfile::TempDir) -> Database {
    Database::open(&dir.path().join("data/svp.db"), noon).unwrap()
}

#[test]
fn items_are_created_once_and_move_with_an_event() {
    let dir = tempfile::tempdir().unwrap();
    let db = open(&dir);
    let row = ItemRow::new("story_a", "a", "hollis");
    assert!(db.create_item(&row).unwrap());
    assert!(!db.create_item(&row).unwrap(), "the id is taken");
    assert!(!db.create_item(&ItemRow::new("story_b", "a", "hollis")).unwrap(), "the slug is taken");
    let get = || db.get_item("story_a").unwrap().unwrap();
    assert_eq!((get().status.as_str(), get().created_at.as_deref()), ("discovered", Some("2026-12-25T17:00:00Z")));
    db.transition("story_a", "discovered", "scripted", "written", "write").unwrap();
    db.transition("story_a", "scripted", "skipped", "meh", "cli").unwrap();
    assert_eq!(get().last_error.as_deref(), Some("meh"), "why it was skipped");
    db.transition("story_a", "skipped", "discovered", "back", "cli").unwrap();
    assert_eq!(get().last_error, None);
    let events = db.events("story_a").unwrap();
    assert!(events.iter().map(|e| e.message.as_str()).eq(["item created", "written", "meh", "back"]));
    assert_eq!((events[1].stage.as_str(), events[1].to_status.as_deref()), ("write", Some("scripted")));
    let wrong = db.transition("story_a", "voiced", "assembled", "", "x").unwrap_err();
    assert!(matches!(wrong, SvpError::InvalidTransition(_)));
    has(&wrong.to_string(), &["story_a", "discovered", "voiced"]);
    has(&db.transition("ghost", "discovered", "scripted", "", "x").unwrap_err().to_string(), &["not found"]);
    assert_eq!(db.events("story_a").unwrap().len(), 4, "a refused move leaves no event");
}

#[test]
fn only_one_of_many_movers_wins() {
    let dir = tempfile::tempdir().unwrap();
    open(&dir).create_item(&ItemRow::new("story_a", "a", "hollis")).unwrap();
    let won: usize = std::thread::scope(|s| {
        let movers: Vec<_> = (0..6).map(|_| s.spawn(|| open(&dir).transition("story_a", "discovered", "scripted", "", "x").is_ok())).collect();
        movers.into_iter().map(|m| usize::from(m.join().unwrap())).sum()
    });
    assert_eq!(won, 1);
}

#[test]
fn a_database_from_the_clip_era_is_upgraded_in_place() {
    let dir = tempfile::tempdir().unwrap();
    std::fs::create_dir(dir.path().join("data")).unwrap();
    Connection::open(dir.path().join("data/svp.db")).unwrap().execute_batch(
        "CREATE TABLE items(item_id TEXT PRIMARY KEY, clip_id TEXT NOT NULL UNIQUE, broadcaster_login TEXT NOT NULL, status TEXT NOT NULL,
           last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
         CREATE TABLE posts(x); CREATE TABLE kv(k, v);
         CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, ts TEXT NOT NULL, stage TEXT NOT NULL, from_status TEXT,
           to_status TEXT, level TEXT NOT NULL DEFAULT 'info', message TEXT NOT NULL DEFAULT '',
           FOREIGN KEY (item_id) REFERENCES items(item_id) ON DELETE CASCADE);
         INSERT INTO items VALUES('story_a', 'a', 'hollis', 'rendered', NULL, 't0', 't1'), ('clip_b', 'b', 'x', 'posted', 'boom', 't0', 't1');
         INSERT INTO events(item_id, ts, stage, message) VALUES('story_a', 't0', 'x', 'kept');",
    ).unwrap();
    for _ in 0..2 {
        let db = open(&dir); // the second time there is nothing to do
        assert_eq!(db.status_counts().unwrap(), [("rendered".to_string(), 1), ("skipped".to_string(), 1)]);
        assert_eq!((db.get_item("story_a").unwrap().unwrap().slug, db.events("story_a").unwrap().len()), ("a".to_string(), 1));
        let tables: i64 = db.conn().query_row(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'", [], |r| r.get(0),
        ).unwrap();
        assert_eq!(tables, 2, "items and events");
    }
}

#[test]
fn the_studio_settings_load_and_unknown_keys_are_ignored() {
    let real = load_settings(&repo("config")).unwrap();
    assert_eq!((real.timezone.as_str(), real.storytime.fps, real.storytime.caption_words), ("America/New_York", 30, 1));
    let dir = tempfile::tempdir().unwrap();
    has(&load_settings(dir.path()).unwrap_err().to_string(), &["no settings.yaml"]);
    let with = |yaml: &str| {
        std::fs::write(dir.path().join("settings.yaml"), yaml).unwrap();
        load_settings(dir.path())
    };
    assert_eq!(with("").unwrap(), Settings::default());
    let s = with("runner: {x: 1}\nstorytime: {fps: 24, music_volume_db: -.inf}\n").unwrap();
    assert_eq!((s.storytime.fps, s.storytime.music_volume_db, s.render), (24, f64::NEG_INFINITY, Settings::default().render));
    for (bad, want) in [("storytime: {scene_quality: ultra}", "storytime.scene_quality"), ("- a", "mapping"), ("a: [", "invalid YAML")] {
        let e = with(bad).unwrap_err();
        assert!(e.is_permanent());
        has(&e.to_string(), &[want]);
    }
}

#[test]
fn json_files_are_replaced_whole_and_look_like_before() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("deep/er/a.json");
    write_json_atomic(&path, &json!({"a": 1})).unwrap();
    write_json_atomic(&path, &json!({"b": "café 👇", "x": 1.0, "tiny": 0.00001, "list": []})).unwrap();
    assert_eq!(text(&path).trim_end(), "{\n  \"b\": \"café 👇\",\n  \"x\": 1.0,\n  \"tiny\": 1e-05,\n  \"list\": []\n}");
    assert_eq!(std::fs::read_dir(path.parent().unwrap()).unwrap().count(), 1, "no temporary file left");
    assert_eq!(to_json(&read_json(&path).unwrap()), text(&path).trim_end());
    std::fs::write(&path, "{oops").unwrap();
    has(&read_json(&path).unwrap_err().to_string(), &["a.json"]);
}

#[test]
fn roots_are_found() {
    assert_eq!(repo_root(), svp::core::paths::resolve(&repo("")));
    assert_eq!(default_root(Some("elsewhere")), repo_root().join("elsewhere"));
    let dir = studio_root();
    let ctx = Context::open(dir.path(), noon).unwrap();
    assert_eq!(ctx.paths.item_dir("story_x").unwrap(), dir.path().join("data/items/story_x"));
    assert!(dir.path().join("data/svp.db").is_file());
}
