//! The outside world a run uses: child processes (Blender, the Remotion renderer), the speech engine, the GPU lock. Tests
//! swap in fakes.

use std::path::PathBuf;
use std::process::Command;
use std::sync::{Mutex, PoisonError};
use std::time::Duration;

use super::error::Result;
use super::gpu_lock::gpu_lock;
use super::paths::repo_root;
use super::process::{self, Finished, RunError};
use crate::audio::speech::{TtsEngine, shared_worker};

pub type Runner = Box<dyn Fn(&mut Command, Duration) -> std::result::Result<Finished, RunError>>;

pub struct Tools {
    /// runs Blender and the renderer
    pub run: Runner,
    /// `None` = the Kokoro worker
    pub engine: Option<Mutex<Box<dyn TtsEngine>>>,
    /// hold the machine-wide GPU lock during heavy work
    pub lock_gpu: bool,
    /// the Remotion project
    pub renderer_dir: PathBuf,
}

impl Default for Tools {
    fn default() -> Self {
        Self { run: Box::new(process::run), engine: None, lock_gpu: true, renderer_dir: repo_root().join("renderer") }
    }
}

impl Tools {
    /// Do heavy work, holding the GPU lock.
    pub fn on_gpu<T>(&self, work: impl FnOnce() -> T) -> Result<T> {
        let _lock = if self.lock_gpu { Some(gpu_lock()?) } else { None };
        Ok(work())
    }

    /// Do something with the speech engine.
    pub fn speak<T>(&self, work: impl FnOnce(&mut dyn TtsEngine) -> T) -> T {
        match &self.engine {
            Some(engine) => work(&mut **engine.lock().unwrap_or_else(PoisonError::into_inner)),
            None => work(&mut *shared_worker().lock().unwrap_or_else(PoisonError::into_inner)),
        }
    }
}
