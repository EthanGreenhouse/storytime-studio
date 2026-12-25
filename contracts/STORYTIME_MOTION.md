# Storytime motion (PLAN D28, contract)

Owner, on prototype v3 ("It looks really good"), with a second reference video: "Only thing I would like is small
animations in frames ... you can see the hearts move panning in with small head tilts, etc." Reference frames:
`data/lookdev/reference2/` (`sheet_1fps.jpg`, `motion_0-3s.jpg`, `motion_8-11s.jpg`, `ref2.mp4`).

What the reference does in almost every shot:
1. **Emote sprites** at a character's head: pink hearts rising, "blah blah" bubbles popping in/out, twinkling
   sparkles, z z z, tears, a sweat drop, small white puffs. 2D, cute, loop for the shot.
2. **Slow camera move**: a gentle push-in (sometimes a drift) over the shot, ~4-8 %.
3. **Character motion**: breathing/sway, small head tilts and turns, head bobs while talking, occasional gestures.

## Split

- **Blender** renders each shot as a short animation (`settings.storytime.motion: animated`, default) at
  `storytime.anim_fps` (15): mouths from the word timings, blinks, breathing/sway, head tilts, the shot's
  `ShotCharacter.motion`. The camera stays LOCKED in Blender (camera moves are done in assembly, smooth at 30 fps).
  `motion: stills` keeps the D26 path (frames + variants) unchanged.
- **Assembly (Remotion)** plays each shot's image sequence (frame k at `shot_start + k / sequence_fps`), applies the
  camera move as a smooth transform of the whole shot layer, and draws emote sprites inside that layer at the head
  anchors (so they move with the camera move). Overlays, captions and headers stay OUTSIDE the moving layer.
- **Writer** chooses `emote`, `motion` per character and `move` per shot, sparingly.

## Contract (committed by the orchestrator)

- `catalog.EMOTES`, `catalog.MOTIONS`, `catalog.CAMERA_MOVES` (descriptions are the spec of each item).
- `ShotCharacter.emote` ("none"), `ShotCharacter.motion` ("idle"), `Shot.move` ("auto").
- `SceneManifest.mode` ("stills" | "animated"); `ShotFrames.sequence` (printf pattern relative to the item dir,
  frames numbered from 0), `sequence_fps`, `frame_count`, `anchors` (`HeadAnchor` x, y in 0..1 of the frame,
  r = head radius / frame width, at rest). In animated mode `frames[0]` is still written (= sequence frame 0, used for
  thumbnails) and `variants` may be empty.
- Shot windows: `svp.storytime.assemble.timeline.shot_windows(episode, voice)` is the single source of shot start/end
  times for both Blender (frame_count = ceil((end - start) * anim_fps)) and assembly. Mouth timing:
  `timeline.word_mouth_states`.
- `StorytimeSettings.motion`, `StorytimeSettings.anim_fps`.
- `render_scenes(..., voice: VoiceTrack | None = None)`: animated mode needs the voice track (the `scenes` stage in
  `svp/storytime/stages.py` passes it); with `voice=None` it falls back to stills.
- Sample: `tests/fixtures/storytime/episode_week.json` now carries emotes, motions and moves.

## Budget

An animated ~55 s episode must render in **<= 20 min** on the RTX 4070 laptop at final quality (Blender + Remotion);
stills mode took ~2.5 min. Report real timings.
