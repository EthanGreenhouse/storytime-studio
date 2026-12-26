"""Blender-side character builder (D26 look): parametric look -> minimal round-head toy character, poses, expressions.

Style: big sphere head (about shoulder width), solid glossy black oval eyes with no whites, thick short brow strokes,
simple dark mouths, no nose, hair as solid shapes hugging the sphere, rounded capsule torso, short arms with round mitten
hands, short legs, simple shoes. Matte solid colours, no textures. The face is built in groups (eyes / brows / mouth /
extras) plus hidden variant parts (blink lids, half- and fully-open talking mouths) that ``Char.show`` flips on and off
between renders of the same frame.
"""

from __future__ import annotations

import math
import random

import bmesh
import bpy
from mathutils import Vector

import sb_core
from sb_core import (HAIR, REG, SKIN, _MESHES, _finish, arc_points, ball, box, cyl, cyl_mesh, empty, head_mesh, obj,
                     pill, poly, register, shade, stroke, text)

HIP = 0.66          # hips height when standing
TORSO = 0.78
HEAD_SCALE = 0.88    # whole head group scale: the reference's heads are smaller against the body in wide shots (D26 polish)
HEAD_UP = 0.35      # head centre above the neck joint (the sphere overlaps the torso top: chin tucked into the shoulders)
R = 0.60            # head radius
HR = (R, R * 0.96, R)   # head radii x, y, z
HN = 2.0            # head exponent (sphere)
EYE_RX, EYE_RZ = 0.068, 0.086   # eye half-size: the reference's eyes are about 0.65x of the v2 eyes (D26 polish)
L_THIGH, L_SHIN, L_UP, L_FORE = 0.30, 0.24, 0.34, 0.30
BRIM_TILT = 12      # backwards-cap brim pitch (degrees; tip slightly down, it hugs the nape)
BRIM_Y, BRIM_Z = 0.70, 0.13   # brim centre: tucked under the cap's back edge (owner 2026-12-20: it looked detached from behind)
SHOULDER_Z = 0.66   # shoulder height above hips

BUILD = {
    "slim": dict(tw=0.72, td=0.50, ar=0.12, lr=0.13, sx=0.46),
    "average": dict(tw=0.84, td=0.56, ar=0.14, lr=0.15, sx=0.54),
    "big": dict(tw=1.04, td=0.70, ar=0.16, lr=0.18, sx=0.67),
    "buff": dict(tw=0.92, td=0.60, ar=0.15, lr=0.17, sx=0.64),
}

INK = "eye"
BROW = "brow"

# the look vocabulary this builder handles (registry.py checks these against svp.storytime.catalog)
HANDLED_TOPS = ("tshirt", "hoodie", "polo", "button_up", "tank_top", "jersey", "lab_coat", "suit_jacket", "sweater", "vest")
HANDLED_BOTTOMS = ("jeans", "shorts", "khakis", "sweatpants", "skirt", "suit_pants")
HANDLED_HAIR_STYLES = ("bald", "buzz", "short", "swoop", "curly", "afro", "long", "ponytail", "bun", "mullet", "spiky",
                       "middle_part", "side_part")
HANDLED_ACCESSORIES = ("none", "glasses", "sunglasses", "backwards_cap", "beanie", "headphones", "chain", "lanyard",
                       "safety_goggles", "visor", "bandana")


# ---------------------------------------------------------------------------------------------------------------
# helpers


def _shell_mesh(scale, n_cut, c_cut, name="shell"):
    """Open shell of the unit head sphere, keeping the side of the cut plane the normal points to."""
    key = ("shell", scale, tuple(n_cut), tuple(c_cut))
    me = _MESHES.get(key)
    if me:
        return me
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=28, radius=scale)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=0.0001, plane_co=Vector(c_cut),
                           plane_no=Vector(n_cut), clear_inner=True, clear_outer=False)
    me = _MESHES[key] = _finish(bm, name)
    return me


def surf_y(x, z, grow=0.0):
    """Head-local y of the front surface at (x, z) (negative = towards the camera)."""
    t = 1.0 - (x / HR[0]) ** 2 - (z / HR[2]) ** 2
    return -(HR[1] + grow) * (max(t, 0.0) ** 0.5)


def surf_rot(x, z):
    """Euler rotation aligning a flat feature (front = -Y) with the head surface normal at (x, z)."""
    y = surf_y(x, z)
    n = Vector((x / HR[0] ** 2, y / HR[1] ** 2, z / HR[2] ** 2))
    if n.length < 1e-6:
        return (0, 0, 0)
    n.normalize()
    return tuple(Vector((0, -1, 0)).rotation_difference(n).to_euler())


def dark(c):
    return shade(c, 0.78)


