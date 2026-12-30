# Hollis State storytime studio

Makes short animated storytime episodes (vertical 1080x1920) for TikTok, Instagram Reels and YouTube Shorts.
Everything runs locally and costs nothing per video: Claude Code writes the premises and scripts, Kokoro speaks them,
Blender renders the 3D shots and Remotion assembles the video. Nothing is posted automatically.

Voices: with `one_voice: true` in `config/storytime_bible.yaml` the narrator voices every line, storytime style, and
the scripts tag quotes ("Brody says, ..."); with it off each character speaks in their own Kokoro voice.

## How an episode gets made

```
svp premises   Claude Code adds premise options to premises.md
(you)          mark the ones you want [x]
svp brief      Claude Code writes each script to draft.json (each episode gets a story structure)
svp make       check the script -> voice -> 3D shots -> video -> QA -> finished/NNN-<slug>/
```

Each episode gets a numbered folder in `finished/` (`001-...`, `002-...` in the order made; a remake keeps its
number), holding:
- `video.mp4`: the episode, about 40-45 s, posted as is on TikTok, Reels and Shorts.
- `cover.png` and `caption.txt`.

With `long_cut: true` in `config/settings.yaml` (for TikTok Creator Rewards, which pays only over a minute) episodes
also get bonus beats: `main.mp4` is the 40-45 s version and `tiktok.mp4` the 61-75 s full cut.

To change a made episode: `svp brief SLUG --note "..."`, then
`svp retry story_SLUG --from discovered --yes`, `svp run story_SLUG` and `svp package story_SLUG`.

Stages per episode (`src/storytime/stages.rs`; the status is in the SQLite DB, the files in `data/items/<id>/`):

| Stage | Reads | Writes |
|---|---|---|
| write | `draft.json` | `episode.json` |
| voice | `episode.json` | `voice.wav`, `voice.json` |
| scenes | `episode.json`, `voice.json` | `scenes/` (Blender frames) |
| render | everything above | `final.mp4`, `thumb.jpg` |

A failed stage keeps the status, so `svp run` resumes where it stopped.

## Layout

GitHub holds the code, config and docs only. The videos, `premises.md`, the DB and the per-episode working files stay on
this computer (`.gitignore`): they are large, change on every render, and the finished videos are not code.

| Path | What it is |
|---|---|
| `config/` | `settings.yaml` and `storytime_bible.yaml` (cast, tone, format) |
| `finished/` | finished episodes, one folder each, ready to post (not in git) |
| `premises.md`, `data/` | your premise list; working files and the DB (not in git) |
| `src/cli.rs` | the `svp` command (Rust) |
| `src/storytime/writer/`, `prompts/` | briefs, story structures, draft checks; the prompt texts |
| `src/storytime/` | stages, `studio.rs` (`svp make`), QA, packaging, premises |
| `src/storytime/blender/`, `assemble/` | 3D shot jobs and motion; voice, timeline and video assembly |
| `src/audio/`, `src/core/` | loudness, word timing, the speech worker's client; config, DB, models, paths |
| `blender/` | the 3D library: Python that runs inside Blender |
| `speech/` | the speech worker: Python that runs Kokoro and Whisper |
| `renderer/` | Remotion (TypeScript) video assembly |
| `assets/sfx/` | sound effects (all but `whoosh` generated: `svp sfx-gen`) |
| `assets/music/storytime/` | the quiet music bed under the voice (generated: `svp music-gen`) |
| `docs/research.md` | what makes shorts work, and tests to run |
| `PLAN.md`, `CLAUDE.md` | where things stand; notes for Claude Code |

## Video design tools

Preview one shot (about 5 s at draft quality):

```powershell
target\release\svp.exe preview data\items\story_SLUG\episode.json config\storytime_bible.yaml preview --draft --only shot_05_a.png
```

After adding props, hair, outfits or sets, check them for flicker:

```powershell
target\release\svp.exe audit config\storytime_bible.yaml audit_out
```

## Setup (Windows)

Needs [Rust](https://rustup.rs) (1.89 or newer, with the Visual Studio C++ build tools), Python 3.13 with
[uv](https://docs.astral.sh/uv/), Node.js, FFmpeg 7 or newer, Blender 5.3 and an NVIDIA GPU.

```powershell
cargo build --release
uv sync
cd renderer; npm ci; cd ..
target\release\svp.exe doctor
```

`uv sync` is only for the speech worker (`speech/`); set `SVP_PYTHON` to use another Python that has Kokoro. The
`svp` program finds the repository from where it lies (`target\release\`); a copy elsewhere needs `SVP_REPO`.

Tests: `cargo test` (offline, under a minute). `cargo test --test slow -- --ignored` runs real Blender and Remotion.

Remotion is source-available: it is free for individuals and companies of up to 3 people. Check its license before a
major upgrade.
