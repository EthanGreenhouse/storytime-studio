"""An episode idea (PLAN D25, D57): the world rule, a one-line escalation and a post title.

Claude Code pitches ideas into premises.md (``svp premises`` prints the brief); nothing here calls a model.
"""

from __future__ import annotations

from pydantic import BaseModel


class Idea(BaseModel):
    """One pitched episode: the world rule, a one-line escalation, a post title."""

    rule: str
    logline: str
    title: str
