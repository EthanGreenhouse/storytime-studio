//! `svp make`: script, voice, render, check and package every [x] premise in premises.md not made yet.
//!
//! Per premise: reuse its item (`story_<slug>`) or create it, run the stages until `rendered`, run QA, write
//! `finished/NNN-<slug>/` and tag the premise `— made → ...`. The script is `draft.json` in the item folder, written by Claude
//! Code from `svp brief`; a premise without one is reported as needing a script and skipped. A failure is reported and the
//! next premise runs. A failed item keeps the status of its last finished stage, so the next `svp make` resumes it there
//! (`svp retry ITEM --from scripted` redoes earlier work).

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::time::Instant;

use super::package::package_episode;
use super::premises::{self, Premise};
use super::writer::episode::DRAFT_FILE;
use super::writer::ideas::Idea;
use super::{qa, stages};
use crate::core::error::{Result, SvpError};
use crate::core::io::write_json_atomic;
use crate::core::logging;
use crate::core::models::{ItemRow, QaStatus, make_item_id};
use crate::core::num::quoted;
use crate::core::paths::{posix, resolve};
use crate::core::Context;

pub struct Stage {
    pub name: &'static str,
    /// the status it starts from
    pub from: &'static str,
    /// the status it ends in
    pub to: &'static str,
    pub run: fn(&str, &Context) -> Result<String>,
}

/// The pipeline. Each stage moves the item itself on success; on failure the item keeps its status.
pub const STAGES: [Stage; 4] = [
    Stage { name: "write", from: "discovered", to: "scripted", run: stages::write }, // draft.json -> episode.json
    Stage { name: "voice", from: "scripted", to: "voiced", run: stages::voice },     // Kokoro -> voice.wav + voice.json
    Stage { name: "scenes", from: "voiced", to: "assembled", run: stages::scenes },  // Blender -> scenes/ + scenes.json
    Stage { name: "render", from: "assembled", to: "rendered", run: stages::render }, // Remotion -> final.mp4 + thumb.jpg
];

/// Where progress lines go.
pub type Out<'a> = &'a mut dyn FnMut(&str);

