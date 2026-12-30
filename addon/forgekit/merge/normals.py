"""Shading normals for merged meshes, sampled from the exact source surfaces.

A voxel-meshed surface carries the voxel grid in its normals even after its
vertices are snapped back onto the sources: smooth shading averages the normals
of small, irregular triangles, so curved areas look crinkled. Outside the blend
zone the true normal is known (it's the source surface's), so it's transferred;
inside the fillet the mesh's own normals are kept, with a soft ramp between.

Two rules, both learned from renders rather than metrics:
* Each vertex gets ONE normal, sampled at the vertex itself. Blender stores one
  custom normal per smooth fan anyway, so anything finer is averaged away.
* Sharp edges (which split fans) come from the SOURCE's hard edges, never from
  the voxel mesh's own dihedral angles: those zigzag randomly along a hole rim
  and paint bright spikes. An output edge is sharp only if both of its vertices
  sit on a source hard edge (feature snapping put them there) and its two faces
  lie on differently-facing source surfaces.
"""
import math

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc
from mathutils.kdtree import KDTree

HARD_EDGE_DEG = 25.0
_HARD_COS = math.cos(math.radians(HARD_EDGE_DEG))
CREASE_DEG = 15.0  # any fold relaxation must not slide vertices across (soft bevels too)
# Phong-tessellation shape factor for the smooth location (0.75 is the textbook value).
# OFF by default: measured against a finely tessellated reference it left the limb
# unchanged (p95 5.27 -> 5.38 deg) and rounded the bracket's deliberately faceted
# 3-segment bevels (overall p95 8 -> 26 deg). The ripple was triangle quality, not facets.
PHONG_ALPHA = 0.0


class SourceSampler:
    """Nearest-point queries returning the source's interpolated corner normal and a
    Phong-projected location, plus a point cloud along every source hard edge.

    Hard edges are the source's own sharp-edge marks (each part decides what is a
    design edge: the bracket keeps its 30 deg bevel segments smooth). Unmarked meshes
    fall back to a HARD_EDGE_DEG face-angle rule."""

    def __init__(self, meshes, edge_step=0.05):
        self.parts = []
        edge_pts, crease_pts = [], []
        for me in meshes:
            me.calc_loop_triangles()
            co = [v.co.copy() for v in me.vertices]
            cn = [Vector(c.vector) for c in me.corner_normals]
            tris = [(tuple(t.vertices), tuple(t.loops)) for t in me.loop_triangles]
            tree = BVHTree.FromPolygons(co, [t[0] for t in tris])
            tri_pts = [(co[a], co[b], co[c]) for (a, b, c), _ in tris]
            tri_nrm = [(cn[a], cn[b], cn[c]) for _, (a, b, c) in tris]
            self.parts.append((tree, tri_pts, tri_nrm))
            edge_pts += _hard_edge_points(me, co, edge_step)
            crease_pts += _crease_points(me, co, edge_step)
        self.edges, self.has_edges = _kd(edge_pts), bool(edge_pts)
        self.creases, self.has_creases = _kd(crease_pts), bool(crease_pts)

    def query(self, p, limit=math.inf):
        """-> list of (distance, flat location, normal, smooth location) per source
        within `limit`, nearest first. A finite limit lets the BVH give up early on
        far parts — most of the cost of a merge is these queries. The smooth location is the flat facet point lifted by Phong
        tessellation onto the curved surface the corner normals describe; across a
        hard edge the corner normals equal the face normal and it stays put."""
        out = []
        for tree, tri_pts, tri_nrm in self.parts:
            loc, _, idx, dist = tree.find_nearest(p, limit) if limit < math.inf                 else tree.find_nearest(p)
            if loc is None:
                continue
            w = poly_3d_calc(tri_pts[idx], loc)
            (a, b, c), (na, nb, nc) = tri_pts[idx], tri_nrm[idx]
            n = (na * w[0] + nb * w[1] + nc * w[2]).normalized()
            smooth = loc
            if PHONG_ALPHA:
                star = ((loc - na * (loc - a).dot(na)) * w[0] + (loc - nb * (loc - b).dot(nb)) * w[1]
                        + (loc - nc * (loc - c).dot(nc)) * w[2])
                smooth = loc.lerp(star, PHONG_ALPHA)
            out.append((dist, loc, n, smooth))
        out.sort(key=lambda x: x[0])
        return out

    def edge_distance(self, p):
        if not self.has_edges:
            return math.inf
        return self.edges.find(p)[2]

    def crease_distance(self, p):
        """Distance to the nearest source fold sharper than CREASE_DEG (hard or soft)."""
        if not self.has_creases:
            return math.inf
        return self.creases.find(p)[2]


def _kd(pts):
    kd = KDTree(max(1, len(pts)))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd


def _crease_points(me, co, step):
    """Points every `step` along source edges whose faces meet at > CREASE_DEG."""
    lim = math.cos(math.radians(CREASE_DEG))
    faces_of = {}
    for poly in me.polygons:
        for ek in poly.edge_keys:
            faces_of.setdefault(ek, []).append(poly.index)
    pts = []
    for (a, b), fs in faces_of.items():
        if len(fs) == 2 and me.polygons[fs[0]].normal.dot(me.polygons[fs[1]].normal) < lim:
            pa, pb = co[a], co[b]
            n = max(1, int((pb - pa).length / step))
            pts += [pa.lerp(pb, i / n) for i in range(n + 1)]
    return pts


