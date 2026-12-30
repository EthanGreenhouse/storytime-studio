//! Child processes and media tools: timeouts that ignore sleep, tool lookup, ffprobe, re-encoding.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::Value;

use super::config::RenderSettings;
use super::error::{Result, SvpError};
use super::num::{last_chars, quoted};

pub const STDERR_TAIL_CHARS: usize = 1500;
/// A gap between two looks at the clock longer than this means the computer slept.
const SLEEP_GAP: Duration = Duration::from_secs(20);
const POLL: Duration = Duration::from_millis(50);

/// What a finished (or killed) child process left.
#[derive(Debug)]
pub struct Finished {
    /// exit code; -1 when killed by a signal
    pub code: i32,
    pub stdout: String,
    pub stderr: String,
}

#[derive(Debug)]
pub enum RunError {
    NotFound,
    Start(std::io::Error),
    /// Killed after the timeout, with the output so far.
    Timeout { stdout: String, stderr: String },
}

/// Counts elapsed time the computer was awake.
struct AwakeClock {
    awake: Duration,
    last: Instant,
}

impl AwakeClock {
    fn tick(&mut self, now: Instant) -> Duration {
        let step = now - self.last;
        self.last = now;
        self.awake += if step <= SLEEP_GAP { step } else { POLL };
        self.awake
    }
}

fn collect(mut pipe: impl Read + Send + 'static) -> (Arc<Mutex<Vec<u8>>>, std::thread::JoinHandle<()>) {
    let buf = Arc::new(Mutex::new(Vec::new()));
    let sink = Arc::clone(&buf);
    let handle = std::thread::spawn(move || {
        let mut chunk = [0u8; 16 * 1024];
        while let Ok(n @ 1..) = pipe.read(&mut chunk) {
            sink.lock().unwrap().extend_from_slice(&chunk[..n]);
        }
    });
    (buf, handle)
}

/// Run `cmd` to the end, capturing its output. The timeout counts only time the computer was awake: a laptop that sleeps
/// mid-render does not fail the render on wake-up.
pub fn run(cmd: &mut Command, timeout: Duration) -> std::result::Result<Finished, RunError> {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|e| {
        if e.kind() == std::io::ErrorKind::NotFound { RunError::NotFound } else { RunError::Start(e) }
    })?;
    let (out, out_thread) = collect(child.stdout.take().expect("piped"));
    let (err, err_thread) = collect(child.stderr.take().expect("piped"));
    let text = |b: &Mutex<Vec<u8>>| String::from_utf8_lossy(&b.lock().unwrap()).replace("\r\n", "\n");
    let mut clock = AwakeClock { awake: Duration::ZERO, last: Instant::now() };
    loop {
        if let Some(status) = child.try_wait().map_err(RunError::Start)? {
            let _ = (out_thread.join(), err_thread.join());
            return Ok(Finished { code: status.code().unwrap_or(-1), stdout: text(&out), stderr: text(&err) });
        }
        if clock.tick(Instant::now()) > timeout {
            let _ = child.kill();
            let _ = child.wait();
            std::thread::sleep(POLL); // let the readers drain; a grandchild may keep the pipes open, so don't join
            return Err(RunError::Timeout { stdout: text(&out), stderr: text(&err) });
        }
        std::thread::sleep(POLL);
    }
}

fn run_tool(cmd: &mut Command, what: &str, timeout_s: u64) -> Result<Finished> {
    run(cmd, Duration::from_secs(timeout_s)).map_err(|e| match e {
        RunError::NotFound => SvpError::Permanent(format!("{what} not found: {}", cmd.get_program().to_string_lossy())),
        RunError::Start(e) => SvpError::Other(format!("{what} could not be started: {e}")),
        RunError::Timeout { .. } => SvpError::Other(format!("{what} timed out after {timeout_s}s")),
    })
}

/// The non-empty value of an env var.
pub fn env_override(var: &str) -> Option<String> {
    std::env::var(var).ok().filter(|v| !v.is_empty())
}

