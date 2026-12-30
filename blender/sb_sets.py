"""Blender-side sets: warm walls, a few signature shapes and enough furniture to feel lived in (2026-12-28 look:
warm, furnished rooms like the reference), a warm floor. Floor at z=0, back wall at y=BACK_Y, camera at -Y. Everything
is matte and solid-coloured; the soft, warm lighting comes from ``sb_frame.add_lights``. Living spaces seat people on a
shared couch (``seat_style``)."""

from __future__ import annotations

import math
import random

from sb_core import _hex, ball, box, cyl, empty, poly, register, shade, stroke, text

BACK_Y = 4.2
RAD = math.radians

# warm floors / muted wall colours (sRGB hex)
WOOD = _hex(0xA8693C)
CREAM = _hex(0xDCD3C2)
GOLD = _hex(0xD6AE3F)
WALL = {
    "slate": _hex(0x63768D), "sage": _hex(0x7E9C8A), "maroon": _hex(0x8E4F4F), "plum": _hex(0x6B5A82), "taupe": _hex(0x85736A),
    "sky": _hex(0x8EB8D8), "mint": _hex(0x8DB7A5), "teal": _hex(0x5B8A8C), "forest": _hex(0x58786A), "butter": _hex(0xD9C27F),
    "tan": _hex(0xBEA582), "aqua": _hex(0x8EC4C4), "lavender": _hex(0xA79DC4), "steel": _hex(0x5C7390), "night": _hex(0x3B4A86),
    "rose": _hex(0xC99A98), "ochre": _hex(0xC9A25E), "grass": _hex(0x72A85A), "asphalt": _hex(0x5B6069), "tile": _hex(0xD2D8D6),
    # warm living-space colours (2026-12-28 look)
    "peach": _hex(0xE3A07F), "deep_teal": _hex(0x3E6B66), "terracotta": _hex(0xC97B5E), "dusty_blue": _hex(0x7F95AE),
}


