"""Pure-Python view of what the Blender library handles, so tests can check catalog coverage without launching Blender.

The ``sb_*.py`` modules (which need ``bpy``) register every catalog key with ``@register("kind", *names)`` and list the
character-look vocabulary they build in module-level tuples / dict literals. This module reads those files with ``ast``
and compares them with :mod:`svp.storytime.catalog`. ``scene_builder.py`` repeats the check at run time inside Blender
(the job carries the catalog key lists), so a missing key fails before any frame is rendered.
"""

from __future__ import annotations

import ast
from pathlib import Path

from .. import catalog as C

HERE = Path(__file__).parent
MODULES = ("sb_chars.py", "sb_props.py", "sb_sets.py", "sb_frame.py")
CORE = "sb_core.py"

# registry kind -> catalog mapping of that vocabulary
CATALOG_KINDS: dict[str, object] = {
    "set": C.SETS, "pose": C.POSES, "expression": C.EXPRESSIONS, "prop": C.PROPS, "camera": C.CAMERAS,
    "position": C.POSITIONS,
}

# looks: module-level literal -> catalog tuple
LOOK_KINDS: dict[str, tuple[str, ...]] = {
    "HANDLED_TOPS": C.TOPS, "HANDLED_BOTTOMS": C.BOTTOMS, "HANDLED_HAIR_STYLES": C.HAIR_STYLES,
    "HANDLED_ACCESSORIES": C.ACCESSORIES, "BUILD": C.BUILDS, "SKIN": C.SKIN_TONES, "HAIR": C.HAIR_COLORS,
    "PALETTE": C.COLORS,
}


def _parse(name: str) -> ast.Module:
    return ast.parse((HERE / name).read_text(encoding="utf-8"))


def registered() -> dict[str, set[str]]:
    """Every ``@register(kind, *names)`` decorator found in the Blender-side modules."""
    out: dict[str, set[str]] = {}
    for mod in MODULES:
        for node in ast.walk(_parse(mod)):
            if not isinstance(node, ast.FunctionDef):
                continue
            for dec in node.decorator_list:
                if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == "register"
                        and dec.args and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in dec.args)):
                    kind, *names = (a.value for a in dec.args)  # type: ignore[attr-defined]
                    out.setdefault(kind, set()).update(names)
    return out


def _literal_keys(node: ast.AST) -> set[str] | None:
    """String keys of the first dict literal (or the string items of a tuple literal) inside ``node``."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Dict) and sub.keys and all(isinstance(k, ast.Constant) for k in sub.keys):
            return {k.value for k in sub.keys}  # type: ignore[union-attr]
        if isinstance(sub, ast.Tuple) and sub.elts and all(isinstance(e, ast.Constant) for e in sub.elts):
            return {e.value for e in sub.elts}  # type: ignore[union-attr]
    return None


def handled_looks() -> dict[str, set[str]]:
    """Look vocabulary the character builder / palette defines (keys of the literals named in LOOK_KINDS)."""
    out: dict[str, set[str]] = {}
    for mod in (CORE, *MODULES):
        for node in _parse(mod).body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id in LOOK_KINDS:
                        keys = _literal_keys(node.value)
                        if keys is not None:
                            out[tgt.id] = keys
    return out


def missing() -> dict[str, list[str]]:
    """Catalog keys the Blender library does not handle, by kind. Empty dict = full coverage."""
    problems: dict[str, list[str]] = {}
    have = registered()
    for kind, cat in CATALOG_KINDS.items():
        gone = sorted(set(cat) - have.get(kind, set()))
        if gone:
            problems[kind] = gone
    looks = handled_looks()
    for name, cat in LOOK_KINDS.items():
        gone = sorted(set(cat) - looks.get(name, set()))
        if gone:
            problems[name] = gone
    return problems


def unknown() -> dict[str, list[str]]:
    """Keys the library registers that are NOT in the catalog (stale handlers); informational."""
    extra: dict[str, list[str]] = {}
    have = registered()
    for kind, cat in CATALOG_KINDS.items():
        gone = sorted(have.get(kind, set()) - set(cat))
        if gone:
            extra[kind] = gone
    return extra
