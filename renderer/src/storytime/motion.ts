// Pure helpers for D28 motion (no React, no remotion imports, so `node --test` can run them: see motion.test.ts).

/** Sequence frame shown `tSeconds` into the shot: frame k from k / seqFps on, held between, clamped. Mirrors timeline.sequence_frame_at. */
export function sequenceFrame(tSeconds: number, seqFps: number, frameCount: number): number {
  return Math.min(frameCount - 1, Math.max(0, Math.floor(tSeconds * seqFps + 1e-6)));
}

/** Fill a printf-style `%0Nd` pattern with frame number `k`. */
export function fillPattern(pattern: string, k: number): string {
  return pattern.replace(/%0?(\d*)d/, (_m, w: string) => String(k).padStart(Number(w || 0), "0"));
}

const easeInOut = (p: number): number => 0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, Math.max(0, p)));

export type Cam = { scale: number; tx: number; ty: number };

/**
 * Slow camera move over the whole shot, eased (sine in/out), p = progress 0..1. Amounts are small (4-8 %): the shot
 * layer is scaled up a little so a pan never shows an edge (1080 px wide: 6 % scale leaves 32 px each side).
 */
export function cameraMove(move: string, p: number): Cam {
  const e = easeInOut(p);
  switch (move) {
    case "push_in":
      return { scale: 1 + 0.07 * e, tx: 0, ty: 0 };
    case "pull_out":
      return { scale: 1.07 - 0.07 * e, tx: 0, ty: 0 };
    case "pan_left":
      return { scale: 1.06, tx: 26 - 52 * e, ty: 0 };
    case "pan_right":
      return { scale: 1.06, tx: -26 + 52 * e, ty: 0 };
    case "drift_up":
      return { scale: 1.06, tx: 0, ty: 40 - 80 * e };
    default:
      return { scale: 1, tx: 0, ty: 0 };
  }
}

// -- emote placement (D28) ------------------------------------------------------------------------------------------------
// Sprites sit over the hair / head top / outer rim of the head (like the reference) and never over the FACE zone.
// Angles are degrees from +x, y down (-90 = straight up); distances are in head radii R from the head centre.

export const HEADER_BOTTOM = 280; // the yellow header ends here (1080x1920 frame)
export const FACE = { dy: 0.25, rx: 0.68, ry: 0.62 }; // face ellipse (brows to below the mouth, inner ~65 % of the head width), centre (0, dy)

/** True when point (x, y) in head radii around the head centre lies inside the face ellipse (`pad` grows it). */
export function inFace(x: number, y: number, pad = 0): boolean {
  return ((x / (FACE.rx + pad)) ** 2 + ((y - FACE.dy) / (FACE.ry + pad)) ** 2) < 1;
}

export type Arc = { a0: number; a1: number; d0: number; d1: number; half: number };
/** Where `p` (0..1) is on an arc: head-radius offsets (x, y) from the head centre. */
export function arcPoint(arc: Arc, p: number): [number, number] {
  const a = ((arc.a0 + (arc.a1 - arc.a0) * p) * Math.PI) / 180;
  const d = arc.d0 + (arc.d1 - arc.d0) * p;
  return [Math.cos(a) * d, Math.sin(a) * d];
}

/**
 * Travel of every sprite (one arc per element, `half` = its half size incl. outline, in R). The sprite code in Emotes.tsx
 * reads these, and motion.test.ts checks that none of them touches the face ellipse and that they are big enough.
 * Tears live on the cheeks on purpose and are not listed.
 */
export const ARCS: Record<string, Arc[]> = {
  hearts: [
    { a0: -16, a1: -58, d0: 0.95, d1: 1.2, half: 0.21 },
    { a0: -30, a1: -72, d0: 1.0, d1: 1.28, half: 0.23 },
    { a0: -8, a1: -46, d0: 1.02, d1: 1.22, half: 0.2 },
  ],
  sparkles: [
    { a0: -50, a1: -50, d0: 1.05, d1: 1.05, half: 0.27 },
    { a0: -128, a1: -128, d0: 1.0, d1: 1.0, half: 0.22 },
    { a0: -12, a1: -12, d0: 1.1, d1: 1.1, half: 0.2 },
    { a0: -92, a1: -92, d0: 1.15, d1: 1.15, half: 0.17 },
  ],
  zzz: [{ a0: -28, a1: -62, d0: 1.05, d1: 1.3, half: 0.3 }],
  sweat: [{ a0: -34, a1: 22, d0: 0.95, d1: 0.95, half: 0.15 }],
  anger: [{ a0: -52, a1: -52, d0: 0.95, d1: 0.95, half: 0.22 }],
  question: [{ a0: -78, a1: -78, d0: 1.12, d1: 1.12, half: 0.3 }],
  exclaim: [{ a0: -100, a1: -100, d0: 1.12, d1: 1.12, half: 0.3 }],
  steam: [
    { a0: -35, a1: -48, d0: 1.0, d1: 1.3, half: 0.2 },
    { a0: -145, a1: -132, d0: 1.0, d1: 1.3, half: 0.2 },
  ],
  music: [
    { a0: -28, a1: -55, d0: 1.05, d1: 1.3, half: 0.24 },
    { a0: -152, a1: -125, d0: 1.05, d1: 1.3, half: 0.24 },
  ],
  money: [
    { a0: -25, a1: -60, d0: 1.05, d1: 1.3, half: 0.27 },
    { a0: -155, a1: -120, d0: 1.05, d1: 1.3, half: 0.27 },
  ],
};

/** The "blah" bubble: about half a head wide (min 200 px), centred just above the head top, below the header. */
export function blahBox(cx: number, cy: number, R: number, left: boolean): { x: number; y: number; w: number; h: number } {
  const w = Math.max(200, 0.95 * R);
  const h = 0.45 * w;
  const x = cx + (left ? -1 : 1) * 0.42 * R;
  const y = Math.max(cy - (left ? 1.05 : 1.12) * R, HEADER_BOTTOM + 10 + h / 2);
  return { x, y, w, h };
}