class SetCtx:
    """Helpers + lighting description shared by the set builders."""

    def __init__(self, name):
        self.name = name
        self.rng = random.Random(name)
        self.light = dict(world=((1.0, 0.95, 0.9), 1.0), key=(1.0, (1.0, 0.93, 0.84)), fill=(0.5, (1.0, 0.95, 0.9)),
                          rim=(0.0, (1.0, 1.0, 1.0)))
        self.seat_style = "chair"   # "couch": sitting people get a shared couch (living spaces)
        self.extra = []          # (type, loc, color, energy, size)
        self.seat_c = "brown"
        self.table_c = WOOD
        self.floor_c = WOOD
        self.crowd_y = (2.2, 3.6)

    # --- primitives -----------------------------------------------------------------------------------------
    def bx(self, cx, cy_, z0, sx, sy, sz, c, r=0.1, rot=0.0, **mk):
        return box((sx, sy, sz), c, None, (cx, cy_, z0 + sz / 2), (0, 0, rot), r=r, **mk)

    def cy(self, cx, cy_, z0, rad, h, c, r2=None, seg=28, **mk):
        return cyl(rad, h, c, None, (cx, cy_, z0 + h / 2), r2=r2, seg=seg, **mk)

    def ball(self, cx, cy_, cz, rad, c, scale=None, **mk):
        return ball(rad, c, None, (cx, cy_, cz), scale=scale, **mk)

    def text(self, s, size, c, loc, **mk):
        return text(s, size, c, None, loc, **mk)

    # --- architecture ---------------------------------------------------------------------------------------
    def floor(self, c, outdoor=False):
        self.floor_c = c
        box((90, 60, 0.4), c, None, (0, 10, -0.2), r=0.0, rough=0.9)

    def rug(self, x, y, rx, ry, c=CREAM):
        o = cyl(1.0, 0.025, c, None, (x, y, 0.014), seg=48, rough=0.95)
        o.scale = (rx, ry, 1.0)
        return o

    def walls(self, c, h=16.0, y=BACK_Y, side_x=8.0, base=None):
        o = box((60, 0.4, h), c, None, (0, y + 0.2, h / 2), r=0.0, rough=0.95)
        o.visible_shadow = False
        for s in (-1, 1):
            o = box((0.4, 30, h), shade(c, 0.94), None, (s * (side_x + 0.2), y - 10, h / 2), r=0.0, rough=0.95)
            o.visible_shadow = False
        if base:
            box((60, 0.1, 0.32), base, None, (0, y - 0.04, 0.16), r=0.02)

    def disc(self, x, z, r, c, rim=None, y=BACK_Y):
        """Flat round shape on the back wall (clock, sign, button)."""
        if rim:
            cyl(r * 1.12, 0.05, rim, None, (x, y - 0.05, z), rot=(RAD(90), 0, 0), seg=40)
        cyl(r, 0.06, c, None, (x, y - 0.08, z), rot=(RAD(90), 0, 0), seg=40)

    def panel(self, x, z, w, h, c, frame=None, y=BACK_Y, rot=0.0, r=0.03):
        """Flat rectangle on the back wall (poster, board, screen, door leaf)."""
        if frame:
            box((w + 0.22, 0.06, h + 0.22), frame, None, (x, y - 0.05, z), (0, rot, 0), r=r)
        return box((w, 0.07, h), c, None, (x, y - 0.1, z), (0, rot, 0), r=r)

    def clock(self, x, z, r=0.5):
        self.disc(x, z, r, _hex(0xF1EEE6), rim=_hex(0x8A8F96))
        stroke([(0, 0), (0, r * 0.62)], 0.035, "ink", None, (x, BACK_Y - 0.14, z))
        stroke([(0, 0), (r * 0.42, 0)], 0.035, "ink", None, (x, BACK_Y - 0.14, z))

    def window(self, x, z, w=1.8, h=2.0, sky=_hex(0xA9D4F0)):
        self.panel(x, z, w, h, sky, frame="white", r=0.02)
        box((0.06, 0.08, h), "white", None, (x, BACK_Y - 0.13, z), r=0.0)
        box((w, 0.08, 0.06), "white", None, (x, BACK_Y - 0.13, z), r=0.0)

    def door(self, x, c=_hex(0x2F6B4F), w=1.5, h=3.3, frame="white"):
        self.panel(x, h / 2, w, h, c, frame=frame)
        self.disc(x + w * 0.32, h * 0.5, 0.07, GOLD)

    def board(self, x, z, w=3.0, h=1.6, marks=True):
        self.panel(x, z, w, h, _hex(0xF3F1EA), frame=_hex(0x9AA0A8))
        if marks:
            for i in range(3):
                box((w * (0.5 - 0.1 * i), 0.03, 0.06), _hex(0x3A5BA0) if i != 1 else _hex(0xC04A3A), None,
                    (x - w * 0.12 + 0.1 * i, BACK_Y - 0.15, z + h * 0.22 - i * h * 0.22), r=0.02)

    def poster(self, x, z, w=1.2, h=1.7, c1="navy", c2="yellow", kind=0):
        self.panel(x, z, w, h, c1, frame="white")
        if kind % 2 == 0:
            ball(w * 0.28, c2, None, (x, BACK_Y - 0.16, z + h * 0.1), scale=(w * 0.28, 0.03, w * 0.28))
        else:
            poly([(-w * 0.3, -h * 0.25), (w * 0.3, -h * 0.25), (0, h * 0.25)], c2, None, (x, BACK_Y - 0.15, z), thick=0.03)

    def shelf(self, x, y, w=2.4, h=3.4, rows=4, c=WOOD, books=True):
        e = empty("shelf", None, (x, y, 0))
        box((w, 0.7, h), shade(c, 0.78), e, (0, 0, h / 2), r=0.05)
        rh = (h - 0.2) / rows
        cols = ["red", "blue", "yellow", "green", "orange", "pastel_blue"]
        rng = random.Random(int(x * 10 + y))
        for k in range(rows):
            z0 = 0.12 + k * rh
            box((w - 0.16, 0.5, rh - 0.1), shade(c, 0.45), e, (0, -0.12, z0 + (rh - 0.1) / 2), r=0.03)
            if books:
                xx = -w / 2 + 0.2
                while xx < w / 2 - 0.4:
                    bw = rng.uniform(0.18, 0.3)
                    box((bw, 0.36, (rh - 0.1) * rng.uniform(0.6, 0.85)), rng.choice(cols), e,
                        (xx + bw / 2, -0.17, z0 + 0.04 + (rh - 0.1) * 0.4), r=0.03)
                    xx += bw + 0.03
        return e

    def table(self, x, y, w=2.2, d=1.2, h=1.1, c=None, rot=0.0):
        c = c or self.table_c
        e = empty("table", None, (x, y, 0), (0, 0, rot))
        box((w, d, 0.14), c, e, (0, 0, h - 0.07), r=0.06)
        for sx in (-1, 1):
            for sy in (-1, 1):
                box((0.14, 0.14, h - 0.12), shade(c, 0.78), e, (sx * (w / 2 - 0.2), sy * (d / 2 - 0.2), (h - 0.12) / 2), r=0.04)
        return e

    def chair(self, x, y, c="red", rot=0.0, h=0.6):
        e = empty("chair", None, (x, y, 0), (0, 0, rot))
        box((0.7, 0.7, 0.12), c, e, (0, 0, h), r=0.06)
        box((0.7, 0.12, 0.7), c, e, (0, 0.3, h + 0.36), r=0.06)
        for sx in (-1, 1):
            for sy in (-1, 1):
                box((0.08, 0.08, h), "dark_metal", e, (sx * 0.28, sy * 0.28, h / 2), r=0.02)
        return e

    def couch(self, x, y, w=3.4, c="green", rot=0.0):
        e = empty("couch", None, (x, y, 0), (0, 0, rot))
        box((w, 1.2, 0.55), shade(c, 0.88), e, (0, 0, 0.28), r=0.16)
        box((w - 1.0, 0.95, 0.3), c, e, (0, -0.1, 0.65), r=0.14)
        box((w, 0.45, 1.05), c, e, (0, 0.45, 0.98), r=0.2)
        for s in (-1, 1):
            box((0.5, 1.2, 0.95), shade(c, 0.94), e, (s * (w / 2 - 0.25), 0, 0.55), r=0.2)
        return e

    def bed(self, x, y, sheet="blue", pillow="white", rot=0.0):
        e = empty("bed", None, (x, y, 0), (0, 0, rot))
        box((1.9, 3.2, 0.45), "dark_wood", e, (0, 0, 0.22), r=0.08)
        box((1.8, 3.1, 0.32), "white", e, (0, 0, 0.6), r=0.14)
        box((1.84, 2.0, 0.16), sheet, e, (0, -0.5, 0.78), r=0.1)
        box((1.2, 0.7, 0.26), pillow, e, (0, 1.15, 0.88), r=0.13)

    def tree(self, x, y, h=4.5, c=_hex(0x5DA85A)):
        cyl(0.28, h * 0.45, "brown", None, (x, y, h * 0.22), seg=14)
        ball(1, c, None, (x, y, h * 0.7), scale=(1.5, 1.5, 1.4))

    def car(self, x, y, c="red", rot=0.0, scale=1.0):
        e = empty("car", None, (x, y, 0), (0, 0, rot), scale=scale)
        box((3.6, 1.7, 0.75), c, e, (0, 0, 0.66), r=0.28)
        box((2.0, 1.55, 0.7), c, e, (-0.1, 0, 1.28), r=0.3)
        box((1.8, 1.58, 0.42), _hex(0xA9D4F0), e, (-0.1, 0, 1.3), r=0.14)
        for sx in (-1, 1):
            for sy in (-1, 1):
                cyl(0.38, 0.3, "ink", e, (sx * 1.15, sy * 0.85, 0.38), rot=(RAD(90), 0, 0), seg=20)
        return e

    def neon(self, s, size, c, loc, rot=0.0):
        t = text(s, size, c, None, loc, extrude=0.05, emit=3.0)
        t.rotation_euler = (math.pi / 2, 0, rot)
        return t

    def spot(self, loc, color, energy, size=1.2, kind="POINT"):
        self.extra.append((kind, loc, color, energy, size))

    def room(self, wall, floor=WOOD, base=None, world=None):
        self.floor(floor)
        self.walls(WALL.get(wall, wall), base=base)
        if world:
            self.light.update(world=world)


