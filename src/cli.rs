//! The `svp` command line: make storytime episodes; posting is manual.
//!
//! No command calls a model: Claude Code does the writing, following the briefs these commands print. The data root is the
//! repository (config/, data/; `$SVP_HOME` or `--root` override it); premises.md and finished/ live in the repository root by
//! default.

use std::collections::HashSet;
use std::io::Write;
use std::path::{Path, PathBuf};

use clap::{Args, Parser, Subcommand};

use crate::audio::speech;
use crate::core::Context;
use crate::core::error::{Result, SvpError};
use crate::core::io::{read_model, to_json_ascii, write_json_atomic};
use crate::core::models::{ItemRow, make_item_id};
use crate::core::num::{first_chars, quoted};
use crate::core::paths::{default_root, repo_root, resolve};
use crate::core::process::{find_media_tool, node_bin};
use crate::core::tools::Tools;
use crate::storytime::assemble::{music_gen, sfx_gen, voice};
use crate::storytime::blender::{audit, preview};
use crate::storytime::models::Episode;
use crate::storytime::package::package_episode;
use crate::storytime::studio::{Outcome, ensure_item, make, needs_script, run_item};
use crate::storytime::writer::episode::{DRAFT_FILE, MAKE_STEP, episode_brief};
use crate::storytime::writer::ideas::Idea;
use crate::storytime::writer::prompts::Request;
use crate::storytime::writer::structures;
use crate::storytime::{premises, stages};

const PIPELINE_ORDER: [&str; 5] = ["discovered", "scripted", "voiced", "assembled", "rendered"];

/// Storytime studio: premises -> episodes in finished/ (posting is manual)
#[derive(Parser)]
#[command(name = "svp", version)]
struct Cli {
    /// data root holding config/ and data/ (default: the repository, or $SVP_HOME)
    #[arg(long)]
    root: Option<String>,
    #[arg(long)]
    verbose: bool,
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Args)]
struct PremisesFile {
    /// default: premises.md in the repository
    #[arg(long)]
    file: Option<PathBuf>,
}

impl PremisesFile {
    fn path(&self) -> PathBuf {
        self.file.clone().unwrap_or_else(|| repo_root().join("premises.md"))
    }
}

#[derive(Args)]
struct OutputDir {
    /// default: finished/ in the repository
    #[arg(long)]
    out: Option<PathBuf>,
}

impl OutputDir {
    fn path(&self) -> PathBuf {
        self.out.clone().unwrap_or_else(|| repo_root().join("finished"))
    }
}

