"""Scripting API — everything the UI does goes through here.

    import forgekit as fk
    bracket = fk.generate("bracket", width=40, holes=4, seed=7)
    limb = fk.sweep(points=[...], profile="rounded_rect", radius=[6, 4, 3])
    leg = fk.merge([bracket, limb], op="smooth_union", radius=2)
    fk.label(leg, slot="leg", segments={"thigh": 0, "shin": 1})

    box = fk.rect(40, 30)                               # SketchUp loop: sketch on the ground,
    fk.pushpull(box, "top", 20)                         # pull it into a box,
    boss = fk.rect(10, 10, on=box, face="top", at=(8, 0))  # draw on its top,
    fk.pushpull(box, boss, 5)                           # pull just that shape up
    gear = fk.svg("cog.svg", depth=6, bevel=0.5)       # 2D vector art -> solid
    fk.pushpull(gear, "top", 3)                         # SketchUp-style push/pull
    fk.modify(gear, "array", count=3, spacing=(60, 0, 0))
    fk.regenerate(gear, depth=10)                       # rebuilds, replays the push/pull

Every returned object carries its recipe, so fk.rebuild(obj) or
fk.regenerate(obj, seed=8) re-creates it from parameters.
"""
import time

import bmesh
import bpy
import numpy as np

from .core import meshutil, recipe, registry
from .merge import features as _features, normals as _normals, volume
from .splines import sweep as _sweep
from .modeling import modifiers as _modifiers, pushpull as _pushpull, sketch as _sketch
from .shapes import svg as _svg
from . import generators  # noqa: F401  (registers generators)


def _scene_coll(collection):
    return collection or bpy.context.scene.collection


def _ensure_mm_scene():
    us = bpy.context.scene.unit_settings
    if us.length_unit != 'MILLIMETERS':
        us.system, us.scale_length, us.length_unit = 'METRIC', 0.001, 'MILLIMETERS'


def generate(gid, name=None, location=(0, 0, 0), collection=None, **params):
    _ensure_mm_scene()
    gen = registry.get(gid)
    p = gen.resolve(params)
    me, meta = gen.fn(p)
    ob = bpy.data.objects.new(name or gid, me)
    ob.location = location
    _scene_coll(collection).objects.link(ob)
    recipe.store(ob, recipe.make("generator", gid, p, meta=meta))
    meshutil.tidy()
    return ob


def regenerate(ob, **changes):
    """Rebuild a generated or swept object in place with some parameters changed."""
    r = recipe.load(ob)
    if r is None:
        raise ValueError(f"{ob.name} has no Forge Kit recipe")
    r["params"].update(changes)
    if r["kind"] == "generator":
        gen = registry.get(r["id"])
        p = gen.resolve(r["params"])
        me, meta = gen.fn(p)
        meshutil.replace_mesh(ob, me)
        new = recipe.make("generator", r["id"], p, meta={**r["meta"], **meta})
        for key in ("ops", "modifiers"):  # history survives a rebuild
            if key in r:
                new[key] = r[key]
        _replay(ob, new.get("ops", []))
        recipe.store(ob, new)
    elif r["kind"] == "sweep":
        _sweep.build_curve(ob.data, r["params"])
        recipe.store(ob, r)
    elif r["kind"] == "merge":
        recipe.store(ob, r)
        rebuild(ob)
    return ob


def _replay(ob, ops):
    """Re-apply recorded mesh edits (push/pull, drawings, offsets) after a part's base
    mesh is rebuilt, in the order they were made."""
    for op in ops:
        if op["op"] == "pushpull":
            pt, n = _pushpull.resolve(ob.data, _face_arg(op["face"]))
            _pushpull.apply(ob.data, pt, n, op["distance"])
        elif op["op"] == "draw":
            origin, n = _draw_origin(ob, op["face"], op["at"])
            _sketch.imprint(ob.data, origin, n, op["points"])
        elif op["op"] == "offset":
            pt, n = _pushpull.resolve(ob.data, _face_arg(op["face"]))
            _sketch.offset(ob.data, pt, n, op["distance"])


