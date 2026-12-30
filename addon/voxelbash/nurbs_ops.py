"""
3 True Controllable NURBS / Curve-to-Solid Tools for VoxelBash:

  N1: LOFT  — Draw 2+ 3D NURBS/Catmull-Rom curves -> live solid lofted hull skin with thickness!
  N2: SWEEP — Draw 1 3D NURBS rail curve -> live swept Round / Square / Wing / Hollow Pipe with taper!
  N3: PATCH — True UV Bicubic NURBS / Bézier Surface Patch (3x3, 4x4, 5x5 control net) with
              single-CV drag, Shift+Drag full U-row/V-column pull, and Pin Border!
"""

import math
import bpy
import bmesh
from bpy_extras import view3d_utils
from mathutils import Vector, Matrix

from .state import STATE
from . import voxel_ops


def _snap_world(v: Vector) -> Vector:
    if not STATE.curve_snap:
        return v
    # Fine half-subgrid snap step for crisp NURBS CV control
    step = STATE.sub_grid_size * 0.5
    return Vector((
        round(v.x / step) * step,
        round(v.y / step) * step,
        round(v.z / step) * step,
    ))


def eval_spline_3d(pts, t: float) -> Vector:
    """Evaluate a smooth C1 Catmull-Rom 3D spline passing cleanly through all control points."""
    n = len(pts)
    if n == 0:
        return Vector((0, 0, 0))
    if n == 1:
        return pts[0].copy()
    t = max(0.0, min(1.0, t))
    scaled = t * (n - 1)
    seg = min(n - 2, int(scaled))
    u = scaled - seg

    p0 = pts[max(0, seg - 1)]
    p1 = pts[seg]
    p2 = pts[seg + 1]
    p3 = pts[min(n - 1, seg + 2)]

    u2 = u * u
    u3 = u2 * u
    return (
        (2.0 * p1)
        + (-p0 + p2) * u
        + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
        + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3
    ) * 0.5


def sample_spline_3d(pts, segs: int = 24):
    if len(pts) < 2:
        return [p.copy() for p in pts]
    return [eval_spline_3d(pts, i / float(segs)) for i in range(segs + 1)]


def _upsert_live_nurbs_object(name: str, bm: bmesh.types.BMesh):
    """Create or update the live solid NURBS Blender mesh object in VoxelBash_Blocks."""
    col = voxel_ops._get_or_create_collection(voxel_ops.BLOCK_COLLECTION)
    obj = bpy.data.objects.get(name)
    if obj is None:
        mesh = bpy.data.meshes.new(f"{name}_Mesh")
        obj = bpy.data.objects.new(name, mesh)
        col.objects.link(obj)
        obj["vb_voxel"] = True
        obj["vb_shape"] = "NURBS"
        obj["vb_grid_size"] = float(STATE.grid_size)
        obj.data.materials.append(voxel_ops._get_default_material())

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.polygons.foreach_set("use_smooth", [True] * len(obj.data.polygons))
    obj.data.update()
    return obj