fn on_path(name: &str) -> Option<String> {
    which::which(name).ok().map(|p| p.to_string_lossy().into_owned())
}

/// winget installs FFmpeg here without always updating the current shell's PATH.
fn winget_tool(name: &str) -> Option<PathBuf> {
    let packages = PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join("Microsoft/WinGet/Packages");
    let dirs = |d: &Path| -> Vec<PathBuf> {
        let mut v: Vec<_> = std::fs::read_dir(d).into_iter().flatten().flatten().map(|e| e.path()).collect();
        v.sort();
        v
    };
    dirs(&packages)
        .into_iter()
        .filter(|p| p.file_name().is_some_and(|n| n.to_string_lossy().starts_with("Gyan.FFmpeg")))
        .flat_map(|p| dirs(&p))
        .map(|p| p.join("bin").join(format!("{name}.exe")))
        .rfind(|p| p.is_file())
}

/// `ffmpeg` / `ffprobe`: the env override (`SVP_FFMPEG` / `SVP_FFPROBE`), else PATH, else a winget install.
pub fn find_media_tool(name: &str) -> Result<String> {
    let var = format!("SVP_{}", name.to_uppercase());
    env_override(&var)
        .or_else(|| on_path(name))
        .or_else(|| winget_tool(name).map(|p| p.to_string_lossy().into_owned()))
        .ok_or_else(|| SvpError::Permanent(format!("{name} not found; install FFmpeg or set {var}")))
}

pub fn node_bin(settings: &RenderSettings) -> Result<String> {
    if let Some(p) = env_override("SVP_NODE").or_else(|| on_path(&settings.node_bin)) {
        return Ok(p);
    }
    let programs = std::env::var("ProgramFiles").unwrap_or_else(|_| r"C:\Program Files".into());
    let default = Path::new(&programs).join("nodejs").join("node.exe");
    if default.exists() {
        return Ok(default.to_string_lossy().into_owned());
    }
    Err(SvpError::Permanent(format!(
        "node not found (settings.render.node_bin={}); install Node or set SVP_NODE", quoted(&settings.node_bin)
    )))
}

/// Raw `ffprobe` output (format + streams).
pub fn probe_json(path: &Path) -> Result<Value> {
    let mut cmd = Command::new(find_media_tool("ffprobe")?);
    cmd.args(["-v", "error", "-print_format", "json", "-show_format", "-show_streams"]).arg(path);
    let done = run_tool(&mut cmd, "ffprobe", 60)?;
    if done.code != 0 {
        let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
        return Err(SvpError::render("ffprobe", format!("ffprobe failed on {name}: {}", last_chars(done.stderr.trim(), 300))));
    }
    serde_json::from_str(&done.stdout).map_err(|e| SvpError::Other(format!("ffprobe output: {e}")))
}

/// The first stream of a kind ("video", "audio") in [`probe_json`] output.
pub fn stream<'a>(info: &'a Value, kind: &str) -> Option<&'a Value> {
    info["streams"].as_array()?.iter().find(|s| s["codec_type"] == kind)
}

/// A number ffprobe may write as text.
pub fn number(v: &Value) -> Option<f64> {
    v.as_f64().or_else(|| v.as_str()?.parse().ok())
}

/// `30000/1001` as a float; 0 when unknown.
pub fn rate(v: &Value) -> f64 {
    let s = v.as_str().unwrap_or("0/1");
    let (num, den) = s.split_once('/').unwrap_or((s, "1"));
    match (num.parse::<f64>(), den.parse::<f64>()) {
        (Ok(n), Ok(d)) if d != 0.0 => n / d,
        _ => 0.0,
    }
}

/// Container duration, else the video stream's, else 0.
pub fn duration_s(info: &Value, video: &Value) -> f64 {
    let positive = |v: &Value| number(v).filter(|d| *d != 0.0);
    positive(&info["format"]["duration"]).or_else(|| positive(&video["duration"])).unwrap_or(0.0)
}

