"""SketchUp-style push/pull on meshes.

A "face" here is what SketchUp means by one: the connected, coplanar region around
the picked polygon (an SVG cap is many triangles but reads as one flat face).
Pull (+distance) extrudes it outward along its normal; push (-distance) sinks it
into a pocket; pushing all the way through the part cuts a hole instead.

Ops address faces by a point + normal, not an index, so they survive the part being
rebuilt with new parameters (recipe replay); see api.pushpull().
"""
import math

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from ..core import meshutil

ANGLE_TOL = math.cos(math.radians(0.5))
SELECTORS = {"top": (0, 0, 1), "bottom": (0, 0, -1), "+x": (1, 0, 0), "-x": (-1, 0, 0),
             "+y": (0, 1, 0), "-y": (0, -1, 0)}


def resolve(me, face):
    """Turn a selector ('top', '+x', ...) into (point, normal) on `me`: the outermost
    polygon facing that way. A (point, normal) pair passes through."""
    if not isinstance(face, str):
        return Vector(face[0]), Vector(face[1]).normalized()
    if face not in SELECTORS:
        raise ValueError(f"face selector '{face}' unknown; have {sorted(SELECTORS)}")
    d = Vector(SELECTORS[face])
    best = None
    for p in me.polygons:
        if p.normal.dot(d) >= ANGLE_TOL:
            key = p.center.dot(d)
            if best is None or key > best[0] + 1e-6 or (abs(key - best[0]) <= 1e-6 and p.area > best[2]):
                best = (key, p.center.copy(), p.area)
    if best is None:
        raise ValueError(f"no face points {face}")
    return best[1], d


def _pick(bm, point, normal):
    """The polygon that CONTAINS `point` (nearest surface hit) with a matching normal.

    Picking by nearest face centre is wrong for long strips and ring-shaped faces:
    after an Offset, the outer ring's centre can be nearer the click than the centre
    of the face actually under it."""
    bm.faces.ensure_lookup_table()
    tree = BVHTree.FromBMesh(bm)
    hits = tree.find_nearest_range(point, 1e-3) or []
    hits = [h for h in hits if bm.faces[h[2]].normal.dot(normal) >= ANGLE_TOL]
    if hits:
        return bm.faces[min(hits, key=lambda h: h[3])[2]]
    # the point is off the surface (a replayed op on a reshaped part): nearest centre
    best, best_d = None, math.inf
    for f in bm.faces:
        if f.normal.dot(normal) < ANGLE_TOL:
            continue
        d = (f.calc_center_median() - point).length
        # prefer faces whose plane passes through the point
        d += abs((point - f.verts[0].co).dot(f.normal)) * 10
        if d < best_d:
            best, best_d = f, d
    if best is None:
        raise ValueError("push/pull: no face with that normal near the point")
    return best


DRAWN = "fk_drawn"  # int edge attribute: 1 = an edge the user drew (splits faces)


def drawn_layer(bm, create=False):
    lay = bm.edges.layers.int.get(DRAWN)
    if lay is None and create:
        lay = bm.edges.layers.int.new(DRAWN)
    return lay


def region(start, drawn=None):
    """Connected coplanar faces around `start` (SketchUp's 'face'). Drawn edges are
    face borders, as in SketchUp: a rectangle drawn on a face is its own face."""
    n, p0 = start.normal, start.verts[0].co
    seen, todo = {start}, [start]
    while todo:
        f = todo.pop()
        for e in f.edges:
            if drawn is not None and e[drawn]:
                continue
            for g in e.link_faces:
                if g in seen or g.normal.dot(n) < ANGLE_TOL:
                    continue
                if abs((g.verts[0].co - p0).dot(n)) > 1e-4:
                    continue
                seen.add(g)
                todo.append(g)
    return list(seen)


def _open_sheet(faces):
    """True if the region's border is open (edges with only one face): a flat sketch."""
    return any(len(e.link_faces) == 1 for f in faces for e in f.edges)


def _slides(faces, normal):
    """True if every face bordering the region is a wall parallel to `normal`."""
    inside = set(faces)
    for f in faces:
        for e in f.edges:
            for g in e.link_faces:
                if g not in inside and abs(g.normal.dot(normal)) > 1e-3:
                    return False
    return True


def _linked(face):
    """All faces connected to `face` (its whole shell)."""
    seen, todo = {face}, [face]
    while todo:
        f = todo.pop()
        for e in f.edges:
            for g in e.link_faces:
                if g not in seen:
                    seen.add(g)
                    todo.append(g)
    return seen