def _record(ob, op):
    r = recipe.load(ob)
    if r is not None:
        r.setdefault("ops", []).append(op)
        recipe.store(ob, r)


def _stored_face(face):
    return face if isinstance(face, str) else [list(map(float, face[0])), list(map(float, face[1]))]


def _draw_origin(ob, face, at):
    """Where (at) on a face a drawing goes: offsets in the face frame from the face
    region's centre (selector) or from the given point."""
    pt, n = _pushpull.resolve(ob.data, _face_arg(face))
    if isinstance(face, str):
        pt = _sketch.region_center(ob.data, pt, n)
    u, v = _sketch.frame(n)
    return pt + u * at[0] + v * at[1], n


def shape(points, on=None, face="top", at=(0, 0), name="sketch", location=(0, 0, 0),
          collection=None):
    """Draw a closed outline (2D mm points). On the ground (on=None) it becomes a new
    flat sketch object at `location`: push/pull it into a solid. On a face of `on`
    (selector or (point, normal), offset by `at` in the face's frame) it splits that
    face, and the return value is a face handle for fk.pushpull(on, handle, d)."""
    pts = _sketch.ccw(points)
    if on is None:
        return generate("sketch", name=name, location=location, collection=collection,
                        points=[[x + at[0], y + at[1]] for x, y in pts])
    if on.type != 'MESH':
        raise TypeError(f"draw on a mesh object; {on.name} is a {on.type}")
    if on.data.users > 1:
        on.data = on.data.copy()
    origin, n = _draw_origin(on, face, at)
    _sketch.imprint(on.data, origin, n, pts)
    _record(on, {"op": "draw", "face": _stored_face(face), "at": list(map(float, at)),
                 "points": [list(p) for p in pts]})
    return (tuple(origin), tuple(n))


def rect(w, h, corner=False, **kw):
    """Rectangle w x h mm (centred on `at`, or with its corner there if corner=True)."""
    return shape(_sketch.rect_points(w, h, corner), **kw)


def circle(r, segments=32, **kw):
    """Circle of radius r mm, as a `segments`-sided polygon (SketchUp's default is 24)."""
    return shape(_sketch.circle_points(r, segments), **kw)


def polygon(sides, r, **kw):
    """Regular polygon with `sides` sides and circumradius r mm."""
    return shape(_sketch.polygon_points(sides, r), **kw)


def offset(ob, face, distance):
    """SketchUp Offset: split a ring `distance` mm wide off the inside of a face.
    Returns a face handle for the inner face (push/pull it for a pocket or a boss)."""
    if ob.data.users > 1:
        ob.data = ob.data.copy()
    pt, n = _pushpull.resolve(ob.data, _face_arg(face))
    if isinstance(face, str):
        pt = _sketch.region_center(ob.data, pt, n)
    _sketch.offset(ob.data, pt, n, float(distance))
    _record(ob, {"op": "offset", "face": _stored_face(face if isinstance(face, str) else (pt, n)),
                 "distance": float(distance)})
    return (tuple(pt), tuple(n))


def _face_arg(face):
    return face if isinstance(face, str) else (tuple(face[0]), tuple(face[1]))


def svg(svg, name=None, location=(0, 0, 0), collection=None, **params):
    """Extrude an SVG (file path or text) into a solid part. Params: depth, bevel,
    bevel_segments, px_mm (mm per SVG px, default 1), size (fit larger side, mm), center."""
    import os
    text = _svg.read_svg(svg)
    if name is None:
        name = os.path.splitext(os.path.basename(svg))[0] if not svg.lstrip().startswith("<") else "svg"
    return generate("svg", name=name, location=location, collection=collection, svg=text, **params)