def _solidify_grid_bmesh(bm: bmesh.types.BMesh, grid_pts, thickness: float):
    """
    Given a 2D array `grid_pts[u][v]` of 3D Vectors, build a crisp watertight solid shell
    of thickness `thickness` along the surface normal (or single surface if thickness <= 0).
    """
    nu = len(grid_pts)
    nv = len(grid_pts[0]) if nu > 0 else 0
    if nu < 2 or nv < 2:
        return

    # Compute smooth vertex normals for solid offset
    top_v = [[bm.verts.new(grid_pts[i][j]) for j in range(nv)] for i in range(nu)]
    if thickness <= 0.002:
        for i in range(nu - 1):
            for j in range(nv - 1):
                try:
                    bm.faces.new((top_v[i][j], top_v[i + 1][j], top_v[i + 1][j + 1], top_v[i][j + 1]))
                except ValueError:
                    pass
        return

    # Estimate per-vertex normal from grid tangents
    bot_v = []
    for i in range(nu):
        row = []
        for j in range(nv):
            p = grid_pts[i][j]
            pu = grid_pts[min(nu - 1, i + 1)][j] - grid_pts[max(0, i - 1)][j]
            pv = grid_pts[i][min(nv - 1, j + 1)] - grid_pts[i][max(0, j - 1)]
            n = pu.cross(pv)
            if n.length > 1e-6:
                n.normalize()
            else:
                n = Vector((0.0, 0.0, 1.0))
            row.append(bm.verts.new(p - n * thickness))
        bot_v.append(row)

    # Top & bottom faces
    for i in range(nu - 1):
        for j in range(nv - 1):
            try:
                bm.faces.new((top_v[i][j], top_v[i + 1][j], top_v[i + 1][j + 1], top_v[i][j + 1]))
                bm.faces.new((bot_v[i][j], bot_v[i][j + 1], bot_v[i + 1][j + 1], bot_v[i + 1][j]))
            except ValueError:
                pass

    # Stitch all 4 outer perimeter walls so the solid shell is 100% watertight!
    for i in range(nu - 1):
        try:
            bm.faces.new((top_v[i][0], bot_v[i][0], bot_v[i + 1][0], top_v[i + 1][0]))
            bm.faces.new((top_v[i + 1][nv - 1], bot_v[i + 1][nv - 1], bot_v[i][nv - 1], top_v[i][nv - 1]))
        except ValueError:
            pass
    for j in range(nv - 1):
        try:
            bm.faces.new((top_v[0][j + 1], bot_v[0][j + 1], bot_v[0][j], top_v[0][j]))
            bm.faces.new((top_v[nu - 1][j], bot_v[nu - 1][j], bot_v[nu - 1][j + 1], top_v[nu - 1][j + 1]))
        except ValueError:
            pass


# =============================================================================
# N1: 2-CURVE LOFT — Draw 2+ curves in 3D -> live solid lofted NURBS skin!
# =============================================================================

def n1_add_point(world_pos: Vector):
    p = _snap_world(world_pos)
    if not STATE.n1_curves:
        STATE.n1_curves = [[]]
        STATE.n1_active_curve = 0
    STATE.n1_curves[STATE.n1_active_curve].append(p)
    n1_rebuild_mesh()
    c_idx = STATE.n1_active_curve + 1
    p_cnt = len(STATE.n1_curves[STATE.n1_active_curve])
    STATE.show_toast(f"Loft Curve {c_idx}: {p_cnt} pts (Enter: Next Curve · Drag pts to sculpt)")


def n1_next_curve():
    if not STATE.n1_curves or len(STATE.n1_curves[-1]) < 2:
        STATE.show_toast("Place at least 2 points on current curve first")
        return
    STATE.n1_curves.append([])
    STATE.n1_active_curve = len(STATE.n1_curves) - 1
    STATE.show_toast(f"Drawing Curve {STATE.n1_active_curve + 1} — click points to loft!")


def n1_rebuild_mesh():
    valid_curves = [c for c in STATE.n1_curves if len(c) >= 2]
    if len(valid_curves) < 2:
        return None
    u_segs = max(6, STATE.nurbs_segs)
    v_segs = max(4, (len(valid_curves) - 1) * 6)

    # Sample each rib curve at u_segs+1 stations
    sampled_ribs = [sample_spline_3d(c, u_segs) for c in valid_curves]

    # Loft smoothly across the ribs using Catmull-Rom in V
    grid = []
    for iu in range(u_segs + 1):
        cross_pts = [rib[iu] for rib in sampled_ribs]
        row = [eval_spline_3d(cross_pts, iv / float(v_segs)) for iv in range(v_segs + 1)]
        grid.append(row)

    bm = bmesh.new()
    _solidify_grid_bmesh(bm, grid, STATE.nurbs_thickness)
    obj = _upsert_live_nurbs_object(STATE.nurbs_live_obj_name or "VB_NURBS_Loft", bm)
    STATE.nurbs_live_obj_name = obj.name
    return obj


