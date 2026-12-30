"""
Curve-Based Topology & Constraint Engine for VoxelBash:
- Fuse multi-selected voxels into a clean manifold quad hull (strips internal shared faces)
- Non-destructive Subdivision Surface + Bevel + Per-Axis Edge Crease constraints:
    * 1 Cube  + All Smooth   -> Sphere
    * 1 Cube  + Cap Sharp    -> Cylinder (Z / X / Y)
    * 2 Cubes + Fuse & Smooth -> Capsule
    * Multi-block cluster    -> Sleek rounded sci-fi hull
- Interactive 3D Pen-Tool Corner Handles (drag vertices to spline-deform, RMB to cycle corner sharpness)
"""

import json
import bpy
import bmesh
from bpy_extras import view3d_utils
from mathutils import Vector, Matrix

from .state import STATE
from . import voxel_ops


def _get_or_create_float_attr(mesh, name: str, domain: str):
    attr = mesh.attributes.get(name)
    if attr is None:
        attr = mesh.attributes.new(name=name, type="FLOAT", domain=domain)
    return attr


def fuse_selected_voxels():
    """
    Merge all currently selected vb_voxel blocks into one clean manifold hull,
    welding coincident vertices and removing internal shared faces between touching blocks.
    Returns the fused Blender object (or the single selected object if only 1 is selected).
    """
    objs = voxel_ops.get_selected_voxels()
    if not objs:
        STATE.show_toast("Select 1+ blocks first (Shift+Click)")
        return None
    if len(objs) == 1:
        return objs[0]

    # Compute world centroid for clean local origin
    centroid = sum((o.matrix_world.translation for o in objs), Vector((0, 0, 0))) / len(objs)
    inv_origin = Matrix.Translation(-centroid)

    bm = bmesh.new()
    for o in objs:
        tmp = bmesh.new()
        tmp.from_mesh(o.data)
        bmesh.ops.transform(tmp, matrix=(inv_origin @ o.matrix_world), verts=tmp.verts)
        # Copy into combined bmesh
        vmap = [bm.verts.new(v.co) for v in tmp.verts]
        for f in tmp.faces:
            try:
                bm.faces.new([vmap[v.index] for v in f.verts])
            except ValueError:
                pass
        tmp.free()

    # Remove coincident internal shared faces BEFORE remove_doubles (matching face centers)
    face_groups = {}
    for f in bm.faces:
        c = f.calc_center_median()
        key = (round(c.x, 3), round(c.y, 3), round(c.z, 3))
        face_groups.setdefault(key, []).append(f)

    internal_faces = []
    for key, flist in face_groups.items():
        if len(flist) >= 2:
            internal_faces.extend(flist)
    if internal_faces:
        bmesh.ops.delete(bm, geom=internal_faces, context="FACES_ONLY")

    # Weld touching block corners into one clean manifold quad cage
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.006)
    bm.verts.index_update()

    # Clean up any loose edges/verts left over
    loose_edges = [e for e in bm.edges if len(e.link_faces) == 0]
    if loose_edges:
        bmesh.ops.delete(bm, geom=loose_edges, context="EDGES")
    loose_verts = [v for v in bm.verts if len(v.link_edges) == 0]
    if loose_verts:
        bmesh.ops.delete(bm, geom=loose_verts, context="VERTS")

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    mesh = bpy.data.meshes.new("VB_FusedHull_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    col = voxel_ops._get_or_create_collection(voxel_ops.BLOCK_COLLECTION)
    fused = bpy.data.objects.new("VB_Hull", mesh)
    fused.matrix_world = Matrix.Translation(centroid)
    col.objects.link(fused)

    fused["vb_voxel"] = True
    fused["vb_shape"] = "HULL"
    fused["vb_grid_size"] = float(STATE.grid_size)
    fused["vb_subdiv"] = 0
    fused["vb_bevel"] = 0.0
    fused["vb_z_sharp"] = 0.0
    fused["vb_xy_sharp"] = 0.0
    fused["vb_corner_pin"] = 0.0
    fused["vb_cyl_axis"] = "Z"

    mat = objs[0].data.materials[0] if objs[0].data.materials else voxel_ops._get_default_material()
    fused.data.materials.append(mat)

    # Remove old individual blocks cleanly
    for o in objs:
        m = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if m and m.users == 0:
            bpy.data.meshes.remove(m)

    STATE.selected_names = [fused.name]
    STATE.trigger_pulse(centroid, color=(0.35, 0.95, 1.0))
    STATE.show_toast(f"Fused {len(objs)} blocks into smoothable hull")
    return fused


def get_curve_params(obj):
    """Read stored curve constraint parameters from an object (with clean defaults)."""
    if obj is None:
        return {"subdiv": 0, "bevel": 0.0, "z_sharp": 0.0, "xy_sharp": 0.0, "corner_pin": 0.0, "cyl_axis": "Z", "taper": 0.0}
    return {
        "subdiv": int(obj.get("vb_subdiv", 0)),
        "bevel": float(obj.get("vb_bevel", 0.0)),
        "z_sharp": float(obj.get("vb_z_sharp", 0.0)),
        "xy_sharp": float(obj.get("vb_xy_sharp", 0.0)),
        "corner_pin": float(obj.get("vb_corner_pin", 0.0)),
        "cyl_axis": str(obj.get("vb_cyl_axis", "Z")),
        "taper": float(obj.get("vb_taper", 0.0)),
    }


def apply_curve_constraints(obj, subdiv=None, bevel=None, z_sharp=None, xy_sharp=None, corner_pin=None, cyl_axis=None, taper=None, keep_custom_verts=True):
    """
    Apply non-destructive Subdivision Surface, Bevel, Taper (for tapered pipes/nozzles),
    and Per-Axis Edge/Vertex Crease constraints.
    """
    if obj is None or obj.type != "MESH":
        return

    p = get_curve_params(obj)
    if subdiv is not None:     p["subdiv"] = max(0, min(4, int(subdiv)))
    if bevel is not None:      p["bevel"] = max(0.0, min(0.45, round(float(bevel), 3)))
    if z_sharp is not None:    p["z_sharp"] = max(0.0, min(1.0, round(float(z_sharp), 2)))
    if xy_sharp is not None:   p["xy_sharp"] = max(0.0, min(1.0, round(float(xy_sharp), 2)))
    if corner_pin is not None: p["corner_pin"] = max(0.0, min(1.0, round(float(corner_pin), 2)))
    if cyl_axis is not None:   p["cyl_axis"] = cyl_axis
    if taper is not None:      p["taper"] = max(-1.0, min(1.0, round(float(taper), 2)))

    obj["vb_subdiv"] = p["subdiv"]
    obj["vb_bevel"] = p["bevel"]
    obj["vb_z_sharp"] = p["z_sharp"]
    obj["vb_xy_sharp"] = p["xy_sharp"]
    obj["vb_corner_pin"] = p["corner_pin"]
    obj["vb_cyl_axis"] = p["cyl_axis"]
    obj["vb_taper"] = p["taper"]

    mesh = obj.data
    axis_idx = {"X": 0, "Y": 1, "Z": 2}.get(p["cyl_axis"], 2)

    # 1. Per-axis edge crease constraint (enables Cube -> Sphere, Cylinder, Capsule, Hard Bevel!)
    ec = _get_or_create_float_attr(mesh, "crease_edge", "EDGE")
    edge_vals = []
    verts = mesh.vertices
    for e in mesh.edges:
        v0 = verts[e.vertices[0]].co
        v1 = verts[e.vertices[1]].co
        d = (v1 - v0)
        if d.length > 1e-6:
            d.normalize()
        # Edges running along cyl_axis are longitudinal side edges; perpendicular are cap/ring edges
        if abs(d[axis_idx]) > 0.7:
            edge_vals.append(p["xy_sharp"])
        else:
            edge_vals.append(p["z_sharp"])
    if edge_vals:
        ec.data.foreach_set("value", edge_vals)

    # 2. Vertex corner crease (optional global pin)
    if not keep_custom_verts or corner_pin is not None:
        vc = _get_or_create_float_attr(mesh, "crease_vert", "POINT")
        if len(mesh.vertices) > 0:
            vc.data.foreach_set("value", [p["corner_pin"]] * len(mesh.vertices))

    # 3. Live Bevel modifier
    bev_mod = obj.modifiers.get("VB_Bevel")
    if p["bevel"] > 0.001:
        if bev_mod is None:
            bev_mod = obj.modifiers.new(name="VB_Bevel", type="BEVEL")
        bev_mod.width = p["bevel"]
        bev_mod.segments = 2
        bev_mod.limit_method = "ANGLE"
    elif bev_mod is not None:
        obj.modifiers.remove(bev_mod)

    # 4. Live Subdivision Surface modifier (always after Bevel)
    sub_mod = obj.modifiers.get("VB_Subdiv")
    if p["subdiv"] > 0:
        if sub_mod is None:
            sub_mod = obj.modifiers.new(name="VB_Subdiv", type="SUBSURF")
        sub_mod.subdivision_type = "CATMULL_CLARK"
        sub_mod.levels = p["subdiv"]
        sub_mod.render_levels = p["subdiv"]
        sub_mod.use_creases = True
        # Smooth shading for curved structures
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    else:
        if sub_mod is not None:
            obj.modifiers.remove(sub_mod)
        mesh.polygons.foreach_set("use_smooth", [False] * len(mesh.polygons))

    # 5. Live Taper modifier (for tapered pipes, barrels, thruster nozzles!)
    tap_mod = obj.modifiers.get("VB_Taper")
    if abs(p["taper"]) > 0.005:
        if tap_mod is None:
            tap_mod = obj.modifiers.new(name="VB_Taper", type="SIMPLE_DEFORM")
        tap_mod.deform_method = "TAPER"
        tap_mod.deform_axis = p["cyl_axis"]
        tap_mod.factor = p["taper"]
    elif tap_mod is not None:
        obj.modifiers.remove(tap_mod)

    mesh.update()


def apply_curve_preset(preset: str):
    """Apply a 1-click curve topology preset to the selected block(s), fusing multi-selections first."""
    objs = voxel_ops.get_selected_voxels()
    if not objs:
        STATE.show_toast("Shift+Click 1+ blocks first")
        return

    if preset == "FUSE":
        fuse_selected_voxels()
        voxel_ops.push_undo("VoxelBash Fuse Hull")
        return

    # Auto-fuse if multiple blocks are selected for smooth presets
    target = fuse_selected_voxels() if (len(objs) > 1 and preset != "RESET_BOX") else objs[0]
    if target is None:
        return

    if preset == "SPHERE_CAPSULE":
        apply_curve_constraints(target, subdiv=3, bevel=0.0, z_sharp=0.0, xy_sharp=0.0, corner_pin=0.0, cyl_axis="Z", keep_custom_verts=False)
        STATE.show_toast("Applied Sphere / Capsule Smooth")
    elif preset in ("CYL_Z", "CYL_X", "CYL_Y"):
        ax = preset[-1]
        apply_curve_constraints(target, subdiv=3, bevel=0.0, z_sharp=1.0, xy_sharp=0.0, corner_pin=0.0, cyl_axis=ax, keep_custom_verts=False)
        STATE.show_toast(f"Applied Cylinder-{ax} Constraint")
    elif preset == "HARD_BEVEL":
        apply_curve_constraints(target, subdiv=2, bevel=0.04, z_sharp=0.72, xy_sharp=0.72, corner_pin=0.0, cyl_axis="Z", keep_custom_verts=False)
        STATE.show_toast("Applied Hard-Surface Bevel")
    elif preset == "RESET_BOX":
        for o in voxel_ops.get_selected_voxels():
            apply_curve_constraints(o, subdiv=0, bevel=0.0, z_sharp=0.0, xy_sharp=0.0, corner_pin=0.0, keep_custom_verts=False)
        STATE.show_toast("Reset to Sharp Box")

    voxel_ops.push_undo(f"VoxelBash Curve {preset}")


def adjust_selected_curve_param(param: str, delta: float):
    objs = voxel_ops.get_selected_voxels()
    if not objs:
        return
    for o in objs:
        p = get_curve_params(o)
        if param == "subdiv":
            apply_curve_constraints(o, subdiv=p["subdiv"] + int(delta))
        elif param == "bevel":
            apply_curve_constraints(o, bevel=p["bevel"] + delta)
        elif param == "z_sharp":
            apply_curve_constraints(o, z_sharp=p["z_sharp"] + delta)
        elif param == "xy_sharp":
            apply_curve_constraints(o, xy_sharp=p["xy_sharp"] + delta)
        elif param == "corner_pin":
            apply_curve_constraints(o, corner_pin=p["corner_pin"] + delta, keep_custom_verts=False)
        elif param == "taper":
            apply_curve_constraints(o, taper=p["taper"] + delta)
    voxel_ops.push_undo(f"VoxelBash Adjust {param}")


# --- 3D Pen-Tool Corner Handles ---

def get_pen_handles():
    """
    Return list of (obj_name, vert_index, world_pos, crease_val)
    for all control-cage vertices of the currently selected voxel/hull(s).
    """
    handles = []
    for o in voxel_ops.get_selected_voxels():
        mesh = o.data
        vc = mesh.attributes.get("crease_vert")
        mw = o.matrix_world
        for i, v in enumerate(mesh.vertices):
            cval = vc.data[i].value if (vc and i < len(vc.data)) else 0.0
            handles.append((o.name, i, mw @ v.co, float(cval)))
    return handles


def pick_pen_handle_2d(context, mx: float, my: float, radius_px: float = 16.0):
    """Find the closest 3D Pen-Tool corner handle within `radius_px` of (mx, my)."""
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d:
        return None
    best = None
    best_d = radius_px
    for obj_name, vidx, wpos, cval in get_pen_handles():
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, wpos)
        if p2d is None:
            continue
        d = (Vector((mx, my)) - p2d).length
        if d < best_d:
            best_d = d
            best = (obj_name, vidx, wpos, cval)
    return best


