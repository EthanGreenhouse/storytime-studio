// Mirrors src/storytime/assemble/timeline.rs (StorySpec). Times are seconds on the voice timeline.
export type SpecOverlay = {
  kind: string;
  label: string;
  value: string;
  // kind "elapsed": ticks from elapsed_from to elapsed_to (both in elapsed_unit) over the shot; null = show value as is.
  elapsed_from?: number | null;
  elapsed_to?: number | null;
  elapsed_unit?: string;
};
// While [start_s, end_s) the shot shows `image`, a key of the shot's `variants` (otherwise frames[0], or frames[1] after switch_s).
export type SpecSegment = { start_s: number; end_s: number; image: string };
// a looping emote sprite at a head (x, y = head centre as a fraction of the frame, r = head radius / frame width).
export type SpecEmote = { kind: string; char: string; x: number; y: number; r: number };
// a short label floating above a head for the whole shot (same anchor as an emote).
export type SpecTag = { text: string; char: string; x: number; y: number; r: number };
export type SpecShot = {
  index: number;
  start_s: number;
  end_s: number;
  frames: string[];
  switch_s: number | null;
  effect: string;
  overlay: SpecOverlay | null;
  header?: string | null;
  variants?: Record<string, string>;
  segments?: SpecSegment[];
  // Animated manifests: resolved camera move; image sequence (printf pattern, frames from 0, frame k at k / sequence_fps); emotes.
  move?: string;
  sequence?: string | null;
  sequence_fps?: number | null;
  frame_count?: number | null;
  emotes?: SpecEmote[];
  tags?: SpecTag[];
};
export type SpecHeader = { text: string; start_s: number; end_s: number };
// loop_s: the bed's exact length, filled in by render.mjs (ffprobe) so each pass of the loop starts on time.
export type SpecMusic = { path: string; gain_db: number; loop_s?: number | null };
export type SpecWord = { text: string; emphasis: boolean; start_s: number; end_s: number };
export type SpecCaption = { start_s: number; end_s: number; words: SpecWord[] };
// the whole first line as on-screen text from frame 0 (the word captions skip line 0 while it shows).
// heads_top/bottom: px band of shot 0's heads (hair to chin); the card keeps clear of it when it can.
export type SpecHook = { text: string; start_s: number; end_s: number; heads_top?: number | null; heads_bottom?: number | null };
export type SpecSfx = { name: string; path: string; at_s: number; gain_db: number };
export type StorySpec = {
  version: string;
  fps: number;
  width: number;
  height: number;
  duration_s: number;
  title: string;
  voice_path: string;
  shots: SpecShot[];
  captions: SpecCaption[];
  sfx: SpecSfx[];
  headers?: SpecHeader[];
  music?: SpecMusic | null;
  // channel handle, small at the top of every frame of the video (never on the thumbnail); null/absent = none.
  watermark?: string | null;
  hook?: SpecHook | null;
  thumbnail: { shot: number; title: string };
};

export const defaultSpec: StorySpec = {
  version: "1.0",
  fps: 30,
  width: 1080,
  height: 1920,
  duration_s: 6,
  title: "At Hollis State, every time you lie",
  voice_path: "",
  shots: [{ index: 0, start_s: 0, end_s: 6, frames: [], switch_s: null, effect: "none", overlay: { kind: "card", label: "GPA", value: "0.3" }, header: "MONDAY" }],
  captions: [{ start_s: 0.5, end_s: 2, words: [{ text: "Brody", emphasis: false, start_s: 0.5, end_s: 1 }] }],
  sfx: [],
  headers: [{ text: "MONDAY", start_s: 0, end_s: 6 }],
  music: null,
  watermark: "@yourroommatetv",
  thumbnail: { shot: 0, title: "At Hollis State, every time you lie" },
};
