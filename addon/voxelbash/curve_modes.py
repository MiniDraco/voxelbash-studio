"""
3 Radically Different Curve Sculpting Tools for VoxelBash (all supporting:
- Independent control over ALL 6 sides of a cube / fused hull
- Adding anchors wherever you click
- Toggleable sub-grid Snap (STATE.curve_snap)
- Persistent re-editing on the Blender object):

  V1: PIN_PULL  — Click anywhere on any of the 6 faces to drop a radial pushpin & drag it in 3D.
  V2: EDGE_BEND — 3D Illustrator Curvature Tool: click anywhere along any of the 12 outer edges
                  to drop bend anchors and curve each edge & side independently.
  V3: CAGE_FFD  — True 3D Free-Form Deformation (FFD) Lattice (2x2x2 / 3x3x3 / 4x4x4) wrapping
                  all 6 sides with direct 3D control points.
"""

import json
import math
import bpy
import bmesh
from bpy_extras import view3d_utils
from mathutils import Vector, Matrix

from .state import STATE
from . import voxel_ops, curve_ops


def _snap_vec(v: Vector) -> Vector:
    if not STATE.curve_snap:
        return v
    step = STATE.sub_grid_size
    return Vector((
        round(v.x / step) * step,
        round(v.y / step) * step,
        round(v.z / step) * step,
    ))


def ensure_sculptable_hull(target_obj=None):
    """
    Re-open an existing sculptable curve hull OR fuse + subdivide the current selection
    so it has smooth poly-modeling density across all 6 faces, with rest verts persisted.
    """
    if target_obj is not None and target_obj.get("vb_cage_ready"):
        curve_ops._ensure_cage_cache(target_obj)
        STATE.selected_names = [target_obj.name]
        STATE.cage_active = True
        STATE.cage_obj_name = target_obj.name
        return target_obj

    if target_obj is not None and target_obj.name not in STATE.selected_names:
        STATE.selected_names = [target_obj.name]

    objs = voxel_ops.get_selected_voxels()
    if not objs:
        STATE.show_toast("Click a block or Shift+Select blocks first")
        return None

    if len(objs) == 1 and objs[0].get("vb_cage_ready"):
        return ensure_sculptable_hull(objs[0])

    target = curve_ops.fuse_selected_voxels() if len(objs) > 1 else objs[0]
    if target is None:
        return None

    mesh = target.data
    if not target.get("vb_cage_ready"):
        bm = bmesh.new()
        bm.from_mesh(mesh)
        cuts = max(3, STATE.grid_divisor * 2)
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
    curve_ops._store_rest_verts_on_obj(target, rest_verts, min_v, max_v)

    STATE.selected_names = [target.name]
    STATE.cage_active = True
    STATE.cage_obj_name = target.name
    return target


# =============================================================================
# V1: PIN-PULL — Click anywhere on any of the 6 faces to drop a Pushpin & pull!
# =============================================================================

def _load_v1_pins(obj):
    raw = obj.get("vb_v1_pins")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return []  # list of {"rest": [x,y,z], "delta": [dx,dy,dz], "radius": float}


def _save_v1_pins(obj, pins):
    obj["vb_v1_pins"] = json.dumps(pins)


def v1_apply(obj):
    if obj is None or obj.type != "MESH":
        return
    cache = curve_ops._ensure_cage_cache(obj)
    rest = cache["verts"]
    pins = _load_v1_pins(obj)
    mesh = obj.data
    if len(mesh.vertices) != len(rest):
        return

    if not pins:
        for i, rv in enumerate(rest):
            mesh.vertices[i].co = rv.copy()
        mesh.update()
        return

    parsed = [(Vector(p["rest"]), Vector(p["delta"]), max(0.15, float(p.get("radius", STATE.v1_pin_radius)))) for p in pins]
    for i, rv in enumerate(rest):
        disp = Vector((0.0, 0.0, 0.0))
        for p_rest, p_delta, rad in parsed:
            d = (rv - p_rest).length
            if d < rad * 2.2:
                # Smooth C2 Gaussian-like falloff
                w = math.exp(-((d / rad) ** 2) * 2.2)
                disp += p_delta * w
        mesh.vertices[i].co = rv + disp
    mesh.update()