# ---------------------------------------------------------------------------------------------------------------
# indoor residential


@register("set", "dorm_room")
def _dorm(S):
    S.room("peach", base=_hex(0xF2E9DC))
    S.rug(0.0, 0.6, 2.6, 1.4, _hex(0xC9A7A0))
    S.window(2.4, 4.6, 1.7, 2.0, sky=_hex(0x9CC9E6))
    for sx in (-1, 1):                                              # curtains
        S.bx(2.4 + sx * 1.15, BACK_Y - 0.25, 2.9, 0.45, 0.12, 3.0, _hex(0xB5523E), r=0.08)
    S.panel(-2.1, 5.0, 1.0, 1.25, _hex(0x3E8A8C), frame=_hex(0xF4EFE6))   # framed art: teal with a yellow square
    S.panel(-2.1, 5.0, 0.42, 0.42, _hex(0xE7C048), y=BACK_Y - 0.06)
    S.panel(-0.9, 4.75, 0.62, 0.62, _hex(0xE7C048), frame=_hex(0xF4EFE6))
    S.couch(0.0, 3.1, 4.2, _hex(0xE9DDC6))
    S.bed(-4.4, 2.3, _hex(0xD95A4A))
    S.table(4.2, 3.0, 1.8, 0.9, 1.1)
    S.bx(4.2, 2.4, 1.1, 0.8, 0.06, 0.56, "ink", r=0.04)          # laptop screen on the desk
    S.cy(-2.9, 3.4, 0, 0.05, 2.6, _hex(0x2F2F36))                  # floor lamp, warm glow
    S.cy(-2.9, 3.4, 2.5, 0.42, 0.5, _hex(0xF6E7C8), r2=0.3, emit=1.2)
    S.spot((-2.9, 3.0, 2.7), (1.0, 0.82, 0.6), 120, 0.8)
    S.cy(3.0, 3.4, 0, 0.32, 0.6, _hex(0xC97B5E), r2=0.26)           # plant
    S.ball(3.0, 3.4, 1.05, 0.55, _hex(0x5E9A5A), scale=(0.55, 0.5, 0.6))
    S.seat_c = _hex(0xE9DDC6)
    S.seat_style = "couch"