#[derive(Subcommand)]
enum Cmd {
    /// Print the brief for pitching premises into premises.md
    Premises {
        /// how many premises
        #[arg(short, default_value_t = 5)]
        n: i64,
        #[command(flatten)]
        file: PremisesFile,
    },
    /// Print the script brief for [x] premises without a script (or one slug)
    Brief {
        /// one premise or item slug (also a remake of a made episode)
        slug: Option<String>,
        /// what to change, for a remake
        #[arg(long)]
        note: Option<String>,
        #[command(flatten)]
        file: PremisesFile,
    },
    /// Script, voice, render and package every [x] premise not made yet
    Make {
        #[command(flatten)]
        file: PremisesFile,
        #[command(flatten)]
        out: OutputDir,
        /// make only this premise slug
        #[arg(long)]
        only: Option<String>,
    },
    /// (Re)write finished/NNN-<slug>/ for a rendered item
    Package {
        item_id: String,
        #[command(flatten)]
        out: OutputDir,
    },
    /// Run the remaining stages of one item (no packaging)
    Run {
        item_id: String,
        #[arg(long, default_value = "rendered", value_parser = PIPELINE_ORDER[1..].to_vec())]
        until: String,
    },
    /// Items per status and recent errors
    Status,
    /// Show one item and its events
    Item { item_id: String },
    /// Move an item back to an earlier status to redo work (--from)
    Retry {
        item_id: String,
        #[arg(long, value_parser = PIPELINE_ORDER)]
        from: String,
        /// don't ask
        #[arg(long)]
        yes: bool,
    },
    /// Drop an item
    Skip {
        item_id: String,
        #[arg(long, default_value = "skipped by owner")]
        reason: String,
    },
    /// Check the tools
    Doctor,
    /// Render an episode's shot frames with Blender, outside the pipeline
    Preview(preview::Args),
    /// Look for flickering surfaces in the Blender library
    Audit(audit::Args),
    /// Say a sample in every catalog voice, or voice one episode outside the pipeline
    Voice {
        /// folder for the sample of every voice
        #[arg(long, conflicts_with = "episode", required_unless_present = "episode")]
        samples: Option<PathBuf>,
        /// episode.json to voice
        #[arg(long, requires_all = ["bible", "out"])]
        episode: Option<PathBuf>,
        /// series bible yaml (with --episode)
        #[arg(long)]
        bible: Option<PathBuf>,
        /// folder for voice.wav and voice.json (with --episode)
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Rewrite the generated sound effects in assets/sfx/
    SfxGen {
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Rewrite the music bed in assets/music/storytime/
    MusicGen {
        /// .mp3 (needs ffmpeg) or .wav
        #[arg(long)]
        out: Option<PathBuf>,
        /// loop length in chords of 6.67 s
        #[arg(long, default_value_t = 12)]
        chords: usize,
    },
}

/// Entry point; the process exit code (2: something needs fixing before running again; 1: any other failure).
pub fn main() -> i32 {
    match run(Cli::parse()) {
        Ok(true) => 0,
        Ok(false) => 1,
        Err(e) => {
            eprintln!("error: {e}");
            if e.is_permanent() { 2 } else { 1 }
        }
    }
}

/// `false` = finished, but not everything went well.
fn run(cli: Cli) -> Result<bool> {
    let done = |r: Result<()>| r.map(|()| true);
    // these need no data root
    match &cli.cmd {
        Cmd::Preview(args) => return done(preview::run(args)),
        Cmd::Audit(args) => return done(audit::run(args)),
        Cmd::Voice { samples: Some(dir), .. } => return voice::render_samples(dir, &Tools::default()).map(|_| true),
        Cmd::Voice { episode: Some(episode), bible: Some(bible), out: Some(out), .. } => {
            let (episode, bible) = (read_model(episode)?, stages::read_bible(bible)?);
            let track = voice::synthesize(out, &episode, &bible, &Tools::default())?;
            println!("{} lines, {:.1}s -> {}", track.lines.len(), track.duration_s, out.display());
            return Ok(true);
        }
        Cmd::SfxGen { out } => return done(sfx_gen::generate_all(&out.clone().unwrap_or_else(sfx_gen::sfx_dir))),
        Cmd::MusicGen { out, chords } => {
            return done(music_gen::generate(&out.clone().unwrap_or_else(music_gen::default_out), (*chords).max(1)));
        }
        _ => {}
    }
    let ctx = Context::bootstrap(default_root(cli.root.as_deref()), cli.verbose)?;
    let mut print = |line: &str| println!("{line}");
    match cli.cmd {
        Cmd::Premises { n, file } => println!("{}", premises::premise_brief(&ctx, &file.path(), n)?),
        Cmd::Brief { slug, note, file } => brief(&ctx, &file.path(), slug.as_deref(), note.as_deref())?,
        Cmd::Make { file, out, only } => {
            let results = make(&ctx, &file.path(), &out.path(), only.as_deref(), &mut print)?;
            return Ok(results.iter().all(|r| matches!(r.outcome, Outcome::Made(_))));
        }
        Cmd::Package { item_id, out } => {
            let item = need_item(&ctx, &item_id)?;
            let package = package_episode(&ctx, &item.item_id, &out.path())?;
            println!("{}", package.dir.display());
            package.notes.iter().for_each(|note| println!("  note: {note}"));
        }
        Cmd::Run { item_id, until } => {
            run_item(&ctx, &item_id, &until, &mut print)?;
            return Ok(ctx.db.get_item(&item_id)?.is_some_and(|i| i.status == until));
        }
        Cmd::Status => status(&ctx)?,
        Cmd::Item { item_id } => show_item(&ctx, &item_id)?,
        Cmd::Retry { item_id, from, yes } => return retry(&ctx, &item_id, &from, yes),
        Cmd::Skip { item_id, reason } => {
            let item = need_item(&ctx, &item_id)?;
            if item.status == "skipped" {
                return Err(SvpError::Other("item is already skipped".into()));
            }
            ctx.db.transition(&item_id, &item.status, "skipped", &reason, "cli")?;
            println!("{item_id}: {} -> skipped", item.status);
        }
        Cmd::Doctor => return Ok(doctor(&ctx)),
        Cmd::Preview(_) | Cmd::Audit(_) | Cmd::Voice { .. } | Cmd::SfxGen { .. } | Cmd::MusicGen { .. } => {
            unreachable!("handled above")
        }
    }
    Ok(true)
}

fn need_item(ctx: &Context, item_id: &str) -> Result<ItemRow> {
    ctx.db.get_item(item_id)?.ok_or_else(|| SvpError::Other(format!("no such item {}", quoted(item_id))))
}

/// Print the script brief(s); each names the draft.json path Claude Code saves the script to.
fn brief(ctx: &Context, path: &Path, slug: Option<&str>, note: Option<&str>) -> Result<()> {
    let mut all = premises::read(path)?;
    let mut taken: HashSet<String> = all.iter().filter_map(|p| p.slug.clone()).collect();
    let mut item_ids = Vec::new();
    if let Some(slug) = slug {
        let item_id = make_item_id(slug);
        if let Some(premise) = all.iter_mut().find(|p| p.slug.as_deref() == Some(slug)) {
            item_ids.push(ensure_item(ctx, path, premise, &mut taken)?);
        } else if ctx.db.get_item(&item_id)?.is_some() {
            item_ids.push(item_id);
        } else {
            return Err(SvpError::Other(format!("no premise or item with slug {}", quoted(slug))));
        }
    } else {
        let mut todo: Vec<_> = all.iter_mut().filter(|p| p.marked && !p.made).collect();
        if todo.is_empty() {
            println!("nothing to script: no premise in {} is marked [x] and not made yet", path.display());
            return Ok(());
        }
        for premise in &mut todo {
            let item_id = ensure_item(ctx, path, premise, &mut taken)?;
            if needs_script(ctx, &item_id)? {
                item_ids.push(item_id);
            }
        }
        if item_ids.is_empty() {
            println!("nothing to script: every [x] premise in {} not made yet already has a draft.json", path.display());
            return Ok(());
        }
    }
    let bible = stages::load_bible(ctx)?;
    for (n, item_id) in item_ids.iter().enumerate() {
        let dir = ctx.paths.item_dir(item_id)?;
        let episode_path = dir.join("episode.json");
        let previous = if episode_path.is_file() { Some(read_model::<Episode>(&episode_path)?) } else { None };
        let is_remake = ctx.db.get_item(item_id)?.is_some_and(|i| i.status != "discovered");
        let after = if is_remake {
            format!(
                "Then run `svp retry {item_id} --from discovered --yes`, `svp run {item_id}` and `svp package {item_id}`. The \
                 write stage checks the draft first and lists anything to fix."
            )
        } else {
            MAKE_STEP.to_string()
        };
        let mut idea: Idea = read_model(&dir.join("idea.json"))?;
        // one structure per episode, kept once chosen (a remake keeps its episode's structure)
        let keep = match &previous {
            Some(ep) if idea.structure.is_empty() => stages::structure_of(ep),
            _ => &idea.structure,
        };
        let chosen = structures::choose(&stages::recent_structures(ctx, item_id)?, keep).name;
        if idea.structure != chosen {
            idea.structure = chosen.into();
            write_json_atomic(&dir.join("idea.json"), &idea)?;
        }
        let recent = stages::recent_outcomes(ctx, item_id)?;
        let req = Request { previous: previous.as_ref(), note, recent: &recent, long_cut: ctx.settings.storytime.long_cut };
        if n > 0 {
            println!("\n{}\n", "=".repeat(100));
        }
        println!("{}", episode_brief(&bible, &idea, &resolve(&dir.join(DRAFT_FILE)), &after, &req)?);
    }
    Ok(())
}

fn status(ctx: &Context) -> Result<()> {
    let counts = ctx.db.status_counts()?;
    println!("Items by status:");
    counts.iter().for_each(|(status, n)| println!("  {status:<12} {n}"));
    if counts.is_empty() {
        println!("  (none)");
    }
    let errors = ctx.db.recent_errors(5)?;
    println!("Last 5 errors:");
    for e in &errors {
        println!("  {}  {}  [{}] {}", e.ts, e.item_id.as_deref().unwrap_or("-"), e.stage, first_chars(&e.message, 100));
    }
    if errors.is_empty() {
        println!("  (none)");
    }
    Ok(())
}

fn show_item(ctx: &Context, item_id: &str) -> Result<()> {
    println!("{}", to_json_ascii(&need_item(ctx, item_id)?));
    println!("Events:");
    for e in ctx.db.events(item_id)? {
        let change = e.to_status.map(|to| format!("{} -> {to}", e.from_status.as_deref().unwrap_or("-"))).unwrap_or_default();
        println!("  {}", format!("{} [{}] {} {change} {}", e.ts, e.level, e.stage, e.message).trim_end());
    }
    Ok(())
}

fn confirm(prompt: &str) -> bool {
    print!("{prompt} [y/N] ");
    let _ = std::io::stdout().flush();
    let mut answer = String::new();
    let _ = std::io::stdin().read_line(&mut answer);
    matches!(answer.trim().to_lowercase().as_str(), "y" | "yes")
}

fn retry(ctx: &Context, item_id: &str, target: &str, yes: bool) -> Result<bool> {
    let item = need_item(ctx, item_id)?;
    let place = |status: &str| PIPELINE_ORDER.iter().position(|s| *s == status);
    if place(&item.status).is_some_and(|now| place(target) >= Some(now)) {
        return Err(SvpError::Other(format!("{} can only move back to an earlier status", quoted(&item.status))));
    }
    if !yes && !confirm(&format!("Move {item_id} from {} to {target}?", item.status)) {
        println!("aborted");
        return Ok(false);
    }
    ctx.db.transition(item_id, &item.status, target, &format!("manual retry from {}", item.status), "cli")?;
    println!("{item_id}: {} -> {target}", item.status);
    Ok(true)
}

/// `true` when nothing required is missing.
fn doctor(ctx: &Context) -> bool {
    let mut ok = true;
    let mut line = |state: &str, label: &str, detail: &str| {
        ok &= state != "FAIL";
        println!("[{state:4}] {label}{}{detail}", if detail.is_empty() { "" } else { ": " });
    };
    let need = |found: bool| if found { "OK" } else { "FAIL" };
    let tools = [
        ("node", node_bin(&ctx.settings.render)),
        ("ffmpeg", find_media_tool("ffmpeg")),
        ("ffprobe", find_media_tool("ffprobe")),
    ];
    for (label, found) in tools {
        line(need(found.is_ok()), label, &found.unwrap_or_else(|_| "not found".into()));
    }
    line(need(ctx.tools.renderer_dir.join("node_modules").is_dir()), "renderer/node_modules", "");
    let blender = Path::new(&ctx.settings.storytime.blender_exe);
    line(need(blender.is_file()), "blender", &ctx.settings.storytime.blender_exe);
    let library = repo_root().join("blender").join("scene_builder.py");
    line(need(library.is_file()), "blender library", &library.to_string_lossy());
    match speech::python() {
        Ok(python) => {
            line("OK", "python (speech)", &python.to_string_lossy());
            let found = speech::installed_modules(&python, &["kokoro", "faster_whisper"]);
            for (label, found) in ["kokoro", "faster-whisper"].into_iter().zip(found) {
                line(if found { "OK" } else { "WARN" }, label, "");
            }
        }
        Err(e) => line("FAIL", "python (speech)", &e.to_string()),
    }
    ok
}
