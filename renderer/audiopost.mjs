// Audio post-pass for a rendered MP4: (1) fill digital-silence gaps with a soft room-tone bed, (2) measure the
// integrated loudness, then apply ONE static gain to the target LUFS followed by a peak limiter at the ceiling.
// Static gain keeps the mix balance the spec asked for (narrator vs clip). loudnorm with linear=true silently falls
// back to dynamic mode whenever the lift would cross the true-peak ceiling (most quiet stream mixes), and its
// dynamic mode squashed a 5 dB narrator/speech gap to 2.5 dB. Video is stream-copied.
//   import { postProcessAudio } from "./audiopost.mjs";
//   CLI: node audiopost.mjs <in.mp4> <out.mp4> [--lufs -14] [--tp -1.5] [--no-fill]
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

export const DEFAULTS = {
  lufs: -14, // integrated loudness target (TikTok / Reels / Shorts all land near here)
  tp: -1.5, // true-peak ceiling the final file must respect (dBTP)
  tpMargin: 0.5, // the limiter aims this much lower: the AAC re-encode can overshoot a little
  gapDb: -48, // below this the mix counts as silent
  gapMin: 0.3, // fill silences at least this long (QA flags >= 0.8 s; leave a safety margin)
  bedDb: -34, // room-tone level inside a gap (RMS dBFS, before the gain lifts the whole mix)
  fade: 0.12, // bed fade in/out around a gap (s)
  maxGainDb: 30, // never lift a (near-)silent mix more than this
};

export function findFfmpeg() {
  const candidates = [process.env.SVP_FFMPEG, "ffmpeg"].filter(Boolean);
  const winget = process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, "Microsoft", "WinGet", "Packages");
  if (winget && fs.existsSync(winget)) {
    for (const d of fs.readdirSync(winget).filter((n) => n.startsWith("Gyan.FFmpeg"))) {
      const root = path.join(winget, d);
      for (const sub of fs.readdirSync(root)) candidates.push(path.join(root, sub, "bin", "ffmpeg.exe"));
    }
  }
  for (const bin of candidates) {
    const r = spawnSync(bin, ["-version"], { encoding: "utf8" });
    if (r.status === 0) return bin;
  }
  throw new Error("ffmpeg not found (set SVP_FFMPEG)");
}

function run(bin, args) {
  const r = spawnSync(bin, args, { encoding: "utf8", maxBuffer: 1 << 28 });
  if (r.status !== 0) throw new Error(`ffmpeg failed: ${(r.stderr ?? "").slice(-600)}`);
  return r.stderr ?? "";
}

/** [start, end] seconds of every silent stretch >= gapMin in the file's audio. */
export function detectGaps(bin, file, o) {
  const err = run(bin, ["-v", "info", "-i", file, "-vn", "-af", `silencedetect=n=${o.gapDb}dB:d=${o.gapMin}`, "-f", "null", "-"]);
  const gaps = [];
  let start = null;
  for (const line of err.split(/\r?\n/)) {
    const s = /silence_start:\s*(-?[\d.]+)/.exec(line);
    if (s) start = Math.max(0, Number(s[1]));
    const e = /silence_end:\s*([\d.]+)/.exec(line);
    if (e && start !== null) {
      gaps.push([start, Number(e[1])]);
      start = null;
    }
  }
  if (start !== null) gaps.push([start, Infinity]); // silent until the end of the file
  return gaps;
}

/** ffmpeg expression (function of t): 0..1, a smooth window per gap, summed and clamped. */
export function gapGainExpr(gaps, fade) {
  const w = gaps.map(([s, e]) => {
    const end = Number.isFinite(e) ? e : 1e6;
    return `clip((t-${(s - fade).toFixed(3)})/${fade},0,1)*clip((${(end + fade).toFixed(3)}-t)/${fade},0,1)`;
  });
  return w.length ? `min(1,${w.join("+")})` : "0";
}

function parseLoudnorm(err) {
  const i = err.lastIndexOf("{");
  const j = err.lastIndexOf("}");
  if (i < 0 || j < i) throw new Error("loudnorm printed no measurement");
  return JSON.parse(err.slice(i, j + 1));
}