def drag_pen_handle_to_mouse(context, obj_name: str, vidx: int, ref_world: Vector, mx: float, my: float, snap: bool = False):
    """Move a Pen-Tool corner handle smoothly along the view plane at `ref_world`."""
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    obj = bpy.data.objects.get(obj_name)
    if not region or not rv3d or obj is None or vidx >= len(obj.data.vertices):
        return
    new_world = view3d_utils.region_2d_to_location_3d(region, rv3d, (mx, my), ref_world)
    if snap:
        step = STATE.sub_grid_size
        new_world = Vector((
            round(new_world.x / step) * step,
            round(new_world.y / step) * step,
            round(new_world.z / step) * step,
        ))
    local_co = obj.matrix_world.inverted() @ new_world
    obj.data.vertices[vidx].co = local_co
    obj.data.update()


def cycle_pen_handle_crease(obj_name: str, vidx: int):
    """Cycle a single corner handle's sharpness: Smooth (0.0) -> Semi (0.5) -> Sharp (1.0)."""
    obj = bpy.data.objects.get(obj_name)
    if obj is None or vidx >= len(obj.data.vertices):
        return
    mesh = obj.data
    vc = _get_or_create_float_attr(mesh, "crease_vert", "POINT")
    cur = vc.data[vidx].value
    if cur < 0.25:
        nxt, lbl = 0.5, "Semi-Bevel (0.5)"
    elif cur < 0.75:
        nxt, lbl = 1.0, "Sharp Corner (1.0)"
    else:
        nxt, lbl = 0.0, "Smooth Curve (0.0)"
    vc.data[vidx].value = nxt
    # Ensure Subsurf is enabled so the corner constraint is immediately visible
    if int(obj.get("vb_subdiv", 0)) == 0:
        apply_curve_constraints(obj, subdiv=2, keep_custom_verts=True)
    else:
        mesh.update()
    STATE.show_toast(f"Corner Handle -> {lbl}")
    voxel_ops.push_undo("VoxelBash Corner Crease")


