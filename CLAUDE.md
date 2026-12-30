# Notes for Claude Code

This repo makes animated storytime episodes (series bible: `config/storytime_bible.yaml`). Nothing is posted
automatically and no API is called: you, the Claude Code session, write the premises and the scripts from the briefs
`svp` prints. The briefs are a strong starting point, not a cage: improve on them when you have a reason, and change
the prompts, checks or code when they get in the way of a better video. How it all fits: `README.md`. Where things
stand: `PLAN.md`.

Run the CLI as `target/release/svp.exe`; build it with `cargo build --release` after pulling or changing `src/`.
Python is left in two places only: `blender/` (runs inside Blender) and `speech/` (Kokoro and Whisper).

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
- Keep GitHub current as work lands (owner, 2026-12-26), through the workflow below.
- Tests stay offline: `cargo test`.
- Use they/them for the owner and keep their personal details out of anything sent to an outside service.

## Version control
- `main` only holds verified work; never commit to it directly.
- One short-lived branch per change, from an up-to-date `main`: `feat/...`, `fix/...`, `docs/...`, `chore/...`.
- Small commits with an imperative subject (72 characters at most) and a body that says why.
- Before merging:
  - Always: `cargo clippy --all-targets -- -D warnings` and `cargo test`.
  - Python changes: also `uvx pyflakes blender speech`.
  - Renderer changes: also `npx tsc --noEmit` in `renderer/`.
  - Anything visual: also a render or a shot preview, checked by eye.
- Push the branch, then `gh pr create` (what changed and how it was verified), then
  `gh pr merge --squash --delete-branch`, then `git switch main && git pull`.
- Mark milestones with an annotated tag `vX.Y.Z` and push only that tag (`git push origin vX.Y.Z`, never `--tags`):
  the `archive-*` tags hold the old history and stay local.
- Never commit secrets, `data/`, `finished/` or `premises.md`.
