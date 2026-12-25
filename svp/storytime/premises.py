"""premises.md: premise options the owner picks from (PLAN D56).

``svp premises`` prints a brief; Claude Code follows it and appends a dated section of pitched premises (PLAN D57,
no API call); the owner marks the wanted ones ``[x]`` (and may edit a
title, Rule, Story or Shape line, or add a premise of their own in the same shape); ``svp make`` scripts, renders and packages
only the marked ones and then tags each line ``— made → output/...`` so it never runs twice.

An entry::

    - [ ] **Your roommate says he's locking in** `roommate-locking-in`
      Rule: Your roommate Brody says he's locking in for finals.
      Story: Brody studies for fourteen minutes a day and still gets an A.
      Shape: week

The slug in backticks is the item's id (``story_<slug>``); a premise without one gets it on its first ``make``.
``Shape`` (optional, PLAN D59) names a :mod:`svp.storytime.writer.structures` entry; without it ``svp brief`` picks
the least recently used one. Older entries say ``Week:`` instead of ``Story:``; both are read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from svp.core import Context
from svp.core.errors import PermanentError
from svp.storytime import stages
from svp.storytime.writer import prompts
from svp.storytime.writer.ideas import Idea

HEADER = """# Premises

Mark the premises you want with [x], then run `svp make`. Only marked premises get scripted and rendered.
You can edit a title, Rule, Story or Shape line first, or add your own premise in the same shape (the `slug` is optional).
"""

MADE_MARK = "— made"
_ENTRY = re.compile(r"^- \[(?P<mark>[ xX])\]\s+\*\*(?P<title>.+?)\*\*\s*(?:`(?P<slug>[a-z0-9-]+)`)?(?P<rest>.*)$")
_FIELD = re.compile(r"^\s+(?P<key>rule|story|week|logline|shape)\s*:\s*(?P<value>.*)$", re.IGNORECASE)
_STORY_KEYS = ("story", "week", "logline")


@dataclass
class Premise:
    title: str
    rule: str
    logline: str
    slug: str | None
    marked: bool
    made: bool
    line: int  # 0-based index of the "- [ ]" line in the file
    shape: str = ""  # D59: a structure name, "" = svp brief picks one

    def idea(self) -> Idea:
        return Idea(rule=self.rule, logline=self.logline or self.rule, title=self.title, structure=self.shape)


def parse(text: str) -> list[Premise]:
    """Every entry in a premises.md text (entries without a Rule line are skipped)."""
    lines = text.splitlines()
    out: list[Premise] = []
    i = 0
    while i < len(lines):
        m = _ENTRY.match(lines[i])
        if not m:
            i += 1
            continue
        fields: dict[str, str] = {}
        j = i + 1
        while j < len(lines) and (f := _FIELD.match(lines[j])):
            key = "story" if f["key"].lower() in _STORY_KEYS else f["key"].lower()
            fields[key] = " ".join(f["value"].split())
            j += 1
        if fields.get("rule"):
            out.append(Premise(title=" ".join(m["title"].split()), rule=fields["rule"], logline=fields.get("story", ""),
                               slug=m["slug"], marked=m["mark"] in "xX", made=MADE_MARK in m["rest"], line=i,
                               shape=fields.get("shape", "")))
        i = j
    return out


def read(path: Path) -> list[Premise]:
    return parse(path.read_text(encoding="utf-8")) if path.is_file() else []


def _free_slug(ctx: Context, title: str, taken: set[str]) -> str:
    """A slug unused in the DB and in premises.md."""
    base = stages.slugify(title)
    n = 1
    while True:
        slug = stages.free_slug(ctx, base if n == 1 else f"{base}-{n}")
        if slug not in taken:
            return slug
        n += 1


def entry(title: str, slug: str, rule: str, logline: str, shape: str = "") -> str:
    tail = f"  Shape: {shape}\n" if shape else ""
    return f"- [ ] **{title}** `{slug}`\n  Rule: {rule}\n  Story: {logline}\n{tail}"


def premise_brief(ctx: Context, path: Path, n: int = 5) -> str:
    """The brief Claude Code follows to pitch ``n`` premises into ``path`` (created with the header if missing).

    Lists the rules of recent episodes and every rule already in the file, so the new pitches don't repeat them."""
    path = Path(path)
    if not path.is_file():
        path.write_text(HEADER, encoding="utf-8")
    existing = read(path)
    avoid = stages._past_rules(ctx)
    avoid += [p.rule for p in existing if p.rule and p.rule not in avoid]
    bible = stages.load_bible(ctx)
    stamp = ctx.now().astimezone(ZoneInfo(ctx.settings.timezone)).strftime("%Y-%m-%d %H:%M")
    return "\n".join([
        f"# Premise brief: pitch {n} premises",
        "",
        f"Append ONE new section to {path.resolve()} (keep everything already in it), in exactly this shape:",
        "",
        f"## {stamp}",
        "",
        "- [ ] **<title>**",
        "  Rule: <rule>",
        "  Story: <one sentence: how it escalates and the twist>",
        "  Shape: <one structure name from the menu in the pitching rules>",
        "",
        f"one entry per pitch, {n} entries, a blank line between entries. No slug: `svp make` assigns it. "
        "Leave every box unchecked; the owner marks the ones they want.",
        "",
        "## Pitching rules",
        prompts.ideas_system_prompt(bible),
        "",
        prompts.ideas_user(n, avoid),
    ])


def _rewrite_line(path: Path, premise: Premise, new_line: str) -> None:
    """Replace the premise's checkbox line, found again by slug or title (the owner may have edited the file)."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    for i, line in enumerate(lines):
        m = _ENTRY.match(line.rstrip("\r\n"))
        if m and ((premise.slug and m["slug"] == premise.slug) or (not m["slug"] and m["title"].strip() == premise.title)):
            ending = line[len(line.rstrip("\r\n")):] or "\n"
            lines[i] = new_line + ending
            path.write_text("".join(lines), encoding="utf-8")
            return
    raise PermanentError(f"premise {premise.title!r} is no longer in {path}")


def assign_slug(ctx: Context, path: Path, premise: Premise, taken: set[str]) -> str:
    """Give a hand-written premise its slug (written back into the file) and return it."""
    if premise.slug:
        return premise.slug
    slug = _free_slug(ctx, premise.title, taken)
    mark = "x" if premise.marked else " "
    _rewrite_line(path, premise, f"- [{mark}] **{premise.title}** `{slug}`")
    premise.slug = slug
    return slug


def mark_made(path: Path, premise: Premise, where: str) -> None:
    """Tag the premise ``— made → <where>`` so later runs skip it."""
    _rewrite_line(path, premise, f"- [x] **{premise.title}** `{premise.slug}` {MADE_MARK} → {where}")
