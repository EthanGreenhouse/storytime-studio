//! Log lines to stderr and to a rotating `data/logs/svp.log` (5 MB, 5 old files kept).

use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

const MAX_BYTES: u64 = 5 * 1024 * 1024;
const BACKUPS: usize = 5;

struct Sink {
    path: PathBuf,
    file: File,
    verbose: bool,
}

static SINK: Mutex<Option<Sink>> = Mutex::new(None);

fn open(path: &Path) -> std::io::Result<File> {
    OpenOptions::new().create(true).append(true).open(path)
}

/// Start logging into `logs_dir`. Without this call nothing is logged (tests stay quiet).
pub fn init(logs_dir: &Path, verbose: bool) -> std::io::Result<()> {
    std::fs::create_dir_all(logs_dir)?;
    let path = logs_dir.join("svp.log");
    let file = open(&path)?;
    *SINK.lock().unwrap_or_else(|e| e.into_inner()) = Some(Sink { path, file, verbose });
    Ok(())
}

impl Sink {
    fn rotate(&mut self) -> std::io::Result<()> {
        let numbered = |n: usize| self.path.with_file_name(format!("svp.log.{n}"));
        let _ = std::fs::remove_file(numbered(BACKUPS));
        for n in (1..BACKUPS).rev() {
            let _ = std::fs::rename(numbered(n), numbered(n + 1));
        }
        let _ = std::fs::rename(&self.path, numbered(1));
        self.file = open(&self.path)?;
        Ok(())
    }

    fn write(&mut self, line: &str) {
        eprint!("{line}");
        if self.file.metadata().is_ok_and(|m| m.len() + line.len() as u64 > MAX_BYTES) {
            let _ = self.rotate();
        }
        let _ = self.file.write_all(line.as_bytes()); // a full disk must not stop a render
    }
}

fn log(level: &str, name: &str, msg: &str) {
    if let Some(sink) = SINK.lock().unwrap_or_else(|e| e.into_inner()).as_mut() {
        if level == "DEBUG" && !sink.verbose {
            return;
        }
        let stamp = chrono::Local::now().format("%Y-%m-%d %H:%M:%S,%3f");
        sink.write(&format!("{stamp} {level:<7} {name}: {msg}\n"));
    }
}

pub fn debug(name: &str, msg: &str) {
    log("DEBUG", name, msg);
}

pub fn info(name: &str, msg: &str) {
    log("INFO", name, msg);
}

pub fn warning(name: &str, msg: &str) {
    log("WARNING", name, msg);
}

pub fn error(name: &str, msg: &str) {
    log("ERROR", name, msg);
}