def v1_add_pin_at_world(obj, world_hit: Vector):
    local_p = obj.matrix_world.inverted() @ world_hit
    pins = _load_v1_pins(obj)
    pins.append({
        "rest": [round(local_p.x, 4), round(local_p.y, 4), round(local_p.z, 4)],
        "delta": [0.0, 0.0, 0.0],
        "radius": round(float(STATE.v1_pin_radius), 3),
    })
    _save_v1_pins(obj, pins)
    idx = len(pins) - 1
    STATE.show_toast(f"Dropped Pin #{idx + 1} — drag to pull! ([ / ] radius)")
    voxel_ops.push_undo("VoxelBash Add Pin")
    return idx


def v1_drag_pin(context, obj, pin_idx: int, ref_world: Vector, mx: float, my: float):
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d or obj is None:
        return
    pins = _load_v1_pins(obj)
    if pin_idx < 0 or pin_idx >= len(pins):
        return
    new_world = view3d_utils.region_2d_to_location_3d(region, rv3d, (mx, my), ref_world)
    new_world = _snap_vec(new_world)
    new_local = obj.matrix_world.inverted() @ new_world
    rest_p = Vector(pins[pin_idx]["rest"])
    delta = new_local - rest_p
    pins[pin_idx]["delta"] = [round(delta.x, 4), round(delta.y, 4), round(delta.z, 4)]
    pins[pin_idx]["radius"] = round(float(STATE.v1_pin_radius), 3)
    _save_v1_pins(obj, pins)
    v1_apply(obj)


def v1_delete_pin(obj, pin_idx: int):
    pins = _load_v1_pins(obj)
    if 0 <= pin_idx < len(pins):
        pins.pop(pin_idx)
        _save_v1_pins(obj, pins)
        v1_apply(obj)
        STATE.show_toast("Pin removed")
        voxel_ops.push_undo("VoxelBash Delete Pin")


def v1_get_handles_world(obj):
    if obj is None:
        return []
    mw = obj.matrix_world
    out = []
    for i, p in enumerate(_load_v1_pins(obj)):
        r = Vector(p["rest"])
        d = Vector(p["delta"])
        out.append((i, mw @ r, mw @ (r + d), float(p.get("radius", STATE.v1_pin_radius))))
    return out


def v1_pick_pin_2d(context, obj, mx: float, my: float, radius_px: float = 16.0):
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d:
        return None
    best, best_d = None, radius_px
    for idx, _rest_w, cur_w, _rad in v1_get_handles_world(obj):
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, cur_w)
        if p2d is not None:
            d = (Vector((mx, my)) - p2d).length
            if d < best_d:
                best_d = d
                best = (idx, cur_w)
    return best


# =============================================================================
# V2: EDGE-BEND — 3D Illustrator Curvature Tool on all 12 outer edges!
# Click anywhere along any of the 12 bounding edges to drop an anchor & bend it!
# =============================================================================

# The 12 bounding-box edges as pairs of corner indices (cx, cy, cz) in {0, 1}^3
_BBOX_EDGES = [
    # 4 Bottom edges
    ((0,0,0), (1,0,0)), ((1,0,0), (1,1,0)), ((1,1,0), (0,1,0)), ((0,1,0), (0,0,0)),
    # 4 Top edges
    ((0,0,1), (1,0,1)), ((1,0,1), (1,1,1)), ((1,1,1), (0,1,1)), ((0,1,1), (0,0,1)),
    # 4 Vertical corner edges
    ((0,0,0), (0,0,1)), ((1,0,0), (1,0,1)), ((1,1,0), (1,1,1)), ((0,1,0), (0,1,1)),
]


def _bbox_edge_endpoints_local(obj, edge_id: int):
    cache = curve_ops._ensure_cage_cache(obj)
    mn, mx = cache["bbox"]
    c0, c1 = _BBOX_EDGES[edge_id]
    p0 = Vector((mx.x if c0[0] else mn.x, mx.y if c0[1] else mn.y, mx.z if c0[2] else mn.z))
    p1 = Vector((mx.x if c1[0] else mn.x, mx.y if c1[1] else mn.y, mx.z if c1[2] else mn.z))
    return p0, p1


def _load_v2_anchors(obj):
    raw = obj.get("vb_v2_edges")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return []  # list of {"edge_id": int, "t": float, "delta": [dx,dy,dz]}


