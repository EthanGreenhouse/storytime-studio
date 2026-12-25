"""Storytime stage functions (PLAN D27; the order is ``studio.STAGES``), run in-process by ``svp make`` (PLAN D56).

Every stage has the runner signature ``(item_id, ctx) -> StageResult`` and the usual error contract (RetryableError,
PermanentError propagate; the runner maps them). Item dir files:

* ``idea.json``      written when ``svp make`` creates the item from a marked premise (``svp.storytime.writer.ideas.Idea``)
* ``draft.json``     the script, written by Claude Code from ``svp brief`` (PLAN D57; ``writer.episode.episode_brief``)
* ``episode.json``   write:  discovered -> scripted                (``episode_from_draft``; a remake bumps ``revision``)
* ``voice.wav/.json``voice:  scripted -> voiced                    (``assemble.voice.synthesize``)
* ``scenes/`` + ``scenes.json`` scenes: voiced -> assembled        (``blender.render.render_scenes``, takes gpu_lock)
* ``final.mp4`` + ``thumb.jpg`` render: assembled -> rendered      (``assemble.render.assemble_episode``)

The series bible is ``<instance config>/<settings.storytime.bible_file>``, loaded by :func:`load_bible`.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

import yaml
from pydantic import ValidationError

from svp.core import Context, StageResult
from svp.core.errors import PermanentError
from svp.core.io import read_model, write_json_atomic
from svp.storytime.assemble.render import assemble_episode
from svp.storytime.assemble.voice import synthesize
from svp.storytime.blender.render import render_scenes
from svp.storytime.models import Episode, SeriesBible, VoiceTrack
from svp.storytime.writer.episode import DRAFT_FILE, DraftProblems, NeedsScript, episode_from_draft
from svp.storytime.writer import structures
from svp.storytime.writer.ideas import Idea

AVOID_WINDOW = 60  # ideation avoids the rules of this many most recent items
RECENT_WINDOW = 12  # D59: structure rotation and outcome variety look at this many recent items
# Artifacts that belong to one revision of an episode; a remake must not leave any of them behind.
_STALE_FILES = ("voice.wav", "voice.json", "scenes.json", "final.mp4", "thumb.jpg", "qa.json", "qa_sheet.jpg",
                "story_spec.json", "render_fail.txt")
_STALE_DIRS = ("scenes",)


# -- helpers ----------------------------------------------------------------------------------------------------


def load_bible(ctx: Context) -> SeriesBible:
    """The instance's series bible."""
    path = ctx.paths.config / ctx.settings.storytime.bible_file
    try:
        return SeriesBible.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except FileNotFoundError as exc:
        raise PermanentError(f"series bible not found: {path}") from exc
    except (ValidationError, yaml.YAMLError) as exc:
        raise PermanentError(f"series bible {path} invalid: {exc}") from exc


