import React from "react";
import { interpolate, spring } from "remotion";
import type { SpecOverlay } from "./types";

// Vertical layout (1080x1920): header ~10%, captions ~61%, overlay cards ~68-80%, elapsed readout ~88%.
const TOP = 1300; // below the faces and the ~61% caption line, above the elapsed readout (D26 review)
const ELAPSED_CY = 1690;
const INK = "#15151a";

const fit = (text: string, max: number, widthPx: number, perChar = 0.62): number =>
  Math.max(48, Math.min(max, Math.floor(widthPx / Math.max(1, text.length * perChar))));

// One flat sticker look for every card: thick dark outline, hard offset shadow, no blur.
const sticker = (bg: string): React.CSSProperties => ({ background: bg, border: `8px solid ${INK}`, boxShadow: `0 10px 0 rgba(0,0,0,0.32)` });

const Card: React.FC<{ o: SpecOverlay }> = ({ o }) => (
  <div style={{ ...sticker("#fff"), borderRadius: 48, padding: "28px 56px 34px", minWidth: 480, maxWidth: 800, textAlign: "center" }}>
    <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 42, letterSpacing: 4, color: "#6b7280", textTransform: "uppercase" }}>{o.label}</div>
    <div style={{ fontFamily: "Montserrat", fontWeight: 900, fontSize: fit(o.value, 160, 680), color: INK, lineHeight: 1.05 }}>{o.value}</div>
  </div>
);

const Timer: React.FC<{ o: SpecOverlay }> = ({ o }) => (
  <div style={{ textAlign: "center" }}>
    {o.label ? <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 40, color: "#fff", letterSpacing: 4, textTransform: "uppercase", marginBottom: 12, WebkitTextStroke: "8px #000", paintOrder: "stroke fill" }}>{o.label}</div> : null}
    <div style={{ ...sticker("#0b0b0f"), border: "8px solid #ff3b30", borderRadius: 36, padding: "6px 56px" }}>
      <span style={{ fontFamily: "Bebas Neue", fontSize: fit(o.value, 220, 620, 0.5), color: "#ff3b30", fontVariantNumeric: "tabular-nums", letterSpacing: 6 }}>{o.value}</span>
    </div>
  </div>
);

/** Big enough to read on a muted phone: up to two lines of 76-104 px text, centred, the sender above it. */
export const messageFontPx = (text: string): number => (text.length <= 12 ? 104 : text.length <= 22 ? 88 : 76);

const TextMessage: React.FC<{ o: SpecOverlay }> = ({ o }) => (
  <div style={{ width: 960, display: "flex", flexDirection: "column", alignItems: "center" }}>
    {o.label ? <div style={{ fontFamily: "Inter", fontWeight: 800, fontSize: 50, color: "#fff", marginBottom: 12, WebkitTextStroke: "10px #000", paintOrder: "stroke fill" }}>{o.label}</div> : null}
    <div style={{ ...sticker("#2b8cff"), color: "#fff", borderRadius: 60, padding: "30px 54px 34px", maxWidth: 940, textAlign: "center", fontFamily: "Inter", fontWeight: 800, fontSize: messageFontPx(o.value), lineHeight: 1.12 }}>{o.value}</div>
  </div>
);

const Stamp: React.FC<{ o: SpecOverlay }> = ({ o }) => (
  <div style={{ border: "14px solid #e11d2e", borderRadius: 22, padding: "8px 44px", background: "rgba(255,255,255,0.9)", transform: "rotate(-9deg)", boxShadow: "0 10px 0 rgba(0,0,0,0.3)" }}>
    <span style={{ fontFamily: "Montserrat", fontWeight: 900, fontSize: fit(o.value, 170, 620, 0.72), color: "#e11d2e", textTransform: "uppercase", letterSpacing: 2 }}>{o.value}</span>
  </div>
);

