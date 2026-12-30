"""Blender-side frame assembly: layout, props, crowd, lights, cameras."""

from __future__ import annotations

import math
import random

import bpy
from mathutils import Vector

import sb_core
from sb_core import box, descendants, register, shade, world_bounds
import sb_chars
from sb_chars import HIP, Char
from sb_props import PROP_SCALE, make_prop
from sb_sets import SetCtx

CLOSEUP_W, EXTREME_W = 1.65, 1.42   # frame width in head-scale units (head is 1.2 wide)
POS_X = {"left": -0.8, "center": 0.0, "right": 0.8}


@register("position", "left", "center", "right", "background")
def _positions():  # documentation anchor: handled by layout_positions
    return POS_X


def layout_positions(chars):
    """chars: list of dicts with 'position'. Returns list of (x, y)."""
    slots: dict[str, list[int]] = {}
    for i, c in enumerate(chars):
        slots.setdefault(c["position"], []).append(i)
    out = [None] * len(chars)
    # left/centre/right are 0.8 apart, which suits two people side by side; spread them when three stand across the
    # frame (heads are 1.2 wide, so they stacked) or two face each other (their reaching arms crossed over)
    front = [c for c in chars if c["position"] != "background"]
    spread = 1.0
    if len({c["position"] for c in front}) >= 3:
        spread = 1.6
    elif len(front) == 2 and {c.get("facing") for c in front} == {"left", "right"}:
        spread = 1.55
    for pos, idxs in slots.items():
        n = len(idxs)
        for k, i in enumerate(idxs):
            if pos == "background":
                xs = [0.0, -2.2, 2.2, -4.4, 4.4]
                out[i] = (xs[k % len(xs)], 2.4 + 0.6 * (k // len(xs)))
            else:
                off = (k - (n - 1) / 2) * 1.3
                out[i] = (POS_X[pos] * spread + off, 0.0 + 0.25 * k)
    return out


def facing_angle(facing, position):
    if facing == "left":
        return -45.0
    if facing == "right":
        return 45.0
    if facing == "away":
        return 180.0
    return {"left": 8.0, "right": -8.0}.get(position, 0.0)


# ---------------------------------------------------------------------------------------------------------------
# characters in a frame


def spawn_furniture(S: SetCtx, ch: Char, sp):
    """Seat / desk that goes with a sitting pose (children of the character root, so they turn with it)."""
    if not sp.seat:
        return None
    r = ch.root
    top = sp.hips_z - 0.14
    c = S.seat_c
    if sp.seat == "chair" and S.seat_style == "couch":
        # a soft couch section; neighbours' sections overlap, so two people sitting side by side share one couch
        box((1.9, 1.15, top), shade(c, 0.86), r, (0, 0.12, top / 2), r=0.14)
        box((1.8, 1.0, 0.22), c, r, (0, 0.05, top + 0.02), r=0.1)
        box((1.9, 0.42, 1.05), c, r, (0, 0.62, top + 0.45), r=0.18)
        return None
    box((0.98, 0.95, 0.1), c, r, (0, 0.05, top - 0.05), r=0.05)
    box((0.98, 0.1, 0.8), shade(c, 0.92), r, (0, 0.5, top + 0.4), r=0.05)
    for sx in (-1, 1):
        for sy in (-1, 1):
            box((0.09, 0.09, top - 0.1), "dark_metal", r, (sx * 0.4, 0.05 + sy * 0.38, (top - 0.1) / 2), r=0.01)
    desk_top = None
    if sp.seat == "desk":
        bpy.context.view_layer.update()
        if sp.sleep:
            hz = (r.matrix_world.inverted() @ ch.hc.matrix_world.translation).z
            desk_top = hz - 0.62
        else:
            desk_top = top + 0.22
        box((2.3, 1.1, 0.12), S.table_c, r, (0, -1.1, desk_top - 0.06), r=0.04)
        for sx in (-1, 1):
            for sy in (-1, 1):
                box((0.12, 0.12, desk_top - 0.1), shade(S.table_c, 0.75), r, (sx * 1.0, -1.1 + sy * 0.45, (desk_top - 0.1) / 2), r=0.02)
    return desk_top


def attach_prop(ch: Char, sp, prop_name, desk_top, prop_roots):
    """Create the held prop and parent it in the right place. Returns the prop root or None."""
    name = prop_name or sp.default_prop
    if sp.seat == "desk" and sp.default_prop == "laptop":
        lap = make_prop("laptop")
        lap.parent = ch.root
        lap.scale = (0.62,) * 3
        lap.location = (0, -1.1, (desk_top or 0.6) + 0.04)
        lap.rotation_euler = (0, 0, math.pi)
        prop_roots["laptop"] = lap
        if prop_name and prop_name != "laptop":
            p = make_prop(prop_name)
            p.parent = ch.root
            p.scale = (PROP_SCALE,) * 3
            p.location = (0.8, -0.9, (desk_top or 0.6) + 0.3)
            prop_roots[prop_name] = p
            return p
        return lap
    if sp.seat == "desk" and prop_name:     # sleeping / other desk poses: prop rests on the desk
        p = make_prop(prop_name)
        p.parent = ch.root
        p.scale = (PROP_SCALE,) * 3
        p.location = (0.85, -1.0, (desk_top or 0.6) + 0.35)
        prop_roots[prop_name] = p
        return p
    if not name:
        return None
    p = make_prop(name)
    p.parent = ch.torso
    p.scale = (PROP_SCALE * 0.8,) * 3
    if sp.mount is not None:
        bpy.context.view_layer.update()
        b = world_bounds(descendants(p))
        if b:
            big = max(b[1].x - b[0].x, b[1].y - b[0].y, b[1].z - b[0].z) / max(ch.root.scale.x, 0.1)
            if big > 0.62:
                p.scale = tuple(s * 0.62 / big for s in p.scale)
        mx, my, mz = sp.mount
        p.location = (mx, my - 0.1, mz - HIP - 0.05)
    else:
        hx, hy, hz = sp.hand[sp.prop_side]
        p.location = (hx, hy - 0.12, hz - HIP + 0.1)
    if name in ("phone",) and sp.default_prop == "phone":
        p.rotation_euler = (math.radians(-20), 0, math.pi)   # tipped back toward the face, held low
    prop_roots[name] = p
    return p


def add_character(S, cid, look, spec, pos_xy, lod=False):
    ch = Char(cid, look, lod=lod)
    ch.set_expression(spec["expression"])
    fs = 1
    ang = facing_angle(spec["facing"], spec["position"]) if "angle" not in spec else spec["angle"]
    if spec["facing"] == "left":
        fs = -1
    sp = ch.apply_pose(spec["pose"], fs)
    ch.neck.rotation_euler.z += math.radians(-ang * 0.4)
    ch.root.location = (pos_xy[0], pos_xy[1], 0.0)
    ch.root.rotation_euler = (0, 0, math.radians(ang))
    if spec["position"] == "background":
        ch.root.scale = (look.get("height", 1.0) * 0.95,) * 3
    return ch, sp


def random_look(rng, vocab):
    pick = rng.choice
    return dict(
        skin=pick(vocab["skin"]), hair=pick([h for h in vocab["hair"]]), hair_color=pick(vocab["hair_color"]),
        top=pick(vocab["top"]), top_color=pick(vocab["color"]), bottom=pick(vocab["bottom"]),
        bottom_color=pick(vocab["color"]),
        accessory=pick(["none", "none", "none", "backwards_cap", "beanie", "glasses", "none", "visor"]),
        build=pick(vocab["build"]), height=rng.uniform(0.9, 1.08))


def add_crowd(S, vocab, seed, main_xs, n=None, no_main=False, look=None):
    """Background extras. ``look`` (a CharacterLook dict) dresses every extra as that character: a room of clones,
    packed a little tighter than a normal crowd."""
    rng = random.Random(seed)
    n = n or (rng.randint(13, 16) if look else rng.randint(6, 9))
    # clones fill the part of the room a 9:16 frame sees, stand closer together and peek out behind the cast
    span, gap_x, gap_y, clear_x = (3.6, 0.95, 0.6, 1.1) if look else (5.2, 1.4, 0.9, 1.5)
    y0, y1 = S.crowd_y
    if no_main:
        y0, y1 = (0.2, 3.6) if look else (1.6, 3.6)   # a room of clones fills it front to back
        n = max(n, 20 if look else 9)
    exprs = ["happy", "neutral", "neutral", "shocked", "happy", "sad", "neutral", "laughing"]
    poses = ["stand", "stand", "arms_up", "wave", "stand", "hands_on_hips", "shrug", "stand"]
    placed = []
    tries = 0
    while len(placed) < n and tries < 400:
        tries += 1
        x = rng.uniform(-span, span)
        y = rng.uniform(y0, y1)
        if any(abs(x - mx) < clear_x and y > 0.8 for mx in main_xs):
            continue
        if any(abs(x - px) < gap_x and abs(y - py) < gap_y for px, py in placed):
            continue
        placed.append((x, y))
    for x, y in placed:
        x_look = dict(look) if look else random_look(rng, vocab)
        spec = dict(expression=rng.choice(exprs), pose=rng.choice(poses), facing="camera", position="center")
        spec["angle"] = rng.uniform(-20, 20)
        ch, sp = add_character(S, f"x{rng.randint(0, 9999)}", x_look, spec, (x, y), lod=True)
        if spec["pose"] == "drink":
            p = make_prop("red_cup")
            p.parent = ch.torso
            p.scale = (PROP_SCALE,) * 3
            hx, hy, hz = sp.hand[1]
            p.location = (hx, hy - 0.1, hz - HIP + 0.1)


# ---------------------------------------------------------------------------------------------------------------
# lights, world, camera


def setup_world(scene, color, strength):
    w = scene.world
    if w is None:
        w = bpy.data.worlds.new("w")
        scene.world = w
    try:
        w.use_nodes = True
    except Exception:
        pass
    bg = w.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (color[0] ** 2.2, color[1] ** 2.2, color[2] ** 2.2, 1.0)
    bg.inputs["Strength"].default_value = strength * WORLD_GAIN


# Lighting (2026-12-28 look): soft and warm. A gentle key from the front-left, a strong soft fill and a bright ambient,
# so the round heads get a smooth gradient instead of a dark half (the earlier look aimed at a hard form shadow).
WORLD_GAIN = 0.45
KEY_W = 1100.0
FILL_W = 900.0
KEY_DIR = (-0.85, -0.40, 0.50)


def add_light(kind, loc, color, energy, size, target=None):
    ld = bpy.data.lights.new("l", kind)
    ld.color = color
    ld.energy = energy
    if kind == "AREA":
        ld.size = size
        ld.shape = "DISK"
    elif kind == "SPOT":
        ld.spot_size = math.radians(70)
        ld.shadow_soft_size = size
    elif kind == "POINT":
        ld.shadow_soft_size = size
    o = bpy.data.objects.new("light", ld)
    sb_core._COLL.objects.link(o)
    sb_core._TRACK.append(o)
    o.location = loc
    if target is not None:
        d = Vector(target) - Vector(loc)
        o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return o


def add_lights(S, target, cam_pos):
    """Soft even studio light: a big, soft key high in front-left, a big fill from the right, plus the world ambient."""
    L = S.light
    t = Vector(target)
    dist = 11.0
    key = t + Vector(KEY_DIR).normalized() * dist
    fill = t + Vector((0.8, -0.6, 0.2)).normalized() * dist
    add_light("AREA", key, L["key"][1], KEY_W * L["key"][0], 9.0, t)
    add_light("AREA", fill, L["fill"][1], FILL_W * L["fill"][0] * 2, 11.0, t)
    for kind, loc, color, energy, size in S.extra:
        add_light(kind, loc, color, energy, size, target=(loc[0] * 0.5, 1.0, 0.0) if kind == "SPOT" else None)


def look_at(cam, pos, target):
    cam.location = pos
    d = Vector(target) - Vector(pos)
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def head_info(ch):
    bpy.context.view_layer.update()
    hc = ch.hc.matrix_world.translation.copy()
    H = ch.root.scale.x * sb_chars.HEAD_SCALE      # head scale: framing is in head widths
    return hc, H


def level(cx, fy, width, zc, cam_z, lens, aspect_v):
    """Straight-on camera at eye height cam_z facing +Y; the frame is `width` wide at depth fy and centred on height zc
    (done with a lens shift so the camera stays level)."""
    d = width / (2 * 18.0 / lens)
    return dict(pos=Vector((cx, fy - d, cam_z)), target=Vector((cx, fy, cam_z)), lens=lens, shift=(zc - cam_z) / width)


@register("camera", "wide", "medium", "closeup", "extreme_closeup", "low_angle", "top_down", "over_shoulder",
          "prop_closeup")
def plan_camera(kind, S, chars, focus, prop_root, aspect_v, extra_x=()):
    """Returns dict(pos, target, lens, shift). ``chars`` = list of (Char, spec, xy)."""
    bpy.context.view_layer.update()
    by_id = {c[0].id: c for c in chars}
    fch = by_id.get(focus, chars[0] if chars else None)
    main = [c for c in chars if c[1]["position"] != "background"] or chars

    def union_x(pad=0.85):
        xs0 = [c[0].root.location.x - pad * c[0].root.scale.x for c in main]
        xs1 = [c[0].root.location.x + pad * c[0].root.scale.x for c in main]
        return min(xs0), max(xs1)

    if kind == "prop_closeup" and prop_root is not None:
        b = world_bounds(descendants(prop_root))
        c = (b[0] + b[1]) / 2
        size = max(b[1].x - b[0].x, (b[1].z - b[0].z) / aspect_v, 0.5)
        lens = 50.0
        width = size * 1.5
        d = width / (2 * 18.0 / lens)
        flat = (b[1].y - b[0].y) > 1.5 * (b[1].z - b[0].z)
        pitch = 0.95 if flat else 0.1
        pos = c + Vector((0, -d * math.cos(pitch), d * math.sin(pitch)))
        return dict(pos=pos, target=c, lens=lens, shift=-0.05)
    if not chars:
        # crowd / empty set: wide establishing shot
        return level(0.0, 2.5, 9.0, 2.6, 1.7, 35.0, aspect_v)

    def feet_frame(w, z_top, f_feet, min_top=0.18):
        """Frame-centre height that puts the feet (z=0) at `f_feet` of the frame height, keeping the heads out of the header."""
        hf = w * aspect_v
        top = f_feet * hf
        if (top - z_top) / hf < min_top:
            top = z_top + min_top * hf
        return top - hf / 2

    if kind in ("wide", "medium"):
        x0, x1 = union_x(0.8)
        z_top = max(head_info(c[0])[0].z + 0.6 * head_info(c[0])[1] for c in main)
        if kind == "wide":     # still the whole figure, but bigger in frame than before (reference: people fill the shot)
            w = max(x1 - x0 + 0.6, 2.9)
            return level((x0 + x1) / 2, 0.0, w, feet_frame(w, z_top, 0.78), 1.5, 40.0, aspect_v)
        xm0, xm1 = union_x(0.62)
        w = max(xm1 - xm0, 2.3)       # tight: the figures fill about 55-60% of the frame height (reference)
        return level((xm0 + xm1) / 2, 0.0, w, feet_frame(w, z_top, 0.7), 1.3, 40.0, aspect_v)
    if kind in ("closeup", "extreme_closeup"):
        hc, H = head_info(fch[0])
        if kind == "closeup":
            w = CLOSEUP_W * H
            zc = hc.z - 0.12 * w * aspect_v
            lens = 50.0
        else:
            w = EXTREME_W * H     # the whole head stays in frame with a small margin (reference)
            zc = hc.z - 0.08 * w * aspect_v
            lens = 55.0
        return level(hc.x, hc.y, w, zc, hc.z, lens, aspect_v)
    if kind == "low_angle":
        x0, x1 = union_x(1.0)
        lens = 32.0
        top = max(head_info(c[0])[0].z + 0.6 for c in main)
        w = max(x1 - x0 + 1.4, 3.2)
        d = w / (2 * 18.0 / lens)
        cx = (x0 + x1) / 2
        return dict(pos=Vector((cx, -d, 0.35)), target=Vector((cx, 0, top * 0.62)), lens=lens, shift=0.0)
    if kind == "top_down":
        x0, x1 = union_x(1.0)
        ys = [c[2][1] for c in main]
        lens = 35.0
        w = max(x1 - x0 + 1.6, 3.4)
        hgt = max(max(ys) - min(ys) + 2.6, 3.4 * aspect_v * 0.6)
        d = max(w / (2 * 18.0 / lens), hgt / (2 * 18.0 / lens * aspect_v))
        cx, cy = (x0 + x1) / 2, (max(ys) + min(ys)) / 2 + 0.2
        return dict(pos=Vector((cx, cy - 0.45, 1.0 + d)), target=Vector((cx, cy, 1.0)), lens=lens, shift=0.0)
    if kind == "over_shoulder":
        if len(chars) >= 2:
            sh = next((c for c in chars if c[0].id != (fch[0].id if fch else None)), chars[1])
            fo = fch if fch[0].id != sh[0].id else chars[0]
            hs, Hs = head_info(sh[0])
            hf, Hf = head_info(fo[0])
            pos = Vector((hs.x + 0.55, hs.y - 1.9, hs.z))
            target = Vector((hf.x, hf.y, hs.z))
            dist = (target - pos).length
            w = 2.4 * Hf
            lens = max(30.0, min(110.0, 36.0 * dist / w))
            return dict(pos=pos, target=target, lens=lens, shift=(hf.z - 0.2 * Hf - hs.z) / w)
        hc, H = head_info(fch[0])
        pos = Vector((hc.x + 1.2, hc.y - 3.2, hc.z))
        target = Vector((hc.x, hc.y, hc.z))
        w = 2.4 * H
        lens = max(30.0, min(110.0, 36.0 * (target - pos).length / w))
        return dict(pos=pos, target=target, lens=lens, shift=-0.1)
    return plan_camera("medium", S, chars, focus, prop_root, aspect_v, extra_x)


def measure_chars(scene, chars, width, height):
    """Projected size of every main character's head (and eyes) in the frame, as fractions (look-dev measurements).

    ``chars`` = list of Char. Returns dicts with the head circle (``cx``, ``cy`` from the top, ``dw`` diameter / frame width,
    ``dh`` diameter / frame height) and ``eye_w`` / ``eye_h`` (mean projected eye size / head diameter, None when the
    expression has no oval eyes)."""
    from bpy_extras.object_utils import world_to_camera_view as w2c

    bpy.context.view_layer.update()
    cam = scene.camera
    right = cam.matrix_world.to_quaternion() @ Vector((1, 0, 0))
    up = cam.matrix_world.to_quaternion() @ Vector((0, 1, 0))
    out = []
    for ch in chars:
        hc = ch.hc.matrix_world.translation
        rad = sb_chars.R * sb_chars.HEAD_SCALE * ch.root.scale.x
        px = [w2c(scene, cam, hc + right * s * rad) for s in (-1, 1)]
        py = [w2c(scene, cam, hc + up * s * rad) for s in (-1, 1)]
        c = w2c(scene, cam, hc)
        dw = abs(px[1].x - px[0].x)
        dh = abs(py[1].y - py[0].y)
        sizes = []
        for o in ch.groups.get("eyes", ()):
            if o.type != "MESH" or o.name.split(".")[0] != "ball":
                continue
            # the eye is a flattened unit sphere: its projected width/height are the distances between the projected axis tips
            ax = [w2c(scene, cam, o.matrix_world @ Vector(v)) for v in ((-1, 0, 0), (1, 0, 0))]
            az = [w2c(scene, cam, o.matrix_world @ Vector(v)) for v in ((0, 0, -1), (0, 0, 1))]
            sizes.append((math.hypot((ax[1].x - ax[0].x) * width, (ax[1].y - ax[0].y) * height),
                          math.hypot((az[1].x - az[0].x) * width, (az[1].y - az[0].y) * height)))
        d_px = dw * width
        out.append({"id": ch.id, "cx": c.x, "cy": 1.0 - c.y, "dw": dw, "dh": dh,
                    "eye_w": sum(s[0] for s in sizes) / len(sizes) / d_px if sizes else None,
                    "eye_h": sum(s[1] for s in sizes) / len(sizes) / d_px if sizes else None})
    return out


def setup_camera(scene, plan):
    cd = bpy.data.cameras.new("cam")
    cd.lens = plan["lens"]
    cd.sensor_fit = "HORIZONTAL"
    cd.sensor_width = 36.0
    cd.shift_y = plan.get("shift", 0.0)
    cd.clip_start = 0.05
    cd.clip_end = 300.0
    # no depth of field: everything stays sharp (the owner found soft characters on some shots, 2026-12-28)
    cd.dof.use_dof = False
    co = bpy.data.objects.new("cam", cd)
    sb_core._COLL.objects.link(co)
    sb_core._TRACK.append(co)
    look_at(co, plan["pos"], plan["target"])
    scene.camera = co
    return co
