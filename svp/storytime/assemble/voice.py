"""Storytime voice: one Kokoro synth per script line -> ``voice.wav`` + ``voice.json`` (:class:`VoiceTrack`).

Each line is spoken in its speaker's voice (narrator = bible narrator voice, characters and guests = their
CharacterSpec), or with ``bible.one_voice`` every line in the narrator's voice, storytime style. Lines play back to back
with ``pause_after_s`` of silence between them, after a short lead-in of silence.
Word timings come from the engine (Kokoro KPipeline); without them the line is aligned with whisper, and if that is
unavailable too the words are spread evenly. Every line and the whole track are loudness-normalised (~-16 LUFS).

CLI: ``python -m svp.storytime.assemble.voice --samples <out_dir>`` renders the same two lines in every catalog voice;
``--episode ep.json --bible bible.yaml --out <item_dir>`` synthesizes an episode.
"""

from __future__ import annotations

import argparse
import logging
import tempfile
from collections.abc import Callable
from pathlib import Path

import numpy as np

from svp.audio import align, normalize, postprocess
from svp.audio.levels import integrated_lufs
from svp.audio.tts import TTSEngine, get_engine
from svp.core.config import StorytimeSettings
from svp.core.errors import PermanentError, RetryableError
from svp.core.gpu_lock import gpu_lock
from svp.core.io import write_json_atomic
from svp.storytime import catalog as C
from svp.storytime.models import Episode, LineTime, SeriesBible, VoiceTrack, WordTime

log = logging.getLogger("svp.storytime.voice")

SAMPLE_RATE = 24000
LEAD_IN_S = 0.25
TARGET_LUFS = -16.0
SAMPLE_TEXT = "At Hollis State, every time you lie, your GPA drops a tenth of a point. Brody has a 0.3."

Aligner = Callable[[np.ndarray, int, str], list[tuple[str, float, float]]]


def voice_for(speaker: str, episode: Episode, bible: SeriesBible) -> tuple[str, float]:
    """``(kokoro voice, speed)`` for a line speaker.

    With ``bible.one_voice`` the narrator voices every line; the speaker must still be known (it drives the mouths).
    """
    narrator = bible.narrator_voice, bible.narrator_speed
    if speaker == "narrator":
        return narrator
    for c in [*bible.cast, *episode.guests]:
        if c.id == speaker:
            return narrator if bible.one_voice else (c.voice, c.speed)
    raise PermanentError(f"line speaker {speaker!r} is not the narrator, in the cast or a guest")


def _asr_times(audio: np.ndarray, sr: int, text: str) -> list[tuple[str, float, float]]:
    """Forced-alignment fallback: whisper word times for one line (empty list when whisper is unavailable)."""
    try:
        from svp.audio import asr

        with tempfile.TemporaryDirectory(prefix="svp_story_voice_") as tmp:
            wav = Path(tmp) / "line.wav"
            postprocess.write_wav(wav, audio, sr)
            res = asr.transcribe_file(wav, "small.en", "auto", language="en", vad_filter=False)
        return [(w["word"], w["start"], w["end"]) for w in res.words()]
    except Exception as exc:  # noqa: BLE001 - any ASR problem just means an even spread
        log.warning("ASR alignment unavailable (%r); spreading words evenly", exc)
        return []


def synth_line(engine: TTSEngine, text: str, voice: str, speed: float, *, aligner: Aligner | None = None,
               sr: int = SAMPLE_RATE) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """One line -> ``(trimmed, loudness-normalised mono audio at sr, [(script_word, start_s, end_s)])``."""
    script = normalize.to_spoken(text)
    if not script:
        raise PermanentError(f"line has no speakable words: {text!r}")
    audio, eng_sr, word_times = engine.synthesize(normalize.spoken_text(script), voice, speed)
    audio = postprocess.resample(np.asarray(audio, dtype=np.float32).reshape(-1), eng_sr, sr)
    trimmed, offset = postprocess.trim_silence(audio, sr)
    trimmed = postprocess.normalize_loudness(trimmed, sr, TARGET_LUFS)
    duration = len(trimmed) / sr
    if duration <= 0:
        raise PermanentError(f"TTS produced silence for {text[:60]!r}")
    if word_times is None:
        timed = (aligner or _asr_times)(trimmed, sr, text)
    else:
        timed = [(w, s - offset, e - offset) for w, s, e in word_times]
    return trimmed, align.align_to_script(script, timed, duration)