# =============================================================================
# Dedicated 3-Axis Multi-Anchor Curve Pen Engine (Re-editable, Wavy, Swoopy Wings)
# - Stores rest vertices & multi-anchor spline arrays right on the object as JSON
#   so ANY edited curve object can be clicked & re-edited anytime!
# - Axis 1 (X): Multi-anchor height curve (Z) across X
# - Axis 2 (Y): Multi-anchor height curve (Z) across Y
# - Axis 3 (ARC): Multi-anchor lateral arc/sweep curve (Y across X) for swoopy wings!
# - Add/Remove interior anchors (2..8) for wavy shapes while boundary pinheads stay locked
# =============================================================================

_CAGE_REST_CACHE = {}  # obj.name -> {"verts": [Vector, ...], "bbox": (min_v, max_v)}


def _save_curve_data(obj, data: dict):
    obj["vb_curve_data"] = json.dumps(data)


def _load_curve_data(obj) -> dict:
    raw = obj.get("vb_curve_data")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return {
        "x": [0.0, 0.0],
        "y": [0.0, 0.0],
        "arc": [0.0, 0.0],
        "lock_edges": True,
        "prolif_down": True,
        "arc_free_tip": False,  # False = Arch (both ends pinned), True = Wing Sweep (tip swings free)
    }


