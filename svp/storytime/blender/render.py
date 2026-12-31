"""Render an episode's shots to PNG frames with Blender.

``render_scenes`` resolves every shot's characters (series cast + episode guests), writes ``scenes/job.json``, runs ONE
Blender process (EEVEE) for the whole episode under the machine-wide GPU lock, checks the PNGs, and writes
``scenes/shot_XX_a.png`` (+ ``_b`` for shots with a ``second_frame``) plus ``scenes.json`` (a ``SceneManifest``).

talk/blink variants: for every shot Blender also renders, from the same camera/layout/lights, ``shot_XX_<id>_half.png`` and
``shot_XX_<id>_open.png`` for each on-screen character who speaks one of the shot's lines, and ``shot_XX_blink.png`` (all
eyes closed); they are listed in ``ShotFrames.variants`` as ``"<id>:half"``, ``"<id>:open"``, ``"blink"``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from svp.core.config import StorytimeSettings
from svp.core.errors import PermanentError, RetryableError
from svp.core.gpu_lock import gpu_lock
from svp.core.io import write_json_atomic
from svp.render.runner import run_awake

from .. import catalog as C
from ..models import Episode, HeadAnchor, SceneManifest, SeriesBible, ShotCharacter, ShotFrames, VoiceTrack, validate_cast
from ..assemble.timeline import shot_windows
from .anim_plan import shot_plan
from .registry import LOOK_KINDS

SCRIPT = Path(__file__).with_name("scene_builder.py")
MIN_PNG_BYTES = 2000  # an empty/black render compresses far below this

QUALITY = {
    "draft": dict(width=540, height=960, samples=4, raytracing=False),
    "final": dict(width=1080, height=1920, samples=64, raytracing=True),
}
# Animated sequences: many frames per shot, so fewer samples. Blender 5 maps PNG "compression" 0-100 to zlib levels:
# values below ~12 write RAW 6 MB frames, 15 gives ~2 MB for +0.06 s/frame (measured), 75 is 2x slower for 17% less.
# 12 samples (was 24): about 30% faster shots with only faint grain at full zoom (speed test, owner 2026-12-30).
ANIM_QUALITY = {"draft": dict(samples=4, compression=15), "final": dict(samples=12, compression=15)}

CATALOG_KEYS = {
    "sets": C.SETS, "poses": C.POSES, "expressions": C.EXPRESSIONS, "props": C.PROPS, "cameras": C.CAMERAS,
    "positions": C.POSITIONS,
}


def catalog_payload() -> dict:
    """The catalog key lists written into the job so Blender can verify it handles every one of them."""
    out: dict = {k: list(v) for k, v in CATALOG_KEYS.items()}
    out["looks"] = {k: list(v) for k, v in LOOK_KINDS.items()}
    return out


def vocab_payload(reserved_colors: set[str] | frozenset[str] = frozenset()) -> dict:
    """Character-look vocabulary (the Blender side builds random crowd extras from it). ``reserved_colors`` (the cast's
    signature shirt colours) never appear on extras, so the cast stays easy to spot."""
    return {
        "skin": list(C.SKIN_TONES), "hair": [h for h in C.HAIR_STYLES if h != "bald"], "hair_color": list(C.HAIR_COLORS),
        "top": list(C.TOPS), "bottom": list(C.BOTTOMS), "build": list(C.BUILDS),
        "color": [c for c in C.COLORS if c not in reserved_colors],
    }


def frame_name(shot_index: int, frame: str) -> str:
    return f"shot_{shot_index:02d}_{frame}.png"


def _char_entry(ch: ShotCharacter, looks: dict) -> dict:
    return {
        "id": ch.id, "look": looks[ch.id], "pose": ch.pose, "expression": ch.expression, "position": ch.position,
        "facing": ch.facing, "prop": ch.prop,
    }


def shot_speakers(episode: Episode, shot) -> list[str]:
    """Ids of the on-screen characters (in shot order) who speak one of the shot's lines."""
    said = {episode.lines[i].speaker for i in shot.lines}
    out: list[str] = []
    for c in shot.characters:
        if c.id in said and c.id not in out:
            out.append(c.id)
    return out


