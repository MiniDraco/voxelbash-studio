"""Small helpers for building meshes headlessly (no bpy.ops, no context)."""
import bpy
import bmesh
from mathutils import Matrix, Vector

TEMP_COLL = "ForgeKit_temp"


def temp_collection():
    coll = bpy.data.collections.get(TEMP_COLL)
    if coll is None:
        coll = bpy.data.collections.new(TEMP_COLL)
        bpy.context.scene.collection.children.link(coll)
    # Never hide_viewport here: a viewport-disabled collection drops out of the
    # depsgraph and Boolean modifiers silently ignore its objects as operands.
    # Temps live only for the duration of one build and are purged after.
    coll.hide_render = True
    return coll


def tidy():
    """Remove the scratch collection once nothing is left in it (it shows in the outliner)."""
    coll = bpy.data.collections.get(TEMP_COLL)
    if coll is not None and not coll.objects and not coll.children:
        bpy.data.collections.remove(coll)


def bm_to_object(bm, name, coll):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


def rounded_box(name, lo, hi, bevel, coll, segments=3):
    """Axis-aligned box from lo to hi with every edge bevelled by `bevel`."""
    lo, hi = Vector(lo), Vector(hi)
    size, center = hi - lo, (lo + hi) / 2
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.transform(bm, verts=bm.verts,
                        matrix=Matrix.Translation(center) @ Matrix.Diagonal((*size, 1)))
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=bm.verts[:] + bm.edges[:], offset=bevel,
                        segments=segments, profile=0.5, affect='EDGES', clamp_overlap=True)
    return bm_to_object(bm, name, coll)


def cylinder(name, center, axis, radius, depth, coll, segments=32):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments,
                          radius1=radius, radius2=radius, depth=depth)
    rot = Vector((0, 0, 1)).rotation_difference(Vector(axis)).to_matrix().to_4x4()
    bmesh.ops.transform(bm, verts=bm.verts, matrix=Matrix.Translation(center) @ rot)
    return bm_to_object(bm, name, coll)


def boolean_chain(base, ops):
    """Apply booleans [(operation, operand_obj), ...] to `base`; return a new Mesh."""
    for i, (op, operand) in enumerate(ops):
        mod = base.modifiers.new(f"fk_bool_{i}", 'BOOLEAN')
        mod.operation, mod.object, mod.solver = op, operand, 'EXACT'
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = bpy.data.meshes.new_from_object(base.evaluated_get(dg))
    return weld(me)


def weld(me, dist=1e-4):
    """Merge coincident vertices in place. The exact Boolean leaves duplicated seam
    verts and curve fill-caps are not joined to the tube; both read as open edges."""
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
    bm.to_mesh(me)
    bm.free()
    return me


def evaluated_mesh_world(obj):
    """Evaluated geometry of any object (mesh, curve...) as a new welded Mesh in world space."""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = bpy.data.meshes.new_from_object(obj.evaluated_get(dg))
    me.transform(obj.matrix_world)
    return weld(me)


def purge(objs):
    for ob in objs:
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data is not None and data.users == 0:
            if isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)
            elif isinstance(data, bpy.types.Curve):
                bpy.data.curves.remove(data)


def replace_mesh(obj, new_me):
    old = obj.data
    obj.data = new_me
    if old is not None and old.users == 0 and isinstance(old, bpy.types.Mesh):
        bpy.data.meshes.remove(old)



def weighted_normals(me, sharp_deg=35.0):
    """Smooth-shade `me`, mark edges sharper than `sharp_deg`, then bake face-area
    weighted custom normals (Blender's Weighted Normal modifier). Big flat faces
    dominate their vertices, so a plate stays flat right up to a soft bevel instead
    of tilting toward it across its long Boolean-output triangles. Returns a new Mesh."""
    import math
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(sharp_deg))
    ob = bpy.data.objects.new("fk_wn", me)
    temp_collection().objects.link(ob)
    try:
        mod = ob.modifiers.new("wn", 'WEIGHTED_NORMAL')
        mod.mode, mod.keep_sharp, mod.weight = 'FACE_AREA', True, 100
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        out = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    finally:
        bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)
    return out
