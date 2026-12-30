//! Storytime stage functions (the order is `studio::STAGES`), run in-process by `svp make`.
//!
//! Every stage takes `(item_id, ctx)`, moves the item to its next status and returns a one-line summary; on an error the item
//! keeps its status. Item dir files:
//!
//! * `idea.json`      written when `svp make` creates the item from a marked premise ([`Idea`])
//! * `draft.json`     the script, written by Claude Code from `svp brief` (`writer::episode::episode_brief`)
//! * `episode.json`   write:  discovered -> scripted (`episode_from_draft`; a remake bumps `revision`)
//! * `voice.wav/.json` voice: scripted -> voiced (`assemble::voice::synthesize`)
//! * `scenes/` + `scenes.json` scenes: voiced -> assembled (`blender::render::render_scenes`, takes the GPU lock)
//! * `final.mp4` + `thumb.jpg` render: assembled -> rendered (`assemble::render::assemble_episode`)
//!
//! The series bible is `config/<settings.storytime.bible_file>`, loaded by [`load_bible`].

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::time::Instant;

use super::assemble::render::assemble_episode;
use super::assemble::voice::synthesize;
use super::blender::render::{Options, count_frames, render_scenes};
use super::models::{Episode, SeriesBible, VoiceTrack};
use super::writer::episode::{DRAFT_FILE, episode_from_draft};
use super::writer::ideas::Idea;
use super::writer::structures;
use crate::core::error::{Result, SvpError};
use crate::core::io::{parse_yaml, read_model, write_json_atomic};
use crate::core::validate::parse_model;
use crate::core::Context;

/// ideation avoids the rules of this many most recent items
const AVOID_WINDOW: usize = 60;
/// structure rotation and outcome variety look at this many recent items
const RECENT_WINDOW: usize = 12;
const RECENT_OUTCOMES: usize = 6;
/// Artifacts that belong to one revision of an episode; a remake must not leave any of them behind.
const STALE_FILES: [&str; 9] = [
    "voice.wav", "voice.json", "scenes.json", "final.mp4", "thumb.jpg", "qa.json", "qa_sheet.jpg", "story_spec.json",
    "render_fail.txt",
];
const STALE_DIR: &str = "scenes";

// -- helpers --------------------------------------------------------------------------------------------------------------

pub fn read_bible(path: &Path) -> Result<SeriesBible> {
    if !path.is_file() {
        return Err(SvpError::Permanent(format!("series bible not found: {}", path.display())));
    }
    let invalid = |e: String| SvpError::Permanent(format!("series bible {} invalid: {e}", path.display()));
    let text = std::fs::read_to_string(path).map_err(|e| invalid(e.to_string()))?;
    parse_model(&parse_yaml(&text).map_err(invalid)?).map_err(|problems| invalid(problems.join("; ")))
}

/// The studio's series bible.
pub fn load_bible(ctx: &Context) -> Result<SeriesBible> {
    read_bible(&ctx.paths.config().join(&ctx.settings.storytime.bible_file))
}

/// Lower-case `text` with every run of other characters than `[a-z0-9]` turned into one `sep`, none at the ends.
fn words_joined(text: &str, sep: &str) -> String {
    let lower = text.to_lowercase();
    let words = lower.split(|c: char| !c.is_ascii_lowercase() && !c.is_ascii_digit()).filter(|w| !w.is_empty());
    words.collect::<Vec<_>>().join(sep)
}

/// Lowercase `[a-z0-9-]` slug of `text`, at most 40 characters (never empty).
pub fn slugify(text: &str) -> String {
    let slug = words_joined(text, "-");
    let slug = slug[..slug.len().min(40)].trim_matches('-');
    if slug.is_empty() { "episode".into() } else { slug.into() }
}

/// `hollis_state` for "Hollis State" (stored in items.series).
pub fn series_slug(bible: &SeriesBible) -> String {
    let slug = words_joined(&bible.name, "_");
    if slug.is_empty() { "series".into() } else { slug }
}

fn read_episode(item_dir: &Path) -> Result<Episode> {
    read_model(&item_dir.join("episode.json"))
}

/// Delete every artifact derived from an earlier episode revision; returns the names removed.
fn clean_downstream(item_dir: &Path) -> Result<Vec<String>> {
    let mut removed = Vec::new();
    for name in STALE_FILES.iter().filter(|n| item_dir.join(n).exists()) {
        std::fs::remove_file(item_dir.join(name))?;
        removed.push(name.to_string());
    }
    if item_dir.join(STALE_DIR).is_dir() {
        let _ = std::fs::remove_dir_all(item_dir.join(STALE_DIR));
        removed.push(format!("{STALE_DIR}/"));
    }
    Ok(removed)
}

