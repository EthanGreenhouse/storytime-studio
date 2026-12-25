"""Text-to-speech: Kokoro-82M behind a small engine interface (tests swap in a fake engine)."""

from __future__ import annotations

import logging
import os
import re
import threading
from abc import ABC, abstractmethod
from typing import Any

import numpy as np

from svp.core.errors import PermanentError

log = logging.getLogger("svp.audio.tts")

WordTimes = list[tuple[str, float, float]]


class TTSEngine(ABC):
    """Text-to-speech engine."""

    name: str
    sample_rate: int

    @abstractmethod
    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int, WordTimes | None]:
        """Return ``(float32 mono samples, sample_rate, word_times | None)``.

        ``word_times`` is ``[(word, start_s, end_s), ...]`` for the spoken text when the engine
        exposes timings, otherwise ``None`` (the caller then aligns using ASR).
        """


def _tts_device(torch: Any) -> str:
    """``SVP_TTS_DEVICE`` = cpu | cuda | auto (default auto)."""
    want = os.environ.get("SVP_TTS_DEVICE", "auto").lower()
    if want in ("cpu", "cuda"):
        return want
    return "cuda" if torch.cuda.is_available() else "cpu"


class _LiteKokoro:
    """Kokoro without ``KPipeline``: eSpeak phonemes + ``KModel``, no token timestamps.

    ``kokoro/__init__`` imports ``misaki.en`` -> spaCy -> thinc, whose compiled extension may be
    blocked by Windows Application Control (Smart App Control). This path avoids that import chain
    by registering a bare ``kokoro`` package stub so ``kokoro.model`` loads without ``__init__``.
    """

    def __init__(self, repo_id: str) -> None:
        import importlib.util
        import sys
        import types

        import torch

        if "kokoro" not in sys.modules or not hasattr(sys.modules["kokoro"], "KModel"):
            spec = importlib.util.find_spec("kokoro")
            if spec is None or not spec.submodule_search_locations:
                raise ImportError("kokoro package not found")
            stub = types.ModuleType("kokoro")
            stub.__path__ = list(spec.submodule_search_locations)
            sys.modules["kokoro"] = stub
            sys.modules.pop("kokoro.model", None)
        from kokoro.model import KModel
        from misaki.espeak import EspeakG2P

        device = _tts_device(torch)
        self.repo_id = repo_id
        self.model = KModel(repo_id=repo_id).to(device).eval()
        self.g2p = EspeakG2P(language="en-us")
        self._voices: dict[str, Any] = {}
        self.device = device

    def _voice(self, name: str) -> Any:
        import torch
        from huggingface_hub import hf_hub_download

        if name not in self._voices:
            path = hf_hub_download(repo_id=self.repo_id, filename=f"voices/{name}.pt")
            self._voices[name] = torch.load(path, weights_only=True).to(self.device)
        return self._voices[name]

    @staticmethod
    def _split(text: str) -> list[str]:
        sentences = re.split(r"(?<=[.!?])\s+", text.strip())
        return [s for s in sentences if s]

    def chunks(self, text: str, voice: str, speed: float) -> list[np.ndarray]:
        import torch

        pack = self._voice(voice)
        out: list[np.ndarray] = []
        for sentence in self._split(text):
            ps, _ = self.g2p(sentence)
            ps = ps[:510]
            if not ps:
                continue
            with torch.no_grad():
                result = self.model(ps, pack[len(ps) - 1], speed, return_output=True)
            out.append(result.audio.detach().cpu().numpy().astype(np.float32).reshape(-1))
        return out


class KokoroEngine(TTSEngine):
    """Kokoro-82M, loaded once per process.

    Uses ``KPipeline(lang_code="a")`` (with token timestamps) when importable, otherwise the
    ``_LiteKokoro`` path (no timestamps; the caller aligns with ASR).
    """

    name = "kokoro-82m"
    sample_rate = 24000
    repo_id = "hexgrad/Kokoro-82M"

    def __init__(self) -> None:
        self._pipeline: Any = None
        self._lite: _LiteKokoro | None = None
        self._lock = threading.Lock()

    def _load(self) -> None:
        with self._lock:
            if self._pipeline is not None or self._lite is not None:
                return
            try:
                from kokoro import KPipeline

                import torch

                self._pipeline = KPipeline(lang_code="a", repo_id=self.repo_id, device=_tts_device(torch))
                log.info("Kokoro KPipeline loaded on %s", getattr(self._pipeline.model, "device", "cpu"))
            except (ImportError, OSError, SystemExit) as exc:
                # SystemExit: misaki/spaCy calls sys.exit when it cannot download en_core_web_sm.
                log.warning("KPipeline unavailable (%r); using eSpeak-based Kokoro path without timestamps", exc)
                try:
                    self._lite = _LiteKokoro(self.repo_id)
                except ImportError as exc2:
                    raise PermanentError(f"kokoro is not usable: {exc2}") from exc2
                log.info("Kokoro (lite) loaded on %s", self._lite.device)

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int, WordTimes | None]:
        self._load()
        if self._lite is not None:
            chunks = self._lite.chunks(text, voice, speed)
            if not chunks:
                raise PermanentError(f"Kokoro produced no audio for text {text[:60]!r}")
            return np.concatenate(chunks), self.sample_rate, None
        chunks_audio: list[np.ndarray] = []
        times: WordTimes = []
        offset = 0
        timed_any = False
        for result in self._pipeline(text, voice=voice, speed=speed, split_pattern=None):
            if result.audio is None:
                continue
            audio = result.audio.detach().cpu().numpy().astype(np.float32).reshape(-1)
            base = offset / self.sample_rate
            for tok in result.tokens or []:
                if tok.start_ts is not None and tok.end_ts is not None and any(c.isalnum() for c in tok.text):
                    times.append((tok.text, base + float(tok.start_ts), base + float(tok.end_ts)))
                    timed_any = True
            chunks_audio.append(audio)
            offset += len(audio)
        if not chunks_audio:
            raise PermanentError(f"Kokoro produced no audio for text {text[:60]!r}")
        return np.concatenate(chunks_audio), self.sample_rate, (times if timed_any else None)


_ENGINES: dict[str, TTSEngine] = {}
_ENGINES_LOCK = threading.Lock()


def get_engine() -> TTSEngine:
    """The process-wide Kokoro engine (loaded lazily, once)."""
    with _ENGINES_LOCK:
        if "kokoro" not in _ENGINES:
            _ENGINES["kokoro"] = KokoroEngine()
        return _ENGINES["kokoro"]