@register("set", "frat_living_room")
def _frat_lr(S):
    S.room("maroon", base=_hex(0xE8E2D4), world=((1.0, 0.93, 0.88), 1.0))
    S.rug(0.0, 0.8, 2.8, 1.7, _hex(0xD9CBB0))
    S.disc(2.3, 4.8, 0.55, GOLD, rim=_hex(0xE8E2D4))
    S.panel(-2.3, 4.7, 1.7, 1.2, _hex(0x2C4A7A), frame="white")          # flag with the house mark
    stroke([(-0.3, -0.25), (0, 0.25), (0.3, -0.25), (-0.3, -0.25)], 0.03, "yellow", None, (-2.5, BACK_Y - 0.17, 4.7))
    text("B", 0.55, "yellow", None, (-2.05, BACK_Y - 0.17, 4.7), extrude=0.03)
    S.couch(0.0, 3.0, 4.0, _hex(0x4C7A57))
    S.table(0.0, 1.2, 1.9, 0.9, 0.62)
    for x in (-0.4, 0.15):
        S.cy(x, 1.2, 0.62, 0.15, 0.32, "red", r2=0.11, seg=16)
    S.seat_c = _hex(0x4C7A57)
    S.seat_style = "couch"


@register("set", "frat_party")
def _frat_party(S):
    S.room("plum", floor=_hex(0x8A5A40), world=((0.85, 0.75, 1.0), 1.8))
    S.light["key"] = (0.85, (1.0, 0.9, 0.95))
    S.spot((-3.2, -2.0, 3.0), (1.0, 0.35, 0.65), 260, 1.5)             # party lights: pink from the left, cyan from the right
    S.spot((3.2, -2.0, 3.0), (0.35, 0.8, 1.0), 260, 1.5)
    S.disc(2.3, 4.9, 0.55, _hex(0xE8E2F4), rim=_hex(0x9A93B8))            # disco ball
    S.panel(-2.3, 4.7, 2.2, 0.8, _hex(0xE05A8A), frame=None)
    S.neon("PARTY", 0.5, "white", (-2.3, BACK_Y - 0.2, 4.7))
    S.table(0.0, 2.7, 3.2, 1.2, 1.1, "white")
    for tri_x, sgn in ((-1.0, 1), (1.0, -1)):
        for r_i in range(3):
            for k in range(r_i + 1):
                S.cy(tri_x + sgn * r_i * 0.24, 2.7 + (k - r_i / 2) * 0.26, 1.1, 0.1, 0.22, "red", r2=0.08, seg=14)
    S.crowd_y = (2.6, 3.8)