/** Number text ticking from 0 to the target in the first ~1.2 s (keeps prefix/suffix, commas and decimals). */
export function tickValue(value: string, progress: number): string {
  const m = /^(\D*?)(\d[\d,]*(?:\.\d+)?)(.*)$/.exec(value);
  if (!m) return value;
  const [, pre, num, post] = m;
  const target = Number(num.replace(/,/g, ""));
  const dec = (num.split(".")[1] ?? "").length;
  const cur = target * progress;
  const txt = num.includes(",") ? cur.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec }) : cur.toFixed(dec);
  return `${pre}${txt}${post}`;
}

const Counter: React.FC<{ o: SpecOverlay; frame: number; fps: number }> = ({ o, frame, fps }) => {
  const p = interpolate(frame, [4, 4 + fps * 1.2], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const eased = 1 - Math.pow(1 - p, 3);
  const txt = tickValue(o.value, eased);
  return (
    <div style={{ ...sticker("#0f172a"), borderRadius: 44, padding: "26px 56px 32px", minWidth: 520, textAlign: "center" }}>
      <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 40, letterSpacing: 4, color: "#94a3b8", textTransform: "uppercase" }}>{o.label}</div>
      <div style={{ fontFamily: "Montserrat", fontWeight: 900, fontSize: fit(o.value, 170, 680), color: "#4ade80", fontVariantNumeric: "tabular-nums", lineHeight: 1.05 }}>{txt}</div>
    </div>
  );
};

/** Readout for an elapsed-time overlay at progress p (0..1): whole numbers only; hours below 1 read as minutes,
 *  days below 1 read as hours (no "0.8 hrs"). The final value is shown exactly. */
export function elapsedText(from: number, to: number, unit: string, p: number): string {
  const q = Math.min(1, Math.max(0, p));
  const v = from + (to - from) * q;
  const plural = (n: number, u: string) => `${n} ${n === 1 ? u.replace(/s$/, "") : u}`;
  if (q >= 1) return plural(Number.isInteger(to) ? to : Math.round(to * 10) / 10, unit);
  if (unit === "hrs" && v < 1) return plural(Math.floor(v * 60 + 1e-9), "min");
  if (unit === "days" && v < 1) return plural(Math.floor(v * 24 + 1e-9), "hrs");
  return plural(Math.floor(v + 1e-9), unit);
}

