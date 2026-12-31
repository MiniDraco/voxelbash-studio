"""
60fps Hardware-Accelerated Glassmorphic 2D HUD for VoxelBash.
Draws rounded dark-glass toolbars, smooth hover-scaled vector shape icons,
top grid/mode bar, contextual selection/line strip, spatial radial cycle wheel,
and bottom hint bar directly in Blender's 3D viewport.
"""

import math
import blf
import gpu
from gpu_extras.batch import batch_for_shader

from . import shapes
from .state import STATE, fmt_grid_size

# Color Theme (Sleek Dark Glass + Electric Cyan / Coral Cut / Gold Select)
COL_GLASS      = (0.06, 0.08, 0.11, 0.82)
COL_GLASS_ALT  = (0.09, 0.12, 0.16, 0.90)
COL_BORDER     = (0.28, 0.36, 0.46, 0.55)
COL_CYAN       = (0.18, 0.86, 1.00, 1.00)
COL_CYAN_SOFT  = (0.14, 0.72, 0.90, 0.24)
COL_CUT        = (1.00, 0.34, 0.28, 1.00)
COL_CUT_SOFT   = (1.00, 0.28, 0.22, 0.28)
COL_GOLD       = (1.00, 0.82, 0.24, 1.00)
COL_GOLD_SOFT  = (1.00, 0.80, 0.20, 0.25)
COL_TEXT       = (0.93, 0.96, 1.00, 1.00)
COL_TEXT_DIM   = (0.62, 0.70, 0.80, 0.92)


def _get_shader():
    return gpu.shader.from_builtin("UNIFORM_COLOR")


def _rounded_rect_pts(x, y, w, h, r, segs=6):
    r = min(r, w * 0.5, h * 0.5)
    pts = []
    corners = [
        (x + w - r, y + h - r, 0.0, math.pi * 0.5),
        (x + r,     y + h - r, math.pi * 0.5, math.pi),
        (x + r,     y + r,     math.pi, math.pi * 1.5),
        (x + w - r, y + r,     math.pi * 1.5, math.pi * 2.0),
    ]
    for cx, cy, a0, a1 in corners:
        for i in range(segs + 1):
            a = a0 + (a1 - a0) * (i / segs)
            pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    return pts


def _draw_rounded_rect(shader, x, y, w, h, r, fill_col, border_col=None, border_w=1.2):
    pts = _rounded_rect_pts(x, y, w, h, r)
    if fill_col and fill_col[3] > 0.0:
        cx, cy = x + w * 0.5, y + h * 0.5
        tris = []
        n = len(pts)
        for i in range(n):
            tris.append((cx, cy))
            tris.append(pts[i])
            tris.append(pts[(i + 1) % n])
        batch = batch_for_shader(shader, "TRIS", {"pos": tris})
        shader.bind()
        shader.uniform_float("color", fill_col)
        batch.draw(shader)

    if border_col and border_col[3] > 0.0:
        lines = []
        n = len(pts)
        for i in range(n):
            lines.append(pts[i])
            lines.append(pts[(i + 1) % n])
        gpu.state.line_width_set(border_w)
        batch = batch_for_shader(shader, "LINES", {"pos": lines})
        shader.bind()
        shader.uniform_float("color", border_col)
        batch.draw(shader)


def _draw_text(text, x, y, size=13, color=COL_TEXT, align="LEFT"):
    font_id = 0
    blf.size(font_id, int(size))
    blf.color(font_id, *color)
    w, h = blf.dimensions(font_id, text)
    if align == "CENTER":
        x -= w * 0.5
    elif align == "RIGHT":
        x -= w
    blf.position(font_id, x, y, 0)
    blf.draw(font_id, text)
    return w, h


def _draw_shape_icon(shader, shape_id, x, y, size, color, line_width=1.6):
    segs = shapes.get_icon_segments_2d(shape_id)
    if not segs:
        return
    coords = []
    for x0, y0, x1, y1 in segs:
        coords.append((x + x0 * size, y + y0 * size))
        coords.append((x + x1 * size, y + y1 * size))
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, "LINES", {"pos": coords})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _register_btn(bid, x, y, w, h, action, payload=None):
    STATE.hud_buttons.append({
        "id": bid,
        "rect": (x, y, w, h),
        "action": action,
        "payload": payload,
    })
    return STATE.hover_amounts.get(bid, 0.0)


def _lerp_col(c0, c1, t):
    return tuple(c0[i] + (c1[i] - c0[i]) * t for i in range(4))


def _draw_pill_button(shader, bid, label, x, y, w, h, action, payload=None, active=False, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT):
    hv = _register_btn(bid, x, y, w, h, action, payload)
    # Subtle hover lift/scale
    pad = hv * 1.5
    rx, ry, rw, rh = x - pad, y - pad * 0.5, w + pad * 2.0, h + pad

    if active:
        fill = _lerp_col(accent_soft, (accent[0], accent[1], accent[2], 0.36), hv)
        border = accent
        txt_col = COL_TEXT
    else:
        fill = _lerp_col((0.10, 0.13, 0.18, 0.72), (0.16, 0.22, 0.30, 0.90), hv)
        border = _lerp_col(COL_BORDER, accent, hv)
        txt_col = _lerp_col(COL_TEXT_DIM, COL_TEXT, hv)

    _draw_rounded_rect(shader, rx, ry, rw, rh, 8.0, fill, border, border_w=1.4 if (active or hv > 0.1) else 1.0)
    _draw_text(label, x + w * 0.5, y + h * 0.5 - 5.0, size=12, color=txt_col, align="CENTER")


