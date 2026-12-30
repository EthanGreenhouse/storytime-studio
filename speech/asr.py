"""faster-whisper wrapper: lazy per-process model singleton with CUDA -> CPU fallback.

Windows CUDA needs the ``nvidia-cublas-cu12`` and ``nvidia-cudnn-cu12`` pip wheels; their DLL
folders are added to the loader path here. Any CUDA/cuDNN failure falls back to CPU int8.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("svp.audio.asr")

_LOCK = threading.Lock()
_MODELS: dict[tuple[str, str], Any] = {}
_CUDA_BROKEN = False
_DLL_DIRS_ADDED = False


@dataclass
class AsrResult:
    """Transcription result with word timings."""

    language: str
    segments: list[dict[str, Any]]  # {"start","end","text","words":[{"start","end","word","prob"}]}
    engine: str
    text: str = field(default="")
    language_probability: float | None = None

    def words(self) -> list[dict[str, Any]]:
        """Flat word list."""
        return [w for s in self.segments for w in s["words"]]


def _add_nvidia_dll_dirs() -> None:
    """Make pip-installed cuBLAS/cuDNN DLLs findable on Windows."""
    global _DLL_DIRS_ADDED
    if _DLL_DIRS_ADDED or sys.platform != "win32":
        return
    _DLL_DIRS_ADDED = True
    for entry in sys.path:
        nv = Path(entry) / "nvidia"
        if nv.is_dir():
            for bindir in nv.glob("*/bin"):
                try:
                    os.add_dll_directory(str(bindir))
                except OSError:
                    pass
                os.environ["PATH"] = str(bindir) + os.pathsep + os.environ.get("PATH", "")


def _import_whisper() -> Any:
    """Import ``WhisperModel``; stub PyAV if its DLL is blocked (we always pass decoded arrays)."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        if "DLL load failed" not in str(exc) and "av" not in (exc.name or ""):
            raise
        import types

        for name in [m for m in sys.modules if m == "av" or m.startswith("av.") or m.startswith("faster_whisper")]:
            del sys.modules[name]
        sys.modules["av"] = types.ModuleType("av")
        log.warning("PyAV could not be loaded (%s); using a stub (audio is decoded here, not by PyAV)", exc)
        from faster_whisper import WhisperModel
    return WhisperModel


def _load(model_name: str, device: str, compute_type: str) -> Any:
    WhisperModel = _import_whisper()

    return WhisperModel(model_name, device=device, compute_type=compute_type)


def _get_model(model_name: str, device: str) -> tuple[Any, str, str]:
    """Return ``(model, device, compute_type)`` honoring the cached CUDA failure state."""
    global _CUDA_BROKEN
    _add_nvidia_dll_dirs()
    want_cuda = device in ("auto", "cuda") and not _CUDA_BROKEN
    with _LOCK:
        if want_cuda:
            key = (model_name, "cuda")
            if key in _MODELS:
                return _MODELS[key], "cuda", "float16"
            try:
                _MODELS[key] = _load(model_name, "cuda", "float16")
                log.info("faster-whisper %s loaded on CUDA float16", model_name)
                return _MODELS[key], "cuda", "float16"
            except Exception as exc:  # noqa: BLE001 - CUDA/cuDNN load errors vary by platform
                if device == "cuda":
                    log.warning("CUDA requested but unavailable (%s); falling back to CPU", exc)
                else:
                    log.info("CUDA unavailable (%s); using CPU int8", exc)
                _CUDA_BROKEN = True
        key = (model_name, "cpu")
        if key not in _MODELS:
            _MODELS[key] = _load(model_name, "cpu", "int8")
            log.info("faster-whisper %s loaded on CPU int8", model_name)
        return _MODELS[key], "cpu", "int8"


def _run(model: Any, wav: Path, language: str | None, vad: bool) -> tuple[str, float | None, list[dict[str, Any]]]:
    import soundfile as sf

    samples, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    samples = samples.mean(axis=1)
    if sr != 16000:
        import soxr

        samples = soxr.resample(samples, sr, 16000)
    segments_iter, info = model.transcribe(
        samples, word_timestamps=True, vad_filter=vad, language=language, beam_size=5
    )
    segments: list[dict[str, Any]] = []
    for seg in segments_iter:  # generator: CUDA errors can surface here
        words = [
            {"start": float(w.start), "end": float(w.end), "word": w.word.strip(),
             "prob": None if w.probability is None else float(min(max(w.probability, 0.0), 1.0))}
            for w in (seg.words or [])
            if w.word.strip()
        ]
        segments.append({"start": float(seg.start), "end": float(seg.end), "text": seg.text.strip(), "words": words})
    prob = getattr(info, "language_probability", None)
    return info.language, (None if prob is None else float(prob)), segments


def transcribe_file(wav: Path, model_name: str, device: str = "auto", *, language: str | None = None,
                    vad_filter: bool = True) -> AsrResult:
    """Transcribe ``wav`` with word timestamps. CUDA failures at load or inference fall back to CPU."""
    global _CUDA_BROKEN
    model, dev, ctype = _get_model(model_name, device)
    try:
        lang, prob, segments = _run(model, wav, language, vad_filter)
    except Exception as exc:  # noqa: BLE001
        if dev != "cuda":
            raise
        log.warning("CUDA inference failed (%s); retrying on CPU int8", exc)
        _CUDA_BROKEN = True
        model, dev, ctype = _get_model(model_name, "cpu")
        lang, prob, segments = _run(model, wav, language, vad_filter)
    text = " ".join(s["text"] for s in segments).strip()
    return AsrResult(language=lang, segments=segments, engine=f"faster-whisper:{model_name}:{dev}:{ctype}", text=text,
                     language_probability=prob)