class Char:
    """One built character: joint empties + bookkeeping needed for posing / framing / face states."""

    def __init__(self, cid, look, lod=False):
        self.id = cid
        self.look = look
        self.lod = lod
        self.b = BUILD[look.get("build", "average")]
        self.skin = SKIN[look["skin"]]
        self.hair = HAIR[look["hair_color"]]
        self.top_c = look["top_color"]
        self.bot_c = look["bottom_color"]
        self.sleeve = "none"
        self.face_parts = []
        self.groups: dict[str, list] = {}
        self.hand_world = {}
        self.pose_spec = None
        self.has_hair = look["hair"] != "bald"
        self.build()

    # -- construction ---------------------------------------------------------------------------------------------
    def build(self):
        look = self.look
        self.root = empty(f"{self.id}_root", scale=look.get("height", 1.0))
        self.body = empty("body", self.root)
        self.hips = empty("hips", self.body, (0, 0, HIP))
        self.torso = empty("torso", self.hips)
        self.neck = empty("neck", self.torso, (0, 0, TORSO))
        self.hc = empty("hc", self.neck, (0, 0, HEAD_UP), scale=HEAD_SCALE)
        self._build_torso()
        self._build_legs()
        self._build_arms()
        self._build_head()
        self._build_hair()
        self._build_accessory()

    def _build_torso(self):
        b, t = self.b, self.look["top"]
        tw, td = b["tw"], b["td"]
        sk, tc = self.skin, self.top_c
        cover = {"tshirt": ("short", tc), "hoodie": ("long", tc), "polo": ("short", tc), "button_up": ("long", tc),
                 "tank_top": ("none", tc), "jersey": ("short", tc), "lab_coat": ("long", "white"),
                 "suit_jacket": ("long", tc), "sweater": ("long", tc), "vest": ("long", "white")}
        self.sleeve, torso_c = cover[t]
        fat = 0.05 if t in ("hoodie", "sweater", "lab_coat", "suit_jacket") else 0.0
        T = self.torso
        rr = 0.2
        if t == "tank_top":
            wide = tw * (1.14 if self.look.get("build") == "buff" else 1.0)
            box((tw * 0.98, td, TORSO * 0.9), torso_c, T, (0, 0, TORSO * 0.45), r=rr)
            box((wide, td * 1.02, TORSO * 0.64), torso_c, T, (0, 0, TORSO * 0.6), r=rr)
            box((wide * 0.34, td * 1.04, 0.17), sk, T, (0, -0.005, TORSO - 0.08), r=0.09)       # scooped neckline
        elif self.look.get("build") == "buff":
            box((tw * 0.86 + fat, td + fat, TORSO * 0.62), torso_c, T, (0, 0, TORSO * 0.31), r=rr * 0.7)
            box((tw * 1.14 + fat, td * 1.04 + fat, TORSO * 0.64), torso_c, T, (0, 0, TORSO * 0.68), r=rr)
        elif self.look.get("build") == "big":
            box((tw + fat, td + fat, TORSO), torso_c, T, (0, 0, TORSO / 2), r=0.28)
        else:
            box((tw + fat, td + fat, TORSO), torso_c, T, (0, 0, TORSO / 2), r=rr)
        cyl(0.15, 0.14, sk, T, (0, 0, TORSO + 0.02), seg=16)   # neck (mostly hidden by the head)
        bot = self.look["bottom"]
        if bot != "skirt":
            box((tw * 0.96, td * 0.98, 0.24), self.bot_c, T, (0, 0, -0.02), r=0.1)
        if bot == "skirt":
            cyl(tw * 0.62, 0.40, self.bot_c, T, (0, 0, -0.07), r2=tw * 0.46, seg=24)
        # garment details (kept to a minimum: the style is plain)
        if t == "hoodie":
            ball(1, tc, T, (0, td * 0.30, TORSO - 0.03), scale=(0.32, 0.2, 0.2))        # hood bunched behind the neck
            box((tw * 0.56, 0.04, 0.2), shade(tc, 0.9), T, (0, -td / 2 - 0.03, 0.16), r=0.05)   # pocket
        elif t in ("polo", "button_up"):
            for s in (-1, 1):
                box((0.18, 0.06, 0.11), shade(tc, 0.9) if t == "polo" else "white", T,
                    (s * 0.09, -td / 2 - 0.015, TORSO - 0.04), rot=(0, s * 0.5, 0), r=0.02)
            for i in range(3 if t == "polo" else 4):
                ball(0.022, "white", T, (0, -td / 2 - 0.02, TORSO - 0.16 - i * 0.14))
        elif t == "jersey":
            num = str(random.Random(self.id).randint(2, 98))
            box((tw + 0.01, td + 0.01, 0.06), "white", T, (0, 0, 0.5), r=0.02)
            text(num, 0.28, "white", T, (0, -td / 2 - 0.04, 0.27), extrude=0.03)
        elif t == "lab_coat":
            box((tw + 0.06, td + 0.06, 0.4), "white", T, (0, 0, -0.18), r=0.12)
            for s in (-1, 1):
                box((0.14, 0.05, 0.22), "white", T, (s * 0.1, -td / 2 - 0.04, TORSO - 0.08), rot=(0, 0, s * 0.45), r=0.03)
        elif t == "suit_jacket":
            box((0.24, 0.03, 0.46), "white", T, (0, -td / 2 - 0.015, 0.42), r=0.02)
            box((0.06, 0.03, 0.4), "red", T, (0, -td / 2 - 0.035, 0.40), r=0.02)
            for s in (-1, 1):
                box((0.11, 0.05, 0.4), shade(tc, 0.85), T, (s * 0.14, -td / 2 - 0.03, 0.42), rot=(0, 0, s * -0.3), r=0.02)
        elif t == "sweater":
            box((tw + 0.05, td + 0.05, 0.09), shade(tc, 1.12), T, (0, 0, 0.04), r=0.04)
        elif t == "vest":
            box((tw * 0.86, td + 0.04, TORSO - 0.1), tc if tc != "white" else "navy", T, (0, 0, TORSO / 2 - 0.03), r=0.12)
        if t == "tank_top" and "letter" in (self.look.get("signature") or "").lower():
            self._delta_b(T, (0, -td / 2 - 0.03, 0.40))

    def _delta_b(self, parent, loc, size=0.13):
        """The fraternity mark ΔB as stitched twill letters: both glyphs drawn with one stroke weight (the default font
        has no Greek letters and its B never matched the triangle), white over a navy edge (owner 2026-12-20: nicer)."""
        s = size * 1.12
        delta = [(-s * 0.95, -s), (0, s), (s * 0.95, -s)]
        x0, top, bot = 0.0, s * 0.5, -s * 0.5          # B: stem at x0, bowls centred on the upper / lower halves
        bee_top = [(x0, 0.0), (x0, s), (s * 0.30, s)] + arc_points(s * 0.30, top, s * 0.62, s * 0.5, 90, -90, 14)
        bee_bot = [(x0, -s), (x0, 0.0), (s * 0.36, 0.0)] + arc_points(s * 0.36, bot, s * 0.70, s * 0.5, 90, -90, 14)
        for pts, dx, cyc in ((delta, -s * 1.12, True), (bee_top, s * 0.36, True), (bee_bot, s * 0.36, True)):
            for rad, col, dy in ((0.036, "navy", 0.0), (0.024, "white", -0.006)):   # edge behind, letter in front
                o = stroke(pts, rad, col, parent, (loc[0] + dx, loc[1] + dy, loc[2]), cyclic=cyc)
                o.scale = (1.0, 0.25, 1.0)              # flat patch, not a tube: the navy shows as an even edge

    def _build_legs(self):
        b, bot, sk = self.b, self.look["bottom"], self.skin
        lr = b["lr"]
        self.legs = []
        for s in (-1, 1):
            hip = empty("hip", self.hips, (s * b["tw"] * 0.24, 0, -0.04))
            knee = empty("knee", hip, (0, 0, -L_THIGH))
            short = bot in ("shorts", "skirt")
            pill(lr, L_THIGH + lr, sk if bot == "skirt" else self.bot_c, hip, (0, 0, -L_THIGH / 2 + 0.01))
            pill(lr * 0.94, L_SHIN + lr, sk if short else self.bot_c, knee, (0, 0, -L_SHIN / 2 + 0.01))
            if bot == "sweatpants":
                cyl(lr * 1.0, 0.06, shade(self.bot_c, 0.88), knee, (0, 0, -L_SHIN + 0.05), seg=14)
            ankle = empty("ankle", knee, (0, 0, -L_SHIN))
            shoe_c = {"suit_pants": "black", "khakis": "brown"}.get(bot, "white")
            box((lr * 2.1, 0.38, 0.15), shoe_c, ankle, (0, -0.07, -0.025), r=0.07)
            self.legs.append((hip, knee))

    def _build_arms(self):
        b, t = self.b, self.look["top"]
        ar, sk = b["ar"], self.skin
        self.arms = []
        sl = self.sleeve
        sleeve_c = {"lab_coat": "white", "vest": "white"}.get(t, self.top_c)
        for s in (-1, 1):
            sh = empty("shoulder", self.torso, (s * b["sx"], 0, SHOULDER_Z))
            sh.rotation_mode = "QUATERNION"
            el = empty("elbow", sh, (0, 0, -L_UP))
            el.rotation_mode = "QUATERNION"
            up_c = sleeve_c if sl in ("short", "long") else sk
            fo_c = sleeve_c if sl == "long" else sk
            # smooth limbs: one radius for the upper arm, a hair less for the forearm, long overlap so the joint is a soft crease
            pill(ar, L_UP + ar * 1.6, up_c, sh, (0, 0, -L_UP / 2 + 0.05))
            pill(ar * 0.9, L_FORE + ar * 1.4, fo_c, el, (0, 0, -L_FORE / 2 + 0.03))
            hand = empty("hand", el, (0, 0, -L_FORE - ar * 0.4))
            ball(ar * 0.8 + 0.01, sk, hand)             # round mitten hand
            self.arms.append((sh, el, hand))

    def _build_head(self):
        self.head_obj = obj(head_mesh(HN), self.skin, self.hc, scale=HR, name="head", rough=0.7)

    # -- hair -----------------------------------------------------------------------------------------------------
    def _cap(self, scale, c, nrm, co, thick=0.045, rough=0.7):
        o = obj(_shell_mesh(scale, nrm, co), c, self.hc, scale=HR, name="cap", rough=rough)
        m = o.modifiers.new("s", "SOLIDIFY")
        m.thickness = thick
        m.offset = 1
        return o

    def _on_head(self, x, z, sc, c, off=0.0, tilt=0.0, rough=0.7):
        """A flat ellipsoid lying on the head surface at (x, z), sc = (width, depth, height)."""
        rot = list(surf_rot(x, z))
        loc = (x, surf_y(x, z) - off, z)
        o = ball(1, c, self.hc, loc, scale=sc, rot=tuple(rot), rough=rough)
        o.rotation_mode = "XYZ"
        if tilt:
            o.rotation_euler.rotate_axis("Y", math.radians(tilt))
        return o

    def _build_hair(self):
        style, hcol = self.look["hair"], self.hair
        P = self.hc
        acc = self.look.get("accessory", "none")
        capped = acc in ("backwards_cap", "beanie", "visor", "bandana")
        if style == "bald":
            return
        if style == "buzz":
            self._cap(1.015, hcol, (0, 0.3, 1.0), (0, -1.0, 0.5), thick=0.03)
            return
        if style == "afro":
            self._cap(1.3, hcol, (0, 0.5, 1.0), (0, -1.1, 0.45), thick=0.08, rough=0.85)
            return
        # base cap: front edge (bangs line) at about z = 0.5 * R, sloping down at the back
        self._cap(1.01, hcol, (0, 0.34, 1.0), (0, -1.0, 0.55))
        if style == "short":
            pass
        elif style == "swoop":
            if capped:       # the quiff peeks out under the cap's front edge
                for x, z, sc, tl in ((-0.02, 0.33, (0.22, 0.11, 0.11), 10), (0.16, 0.32, (0.2, 0.11, 0.1), -4),
                                     (0.32, 0.27, (0.17, 0.1, 0.1), -22)):
                    self._on_head(x, z, sc, hcol, off=0.0, tilt=tl)
            else:
                for x, z, sc, tl in ((0.0, 0.40, (0.3, 0.12, 0.12), 8), (0.22, 0.34, (0.22, 0.12, 0.11), -22),
                                     (0.4, 0.22, (0.15, 0.1, 0.1), -35)):
                    self._on_head(x, z, sc, hcol, off=0.0, tilt=tl)
        elif style == "spiky":
            for i in range(9):
                a = i / 9 * math.tau
                r = 0.18 if i % 2 else 0.32
                obj(cyl_mesh(0.11, 0.0, 0.3, 10), hcol, P, (math.cos(a) * r, math.sin(a) * r * 0.9 + 0.02, 0.56),
                    (math.sin(a) * 0.5, 0, -math.cos(a) * 0.5), name="spike", rough=0.7)
            obj(cyl_mesh(0.13, 0.0, 0.36, 10), hcol, P, (0, 0.0, 0.62), name="spike", rough=0.7)
        elif style == "curly":
            rng = random.Random(3)
            for _ in range(24):
                a = rng.uniform(0, math.tau)
                el = rng.uniform(0.3, 1.25)
                x = math.cos(a) * math.cos(el) * 0.56
                y = math.sin(a) * math.cos(el) * 0.54
                z = math.sin(el) * 0.58
                if y < -0.18 and z < 0.4:
                    y = abs(y)
                ball(rng.uniform(0.13, 0.17), hcol, P, (x, y, max(z, 0.28)), rough=0.85)
        elif style == "long":
            box((1.32, 0.34, 1.35), hcol, P, (0, 0.34, -0.45), r=0.14, rough=0.7)
            for s in (-1, 1):
                box((0.18, 0.5, 0.9), hcol, P, (s * 0.54, 0.12, -0.25), r=0.08, rough=0.7)
        elif style == "ponytail":
            ball(0.17, hcol, P, (0, 0.55, 0.15))
            pill(0.11, 0.62, hcol, P, (0.42, 0.62, -0.18), rot=(math.radians(-10), math.radians(-22), 0), rough=0.7)
            cyl(0.1, 0.05, "pink", P, (0, 0.55, 0.15), rot=(math.radians(90), 0, 0), seg=12)
        elif style == "bun":
            ball(0.24, hcol, P, (0, 0.0, 0.66), rough=0.7)
        elif style == "mullet":
            box((0.96, 0.3, 0.62), hcol, P, (0, 0.38, -0.34), r=0.12, rough=0.7)
        elif style == "middle_part":
            # two wavy curtains from a centre part down to the temples; the forehead shows in a small V at the part
            # two long flat strands per side, then a small flick at the temple (the wave)
            curtain = ((0.19, 0.48, (0.26, 0.07, 0.11), 28), (0.37, 0.33, (0.24, 0.07, 0.11), 54),
                       (0.46, 0.17, (0.12, 0.07, 0.09), 100))
            if capped:
                curtain = curtain[1:]
            for s in (-1, 1):
                for x, z, sc, tl in curtain:
                    self._on_head(s * x, z, sc, hcol, off=0.0, tilt=-s * tl)
            if not capped:   # volume on each side of the part; the groove between the two lobes is the part
                for s in (-1, 1):
                    self._on_head(s * 0.16, 0.54, (0.22, 0.08, 0.15), hcol, off=0.0, tilt=-s * 12)
        elif style == "side_part":
            # a neat side part: a small lobe on the part side (the character's right, viewer's left), a gap that reads
            # as the part line, and a flat sweep across the forehead to the other temple (tidier and lower than swoop)
            small = ((-0.36, 0.47, (0.13, 0.07, 0.12), 24),)
            sweep = ((-0.04, 0.53, (0.24, 0.08, 0.14), -10), (0.18, 0.47, (0.25, 0.08, 0.13), -26),
                     (0.38, 0.34, (0.18, 0.07, 0.11), -48))
            parts = sweep[1:] if capped else small + sweep
            for x, z, sc, tl in parts:
                self._on_head(x, z, sc, hcol, off=0.0, tilt=tl)

    # -- accessories ------------------------------------------------------------------------------------------------
    def _build_accessory(self):
        acc, P = self.look.get("accessory", "none"), self.hc
        cap_c = self.bot_c
        if acc == "none" or self.lod and acc in ("glasses", "sunglasses", "headphones", "chain", "lanyard", "safety_goggles"):
            return
        td = self.b["td"]
        ex, ez = Face.EX, Face.EZ
        if acc in ("glasses", "sunglasses"):
            y = surf_y(ex, ez) - 0.05
            for s in (-1, 1):
                ring = arc_points(0, 0, 0.17, 0.17, 0, 360, 24)[:-1]
                if acc == "glasses":
                    stroke(ring, 0.02, "ink", P, (s * ex, y, ez), cyclic=True, rough=0.4)
                else:
                    poly(ring, "ink", P, (s * ex, y, ez), thick=0.04, rough=0.3)
                stroke([(s * 0.36, ez + 0.02), (s * 0.54, ez + 0.02)], 0.018, "ink", P, (0, y + 0.03, 0.0), rough=0.4)
            stroke([(-0.045, ez + 0.05), (0.045, ez + 0.05)], 0.018, "ink", P, (0, y, 0))
        elif acc == "backwards_cap":
            # its own colour (white, so it never merges with the shorts / hair; red when the top is already white),
            # the brim grows out of the cap's back edge (low, behind the head: seen from behind it must touch the cap, it
            # once floated above the crown) and the snapback strap opening sits above the forehead
            cap_c = "red" if self.look.get("top_color") == "white" else "white"
            brim_c = "navy" if cap_c == "red" else "red"
            self._cap(1.075, cap_c, (0, 0.2, 1.0), (0, -1.0, 0.62), thick=0.06, rough=0.75)
            ball(0.05, brim_c, P, (0, 0.0, 0.66))
            ball(1, brim_c, P, (0, BRIM_Y, BRIM_Z), scale=(0.40, 0.40, 0.05), rot=(math.radians(BRIM_TILT), 0, 0))   # brim
            ball(1, shade(brim_c, 0.7), P, (0, BRIM_Y, BRIM_Z - 0.025), scale=(0.35, 0.35, 0.05),
                 rot=(math.radians(BRIM_TILT), 0, 0))                                                          # its shaded underside
            seam = shade(cap_c, 0.72)
            rr = R * 1.145
            for ph in (-62, -31, 0, 31, 62):                                        # panel seams from the top button
                pts = []
                for k in range(8):
                    th = math.radians(k * 6.5)
                    pts.append((rr * math.sin(th) * math.sin(math.radians(ph)),
                                -rr * math.sin(th) * math.cos(math.radians(ph)) * 0.96, rr * math.cos(th)))
                stroke(pts, 0.011, seam, P, rough=0.75)
            box((0.34, 0.035, 0.075), shade(cap_c, 0.5), P, (0, -0.385, 0.52), rot=(math.radians(-36), 0, 0), r=0.015)   # snapback opening
            for dx in (-0.1, 0.0, 0.1):
                box((0.045, 0.04, 0.06), shade(cap_c, 0.9), P, (dx, -0.39, 0.52), rot=(math.radians(-36), 0, 0), r=0.012)   # strap tabs
        elif acc == "beanie":
            self._cap(1.1, cap_c, (0, 0.15, 1.0), (0, -1.0, 0.42), thick=0.06, rough=0.9)
            ball(0.12, shade(cap_c, 1.2), P, (0, 0, 0.7), rough=0.9)
        elif acc == "headphones":
            stroke(arc_points(0, 0.02, 0.66, 0.66, 5, 175, 16), 0.045, "ink", P, (0, 0.02, 0.0), rough=0.5)
            for s in (-1, 1):
                cyl(0.2, 0.15, "ink", P, (s * 0.63, 0.02, -0.02), rot=(0, math.radians(90), 0), seg=20, rough=0.5)
        elif acc == "chain":
            pts = arc_points(0, 0.0, 0.26, 0.26, 200, 340, 12)
            stroke(pts, 0.026, "gold", self.torso, (0, -td / 2 - 0.02, TORSO - 0.02), rough=0.5)
        elif acc == "lanyard":
            stroke([(-0.18, 0), (0, -0.45), (0.18, 0)], 0.028, "red", self.torso, (0, -td / 2 - 0.02, TORSO))
            box((0.18, 0.02, 0.24), "white", self.torso, (0, -td / 2 - 0.035, TORSO - 0.58), r=0.02)
        elif acc == "safety_goggles":
            y = surf_y(ex, ez) - 0.05
            for s in (-1, 1):
                poly(arc_points(0, 0, 0.18, 0.16, 0, 360, 20)[:-1], "pastel_blue", P, (s * ex, y + 0.01, ez), thick=0.03,
                     rough=0.2, alpha=0.5)
                stroke(arc_points(0, 0, 0.19, 0.17, 0, 360, 20)[:-1], 0.025, "neon_green", P, (s * ex, y, ez), cyclic=True)
            ring = [(math.cos(a) * HR[0] * 1.03, math.sin(a) * HR[1] * 1.03, 0.0) for a in [i / 36 * math.tau for i in range(36)]]
            stroke(ring, 0.03, "neon_green", P, (0, 0, ez), cyclic=True)
        elif acc == "visor":
            ring = [(math.cos(a) * HR[0] * 1.06, math.sin(a) * HR[1] * 1.06, 0.0) for a in [i / 36 * math.tau for i in range(36)]]
            stroke(ring, 0.055, cap_c, P, (0, 0, 0.36), cyclic=True, rough=0.75)
            box((0.74, 0.5, 0.04), shade(cap_c, 0.95), P, (0, -0.58, 0.36), rot=(math.radians(8), 0, 0), r=0.03)
        elif acc == "bandana":
            ring = [(math.cos(a) * HR[0] * 1.05, math.sin(a) * HR[1] * 1.05, 0.0) for a in [i / 36 * math.tau for i in range(36)]]
            stroke(ring, 0.06, cap_c, P, (0, 0, 0.34), cyclic=True, rough=0.85)
            ball(0.12, cap_c, P, (0, 0.58, 0.34), rough=0.85)

    # -- face -----------------------------------------------------------------------------------------------------
    def set_expression(self, name):
        for o in self.face_parts:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                if o in sb_core._TRACK:
                    sb_core._TRACK.remove(o)
            except Exception:
                pass
        fn, n = REG["expression"][name]
        F = Face(self)
        fn(F, n)
        if not self.lod:
            F.build_variants(name)
        self.face_parts = F.parts
        self.groups = F.groups
        self.show("base")

    def show(self, state):
        """Flip the face: base | blink | half | open (variant parts are prebuilt and hidden by default)."""
        g = self.groups
        if not g:
            return

        def vis(name, on):
            for o in g.get(name, ()):
                o.hide_render = not on
                o.hide_viewport = not on

        vis("eyes", state != "blink")
        vis("blink", state == "blink")
        vis("mouth", state not in ("half", "open"))
        vis("half", state == "half")
        vis("open", state == "open")

    # -- posing ---------------------------------------------------------------------------------------------------
    def apply_pose(self, pose, facing_side=1):
        """Set joint transforms from the registered pose function; returns the PoseSpec."""
        sp = PoseSpec(self, facing_side)
        fn, n = REG["pose"][pose]
        fn(sp, n)
        sp.apply()
        if sp.finger:                                   # pointing: extend the index finger along the forearm
            hand = self.arms[0 if sp.finger < 0 else 1][2]
            pill(0.05, 0.3, self.skin, hand, (0, 0, -0.18))
        return sp