def _store_rest_verts_on_obj(obj, rest_verts, min_v, max_v):
    obj["vb_rest_verts"] = json.dumps([[round(v.x, 5), round(v.y, 5), round(v.z, 5)] for v in rest_verts])
    obj["vb_rest_bbox"] = json.dumps([
        [round(min_v.x, 5), round(min_v.y, 5), round(min_v.z, 5)],
        [round(max_v.x, 5), round(max_v.y, 5), round(max_v.z, 5)],
    ])
    _CAGE_REST_CACHE[obj.name] = {"verts": rest_verts, "bbox": (min_v, max_v)}


def _ensure_cage_cache(obj):
    if obj.name in _CAGE_REST_CACHE:
        return _CAGE_REST_CACHE[obj.name]
    if obj.get("vb_rest_verts") and obj.get("vb_rest_bbox"):
        try:
            rv = [Vector(p) for p in json.loads(obj["vb_rest_verts"])]
            bb = json.loads(obj["vb_rest_bbox"])
            _CAGE_REST_CACHE[obj.name] = {"verts": rv, "bbox": (Vector(bb[0]), Vector(bb[1]))}
            return _CAGE_REST_CACHE[obj.name]
        except Exception:
            pass
    rest_verts = [v.co.copy() for v in obj.data.vertices]
    min_v = Vector((min(v.x for v in rest_verts), min(v.y for v in rest_verts), min(v.z for v in rest_verts)))
    max_v = Vector((max(v.x for v in rest_verts), max(v.y for v in rest_verts), max(v.z for v in rest_verts)))
    _store_rest_verts_on_obj(obj, rest_verts, min_v, max_v)
    return _CAGE_REST_CACHE[obj.name]


def _eval_catmull_rom(t: float, interior_vals, lock_end: bool = True) -> float:
    """
    Smooth C1 Catmull-Rom spline passing directly through every interior anchor point.
    - Start pinhead at t=0 is ALWAYS locked at 0.0.
    - End pinhead at t=1 is locked at 0.0 when lock_end=True (stationary voxel boundary),
      or free-sweeping when lock_end=False (swoopy wingtip!).
    """
    if not interior_vals:
        return 0.0
    pts = [0.0] + [float(v) for v in interior_vals]
    if lock_end:
        pts.append(0.0)
    m = len(pts)
    if m < 2:
        return 0.0

    t = max(0.0, min(1.0, t))
    scaled = t * (m - 1)
    seg = min(m - 2, int(scaled))
    u = scaled - seg

    p0 = pts[max(0, seg - 1)]
    p1 = pts[seg]
    p2 = pts[seg + 1]
    p3 = pts[min(m - 1, seg + 2)]

    u2 = u * u
    u3 = u2 * u
    return 0.5 * (
        (2.0 * p1)
        + (-p0 + p2) * u
        + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
        + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3
    )


