import React from "react";
import { HEADER_BOTTOM } from "./motion";
import type { SpecTag } from "./types";

/**
 * Head tags: a short label (a GPA, a price, a rank) floating above a character's head for the whole shot, for rules
 * that put a visible number on people. A white pill with heavy dark text, sized from the head radius, popping in after
 * the cut and bobbing gently. It sits in the shot layer, so it rides the camera move with the picture.
 *
 * A pure function of `t` (seconds since the shot started), so renders are deterministic.
 */

const W = 1080;
const H = 1920;
const clamp = (x: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, x));
/** Overshooting pop-in: 0 -> ~1.12 -> 1 over p in 0..1. */
const pop = (p: number) => {
  const q = clamp(p, 0, 1);
  return q >= 1 ? 1 : 1 + 2.2 * Math.pow(q - 1, 3) + 1.2 * Math.pow(q - 1, 2);
};

export const LIFT = 1.55; // pill centre above the head centre, in head radii

/** Where a tag's pill goes: centre x/y, font size, pill width/height (frame px). */
export function tagBox(text: string, cx: number, cy: number, R: number) {
  const size = clamp(R * 0.5, 62, 112);
  const h = size * 1.35;
  const w = Math.max(h * 1.6, text.length * size * 0.68 + size * 0.9);
  const x = clamp(cx, w / 2 + 16, W - w / 2 - 16);
  const y = Math.max(cy - LIFT * R, HEADER_BOTTOM + 12 + h / 2);
  return { x, y, size, w, h };
}

export const HeadTagLayer: React.FC<{ tags: SpecTag[]; t: number }> = ({ tags, t }) => {
  if (!tags.length) return null;
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} style={{ position: "absolute", inset: 0, overflow: "visible", filter: "drop-shadow(0 6px 4px rgba(20,20,40,0.3))" }}>
      {tags.map((g, i) => {
        const R = g.r * W;
        const b = tagBox(g.text, g.x * W, g.y * H, R);
        const bob = Math.sin(t * 2.4 + i * 1.3) * R * 0.035;
        const s = pop((t - 0.04 * i) / 0.32);
        return (
          <g key={`${g.char}-${i}`} transform={`translate(${b.x} ${b.y + bob}) scale(${s})`}>
            <rect x={-b.w / 2} y={-b.h / 2} width={b.w} height={b.h} rx={b.h / 2} fill="#ffffff" stroke="#1d1d2b" strokeWidth={b.size * 0.09} />
            <text textAnchor="middle" dominantBaseline="central" y={b.size * 0.04} fontFamily="Montserrat" fontWeight={900} fontSize={b.size} fill="#1d1d2b">{g.text}</text>
          </g>
        );
      })}
    </svg>
  );
};