# ---------------------------------------------------------------------------------------------------------------
# face


class Face:
    """Draws expression parts on the head (all parts parented to the head centre), grouped for the talk/blink variants."""

    EX, EZ = 0.20, 0.0      # eye centre (x offset, height)
    MZ = -0.235             # mouth height
    BZ = 0.245              # brow height

    def __init__(self, ch: Char):
        self.ch = ch
        self.P = ch.hc
        self.parts = []
        self.groups: dict[str, list] = {}
        self.cur = "eyes"
        self.hair_off = 0.085 if ch.has_hair else 0.012     # brows float above hair that may reach the forehead

    def _add(self, o, group=None):
        self.parts.append(o)
        self.groups.setdefault(group or self.cur, []).append(o)
        return o

    def at(self, x, z, off=0.0):
        return (x, surf_y(x, z) - off, z), surf_rot(x, z)

    # eyes -------------------------------------------------------------------------------------------------------
    def oval_eye(self, s, sx=1.0, sz=1.0, dz=0.0):
        loc, rot = self.at(s * self.EX, self.EZ + dz, 0.0)
        self._add(ball(1, INK, self.P, loc, scale=(EYE_RX * sx, 0.045, EYE_RZ * sz), rot=rot, rough=0.2))

    def heart_eye(self, s):
        pts = []
        for i in range(24):
            t = i / 24 * math.tau
            pts.append((16 * math.sin(t) ** 3 / 17 * 0.19,
                        (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) / 17 * 0.19))
        loc, rot = self.at(s * self.EX, self.EZ + 0.01, 0.03)
        self._add(poly(pts, "red", self.P, loc, rot, thick=0.04, rough=0.4))

    def arc_eye(self, s, up=True):
        pts = arc_points(0, 0, 0.078, 0.055, 20, 160, 10) if up else arc_points(0, 0.04, 0.078, 0.04, 200, 340, 10)
        loc, rot = self.at(s * self.EX, self.EZ - (0.03 if up else 0.0), 0.012)
        self._add(stroke(pts, 0.026, INK, self.P, loc, rot))

    def lid(self, s):
        """Closed eye for the blink variant: a soft downward-curved lid line."""
        pts = arc_points(0, 0.03, 0.078, 0.045, 205, 335, 10)
        loc, rot = self.at(s * self.EX, self.EZ, 0.014)
        o = self._add(stroke(pts, 0.024, INK, self.P, loc, rot), "blink")
        o.hide_render = True
        return o

    # brows ------------------------------------------------------------------------------------------------------
    def brow(self, s, inner, outer, arch=0.0):
        pts = [(-s * 0.092, inner), (0, (inner + outer) / 2 + arch), (s * 0.092, outer)]
        loc, rot = self.at(s * self.EX, self.BZ, self.hair_off)
        self._add(stroke(pts, 0.027, BROW, self.P, loc, rot, rough=0.6), "brows")

    # mouths -----------------------------------------------------------------------------------------------------
    def mouth(self, kind, mz=None):
        mz = self.MZ if mz is None else mz
        P = self.P
        loc, rot = self.at(0, mz, 0.012)
        self.cur = "mouth"

        def st(pts, r=0.026):
            self._add(stroke(pts, r, INK, P, loc, rot))

        if kind == "flat":
            st([(-0.095, 0), (0.095, 0)], 0.024)
        elif kind == "firm":
            st([(-0.11, 0.015), (-0.05, 0), (0.05, 0), (0.11, 0.015)], 0.028)
        elif kind == "smile":
            st(arc_points(0, 0.07, 0.15, 0.1, 205, 335, 12), 0.028)
        elif kind == "smirk":
            st([(-0.11, 0.0), (-0.02, -0.025), (0.08, 0.0), (0.15, 0.065)], 0.028)
        elif kind == "frown":
            st(arc_points(0, -0.07, 0.14, 0.085, 30, 150, 12), 0.03)
        elif kind == "frown_small":
            st(arc_points(0, -0.05, 0.1, 0.06, 30, 150, 10), 0.026)
        elif kind == "wavy_side":
            st([(-0.08, 0.02), (0.0, -0.015), (0.08, 0.02), (0.15, -0.01), (0.2, 0.03)], 0.024)
        elif kind == "nervous":
            pts = arc_points(0, 0.06, 0.16, 0.09, 205, 335, 10)
            st([(x, z + (0.016 if i % 2 else -0.016)) for i, (x, z) in enumerate(pts)], 0.022)
        elif kind == "O":
            self._add(ball(1, "mouthdark", P, (loc[0], loc[1] + 0.01, loc[2] - 0.01), scale=(0.058, 0.03, 0.08), rot=rot, rough=0.3))
        elif kind == "small_o":
            self._add(ball(1, "mouthdark", P, (loc[0], loc[1] + 0.01, loc[2]), scale=(0.042, 0.03, 0.052), rot=rot, rough=0.3))
        elif kind in ("open_smile", "open_big"):
            rx, rz = (0.17, 0.12) if kind == "open_smile" else (0.2, 0.16)
            self._open_d(loc, rot, rx, rz)
        elif kind == "cry":
            pts = [(0.15 * math.cos(math.radians(a)), -0.03 + 0.1 * math.sin(math.radians(a))) for a in range(0, 181, 15)]
            self._add(poly(pts, "mouthdark", P, loc, rot, thick=0.03, rough=0.3))
            l2, r2 = self.at(0, mz - 0.03, 0.03)
            self._add(poly([(0.065 * math.cos(math.radians(a)), -0.02 + 0.035 * math.sin(math.radians(a))) for a in range(0, 181, 20)],
                           "tongue", P, l2, r2, thick=0.02, rough=0.3))
        elif kind == "teeth":
            l2, r2 = self.at(0, mz, 0.015)
            self._add(box((0.3, 0.03, 0.13), "white", P, l2, rot=r2, r=0.05, rough=0.4))
            l3 = (l2[0], l2[1] - 0.02, l2[2])
            for x in (-0.075, 0.0, 0.075):
                self._add(stroke([(x, 0.05), (x, -0.05)], 0.009, INK, P, l3, r2))
            self._add(stroke([(-0.14, 0.0), (0.14, 0.0)], 0.009, INK, P, l3, r2))
            self._add(stroke([(-0.15, 0.065), (0.15, 0.065), (0.15, -0.065), (-0.15, -0.065)], 0.014, INK, P, l3, r2, cyclic=True))
        self.cur = "eyes"

    def _open_d(self, loc, rot, rx, rz, group=None):
        """Open mouth: a dark half-disc (flat top) with a hint of tongue at the bottom."""
        P = self.P
        pts = [(rx * math.cos(math.radians(a)), 0.05 + rz * math.sin(math.radians(a))) for a in range(180, 361, 15)]
        self._add(poly(pts, "mouthdark", P, loc, rot, thick=0.03, rough=0.3), group)
        tp = [(0.55 * rx * math.cos(math.radians(a)), 0.05 - 0.66 * rz + 0.4 * rz * math.sin(math.radians(a)))
              for a in range(180, 361, 20)]
        l2 = (loc[0], loc[1] - 0.012, loc[2])
        self._add(poly(tp, "tongue", P, l2, rot, thick=0.02, rough=0.3), group)

    def talk_mouth(self, state, scale=1.0):
        """Generic talking mouth (open ellipse + tongue) at the mouth position, hidden until its variant is shown."""
        loc, rot = self.at(0, self.MZ - 0.01, 0.012)
        P = self.P
        rx, rz = ((0.07, 0.036) if state == "half" else (0.08, 0.086))
        rx, rz = rx * scale, rz * scale
        o = self._add(ball(1, "mouthdark", P, (loc[0], loc[1] + 0.01, loc[2]), scale=(rx, 0.03, rz), rot=rot, rough=0.3), state)
        o.hide_render = True
        if state == "open":
            t = self._add(ball(1, "tongue", P, (loc[0], loc[1] - 0.004, loc[2] - rz * 0.5), scale=(rx * 0.42, 0.026, rz * 0.26),
                               rot=rot, rough=0.3), state)
            t.hide_render = True

    def build_variants(self, name):
        for s in (-1, 1):
            self.lid(s)
        sc = TALK_SCALE.get(name, 1.0)
        self.talk_mouth("half", sc)
        self.talk_mouth("open", sc)
        for g in ("blink", "half", "open"):
            for o in self.groups.get(g, ()):
                o.hide_render = True
                o.hide_viewport = True

    # extras -----------------------------------------------------------------------------------------------------
    def sweat(self):
        loc, rot = self.at(0.4, 0.2, 0.03)
        self._add(ball(1, "tear", self.P, (loc[0] + 0.02, loc[1], loc[2] - 0.03), scale=(0.065, 0.045, 0.08), rot=rot, rough=0.2), "extra")
        self._add(obj(cyl_mesh(0.052, 0.0, 0.11, 14), "tear", self.P, (loc[0] + 0.02, loc[1], loc[2] + 0.06), rot, name="drop", rough=0.2), "extra")

    def tears(self):
        for s in (-1, 1):
            loc, rot = self.at(s * self.EX, self.EZ - 0.12, 0.03)
            self._add(stroke([(0, 0.0), (s * 0.02, -0.12), (s * 0.03, -0.24)], 0.05, "tear", self.P, loc, rot, rough=0.2), "extra")
            self._add(ball(1, "tear", self.P, (loc[0] + s * 0.04, loc[1] - 0.02, loc[2] - 0.3), scale=(0.045, 0.035, 0.065), rot=rot, rough=0.2), "extra")

    def zzz(self):
        for dx, dz, sz in ((0.66, 0.5, 0.18), (0.86, 0.76, 0.25), (1.08, 1.04, 0.33)):
            self._add(text("Z", sz, "pastel_blue", self.P, (dx, -0.1, dz), extrude=0.04), "extra")