def _hard_edge_points(me, co, step):
    """Points every `step` along the source's hard edges: edges marked sharp, or, on a
    mesh with no sharp marks at all, edges whose faces meet at > HARD_EDGE_DEG."""
    attr = me.attributes.get("sharp_edge")
    marked = None
    if attr is not None and attr.domain == 'EDGE':
        flags = np.zeros(len(me.edges), bool)
        attr.data.foreach_get("value", flags)
        if flags.any():
            marked = {me.edges[i].key for i in np.nonzero(flags)[0]}
    faces_of = {}
    for poly in me.polygons:
        for ek in poly.edge_keys:
            faces_of.setdefault(ek, []).append(poly.index)
    pts = []
    for (a, b), fs in faces_of.items():
        if len(fs) != 2:
            continue
        if marked is not None:
            if (a, b) not in marked:
                continue
        elif me.polygons[fs[0]].normal.dot(me.polygons[fs[1]].normal) >= _HARD_COS:
            continue
        pa, pb = co[a], co[b]
        n = max(1, int((pb - pa).length / step))
        pts += [pa.lerp(pb, i / n) for i in range(n + 1)]
    return pts


def _ramp_weight(hits, reach):
    """1 = pure source normal, 0 = keep mesh normal (fillet). Ramps over one reach."""
    if not hits:
        return 0.0
    if len(hits) < 2:
        return 1.0
    return min(1.0, max(0.0, (hits[1][0] - reach) / reach))


def _sample(me, sampler, reach, edge_tol, face_samples=None):
    co = [v.co for v in me.vertices]
    v_n, v_w, on_edge = [], [], []
    for p in co:
        hits = sampler.query(p, 2 * reach)  # the ramp reads the 2nd part out to 2*reach
        v_w.append(_ramp_weight(hits, reach))
        v_n.append(hits[0][2] if hits else Vector((0, 0, 0)))
        on_edge.append(sampler.edge_distance(p) <= edge_tol)
    f_n = []
    if face_samples is not None:  # reuse features.sample_faces(); fillet faces keep their own
        _, f_nrm, f_ok = face_samples
        for poly in me.polygons:
            f_n.append(Vector(f_nrm[poly.index]) if f_ok[poly.index] else poly.normal.copy())
    else:
        for poly in me.polygons:
            hits = sampler.query(poly.center, 2 * reach)
            f_n.append(hits[0][2] if hits else poly.normal.copy())
    return v_n, v_w, on_edge, f_n


def mark_sharp(me, on_edge, f_n, v_w):
    """Sharp = on a source hard edge (both ends) AND faces facing apart. Returns count."""
    faces_of = {}
    for poly in me.polygons:
        for ek in poly.edge_keys:
            faces_of.setdefault(ek, []).append(poly.index)
    sharp = np.zeros(len(me.edges), bool)
    for e in me.edges:
        a, b = e.vertices
        if not (on_edge[a] and on_edge[b]) or v_w[a] <= 0 or v_w[b] <= 0:
            continue
        fs = faces_of.get(e.key, [])
        if len(fs) == 2 and f_n[fs[0]].dot(f_n[fs[1]]) < _HARD_COS:
            sharp[e.index] = True
    attr = me.attributes.get("sharp_edge") or me.attributes.new("sharp_edge", 'BOOLEAN', 'EDGE')
    attr.data.foreach_set("value", sharp)
    return int(sharp.sum())


def transfer(me, sampler, reach, voxel, face_samples=None):
    """Mark sharp edges from the sources and set custom split normals. Returns
    (corners touched, sharp edges)."""
    v_n, v_w, on_edge, f_n = _sample(me, sampler, reach, 0.3 * voxel, face_samples)
    n_sharp = mark_sharp(me, on_edge, f_n, v_w)
    auto = [Vector(c.vector) for c in me.corner_normals]  # after sharp marks
    loop_face = np.repeat(np.arange(len(me.polygons)),
                          [p.loop_total for p in me.polygons])
    out, touched = [], 0
    for i, loop in enumerate(me.loops):
        vi = loop.vertex_index
        w = v_w[vi]
        if w <= 0:
            out.append((0.0, 0.0, 0.0))  # zero vector = Blender keeps its own normal
            continue
        # on a hard edge each side of the fan takes its own face's surface normal;
        # Blender averages these within the fan
        target = f_n[loop_face[i]] if on_edge[vi] else v_n[vi]
        n = (target * w + auto[i] * (1 - w)).normalized()
        out.append(tuple(n))
        touched += 1
    me.normals_split_custom_set(out)
    return touched, n_sharp


def crinkle(me, sampler, reach, voxel):
    """Angle (degrees) between corner normals and the source normal at the vertex,
    over vertices fully outside the blend zone and off source hard edges (where the
    answer is unambiguous). Returns {"error_mean", "error_p95", "n"}.

    Note: this catches smooth-area crinkle only; rim/edge artifacts have to be
    judged on the renders — two earlier metrics read 0.00 on visibly broken output."""
    v_n, v_w, on_edge, _ = _sample(me, sampler, reach, 0.3 * voxel)
    err = []
    for i, loop in enumerate(me.loops):
        vi = loop.vertex_index
        if v_w[vi] < 1.0 or on_edge[vi]:
            continue
        err.append(math.degrees(Vector(me.corner_normals[i].vector).angle(v_n[vi], 0.0)))
    e = np.asarray(err or [0.0])
    return {"error_mean": float(e.mean()), "error_p95": float(np.percentile(e, 95)),
            "n": len(err)}
