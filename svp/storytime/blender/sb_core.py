"""Blender-side helpers: registry, palette, cached primitive meshes, materials, objects (bpy + stdlib only)."""

from __future__ import annotations

import math

import bpy
import bmesh
from mathutils import Vector

# ---------------------------------------------------------------------------------------------------------------
# registry: every catalog key is handled by a function decorated with @register(kind, *names)
# (registry.py scans these decorators with ast so tests can assert catalog coverage without Blender)

REG: dict[str, dict] = {}


def register(kind: str, *names: str):
    def deco(fn):
        for n in names:
            REG.setdefault(kind, {})[n] = (fn, n)
        return fn

    return deco


def lookup(kind: str, name: str):
    fn, n = REG[kind][name]
    return fn, n


# ---------------------------------------------------------------------------------------------------------------
# palette (sRGB, warm and saturated)


def _hex(h: int):
    return ((h >> 16) & 255) / 255.0, ((h >> 8) & 255) / 255.0, (h & 255) / 255.0


PALETTE = {k: _hex(v) for k, v in {
    "red": 0xE23B3B, "orange": 0xF58A25, "yellow": 0xF6C928, "green": 0x3FAE4F, "teal": 0x2BA6A0, "blue": 0x3A7BE0,
    "navy": 0x23346B, "purple": 0x8A4FC8, "pink": 0xF06FA8, "white": 0xF4F1EA, "gray": 0x8E949C, "black": 0x26262B,
    "brown": 0x7B4A2B, "beige": 0xD9C29C, "maroon": 0x7A1F2B, "pastel_blue": 0xA9CDF2, "pastel_pink": 0xF6C4D4,
    "neon_green": 0x6CF04A,
}.items()}
SKIN = {k: _hex(v) for k, v in {
    "very_light": 0xF9D7C0, "light": 0xF2C29E, "medium_light": 0xE3A97B, "medium": 0xC98A5B,
    "medium_dark": 0xA5683F, "dark": 0x7A4528, "very_dark": 0x4F2C1B,
}.items()}
HAIR = {k: _hex(v) for k, v in {
    "black": 0x1D1B1F, "dark_brown": 0x3B2417, "brown": 0x6A4128, "blonde": 0xF2CB5B, "red": 0xC2461F,
    "gray": 0x9A9AA0, "white": 0xEEEEF0, "blue": 0x3B7BE0, "pink": 0xF06FA8,
}.items()}
EXTRA = {k: _hex(v) for k, v in {
    "ink": 0x2A1A1E, "mouth": 0x7A1622, "tongue": 0xD9506A, "eye": 0x08080B, "brow": 0x1C1210, "mouthdark": 0x2A0E12, "tear": 0x62C8FF, "gold": 0xF2B632, "wood": 0xB07A45,
    "dark_wood": 0x6E4528, "metal": 0xB8BEC8, "dark_metal": 0x4A505A, "steel_blue": 0x6C8FB8, "grass": 0x58B556,
    "dark_grass": 0x3F9444, "brick": 0xB4532F, "concrete": 0xC9C3BA, "asphalt": 0x4A4D55, "sky": 0x8FD0F7,
    "cream": 0xF3E6C8, "paper": 0xFBF8F0, "carpet": 0x6F5A8C, "tile": 0xDCE3E8, "skin_pink": 0xF39A9A,
}.items()}


def color(c):
    """Accept a palette/skin/hair/extra name or an (r, g, b) sRGB tuple; return sRGB tuple."""
    if isinstance(c, str):
        for table in (PALETTE, EXTRA, SKIN, HAIR):
            if c in table:
                return table[c]
        raise KeyError(c)
    return tuple(c)


def shade(c, f):
    r, g, b = color(c)
    return (min(1, r * f), min(1, g * f), min(1, b * f))


def _lin(v: float) -> float:
    return v ** 2.2


_MATS: dict = {}


def mat(c, rough: float = 0.78, emit: float = 0.0, metal: float = 0.0, alpha: float = 1.0):
    """Cached Principled material. Colours are sRGB."""
    rgb = color(c)
    key = (tuple(round(x, 3) for x in rgb), rough, emit, metal, alpha)
    m = _MATS.get(key)
    if m is not None:
        return m
    m = bpy.data.materials.new(f"m{len(_MATS)}")
    try:
        m.use_nodes = True
    except Exception:  # pragma: no cover - newer Blender builds always have nodes
        pass
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    lin = (_lin(rgb[0]), _lin(rgb[1]), _lin(rgb[2]), 1.0)
    bsdf.inputs["Base Color"].default_value = lin
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.12
    if emit > 0:
        bsdf.inputs["Emission Color"].default_value = lin
        bsdf.inputs["Emission Strength"].default_value = emit
    if alpha < 1.0:
        bsdf.inputs["Alpha"].default_value = alpha
    m.diffuse_color = lin
    _MATS[key] = m
    return m