/** Small white time readout near the bottom that ticks up to the value over the shot (hard on, no pop). */
const Elapsed: React.FC<{ o: SpecOverlay; frame: number; duration: number }> = ({ o, frame, duration }) => {
  const ticking = o.elapsed_to !== null && o.elapsed_to !== undefined;
  const p = interpolate(frame, [0, Math.max(1, duration * 0.6)], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const txt = ticking ? elapsedText(o.elapsed_from ?? 0, o.elapsed_to as number, o.elapsed_unit ?? "min", p) : o.value;
  return (
    <div style={{ position: "absolute", left: 0, width: 1080, top: ELAPSED_CY - 40, height: 80, display: "flex", justifyContent: "center", alignItems: "center", fontFamily: "Inter", fontWeight: 800, fontSize: 54, color: "#fff", fontVariantNumeric: "tabular-nums", letterSpacing: 1, textShadow: "0 3px 8px rgba(0,0,0,0.55), 0 0 2px rgba(0,0,0,0.9)" }}>
      {txt}
    </div>
  );
};

const HANDSET = "M6.62 10.79c1.44 2.83 3.76 5.14 6.59 6.59l2.2-2.2c.27-.27.67-.36 1.02-.24 1.12.37 2.33.57 3.57.57.55 0 1 .45 1 1V20c0 .55-.45 1-1 1-9.39 0-17-7.61-17-17 0-.55.45-1 1-1h3.5c.55 0 1 .45 1 1 0 1.25.2 2.45.57 3.57.11.35.03.74-.25 1.02l-2.2 2.2z";

const CallButton: React.FC<{ color: string; rotate: number; pulse: number }> = ({ color, rotate, pulse }) => (
  <div style={{ width: 168, height: 168, borderRadius: 84, background: color, display: "flex", justifyContent: "center", alignItems: "center", transform: `scale(${pulse})`, boxShadow: "0 8px 0 rgba(0,0,0,0.3)" }}>
    <svg width={92} height={92} viewBox="0 0 24 24" style={{ transform: `rotate(${rotate}deg)` }}>
      <path d={HANDSET} fill="#fff" />
    </svg>
  </div>
);

/** Full-screen incoming-call screen: replaces the picture for its shot. label = caller, value = subline. */
export const PhoneCall: React.FC<{ o: SpecOverlay; frame: number; fps: number }> = ({ o, frame, fps }) => {
  const t = frame / fps;
  const ring = (t % 1.2) / 1.2; // expanding ring around the avatar, once per 1.2 s
  const pulse = 1 + 0.035 * Math.sin(t * 2 * Math.PI * 1.6);
  return (
    <div style={{ position: "absolute", inset: 0, background: "linear-gradient(180deg, #262d40 0%, #151a27 100%)" }}>
      <div style={{ position: "absolute", left: 40, width: 1000, top: 330, textAlign: "center", fontFamily: "Inter", fontWeight: 600, fontSize: o.label.length > 14 ? 76 : 92, color: "#fff", lineHeight: 1.1 }}>{o.label}</div>
      <div style={{ position: "absolute", left: 40, width: 1000, top: 460, textAlign: "center", fontFamily: "Inter", fontWeight: 600, fontSize: 44, color: "#aab1c5" }}>{o.value}</div>
      <div style={{ position: "absolute", left: 390, top: 590, width: 300, height: 300, borderRadius: 150, border: "6px solid rgba(170,177,197,0.55)", opacity: 1 - ring, transform: `scale(${1 + ring * 0.55})` }} />
      <div style={{ position: "absolute", left: 415, top: 615, width: 250, height: 250, borderRadius: 125, background: "#6f778c", overflow: "hidden" }}>
        <div style={{ position: "absolute", left: 85, top: 40, width: 80, height: 80, borderRadius: 40, background: "#d6dae6" }} />
        <div style={{ position: "absolute", left: 40, top: 135, width: 170, height: 170, borderRadius: 85, background: "#d6dae6" }} />
      </div>
      <div style={{ position: "absolute", left: 0, width: 1080, top: 1500, display: "flex", justifyContent: "center", gap: 260 }}>
        <CallButton color="#ef3b3b" rotate={135} pulse={1} />
        <CallButton color="#34c759" rotate={0} pulse={pulse} />
      </div>
    </div>
  );
};

/** Entrance (spring pop; stamps slam in from large), settled hold, short fade out in the last 5 frames. */
export const OverlayView: React.FC<{ overlay: SpecOverlay; frame: number; fps: number; duration: number }> = ({ overlay, frame, fps, duration }) => {
  if (overlay.kind === "phone_call") return <PhoneCall o={overlay} frame={frame} fps={fps} />;
  if (overlay.kind === "elapsed") return <Elapsed o={overlay} frame={frame} duration={duration} />;
  const delay = 5;
  const sp = spring({ frame: frame - delay, fps, config: { damping: 11, stiffness: 150, mass: 0.8 } });
  const stamp = overlay.kind === "stamp";
  const scale = stamp ? interpolate(sp, [0, 1], [3.2, 1]) : interpolate(sp, [0, 1], [0.35, 1]);
  const fadeIn = interpolate(frame - delay, [0, 4], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const fadeOut = interpolate(frame, [duration - 5, duration], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const body =
    overlay.kind === "card" ? <Card o={overlay} /> :
    overlay.kind === "timer" ? <Timer o={overlay} /> :
    overlay.kind === "text_message" ? <TextMessage o={overlay} /> :
    overlay.kind === "stamp" ? <Stamp o={overlay} /> :
    overlay.kind === "counter" ? <Counter o={overlay} frame={frame} fps={fps} /> : null;
  if (!body) return null;
  return (
    <div style={{ position: "absolute", left: 40, width: 1000, top: TOP, display: "flex", justifyContent: "center", opacity: Math.min(fadeIn, fadeOut), transform: `scale(${scale})`, transformOrigin: "50% 40%" }}>
      {body}
    </div>
  );
};
