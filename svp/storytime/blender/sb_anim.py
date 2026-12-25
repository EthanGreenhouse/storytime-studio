"""Blender-side animation (PLAN D28): applies the per-frame numbers of ``anim_plan`` to the posed characters.

Everything is rest pose + delta: the rest transforms are captured right after the character is posed, so frame 0 (all
deltas 0) equals the D26 still. The scene is built once per shot; every frame only touches a handful of transforms and
the face-part visibility (blink / mouth state), then Eevee renders it.
"""

from __future__ import annotations

import math

import bpy
from mathutils import Quaternion

rad = math.radians


class Rig:
    """Rest transforms of one character plus its animation tracks."""

    def __init__(self, ch, tracks):
        self.ch = ch
        self.t = tracks
        self.neck0 = tuple(ch.neck.rotation_euler)
        self.torso0 = tuple(ch.torso.rotation_euler)
        self.torso_s0 = tuple(ch.torso.scale)
        self.body0 = tuple(ch.body.location)
        side = tracks.get("arm_side", 0)
        self.arm = None
        if side:
            sh, el, _hand = ch.arms[0 if side < 0 else 1]
            self.arm = (sh, el, sh.rotation_quaternion.copy(), el.rotation_quaternion.copy())

    def apply(self, k):
        ch, t = self.ch, self.t
        k = min(k, len(t["head"]) - 1)
        hp, hr, hy = t["head"][k]
        tp, tr, ty = t["torso"][k]
        ch.neck.rotation_euler = (self.neck0[0] + rad(hp), self.neck0[1] + rad(hr), self.neck0[2] + rad(hy))
        ch.torso.rotation_euler = (self.torso0[0] + rad(tp), self.torso0[1] + rad(tr), self.torso0[2] + rad(ty))
        dx, dy, dz = t["body"][k]
        ch.body.location = (self.body0[0] + dx, self.body0[1] + dy, self.body0[2] + dz)
        b = 1.0 + t["breath"][k]                      # chest breathes; the neck cancels it so the head keeps its size
        ch.torso.scale = (self.torso_s0[0] * (1 + (b - 1) * 0.8), self.torso_s0[1] * (1 + (b - 1) * 0.8), self.torso_s0[2] * b)
        ch.neck.scale = (1 / ch.torso.scale[0], 1 / ch.torso.scale[1], 1 / ch.torso.scale[2])
        if self.arm:
            sh, el, q_sh, q_el = self.arm
            a_sh, a_el = t["arm"][k]
            sh.rotation_quaternion = q_sh @ Quaternion((1, 0, 0), rad(-a_sh))
            el.rotation_quaternion = q_el @ Quaternion((1, 0, 0), rad(-a_el))
        set_face(ch, t["blink"][k], t["mouth"][k])


def set_face(ch, blink, mouth):
    """Eyes/blink lids and mouth (0 base | 1 half | 2 open) independently (``Char.show`` flips them together)."""
    g = ch.groups
    if not g:
        return

    def vis(name, on):
        for o in g.get(name, ()):
            o.hide_render = not on
            o.hide_viewport = not on

    vis("eyes", not blink)
    vis("blink", bool(blink))
    vis("mouth", mouth == 0)
    vis("half", mouth == 1)
    vis("open", mouth == 2)


def make_rigs(chars, plan):
    """``chars`` = list of Char; plan = the shot's ``chars`` dict keyed by character id."""
    return [Rig(ch, plan["chars"][ch.id]) for ch in chars if ch.id in plan["chars"]]


def render_sequence(scene, rigs, out_dir, n, mode="animation"):
    """Render frames 0..n-1 to ``out_dir/f_%04d.png``. ``mode``: "animation" (one render call, handler-driven) or "loop"."""
    import os
    os.makedirs(out_dir, exist_ok=True)
    r = scene.render
    r.use_file_extension = True
    scene.frame_start, scene.frame_end = 0, n - 1
    try:
        if mode == "loop":
            for k in range(n):
                for rig in rigs:
                    rig.apply(k)
                r.filepath = os.path.join(out_dir, "f_%04d" % k)
                bpy.ops.render.render(write_still=True)
        else:
            def pre(sc, *_):
                for rig in rigs:
                    rig.apply(sc.frame_current)

            bpy.app.handlers.frame_change_pre.append(pre)
            try:
                r.filepath = os.path.join(out_dir, "f_####")
                bpy.ops.render.render(animation=True)
            finally:
                bpy.app.handlers.frame_change_pre.remove(pre)
    finally:
        r.use_file_extension = False
        for rig in rigs:
            rig.apply(0)
