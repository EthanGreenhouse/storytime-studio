//! Everything a stage needs, and how to build it.

use std::path::PathBuf;

use chrono::{DateTime, Utc};

use super::config::{Settings, load_settings};
use super::db::Database;
use super::error::Result;
use super::logging;
use super::paths::Paths;
use super::tools::Tools;

pub type Clock = fn() -> DateTime<Utc>;

pub struct Context {
    pub settings: Settings,
    pub db: Database,
    pub paths: Paths,
    pub now: Clock,
    pub tools: Tools,
}

impl Context {
    /// Load the settings and open (and upgrade) the database under `root`.
    pub fn open(root: impl Into<PathBuf>, now: Clock) -> Result<Self> {
        let paths = Paths::new(root);
        let settings = load_settings(&paths.config())?;
        let db = Database::open(&paths.db_path(), now)?;
        Ok(Self { settings, db, paths, now, tools: Tools::default() })
    }

    /// The real context: also logs to the console and `data/logs/`.
    pub fn bootstrap(root: PathBuf, verbose: bool) -> Result<Self> {
        let ctx = Self::open(root, Utc::now)?;
        logging::init(&ctx.paths.logs(), verbose)?;
        Ok(ctx)
    }
}