# generic talking-mouth size per expression
TALK_SCALE = {"shocked": 1.25, "laughing": 1.2, "scared": 1.1, "sad": 0.85, "crying": 0.9, "sleepy": 0.8, "angry": 1.0,
              "determined": 0.95, "smug": 0.9}

# expression table: eyes kind, per-eye brows (inner, outer, arch) [left, right], mouth, extras
EXPR = {
    "neutral": dict(eyes="oval", brows=[(0.0, 0.0, 0.0)] * 2, mouth="flat"),
    "happy": dict(eyes="oval", brows=[(0.03, 0.03, 0.03)] * 2, mouth="smile"),
    "smug": dict(eyes="half", brows=[(0.0, 0.05, 0.02), (-0.03, -0.045, 0.0)], mouth="smirk"),
    "shocked": dict(eyes="wide", brows=[(0.1, 0.1, 0.05)] * 2, mouth="O"),
    "angry": dict(eyes="oval_small", brows=[(-0.06, 0.05, 0.0)] * 2, mouth="frown"),
    "sad": dict(eyes="oval", brows=[(0.075, -0.02, 0.0)] * 2, mouth="frown_small"),
    "crying": dict(eyes="oval", brows=[(0.085, -0.02, 0.0)] * 2, mouth="cry", extra=["tears"]),
    "scared": dict(eyes="wide", brows=[(0.13, 0.08, 0.02)] * 2, mouth="teeth"),
    "confused": dict(eyes="oval", brows=[(0.09, 0.1, 0.05), (-0.015, -0.01, 0.0)], mouth="wavy_side"),
    "love": dict(eyes="heart", brows=[(0.05, 0.04, 0.03)] * 2, mouth="open_smile"),
    "sleepy": dict(eyes="sleepy", brows=[(0.02, -0.03, 0.0)] * 2, mouth="small_o", extra=["zzz"]),
    "determined": dict(eyes="oval_big", brows=[(-0.05, 0.015, 0.0)] * 2, mouth="firm"),
    "laughing": dict(eyes="arc_up", brows=[(0.06, 0.05, 0.03)] * 2, mouth="open_big"),
    "sweating": dict(eyes="oval", brows=[(0.07, 0.04, 0.0)] * 2, mouth="nervous", extra=["sweat"]),
}