/// Run the stages for one item until it reaches `until`; returns the stages run.
pub fn run_item(ctx: &Context, item_id: &str, until: &str, out: Out<'_>) -> Result<Vec<&'static str>> {
    let Some(last) = STAGES.iter().position(|s| s.to == until) else {
        let names: Vec<&str> = STAGES.iter().map(|s| s.to).collect();
        return Err(SvpError::Permanent(format!("--until must be one of {}", names.join(", "))));
    };
    let mut done = Vec::new();
    loop {
        let item = ctx.db.get_item(item_id)?.ok_or_else(|| SvpError::Permanent(format!("unknown item {item_id}")))?;
        let Some(stage) = STAGES[..=last].iter().find(|s| s.from == item.status) else {
            if done.is_empty() || item.status != until {
                out(&format!("{item_id}: status {}, nothing more to run", item.status));
            }
            return Ok(done);
        };
        let t0 = Instant::now();
        let message = (stage.run)(item_id, ctx)?;
        out(&format!("{:7} {:7.1}s  {message}", stage.name, t0.elapsed().as_secs_f64()));
        done.push(stage.name);
    }
}

/// How one premise went.
pub enum Outcome {
    Made(PathBuf),
    NeedsScript(String),
    Failed(String),
}

pub struct MakeResult {
    pub slug: String,
    pub item_id: Option<String>,
    pub outcome: Outcome,
    pub notes: Vec<String>,
}

/// The folder as written into premises.md: relative to the current one when inside it.
fn shown(dir: &Path) -> String {
    let here = std::env::current_dir().map(|d| resolve(&d)).unwrap_or_default();
    let full = resolve(dir);
    format!("{}/", posix(full.strip_prefix(here).unwrap_or(dir)))
}

fn create_item(ctx: &Context, item_id: &str, slug: &str, idea: &Idea) -> Result<()> {
    write_json_atomic(&ctx.paths.item_dir(item_id)?.join("idea.json"), idea)?;
    let row = ItemRow::new(item_id, slug, &stages::series_slug(&stages::load_bible(ctx)?));
    if ctx.db.create_item(&row)? { Ok(()) } else { Err(SvpError::Permanent(format!("item {item_id} already exists"))) }
}

/// The premise's item id: gives the premise a slug and creates its item when needed (before any script).
pub fn ensure_item(ctx: &Context, path: &Path, premise: &mut Premise, taken: &mut HashSet<String>) -> Result<String> {
    let slug = premises::assign_slug(ctx, path, premise, taken)?;
    let item_id = make_item_id(&slug);
    taken.insert(slug.clone());
    match ctx.db.get_item(&item_id)? {
        None => create_item(ctx, &item_id, &slug, &premise.idea())?,
        // not written yet: the owner's latest edit of the premise wins
        Some(item) if item.status == "discovered" => {
            write_json_atomic(&ctx.paths.item_dir(&item_id)?.join("idea.json"), &premise.idea())?;
        }
        Some(_) => {}
    }
    Ok(item_id)
}

/// True while the item waits for Claude Code to write its draft.json.
pub fn needs_script(ctx: &Context, item_id: &str) -> Result<bool> {
    let waiting = ctx.db.get_item(item_id)?.is_some_and(|i| i.status == "discovered");
    Ok(waiting && !ctx.paths.item_dir(item_id)?.join(DRAFT_FILE).is_file())
}

fn make_one(
    ctx: &Context, path: &Path, premise: &mut Premise, out_root: &Path, taken: &mut HashSet<String>, out: Out<'_>,
) -> Result<MakeResult> {
    let item_id = ensure_item(ctx, path, premise, taken)?;
    let slug = premise.slug.clone().unwrap_or_default();
    let ended = |outcome, notes| Ok(MakeResult { slug: slug.clone(), item_id: Some(item_id.clone()), outcome, notes });
    if needs_script(ctx, &item_id)? {
        return ended(Outcome::NeedsScript(format!("needs a script: run `svp brief {slug}` in Claude Code")), Vec::new());
    }
    run_item(ctx, &item_id, "rendered", &mut |line| out(&format!("    {line}")))?;
    let item = ctx.db.get_item(&item_id)?.ok_or_else(|| SvpError::Permanent(format!("unknown item {item_id}")))?;
    if item.status != "rendered" {
        let reason = item.last_error.filter(|e| !e.is_empty()).map(|e| format!(": {e}")).unwrap_or_default();
        return ended(Outcome::Failed(format!("stopped at {}{reason}", item.status)), Vec::new());
    }
    let report = qa::check(&item_id, ctx)?;
    let flagged = report.checks.iter().filter(|c| c.status != QaStatus::Pass);
    let mut notes: Vec<String> = flagged.map(|c| format!("QA {}: {}: {}", c.status.as_str(), c.name, c.detail)).collect();
    let package = package_episode(ctx, &item_id, out_root)?;
    notes.extend(package.notes);
    premises::mark_made(path, premise, &shown(&package.dir))?;
    ended(Outcome::Made(package.dir), notes)
}

/// Make every marked, not-yet-made premise (or only the one with slug `only`); returns one result each.
pub fn make(ctx: &Context, path: &Path, out_root: &Path, only: Option<&str>, out: Out<'_>) -> Result<Vec<MakeResult>> {
    let all = premises::read(path)?;
    let mut taken: HashSet<String> = all.iter().filter_map(|p| p.slug.clone()).collect();
    let wanted = |p: &Premise| p.marked && !p.made && (only.is_none() || p.slug.as_deref() == only);
    let mut todo: Vec<Premise> = all.into_iter().filter(wanted).collect();
    if todo.is_empty() {
        let which = only.map(|s| format!(" (slug {})", quoted(s))).unwrap_or_default();
        out(&format!("nothing to make: no premise in {} is marked [x] and not made yet{which}", path.display()));
        return Ok(Vec::new());
    }
    let total = todo.len();
    let mut results = Vec::new();
    for (i, premise) in todo.iter_mut().enumerate() {
        out(&format!("[{}/{total}] {}", i + 1, premise.title));
        // one bad premise must not stop the others
        let result = make_one(ctx, path, premise, out_root, &mut taken, out).unwrap_or_else(|e| {
            logging::error("svp", &format!("make failed for {}: {}: {e}", premise.title, e.kind()));
            let slug = premise.slug.clone();
            MakeResult {
                item_id: slug.as_deref().map(make_item_id),
                slug: slug.unwrap_or("?".into()),
                outcome: Outcome::Failed(format!("{}: {e}", e.kind())),
                notes: Vec::new(),
            }
        });
        match &result.outcome {
            Outcome::Made(dir) => out(&format!("    done -> {}", dir.display())),
            Outcome::NeedsScript(why) => out(&format!("    skipped: {why}")),
            Outcome::Failed(why) => out(&format!("    FAILED ({}): {why}", result.item_id.as_deref().unwrap_or("no item"))),
        }
        result.notes.iter().for_each(|note| out(&format!("    note: {note}")));
        results.push(result);
    }
    let count = |f: fn(&Outcome) -> bool| results.iter().filter(|r| f(&r.outcome)).count();
    let made = count(|o| matches!(o, Outcome::Made(_)));
    let waiting = count(|o| matches!(o, Outcome::NeedsScript(_)));
    let suffix = if waiting > 0 { format!("; {waiting} waiting for a script") } else { String::new() };
    out(&format!("made {made} of {total}{suffix}"));
    Ok(results)
}