def slugify(text: str, max_len: int = 40) -> str:
    """Lowercase ``[a-z0-9-]`` slug of ``text`` (never empty)."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:max_len].strip("-")
    return slug or "episode"


def series_slug(bible: SeriesBible) -> str:
    """``hollis_state`` for "Hollis State" (stored in items.series)."""
    return re.sub(r"[^a-z0-9]+", "_", bible.name.lower()).strip("_") or "series"


def _episode(ctx: Context, item_id: str) -> Episode:
    return read_model(ctx.paths.items / item_id / "episode.json", Episode)


def _clean_downstream(item_dir) -> list[str]:
    """Delete every artifact derived from an earlier episode revision; returns the names removed."""
    removed = []
    for name in _STALE_FILES:
        p = item_dir / name
        if p.exists():
            p.unlink()
            removed.append(name)
    for name in _STALE_DIRS:
        p = item_dir / name
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
            removed.append(name + "/")
    return removed


def _past_rules(ctx: Context) -> list[str]:
    """World rules of the most recent items (idea.json and, when written, episode.json), newest first."""
    rows = ctx.db.query("SELECT item_id FROM items ORDER BY created_at DESC, item_id DESC LIMIT ?", (AVOID_WINDOW,))
    rules: list[str] = []
    for row in rows:
        d = ctx.paths.items / row["item_id"]
        for name, model in (("idea.json", Idea), ("episode.json", Episode)):
            try:
                rule = read_model(d / name, model).rule.strip()
            except Exception:  # noqa: BLE001 - a missing/odd file only means fewer rules to avoid
                continue
            if rule and rule not in rules:
                rules.append(rule)
    return rules


def _recent_dirs(ctx: Context, exclude: str = "") -> list[Path]:
    rows = ctx.db.query("SELECT item_id FROM items WHERE status != 'skipped' ORDER BY created_at DESC, item_id DESC "
                        "LIMIT ?", (RECENT_WINDOW + 1,))
    return [ctx.paths.items / r["item_id"] for r in rows if r["item_id"] != exclude][:RECENT_WINDOW]


def recent_structures(ctx: Context, exclude: str = "") -> list[str]:
    """D59: structures of the most recent items, newest first (an episode from before D59 counts as a week; an item
    not written yet counts with the structure its brief assigned)."""
    out: list[str] = []
    for d in _recent_dirs(ctx, exclude):
        try:
            out.append(read_model(d / "episode.json", Episode).structure or structures.LEGACY)
            continue
        except Exception:  # noqa: BLE001 - not written yet: fall back to the idea
            pass
        try:
            if name := read_model(d / "idea.json", Idea).structure:
                out.append(name)
        except Exception:  # noqa: BLE001 - a missing/odd file only means less history
            continue
    return out


def recent_outcomes(ctx: Context, exclude: str = "", limit: int = 6) -> list[str]:
    """D59: "title (structure): last line" of the most recent written episodes, newest first, so a new script can
    avoid ending the same way (YouTube: "the same situation over and over again with the same outcome")."""
    out: list[str] = []
    for d in _recent_dirs(ctx, exclude):
        try:
            ep = read_model(d / "episode.json", Episode)
        except Exception:  # noqa: BLE001
            continue
        out.append(f"{ep.title} ({ep.structure or structures.LEGACY}): {ep.lines[-1].text}")
        if len(out) >= limit:
            break
    return out


def free_slug(ctx: Context, base: str) -> str:
    """``base``, or ``base-2``, ``base-3`` ... the first one unused in this instance's DB."""
    n = 1
    while True:
        slug = base if n == 1 else f"{base}-{n}"
        if not ctx.db.query("SELECT 1 FROM items WHERE slug = ?", (slug,)):
            return slug
        n += 1


# -- stages -----------------------------------------------------------------------------------------------------


def write(item_id: str, ctx: Context) -> StageResult:
    """``discovered -> scripted``: validate ``draft.json`` (written by Claude Code) into ``episode.json``.

    No draft yet raises :class:`NeedsScript`; a draft that breaks the rules raises :class:`DraftProblems` listing every
    fix. When an older ``episode.json`` exists (a remake), the revision goes up by one."""
    item = ctx.db.get_item(item_id)
    if item is None:
        raise PermanentError(f"storytime.write: unknown item {item_id}")
    if item.status != "discovered":
        raise PermanentError(f"storytime.write expects discovered, item {item_id} is {item.status}")
    item_dir = ctx.paths.item_dir(item_id)
    draft_path = item_dir / DRAFT_FILE
    if not draft_path.is_file():
        raise NeedsScript(f"{item_id} has no script yet: run `svp brief {item.slug}` in Claude Code")
    try:
        raw = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DraftProblems([f"{draft_path.name} is not valid JSON: {exc}"]) from exc
    revision = 0
    if (item_dir / "episode.json").is_file():
        try:
            revision = _episode(ctx, item_id).revision + 1
        except Exception:  # noqa: BLE001 - an unreadable old episode only loses the count
            revision = 1
    episode, notes = episode_from_draft(raw, item_id, load_bible(ctx), revision=revision)
    removed = _clean_downstream(item_dir)
    write_json_atomic(item_dir / "episode.json", episode)
    msg = f"episode written (revision {episode.revision})"
    if removed:
        msg += f", removed stale {', '.join(removed)}"
    if notes:
        msg += f"; {len(notes)} auto-fixes"
    ctx.db.transition(item_id, item.status, "scripted", msg, stage="write")
    return StageResult(item_id=item_id, stage="write", outcome="ok", to_status="scripted", message=msg)