@register("expression", "neutral", "happy", "smug", "shocked", "angry", "sad", "crying", "scared", "confused", "love",
          "sleepy", "determined", "laughing", "sweating")
def _expression(F: Face, name):
    spec = EXPR[name]
    eyes = spec["eyes"]
    for s in (-1, 1):
        F.cur = "eyes"
        if eyes == "oval":
            F.oval_eye(s)
        elif eyes == "oval_small":
            F.oval_eye(s, 0.95, 0.85, -0.005)
        elif eyes == "oval_big":
            F.oval_eye(s, 1.08, 1.08)
        elif eyes == "wide":
            F.oval_eye(s, 1.2, 1.3)
        elif eyes == "half":
            F.oval_eye(s, 1.05, 0.55, -0.02)
        elif eyes == "sleepy":
            F.oval_eye(s, 1.05, 0.32, -0.03)
        elif eyes == "arc_up":
            F.arc_eye(s, True)
        elif eyes == "heart":
            F.heart_eye(s)
        inner, outer, arch = spec["brows"][0 if s < 0 else 1]
        F.brow(s, inner, outer, arch)
    F.mouth(spec["mouth"])
    for e in spec.get("extra", []):
        getattr(F, e)()


# ---------------------------------------------------------------------------------------------------------------
# poses


