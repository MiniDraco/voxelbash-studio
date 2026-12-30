"""Sharp-feature snapping for voxel-meshed surfaces.

Snapping each vertex to its nearest source point keeps flat areas flat, but a
vertex beside a hard edge (a bolt-hole rim, a profile corner) lands on one face
or the other at random, so the edge comes out sawtoothed. Here a vertex whose
surrounding faces sample source normals on both sides of a hard edge is moved
to the point minimising the plane-distance error to all those samples (the QEF
of dual contouring): two planes put it on the edge line, three on the corner.
"""
import numpy as np
from mathutils import Vector

from .normals import HARD_EDGE_DEG

_HARD_COS = np.cos(np.radians(HARD_EDGE_DEG))
_REG = 0.05  # pull toward the current position; keeps the solve stable along the edge
_FOLD_COS = 0.2  # a face tipped more than ~78 deg from its source normal counts as folded


def _newell(pts):
    """Unit normal of a polygon (any vertex count) by Newell's method."""
    nxt = np.roll(pts, -1, axis=0)
    n = np.array([np.sum((pts[:, 1] - nxt[:, 1]) * (pts[:, 2] + nxt[:, 2])),
                  np.sum((pts[:, 2] - nxt[:, 2]) * (pts[:, 0] + nxt[:, 0])),
                  np.sum((pts[:, 0] - nxt[:, 0]) * (pts[:, 1] + nxt[:, 1]))])
    return n / (np.linalg.norm(n) or 1.0)


def sample_faces(me, sampler, reach):
    """Nearest source point + normal at every face centre, computed once and shared by
    snap(), unfold(), flipped_faces() and the normal transfer (each used to re-query,
    ~1 s apiece on a 27k-face bake). f_ok is False in the fillet zone."""
    nf = len(me.polygons)
    fc = np.empty(nf * 3); me.polygons.foreach_get("center", fc); fc = fc.reshape(-1, 3)
    f_loc = np.zeros((nf, 3)); f_nrm = np.zeros((nf, 3)); f_ok = np.zeros(nf, bool)
    for f, c in enumerate(fc):
        hits = sampler.query(Vector(c), reach)
        if not hits or (len(hits) > 1 and hits[1][0] < reach):
            continue  # fillet zone: the blend surface has no source feature to restore
        f_loc[f], f_nrm[f], f_ok[f] = hits[0][3], hits[0][2], True
    return f_loc, f_nrm, f_ok


def snap(me, sampler, samples, max_move):
    """Move edge/corner vertices of `me` onto source features in place. Returns count moved."""
    nv, nl, nf = len(me.vertices), len(me.loops), len(me.polygons)
    co = np.empty(nv * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    lv = np.empty(nl, np.int32); me.loops.foreach_get("vertex_index", lv)
    total = np.empty(nf, np.int32); me.polygons.foreach_get("loop_total", total)
    loop_face = np.repeat(np.arange(nf), total)
    f_loc, f_nrm, f_ok = samples

    faces_of = [[] for _ in range(nv)]
    for l, v in enumerate(lv):
        faces_of[v].append(loop_face[l])
    start = np.empty(nf, np.int32); me.polygons.foreach_get("loop_start", start)
    face_verts = [lv[s:s + t] for s, t in zip(start, total)]

    moved = rejected = 0
    for v in range(nv):
        fs = [f for f in faces_of[v] if f_ok[f]]
        if len(fs) < 2 or len(fs) < len(faces_of[v]):
            continue
        ns = f_nrm[fs]
        if (ns @ ns.T).min() >= _HARD_COS:
            continue  # all one smooth surface: nothing to restore
        A = np.einsum("ni,nj->ij", ns, ns) + _REG * np.eye(3)
        b = np.einsum("ni,nj,nj->i", ns, ns, f_loc[fs]) + _REG * co[v]
        x = np.linalg.solve(A, b)
        if np.linalg.norm(x - co[v]) > max_move:
            continue
        # the planes' intersection line runs on past the real faces: a wall facet's
        # plane meets the top face along a chord that leaves the hole rim, and a
        # vertex put there is still "on the surface" (on the top face) but raises a
        # tent. A true feature point lies on a source HARD EDGE.
        xv = Vector(x)
        if sampler.edge_distance(xv) > 0.15 * max_move:
            rejected += 1
            continue
        old = co[v].copy()
        co[v] = x
        if all(_newell(co[face_verts[f]]) @ f_nrm[f] > _FOLD_COS for f in fs):
            moved += 1
        else:  # the move would fold a neighbouring face over: keep the vertex where it was
            co[v] = old
            rejected += 1
    me.vertices.foreach_set("co", co.ravel())
    me.update()
    return moved


def _flipped(me, samples):
    """Faces (outside the fillet) whose geometric normal opposes their source normal."""
    _, f_nrm, f_ok = samples
    nf = len(me.polygons)
    gn = np.empty(nf * 3); me.polygons.foreach_get("normal", gn); gn = gn.reshape(-1, 3)
    return np.nonzero(f_ok & (np.einsum("ij,ij->i", gn, f_nrm) < 0))[0]


def flipped_faces(me, samples):
    """Any > 0 means a snap (or the mesher) folded the surface over."""
    return len(_flipped(me, samples))


def unfold(me, raw_co, samples, rounds=4):
    """Put the vertices of folded faces back at their raw voxel positions (which never
    fold), repeating while new folds appear next to restored ones. Returns verts restored."""
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    restored = set()
    for _ in range(rounds):
        bad = _flipped(me, samples)
        if not len(bad):
            break
        for f in bad:
            for v in me.polygons[int(f)].vertices:
                co[v] = raw_co[v]
                restored.add(v)
        me.vertices.foreach_set("co", co.ravel())
        me.update()
    return len(restored)


def relax(me, sampler, voxel, on_source, iterations=2, strength=0.5):
    """Tangential relaxation: move each vertex toward its neighbours' centroid, then
    project it back onto the source surface. Evens out the skinny, irregular voxel
    triangles whose jittering face normals read as a ripple on curved surfaces.
    Only vertices snapped onto a single source (`on_source`, from the snap pass) and
    more than 3 voxels from any source crease move (a 0.6 mm bevel is all crease):
    the fillet has no surface to project onto, and sliding across a fold (even a soft 30 deg bevel step) tilts the
    triangles that straddle it. Returns verts moved."""
    nv = len(me.vertices)
    co = np.empty(nv * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    ev = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    deg = np.bincount(ev.ravel(), minlength=nv).astype(np.float64)
    free = np.zeros(nv, bool)
    for v in np.nonzero(on_source & (deg > 0))[0]:
        free[v] = sampler.crease_distance(Vector(co[v])) > 3.0 * voxel
    for _ in range(iterations):
        acc = np.zeros_like(co)
        np.add.at(acc, ev[:, 0], co[ev[:, 1]])
        np.add.at(acc, ev[:, 1], co[ev[:, 0]])
        cen = acc / np.maximum(deg, 1)[:, None]
        target = co + strength * (cen - co)
        for v in np.nonzero(free)[0]:
            hits = sampler.query(Vector(target[v]), 4 * voxel)
            if hits:
                co[v] = hits[0][3]
    me.vertices.foreach_set("co", co.ravel())
    me.update()
    return int(free.sum())
