# Notes for Claude Code

This repo makes animated storytime episodes (series bible: `config/storytime_bible.yaml`). Nothing is posted
automatically and no API is called: you, the Claude Code session, write the premises and the scripts from the briefs
`svp` prints. The briefs are a strong starting point, not a cage: improve on them when you have a reason, and change
the prompts, checks or code when they get in the way of a better video. How it all fits: `README.md`. Where things
stand: `PLAN.md`.

Run the CLI as `.venv/Scripts/svp.exe` (or `uv run svp`), with `PYTHONUTF8=1`.

- **Premises:** `svp premises -n 5` prints the brief. Append a dated section to `premises.md` in the shape it shows;
  leave the boxes unchecked (the owner marks `[x]`).
- **Scripts:** `svp brief` prints one brief per `[x]` premise without a script (`svp brief SLUG` for one). Save one
  JSON object per episode to the `draft.json` path it names.
- **Render:** `svp make` checks the drafts and renders (about 12 minutes per episode; run it in the background).
  Problems block a draft only when they would break the render; everything else is a note.
- **Remake:** `svp brief SLUG --note "..."` → save `draft.json` → `svp retry story_SLUG --from discovered --yes` →
  `svp run story_SLUG` → `svp package story_SLUG`.

Rules:
- Ask the owner before adding any API, key or paid service.
- Keep GitHub current: commit and push to `origin main` as work lands (owner, 2026-12-26). Never commit secrets,
  `data/`, `finished/` or `premises.md`.
- Tests stay offline: `.venv/Scripts/python.exe -m pytest -q`.
- Use they/them for the owner and keep their personal details out of anything sent to an outside service.
