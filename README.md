# Hollis State storytime studio

Makes short animated storytime episodes (vertical 1080x1920) for TikTok, Instagram Reels and YouTube Shorts.
Everything runs locally and costs nothing per video: Claude Code writes the premises and scripts, Kokoro speaks them,
Blender renders the 3D shots and Remotion assembles the video. Nothing is posted automatically; finished episodes
land in `output/` for posting by hand.

## How an episode gets made

```
svp premises      -> Claude Code appends premise options to premises.md
(you)             -> mark the ones you want [x]
svp brief         -> Claude Code writes each script as draft.json
svp make          -> check script -> voice (Kokoro) -> scenes (Blender) -> video (Remotion) -> QA -> output/
```

Each episode folder in `output/<date>/<slug>/` holds `main.mp4` (Reels/Shorts), `tiktok.mp4` (61-75 s cut),
`cover.png` and `caption.txt`. Details: [contracts/STUDIO.md](contracts/STUDIO.md). Notes for Claude: [CLAUDE.md](CLAUDE.md).

## Layout

| Path | What it is |
|---|---|
| `svp/cli.py` | the `svp` command |
| `svp/storytime/` | the episode pipeline: `writer/` (prompts + script checks), `stages.py`, `assemble/` (voice, timeline, video), `blender/` (3D scenes), `qa.py`, `package.py`, `premises.py`, `studio.py` (`svp make`) |
| `svp/audio/` | text-to-speech, word alignment, loudness |
| `svp/core/` | config, SQLite DB, models, paths, errors, test helpers |
| `renderer/` | Remotion (TypeScript) video assembly |
| `assets/sfx/` | sound effects |
| `instances/storytime/config/` | settings and the series bible (characters, tone, format) |
| `instances/storytime/data/` | the database and per-episode working files (not in git) |
| `contracts/` | the studio contract, motion spec, DB schema |
| `docs/` | research notes |
| `tests/` | offline test suite |
| `PLAN.md` | decision log |

## Setup (Windows)

Needs Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js, FFmpeg, Blender 5.3 and an NVIDIA GPU.

```powershell
uv sync
cd renderer; npm ci; cd ..
.venv\Scripts\svp.exe doctor
```

## Video design tools

Preview one shot without rendering the whole episode (a draft frame takes about 5 s):

```powershell
.venv\Scripts\python.exe -m svp.storytime.blender instances\storytime\data\items\story_SLUG\episode.json instances\storytime\config\storytime_bible.yaml preview --draft --only shot_05_a.png
```

After adding props, hair, outfits or sets, check them for flicker (z-fighting) with
`.venv\Scripts\python.exe -m svp.storytime.blender.audit instances\storytime\config\storytime_bible.yaml audit_out [--only NAME]`.

Run the tests with `.venv\Scripts\python.exe -m pytest -q` (offline, about 30 s).