@register("set", "frat_basement")
def _frat_basement(S):
    S.room("taupe", floor=_hex(0x9A7458), base=_hex(0x6E5A50), world=((1.0, 0.88, 0.78), 1.6))
    S.spot((0.0, -1.5, 3.4), (1.0, 0.8, 0.5), 180, 1.5)                  # warm bulb
    S.panel(2.3, 4.6, 1.8, 1.0, _hex(0xD6574A), frame=None)
    S.neon("BEER", 0.5, "white", (2.3, BACK_Y - 0.2, 4.6))
    stroke([(-2.4 + i * 0.6, 5.2 - 0.25 * math.sin(i / 8 * math.pi)) for i in range(9)], 0.02, "ink", None,
           (0, BACK_Y - 0.15, 0))
    for i in range(9):
        ball(0.09, "yellow", None, (-2.4 + i * 0.6, BACK_Y - 0.16, 5.0 - 0.25 * math.sin(i / 8 * math.pi)), emit=2.0)
    S.couch(-3.3, 3.3, 3.0, _hex(0x7A5A3A))
    S.bx(1.2, 2.9, 0, 3.0, 1.7, 0.95, _hex(0x5A3A26), r=0.1)             # pool table
    S.bx(1.2, 2.9, 0.95, 2.6, 1.4, 0.1, _hex(0x3F8A5A), r=0.04)
    S.seat_c = _hex(0x7A5A3A)
    S.seat_style = "couch"


# ---------------------------------------------------------------------------------------------------------------
# academic


@register("set", "lecture_hall")
def _lecture(S):
    S.room("terracotta", floor=_hex(0x9C6C4A), base=_hex(0xE8E2D4))
    S.panel(0.0, 4.9, 3.8, 2.0, _hex(0xF3F1EA), frame=_hex(0x6A6F7A))        # projector screen
    stroke([(-1.4, 0.6), (-0.5, 0.2), (0.2, 0.7), (1.3, 0.1)], 0.04, "blue", None, (0, BACK_Y - 0.16, 4.9))
    S.clock(-3.6, 4.7, 0.45)
    for i, (y, h) in enumerate(((2.0, 0.3), (3.0, 0.6))):                # two low tiers of seat blocks
        S.bx(0, y + 0.6, 0, 10.0, 0.9, h, _hex(0x7C6A90), r=0.05)
        for x in (-3.8, -1.9, 0.0, 1.9, 3.8):
            S.bx(x, y + 0.15, h, 1.1, 0.5, 0.55, _hex(0xD9824A), r=0.14)
    S.seat_c = _hex(0xD9824A)
    S.crowd_y = (2.2, 3.4)


@register("set", "classroom")
def _classroom(S):
    S.room("rose", base=_hex(0xE8E2D4))
    S.board(-2.1, 4.7, 2.8, 1.4)
    S.clock(2.5, 4.8, 0.45)
    for x in (-3.4, 3.4):
        S.table(x, 2.8, 1.5, 0.9, 0.95, _hex(0xC9A474))
        S.chair(x, 2.0, _hex(0x4A7AB5), h=0.55)
    S.seat_c = _hex(0x4A7AB5)


@register("set", "engineering_lab")
def _lab(S):
    S.room("teal", floor=_hex(0x9C6C4A), base=_hex(0xE8E2D4))
    S.board(-2.2, 4.7, 2.8, 1.4)
    S.poster(2.4, 4.7, 1.0, 1.4, "yellow", "red", 1)
    S.table(3.2, 3.0, 3.2, 1.2, 1.15, _hex(0xDADFE4))
    S.bx(3.7, 3.0, 1.15, 0.9, 0.5, 0.6, _hex(0x4A505A), r=0.06)           # oscilloscope
    S.bx(3.7, 2.72, 1.5, 0.6, 0.04, 0.3, _hex(0x6CF04A), r=0.02, emit=0.5)
    S.table(-3.6, 3.0, 2.4, 1.2, 1.15, _hex(0xDADFE4))
    S.seat_c = _hex(0xD9C27F)


