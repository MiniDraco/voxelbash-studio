"""
60fps Interactive Modal Controller for VoxelBash Studio.
Connects mouse/keyboard input, HUD hit-testing, animations, and Blender navigation passthrough.
"""

import bpy
from .state import STATE
from . import shapes
from . import grid_renderer
from . import hud_renderer
from . import voxel_ops
from . import curve_ops
from . import nurbs_ops
from . import prefab_ops
from . import texture_ops
from . import unified_drawer as udrawer
from . import kitbash_studio as ks

_DRAW_HANDLE_3D = None
_DRAW_HANDLE_2D = None
_ACTIVE_OPERATOR = None


def stop_active_session():
    global _DRAW_HANDLE_3D, _DRAW_HANDLE_2D, _ACTIVE_OPERATOR
    STATE.active = False
    if _DRAW_HANDLE_3D is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_DRAW_HANDLE_3D, "WINDOW")
        except Exception:
            pass
        _DRAW_HANDLE_3D = None
    if _DRAW_HANDLE_2D is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_DRAW_HANDLE_2D, "WINDOW")
        except Exception:
            pass
        _DRAW_HANDLE_2D = None
    _ACTIVE_OPERATOR = None


def _hit_test_hud(mx, my):
    for btn in STATE.hud_buttons:
        x, y, w, h = btn["rect"]
        if x <= mx <= x + w and y <= my <= y + h:
            return btn
    return None


def _tag_redraw(context):
    for area in context.screen.areas:
        if area.type == "VIEW_3D":
            area.tag_redraw()


def _sync_infinite_clip_planes(context):
    """Dynamically adapt Blender's 3D Viewport clip_start / clip_end for infinite zoom & grid sizes!"""
    area, _reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if area and area.spaces and area.spaces.active:
        space = area.spaces.active
        dist = rv3d.view_distance if rv3d else STATE.grid_size * 10.0
        ref = min(STATE.grid_size, max(1e-4, dist * 0.05))
        space.clip_start = max(1e-4, min(0.5, ref * 0.02))
        space.clip_end = max(5000.0, max(STATE.grid_size, dist) * 200.0)


def _apply_alt_camera_nav(context, dx: float, dy: float):
    """Smooth Alt+LMB Orbit, Alt+Shift+LMB Pan, and Alt+RMB Zoom (for broken middle-mouse wheel!)."""
    from mathutils import Vector, Quaternion
    _area, _reg, rv3d = voxel_ops.get_active_view3d_region(context)
    if not rv3d:
        return
    mode = STATE.cam_nav_mode
    if mode == "ORBIT":
        # Turntable yaw around world Z + pitch around camera local X
        yaw = Quaternion((0.0, 0.0, 1.0), -dx * 0.007)
        q = yaw @ rv3d.view_rotation
        right = q @ Vector((1.0, 0.0, 0.0))
        pitch = Quaternion(right, dy * 0.007)
        rv3d.view_rotation = (pitch @ q).normalized()
    elif mode == "PAN":
        q = rv3d.view_rotation
        right = q @ Vector((1.0, 0.0, 0.0))
        up = q @ Vector((0.0, 1.0, 0.0))
        speed = max(0.0005, rv3d.view_distance * 0.0018)
        rv3d.view_location = rv3d.view_location - right * (dx * speed) - up * (dy * speed)
    elif mode == "ZOOM":
        factor = 1.0 - dy * 0.008
        rv3d.view_distance = max(1e-4, min(1e6, rv3d.view_distance * max(0.2, min(5.0, factor))))
        _sync_infinite_clip_planes(context)


