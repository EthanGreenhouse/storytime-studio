//! Error types shared by every stage.

use std::fmt;

pub type Result<T> = std::result::Result<T, SvpError>;

#[derive(Debug, Clone, PartialEq)]
pub enum SvpError {
    /// The item cannot proceed (corrupt media, a broken file, a missing tool).
    Permanent(String),
    /// The item has no draft.json yet: Claude Code has to write the script first (`svp brief`).
    NeedsScript(String),
    /// draft.json exists but breaks the format rules; the list says what to fix.
    DraftProblems(Vec<String>),
    /// Transient failure (a tool timed out). Running the command again may work.
    Retryable(String),
    /// Another process held the GPU lock for longer than the wait allowed (retryable).
    GpuBusy(String),
    /// The item is missing or in the wrong status for this move.
    InvalidTransition(String),
    /// A render / verification failure. `signature` identifies "the same error" across attempts.
    Render { signature: String, detail: String },
    /// Anything else (disk, database).
    Other(String),
}

impl SvpError {
    pub fn permanent(msg: impl Into<String>) -> Self {
        Self::Permanent(msg.into())
    }

    pub fn retryable(msg: impl Into<String>) -> Self {
        Self::Retryable(msg.into())
    }

    pub fn render(signature: impl Into<String>, detail: impl Into<String>) -> Self {
        Self::Render { signature: signature.into(), detail: detail.into() }
    }

    /// Running the same command again cannot help until something is fixed.
    pub fn is_permanent(&self) -> bool {
        matches!(self, Self::Permanent(_) | Self::NeedsScript(_) | Self::DraftProblems(_))
    }

    pub fn is_retryable(&self) -> bool {
        matches!(self, Self::Retryable(_) | Self::GpuBusy(_))
    }

    /// The name shown in front of the message when `svp make` reports a failure.
    pub fn kind(&self) -> &'static str {
        match self {
            Self::Permanent(_) => "PermanentError",
            Self::NeedsScript(_) => "NeedsScript",
            Self::DraftProblems(_) => "DraftProblems",
            Self::Retryable(_) => "RetryableError",
            Self::GpuBusy(_) => "GpuBusy",
            Self::InvalidTransition(_) => "InvalidTransition",
            Self::Render { .. } => "RenderFailure",
            Self::Other(_) => "Error",
        }
    }
}

impl fmt::Display for SvpError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::DraftProblems(problems) => {
                write!(f, "draft.json needs fixes:")?;
                problems.iter().try_for_each(|p| write!(f, "\n  - {p}"))
            }
            Self::Render { detail, .. } => f.write_str(detail),
            Self::Permanent(m)
            | Self::NeedsScript(m)
            | Self::Retryable(m)
            | Self::GpuBusy(m)
            | Self::InvalidTransition(m)
            | Self::Other(m) => f.write_str(m),
        }
    }
}

impl std::error::Error for SvpError {}

impl From<std::io::Error> for SvpError {
    fn from(e: std::io::Error) -> Self {
        Self::Other(e.to_string())
    }
}

impl From<rusqlite::Error> for SvpError {
    fn from(e: rusqlite::Error) -> Self {
        Self::Other(format!("database: {e}"))
    }
}
