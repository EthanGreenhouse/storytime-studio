//! One GPU job at a time on this machine.
//!
//! Kokoro, Blender and Remotion share one 8 GB laptop GPU; two heavy jobs at once (say two `svp` runs) can run out of
//! memory. The lock is a cross-process file lock at `<temp dir>/svp-gpu.lock`.

use std::fs::{File, OpenOptions, TryLockError};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use super::error::{Result, SvpError};

/// Held until dropped.
#[derive(Debug)]
pub struct GpuLock {
    file: File,
}

impl Drop for GpuLock {
    fn drop(&mut self) {
        let _ = self.file.unlock();
    }
}

pub fn lock_path() -> PathBuf {
    std::env::temp_dir().join("svp-gpu.lock")
}

/// Take the machine-wide GPU lock, waiting up to 30 minutes.
pub fn gpu_lock() -> Result<GpuLock> {
    acquire(&lock_path(), Duration::from_secs(1800), Duration::from_secs(2))
}

/// Take the lock at `path`, trying every `poll`; [`SvpError::GpuBusy`] after `timeout`.
pub fn acquire(path: &Path, timeout: Duration, poll: Duration) -> Result<GpuLock> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let file = OpenOptions::new().create(true).read(true).append(true).open(path)?;
    let start = Instant::now();
    loop {
        match file.try_lock() {
            Ok(()) => return Ok(GpuLock { file }),
            Err(TryLockError::WouldBlock) => {}
            Err(TryLockError::Error(e)) => return Err(e.into()),
        }
        if start.elapsed() >= timeout {
            return Err(SvpError::GpuBusy(format!("GPU busy for over {:.0}s ({})", timeout.as_secs_f64(), path.display())));
        }
        std::thread::sleep(poll);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn second_holder_waits_then_gives_up() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("sub/gpu.lock");
        let short = Duration::from_millis(50);
        let held = acquire(&path, short, Duration::from_millis(5)).unwrap();
        let err = acquire(&path, short, Duration::from_millis(5)).unwrap_err();
        assert!(matches!(err, SvpError::GpuBusy(_)) && err.is_retryable());
        drop(held);
        acquire(&path, short, Duration::from_millis(5)).unwrap();
    }
}
