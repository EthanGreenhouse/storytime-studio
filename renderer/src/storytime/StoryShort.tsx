import React from "react";
import { AbsoluteFill, Easing, Html5Audio, Img, Sequence, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { resolveAsset } from "../assets";
import { EmoteLayer } from "./Emotes";
import { HeadTagLayer } from "./HeadTags";
import { cameraMove, fillPattern, sequenceFrame } from "./motion";
import { OverlayView } from "./Overlays";
import { OutlinedText, fitSize, wrapLines } from "./Text";
import type { SpecCaption, SpecHeader, SpecHook, SpecShot, StorySpec } from "./types";

const HEADER_YELLOW = "#F7C81E";
const HEADER_INK = "#2a1d00";
const out = Easing.out(Easing.cubic);
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

// Vertical layout (1080x1920): header centre ~10%, captions centre ~61.5%.
const HEADER_CY = 195;
const CAPTION_CY = 1180;
// Hook card: by default centred a little above the caption line, clear of the overlay cards (top 1300).
const HOOK_CY = 1110;
const HOOK_WRAP = 16;
const HOOK_LOW = 1290; // the card's lowest edge (overlay cards start at 1300)
const HOOK_HIGH = 140; // its highest edge (below the watermark)
const HOOK_HIGH_UNDER_HEADER = 300; // ... or below the chapter header when shot 0 has one
const HOOK_GAP = 24;
const HOOK_SIZE = 96;
const HOOK_MIN_SIZE = 60;

/** Height of an OutlinedText box of n lines at this size. */
const hookH = (size: number, n: number) => size * 1.08 * n + size * 0.6;

/** Centre y of the hook card (height h) clear of the heads band, or null when there is no clear spot. */
export function hookCy(
  h: number, headsTop?: number | null, headsBottom?: number | null, high = HOOK_HIGH,
): number | null {
  const home = Math.min(HOOK_CY, HOOK_LOW - h / 2);
  if (headsTop == null || headsBottom == null) return home;
  if (home + h / 2 <= headsTop || home - h / 2 >= headsBottom) return home;
  if (headsBottom + HOOK_GAP + h <= HOOK_LOW) return headsBottom + HOOK_GAP + h / 2;
  if (headsTop - HOOK_GAP - h >= high) return headsTop - HOOK_GAP - h / 2;
  return null;
}

/**
 * Lines, size and centre of the hook card. Faces matter more than size: when the full-size card covers the heads,
 * try smaller type and wider lines before falling back to the default spot (torsos and chins).
 */
export function hookLayout(
  text: string, headsTop?: number | null, headsBottom?: number | null, high = HOOK_HIGH,
): { lines: string[]; size: number; cy: number } {
  for (let cap = HOOK_SIZE; cap >= HOOK_MIN_SIZE; cap -= 8) {
    for (const wrap of [HOOK_WRAP, 20, 24]) {
      const lines = wrapLines(text, wrap);
      const size = fitSize(Math.max(...lines.map((l) => l.length)), cap, 960);
      if (size < HOOK_MIN_SIZE) continue;
      const cy = hookCy(hookH(size, lines.length), headsTop, headsBottom, high);
      if (cy != null) return { lines, size, cy };
    }
  }
  const lines = wrapLines(text, HOOK_WRAP);
  const size = fitSize(Math.max(...lines.map((l) => l.length)), HOOK_SIZE, 960);
  return { lines, size, cy: Math.min(HOOK_CY, HOOK_LOW - hookH(size, lines.length) / 2) };
}
// Channel handle: small, top centre, ~4.8% down; the yellow header's glyphs start ~125 px down (rotated, at full
// spring overshoot), so the handle (34 px type, descenders to ~110 px) always clears it.
const WATERMARK_CY = 92;
const WATERMARK_PX = 34;

/**
 * Camera move for one shot: scale/translate/blur plus a white flash level, from the shot-local frame.
 * The default (`none`) is a static cut, like the reference format; the explicit effects are kept subtle.
 */
export function motion(effect: string, frame: number, fps: number, dur: number): { scale: number; tx: number; ty: number; blur: number; flash: number } {
  const p = dur > 1 ? frame / dur : 0;
  let scale = 1;
  let tx = 0;
  let ty = 0;
  let blur = 0;
  let flash = 0;
  switch (effect) {
    case "zoom_in":
      scale = interpolate(frame, [0, fps * 0.35], [1, 1.1], { ...clamp, easing: out }) + 0.02 * p;
      break;
    case "zoom_out":
      scale = interpolate(frame, [0, fps * 0.7], [1.12, 1.0], { ...clamp, easing: out });
      break;
    case "shake": {
      const decay = interpolate(frame, [0, fps * 0.7], [1, 0.1], clamp);
      tx = Math.sin(frame * 2.3) * 12 * decay;
      ty = Math.cos(frame * 3.1) * 10 * decay;
      scale = 1.03;
      break;
    }
    case "flash":
      flash = interpolate(frame, [0, fps * 0.25], [0.85, 0], clamp);
      break;
    case "slow_mo":
      scale = 1 + 0.06 * Easing.inOut(Easing.quad)(p);
      break;
    case "whip": {
      const k = interpolate(frame, [0, fps * 0.2], [1, 0], { ...clamp, easing: out });
      tx = 700 * k;
      blur = 22 * k;
      break;
    }
    default:
      break;
  }
  return { scale, tx, ty, blur, flash };
}

/** The image key to show at absolute frame `f`: a lip-sync / blink segment, else "base" or "alt" (second frame). */
export function imageKeyAt(shot: SpecShot, f: number, fps: number): string {
  for (const s of shot.segments ?? []) {
    if (f >= Math.round(s.start_s * fps) && f < Math.round(s.end_s * fps)) return s.image;
  }
  const second = shot.switch_s !== null && shot.frames.length > 1 && f >= Math.round(shot.switch_s * fps);
  return second ? "alt" : "base";
}

const ShotView: React.FC<{ shot: SpecShot; fps: number; startFrame: number; dur: number }> = ({ shot, fps, startFrame, dur }) => {
  const frame = useCurrentFrame();
  const m = motion(shot.effect, frame, fps, dur);
  const phone = shot.overlay?.kind === "phone_call";
  const key = imageKeyAt(shot, startFrame + frame, fps);
  const t = frame / fps;
  const seq = shot.sequence && shot.sequence_fps && shot.frame_count ? fillPattern(shot.sequence, sequenceFrame(t, shot.sequence_fps, shot.frame_count)) : null;
  // The camera move rides the whole shot layer (picture + emote sprites + head tags); overlays, captions and headers stay outside it.
  const cam = cameraMove(phone ? "none" : shot.move ?? "none", dur > 1 ? frame / (dur - 1) : 0);
  const camTransform = cam.scale !== 1 || cam.tx || cam.ty ? `translate(${cam.tx}px, ${cam.ty}px) scale(${cam.scale})` : undefined;
  // Stills: every image of the shot is mounted (and so preloaded) all the time; the current one is opaque. No flicker.
  const images: [string, string][] = [];
  if (!seq) {
    if (shot.frames[0]) images.push(["base", shot.frames[0]]);
    if (shot.frames[1]) images.push(["alt", shot.frames[1]]);
    for (const [k, v] of Object.entries(shot.variants ?? {})) images.push([k, v]);
  }
  const fill = { position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "cover" } as const;
  return (
    <AbsoluteFill style={{ background: "#000" }}>
      {phone ? null : (
        <AbsoluteFill style={{ transform: m.scale !== 1 || m.tx || m.ty ? `translate(${m.tx}px, ${m.ty}px) scale(${m.scale})` : undefined, filter: m.blur ? `blur(${m.blur}px)` : undefined }}>
          <AbsoluteFill style={{ transform: camTransform }}>
            {seq ? <Img src={resolveAsset(seq)} style={fill} /> : null}
            {images.map(([k, src]) => (
              <Img key={k} src={resolveAsset(src)} style={{ ...fill, opacity: k === key ? 1 : 0 }} />
            ))}
            {shot.emotes?.length ? <EmoteLayer emotes={shot.emotes} t={t} /> : null}
            {shot.tags?.length ? <HeadTagLayer tags={shot.tags} t={t} /> : null}
          </AbsoluteFill>
        </AbsoluteFill>
      )}
      {shot.overlay ? <OverlayView overlay={shot.overlay} frame={frame} fps={fps} duration={dur} /> : null}
      {m.flash > 0 ? <AbsoluteFill style={{ background: "#fff", opacity: m.flash }} /> : null}
    </AbsoluteFill>
  );
};

/** Yellow chapter title at the top. One mount per run of shots with the same header, so it pops in once. */
const HeaderView: React.FC<{ header: SpecHeader }> = ({ header }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sp = spring({ frame, fps, config: { damping: 12, stiffness: 220, mass: 0.6 } });
  const scale = interpolate(sp, [0, 1], [0.55, 1]);
  const opacity = interpolate(frame, [0, 3], [0, 1], clamp);
  const lines = [header.text];
  const size = fitSize(header.text.length, 116, 940);
  return (
    <AbsoluteFill style={{ opacity, transform: `scale(${scale})`, transformOrigin: `50% ${HEADER_CY}px` }}>
      <OutlinedText lines={lines} cy={HEADER_CY} size={size} fill={HEADER_YELLOW} stroke={HEADER_INK} strokeWidth={Math.round(size * 0.14)} rotate={-2} />
    </AbsoluteFill>
  );
};

/** Display form of a caption word: no sentence punctuation (the reference shows none). */
export function captionText(words: { text: string }[]): string {
  return words.map((w) => w.text).join(" ").replace(/[.,;:!?"\u201c\u201d]+(?=\s|$)/g, "").replace(/^["\u201c]+/, "").toUpperCase();
}

/** One word at a time: white heavy caps, solid black outline + soft shadow, ~5.4% of the frame height, centred at ~61%. */
const CaptionView: React.FC<{ cap: SpecCaption }> = ({ cap }) => {
  const frame = useCurrentFrame();
  const text = captionText(cap.words);
  const emphasis = cap.words.some((w) => w.emphasis);
  const size = fitSize(text.length, 104, 960);
  const pop = emphasis ? interpolate(frame, [0, 3], [0.9, 1.1], { ...clamp, easing: out }) : interpolate(frame, [0, 2], [0.93, 1], { ...clamp, easing: out });
  return (
    <AbsoluteFill style={{ transform: `scale(${pop})`, transformOrigin: `50% ${CAPTION_CY}px` }}>
      <OutlinedText lines={[text]} cy={CAPTION_CY} size={size} fill="#fff" stroke="#000" strokeWidth={Math.round(size * 0.13)} />
    </AbsoluteFill>
  );
};

/**
 * The opening line, whole, in the caption style from frame 0: a muted viewer gets the premise before the narrator
 * finishes saying it. Fully drawn on frame 0 (the feed preview); a small settle in, no fade.
 */
export const HookCard: React.FC<{ hook: SpecHook; underHeader?: boolean }> = ({ hook, underHeader }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const high = underHeader ? HOOK_HIGH_UNDER_HEADER : HOOK_HIGH;
  const { lines, size, cy } = hookLayout(captionText([{ text: hook.text }]), hook.heads_top, hook.heads_bottom, high);
  const scale = interpolate(spring({ frame, fps, config: { damping: 14, stiffness: 260, mass: 0.5 } }), [0, 1], [0.94, 1]);
  return (
    <AbsoluteFill style={{ transform: `scale(${scale})`, transformOrigin: `50% ${cy}px` }}>
      <OutlinedText lines={lines} cy={cy} size={size} fill="#fff" stroke="#000" strokeWidth={Math.round(size * 0.14)} />
    </AbsoluteFill>
  );
};

/**
 * The channel handle as a quiet watermark: Montserrat semibold, white at 60% with a tight dark outline so it
 * reads on light and dark walls. Static for the whole video, outside the camera-move layer. Not on the thumbnail.
 */
export const Watermark: React.FC<{ text: string }> = ({ text }) => (
  <div
    style={{
      position: "absolute",
      left: 0,
      width: 1080,
      top: WATERMARK_CY - WATERMARK_PX * 0.75,
      height: WATERMARK_PX * 1.5,
      display: "flex",
      justifyContent: "center",
      alignItems: "center",
      fontFamily: "Montserrat",
      fontWeight: 600,
      fontSize: WATERMARK_PX,
      letterSpacing: 0.5,
      color: "#fff",
      opacity: 0.6,
      // a tight dark outline keeps it readable on white walls and whiteboards (owner, 2026-12-28)
      textShadow: "0 0 2px rgba(0,0,0,0.9), 0 0 4px rgba(0,0,0,0.6), 0 1px 3px rgba(0,0,0,0.6)",
      whiteSpace: "nowrap",
      pointerEvents: "none",
    }}
  >
    {text}
  </div>
);

export const StoryShort: React.FC<StorySpec> = (spec) => {
  const { fps } = useVideoConfig();
  const f = (s: number) => Math.round(s * fps);
  const total = f(spec.duration_s);
  const musicGain = spec.music ? Math.pow(10, spec.music.gain_db / 20) : 0;
  return (
    <AbsoluteFill style={{ background: "#000" }}>
      {spec.shots.map((sh) => {
        const from = f(sh.start_s);
        const dur = Math.max(1, f(sh.end_s) - from);
        return (
          <Sequence key={`s${sh.index}`} from={from} durationInFrames={dur} name={`shot ${sh.index}`}>
            <ShotView shot={sh} fps={fps} startFrame={from} dur={dur} />
          </Sequence>
        );
      })}
      {(spec.headers ?? []).map((h, i) => (
        <Sequence key={`h${i}`} from={f(h.start_s)} durationInFrames={Math.max(1, f(h.end_s) - f(h.start_s))} name={`header ${h.text}`}>
          <HeaderView header={h} />
        </Sequence>
      ))}
      {spec.captions.map((c, i) => (
        <Sequence key={`c${i}`} from={f(c.start_s)} durationInFrames={Math.max(1, f(c.end_s) - f(c.start_s))} name={`caption ${i}`}>
          <CaptionView cap={c} />
        </Sequence>
      ))}
      {spec.hook ? (
        <Sequence from={0} durationInFrames={Math.max(1, f(spec.hook.end_s))} name="hook">
          <HookCard hook={spec.hook} underHeader={(spec.headers ?? []).some((h) => h.start_s < spec.hook!.end_s)} />
        </Sequence>
      ) : null}
      {spec.watermark ? <Watermark text={spec.watermark} /> : null}
      {spec.voice_path ? <Html5Audio src={resolveAsset(spec.voice_path)} /> : null}
      {spec.music ? (
        <Html5Audio
          src={resolveAsset(spec.music.path)}
          loop
          // a pass is a whole number of frames that never outruns the file (else each restart starts a frame late)
          trimAfter={spec.music.loop_s ? Math.max(1, Math.floor(spec.music.loop_s * fps + 1e-6)) : undefined}
          // the fade curve runs on the video's frames, not each pass of the loop: "repeat" (the default) would fade
          // every restart in from silence and never reach the fade-out when the video outlasts the loop
          loopVolumeCurveBehavior="extend"
          volume={(fr) => musicGain * interpolate(fr, [0, fps * 0.6, total - fps * 1.5, total], [0, 1, 1, 0], clamp)}
        />
      ) : null}
      {spec.sfx.map((x, i) => (
        <Sequence key={`x${i}`} from={f(x.at_s)} layout="none" name={`sfx ${x.name}`}>
          <Html5Audio src={resolveAsset(x.path)} volume={Math.pow(10, x.gain_db / 20)} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};

/** 1-frame still: the base frame of the thumbnail shot with the episode title in the yellow header style. */
export const StoryThumb: React.FC<StorySpec> = (spec) => {
  const shot = spec.shots.find((s) => s.index === spec.thumbnail.shot) ?? spec.shots[0];
  const img = shot?.frames[0];
  const title = spec.thumbnail.title;
  const lines = wrapLines(title.toUpperCase(), title.length > 48 ? 18 : 15);
  const longest = Math.max(...lines.map((l) => l.length));
  const size = fitSize(longest, 104, 940);
  return (
    <AbsoluteFill style={{ background: "#000" }}>
      {img ? <Img src={resolveAsset(img)} style={{ width: "100%", height: "100%", objectFit: "cover" }} /> : null}
      <AbsoluteFill style={{ background: "linear-gradient(to bottom, rgba(0,0,0,0.35) 0%, rgba(0,0,0,0) 38%)" }} />
      <OutlinedText lines={lines} cy={HEADER_CY + (lines.length - 1) * size * 0.54} size={size} fill={HEADER_YELLOW} stroke={HEADER_INK} strokeWidth={Math.round(size * 0.14)} rotate={-2} />
    </AbsoluteFill>
  );
};
