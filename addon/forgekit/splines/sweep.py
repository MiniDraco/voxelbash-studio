"""Sweep: a profile swept along a 3D path, kept live as a Blender curve object.

The path is a Bezier curve with auto handles, so it passes through every given
point. Per-point radius and twist ride on the curve points (point.radius /
point.tilt); the profile is a shared unit-size curve object used as the bevel
shape. Nothing is baked: edit the curve and the solid follows.
"""
import math

import bpy

PROFILE_COLL = "ForgeKit_profiles"


def _profile_points(name, detail=1):
    n = 32 * detail
    if name == "circle":
        return [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]
    if name == "square":
        return [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    if name == "hex":
        return [(math.cos(math.pi / 3 * i), math.sin(math.pi / 3 * i)) for i in range(6)]
    if name == "rounded_rect":
        # 2:1.4 rectangle with corner radius 0.35, 6 segments per corner (x detail)
        hx, hy, r, seg = 1.0, 0.7, 0.35, 6 * detail
        pts = []
        for cx, cy, a0 in ((hx - r, hy - r, 0), (-hx + r, hy - r, 90),
                           (-hx + r, -hy + r, 180), (hx - r, -hy + r, 270)):
            for s in range(seg + 1):
                a = math.radians(a0 + 90 * s / seg)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts
    raise ValueError(f"unknown profile '{name}'; have circle, square, hex, rounded_rect")


def profile_object(name, detail=1):
    """Shared, hidden unit profile curve (one per profile name and detail level)."""
    obj_name = f"fk_profile_{name}" + (f"_x{detail}" if detail != 1 else "")
    ob = bpy.data.objects.get(obj_name)
    if ob is not None:
        return ob
    coll = bpy.data.collections.get(PROFILE_COLL)
    if coll is None:
        coll = bpy.data.collections.new(PROFILE_COLL)
        bpy.context.scene.collection.children.link(coll)
    coll.hide_viewport = coll.hide_render = True
    cu = bpy.data.curves.new(obj_name, 'CURVE')
    cu.dimensions = '2D'
    sp = cu.splines.new('POLY')
    # clockwise winding gives outward-facing normals on the swept surface
    pts = _profile_points(name, detail)[::-1]
    sp.points.add(len(pts) - 1)
    for p, (x, y) in zip(sp.points, pts):
        p.co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    ob = bpy.data.objects.new(obj_name, cu)
    coll.objects.link(ob)
    return ob


def _resample(values, n):
    """Linearly stretch a short list of values over n points."""
    if not isinstance(values, (list, tuple)):
        return [float(values)] * n
    if len(values) == 1 or n == 1:
        return [float(values[0])] * n
    out = []
    for i in range(n):
        t = i / (n - 1) * (len(values) - 1)
        j = min(int(t), len(values) - 2)
        f = t - j
        out.append(values[j] * (1 - f) + values[j + 1] * f)
    return out


DEFAULTS = dict(points=None, profile="circle", radius=3.0, twist=0.0,
                caps=True, resolution=12, profile_detail=1)


def build_curve(cu, p):
    """(Re)write curve datablock `cu` from params `p`."""
    pts = p["points"]
    if not pts or len(pts) < 2:
        raise ValueError("sweep needs at least 2 path points")
    cu.splines.clear()
    cu.dimensions = '3D'
    cu.twist_mode = 'MINIMUM'
    cu.resolution_u = p["resolution"]
    cu.bevel_mode = 'OBJECT'
    cu.bevel_object = profile_object(p["profile"], p.get("profile_detail", 1))
    cu.use_fill_caps = bool(p["caps"])
    cu.use_map_taper = False
    sp = cu.splines.new('BEZIER')
    sp.bezier_points.add(len(pts) - 1)
    radii = _resample(p["radius"], len(pts))
    twists = _resample(p["twist"], len(pts))
    for bp, co, r, tw in zip(sp.bezier_points, pts, radii, twists):
        bp.co = co
        bp.handle_left_type = bp.handle_right_type = 'AUTO'
        bp.radius = r
        bp.tilt = math.radians(tw)
    return cu
