"""Flicker audit, runs INSIDE Blender: ``blender -b -P audit_flicker.py -- audit_job.json``.

For every case (a resolved frame spec like the render job's) builds the frame once and renders ``steps`` frames while the
camera creeps sideways by a tiny sub-pixel amount. Coplanar / overlapping surfaces (z-fighting) flip colour between
those frames; ``svp audit`` finds them by differencing the PNGs.
"""

from __future__ import annotations

import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import scene_builder as sbd  # noqa: E402


def main():
    job_path = sys.argv[sys.argv.index("--") + 1]
    with open(job_path, encoding="utf-8") as fh:
        job = json.load(fh)
    scene = sbd.setup_scene(job)
    out = job["output_dir"]
    os.makedirs(out, exist_ok=True)
    step = job.get("jitter", 0.0006)
    for case in job["cases"]:
        try:
            cam, chars = sbd.build_frame(scene, case, job)
        except Exception:
            print("AUDIT: build failed", case["name"])
            traceback.print_exc()
            continue
        base = tuple(cam.location)
        for k in range(job.get("steps", 6)):
            cam.location = (base[0] + k * step, base[1], base[2] + k * step * 0.6)
            sbd.render_to(scene, out, f"{case['name']}__{k}.png")
        print("AUDIT: done", case["name"], flush=True)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
