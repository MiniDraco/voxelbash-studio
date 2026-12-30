"""A flat sketch face on the ground plane (z = 0) — the start of a SketchUp-style
model: push/pull it into a solid, draw on that, push/pull again."""
import bmesh
import bpy

from ..core.registry import generator
from ..modeling.pushpull import drawn_layer
from ..modeling.sketch import ccw


@generator("sketch", defaults=dict(points=None))
def build(p):
    """Returns (Mesh, meta): one face from the 2D outline `points` (mm), facing +Z."""
    pts = ccw(p["points"] or [])
    bm = bmesh.new()
    lay = drawn_layer(bm, create=True)
    vs = [bm.verts.new((x, y, 0.0)) for x, y in pts]
    f = bm.faces.new(vs)
    f.normal_update()
    for e in f.edges:
        e[lay] = 1
    me = bpy.data.meshes.new("sketch")
    bm.to_mesh(me)
    bm.free()
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    return me, {"part_type": "sketch", "bbox_mm": [max(xs) - min(xs), max(ys) - min(ys), 0.0]}