def _save_v2_anchors(obj, anchors):
    obj["vb_v2_edges"] = json.dumps(anchors)


def v2_apply(obj):
    """Deform vertices smoothly based on edge-bend anchors; untouched edges stay razor-straight!"""
    if obj is None or obj.type != "MESH":
        return
    cache = curve_ops._ensure_cage_cache(obj)
    rest = cache["verts"]
    mn, mx = cache["bbox"]
    lx, ly, lz = max(1e-5, mx.x - mn.x), max(1e-5, mx.y - mn.y), max(1e-5, mx.z - mn.z)
    anchors = _load_v2_anchors(obj)
    mesh = obj.data
    if len(mesh.vertices) != len(rest):
        return

    if not anchors:
        for i, rv in enumerate(rest):
            mesh.vertices[i].co = rv.copy()
        mesh.update()
        return

    # Precompute each anchor's local point & falloff along its edge + perpendicular faces
    parsed = []
    for a in anchors:
        p0, p1 = _bbox_edge_endpoints_local(obj, int(a["edge_id"]))
        t = float(a["t"])
        pt = p0.lerp(p1, t)
        edge_len = max(0.25, (p1 - p0).length)
        parsed.append((pt, Vector(a["delta"]), edge_len * 0.45, max(lx, ly, lz) * 0.55))

    for i, rv in enumerate(rest):
        disp = Vector((0.0, 0.0, 0.0))
        for pt, delta, rad_a, _rad_b in parsed:
            d = (rv - pt).length
            if d < rad_a * 2.4:
                w = math.exp(-((d / rad_a) ** 2) * 2.0)
                disp += delta * w
        mesh.vertices[i].co = rv + disp
    mesh.update()


def v2_pick_or_add_on_edge_2d(context, obj, mx: float, my: float, radius_px: float = 16.0, allow_add: bool = True):
    """
    1. First check if clicking an existing edge anchor -> returns ('EXISTING', idx, cur_wpos).
    2. If allow_add=True, check if clicking near any of the 12 outer edges -> drops a NEW anchor right at that t!
    """
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d or obj is None:
        return None
    mw = obj.matrix_world
    mvec = Vector((mx, my))

    # Check existing anchors first
    anchors = _load_v2_anchors(obj)
    best_idx, best_w, best_d = -1, None, radius_px
    for i, a in enumerate(anchors):
        p0, p1 = _bbox_edge_endpoints_local(obj, int(a["edge_id"]))
        cur_w = mw @ (p0.lerp(p1, float(a["t"])) + Vector(a["delta"]))
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, cur_w)
        if p2d is not None:
            d = (mvec - p2d).length
            if d < best_d:
                best_d, best_idx, best_w = d, i, cur_w
    if best_idx >= 0:
        return ("EXISTING", best_idx, best_w)
    if not allow_add:
        return None

    # Check closest point on any of the 12 outer bounding edges
    best_e, best_t, best_ew, best_ed = -1, 0.5, None, radius_px
    for eid in range(12):
        p0, p1 = _bbox_edge_endpoints_local(obj, eid)
        s0 = view3d_utils.location_3d_to_region_2d(region, rv3d, mw @ p0)
        s1 = view3d_utils.location_3d_to_region_2d(region, rv3d, mw @ p1)
        if s0 is None or s1 is None:
            continue
        seg = s1 - s0
        slen2 = seg.length_squared
        if slen2 < 4.0:
            continue
        t = max(0.08, min(0.92, (mvec - s0).dot(seg) / slen2))
        closest_2d = s0 + seg * t
        d = (mvec - closest_2d).length
        if d < best_ed:
            best_ed = d
            best_e = eid
            best_t = t
            best_ew = mw @ p0.lerp(p1, t)

    if best_e >= 0:
        anchors.append({"edge_id": best_e, "t": round(best_t, 3), "delta": [0.0, 0.0, 0.0]})
        _save_v2_anchors(obj, anchors)
        idx = len(anchors) - 1
        STATE.show_toast(f"Added Edge Bend Anchor #{idx + 1} — drag in 3D!")
        voxel_ops.push_undo("VoxelBash Add Edge Anchor")
        return ("NEW", idx, best_ew)
    return None


