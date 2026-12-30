"""Interactive SketchUp-style drawing tools for the 3D viewport.

Each tool works on whatever is under the mouse: a face of a mesh (the shape is drawn
onto that face and splits it) or, over empty space, the ground plane (a new flat
sketch object). The first click locks the drawing plane. While drawing:

    type numbers   exact size, like SketchUp's measurements box
                   (rectangle "40,20" · circle/polygon radius · line segment length ·
                   offset distance); Backspace edits
    Ctrl           snap to whole mm
    near a vertex  snaps onto it (12 px)
    + / - , wheel  more / fewer sides (circle, polygon)
    Enter / click  confirm      Esc / right-click  cancel

Everything commits through the scripting API (fk.shape / fk.offset), so a drawing
made by hand is recorded in the part's history exactly like a scripted one.
"""
import os

import bpy
import gpu
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, geometry
from mathutils.bvhtree import BVHTree

from . import api
from .modeling import sketch as _sketch

DEBUG = bool(os.environ.get("FK_DEBUG"))
SNAP_PX = 12
PREVIEW_RGBA = (0.62, 0.35, 1.0, 1.0)   # neon purple
SNAP_RGBA = (0.2, 1.0, 0.45, 1.0)       # code green


def surface_under_mouse(context, event):
    """-> (object or None, world point, world normal, local point, local normal).
    Mesh faces are picked on the object's own (unmodified) mesh; empty space falls
    through to the ground plane z = 0."""
    region, rv3d = context.region, context.region_data
    co = (event.mouse_region_x, event.mouse_region_y)
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
    hit, _, _, _, ob, _ = context.scene.ray_cast(context.evaluated_depsgraph_get(), origin, direction)
    if hit and ob is not None and ob.type == 'MESH':
        inv = ob.matrix_world.inverted()
        o_l, d_l = inv @ origin, (inv.to_3x3() @ direction).normalized()
        me = ob.data
        tree = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [tuple(p.vertices) for p in me.polygons])
        loc, _, idx, _ = tree.ray_cast(o_l, d_l)
        if loc is not None:
            n_l = me.polygons[idx].normal.copy()
            m3 = ob.matrix_world.to_3x3()
            return ob, ob.matrix_world @ loc, (m3.inverted().transposed() @ n_l).normalized(), loc, n_l
    p = geometry.intersect_line_plane(origin, origin + direction, Vector((0, 0, 0)), Vector((0, 0, 1)))
    if p is None:
        return None
    return None, p, Vector((0, 0, 1)), p.copy(), Vector((0, 0, 1))