def pushpull(ob, face, distance):
    """SketchUp push/pull. `face` is a selector ('top', 'bottom', '+x', '-x', '+y', '-y')
    or (point, normal) in the object's local mm. +distance pulls out, -distance pushes
    in (a pocket), pushing through the whole part cuts a hole. Recorded in the recipe,
    so fk.regenerate() replays it on the rebuilt part."""
    if ob.type != 'MESH':
        raise TypeError(f"push/pull needs a mesh object; {ob.name} is a {ob.type}")
    if ob.data.users > 1:
        ob.data = ob.data.copy()
    pt, n = _pushpull.resolve(ob.data, _face_arg(face))
    _pushpull.apply(ob.data, pt, n, float(distance))
    r = recipe.load(ob)
    if r is not None:
        stored = face if isinstance(face, str) else [list(map(float, face[0])), list(map(float, face[1]))]
        r.setdefault("ops", []).append({"op": "pushpull", "face": stored, "distance": float(distance)})
        recipe.store(ob, r)
    meshutil.tidy()
    return ob


def modify(ob, kind, **settings):
    """Add a live modifier (bevel, array, mirror, solidify, subdivide, weld, twist, bend,
    taper, boolean, screw, or any Blender modifier type). Returns the modifier."""
    mod = _modifiers.add(ob, kind, **settings)
    r = recipe.load(ob)
    if r is not None:
        rec = {k: (v.name if hasattr(v, "name") else v) for k, v in settings.items()}
        r.setdefault("modifiers", []).append({"kind": kind, "settings": rec})
        recipe.store(ob, r)
    return mod


def sweep(points, profile="circle", radius=3.0, twist=0.0, caps=True, resolution=12,
          profile_detail=1, name="sweep", collection=None):
    _ensure_mm_scene()
    p = dict(_sweep.DEFAULTS, points=[tuple(map(float, q)) for q in points], profile=profile,
             radius=radius, twist=twist, caps=caps, resolution=resolution,
             profile_detail=int(profile_detail))
    cu = bpy.data.curves.new(name, 'CURVE')
    _sweep.build_curve(cu, p)
    ob = bpy.data.objects.new(name, cu)
    _scene_coll(collection).objects.link(ob)
    recipe.store(ob, recipe.make("sweep", "sweep", p, meta={"part_type": "spline"}))
    return ob


def _orient_outward(verts, faces):
    """Flip all faces if the closed surface has negative signed volume."""
    v = np.asarray(verts, np.float64)
    tris = []
    for f in faces:
        for i in range(1, len(f) - 1):
            tris.append((f[0], f[i], f[i + 1]))
    t = np.asarray(tris)
    vol = np.einsum("ij,ij->i", v[t[:, 0]], np.cross(v[t[:, 1]], v[t[:, 2]])).sum() / 6
    return faces if vol >= 0 else [tuple(reversed(f)) for f in faces], abs(vol)


def _snap_to_sources(verts, sampler, reach, max_move):
    """Pull voxel-surface vertices back onto the source surfaces.

    Outside the blend zone the merged surface *is* one of the inputs, so the
    voxel stair-noise there can be removed by projecting onto it. Vertices near
    two or more inputs (inside `reach` of each) are the fillet and stay put.
    The target is the Phong-smoothed point, not the flat facet: snapping onto a
    coarse sweep's facets reproduced them as a visible ripple.
    """
    from mathutils import Vector
    out = np.asarray(verts, np.float64).copy()
    on_source = np.zeros(len(out), bool)  # snapped onto exactly one source (reused by relax)
    for i, co in enumerate(out):
        hits = sampler.query(Vector(co), reach)
        if not hits or (len(hits) > 1 and hits[1][0] < reach):
            continue
        if hits[0][0] <= max_move:
            out[i] = hits[0][3]
            on_source[i] = True
    return out, on_source


