"""One GPU job at a time on this machine (PLAN D25).

Kokoro, Blender and Remotion share one 8 GB laptop GPU; two heavy jobs at once (say two ``svp`` runs) can run out of
memory. ``gpu_lock()`` is a cross-process file lock at ``<temp dir>/svp-gpu.lock``. It waits up to ``timeout_s`` and
then raises :class:`GpuBusy` (a RetryableError).
"""

from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .errors import RetryableError

LOCK_PATH = Path(tempfile.gettempdir()) / "svp-gpu.lock"


class GpuBusy(RetryableError):
    """Another process held the GPU lock for longer than the wait allowed."""


def _try_lock(fh) -> bool:
    if os.name == "nt":
        import msvcrt

        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl

    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fh) -> None:
    if os.name == "nt":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def gpu_lock(timeout_s: float = 1800.0, poll_s: float = 2.0, path: Path | None = None) -> Iterator[None]:
    """Hold the machine-wide GPU lock for the ``with`` block."""
    p = Path(path) if path is not None else LOCK_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    fh = open(p, "a+b")  # noqa: SIM115 - held for the block
    try:
        deadline = time.monotonic() + timeout_s
        while not _try_lock(fh):
            if time.monotonic() >= deadline:
                raise GpuBusy(f"GPU busy for over {timeout_s:.0f}s ({p})")
            time.sleep(poll_s)
        try:
            yield
        finally:
            _unlock(fh)
    finally:
        fh.close()