class _DrawTool:
    """Shared modal machinery: plane locking, typed input, snapping, preview overlay."""
    bl_options = {'REGISTER', 'UNDO'}
    needs_face = False  # Offset needs a face; shape tools also accept the ground

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT'

    # ---- set-up / tear-down
    def invoke(self, context, event):
        self.stage = 0          # 0 = waiting for the first click
        self.typed = ""
        self.ob = None
        self.mouse2d = None     # current point in the plane's 2D frame (local mm)
        self.snapped = False
        self.preview3d = []
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        self.begin(context)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            # started by clicking with the toolbar tool: that click is the first point
            self.step(context, event)
        self._update_header(context)
        return {'RUNNING_MODAL'}

    def _finish(self, context):
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        context.area.header_text_set(None)
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def begin(self, context):
        pass

    # ---- plane + coordinates
    def lock_plane(self, context, event):
        s = surface_under_mouse(context, event)
        if s is None:
            return False
        ob, wp, wn, lp, ln = s
        if self.needs_face and ob is None:
            return False
        self.ob, self.n_local = ob, ln
        self.mw = ob.matrix_world.copy() if ob else None
        snap = None if self.needs_face else self._snap_vertex(context, event, (lp, ln), ob)
        self.p0 = snap or lp
        self.u, self.v = _sketch.frame(ln)
        self.plane_w = (self.to_world(self.p0), wn)
        return True

    def to_world(self, p):
        return self.mw @ p if self.mw is not None else Vector(p)

    def to_local(self, p):
        return self.mw.inverted() @ p if self.mw is not None else Vector(p)

    def to_2d(self, p_local):
        d = p_local - self.p0
        return Vector((d.dot(self.u), d.dot(self.v)))

    def from_2d(self, q):
        return self.p0 + self.u * q[0] + self.v * q[1]

    def mouse_on_plane(self, context, event):
        region, rv3d = context.region, context.region_data
        co = (event.mouse_region_x, event.mouse_region_y)
        o = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
        d = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
        p = geometry.intersect_line_plane(o, o + d, *self.plane_w)
        if p is None:
            return None
        p_l = self.to_local(p)
        snap = self._snap_vertex(context, event, (self.p0, self.n_local), self.ob)
        self.snapped = snap is not None
        if snap is not None:  # a vertex near the cursor, flattened onto the plane
            p_l = snap - self.n_local * (snap - self.p0).dot(self.n_local)
        q = self.to_2d(p_l)
        if event.ctrl and not self.snapped:
            q = Vector((round(q.x), round(q.y)))
        return q

    def _snap_vertex(self, context, event, plane, ob):
        """Nearest vertex within SNAP_PX of the cursor, among vertices lying ON the
        drawing plane. (Any vertex would do on screen, but a corner hidden behind the
        face — exactly behind it in an iso view — then hijacks the click: the Offset
        landed on the box top under a boss instead of on the boss.)"""
        if ob is None:
            return None
        p0, n = plane
        region, rv3d = context.region, context.region_data
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        best, best_d = None, SNAP_PX
        for v in ob.data.vertices:
            if abs((v.co - p0).dot(n)) > 1e-4:
                continue
            s2 = view3d_utils.location_3d_to_region_2d(region, rv3d, ob.matrix_world @ v.co)
            if s2 is not None and (s2 - mouse).length < best_d:
                best, best_d = v.co.copy(), (s2 - mouse).length
        return best

    # ---- typed input
    def typed_values(self):
        try:
            return [float(x) for x in self.typed.replace(";", ",").split(",") if x.strip() != ""]
        except ValueError:
            return []

    def handle_typing(self, event):
        if event.value != 'PRESS':
            return False
        if event.unicode and event.unicode in "0123456789.,-":
            self.typed += event.unicode
            return True
        if event.type == 'BACK_SPACE':
            self.typed = self.typed[:-1]
            return True
        return False

    # ---- overlay
    def _draw(self):
        if len(self.preview3d) < 2:
            return
        shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        region = bpy.context.region
        shader.uniform_float("viewportSize", (region.width, region.height))
        shader.uniform_float("lineWidth", 2.5)
        shader.uniform_float("color", SNAP_RGBA if self.snapped else PREVIEW_RGBA)
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('ALPHA')
        batch_for_shader(shader, 'LINE_STRIP', {"pos": self.preview3d}).draw(shader)
        gpu.state.blend_set('NONE')

    def set_preview(self, pts2d, closed=True):
        pts = [tuple(self.to_world(self.from_2d(q))) for q in pts2d]
        if closed and pts:
            pts.append(pts[0])
        self.preview3d = pts

    def _update_header(self, context, extra=""):
        typed = f"  [{self.typed}]" if self.typed else ""
        context.area.header_text_set(f"{self.bl_label}: {self.status()}{typed}{extra}")
        context.workspace.status_text_set(
            f"{self.bl_label}:  type numbers = exact mm   ·   Ctrl = whole mm   ·   "
            "click / Enter = confirm   ·   Esc / right-click = cancel")

    def status(self):
        return ""

    # ---- commit
    def commit_shape(self, pts2d):
        """Hand a finished outline (2D, local mm, relative to p0) to the API."""
        if self.ob is None:  # ground: a new sketch object
            api.shape([tuple(q) for q in pts2d], location=tuple(self.p0))
        else:
            api.shape([tuple(q) for q in pts2d], on=self.ob, face=(tuple(self.p0), tuple(self.n_local)))

    def confirming_click(self, event):
        """Confirm on the click's RELEASE, not its PRESS: finishing on the press left the
        release to fall through to the viewport, after which Blender ignored the next
        key (P did nothing right after drawing on a face). Returns True on the release
        of a click that was pressed while armed."""
        if event.type != 'LEFTMOUSE':
            return False
        if event.value == 'PRESS':
            self._armed = True
            return False
        if event.value == 'RELEASE' and getattr(self, "_armed", False):
            self._armed = False
            return True
        return False

    def modal(self, context, event):
        if DEBUG and event.type not in {'TIMER', 'TIMER_REPORT', 'INBETWEEN_MOUSEMOVE'}:
            print(f"[fk] {self.bl_idname} stage={self.stage} {event.type} {event.value} "
                  f"({event.mouse_region_x},{event.mouse_region_y}) region={context.region and context.region.type}",
                  flush=True)
        context.area.tag_redraw()
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._finish(context)
            return {'CANCELLED'}
        try:
            result = self.step(context, event)
        except ValueError as e:  # e.g. shape off the face: say so, keep the tool running
            self.report({'WARNING'}, str(e))
            if DEBUG:
                print(f"[fk] {self.bl_idname} refused: {e}", flush=True)
            result = None
        if result in ({'FINISHED'}, {'CANCELLED'}):
            self._finish(context)
            return result
        self._update_header(context)
        return {'RUNNING_MODAL'}