# ---------------------------------------------------------------------------------------------------------------
# primitive meshes (cached by dimensions, shared between objects)

_MESHES: dict = {}


def _finish(bm, name, smooth=True):
    me = bpy.data.meshes.new(name)
    if smooth:
        for f in bm.faces:
            f.smooth = True
    bm.to_mesh(me)
    bm.free()
    me.materials.append(None)
    return me


def rbox_mesh(sx, sy, sz, r=0.07, seg=3):
    key = ("rbox", round(sx, 3), round(sy, 3), round(sz, 3), round(r, 3), seg)
    me = _MESHES.get(key)
    if me:
        return me
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    rr = min(r, min(sx, sy, sz) * 0.49)
    if rr > 0.004:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=rr, segments=seg, profile=0.7, affect="EDGES")
    me = _MESHES[key] = _finish(bm, "rbox")
    return me


def sphere_mesh(seg=24):
    key = ("sphere", seg)
    me = _MESHES.get(key)
    if me:
        return me
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=max(8, seg // 2), radius=1.0)
    me = _MESHES[key] = _finish(bm, "sphere")
    return me


def head_mesh(n=3.2):
    """Unit superellipsoid ("rounded cube" head); exponent n (2 = sphere)."""
    key = ("head", n)
    me = _MESHES.get(key)
    if me:
        return me
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=28, radius=1.0)
    for v in bm.verts:
        x, y, z = v.co
        s = (abs(x) ** n + abs(y) ** n + abs(z) ** n) ** (1.0 / n)
        if s > 1e-6:
            v.co = Vector((x / s, y / s, z / s))
    me = _MESHES[key] = _finish(bm, "head")
    return me


def pill_mesh(radius, length):
    """Capsule along Z, total length ``length`` (>= 2*radius), centred on the origin."""
    key = ("pill", round(radius, 3), round(length, 3))
    me = _MESHES.get(key)
    if me:
        return me
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=radius)
    half = max(0.0, length / 2 - radius)
    for v in bm.verts:
        v.co.z += half if v.co.z > 0 else -half
    me = _MESHES[key] = _finish(bm, "pill")
    return me


def cyl_mesh(r1, r2=None, h=1.0, seg=24, cap=True):
    """Cone frustum along Z (radius r1 at -h/2, r2 at +h/2)."""
    r2 = r1 if r2 is None else r2
    key = ("cyl", round(r1, 3), round(r2, 3), round(h, 3), seg, cap)
    me = _MESHES.get(key)
    if me:
        return me
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=cap, cap_tris=False, segments=seg, radius1=r1, radius2=r2, depth=h)
    me = _MESHES[key] = _finish(bm, "cyl", smooth=(seg >= 12))
    return me


def poly_mesh(points, name="poly"):
    """Flat filled polygon in the XZ plane (x, z pairs), facing -Y."""
    bm = bmesh.new()
    vs = [bm.verts.new((x, 0.0, z)) for x, z in points]
    bm.faces.new(vs[::-1])
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    for f in bm.faces:
        if f.normal.y > 0:
            bmesh.ops.reverse_faces(bm, faces=[f])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(None)
    return me


# ---------------------------------------------------------------------------------------------------------------
# objects. Everything created during one frame is tracked so it can be removed afterwards.

_TRACK: list = []
_COLL = None


def init_collection(scene):
    global _COLL
    _COLL = bpy.data.collections.new("frame")
    scene.collection.children.link(_COLL)


def clear_frame():
    for o in list(_TRACK):
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and getattr(data, "users", 1) == 0 and not isinstance(data, bpy.types.Mesh):
            for coll in (bpy.data.curves, bpy.data.lights, bpy.data.cameras):
                try:
                    coll.remove(data)
                    break
                except Exception:
                    pass
        elif data is not None and isinstance(data, bpy.types.Mesh) and data.users == 0 and data.name.startswith("poly"):
            bpy.data.meshes.remove(data)
    _TRACK.clear()


def _link(o, parent):
    _COLL.objects.link(o)
    _TRACK.append(o)
    if parent is not None:
        o.parent = parent
    return o


