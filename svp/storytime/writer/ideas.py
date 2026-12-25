"""An episode idea (PLAN D25, D57, D59): the world rule, a one-line story, a post title and its structure.

Claude Code pitches ideas into premises.md (``svp premises`` prints the brief); nothing here calls a model.
"""

from __future__ import annotations

from pydantic import BaseModel


class Idea(BaseModel):
    """One pitched episode: the world rule, a one-line story, a post title, and the structure ("" = not chosen yet)."""

    rule: str
    logline: str
    title: str
    structure: str = ""
