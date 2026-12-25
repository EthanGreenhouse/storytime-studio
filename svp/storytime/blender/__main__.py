"""Preview CLI: ``python -m svp.storytime.blender <episode.json> <bible.yaml> <out_dir> [--draft] [--only shot_03_a.png ...]``."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import yaml

from svp.core.config import StorytimeSettings
from svp.core.io import write_json_atomic

from ..models import Episode, SeriesBible, VoiceTrack
from .render import blender_command, build_job, render_scenes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render a storytime episode's shot frames with Blender")
    ap.add_argument("episode", type=Path)
    ap.add_argument("bible", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--draft", action="store_true", help="540x960, very few samples")
    ap.add_argument("--no-variants", action="store_true", help="skip the talk/blink variant frames")
    ap.add_argument("--voice", type=Path, default=None, help="voice.json: render animated image sequences (D28)")
    ap.add_argument("--fps", type=int, default=None, help="animation fps (default: settings anim_fps)")
    ap.add_argument("--blender", default=None, help="path to blender.exe (default: settings)")
    ap.add_argument("--only", nargs="*", default=None, help="render only these frame filenames")
    args = ap.parse_args(argv)

    episode = Episode.model_validate(json.loads(args.episode.read_text(encoding="utf-8")))
    bible = SeriesBible.model_validate(yaml.safe_load(args.bible.read_text(encoding="utf-8")))
    settings = StorytimeSettings()
    if args.blender:
        settings.blender_exe = args.blender
    if args.fps:
        settings.anim_fps = args.fps
    voice = VoiceTrack.model_validate(json.loads(args.voice.read_text(encoding="utf-8"))) if args.voice else None
    quality = "draft" if args.draft else "final"
    t0 = time.time()
    if args.only:
        import subprocess

        scenes = args.out_dir / "scenes"
        scenes.mkdir(parents=True, exist_ok=True)
        job = build_job(episode, bible, scenes, quality, not args.no_variants, voice, settings.anim_fps)
        job["only"] = list(args.only)
        jp = scenes / "job.json"
        write_json_atomic(jp, job)
        subprocess.run(blender_command(settings.blender_exe, jp), check=False)
        print(f"rendered {args.only} in {time.time() - t0:.1f}s -> {scenes}")
        return 0
    manifest = render_scenes(args.out_dir, episode, bible, settings, quality=quality, variants=not args.no_variants,
                              voice=voice)
    n = sum(len(s.frames) + len(s.variants) + (s.frame_count or 0) for s in manifest.shots)
    print(f"{n} frames in {time.time() - t0:.1f}s -> {args.out_dir / 'scenes'}")
    log = args.out_dir / "scenes" / "blender.log"
    if log.is_file():
        print("\n".join(ln for ln in log.read_text(encoding="utf-8").splitlines() if ln.startswith("SB: frame")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
