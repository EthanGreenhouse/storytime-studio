"""Storytime scene builder. Runs INSIDE Blender (bpy + stdlib only; no svp imports):

    blender -b --factory-startup --python-exit-code 1 -P scene_builder.py -- job.json

The job JSON (written by src/storytime/blender/render.rs) lists the output dir, resolution, quality and one entry per
frame with the fully resolved shot (set, camera, characters with their CharacterLook, scene props, crowd flag, focus) and the PNG filename.
One Blender process renders a whole episode: materials and primitive meshes are cached between frames.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy  # noqa: E402

import sb_core  # noqa: E402
import sb_chars  # noqa: E402,F401  (registers poses + expressions)
import sb_props  # noqa: E402,F401  (registers props)
import sb_sets  # noqa: E402,F401  (registers sets)
import sb_frame  # noqa: E402
import sb_anim  # noqa: E402
from sb_core import REG  # noqa: E402


def log(*a):
    print("SB:", *a, flush=True)


def check_catalog(cat):
    """Every key of the svp catalog must be handled here; fail loudly (before rendering) when one is missing."""
    missing = []
    for kind, key in (("set", "sets"), ("pose", "poses"), ("expression", "expressions"), ("prop", "props"),
                      ("camera", "cameras"), ("position", "positions")):
        for name in cat.get(key, []):
            if name not in REG.get(kind, {}):
                missing.append(f"{kind}:{name}")
    handled = {
        "HANDLED_TOPS": set(sb_chars.HANDLED_TOPS), "HANDLED_BOTTOMS": set(sb_chars.HANDLED_BOTTOMS),
        "HANDLED_HAIR_STYLES": set(sb_chars.HANDLED_HAIR_STYLES), "HANDLED_ACCESSORIES": set(sb_chars.HANDLED_ACCESSORIES),
        "BUILD": set(sb_chars.BUILD), "SKIN": set(sb_core.SKIN), "HAIR": set(sb_core.HAIR), "PALETTE": set(sb_core.PALETTE),
    }
    for name, keys in cat.get("looks", {}).items():
        for k in keys:
            if k not in handled.get(name, set()):
                missing.append(f"look:{name}:{k}")
    if missing:
        raise RuntimeError("catalog keys not handled by the Blender library: " + ", ".join(missing))


def setup_scene(job):
    scene = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    r = scene.render
    r.engine = "BLENDER_EEVEE"
    r.resolution_x, r.resolution_y = job["width"], job["height"]
    r.resolution_percentage = 100
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    r.image_settings.compression = int(job.get("png_compression", 15))
    r.use_file_extension = False
    r.film_transparent = False
    r.filter_size = 1.0   # crisper edges (1.5 is Blender's soft default)
    q = job.get("quality", {})
    ev = scene.eevee
    ev.taa_render_samples = int(q.get("samples", 32))
    ev.use_shadows = True
    final = bool(q.get("raytracing", False))
    for attr, val in (("use_raytracing", final), ("ray_tracing_method", "SCREEN"), ("use_fast_gi", final),
                      ("fast_gi_method", "AMBIENT_OCCLUSION_ONLY"), ("fast_gi_distance", float(q.get("ao_distance", 1.0))),
                      ("fast_gi_quality", 0.6), ("shadow_ray_count", 2 if final else 1),
                      ("shadow_step_count", 8 if final else 4), ("use_shadow_jitter_viewport", False)):
        try:
            setattr(ev, attr, val)
        except Exception as e:      # an option missing in another Blender build must not stop the render
            log("eevee option skipped", attr, e)
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = float(q.get("exposure", 0.0))
    scene.display_settings.display_device = "sRGB"
    sb_core.init_collection(scene)
    return scene


def build_frame(scene, fr, job):
    sb_core.clear_frame()
    S = sb_sets.SetCtx(fr["set"])
    REG["set"][fr["set"]][0](S)

    specs = [dict(c) for c in fr["characters"]]
    cam = fr["camera"]
    focus = fr.get("focus")
    xy = sb_frame.layout_positions(specs) if specs else []
    if cam == "over_shoulder" and len(specs) >= 2:
        fid = focus if any(c["id"] == focus for c in specs) else specs[0]["id"]
        focus = fid
        shoulder = next(i for i, c in enumerate(specs) if c["id"] != fid)
        fi = next(i for i, c in enumerate(specs) if c["id"] == fid)
        xy[shoulder] = (-1.1, -0.9)
        specs[shoulder]["angle"] = 180.0 - 18.0
        xy[fi] = (0.4, 0.5)
        specs[fi]["angle"] = 8.0
    chars = []
    prop_roots = {}
    for spec, p in zip(specs, xy):
        ch, sp = sb_frame.add_character(S, spec["id"], spec["look"], spec, p)
        desk = sb_frame.spawn_furniture(S, ch, sp)
        sb_frame.attach_prop(ch, sp, spec.get("prop"), desk, prop_roots)
        chars.append((ch, spec, p))
    main_xs = [c[2][0] for c in chars if c[1]["position"] != "background"]

    if fr.get("crowd"):
        sb_frame.add_crowd(S, job["vocab"], fr.get("seed", 0) * 97 + 13, main_xs, no_main=not chars,
                           look=fr.get("crowd_look"))

    # props placed in the scene
    occupied = list(main_xs)
    slots = [-2.7, 2.7, -4.2, 4.2, 0.0, -5.8, 5.8]
    for name in fr.get("props", []):
        if name in prop_roots:
            continue
        root = sb_props.make_prop(name)
        root.scale = (sb_props.PROP_SCALE * 0.85,) * 3
        if fr["camera"] == "prop_closeup" and not prop_roots:
            x, y = 0.0, -0.9
        else:
            x = next((s for s in slots if all(abs(s - o) > 1.7 for o in occupied)), 5.8)
            y = 0.5
            occupied.append(x)
        if name in sb_props.FLOOR_PROPS:
            sb_props.rest_on(root, x, y, 0.0)
        else:
            from sb_core import cyl
            cyl(0.55, 0.9, S.table_c, None, (x, y, 0.45), r2=0.5, seg=20)
            sb_props.rest_on(root, x, y, 0.9)
        prop_roots[name] = root

    prop_root = None
    if cam == "prop_closeup":
        prop_root = prop_roots.get(focus) or next(iter(prop_roots.values()), None)

    extra_x = [r.location.x for n, r in prop_roots.items() if r.parent is None]
    plan = sb_frame.plan_camera(cam, S, chars, focus, prop_root, job["height"] / job["width"], extra_x)
    camobj = sb_frame.setup_camera(scene, plan)
    sb_frame.add_lights(S, plan["target"], plan["pos"])
    sb_frame.setup_world(scene, S.light["world"][0], S.light["world"][1])
    return camobj, [c[0] for c in chars if not c[0].lod]


def show_variant(chars, v):
    """Flip the faces for one variant (same camera, layout and lights): base | blink | <id>:half | <id>:open."""
    for ch in chars:
        ch.show("base")
    if v["state"] == "blink":
        for ch in chars:
            ch.show("blink")
    else:
        for ch in chars:
            if ch.id == v.get("char"):
                ch.show(v["state"])


def render_to(scene, out_dir, name):
    scene.render.filepath = os.path.join(out_dir, name)
    bpy.ops.render.render(write_still=True)


def main():
    argv = sys.argv
    job_path = argv[argv.index("--") + 1]
    with open(job_path, encoding="utf-8") as fh:
        job = json.load(fh)
    check_catalog(job.get("catalog", {}))
    scene = setup_scene(job)
    out_dir = job["output_dir"]
    os.makedirs(out_dir, exist_ok=True)
    only = set(job.get("only", []) or [])
    t_all = time.time()
    n_png = 0
    anchors: dict = {}
    log("blender", bpy.app.version_string, "frames", len(job["frames"]))
    for i, fr in enumerate(job["frames"]):
        variants = fr.get("variants", [])
        files = {fr["file"]} | {v["file"] for v in variants}
        if only and not (files & only):
            continue
        t0 = time.time()
        camobj, chars = build_frame(scene, fr, job)
        t1 = time.time()
        anim = fr.get("anim")
        if anim:      # still frame 0 is rendered by the sequence itself (render.rs copies f_0000 to the still)
            m = sb_frame.measure_chars(scene, chars, job["width"], job["height"])   # face anchors for the renderer
            anchors[str(fr["shot_index"])] = {c["id"]: {"x": c["cx"], "y": c["cy"], "r": c["dw"] / 2} for c in m}
            rigs = sb_anim.make_rigs(chars, anim)
            sb_anim.render_sequence(scene, rigs, os.path.join(out_dir, anim["dir"]), anim["frame_count"],
                                    job.get("anim_mode", "animation"))
            n_png += anim["frame_count"]
        elif not only or fr["file"] in only:
            render_to(scene, out_dir, fr["file"])
            n_png += 1
        for v in variants:
            if only and v["file"] not in only:
                continue
            show_variant(chars, v)
            render_to(scene, out_dir, v["file"])
            n_png += 1
        show_variant(chars, {"state": "base"})
        log("frame", i + 1, "/", len(job["frames"]), fr["file"], "+%d variants" % len(variants),
            "build %.1fs render %.1fs" % (t1 - t0, time.time() - t1))
    if anchors:
        with open(os.path.join(out_dir, "anchors.json"), "w", encoding="utf-8") as fh:
            json.dump(anchors, fh)
    log("done %.1fs, %d images" % (time.time() - t_all, n_png))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush()
        sys.exit(1)