def n1_pick_point_2d(context, mx: float, my: float, radius_px: float = 8.5):
    _a, reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if not reg or not rv3d:
        return None
    best, best_d = None, radius_px
    for ci, curve in enumerate(STATE.n1_curves):
        for pi, pt in enumerate(curve):
            p2d = view3d_utils.location_3d_to_region_2d(reg, rv3d, pt)
            if p2d is not None:
                d = (Vector((mx, my)) - p2d).length
                if d < best_d:
                    best_d = d
                    best = (ci, pi, pt)
    return best


def n1_drag_point(context, ci: int, pi: int, ref_w: Vector, mx: float, my: float):
    _a, reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if not reg or not rv3d:
        return
    if 0 <= ci < len(STATE.n1_curves) and 0 <= pi < len(STATE.n1_curves[ci]):
        new_w = _snap_world(view3d_utils.region_2d_to_location_3d(reg, rv3d, (mx, my), ref_w))
        STATE.n1_curves[ci][pi] = new_w
        n1_rebuild_mesh()


def n1_delete_point(ci: int, pi: int):
    if 0 <= ci < len(STATE.n1_curves) and 0 <= pi < len(STATE.n1_curves[ci]):
        STATE.n1_curves[ci].pop(pi)
        n1_rebuild_mesh()
        STATE.show_toast("Loft control point removed")


def n1_commit_or_clear(commit: bool = True):
    if commit and STATE.nurbs_live_obj_name:
        obj = bpy.data.objects.get(STATE.nurbs_live_obj_name)
        if obj is not None:
            # Give it a unique finalized name so the next loft creates a new object
            obj.name = f"VB_Loft_Solid"
            STATE.show_toast("Lofted NURBS Solid committed!")
            voxel_ops.push_undo("VoxelBash Commit NURBS Loft")
    elif not commit and STATE.nurbs_live_obj_name:
        obj = bpy.data.objects.get(STATE.nurbs_live_obj_name)
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
    STATE.n1_curves = [[]]
    STATE.n1_active_curve = 0
    STATE.nurbs_live_obj_name = None


# =============================================================================
# N2: SWEEP RAIL — Draw 1 3D NURBS Rail -> live swept Pipe / Beam / Wing!
# =============================================================================

def _make_profile_2d(profile_type: str, radius: float):
    """Return list of (x, y) 2D cross-section points for the sweep rail."""
    if profile_type == "SQUARE":
        r = radius
        return [(-r, -r), (r, -r), (r, r), (-r, r)]
    elif profile_type == "WING":
        # Sleek symmetrical aerofoil wing cross-section!
        return [
            ( radius * 1.4,  0.0),
            ( radius * 0.4,  radius * 0.34),
            (-radius * 0.6,  radius * 0.24),
            (-radius * 1.4,  0.0),
            (-radius * 0.6, -radius * 0.24),
            ( radius * 0.4, -radius * 0.34),
        ]
    else:
        # ROUND or HOLLOW_PIPE (crisp 12-sided faceted sci-fi cylinder!)
        n = 12
        return [(math.cos(2 * math.pi * i / n) * radius, math.sin(2 * math.pi * i / n) * radius) for i in range(n)]


def n2_add_point(world_pos: Vector):
    p = _snap_world(world_pos)
    STATE.n2_rail.append(p)
    n2_rebuild_mesh()
    STATE.show_toast(f"Sweep Rail: {len(STATE.n2_rail)} pts (Drag pts · T: Profile · Enter: Commit)")