def v2_drag_anchor(context, obj, idx: int, ref_world: Vector, mx: float, my: float):
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d or obj is None:
        return
    anchors = _load_v2_anchors(obj)
    if idx < 0 or idx >= len(anchors):
        return
    new_world = _snap_vec(view3d_utils.region_2d_to_location_3d(region, rv3d, (mx, my), ref_world))
    new_local = obj.matrix_world.inverted() @ new_world
    p0, p1 = _bbox_edge_endpoints_local(obj, int(anchors[idx]["edge_id"]))
    rest_pt = p0.lerp(p1, float(anchors[idx]["t"]))
    delta = new_local - rest_pt
    anchors[idx]["delta"] = [round(delta.x, 4), round(delta.y, 4), round(delta.z, 4)]
    _save_v2_anchors(obj, anchors)
    v2_apply(obj)


def v2_delete_anchor(obj, idx: int):
    anchors = _load_v2_anchors(obj)
    if 0 <= idx < len(anchors):
        anchors.pop(idx)
        _save_v2_anchors(obj, anchors)
        v2_apply(obj)
        STATE.show_toast("Edge anchor removed")
        voxel_ops.push_undo("VoxelBash Remove Edge Anchor")


def v2_get_visuals(obj):
    if obj is None:
        return [], []
    mw = obj.matrix_world
    edges_w = []
    for eid in range(12):
        p0, p1 = _bbox_edge_endpoints_local(obj, eid)
        edges_w.append((eid, mw @ p0, mw @ p1))
    anchors_w = []
    for i, a in enumerate(_load_v2_anchors(obj)):
        p0, p1 = _bbox_edge_endpoints_local(obj, int(a["edge_id"]))
        rp = p0.lerp(p1, float(a["t"]))
        cp = rp + Vector(a["delta"])
        anchors_w.append((i, mw @ rp, mw @ cp))
    return edges_w, anchors_w


# =============================================================================
# V3: CAGE-FFD — True 3D Free-Form Deformation Lattice (NxNxN around all 6 faces!)
# =============================================================================

def _bernstein(n: int, i: int, t: float) -> float:
    return math.comb(n, i) * (t ** i) * ((1.0 - t) ** (n - i))


def _load_v3_lattice(obj):
    raw = obj.get("vb_v3_lattice")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return v3_init_lattice(obj, STATE.v3_lattice_res)


def v3_init_lattice(obj, res: int = 3):
    """Initialize an res x res x res (2..4) 3D FFD lattice covering all 6 faces."""
    res = max(2, min(4, int(res)))
    cache = curve_ops._ensure_cage_cache(obj)
    mn, mx = cache["bbox"]
    pts = []
    for ix in range(res):
        tx = ix / float(res - 1)
        for iy in range(res):
            ty = iy / float(res - 1)
            for iz in range(res):
                tz = iz / float(res - 1)
                px = mn.x + (mx.x - mn.x) * tx
                py = mn.y + (mx.y - mn.y) * ty
                pz = mn.z + (mx.z - mn.z) * tz
                pts.append([round(px, 5), round(py, 5), round(pz, 5)])
    data = {"res": res, "rest": [list(p) for p in pts], "pts": pts}
    obj["vb_v3_lattice"] = json.dumps(data)
    STATE.v3_lattice_res = res
    return data


def v3_apply(obj):
    """True 3D Bernstein Free-Form Deformation across all 6 faces of the cube/hull!"""
    if obj is None or obj.type != "MESH":
        return
    cache = curve_ops._ensure_cage_cache(obj)
    rest = cache["verts"]
    mn, mx = cache["bbox"]
    lx, ly, lz = max(1e-5, mx.x - mn.x), max(1e-5, mx.y - mn.y), max(1e-5, mx.z - mn.z)
    lat = _load_v3_lattice(obj)
    res = int(lat["res"])
    deg = res - 1
    cpts = [Vector(p) for p in lat["pts"]]
    mesh = obj.data
    if len(mesh.vertices) != len(rest):
        return

    for vi, rv in enumerate(rest):
        u = max(0.0, min(1.0, (rv.x - mn.x) / lx))
        v = max(0.0, min(1.0, (rv.y - mn.y) / ly))
        w = max(0.0, min(1.0, (rv.z - mn.z) / lz))

        bu = [_bernstein(deg, i, u) for i in range(res)]
        bv = [_bernstein(deg, j, v) for j in range(res)]
        bw = [_bernstein(deg, k, w) for k in range(res)]

        out = Vector((0.0, 0.0, 0.0))
        idx = 0
        for i in range(res):
            b_i = bu[i]
            for j in range(res):
                b_ij = b_i * bv[j]
                for k in range(res):
                    out += cpts[idx] * (b_ij * bw[k])
                    idx += 1
        mesh.vertices[vi].co = out
    mesh.update()


