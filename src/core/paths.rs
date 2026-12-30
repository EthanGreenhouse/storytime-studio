//! Filesystem layout, always derived from a root directory.

use std::path::{Path, PathBuf};
use std::sync::OnceLock;

/// Env var naming another data root (relative paths are from the repo root).
pub const INSTANCE_ENV: &str = "SVP_HOME";
/// Env var naming the repository, when the binary runs from outside it.
pub const REPO_ENV: &str = "SVP_REPO";

fn is_repo(dir: &Path) -> bool {
    dir.join("blender/scene_builder.py").is_file() && dir.join("renderer/package.json").is_file()
}

/// Repository root (the Blender library, renderer and assets): `$SVP_REPO`, else the checkout holding the running
/// binary, else the one holding the current folder, else the one this was built from.
pub fn repo_root() -> &'static Path {
    static ROOT: OnceLock<PathBuf> = OnceLock::new();
    ROOT.get_or_init(|| {
        if let Some(p) = std::env::var_os(REPO_ENV).filter(|p| !p.is_empty()) {
            return resolve(Path::new(&p));
        }
        let starts = [std::env::current_exe().ok(), std::env::current_dir().ok()];
        starts
            .iter()
            .flatten()
            .flat_map(|p| p.ancestors())
            .find(|d| is_repo(d))
            .map_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")), Path::to_path_buf)
    })
}

/// The data root: `arg` (a `--root` flag), else `$SVP_HOME`, else the repository.
pub fn default_root(arg: Option<&str>) -> PathBuf {
    let raw = match arg {
        Some(a) if !a.is_empty() => a.to_string(),
        _ => std::env::var(INSTANCE_ENV).unwrap_or_default(),
    };
    let raw = raw.trim();
    if raw.is_empty() { repo_root().to_path_buf() } else { repo_root().join(raw) }
}

/// Absolute path with links resolved, whether or not it exists. Never a `\\?\` path on Windows (Blender, Node and FFmpeg
/// do not all accept those).
pub fn resolve(path: &Path) -> PathBuf {
    let abs = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
    if let Ok(p) = dunce::canonicalize(&abs) {
        return p;
    }
    match (abs.parent(), abs.file_name()) {
        (Some(parent), Some(name)) => resolve(parent).join(name),
        _ => abs,
    }
}

/// Resolved path as text, for files other tools read.
pub fn resolved_str(path: &Path) -> String {
    resolve(path).to_string_lossy().into_owned()
}

/// Forward slashes on every platform.
pub fn posix(path: &Path) -> String {
    let s = path.to_string_lossy();
    if cfg!(windows) { s.replace('\\', "/") } else { s.into_owned() }
}

/// A text file of the repository (a prompt, the pronunciations), so edits work without a rebuild; the copy built into
/// the binary when the file is missing.
pub fn repo_text(rel: &str, built_in: &str) -> String {
    std::fs::read_to_string(repo_root().join(rel)).unwrap_or_else(|_| built_in.to_string())
}

/// All well-known locations under a data root (README: Layout).
#[derive(Debug, Clone)]
pub struct Paths {
    root: PathBuf,
}

impl Paths {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self { root: root.into() }
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub fn data(&self) -> PathBuf {
        self.root.join("data")
    }

    pub fn items(&self) -> PathBuf {
        self.data().join("items")
    }

    pub fn logs(&self) -> PathBuf {
        self.data().join("logs")
    }

    pub fn config(&self) -> PathBuf {
        self.root.join("config")
    }

    pub fn db_path(&self) -> PathBuf {
        self.data().join("svp.db")
    }

    /// Directory for one item's artifacts; created on demand.
    pub fn item_dir(&self, item_id: &str) -> std::io::Result<PathBuf> {
        let path = self.items().join(item_id);
        std::fs::create_dir_all(&path)?;
        Ok(path)
    }
}