class VOXELBASH_OT_StartStudio(bpy.types.Operator):
    """Launch the interactive 60fps VoxelBash Studio viewport mode."""
    bl_idname = "voxelbash.start_studio"
    bl_label = "VoxelBash Studio"

    _timer = None

    def invoke(self, context, event):
        global _DRAW_HANDLE_3D, _DRAW_HANDLE_2D, _ACTIVE_OPERATOR

        if STATE.active:
            return {"CANCELLED"}

        # Ensure we have a 3D View area
        if context.area is None or context.area.type != "VIEW_3D":
            self.report({"WARNING"}, "Run VoxelBash Studio from a 3D Viewport")
            return {"CANCELLED"}

        STATE.active = True
        _ACTIVE_OPERATOR = self

        # Apply sleek clean studio UI (without triggering screen_full_area mid-invoke)
        voxel_ops.apply_clean_viewport_ui(context, True, toggle_fullscreen=False)

        _DRAW_HANDLE_3D = bpy.types.SpaceView3D.draw_handler_add(
            grid_renderer.draw_3d_callback, (), "WINDOW", "POST_VIEW"
        )
        _DRAW_HANDLE_2D = bpy.types.SpaceView3D.draw_handler_add(
            hud_renderer.draw_2d_callback, (), "WINDOW", "POST_PIXEL"
        )

        self._timer = context.window_manager.event_timer_add(1.0 / 60.0, window=context.window)
        context.window_manager.modal_handler_add(self)
        voxel_ops.push_undo("VoxelBash Start")
        STATE.show_toast("VoxelBash Studio Ready  (+/- Grid · Hold C Cycle · Shift Push/Pull)")
        _tag_redraw(context)
        return {"RUNNING_MODAL"}

    def _finish(self, context, restore_blender_ui=False):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        stop_active_session()
        if restore_blender_ui:
            voxel_ops.apply_clean_viewport_ui(context, False)
        _tag_redraw(context)

    def _handle_hud_action(self, context, btn):
        act = btn["action"]
        pay = btn["payload"]
        if act == "GRID_STEP":
            STATE.step_grid(pay)
            _sync_infinite_clip_planes(context)
            if pay < 0:
                voxel_ops.auto_subdivide_on_step_down()
        elif act == "TOGGLE_GRID_DIV":
            STATE.toggle_grid_divisor()
        elif act == "SET_MODE":
            STATE.tool_mode = pay
            STATE.line_start = None
            STATE.line_preview_cells.clear()
            STATE.shape_origin = None
            ks._clear_ghost()
            STATE.shape_preview_cells.clear()
            STATE.circle_smooth_cyl_radius = 0.0
            if pay == "CURVE":
                if STATE.curve_version == "EDGE" and STATE.selected_names:
                    curve_ops.init_edge_round_object()
                elif STATE.curve_version == "N3" and not STATE.n3_patches:
                    nurbs_ops.n3_spawn_patch()
                else:
                    STATE.show_toast(f"NURBS CURVE ({STATE.curve_version}) — Click in 3D to draw & sculpt!")
            else:
                STATE.cage_active = False
                STATE.cage_dragging_handle = None
                STATE.show_toast(f"Mode: {pay}")
        elif act == "SET_CURVE_VER":
            STATE.curve_version = pay
            STATE.cage_dragging_handle = None
            STATE.cage_hovered_handle = None
            if pay == "EDGE":
                curve_ops.init_edge_round_object()
            elif pay == "N3":
                nurbs_ops.n3_spawn_patch()
            labels = {
                "N1": "N1 2-CURVE LOFT: Click Curve A pts -> +Next Curve -> Curve B pts -> Live Solid Skin!",
                "N2": "N2 SWEEP RAIL: Click 3D rail pts -> Live Swept Pipe/Beam/Wing!",
                "N3": "N3 NURBS PATCH: Drag UV CVs · Shift+Drag full row · Pin Border!",
                "EDGE": "EDGE ROUND: Drag outer edges · Shift+Click 3 edges for rounded corner!",
            }
            STATE.show_toast(labels.get(pay, pay))
        elif act == "TOGGLE_CURVE_SNAP":
            STATE.curve_snap = not STATE.curve_snap
            STATE.show_toast("NURBS Snap: ON (Sub-Grid)" if STATE.curve_snap else "NURBS Snap: OFF (Freeform)")
        elif act == "N1_NEXT":
            nurbs_ops.n1_next_curve()
        elif act == "NURBS_THICK":
            STATE.nurbs_thickness = max(0.0, min(2.0, round(STATE.nurbs_thickness + float(pay), 2)))
            if STATE.curve_version == "N1":
                nurbs_ops.n1_rebuild_mesh()
            elif STATE.curve_version == "N3":
                nurbs_ops.n3_rebuild_mesh()
            STATE.show_toast(f"Shell Thickness: {STATE.nurbs_thickness:.2f}m")
        elif act == "N2_PROFILE":
            order = ["ROUND", "SQUARE", "WING", "HOLLOW"]
            STATE.n2_profile = order[(order.index(STATE.n2_profile) + 1) % len(order)]
            nurbs_ops.n2_rebuild_mesh()
            STATE.show_toast(f"Sweep Profile: {STATE.n2_profile}")
        elif act == "N2_RADIUS":
            STATE.n2_radius = max(0.08, min(3.0, round(STATE.n2_radius + float(pay), 2)))
            nurbs_ops.n2_rebuild_mesh()
            STATE.show_toast(f"Sweep Radius: {STATE.n2_radius:.2f}m")
        elif act == "N2_TAPER":
            STATE.n2_taper = max(0.10, min(2.0, round(STATE.n2_taper + float(pay), 2)))
            nurbs_ops.n2_rebuild_mesh()
            STATE.show_toast(f"End Taper: {int(STATE.n2_taper * 100)}%")
        elif act == "N3_SPAWN":
            nurbs_ops.n3_spawn_patch()
        elif act == "N3_RES":
            nurbs_ops.n3_spawn_patch(res=max(3, min(5, STATE.n3_res + int(pay))))
        elif act == "N3_PIN_BORDER":
            STATE.n3_pin_border = not STATE.n3_pin_border
            STATE.show_toast("NURBS Border: PINNED" if STATE.n3_pin_border else "NURBS Border: FREE")
        elif act == "NURBS_COMMIT":
            if STATE.curve_version == "N1":
                nurbs_ops.n1_commit_or_clear(commit=bool(pay))
            elif STATE.curve_version == "N2":
                nurbs_ops.n2_commit_or_clear(commit=bool(pay))
            elif STATE.curve_version == "N3":
                nurbs_ops.n3_commit_or_clear(commit=bool(pay))
        elif act == "EDGE_SETTING":
            cobj = bpy.data.objects.get(STATE.cage_obj_name) if STATE.cage_obj_name else None
            curve_ops.adjust_edge_round_setting(cobj, pay[0], pay[1])
        elif act == "SET_SHAPE_TYPE":
            STATE.shape_type = pay
            if STATE.shape_origin is not None and STATE.shape_end is not None:
                voxel_ops.compute_shape_preview(STATE.shape_origin, STATE.shape_end, STATE.grid_size)
            STATE.show_toast(f"Shape: {pay}")
        elif act == "SHAPE_PARAM":
            self._adjust_shape_param(pay)
        elif act == "TOGGLE_CUT":
            STATE.cut_mode = not STATE.cut_mode
            STATE.show_toast("CUT Mode (Boolean Carve)" if STATE.cut_mode else "SOLID Mode")
        elif act == "SET_SHAPE":
            STATE.shape_index = int(pay)
            if STATE.tool_mode == "KITBASH":
                STATE.tool_mode = "PLACE"
                ks._clear_ghost()
            STATE.show_toast(shapes.SHAPE_META[STATE.shape_id]["label"])
        elif act == "PUSH_PULL":
            voxel_ops.push_pull_selection(pay)
            voxel_ops.push_undo("VoxelBash Push/Pull")
        elif act == "START_DRAG_EXTRUDE":
            if STATE.selected_names:
                STATE.extrude_dragging = not STATE.extrude_dragging
                STATE.extrude_drag_origin_2d = STATE.mouse_2d
                STATE.extrude_drag_steps = 1 if STATE.extrude_dragging else 0
                STATE.show_toast("Drag mouse to preview extrude · LMB confirm · X/Y/Z axis · B both" if STATE.extrude_dragging else "Drag cancelled")
        elif act == "TOGGLE_EXTRUDE_BOTH":
            STATE.extrude_both_sides = not STATE.extrude_both_sides
            STATE.show_toast("Extrude: BOTH SIDES" if STATE.extrude_both_sides else "Extrude: SINGLE SIDE")
        elif act == "CYCLE_AXIS":
            voxel_ops.cycle_push_pull_axis(pay)
        elif act == "SET_SELECT_TOOL":
            STATE.select_tool = pay
            STATE.marquee_active = False
            STATE.show_toast(f"Select Tool: {pay}")
        elif act == "SELECT_ALL":
            voxel_ops.select_all_toggle()
        elif act == "CLEAR_SEL":
            STATE.selected_names.clear()
            STATE.extrude_dragging = False
            STATE.extrude_drag_steps = 0
            STATE.show_toast("Selection cleared")
        elif act == "TOGGLE_LINE_SLOPE":
            STATE.line_auto_slope = not STATE.line_auto_slope
        elif act == "LINE_RESET":
            STATE.line_start = None
            STATE.line_preview_cells.clear()
        elif act == "TOGGLE_SHAPE_FILL":
            STATE.shape_filled = not STATE.shape_filled
            if STATE.shape_origin is not None and STATE.shape_end is not None:
                voxel_ops.compute_shape_preview(STATE.shape_origin, STATE.shape_end, STATE.grid_size)
            STATE.show_toast("Shape Style: SOLID" if STATE.shape_filled else "Shape Style: OUTLINE (Line)")
        elif act == "SHAPE_RESET":
            STATE.shape_origin = None
            STATE.shape_end = None
            STATE.shape_preview_cells.clear()
            STATE.circle_smooth_cyl_radius = 0.0
        elif act == "TOGGLE_MIRROR":
            if pay == "X": STATE.mirror_x = not STATE.mirror_x
            elif pay == "Y": STATE.mirror_y = not STATE.mirror_y
            elif pay == "Z": STATE.mirror_z = not STATE.mirror_z
            axes = "".join(a for a, on in (("X", STATE.mirror_x), ("Y", STATE.mirror_y), ("Z", STATE.mirror_z)) if on)
            STATE.show_toast(f"Mirror: {axes}" if axes else "Mirror: OFF")
        elif act == "MIRROR_SEL":
            voxel_ops.mirror_selected_voxels()
        elif act == "CURVE_PRESET":
            curve_ops.apply_curve_preset(pay)
        elif act == "CURVE_ADJ":
            curve_ops.adjust_selected_curve_param(pay[0], pay[1])
        elif act == "TOGGLE_PEN":
            STATE.pen_handles_active = not STATE.pen_handles_active
            STATE.pen_dragging = None
            if STATE.pen_handles_active:
                STATE.cage_active = False
            STATE.show_toast("Corner Pins ON — Drag corners · RMB cycle sharpness" if STATE.pen_handles_active else "Corner Pins OFF")
        elif act == "TOGGLE_CAGE":
            STATE.tool_mode = "CURVE"
            curve_ops.select_or_init_curve_object()
        elif act == "CAGE_OPT":
            cobj = bpy.data.objects.get(STATE.cage_obj_name) if STATE.cage_obj_name else None
            curve_ops.toggle_cage_option(cobj, pay)
        elif act == "SAVE_PREFAB":
            res = prefab_ops.save_selection_as_prefab()
            if res is not None:
                STATE.tool_mode = "PREFAB"
        elif act == "TOGGLE_PREFAB_SCALE":
            STATE.prefab_fit_grid = not STATE.prefab_fit_grid
            STATE.show_toast("Prefab Scale: FIT TO GRID" if STATE.prefab_fit_grid else "Prefab Scale: NATIVE")
        elif act == "PREFAB_STEP":
            items = prefab_ops.list_prefabs()
            if items:
                STATE.prefab_index = (STATE.prefab_index + int(pay)) % len(items)
                STATE.show_toast(f"Prefab: {items[STATE.prefab_index]['name']}")
        elif act == "DELETE_PREFAB":
            prefab_ops.delete_active_prefab()
        elif act == "SET_COLOR":
            voxel_ops.paint_selected_voxels(int(pay))
        elif act == "MAT_TAB":
            STATE.mat_bar_tab = pay
            if pay == "TEXTURE":
                texture_ops.refresh_textures()
        elif act == "SET_TEXTURE":
            texture_ops.paint_texture_on_selected(context, int(pay))
        elif act == "OPEN_TEX_DIR":
            texture_ops.open_textures_folder()
        elif act == "RELOAD_TEX":
            items = texture_ops.refresh_textures()
            STATE.show_toast(f"Loaded {len(items)} texture(s) from textures/")
        elif act == "TOGGLE_SLOPE_ALIGN":
            STATE.slope_align = not STATE.slope_align
            STATE.show_toast("Build-on-Slope: ON" if STATE.slope_align else "Build-on-Slope: OFF")
        elif act == "SOLVE_CORNERS":
            voxel_ops.solve_selected_corners()
        elif act == "GHOST_SEL":
            voxel_ops.ghost_selected_voxels()
        elif act == "UNGHOST_ALL":
            voxel_ops.unghost_all_voxels()
        elif act == "SAVE_PROJ":
            voxel_ops.save_project()
        elif act == "TO_MESH":
            voxel_ops.convert_to_clean_mesh(context)
        elif act == "EXPORT_GODOT":
            voxel_ops.export_godot_glb(context)
        elif act == "TOGGLE_DRAWER":
            if STATE.right_drawer == pay:
                STATE.right_drawer = ""
                if STATE.tool_mode == "KITBASH":
                    STATE.tool_mode = "PLACE"
                ks._clear_ghost()
            else:
                STATE.right_drawer = pay
                if pay != "parts":
                    ks._clear_ghost()
            STATE.show_toast(f"Drawer: {STATE.right_drawer.upper() if STATE.right_drawer else 'CLOSED'}")
        elif act in ("OPEN_KITBASH", "OPEN_GENERATORS", "OPEN_FORGEKIT"):
            STATE.right_drawer = {"OPEN_KITBASH": "parts", "OPEN_GENERATORS": "generators", "OPEN_FORGEKIT": "cad"}[act]
            if STATE.right_drawer != "parts":
                ks._clear_ghost()
            STATE.show_toast(f"Drawer: {STATE.right_drawer.upper()}")
        elif act == "TOGGLE_UI":
            self._finish(context, restore_blender_ui=True)
            return "EXIT"
        return "OK"

    def _adjust_shape_param(self, delta: int):
        if STATE.shape_type in ("POLY", "STAR", "COG"):
            lo = 4 if STATE.shape_type == "COG" else 3
            STATE.shape_teeth = max(lo, min(24, STATE.shape_teeth + delta))
            pname = {"POLY": "Sides", "STAR": "Points", "COG": "Teeth"}[STATE.shape_type]
            STATE.show_toast(f"{STATE.shape_type} {pname}: {STATE.shape_teeth}")
        elif STATE.shape_type == "SPIRAL":
            STATE.shape_swirl = max(0.5, min(6.0, round(STATE.shape_swirl + delta * 0.5, 1)))
            STATE.show_toast(f"Spiral Swirl: {STATE.shape_swirl:.1f} turns")
        elif STATE.shape_type == "CROSS":
            STATE.shape_arm = max(0, min(5, STATE.shape_arm + delta))
            STATE.show_toast(f"Cross Arm Width: {STATE.shape_arm + 1}")
        elif STATE.shape_type == "BOX":
            STATE.shape_wall = max(1, min(6, STATE.shape_wall + delta))
            STATE.show_toast(f"Hollow Box Wall Thickness: {STATE.shape_wall}")
        if STATE.shape_origin is not None and STATE.shape_end is not None:
            voxel_ops.compute_shape_preview(STATE.shape_origin, STATE.shape_end, STATE.grid_size)

    def modal(self, context, event):
        if not STATE.active:
            self._finish(context, restore_blender_ui=False)
            return {"FINISHED"}

        # 60fps animation tick + lazy thumbnail baking for embedded Parts drawer
        if event.type == "TIMER":
            STATE.tick()
            if STATE.right_drawer == "parts" and ks.KB_STATE.pending_thumbs:
                ks.KB_STATE.bake_pending_thumbs(max_per_tick=3)
            _tag_redraw(context)
            return {"PASS_THROUGH"}

        # Scroll over Right Drawer -> scroll Kitbash thumbnail grid; otherwise True Infinite Scroll Zoom!
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            _a, _reg, rv3d = voxel_ops.get_active_view3d_region(context)
            mx_w = (event.mouse_x - _reg.x) if _reg is not None else event.mouse_region_x
            my_w = (event.mouse_y - _reg.y) if _reg is not None else event.mouse_region_y
            if STATE.right_drawer == "parts" and udrawer.in_drawer(mx_w, my_w):
                ks.KB_STATE.scroll_row = max(0, ks.KB_STATE.scroll_row + (-1 if event.type == "WHEELUPMOUSE" else 1))
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if rv3d is not None:
                from mathutils import Vector
                if event.type == "WHEELUPMOUSE":
                    # Zoom in smoothly; when very close, dolly pivot forward along view ray so zoom NEVER locks!
                    new_dist = rv3d.view_distance * 0.84
                    if new_dist < max(1e-4, STATE.grid_size * 0.5):
                        fwd = rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))
                        rv3d.view_location = rv3d.view_location + fwd * max(rv3d.view_distance * 0.25, STATE.grid_size * 0.25)
                    rv3d.view_distance = max(1e-5, new_dist)
                else:
                    rv3d.view_distance = min(1e6, max(1e-4, rv3d.view_distance * 1.19))
                _sync_infinite_clip_planes(context)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        # Pass through Blender 3D viewport navigation (MMB orbit/pan, trackpad)
        if event.type in {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM"}:
            return {"PASS_THROUGH"}

        # Compute region-local mouse coordinates reliably against the live VIEW_3D WINDOW region
        _area, region, _rv3d = voxel_ops.get_active_view3d_region(context)
        if region is not None:
            mx = event.mouse_x - region.x
            my = event.mouse_y - region.y
        else:
            mx, my = event.mouse_region_x, event.mouse_region_y
        STATE.mouse_2d = (mx, my)

        # Update HUD hover state
        hov_btn = _hit_test_hud(mx, my)
        STATE.hovered_button_id = hov_btn["id"] if hov_btn else None

        # Update 3D raycast ghost on mouse move
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            # Alt+LMB Orbit / Alt+Shift+LMB Pan / Alt+RMB Zoom camera navigation!
            if STATE.cam_nav_mode is not None:
                lx, ly = STATE.cam_nav_last_2d
                _apply_alt_camera_nav(context, mx - lx, my - ly)
                STATE.cam_nav_last_2d = (mx, my)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 0. Interactive 3D Move Gizmo dragging in SELECT mode!
            if STATE.move_gizmo_drag is not None:
                ax, smx, smy, spos_dict, c3d = STATE.move_gizmo_drag
                voxel_ops.drag_move_gizmo(context, ax, smx, smy, spos_dict, c3d, mx, my, fine=event.shift)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            if STATE.tool_mode == "SELECT" and STATE.selected_names and hov_btn is None and not STATE.marquee_active:
                STATE.move_gizmo_hover = voxel_ops.pick_move_gizmo_axis_2d(context, mx, my)
            else:
                STATE.move_gizmo_hover = None

            # 0. Interactive True NURBS Control Point Dragging (N1 Loft, N2 Sweep, N3 Patch, EDGE Round)!
            if STATE.cage_dragging_handle is not None:
                mode_str, idx, ref_w, start_mx, start_my, start_val = STATE.cage_dragging_handle
                if mode_str == "EDGE" and STATE.cage_obj_name:
                    cobj = bpy.data.objects.get(STATE.cage_obj_name)
                    if cobj is not None:
                        new_w = start_val + ((mx - start_mx) + (my - start_my)) * 0.008
                        if STATE.curve_snap:
                            new_w = round(new_w * 8.0) / 8.0
                        curve_ops.set_edge_round_weight(cobj, idx, new_w)
                elif mode_str == "N1":
                    nurbs_ops.n1_drag_point(context, idx[0], idx[1], ref_w, mx, my)
                elif mode_str == "N2":
                    nurbs_ops.n2_drag_point(context, idx, ref_w, mx, my)
                elif mode_str == "N3":
                    nurbs_ops.n3_drag_cv(context, idx[0], idx[1], idx[2], ref_w, mx, my, whole_row=event.shift)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            if STATE.tool_mode == "CURVE" and hov_btn is None:
                cv = STATE.curve_version
                if cv == "EDGE" and STATE.cage_obj_name:
                    cobj = bpy.data.objects.get(STATE.cage_obj_name)
                    ep = curve_ops.pick_edge_round_handle_2d(context, cobj, mx, my) if cobj else None
                    STATE.cage_hovered_handle = ("EDGE", ep[0]) if ep else None
                elif cv == "N1":
                    p = nurbs_ops.n1_pick_point_2d(context, mx, my)
                    STATE.cage_hovered_handle = ("N1", (p[0], p[1])) if p else None
                elif cv == "N2":
                    p = nurbs_ops.n2_pick_point_2d(context, mx, my)
                    STATE.cage_hovered_handle = ("N2", p[0]) if p else None
                elif cv == "N3":
                    p = nurbs_ops.n3_pick_cv_2d(context, mx, my)
                    STATE.cage_hovered_handle = ("N3", (p[0], p[1], p[2])) if p else None
                else:
                    STATE.cage_hovered_handle = None
            else:
                STATE.cage_hovered_handle = None

            # 0a. Interactive 3D Pen-Tool Corner Handle Dragging!
            if STATE.pen_dragging is not None:
                obj_name, vidx, ref_wpos = STATE.pen_dragging
                curve_ops.drag_pen_handle_to_mouse(context, obj_name, vidx, ref_wpos, mx, my, snap=event.ctrl)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            if STATE.pen_handles_active and STATE.selected_names and hov_btn is None:
                STATE.pen_hovered = curve_ops.pick_pen_handle_2d(context, mx, my)
            else:
                STATE.pen_hovered = None

            # 0b. Auto-promote Click+Drag in SELECT mode into smooth Box Marquee!
            if STATE.select_press_2d is not None and not STATE.marquee_active:
                px0, py0 = STATE.select_press_2d
                if ((mx - px0) ** 2 + (my - py0) ** 2) > 36.0:
                    STATE.marquee_active = True
                    STATE.marquee_start = STATE.select_press_2d
                    STATE.marquee_end = (mx, my)
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}
            if STATE.marquee_active:
                STATE.marquee_end = (mx, my)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # Interactive Grab-Drag Ghost Extrusion!
            if STATE.extrude_dragging:
                ox, oy = STATE.extrude_drag_origin_2d
                # Project 3D push_pull_normal into 2D screen direction for natural drag feel
                _a, reg, rv3d = voxel_ops.get_active_view3d_region(context)
                from bpy_extras import view3d_utils
                from mathutils import Vector
                objs = voxel_ops.get_selected_voxels()
                if reg and rv3d and objs:
                    c3d = sum((o.matrix_world.translation for o in objs), Vector((0, 0, 0))) / len(objs)
                    p0 = view3d_utils.location_3d_to_region_2d(reg, rv3d, c3d)
                    p1 = view3d_utils.location_3d_to_region_2d(reg, rv3d, c3d + STATE.push_pull_normal * STATE.grid_size)
                    if p0 and p1 and (p1 - p0).length > 4.0:
                        dir2d = (p1 - p0).normalized()
                        px_per_step = max(22.0, (p1 - p0).length)
                        delta = (mx - ox) * dir2d.x + (my - oy) * dir2d.y
                        STATE.extrude_drag_steps = int(round(delta / px_per_step))
                    else:
                        STATE.extrude_drag_steps = int(round((my - oy) / 28.0))
                else:
                    STATE.extrude_drag_steps = int(round((my - oy) / 28.0))
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            if hov_btn is None and not STATE.radial_open:
                valid, pos, normal, hit_obj = voxel_ops.raycast_scene(context, (mx, my))
                STATE.ghost_valid = valid
                STATE.ghost_pos = pos
                STATE.ghost_normal = normal
                STATE.hovered_obj_name = hit_obj.name if hit_obj else None

                # In SELECT mode, hovering a selected block's face dynamically aims the push/pull arrow!
                if STATE.tool_mode == "SELECT" and hit_obj is not None and hit_obj.name in STATE.selected_names:
                    STATE.push_pull_normal = normal.normalized()

                # Update live Voxel Line preview if start point is set
                if STATE.tool_mode == "LINE" and STATE.line_start is not None and valid:
                    STATE.line_end = pos
                    STATE.line_preview_cells = voxel_ops.compute_line_cells(
                        STATE.line_start, STATE.line_end, STATE.grid_size, STATE.line_auto_slope
                    )
                # Update live Parametric Shape preview if origin is set
                elif STATE.tool_mode == "SHAPE" and STATE.shape_origin is not None and valid:
                    voxel_ops.compute_shape_preview(STATE.shape_origin, pos, STATE.grid_size)
            else:
                STATE.ghost_valid = False
            # Update live 3D Kitbash ghost when in KITBASH stamp mode
            if STATE.tool_mode == "KITBASH":
                ks.KB_STATE.mouse = (mx, my)
                ks.KB_STATE.bypass_snap = bool(event.alt)
                if hov_btn is not None or udrawer.in_drawer(mx, my):
                    ks.KB_STATE.hover_hit = None
                else:
                    kres = ks._raycast_surface(context, mx, my)
                    ks.KB_STATE.hover_hit = (kres[0], kres[1]) if kres else None
                ks._update_ghost_transform(context)
            _tag_redraw(context)
            return {"RUNNING_MODAL"}

        # Radial Cycle Wheel (Hold C over a placed block)
        if event.type == "C":
            if event.value == "PRESS" and not STATE.radial_open:
                valid, _pos, _n, hit_obj = voxel_ops.raycast_scene(context, (mx, my))
                if hit_obj is not None and hit_obj.get("vb_voxel"):
                    STATE.radial_open = True
                    STATE.radial_center_2d = (mx, my)
                    STATE.radial_target_obj = hit_obj.name
                    STATE.radial_hover_idx = -1
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}
            elif event.value == "RELEASE" and STATE.radial_open:
                target = bpy.data.objects.get(STATE.radial_target_obj) if STATE.radial_target_obj else None
                if target is not None:
                    if STATE.radial_hover_idx >= 0:
                        voxel_ops.cycle_voxel_shape(target, shapes.SHAPE_ORDER[STATE.radial_hover_idx])
                    else:
                        # Quick tap C -> cycle to next shape
                        voxel_ops.cycle_voxel_shape(target, None)
                    voxel_ops.push_undo("VoxelBash Cycle Block")
                STATE.radial_open = False
                STATE.radial_target_obj = None
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            return {"RUNNING_MODAL"}

        # Mouse Release -> Finish Alt-Camera Nav, Curve drag, Pen drag, or Box Marquee
        if event.type in {"LEFTMOUSE", "RIGHTMOUSE"} and event.value == "RELEASE":
            if STATE.cam_nav_mode is not None:
                STATE.cam_nav_mode = None
                return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if STATE.move_gizmo_drag is not None:
                STATE.move_gizmo_drag = None
                voxel_ops.push_undo("VoxelBash Move Selection")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if STATE.cage_dragging_handle is not None:
                STATE.cage_dragging_handle = None
                voxel_ops.push_undo("VoxelBash Curve Cage Sculpt")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if STATE.pen_dragging is not None:
                STATE.pen_dragging = None
                voxel_ops.push_undo("VoxelBash Pen Handle Deform")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if STATE.marquee_active:
                STATE.marquee_active = False
                STATE.select_press_2d = None
                voxel_ops.select_by_marquee(context, STATE.marquee_start, STATE.marquee_end, additive=event.shift)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if STATE.select_press_2d is not None:
                # Was a clean Click (not drag) in SELECT mode -> Click / Double-Click OBJECT / Ctrl+Click PLANE!
                import time
                STATE.select_press_2d = None
                valid, _pos, normal, hit_obj = voxel_ops.raycast_scene(context, (mx, my))
                if hit_obj is not None:
                    now = time.perf_counter()
                    is_dbl = (hit_obj.name == STATE.select_last_click_obj and (now - STATE.select_last_click_time) < 0.35)
                    STATE.select_last_click_time = now
                    STATE.select_last_click_obj = hit_obj.name
                    if is_dbl or STATE.select_tool in ("OBJECT", "ISLAND"):
                        voxel_ops.select_connected_island(hit_obj, additive=event.shift)
                    elif event.ctrl or STATE.select_tool == "PLANE":
                        voxel_ops.select_coplanar_plane(hit_obj, normal, additive=event.shift)
                    elif STATE.select_tool == "LOOP":
                        voxel_ops.select_row_or_loop(hit_obj, normal, additive=event.shift)
                    else:
                        voxel_ops.toggle_select_block(hit_obj, normal, additive=True)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

        # Left Mouse Click
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            # 0a. Embedded Right Drawer button click (Parts | Generators | CAD)
            dbtn = udrawer.hit_test_drawer(mx, my)
            if dbtn is not None:
                udrawer.handle_drawer_action(context, dbtn["action"], dbtn["payload"])
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if udrawer.in_drawer(mx, my):
                return {"RUNNING_MODAL"}

            # 0b. Alt+LMB -> Orbit Camera | Alt+Shift+LMB -> Pan Camera (works without middle mouse!)
            if event.alt and hov_btn is None:
                STATE.cam_nav_mode = "PAN" if event.shift else "ORBIT"
                STATE.cam_nav_last_2d = (mx, my)
                return {"RUNNING_MODAL"}

            # 1. HUD button click
            if hov_btn is not None:
                res = self._handle_hud_action(context, hov_btn)
                if res == "EXIT":
                    return {"FINISHED"}
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 1b. ForgeKit CAD viewport pass-through when CAD drawer + ForgeKit tool active
            if STATE.right_drawer == "cad" and ks.KB_STATE.active_fk_tool:
                return {"PASS_THROUGH"}

            # 1c. Kitbash stamp click when a Kitbash part is armed
            if STATE.tool_mode == "KITBASH":
                kres = ks._raycast_surface(context, mx, my)
                if kres is not None:
                    ks._stamp_selected_part(context, kres[0], kres[1])
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 1a. Handle True NURBS Modes: N1 (2-Curve Loft), N2 (Sweep Rail), N3 (UV Patch), and EDGE ROUND!
            if STATE.tool_mode == "CURVE":
                cv = STATE.curve_version
                if cv == "EDGE":
                    cobj = bpy.data.objects.get(STATE.cage_obj_name) if STATE.cage_obj_name else None
                    if cobj is not None:
                        ep = curve_ops.pick_edge_round_handle_2d(context, cobj, mx, my)
                        if ep is not None:
                            eidx, mid_w, cur_w = ep
                            if event.shift:
                                if eidx in STATE.edge_selected_indices:
                                    STATE.edge_selected_indices.remove(eidx)
                                else:
                                    STATE.edge_selected_indices.add(eidx)
                                STATE.show_toast(f"Selected {len(STATE.edge_selected_indices)} edge(s) — drag any to bevel together!")
                            else:
                                STATE.cage_dragging_handle = ("EDGE", eidx, mid_w.copy(), mx, my, cur_w)
                            _tag_redraw(context)
                            return {"RUNNING_MODAL"}
                    valid, _pos, _n, hit_obj = voxel_ops.raycast_scene(context, (mx, my))
                    if hit_obj is not None:
                        curve_ops.init_edge_round_object(hit_obj)
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}

                elif cv == "N1":
                    p = nurbs_ops.n1_pick_point_2d(context, mx, my)
                    if p is not None:
                        STATE.cage_dragging_handle = ("N1", (p[0], p[1]), p[2].copy(), mx, my, 0.0)
                    else:
                        valid, pos, _n, _ho = voxel_ops.raycast_scene(context, (mx, my))
                        if valid:
                            nurbs_ops.n1_add_point(pos)
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}

                elif cv == "N2":
                    p = nurbs_ops.n2_pick_point_2d(context, mx, my)
                    if p is not None:
                        STATE.cage_dragging_handle = ("N2", p[0], p[1].copy(), mx, my, 0.0)
                    else:
                        valid, pos, _n, _ho = voxel_ops.raycast_scene(context, (mx, my))
                        if valid:
                            nurbs_ops.n2_add_point(pos)
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}

                elif cv == "N3":
                    # Check if grabbing an existing NURBS CV first (Shift+Drag pulls whole row!)
                    p = nurbs_ops.n3_pick_cv_2d(context, mx, my)
                    if p is not None:
                        STATE.cage_dragging_handle = ("N3", (p[0], p[1], p[2]), p[3].copy(), mx, my, 0.0)
                    else:
                        valid, pos, normal, hit_obj = voxel_ops.raycast_scene(context, (mx, my))
                        if hit_obj is not None and hit_obj.get("vb_shape") != "NURBS":
                            # Shift+Click multi-selects voxels right inside N3 and auto-wraps all exposed faces!
                            voxel_ops.toggle_select_block(hit_obj, normal, additive=event.shift)
                            nurbs_ops.n3_spawn_patch()
                        elif not STATE.n3_patches and valid:
                            nurbs_ops.n3_spawn_patch(center=pos)
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}

            # 1b. Grab 3D Pen-Tool Corner Handle
            if STATE.pen_handles_active and STATE.selected_names:
                picked = curve_ops.pick_pen_handle_2d(context, mx, my)
                if picked is not None:
                    STATE.pen_dragging = (picked[0], picked[1], picked[2].copy())
                    STATE.show_toast("Dragging corner handle (Hold Ctrl to snap)")
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}

            # 1b. Confirm active interactive Grab-Drag Ghost Extrusion
            if STATE.extrude_dragging:
                voxel_ops.commit_drag_extrude()
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 2. Radial wheel click
            if STATE.radial_open:
                target = bpy.data.objects.get(STATE.radial_target_obj) if STATE.radial_target_obj else None
                if target is not None and STATE.radial_hover_idx >= 0:
                    voxel_ops.cycle_voxel_shape(target, shapes.SHAPE_ORDER[STATE.radial_hover_idx])
                STATE.radial_open = False
                STATE.radial_target_obj = None
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            valid, pos, normal, hit_obj = voxel_ops.raycast_scene(context, (mx, my))

            # 3. Shift+Click or SELECT mode -> Move Gizmo OR Unified Select (Drag=Box, Click=Toggle, Dbl-Click=Object, Ctrl=Plane!)
            if STATE.tool_mode == "SELECT":
                if STATE.selected_names:
                    picked_ax = voxel_ops.pick_move_gizmo_axis_2d(context, mx, my)
                    if picked_ax is not None:
                        objs = voxel_ops.get_selected_voxels()
                        spos = {o.name: o.matrix_world.translation.copy() for o in objs}
                        c3d = voxel_ops.get_move_gizmo_axes()[0]
                        STATE.move_gizmo_drag = (picked_ax, mx, my, spos, c3d)
                        _tag_redraw(context)
                        return {"RUNNING_MODAL"}
                STATE.select_press_2d = (mx, my)
                if STATE.select_tool == "BOX":
                    STATE.marquee_active = True
                    STATE.marquee_start = (mx, my)
                    STATE.marquee_end = (mx, my)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.shift:
                if hit_obj is not None:
                    voxel_ops.toggle_select_block(hit_obj, normal, additive=True)
                    STATE.show_toast(f"Selected {len(STATE.selected_names)} block(s)  (W: Grab Extrude · H: Ghost)")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 4. LINE mode
            if STATE.tool_mode == "LINE" and valid:
                if STATE.line_start is None:
                    STATE.line_start = pos.copy()
                    STATE.line_end = pos.copy()
                    STATE.line_preview_cells = [(pos.copy(), STATE.shape_id, STATE.get_rotation_matrix())]
                    STATE.show_toast("Line start set — click end point")
                else:
                    voxel_ops.commit_line()
                    voxel_ops.push_undo("VoxelBash Line")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 4b. Unified SHAPE mode (BOX, CIRCLE, POLY, STAR, CROSS, COG, SPIRAL)
            if STATE.tool_mode == "SHAPE" and valid:
                if STATE.shape_origin is None:
                    STATE.shape_origin = pos.copy()
                    voxel_ops.compute_shape_preview(pos, pos, STATE.grid_size)
                    STATE.show_toast(f"{STATE.shape_type} center set — drag size & click (T: Outline/Solid · [ ]: Param)")
                else:
                    voxel_ops.commit_shape()
                    voxel_ops.push_undo(f"VoxelBash {STATE.shape_type}")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 4c. PREFAB Stamp mode
            if STATE.tool_mode == "PREFAB" and valid:
                pf = prefab_ops.get_active_prefab()
                prefab_ops.stamp_prefab(pf, pos, STATE.get_rotation_matrix(), STATE.prefab_fit_grid)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # 5. PLACE mode
            if STATE.tool_mode == "PLACE" and valid:
                voxel_ops.place_block(pos)
                voxel_ops.push_undo("VoxelBash Place")
                # Immediately refresh ghost hover onto the newly placed block face
                v2, p2, n2, h2 = voxel_ops.raycast_scene(context, (mx, my))
                STATE.ghost_valid = v2
                STATE.ghost_pos = p2
                STATE.ghost_normal = n2
                STATE.hovered_obj_name = h2.name if h2 else None
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            return {"RUNNING_MODAL"}

        # Right Mouse Click -> Alt+RMB Zoom, Delete NURBS point, Un-Bevel edge, or Erase block
        if event.type == "RIGHTMOUSE" and event.value == "PRESS":
            if event.alt:
                STATE.cam_nav_mode = "ZOOM"
                STATE.cam_nav_last_2d = (mx, my)
                return {"RUNNING_MODAL"}
            if STATE.tool_mode == "CURVE":
                cv = STATE.curve_version
                if cv == "EDGE" and STATE.cage_obj_name:
                    cobj = bpy.data.objects.get(STATE.cage_obj_name)
                    ep = curve_ops.pick_edge_round_handle_2d(context, cobj, mx, my) if cobj else None
                    if ep is not None:
                        curve_ops.unbevel_edge(cobj, ep[0])
                        _tag_redraw(context)
                        return {"RUNNING_MODAL"}
                elif cv == "N1":
                    p = nurbs_ops.n1_pick_point_2d(context, mx, my)
                    if p is not None:
                        nurbs_ops.n1_delete_point(p[0], p[1])
                        _tag_redraw(context)
                        return {"RUNNING_MODAL"}
                elif cv == "N2":
                    p = nurbs_ops.n2_pick_point_2d(context, mx, my)
                    if p is not None:
                        nurbs_ops.n2_delete_point(p[0])
                        _tag_redraw(context)
                        return {"RUNNING_MODAL"}
            if STATE.pen_handles_active and STATE.selected_names:
                picked = curve_ops.pick_pen_handle_2d(context, mx, my)
                if picked is not None:
                    curve_ops.cycle_pen_handle_crease(picked[0], picked[1])
                    _tag_redraw(context)
                    return {"RUNNING_MODAL"}
            if STATE.extrude_dragging:
                STATE.extrude_dragging = False
                STATE.extrude_drag_steps = 0
                STATE.show_toast("Extrude cancelled")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if STATE.tool_mode == "LINE" and STATE.line_start is not None:
                STATE.line_start = None
                STATE.line_preview_cells.clear()
                STATE.show_toast("Line cancelled")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if voxel_ops.octree_erase_at_ray(context, mx, my):
                voxel_ops.push_undo("VoxelBash Erase")
            _tag_redraw(context)
            return {"RUNNING_MODAL"}

        # Keyboard hotkeys
        if event.value == "PRESS":
            # Save Project (Ctrl+S)
            if event.ctrl and event.type == "S":
                voxel_ops.save_project()
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # Ghost / Unghost Selected Blocks (H / Alt+H) for working INSIDE a model!
            if event.type == "H":
                if event.alt:
                    voxel_ops.unghost_all_voxels()
                else:
                    voxel_ops.ghost_selected_voxels()
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # Auto-Corner Solver (J) -> batch-solves selected corners OR solves hovered empty corner!
            if event.type == "J":
                if STATE.selected_names:
                    voxel_ops.solve_selected_corners()
                elif STATE.ghost_valid:
                    voxel_ops.place_solved_corner(STATE.ghost_pos)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # Undo / Redo (Ctrl+Z, Ctrl+Shift+Z, Ctrl+Y)
            if event.ctrl and event.type == "Z":
                if event.shift:
                    voxel_ops.do_redo()
                else:
                    voxel_ops.do_undo()
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.ctrl and event.type == "Y":
                voxel_ops.do_redo()
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            # Infinite Grid step +/- and ÷2 / ÷3 toggle (G)
            if event.type in {"NUMPAD_PLUS", "EQUAL"}:
                STATE.step_grid(+1)
                _sync_infinite_clip_planes(context)
                return {"RUNNING_MODAL"}
            if event.type in {"NUMPAD_MINUS", "MINUS"}:
                STATE.step_grid(-1)
                _sync_infinite_clip_planes(context)
                voxel_ops.auto_subdivide_on_step_down()
                return {"RUNNING_MODAL"}
            if event.type == "G":
                STATE.toggle_grid_divisor()
                return {"RUNNING_MODAL"}

            # Rotation 90-deg + Flip
            if event.type == "R":
                STATE.rotate_axis("Z")
                return {"RUNNING_MODAL"}
            if event.type == "Q":
                STATE.rotate_axis("X")
                return {"RUNNING_MODAL"}
            if event.type == "E":
                STATE.rotate_axis("Y")
                return {"RUNNING_MODAL"}
            if event.type == "F":
                STATE.flipped = not STATE.flipped
                STATE.show_toast("Flipped" if STATE.flipped else "Unflipped")
                return {"RUNNING_MODAL"}

            # Solid / Cut toggle
            if event.type == "TAB":
                STATE.cut_mode = not STATE.cut_mode
                STATE.show_toast("CUT Mode (Boolean Carve)" if STATE.cut_mode else "SOLID Mode")
                return {"RUNNING_MODAL"}

            # Line / Shape shortcuts, T toggle, and [ / ] live shape param (teeth/swirl/sides)
            if event.type == "L":
                STATE.tool_mode = "PLACE" if STATE.tool_mode == "LINE" else "LINE"
                STATE.line_start = None
                STATE.line_preview_cells.clear()
                STATE.show_toast(f"Mode: {STATE.tool_mode}")
                return {"RUNNING_MODAL"}
            if event.type in {"O", "U"}:
                STATE.tool_mode = "PLACE" if STATE.tool_mode == "SHAPE" else "SHAPE"
                STATE.shape_origin = None
                STATE.shape_preview_cells.clear()
                STATE.circle_smooth_cyl_radius = 0.0
                STATE.show_toast(f"Mode: {STATE.tool_mode} ({STATE.shape_type})")
                return {"RUNNING_MODAL"}
            if event.type == "K":
                if STATE.tool_mode == "CURVE":
                    STATE.tool_mode = "PLACE"
                    STATE.cage_active = False
                    STATE.show_toast("Mode: PLACE")
                else:
                    STATE.tool_mode = "CURVE"
                    if STATE.selected_names:
                        curve_ops.select_or_init_curve_object()
                    else:
                        STATE.show_toast("CURVE Mode — Click any Curve object to re-edit")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "S" and STATE.tool_mode == "CURVE":
                STATE.curve_snap = not STATE.curve_snap
                STATE.show_toast("NURBS Snap: ON (Sub-Grid)" if STATE.curve_snap else "NURBS Snap: OFF (Freeform)")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type in {"RET", "NUMPAD_ENTER"} and STATE.tool_mode == "CURVE":
                if STATE.curve_version == "N1":
                    if len([c for c in STATE.n1_curves if len(c) >= 2]) >= 2:
                        nurbs_ops.n1_commit_or_clear(commit=True)
                    else:
                        nurbs_ops.n1_next_curve()
                elif STATE.curve_version == "N2":
                    nurbs_ops.n2_commit_or_clear(commit=True)
                elif STATE.curve_version == "N3":
                    nurbs_ops.n3_commit_or_clear(commit=True)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "T" and STATE.tool_mode == "CURVE" and STATE.curve_version == "N2":
                order = ["ROUND", "SQUARE", "WING", "HOLLOW"]
                STATE.n2_profile = order[(order.index(STATE.n2_profile) + 1) % len(order)]
                nurbs_ops.n2_rebuild_mesh()
                STATE.show_toast(f"Sweep Profile: {STATE.n2_profile}")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "LEFT_BRACKET" and STATE.tool_mode == "CURVE":
                if STATE.curve_version == "EDGE" and STATE.cage_obj_name:
                    curve_ops.adjust_edge_round_setting(bpy.data.objects.get(STATE.cage_obj_name), "segments", -1)
                else:
                    STATE.nurbs_segs = max(6, STATE.nurbs_segs - 4)
                    if STATE.curve_version == "N1": nurbs_ops.n1_rebuild_mesh()
                    elif STATE.curve_version == "N2": nurbs_ops.n2_rebuild_mesh()
                    elif STATE.curve_version == "N3": nurbs_ops.n3_rebuild_mesh()
                    STATE.show_toast(f"NURBS Resolution: {STATE.nurbs_segs} segs")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "RIGHT_BRACKET" and STATE.tool_mode == "CURVE":
                if STATE.curve_version == "EDGE" and STATE.cage_obj_name:
                    curve_ops.adjust_edge_round_setting(bpy.data.objects.get(STATE.cage_obj_name), "segments", +1)
                else:
                    STATE.nurbs_segs = min(40, STATE.nurbs_segs + 4)
                    if STATE.curve_version == "N1": nurbs_ops.n1_rebuild_mesh()
                    elif STATE.curve_version == "N2": nurbs_ops.n2_rebuild_mesh()
                    elif STATE.curve_version == "N3": nurbs_ops.n3_rebuild_mesh()
                    STATE.show_toast(f"NURBS Resolution: {STATE.nurbs_segs} segs")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "V":
                STATE.tool_mode = "PLACE" if STATE.tool_mode == "PREFAB" else "PREFAB"
                STATE.show_toast(f"Mode: {STATE.tool_mode}")
                return {"RUNNING_MODAL"}
            if event.type == "T" and STATE.tool_mode == "PREFAB":
                STATE.prefab_fit_grid = not STATE.prefab_fit_grid
                STATE.show_toast("Prefab Scale: FIT TO GRID" if STATE.prefab_fit_grid else "Prefab Scale: NATIVE")
                return {"RUNNING_MODAL"}
            if event.type == "T" and STATE.tool_mode == "LINE":
                STATE.line_auto_slope = not STATE.line_auto_slope
                STATE.show_toast("Line: AUTO-SLOPE" if STATE.line_auto_slope else "Line: STEPPED")
                return {"RUNNING_MODAL"}
            if event.type == "T" and STATE.tool_mode == "SHAPE":
                STATE.shape_filled = not STATE.shape_filled
                if STATE.shape_origin is not None and STATE.shape_end is not None:
                    voxel_ops.compute_shape_preview(STATE.shape_origin, STATE.shape_end, STATE.grid_size)
                STATE.show_toast("Shape Style: SOLID" if STATE.shape_filled else "Shape Style: OUTLINE (Line)")
                return {"RUNNING_MODAL"}
            if event.type == "LEFT_BRACKET" and STATE.tool_mode == "SHAPE":
                self._adjust_shape_param(-1)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "RIGHT_BRACKET" and STATE.tool_mode == "SHAPE":
                self._adjust_shape_param(+1)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # Interactive Grab-Drag Ghost Extrude (W), Quick Subtract (S), Axis (X/Y/Z), Both Sides (B)
            if event.type == "W" and STATE.selected_names:
                if STATE.extrude_dragging:
                    voxel_ops.commit_drag_extrude()
                else:
                    STATE.extrude_dragging = True
                    STATE.extrude_drag_origin_2d = (mx, my)
                    STATE.extrude_drag_steps = 1
                    STATE.show_toast("Drag to Extrude Ghost · X/Y/Z axis · B both · LMB confirm")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "S" and STATE.selected_names:
                voxel_ops.push_pull_selection(-1)
                voxel_ops.push_undo("VoxelBash Subtract")
                return {"RUNNING_MODAL"}
            if event.type in {"X", "Y", "Z"} and STATE.selected_names:
                voxel_ops.cycle_push_pull_axis(event.type)
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "B" and STATE.selected_names:
                STATE.extrude_both_sides = not STATE.extrude_both_sides
                STATE.show_toast("Extrude: BOTH SIDES" if STATE.extrude_both_sides else "Extrude: SINGLE SIDE")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "M":
                from mathutils import Vector
                if event.alt:
                    STATE.mirror_center = Vector((0.0, 0.0, 0.0))
                    STATE.show_toast("Mirror Center reset -> Origin (0, 0, 0)")
                elif STATE.ghost_valid:
                    STATE.mirror_center = STATE.ghost_pos.copy()
                    STATE.show_toast(f"Mirror Center set -> ({STATE.mirror_center.x:.1f}, {STATE.mirror_center.y:.1f}, {STATE.mirror_center.z:.1f})")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "A":
                voxel_ops.select_all_toggle()
                _tag_redraw(context)
                return {"RUNNING_MODAL"}
            if event.type == "P" and STATE.selected_names:
                STATE.pen_handles_active = not STATE.pen_handles_active
                STATE.pen_dragging = None
                STATE.show_toast("Pen Handles ON — Drag corners · RMB cycle sharpness" if STATE.pen_handles_active else "Pen Handles OFF")
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

            # Number keys 1..9, 0 -> Shape Palette
            num_keys = ["ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "ZERO"]
            if event.type in num_keys:
                idx = num_keys.index(event.type)
                if idx < len(shapes.SHAPE_ORDER):
                    STATE.shape_index = idx
                    STATE.show_toast(shapes.SHAPE_META[STATE.shape_id]["label"])
                    return {"RUNNING_MODAL"}

            # ESC -> Clear selection / cancel line, or toggle back to Blender UI
            if event.type == "ESC":
                if STATE.radial_open:
                    STATE.radial_open = False
                elif STATE.line_start is not None:
                    STATE.line_start = None
                    STATE.line_preview_cells.clear()
                elif STATE.selected_names:
                    STATE.selected_names.clear()
                    STATE.show_toast("Selection cleared")
                else:
                    self._finish(context, restore_blender_ui=True)
                    return {"FINISHED"}
                _tag_redraw(context)
                return {"RUNNING_MODAL"}

        return {"RUNNING_MODAL"}