def voice(item_id: str, ctx: Context) -> StageResult:
    """``scripted -> voiced``: ``voice.wav`` + ``voice.json`` (Kokoro under the GPU lock)."""
    t0 = time.perf_counter()
    item_dir = ctx.paths.item_dir(item_id)
    vt = synthesize(item_dir, _episode(ctx, item_id), load_bible(ctx), ctx.settings.storytime)
    msg = f"{len(vt.lines)} lines, {vt.duration_s:.1f}s audio, {time.perf_counter() - t0:.1f}s"
    ctx.db.transition(item_id, "scripted", "voiced", msg, stage="voice")
    return StageResult(item_id=item_id, stage="voice", outcome="ok", to_status="voiced", message=msg)


def scenes(item_id: str, ctx: Context) -> StageResult:
    """``voiced -> assembled``: Blender frames in ``scenes/`` + ``scenes.json`` (takes the GPU lock)."""
    t0 = time.perf_counter()
    item_dir = ctx.paths.item_dir(item_id)
    voice = read_model(item_dir / "voice.json", VoiceTrack)
    manifest = render_scenes(item_dir, _episode(ctx, item_id), load_bible(ctx), ctx.settings.storytime, voice=voice)
    n = sum(len(s.frames) + len(s.variants) + (s.frame_count or 0) for s in manifest.shots)
    msg = f"{len(manifest.shots)} shots, {n} frames ({manifest.mode}), {time.perf_counter() - t0:.1f}s"
    ctx.db.transition(item_id, "voiced", "assembled", msg, stage="scenes")
    return StageResult(item_id=item_id, stage="scenes", outcome="ok", to_status="assembled", message=msg)


def _drop_sequences(item_dir: Path) -> int:
    """Delete the D28 per-shot frame folders (``scenes/shot_NN/``, ~1.6 GB an episode) once final.mp4 exists; the
    shot stills in ``scenes/`` stay. A re-render then needs the scenes stage again (``retry --from voiced``).
    Returns the bytes freed."""
    freed = 0
    scenes = item_dir / "scenes"
    if not (item_dir / "final.mp4").is_file() or not scenes.is_dir():
        return 0
    for d in scenes.glob("shot_[0-9][0-9]"):
        if d.is_dir():
            freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            shutil.rmtree(d, ignore_errors=True)
    return freed


def render(item_id: str, ctx: Context) -> StageResult:
    """``assembled -> rendered``: ``final.mp4`` + ``thumb.jpg`` (Remotion under the GPU lock)."""
    t0 = time.perf_counter()
    item_dir = ctx.paths.item_dir(item_id)
    out = assemble_episode(item_dir, _episode(ctx, item_id), load_bible(ctx), ctx.settings.storytime,
                           render_settings=ctx.settings.render)
    msg = f"final.mp4 {out.stat().st_size / 1e6:.1f} MB, {time.perf_counter() - t0:.1f}s"
    freed = _drop_sequences(item_dir)
    if freed:
        msg += f", dropped {freed / 1e9:.1f} GB of shot frames"
    ctx.db.transition(item_id, "assembled", "rendered", msg, stage="render")
    return StageResult(item_id=item_id, stage="render", outcome="ok", to_status="rendered", message=msg)
