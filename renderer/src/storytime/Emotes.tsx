import React from "react";
import { ARCS, FACE, HEADER_BOTTOM, arcPoint, blahBox } from "./motion";
import type { SpecEmote } from "./types";

/**
 * D28 emote sprites: little 2D stickers drawn as SVG around a character's head, looping for the whole shot. Soft
 * shapes with a white outline and a soft shadow (readable on any set), sized from the head radius R, kept clear of the
 * face (they sit above, beside and just outside the head circle; only tears touch the cheeks).
 *
 * Everything is a pure function of `t` (seconds since the shot started), so renders are deterministic.
 */

const W = 1080;
const H = 1920;
const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
const frac = (x: number) => x - Math.floor(x);
const easeOut = (p: number) => 1 - Math.pow(1 - clamp01(p), 3);
/** Overshooting pop-in: 0 -> ~1.12 -> 1 over p in 0..1. */
const pop = (p: number) => {
  const q = clamp01(p);
  return q >= 1 ? 1 : 1 + 2.2 * Math.pow(q - 1, 3) + 1.2 * Math.pow(q - 1, 2);
};
/** 0 -> 1 -> 0 hump: fade in over `a`, hold, fade out over `b` (fractions of the period). */
const hump = (p: number, a = 0.2, b = 0.35) => Math.min(clamp01(p / a), clamp01((1 - p) / b));

const OUT = "#ffffff";
const SHADOW = "drop-shadow(0 5px 3px rgba(20,20,40,0.28))";

type Ctx = { t: number; cx: number; cy: number; R: number; seed: number };

const HEART = "M0 0.85 C-1.3 -0.05 -0.95 -1 -0.45 -0.95 C-0.2 -0.92 -0.05 -0.75 0 -0.55 C0.05 -0.75 0.2 -0.92 0.45 -0.95 C0.95 -1 1.3 -0.05 0 0.85Z";
const STAR = "M0 -1 C0.1 -0.35 0.35 -0.1 1 0 C0.35 0.1 0.1 0.35 0 1 C-0.1 0.35 -0.35 0.1 -1 0 C-0.35 -0.1 -0.1 -0.35 0 -1Z";
const DROP = "M0 -1 C0.15 -0.6 0.75 0.05 0.75 0.4 A0.75 0.75 0 0 1 -0.75 0.4 C-0.75 0.05 -0.15 -0.6 0 -1Z";

/** A shape drawn at (x, y) with size s px (the path is in a unit box), white outline of `ow` unit-stroke. */
const Shape: React.FC<{ d: string; x: number; y: number; s: number; fill: string; rot?: number; opacity?: number; stroke?: string; ow?: number }> = ({ d, x, y, s, fill, rot = 0, opacity = 1, stroke = OUT, ow = 0.28 }) => (
  <path d={d} transform={`translate(${x} ${y}) rotate(${rot}) scale(${s})`} fill={fill} stroke={stroke} strokeWidth={ow} strokeLinejoin="round" opacity={opacity} paintOrder="stroke fill" />
);