def select_or_init_curve_object(target_obj=None):
    """
    Re-select an already-edited curve object to continue editing it,
    OR fuse the current multi-selection (or single clicked block) into a new
    re-editable 3-axis multi-anchor curve object!
    """
    if target_obj is not None and target_obj.get("vb_cage_ready"):
        # Re-open existing curve object with all its saved anchors intact!
        _ensure_cage_cache(target_obj)
        STATE.selected_names = [target_obj.name]
        STATE.cage_active = True
        STATE.cage_obj_name = target_obj.name
        STATE.pen_handles_active = False
        data = _load_curve_data(target_obj)
        STATE.show_toast(f"Re-opened Curve ({len(data['x'])}X / {len(data['y'])}Y / {len(data['arc'])}Arc anchors)")
        return target_obj

    if target_obj is not None:
        if target_obj.name not in STATE.selected_names:
            STATE.selected_names = [target_obj.name]

    objs = voxel_ops.get_selected_voxels()
    if not objs:
        STATE.show_toast("Click any Curve object or select blocks to sculpt")
        return None

    # If the single selected object is already a curve object, just re-open it!
    if len(objs) == 1 and objs[0].get("vb_cage_ready"):
        return select_or_init_curve_object(objs[0])

    target = fuse_selected_voxels() if len(objs) > 1 else objs[0]
    if target is None:
        return None

    mesh = target.data
    if not target.get("vb_cage_ready"):
        bm = bmesh.new()
        bm.from_mesh(mesh)
        cuts = max(3, STATE.grid_divisor * 2)  # Smooth poly-modeling density for wavy & swoopy shapes
        bmesh.ops.subdivide_edges(bm, edges=bm.edges, cuts=cuts, use_grid_fill=True)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.update()
        target["vb_cage_ready"] = True

    rest_verts = [v.co.copy() for v in mesh.vertices]
    min_v = Vector((min(v.x for v in rest_verts), min(v.y for v in rest_verts), min(v.z for v in rest_verts)))
    max_v = Vector((max(v.x for v in rest_verts), max(v.y for v in rest_verts), max(v.z for v in rest_verts)))
    _store_rest_verts_on_obj(target, rest_verts, min_v, max_v)

    if not target.get("vb_curve_data"):
        _save_curve_data(target, _load_curve_data(target))

    STATE.selected_names = [target.name]
    STATE.cage_active = True
    STATE.cage_obj_name = target.name
    STATE.pen_handles_active = False
    STATE.show_toast("Curve Tool Active — Drag anchors · [+ Anchor] for waves · [ARC] for swoopy wings!")
    voxel_ops.push_undo("VoxelBash Init Curve")
    return target


# Keep backwards-compatible alias
init_curve_cage = select_or_init_curve_object


def apply_curve_cage_deform(obj):
    """
    Recompute all vertex positions of `obj` from its persistent rest vertices using:
    - Axis 1 (X): Z height curve across u
    - Axis 2 (Y): Z height curve across v
    - Axis 3 (ARC): Lateral Y arc/sweep curvature across u (swoopy wings!)
    Boundary pinheads stay strictly stationary on exact voxel edges!
    """
    if obj is None or obj.type != "MESH":
        return
    cache = _ensure_cage_cache(obj)
    rest_verts = cache["verts"]
    min_v, max_v = cache["bbox"]
    lx = max(1e-5, max_v.x - min_v.x)
    ly = max(1e-5, max_v.y - min_v.y)
    lz = max(1e-5, max_v.z - min_v.z)

    data = _load_curve_data(obj)
    x_vals = data.get("x", [0.0, 0.0])
    y_vals = data.get("y", [0.0, 0.0])
    arc_vals = data.get("arc", [0.0, 0.0])
    lock_edges = bool(data.get("lock_edges", True))
    prolif_down = bool(data.get("prolif_down", True))
    arc_free_tip = bool(data.get("arc_free_tip", False))

    mesh = obj.data
    if len(mesh.vertices) != len(rest_verts):
        return

    for i, rv in enumerate(rest_verts):
        u = max(0.0, min(1.0, (rv.x - min_v.x) / lx))
        v = max(0.0, min(1.0, (rv.y - min_v.y) / ly))
        w = max(0.0, min(1.0, (rv.z - min_v.z) / lz))

        bx = _eval_catmull_rom(u, x_vals, lock_end=True)
        by = _eval_catmull_rom(v, y_vals, lock_end=True)
        barc = _eval_catmull_rom(u, arc_vals, lock_end=(not arc_free_tip))

        if lock_edges:
            env_v = 4.0 * v * (1.0 - v)
            env_u = 4.0 * u * (1.0 - u)
            dz = bx * env_v + by * env_u
        else:
            dz = bx + by

        z_scale = w if prolif_down else 1.0
        # 3rd-axis lateral arc/sweep bends the shape along Y as a function of X (swoopy wing!)
        dy = barc
        mesh.vertices[i].co = Vector((rv.x, rv.y + dy, rv.z + dz * z_scale))

    mesh.update()


