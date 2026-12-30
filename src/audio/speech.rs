//! Text-to-speech and speech recognition. Kokoro (PyTorch) and faster-whisper have no Rust version that sounds the same,
//! so they run in one long-lived helper process, `speech/worker.py`; this module talks to it over pipes, one JSON line per
//! request. Tests swap in a fake [`TtsEngine`].

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::{LazyLock, Mutex};

use serde_json::{Value, json};

use super::align::Timed;
use crate::core::error::{Result, SvpError};
use crate::core::logging;
use crate::core::paths::repo_root;
use crate::core::process::env_override;

/// Spoken audio: mono samples, their rate, and the engine's word times when it has them.
pub struct Speech {
    pub samples: Vec<f32>,
    pub sample_rate: u32,
    pub words: Option<Vec<Timed>>,
}

/// Something that speaks text and can time the words of a recording.
pub trait TtsEngine {
    fn synthesize(&mut self, text: &str, voice: &str, speed: f64) -> Result<Speech>;

    /// Word times of a recording, for engines without timings (empty when recognition is unavailable).
    fn recognize(&mut self, wav: &Path) -> Vec<Timed>;
}

/// The Python that has kokoro installed: `$SVP_PYTHON`, else the repository's `.venv` (from `uv sync`).
pub fn python() -> Result<PathBuf> {
    if let Some(p) = env_override("SVP_PYTHON") {
        return Ok(p.into());
    }
    let venv = repo_root().join(".venv").join(if cfg!(windows) { "Scripts/python.exe" } else { "bin/python" });
    if venv.is_file() {
        return Ok(venv);
    }
    Err(SvpError::Permanent(format!("{} not found; run `uv sync`, or set SVP_PYTHON", venv.display())))
}

/// Which of `modules` this Python can import (for `svp doctor`).
pub fn installed_modules(python: &Path, modules: &[&str]) -> Vec<bool> {
    let code = "import sys, importlib.util as u; print(*(int(u.find_spec(m) is not None) for m in sys.argv[1:]))";
    let out = Command::new(python).args(["-c", code]).args(modules).stdin(Stdio::null()).output();
    let text = out.map(|o| String::from_utf8_lossy(&o.stdout).into_owned()).unwrap_or_default();
    let mut found = text.split_whitespace().map(|t| t == "1");
    modules.iter().map(|_| found.next().unwrap_or(false)).collect()
}

struct Pipes {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

impl Drop for Pipes {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// The helper process: started on first use, kept for the whole run so the models load once.
#[derive(Default)]
pub struct Worker {
    pipes: Option<Pipes>,
}

/// The process-wide worker. It ends with this process (its input closes).
pub fn shared_worker() -> &'static Mutex<Worker> {
    static WORKER: LazyLock<Mutex<Worker>> = LazyLock::new(Mutex::default);
    &WORKER
}

impl Worker {
    fn start() -> Result<Pipes> {
        let script = repo_root().join("speech").join("worker.py");
        let mut child = Command::new(python()?)
            .arg(&script)
            .env("PYTHONUTF8", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .map_err(|e| SvpError::Permanent(format!("{} could not be started: {e}", script.display())))?;
        let stdin = child.stdin.take().expect("piped");
        let stdout = BufReader::new(child.stdout.take().expect("piped"));
        Ok(Pipes { child, stdin, stdout })
    }

    fn ask(&mut self, request: &Value) -> Result<Value> {
        let pipes = match &mut self.pipes {
            Some(p) => p,
            none => none.insert(Self::start()?),
        };
        let mut line = String::new();
        let sent = writeln!(pipes.stdin, "{request}").and_then(|()| pipes.stdin.flush());
        let got = sent.and_then(|()| pipes.stdout.read_line(&mut line));
        let reply: Option<Value> = got.ok().filter(|n| *n > 0).and_then(|_| serde_json::from_str(&line).ok());
        let Some(reply) = reply else {
            self.pipes = None; // a broken worker is replaced on the next request
            return Err(SvpError::retryable("voice synthesis failed: the speech worker stopped (see the messages above)"));
        };
        if reply["ok"] == true {
            return Ok(reply);
        }
        let error = reply["error"].as_str().unwrap_or("unknown error").to_string();
        Err(if reply["permanent"] == true {
            SvpError::Permanent(error)
        } else {
            SvpError::Retryable(format!("voice synthesis failed: {error}"))
        })
    }
}

fn word_times(v: &Value) -> Option<Vec<Timed>> {
    let word = |w: &Value| Some((w[0].as_str()?.to_string(), w[1].as_f64()?, w[2].as_f64()?));
    v.as_array().map(|a| a.iter().filter_map(word).collect())
}

impl TtsEngine for Worker {
    fn synthesize(&mut self, text: &str, voice: &str, speed: f64) -> Result<Speech> {
        let tmp = tempfile::Builder::new().prefix("svp_speech_").tempdir()?;
        let out = tmp.path().join("audio.f32");
        let reply = self.ask(&json!({"op": "speak", "text": text, "voice": voice, "speed": speed, "out": out}))?;
        let samples = std::fs::read(&out)?.as_chunks().0.iter().map(|b| f32::from_le_bytes(*b)).collect();
        let sample_rate = reply["sample_rate"].as_u64().unwrap_or(0) as u32;
        Ok(Speech { samples, sample_rate, words: word_times(&reply["words"]) })
    }

    fn recognize(&mut self, wav: &Path) -> Vec<Timed> {
        let heard = self.ask(&json!({"op": "recognize", "wav": wav}));
        heard.map(|r| word_times(&r["words"]).unwrap_or_default()).unwrap_or_else(|e| {
            logging::warning("svp.storytime.voice", &format!("ASR alignment unavailable ({e}); spreading words evenly"));
            Vec::new()
        })
    }
}