/** Heavy glyph with a coloured outline pass under a white outline pass, centred on (x, y). */
const Glyph: React.FC<{ ch: string; x: number; y: number; size: number; fill: string; ink: string; rot?: number; opacity?: number; scale?: number }> = ({ ch, x, y, size, fill, ink, rot = 0, opacity = 1, scale = 1 }) => (
  <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${scale})`} opacity={opacity}>
    <text textAnchor="middle" dominantBaseline="central" fontFamily="Montserrat" fontWeight={900} fontSize={size} fill={OUT} stroke={OUT} strokeWidth={size * 0.3} strokeLinejoin="round">{ch}</text>
    <text textAnchor="middle" dominantBaseline="central" fontFamily="Montserrat" fontWeight={900} fontSize={size} fill={fill} stroke={ink} strokeWidth={size * 0.06} strokeLinejoin="round" paintOrder="stroke fill">{ch}</text>
  </g>
);

// -- the sprites --------------------------------------------------------------------------------------------------
// Positions come from motion.ts ARCS (angle + distance in head radii around the head centre); sizes are fractions of R.

const arcAt = (kind: string, i: number, p: number, c: Ctx): [number, number] => {
  const [ox, oy] = arcPoint(ARCS[kind][i], p);
  return [c.cx + ox * c.R, Math.max(c.cy + oy * c.R, HEADER_BOTTOM + 0.2 * c.R)];
};

/** Pink hearts rising over the upper-outer part of the head (hair / temple), fading in and out. */
const Hearts: React.FC<Ctx> = (c) => (
  <>
    {[0, 1, 2].map((i) => {
      const p = frac((c.t + c.seed) / 2.4 + i / 3);
      const [x, y] = arcAt("hearts", i, p, c);
      const s = c.R * (0.14 + 0.03 * (i % 2)) * pop(p * 5);
      return <Shape key={i} d={HEART} x={x} y={y} s={s} fill={i === 1 ? "#ff8fb8" : "#ff5f9e"} rot={Math.sin(p * 5 + i) * 14} opacity={hump(p, 0.15, 0.4)} />;
    })}
  </>
);

/** "blah" bubbles popping in and out above the head top, alternating left and right. */
const Blah: React.FC<Ctx> = ({ t, cx, cy, R, seed }) => {
  const period = 1.7;
  const tt = t + seed;
  const slot = Math.floor(tt / (period / 2));
  const p = frac(tt / (period / 2));
  const left = slot % 2 === 0;
  const out = clamp01((1 - p) / 0.18);
  const sc = pop(p * 3.2) * (0.55 + 0.45 * out);
  const b = blahBox(cx, cy, R, left);
  const { w, h } = b;
  const dir = left ? 1 : -1;
  const rad = h / 2;
  return (
    <g transform={`translate(${b.x} ${b.y}) scale(${sc}) rotate(${left ? -4 : 4})`} opacity={out}>
      <path d={`M${-w / 2 + rad} ${-h / 2} H${w / 2 - rad} A${rad} ${rad} 0 0 1 ${w / 2 - rad} ${h / 2} H${dir * w * 0.2} L${dir * w * 0.3} ${h * 0.95} L${dir * w * 0.1} ${h / 2} H${-w / 2 + rad} A${rad} ${rad} 0 0 1 ${-w / 2 + rad} ${-h / 2}Z`} fill="#fff" stroke="#fff" strokeWidth={h * 0.14} strokeLinejoin="round" />
      <text textAnchor="middle" dominantBaseline="central" y={h * 0.03} fontFamily="Montserrat" fontWeight={900} fontSize={h * 0.5} fill="#3a3550">BLAH</text>
    </g>
  );
};

/** Four-point sparkles twinkling on the hair and rim. */
const Sparkles: React.FC<Ctx> = (c) => {
  const specs = [{ s: 0.19, ph: 0 }, { s: 0.15, ph: 0.35 }, { s: 0.14, ph: 0.62 }, { s: 0.12, ph: 0.8 }];
  return (
    <>
      {specs.map((sp, i) => {
        const p = frac((c.t + c.seed) / 1.5 + sp.ph);
        const k = Math.sin(p * Math.PI);
        const [x, y] = arcAt("sparkles", i, 0, c);
        return <Shape key={i} d={STAR} x={x} y={y} s={c.R * sp.s * (0.25 + 0.95 * k)} fill="#fff6c8" stroke="#ffcf3f" ow={0.22} rot={p * 50} opacity={Math.min(1, k * 2.2)} />;
      })}
    </>
  );
};

/** "z z z" drifting up and out from the upper right of the head, growing. */
const Zzz: React.FC<Ctx> = (c) => (
  <>
    {[0, 1, 2].map((i) => {
      const p = frac((c.t + c.seed) / 3 + i / 3);
      const [x, y] = arcAt("zzz", 0, p, c);
      return <Glyph key={i} ch="z" x={x + Math.sin(p * 7 + i) * c.R * 0.05} y={y} size={c.R * (0.4 + 0.2 * p)} fill="#dff0ff" ink="#4a6aa8" rot={-8 + 10 * p} opacity={hump(p, 0.18, 0.35)} />;
    })}
  </>
);

/** Two blue tear streams from under the eyes, running down the cheeks (the one sprite that sits on the face). */
const Tears: React.FC<Ctx> = ({ t, cx, cy, R, seed }) => (
  <>
    {[-1, 1].map((side) =>
      [0, 1, 2].map((i) => {
        const p = frac((t + seed) / 0.95 + i / 3 + (side > 0 ? 0.17 : 0));
        const x = cx + side * R * (0.46 + 0.1 * p);
        const y = cy + R * (0.14 + 0.85 * p * p);
        return <Shape key={`${side}${i}`} d={DROP} x={x} y={y} s={R * (0.12 + 0.04 * p)} fill="#6fc2ff" stroke="#e8f6ff" ow={0.22} opacity={hump(p, 0.12, 0.3) * 0.95} />;
      }),
    )}
  </>
);

/** A sweat drop sliding down the rim at the right temple, with a small flick. */
const Sweat: React.FC<Ctx> = (c) => {
  const p = frac((c.t + c.seed) / 1.9);
  const [x, y] = arcAt("sweat", 0, easeOut(p), c);
  const [fx, fy] = arcPoint({ a0: -52, a1: -52, d0: 1.12, d1: 1.12, half: 0 }, 0);
  return (
    <>
      <Shape d={DROP} x={x} y={y} s={c.R * (0.14 + 0.03 * Math.sin(p * Math.PI))} fill="#7fd0ff" stroke="#fff" ow={0.2} opacity={hump(p, 0.12, 0.3)} />
      <Shape d={DROP} x={c.cx + fx * c.R} y={c.cy + fy * c.R - c.R * 0.08 * p} s={c.R * 0.08} fill="#a6dcff" stroke="#fff" ow={0.2} opacity={hump(frac(p + 0.4), 0.2, 0.4) * 0.8} rot={25} />
    </>
  );
};

/** The red anger mark at the temple, pulsing. */
const Anger: React.FC<Ctx> = (c) => {
  const tt = c.t + c.seed;
  const k = 1 + 0.18 * Math.sin(tt * 9) * Math.sin(tt * 2.1) ** 2 + 0.06 * Math.sin(tt * 9);
  const s = c.R * 0.22 * k;
  const [x, y] = arcAt("anger", 0, 0, c);
  const leaf = "M0.22 -0.22 C0.95 -0.22 0.95 -0.95 0.95 -0.95 C0.22 -0.95 0.22 -0.22 0.22 -0.22Z";
  return (
    <g transform={`translate(${x} ${y})`}>
      {[0, 90, 180, 270].map((r) => (
        <path key={r} d={leaf} transform={`rotate(${r}) scale(${s})`} fill="#ff3b3b" stroke="#fff" strokeWidth={0.2} strokeLinejoin="round" paintOrder="stroke fill" />
      ))}
    </g>
  );
};

/** A "?" bobbing over the head top. */
const Question: React.FC<Ctx> = (c) => {
  const tt = c.t + c.seed;
  const [x, y] = arcAt("question", 0, 0, c);
  return <Glyph ch="?" x={x + Math.sin(tt * 1.6) * c.R * 0.05} y={y + Math.sin(tt * 3.2) * c.R * 0.07} size={c.R * 0.62} fill="#ffd23f" ink="#a8670a" rot={Math.sin(tt * 1.6) * 9 + 6} scale={Math.min(1, pop(tt * 4))} />;
};

/** A "!" popping in over the head top, then jittering, popping again every ~1.6 s. */
const Exclaim: React.FC<Ctx> = (c) => {
  const p = frac((c.t + c.seed) / 1.6);
  const s = pop(p * 5) * (1 + 0.05 * Math.sin(p * 40) * clamp01((0.6 - p) * 3));
  const [x, y] = arcAt("exclaim", 0, 0, c);
  return <Glyph ch="!" x={x} y={y} size={c.R * 0.68} fill="#ff4545" ink="#9c1212" rot={Math.sin(p * 30) * 4 * clamp01((0.5 - p) * 4)} scale={s} />;
};

/** White puffs rising from both sides of the top of the head, growing and fading. */
const Steam: React.FC<Ctx> = (c) => (
  <>
    {[0, 1].map((side) =>
      [0, 1].map((i) => {
        const p = frac((c.t + c.seed) / 1.3 + i / 2 + (side ? 0.25 : 0));
        const [x, y] = arcAt("steam", side, p, c);
        const r = c.R * (0.09 + 0.1 * p);
        const sd = side ? -1 : 1;
        return (
          <g key={`${side}${i}`} opacity={hump(p, 0.15, 0.55) * 0.95}>
            <circle cx={x} cy={y} r={r} fill="#fff" />
            <circle cx={x + sd * r * 0.75} cy={y + r * 0.35} r={r * 0.7} fill="#fff" />
            <circle cx={x - sd * r * 0.4} cy={y + r * 0.7} r={r * 0.62} fill="#fff" />
          </g>
        );
      }),
    )}
  </>
);

const NOTE_HEAD = "M-0.55 0.1 a0.55 0.4 -25 1 0 1.1 0 a0.55 0.4 -25 1 0 -1.1 0Z";
const NOTE_STEM = "M0.42 -0.05 L0.42 -1.55 C0.7 -1.3 1.1 -1.2 1.1 -0.6 C0.95 -0.95 0.7 -1.0 0.42 -1.0Z";
/** Music notes drifting up from the upper sides of the head. */
const Music: React.FC<Ctx> = (c) => (
  <>
    {[0, 1, 2].map((i) => {
      const side = i === 1 ? 1 : 0;
      const p = frac((c.t + c.seed) / 2.4 + i / 3);
      const [x, y] = arcAt("music", side, p, c);
      const col = ["#ff6fa5", "#5fa8ff", "#9b7bff"][i];
      return (
        <g key={i} transform={`translate(${x} ${y}) rotate(${Math.sin(p * 6 + i) * 14}) scale(${c.R * 0.15 * pop(p * 5)})`} opacity={hump(p, 0.15, 0.4)}>
          <path d={NOTE_HEAD} fill={col} stroke="#fff" strokeWidth={0.28} strokeLinejoin="round" paintOrder="stroke fill" />
          <path d={NOTE_STEM} fill={col} stroke="#fff" strokeWidth={0.28} strokeLinejoin="round" paintOrder="stroke fill" />
        </g>
      );
    })}
  </>
);

/** Green dollar signs floating up from the upper sides of the head. */
const Money: React.FC<Ctx> = (c) => (
  <>
    {[0, 1, 2].map((i) => {
      const side = i === 1 ? 1 : 0;
      const p = frac((c.t + c.seed) / 2.4 + i / 3);
      const [x, y] = arcAt("money", side, p, c);
      return <Glyph key={i} ch="$" x={x + Math.sin(p * 6 + i * 2) * c.R * 0.04} y={y} size={c.R * (0.4 + 0.04 * (i % 2))} fill="#35d068" ink="#0f6a2d" rot={Math.sin(p * 5 + i) * 12} opacity={hump(p, 0.15, 0.4)} scale={pop(p * 5)} />;
    })}
  </>
);

const SPRITES: Record<string, React.FC<Ctx>> = {
  hearts: Hearts,
  blah: Blah,
  sparkles: Sparkles,
  zzz: Zzz,
  tears: Tears,
  sweat: Sweat,
  anger: Anger,
  question: Question,
  exclaim: Exclaim,
  steam: Steam,
  music: Music,
  money: Money,
};

/** Every emote of a shot in one full-frame SVG (same 1080x1920 space as the shot's images, so it rides the camera move). */
export const EmoteLayer: React.FC<{ emotes: SpecEmote[]; t: number }> = ({ emotes, t }) => {
  if (!emotes.length) return null;
  const fade = clamp01(t / 0.18); // a soft pop-in right after the cut
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} style={{ position: "absolute", inset: 0, filter: SHADOW, overflow: "visible", opacity: fade }}>
      <defs>
        {emotes.map((e, i) => {
          // Safety net: the FACE zone (brows to below the mouth, inner ~65 % of the head) is always cut out of a sprite.
          // Hair, head top and the outer rim are fair game. Tears live on the cheeks, so they are exempt.
          const R = e.r * W;
          const rx = e.kind === "tears" ? 0 : FACE.rx * R;
          const ry = e.kind === "tears" ? 0 : FACE.ry * R;
          return (
            <mask key={i} id={`emote-mask-${i}`} maskUnits="userSpaceOnUse" x={-W} y={-H} width={3 * W} height={3 * H}>
              <rect x={-W} y={-H} width={3 * W} height={3 * H} fill="#fff" />
              <ellipse cx={e.x * W} cy={e.y * H + FACE.dy * R} rx={rx} ry={ry} fill="#000" />
            </mask>
          );
        })}
      </defs>
      {emotes.map((e, i) => {
        const Sprite = SPRITES[e.kind];
        if (!Sprite) return null;
        return (
          <g key={`${e.char}-${i}`} mask={`url(#emote-mask-${i})`}>
            <Sprite t={t} cx={e.x * W} cy={e.y * H} R={e.r * W} seed={i * 0.37} />
          </g>
        );
      })}
    </svg>
  );
};

export const EMOTE_KINDS = Object.keys(SPRITES);
