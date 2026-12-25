# Story structures that hold attention: research notes (2026-12-25)

Why this exists: the owner's reference video is a **style** reference (the look), not a script template (PLAN D59).
These notes back the structure menu in `svp/storytime/writer/structures.py`. Gathered by a research agent from public
pages; every claim is marked SOURCED (with a link) or INFERENCE.

**Evidence caveat:** no study compares narrative structures by completion rate. A channel's size shows a format has an
audience, not that the structure caused it. Every "fit" line is inference.

## Structures

| Structure | What it is | Who uses it (SOURCED) | Our menu name |
|---|---|---|---|
| Promise and payoff, "but/therefore" | Hook, a spoken preview of the ending in 3 s or less, causal beats, then stop | Jenny Hoyos, about 10M views per video, 34 s average ([Creator Science](https://creatorscience.com/podcast/jenny-hoyos/)) | `promise` |
| Cold-open premise escalation | Start on the strange thing, keep making it worse | Zack D. Films (8.0M TikTok), Low Poly Shorts (1.1M), visual openers, 35-44 s ([ReelPantry](https://www.reelpantry.com/guides/how-to-make-animated-explainer-videos-like-zack-d-films), small vendor sample) | `escalation` |
| Recurring-cast mini-sitcom | Self-contained one-minute episodes with running characters | Drew Talbert, nearly 3M TikTok and 1M YouTube (Dec 2023), moved from joke lists to story arcs ([Tubefilter](https://www.tubefilter.com/2023/12/15/youtube-millionaires-drew-talbert/)) | the series itself |
| "Types of people" list | Quick variants of one situation | Auntie Charli 5.2M, ChiVera 2.1M (weak source, a third-party directory: [Klint](https://tryklint.ai/influencers/comedy)) | `types` |
| Persona conference | One conversation between personified groups | Ben Brainard's "The Table", 2.9M TikTok, May 2024 ([Wikipedia](https://en.wikipedia.org/wiki/Ben_Brainard)) | `negotiation` |
| Serial with cliffhanger | End on an unresolved reveal | Reesa Teesa (about 50 parts, but about 10-min parts and a true story: [Time](https://time.com/6696963/who-tf-did-i-marry-tiktok-series)); microdramas use 60-90 s episodes | not yet (an occasional two-parter) |
| Flash-forward, then "3 days earlier" | Open on the disaster, explain it | INFERENCE only, no verified channel | `flash_forward` |
| Countdown or one night | Timestamps or a shrinking timer instead of weekdays | INFERENCE only | `one_night` |
| Mostly visual sight gags | Jokes read without dialogue | Alan Chikin Chow, often wordless, 25M+ YouTube subscribers (2023, [Fortune](https://fortune.com/2023/06/30/how-alan-chikin-chow-became-youtube-shorts-1-creator/)) | a writing rule: the picture must carry the joke |

## Hooks (first 1-3 s)

- **Readable on mute.** SOURCED: Hoyos, "You need to understand it without even listening to it"; she also keeps
  wording at a 5th-grade level.
- **Strange image first, no title card.** SOURCED, small sample: all top hooks measured were visual; Zack D. Films'
  better videos cut from the first shot at 1.5 s against 2.0 s (ReelPantry).
- **Suspense, surprise, emotion.** SOURCED (ad guidance): [TikTok ads blog](https://ads.tiktok.com/business/en-US/blog/creative-best-practices-top-performing-ads).
- **The premise, then where it is going.** SOURCED: Hoyos.

## Endings

- **Stop right after the promise pays off.** SOURCED: Hoyos writes the last line first; cutting one second from an
  ending moved retention from 83% to 88% (one video).
- **Twist plus kicker:** common practice, not measured.
- **Loop:** replays count as Shorts views since March 2025, but earnings use "engaged views"
  ([TechCrunch](https://techcrunch.com/2025/03/26/youtube-is-changing-how-youtube-shorts-views-are-counted)).
  Evidence that loops help distribution is vendor-only, and likely weaker at 60-75 s (INFERENCE). Use occasionally.
- **Cliffhanger / Part 2:** has examples, no measured lift.

## Mid-video

- **A visual change every 2.5-3.5 s** (13-22 cuts a minute). SOURCED, small sample (ReelPantry).
- **Causal beats** ("but/therefore", not "and then"). SOURCED: Hoyos.
- **Recurring characters** (Talbert brought one back after viewer comments). SOURCED: Tubefilter.
- Counters, open loops, catchphrases: INFERENCE. A [2025 meta-analysis](https://ideas.repec.org/a/pal/palcom/v12y2025i1d10.1057_s41599-025-05000-w.html)
  found no general memory advantage for unfinished tasks, so don't lean on "Zeigarnik" claims.
- **Instagram:** watch time, likes and sends are its top signals ([Social Media Today](https://www.socialmediatoday.com/news/instagram-shares-algorithm-insights-for-2025/738034/)).

## Variety (YouTube policy, SOURCED)

[YouTube monetization policy](https://support.google.com/youtube/answer/1311392?hl=en):

- **Allowed:** "a series following a set of characters across episodes", and similar formats if "each video has a
  distinct storyline, focus, or concept".
- **Not allowed:** "Videos where characters are put in the same situation over and over again with the same outcome",
  and templated storylines with minimal narrative.
- The policy is judged across the whole channel.
- A July 2026 clarification again targets templated videos
  ([TechCrunch](https://techcrunch.com/2026/07/20/youtube-clarifies-policies-around-ai-slop-and-upsetting-videos/)).

INFERENCE: the same arc and outcome every time (Brody wins, Dev deadpans) is a risk. Vary both the shape and **who
wins**.

## What we did with it (D59)

- Structure menu, rotated least-recently-used, with the week last.
- Writer rules: hook readable on mute with the first shot showing the rule, causal beats, the kicker written first,
  stop on the kicker, vary who wins.
- The brief lists recent episodes so outcomes don't repeat.
- Still to test once posting: shorter cuts (the cited examples run 35-45 s), an occasional loop or two-parter. Tag
  results by `structure` (in episode.json) and compare swipe-away rate, average percentage viewed and sends.