def _draw_top_bar(shader, region_w, region_h):
    bar_h = 44.0
    bar_w = min(region_w - 24.0, 1320.0)
    bx = (region_w - bar_w) * 0.5
    by = region_h - bar_h - 14.0

    _draw_rounded_rect(shader, bx, by, bar_w, bar_h, 12.0, COL_GLASS, COL_BORDER, border_w=1.2)

    cur_x = bx + 10.0
    btn_y = by + 8.0
    btn_h = 28.0

    # Grid [-] [Grid 1m | Sub 0.5m] [+] [÷2 / ÷3]
    _draw_pill_button(shader, "grid_minus", "-", cur_x, btn_y, 24, btn_h, "GRID_STEP", -1)
    cur_x += 28

    grid_txt = f"{fmt_grid_size(STATE.grid_size)} | {fmt_grid_size(STATE.sub_grid_size)}"
    _draw_rounded_rect(shader, cur_x, btn_y, 128, btn_h, 8.0, (0.08, 0.11, 0.15, 0.85), (0.20, 0.55, 0.72, 0.55), 1.0)
    _draw_text(grid_txt, cur_x + 64, btn_y + 9, size=11, color=COL_CYAN, align="CENTER")
    cur_x += 132

    _draw_pill_button(shader, "grid_plus", "+", cur_x, btn_y, 24, btn_h, "GRID_STEP", +1)
    cur_x += 28

    div_lbl = f"÷{STATE.grid_divisor}"
    _draw_pill_button(
        shader, "grid_div", div_lbl, cur_x, btn_y, 34, btn_h, "TOGGLE_GRID_DIV", None,
        active=(STATE.grid_divisor == 3),
        accent=(0.68, 0.45, 1.0, 1.0),
        accent_soft=(0.56, 0.34, 0.92, 0.28),
    )
    cur_x += 42

    # Tool Mode pills: PLACE | LINE | SHAPE | CURVE | PREFAB | SELECT
    _draw_pill_button(shader, "mode_place", "PLACE", cur_x, btn_y, 52, btn_h, "SET_MODE", "PLACE", active=(STATE.tool_mode == "PLACE"))
    cur_x += 56
    _draw_pill_button(shader, "mode_line", "LINE", cur_x, btn_y, 44, btn_h, "SET_MODE", "LINE", active=(STATE.tool_mode == "LINE"))
    cur_x += 48
    _draw_pill_button(shader, "mode_shape", "SHAPE", cur_x, btn_y, 52, btn_h, "SET_MODE", "SHAPE", active=(STATE.tool_mode == "SHAPE"))
    cur_x += 56
    _draw_pill_button(shader, "mode_curve", "CURVE", cur_x, btn_y, 54, btn_h, "SET_MODE", "CURVE", active=(STATE.tool_mode == "CURVE"), accent=(0.86, 0.44, 1.0, 1.0), accent_soft=(0.68, 0.32, 0.94, 0.30))
    cur_x += 58
    _draw_pill_button(shader, "mode_prefab", "PREFAB", cur_x, btn_y, 58, btn_h, "SET_MODE", "PREFAB", active=(STATE.tool_mode == "PREFAB"), accent=(0.24, 0.96, 0.72, 1.0), accent_soft=(0.18, 0.78, 0.56, 0.28))
    cur_x += 62
    _draw_pill_button(shader, "mode_select", "SELECT", cur_x, btn_y, 56, btn_h, "SET_MODE", "SELECT", active=(STATE.tool_mode == "SELECT"), accent=COL_GOLD, accent_soft=COL_GOLD_SOFT)
    cur_x += 62

    # Solid vs Cut toggle
    if STATE.cut_mode:
        _draw_pill_button(shader, "toggle_cut", "CUT", cur_x, btn_y, 50, btn_h, "TOGGLE_CUT", None, active=True, accent=COL_CUT, accent_soft=COL_CUT_SOFT)
    else:
        _draw_pill_button(shader, "toggle_cut", "SOLID", cur_x, btn_y, 50, btn_h, "TOGGLE_CUT", None, active=True, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
    cur_x += 56

    # Live Mirror Symmetry toggles: MX | MY | MZ
    _draw_pill_button(shader, "mir_x", "MX", cur_x, btn_y, 28, btn_h, "TOGGLE_MIRROR", "X", active=STATE.mirror_x, accent=(1.0, 0.36, 0.38, 1.0), accent_soft=(1.0, 0.30, 0.32, 0.28))
    cur_x += 31
    _draw_pill_button(shader, "mir_y", "MY", cur_x, btn_y, 28, btn_h, "TOGGLE_MIRROR", "Y", active=STATE.mirror_y, accent=(0.30, 0.92, 0.52, 1.0), accent_soft=(0.25, 0.80, 0.42, 0.28))
    cur_x += 31
    _draw_pill_button(shader, "mir_z", "MZ", cur_x, btn_y, 28, btn_h, "TOGGLE_MIRROR", "Z", active=STATE.mirror_z, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)

    # Right-aligned buttons: Save, To Mesh, .glb, & Blender UI toggle
    right_x = bx + bar_w - 10.0
    ui_w = 78.0
    _draw_pill_button(shader, "toggle_blender_ui", "Blender UI", right_x - ui_w, btn_y, ui_w, btn_h, "TOGGLE_UI", None)
    right_x -= (ui_w + 5.0)

    exp_w = 56.0
    _draw_pill_button(shader, "export_godot", ".glb", right_x - exp_w, btn_y, exp_w, btn_h, "EXPORT_GODOT", None, accent=(0.32, 0.92, 0.56, 1.0), accent_soft=(0.20, 0.72, 0.42, 0.25))
    right_x -= (exp_w + 5.0)

    mesh_w = 66.0
    _draw_pill_button(shader, "to_mesh", "To Mesh", right_x - mesh_w, btn_y, mesh_w, btn_h, "TO_MESH", None, accent=(1.0, 0.64, 0.22, 1.0), accent_soft=(0.95, 0.55, 0.16, 0.26))
    right_x -= (mesh_w + 5.0)

    fk_w = 46.0
    _draw_pill_button(shader, "open_forgekit", "CAD", right_x - fk_w, btn_y, fk_w, btn_h, "TOGGLE_DRAWER", "cad", active=(STATE.right_drawer == "cad"), accent=(0.78, 0.52, 1.0, 1.0), accent_soft=(0.55, 0.30, 0.85, 0.32))
    right_x -= (fk_w + 5.0)

    gn_w = 48.0
    _draw_pill_button(shader, "open_generators", "Gen", right_x - gn_w, btn_y, gn_w, btn_h, "TOGGLE_DRAWER", "generators", active=(STATE.right_drawer == "generators"), accent=(1.0, 0.68, 0.24, 1.0), accent_soft=(0.90, 0.55, 0.16, 0.28))
    right_x -= (gn_w + 5.0)

    pt_w = 54.0
    _draw_pill_button(shader, "open_kitbash", "Parts", right_x - pt_w, btn_y, pt_w, btn_h, "TOGGLE_DRAWER", "parts", active=(STATE.right_drawer == "parts"), accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
    right_x -= (pt_w + 5.0)

    save_w = 54.0
    _draw_pill_button(shader, "save_proj", "Save", right_x - save_w, btn_y, save_w, btn_h, "SAVE_PROJ", None, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)


def _draw_left_palette(shader, region_h):
    """Compact 2-column Glass Shape Palette fitting all 14 Space Engineers shapes cleanly."""
    tile = 42.0
    gap = 6.0
    cols = 2
    n = len(shapes.SHAPE_ORDER)
    rows = (n + cols - 1) // cols
    dock_w = cols * tile + (cols - 1) * gap + 16.0
    dock_h = rows * tile + (rows - 1) * gap + 56.0
    dx = 14.0
    dy = (region_h - dock_h) * 0.5

    _draw_rounded_rect(shader, dx, dy, dock_w, dock_h, 12.0, COL_GLASS, COL_BORDER, 1.2)

    for idx, sh_id in enumerate(shapes.SHAPE_ORDER):
        meta = shapes.SHAPE_META[sh_id]
        r = idx // cols
        c = idx % cols
        tx = dx + 8.0 + c * (tile + gap)
        ty = dy + dock_h - 10.0 - (r + 1) * tile - r * gap
        bid = f"shape_{sh_id}"
        hv = _register_btn(bid, tx, ty, tile, tile, "SET_SHAPE", idx)
        active = (STATE.shape_index == idx)

        grow = hv * 2.5
        rx, ry, rw, rh = tx - grow * 0.5, ty - grow * 0.5, tile + grow, tile + grow

        accent = COL_CUT if STATE.cut_mode else COL_CYAN
        accent_soft = COL_CUT_SOFT if STATE.cut_mode else COL_CYAN_SOFT

        if active:
            fill = _lerp_col(accent_soft, (accent[0], accent[1], accent[2], 0.36), hv)
            border = accent
            icon_col = COL_TEXT
        else:
            fill = _lerp_col((0.09, 0.12, 0.16, 0.72), (0.15, 0.20, 0.28, 0.92), hv)
            border = _lerp_col(COL_BORDER, accent, hv)
            icon_col = _lerp_col(COL_TEXT_DIM, COL_TEXT, hv)

        _draw_rounded_rect(shader, rx, ry, rw, rh, 8.0, fill, border, 1.6 if (active or hv > 0.1) else 1.0)
        _draw_shape_icon(shader, sh_id, rx + 6, ry + 6, rw - 12, icon_col, line_width=1.6 if active else 1.3)
        if meta["hotkey"]:
            _draw_text(meta["hotkey"], rx + rw - 9, ry + 3, size=9, color=COL_TEXT_DIM)

        if hv > 0.05:
            tip_x = dx + dock_w + 6.0 + (1.0 - hv) * -8.0
            tip_y = ty + (tile - 24.0) * 0.5
            tip_w = 104.0
            _draw_rounded_rect(
                shader, tip_x, tip_y, tip_w, 24.0, 7.0,
                (0.06, 0.09, 0.13, 0.92 * hv),
                (accent[0], accent[1], accent[2], 0.85 * hv),
                1.2,
            )
            _draw_text(meta["label"], tip_x + tip_w * 0.5, tip_y + 7, size=11, color=(1.0, 1.0, 1.0, hv), align="CENTER")

    # Bottom utility toggles inside Left Dock: Build-on-Slope + Auto-Corner (J)
    _draw_pill_button(shader, "toggle_slope", "Slope: ON" if STATE.slope_align else "Slope: OFF", dx + 8, dy + 8, dock_w - 16, 24, "TOGGLE_SLOPE_ALIGN", None, active=STATE.slope_align)


def _draw_context_strip(shader, region_w, region_h):
    """Floating contextual action strip for Multi-Select Push/Pull or Line Tool."""
    by = region_h - 106.0

    if STATE.tool_mode == "SELECT" or STATE.selected_names:
        # Row 1: Selection Tool Picker + Ghost/Unghost (when in SELECT mode)
        if STATE.tool_mode == "SELECT":
            stools = [("CLICK", 50), ("BOX", 42), ("LOOP", 50), ("PLANE", 52), ("OBJECT", 58)]
            sw1 = sum(w for _, w in stools) + (len(stools) - 1) * 4 + 290
            sx1 = (region_w - sw1) * 0.5
            _draw_rounded_rect(shader, sx1, by, sw1, 36.0, 10.0, COL_GLASS_ALT, COL_GOLD, 1.2)
            cx = sx1 + 8
            for st, w in stools:
                _draw_pill_button(shader, f"seltool_{st}", st, cx, by + 4, w, 28, "SET_SELECT_TOOL", st, active=(STATE.select_tool == st), accent=COL_GOLD, accent_soft=COL_GOLD_SOFT)
                cx += w + 4
            _draw_pill_button(shader, "sel_all", "All(A)", cx + 2, by + 4, 48, 28, "SELECT_ALL", None)
            cx += 54
            _draw_pill_button(shader, "mir_sel", "Mirror", cx, by + 4, 54, 28, "MIRROR_SEL", None, accent=(1.0, 0.42, 0.44, 1.0), accent_soft=(1.0, 0.30, 0.32, 0.25))
            cx += 58
            _draw_pill_button(shader, "ghost_sel", "Ghost(H)", cx, by + 4, 68, 28, "GHOST_SEL", None, accent=(0.62, 0.78, 1.0, 1.0), accent_soft=(0.45, 0.62, 0.90, 0.25))
            cx += 72
            _draw_pill_button(shader, "unghost_all", "Unghost", cx, by + 4, 64, 28, "UNGHOST_ALL", None)
            by = by - 42.0

        # Row 2: Extrude / Axis / Both / Solve Corners / Save Prefab / Clear strip
        if STATE.selected_names:
            sw = 752.0
            sx = (region_w - sw) * 0.5
            _draw_rounded_rect(shader, sx, by, sw, 38.0, 10.0, COL_GLASS_ALT, COL_GOLD, 1.2)
            _draw_text(f"{len(STATE.selected_names)} sel", sx + 12, by + 13, size=12, color=COL_GOLD)
            cx = sx + 64
            drag_lbl = f"DRAG: {STATE.extrude_drag_steps:+d}" if STATE.extrude_dragging else "Grab Extrude (W)"
            _draw_pill_button(shader, "drag_extrude", drag_lbl, cx, by + 5, 118, 28, "START_DRAG_EXTRUDE", None, active=STATE.extrude_dragging, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
            cx += 124
            _draw_pill_button(shader, "ext_both", "BOTH (B)", cx, by + 5, 74, 28, "TOGGLE_EXTRUDE_BOTH", None, active=STATE.extrude_both_sides, accent=(0.68, 0.45, 1.0, 1.0), accent_soft=(0.56, 0.34, 0.92, 0.28))
            cx += 80
            _draw_pill_button(shader, "axis_x", "X", cx, by + 5, 26, 28, "CYCLE_AXIS", "X", active=(abs(STATE.push_pull_normal.x) > 0.5), accent=(1.0, 0.36, 0.36, 1.0), accent_soft=(1.0, 0.3, 0.3, 0.25))
            cx += 30
            _draw_pill_button(shader, "axis_y", "Y", cx, by + 5, 26, 28, "CYCLE_AXIS", "Y", active=(abs(STATE.push_pull_normal.y) > 0.5), accent=(0.30, 0.92, 0.52, 1.0), accent_soft=(0.25, 0.8, 0.4, 0.25))
            cx += 30
            _draw_pill_button(shader, "axis_z", "Z", cx, by + 5, 26, 28, "CYCLE_AXIS", "Z", active=(abs(STATE.push_pull_normal.z) > 0.5), accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
            cx += 34
            _draw_pill_button(shader, "push_extrude", "+1", cx, by + 5, 34, 28, "PUSH_PULL", +1, accent=COL_GOLD, accent_soft=COL_GOLD_SOFT)
            cx += 38
            _draw_pill_button(shader, "push_sub", "-1", cx, by + 5, 34, 28, "PUSH_PULL", -1, accent=COL_CUT, accent_soft=COL_CUT_SOFT)
            cx += 40
            _draw_pill_button(shader, "solve_corners", "Solve(J)", cx, by + 5, 74, 28, "SOLVE_CORNERS", None, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
            cx += 80
            _draw_pill_button(shader, "save_prefab", "+ Save Prefab", cx, by + 5, 102, 28, "SAVE_PREFAB", None, accent=(0.24, 0.96, 0.72, 1.0), accent_soft=(0.18, 0.78, 0.56, 0.28))
            cx += 108
            _draw_pill_button(shader, "clear_sel", "Clear", cx, by + 5, 54, 28, "CLEAR_SEL", None)

    elif STATE.tool_mode == "CURVE":
        import bpy
        from . import curve_ops
        cobj = bpy.data.objects.get(STATE.cage_obj_name) if STATE.cage_obj_name else None
        cv = STATE.curve_version
        vio = (0.86, 0.44, 1.0, 1.0)
        vio_soft = (0.68, 0.32, 0.94, 0.30)
        amb = (1.0, 0.66, 0.20, 1.0)
        amb_soft = (0.92, 0.54, 0.14, 0.28)
        grn = (0.30, 0.94, 0.56, 1.0)
        grn_soft = (0.20, 0.72, 0.42, 0.28)

        # Row 1: 4 Dedicated True NURBS Buttons + SNAP!
        sw1 = 668.0
        sx1 = (region_w - sw1) * 0.5
        _draw_rounded_rect(shader, sx1, by, sw1, 38.0, 10.0, COL_GLASS_ALT, COL_CYAN, 1.2)
        cx = sx1 + 10
        _draw_pill_button(shader, "cv_n1", "N1: 2-CURVE LOFT", cx, by + 5, 130, 28, "SET_CURVE_VER", "N1", active=(cv == "N1"), accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
        cx += 135
        _draw_pill_button(shader, "cv_n2", "N2: SWEEP RAIL", cx, by + 5, 118, 28, "SET_CURVE_VER", "N2", active=(cv == "N2"), accent=vio, accent_soft=vio_soft)
        cx += 123
        _draw_pill_button(shader, "cv_n3", "N3: NURBS PATCH", cx, by + 5, 126, 28, "SET_CURVE_VER", "N3", active=(cv == "N3"), accent=amb, accent_soft=amb_soft)
        cx += 131
        _draw_pill_button(shader, "cv_edge", "EDGE ROUND", cx, by + 5, 96, 28, "SET_CURVE_VER", "EDGE", active=(cv == "EDGE"), accent=COL_CUT, accent_soft=COL_CUT_SOFT)
        cx += 102
        snap_lbl = "Snap: ON (S)" if STATE.curve_snap else "Snap: OFF (S)"
        _draw_pill_button(shader, "cv_snap", snap_lbl, cx, by + 5, 102, 28, "TOGGLE_CURVE_SNAP", None, active=STATE.curve_snap, accent=grn, accent_soft=grn_soft)

        # Row 2: Live NURBS Parameter Controls & Commit/Clear
        by2 = by - 42.0
        sw2 = 668.0
        sx2 = (region_w - sw2) * 0.5
        _draw_rounded_rect(shader, sx2, by2, sw2, 36.0, 10.0, COL_GLASS, COL_BORDER, 1.0)

        if cv == "N1":
            cx = sx2 + 10
            _draw_pill_button(shader, "n1_next", "+ Next Curve", cx, by2 + 5, 102, 26, "N1_NEXT", None, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
            cx += 108
            _draw_pill_button(shader, "nt_m", "-", cx, by2 + 5, 24, 26, "NURBS_THICK", -0.10)
            _draw_text(f"Thick:{STATE.nurbs_thickness:.2f}m", cx + 62, by2 + 12, size=11, color=COL_TEXT, align="CENTER")
            _draw_pill_button(shader, "nt_p", "+", cx + 100, by2 + 5, 24, 26, "NURBS_THICK", +0.10)
            cx += 134
            _draw_text("Click 3D pts for Curve A -> +Next Curve -> Curve B -> Commit", cx + 135, by2 + 12, size=10, color=COL_TEXT_DIM, align="CENTER")
            _draw_pill_button(shader, "n_commit", "Commit", sx2 + sw2 - 132, by2 + 5, 64, 26, "NURBS_COMMIT", True, accent=grn, accent_soft=grn_soft)
            _draw_pill_button(shader, "n_clear", "Clear", sx2 + sw2 - 62, by2 + 5, 52, 26, "NURBS_COMMIT", False, accent=COL_CUT, accent_soft=COL_CUT_SOFT)

        elif cv == "N2":
            cx = sx2 + 10
            _draw_pill_button(shader, "n2_prof", f"Prof: {STATE.n2_profile} (T)", cx, by2 + 5, 128, 26, "N2_PROFILE", None, active=True, accent=vio, accent_soft=vio_soft)
            cx += 134
            _draw_pill_button(shader, "n2r_m", "-", cx, by2 + 5, 24, 26, "N2_RADIUS", -0.10)
            _draw_text(f"Rad:{STATE.n2_radius:.2f}", cx + 56, by2 + 12, size=11, color=COL_TEXT, align="CENTER")
            _draw_pill_button(shader, "n2r_p", "+", cx + 88, by2 + 5, 24, 26, "N2_RADIUS", +0.10)
            cx += 120
            _draw_pill_button(shader, "n2t_m", "-", cx, by2 + 5, 24, 26, "N2_TAPER", -0.15)
            _draw_text(f"Taper:{int(STATE.n2_taper*100)}%", cx + 62, by2 + 12, size=11, color=COL_TEXT, align="CENTER")
            _draw_pill_button(shader, "n2t_p", "+", cx + 100, by2 + 5, 24, 26, "N2_TAPER", +0.15)
            _draw_pill_button(shader, "n_commit", "Commit", sx2 + sw2 - 132, by2 + 5, 64, 26, "NURBS_COMMIT", True, accent=grn, accent_soft=grn_soft)
            _draw_pill_button(shader, "n_clear", "Clear", sx2 + sw2 - 62, by2 + 5, 52, 26, "NURBS_COMMIT", False, accent=COL_CUT, accent_soft=COL_CUT_SOFT)

        elif cv == "N3":
            cx = sx2 + 10
            _draw_pill_button(shader, "n3_spawn", "Spawn Patch", cx, by2 + 5, 96, 26, "N3_SPAWN", None, accent=amb, accent_soft=amb_soft)
            cx += 102
            _draw_pill_button(shader, "n3r_m", "-", cx, by2 + 5, 24, 26, "N3_RES", -1)
            _draw_text(f"Net:{STATE.n3_res}x{STATE.n3_res}", cx + 56, by2 + 12, size=11, color=amb, align="CENTER")
            _draw_pill_button(shader, "n3r_p", "+", cx + 88, by2 + 5, 24, 26, "N3_RES", +1)
            cx += 118
            pin_lbl = "Border: PINNED" if STATE.n3_pin_border else "Border: FREE"
            _draw_pill_button(shader, "n3_pin", pin_lbl, cx, by2 + 5, 108, 26, "N3_PIN_BORDER", None, active=STATE.n3_pin_border, accent=COL_GOLD, accent_soft=COL_GOLD_SOFT)
            cx += 114
            _draw_text("Drag CV · Shift+Drag row", cx + 48, by2 + 12, size=10, color=COL_TEXT_DIM, align="CENTER")
            _draw_pill_button(shader, "n_commit", "Commit", sx2 + sw2 - 132, by2 + 5, 64, 26, "NURBS_COMMIT", True, accent=grn, accent_soft=grn_soft)
            _draw_pill_button(shader, "n_clear", "Clear", sx2 + sw2 - 62, by2 + 5, 52, 26, "NURBS_COMMIT", False, accent=COL_CUT, accent_soft=COL_CUT_SOFT)

        else:
            eset = curve_ops.get_edge_round_settings(cobj)
            _draw_pill_button(shader, "eseg_dec", "-", sx2 + 10, by2 + 5, 24, 26, "EDGE_SETTING", ("segments", -1))
            _draw_text(f"Segs:{eset['segments']}", sx2 + 66, by2 + 12, size=11, color=COL_TEXT, align="CENTER")
            _draw_pill_button(shader, "eseg_inc", "+", sx2 + 98, by2 + 5, 24, 26, "EDGE_SETTING", ("segments", +1))
            _draw_pill_button(shader, "eprof_dec", "-", sx2 + 130, by2 + 5, 24, 26, "EDGE_SETTING", ("profile", -0.10))
            _draw_text(f"Prof:{eset['profile']:.2f}", sx2 + 188, by2 + 12, size=11, color=COL_TEXT, align="CENTER")
            _draw_pill_button(shader, "eprof_inc", "+", sx2 + 222, by2 + 5, 24, 26, "EDGE_SETTING", ("profile", +0.10))
            _draw_text("Drag edge: Width · Shift+Click: 3-edge corner · RMB: Un-Bevel", sx2 + 455, by2 + 12, size=11, color=COL_TEXT_DIM, align="CENTER")

    elif STATE.tool_mode == "PREFAB":
        from . import prefab_ops
        items = prefab_ops.list_prefabs()
        pf_accent = (0.24, 0.96, 0.72, 1.0)
        pf_soft = (0.18, 0.78, 0.56, 0.28)
        sw = 560.0
        sx = (region_w - sw) * 0.5
        _draw_rounded_rect(shader, sx, by, sw, 38.0, 10.0, COL_GLASS_ALT, pf_accent, 1.2)
        cx = sx + 10
        _draw_pill_button(shader, "pf_save", "+ Save Sel", cx, by + 5, 86, 28, "SAVE_PREFAB", None, accent=pf_accent, accent_soft=pf_soft)
        cx += 92
        scale_lbl = "Fit Grid (T)" if STATE.prefab_fit_grid else "Native (T)"
        _draw_pill_button(shader, "pf_scale", scale_lbl, cx, by + 5, 92, 28, "TOGGLE_PREFAB_SCALE", None, active=STATE.prefab_fit_grid, accent=pf_accent, accent_soft=pf_soft)
        cx += 98
        if not items:
            _draw_text("Select blocks -> click '+ Save Prefab' to add to library", cx + 10, by + 13, size=11, color=COL_TEXT_DIM)
        else:
            _draw_pill_button(shader, "pf_prev", "<", cx, by + 5, 28, 28, "PREFAB_STEP", -1)
            cx += 34
            active_pf = prefab_ops.get_active_prefab()
            lbl = f"{active_pf['name']} ({len(active_pf.get('blocks', []))} blk)  [{STATE.prefab_index + 1}/{len(items)}]"
            _draw_rounded_rect(shader, cx, by + 5, 224, 28, 8.0, (0.07, 0.11, 0.14, 0.9), pf_accent, 1.0)
            _draw_text(lbl, cx + 112, by + 14, size=11, color=pf_accent, align="CENTER")
            cx += 230
            _draw_pill_button(shader, "pf_next", ">", cx, by + 5, 28, 28, "PREFAB_STEP", +1)
            cx += 34
            _draw_pill_button(shader, "pf_del", "Del", cx, by + 5, 42, 28, "DELETE_PREFAB", None, accent=COL_CUT, accent_soft=COL_CUT_SOFT)

    elif STATE.tool_mode == "LINE":
        sw = 270.0
        sx = (region_w - sw) * 0.5
        _draw_rounded_rect(shader, sx, by, sw, 38.0, 10.0, COL_GLASS_ALT, COL_CYAN, 1.2)
        lbl = "Line: AUTO-SLOPE (T)" if STATE.line_auto_slope else "Line: STEPPED (T)"
        _draw_pill_button(shader, "line_slope_toggle", lbl, sx + 10, by + 5, 178, 28, "TOGGLE_LINE_SLOPE", None, active=STATE.line_auto_slope)
        _draw_pill_button(shader, "line_cancel", "Reset", sx + 194, by + 5, 66, 28, "LINE_RESET", None)

    elif STATE.tool_mode == "SHAPE":
        # Row 1: 7 Parametric Shape Generators (BOX, CIRCLE, POLY, STAR, CROSS, COG, SPIRAL)
        types = [("BOX", 46), ("CIRCLE", 58), ("POLY", 50), ("STAR", 50), ("CROSS", 56), ("COG", 46), ("SPIRAL", 58)]
        row1_w = sum(w for _, w in types) + (len(types) - 1) * 5 + 20
        sx1 = (region_w - row1_w) * 0.5
        _draw_rounded_rect(shader, sx1, by, row1_w, 36.0, 10.0, COL_GLASS_ALT, COL_CYAN, 1.2)
        cx = sx1 + 10
        for st, w in types:
            _draw_pill_button(shader, f"stype_{st}", st, cx, by + 4, w, 28, "SET_SHAPE_TYPE", st, active=(STATE.shape_type == st))
            cx += w + 5

        # Row 2: Outline/Solid + Live Parameter Controls (Teeth / Sides / Points / Swirl / Arm)
        by2 = by - 42.0
        row2_w = 430.0
        sx2 = (region_w - row2_w) * 0.5
        _draw_rounded_rect(shader, sx2, by2, row2_w, 36.0, 10.0, COL_GLASS, COL_BORDER, 1.1)

        fill_lbl = "SOLID (T)" if STATE.shape_filled else "OUTLINE (T)"
        _draw_pill_button(shader, "shape_fill_toggle", fill_lbl, sx2 + 10, by2 + 4, 112, 28, "TOGGLE_SHAPE_FILL", None, active=STATE.shape_filled)

        px = sx2 + 130
        if STATE.shape_type in ("POLY", "STAR", "COG"):
            pname = {"POLY": "Sides", "STAR": "Points", "COG": "Teeth"}[STATE.shape_type]
            _draw_pill_button(shader, "param_dec", "-", px, by2 + 4, 28, 28, "SHAPE_PARAM", -1)
            _draw_text(f"{pname}: {STATE.shape_teeth}", px + 78, by2 + 12, size=12, color=COL_CYAN, align="CENTER")
            _draw_pill_button(shader, "param_inc", "+", px + 128, by2 + 4, 28, 28, "SHAPE_PARAM", +1)
        elif STATE.shape_type == "SPIRAL":
            _draw_pill_button(shader, "param_dec", "-", px, by2 + 4, 28, 28, "SHAPE_PARAM", -1)
            _draw_text(f"Swirl: {STATE.shape_swirl:.1f}", px + 78, by2 + 12, size=12, color=COL_CYAN, align="CENTER")
            _draw_pill_button(shader, "param_inc", "+", px + 128, by2 + 4, 28, 28, "SHAPE_PARAM", +1)
        elif STATE.shape_type == "CROSS":
            _draw_pill_button(shader, "param_dec", "-", px, by2 + 4, 28, 28, "SHAPE_PARAM", -1)
            _draw_text(f"Arm: {STATE.shape_arm + 1}", px + 78, by2 + 12, size=12, color=COL_CYAN, align="CENTER")
            _draw_pill_button(shader, "param_inc", "+", px + 128, by2 + 4, 28, 28, "SHAPE_PARAM", +1)
        elif STATE.shape_type == "BOX" and not STATE.shape_filled:
            _draw_pill_button(shader, "param_dec", "-", px, by2 + 4, 28, 28, "SHAPE_PARAM", -1)
            _draw_text(f"Wall: {STATE.shape_wall}", px + 78, by2 + 12, size=12, color=COL_CYAN, align="CENTER")
            _draw_pill_button(shader, "param_inc", "+", px + 128, by2 + 4, 28, 28, "SHAPE_PARAM", +1)
        else:
            _draw_text(f"R={STATE.shape_radius_cells}  ([ / ] param)", px + 78, by2 + 12, size=11, color=COL_TEXT_DIM, align="CENTER")

        _draw_pill_button(shader, "shape_cancel", "Reset", sx2 + row2_w - 76, by2 + 4, 66, 28, "SHAPE_RESET", None)


def _draw_radial_cycle_wheel(shader):
    """Animated translucent radial wheel blooming around the hovered block when holding C."""
    if STATE.radial_anim <= 0.01:
        return

    t = STATE.radial_anim
    cx, cy = STATE.radial_center_2d
    outer_r = 96.0 * t
    inner_r = 34.0 * t
    n = len(shapes.SHAPE_ORDER)

    # Compute hovered wedge from mouse angle
    mx, my = STATE.mouse_2d
    dx, dy = mx - cx, my - cy
    dist = math.hypot(dx, dy)
    if dist > inner_r * 0.6:
        ang = math.atan2(dy, dx)
        if ang < 0:
            ang += 2.0 * math.pi
        STATE.radial_hover_idx = int((ang / (2.0 * math.pi)) * n) % n
    else:
        STATE.radial_hover_idx = -1

    # Draw backdrop disc
    segs = 36
    tris = []
    for i in range(segs):
        a0 = 2.0 * math.pi * i / segs
        a1 = 2.0 * math.pi * (i + 1) / segs
        tris.append((cx, cy))
        tris.append((cx + math.cos(a0) * outer_r, cy + math.sin(a0) * outer_r))
        tris.append((cx + math.cos(a1) * outer_r, cy + math.sin(a1) * outer_r))
    batch = batch_for_shader(shader, "TRIS", {"pos": tris})
    shader.bind()
    shader.uniform_float("color", (0.05, 0.07, 0.10, 0.84 * t))
    batch.draw(shader)

    # Highlight hovered wedge + draw icons
    for idx, sh_id in enumerate(shapes.SHAPE_ORDER):
        a0 = 2.0 * math.pi * idx / n
        a1 = 2.0 * math.pi * (idx + 1) / n
        amid = (a0 + a1) * 0.5
        is_hov = (idx == STATE.radial_hover_idx)

        if is_hov:
            wtris = []
            wsegs = 8
            for k in range(wsegs):
                ka0 = a0 + (a1 - a0) * (k / wsegs)
                ka1 = a0 + (a1 - a0) * ((k + 1) / wsegs)
                p_in0 = (cx + math.cos(ka0) * inner_r, cy + math.sin(ka0) * inner_r)
                p_out0 = (cx + math.cos(ka0) * outer_r, cy + math.sin(ka0) * outer_r)
                p_out1 = (cx + math.cos(ka1) * outer_r, cy + math.sin(ka1) * outer_r)
                p_in1 = (cx + math.cos(ka1) * inner_r, cy + math.sin(ka1) * inner_r)
                wtris.extend([p_in0, p_out0, p_out1, p_in0, p_out1, p_in1])
            batch = batch_for_shader(shader, "TRIS", {"pos": wtris})
            shader.bind()
            shader.uniform_float("color", (0.16, 0.82, 1.0, 0.34 * t))
            batch.draw(shader)

        # Icon positioned at mid radius
        ir = (inner_r + outer_r) * 0.52
        ix = cx + math.cos(amid) * ir - 13.0 * t
        iy = cy + math.sin(amid) * ir - 13.0 * t
        col = (1.0, 1.0, 1.0, t) if is_hov else (0.72, 0.82, 0.92, 0.9 * t)
        _draw_shape_icon(shader, sh_id, ix, iy, 26.0 * t, col, line_width=1.8 if is_hov else 1.3)

    # Center label
    center_lbl = shapes.SHAPE_META[shapes.SHAPE_ORDER[STATE.radial_hover_idx]]["short"] if STATE.radial_hover_idx >= 0 else "CYCLE"
    _draw_text(center_lbl, cx, cy - 5, size=11, color=(0.25, 0.92, 1.0, t), align="CENTER")


def _draw_color_palette_bar(shader, region_w):
    """Bottom Tabbed Material Bar: [Colors (20)] or [Textures (auto-loaded from textures/ folder)]."""
    from . import voxel_ops, texture_ops
    bar_h = 36.0
    by = 48.0

    if STATE.mat_bar_tab == "COLOR":
        swatches = voxel_ops.COLOR_SWATCHES
        sw_size = 22.0
        gap = 4.0
        n = len(swatches)
        bar_w = 114.0 + n * sw_size + (n - 1) * gap + 18.0
        bx = (region_w - bar_w) * 0.5
        _draw_rounded_rect(shader, bx, by, bar_w, bar_h, 10.0, COL_GLASS, COL_BORDER, 1.1)
        _draw_pill_button(shader, "tab_col", "Colors", bx + 8, by + 5, 50, 26, "MAT_TAB", "COLOR", active=True)
        _draw_pill_button(shader, "tab_tex", "Tex", bx + 62, by + 5, 42, 26, "MAT_TAB", "TEXTURE", active=False)

        start_x = bx + 114.0
        for i, (cname, rgba, _m, _r) in enumerate(swatches):
            sx = start_x + i * (sw_size + gap)
            sy = by + 7.0
            bid = f"color_{i}"
            hv = _register_btn(bid, sx, sy, sw_size, sw_size, "SET_COLOR", i)
            active = (STATE.active_texture_index < 0 and STATE.color_index == i)
            grow = hv * 2.5 + (1.5 if active else 0.0)
            border = (1.0, 1.0, 1.0, 1.0) if active else ((0.8, 0.9, 1.0, 0.9) if hv > 0.1 else (0.15, 0.2, 0.25, 0.8))
            _draw_rounded_rect(shader, sx - grow * 0.5, sy - grow * 0.5, sw_size + grow, sw_size + grow, 5.0, rgba, border, 2.0 if active else 1.1)
            if hv > 0.2:
                _draw_text(cname, sx + sw_size * 0.5, sy + sw_size + 7.0, size=11, color=(1.0, 1.0, 1.0, hv), align="CENTER")
    else:
        tex_items = texture_ops.list_textures()
        vis_items = tex_items[:7]
        pill_w = 88.0
        bar_w = max(460.0, 248.0 + len(vis_items) * (pill_w + 5.0))
        bx = (region_w - bar_w) * 0.5
        _draw_rounded_rect(shader, bx, by, bar_w, bar_h, 10.0, COL_GLASS, COL_CYAN, 1.1)
        _draw_pill_button(shader, "tab_col", "Colors", bx + 8, by + 5, 50, 26, "MAT_TAB", "COLOR", active=False)
        _draw_pill_button(shader, "tab_tex", "Tex", bx + 62, by + 5, 42, 26, "MAT_TAB", "TEXTURE", active=True)

        cx = bx + 112.0
        for i, (label, _fp) in enumerate(vis_items):
            _draw_pill_button(shader, f"tex_{i}", label, cx, by + 5, pill_w, 26, "SET_TEXTURE", i, active=(STATE.active_texture_index == i))
            cx += pill_w + 5.0
        _draw_pill_button(shader, "tex_folder", "+ Folder", bx + bar_w - 130, by + 5, 62, 26, "OPEN_TEX_DIR", None, accent=COL_GOLD, accent_soft=COL_GOLD_SOFT)
        _draw_pill_button(shader, "tex_reload", "Reload", bx + bar_w - 64, by + 5, 56, 26, "RELOAD_TEX", None)


def _draw_bottom_hints_and_toast(shader, region_w):
    if STATE.tool_mode == "LINE":
        hint = "LMB: Set Start / End  |  T: Stepped / Auto-Slope  |  +/-: Grid Step  |  Tab: Solid/Cut  |  MMB: Orbit"
    elif STATE.tool_mode == "SELECT":
        hint = "Click / Shift+Click: Select Blocks  |  W / S: Push/Pull Extrude & Subtract  |  C: Cycle Shape  |  MMB: Orbit"
    else:
        hint = "LMB: Place  |  RMB: Erase  |  Hold C: Cycle Block  |  Shift+Click: Multi-Select  |  Q/E/R: Rot 90°  |  +/-: Grid  |  Tab: Solid/Cut"

    bar_w = min(region_w - 32.0, 860.0)
    bx = (region_w - bar_w) * 0.5
    by = 14.0
    _draw_rounded_rect(shader, bx, by, bar_w, 30.0, 9.0, (0.05, 0.07, 0.10, 0.78), COL_BORDER, 1.0)
    _draw_text(hint, region_w * 0.5, by + 10.0, size=11, color=COL_TEXT_DIM, align="CENTER")

    # Floating toast feedback pill
    if STATE.toast_time > 0.0 and STATE.toast_text:
        alpha = min(1.0, STATE.toast_time * 2.0)
        tw = max(180.0, len(STATE.toast_text) * 8.2 + 32.0)
        tx = (region_w - tw) * 0.5
        ty = 96.0
        _draw_rounded_rect(shader, tx, ty, tw, 30.0, 9.0, (0.06, 0.10, 0.15, 0.90 * alpha), (0.20, 0.86, 1.0, 0.85 * alpha), 1.3)
        _draw_text(STATE.toast_text, region_w * 0.5, ty + 10.0, size=12, color=(0.95, 0.99, 1.0, alpha), align="CENTER")


def _draw_curve_inspector(shader, region_w, region_h):
    """
    Right-side Glassmorphic CURVE & TOPOLOGY Inspector.
    Appears automatically when 1+ blocks are selected so you can turn Cubes into
    Spheres, Cylinders, Capsules, or sleek spline-deformed hulls with Pen-Tool handles!
    """
    if not STATE.selected_names:
        return

    from . import curve_ops, voxel_ops
    objs = voxel_ops.get_selected_voxels()
    if not objs:
        return
    p = curve_ops.get_curve_params(objs[0])

    pw = 216.0
    ph = 472.0
    px = region_w - pw - 16.0
    py = (region_h - ph) * 0.5

    _draw_rounded_rect(shader, px, py, pw, ph, 12.0, COL_GLASS, COL_CYAN, 1.2)
    y = py + ph - 24.0
    _draw_text("CURVE & TOPOLOGY", px + pw * 0.5, y, size=12, color=COL_CYAN, align="CENTER")

    # 1. Fuse Hull button (highlighted when 2+ blocks selected)
    y -= 34.0
    fuse_lbl = f"Fuse {len(objs)} Blocks" if len(objs) > 1 else "Single Block"
    _draw_pill_button(shader, "curve_fuse", fuse_lbl, px + 10, y, pw - 20, 26, "CURVE_PRESET", "FUSE", active=(len(objs) > 1), accent=COL_GOLD, accent_soft=COL_GOLD_SOFT)

    # 2. 1-Click Shape Constraint Presets (Sphere/Capsule, Cyl Z/X/Y, Hard Bevel, Reset)
    y -= 32.0
    _draw_pill_button(shader, "pre_sphere", "Sphere / Capsule", px + 10, y, pw - 20, 26, "CURVE_PRESET", "SPHERE_CAPSULE")
    y -= 31.0
    bw3 = (pw - 28) / 3.0
    _draw_pill_button(shader, "pre_cylz", "Cyl Z", px + 10, y, bw3, 25, "CURVE_PRESET", "CYL_Z", active=(p["subdiv"] > 0 and p["z_sharp"] > 0.8 and p["cyl_axis"] == "Z"))
    _draw_pill_button(shader, "pre_cylx", "Cyl X", px + 14 + bw3, y, bw3, 25, "CURVE_PRESET", "CYL_X", active=(p["subdiv"] > 0 and p["z_sharp"] > 0.8 and p["cyl_axis"] == "X"))
    _draw_pill_button(shader, "pre_cyly", "Cyl Y", px + 18 + bw3 * 2, y, bw3, 25, "CURVE_PRESET", "CYL_Y", active=(p["subdiv"] > 0 and p["z_sharp"] > 0.8 and p["cyl_axis"] == "Y"))
    y -= 31.0
    bw2 = (pw - 24) * 0.5
    _draw_pill_button(shader, "pre_bevel", "Hard Bevel", px + 10, y, bw2, 25, "CURVE_PRESET", "HARD_BEVEL")
    _draw_pill_button(shader, "pre_reset", "Reset Box", px + 14 + bw2, y, bw2, 25, "CURVE_PRESET", "RESET_BOX")

    # 3. Live Numeric Constraint Steppers
    def _stepper_row(row_y, bid, label, val_str, param, step):
        _draw_text(label, px + 12, row_y + 7, size=11, color=COL_TEXT_DIM)
        _draw_pill_button(shader, f"{bid}_m", "-", px + pw - 96, row_y, 24, 24, "CURVE_ADJ", (param, -step))
        _draw_text(val_str, px + pw - 52, row_y + 7, size=11, color=COL_TEXT, align="CENTER")
        _draw_pill_button(shader, f"{bid}_p", "+", px + pw - 34, row_y, 24, 24, "CURVE_ADJ", (param, +step))

    y -= 34.0
    _stepper_row(y, "subdiv", "Smooth", str(p["subdiv"]), "subdiv", 1)
    y -= 30.0
    _stepper_row(y, "bevel", "Bevel", f"{p['bevel']:.2f}", "bevel", 0.02)
    y -= 30.0
    _stepper_row(y, "zsharp", "Cap Sharp", f"{int(p['z_sharp']*100)}%", "z_sharp", 0.25)
    y -= 30.0
    _stepper_row(y, "xysharp", "Side Sharp", f"{int(p['xy_sharp']*100)}%", "xy_sharp", 0.25)
    y -= 30.0
    _stepper_row(y, "taper", "Pipe Taper", f"{int(p['taper']*100):+d}%", "taper", 0.15)

    # 4. Interactive 3D Pen-Tool Corner Handles Toggle
    y -= 36.0
    pen_lbl = "Corner Pins: ON (P)" if STATE.pen_handles_active else "Corner Pins: OFF (P)"
    _draw_pill_button(
        shader, "toggle_pen", pen_lbl, px + 10, y, pw - 20, 26, "TOGGLE_PEN", None,
        active=STATE.pen_handles_active,
        accent=(0.68, 0.45, 1.0, 1.0),
        accent_soft=(0.56, 0.34, 0.92, 0.30),
    )

    # 5. Multi-Axis Bézier Curve Cage (Car Hood / Compound Spline)
    y -= 34.0
    cage_lbl = "Curve Cage: ON" if STATE.cage_active else "Curve Cage (2-Axis)"
    _draw_pill_button(
        shader, "init_cage", cage_lbl, px + 10, y, pw - 20, 28, "TOGGLE_CAGE", None,
        active=STATE.cage_active,
        accent=COL_CYAN,
        accent_soft=COL_CYAN_SOFT,
    )

    if STATE.cage_active and STATE.cage_obj_name:
        import bpy
        cobj = bpy.data.objects.get(STATE.cage_obj_name)
        if cobj is not None:
            y -= 30.0
            lock_lbl = "Pins: Edges Locked" if cobj.get("vb_cage_lock_edges", 1) else "Pins: Corners Only"
            _draw_pill_button(shader, "cage_lock", lock_lbl, px + 10, y, pw - 20, 24, "CAGE_OPT", "LOCK_EDGES", active=bool(cobj.get("vb_cage_lock_edges", 1)), accent=COL_GOLD, accent_soft=COL_GOLD_SOFT)
            y -= 28.0
            prol_lbl = "Blend: Top -> Down" if cobj.get("vb_cage_prolif_down", 1) else "Blend: Full Volume"
            _draw_pill_button(shader, "cage_prol", prol_lbl, px + 10, y, pw - 80, 24, "CAGE_OPT", "PROLIF", active=bool(cobj.get("vb_cage_prolif_down", 1)))
            _draw_pill_button(shader, "cage_rst", "Flat", px + pw - 64, y, 54, 24, "CAGE_OPT", "RESET")


def draw_2d_callback():
    if not STATE.active:
        return

    import bpy
    region = bpy.context.region
    if not region:
        return

    STATE.hud_buttons.clear()
    gpu.state.blend_set("ALPHA")
    shader = _get_shader()

    _draw_top_bar(shader, region.width, region.height)
    _draw_left_palette(shader, region.height)
    _draw_context_strip(shader, region.width, region.height)
    _draw_curve_inspector(shader, region.width, region.height)
    _draw_radial_cycle_wheel(shader)

    # 2D Box Marquee selection rectangle
    if STATE.marquee_active:
        x0, y0 = STATE.marquee_start
        x1, y1 = STATE.marquee_end
        rx, ry = min(x0, x1), min(y0, y1)
        rw, rh = abs(x1 - x0), abs(y1 - y0)
        if rw > 2 and rh > 2:
            _draw_rounded_rect(shader, rx, ry, rw, rh, 4.0, (1.0, 0.82, 0.24, 0.16), COL_GOLD, 1.8)

    _draw_color_palette_bar(shader, region.width)
    _draw_bottom_hints_and_toast(shader, region.width)

    # Unified Single-UI Right Drawer (Parts 159k | Generators | ForgeKit CAD) — zero layered second window!
    if STATE.right_drawer:
        from . import unified_drawer as ud
        img_shader = gpu.shader.from_builtin("IMAGE")
        ud.draw_embedded_right_drawer(shader, img_shader, region.width, region.height, STATE.right_drawer)
    else:
        STATE.right_drawer_rect = (0.0, 0.0, 0.0, 0.0)

    gpu.state.line_width_set(1.0)
    gpu.state.blend_set("NONE")