class FK_OT_draw_rect(_DrawTool, bpy.types.Operator):
    """Rectangle: click a corner, click the opposite corner (or type "width,height")"""
    bl_idname = "forgekit.draw_rect"
    bl_label = "Rectangle"

    def corners(self):
        vals = self.typed_values()
        q = self.mouse2d or Vector((0, 0))
        w, h = q.x, q.y
        if len(vals) >= 2:  # typed size keeps the drag direction, like SketchUp
            w = vals[0] * (1 if w >= 0 else -1)
            h = vals[1] * (1 if h >= 0 else -1)
        return [(0, 0), (w, 0), (w, h), (0, h)], w, h

    def status(self):
        if not self.stage:
            return "click the first corner"
        _, w, h = self.corners()
        return f"{abs(w):.2f} x {abs(h):.2f} mm"

    def step(self, context, event):
        if self.stage and self.handle_typing(event):
            self.set_preview(self.corners()[0])
            return None
        if event.type == 'MOUSEMOVE' and self.stage:
            q = self.mouse_on_plane(context, event)
            if q is not None:
                self.mouse2d = q
                self.set_preview(self.corners()[0])
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS' and not self.stage:
            if self.lock_plane(context, event):
                self.stage = 1
                self._armed = False
        elif self.stage and self.confirming_click(event):
            return self._commit()
        elif event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS' and self.stage:
            return self._commit()
        return None

    def _commit(self):
        pts, w, h = self.corners()
        if abs(w) < 1e-6 or abs(h) < 1e-6:
            return None
        self.commit_shape(pts)
        return {'FINISHED'}


class _RoundTool(_DrawTool):
    """Circle / polygon behaviour. (Kept as a plain mixin: Blender cannot register an
    operator that subclasses another registered operator — the parent's class lookup
    breaks and its poll() fails.)"""
    default_sides = 24

    def begin(self, context):
        self.sides = self.default_sides

    def radius(self):
        vals = self.typed_values()
        if vals:
            return abs(vals[0])
        return (self.mouse2d or Vector((0, 0))).length

    def outline(self):
        r = self.radius()
        pts = _sketch.circle_points(r, self.sides) if r > 1e-6 else []
        if pts and self.mouse2d is not None and self.mouse2d.length > 1e-6:
            # start the outline toward the mouse, so a polygon's corner follows the cursor
            import math
            a = math.atan2(self.mouse2d.y, self.mouse2d.x)
            c, s = math.cos(a), math.sin(a)
            pts = [(x * c - y * s, x * s + y * c) for x, y in pts]
        return pts

    def status(self):
        if not self.stage:
            return "click the centre"
        return f"radius {self.radius():.2f} mm, {self.sides} sides"

    def step(self, context, event):
        if self.stage and self.handle_typing(event):
            self.set_preview(self.outline())
            return None
        if event.value == 'PRESS' and event.type in {'NUMPAD_PLUS', 'EQUAL', 'WHEELUPMOUSE'}:
            self.sides = min(256, self.sides + 1)
        elif event.value == 'PRESS' and event.type in {'NUMPAD_MINUS', 'WHEELDOWNMOUSE'}:
            self.sides = max(3, self.sides - 1)
        elif event.type == 'MOUSEMOVE' and self.stage:
            q = self.mouse_on_plane(context, event)
            if q is not None:
                self.mouse2d = q
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS' and not self.stage:
            if self.lock_plane(context, event):
                self.stage = 1
                self._armed = False
            return None
        elif self.stage and self.confirming_click(event):
            return self._commit()
        elif event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS' and self.stage:
            return self._commit()
        if self.stage:
            self.set_preview(self.outline())
        return None

    def _commit(self):
        pts = self.outline()
        if not pts:
            return None
        self.commit_shape(pts)
        return {'FINISHED'}


class FK_OT_draw_circle(_RoundTool, bpy.types.Operator):
    """Circle: click the centre, drag the radius (or type it); + / - change the sides"""
    bl_idname = "forgekit.draw_circle"
    bl_label = "Circle"
    default_sides = 24  # SketchUp's default circle


class FK_OT_draw_polygon(_RoundTool, bpy.types.Operator):
    """Polygon: click the centre, drag to a corner (or type the radius); + / - change the sides"""
    bl_idname = "forgekit.draw_polygon"
    bl_label = "Polygon"
    default_sides = 6