/// Subset of ffprobe output the checks care about.
#[derive(Debug, Clone, PartialEq)]
pub struct MediaInfo {
    pub duration_s: f64,
    pub width: i64,
    pub height: i64,
    pub fps: f64,
    pub video_codec: String,
    pub audio_codec: Option<String>,
    pub size_bytes: u64,
}

/// Probe a video or image.
pub fn ffprobe(path: &Path) -> Result<MediaInfo> {
    let info = probe_json(path)?;
    let Some(video) = stream(&info, "video") else {
        let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
        return Err(SvpError::render("no-video", format!("{name} has no video stream")));
    };
    Ok(MediaInfo {
        duration_s: duration_s(&info, video),
        width: video["width"].as_i64().unwrap_or(0),
        height: video["height"].as_i64().unwrap_or(0),
        fps: rate(&video["r_frame_rate"]),
        video_codec: video["codec_name"].as_str().unwrap_or("").into(),
        audio_codec: stream(&info, "audio").and_then(|a| a["codec_name"].as_str()).map(Into::into),
        size_bytes: std::fs::metadata(path)?.len(),
    })
}

/// Run ffmpeg quietly with `args`; the error text on failure.
pub fn ffmpeg(args: &[String]) -> Result<std::result::Result<(), String>> {
    let mut cmd = Command::new(find_media_tool("ffmpeg")?);
    cmd.args(["-y", "-v", "error"]).args(args);
    let done = run_tool(&mut cmd, "ffmpeg", 1800)?;
    Ok(if done.code == 0 { Ok(()) } else { Err(last_chars(done.stderr.trim(), STDERR_TAIL_CHARS).to_string()) })
}

/// Full log of an ffmpeg analysis run (no output file).
pub fn ffmpeg_log(args: &[String]) -> Result<Finished> {
    run_tool(Command::new(find_media_tool("ffmpeg")?).args(args), "ffmpeg", 1800)
}

/// Re-encode `src` to `dst` (H.264 High, audio copied) at the given CRF to shrink it.
pub fn reencode(src: &Path, dst: &Path, crf: i64) -> Result<()> {
    let crf = crf.to_string();
    let mut args = vec!["-i".to_string(), src.to_string_lossy().into_owned()];
    args.extend(
        ["-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-crf", &crf, "-preset", "medium", "-c:a", "copy",
         "-movflags", "+faststart"]
        .map(String::from),
    );
    args.push(dst.to_string_lossy().into_owned());
    ffmpeg(&args)?.map_err(|e| SvpError::render("reencode", format!("ffmpeg re-encode failed: {e}")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sleep_does_not_count() {
        let t0 = Instant::now();
        let mut c = AwakeClock { awake: Duration::ZERO, last: t0 };
        assert_eq!(c.tick(t0 + Duration::from_secs(1)), Duration::from_secs(1));
        assert_eq!(c.tick(t0 + Duration::from_secs(3601)), Duration::from_secs(1) + POLL); // an hour asleep
        assert_eq!(c.tick(t0 + Duration::from_secs(3603)), Duration::from_secs(3) + POLL);
    }

    #[test]
    #[cfg(unix)]
    fn run_captures_and_times_out() {
        let sh = |s: &str| {
            let mut c = Command::new("sh");
            c.args(["-c", s]);
            c
        };
        let done = run(&mut sh("echo hi; echo oops >&2; exit 3"), Duration::from_secs(10)).unwrap();
        assert_eq!((done.code, done.stdout.as_str(), done.stderr.as_str()), (3, "hi\n", "oops\n"));
        match run(&mut sh("echo early; sleep 30"), Duration::from_millis(300)) {
            Err(RunError::Timeout { stdout, .. }) => assert_eq!(stdout, "early\n"),
            other => panic!("{other:?}"),
        }
        assert!(matches!(run(&mut Command::new("no-such-tool-xyz"), POLL), Err(RunError::NotFound)));
    }

    #[test]
    fn rates() {
        assert_eq!(rate(&"30/1".into()), 30.0);
        assert_eq!(rate(&"0/0".into()), 0.0);
        assert_eq!(rate(&Value::Null), 0.0);
    }
}
