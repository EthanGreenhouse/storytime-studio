"""Blender-side props: low-poly recognisable models. Origin = grip point / centre, front (label side) = -Y, up = +Z."""

from __future__ import annotations

import math

from sb_core import (REG, arc_points, ball, box, cyl, empty, pill, register, shade, stroke, text, world_bounds,
                     descendants)
import bpy

PROP_SCALE = 1.3   # props are chunkier than life to match the toy proportions

# props that normally rest on the floor (everything else sits on a table when placed in a scene)
FLOOR_PROPS = {"keg", "backpack", "duffel_bag", "robot", "pillow", "football", "megaphone", "trophy", "pizza_box"}


def make_prop(name: str):
    """Build the prop and return its root empty (unscaled; callers apply PROP_SCALE)."""
    fn, n = REG["prop"][name]
    root = empty(f"prop_{name}")
    fn(root, n)
    return root


def rest_on(root, x, y, surface_z):
    """Move a free (unparented) prop so its lowest point sits on ``surface_z`` at (x, y)."""
    root.location = (x, y, 0.0)
    bpy.context.view_layer.update()
    b = world_bounds(descendants(root))
    if b:
        root.location.z = surface_z - b[0].z
        root.location.x += x - (b[0].x + b[1].x) / 2
        root.location.y += y - (b[0].y + b[1].y) / 2


@register("prop", "phone")
def _phone(r, n):
    box((0.3, 0.05, 0.56), "ink", r, r=0.05)
    box((0.25, 0.01, 0.48), "sky", r, (0, -0.028, 0), r=0.02, emit=1.0)
    box((0.12, 0.012, 0.03), "white", r, (0, -0.034, 0.1), r=0.01, emit=1.0)
    ball(0.025, "ink", r, (0, -0.03, 0.235))


@register("prop", "laptop")
def _laptop(r, n):
    box((1.0, 0.72, 0.05), "gray", r, (0, 0, -0.05), r=0.02)
    box((0.9, 0.3, 0.01), "dark_metal", r, (0, -0.2, -0.02), r=0.005)
    lid = empty("lid", r, (0, 0.34, -0.03), rot=(math.radians(-18), 0, 0))
    box((1.0, 0.04, 0.7), "gray", lid, (0, 0, 0.35), r=0.02)
    box((0.9, 0.012, 0.6), "white", lid, (0, -0.028, 0.35), r=0.01, emit=1.2)
    box((0.7, 0.014, 0.05), "blue", lid, (0, -0.032, 0.54), r=0.005, emit=1.0)
    for i in range(3):
        box((0.62 - i * 0.1, 0.014, 0.04), "gray", lid, (-0.1 + i * -0.05, -0.032, 0.4 - i * 0.1), r=0.005, emit=0.4)
    ball(0.05, "white", lid, (0, 0.03, 0.35), emit=1.0)   # logo on the back of the lid


@register("prop", "red_cup")
def _cup(r, n):
    cyl(0.12, 0.4, "red", r, r2=0.17, seg=20, rough=0.35)
    cyl(0.185, 0.04, "red", r, (0, 0, 0.2), seg=20, rough=0.35)
    cyl(0.15, 0.02, "maroon", r, (0, 0, 0.205), seg=20)
    cyl(0.07, 0.02, "white", r, (0, -0.1, 0.0), seg=12).scale = (1, 0.1, 1)


@register("prop", "textbook")
def _textbook(r, n):
    box((0.7, 0.22, 0.92), "blue", r, r=0.03)
    box((0.64, 0.19, 0.86), "white", r, (0.03, 0.0, 0), r=0.01)
    box((0.7, 0.225, 0.92), "blue", r, (0, 0, 0), r=0.03)
    box((0.46, 0.02, 0.2), "yellow", r, (0, -0.115, 0.22), r=0.01)
    box((0.36, 0.02, 0.05), "white", r, (0, -0.115, -0.05), r=0.01)
    box((0.3, 0.02, 0.05), "white", r, (0, -0.115, -0.15), r=0.01)


