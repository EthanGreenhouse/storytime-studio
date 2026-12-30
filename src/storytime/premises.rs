//! premises.md: premise options the owner picks from.
//!
//! `svp premises` prints a brief; Claude Code follows it and appends a dated section of pitched premises (no API call); the
//! owner marks the wanted ones `[x]` (and may edit a title, Rule, Story or Shape line, or add a premise of their own in the
//! same shape); `svp make` scripts, renders and packages only the marked ones and then tags each line
//! `— made → finished/...` so it never runs twice.
//!
//! An entry:
//!
//! ```text
//! - [ ] **Your roommate says he's locking in** `roommate-locking-in`
//!   Rule: Your roommate Brody says he's locking in for finals.
//!   Story: Brody studies for fourteen minutes a day and still gets an A.
//!   Shape: week
//! ```
//!
//! The slug in backticks is the item's id (`story_<slug>`); a premise without one gets it on its first `make`. `Shape`
//! (optional) names a `writer::structures` entry; without it `svp brief` picks the least recently used one. Older entries say
//! `Week:` instead of `Story:`; both are read.

use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::LazyLock;

use regex::{Captures, Regex};

use super::stages;
use super::writer::ideas::Idea;
use super::writer::prompts;
use crate::core::error::{Result, SvpError};
use crate::core::num::{quoted, squash};
use crate::core::paths::resolved_str;
use crate::core::Context;

pub const HEADER: &str = "# Premises

Mark the premises you want with [x], then run `svp make`. Only marked premises get scripted and rendered.
You can edit a title, Rule, Story or Shape line first, or add your own premise in the same shape (the `slug` is optional).
";

const MADE_MARK: &str = "— made";
static ENTRY: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^- \[(?P<mark>[ xX])\]\s+\*\*(?P<title>.+?)\*\*\s*(?:`(?P<slug>[a-z0-9-]+)`)?(?P<rest>.*)$").expect("valid regex")
});
static FIELD: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)^\s+(?P<key>rule|story|week|logline|shape)\s*:\s*(?P<value>.*)$").expect("valid regex")
});

#[derive(Debug, Clone, PartialEq)]
pub struct Premise {
    pub title: String,
    pub rule: String,
    pub logline: String,
    pub slug: Option<String>,
    pub marked: bool,
    pub made: bool,
    /// a structure name, "" = svp brief picks one
    pub shape: String,
}

impl Premise {
    pub fn idea(&self) -> Idea {
        Idea {
            rule: self.rule.clone(),
            logline: if self.logline.is_empty() { self.rule.clone() } else { self.logline.clone() },
            title: self.title.clone(),
            structure: self.shape.clone(),
        }
    }

    fn is_at(&self, m: &Captures<'_>) -> bool {
        match m.name("slug") {
            Some(slug) => self.slug.as_deref() == Some(slug.as_str()),
            None => squash(&m["title"]) == self.title,
        }
    }
}

/// Every entry in a premises.md text (entries without a Rule line are skipped).
pub fn parse(text: &str) -> Vec<Premise> {
    let mut lines = text.lines().peekable();
    let mut out = Vec::new();
    while let Some(line) = lines.next() {
        let Some(m) = ENTRY.captures(line) else { continue };
        let mut fields: HashMap<String, String> = HashMap::new();
        while let Some(f) = lines.peek().and_then(|l| FIELD.captures(l)) {
            let key = match f["key"].to_lowercase().as_str() {
                "week" | "logline" => "story".to_string(),
                key => key.to_string(),
            };
            fields.insert(key, squash(&f["value"]));
            lines.next();
        }
        let mut field = |key: &str| fields.remove(key).unwrap_or_default();
        let premise = Premise {
            title: squash(&m["title"]),
            rule: field("rule"),
            logline: field("story"),
            slug: m.name("slug").map(|s| s.as_str().into()),
            marked: &m["mark"] != " ",
            made: m["rest"].contains(MADE_MARK),
            shape: field("shape"),
        };
        if !premise.rule.is_empty() {
            out.push(premise);
        }
    }
    out
}

