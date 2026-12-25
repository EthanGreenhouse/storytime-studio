"""Animation plan for one shot (PLAN D28): pure Python, no Blender. ``scene_builder`` only applies the numbers.

For every frame of a shot (``frame_count = ceil(window * fps)``, frame k at ``start + k / fps``) and every character in it:

* ``mouth``  0 closed | 1 half | 2 open, from the character's own words (``timeline.word_mouth_states``); narrator lines
  never move a mouth,
* ``blink``  0/1, every 2.5-5 s, 2-3 frames,
* ``head``   ``[pitch, roll, yaw]`` degrees ADDED to the pose's neck rotation (+pitch = chin down),
* ``torso``  ``[pitch, roll, yaw]`` degrees added to the torso (+pitch = leans toward the camera),
* ``body``   ``[dx, dy, dz]`` metres added to the body (character space; dz up),
* ``breath`` fractional chest scale added to 1,
* ``arm``    ``[shoulder, elbow]`` degrees swing of one arm (``arm_side`` -1/+1, 0 = none) for the gesture motion.

Every channel is exactly 0 at frame 0, so frame 0 looks like the D26 still, and every signal is smooth (eased starts, no
steps), so nothing pops. Randomness is deterministic: ``crc32(item_id, shot, char)``.
"""

from __future__ import annotations

import math
import random
import zlib

from ..assemble.timeline import mouth_frames
from ..catalog import MOTIONS
from ..models import Episode, Shot, VoiceTrack

BLINK_FIRST_S = (0.6, 2.8)
BLINK_EVERY_S = (2.5, 5.0)
BLINK_FRAMES = (2, 3)

SEATED = {"sit", "typing", "sleep", "kneel", "cower"}
GESTURE_POSES = {"stand", "sit"}           # arms hang free (an arm swing would not drag a held prop along)
SPEAK_HOLD_S = 0.14                         # gaps between words shorter than this keep the head bob going

# bounds the tests (and the Blender side) rely on
BOUNDS = {"head": 35.0, "torso": 16.0, "body": 0.14, "breath": 0.03, "arm": 70.0}
CHANNELS = ("mouth", "blink", "head", "torso", "body", "breath", "arm")


def char_seed(item_id: str, shot_index: int, char_id: str) -> int:
    return zlib.crc32(f"{item_id}|{shot_index}|{char_id}".encode("utf-8"))


def frame_count(window: tuple[float, float], fps: int) -> int:
    return max(1, math.ceil(round((window[1] - window[0]) * fps, 6)))


# -- easing helpers --------------------------------------------------------------------------------------------------


def smooth(x: float) -> float:
    """Smoothstep 0..1."""
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)


def ramp(t: float, t0: float, dur: float) -> float:
    """0 before ``t0``, eases to 1 over ``dur`` seconds."""
    return smooth((t - t0) / dur) if dur > 0 else float(t >= t0)


def pulse(t: float, t0: float, rise: float, hold: float, fall: float) -> float:
    """Eased 0 -> 1 -> hold -> 0 window starting at ``t0``."""
    return ramp(t, t0, rise) * (1.0 - ramp(t, t0 + rise + hold, fall))


def wave(t: float, freq: float, phase: float = 0.0) -> float:
    """``sin(w t + p) - sin(p)``: a random-phase oscillation that is exactly 0 at t=0 (so frame 0 is the rest pose)."""
    return math.sin(math.tau * freq * t + phase) - math.sin(phase)


# -- channel builders ------------------------------------------------------------------------------------------------


class Track:
    """Per-frame channel values being summed up for one character."""

    def __init__(self, n: int):
        self.n = n
        self.head = [[0.0, 0.0, 0.0] for _ in range(n)]
        self.torso = [[0.0, 0.0, 0.0] for _ in range(n)]
        self.body = [[0.0, 0.0, 0.0] for _ in range(n)]
        self.breath = [0.0] * n
        self.arm = [[0.0, 0.0] for _ in range(n)]

    def add(self, name: str, k: int, *vals: float) -> None:
        col = getattr(self, name)
        if name == "breath":
            col[k] += vals[0]
            return
        row = col[k]
        for i, v in enumerate(vals):
            row[i] += v


