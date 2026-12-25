# Studio contract (PLAN D56, D57)

The project only **makes** storytime episodes. Posting is done by hand. There is no Twitch sourcing, no clip analysis or
triage, no Telegram bot, no scheduler or daemon, no posting box, no analytics, and no API call of any kind (D57):
Claude Code writes the premises and scripts from the briefs `svp` prints (see `CLAUDE.md`). This file replaces the clip-era
`INTERFACES.md` and `STORYTIME_PIPELINE.md` (both are in the `archive-before-strip` tag).

## 1. Layout

```
ShortVideos/
  README.md, CLAUDE.md, PLAN.md
  premises.md                 # the owner's premise list: [x] = make it (gitignored)
  output/<YYYY-MM-DD>/<slug>/ # finished episodes (gitignored)
  instances/storytime/        # the data root (svp default; $SVP_HOME or --root override it)
    config/settings.yaml      # the one settings file (tracked; no secrets anywhere)
    config/storytime_bible.yaml   # the series bible: cast, tone, format, avoid list
    data/                     # gitignored: svp.db, items/<item_id>/ (idea.json, draft.json, episode.json, ...), logs/
  contracts/                  # this file, STORYTIME_MOTION.md, db/schema.sql
  docs/                       # research notes
  svp/cli.py                  # `svp`
  svp/core/                   # context, db, config, models, errors, io, paths, gpu lock, test helpers
  svp/audio/                  # Kokoro TTS, whisper alignment fallback, loudness
  svp/render/runner.py        # ffprobe / ffmpeg / node helpers
  svp/storytime/              # studio.py (stages order, `svp make`), stages.py, writer/, assemble/, blender/, qa, premises, package
  renderer/                   # Remotion: StoryShort + StoryThumb (src/storytime/render.mjs)
  assets/sfx/                 # sound effects named in the catalog
  tests/
```

## 2. Flow

1. `svp premises [-n 5]` prints a brief: the pitching rules, the bible, the rules to avoid (already in the file, and
   the last 60 episodes') and the entry shape. Claude Code appends `n` entries under a dated heading in `premises.md`.
2. The owner marks wanted premises `[x]`. They may edit the title, `Rule:`, `Story:` or `Shape:` line, or add their own
   premise (the `` `slug` `` is optional and is filled in on the first brief or make; older entries say `Week:`).
3. `svp brief [SLUG] [--note TEXT]` creates the item for each `[x]` premise without a script and prints its script
   brief: writer rules, bible, catalog, worked example, the request, the `EpisodeDraft` JSON schema and the absolute
   path of `draft.json` in the item folder. Claude Code saves the script there. With a slug of a made episode it is a
   remake brief (the previous script and the note are included).
   Each brief names one **structure** (D59, `svp/storytime/writer/structures.py`): the premise's `Shape:` when it
   names one, else the least recently used. It is saved in `idea.json`, echoed in the draft, kept in `episode.json`,
   and decides the chapter-header rule. The brief also lists recent episodes' last lines so endings vary.
4. `svp make [--only SLUG]`: for each `[x]` premise without a `— made` tag:
   - create or reuse item `story_<slug>`; no `draft.json` yet → reported as "needs a script", skipped
   - run `write → voice → scenes → render` (write validates `draft.json`; problems come back as one list)
   - run `svp.storytime.qa.check`
   - write `output/<date>/<slug>/`
   - tag the line `— made → output/<date>/<slug>/`

   A failed premise is reported and the run goes on. Its item keeps its last finished status, so the next
   `make` resumes it. Fix a bad draft and run `make` again.
5. The owner posts the files by hand.
6. Remake of a made episode: `svp brief <slug> --note "..."` → Claude saves `draft.json` →
   `svp retry story_<slug> --from discovered --yes` → `svp run story_<slug>` → `svp package story_<slug>`.

## 3. Items and stages

An item is one episode: `item_id` = `story_<slug>`, `slug`, `series` (e.g. `hollis_state`), `status`, `last_error`.
Statuses: `discovered → scripted → voiced → assembled → rendered`, plus `skipped` (`svp skip`). `svp retry ITEM --from
STATUS` moves an item back to redo work. The DB holds only `items` and `events` (schema v2; a v1 clip-era database is
upgraded in place on first start).

| stage | from | to | function | writes (item dir) |
|---|---|---|---|---|
| write | discovered | scripted | `svp.storytime.stages:write` | `episode.json` (from `draft.json`) |
| voice | scripted | voiced | `svp.storytime.stages:voice` | `voice.wav`, `voice.json` |
| scenes | voiced | assembled | `svp.storytime.stages:scenes` | `scenes/`, `scenes.json` |
| render | assembled | rendered | `svp.storytime.stages:render` | `final.mp4`, `thumb.jpg`, `story_spec.json` |

Each stage transitions the item itself on success. On failure it raises, and the status stays put.
`svp.storytime.studio.STAGES` lists them in order; `studio.run_item(ctx, item_id, until)` runs them in-process.

## 4. Two cuts

- `Shot.extended: bool`: 1–2 bonus-beat shots per episode.
  - They are inside a chapter that keeps an unmarked shot.
  - They are not among the first 3 or last 2 shots.
  - Together they hold 8–35 words.
  - The writer validates all of this (`draft._cut_problems`).
- `Episode.send_to`: `"Send this to the friend who …"` (`""` for episodes written before D56).
- `final.mp4` is the **full cut**: every shot, 61–75 s (writer target: 160–190 words). It becomes `tiktok.mp4`.
- `main.mp4` is `final.mp4` with the extended shots' windows cut out (`timeline.shot_windows`). The cuts are frame-snapped, with 20 ms audio fades at the seams.
- An old episode with no extended shots: `main.mp4` = the render. `tiktok.mp4` is written only if the render already runs 61–75 s.

## 5. Output folder (`svp.storytime.package.package_episode(ctx, item_id, out_root) -> PackageResult`)

`output/<YYYY-MM-DD>/<slug>/` (date in `settings.timezone`) holds:
- `main.mp4`
- `tiktok.mp4` (when there is one)
- `cover.png` (the rendered thumbnail, 1080×1920)
- `caption.txt`: the caption, a blank line, the send-to line, a blank line, the hashtags

A re-package replaces all four files. `PackageResult(item_id, dir, main_s, tiktok_s, notes)`.

## 6. Context, errors, settings

- `Context(settings, db, paths, log, now)`. Always use `ctx.now()`. There is no model client and no secret (D57).
- Writer (`svp.storytime.writer`): `episode_brief(bible, idea, draft_path, *, previous, note, after)`,
  `episode_from_draft(raw, item_id, bible, *, revision) -> (Episode, notes)`; errors `NeedsScript` and
  `DraftProblems(problems)`, both `PermanentError`. `episode.json` records `model: claude-code`.
- Errors (`svp.core.errors`):
  - `RetryableError`
  - `PermanentError` (the CLI prints it and exits 2)
  - `InvalidTransition`
- Settings sections: `timezone`, `render`, `storytime` (`svp.core.config`).

## 7. Testing

- `pytest`, offline. Use `svp.core.testing.make_context` (the studio settings and bible, temp DB, fixed clock).
- `tests/storytime/stage_fakes.install_fakes` replaces draft validation, Kokoro, Blender and Remotion;
  `give_draft(ctx, item_id)` stands in for Claude Code saving `draft.json`.
- Packaging tests use real ffmpeg on generated media and skip when ffmpeg is missing.
- Nothing in the code or the tests calls a model.
