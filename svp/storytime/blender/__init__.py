"""Blender scene library and renderer for the storytime channel (PLAN D25).

``scene_builder.py`` (and the ``sb_*.py`` modules next to it) run INSIDE Blender; ``render.py`` and ``registry.py`` are
normal Python. Entry point: :func:`svp.storytime.blender.render.render_scenes`.
"""

from .render import render_scenes

__all__ = ["render_scenes"]