def idle(tr: Track, rng: random.Random, times: list[float], amp: float = 1.0) -> None:
    """Breathing, slow sway, and an occasional head tilt (2-5 deg, eased in, held, eased out)."""
    pb, ps, py = rng.uniform(3.0, 4.0), rng.uniform(4.4, 6.2), rng.uniform(5.5, 8.0)
    ph = [rng.uniform(0, math.tau) for _ in range(3)]
    events, t = [], rng.uniform(0.5, 1.6)
    horizon = times[-1] + 1.0 if times else 0.0
    while t < horizon:
        events.append((t, rng.uniform(1.4, 2.3), rng.choice((-1, 1)) * rng.uniform(2.0, 5.0)))
        t += rng.uniform(2.6, 4.6)
    for k, t in enumerate(times):
        tr.add("breath", k, 0.011 * amp * (wave(t, 1 / pb, ph[0]) * 0.5))
        sway = wave(t, 1 / ps, ph[1])
        tr.add("torso", k, 0.5 * amp * wave(t, 1 / (ps * 0.8), ph[2]), 1.1 * amp * sway, 0.0)
        tr.add("body", k, 0.012 * amp * sway, 0.0, 0.004 * amp * wave(t, 1 / pb, ph[0]))
        tr.add("head", k, 0.5 * amp * wave(t, 1 / py, ph[1]), 0.0, 1.2 * amp * wave(t, 1 / py, ph[2]))
        for t0, dur, a in events:
            e = pulse(t, t0, dur * 0.35, dur * 0.3, dur * 0.35)
            if e:
                tr.add("head", k, 0.0, a * e * amp, 0.45 * a * e * amp)


def speaking_envelope(times: list[float], words: list[tuple[float, float]]) -> list[float]:
    """0..1, smoothed: 1 while the character is mid-speech (short gaps bridged), eases in/out over ~0.15 s."""
    env, cur = [], 0.0
    prev_t = None
    for t in times:
        on = any(s - 0.04 <= t <= e + SPEAK_HOLD_S for s, e in words)
        dt = (t - prev_t) if prev_t is not None else 0.0
        target = 1.0 if on else 0.0
        a = 1.0 - math.exp(-dt / 0.09) if dt > 0 else 0.0
        cur += (target - cur) * a
        env.append(cur)
        prev_t = t
    return env


def talk_bob(tr: Track, times: list[float], env: list[float], rng: random.Random) -> None:
    f = rng.uniform(2.3, 3.0)
    for k, t in enumerate(times):
        e = env[k]
        if e <= 1e-4:
            continue
        w = math.sin(math.tau * f * t)
        tr.add("head", k, 1.44 * e * w, 0.6 * e * math.sin(math.tau * f * 0.5 * t), 0.96 * e * math.sin(math.tau * 0.45 * f * t))
        tr.add("body", k, 0.0, 0.0, 0.0042 * e * w)
        tr.add("torso", k, 0.3 * e * w, 0.0, 0.0)


def motion_nod(tr, rng, times, T, seated):
    t0 = rng.uniform(0.25, 0.5)
    for k, t in enumerate(times):
        v = 0.0
        for j in range(int(T / 2.6) + 1):
            for n in range(2):
                s = t0 + j * 2.6 + n * 0.62
                if s <= t <= s + 0.52:
                    v = max(v, 0.5 - 0.5 * math.cos(math.tau * (t - s) / 0.52))
        tr.add("head", k, 11.0 * v, 0.0, 0.0)
        tr.add("torso", k, 1.4 * v, 0.0, 0.0)


def motion_shake(tr, rng, times, T, seated):
    t0 = rng.uniform(0.2, 0.4)
    for k, t in enumerate(times):
        v = 0.0
        for j in range(int(T / 2.8) + 1):
            s = t0 + j * 2.8
            if s <= t <= s + 1.7:
                u = (t - s) / 1.7
                v += math.sin(math.tau * 2.5 * u) * math.sin(math.pi * u)   # 2.5 swings, faded at both ends
        tr.add("head", k, 0.0, 2.0 * v, 15.0 * v)
        tr.add("torso", k, 0.0, 0.0, 2.0 * v)


