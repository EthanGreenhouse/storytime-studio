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
svp make       check the script -> voice -> 3D shots -> video -> QA -> finished/NNN-<slug>.mp4
```

`finished/` holds only what gets uploaded, numbered in the order made (a remake keeps its number):
- `NNN-<slug>.mp4`: the episode, about 40-45 s, posted as is on TikTok, Reels and Shorts.
- `NNN-<slug>.png`: its cover.
- `captions.txt`: every episode's YouTube title and caption in one file, a `=== NNN-<slug> ===` section each.

With `long_cut: true` in `config/settings.yaml` (for TikTok Creator Rewards, which pays only over a minute) episodes
also get bonus beats: `NNN-<slug>.mp4` is the 40-45 s version and `NNN-<slug>-tiktok.mp4` the 61-75 s full cut.

To change a made episode: `svp brief SLUG --note "..."`, then
`svp retry story_SLUG --from discovered --yes`, `svp run story_SLUG` and `svp package story_SLUG`.

Stages per episode (`svp/storytime/stages.py`; the status is in the SQLite DB, the files in `data/items/<id>/`):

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
| `finished/` | finished videos, covers and `captions.txt`, ready to post (not in git) |
| `premises.md`, `data/` | your premise list; working files and the DB (not in git) |
| `svp/cli.py` | the `svp` command |
| `svp/storytime/writer/` | briefs, prompts, story structures, draft checks |
| `svp/storytime/` | stages, `studio.py` (`svp make`), QA, packaging, premises |
| `svp/storytime/blender/`, `assemble/` | 3D shots; voice, timeline and video assembly |
| `svp/audio/`, `svp/core/` | text-to-speech and loudness; config, DB, models, paths |
| `renderer/` | Remotion (TypeScript) video assembly |
| `assets/sfx/` | sound effects |
| `assets/music/storytime/` | the quiet music bed under the voice (generated: `python -m svp.storytime.assemble.music_gen`) |
| `docs/research.md` | what makes shorts work, and tests to run |
| `PLAN.md`, `CLAUDE.md` | where things stand; notes for Claude Code |

## Video design tools

Preview one shot (about 5 s at draft quality):

```powershell
.venv\Scripts\python.exe -m svp.storytime.blender data\items\story_SLUG\episode.json config\storytime_bible.yaml preview --draft --only shot_05_a.png
```

After adding props, hair, outfits or sets, check them for flicker:

```powershell
.venv\Scripts\python.exe -m svp.storytime.blender.audit config\storytime_bible.yaml audit_out
```

## Setup (Windows)

Needs Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js, FFmpeg, Blender 5.3 and an NVIDIA GPU.

```powershell
uv sync
cd renderer; npm ci; cd ..
.venv\Scripts\svp.exe doctor
```

Tests: `.venv\Scripts\python.exe -m pytest -q` (offline, about 30 s).

Remotion is source-available: it is free for individuals and companies of up to 3 people. Check its license before a
major upgrade.
