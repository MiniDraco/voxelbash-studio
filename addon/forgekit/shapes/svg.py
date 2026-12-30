"""SVG -> extruded solid. Any 2D vector shape (gear, star, logo, outline) becomes a
closed mesh part with optional rounded edges, one material per SVG fill colour.

Blender's own SVG importer does the parsing (paths, arcs, compound paths with
holes, transforms); it imports at 90 dpi, which is undone here so that by default
1 SVG px = 1 mm. The SVG text itself is stored in the recipe, so the part can be
rebuilt with a new depth/bevel/size without the original file.
"""
import os
import tempfile

import bmesh
import bpy
from mathutils import Matrix, Vector

from ..core import meshutil
from ..core.registry import generator

PX_TO_BU = 0.0254 / 90.0  # what Blender's importer makes of 1 px (90 dpi, metres)


def read_svg(svg):
    """Accept a file path or SVG text; return the text."""
    if svg.lstrip().startswith("<"):
        return svg
    with open(svg, encoding="utf-8") as f:
        return f.read()


def _import_curves(svg_text):
    fd, path = tempfile.mkstemp(suffix=".svg")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(svg_text)
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_curve.svg(filepath=path)
    finally:
        os.remove(path)
    new = [o for o in bpy.data.objects if o not in before and o.type == 'CURVE']
    if not new:
        raise ValueError("SVG contained no fillable shapes")
    return new


def _curve_to_mesh(ob, depth, bevel, segments, scale):
    """Extrude one imported 2D curve. Bevel rounds the edges without growing the
    outline (offset pulls it back in) or the thickness (extrude shrinks to match)."""
    cu = ob.data
    s = 1.0 / scale  # work in imported units, scale once at the end
    cu.fill_mode = 'BOTH'
    cu.offset = 0.0
    cu.extrude = max(0.0, depth / 2 - bevel) * s
    cu.bevel_mode = 'ROUND'
    cu.bevel_depth = bevel * s
    cu.bevel_resolution = segments if bevel > 0 else 0
    if bevel > 0:
        cu.offset = -bevel * s  # curve offset is in the curve's own units
    me = meshutil.evaluated_mesh_world(ob)
    me.transform(Matrix.Diagonal((scale, scale, scale, 1.0)))
    me.transform(Matrix.Translation((0, 0, depth / 2)))  # sit on z = 0
    return me


def _join(meshes, materials):
    """Join meshes into one, remapping material indices onto a shared list."""
    bm = bmesh.new()
    mats = []
    for me, me_mats in zip(meshes, materials):
        remap = []
        for m in me_mats:
            if m not in mats:
                mats.append(m)
            remap.append(mats.index(m))
        tmp = bmesh.new()
        tmp.from_mesh(me)
        for f in tmp.faces:
            f.material_index = remap[f.material_index] if remap else 0
        me2 = bpy.data.meshes.new("fk_tmp")
        tmp.to_mesh(me2)
        tmp.free()
        bm.from_mesh(me2)
        bpy.data.meshes.remove(me2)
    out = bpy.data.meshes.new("svg")
    bm.to_mesh(out)
    bm.free()
    for m in mats:
        out.materials.append(m)
    return out


@generator("svg", defaults=dict(
    svg="", depth=5.0, bevel=0.0, bevel_segments=3, px_mm=1.0, size=0.0, center=True))
def build(p):
    """Returns (Mesh, meta). size > 0 scales the artwork so its larger side is `size` mm."""
    if not p["svg"]:
        raise ValueError("svg: pass an SVG file path or SVG text")
    if p["depth"] <= 0:
        raise ValueError("svg: depth must be > 0")
    if p["bevel"] * 2 > p["depth"]:
        raise ValueError("svg: bevel can be at most half the depth")
    curves = _import_curves(read_svg(p["svg"]))
    try:
        scale = p["px_mm"] / PX_TO_BU
        if p["size"] > 0:
            pts = [o.matrix_world @ Vector(c) for o in curves for c in o.bound_box]
            span = max(max(q.x for q in pts) - min(q.x for q in pts),
                       max(q.y for q in pts) - min(q.y for q in pts))
            scale = p["size"] / max(span, 1e-9)
        meshes = [_curve_to_mesh(o, p["depth"], p["bevel"], p["bevel_segments"], scale)
                  for o in curves]
        mats = [list(o.data.materials) for o in curves]
        me = _join(meshes, mats)
        for m in meshes:
            bpy.data.meshes.remove(m)
    finally:
        meshutil.purge(curves)
    lo = Vector([min(v.co[i] for v in me.vertices) for i in range(3)])
    hi = Vector([max(v.co[i] for v in me.vertices) for i in range(3)])
    if p["center"]:
        c = (lo + hi) / 2
        me.transform(Matrix.Translation((-c.x, -c.y, 0)))
        lo, hi = lo - Vector((c.x, c.y, 0)), hi - Vector((c.x, c.y, 0))
    meshutil.weld(me)
    me = meshutil.weighted_normals(me, sharp_deg=35)
    meta = {"part_type": "svg", "shapes": len(curves),
            "bbox_mm": [round(hi.x - lo.x, 4), round(hi.y - lo.y, 4), round(hi.z - lo.z, 4)]}
    return me, meta