def motion_tilt(tr, rng, times, T, seated):
    sign = rng.choice((-1, 1))
    for k, t in enumerate(times):
        e = ramp(t, 0.15, 0.5)
        tr.add("head", k, 1.5 * e, sign * 11.0 * e, sign * 3.0 * e)
        tr.add("torso", k, 0.0, sign * 1.5 * e, 0.0)


def motion_bounce(tr, rng, times, T, seated):
    f = rng.uniform(1.6, 1.9)
    amp = 0.4 if seated else 1.0
    for k, t in enumerate(times):
        e = ramp(t, 0.0, 0.35)
        hop = abs(math.sin(math.pi * f * t))
        tr.add("body", k, 0.0, 0.0, 0.055 * amp * e * hop)
        tr.add("torso", k, 1.5 * e * math.sin(math.tau * f * t), 0.0, 0.0)
        tr.add("head", k, 0.0, 2.5 * e * math.sin(math.pi * f * t), 0.0)
        tr.add("breath", k, 0.008 * e * (hop - 0.64))


def motion_slump(tr, rng, times, T, seated):
    for k, t in enumerate(times):
        e = ramp(t, 0.1, 0.9)
        tr.add("head", k, 21.0 * e, 0.0, 0.0)
        tr.add("torso", k, 7.0 * e, 0.0, 0.0)
        tr.add("body", k, 0.0, 0.0, -0.03 * e if seated else -0.055 * e)
        tr.add("breath", k, -0.006 * e)


def motion_tremble(tr, rng, times, T, seated):
    for k, t in enumerate(times):
        e = ramp(t, 0.0, 0.3)
        a = (1.0 if k % 2 else -1.0) * rng.uniform(0.6, 1.0) * e
        b = rng.uniform(-1.0, 1.0) * e
        tr.add("body", k, 0.007 * a, 0.0, 0.003 * b)
        tr.add("torso", k, 0.0, 0.7 * a, 0.0)
        tr.add("head", k, 0.4 * b, 1.0 * -a, 0.5 * b)


def motion_look_around(tr, rng, times, T, seated):
    sign = rng.choice((-1, 1))
    per = rng.uniform(3.0, 3.6)
    for k, t in enumerate(times):
        e = ramp(t, 0.0, 0.6)
        w = math.sin(math.tau * t / per)
        tr.add("head", k, 0.0, 0.0, sign * 24.0 * e * w)
        tr.add("torso", k, 0.0, 0.0, sign * 4.0 * e * w)
        tr.add("head", k, -1.0 * e * abs(w), 0.0, 0.0)


def motion_lean_in(tr, rng, times, T, seated):
    for k, t in enumerate(times):
        e = ramp(t, 0.1, 0.9)
        tr.add("torso", k, 8.0 * e, 0.0, 0.0)
        tr.add("head", k, -3.0 * e, 0.0, 0.0)
        tr.add("body", k, 0.0, -0.07 * e, 0.0)


def motion_gesture(tr, rng, times, T, seated):
    per = rng.uniform(1.5, 1.9)
    t0 = rng.uniform(0.2, 0.5)
    for k, t in enumerate(times):
        v = 0.0
        if t >= t0:
            u = ((t - t0) % per) / per            # one gesture per period: swing up, flick, settle
            v = math.sin(math.pi * min(u / 0.8, 1.0)) ** 2 * (1.0 if u < 0.8 else 0.0)
        flick = math.sin(math.tau * 2.0 * max(t - t0, 0.0)) * v
        tr.add("arm", k, 36.0 * v + 6.0 * flick, 40.0 * v + 10.0 * flick)
        tr.add("torso", k, 0.0, 0.0, 2.5 * v)
        tr.add("head", k, 2.0 * v, 0.0, 0.0)