/// World rules of the most recent items (idea.json and, when written, episode.json), newest first. A missing or odd file only
/// means fewer rules to avoid.
pub fn past_rules(ctx: &Context) -> Result<Vec<String>> {
    let mut rules: Vec<String> = Vec::new();
    for item_id in ctx.db.recent_items(AVOID_WINDOW, true)? {
        let dir = ctx.paths.items().join(item_id);
        let idea = read_model::<Idea>(&dir.join("idea.json")).map(|i| i.rule);
        let episode = read_episode(&dir).map(|e| e.rule);
        for rule in [idea, episode].into_iter().flatten() {
            let rule = rule.trim();
            if !rule.is_empty() && !rules.iter().any(|r| r == rule) {
                rules.push(rule.into());
            }
        }
    }
    Ok(rules)
}

fn recent_dirs(ctx: &Context, exclude: &str) -> Result<Vec<PathBuf>> {
    let ids = ctx.db.recent_items(RECENT_WINDOW + 1, false)?;
    Ok(ids.iter().filter(|id| *id != exclude).take(RECENT_WINDOW).map(|id| ctx.paths.items().join(id)).collect())
}

/// An episode from before structures existed counts as a week.
pub fn structure_of(episode: &Episode) -> &str {
    if episode.structure.is_empty() { structures::LEGACY } else { &episode.structure }
}

/// Structures of the most recent items, newest first; an item not written yet counts with the structure its brief assigned.
pub fn recent_structures(ctx: &Context, exclude: &str) -> Result<Vec<String>> {
    let structure = |dir: &PathBuf| match read_episode(dir) {
        Ok(ep) => Some(structure_of(&ep).to_string()),
        Err(_) => read_model::<Idea>(&dir.join("idea.json")).ok().map(|i| i.structure).filter(|s| !s.is_empty()),
    };
    Ok(recent_dirs(ctx, exclude)?.iter().filter_map(structure).collect())
}

/// "title (structure): last line" of the most recent written episodes, newest first, so a new script can avoid ending the
/// same way (YouTube: "the same situation over and over again with the same outcome").
pub fn recent_outcomes(ctx: &Context, exclude: &str) -> Result<Vec<String>> {
    let outcome = |ep: Episode| {
        let last = ep.lines.last().map_or("", |l| &l.text);
        format!("{} ({}): {last}", ep.title, structure_of(&ep))
    };
    let dirs = recent_dirs(ctx, exclude)?;
    Ok(dirs.iter().filter_map(|d| read_episode(d).ok()).map(outcome).take(RECENT_OUTCOMES).collect())
}

/// `base`, or `base-2`, `base-3` ... the first one that is neither an item nor in `taken`.
pub fn free_slug(ctx: &Context, base: &str, taken: &HashSet<String>) -> Result<String> {
    let mut slug = base.to_string();
    let mut n = 1;
    while taken.contains(&slug) || ctx.db.slug_exists(&slug)? {
        n += 1;
        slug = format!("{base}-{n}");
    }
    Ok(slug)
}

// -- stages ---------------------------------------------------------------------------------------------------------------

/// `discovered -> scripted`: validate `draft.json` (written by Claude Code) into `episode.json`.
///
/// No draft yet is [`SvpError::NeedsScript`]; a draft that breaks the rules is [`SvpError::DraftProblems`] listing every fix.
/// When an older `episode.json` exists (a remake), the revision goes up by one.
pub fn write(item_id: &str, ctx: &Context) -> Result<String> {
    let item = ctx.db.get_item(item_id)?.ok_or_else(|| SvpError::Permanent(format!("unknown item {item_id}")))?;
    if item.status != "discovered" {
        return Err(SvpError::Permanent(format!("the write stage expects discovered, item {item_id} is {}", item.status)));
    }
    let item_dir = ctx.paths.item_dir(item_id)?;
    let draft_path = item_dir.join(DRAFT_FILE);
    if !draft_path.is_file() {
        return Err(SvpError::NeedsScript(format!(
            "{item_id} has no script yet: run `svp brief {}` in Claude Code", item.slug
        )));
    }
    let not_json = |e: String| SvpError::DraftProblems(vec![format!("{DRAFT_FILE} is not valid JSON: {e}")]);
    let text = std::fs::read_to_string(&draft_path).map_err(|e| not_json(e.to_string()))?;
    let raw = serde_json::from_str(&text).map_err(|e| not_json(e.to_string()))?;
    let revision = if item_dir.join("episode.json").is_file() {
        read_episode(&item_dir).map_or(1, |old| old.revision + 1) // an unreadable old episode only loses the count
    } else {
        0
    };
    let (episode, notes) = episode_from_draft(&raw, item_id, &load_bible(ctx)?, revision)?;
    let removed = clean_downstream(&item_dir)?;
    write_json_atomic(&item_dir.join("episode.json"), &episode)?;
    let mut msg = format!("episode written (revision {revision})");
    if !removed.is_empty() {
        msg += &format!(", removed stale {}", removed.join(", "));
    }
    if !notes.is_empty() {
        msg += &format!("; notes: {}", notes.join("; "));
    }
    ctx.db.transition(item_id, "discovered", "scripted", &msg, "write")?;
    Ok(msg)
}