def variant_entries(shot_index: int, speakers: list[str]) -> list[dict]:
    out = []
    for cid in speakers:
        for state in C.MOUTH_STATES:
            out.append({"key": f"{cid}:{state}", "file": f"shot_{shot_index:02d}_{cid}_{state}.png", "state": state,
                        "char": cid})
    out.append({"key": "blink", "file": f"shot_{shot_index:02d}_blink.png", "state": "blink", "char": None})
    return out


def sequence_dir(shot_index: int) -> str:
    return f"shot_{shot_index:02d}"


def build_job(episode: Episode, bible: SeriesBible, out_dir: Path, quality: str = "final",
              variants: bool = True, voice: VoiceTrack | None = None, anim_fps: int = 30) -> dict:
    """The JSON job for scene_builder.py: every frame fully resolved (cast + guests looks, second frames, filenames).

    With ``voice`` (animated mode) every shot's first frame also carries ``anim``: the per-frame animation plan, and
    the talk/blink variants are dropped (the sequence has them baked in)."""
    if quality not in QUALITY:
        raise PermanentError(f"unknown scene quality {quality!r}")
    problems = validate_cast(episode, bible)
    if problems:
        raise PermanentError("episode does not match the series cast: " + "; ".join(problems))
    looks = {c.id: c.look.model_dump() for c in bible.cast}
    looks.update({g.id: g.look.model_dump() for g in episode.guests})
    frames: list[dict] = []
    windows = shot_windows(episode, voice) if voice is not None else []
    for shot in episode.shots:
        base = {
            "shot_index": shot.index, "set": shot.set, "camera": shot.camera, "props": list(shot.props),
            "crowd": shot.crowd, "focus": shot.focus, "seed": shot.index + 1,
            "crowd_look": looks.get(shot.crowd_look) if shot.crowd_look else None,
            "characters": [_char_entry(c, looks) for c in shot.characters],
        }
        fa = {**base, "frame": "a", "file": frame_name(shot.index, "a"),
              "variants": variant_entries(shot.index, shot_speakers(episode, shot)) if variants and voice is None else []}
        if voice is not None:
            fa["anim"] = {**shot_plan(episode.item_id, shot, episode, voice, windows[shot.index], anim_fps),
                          "dir": sequence_dir(shot.index)}
        frames.append(fa)
        if shot.second_frame is not None:
            chars = [dict(c) for c in base["characters"]]
            new = _char_entry(shot.second_frame, looks)
            for i, c in enumerate(chars):
                if c["id"] == new["id"]:
                    chars[i] = new
                    break
            else:
                chars.append(new)
            frames.append({**base, "characters": chars, "frame": "b", "file": frame_name(shot.index, "b"),
                           "variants": []})
    q = QUALITY[quality]
    samples = ANIM_QUALITY[quality]["samples"] if voice is not None else q["samples"]
    job = {
        "output_dir": str(Path(out_dir).resolve()), "width": q["width"], "height": q["height"],
        "quality": {"samples": samples, "raytracing": q["raytracing"]}, "draft": quality == "draft",
        "catalog": catalog_payload(), "vocab": vocab_payload({c.look.top_color for c in bible.cast}), "frames": frames,
    }
    if voice is not None:
        job["png_compression"] = ANIM_QUALITY[quality]["compression"]
    return job