MOTION_FNS = {
    "nod": motion_nod, "shake_head": motion_shake, "tilt": motion_tilt, "bounce": motion_bounce,
    "slump": motion_slump, "tremble": motion_tremble, "look_around": motion_look_around, "lean_in": motion_lean_in,
    "gesture": motion_gesture,
}
assert set(MOTION_FNS) | {"idle"} == set(MOTIONS), "every catalog motion needs an animation"


# -- mouths and blinks -----------------------------------------------------------------------------------------------


def char_words(shot: Shot, episode: Episode, voice: VoiceTrack, char_id: str) -> list[tuple[float, float]]:
    """``(start, end)`` of every word ``char_id`` speaks in this shot's lines (absolute voice-track seconds)."""
    by_index = {ln.index: ln for ln in voice.lines}
    out = []
    for i in shot.lines:
        lt = by_index.get(i)
        if lt is not None and episode.lines[i].speaker == char_id:
            out.extend((w.start_s, w.end_s) for w in lt.words)
    return out


def mouth_track(start_s: float, words: list[tuple[float, float]], n: int, fps: int) -> list[int]:
    """Mouth state (0 closed / 1 half / 2 open) per frame: calm talking (see ``timeline.mouth_frames``)."""
    return mouth_frames(words, start_s, n, fps)


def blink_track(rng: random.Random, n: int, fps: int) -> list[int]:
    out = [0] * n
    t = rng.uniform(*BLINK_FIRST_S)
    while True:
        k = round(t * fps)
        if k >= n:
            break
        for j in range(rng.randint(*BLINK_FRAMES)):
            if k + j < n:
                out[k + j] = 1
        t += rng.uniform(*BLINK_EVERY_S)
    return out


def _round(rows, nd=4):
    return [[round(v, nd) for v in r] for r in rows]


def shot_plan(item_id: str, shot: Shot, episode: Episode, voice: VoiceTrack, window: tuple[float, float],
              fps: int) -> dict:
    """The whole animation plan of one shot as JSON-able data (see the module docstring)."""
    n = frame_count(window, fps)
    start = window[0]
    times = [k / fps for k in range(n)]
    T = n / fps
    chars: dict[str, dict] = {}
    for sc in shot.characters:
        if sc.id in chars:
            continue
        seed = char_seed(item_id, shot.index, sc.id)
        rng = random.Random(seed)
        tr = Track(n)
        seated = sc.pose in SEATED
        idle(tr, rng, times, amp=0.6 if seated else 1.0)
        words = char_words(shot, episode, voice, sc.id)
        if words:
            talk_bob(tr, times, speaking_envelope(times, [(a - start, b - start) for a, b in words]), rng)
        motion = sc.motion
        arm_side = 0
        if motion == "gesture" and sc.pose not in GESTURE_POSES:
            motion = "nod"                                  # no free arm in this pose: a small head emphasis instead
        if motion in MOTION_FNS:
            MOTION_FNS[motion](tr, rng, times, T, seated)
        if motion == "gesture":
            arm_side = -1 if (sc.prop or sc.pose == "typing") else rng.choice((-1, 1))
        for k in range(n):                                  # keep every signal inside its bound, smoothly
            for name, lim in (("head", BOUNDS["head"]), ("torso", BOUNDS["torso"]), ("body", BOUNDS["body"]),
                              ("arm", BOUNDS["arm"])):
                row = getattr(tr, name)[k]
                for i, v in enumerate(row):
                    row[i] = lim * math.tanh(v / lim)
            tr.breath[k] = BOUNDS["breath"] * math.tanh(tr.breath[k] / BOUNDS["breath"])
        mouth = mouth_track(start, words, n, fps)
        chars[sc.id] = {
            "motion": motion, "arm_side": arm_side, "mouth": mouth, "blink": blink_track(rng, n, fps),
            "head": _round(tr.head), "torso": _round(tr.torso), "body": _round(tr.body, 5),
            "breath": [round(v, 5) for v in tr.breath], "arm": _round(tr.arm),
        }
    return {"fps": fps, "frame_count": n, "start_s": round(start, 4), "chars": chars}