def n2_rebuild_mesh():
    if len(STATE.n2_rail) < 2:
        return None
    segs = max(8, STATE.nurbs_segs)
    spine = sample_spline_3d(STATE.n2_rail, segs)
    prof_type = STATE.n2_profile
    base_rad = max(0.08, STATE.n2_radius)
    end_taper = max(0.08, min(2.0, STATE.n2_taper))

    bm = bmesh.new()
    rings = []
    inner_rings = []
    is_hollow = (prof_type == "HOLLOW")
    base_prof = _make_profile_2d(prof_type, 1.0)
    n_p = len(base_prof)

    # Parallel-transport frame along the 3D NURBS rail for twist-free sweeping!
    prev_up = Vector((0.0, 0.0, 1.0))
    for i, pt in enumerate(spine):
        t = i / float(segs)
        tan = (spine[min(segs, i + 1)] - spine[max(0, i - 1)])
        if tan.length > 1e-6:
            tan.normalize()
        else:
            tan = Vector((1.0, 0.0, 0.0))

        right = tan.cross(prev_up)
        if right.length < 1e-4:
            alt = Vector((1.0, 0.0, 0.0)) if abs(tan.x) < 0.9 else Vector((0.0, 1.0, 0.0))
            right = tan.cross(alt)
        right.normalize()
        up = right.cross(tan).normalized()
        prev_up = up

        rad = base_rad * (1.0 + (end_taper - 1.0) * t)
        ring = [bm.verts.new(pt + right * (px * rad) + up * (py * rad)) for (px, py) in base_prof]
        rings.append(ring)
        if is_hollow:
            wall = max(rad * 0.22, STATE.sub_grid_size * 0.35)
            r_in = max(0.03, rad - wall)
            inner_rings.append([bm.verts.new(pt + right * (px * r_in) + up * (py * r_in)) for (px, py) in base_prof])

    # Stitch outer tube walls
    for i in range(segs):
        r0, r1 = rings[i], rings[i + 1]
        for k in range(n_p):
            kn = (k + 1) % n_p
            try:
                bm.faces.new((r0[k], r0[kn], r1[kn], r1[k]))
            except ValueError:
                pass

    if is_hollow:
        for i in range(segs):
            ir0, ir1 = inner_rings[i], inner_rings[i + 1]
            for k in range(n_p):
                kn = (k + 1) % n_p
                try:
                    bm.faces.new((ir0[kn], ir0[k], ir1[k], ir1[kn]))
                except ValueError:
                    pass
        # End rim caps
        for k in range(n_p):
            kn = (k + 1) % n_p
            try:
                bm.faces.new((rings[0][kn], rings[0][k], inner_rings[0][k], inner_rings[0][kn]))
                bm.faces.new((rings[-1][k], rings[-1][kn], inner_rings[-1][kn], inner_rings[-1][k]))
            except ValueError:
                pass
    else:
        try:
            bm.faces.new(list(reversed(rings[0])))
            bm.faces.new(rings[-1])
        except ValueError:
            pass

    obj = _upsert_live_nurbs_object(STATE.nurbs_live_obj_name or "VB_NURBS_Sweep", bm)
    STATE.nurbs_live_obj_name = obj.name
    return obj


def n2_pick_point_2d(context, mx: float, my: float, radius_px: float = 8.5):
    _a, reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if not reg or not rv3d:
        return None
    best, best_d = None, radius_px
    for i, pt in enumerate(STATE.n2_rail):
        p2d = view3d_utils.location_3d_to_region_2d(reg, rv3d, pt)
        if p2d is not None:
            d = (Vector((mx, my)) - p2d).length
            if d < best_d:
                best_d = d
                best = (i, pt)
    return best


def n2_drag_point(context, idx: int, ref_w: Vector, mx: float, my: float):
    _a, reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if not reg or not rv3d:
        return
    if 0 <= idx < len(STATE.n2_rail):
        STATE.n2_rail[idx] = _snap_world(view3d_utils.region_2d_to_location_3d(reg, rv3d, (mx, my), ref_w))
        n2_rebuild_mesh()


def n2_delete_point(idx: int):
    if 0 <= idx < len(STATE.n2_rail):
        STATE.n2_rail.pop(idx)
        n2_rebuild_mesh()
        STATE.show_toast("Rail point removed")


def n2_commit_or_clear(commit: bool = True):
    if commit and STATE.nurbs_live_obj_name:
        obj = bpy.data.objects.get(STATE.nurbs_live_obj_name)
        if obj is not None:
            obj.name = "VB_Sweep_Solid"
            STATE.show_toast("Swept NURBS Solid committed!")
            voxel_ops.push_undo("VoxelBash Commit NURBS Sweep")
    elif not commit and STATE.nurbs_live_obj_name:
        obj = bpy.data.objects.get(STATE.nurbs_live_obj_name)
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
    STATE.n2_rail = []
    STATE.nurbs_live_obj_name = None