def v3_get_visuals(obj):
    if obj is None:
        return [], []
    lat = _load_v3_lattice(obj)
    res = int(lat["res"])
    mw = obj.matrix_world
    pts_w = [mw @ Vector(p) for p in lat["pts"]]
    rest_w = [mw @ Vector(p) for p in lat["rest"]]

    # Lattice wireframe edges connecting adjacent (ix,iy,iz) points
    def _idx(ix, iy, iz):
        return (ix * res + iy) * res + iz

    lines = []
    for ix in range(res):
        for iy in range(res):
            for iz in range(res):
                p = pts_w[_idx(ix, iy, iz)]
                if ix + 1 < res: lines.extend([p, pts_w[_idx(ix + 1, iy, iz)]])
                if iy + 1 < res: lines.extend([p, pts_w[_idx(ix, iy + 1, iz)]])
                if iz + 1 < res: lines.extend([p, pts_w[_idx(ix, iy, iz + 1)]])

    # Only expose outer surface points (skip inner hidden core point on 3x3x3 / 4x4x4 for clarity!)
    handles = []
    for ix in range(res):
        for iy in range(res):
            for iz in range(res):
                if 0 < ix < res - 1 and 0 < iy < res - 1 and 0 < iz < res - 1:
                    continue
                i = _idx(ix, iy, iz)
                moved = (pts_w[i] - rest_w[i]).length > 0.005
                handles.append((i, pts_w[i], moved))
    return lines, handles


def v3_pick_point_2d(context, obj, mx: float, my: float, radius_px: float = 16.0):
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d or obj is None:
        return None
    _lines, handles = v3_get_visuals(obj)
    best, best_d = None, radius_px
    for idx, wpos, _moved in handles:
        p2d = view3d_utils.location_3d_to_region_2d(region, rv3d, wpos)
        if p2d is not None:
            d = (Vector((mx, my)) - p2d).length
            if d < best_d:
                best_d = d
                best = (idx, wpos)
    return best


def v3_drag_point(context, obj, pt_idx: int, ref_world: Vector, mx: float, my: float):
    _a, region, rv3d = voxel_ops.get_active_view3d_region(context)
    if not region or not rv3d or obj is None:
        return
    lat = _load_v3_lattice(obj)
    if pt_idx < 0 or pt_idx >= len(lat["pts"]):
        return
    new_world = _snap_vec(view3d_utils.region_2d_to_location_3d(region, rv3d, (mx, my), ref_world))
    new_local = obj.matrix_world.inverted() @ new_world
    lat["pts"][pt_idx] = [round(new_local.x, 5), round(new_local.y, 5), round(new_local.z, 5)]
    obj["vb_v3_lattice"] = json.dumps(lat)
    v3_apply(obj)


def v3_reset_point(obj, pt_idx: int):
    lat = _load_v3_lattice(obj)
    if 0 <= pt_idx < len(lat["pts"]):
        lat["pts"][pt_idx] = list(lat["rest"][pt_idx])
        obj["vb_v3_lattice"] = json.dumps(lat)
        v3_apply(obj)
        STATE.show_toast("Lattice point reset")
        voxel_ops.push_undo("VoxelBash Reset Lattice Point")


def reset_active_curve_mode(obj):
    if obj is None:
        return
    m = STATE.curve_version
    if m == "V1":
        _save_v1_pins(obj, [])
        v1_apply(obj)
    elif m == "V2":
        _save_v2_anchors(obj, [])
        v2_apply(obj)
    elif m == "V3":
        v3_init_lattice(obj, STATE.v3_lattice_res)
        v3_apply(obj)
    STATE.show_toast(f"{m} Curve reset flat")
    voxel_ops.push_undo(f"VoxelBash Reset {m}")
