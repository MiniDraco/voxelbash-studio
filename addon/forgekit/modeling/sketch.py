"""SketchUp-style shape drawing: rectangles, circles, polygons and free outlines,
drawn either on the ground (a new flat face) or ON an existing face, where they
split it so the shape can be push/pulled on its own. Plus Offset (an inset ring).

Shapes are 2D outlines in a face's own frame (u, v), relative to a point on the
face. The frame depends only on the face normal, so a recorded drawing replays
onto a rebuilt part.
"""
import math

import bmesh
from mathutils import Vector

from .pushpull import _pick, drawn_layer, region


# ---- outlines (2D, counter-clockwise, around (0, 0))

def rect_points(w, h, corner=False):
    x0, y0 = (0.0, 0.0) if corner else (-w / 2, -h / 2)
    return [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]


def circle_points(r, segments=32):
    return [(r * math.cos(2 * math.pi * i / segments), r * math.sin(2 * math.pi * i / segments))
            for i in range(segments)]


def polygon_points(sides, r):
    return circle_points(r, sides)


def area2d(pts):
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))


def ccw(pts):
    pts = [tuple(map(float, p)) for p in pts]
    if len(pts) < 3:
        raise ValueError("a shape needs at least 3 points")
    if abs(area2d(pts)) < 1e-9:
        raise ValueError("shape has no area")
    return pts if area2d(pts) > 0 else pts[::-1]


# ---- face frame

def frame(normal):
    """(u, v) axes in the plane of `normal`: u follows world X where it can (else Y),
    so 'width' on a top face runs along X, like SketchUp's red axis."""
    n = Vector(normal).normalized()
    ref = Vector((1, 0, 0)) if abs(n.x) < 0.9 else Vector((0, 1, 0))
    u = (ref - n * ref.dot(n)).normalized()
    return u, n.cross(u)


def to_3d(pts2d, origin, normal):
    u, v = frame(normal)
    o = Vector(origin)
    return [o + u * x + v * y for x, y in pts2d]


def region_center(me, point, normal):
    """Area-weighted centre of the face region at (point, normal)."""
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    faces = region(_pick(bm, Vector(point), Vector(normal).normalized()), drawn_layer(bm))
    tot = sum(f.calc_area() for f in faces)
    c = sum((f.calc_center_median_weighted() * f.calc_area() for f in faces), Vector()) / tot
    bm.free()
    return c


# ---- drawing onto a mesh

EPS = 1e-5  # mm: points closer than this are the same point


def _border_loops(border):
    """Order the region's border edges into closed vertex loops (outer edge + holes)."""
    adj = {}
    for e in border:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    loops, used = [], set()
    for e0 in border:
        if e0 in used:
            continue
        start, v = e0.verts
        loop = [start]
        used.add(e0)
        while v is not start:
            loop.append(v)
            e = next((x for x in adj[v] if x not in used), None)
            if e is None:
                break
            used.add(e)
            v = e.other_vert(v)
        loops.append(loop)
    return loops


