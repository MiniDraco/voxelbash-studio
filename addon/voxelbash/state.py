"""
Central runtime state & smooth animation manager for VoxelBash.
"""

import time
from mathutils import Vector, Euler, Matrix
from . import shapes

def fmt_grid_size(val: float) -> str:
    """Format infinite grid sizes cleanly across km, m, cm, mm."""
    if val >= 1000.0:
        km = val / 1000.0
        return f"{int(round(km))}km" if abs(km - round(km)) < 1e-3 else f"{km:.1f}km"
    if val >= 1.0:
        return f"{int(round(val))}m" if abs(val - round(val)) < 1e-4 else f"{val:.2f}m".rstrip("0").rstrip(".")
    if val >= 0.01:
        return f"{val:.3f}m".rstrip("0").rstrip(".")
    mm = val * 1000.0
    return f"{mm:.2f}mm".rstrip("0").rstrip(".")


class VoxelBashState:
    def __init__(self):
        self.active = False

        # Infinite Grid Ladder: size = (grid_divisor ** grid_power) meters
        self.grid_divisor = 2   # 2 (÷2) or 3 (÷3)
        self.grid_power = 0     # 0 -> 1.0m; +1 -> 2m/3m; -1 -> 0.5m/0.33m; unbounded!
        self.grid_morph_t = 1.0
        self.grid_morph_dir = 0
        self.grid_prev_size = 1.0

        # Active tool mode: 'PLACE', 'LINE', 'SHAPE', 'CURVE', 'PREFAB', 'SELECT', 'KITBASH'
        self.tool_mode = "PLACE"
        # Unified single-UI Right Drawer: '' (closed) | 'parts' | 'generators' | 'cad'
        self.right_drawer = ""
        self.right_drawer_rect = (0.0, 0.0, 0.0, 0.0)

        # Active shape & Solid/Cut mode
        self.shape_index = 0
        self.cut_mode = False  # False = SOLID, True = CUT (Boolean)

        # Ghost orientation (Euler in 90-deg steps) & flip
        self.rot_steps = [0, 0, 0]  # [rx, ry, rz] in 90-degree increments
        self.flipped = False

        # Live ghost transform + Build-on-Slope alignment
        self.ghost_valid = False
        self.ghost_pos = Vector((0.0, 0.0, 0.5))
        self.ghost_normal = Vector((0.0, 0.0, 1.0))
        self.ghost_slope_rot = None   # 4x4 Matrix when hovering a 45-deg slope face!
        self.slope_align = True       # Build flush ON 45-deg slopes!
        self.hovered_obj_name = None

        # Micro-animations (timestamps & normalized progress)
        self.last_time = time.perf_counter()
        self.pulse_pos = None
        self.pulse_time = 0.0
        self.pulse_color = (0.2, 0.9, 1.0)

        # Rotation axis flash animation
        self.rot_flash_axis = None  # 'X', 'Y', 'Z'
        self.rot_flash_time = 0.0

        # Radial cycle wheel (hold C over a block)
        self.radial_open = False
        self.radial_center_2d = (0.0, 0.0)
        self.radial_target_obj = None
        self.radial_anim = 0.0  # 0 -> 1 bloom
        self.radial_hover_idx = -1

        # Shift multi-selection & Interactive Ghost Push/Pull state
        self.select_tool = "CLICK"  # 'CLICK', 'BOX', 'LOOP', 'PLANE', 'OBJECT'
        self.marquee_active = False
        self.marquee_start = (0.0, 0.0)
        self.marquee_end = (0.0, 0.0)
        self.selected_names = []  # ordered list of object names
        self.push_pull_normal = Vector((0.0, 0.0, 1.0))
        self.extrude_both_sides = False  # True = extrude +N and -N simultaneously
        self.extrude_dragging = False
        self.extrude_drag_origin_2d = (0.0, 0.0)
        self.extrude_drag_steps = 0  # >0 extrude layers, <0 subtract
        self.push_pull_count = 0
        self.push_pull_feedback_time = 0.0
        self.push_pull_feedback_text = ""

        # Voxel Line tool state
        self.line_start = None  # Vector or None
        self.line_end = None    # Vector or None
        self.line_auto_slope = True
        self.line_preview_cells = []  # list of (pos_vec, shape_id, rot_matrix)

        # Unified Parametric Shape Tool state (BOX, CIRCLE, POLY, STAR, CROSS, COG, SPIRAL)
        self.shape_type = "CIRCLE"
        self.shape_filled = False  # False = OUTLINE/HOLLOW, True = SOLID (filled)
        self.shape_teeth = 8       # Poly sides (3..16), Star points (3..16), Cog teeth (4..24)
        self.shape_swirl = 2.0     # Spiral turns (0.5..6.0)
        self.shape_arm = 1         # Cross arm half-thickness (0..4)
        self.shape_wall = 1        # Hollow Box wall thickness in blocks (1..6)

        # Color Palette & Texture Drawer state
        self.color_index = 0          # Active swatch index in COLOR_SWATCHES (20 colors!)
        self.active_texture_index = -1  # -1 = use Color swatch, >=0 = use Texture from textures/
        self.mat_bar_tab = "COLOR"    # 'COLOR' or 'TEXTURE'

        # SELECT double-click, drag-marquee, and 3D Move Gizmo state
        self.select_press_2d = None
        self.select_last_click_time = 0.0
        self.select_last_click_obj = None
        self.move_gizmo_hover = None   # 'X', 'Y', 'Z', or None
        self.move_gizmo_drag = None    # (axis, start_mx, start_my, start_positions_dict, centroid_3d) or None

        self.shape_origin = None   # Vector or None
        self.shape_end = None      # Vector or None
        self.shape_radius_cells = 0
        self.shape_preview_cells = []  # list of (pos_vec, shape_id, rot_matrix)
        self.circle_smooth_cyl_radius = 0.0  # > 0 when previewing a true smooth multi-cell cylinder

        # Persistent Cross-Scene Prefab Library state
        self.prefab_index = 0
        self.prefab_fit_grid = False  # False = Native Scale, True = Fit to Active Grid

        # Live Symmetry / Mirroring state (X, Y, Z)
        self.mirror_x = False
        self.mirror_y = False
        self.mirror_z = False
        self.mirror_center = Vector((0.0, 0.0, 0.0))

        # Dedicated Top-Level CURVE Tool state (Re-editable 3-Axis Multi-Anchor Splines)
        self.pen_handles_active = False
        self.pen_hovered = None       # (obj_name, vidx, wpos, cval) or None
        self.pen_dragging = None      # (obj_name, vidx, start_wpos) or None

        self.cage_active = False
        self.cage_obj_name = None
        self.curve_version = "N1"     # 'N1' (2-Curve Loft), 'N2' (Sweep Rail), 'N3' (UV NURBS Patch), 'EDGE' (ReBevel Edge Round)
        self.curve_snap = True        # Toggleable sub-grid snapping for all NURBS tools (S key!)
        self.nurbs_segs = 18          # Surface/spline resolution
        self.nurbs_thickness = 0.25   # Solid shell thickness for N1 Loft & N3 Patch
        self.nurbs_live_obj_name = None

        # N1: 2-Curve Loft state
        self.n1_curves = [[]]         # list of curves, each a list of 3D Vector control points
        self.n1_active_curve = 0

        # N2: Sweep Rail state
        self.n2_rail = []             # list of 3D Vector rail control points
        self.n2_profile = "ROUND"     # 'ROUND', 'SQUARE', 'WING', 'HOLLOW'
        self.n2_radius = 0.45
        self.n2_taper = 1.0           # end radius multiplier (0.2 = sharp tip, 1.0 = uniform, 1.6 = flared nozzle)

        # N3: Multi-Face Exposed UV NURBS Patch state
        self.n3_res = 4               # 3x3, 4x4, or 5x5 control net per exposed face
        self.n3_patches = []          # list of {"face": str, "cvs": [[Vector, ...], ...]}
        self.n3_pin_border = True     # Lock outer border CVs flush to voxel grid

        # Alt+LMB / Alt+Shift+LMB / Alt+RMB Camera Navigation state (broken MMB workaround!)
        self.cam_nav_mode = None      # 'ORBIT', 'PAN', 'ZOOM', or None
        self.cam_nav_last_2d = (0.0, 0.0)

        self.cage_edit_axis = "X"
        self.cage_hovered_handle = None
        self.cage_dragging_handle = None
        self.edge_selected_indices = set()

        # HUD interactive state (smooth hover values per button id)
        self.mouse_2d = (0.0, 0.0)
        self.hud_buttons = []  # populated each frame: list of dicts
        self.hover_amounts = {}  # button_id -> float [0..1]
        self.hovered_button_id = None
        self.toast_text = ""
        self.toast_time = 0.0

        # Clean UI state
        self.clean_ui_active = True

    @property
    def grid_size(self) -> float:
        return float(self.grid_divisor) ** float(self.grid_power)

    @property
    def sub_grid_size(self) -> float:
        return self.grid_size / float(self.grid_divisor)

    def toggle_grid_divisor(self):
        import math
        cur_val = self.grid_size
        self.grid_divisor = 3 if self.grid_divisor == 2 else 2
        # Pick nearest power in the new base so 1.0m stays exact
        self.grid_power = int(round(math.log(max(1e-6, cur_val), self.grid_divisor)))
        self.grid_morph_t = 0.0
        self.show_toast(f"Subdivision: ÷{self.grid_divisor}  (Grid {fmt_grid_size(self.grid_size)} | Sub {fmt_grid_size(self.sub_grid_size)})")

    @property
    def shape_id(self) -> str:
        return shapes.SHAPE_ORDER[self.shape_index]

    def get_rotation_matrix(self) -> Matrix:
        import math
        e = Euler((
            math.radians(self.rot_steps[0] * 90),
            math.radians(self.rot_steps[1] * 90),
            math.radians(self.rot_steps[2] * 90),
        ), 'XYZ')
        mat = e.to_matrix().to_4x4()
        if self.flipped:
            mat = mat @ Matrix.Scale(-1.0, 4, (1.0, 0.0, 0.0))
        if self.slope_align and self.ghost_slope_rot is not None:
            return self.ghost_slope_rot @ mat
        return mat

    def step_grid(self, delta: int):
        """
        Infinite grid stepping:
        delta = +1 -> coarser (×2 or ×3), delta = -1 -> finer (÷2 or ÷3).
        Clamped only at sane float precision (-14..+14: ~0.06mm to ~16km!).
        """
        new_pow = max(-14, min(14, self.grid_power + int(delta)))
        if new_pow != self.grid_power:
            self.grid_prev_size = self.grid_size
            self.grid_power = new_pow
            self.grid_morph_t = 0.0
            self.grid_morph_dir = delta
            self.show_toast(f"Grid: {fmt_grid_size(self.grid_size)}  (Sub: {fmt_grid_size(self.sub_grid_size)})")

    def rotate_axis(self, axis: str):
        idx = {"X": 0, "Y": 1, "Z": 2}[axis]
        self.rot_steps[idx] = (self.rot_steps[idx] + 1) % 4
        self.rot_flash_axis = axis
        self.rot_flash_time = 1.0

    def trigger_pulse(self, pos: Vector, color=(0.2, 0.9, 1.0)):
        self.pulse_pos = pos.copy()
        self.pulse_time = 1.0
        self.pulse_color = color

    def show_toast(self, text: str):
        self.toast_text = text
        self.toast_time = 1.8

    def tick(self):
        """Advance all 60fps animations smoothly."""
        now = time.perf_counter()
        dt = min(0.05, max(0.001, now - self.last_time))
        self.last_time = now

        # Grid morph ease
        if self.grid_morph_t < 1.0:
            self.grid_morph_t = min(1.0, self.grid_morph_t + dt * 4.5)

        # Placement pulse decay
        if self.pulse_time > 0.0:
            self.pulse_time = max(0.0, self.pulse_time - dt * 3.8)

        # Rotation flash decay
        if self.rot_flash_time > 0.0:
            self.rot_flash_time = max(0.0, self.rot_flash_time - dt * 3.2)

        # Radial wheel bloom
        target_rad = 1.0 if self.radial_open else 0.0
        self.radial_anim += (target_rad - self.radial_anim) * min(1.0, dt * 16.0)
        if not self.radial_open and self.radial_anim < 0.01:
            self.radial_anim = 0.0

        # Toast decay
        if self.toast_time > 0.0:
            self.toast_time = max(0.0, self.toast_time - dt)

        # Push/pull feedback decay
        if self.push_pull_feedback_time > 0.0:
            self.push_pull_feedback_time = max(0.0, self.push_pull_feedback_time - dt)

        # Smooth hover interpolation for all HUD buttons
        for btn in self.hud_buttons:
            bid = btn["id"]
            cur = self.hover_amounts.get(bid, 0.0)
            target = 1.0 if bid == self.hovered_button_id else 0.0
            self.hover_amounts[bid] = cur + (target - cur) * min(1.0, dt * 15.0)


# Global singleton state for the active session
STATE = VoxelBashState()
