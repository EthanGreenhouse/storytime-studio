//! An episode idea. Claude Code pitches ideas into premises.md (`svp premises` prints the brief).

use serde::Serialize;
use serde_json::Value;

use crate::core::validate::{Errors, Fields, Model};

/// One pitched episode: the world rule, a one-line story, a post title, and the structure ("" = not chosen yet).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Idea {
    pub rule: String,
    pub logline: String,
    pub title: String,
    pub structure: String,
}

impl Model for Idea {
    const NAME: &'static str = "Idea";

    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self> {
        let mut f = Fields::open(value, loc, errors, Self::NAME)?;
        let out = Self {
            rule: f.str("rule"),
            logline: f.str("logline"),
            title: f.str("title"),
            structure: f.str_or("structure", ""),
        };
        f.done(|| out, |_| Ok(()))
    }
}