def empty(name, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), scale=1.0, order="XYZ"):
    o = bpy.data.objects.new(name, None)
    o.empty_display_size = 0.1
    o.rotation_mode = order
    o.location = loc
    o.rotation_euler = rot
    o.scale = (scale, scale, scale) if not isinstance(scale, tuple) else scale
    return _link(o, parent)


def obj(mesh, c, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), rough=0.78, name="o", **mk):
    o = bpy.data.objects.new(name, mesh)
    o.location = loc
    o.rotation_euler = rot
    o.scale = scale if isinstance(scale, (tuple, list)) else (scale, scale, scale)
    _link(o, parent)
    if c is not None:
        o.material_slots[0].link = "OBJECT"
        o.material_slots[0].material = mat(c, rough, **mk)
    return o


def box(size, c, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), r=0.07, rough=0.78, **mk):
    sx, sy, sz = size
    return obj(rbox_mesh(sx, sy, sz, r), c, parent, loc, rot, rough=rough, name="box", **mk)


def ball(rad, c, parent=None, loc=(0, 0, 0), scale=None, rot=(0, 0, 0), rough=0.78, **mk):
    sc = scale if scale is not None else (rad, rad, rad)
    if scale is not None and isinstance(scale, (tuple, list)):
        sc = scale
    return obj(sphere_mesh(), c, parent, loc, rot, sc, rough=rough, name="ball", **mk)


def pill(radius, length, c, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), rough=0.78, **mk):
    return obj(pill_mesh(radius, length), c, parent, loc, rot, rough=rough, name="pill", **mk)


def cyl(r1, h, c, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), r2=None, seg=24, rough=0.78, **mk):
    return obj(cyl_mesh(r1, r2, h, seg), c, parent, loc, rot, rough=rough, name="cyl", **mk)


def poly(points, c, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), thick=0.0, rough=0.7, **mk):
    me = poly_mesh(points)
    o = obj(me, c, parent, loc, rot, rough=rough, name="poly", **mk)
    if thick > 0:
        m = o.modifiers.new("s", "SOLIDIFY")
        m.thickness = thick
        m.offset = 0
    return o


def stroke(points, radius, c, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), cyclic=False, rough=0.78, **mk):
    """Thick rounded polyline in the XZ plane of its parent (points are (x, z) or (x, y, z))."""
    cu = bpy.data.curves.new("stroke", "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = 3
    cu.use_fill_caps = True
    sp = cu.splines.new("POLY")
    sp.points.add(len(points) - 1)
    for i, p in enumerate(points):
        if len(p) == 2:
            p = (p[0], 0.0, p[1])
        sp.points[i].co = (p[0], p[1], p[2], 1.0)
    sp.use_cyclic_u = cyclic
    o = bpy.data.objects.new("stroke", cu)
    o.location = loc
    o.rotation_euler = rot
    _link(o, parent)
    cu.materials.append(mat(c, rough, **mk))
    return o


def text(s, size, c, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), extrude=0.02, bold=True, rough=0.78, **mk):
    cu = bpy.data.curves.new("txt", "FONT")
    cu.body = s
    cu.size = size
    cu.extrude = extrude
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    o = bpy.data.objects.new("txt", cu)
    o.location = loc
    o.rotation_euler = (math.pi / 2 + rot[0], rot[1], rot[2])  # text faces -Y by default after the 90deg tilt
    _link(o, parent)
    cu.materials.append(mat(c, rough, **mk))
    return o


def arc_points(cx, cz, rx, rz, a0, a1, n=10):
    """Points on an ellipse arc from angle a0 to a1 (degrees, 0 = +X, 90 = +Z)."""
    out = []
    for i in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * i / n)
        out.append((cx + rx * math.cos(a), cz + rz * math.sin(a)))
    return out


def world_bounds(objs):
    """Axis-aligned world bounds (min Vector, max Vector) of the mesh objects in ``objs``."""
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    found = False
    for o in objs:
        if o.type != "MESH":
            continue
        mw = o.matrix_world
        for corner in o.bound_box:
            p = mw @ Vector(corner)
            lo = Vector((min(lo.x, p.x), min(lo.y, p.y), min(lo.z, p.z)))
            hi = Vector((max(hi.x, p.x), max(hi.y, p.y), max(hi.z, p.z)))
            found = True
    if not found:
        return None
    return lo, hi


def descendants(o):
    out = [o]
    for c in o.children:
        out.extend(descendants(c))
    return out


def deg(*a):
    return tuple(math.radians(x) for x in a)