@register("prop", "backpack")
def _backpack(r, n):
    box((0.78, 0.42, 0.95), "orange", r, r=0.16)
    box((0.62, 0.2, 0.42), shade("orange", 0.85), r, (0, -0.28, -0.16), r=0.09)
    box((0.14, 0.05, 0.7), "black", r, (-0.22, -0.2, 0.05), r=0.02)
    box((0.14, 0.05, 0.7), "black", r, (0.22, -0.2, 0.05), r=0.02)
    stroke([(-0.12, 0), (-0.12, 0.12), (0.12, 0.12), (0.12, 0)], 0.04, "black", r, (0, 0, 0.47))
    box((0.5, 0.02, 0.04), "yellow", r, (0, -0.39, 0.3), r=0.01)


@register("prop", "pizza_box")
def _pizza(r, n):
    box((1.05, 1.05, 0.12), "beige", r, r=0.02)
    box((1.0, 1.0, 0.03), shade("beige", 0.9), r, (0, 0, 0.06), r=0.01)
    cyl(0.28, 0.03, "red", r, (0, 0, 0.08), seg=24)          # layers stack with clear gaps (no coplanar faces: z-fight)
    ball(0.12, "yellow", r, (0, 0, 0.112), scale=(0.12, 0.12, 0.02))
    box((0.3, 0.3, 0.012), "white", r, (0.0, 0.0, 0.098), r=0.0)


@register("prop", "energy_drink")
def _energy(r, n):
    cyl(0.15, 0.55, "neon_green", r, seg=20, rough=0.3)
    # no two surfaces in the same place (z-fights flicker in animation): the lid is a hair narrower than the can and sunk into
    # it, the black band is a hair wider, and the logo floats clear of the band
    cyl(0.146, 0.1, "metal", r, (0, 0, 0.31), seg=20, rough=0.25, metal=0.8)
    cyl(0.156, 0.2, "black", r, (0, 0, 0.0), seg=20, rough=0.3)
    stroke([(-0.06, -0.05), (0.0, 0.1), (0.05, -0.02), (0.03, 0.1)], 0.02, "yellow", r, (0, -0.162, 0), emit=0.5)


@register("prop", "calculator")
def _calc(r, n):
    box((0.44, 0.07, 0.7), "dark_metal", r, r=0.04)
    box((0.34, 0.012, 0.16), "neon_green", r, (0, -0.038, 0.22), r=0.01, emit=0.6)
    for i in range(3):
        for j in range(4):
            ball(0.03, "white" if j < 3 else "orange", r, (-0.12 + i * 0.12, -0.04, 0.02 - j * 0.1))


@register("prop", "graded_paper")
def _graded(r, n):
    """Grade-neutral marked paper: gray text lines and a red check mark in the corner, no letter."""
    box((0.75, 0.02, 0.98), "paper", r, r=0.01)
    stroke([(-0.08, 0.0), (0.0, -0.1), (0.16, 0.12)], 0.03, "red", r, (0.18, -0.02, 0.3))
    stroke([(-0.12, 0.0), (0.0, 0.03), (0.12, -0.03), (0.2, 0.02)], 0.014, "red", r, (-0.05, -0.02, 0.1))
    for i in range(6):
        box((0.52 - (i % 3) * 0.06, 0.012, 0.03), "gray", r, (-0.03, -0.012, -0.08 - i * 0.1), r=0.005)


@register("prop", "money_stack")
def _money(r, n):
    for i, (x, z) in enumerate(((-0.15, 0.0), (0.15, 0.0), (0.0, 0.3))):
        box((0.62, 0.34, 0.28), "green", r, (x * 0.8, 0, z - 0.14), r=0.02)
        box((0.18, 0.345, 0.285), "beige", r, (x * 0.8, 0, z - 0.14), r=0.01)
        text("$", 0.16, "green", r, (x * 0.8, -0.18, z - 0.14), extrude=0.01)


@register("prop", "trophy")
def _trophy(r, n):
    box((0.5, 0.5, 0.16), "dark_wood", r, (0, 0, -0.45), r=0.03)
    cyl(0.1, 0.3, "gold", r, (0, 0, -0.22), seg=16, metal=0.9, rough=0.25)
    cyl(0.2, 0.5, "gold", r, (0, 0, 0.15), r2=0.32, seg=24, metal=0.9, rough=0.25)
    cyl(0.12, 0.04, "gold", r, (0, 0, -0.08), r2=0.2, seg=16, metal=0.9, rough=0.25)
    for s in (-1, 1):
        ball(0.1, "gold", r, (s * 0.32, 0, 0.2), scale=(0.08, 0.05, 0.14), metal=0.9, rough=0.25)
    text("1", 0.2, "dark_wood", r, (0, -0.25, 0.15), extrude=0.03)


