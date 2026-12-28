#!/usr/bin/env node
// Render a storytime story_spec.json to a 1080x1920 MP4 (StoryShort) + JPEG thumbnail (StoryThumb).
//   node src/storytime/render.mjs --spec <abs story_spec.json> --out <abs final.mp4> --thumb <abs thumb.jpg>
//        [--concurrency N] [--crf N] [--lufs -14] [--tp -1.5]
// stdout: exactly ONE JSON line ({"ok":true,...} or {"ok":false,"error":"..."}); logs go to stderr.
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
import { findFfmpeg, postProcessAudio } from "../../audiopost.mjs";

const realStdoutWrite = process.stdout.write.bind(process.stdout);
console.log = (...a) => console.error(...a);
console.info = (...a) => console.error(...a);

const RENDERER = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const SEQ_RE = /%0?(\d*)d/;
const TYPES = { ".wav": "audio/wav", ".mp3": "audio/mpeg", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp" };

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i += 2) {
    if (!argv[i].startsWith("--") || argv[i + 1] === undefined) throw new Error(`bad arguments near ${argv[i]}`);
    out[argv[i].slice(2)] = argv[i + 1];
  }
  return out;
}

/**
 * Exact length of a media file in seconds (ffprobe; honours the MP3 gapless header), or null when it cannot tell.
 * The music bed loops on this length: the browser's own estimate can run a hair long, and Remotion then starts each
 * new pass one video frame late, leaving ~30 ms of silence at every restart.
 */
