"""Shared fakes for the storytime assembly tests."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import yaml

from svp.audio.tts import TTSEngine
from svp.core.paths import REPO_ROOT, STUDIO_CONFIG
from svp.storytime.models import Episode, SeriesBible

FIX = REPO_ROOT / "tests" / "fixtures" / "storytime" / "episode_sample.json"
WEEK = REPO_ROOT / "tests" / "fixtures" / "storytime" / "episode_week.json"
BIBLE = STUDIO_CONFIG / "storytime_bible.yaml"


def load_bible() -> SeriesBible:
    return SeriesBible.model_validate(yaml.safe_load(BIBLE.read_text(encoding="utf-8")))


def load_episode() -> Episode:
    return Episode.model_validate(json.loads(FIX.read_text(encoding="utf-8")))


def load_week() -> Episode:
    return Episode.model_validate(json.loads(WEEK.read_text(encoding="utf-8")))


class FakeEngine(TTSEngine):
    """Tone per word (pitch by voice), word times reported like Kokoro; records every call."""

    name = "fake"
    sample_rate = 24000

    def __init__(self, with_times: bool = True, word_s: float = 0.3) -> None:
        self.calls: list[tuple[str, str, float]] = []
        self.with_times = with_times
        self.word_s = word_s

    def synthesize(self, text, voice, speed):
        self.calls.append((text, voice, speed))
        words = text.split()
        f = 180 + 7 * (sum(map(ord, voice)) % 40)
        n = int(self.word_s / speed * self.sample_rate)
        t = np.arange(n) / self.sample_rate
        tone = (0.3 * np.sin(2 * np.pi * f * t) * np.hanning(n)).astype(np.float32)
        lead = np.zeros(int(0.1 * self.sample_rate), dtype=np.float32)
        audio = np.concatenate([lead] + [tone] * len(words) + [lead])
        times = None
        if self.with_times:
            d = n / self.sample_rate
            times = [(w, 0.1 + i * d, 0.1 + (i + 1) * d) for i, w in enumerate(words)]
        return audio, self.sample_rate, times


def write_placeholder_scenes(item_dir: Path, episode: Episode, size=(108, 192), variants: bool = False) -> None:
    """Solid-colour PNG per shot + scenes.json (tiny frames; the renderer scales them). ``variants`` adds a
    ``<speaker>:half|open`` pair for every on-screen character who speaks in the shot, plus ``blink``."""
    from PIL import Image

    (item_dir / "scenes").mkdir(parents=True, exist_ok=True)
    shots = []
    for s in episode.shots:
        rel = f"scenes/shot_{s.index:02d}_a.png"
        Image.new("RGB", size, ((40 * s.index) % 255, 90, 160)).save(item_dir / rel)
        entry = {"index": s.index, "frames": [rel], "variants": {}}
        if variants:
            speakers = {ln.speaker for ln in episode.lines if ln.index in s.lines}
            keys = [f"{c.id}:{st}" for c in s.characters if c.id in speakers for st in ("half", "open")] + ["blink"]
            for k in keys:
                vrel = f"scenes/shot_{s.index:02d}_{k.replace(':', '_')}.png"
                Image.new("RGB", size, ((40 * s.index + 20) % 255, 90, 160)).save(item_dir / vrel)
                entry["variants"][k] = vrel
        shots.append(entry)
    (item_dir / "scenes.json").write_text(json.dumps({"width": 1080, "height": 1920, "shots": shots}), encoding="utf-8")