@register("prop", "controller")
def _controller(r, n):
    box((0.85, 0.24, 0.42), "dark_metal", r, r=0.1)
    for s in (-1, 1):
        pill(0.13, 0.5, "dark_metal", r, (s * 0.36, 0.0, -0.22), (0, math.radians(s * 14), 0))
        cyl(0.07, 0.05, "ink", r, (s * 0.2, -0.14, -0.04 if s > 0 else 0.0), rot=(math.radians(90), 0, 0), seg=14)
    for i, c in enumerate(("red", "blue", "yellow", "green")):
        a = i / 4 * math.tau
        ball(0.035, c, r, (0.29 + math.cos(a) * 0.07, -0.13, 0.1 + math.sin(a) * 0.07), emit=0.3)
    box((0.14, 0.02, 0.04), "white", r, (-0.27, -0.13, 0.1), r=0.005)
    box((0.04, 0.02, 0.14), "white", r, (-0.27, -0.13, 0.1), r=0.005)


@register("prop", "keg")
def _keg(r, n):
    cyl(0.46, 0.95, "metal", r, seg=28, rough=0.28, metal=0.85)
    for z in (-0.3, 0.3):
        cyl(0.475, 0.06, "dark_metal", r, (0, 0, z), seg=28, rough=0.4, metal=0.8)
    cyl(0.5, 0.07, "dark_metal", r, (0, 0, 0.5), seg=28, rough=0.4, metal=0.8)
    cyl(0.5, 0.07, "dark_metal", r, (0, 0, -0.5), seg=28, rough=0.4, metal=0.8)
    cyl(0.09, 0.2, "red", r, (0, 0, 0.62), seg=12)
    box((0.12, 0.3, 0.1), "red", r, (0, -0.16, 0.68), r=0.03)


@register("prop", "robot")
def _robot(r, n):
    box((0.62, 0.45, 0.55), "steel_blue", r, (0, 0, 0.0), r=0.07, metal=0.4)
    box((0.46, 0.04, 0.3), "yellow", r, (0, -0.24, 0.0), r=0.02)
    for i in range(3):
        ball(0.03, "red" if i == 0 else "neon_green", r, (-0.12 + i * 0.12, -0.265, 0.06), emit=0.8)
    box((0.5, 0.42, 0.34), "gray", r, (0, 0, 0.5), r=0.07, metal=0.3)
    ball(0.1, "yellow", r, (-0.12, -0.22, 0.54), emit=1.0)
    ball(0.1, "yellow", r, (0.12, -0.22, 0.54), emit=1.0)
    ball(0.035, "ink", r, (-0.12, -0.31, 0.54))
    ball(0.035, "ink", r, (0.12, -0.31, 0.54))
    cyl(0.02, 0.3, "dark_metal", r, (0.15, 0, 0.8), seg=8)
    ball(0.06, "red", r, (0.15, 0, 0.97), emit=0.8)
    for s in (-1, 1):
        pill(0.06, 0.5, "metal", r, (s * 0.42, 0, -0.02), (0, math.radians(s * 20), 0), metal=0.8, rough=0.35)
        box((0.22, 0.16, 0.2), "dark_metal", r, (s * 0.2, 0, -0.5), r=0.05)
        cyl(0.17, 0.1, "ink", r, (s * 0.2, 0.0, -0.58), rot=(0, math.radians(90), 0), seg=16)