def add_or_remove_anchor(obj, axis: str, delta: int):
    """Add (+1) or remove (-1) interior anchor points on the active axis (1..8 anchors) for wavy shapes!"""
    if obj is None:
        return
    data = _load_curve_data(obj)
    key = axis.lower()
    vals = list(data.get(key, [0.0, 0.0]))
    lock_end = not (key == "arc" and data.get("arc_free_tip", False))

    new_count = max(1, min(8, len(vals) + delta))
    if new_count == len(vals):
        return

    # Resample existing curve smoothly so adding/removing anchors preserves the current shape!
    new_vals = []
    denom = float(new_count + 1) if lock_end else float(new_count)
    for i in range(1, new_count + 1):
        t = i / denom
        new_vals.append(round(_eval_catmull_rom(t, vals, lock_end=lock_end), 3))

    data[key] = new_vals
    _save_curve_data(obj, data)
    apply_curve_cage_deform(obj)
    STATE.show_toast(f"{axis} Curve Anchors: {new_count}")
    voxel_ops.push_undo(f"VoxelBash {axis} Anchors {new_count}")


def get_curve_cage_visuals(obj):
    """
    Return world-space geometry for rendering all 3 curve ribbons + multi-anchor handles:
    - pinheads: stationary boundary anchors (Gold)
    - anchors: list of (axis_str, idx, world_pos)
    - curve_x, curve_y, curve_arc: sampled 3D curve ribbons
    """
    if obj is None or obj.type != "MESH":
        return None
    cache = _ensure_cage_cache(obj)
    min_v, max_v = cache["bbox"]
    mw = obj.matrix_world

    cx = 0.5 * (min_v.x + max_v.x)
    cy = 0.5 * (min_v.y + max_v.y)
    top_z = max_v.z + 0.04
    mid_z = 0.5 * (min_v.z + max_v.z)
    lx = max_v.x - min_v.x
    ly = max_v.y - min_v.y

    data = _load_curve_data(obj)
    x_vals = data.get("x", [0.0, 0.0])
    y_vals = data.get("y", [0.0, 0.0])
    arc_vals = data.get("arc", [0.0, 0.0])
    arc_free_tip = bool(data.get("arc_free_tip", False))

    # Stationary boundary pinheads on exact voxel edges
    pinheads = [
        mw @ Vector((min_v.x, cy, top_z)),
        mw @ Vector((max_v.x, cy, top_z)),
        mw @ Vector((cx, min_v.y, top_z)),
        mw @ Vector((cx, max_v.y, top_z)),
    ]

    anchors = []
    # X-axis anchors (vertical Z control)
    nx = len(x_vals)
    for i, val in enumerate(x_vals):
        t = (i + 1) / float(nx + 1)
        wpos = mw @ Vector((min_v.x + lx * t, cy, top_z + val))
        anchors.append(("X", i, wpos))

    # Y-axis anchors (vertical Z control)
    ny = len(y_vals)
    for i, val in enumerate(y_vals):
        t = (i + 1) / float(ny + 1)
        wpos = mw @ Vector((cx, min_v.y + ly * t, top_z + val))
        anchors.append(("Y", i, wpos))

    # 3rd-Axis ARC anchors (lateral Y sweep along X at mid_z!)
    na = len(arc_vals)
    adenom = float(na) if arc_free_tip else float(na + 1)
    for i, val in enumerate(arc_vals):
        t = (i + 1) / adenom
        wpos = mw @ Vector((min_v.x + lx * t, cy + val, mid_z))
        anchors.append(("ARC", i, wpos))

    # Sample smooth 3D ribbons for all 3 axes
    segs = 32
    curve_x, curve_y, curve_arc = [], [], []
    for i in range(segs + 1):
        t = i / segs
        zx = _eval_catmull_rom(t, x_vals, lock_end=True)
        zy = _eval_catmull_rom(t, y_vals, lock_end=True)
        ya = _eval_catmull_rom(t, arc_vals, lock_end=(not arc_free_tip))
        curve_x.append(mw @ Vector((min_v.x + lx * t, cy, top_z + zx)))
        curve_y.append(mw @ Vector((cx, min_v.y + ly * t, top_z + zy)))
        curve_arc.append(mw @ Vector((min_v.x + lx * t, cy + ya, mid_z)))

    return {
        "pinheads": pinheads,
        "anchors": anchors,
        "curve_x": curve_x,
        "curve_y": curve_y,
        "curve_arc": curve_arc,
    }


