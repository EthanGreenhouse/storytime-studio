//! Core models: the `items` row and the QA report.

use serde::Serialize;

/// Item statuses, in pipeline order, then `skipped`.
pub const ITEM_STATUSES: [&str; 6] = ["discovered", "scripted", "voiced", "assembled", "rendered", "skipped"];
pub const ITEM_PREFIX: &str = "story_";

/// One row of the `items` table (one episode).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ItemRow {
    pub item_id: String,
    pub slug: String,
    pub series: String,
    pub status: String,
    pub last_error: Option<String>,
    pub created_at: Option<String>,
    pub updated_at: Option<String>,
}

impl ItemRow {
    pub fn new(item_id: &str, slug: &str, series: &str) -> Self {
        Self {
            item_id: item_id.into(),
            slug: slug.into(),
            series: series.into(),
            status: "discovered".into(),
            last_error: None,
            created_at: None,
            updated_at: None,
        }
    }
}

/// `story_<slug>`, lowercased, with illegal characters replaced by `-`.
pub fn make_item_id(slug: &str) -> String {
    format!("{ITEM_PREFIX}{slug}")
        .to_lowercase()
        .chars()
        .map(|c| if c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-' { c } else { '-' })
        .collect()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum QaStatus {
    Pass,
    Warn,
    Fail,
}

impl QaStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Pass => "pass",
            Self::Warn => "warn",
            Self::Fail => "fail",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct QaCheck {
    pub name: &'static str,
    pub status: QaStatus,
    pub detail: String,
    pub at_s: Option<Vec<f64>>,
    pub value: Option<f64>,
}

/// `qa.json`
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct QaReport {
    pub schema_version: &'static str,
    pub item_id: String,
    pub created_at: String,
    pub verdict: QaStatus,
    pub checks: Vec<QaCheck>,
    pub contact_sheet_path: Option<String>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn item_ids() {
        assert_eq!(make_item_id("My Ep!"), "story_my-ep-");
        assert_eq!(make_item_id("a_b-9"), "story_a_b-9");
    }
}
