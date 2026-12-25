import React from "react";

const W = 1080;

/** Words that fit `maxW` px: shrink the font so `chars` upper-case Montserrat-black glyphs stay inside. */
export function fitSize(chars: number, base: number, maxW: number, perChar = 0.76): number {
  return Math.max(40, Math.min(base, Math.floor(maxW / Math.max(1, chars * perChar))));
}

/** Greedy word wrap on character count. */
export function wrapLines(text: string, maxChars: number): string[] {
  const lines: string[] = [];
  let cur = "";
  for (const w of text.split(/\s+/).filter(Boolean)) {
    if (cur && (cur + " " + w).length > maxChars) {
      lines.push(cur);
      cur = w;
    } else cur = cur ? `${cur} ${w}` : w;
  }
  if (cur) lines.push(cur);
  return lines;
}

/**
 * Heavy upper-case text, centred horizontally at vertical centre `cy`, drawn as SVG so the outline has round joins:
 * solid black stroke around the fill (stroke painted first), soft drop shadow underneath.
 */
export const OutlinedText: React.FC<{
  lines: string[];
  cy: number;
  size: number;
  fill: string;
  stroke: string;
  strokeWidth: number;
  lineHeight?: number;
  shadow?: string;
  rotate?: number;
  style?: React.CSSProperties;
}> = ({ lines, cy, size, fill, stroke, strokeWidth, lineHeight = 1.08, shadow = "drop-shadow(0 5px 6px rgba(0,0,0,0.42))", rotate = 0, style }) => {
  const lh = size * lineHeight;
  const h = lh * lines.length + size * 0.6;
  return (
    <svg width={W} height={h} viewBox={`0 0 ${W} ${h}`} style={{ position: "absolute", left: 0, top: cy - h / 2, overflow: "visible", filter: shadow, transform: rotate ? `rotate(${rotate}deg)` : undefined, ...style }}>
      {lines.map((ln, i) => (
        <text
          key={i}
          x={W / 2}
          y={size * 0.3 + lh * (i + 0.5) + size * 0.35}
          textAnchor="middle"
          fontFamily="Montserrat"
          fontWeight={900}
          fontSize={size}
          fill={fill}
          stroke={stroke}
          strokeWidth={strokeWidth}
          strokeLinejoin="round"
          strokeLinecap="round"
          paintOrder="stroke"
        >
          {ln}
        </text>
      ))}
    </svg>
  );
};