def _thickness(me, point, normal):
    """Distance from the face at `point` through the part to the opposite surface."""
    tree = BVHTree.FromPolygons([v.co.copy() for v in me.vertices],
                                [tuple(p.vertices) for p in me.polygons])
    hit = tree.ray_cast(point - normal * 1e-4, -normal)
    return hit[3] + 1e-4 if hit[0] is not None else math.inf


def apply(me, point, normal, distance):
    """Push/pull the face at (point, normal) by `distance` mm, in place. Returns the
    number of polygons in the moved region."""
    point, normal = Vector(point), Vector(normal).normalized()
    if abs(distance) < 1e-9:
        return 0
    through = distance < 0 and -distance >= _thickness(me, point, normal) - 1e-4
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    faces = region(_pick(bm, point, normal), drawn_layer(bm))
    n = len(faces)
    sheet = _open_sheet(faces)
    # the result must be a closed solid if the input was one (or was a flat sketch)
    need_closed = sheet or all(e.is_manifold for e in bm.edges)
    if sheet:
        # a lone flat face (a fresh sketch): extrude it into a solid, keeping the
        # original as the far cap, as SketchUp does
        res = bmesh.ops.extrude_face_region(bm, geom=faces, use_keep_orig=False)
        verts = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, verts=verts, vec=normal * distance)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        return _commit(bm, me, n, need_closed)
    if _slides(faces, normal):
        # every face around the region is a wall parallel to the push: SketchUp just
        # moves the face and the walls stretch/shrink. (Extruding here would build new
        # walls on top of the old ones: a zero-thickness double skin.)
        if through:  # moved all the way down: the whole shape goes
            shell = _linked(faces[0])
            bmesh.ops.delete(bm, geom=list(shell), context='FACES')
            return _commit(bm, me, n, need_closed, allow_empty=True)
        verts = {v for f in faces for v in f.verts}
        bmesh.ops.translate(bm, verts=list(verts), vec=normal * distance)
        return _commit(bm, me, n, need_closed)
    if through:
        bm.free()
        _cut_through(me, faces_outline_mesh(me, point, normal), normal)
        return n
    inside = set(faces)
    border = [e for f in faces for e in f.edges if sum(g in inside for g in e.link_faces) == 1]
    border = list(dict.fromkeys(border))
    slide = [e for e in border
             if any(g not in inside and abs(g.normal.dot(normal)) <= 1e-3 for g in e.link_faces)]
    if slide:
        return _mixed(bm, me, faces, border, slide, normal, distance, n, need_closed)
    res = bmesh.ops.extrude_face_region(bm, geom=faces, use_keep_orig=False)
    # extrude_face_region leaves the original faces in place (inside the part, every
    # border edge then has 3 faces): remove them, keeping the verts/edges the walls use
    bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
    # ...which leaves the old cap's interior triangulation edges loose
    bmesh.ops.delete(bm, geom=[e for e in bm.edges if e.is_wire], context='EDGES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_edges], context='VERTS')
    verts = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert) and g.is_valid]
    bmesh.ops.translate(bm, verts=verts, vec=normal * distance)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    return _commit(bm, me, n, need_closed)


def _mixed(bm, me, faces, border, slide, normal, distance, n, need_closed):
    """A face bordered partly by walls parallel to the push (those walls stretch, as in
    the slide case) and partly by flat neighbours (those need new walls) — e.g. the
    ring left by an Offset, pushed down into a lip. Handled when the two kinds of
    border are separate loops; where they meet at a corner the side wall would have
    to be split, which is not done yet, so it is refused rather than mangled."""
    grow = [e for e in border if e not in set(slide)]
    if {v for e in slide for v in e.verts} & {v for e in grow for v in e.verts}:
        # the two kinds of border meet at a corner (a shape drawn up to the outer edge):
        # the side walls would have to be split there. A Boolean with a prism of the
        # face does exactly that: subtract it for a push, add it for a pull.
        pt = faces_point(faces)
        bm.free()
        return _prism_boolean(me, pt, normal, distance, n)
    key = lambda v: tuple(round(c, 6) for c in v.co)  # noqa: E731
    bmesh.ops.split_edges(bm, edges=grow)
    inside = set(faces)
    open_edges = [e for e in bm.edges if len(e.link_faces) == 1]
    reg_side = [e for e in open_edges if e.link_faces[0] in inside]
    other = {frozenset(map(key, e.verts)): e for e in open_edges if e.link_faces[0] not in inside}
    pairs = [(e, other[frozenset(map(key, e.verts))]) for e in reg_side]
    region_verts = {v for f in faces for v in f.verts}
    bmesh.ops.translate(bm, verts=list(region_verts), vec=normal * distance)
    for er, en in pairs:  # wall quad between each moved edge and the edge it left
        a, b = en.verts
        by_pos = {key(v): v for v in er.verts}
        ra = by_pos.get(tuple(round(c, 6) for c in (a.co + normal * distance)))
        rb = by_pos.get(tuple(round(c, 6) for c in (b.co + normal * distance)))
        if ra is None or rb is None:
            bm.free()
            raise ValueError("push/pull: could not rebuild the side walls")
        bm.faces.new((a, b, rb, ra))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return _commit(bm, me, n, need_closed)