def imprint(me, point, normal, pts2d):
    """Draw the outline `pts2d` (face frame, around `point`) onto the face at
    (point, normal), SketchUp-style. The shape may touch, run along or cross the
    face's border (outer edge or a hole): border edges are split where it meets them
    (the neighbouring wall faces get the new points too, so the mesh stays closed)
    and anything hanging off the face is clipped away. The shape's part of the face
    becomes its own face(s), bounded by drawn edges. Returns that face count."""
    from mathutils import geometry
    point, normal = Vector(point), Vector(normal).normalized()
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    lay = drawn_layer(bm, create=True)
    faces = region(_pick(bm, point, normal), lay)
    n = faces[0].normal.copy()
    plane_p = faces[0].verts[0].co.copy()
    origin = point - n * (point - plane_p).dot(n)  # onto the face's plane exactly
    u, v = frame(n)

    def flat(p):
        return Vector(((p - origin).dot(u), (p - origin).dot(v)))

    def lift(q):
        return origin + u * q[0] + v * q[1]

    shape = [Vector(q) for q in ccw(pts2d)]
    inside = set(faces)
    border = list(dict.fromkeys(e for f in faces for e in f.edges
                                if sum(g in inside for g in e.link_faces) == 1))
    # drop coincident consecutive points (zero-length border edges): they upset the
    # arrangement's inside/outside bookkeeping
    loops = [[x for i, x in enumerate(lp) if (x.co - lp[i - 1].co).length > 1e-3]
             for lp in _border_loops(border)]
    loops = [lp for lp in loops if len(lp) >= 3]
    loop_verts = [x for lp in loops for x in lp]

    # the planar arrangement of the face's loops + the shape, as clean polygons. Pure
    # maths: the mesh is not touched until the result is known to be usable
    # every loop counter-clockwise: delaunay_2d_cdt reads a clockwise loop's "inside"
    # as everything outside it, so a hole walked clockwise swallowed the whole face
    # (whether the walk came out clockwise depended on which edge it started from)
    loops = [lp if area2d([tuple(flat(x.co)) for x in lp]) > 0 else lp[::-1] for lp in loops]
    loop_verts = [x for lp in loops for x in lp]
    cdt_verts, cdt_faces, k = [], [], 0
    for lp in loops:
        cdt_verts += [flat(x.co) for x in lp]
        cdt_faces.append(list(range(k, k + len(lp))))
        k += len(lp)
    shape_id = len(loops)
    cdt_verts += shape
    cdt_faces.append(list(range(k, k + len(shape))))
    vo, _, fo, ov, _, of = geometry.delaunay_2d_cdt(cdt_verts, [], cdt_faces, 4, EPS)
    # inside the face = inside an odd number of its loops (outer edge in, hole out)
    keep = [(f, shape_id in o) for f, o in zip(fo, of)
            if sum(1 for j in o if j < shape_id) % 2 == 1]
    if not any(ins for _, ins in keep):
        bm.free()
        raise ValueError("shape does not overlap the face it is drawn on")

    mat = faces[0].material_index
    interior = {e for f in faces for e in f.edges} - set(border)
    bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
    bmesh.ops.delete(bm, geom=[e for e in interior if e.is_valid and e.is_wire], context='EDGES')
    bmesh.ops.delete(bm, geom=[x for x in bm.verts if not x.link_edges], context='VERTS')

    live_border = [e for e in border if e.is_valid]
    bmv = []
    for i, q in enumerate(vo):
        src = [j for j in ov[i] if j < len(loop_verts)]
        if src:
            bmv.append(loop_verts[src[0]])
            continue
        hit = None
        for e in live_border:  # a new point ON the border: split that edge there
            a2, b2 = flat(e.verts[0].co), flat(e.verts[1].co)
            c, t = geometry.intersect_point_line(q, a2, b2)
            if 1e-9 < t < 1 - 1e-9 and (Vector(c) - q).length < EPS * 10:
                hit = (e, t)
                break
        if hit:
            e, t = hit
            new_e, new_v = bmesh.utils.edge_split(e, e.verts[0], t)
            new_v.co = lift(q)
            live_border.append(new_e)
            bmv.append(new_v)
        else:
            bmv.append(bm.verts.new(lift(q)))

    segs = [(shape[i], shape[(i + 1) % len(shape)]) for i in range(len(shape))]

    def on_shape(q):
        for a2, b2 in segs:
            c, t = geometry.intersect_point_line(q, a2, b2)
            if -1e-9 <= t <= 1 + 1e-9 and (Vector(c) - q).length < EPS * 10:
                return True
        return False

    n_shape = 0
    for f, ins in keep:
        try:
            face = bm.faces.new([bmv[i] for i in f])
        except ValueError:  # already exists: a degenerate duplicate
            continue
        face.material_index = mat
        face.normal_update()
        if face.normal.dot(n) < 0:
            face.normal_flip()
        n_shape += ins
        for e in face.edges:
            if on_shape((flat(e.verts[0].co) + flat(e.verts[1].co)) / 2):
                e[lay] = 1
    bm.to_mesh(me)
    bm.free()
    me.update()
    return n_shape


def offset(me, point, normal, distance):
    """SketchUp Offset: split a ring `distance` mm wide off the inside of the face at
    (point, normal), leaving an inner face bounded by drawn edges. Returns the inner
    face count."""
    if distance <= 0:
        raise ValueError("offset distance must be > 0 (inward)")
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    lay = drawn_layer(bm, create=True)
    faces = region(_pick(bm, Vector(point), Vector(normal).normalized()), lay)
    area = sum(f.calc_area() for f in faces)
    res = bmesh.ops.inset_region(bm, faces=faces, thickness=distance, depth=0.0,
                                 use_even_offset=True, use_boundary=True)
    inner = set(faces)
    for f in res["faces"]:  # the ring
        for e in f.edges:
            if any(g in inner for g in e.link_faces):
                e[lay] = 1
    inner_area = sum(f.calc_area() for f in faces)
    if inner_area <= 1e-6 or inner_area >= area:
        bm.free()
        raise ValueError(f"offset of {distance} mm does not fit inside the face")
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(faces)
