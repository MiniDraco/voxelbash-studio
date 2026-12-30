"""
3D Viewport GPU Renderer for VoxelBash:
- Dual-layer animated +/- grid (bright active grid + faint sub-grid one level down)
- Live translucent ghost preview (Solid cyan / Cut coral-amber)
- Placement snap-pulse ring
- 3D rotation axis flash ring
- Shift multi-select highlight + directional Push/Pull arrow
- Voxel Line ghost preview
"""

import math
import time
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, Matrix

from . import shapes
from .state import STATE

# Cache (shape_id, size) -> (tri_verts, edge_verts)
_SHAPE_CACHE = {}


def _get_cached_shape(shape_id: str, size: float):
    key = (shape_id, round(size, 5))
    if key not in _SHAPE_CACHE:
        _SHAPE_CACHE[key] = shapes.get_shape_wire_and_tris(shape_id, size)
    return _SHAPE_CACHE[key]


def _get_shader():
    return gpu.shader.from_builtin("UNIFORM_COLOR")


def _draw_lines(shader, coords, color, line_width=1.0):
    if not coords:
        return
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, "LINES", {"pos": coords})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_tris(shader, coords, color):
    if not coords:
        return
    batch = batch_for_shader(shader, "TRIS", {"pos": coords})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _ease_out_cubic(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def _build_grid_lines(step: float, half_cells: int, center_x: float, center_y: float, z: float = 0.001):
    """Build grid line pairs centered at (center_x, center_y) snapped to step."""
    cx = round(center_x / step) * step
    cy = round(center_y / step) * step
    extent = half_cells * step
    coords = []
    for i in range(-half_cells, half_cells + 1):
        x = cx + i * step
        y = cy + i * step
        coords.append((x, cy - extent, z))
        coords.append((x, cy + extent, z))
        coords.append((cx - extent, y, z))
        coords.append((cx + extent, y, z))
    return coords


def _draw_dual_grid(shader, context):
    """Draw the crisp active grid + faint sub-grid one level down with smooth morphing."""
    active_step = STATE.grid_size
    sub_step = STATE.sub_grid_size

    # Center grid around the 3D view's pivot so panning never leaves the grid behind
    rv3d = context.region_data
    focus_x = rv3d.view_location.x if rv3d else 0.0
    focus_y = rv3d.view_location.y if rv3d else 0.0

    half_cells = 14
    t = _ease_out_cubic(STATE.grid_morph_t)

    # Active grid lines (brightens smoothly during morph)
    active_alpha = 0.22 + 0.28 * t
    active_coords = _build_grid_lines(active_step, half_cells, focus_x, focus_y, z=0.002)
    _draw_lines(shader, active_coords, (0.30, 0.78, 0.98, active_alpha), line_width=1.4)

    # Sub-grid lines (faintly visible inside every cell, fades in during morph)
    sub_alpha = 0.14 * t
    sub_half = min(half_cells * STATE.grid_divisor, 30)
    sub_coords = _build_grid_lines(sub_step, sub_half, focus_x, focus_y, z=0.001)
    _draw_lines(shader, sub_coords, (0.45, 0.72, 0.88, sub_alpha), line_width=1.0)

    # Crisp X (red) & Y (green) origin axes
    axis_len = half_cells * active_step
    _draw_lines(shader, [(-axis_len, 0.0, 0.004), (axis_len, 0.0, 0.004)], (0.95, 0.32, 0.36, 0.65), line_width=2.0)
    _draw_lines(shader, [(0.0, -axis_len, 0.004), (0.0, axis_len, 0.004)], (0.30, 0.90, 0.52, 0.65), line_width=2.0)


def _draw_transformed_shape(shader, shape_id: str, size: float, pos: Vector, rot_mat: Matrix, fill_col, wire_col, wire_width=1.8):
    tri_verts, edge_verts = _get_cached_shape(shape_id, size)
    mat = Matrix.Translation(pos) @ rot_mat

    if fill_col[3] > 0.001:
        world_tris = [mat @ v for v in tri_verts]
        _draw_tris(shader, world_tris, fill_col)

    if wire_col[3] > 0.001:
        world_edges = [mat @ v for v in edge_verts]
        _draw_lines(shader, world_edges, wire_col, line_width=wire_width)


def _draw_circle_3d(shader, center: Vector, radius: float, axis: str, color, line_width=2.2, segs=32):
    coords = []
    for i in range(segs):
        a0 = 2.0 * math.pi * i / segs
        a1 = 2.0 * math.pi * (i + 1) / segs
        if axis == "Z":
            p0 = center + Vector((math.cos(a0) * radius, math.sin(a0) * radius, 0.0))
            p1 = center + Vector((math.cos(a1) * radius, math.sin(a1) * radius, 0.0))
        elif axis == "X":
            p0 = center + Vector((0.0, math.cos(a0) * radius, math.sin(a0) * radius))
            p1 = center + Vector((0.0, math.cos(a1) * radius, math.sin(a1) * radius))
        else:  # Y
            p0 = center + Vector((math.cos(a0) * radius, 0.0, math.sin(a0) * radius))
            p1 = center + Vector((math.cos(a1) * radius, 0.0, math.sin(a1) * radius))
        coords.append(p0)
        coords.append(p1)
    _draw_lines(shader, coords, color, line_width=line_width)


def _draw_batched_cells(shader, cells, size: float, fill_col, wire_col, wire_width=1.8):
    """Draw dozens or hundreds of preview cells in just 2 GPU draw calls (60fps!)."""
    all_tris = []
    all_edges = []
    for pos, sh_id, rmat in cells:
        tri_v, edge_v = _get_cached_shape(sh_id, size)
        mat = Matrix.Translation(pos) @ rmat
        if fill_col[3] > 0.001:
            all_tris.extend(mat @ v for v in tri_v)
        if wire_col[3] > 0.001:
            all_edges.extend(mat @ v for v in edge_v)
    if all_tris:
        _draw_tris(shader, all_tris, fill_col)
    if all_edges:
        _draw_lines(shader, all_edges, wire_col, line_width=wire_width)


def _draw_selection_and_push_pull(shader):
    if not STATE.selected_names:
        return

    centers = []
    all_tris = []
    all_edges = []
    for name in STATE.selected_names:
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        shape_id = obj.get("vb_shape", "CUBE")
        size = float(obj.get("vb_grid_size", STATE.grid_size))
        rot_mat = obj.matrix_world.to_3x3().normalized().to_4x4()
        pos = obj.matrix_world.translation
        centers.append(pos)
        tri_v, edge_v = _get_cached_shape(shape_id, size * 1.015)
        mat = Matrix.Translation(pos) @ rot_mat
        all_tris.extend(mat @ v for v in tri_v)
        all_edges.extend(mat @ v for v in edge_v)

    # Single batched GPU draw call for all selected blocks (60fps even with 500+ selected!)
    if all_tris:
        _draw_tris(shader, all_tris, (1.0, 0.80, 0.18, 0.14))
    if all_edges:
        _draw_lines(shader, all_edges, (1.0, 0.84, 0.24, 0.95), line_width=2.0)

    # Draw 3D Move Gizmo (Red X, Green Y, Cyan Z arrows) in SELECT mode!
    if STATE.tool_mode == "SELECT" and centers and not STATE.extrude_dragging:
        from . import voxel_ops
        ginfo = voxel_ops.get_move_gizmo_axes()
        if ginfo:
            gpu.state.depth_test_set("NONE")
            c, alen, axes = ginfo
            ax_cols = {
                "X": (1.0, 0.28, 0.32),
                "Y": (0.26, 0.94, 0.46),
                "Z": (0.22, 0.82, 1.0),
            }
            drag_ax = STATE.move_gizmo_drag[0] if STATE.move_gizmo_drag else None
            for ax, (p0, p1) in axes.items():
                is_act = (ax == STATE.move_gizmo_hover or ax == drag_ax)
                rc = ax_cols[ax]
                col = (1.0, 0.92, 0.30, 1.0) if is_act else (rc[0], rc[1], rc[2], 0.95)
                d = (p1 - p0).normalized()
                up = Vector((0.0, 0.0, 1.0)) if abs(d.z) < 0.9 else Vector((1.0, 0.0, 0.0))
                s1 = d.cross(up).normalized()
                s2 = d.cross(s1).normalized()
                hd = alen * 0.16
                lines = [
                    p0, p1,
                    p1, p1 - d * hd + s1 * (hd * 0.55),
                    p1, p1 - d * hd - s1 * (hd * 0.55),
                    p1, p1 - d * hd + s2 * (hd * 0.55),
                    p1, p1 - d * hd - s2 * (hd * 0.55),
                ]
                _draw_lines(shader, lines, col, line_width=3.6 if is_act else 2.6)
            gpu.state.depth_test_set("LESS_EQUAL")

    # Draw glowing Push/Pull directional arrow(s) from centroid (when not showing Move Gizmo)
    elif centers:
        centroid = sum(centers, Vector((0.0, 0.0, 0.0))) / len(centers)
        n = STATE.push_pull_normal.normalized()
        s = STATE.grid_size
        dirs = [n, -n] if STATE.extrude_both_sides else [n]

        arrow_lines = []
        for d in dirs:
            start = centroid + d * (s * 0.55)
            end = start + d * (s * 0.85)
            up = Vector((0.0, 0.0, 1.0)) if abs(d.z) < 0.9 else Vector((1.0, 0.0, 0.0))
            side1 = d.cross(up).normalized()
            side2 = d.cross(side1).normalized()
            head = s * 0.22
            arrow_lines.extend([
                start, end,
                end, end - d * head + side1 * head,
                end, end - d * head - side1 * head,
                end, end - d * head + side2 * head,
                end, end - d * head - side2 * head,
            ])
        _draw_lines(shader, arrow_lines, (1.0, 0.85, 0.25, 0.95), line_width=2.8)

    # Interactive Grab-Drag Extrude Ghost Preview!
    if STATE.extrude_dragging:
        from . import voxel_ops
        ghosts = voxel_ops.get_extrude_ghost_cells()
        pulse = 0.5 + 0.5 * math.sin(time.perf_counter() * 7.0)
        for pos, sh_id, sz, rmat, is_sub in ghosts:
            if is_sub:
                fill = (1.0, 0.24, 0.20, 0.30 + 0.10 * pulse)
                wire = (1.0, 0.45, 0.35, 1.0)
            else:
                fill = (0.14, 0.90, 1.0, 0.24 + 0.08 * pulse)
                wire = (0.38, 0.98, 1.0, 1.0)
            _draw_transformed_shape(shader, sh_id, sz, pos, rmat, fill, wire, wire_width=2.0)


def _draw_holo_footprint(shader, pos: Vector, size: float, color):
    """Draw a glowing holographic cell footprint on Z=0.006 under the hovered ghost block."""
    h = size * 0.5
    z = 0.006
    p0 = (pos.x - h, pos.y - h, z)
    p1 = (pos.x + h, pos.y - h, z)
    p2 = (pos.x + h, pos.y + h, z)
    p3 = (pos.x - h, pos.y + h, z)
    _draw_tris(shader, [p0, p1, p2, p0, p2, p3], (color[0], color[1], color[2], 0.22))
    _draw_lines(shader, [p0, p1, p1, p2, p2, p3, p3, p0], (color[0], color[1], color[2], 0.90), line_width=2.0)


def _draw_mirror_planes(shader):
    """Draw sleek translucent 3D symmetry planes whenever MX / MY / MZ are active."""
    if not (STATE.mirror_x or STATE.mirror_y or STATE.mirror_z):
        return
    c = STATE.mirror_center
    ext = max(6.0, STATE.grid_size * 8.0)

    if STATE.mirror_x:
        x = c.x
        pts = [(x, c.y - ext, 0.0), (x, c.y + ext, 0.0), (x, c.y + ext, ext * 0.7), (x, c.y - ext, ext * 0.7)]
        _draw_tris(shader, [pts[0], pts[1], pts[2], pts[0], pts[2], pts[3]], (1.0, 0.30, 0.36, 0.09))
        _draw_lines(shader, [pts[0], pts[1], pts[1], pts[2], pts[2], pts[3], pts[3], pts[0]], (1.0, 0.38, 0.42, 0.65), line_width=1.6)
    if STATE.mirror_y:
        y = c.y
        pts = [(c.x - ext, y, 0.0), (c.x + ext, y, 0.0), (c.x + ext, y, ext * 0.7), (c.x - ext, y, ext * 0.7)]
        _draw_tris(shader, [pts[0], pts[1], pts[2], pts[0], pts[2], pts[3]], (0.28, 0.92, 0.50, 0.09))
        _draw_lines(shader, [pts[0], pts[1], pts[1], pts[2], pts[2], pts[3], pts[3], pts[0]], (0.34, 0.96, 0.56, 0.65), line_width=1.6)
    if STATE.mirror_z:
        z = c.z
        pts = [(c.x - ext, c.y - ext, z), (c.x + ext, c.y - ext, z), (c.x + ext, c.y + ext, z), (c.x - ext, c.y + ext, z)]
        _draw_tris(shader, [pts[0], pts[1], pts[2], pts[0], pts[2], pts[3]], (0.20, 0.85, 1.0, 0.09))
        _draw_lines(shader, [pts[0], pts[1], pts[1], pts[2], pts[2], pts[3], pts[3], pts[0]], (0.28, 0.92, 1.0, 0.65), line_width=1.6)


def draw_3d_callback():
    if not STATE.active:
        return

    context = bpy.context
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("LESS_EQUAL")
    shader = _get_shader()

    # 1. Dual-layer animated grid + active symmetry mirror planes
    _draw_dual_grid(shader, context)
    _draw_mirror_planes(shader)

    # 2. Shift multi-selected blocks + push/pull chevron
    _draw_selection_and_push_pull(shader)

    # 3. Voxel Line preview (single batched draw call)
    if STATE.tool_mode == "LINE" and STATE.line_preview_cells:
        pulse = 0.5 + 0.5 * math.sin(time.perf_counter() * 6.0)
        fill = (0.12, 0.90, 1.0, 0.26 + 0.08 * pulse) if not STATE.cut_mode else (1.0, 0.30, 0.24, 0.28)
        wire = (0.35, 0.98, 1.0, 0.96) if not STATE.cut_mode else (1.0, 0.45, 0.32, 0.98)
        _draw_batched_cells(shader, STATE.line_preview_cells, STATE.grid_size, fill, wire, wire_width=2.0)

    # 3b. Unified Parametric Shape preview (BOX, CIRCLE, POLY, STAR, CROSS, COG, SPIRAL)
    elif STATE.tool_mode == "SHAPE" and STATE.shape_origin is not None:
        pulse = 0.5 + 0.5 * math.sin(time.perf_counter() * 6.0)
        fill = (0.12, 0.90, 1.0, 0.24 + 0.08 * pulse) if not STATE.cut_mode else (1.0, 0.30, 0.24, 0.26)
        wire = (0.35, 0.98, 1.0, 0.96) if not STATE.cut_mode else (1.0, 0.45, 0.32, 0.98)
        if STATE.shape_type == "CIRCLE" and STATE.circle_smooth_cyl_radius > 0.0:
            rad = STATE.circle_smooth_cyl_radius
            h = STATE.grid_size * 0.5
            c = STATE.shape_origin
            _draw_circle_3d(shader, c + Vector((0, 0, -h)), rad, "Z", wire, line_width=2.4, segs=40)
            _draw_circle_3d(shader, c + Vector((0, 0,  h)), rad, "Z", wire, line_width=2.4, segs=40)
            if not STATE.shape_filled and STATE.shape_id == "CYLINDER" and rad > STATE.grid_size:
                r_in = max(STATE.grid_size * 0.2, rad - STATE.grid_size)
                _draw_circle_3d(shader, c + Vector((0, 0, -h)), r_in, "Z", (wire[0], wire[1], wire[2], 0.7), line_width=1.6, segs=32)
                _draw_circle_3d(shader, c + Vector((0, 0,  h)), r_in, "Z", (wire[0], wire[1], wire[2], 0.7), line_width=1.6, segs=32)
            ribs = []
            for k in range(12):
                a = 2.0 * math.pi * k / 12
                rx, ry = math.cos(a) * rad, math.sin(a) * rad
                ribs.append(c + Vector((rx, ry, -h)))
                ribs.append(c + Vector((rx, ry,  h)))
            _draw_lines(shader, ribs, (wire[0], wire[1], wire[2], 0.65), line_width=1.4)
        else:
            _draw_batched_cells(shader, STATE.shape_preview_cells, STATE.grid_size, fill, wire, wire_width=1.8)
            if STATE.shape_type != "BOX" and STATE.shape_radius_cells > 0:
                _draw_circle_3d(shader, STATE.shape_origin, STATE.shape_radius_cells * STATE.grid_size, "Z", (wire[0], wire[1], wire[2], 0.45), line_width=1.4, segs=40)

    # 3c. Live Holographic Prefab Ghost Preview!
    elif STATE.tool_mode == "PREFAB" and STATE.ghost_valid and not STATE.radial_open:
        from . import prefab_ops
        pf = prefab_ops.get_active_prefab()
        if pf is not None:
            pulse = 0.5 + 0.5 * math.sin(time.perf_counter() * 5.0)
            fill = (0.16, 0.94, 0.68, 0.24 + 0.08 * pulse)
            wire = (0.34, 1.00, 0.78, 0.98)
            _draw_holo_footprint(shader, STATE.ghost_pos, STATE.grid_size, (0.24, 0.96, 0.72))
            items = prefab_ops.get_prefab_ghost_items(pf, STATE.ghost_pos, STATE.get_rotation_matrix(), STATE.prefab_fit_grid)
            for wmat, tris, edges, is_primary in items:
                f_col = fill if is_primary else (fill[0], fill[1], fill[2], fill[3] * 0.6)
                w_col = wire if is_primary else (wire[0], wire[1], wire[2], 0.7)
                if tris:
                    _draw_tris(shader, [wmat @ v for v in tris], f_col)
                if edges:
                    _draw_lines(shader, [wmat @ v for v in edges], w_col, line_width=2.0 if is_primary else 1.4)

    # 4. Live Holographic Ghost Preview (Place mode, or Line/Shape start cursor)
    elif STATE.tool_mode in ("PLACE", "LINE", "SHAPE") and STATE.ghost_valid and not STATE.radial_open:
        pulse = 0.5 + 0.5 * math.sin(time.perf_counter() * 5.0)
        if STATE.cut_mode:
            fill = (1.0, 0.26, 0.22, 0.28 + 0.10 * pulse)
            wire = (1.0, 0.52, 0.38, 1.0)
            foot_col = (1.0, 0.36, 0.28)
        else:
            fill = (0.12, 0.88, 1.0, 0.26 + 0.09 * pulse)
            wire = (0.42, 0.98, 1.0, 1.0)
            foot_col = (0.18, 0.92, 1.0)

        # Glowing cell footprint on the build plate
        _draw_holo_footprint(shader, STATE.ghost_pos, STATE.grid_size, foot_col)

        # If in LINE mode with multi-selected blocks, preview the ENTIRE selected cluster as the holo ghost!
        cluster = []
        if STATE.tool_mode == "LINE" and STATE.selected_names:
            from . import voxel_ops
            cluster = voxel_ops.get_selected_cluster_data()

        if cluster:
            base_rot = STATE.get_rotation_matrix()
            for rel, sh_id, sz, rmat in cluster:
                wpos = STATE.ghost_pos + (base_rot @ rel)
                _draw_transformed_shape(shader, sh_id, sz, wpos, base_rot @ rmat, fill, wire, wire_width=2.2)
        else:
            # Draw primary holo ghost + any live mirrored holo ghosts!
            from . import voxel_ops
            ghost_list = voxel_ops.get_mirror_transforms(STATE.ghost_pos, STATE.get_rotation_matrix())
            for idx_g, (gpos, grot, _refl) in enumerate(ghost_list):
                g_fill = fill if idx_g == 0 else (fill[0], fill[1], fill[2], fill[3] * 0.65)
                g_wire = wire if idx_g == 0 else (wire[0], wire[1], wire[2], 0.72)
                _draw_transformed_shape(
                    shader, STATE.shape_id, STATE.grid_size, gpos, grot, g_fill, g_wire, wire_width=2.4 if idx_g == 0 else 1.7
                )
            _draw_transformed_shape(
                shader,
                STATE.shape_id,
                STATE.grid_size * (1.03 + 0.015 * pulse),
                STATE.ghost_pos,
                STATE.get_rotation_matrix(),
                (0.0, 0.0, 0.0, 0.0),
                (wire[0], wire[1], wire[2], 0.35),
                wire_width=1.2,
            )

        # 5. Rotation axis flash ring
        if STATE.rot_flash_time > 0.0 and STATE.rot_flash_axis:
            axis_cols = {
                "X": (1.0, 0.32, 0.36, STATE.rot_flash_time),
                "Y": (0.30, 0.95, 0.52, STATE.rot_flash_time),
                "Z": (0.25, 0.88, 1.0, STATE.rot_flash_time),
            }
            rad = STATE.grid_size * (0.68 + 0.18 * (1.0 - STATE.rot_flash_time))
            _draw_circle_3d(shader, STATE.ghost_pos, rad, STATE.rot_flash_axis, axis_cols[STATE.rot_flash_axis], line_width=2.6)

    # 6. Interactive 3D Pen-Tool Corner Handles (Cage Wireframe + Glowing Control Anchors)
    if STATE.pen_handles_active and STATE.selected_names:
        from . import curve_ops
        gpu.state.depth_test_set("NONE")
        for o in __import__("voxelbash.voxel_ops", fromlist=["get_selected_voxels"]).get_selected_voxels():
            mw = o.matrix_world
            cage_lines = []
            for e in o.data.edges:
                cage_lines.append(mw @ o.data.vertices[e.vertices[0]].co)
                cage_lines.append(mw @ o.data.vertices[e.vertices[1]].co)
            _draw_lines(shader, cage_lines, (0.35, 0.85, 1.0, 0.55), line_width=1.4)

        handles = curve_ops.get_pen_handles()
        hov_key = (STATE.pen_hovered[0], STATE.pen_hovered[1]) if STATE.pen_hovered else None
        drg_key = (STATE.pen_dragging[0], STATE.pen_dragging[1]) if STATE.pen_dragging else None
        for obj_name, vidx, wpos, cval in handles:
            is_act = (obj_name, vidx) in (hov_key, drg_key)
            # Color-coded by corner sharpness: Cyan=Smooth, Gold=Semi, Coral=Sharp
            if cval < 0.25:
                col = (0.20, 0.95, 1.0, 1.0)
            elif cval < 0.75:
                col = (1.0, 0.82, 0.24, 1.0)
            else:
                col = (1.0, 0.34, 0.28, 1.0)
            r = STATE.grid_size * (0.095 if is_act else 0.06)
            _draw_circle_3d(shader, wpos, r, "Z", col, line_width=2.6 if is_act else 1.8, segs=14)
            _draw_circle_3d(shader, wpos, r, "X", col, line_width=2.6 if is_act else 1.8, segs=14)
            _draw_circle_3d(shader, wpos, r, "Y", col, line_width=2.6 if is_act else 1.8, segs=14)

    # 6b. True Controllable NURBS Tools: N1 (2-Curve Loft), N2 (Sweep Rail), N3 (UV NURBS Patch), and EDGE ROUND
    if STATE.tool_mode == "CURVE" or STATE.cage_active:
        from . import curve_ops, nurbs_ops
        gpu.state.depth_test_set("NONE")
        cv = STATE.curve_version
        drag_key = STATE.cage_dragging_handle[0:2] if STATE.cage_dragging_handle else None

        if cv == "EDGE" and STATE.cage_obj_name:
            cage_obj = bpy.data.objects.get(STATE.cage_obj_name)
            if cage_obj is not None:
                handles = curve_ops.get_edge_round_handles(cage_obj)
                drag_e = drag_key[1] if (drag_key and drag_key[0] == "EDGE") else -1
                hov_e = STATE.cage_hovered_handle[1] if (STATE.cage_hovered_handle and STATE.cage_hovered_handle[0] == "EDGE") else -1
                for eidx, mid, p0, p1, w in handles:
                    is_act = (eidx == hov_e or eidx == drag_e)
                    is_sel = (eidx in STATE.edge_selected_indices)
                    if is_sel:
                        ecol = (1.0, 0.84, 0.22, 1.0)
                    elif w > 0.02:
                        ecol = (1.0, 0.28, 0.24, 1.0)
                    elif is_act:
                        ecol = (1.0, 0.65, 0.25, 1.0)
                    else:
                        ecol = (0.28, 0.92, 0.48, 0.72)
                    _draw_lines(shader, [p0, p1], ecol, line_width=3.4 if (is_act or is_sel or w > 0.02) else 1.6)
                    hr = STATE.grid_size * (0.10 if (is_act or is_sel) else 0.06)
                    _draw_circle_3d(shader, mid, hr, "Z", ecol, line_width=2.6 if (is_act or is_sel) else 1.8, segs=12)
                    _draw_circle_3d(shader, mid, hr, "X", ecol, line_width=2.6 if (is_act or is_sel) else 1.8, segs=12)

        elif cv == "N1":
            # N1: 2-CURVE LOFT — Draw each NURBS spline curve + control polygon + draggable CVs
            curve_cols = [(0.20, 0.96, 1.0), (0.88, 0.44, 1.0), (1.0, 0.68, 0.22), (0.30, 0.96, 0.56)]
            for ci, pts in enumerate(STATE.n1_curves):
                cc = curve_cols[ci % len(curve_cols)]
                if len(pts) >= 2:
                    # Dashed-style control polygon
                    poly_lines = []
                    for i in range(len(pts) - 1):
                        poly_lines.extend([pts[i], pts[i + 1]])
                    _draw_lines(shader, poly_lines, (cc[0], cc[1], cc[2], 0.35), line_width=1.2)
                    # Smooth NURBS spline ribbon
                    samp = nurbs_ops.sample_spline_3d(pts, 28)
                    slines = []
                    for i in range(len(samp) - 1):
                        slines.extend([samp[i], samp[i + 1]])
                    _draw_lines(shader, slines, (cc[0], cc[1], cc[2], 1.0), line_width=3.0)
                for pi, pt in enumerate(pts):
                    is_act = (STATE.cage_hovered_handle == ("N1", (ci, pi)) or drag_key == ("N1", (ci, pi)))
                    col = (1.0, 0.88, 0.24, 1.0) if is_act else (cc[0], cc[1], cc[2], 1.0)
                    hr = STATE.grid_size * (0.11 if is_act else 0.075)
                    _draw_circle_3d(shader, pt, hr, "Z", col, line_width=2.8 if is_act else 2.0, segs=14)
                    _draw_circle_3d(shader, pt, hr, "X", col, line_width=2.8 if is_act else 2.0, segs=14)

        elif cv == "N2":
            # N2: SWEEP RAIL — Draw 3D NURBS path curve + control points
            pts = STATE.n2_rail
            if len(pts) >= 2:
                poly_lines = []
                for i in range(len(pts) - 1):
                    poly_lines.extend([pts[i], pts[i + 1]])
                _draw_lines(shader, poly_lines, (0.88, 0.46, 1.0, 0.35), line_width=1.2)
                samp = nurbs_ops.sample_spline_3d(pts, 32)
                slines = []
                for i in range(len(samp) - 1):
                    slines.extend([samp[i], samp[i + 1]])
                _draw_lines(shader, slines, (0.90, 0.46, 1.0, 1.0), line_width=3.0)
            for i, pt in enumerate(pts):
                is_act = (STATE.cage_hovered_handle == ("N2", i) or drag_key == ("N2", i))
                col = (1.0, 0.86, 0.24, 1.0) if is_act else (0.92, 0.48, 1.0, 1.0)
                hr = STATE.grid_size * (0.11 if is_act else 0.075)
                _draw_circle_3d(shader, pt, hr, "Z", col, line_width=2.8 if is_act else 2.0, segs=14)
                _draw_circle_3d(shader, pt, hr, "X", col, line_width=2.8 if is_act else 2.0, segs=14)

        elif cv == "N3" and STATE.n3_patches:
            # N3: MULTI-FACE EXPOSED UV NURBS PATCHES — Draw U/V nets & CVs on EVERY exposed side!
            u_lines, v_lines = [], []
            for pidx, patch in enumerate(STATE.n3_patches):
                cvs = patch["cvs"]
                res = len(cvs)
                for iu in range(res):
                    for iv in range(res - 1):
                        v_lines.extend([cvs[iu][iv], cvs[iu][iv + 1]])
                for iv in range(res):
                    for iu in range(res - 1):
                        u_lines.extend([cvs[iu][iv], cvs[iu + 1][iv]])
            _draw_lines(shader, u_lines, (0.20, 0.92, 1.0, 0.65), line_width=1.6)
            _draw_lines(shader, v_lines, (0.88, 0.44, 1.0, 0.65), line_width=1.6)

            for pidx, patch in enumerate(STATE.n3_patches):
                cvs = patch["cvs"]
                res = len(cvs)
                for iu in range(res):
                    for iv in range(res):
                        pt = cvs[iu][iv]
                        is_border = (iu == 0 or iu == res - 1 or iv == 0 or iv == res - 1)
                        is_act = (STATE.cage_hovered_handle == ("N3", (pidx, iu, iv)) or drag_key == ("N3", (pidx, iu, iv)))
                        if is_act:
                            col = (1.0, 0.92, 0.28, 1.0)
                        elif STATE.n3_pin_border and is_border:
                            col = (1.0, 0.74, 0.20, 0.85)
                        else:
                            col = (0.25, 0.96, 1.0, 1.0)
                        hr = STATE.grid_size * (0.095 if is_act else (0.045 if is_border else 0.065))
                        segs = 4 if (STATE.n3_pin_border and is_border) else 12
                        _draw_circle_3d(shader, pt, hr, "Z", col, line_width=2.6 if is_act else 1.7, segs=segs)
                        _draw_circle_3d(shader, pt, hr, "X", col, line_width=2.6 if is_act else 1.7, segs=segs)

    # 7. Placement / cycle snap-pulse ring
    if STATE.pulse_time > 0.0 and STATE.pulse_pos is not None:
        t = 1.0 - STATE.pulse_time
        rad = STATE.grid_size * (0.45 + 0.65 * _ease_out_cubic(t))
        r, g, b = STATE.pulse_color
        _draw_circle_3d(shader, STATE.pulse_pos, rad, "Z", (r, g, b, STATE.pulse_time * 0.9), line_width=2.4)

    gpu.state.line_width_set(1.0)
    gpu.state.depth_test_set("NONE")
    gpu.state.blend_set("NONE")