def build_track(pieces: list[tuple[np.ndarray, list[tuple[str, float, float]]]], episode: Episode,
                sr: int = SAMPLE_RATE) -> tuple[np.ndarray, VoiceTrack]:
    """Lay synthesized lines on a timeline (lead-in, line, ``pause_after_s``, ...) and normalise the whole track."""
    chunks: list[np.ndarray] = [np.zeros(int(LEAD_IN_S * sr), dtype=np.float32)]
    cursor = len(chunks[0])
    lines: list[LineTime] = []
    for ln, (audio, words) in zip(episode.lines, pieces, strict=True):
        start = cursor / sr
        chunks.append(audio)
        cursor += len(audio)
        lines.append(LineTime(
            index=ln.index, speaker=ln.speaker, start_s=round(start, 4), end_s=round(cursor / sr, 4),
            words=[WordTime(word=w, start_s=round(start + s, 4), end_s=round(start + e, 4)) for w, s, e in words]))
        if ln is not episode.lines[-1]:
            gap = np.zeros(int(ln.pause_after_s * sr), dtype=np.float32)
            chunks.append(gap)
            cursor += len(gap)
    track = np.concatenate(chunks)
    track = postprocess.normalize_loudness(track, sr, TARGET_LUFS)
    return track, VoiceTrack(audio="voice.wav", duration_s=round(len(track) / sr, 4), lines=lines)


def synthesize(item_dir: Path, episode: Episode, bible: SeriesBible, settings: StorytimeSettings | None = None, *,
               engine: TTSEngine | None = None, aligner: Aligner | None = None) -> VoiceTrack:
    """Write ``voice.wav`` and ``voice.json`` into ``item_dir`` and return the :class:`VoiceTrack`.

    With no ``engine`` the process-wide Kokoro engine runs inside ``gpu_lock()``; a passed engine (tests) does not lock.
    """
    item_dir = Path(item_dir)
    plan = [(ln, *voice_for(ln.speaker, episode, bible)) for ln in episode.lines]

    def run() -> list[tuple[np.ndarray, list[tuple[str, float, float]]]]:
        eng = engine or get_engine()
        return [synth_line(eng, ln.text, v, sp, aligner=aligner) for ln, v, sp in plan]

    try:
        if engine is None:
            with gpu_lock():
                pieces = run()
        else:
            pieces = run()
    except (PermanentError, RetryableError):
        raise
    except Exception as exc:  # noqa: BLE001
        raise RetryableError(f"voice synthesis failed: {exc!r}") from exc
    track, vt = build_track(pieces, episode)
    postprocess.write_wav(item_dir / vt.audio, track, SAMPLE_RATE)
    write_json_atomic(item_dir / "voice.json", vt.model_dump(mode="json"))
    log.info("voice: %d lines, %.1fs, %.1f LUFS", len(vt.lines), vt.duration_s, integrated_lufs(track, SAMPLE_RATE))
    return vt


def render_samples(out_dir: Path, *, engine: TTSEngine | None = None, text: str = SAMPLE_TEXT,
                   speed: float = 1.08, voices: list[str] | None = None) -> list[Path]:
    """Say ``text`` in every catalog voice: ``<out_dir>/<voice>.wav`` (the owner picks a narrator from these)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    names = voices or list(C.VOICES)

    def run() -> list[Path]:
        eng = engine or get_engine()
        paths = []
        for v in names:
            audio, _ = synth_line(eng, text, v, speed, aligner=lambda *_: [])
            p = out_dir / f"{v}.wav"
            postprocess.write_wav(p, audio, SAMPLE_RATE)
            paths.append(p)
            print(f"{v:10s} {C.VOICES.get(v, ''):22s} {len(audio) / SAMPLE_RATE:.1f}s -> {p}")
        return paths

    if engine is None:
        with gpu_lock():
            return run()
    return run()


def main(argv: list[str] | None = None) -> None:
    import json

    import yaml

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--samples", type=Path, help="render the sample lines in every catalog voice into this folder")
    ap.add_argument("--episode", type=Path, help="episode.json to synthesize")
    ap.add_argument("--bible", type=Path, help="series bible yaml (with --episode)")
    ap.add_argument("--out", type=Path, help="item dir for voice.wav / voice.json (with --episode)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    if a.samples:
        render_samples(a.samples)
    if a.episode:
        if not (a.bible and a.out):
            ap.error("--episode needs --bible and --out")
        ep = Episode.model_validate_json(a.episode.read_text(encoding="utf-8"))
        bible = SeriesBible.model_validate(yaml.safe_load(a.bible.read_text(encoding="utf-8")))
        a.out.mkdir(parents=True, exist_ok=True)
        vt = synthesize(a.out, ep, bible, StorytimeSettings())
        print(json.dumps({"duration_s": vt.duration_s, "lines": len(vt.lines)}))
    if not (a.samples or a.episode):
        ap.print_help()


if __name__ == "__main__":
    main()
