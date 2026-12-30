"""The ``svp`` command line : make storytime episodes; posting is manual.

No command calls a model: Claude Code does the writing, following the briefs these commands print.

``svp premises [-n 5]``        print the brief for pitching premises into premises.md (the owner marks them [x])
``svp brief [SLUG] [--note]``  print the script brief for each [x] premise without a script (Claude saves draft.json)
``svp make [--only SLUG]``     check the scripts, then voice, render and package every [x] premise not made yet
``svp package ITEM``           (re)write finished/NNN-<slug>.mp4/.png + captions.txt for an already rendered item
``svp run ITEM``               run the remaining stages of one item (no packaging)
``svp status`` / ``svp item ITEM`` / ``svp retry ITEM --from STATUS`` / ``svp skip ITEM`` / ``svp doctor``

The data root is the repository (config/, data/; ``$SVP_HOME`` or ``--root`` override it); premises.md and finished/ live in
the repository root by default.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from svp.core.context import Context
from svp.core.paths import REPO_ROOT, default_root

PREMISES_FILE = REPO_ROOT / "premises.md"
OUTPUT_DIR = REPO_ROOT / "finished"

PIPELINE_ORDER = ["discovered", "scripted", "voiced", "assembled", "rendered"]


# ------------------------------------------------------------------ helpers


def _get_ctx(args: argparse.Namespace, given: Context | None) -> Context:
    if given is not None:
        return given
    from svp.core.context import bootstrap

    return bootstrap(default_root(getattr(args, "root", None)), verbose=getattr(args, "verbose", False))


def _need_item(ctx: Context, item_id: str):
    item = ctx.db.get_item(item_id)
    if item is None:
        print(f"error: no such item {item_id!r}", file=sys.stderr)
    return item


def _find_tool(name: str, env: str) -> str | None:
    return os.environ.get(env) or shutil.which(name)


def _confirm(prompt: str) -> bool:
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


# ------------------------------------------------------------------ studio commands


def cmd_premises(args, given: Context | None) -> int:
    from svp.storytime.premises import premise_brief

    ctx = _get_ctx(args, given)
    print(premise_brief(ctx, Path(args.file), n=args.n))
    return 0


def cmd_brief(args, given: Context | None) -> int:
    """Print the script brief(s); each names the draft.json path Claude Code saves the script to."""
    from svp.core.io import read_model, write_json_atomic
    from svp.core.models import make_item_id
    from svp.storytime import premises as P
    from svp.storytime import stages
    from svp.storytime.models import Episode
    from svp.storytime.studio import ensure_item, needs_script
    from svp.storytime.writer import DRAFT_FILE, Idea, episode_brief, structures
    from svp.storytime.writer.episode import MAKE_STEP

    ctx = _get_ctx(args, given)
    path = Path(args.file)
    all_premises = P.read(path)
    taken = {p.slug for p in all_premises if p.slug}
    if args.slug:
        premise = next((p for p in all_premises if p.slug == args.slug), None)
        if premise is not None:
            item_ids = [ensure_item(ctx, path, premise, taken)]
        elif ctx.db.get_item(make_item_id(args.slug)) is not None:
            item_ids = [make_item_id(args.slug)]
        else:
            print(f"error: no premise or item with slug {args.slug!r}", file=sys.stderr)
            return 1
    else:
        todo = [p for p in all_premises if p.marked and not p.made]
        if not todo:
            print(f"nothing to script: no premise in {path} is marked [x] and not made yet")
            return 0
        item_ids = [i for i in (ensure_item(ctx, path, p, taken) for p in todo) if needs_script(ctx, i)]
        if not item_ids:
            print(f"nothing to script: every [x] premise in {path} not made yet already has a draft.json")
            return 0
    bible = stages.load_bible(ctx)
    for n, item_id in enumerate(item_ids):
        d = ctx.paths.item_dir(item_id)
        previous = read_model(d / "episode.json", Episode) if (d / "episode.json").is_file() else None
        item = ctx.db.get_item(item_id)
        after = MAKE_STEP
        if item is not None and item.status != "discovered":  # a remake of a made episode
            after = (f"Then run `svp retry {item_id} --from discovered --yes`, `svp run {item_id}` and "
                     f"`svp package {item_id}`. The write stage checks the draft first and lists anything to fix.")
        idea = read_model(d / "idea.json", Idea)
        # one structure per episode, kept once chosen (a remake keeps its episode's structure)
        keep = idea.structure or (previous.structure or structures.LEGACY if previous is not None else "")
        chosen = structures.choose(stages.recent_structures(ctx, exclude=item_id), keep).name
        if idea.structure != chosen:
            idea = idea.model_copy(update={"structure": chosen})
            write_json_atomic(d / "idea.json", idea)
        if n:
            print("\n" + "=" * 100 + "\n")
        print(episode_brief(bible, idea, (d / DRAFT_FILE).resolve(), previous=previous, note=args.note, after=after,
                            recent=stages.recent_outcomes(ctx, exclude=item_id), long_cut=ctx.settings.storytime.long_cut))
    return 0


def cmd_make(args, given: Context | None) -> int:
    from svp.storytime.studio import make

    ctx = _get_ctx(args, given)
    results = make(ctx, Path(args.file), Path(args.out), only=args.only)
    failed = [r for r in results if not r.ok]
    return 1 if failed else 0


def cmd_package(args, given: Context | None) -> int:
    from svp.storytime.package import package_episode

    ctx = _get_ctx(args, given)
    if _need_item(ctx, args.item_id) is None:
        return 1
    res = package_episode(ctx, args.item_id, Path(args.out))
    print(res.video)
    for note in res.notes:
        print(f"  note: {note}")
    return 0


def cmd_run(args, given: Context | None) -> int:
    from svp.storytime.studio import run_item

    ctx = _get_ctx(args, given)
    run_item(ctx, args.item_id, args.until)
    item = ctx.db.get_item(args.item_id)
    return 0 if item is not None and item.status == args.until else 1


# ------------------------------------------------------------------ maintenance commands


def cmd_status(args, given: Context | None) -> int:
    ctx = _get_ctx(args, given)
    rows = ctx.db.query("SELECT status, COUNT(*) AS n FROM items GROUP BY status ORDER BY status")
    print("Items by status:")
    for r in rows:
        print(f"  {r['status']:<12} {r['n']}")
    if not rows:
        print("  (none)")
    print("Last 5 errors:")
    rows = ctx.db.query("SELECT ts, item_id, stage, message FROM events WHERE level IN ('warn','error') ORDER BY id DESC LIMIT 5")
    for r in rows:
        print(f"  {r['ts']}  {r['item_id'] or '-'}  [{r['stage']}] {(r['message'] or '')[:100]}")
    if not rows:
        print("  (none)")
    return 0


def cmd_item(args, given: Context | None) -> int:
    ctx = _get_ctx(args, given)
    item = _need_item(ctx, args.item_id)
    if item is None:
        return 1
    print(json.dumps(item.model_dump(), indent=2))
    print("Events:")
    for r in ctx.db.query("SELECT ts, stage, from_status, to_status, level, message FROM events WHERE item_id = ? ORDER BY id",
                          (item.item_id,)):
        move = f"{r['from_status'] or '-'} -> {r['to_status']}" if r["to_status"] else ""
        print(f"  {r['ts']} [{r['level']}] {r['stage']} {move} {r['message']}".rstrip())
    return 0


def cmd_retry(args, given: Context | None) -> int:
    ctx = _get_ctx(args, given)
    item = _need_item(ctx, args.item_id)
    if item is None:
        return 1
    target = args.from_status
    if target not in PIPELINE_ORDER:
        print(f"error: --from must be one of {', '.join(PIPELINE_ORDER)}", file=sys.stderr)
        return 1
    if item.status in PIPELINE_ORDER and PIPELINE_ORDER.index(target) >= PIPELINE_ORDER.index(item.status):
        print(f"error: {item.status!r} can only move back to an earlier status", file=sys.stderr)
        return 1
    if not args.yes and not _confirm(f"Move {item.item_id} from {item.status} to {target}?"):
        print("aborted")
        return 1
    ctx.db.transition(item.item_id, item.status, target, f"manual retry from {item.status}", stage="cli")
    print(f"{item.item_id}: {item.status} -> {target}")
    return 0


def cmd_skip(args, given: Context | None) -> int:
    ctx = _get_ctx(args, given)
    item = _need_item(ctx, args.item_id)
    if item is None:
        return 1
    if item.status == "skipped":
        print("error: item is already skipped", file=sys.stderr)
        return 1
    ctx.db.transition(item.item_id, item.status, "skipped", args.reason, stage="cli")
    print(f"{item.item_id}: {item.status} -> skipped")
    return 0


def cmd_doctor(args, given: Context | None) -> int:
    ctx = _get_ctx(args, given)
    problems = 0

    def line(ok: bool | None, label: str, detail: str = "") -> None:
        nonlocal problems
        if ok is False:
            problems += 1
        print(f"[{ {True: 'OK  ', False: 'FAIL', None: 'WARN'}[ok] }] {label}" + (f": {detail}" if detail else ""))

    line(sys.version_info >= (3, 13), "python", sys.version.split()[0])
    for label, env, exe in (("node", "SVP_NODE", "node"), ("ffmpeg", "SVP_FFMPEG", "ffmpeg"), ("ffprobe", "SVP_FFPROBE", "ffprobe")):
        path = _find_tool(exe, env)
        line(bool(path), label, path or "not found")
    line((ctx.paths.code / "renderer" / "node_modules").is_dir(), "renderer/node_modules")
    blender = Path(ctx.settings.storytime.blender_exe)
    line(blender.is_file(), "blender", str(blender))
    line(importlib.util.find_spec("kokoro") is not None or None, "kokoro")
    line(importlib.util.find_spec("faster_whisper") is not None or None, "faster-whisper")
    return 1 if problems else 0


# ------------------------------------------------------------------ parser


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="svp", description="Storytime studio: premises -> episodes in finished/ (posting is manual)")
    p.add_argument("--root", help="data root holding config/ and data/ (default: the repository, or $SVP_HOME)")
    p.add_argument("--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("premises", help="print the brief for pitching premises into premises.md")
    pr.add_argument("-n", type=int, default=5, help="how many premises (default 5)")
    pr.add_argument("--file", default=str(PREMISES_FILE))
    pr.set_defaults(fn=cmd_premises)

    br = sub.add_parser("brief", help="print the script brief for [x] premises without a script (or one slug)")
    br.add_argument("slug", nargs="?", help="one premise or item slug (also a remake of a made episode)")
    br.add_argument("--note", help="what to change, for a remake")
    br.add_argument("--file", default=str(PREMISES_FILE))
    br.set_defaults(fn=cmd_brief)

    mk = sub.add_parser("make", help="script, voice, render and package every [x] premise not made yet")
    mk.add_argument("--file", default=str(PREMISES_FILE))
    mk.add_argument("--out", default=str(OUTPUT_DIR))
    mk.add_argument("--only", help="make only this premise slug")
    mk.set_defaults(fn=cmd_make)

    pk = sub.add_parser("package", help="(re)write finished/NNN-<slug>.mp4/.png and its captions.txt section")
    pk.add_argument("item_id")
    pk.add_argument("--out", default=str(OUTPUT_DIR))
    pk.set_defaults(fn=cmd_package)

    rn = sub.add_parser("run", help="run the remaining stages of one item (no packaging)")
    rn.add_argument("item_id")
    rn.add_argument("--until", default="rendered", choices=PIPELINE_ORDER[1:])
    rn.set_defaults(fn=cmd_run)

    sub.add_parser("status", help="items per status and recent errors").set_defaults(fn=cmd_status)
    it = sub.add_parser("item", help="show one item and its events")
    it.add_argument("item_id")
    it.set_defaults(fn=cmd_item)
    rt = sub.add_parser("retry", help="move an item back to an earlier status to redo work (--from)")
    rt.add_argument("item_id")
    rt.add_argument("--from", dest="from_status", required=True, choices=PIPELINE_ORDER)
    rt.add_argument("--yes", action="store_true")
    rt.set_defaults(fn=cmd_retry)
    sk = sub.add_parser("skip", help="drop an item")
    sk.add_argument("item_id")
    sk.add_argument("--reason", default="skipped by owner")
    sk.set_defaults(fn=cmd_skip)
    sub.add_parser("doctor", help="check the tools").set_defaults(fn=cmd_doctor)
    return p


def main(argv: Sequence[str] | None = None, *, ctx: Context | None = None) -> int:
    """Entry point. ``ctx`` lets tests inject a prebuilt Context."""
    args = build_parser().parse_args(argv)
    fn: Callable[[argparse.Namespace, Context | None], int] = args.fn
    from svp.core.errors import PermanentError

    try:
        return int(fn(args, ctx) or 0)
    except PermanentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