def _merge_sources(inputs, detail):
    """World-space meshes of the merge inputs. Sweeps are re-evaluated at `detail` x
    their path resolution and profile detail (then restored): the merged surface is
    snapped onto these, and a coarse sweep's 15 deg facets otherwise come through as
    a ripple. Generators are used as built — their facets (bevels, hole segments)
    are part of the design."""
    out = []
    for o in inputs:
        r = recipe.load(o)
        if detail > 1 and r and r["kind"] == "sweep" and o.type == 'CURVE':
            fine = dict(r["params"], resolution=r["params"]["resolution"] * detail,
                        profile_detail=r["params"].get("profile_detail", 1) * detail)
            _sweep.build_curve(o.data, fine)
            try:
                me = meshutil.evaluated_mesh_world(o)
            finally:
                _sweep.build_curve(o.data, r["params"])
        else:
            me = meshutil.evaluated_mesh_world(o)
        if o.type == 'CURVE':
            # curve fill-caps are smooth-shaded together with the tube: without sharp
            # marks the cap's 90 deg rim blends its normals and every stage rolls it
            me.set_sharp_from_angle(angle=np.radians(_normals.HARD_EDGE_DEG))
        out.append(me)
    return out


def _merge_mesh(inputs, p, stats):
    """Build the merged Mesh. Set stats["measure_crinkle"] = True beforehand to also
    record the shading-normal error before and after normal transfer (costs a
    second pass of nearest-point queries)."""
    t = time.perf_counter()
    world = _merge_sources(inputs, int(p.get("source_detail", 4)))
    stats["t_sources"] = time.perf_counter() - t
    me = None
    try:
        verts, faces = volume.merge_meshes(world, op=p["op"], radius=p["radius"],
                                           voxel=p["voxel"], adaptivity=p["adaptivity"],
                                           bead=p["bead"], stats=stats)
        reach = max(p["radius"], p["bead"]) + 2 * stats["voxel"]
        raw = np.asarray(verts, np.float64).copy()  # voxel positions: never folded
        measure = stats.pop("measure_crinkle", False)
        sampler = None
        if p.get("snap", True) or p.get("normals", True) or measure:
            t = time.perf_counter()
            sampler = _normals.SourceSampler(world)
            stats["t_sampler"] = time.perf_counter() - t
        if p.get("snap", True):
            t = time.perf_counter()
            verts, on_source = _snap_to_sources(verts, sampler, reach, 2 * stats["voxel"])
            stats["snapped"] = int(on_source.sum())
            stats["t_snap"] = time.perf_counter() - t
        faces, vol = _orient_outward(verts, faces)
        stats["volume_mm3"] = vol
        me = bpy.data.meshes.new("fk_merge")
        me.from_pydata(np.asarray(verts).tolist(), [], faces)
        me.validate()
        if p.get("dissolve", 0) > 0:
            # snapped flat regions are exactly planar now, so they collapse to big n-gons
            t = time.perf_counter()
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.dissolve_limit(bm, angle_limit=np.radians(p["dissolve"]),
                                     verts=bm.verts, edges=bm.edges)
            bm.to_mesh(me)
            bm.free()
            stats["t_dissolve"] = time.perf_counter() - t
        stats["faces_out"] = len(me.polygons)

        if (p.get("relax", 2) and p.get("snap", True) and sampler is not None
                and len(me.vertices) == len(on_source)):
            t = time.perf_counter()
            stats["relaxed"] = _features.relax(me, sampler, stats["voxel"], on_source,
                                               iterations=int(p.get("relax", 2)))
            stats["t_relax"] = time.perf_counter() - t
        samples = None
        if sampler is not None:
            t = time.perf_counter()
            samples = _features.sample_faces(me, sampler, reach)
            stats["t_face_samples"] = time.perf_counter() - t
        if p.get("features", True) and p.get("snap", True):
            t = time.perf_counter()
            stats["feature_snapped"] = _features.snap(me, sampler, samples, 2 * stats["voxel"])
            stats["t_features"] = time.perf_counter() - t
        if p.get("snap", True) and len(me.vertices) == len(raw):
            # snapping can fold a face where the voxel surface ran close to a thin
            # feature; those faces go back to their raw voxel positions
            t = time.perf_counter()
            stats["unfolded"] = _features.unfold(me, raw, samples)
            stats["t_unfold"] = time.perf_counter() - t
        if measure:
            stats["flipped"] = _features.flipped_faces(me, samples)
        me.shade_smooth()
        me.set_sharp_from_angle(angle=np.radians(40))

        if sampler is not None:
            vox = stats["voxel"]
            if measure:
                stats["crinkle_before"] = _normals.crinkle(me, sampler, reach, vox)
            if p.get("normals", True):
                # replaces the angle-based sharp marks with ones from the source edges
                t = time.perf_counter()
                stats["normals_set"], stats["sharp_edges"] = _normals.transfer(
                    me, sampler, reach, vox, samples)
                stats["t_normals"] = time.perf_counter() - t
            if measure:
                stats["crinkle_after"] = _normals.crinkle(me, sampler, reach, vox)
    finally:
        for m in world:
            bpy.data.meshes.remove(m)
    return me


