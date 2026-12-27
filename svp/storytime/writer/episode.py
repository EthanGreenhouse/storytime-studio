"""Episode scripts written by Claude Code: no API call anywhere.

``episode_brief`` prints everything the writer needs (the writer rules, the series bible, the catalog, the worked
example, the request and the JSON schema). The Claude Code session reads it and saves one :class:`EpisodeDraft` as
``draft.json`` in the item folder. The ``write`` stage then calls ``episode_from_draft``, which runs the same
clean-up and validation the API writer used; anything still wrong comes back as a list of problems to fix in the
draft.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from svp.core.errors import PermanentError
from svp.storytime.models import Episode, SeriesBible

from . import prompts
from .draft import EpisodeDraft, emote_notes, find_problems, style_notes, to_episode
from .ideas import Idea

DRAFT_FILE = "draft.json"
WRITER = "claude-code"  # recorded in episode.json "model"


class NeedsScript(PermanentError):
    """The item has no draft.json yet: Claude Code has to write the script first (``svp brief``)."""


class DraftProblems(PermanentError):
    """draft.json exists but breaks the format rules; ``problems`` says what to fix."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("draft.json needs fixes:\n" + "\n".join(f"  - {p}" for p in problems))
        self.problems = problems


MAKE_STEP = "Then run `svp make`. It checks the draft first and lists anything to fix; fix draft.json and run it again."


def episode_brief(bible: SeriesBible, idea: Idea, draft_path: Path, *, previous: Episode | None = None,
                  note: str | None = None, after: str = MAKE_STEP, recent: list[str] | None = None,
                  long_cut: bool = False) -> str:
    """The full writing brief for one episode, as plain text for a Claude Code session; ``after`` is the next step."""
    schema = json.dumps(EpisodeDraft.model_json_schema(), separators=(",", ":"))
    return "\n".join([
        f"# Episode brief: {idea.title}",
        "",
        "You are the writer. Follow the writer rules and the request below, then save ONE JSON object that matches",
        f"the EpisodeDraft schema (UTF-8, no comments) to:\n  {draft_path}",
        after,
        "",
        "## Writer rules",
        prompts.system_prompt(bible),
        "",
        prompts.episode_user(bible, idea, previous=previous, revision_note=note, recent=recent, long_cut=long_cut),
        "",
        "## EpisodeDraft JSON schema",
        schema,
    ])


def episode_from_draft(raw: dict, item_id: str, bible: SeriesBible, *, revision: int = 0) -> tuple[Episode, list[str]]:
    """Validate a draft and build the Episode. Returns ``(episode, notes)``; raises :class:`DraftProblems`."""
    try:
        draft = EpisodeDraft.model_validate(raw)
    except ValidationError as exc:
        raise DraftProblems([f"draft.json does not match the EpisodeDraft schema: {exc}"]) from exc
    notes: list[str] = []
    built = to_episode(draft, item_id, bible, model=WRITER, prompt_version=prompts.PROMPT_VERSION,
                       revision=revision, notes=notes)
    episode, problems = find_problems(built, bible)
    if episode is None:
        raise DraftProblems(problems)
    return episode, notes + style_notes(built, bible) + emote_notes(episode)