function mediaSeconds(file) {
  try {
    const ffmpeg = findFfmpeg();
    const probe = path.join(path.dirname(ffmpeg), path.basename(ffmpeg).replace(/^ffmpeg/i, "ffprobe")); // sits beside ffmpeg
    const r = spawnSync(probe,["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file], { encoding: "utf8" });
    const s = Number((r.stdout ?? "").trim());
    return r.status === 0 && Number.isFinite(s) && s > 0 ? s : null;
  } catch {
    return null;
  }
}

function finish(obj, code) {
  realStdoutWrite(JSON.stringify(obj) + "\n", () => process.exit(code));
}

/** Read-only local file server (Range + CORS) so absolute paths become http URLs the browser can load. */
function startAssetServer(files, seqs) {
  const server = http.createServer((req, res) => {
    try {
      const m = /^\/a\/(\d+)\//.exec(req.url ?? "");
      const q = /^\/q\/(\d+)\/(\d+)/.exec(req.url ?? ""); // image sequence: /q/<pattern id>/<frame number>
      let file = m ? files[Number(m[1])] : undefined;
      if (q && seqs[Number(q[1])]) file = seqs[Number(q[1])].replace(SEQ_RE, (_m, w) => String(Number(q[2])).padStart(Number(w || 0), "0"));
      if (file && !fs.existsSync(file)) file = undefined;
      if (!file) return void res.writeHead(404).end();
      const size = fs.statSync(file).size;
      const headers = { "Access-Control-Allow-Origin": "*", "Accept-Ranges": "bytes", "Content-Type": TYPES[path.extname(file).toLowerCase()] ?? "application/octet-stream" };
      const range = req.headers.range && /^bytes=(\d*)-(\d*)$/.exec(req.headers.range);
      if (range) {
        const start = range[1] === "" ? size - Number(range[2]) : Number(range[1]);
        const end = range[1] !== "" && range[2] !== "" ? Math.min(Number(range[2]), size - 1) : size - 1;
        if (start > end || start < 0) return void res.writeHead(416, { "Content-Range": `bytes */${size}` }).end();
        res.writeHead(206, { ...headers, "Content-Range": `bytes ${start}-${end}/${size}`, "Content-Length": end - start + 1 });
        if (req.method === "HEAD") return void res.end();
        fs.createReadStream(file, { start, end }).pipe(res);
      } else {
        res.writeHead(200, { ...headers, "Content-Length": size });
        if (req.method === "HEAD") return void res.end();
        fs.createReadStream(file).pipe(res);
      }
    } catch (e) {
      res.writeHead(500).end(String(e));
    }
  });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => resolve(server));
  });
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  for (const k of ["spec", "out", "thumb"]) if (!args[k]) throw new Error(`--${k} is required`);
  const outPath = path.resolve(args.out);
  const thumbPath = path.resolve(args.thumb);
  const concurrency = args.concurrency ? Number(args.concurrency) : 2;
  const crf = args.crf ? Number(args.crf) : 20;
  if (!Number.isFinite(concurrency) || concurrency < 1) throw new Error("--concurrency must be >= 1");
  if (!Number.isFinite(crf) || crf < 0 || crf > 51) throw new Error("--crf must be 0..51");

  const spec = JSON.parse(fs.readFileSync(path.resolve(args.spec), "utf8"));
  const files = [];
  const urlFor = (p) => {
    if (/^https?:\/\//.test(p)) return p;
    let i = files.indexOf(p);
    if (i < 0) {
      if (!fs.existsSync(p)) throw new Error(`missing asset: ${p}`);
      files.push(p);
      i = files.length - 1;
    }
    return `__BASE__/a/${i}/${encodeURIComponent(path.basename(p))}`;
  };
  const seqs = [];
  const seqUrlFor = (pattern) => {
    let i = seqs.indexOf(pattern);
    if (i < 0) {
      seqs.push(pattern);
      i = seqs.length - 1;
    }
    return `__BASE__/q/${i}/%04d.png`; // the browser fills the frame number; the server maps it back to the pattern
  };
  const rewritten = structuredClone(spec);
  rewritten.voice_path = urlFor(spec.voice_path);
  for (const s of rewritten.shots) {
    s.frames = s.frames.map(urlFor);
    if (s.sequence) s.sequence = seqUrlFor(s.sequence);
    s.variants = Object.fromEntries(Object.entries(s.variants ?? {}).map(([k, v]) => [k, urlFor(v)]));
  }
  if (rewritten.music?.path) {
    rewritten.music.path = urlFor(spec.music.path);
    rewritten.music.loop_s = rewritten.music.loop_s ?? mediaSeconds(spec.music.path);
  }
  for (const x of rewritten.sfx) x.path = urlFor(x.path);

  const server = await startAssetServer(files, seqs);
  const base = `http://127.0.0.1:${server.address().port}`;
  const inputProps = JSON.parse(JSON.stringify(rewritten).replaceAll("__BASE__", base));

  const { bundle } = await import("@remotion/bundler");
  const { renderMedia, renderStill, selectComposition, ensureBrowser } = await import("@remotion/renderer");
  await ensureBrowser();
  const bundleDir = fs.mkdtempSync(path.join(os.tmpdir(), "svp-story-bundle-"));
  const t0 = Date.now();
  console.error("bundling...");
  const serveUrl = await bundle({ entryPoint: path.join(RENDERER, "src", "index.ts"), outDir: bundleDir });
  console.error(`bundled in ${((Date.now() - t0) / 1000).toFixed(1)}s`);

  const common = { serveUrl, inputProps, logLevel: "warn", timeoutInMilliseconds: 120000 };
  const comp = await selectComposition({ ...common, id: "StoryShort" });
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.mkdirSync(path.dirname(thumbPath), { recursive: true });
  let lastPct = -1;
  await renderMedia({
    ...common,
    composition: comp,
    codec: "h264",
    crf,
    pixelFormat: "yuv420p",
    audioCodec: "aac",
    audioBitrate: "192k",
    concurrency,
    outputLocation: outPath,
    overwrite: true,
    onProgress: ({ progress }) => {
      const pct = Math.floor(progress * 10) * 10;
      if (pct !== lastPct) {
        lastPct = pct;
        console.error(`render ${pct}%`);
      }
    },
  });
  // Static gain to the target loudness + peak limiter (video stream copied), same pass as the clip channel.
  const audio = postProcessAudio(outPath, outPath, { lufs: args.lufs ? Number(args.lufs) : undefined, tp: args.tp ? Number(args.tp) : undefined });
  console.error(`audio post: ${JSON.stringify(audio)}`);

  const thumb = await selectComposition({ ...common, id: "StoryThumb" });
  await renderStill({ ...common, composition: thumb, frame: 0, output: thumbPath, imageFormat: "jpeg", jpegQuality: 90, overwrite: true });

  server.close();
  fs.rmSync(bundleDir, { recursive: true, force: true });
  finish({ ok: true, duration_s: comp.durationInFrames / comp.fps, frames: comp.durationInFrames, out: outPath, thumb: thumbPath, audio }, 0);
}

main().catch((err) => {
  console.error(err?.stack ?? err);
  finish({ ok: false, error: String(err?.message ?? err).slice(0, 2000) }, 1);
});