class FK_OT_draw_line(_DrawTool, bpy.types.Operator):
    """Line: click point after point; click the first point again (or Enter) to close
    the outline into a face. Type a number for the next segment's exact length"""
    bl_idname = "forgekit.draw_line"
    bl_label = "Line"

    def begin(self, context):
        self.points = []  # 2D, the first is (0, 0) = p0

    def next_point(self):
        q = self.mouse2d
        if q is None:
            return None
        vals = self.typed_values()
        if vals and self.points:
            last = Vector(self.points[-1])
            d = q - last
            if d.length > 1e-9:
                q = last + d.normalized() * abs(vals[0])
        return q

    def status(self):
        if not self.stage:
            return "click the first point"
        nxt = self.next_point()
        seg = (nxt - Vector(self.points[-1])).length if nxt is not None else 0.0
        return f"{len(self.points)} points, segment {seg:.2f} mm"

    def _closing(self, context, q):
        """True if q is within the snap distance of the first point (on screen)."""
        if len(self.points) < 3 or q is None:
            return False
        region, rv3d = context.region, context.region_data
        a = view3d_utils.location_3d_to_region_2d(region, rv3d, self.to_world(self.from_2d(self.points[0])))
        b = view3d_utils.location_3d_to_region_2d(region, rv3d, self.to_world(self.from_2d(q)))
        return a is not None and b is not None and (a - b).length < SNAP_PX

    def step(self, context, event):
        if self.stage and self.handle_typing(event):
            pass
        elif event.type == 'MOUSEMOVE' and self.stage:
            q = self.mouse_on_plane(context, event)
            if q is not None:
                self.mouse2d = q
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if not self.stage:
                if self.lock_plane(context, event):
                    self.stage = 1
                    self.points = [(0.0, 0.0)]
                    self.mouse2d = Vector((0, 0))
                return None
            q = self.next_point()
            if self._closing(context, q):
                self._close_pending = True
                return None
            if q is not None and (q - Vector(self.points[-1])).length > 1e-6:
                self.points.append((q.x, q.y))
                self.typed = ""
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and getattr(self, "_close_pending", False):
            return self._commit()
        elif event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS' and self.stage:
            q = self.next_point()
            if self.typed and q is not None:  # Enter after a typed length places that point
                self.points.append((q.x, q.y))
                self.typed = ""
                return None
            return self._commit()
        elif event.type == 'BACK_SPACE' and event.value == 'PRESS' and len(self.points) > 1:
            self.points.pop()
        if self.stage:
            nxt = self.next_point()
            pts = self.points + ([(nxt.x, nxt.y)] if nxt is not None else [])
            self.snapped = self._closing(context, nxt) or self.snapped
            self.set_preview(pts, closed=False)
        return None

    def _commit(self):
        if len(self.points) < 3:
            self.report({'WARNING'}, "Line: an outline needs at least 3 points")
            return None
        self.commit_shape(self.points)
        return {'FINISHED'}


class FK_OT_offset(_DrawTool, bpy.types.Operator):
    """Offset: click a face, drag inward (or type the distance): splits a ring off its
    inside, leaving an inner face to push/pull"""
    bl_idname = "forgekit.offset"
    bl_label = "Offset"
    needs_face = True

    def begin(self, context):
        self.orig = None
        self.preview_me = None
        self.distance = 0.0

    def status(self):
        return "click a face" if not self.stage else f"{self.distance:.2f} mm"

    def _show(self):
        new = self.orig.copy()
        try:
            _sketch.offset(new, self.p0, self.n_local, self.distance)
        except ValueError:
            bpy.data.meshes.remove(new)
            return
        old, self.preview_me = self.preview_me, new
        self.ob.data = new
        if old is not None:
            bpy.data.meshes.remove(old)

    def _restore(self):
        if self.orig is not None:
            self.ob.data = self.orig
        if self.preview_me is not None:
            bpy.data.meshes.remove(self.preview_me)
            self.preview_me = None

    def _finish(self, context):
        self._restore()
        super()._finish(context)

    def step(self, context, event):
        if self.stage and self.handle_typing(event):
            vals = self.typed_values()
            if vals:
                self.distance = abs(vals[0])
                self._show()
            return None
        if event.type == 'MOUSEMOVE' and self.stage and not self.typed:
            q = self.mouse_on_plane(context, event)
            if q is not None:
                self.distance = round(q.length) if event.ctrl else round(q.length, 2)
                if self.distance > 0:
                    self._show()
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS' and not self.stage:
            if self.lock_plane(context, event):
                self.stage = 1
                self._armed = False
                self.orig = self.ob.data
            return None
        elif self.stage and self.confirming_click(event):
            return self._commit()
        elif event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS' and self.stage:
            return self._commit()
        return None

    def _commit(self):
        if self.distance <= 0:
            return None
        self._restore()
        api.offset(self.ob, (tuple(self.p0), tuple(self.n_local)), self.distance)
        self.orig = None
        return {'FINISHED'}


CLASSES = (FK_OT_draw_rect, FK_OT_draw_circle, FK_OT_draw_polygon, FK_OT_draw_line, FK_OT_offset)
