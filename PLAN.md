# Plan

Where things stand. Older history lives in git (`archive-*` tags, local only).

## Now
- Channel: **Your Roommate** (handle not picked yet). Center of every episode: "you" (Dev), an ordinary, relatable
  student. Brody is your loud roommate and a favourite, not the center; episodes rotate who drives the chaos. The
  in-show college stays Hollis State. Dev's look (2026-12-26): a plain side part and always the same yellow t-shirt,
  no glasses; nobody else on screen wears the cast's colours. Brody's look (the frat letters) is open.
- The studio makes episodes locally; the owner posts by hand. Claude Code writes premises and scripts (no API).
- Episodes rotate story structures (`svp/storytime/writer/structures.py`). The owner's reference video sets the
  **look only**, never the script shape.
- One short version per episode, about 40-45 s, posted everywhere (owner, 2026-12-27: "I like the shorter length a lot
  more"). The TikTok long cut (61-75 s, for Creator Rewards) is off: `long_cut: true` in settings.yaml turns it back on
  once the account nears eligibility (10k followers, 100k views in 30 days).
- Accounts are created (2026-12-27); handles to be recorded. First finished episode in the new look: reply-all president.

## Next up (approved 2026-12-26)
- Render the three written premises: AI detector gives your spot to your laptop, GPA over heads, roommate moves out.
- Remakes, all with the new Dev look and one short version (40-45 s):
  - `sample-group-chat`: keep the script; swap the two beats that make Dev a genius ("Your GPA is now four point oh. /
    It always was." and "You finish in ten minutes.") for ordinary-student beats; re-render.
  - `your-roommate-says-he-is-locking-in-for` (episode 1): keep the script and the week shape; a new kicker instead of
    "You've never been angrier."
  - `sample-name-dollar`: rebuild as `promise` ("By Friday, Brody has $11,000. You have one dollar."); keep the
    Dave/Dev twist; a new kicker instead of "You've never been poorer."
- Scrap `the-8-a-m-lecture-that-keeps-getting-you` (the premise the owner called boring) and `sample-finals-sleep`
  (repeats episode 1's finals-and-no-sleep beat): remove from `finished/` once the owner OKs it; scripts stay in data/.

## Owner to-dos
- Clip-era cleanup (no cost left: the Hetzner server is deleted and Anthropic auto-reload is off, 2026-12-26):
  revoke the old Anthropic API key, the YouTube / Instagram / TikTok app access and the Twitch keys still in `.env`.
- Create the storytime accounts.
- Optional: a music bed (royalty-free loops in `assets/music/storytime/`), a real git identity for commits.

## Ideas to try next
- Video design fixes seen in the samples (the chat bubble and the phone over the face are fixed):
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