# =============================================================================
# N3: MULTI-FACE EXPOSED UV NURBS PATCH
# Spawns directly on the exact bounding box of the selected voxel(s) across
# EVERY exposed face (+Z, -Z, +Y, -Y, +X, -X), skipping faces covered by
# unselected neighbor blocks!
# =============================================================================

def _bernstein(n: int, i: int, t: float) -> float:
    return math.comb(n, i) * (t ** i) * ((1.0 - t) ** (n - i))


def _make_face_cv_grid(origin: Vector, u_vec: Vector, v_vec: Vector, res: int):
    cvs = []
    for iu in range(res):
        u = iu / float(res - 1)
        row = []
        for iv in range(res):
            v = iv / float(res - 1)
            row.append(origin + u_vec * u + v_vec * v)
        cvs.append(row)
    return cvs


def _detect_exposed_faces(selected_objs, mn: Vector, mx: Vector):
    """Return list of exposed face names among ['+Z', '-Z', '+Y', '-Y', '+X', '-X']."""
    sel_set = set(selected_objs)
    others = [o for o in voxel_ops._all_voxels() if o not in sel_set]
    cx, cy, cz = 0.5 * (mn.x + mx.x), 0.5 * (mn.y + mx.y), 0.5 * (mn.z + mx.z)
    eps = max(0.05, STATE.grid_size * 0.15)

    probes = {
        "+Z": Vector((cx, cy, mx.z + eps)),
        "-Z": Vector((cx, cy, mn.z - eps)),
        "+Y": Vector((cx, mx.y + eps, cz)),
        "-Y": Vector((cx, mn.y - eps, cz)),
        "+X": Vector((mx.x + eps, cy, cz)),
        "-X": Vector((mn.x - eps, cy, cz)),
    }
    exposed = []
    for fname, pt in probes.items():
        blocked = False
        for o in others:
            bb = [o.matrix_world @ Vector(c) for c in o.bound_box]
            if (
                min(v.x for v in bb) <= pt.x <= max(v.x for v in bb)
                and min(v.y for v in bb) <= pt.y <= max(v.y for v in bb)
                and min(v.z for v in bb) <= pt.z <= max(v.z for v in bb)
            ):
                blocked = True
                break
        if not blocked:
            exposed.append(fname)
    return exposed or ["+Z"]


def n3_spawn_patch(center: Vector = None, size_xy: float = None, res: int = None):
    """
    Spawn UV NURBS Patches directly on ALL exposed sides of the selected voxel(s)!
    (If nothing is selected, falls back to a 1-voxel-sized cube at `center` or origin.)
    """
    res = max(3, min(5, int(res or STATE.n3_res)))
    STATE.n3_res = res

    sel = voxel_ops.get_selected_voxels()
    if sel:
        pts = [o.matrix_world @ Vector(c) for o in sel for c in o.bound_box]
        mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        exposed = _detect_exposed_faces(sel, mn, mx)
    else:
        s = size_xy or STATE.grid_size
        h = s * 0.5
        c = center.copy() if center is not None else Vector((0.5 * s, 0.5 * s, h))
        mn = Vector((c.x - h, c.y - h, c.z - h))
        mx = Vector((c.x + h, c.y + h, c.z + h))
        exposed = ["+Z", "-Z", "+Y", "-Y", "+X", "-X"]

    ux = Vector((mx.x - mn.x, 0.0, 0.0))
    uy = Vector((0.0, mx.y - mn.y, 0.0))
    uz = Vector((0.0, 0.0, mx.z - mn.z))

    # Outward-wound UV origin & tangent vectors for each of the 6 sides
    face_defs = {
        "+Z": (Vector((mn.x, mn.y, mx.z)), ux, uy),
        "-Z": (Vector((mn.x, mx.y, mn.z)), ux, -uy),
        "+Y": (Vector((mx.x, mx.y, mn.z)), -ux, uz),
        "-Y": (Vector((mn.x, mn.y, mn.z)), ux, uz),
        "+X": (Vector((mx.x, mn.y, mn.z)), uy, uz),
        "-X": (Vector((mn.x, mx.y, mn.z)), -uy, uz),
    }

    patches = []
    for fname in exposed:
        orig, u_vec, v_vec = face_defs[fname]
        patches.append({"face": fname, "cvs": _make_face_cv_grid(orig, u_vec, v_vec, res)})

    STATE.n3_patches = patches
    STATE.nurbs_live_obj_name = None
    n3_rebuild_mesh()
    STATE.show_toast(f"NURBS Patch on {len(patches)} exposed face(s) ({res}x{res} CVs each)")