/// `scripted -> voiced`: `voice.wav` + `voice.json` (Kokoro under the GPU lock).
pub fn voice(item_id: &str, ctx: &Context) -> Result<String> {
    let t0 = Instant::now();
    let item_dir = ctx.paths.item_dir(item_id)?;
    let track = synthesize(&item_dir, &read_episode(&item_dir)?, &load_bible(ctx)?, &ctx.tools)?;
    let msg = format!("{} lines, {:.1}s audio, {:.1}s", track.lines.len(), track.duration_s, t0.elapsed().as_secs_f64());
    ctx.db.transition(item_id, "scripted", "voiced", &msg, "voice")?;
    Ok(msg)
}

/// `voiced -> assembled`: Blender frames in `scenes/` + `scenes.json` (takes the GPU lock).
pub fn scenes(item_id: &str, ctx: &Context) -> Result<String> {
    let t0 = Instant::now();
    let item_dir = ctx.paths.item_dir(item_id)?;
    let track: VoiceTrack = read_model(&item_dir.join("voice.json"))?;
    let (episode, bible) = (read_episode(&item_dir)?, load_bible(ctx)?);
    let settings = &ctx.settings.storytime;
    let manifest = render_scenes(&item_dir, &episode, &bible, settings, Some(&track), &Options::default(), &ctx.tools)?;
    let msg = format!(
        "{} shots, {} frames ({}), {:.1}s", manifest.shots.len(), count_frames(&manifest), manifest.mode,
        t0.elapsed().as_secs_f64()
    );
    ctx.db.transition(item_id, "voiced", "assembled", &msg, "scenes")?;
    Ok(msg)
}

fn folder_size(dir: &Path) -> u64 {
    let entries = std::fs::read_dir(dir).into_iter().flatten().flatten();
    entries.map(|e| if e.path().is_dir() { folder_size(&e.path()) } else { e.metadata().map_or(0, |m| m.len()) }).sum()
}

/// Delete the per-shot frame folders (`scenes/shot_NN/`, ~1.6 GB an episode) once final.mp4 exists; the shot stills in
/// `scenes/` stay. A re-render then needs the scenes stage again (`retry --from voiced`). Returns the bytes freed.
fn drop_sequences(item_dir: &Path) -> u64 {
    if !item_dir.join("final.mp4").is_file() {
        return 0;
    }
    let is_sequence = |p: &PathBuf| {
        let name = p.file_name().unwrap_or_default().to_string_lossy();
        let n = name.strip_prefix("shot_");
        p.is_dir() && n.is_some_and(|n| n.len() == 2 && n.bytes().all(|b| b.is_ascii_digit()))
    };
    let mut freed = 0;
    let entries = std::fs::read_dir(item_dir.join("scenes")).into_iter().flatten().flatten();
    for dir in entries.map(|e| e.path()).filter(is_sequence) {
        freed += folder_size(&dir);
        let _ = std::fs::remove_dir_all(&dir);
    }
    freed
}

/// `assembled -> rendered`: `final.mp4` + `thumb.jpg` (Remotion under the GPU lock).
pub fn render(item_id: &str, ctx: &Context) -> Result<String> {
    let t0 = Instant::now();
    let item_dir = ctx.paths.item_dir(item_id)?;
    let out = assemble_episode(&item_dir, &read_episode(&item_dir)?, &load_bible(ctx)?, &ctx.settings, &ctx.tools)?;
    let megabytes = std::fs::metadata(&out)?.len() as f64 / 1e6;
    let mut msg = format!("final.mp4 {megabytes:.1} MB, {:.1}s", t0.elapsed().as_secs_f64());
    let freed = drop_sequences(&item_dir);
    if freed > 0 {
        msg += &format!(", dropped {:.1} GB of shot frames", freed as f64 / 1e9);
    }
    ctx.db.transition(item_id, "assembled", "rendered", &msg, "render")?;
    Ok(msg)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn slugs() {
        assert_eq!(slugify("Your roommate says he's LOCKING in!"), "your-roommate-says-he-s-locking-in");
        assert_eq!(slugify("¿?"), "episode");
        assert_eq!(slugify(&"abc ".repeat(20)), "abc-abc-abc-abc-abc-abc-abc-abc-abc-abc"); // cut at 40, no dash at the end
    }
}