def _commit(bm, me, n, need_closed, allow_empty=False):
    """Write the result only if it is still a closed solid (when it has to be); flip it
    if it came out inside-out. A push/pull must never leave a corrupt mesh behind:
    refuse loudly instead."""
    bm.normal_update()
    if need_closed and bm.faces and not all(e.is_manifold for e in bm.edges):
        bm.free()
        raise ValueError("push/pull would leave an open mesh here; nothing changed")
    if not bm.faces and not allow_empty:
        bm.free()
        raise ValueError("push/pull would remove everything; nothing changed")
    if need_closed and bm.faces and bm.calc_volume(signed=True) < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    me.update()
    return n


def faces_point(faces):
    """A point inside the region (the centre of its largest polygon)."""
    return max(faces, key=lambda x: x.calc_area()).calc_center_median()


def _prism_boolean(me, point, normal, distance, n):
    """Push (distance < 0) = subtract a prism of the face going |distance| deep;
    pull (distance > 0) = add one standing `distance` tall. Exact Boolean."""
    if distance < 0:
        cutter = faces_outline_mesh(me, point, normal, depth=-distance, grow=1e-4)
        op = 'DIFFERENCE'
    else:
        cutter = faces_outline_mesh(me, point, normal, depth=distance, grow=0.0, rise=False)
        op = 'UNION'
    _boolean(me, cutter, op)
    bm = bmesh.new()
    bm.from_mesh(me)
    return _commit(bm, me, n, True)


def faces_outline_mesh(me, point, normal, depth=None, grow=1e-4, rise=True):
    """A prism mesh covering the picked region. Default: from just above the face to
    right through the part (a through-cut). With `depth` and rise=True it goes
    `depth` into the part (a push); rise=False stands `depth` out of it (a pull),
    its base sunk a hair into the part so the union overlaps."""
    bm = bmesh.new()
    bm.from_mesh(me)
    faces = region(_pick(bm, point, normal), drawn_layer(bm))
    keep = set(faces)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in keep], context='FACES_ONLY')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    span = max((Vector(v.co) - point).length for v in me.vertices) * 2 + 1
    # grow the outline a hair: walls exactly coincident with the part's walls leave the
    # exact Boolean with zero-thickness overlaps and the shape is not removed
    c = sum((v.co for v in bm.verts), Vector()) / max(1, len(bm.verts))
    for v in bm.verts:
        d = v.co - c
        d -= normal * d.dot(normal)
        v.co += d * grow
    if depth is None or rise:
        length = (span + 2.0) if depth is None else depth + 1.0
        bmesh.ops.translate(bm, verts=bm.verts, vec=normal * 1.0)  # start just outside
        res = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:], use_keep_orig=True)
        vs = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, verts=vs, vec=-normal * length)
    else:
        bmesh.ops.translate(bm, verts=bm.verts, vec=-normal * 1e-3)  # base just inside
        res = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:], use_keep_orig=True)
        vs = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, verts=vs, vec=normal * (depth + 1e-3))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    out = bpy.data.meshes.new("fk_cutter")
    bm.to_mesh(out)
    bm.free()
    return out


def _cut_through(me, cutter_me, normal):
    _boolean(me, cutter_me, 'DIFFERENCE')


def _boolean(me, cutter_me, op):
    coll = meshutil.temp_collection()
    base = bpy.data.objects.new("fk_pp_base", me)
    cut = bpy.data.objects.new("fk_pp_cut", cutter_me)
    coll.objects.link(base)
    coll.objects.link(cut)
    try:
        # weld at 1e-3 mm: the cutter is grown 0.01%, so its rim lands ~3e-4 mm from the
        # face's own verts and the Boolean keeps both. Those near-duplicate points broke
        # later drawing on that face (boolean_chain's own 1e-4 weld misses them)
        new = meshutil.weld(meshutil.boolean_chain(base, [(op, cut)]), 1e-3)
        base.modifiers.clear()
        bm = bmesh.new()
        bm.from_mesh(new)
        bm.to_mesh(me)
        bm.free()
        bpy.data.meshes.remove(new)
    finally:
        bpy.data.objects.remove(base, do_unlink=True)
        bpy.data.objects.remove(cut, do_unlink=True)
        bpy.data.meshes.remove(cutter_me)
    me.update()