def blender_command(exe: str, job_path: Path) -> list[str]:
    return [exe, "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(SCRIPT), "--", str(job_path)]


def _tail(text: str | bytes | None, n: int = 30) -> str:
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return "\n".join((text or "").strip().splitlines()[-n:])


def render_scenes(item_dir: Path, episode: Episode, bible: SeriesBible, settings: StorytimeSettings, *,
                  quality: str | None = None, variants: bool = True, voice: VoiceTrack | None = None,
                  runner=run_awake) -> SceneManifest:
    """Render all frames of ``episode`` into ``item_dir/scenes`` and return (and write) the manifest.

    ``settings.motion == "animated"`` with a ``voice`` track renders every shot as an image sequence; without a
    voice track, or with ``motion: stills``, the stills + variants are rendered."""
    item_dir = Path(item_dir)
    quality = quality or settings.scene_quality
    animated = settings.motion == "animated" and voice is not None
    scenes_dir = item_dir / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)
    job = build_job(episode, bible, scenes_dir, quality, variants, voice if animated else None, settings.anim_fps)
    for fr in job["frames"]:                       # stale frames from an earlier attempt must not pass the check
        for name in [fr["file"], *(v["file"] for v in fr["variants"])]:
            (scenes_dir / name).unlink(missing_ok=True)
        if fr.get("anim"):
            shutil.rmtree(scenes_dir / fr["anim"]["dir"], ignore_errors=True)
    (scenes_dir / "anchors.json").unlink(missing_ok=True)
    job_path = scenes_dir / "job.json"
    write_json_atomic(job_path, job)
    cmd = blender_command(settings.blender_exe, job_path)
    with gpu_lock():
        try:
            proc = runner(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=settings.scene_timeout_s)
        except FileNotFoundError as e:
            raise PermanentError(f"Blender executable not found: {settings.blender_exe}") from e
        except subprocess.TimeoutExpired as e:
            raise RetryableError(f"Blender timed out after {settings.scene_timeout_s:.0f}s\n"
                                 f"{_tail(e.stdout)}\n{_tail(e.stderr)}") from e
        except OSError as e:
            raise RetryableError(f"Blender could not be started: {e}") from e
    out = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    try:
        (scenes_dir / "blender.log").write_text(out, encoding="utf-8")
    except OSError:
        pass
    if proc.returncode != 0:
        if "catalog keys not handled" in out:
            raise PermanentError("Blender library lacks catalog keys:\n" + _tail(out))
        raise RetryableError(f"Blender exited with code {proc.returncode}:\n{_tail(out)}")
    shots: dict[int, list[str]] = {}
    shot_variants: dict[int, dict[str, str]] = {}
    sequences: dict[int, dict] = {}
    anchors = _read_anchors(scenes_dir) if animated else {}
    for fr in job["frames"]:
        anim = fr.get("anim")
        if anim:
            for k in range(anim["frame_count"]):
                path = scenes_dir / anim["dir"] / f"f_{k:04d}.png"
                if not path.is_file() or path.stat().st_size < MIN_PNG_BYTES:
                    raise RetryableError(f"Blender produced no usable frame {path.name} of {anim['dir']}:\n{_tail(out)}")
            shutil.copyfile(scenes_dir / anim["dir"] / "f_0000.png", scenes_dir / fr["file"])
            sequences[fr["shot_index"]] = {
                "sequence": f"scenes/{anim['dir']}/f_%04d.png", "sequence_fps": anim["fps"],
                "frame_count": anim["frame_count"],
                "anchors": {cid: HeadAnchor(**a) for cid, a in anchors.get(str(fr["shot_index"]), {}).items()},
            }
        for name in [fr["file"], *(v["file"] for v in fr["variants"])]:
            path = scenes_dir / name
            if not path.is_file() or path.stat().st_size < MIN_PNG_BYTES:
                raise RetryableError(f"Blender produced no usable frame {name}:\n{_tail(out)}")
        shots.setdefault(fr["shot_index"], []).append(f"scenes/{fr['file']}")
        if fr["variants"]:
            shot_variants[fr["shot_index"]] = {v["key"]: f"scenes/{v['file']}" for v in fr["variants"]}
    m = re.search(r"SB: blender (\S+)", out)
    manifest = SceneManifest(
        width=job["width"], height=job["height"], renderer=f"blender {m.group(1) if m else '?'} eevee",
        mode="animated" if animated else "stills",
        shots=[ShotFrames(index=i, frames=f, variants=shot_variants.get(i, {}), **sequences.get(i, {}))
               for i, f in sorted(shots.items())],
    )
    write_json_atomic(item_dir / "scenes.json", manifest)
    return manifest


def _read_anchors(scenes_dir: Path) -> dict:
    """``anchors.json`` written by scene_builder: ``{shot_index: {char_id: {x, y, r}}}`` (head circles at rest)."""
    path = scenes_dir / "anchors.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RetryableError(f"Blender wrote no usable anchors.json: {e}") from e