/// The premises in a file; none when it does not exist.
pub fn read(path: &Path) -> Result<Vec<Premise>> {
    if !path.is_file() {
        return Ok(Vec::new());
    }
    let text = std::fs::read_to_string(path).map_err(|e| SvpError::Permanent(format!("cannot read {}: {e}", path.display())))?;
    Ok(parse(&text))
}

/// The brief Claude Code follows to pitch `n` premises into `path` (created with the header if missing).
///
/// Lists the rules of recent episodes and every rule already in the file, so the new pitches don't repeat them.
pub fn premise_brief(ctx: &Context, path: &Path, n: i64) -> Result<String> {
    if !path.is_file() {
        std::fs::write(path, HEADER)?;
    }
    let mut avoid = stages::past_rules(ctx)?;
    for p in read(path)? {
        if !p.rule.is_empty() && !avoid.contains(&p.rule) {
            avoid.push(p.rule);
        }
    }
    let bible = stages::load_bible(ctx)?;
    let zone: chrono_tz::Tz = ctx.settings.timezone.parse().map_err(|_| {
        SvpError::Permanent(format!("unknown timezone {} in settings.yaml", quoted(&ctx.settings.timezone)))
    })?;
    let stamp = (ctx.now)().with_timezone(&zone).format("%Y-%m-%d %H:%M");
    Ok([
        format!("# Premise brief: pitch {n} premises"),
        String::new(),
        format!("Append ONE new section to {} (keep everything already in it), in exactly this shape:", resolved_str(path)),
        String::new(),
        format!("## {stamp}"),
        String::new(),
        "- [ ] **<title>**".into(),
        "  Rule: <rule>".into(),
        "  Story: <one sentence: how it escalates and the twist>".into(),
        "  Shape: <one structure name from the menu in the pitching rules>".into(),
        String::new(),
        format!(
            "one entry per pitch, {n} entries, a blank line between entries. No slug: `svp make` assigns it. Leave every box \
             unchecked; the owner marks the ones they want."
        ),
        String::new(),
        "## Pitching rules".into(),
        prompts::ideas_system_prompt(&bible),
        String::new(),
        prompts::ideas_user(n, &avoid),
    ]
    .join("\n"))
}

/// Replace the premise's checkbox line, found again by slug or title (the owner may have edited the file). Every other byte
/// of the file stays as it is.
fn rewrite_line(path: &Path, premise: &Premise, new_line: &str) -> Result<()> {
    let text = std::fs::read_to_string(path)?;
    let mut out = String::with_capacity(text.len() + new_line.len());
    let mut found = false;
    for line in text.split_inclusive('\n') {
        let body = line.trim_end_matches(['\r', '\n']);
        if !found && ENTRY.captures(body).is_some_and(|m| premise.is_at(&m)) {
            found = true;
            out += new_line;
            out += if body.len() == line.len() { "\n" } else { &line[body.len()..] };
        } else {
            out += line;
        }
    }
    if !found {
        return Err(SvpError::Permanent(format!("premise {} is no longer in {}", quoted(&premise.title), path.display())));
    }
    Ok(std::fs::write(path, out)?)
}

/// Give a hand-written premise its slug (unused in the database and in `taken`; written back into the file) and return it.
pub fn assign_slug(ctx: &Context, path: &Path, premise: &mut Premise, taken: &HashSet<String>) -> Result<String> {
    if let Some(slug) = &premise.slug {
        return Ok(slug.clone());
    }
    let slug = stages::free_slug(ctx, &stages::slugify(&premise.title), taken)?;
    let mark = if premise.marked { 'x' } else { ' ' };
    rewrite_line(path, premise, &format!("- [{mark}] **{}** `{slug}`", premise.title))?;
    premise.slug = Some(slug.clone());
    Ok(slug)
}

/// Tag the premise `— made → <where>` so later runs skip it.
pub fn mark_made(path: &Path, premise: &Premise, place: &str) -> Result<()> {
    let slug = premise.slug.as_deref().unwrap_or_default();
    rewrite_line(path, premise, &format!("- [x] **{}** `{slug}` {MADE_MARK} → {place}", premise.title))
}
