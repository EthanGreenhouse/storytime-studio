"""Flicker audit helpers (PLAN D28): case coverage and the differencing, without Blender."""

from __future__ import annotations

import numpy as np
import yaml
from PIL import Image

from svp.core.paths import STUDIO_CONFIG
from svp.storytime import catalog as C
from svp.storytime.blender import audit
from svp.storytime.models import SeriesBible


def bible() -> SeriesBible:
    return SeriesBible.model_validate(yaml.safe_load((STUDIO_CONFIG / "storytime_bible.yaml").read_text(encoding="utf-8")))


def test_cases_cover_every_prop_hair_accessory_top_and_set():
    names = {c["name"] for c in audit.cases(bible())}
    for p in C.PROPS:
        assert {f"prop_placed_{p}", f"prop_held_{p}"} <= names
    assert all(f"hair_{h}" in names for h in C.HAIR_STYLES)
    assert all(f"acc_{a}_swoop" in names for a in C.ACCESSORIES)
    assert all(f"top_{t}" in names for t in C.TOPS)
    assert all(f"set_{s}" in names for s in C.SETS)


def _save(d, name, k, arr):
    Image.fromarray(arr.astype(np.uint8)).save(d / f"{name}__{k}.png")


def test_analyse_flags_blobs_but_not_edge_lines(tmp_path):
    base = np.full((60, 40, 3), 120, np.uint8)
    for k in range(3):
        _save(tmp_path, "calm", k, base)
        edge = base.copy()
        edge[:, 10 + k] = 255                      # a 1-px line creeping sideways: normal motion
        _save(tmp_path, "edge", k, edge)
        z = base.copy()
        if k % 2:
            z[10:30, 5:30] = 255                   # a 20x25 patch flipping colour: z-fighting
        _save(tmp_path, "zfight", k, z)
    flagged = dict(audit.analyse(tmp_path, ["calm", "edge", "zfight"], 3))
    assert set(flagged) == {"zfight"}