def pick_curve_cage_handle_2d(context, obj, mx: float, my: float, radius_px: float = 18.0):
    vis = get_curve_cage_visuals(obj)
    if not vis:
        return None
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d:
        return None
    # Prioritize anchors on STATE.cage_edit_axis, then allow clicking any visible anchor!
    best = None
    best_score = radius_px
    for axis_str, idx, wpos in vis["anchors"]:
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, wpos)
        if p2d is None:
            continue
        d = (Vector((mx, my)) - p2d).length
        # Slight priority bonus for active axis
        score = d * (0.75 if axis_str == STATE.cage_edit_axis else 1.0)
        if d < radius_px and score < best_score:
            best_score = score
            best = (axis_str, idx, wpos)
    return best


def drag_curve_cage_handle(obj, axis_str: str, anchor_idx: int, start_val: float, delta_px_x: float, delta_px_y: float):
    """Drag an anchor point on X (Z-height), Y (Z-height), or ARC (lateral Y sweep)."""
    data = _load_curve_data(obj)
    key = axis_str.lower()
    vals = list(data.get(key, [0.0, 0.0]))
    if anchor_idx < 0 or anchor_idx >= len(vals):
        return
    # ARC responds smoothly to horizontal/vertical screen drag; X/Y respond to vertical drag
    delta = (delta_px_x * 0.7 + delta_px_y * 0.7) if axis_str == "ARC" else delta_px_y
    vals[anchor_idx] = max(-6.0, min(6.0, round(start_val + delta * 0.016 * STATE.grid_size, 3)))
    data[key] = vals
    _save_curve_data(obj, data)
    apply_curve_cage_deform(obj)


def toggle_cage_option(obj, opt: str):
    if obj is None:
        return
    data = _load_curve_data(obj)
    if opt == "LOCK_EDGES":
        data["lock_edges"] = not data.get("lock_edges", True)
        STATE.show_toast("Boundary Pins: ALL EDGES LOCKED" if data["lock_edges"] else "Boundary Pins: CORNERS ONLY")
    elif opt == "PROLIF":
        data["prolif_down"] = not data.get("prolif_down", True)
        STATE.show_toast("Blend: TOP -> DOWN" if data["prolif_down"] else "Blend: FULL VOLUME")
    elif opt == "ARC_TIP":
        data["arc_free_tip"] = not data.get("arc_free_tip", False)
        STATE.show_toast("Arc Tip: SWOOPING WINGTIP" if data["arc_free_tip"] else "Arc Tip: PINNED ARCH")
    elif opt == "RESET":
        data["x"] = [0.0] * len(data.get("x", [0.0, 0.0]))
        data["y"] = [0.0] * len(data.get("y", [0.0, 0.0]))
        data["arc"] = [0.0] * len(data.get("arc", [0.0, 0.0]))
        STATE.show_toast("All 3 curve axes reset flat")
    _save_curve_data(obj, data)
    apply_curve_cage_deform(obj)
    voxel_ops.push_undo(f"VoxelBash Curve {opt}")


# =============================================================================
# Selective Per-Edge Rounding ([EDGE ROUND] inside CURVE Tool)
# - Fuses selected blocks (e.g. 3 cubes) and dissolves flat interior seams so
#   each outer boundary edge is a single clean continuous edge
# - Places glowing handles directly ON the outer edges (not in the middle!)
# - Dragging any outer edge handle rounds ONLY that edge (0% -> 100% quarter-circle)
#   while keeping front, back, bottom, and all other edges razor-flat 90°!
# =============================================================================

def init_edge_round_object(target_obj=None):
    """Prepare a single block or multi-selected cluster for selective per-edge rounding."""
    if target_obj is not None and target_obj.get("vb_edge_round_ready"):
        STATE.selected_names = [target_obj.name]
        STATE.cage_active = True
        STATE.cage_obj_name = target_obj.name
        STATE.cage_edit_axis = "EDGE"
        STATE.show_toast("EDGE ROUND — Drag any outer edge handle to round just that edge!")
        return target_obj

    if target_obj is not None and target_obj.name not in STATE.selected_names:
        STATE.selected_names = [target_obj.name]

    objs = voxel_ops.get_selected_voxels()
    if not objs:
        STATE.show_toast("Select 1+ blocks (or click a block) to round edges")
        return None

    if len(objs) == 1 and objs[0].get("vb_edge_round_ready"):
        return init_edge_round_object(objs[0])

    target = fuse_selected_voxels() if len(objs) > 1 else objs[0]
    if target is None:
        return None

    # Dissolve flat coplanar interior seams so a 3-cube row has ONE clean continuous outer edge!
    mesh = target.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.dissolve_limit(bm, angle_limit=0.02, use_dissolve_boundaries=False, verts=bm.verts, edges=bm.edges)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()

    bw = _get_or_create_float_attr(mesh, "bevel_weight_edge", "EDGE")
    if len(mesh.edges) > 0:
        bw.data.foreach_set("value", [0.0] * len(mesh.edges))

    mod = target.modifiers.get("VB_EdgeRound")
    if mod is None:
        mod = target.modifiers.new(name="VB_EdgeRound", type="BEVEL")
    mod.limit_method = "WEIGHT"
    mod.affect = "EDGES"
    mod.segments = 8
    mod.use_clamp_overlap = True
    # Max bevel radius = 48% of shortest bounding dimension so weight=1.0 is a clean quarter-circle!
    dims = target.dimensions
    min_dim = max(0.1, min(d for d in (dims.x, dims.y, dims.z) if d > 0.01))
    mod.width = round(min_dim * 0.48, 4)

    target["vb_edge_round_ready"] = True
    mesh.update()

    STATE.selected_names = [target.name]
    STATE.cage_active = True
    STATE.cage_obj_name = target.name
    STATE.cage_edit_axis = "EDGE"
    STATE.show_toast("EDGE ROUND — Drag any red outer edge handle to round just that edge!")
    voxel_ops.push_undo("VoxelBash Init Edge Round")
    return target


