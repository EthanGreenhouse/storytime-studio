//! Episode scripts written by Claude Code: no API call anywhere.
//!
//! [`episode_brief`] prints everything the writer needs (the writer rules, the series bible, the catalog, the worked
//! example, the request and the JSON schema). The Claude Code session reads it and saves one draft as `draft.json` in the
//! item folder. The `write` stage then calls [`episode_from_draft`]; anything wrong comes back as a list of problems to fix.

use std::path::Path;

use serde_json::Value;

use super::draft::{EpisodeDraft, emote_notes, find_problems, style_notes, to_episode};
use super::ideas::Idea;
use super::prompts::{self, Request};
use crate::core::error::{Result, SvpError};
use crate::core::validate::parse_model;
use crate::storytime::models::{Episode, SeriesBible};

pub const DRAFT_FILE: &str = "draft.json";
/// recorded in episode.json "model"
pub const WRITER: &str = "claude-code";

pub const MAKE_STEP: &str =
    "Then run `svp make`. It checks the draft first and lists anything to fix; fix draft.json and run it again.";

/// The full writing brief for one episode, as plain text for a Claude Code session; `after` is the next step.
pub fn episode_brief(bible: &SeriesBible, idea: &Idea, draft_path: &Path, after: &str, req: &Request<'_>) -> Result<String> {
    Ok([
        format!("# Episode brief: {}", idea.title),
        String::new(),
        "You are the writer. Follow the writer rules and the request below, then save ONE JSON object that matches".into(),
        format!("the EpisodeDraft schema (UTF-8, no comments) to:\n  {}", draft_path.display()),
        after.into(),
        String::new(),
        "## Writer rules".into(),
        prompts::system_prompt(bible)?,
        String::new(),
        prompts::episode_user(idea, req),
        String::new(),
        "## EpisodeDraft JSON schema".into(),
        prompts::draft_schema()?,
    ]
    .join("\n"))
}

/// Validate a draft and build the episode: `(episode, notes)`, or [`SvpError::DraftProblems`].
pub fn episode_from_draft(raw: &Value, item_id: &str, bible: &SeriesBible, revision: i64) -> Result<(Episode, Vec<String>)> {
    let draft: EpisodeDraft = parse_model(raw).map_err(|problems| {
        SvpError::DraftProblems(
            problems.iter().map(|p| format!("draft.json does not match the EpisodeDraft schema: {p}")).collect(),
        )
    })?;
    let mut notes = Vec::new();
    let built = to_episode(&draft, item_id, bible, WRITER, prompts::PROMPT_VERSION, revision, &mut notes);
    let episode = find_problems(&built, bible).map_err(SvpError::DraftProblems)?;
    notes.extend(style_notes(&built, bible));
    notes.extend(emote_notes(&episode));
    Ok((episode, notes))
}