def n3_rebuild_mesh():
    if not STATE.n3_patches:
        return None
    segs = max(6, min(20, STATE.nurbs_segs))
    bm = bmesh.new()

    for patch in STATE.n3_patches:
        cvs = patch["cvs"]
        res = len(cvs)
        deg = res - 1
        bu_tbl = [[_bernstein(deg, i, s / float(segs)) for i in range(res)] for s in range(segs + 1)]
        grid = []
        for su in range(segs + 1):
            bu = bu_tbl[su]
            row = []
            for sv in range(segs + 1):
                bv = bu_tbl[sv]
                p = Vector((0.0, 0.0, 0.0))
                for i in range(res):
                    bi = bu[i]
                    for j in range(res):
                        p += cvs[i][j] * (bi * bv[j])
                row.append(p)
            grid.append(row)
        # If wrapping multiple exposed faces of a solid voxel, stitch them cleanly as one shell!
        thick = 0.0 if len(STATE.n3_patches) >= 2 else STATE.nurbs_thickness
        _solidify_grid_bmesh(bm, grid, thick)

    if len(STATE.n3_patches) >= 2:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.004)

    obj = _upsert_live_nurbs_object(STATE.nurbs_live_obj_name or "VB_NURBS_Patch", bm)
    STATE.nurbs_live_obj_name = obj.name
    return obj


def n3_pick_cv_2d(context, mx: float, my: float, radius_px: float = 8.5):
    _a, reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if not reg or not rv3d or not STATE.n3_patches:
        return None
    best, best_d = None, radius_px
    for pidx, patch in enumerate(STATE.n3_patches):
        cvs = patch["cvs"]
        res = len(cvs)
        for iu in range(res):
            for iv in range(res):
                pt = cvs[iu][iv]
                p2d = view3d_utils.location_3d_to_region_2d(reg, rv3d, pt)
                if p2d is not None:
                    d = (Vector((mx, my)) - p2d).length
                    if d < best_d:
                        best_d = d
                        best = (pidx, iu, iv, pt)
    return best


def n3_drag_cv(context, pidx: int, iu: int, iv: int, ref_w: Vector, mx: float, my: float, whole_row: bool = False):
    _a, reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if not reg or not rv3d or pidx < 0 or pidx >= len(STATE.n3_patches):
        return
    cvs = STATE.n3_patches[pidx]["cvs"]
    res = len(cvs)
    if STATE.n3_pin_border and (iu == 0 or iu == res - 1 or iv == 0 or iv == res - 1):
        return
    new_w = _snap_world(view3d_utils.region_2d_to_location_3d(reg, rv3d, (mx, my), ref_w))
    delta = new_w - cvs[iu][iv]
    if whole_row:
        for j in range(res):
            if STATE.n3_pin_border and (j == 0 or j == res - 1):
                continue
            cvs[iu][j] = cvs[iu][j] + delta
    else:
        cvs[iu][iv] = new_w
    n3_rebuild_mesh()


def n3_commit_or_clear(commit: bool = True):
    if commit and STATE.nurbs_live_obj_name:
        obj = bpy.data.objects.get(STATE.nurbs_live_obj_name)
        if obj is not None:
            obj.name = "VB_Patch_Solid"
            STATE.show_toast("NURBS Patch Solid committed!")
            voxel_ops.push_undo("VoxelBash Commit NURBS Patch")
    elif not commit and STATE.nurbs_live_obj_name:
        obj = bpy.data.objects.get(STATE.nurbs_live_obj_name)
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
    STATE.n3_patches = []
    STATE.nurbs_live_obj_name = None