def merge(objects, op="smooth_union", radius=2.0, voxel=None, adaptivity=0.05, bead=0.0,
          snap=True, normals=True, features=True, relax=2, source_detail=4, dissolve=0.0,
          keep_inputs=True,
          name="merge",
          collection=None, stats=None):
    """Fuse objects into one watertight mesh. Inputs are hidden, not deleted (keep_inputs),
    so the merge recipe can be rebuilt after they are edited. `snap` projects vertices
    outside the blend zone back onto the exact source surfaces; `normals` takes their
    shading normals from the sources too (removes the voxel crinkle on curves).

    Poly count: `adaptivity` (OpenVDB, C++) is the fast reducer — measured on the
    prototype at 0.2 mm voxels: 0 -> 205k faces, 0.05 -> 27k, 0.1 -> 23k, 0.2 -> 14k.
    From 0.1 up the adaptive mesher grows teeth on sharp rims (seen only in close-up
    renders; whole-part views hid them), so the default stays at 0.05. `dissolve` (degrees) is an optional
    extra planar pass; it is slow (~80 s on 200k faces), so off by default."""
    if op not in volume.OPS:
        raise ValueError(f"unknown op '{op}'; have {volume.OPS}")
    stats = {} if stats is None else stats
    p = dict(op=op, radius=float(radius), voxel=voxel, adaptivity=float(adaptivity),
             bead=float(bead), snap=bool(snap), normals=bool(normals), features=bool(features),
             relax=int(relax), source_detail=int(source_detail),
             dissolve=float(dissolve))
    me = _merge_mesh(objects, p, stats)
    ob = bpy.data.objects.new(name, me)
    _scene_coll(collection).objects.link(ob)
    recipe.store(ob, recipe.make("merge", op, p, inputs=[o.name for o in objects],
                                 meta={"part_type": "merged", "stats": stats}))
    for o in objects:
        if keep_inputs:
            o.hide_set(True) if o.name in bpy.context.view_layer.objects else None
            o.hide_render = True
        else:
            meshutil.purge([o])
    return ob


def rebuild(ob, stats=None):
    """Re-run a merge from its stored recipe (after its inputs were edited)."""
    r = recipe.load(ob)
    if r is None or r["kind"] != "merge":
        raise ValueError(f"{ob.name} is not a Forge Kit merge")
    missing = [n for n in r["inputs"] if n not in bpy.data.objects]
    if missing:
        raise ValueError(f"merge inputs gone: {missing}")
    stats = {} if stats is None else stats
    me = _merge_mesh([bpy.data.objects[n] for n in r["inputs"]], r["params"], stats)
    meshutil.replace_mesh(ob, me)
    r["meta"]["stats"] = stats
    recipe.store(ob, r)
    return ob


def label(ob, slot=None, segments=None, **stats):
    """Attach game metadata (slot, segment labels, stats) to the object's recipe."""
    r = recipe.load(ob) or recipe.make("manual", "manual", {})
    if slot is not None:
        r["meta"]["slot"] = slot
    if segments is not None:
        r["meta"]["segments"] = dict(segments)
    if stats:
        r["meta"].setdefault("stats", {}).update(stats)
    recipe.store(ob, r)
    return ob


def info(ob):
    return recipe.load(ob)


def generators_available():
    return registry.all_ids()
