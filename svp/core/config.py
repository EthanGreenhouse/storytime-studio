"""Settings model for ``<instance>/config/settings.yaml``."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .errors import PermanentError


class _Section(BaseModel):
    """Settings section: unknown keys are kept so workstreams can add settings."""

    model_config = ConfigDict(extra="allow")


class RenderSettings(_Section):
    node_bin: str = "node"
    concurrency: int = 2
    timeout_s: int = 600
    crf: int = 17            # x264 quality (lower = sharper, bigger file)


class StorytimeSettings(_Section):
    """Storytime: the series bible, Blender, render and QA limits."""

    bible_file: str = "storytime_bible.yaml"          # under the instance's config/
    blender_exe: str = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
    scene_quality: Literal["draft", "final"] = "final"  # draft = 540x960, few samples (tests, previews)
    scene_timeout_s: float = 1800.0                    # one Blender run (a whole episode's frames)
    fps: int = 30
    min_episode_s: float = 30.0                         # QA warns outside min..max
    max_episode_s: float = 100.0
    caption_words: int = 1                             # words on screen at a time (1 = word-by-word)
    motion: Literal["stills", "animated"] = "animated"  # animated = Blender renders each shot as a short animation
    anim_fps: int = 30                                 # animation frame rate (30 = smooth; 15 halves Blender time)
    music_volume_db: float = -26.0                     # bed under the voice; -inf/none = no music
    sfx_volume_db: float = -8.0
    camera_moves: bool = False  # slow push/pan on shots; off = static cuts (moves upscale the frame and soften it)
    hook_card: bool = True   # the whole first line as on-screen text from frame 0 (sound-off viewers get the premise)
    open_punch: bool = True  # shot 0 opens with a short zoom settle, so the first second moves (shots without an effect)
    watermark: str = ""      # channel handle, small at the top of every video (not the thumbnail); "" = none
    long_cut: bool = False   # also a 61-75 s TikTok cut from the shots marked extended (Creator Rewards needs >60 s)


class Settings(BaseModel):
    """Typed view of ``settings.yaml``. Unknown keys are allowed (and ignored)."""

    model_config = ConfigDict(extra="allow")

    timezone: str = "America/New_York"
    render: RenderSettings = Field(default_factory=RenderSettings)
    storytime: StorytimeSettings = Field(default_factory=StorytimeSettings)


def _deep_merge(base: dict, overrides: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_settings(config_dir: Path | str, overrides: dict | None = None) -> Settings:
    """Load ``settings.yaml``, deep-merge overrides, validate."""
    path = Path(config_dir) / "settings.yaml"
    if not path.exists():
        raise PermanentError(f"no settings.yaml in {config_dir}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise PermanentError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise PermanentError(f"{path} must contain a mapping at the top level")
    if overrides:
        raw = _deep_merge(raw, overrides)
    return Settings.model_validate(raw)