@register("prop", "drone")
def _drone(r, n):
    box((0.4, 0.4, 0.14), "black", r, r=0.05)
    ball(0.05, "red", r, (0, -0.2, 0.0), emit=1.0)
    box((0.12, 0.12, 0.06), "dark_metal", r, (0, 0, -0.1), r=0.02)
    for sx in (-1, 1):
        for sy in (-1, 1):
            box((0.5, 0.06, 0.05), "dark_metal", r, (sx * 0.22, sy * 0.22, 0.02), (0, 0, math.radians(45 * sx * sy)), r=0.02)
            cyl(0.26, 0.015, "pastel_blue", r, (sx * 0.4, sy * 0.4, 0.1), seg=24, alpha=0.5, rough=0.2)
            cyl(0.05, 0.08, "dark_metal", r, (sx * 0.4, sy * 0.4, 0.05), seg=10)


@register("prop", "soldering_iron")
def _solder(r, n):
    g = empty("g", r, rot=(0, math.radians(-35), 0))
    cyl(0.07, 0.5, "orange", g, (0, 0, 0.0), seg=14, rough=0.4)
    cyl(0.05, 0.2, "dark_metal", g, (0, 0, -0.3), seg=14)
    cyl(0.02, 0.35, "metal", g, (0, 0, -0.55), r2=0.005, seg=8, metal=0.9, rough=0.3)
    ball(0.03, "orange", g, (0, 0, -0.73), emit=2.0)


@register("prop", "coffee")
def _coffee(r, n):
    cyl(0.13, 0.5, "white", r, r2=0.17, seg=20, rough=0.35)
    cyl(0.145, 0.2, "brown", r, (0, 0, -0.02), r2=0.158, seg=20, rough=0.6)
    cyl(0.19, 0.06, "dark_metal", r, (0, 0, 0.27), seg=20, rough=0.4)
    cyl(0.13, 0.04, "white", r, (0, 0, 0.31), seg=20)


@register("prop", "ramen")
def _ramen(r, n):
    cyl(0.2, 0.44, "white", r, (0, 0, -0.05), r2=0.28, seg=24, rough=0.4)
    cyl(0.225, 0.22, "red", r, (0, 0, -0.05), r2=0.282, seg=24, rough=0.4)
    cyl(0.3, 0.04, "white", r, (0, 0, 0.18), seg=24)
    cyl(0.26, 0.04, "yellow", r, (0, 0, 0.17), seg=24, rough=0.8)
    text("~", 0.35, "white", r, (0.0, -0.05, 0.42), extrude=0.03, emit=0.2)


@register("prop", "football")
def _football(r, n):
    ball(1, "brown", r, scale=(0.5, 0.3, 0.3), rot=(0, 0, math.radians(0)), rough=0.5)
    box((0.07, 0.02, 0.01), "white", r, (0, -0.3, 0.0), r=0.0)
    for i in range(4):
        box((0.02, 0.012, 0.07), "white", r, (-0.12 + i * 0.08, -0.295, 0.0), r=0.0)
    box((0.04, 0.06, 0.24), "white", r, (-0.27, -0.02, 0.0), r=0.01)
    box((0.04, 0.06, 0.24), "white", r, (0.27, -0.02, 0.0), r=0.01)


@register("prop", "megaphone")
def _mega(r, n):
    g = empty("g", r, rot=(0, math.radians(-90 + 0), 0))
    cyl(0.13, 0.4, "white", g, (0, 0, 0.0), r2=0.3, seg=24, rough=0.4).location.z = 0.0
    cyl(0.31, 0.08, "red", g, (0, 0, 0.22), seg=24)
    cyl(0.12, 0.14, "black", g, (0, 0, -0.26), seg=16)
    box((0.1, 0.1, 0.32), "black", r, (0.0, 0.0, -0.25), r=0.03)
    cyl(0.04, 0.03, "red", r, (0, -0.05, -0.12), rot=(math.radians(90), 0, 0), seg=10)


@register("prop", "parking_ticket")
def _ticket(r, n):
    box((0.62, 0.02, 0.82), "yellow", r, r=0.01)
    box((0.62, 0.021, 0.12), "orange", r, (0, 0, 0.3), r=0.005)
    text("$75", 0.2, "red", r, (0, -0.02, 0.0), extrude=0.015)
    for i in range(3):
        box((0.44, 0.012, 0.03), "ink", r, (0, -0.012, -0.2 - i * 0.1), r=0.005)


