"""Error types shared by every stage (contracts/STUDIO.md section 6)."""

from __future__ import annotations


class SvpError(Exception):
    """Base class for all svp errors."""


class RetryableError(SvpError):
    """Transient failure (the GPU is busy, a tool timed out). Running the command again may work."""


class PermanentError(SvpError):
    """The item cannot proceed (corrupt media, schema violation after retry)."""


class InvalidTransition(SvpError):
    """Raised by ``Database.transition`` when the item is missing or in the wrong status."""