def solve_arm(shoulder: Vector, target: Vector, pole: Vector, l1=L_UP, l2=L_FORE + 0.06):
    """Two-bone IK: returns (elbow, hand) positions."""
    d = target - shoulder
    dist = d.length
    maxr, minr = (l1 + l2) * 0.995, abs(l1 - l2) + 0.03
    dist_c = min(max(dist, minr), maxr)
    dirv = d.normalized() if dist > 1e-6 else Vector((0, 0, -1))
    a = (l1 * l1 - l2 * l2 + dist_c * dist_c) / (2 * dist_c)
    h = math.sqrt(max(l1 * l1 - a * a, 0.0))
    pp = pole - dirv * pole.dot(dirv)
    if pp.length < 1e-4:
        pp = Vector((0, 1, 0)) - dirv * dirv.y
    pp.normalize()
    return shoulder + dirv * a + pp * h, shoulder + dirv * dist_c


class PoseSpec:
    """Mutable pose description filled by the registered pose functions, then applied to the rig."""

    def __init__(self, ch: Char, facing_side: int):
        self.ch = ch
        self.fs = facing_side            # +1 = the character's R arm (screen right), -1 = L
        self.hips_z = HIP
        self.hips_rx = 0.0
        self.lean = 0.0
        self.head = (0.0, 0.0, 0.0)      # rx, ry, rz degrees
        self.hand = {-1: None, 1: None}  # side -> (x, y, z) in body coordinates (feet at z=0, standing)
        self.pole = {-1: (-0.6, 0.35, -1.0), 1: (0.6, 0.35, -1.0)}
        self.leg = {-1: (0.0, 0.0), 1: (0.0, 0.0)}   # (hip forward deg, knee bend deg)
        self.leg_out = 0.0
        self.seat = None     # None | "chair" | "desk"
        self.shoulder_up = 0.0
        self.mount = None    # torso-frame centre for two-handed holds
        self.prop_side = 1   # which hand carries a generic prop
        self.default_prop = None
        self.finger = None
        self.sleep = False
        b = ch.b
        w = b["sx"] + b["ar"] * 0.9
        for s in (-1, 1):
            self.hand[s] = (s * (w + 0.04), -0.04, 0.60)

    def apply(self):
        ch = self.ch
        ch.hips.location = (0, 0, self.hips_z)
        ch.hips.rotation_euler = (math.radians(self.hips_rx), 0, 0)
        ch.torso.rotation_euler = (math.radians(self.lean), 0, 0)
        hx, hy, hz = self.head
        ch.neck.rotation_euler = (math.radians(hx), math.radians(hy), math.radians(hz))
        for i, s in enumerate((-1, 1)):
            hip, knee = ch.legs[i]
            fwd, bend = self.leg[s]
            hip.rotation_euler = (math.radians(-fwd), math.radians(-self.leg_out * s), 0)
            knee.rotation_euler = (math.radians(bend), 0, 0)
        for i, s in enumerate((-1, 1)):
            sh, el, _hand = ch.arms[i]
            sz = SHOULDER_Z + self.shoulder_up
            sh.location = (s * ch.b["sx"], 0, sz)
            tx, ty, tz = self.hand[s]
            target = Vector((tx, ty, tz - HIP))
            elbow, h = solve_arm(Vector((s * ch.b["sx"], 0, sz)), target, Vector(self.pole[s]))
            u, f = elbow - Vector((s * ch.b["sx"], 0, sz)), h - elbow
            down = Vector((0, 0, -1))
            q1 = down.rotation_difference(u)
            qf = down.rotation_difference(f)
            sh.rotation_quaternion = q1
            el.rotation_quaternion = q1.inverted() @ qf
            ch.hand_world[s] = h   # torso frame
        ch.pose_spec = self


