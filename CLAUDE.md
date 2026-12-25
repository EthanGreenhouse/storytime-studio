# Storytime studio: notes for Claude Code

This repo makes animated storytime episodes (series bible: `instances/storytime/config/storytime_bible.yaml`). Nothing is
posted automatically and **no API is called**: you, the Claude Code session, write the premises and the scripts.
`svp` prints a brief for each; follow it exactly. Contract: `contracts/STUDIO.md`. Running log: `PLAN.md`.

Run the CLI as `.venv/Scripts/svp.exe` (or `uv run svp`), with `PYTHONUTF8=1`.

## New premises
1. `svp premises -n 5` prints the premise brief.
2. Append the new dated section to `premises.md` exactly in the shape the brief shows. Don't touch existing lines and
   leave every box unchecked: the owner marks the ones they want `[x]`.

## Scripts
1. `svp brief` prints one script brief per `[x]` premise that has no script yet (`svp brief SLUG` for one).
2. For each, write the episode and save ONE JSON object matching the brief's EpisodeDraft schema to the `draft.json`
   path the brief names (UTF-8, valid JSON, no comments).
3. `svp make` checks every draft and renders. If it lists problems for a draft, fix that `draft.json` and run
   `svp make` again. Rendering takes a few minutes per episode; run it in the background.

## Remakes
`svp brief SLUG --note "what to change"` → save `draft.json` → `svp retry story_SLUG --from discovered --yes` →
`svp run story_SLUG` → `svp package story_SLUG`.

## Rules
- Never add an API client, API key or paid service without the owner's explicit OK.
- Tests are offline: `.venv/Scripts/python.exe -m pytest -q`.
- Use they/them for the owner. Keep their personal details out of anything sent to an outside service.