@register("prop", "diploma")
def _diploma(r, n):
    g = empty("g", r, rot=(0, math.radians(90), 0))
    cyl(0.1, 0.9, "cream", g, seg=16, rough=0.5)
    for s in (-1, 1):
        cyl(0.105, 0.02, shade("cream", 0.9), g, (0, 0, s * 0.45), seg=16)
    cyl(0.108, 0.07, "red", g, (0, 0, 0.0), seg=16)
    ball(0.07, "red", r, (0, -0.1, 0.0))
    for s in (-1, 1):
        stroke([(0, 0), (s * 0.12, -0.15), (s * 0.06, -0.2)], 0.025, "red", r, (0, -0.1, 0.0))


@register("prop", "id_card")
def _idcard(r, n):
    box((0.62, 0.025, 0.4), "white", r, r=0.03)
    box((0.62, 0.026, 0.09), "blue", r, (0, 0, 0.155), r=0.01)
    box((0.18, 0.027, 0.2), "pastel_blue", r, (-0.17, -0.002, -0.04), r=0.01)
    ball(0.045, "brown", r, (-0.17, -0.02, -0.02))
    for i in range(3):
        box((0.26, 0.026, 0.03), "gray", r, (0.14, -0.002, 0.0 - i * 0.07), r=0.003)


@register("prop", "car_keys")
def _keys(r, n):
    stroke(arc_points(0, 0, 0.1, 0.1, 0, 360, 16)[:-1], 0.018, "metal", r, (0, -0.0, 0.1), cyclic=True, metal=0.9, rough=0.3)
    for s, a in ((-1, 25), (1, -25)):
        g = empty("k", r, (0, 0, 0.0), rot=(0, math.radians(a), 0))
        box((0.1, 0.02, 0.38), "metal", g, (0, 0, -0.22), r=0.015, metal=0.9, rough=0.3)
        for i in range(3):
            box((0.05, 0.02, 0.04), "metal", g, (0.06, 0, -0.3 - i * 0.05), r=0.005, metal=0.9)
    box((0.2, 0.07, 0.3), "ink", r, (0, 0, -0.06), r=0.05)
    ball(0.03, "red", r, (0, -0.045, -0.04), emit=0.6)


@register("prop", "frat_paddle")
def _paddle(r, n):
    box((0.42, 0.06, 0.7), "wood", r, (0, 0, 0.3), r=0.05)
    cyl(0.04, 0.55, "dark_wood", r, (0, 0, -0.22), seg=12)
    text("ΔB", 0.2, "red", r, (0, -0.04, 0.3), extrude=0.015)
    ball(0.055, "dark_wood", r, (0, 0, -0.5))


@register("prop", "whiteboard_marker")
def _marker(r, n):
    cyl(0.055, 0.5, "white", r, seg=12, rough=0.4)
    cyl(0.058, 0.2, "blue", r, (0, 0, 0.2), seg=12, rough=0.4)
    cyl(0.03, 0.08, "ink", r, (0, 0, -0.29), r2=0.015, seg=10)
    cyl(0.05, 0.03, "blue", r, (0, 0, 0.31), seg=12)


@register("prop", "duffel_bag")
def _duffel(r, n):
    g = empty("g", r, rot=(0, math.radians(90), 0))
    cyl(0.28, 0.95, "navy", g, seg=24, rough=0.7)
    for s in (-1, 1):
        ball(0.28, "navy", g, (0, 0, s * 0.475), scale=(0.28, 0.28, 0.1))
    cyl(0.285, 0.12, "red", g, (0, 0, 0.0), seg=24, rough=0.7)
    stroke(arc_points(0, 0, 0.3, 0.2, 0, 180, 12), 0.035, "black", r, (0, 0, 0.22), rot=(0, 0, 0))
    box((0.62, 0.03, 0.06), "black", r, (0, -0.28, 0.0), r=0.01)


@register("prop", "pillow")
def _pillow(r, n):
    box((0.95, 0.34, 0.7), "pastel_pink", r, r=0.15, rough=0.9)
    for s in (-1, 1):
        ball(0.06, shade("pastel_pink", 0.9), r, (s * 0.46, 0, s * 0.33))
    box((0.5, 0.02, 0.4), "white", r, (0, -0.17, 0.0), r=0.1, rough=0.9)
