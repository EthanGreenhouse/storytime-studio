"""Flicker audit driver (PLAN D28): ``python -m svp.storytime.blender.audit <bible.yaml> <out_dir> [--only substr]``.

Builds a case per prop (placed and held), hair style, accessory, top, bottom, expression, pose and set, renders each with a
sub-pixel camera creep (``audit_flicker.py`` in Blender) and reports cases whose consecutive frames differ in more than a few
few pixels by a lot: that is z-fighting (two faces in the same place), not motion.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml
from PIL import Image
from scipy import ndimage as ndi

from svp.core.config import StorytimeSettings

from .. import catalog as C
from ..models import SeriesBible
from .render import blender_command, catalog_payload, vocab_payload

SCRIPT = Path(__file__).with_name("audit_flicker.py")
W, H = 540, 960
DIFF_LEVEL = 60        # per-channel difference that counts as "flipped"
MAX_PIXELS = 25        # flipped pixels (after a 3x3 opening that removes 1-px edge lines) per frame pair that flag a case


def base_look(bible: SeriesBible) -> dict:
    return bible.cast[0].look.model_dump()


def cases(bible: SeriesBible) -> list[dict]:
    look = base_look(bible)
    out: list[dict] = []

    def char(cid="a", **kw):
        d = dict(id=cid, look=dict(look), pose="stand", expression="neutral", position="center", facing="camera", prop=None)
        lk = kw.pop("look", {})
        d["look"].update(lk)
        d.update(kw)
        return d

    def case(name, camera="medium", chars=(), set="dorm_room", props=(), focus=None, crowd=False):
        out.append({"name": name, "shot_index": len(out), "set": set, "camera": camera, "props": list(props), "crowd": crowd,
                    "focus": focus, "seed": 3, "characters": list(chars)})

    for p in C.PROPS:
        case(f"prop_placed_{p}", "prop_closeup", props=[p], focus=p)
        case(f"prop_held_{p}", "medium", [char(pose="hold", prop=p)])
        case(f"prop_stand_{p}", "closeup", [char(pose="stand", prop=p)])
    for h in C.HAIR_STYLES:
        case(f"hair_{h}", "closeup", [char(look={"hair": h, "accessory": "none"})])
    for a in C.ACCESSORIES:
        for h in ("swoop", "short"):
            case(f"acc_{a}_{h}", "closeup", [char(look={"hair": h, "accessory": a})])
    for t in C.TOPS:
        case(f"top_{t}", "medium", [char(look={"top": t})])
    for b in C.BOTTOMS:
        case(f"bottom_{b}", "wide", [char(look={"bottom": b})])
    for bd in C.BUILDS:
        case(f"build_{bd}", "medium", [char(look={"build": bd, "top": "tank_top"})])
    for e in C.EXPRESSIONS:
        case(f"expr_{e}", "extreme_closeup", [char(expression=e)])
    for p in C.POSES:
        case(f"pose_{p}", "medium", [char(pose=p)])
        case(f"pose_wide_{p}", "wide", [char(pose=p, position="left"), char("b", pose="stand", position="right")])
    for s in C.SETS:
        case(f"set_{s}", "wide", [char(position="left"), char("b", position="right")], set=s, crowd=True)
        case(f"set_empty_{s}", "wide", set=s)
    return out


def analyse(out_dir: Path, names: list[str], steps: int) -> list[tuple[str, int]]:
    flagged = []
    for name in names:
        frames = []
        for k in range(steps):
            p = out_dir / f"{name}__{k}.png"
            if p.is_file():
                frames.append(np.asarray(Image.open(p).convert("RGB"), dtype=np.int16))
        worst, worst_mask = 0, None
        for a, b in zip(frames, frames[1:]):
            mask = ndi.binary_opening(np.abs(a - b).max(axis=2) > DIFF_LEVEL, structure=np.ones((3, 3)))
            n = int(mask.sum())
            if n > worst:
                worst, worst_mask = n, mask
        if worst > MAX_PIXELS:
            flagged.append((name, worst))
            if worst_mask is not None:
                Image.fromarray((worst_mask * 255).astype(np.uint8)).save(out_dir / f"{name}__DIFF.png")
    return flagged


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bible", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--only", default="")
    ap.add_argument("--steps", type=int, default=6)
    ap.add_argument("--jitter", type=float, default=0.0004)
    args = ap.parse_args(argv)
    bible = SeriesBible.model_validate(yaml.safe_load(args.bible.read_text(encoding="utf-8")))
    cs = [c for c in cases(bible) if args.only in c["name"]]
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    job = {"output_dir": str(out), "width": W, "height": H, "quality": {"samples": 4, "raytracing": True},
           "draft": False, "catalog": catalog_payload(), "vocab": vocab_payload(), "frames": [], "cases": cs,
           "steps": args.steps, "jitter": args.jitter}
    jp = out / "audit_job.json"
    jp.write_text(json.dumps(job), encoding="utf-8")
    exe = StorytimeSettings().blender_exe
    cmd = blender_command(exe, jp)
    cmd[cmd.index(str(Path(__file__).with_name("scene_builder.py")))] = str(SCRIPT)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out / "audit.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    if proc.returncode:
        print(proc.stdout[-2000:], proc.stderr[-2000:])
        return 1
    flagged = analyse(out, [c["name"] for c in cs], args.steps)
    print(f"{len(cs)} cases, {len(flagged)} flagged")
    for name, n in sorted(flagged, key=lambda x: -x[1]):
        print(f"  {name}: {n} flipped px")
    return 0


if __name__ == "__main__":
    sys.exit(main())