@register("pose", "stand")
def _stand(sp, n):
    sp.hand[-1] = (-0.70, -0.06, 0.66)
    sp.hand[1] = (0.70, -0.06, 0.66)


@register("pose", "walk")
def _walk(sp, n):
    sp.hips_z = HIP + 0.02
    sp.lean = 4
    sp.leg = {-1: (28, 4), 1: (-22, 38)}
    sp.hand[-1] = (-0.66, -0.42, 0.86)
    sp.hand[1] = (0.66, 0.30, 0.78)
    sp.pole[-1] = (-0.5, 0.2, -1)
    sp.pole[1] = (0.5, 0.2, -1)


@register("pose", "run")
def _run(sp, n):
    sp.hips_z = HIP + 0.06
    sp.lean = 16
    sp.leg = {-1: (58, 24), 1: (-30, 78)}
    sp.hand[-1] = (-0.62, -0.68, 1.12)
    sp.hand[1] = (0.62, 0.36, 0.98)
    sp.pole[-1] = (-0.4, 0.5, 0.1)
    sp.pole[1] = (0.5, 0.6, -0.4)
    sp.head = (-8, 0, 0)


@register("pose", "sit")
def _sit(sp, n):
    sp.hips_z = 0.42
    sp.leg = {-1: (92, 90), 1: (92, 90)}
    sp.leg_out = 3
    sp.seat = "chair"
    sp.hand[-1] = (-0.50, -0.55, 0.52)
    sp.hand[1] = (0.50, -0.55, 0.52)
    sp.pole[-1] = (-0.6, 0.2, -1)
    sp.pole[1] = (0.6, 0.2, -1)