@register("set", "library")
def _library(S):
    S.room("deep_teal", base=_hex(0x2F4F4A))
    S.shelf(-3.6, 3.7, 2.6, 4.6, 4)
    S.panel(2.3, 4.7, 1.3, 1.7, _hex(0xA9D4F0), frame="white")
    S.table(2.2, 2.2, 3.0, 1.2, 1.1)
    S.cy(1.4, 2.2, 1.1, 0.12, 0.7, "dark_metal", seg=10)
    S.cy(1.4, 2.2, 1.8, 0.4, 0.4, _hex(0x4FAE6A), r2=0.22, seg=20, emit=0.3)       # green lamp
    S.seat_c = _hex(0x7A5A3A)


@register("set", "dining_hall")
def _dining(S):
    S.room("ochre", base=_hex(0xE8E2D4))
    S.panel(-2.3, 4.7, 2.4, 1.3, _hex(0x2E3B45), frame=_hex(0xE8E2D4))        # menu board
    for i in range(3):
        box((1.8 - i * 0.3, 0.03, 0.08), "white", None, (-2.4 - i * 0.1, BACK_Y - 0.16, 5.1 - i * 0.34), r=0.02)
    S.clock(2.4, 4.8, 0.5)
    S.bx(3.6, 3.4, 0, 4.0, 1.2, 1.1, _hex(0xDADFE4), r=0.08)               # food counter
    S.table(-0.2, 2.6, 3.6, 1.3, 1.1, _hex(0xC9A474))
    for x in (-1.0, 0.6):
        S.bx(x, 2.6, 1.1, 0.8, 0.55, 0.06, "red", r=0.03)                 # trays
    S.seat_c = "orange"


@register("set", "professor_office")
def _prof_office(S):
    S.room("tan", floor=_hex(0x8A5A38), base=_hex(0x6A5A48))
    S.panel(2.3, 4.7, 1.1, 1.4, _hex(0xF3E6C8), frame=_hex(0x6A4528))          # diploma
    box((0.6, 0.03, 0.08), "ink", None, (2.3, BACK_Y - 0.16, 4.7), r=0.02)
    box((0.8, 0.03, 0.06), "ink", None, (2.3, BACK_Y - 0.16, 4.45), r=0.02)
    S.shelf(-3.6, 3.7, 2.6, 4.4, 4)
    S.table(1.4, 2.8, 3.0, 1.4, 1.1, _hex(0x6A4528))
    S.seat_c = _hex(0x5A3A26)


@register("set", "apartment_kitchen")
def _kitchen(S):
    S.room("butter", floor=_hex(0xC9B596), base=_hex(0xE8E2D4))
    S.window(2.3, 4.7, 1.6, 1.5)
    S.bx(-2.6, 3.7, 4.0, 2.6, 0.8, 1.0, "white", r=0.08)                   # upper cabinets
    S.bx(-2.6, 3.6, 0, 3.0, 1.1, 1.15, _hex(0x7FA0C8), r=0.08)             # counter
    S.bx(-2.6, 3.6, 1.15, 3.1, 1.15, 0.1, _hex(0xE8E2D4), r=0.03)
    for i in range(3):
        S.cy(-2.0, 3.6, 1.25 + i * 0.06, 0.34 - i * 0.02, 0.05, "white", seg=24)   # a short pile of dishes
    S.table(2.6, 2.3, 2.0, 1.1, 1.0, _hex(0xC9A474))
    S.seat_c = _hex(0xC9A474)


