"""``svp make`` (PLAN D56): script, voice, render, check and package every [x] premise in premises.md not made yet.

Per premise: reuse its item (``story_<slug>``) or create it, run the stages until ``rendered``, run QA, write
``output/<date>/<slug>/`` and tag the premise ``— made → ...``. The script is ``draft.json`` in the item folder,
written by Claude Code from ``svp brief`` (PLAN D57); a premise without one is reported as needing a script and
skipped. A failure is reported and the next premise runs. A failed item keeps the status of its last finished stage,
so the next ``svp make`` resumes it there (``svp retry ITEM --from scripted`` redoes earlier work).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from svp.core import Context, StageResult
from svp.core.errors import PermanentError
from svp.core.io import write_json_atomic
from svp.core.models import ItemRow, make_item_id
from svp.storytime import premises as P
from svp.storytime import qa, stages
from svp.storytime.package import package_episode
from svp.storytime.writer.episode import DRAFT_FILE
from svp.storytime.writer.ideas import Idea

# The pipeline: (stage, the status it starts from, the status it ends in). Each stage is ``stages.<name>`` and moves
# the item itself on success; on failure it raises and the item keeps its status.
STAGES: tuple[tuple[str, str, str], ...] = (
    ("write", "discovered", "scripted"),    # draft.json -> episode.json
    ("voice", "scripted", "voiced"),        # Kokoro -> voice.wav + voice.json
    ("scenes", "voiced", "assembled"),      # Blender -> scenes/ + scenes.json
    ("render", "assembled", "rendered"),    # Remotion -> final.mp4 + thumb.jpg
)
UNTIL = tuple(to for _, _, to in STAGES)


def create_item(ctx: Context, idea: Idea, slug: str | None = None) -> str:
    """Create a 'discovered' item from ``idea`` (writes ``idea.json``); returns the item id.

    ``slug`` (a premises.md slug) is used when it is free; otherwise one is derived from the title."""
    slug = stages.free_slug(ctx, slug or stages.slugify(idea.title or idea.rule))
    item_id = make_item_id(slug)
    write_json_atomic(ctx.paths.item_dir(item_id) / "idea.json", idea)
    row = ItemRow(item_id=item_id, slug=slug, series=stages.series_slug(stages.load_bible(ctx)), status="discovered")
    if not ctx.db.create_item(row):
        raise PermanentError(f"item {item_id} already exists")
    return item_id


def run_item(ctx: Context, item_id: str, until: str = "rendered", out=print) -> list[tuple[str, float, StageResult]]:
    """Run the stages for one item until it reaches ``until``; returns ``(stage, seconds, result)`` per stage run."""
    if until not in UNTIL:
        raise PermanentError(f"--until must be one of {', '.join(UNTIL)}")
    done: list[tuple[str, float, StageResult]] = []
    while True:
        item = ctx.db.get_item(item_id)
        if item is None:
            raise PermanentError(f"unknown item {item_id}")
        step = next((s for s in STAGES if s[1] == item.status), None)
        if step is None or UNTIL.index(until) < UNTIL.index(step[2]):
            out(f"{item_id}: status {item.status}, nothing more to run")
            return done
        name = step[0]
        t0 = time.perf_counter()
        result = getattr(stages, name)(item_id, ctx)
        dt = time.perf_counter() - t0
        done.append((name, dt, result))
        out(f"{name:7s} {dt:7.1f}s  {result.message}")
        if step[2] == until:
            return done


@dataclass
class MakeResult:
    slug: str
    title: str
    ok: bool
    item_id: str | None = None
    dir: Path | None = None
    notes: list[str] = field(default_factory=list)
    error: str | None = None
    needs_script: bool = False


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix() + "/"
    except ValueError:
        return path.as_posix() + "/"


def ensure_item(ctx: Context, path: Path, premise: P.Premise, taken: set[str]) -> str:
    """The premise's item id: gives the premise a slug and creates its item when needed (before any script)."""
    slug = P.assign_slug(ctx, path, premise, taken)
    taken.add(slug)
    item_id = make_item_id(slug)
    item = ctx.db.get_item(item_id)
    if item is None:
        item_id = create_item(ctx, premise.idea(), slug=slug)
    elif item.status == "discovered":  # not written yet: the owner's latest edit of the premise wins
        write_json_atomic(ctx.paths.item_dir(item_id) / "idea.json", premise.idea())
    return item_id


def needs_script(ctx: Context, item_id: str) -> bool:
    """True while the item waits for Claude Code to write its draft.json."""
    item = ctx.db.get_item(item_id)
    return (item is not None and item.status == "discovered"
            and not (ctx.paths.item_dir(item_id) / DRAFT_FILE).is_file())


def make_one(ctx: Context, path: Path, premise: P.Premise, out_root: Path, taken: set[str],
             out: Callable[[str], None]) -> MakeResult:
    item_id = ensure_item(ctx, path, premise, taken)
    res = MakeResult(slug=premise.slug or "?", title=premise.title, ok=False, item_id=item_id)
    if needs_script(ctx, item_id):
        res.needs_script = True
        res.error = f"needs a script: run `svp brief {premise.slug}` in Claude Code"
        return res

    run_item(ctx, item_id, until="rendered", out=lambda line: out(f"    {line}"))
    item = ctx.db.get_item(item_id)
    if item is None or item.status != "rendered":
        status = item.status if item else "?"
        err = (item.last_error or "") if item else ""
        res.error = f"stopped at {status}" + (f": {err[:200]}" if err else "")
        return res

    report = qa.check(item_id, ctx)
    res.notes += [f"QA {c.status}: {c.name}: {c.detail}" for c in report.checks if c.status != "pass"]
    pkg = package_episode(ctx, item_id, out_root)
    res.notes += pkg.notes
    res.dir = pkg.dir
    P.mark_made(path, premise, _rel(pkg.dir))
    res.ok = True
    return res


def make(ctx: Context, premises_path: Path, out_root: Path, only: str | None = None,
         out: Callable[[str], None] = print) -> list[MakeResult]:
    """Make every marked, not-yet-made premise (or only the one with slug ``only``); returns one result each."""
    path = Path(premises_path)
    all_premises = P.read(path)
    todo = [p for p in all_premises if p.marked and not p.made and (only is None or p.slug == only)]
    if not todo:
        out(f"nothing to make: no premise in {path} is marked [x] and not made yet"
            + (f" (slug {only!r})" if only else ""))
        return []
    taken = {p.slug for p in all_premises if p.slug}
    results: list[MakeResult] = []
    for i, premise in enumerate(todo, 1):
        out(f"[{i}/{len(todo)}] {premise.title}")
        try:
            res = make_one(ctx, path, premise, Path(out_root), taken, out)
        except Exception as exc:  # noqa: BLE001 - one bad premise must not stop the others
            ctx.log.exception("make failed for %s", premise.title)
            res = MakeResult(slug=premise.slug or "?", title=premise.title, ok=False, error=f"{type(exc).__name__}: {exc}")
        results.append(res)
        if res.ok:
            out(f"    done -> {res.dir}")
        elif res.needs_script:
            out(f"    skipped: {res.error}")
        else:
            out(f"    FAILED ({res.item_id or 'no item'}): {res.error}")
        for note in res.notes:
            out(f"    note: {note}")
    made = sum(r.ok for r in results)
    waiting = sum(r.needs_script for r in results)
    out(f"made {made} of {len(todo)}" + (f"; {waiting} waiting for a script" if waiting else ""))
    return results
