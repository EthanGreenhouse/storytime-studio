# What makes these shorts work (research, December 2026)

Hypotheses to test with each platform's own analytics, not rules. Most web advice is vendor blogs or anecdote; no
study compares story structures by completion rate. Update this file when posting data says otherwise.

## Platform facts (well sourced)

- **YouTube Shorts**:
  - Shorts can run up to 3 minutes ([help](https://support.google.com/youtube/answer/15424877)).
  - The Partner Program needs 1,000 subscribers plus 10M Shorts views in 90 days, or a lower tier
    ([help](https://support.google.com/youtube/answer/72851)).
  - Shorts are shown to a small seed audience first; early swipe-aways stop distribution
    ([SEJ](https://searchenginejournal.com/youtube-explains-how-shorts-algorithm-works/494953)).
- **YouTube "inauthentic content"** ([policy](https://support.google.com/youtube/answer/1311392)):
  - A recurring cast is fine.
  - "Characters put in the same situation over and over again with the same outcome" is not.
  - Vary the structure, the outcome and who wins.
- **Instagram**:
  - The top signals are watch time, likes and **sends**
    ([SMT](https://www.socialmediatoday.com/news/instagram-shares-algorithm-insights-for-2025/738034/)).
  - Reels with another app's watermark lose reach, so upload the clean file
    ([SMT](https://www.socialmediatoday.com/news/instagram-will-now-limit-the-reach-of-re-posts-from-tiktok-within-its-reels/594803)).
- **TikTok Creator Rewards** pays for original videos **over 1 minute**; check TikTok Studio for the current bar
  ([Buffer](https://buffer.com/resources/tiktok-creativity-program/)).
- **AI labels** are required for *realistic* AI content. Whether stylised animation with a synthetic voice needs one is
  unclear, so check the current pages and disclose when unsure.

## Story structures with a track record

| Structure (menu name) | Example channels |
|---|---|
| Promise the ending up front, then "but/therefore" beats (`promise`) | Jenny Hoyos, ~10M views per video, 34 s ([interview](https://creatorscience.com/podcast/jenny-hoyos/)) |
| Cold open on the strange thing, keep escalating (`escalation`) | Zack D. Films, Low Poly Shorts, 35-44 s ([analysis](https://www.reelpantry.com/guides/how-to-make-animated-explainer-videos-like-zack-d-films), small sample) |
| Types of people (`types`) | Auntie Charli, ChiVera (weak source) |
| One conversation between personas (`negotiation`) | Ben Brainard, "The Table" |
| Recurring-cast mini-sitcom (the series itself) | Drew Talbert ([Tubefilter](https://www.tubefilter.com/2023/12/15/youtube-millionaires-drew-talbert/)) |
| Flash-forward, one night, week | no verified examples; inference |
| Serial / two-parter | Reesa Teesa (long parts); microdramas use 60-90 s parts |

Sourced craft notes:

- **Hooks:**
  - Readable with the sound off: "You need to understand it without even listening to it" (Hoyos).
  - Strange image first, no title card.
- **Pacing:** causal beats ("but… so…", not "and then"); a visual change every 2.5-3.5 s (small sample).
- **Endings:** write the last line first and stop right after the payoff. Hoyos cut one second from an ending and
  retention rose from 83% to 88% (one video).
- **Loops:** replays count as Shorts views, but earnings use engaged views; evidence that loops help is vendor-only.

## Retention audit (2026-12-29, 20 finished episodes)

- Fine already: a cut every 1.7-2.9 s, 2.6-3.0 words/s, no pause over 0.6 s, 38-44 s, ends on the last word.
- The leak was the first 3 s, where most swipes happen (sources: a 70 % viewed / under 30 % swiped target, e.g.
  [1of10](https://1of10.com/blog/youtube-shorts-analytics/), [vidIQ](https://vidiq.com/blog/post/youtube-shorts-algorithm/)):
  - half the hooks were the normal setup ("signs up for one free trial"); the weird part came at second 4-8;
  - frame 0 had no text and then one word at a time, so a muted viewer could not get the premise;
  - shot 0 barely moved (static cuts).
- Fixed in prompt sw-14 and the renderer: a cold open (line 0 is the "wait, WHAT?", at most 10 words, varied first
  words), line 0 shown whole as text from frame 0 (kept clear of faces), and a short zoom settle on shot 0.

## Tests to run once posting starts

1. Setup line as full on-screen text in shot 0 vs one-word captions only (swipe-away rate).
2. Structure vs structure (`structure` is in each `episode.json`): swipe-away, % viewed, sends.
3. Length: 40-45 s is the default everywhere (owner preference). Once TikTok Creator Rewards is in reach, test the
   61-75 s long cut there (`long_cut: true`) against the short version (% viewed, swipe-away, and payout).
4. A kicker that names a type of person vs a reaction line (Instagram sends per reach).
5. An occasional looping ending or two-parter.

Judge a variant only after 10 or more posts of it (a rule of thumb; no source gives a number).