@register("set", "bathroom")
def _bathroom(S):
    S.room("aqua", floor=_hex(0xDCD3C2), base=_hex(0xE8E2D4))
    S.disc(0.0, 4.8, 0.85, _hex(0xDCEAF2), rim=_hex(0xBFC6CC))               # round mirror
    S.bx(0.0, 3.7, 0, 2.2, 0.8, 1.15, "white", r=0.1)                        # vanity + sink
    S.cy(0.0, 3.6, 1.15, 0.5, 0.1, _hex(0xE8EEF2), r2=0.56)
    S.bx(3.6, 3.4, 0, 1.8, 0.1, 3.8, _hex(0x8EA4D8), r=0.04)                 # shower curtain
    S.seat_c = "white"


@register("set", "convenience_store")
def _convenience(S):
    S.room("sage", floor=_hex(0xD2D8D6), base=_hex(0xE8E2D4), world=((0.97, 1.0, 0.97), 1.0))
    S.panel(-0.2, 4.9, 3.0, 0.9, "red", frame=None)
    S.neon("SNACKS", 0.55, "white", (-0.2, BACK_Y - 0.2, 4.9))
    S.shelf(-3.2, 3.6, 2.4, 3.2, 3, c=_hex(0xDADFE4), books=True)
    S.bx(3.2, 3.0, 0, 3.0, 1.0, 1.15, _hex(0x7A5A3A), r=0.08)                # counter
    S.cy(1.6, 3.5, 0, 0.5, 2.0, _hex(0x62C8FF), r2=0.5, seg=24)                # slushie machine
    S.cy(1.6, 3.5, 2.0, 0.55, 0.2, "red", seg=24)
    S.seat_c = "red"


@register("set", "campus_police")
def _police(S):
    S.room("dusty_blue", floor=_hex(0x9C8A74), base=_hex(0xE8E2D4))
    S.panel(-2.3, 4.7, 2.0, 1.3, _hex(0xB48A55), frame=_hex(0x6A4528))        # cork notice board
    for i, (dx, dz) in enumerate(((-0.5, 0.25), (0.1, -0.2), (0.55, 0.3))):
        box((0.4, 0.03, 0.5), "white", None, (-2.3 + dx, BACK_Y - 0.17, 4.7 + dz * 0.8), r=0.02)
    S.door(3.3, _hex(0x2F4A6B), w=1.4, h=3.2)
    S.panel(3.3, 3.9, 0.8, 0.4, "white")
    S.table(-0.2, 2.7, 3.0, 1.2, 1.1, _hex(0x6A4528))
    S.bx(3.6, 2.0, 0, 2.2, 0.7, 0.55, _hex(0x7A6A58), r=0.08)               # holding bench
    S.seat_c = _hex(0x5A4A3A)


# ---------------------------------------------------------------------------------------------------------------
# outdoors (a flat backdrop colour as the sky, a simple ground, one or two big shapes)


def _outdoor(S, ground, sky="sky", world=((0.95, 0.97, 1.0), 1.05)):
    S.floor(ground)
    S.walls(WALL.get(sky, sky), side_x=14)
    S.light.update(world=world)


@register("set", "campus_quad")
def _quad(S):
    _outdoor(S, _hex(0x72A85A))
    S.bx(0.0, 1.6, 0.0, 2.6, 8.0, 0.04, _hex(0xD8D0BE), r=0.0)               # path
    S.bx(2.9, BACK_Y - 0.9, 0, 2.2, 1.6, 6.4, _hex(0xB4532F), r=0.08)       # clock tower
    cyl(0.8, 0.08, _hex(0xF1EEE6), None, (2.9, BACK_Y - 1.75, 5.2), rot=(RAD(90), 0, 0), seg=40)
    stroke([(0, 0), (0, 0.5)], 0.04, "ink", None, (2.9, BACK_Y - 1.82, 5.2))
    stroke([(0, 0), (0.32, 0)], 0.04, "ink", None, (2.9, BACK_Y - 1.82, 5.2))
    S.tree(-3.4, 3.0, 5.0)
    S.tree(-5.6, 3.6, 4.2)
    S.seat_c = "wood"
    S.crowd_y = (2.0, 3.4)


