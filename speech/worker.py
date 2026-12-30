"""Speech helper for ``svp`` (src/audio/speech.rs starts it): Kokoro and faster-whisper behind JSON lines.

One request per stdin line, one reply per stdout line, until stdin closes:

``{"op": "speak", "text", "voice", "speed", "out"}``  writes raw little-endian float32 mono samples to ``out`` ->
``{"ok": true, "sample_rate", "words": [[word, start_s, end_s], ...] | null}``
``{"op": "recognize", "wav"}``  -> ``{"ok": true, "words": [[word, start_s, end_s], ...]}``

A failure is ``{"ok": false, "error", "permanent"}``. The models load on first use and stay loaded.
"""

from __future__ import annotations

import json
import logging
import os
import sys


def handle(req: dict, engines: dict) -> dict:
    if req["op"] == "speak":
        if "tts" not in engines:
            from tts import KokoroEngine

            engines["tts"] = KokoroEngine()
        audio, rate, words = engines["tts"].synthesize(req["text"], req["voice"], req["speed"])
        audio.astype("<f4").tofile(req["out"])
        return {"ok": True, "sample_rate": rate, "words": words}
    if req["op"] == "recognize":
        import asr

        res = asr.transcribe_file(req["wav"], "small.en", "auto", language="en", vad_filter=False)
        return {"ok": True, "words": [[w["word"], w["start"], w["end"]] for w in res.words()]}
    raise ValueError(f"unknown op {req['op']!r}")


def main() -> None:
    # Libraries print to stdout; keep the real one for replies and send everything else to stderr.
    replies = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("svp").setLevel(logging.INFO)
    engines: dict = {}
    for line in sys.stdin:
        try:
            reply = handle(json.loads(line), engines)
        except Exception as exc:  # noqa: BLE001 - reported to svp, which decides
            permanent = type(exc).__name__ == "PermanentError"
            reply = {"ok": False, "error": str(exc) if permanent else repr(exc), "permanent": permanent}
        replies.write(json.dumps(reply) + "\n")
        replies.flush()


if __name__ == "__main__":
    main()
