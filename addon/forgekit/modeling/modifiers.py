"""Friendly, non-destructive modifier stack over Blender's own modifiers.

    fk.modify(part, "bevel", width=1, segments=3)
    fk.modify(part, "array", count=6, spacing=(30, 0, 0))
    fk.modify(part, "twist", angle=90)

The modifiers are real Blender modifiers, so they show up (and can be tweaked) in
Blender's modifier panel, are included when a part is merged or exported, and the
add-on records each call in the part's recipe for script replay. Any other Blender
modifier type works too: fk.modify(part, "DISPLACE", strength=2) sets attributes
directly.
"""
import math

import bpy

# kind -> (Blender type, {friendly setting: (attribute, converter)}, fixed attributes)
KINDS = {
    "bevel": ('BEVEL', {"width": ("width", float), "segments": ("segments", int),
                        "angle": ("angle_limit", math.radians)},
              {"limit_method": 'ANGLE', "harden_normals": True}),
    "array": ('ARRAY', {"count": ("count", int)}, {}),
    "mirror": ('MIRROR', {}, {}),
    "solidify": ('SOLIDIFY', {"thickness": ("thickness", float)}, {}),
    "subdivide": ('SUBSURF', {"levels": ("levels", int)}, {}),
    "smooth": ('SUBSURF', {"levels": ("levels", int)}, {}),
    "weld": ('WELD', {"distance": ("merge_threshold", float)}, {}),
    "twist": ('SIMPLE_DEFORM', {"angle": ("angle", math.radians)}, {"deform_method": 'TWIST'}),
    "bend": ('SIMPLE_DEFORM', {"angle": ("angle", math.radians)}, {"deform_method": 'BEND'}),
    "taper": ('SIMPLE_DEFORM', {"factor": ("factor", float)}, {"deform_method": 'TAPER'}),
    "boolean": ('BOOLEAN', {}, {"solver": 'EXACT'}),
    "screw": ('SCREW', {"angle": ("angle", math.radians), "steps": ("steps", int),
                        "height": ("screw_offset", float)}, {}),
}


def add(ob, kind, **settings):
    """Add one modifier; returns the Blender modifier."""
    if kind in KINDS:
        btype, names, fixed = KINDS[kind]
    else:
        btype, names, fixed = kind.upper(), {}, {}
    mod = ob.modifiers.new(f"fk_{kind}", btype)
    for k, v in fixed.items():
        setattr(mod, k, v)
    s = dict(settings)

    if kind == "array" and "spacing" in s:  # absolute mm offset per copy
        mod.use_relative_offset, mod.use_constant_offset = False, True
        mod.constant_offset_displace = tuple(s.pop("spacing"))
    if kind == "mirror" and "axis" in s:
        axes = s.pop("axis").lower()
        mod.use_axis = ("x" in axes, "y" in axes, "z" in axes)
    if kind in ("twist", "bend", "taper") and "axis" in s:
        mod.deform_axis = s.pop("axis").upper()
    if kind == "boolean":
        other = s.pop("object")
        mod.object = bpy.data.objects[other] if isinstance(other, str) else other
        mod.operation = s.pop("operation", "difference").upper()
        if mod.object is not None:
            mod.object.hide_render = True
            mod.object.display_type = 'WIRE'
    if kind in ("subdivide", "smooth"):
        mod.render_levels = s.get("levels", mod.levels)

    for k, v in s.items():
        attr, conv = names.get(k, (k, lambda x: x))
        if not hasattr(mod, attr):
            ob.modifiers.remove(mod)
            raise TypeError(f"{kind}: unknown setting '{k}'")
        setattr(mod, attr, conv(v))
    return mod