@register("set", "parking_lot")
def _parking(S):
    _outdoor(S, _hex(0x5B6069))
    for x in (-3.0, 0.0, 3.0):
        S.bx(x, 2.0, 0.0, 0.14, 3.4, 0.03, _hex(0xF1EEE6), r=0.0)           # painted lines
    S.car(-3.8, 3.0, _hex(0x4A7AB5), 0.0)
    S.car(3.9, 3.2, "red", 0.0)
    S.cy(2.5, 3.8, 0, 0.07, 4.6, "dark_metal", seg=10)                       # parking sign
    S.panel(2.5, 4.6, 1.0, 1.0, _hex(0x2C4A7A), frame="white", y=3.8)
    S.bx(1.9, 1.6, 0.0, 1.0, 0.7, 0.7, "white", r=0.12)                      # enforcement cart
    S.ball(1.9, 1.6, 0.85, 0.1, "orange", emit=1.0)
    S.crowd_y = (2.6, 3.6)


@register("set", "gym")
def _gym(S):
    S.room("dusty_blue", floor=_hex(0xC48B55), base=_hex(0x3E4655))
    S.panel(0.0, 4.5, 4.4, 1.8, _hex(0xDCEAF2), frame=_hex(0x9AA0A8))        # mirror wall
    S.clock(-3.6, 4.4, 0.45)
    for x in (-3.4, 3.4):                                                   # a weight rack with plates
        S.bx(x, 3.4, 0, 1.6, 0.6, 1.2, _hex(0x4A505A), r=0.05)
        for i in range(3):
            S.cy(x - 0.5 + i * 0.5, 3.0, 1.0, 0.3, 0.1, "black", seg=24).rotation_euler = (RAD(90), 0, 0)
    S.seat_c = _hex(0x4A505A)


@register("set", "stadium")
def _stadium(S):
    _outdoor(S, _hex(0x5DA05A), sky=_hex(0x8EC1E0))
    S.panel(0.0, 4.9, 3.6, 1.5, _hex(0x23303F), frame=_hex(0xE8E2D4))          # scoreboard
    S.text("21  14", 0.8, "yellow", (0.0, BACK_Y - 0.2, 4.9))
    for i in range(3):                                                         # bleachers
        S.bx(0, 2.4 + i * 0.8, 0, 14.0, 0.8, 0.5 + i * 0.5, _hex(0xC9C3BA) if i % 2 == 0 else _hex(0xB4532F), r=0.04)
    S.crowd_y = (2.2, 3.4)


@register("set", "graduation_stage")
def _graduation(S):
    _outdoor(S, _hex(0xC48B55), sky=_hex(0x8EC1E0))
    S.panel(0.0, 4.9, 4.4, 1.8, _hex(0x6B2F3A), frame=None)                     # banner with a gold seal
    S.disc(0.0, 4.9, 0.6, GOLD, rim=_hex(0xE8E2D4))
    S.bx(2.9, 2.4, 0, 1.3, 0.9, 1.5, _hex(0x7A4528), r=0.08)                    # podium
    for x in (-4.2, -2.8, 4.4, 5.8):
        S.chair(x, 2.6, _hex(0xE8E2D4), h=0.6)
    S.seat_c = _hex(0xE8E2D4)


@register("set", "street_night")
def _street(S):
    _outdoor(S, _hex(0x4E546E), sky="night", world=((0.62, 0.68, 1.0), 1.7))
    S.light["key"] = (0.8, (0.85, 0.9, 1.0))
    S.spot((0.0, 1.8, 3.6), (1.0, 0.82, 0.55), 300, 1.2)                  # street lamp glow on the faces
    S.bx(-2.8, BACK_Y - 0.5, 0, 3.4, 0.8, 5.4, _hex(0x4C3E5C), r=0.06)         # shopfronts
    S.bx(2.4, BACK_Y - 0.5, 0, 3.8, 0.8, 5.0, _hex(0x5C3E44), r=0.06)
    S.neon("BAR", 0.8, "pink", (-2.8, BACK_Y - 1.0, 4.6))
    S.neon("PIZZA", 0.7, "yellow", (2.4, BACK_Y - 1.0, 4.4))
    S.cy(0.0, 3.4, 0, 0.09, 3.6, "dark_metal", seg=10)                           # street lamp
    S.ball(0.0, 3.4, 3.7, 0.3, _hex(0xFFE9A8), emit=3.0)
    S.crowd_y = (2.4, 3.6)
