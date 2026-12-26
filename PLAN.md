# Plan

Where things stand. Older history lives in git (`archive-*` tags, local only).

## Now
- The studio makes episodes locally; the owner posts by hand. Claude Code writes premises and scripts (no API).
- Episodes rotate story structures (`svp/storytime/writer/structures.py`). The owner's reference video sets the
  **look only**, never the script shape.
- Finished episodes in `finished/`: locking-in (episode 1), 8 a.m. lecture, name-dollar, finals-sleep (all week
  structure) and group-chat (the first new-structure episode, `escalation`). The first two predate the two cuts and run
  under 60 s, so their TikTok file is short.

## Owner to-dos
- Cancel the clip-era costs: delete the Hetzner server (and its snapshots and IPs), turn off Anthropic Console
  billing and revoke the key, revoke YouTube / Instagram / TikTok app access, revoke the Twitch keys still in `.env`.
- Create the storytime accounts.
- Optional: a music bed (royalty-free loops in `assets/music/storytime/`), a real git identity for commits.

## Ideas to try next
- Video design fixes seen in the samples:
  - The chat bubble is small for mute viewers.
  - The phone covers the face in closeups.
  - The top-down sleep shot reads poorly.
  - The elapsed-time readout can sit on a held prop.
  - Many-object gags show one object.
  - The professor's bun reads as a hat.
- The tests in `docs/research.md` once posting starts (structure, length, on-screen setup line, kicker style).
- New structures: add one to `structures.py` and it joins the rotation.

## Principles
- Retention first: a hook readable on mute, something new on screen every 2-3 s, end on the biggest laugh.
- Vary structure, outcome and who wins (YouTube's inauthentic-content policy).
- Hard checks only for what breaks a render; everything else is advice.
- No recurring costs without the owner's OK.

## Environment
- Windows 11, Python 3.13 (uv), Node.js, FFmpeg, Blender 5.3, RTX 4070 laptop GPU.
- Smart App Control must stay off (it blocked spaCy/PyAV DLLs and `svp.exe`).