/** Integrated loudness + true peak of a file's audio (ebur128). */
export function measure(bin, file) {
  const err = run(bin, ["-v", "info", "-nostats", "-i", file, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"]);
  const tail = err.slice(err.lastIndexOf("Summary:"));
  const lufs = /I:\s+(-?[\d.]+)\s+LUFS/.exec(tail);
  const peak = /Peak:\s+(-?[\d.]+)\s+dBFS/.exec(tail);
  return { lufs: lufs ? Number(lufs[1]) : null, true_peak: peak ? Number(peak[1]) : null };
}

export function postProcessAudio(input, output, opts = {}) {
  const o = { ...DEFAULTS, ...Object.fromEntries(Object.entries(opts).filter(([, v]) => v !== undefined)) };
  const bin = findFfmpeg();
  const gaps = o.fill === false ? [] : detectGaps(bin, input, o);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "svp-audio-"));
  try {
    // Room-tone bed: pink noise, low-passed, gated to the gaps. anoisesrc amplitude 0.1 is about -26 dBFS RMS
    // after the low-pass, so the extra volume lands the bed at o.bedDb.
    const bedGain = 10 ** ((o.bedDb + 26) / 20);
    const bed = gaps.length
      ? `anoisesrc=color=pink:amplitude=0.1:sample_rate=48000:duration=3600,atrim=0:3600,lowpass=f=1200,volume=${bedGain.toFixed(5)},` +
        `volume='${gapGainExpr(gaps, o.fade)}':eval=frame,aformat=sample_fmts=fltp:channel_layouts=stereo[bed]`
      : "";
    const mixChain = gaps.length
      ? `[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[main];${bed.replace(/^/, "")};[main][bed]amix=inputs=2:duration=first:normalize=0[mix]`
      : `[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[mix]`;
    const ceiling = o.tp - o.tpMargin;
    const ln = (extra = "") => `loudnorm=I=${o.lufs}:TP=${ceiling}:LRA=11${extra}`;
    // anoisesrc has no duration limit tied to the input: amix duration=first ends it with the main track.
    const script1 = path.join(tmp, "m.txt");
    fs.writeFileSync(script1, `${mixChain};[mix]${ln(":print_format=json")}[n]`);
    const err1 = run(bin, ["-v", "info", "-i", input, "-/filter_complex", script1, "-map", "[n]", "-f", "null", "-"]);
    const m = parseLoudnorm(err1);
    const script2 = path.join(tmp, "a.txt");
    const limit = 10 ** (ceiling / 20);
    const tmpOut = path.join(tmp, "out.mp4");
    const apply = (gain) => {
      const applied = `volume=${gain.toFixed(2)}dB,alimiter=limit=${limit.toFixed(4)}:attack=5:release=80:level=false`;
      fs.writeFileSync(script2, `${mixChain};[mix]${applied},aresample=48000[out]`);
      run(bin, ["-v", "error", "-y", "-i", input, "-/filter_complex", script2, "-map", "0:v:0", "-map", "[out]", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", tmpOut]);
      return measure(bin, tmpOut);
    };
    let gainDb = Math.min(o.maxGainDb, o.lufs - Number(m.input_i));
    let after = apply(gainDb);
    // The limiter shaves the loudest moments, so a peaky mix lands under target: top up once by the shortfall.
    if (after.lufs !== null && after.lufs < o.lufs - 0.4 && gainDb < o.maxGainDb) {
      gainDb = Math.min(o.maxGainDb, gainDb + (o.lufs - after.lufs));
      after = apply(gainDb);
    }
    fs.copyFileSync(tmpOut, output);
    return { gaps_filled: gaps.length, measured_lufs_before: Number(m.input_i), gain_db: Number(gainDb.toFixed(2)), lufs: after.lufs, true_peak: after.true_peak };
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [inp, out, ...rest] = process.argv.slice(2);
  const opts = {};
  for (let i = 0; i < rest.length; i++) {
    if (rest[i] === "--lufs") opts.lufs = Number(rest[++i]);
    else if (rest[i] === "--tp") opts.tp = Number(rest[++i]);
    else if (rest[i] === "--no-fill") opts.fill = false;
  }
  console.log(JSON.stringify(postProcessAudio(path.resolve(inp), path.resolve(out), opts)));
}
