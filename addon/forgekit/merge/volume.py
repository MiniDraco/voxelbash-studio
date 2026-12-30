"""Volumetric merge on OpenVDB level sets (bundled with Blender as `openvdb`).

Pipeline: each input mesh -> narrow-band signed distance grid (C++), the grids
are copied to one dense NumPy block, combined with smooth/hard CSG maths, copied
back and polygonised by OpenVDB's adaptive mesher. Distances are in Blender
units; the narrow band is widened to cover the blend radius, otherwise the
smooth fillet would be clipped flat where the band runs out.
"""
import math
import time

import numpy as np
import openvdb as vdb

OPS = ("smooth_union", "union", "smooth_subtract", "subtract", "intersect", "weld_bead")


def mesh_arrays(me):
    """Mesh -> (points float32 Nx3, triangles int32 Tx3, quads int32 Qx4)."""
    me.calc_loop_triangles()
    pts = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", pts)
    pts = pts.reshape(-1, 3)
    tris = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", tris)
    return pts, tris.reshape(-1, 3), np.zeros((0, 4), np.int32)


def level_set(me, voxel, half_width):
    pts, tris, quads = mesh_arrays(me)
    xf = vdb.createLinearTransform(voxelSize=voxel)
    return vdb.FloatGrid.createLevelSetFromPolygons(
        pts, triangles=tris, quads=quads, transform=xf, halfWidth=half_width)


def _smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1 - h) + a * h - k * h * (1 - h)


def combine(a, b, op, k, bead=0.0):
    if op == "union":
        return np.minimum(a, b)
    if op == "smooth_union":
        return _smin(a, b, k)
    if op == "subtract":
        return np.maximum(a, -b)
    if op == "smooth_subtract":
        return -_smin(-a, b, k)
    if op == "intersect":
        return np.maximum(a, b)
    if op == "weld_bead":
        # distance to the intersection curve of the two surfaces ~ hypot(a, b)
        joined = np.minimum(a, b)
        return np.minimum(joined, np.hypot(a, b) - (bead or k))
    raise ValueError(f"unknown op '{op}'; have {OPS}")


def merge_meshes(meshes, op="smooth_union", radius=2.0, voxel=None, adaptivity=0.05,
                 bead=0.0, stats=None):
    """Merge Blender meshes (world space). Returns (verts Nx3, faces list) ready for a Mesh.

    Inputs fold left to right: ((m0 op m1) op m2) ...
    """
    t0 = time.perf_counter()
    if voxel is None:
        lo = np.min([mesh_arrays(m)[0].min(0) for m in meshes], 0)
        hi = np.max([mesh_arrays(m)[0].max(0) for m in meshes], 0)
        voxel = float((hi - lo).max()) / 160.0
    reach = max(radius, bead) * 1.5
    half_width = max(3.0, math.ceil(reach / voxel) + 3.0)
    bg = half_width * voxel

    grids = [level_set(m, voxel, half_width) for m in meshes]
    t1 = time.perf_counter()

    boxes = [g.evalActiveVoxelBoundingBox() for g in grids]
    pad = int(half_width) + 1
    lo = np.min([b[0] for b in boxes], 0) - pad
    hi = np.max([b[1] for b in boxes], 0) + pad
    shape = tuple(int(v) for v in (hi - lo + 1))

    def dense(g):
        arr = np.full(shape, bg, np.float32)
        g.copyToArray(arr, ijk=tuple(int(v) for v in lo))
        return arr

    field = dense(grids[0])
    for g in grids[1:]:
        field = combine(field, dense(g), op, radius, bead)
    field = np.clip(field, -bg, bg).astype(np.float32)
    t2 = time.perf_counter()

    out = vdb.FloatGrid(bg)
    out.transform = grids[0].transform
    out.gridClass = vdb.GridClass.LEVEL_SET
    out.copyFromArray(field, ijk=tuple(int(v) for v in lo), tolerance=0.0)
    out.prune()
    pts, tris, quads = out.convertToPolygons(isovalue=0.0, adaptivity=adaptivity)
    t3 = time.perf_counter()

    if stats is not None:
        stats.update(voxel=voxel, half_width=half_width, dense_shape=shape,
                     t_levelset=t1 - t0, t_combine=t2 - t1, t_mesh=t3 - t2,
                     t_total=t3 - t0, verts=len(pts), tris=len(tris), quads=len(quads))
    # winding is fixed by the caller (api._orient_outward), which measures it
    faces = [tuple(f) for f in tris.tolist()] + [tuple(f) for f in quads.tolist()]
    return pts, faces