def get_edge_round_handles(obj):
    """Return list of (edge_idx, midpoint_world, p0_world, p1_world, weight) for every outer edge."""
    if obj is None or obj.type != "MESH":
        return []
    mesh = obj.data
    mw = obj.matrix_world
    bw = mesh.attributes.get("bevel_weight_edge")
    out = []
    for i, e in enumerate(mesh.edges):
        p0 = mw @ mesh.vertices[e.vertices[0]].co
        p1 = mw @ mesh.vertices[e.vertices[1]].co
        mid = (p0 + p1) * 0.5
        w = float(bw.data[i].value) if (bw and i < len(bw.data)) else 0.0
        out.append((i, mid, p0, p1, w))
    return out


def pick_edge_round_handle_2d(context, obj, mx: float, my: float, radius_px: float = 9.0):
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d:
        return None
    best = None
    best_d = radius_px
    for eidx, mid, _p0, _p1, w in get_edge_round_handles(obj):
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, mid)
        if p2d is None:
            continue
        d = (Vector((mx, my)) - p2d).length
        if d < best_d:
            best_d = d
            best = (eidx, mid, w)
    return best


def get_edge_round_settings(obj):
    if obj is None:
        return {"segments": 8, "profile": 0.5}
    mod = obj.modifiers.get("VB_EdgeRound")
    if mod is not None:
        return {"segments": int(mod.segments), "profile": round(float(mod.profile), 2)}
    return {"segments": 8, "profile": 0.5}


def adjust_edge_round_setting(obj, param: str, delta: float):
    """Live ReBevel control for Segments (1..16) and Profile (0.10..0.90)."""
    if obj is None:
        return
    mod = obj.modifiers.get("VB_EdgeRound")
    if mod is None:
        return
    if param == "segments":
        mod.segments = max(1, min(16, int(mod.segments) + int(delta)))
        lbl = "Chamfer (1)" if mod.segments == 1 else f"{mod.segments} segs"
        STATE.show_toast(f"Bevel Segments: {lbl}")
    elif param == "profile":
        mod.profile = max(0.10, min(0.90, round(float(mod.profile) + delta, 2)))
        kind = "Concave Scoop" if mod.profile < 0.35 else ("Round Arc" if mod.profile < 0.65 else "Sci-Fi Squircle")
        STATE.show_toast(f"Bevel Profile: {mod.profile:.2f} ({kind})")
    obj.data.update()
    voxel_ops.push_undo(f"VoxelBash Bevel {param}")


def set_edge_round_weight(obj, edge_idx: int, new_weight: float, also_selected: bool = True):
    """
    Set bevel_weight_edge [0.0..1.0] on `edge_idx` (and all Shift-selected edges together,
    e.g., all 3 edges meeting at a corner for a smooth 3-axis rounded corner!).
    """
    if obj is None or obj.type != "MESH":
        return
    mesh = obj.data
    if edge_idx < 0 or edge_idx >= len(mesh.edges):
        return
    bw = _get_or_create_float_attr(mesh, "bevel_weight_edge", "EDGE")
    w = max(0.0, min(1.0, round(float(new_weight), 3)))

    targets = set(STATE.edge_selected_indices) if (also_selected and edge_idx in STATE.edge_selected_indices) else {edge_idx}
    for e_i in targets:
        if 0 <= e_i < len(mesh.edges):
            bw.data[e_i].value = w

    mod = obj.modifiers.get("VB_EdgeRound")
    if mod is not None:
        mod.harden_normals = False
    any_rounded = any(bw.data[i].value > 0.01 for i in range(len(mesh.edges)))
    mesh.polygons.foreach_set("use_smooth", [any_rounded] * len(mesh.polygons))
    mesh.update()
    if len(targets) > 1:
        STATE.show_toast(f"{len(targets)} Edges Roundness: {int(w * 100)}%")
    else:
        STATE.show_toast(f"Edge #{edge_idx + 1} Roundness: {int(w * 100)}%")


def unbevel_edge(obj, edge_idx: int):
    """Right-click instant Un-Bevel back to 0% razor-flat 90°."""
    set_edge_round_weight(obj, edge_idx, 0.0, also_selected=False)
    STATE.edge_selected_indices.discard(edge_idx)
    STATE.show_toast(f"Edge #{edge_idx + 1} Un-Beveled (90° flat)")
    voxel_ops.push_undo("VoxelBash Un-Bevel Edge")