@register("pose", "point")
def _point(sp, n):
    s = sp.fs
    sp.hand[s] = (s * 0.42, -1.0, 1.30)
    sp.pole[s] = (s * 0.5, 0.3, -1)
    sp.hand[-s] = (-s * 0.70, -0.06, 0.66)
    sp.prop_side = -s
    sp.finger = s


@register("pose", "arms_up")
def _arms_up(sp, n):
    sp.hand[-1] = (-0.78, -0.1, 2.38)
    sp.hand[1] = (0.78, -0.1, 2.38)
    sp.pole[-1] = (-0.7, 0.2, 0.0)
    sp.pole[1] = (0.7, 0.2, 0.0)
    sp.head = (-8, 0, 0)


@register("pose", "arms_crossed")
def _arms_crossed(sp, n):
    sp.hand[-1] = (0.40, -0.52, 1.10)
    sp.hand[1] = (-0.40, -0.58, 1.02)
    sp.pole[-1] = (-0.2, -0.3, -1)
    sp.pole[1] = (0.2, -0.3, -1)


@register("pose", "facepalm")
def _facepalm(sp, n):
    s = sp.fs
    sp.hand[s] = (s * 0.30, -0.58, 1.68)
    sp.pole[s] = (s * 0.9, 0.1, -0.2)
    sp.hand[-s] = (-s * 0.70, -0.06, 0.66)
    sp.head = (14, s * 6, 0)
    sp.lean = 4
    sp.prop_side = -s


@register("pose", "shrug")
def _shrug(sp, n):
    sp.shoulder_up = 0.08
    sp.hand[-1] = (-0.95, -0.55, 1.28)
    sp.hand[1] = (0.95, -0.55, 1.28)
    sp.pole[-1] = (-0.2, 0.2, -1)
    sp.pole[1] = (0.2, 0.2, -1)
    sp.head = (0, 8, 0)


@register("pose", "hands_on_hips")
def _hoh(sp, n):
    bx = sp.ch.b["tw"] / 2 + 0.06
    sp.hand[-1] = (-bx, -0.10, 0.92)
    sp.hand[1] = (bx, -0.10, 0.92)
    sp.pole[-1] = (-1.0, 0.0, -0.1)
    sp.pole[1] = (1.0, 0.0, -0.1)
    sp.head = (-3, 0, 0)


@register("pose", "phone")
def _phone(sp, n):
    # chest height and out to the side, looking down at it: the face stays visible in closeups
    sp.hand[1] = (0.26, -0.72, 1.06)
    sp.pole[1] = (0.6, 0.2, -1)
    sp.hand[-1] = (-0.70, -0.06, 0.66)
    sp.head = (20, 0, 0)
    sp.prop_side = 1
    sp.default_prop = "phone"


@register("pose", "typing")
def _typing(sp, n):
    _sit(sp, n)
    sp.seat = "desk"
    sp.hand[-1] = (-0.26, -0.80, 1.05)
    sp.hand[1] = (0.26, -0.80, 1.05)
    sp.lean = 8
    sp.head = (10, 0, 0)
    sp.default_prop = "laptop"


@register("pose", "drink")
def _drink(sp, n):
    sp.hand[1] = (0.18, -0.62, 1.55)
    sp.pole[1] = (0.6, 0.3, -1)
    sp.hand[-1] = (-0.70, -0.06, 0.66)
    sp.head = (-10, 0, 0)
    sp.prop_side = 1
    sp.default_prop = "red_cup"


@register("pose", "hold")
def _hold(sp, n):
    sp.hand[-1] = (-0.28, -0.62, 1.02)
    sp.hand[1] = (0.28, -0.62, 1.02)
    sp.mount = (0, -0.7, 1.02)


@register("pose", "sleep")
def _sleep(sp, n):
    _sit(sp, n)
    sp.seat = "desk"
    sp.lean = 16
    sp.hand[-1] = (-0.42, -0.85, 1.0)
    sp.hand[1] = (0.42, -0.85, 1.0)
    sp.head = (-4, 18, 0)
    sp.sleep = True


@register("pose", "fall")
def _fall(sp, n):
    sp.hips_z = 1.05
    sp.hips_rx = -58
    sp.leg = {-1: (75, 25), 1: (52, 55)}
    sp.hand[-1] = (-1.05, 0.3, 2.1)
    sp.hand[1] = (1.05, 0.4, 1.9)
    sp.pole[-1] = (-1, 0, 0.2)
    sp.pole[1] = (1, 0, 0.2)
    sp.head = (38, 0, 0)


@register("pose", "kneel")
def _kneel(sp, n):
    sp.hips_z = 0.50
    sp.leg = {-1: (84, 88), 1: (4, 92)}
    sp.lean = 8
    sp.hand[-1] = (-0.55, -0.45, 0.78)
    sp.hand[1] = (0.55, -0.40, 0.78)
    sp.head = (6, 0, 0)


@register("pose", "cower")
def _cower(sp, n):
    sp.hips_z = 0.50
    sp.leg = {-1: (95, 118), 1: (95, 118)}
    sp.lean = 22
    sp.hand[-1] = (-0.42, -0.45, 1.72)
    sp.hand[1] = (0.42, -0.45, 1.72)
    sp.pole[-1] = (-1, 0.1, 0.5)
    sp.pole[1] = (1, 0.1, 0.5)
    sp.head = (8, 0, 0)


@register("pose", "flex")
def _flex(sp, n):
    sp.hand[-1] = (-1.16, -0.05, 1.76)
    sp.hand[1] = (1.16, -0.05, 1.76)
    sp.pole[-1] = (-1.0, 0.0, -0.2)
    sp.pole[1] = (1.0, 0.0, -0.2)
    sp.leg_out = 5


@register("pose", "wave")
def _wave(sp, n):
    sp.hand[1] = (0.62, -0.25, 2.32)
    sp.pole[1] = (1.0, 0.3, 0.0)
    sp.hand[-1] = (-0.70, -0.06, 0.66)
    sp.head = (0, 5, 0)
    sp.prop_side = -1
