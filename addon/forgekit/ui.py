"""Sidebar (N-panel > Forge Kit), File > Import > SVG solid, and the push/pull tool (P)."""
import bpy
from bpy_extras import view3d_utils
from bpy_extras.io_utils import ImportHelper
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import api, tools, workspace
from .core import recipe
from .modeling import pushpull as _pp


class FK_OT_bracket(bpy.types.Operator):
    bl_idname = "forgekit.bracket"
    bl_label = "Bracket"
    bl_options = {'REGISTER', 'UNDO'}

    width: bpy.props.FloatProperty(name="Width", default=30, min=5, unit='LENGTH')
    leg_a: bpy.props.FloatProperty(name="Base leg", default=40, min=5)
    leg_b: bpy.props.FloatProperty(name="Upright leg", default=30, min=5)
    thickness: bpy.props.FloatProperty(name="Thickness", default=4, min=0.5)
    holes: bpy.props.IntProperty(name="Holes", default=4, min=0, max=12)
    hole_d: bpy.props.FloatProperty(name="Hole diameter", default=5, min=0.5)
    bevel: bpy.props.FloatProperty(name="Bevel", default=0.6, min=0)
    seed: bpy.props.IntProperty(name="Seed", default=0)

    def execute(self, context):
        p = {k: getattr(self, k) for k in
             ("width", "leg_a", "leg_b", "thickness", "holes", "hole_d", "bevel", "seed")}
        try:
            ob = api.generate("bracket", location=context.scene.cursor.location, **p)
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        _select_only(context, ob)
        return {'FINISHED'}


class FK_OT_import_svg(bpy.types.Operator, ImportHelper):
    """Extrude an SVG's shapes into a solid part (1 SVG px = 1 mm by default)"""
    bl_idname = "forgekit.import_svg"
    bl_label = "SVG Solid"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".svg"
    filter_glob: bpy.props.StringProperty(default="*.svg", options={'HIDDEN'})
    depth: bpy.props.FloatProperty(name="Depth (mm)", default=5, min=0.01)
    bevel: bpy.props.FloatProperty(name="Edge round (mm)", default=0, min=0)
    bevel_segments: bpy.props.IntProperty(name="Round segments", default=3, min=1, max=12)
    px_mm: bpy.props.FloatProperty(name="mm per SVG px", default=1.0, min=0.001)
    size: bpy.props.FloatProperty(name="Fit size (mm, 0 = off)", default=0, min=0)

    def execute(self, context):
        try:
            ob = api.svg(self.filepath, depth=self.depth, bevel=min(self.bevel, self.depth / 2),
                         bevel_segments=self.bevel_segments, px_mm=self.px_mm, size=self.size,
                         location=context.scene.cursor.location)
        except (ValueError, OSError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        _select_only(context, ob)
        return {'FINISHED'}


MOD_KINDS = [("bevel", "Bevel", "Round the edges"), ("array", "Array", "Repeat along X"),
             ("mirror", "Mirror", "Mirror across X"), ("solidify", "Shell", "Give surfaces thickness"),
             ("subdivide", "Smooth", "Subdivision smoothing"), ("twist", "Twist", "Twist around Z"),
             ("bend", "Bend", "Bend around Z"), ("taper", "Taper", "Taper along Z")]


class FK_OT_modify(bpy.types.Operator):
    """Add a live modifier to the active object; tweak it in the Modifier properties"""
    bl_idname = "forgekit.modify"
    bl_label = "Add Modifier"
    bl_options = {'REGISTER', 'UNDO'}

    kind: bpy.props.EnumProperty(name="Modifier", items=MOD_KINDS)

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.active_object.type in {'MESH', 'CURVE'}

    def execute(self, context):
        ob = context.active_object
        dims = ob.dimensions
        defaults = {"bevel": dict(width=0.5, segments=3), "array": dict(count=3, spacing=(dims.x * 1.1, 0, 0)),
                    "mirror": dict(axis="x"), "solidify": dict(thickness=2.0),
                    "subdivide": dict(levels=1), "twist": dict(angle=45, axis="Z"),
                    "bend": dict(angle=45, axis="Z"), "taper": dict(factor=0.5, axis="Z")}
        api.modify(ob, self.kind, **defaults[self.kind])
        return {'FINISHED'}


def _select_only(context, ob):
    for o in context.selected_objects:
        o.select_set(False)
    ob.select_set(True)
    context.view_layer.objects.active = ob


def _pick_face(context, event):
    """Ray from the mouse -> (object, local point, local face normal) on a mesh's own
    (unmodified) faces, or None."""
    region, rv3d = context.region, context.region_data
    co = (event.mouse_region_x, event.mouse_region_y)
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
    dg = context.evaluated_depsgraph_get()
    hit, _, _, _, ob, _ = context.scene.ray_cast(dg, origin, direction)
    if not hit or ob is None or ob.type != 'MESH':
        return None
    inv = ob.matrix_world.inverted()
    o_l, d_l = inv @ origin, (inv.to_3x3() @ direction).normalized()
    me = ob.data
    tree = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [tuple(p.vertices) for p in me.polygons])
    loc, _, idx, _ = tree.ray_cast(o_l, d_l)
    if loc is None:
        return None
    return ob, loc, me.polygons[idx].normal.copy()


class FK_OT_pushpull(bpy.types.Operator):
    """SketchUp-style push/pull: click a face and drag. Type a number for exact mm,
    Ctrl snaps to 1 mm, Enter/click confirms, Esc/right-click cancels"""
    bl_idname = "forgekit.pushpull"
    bl_label = "Push/Pull"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        picked = _pick_face(context, event)
        if tools.DEBUG:
            print(f"[fk] pushpull invoke at ({event.mouse_region_x},{event.mouse_region_y}) picked="
                  f"{None if picked is None else (picked[0].name, tuple(round(c, 2) for c in picked[1]), tuple(picked[2]))}",
                  flush=True)
        if picked is None:
            self.report({'INFO'}, "Push/Pull: point at a face of a mesh")
            return {'CANCELLED'}
        self.ob, self.pt, self.n = picked
        self.orig = self.ob.data
        self.preview = None
        self.start = Vector((event.mouse_region_x, event.mouse_region_y))
        self.typed = ""
        self.distance = 0.0
        mw = self.ob.matrix_world
        w0 = mw @ self.pt
        w1 = mw @ (self.pt + self.n)  # 1 mm along the face normal
        r, rv3d = context.region, context.region_data
        a = view3d_utils.location_3d_to_region_2d(r, rv3d, w0)
        b = view3d_utils.location_3d_to_region_2d(r, rv3d, w1)
        self.px_per_mm = (b - a) if (a and b and (b - a).length > 1e-3) else Vector((0, 1))
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _header(self, context):
        src = f"[{self.typed}]" if self.typed else ""
        context.area.header_text_set(f"Push/Pull {self.distance:+.2f} mm {src}")
        context.workspace.status_text_set(
            "Push/Pull:  move = distance   ·   type a number = exact mm   ·   Ctrl = whole mm   ·   "
            "click / Enter = confirm   ·   Esc / right-click = cancel")

    def _clear(self, context):
        context.area.header_text_set(None)
        context.workspace.status_text_set(None)

    def _show(self, d):
        """Preview: a throwaway copy of the original mesh with the push/pull applied."""
        new = self.orig.copy()
        try:
            _pp.apply(new, self.pt, self.n, d)
        except ValueError:
            bpy.data.meshes.remove(new)
            return
        old = self.preview
        self.ob.data = new
        self.preview = new
        if old is not None:
            bpy.data.meshes.remove(old)

    def _restore(self):
        self.ob.data = self.orig
        if self.preview is not None:
            bpy.data.meshes.remove(self.preview)
            self.preview = None

    def modal(self, context, event):
        if tools.DEBUG and event.type not in {'TIMER', 'TIMER_REPORT', 'INBETWEEN_MOUSEMOVE'}:
            print(f"[fk] pushpull {event.type} {event.value} d={self.distance} typed={self.typed!r}", flush=True)
        if event.type == 'MOUSEMOVE' and not self.typed:
            delta = Vector((event.mouse_region_x, event.mouse_region_y)) - self.start
            d = delta.dot(self.px_per_mm) / self.px_per_mm.length_squared
            self.distance = round(d) if event.ctrl else round(d, 1)
            self._show(self.distance)
        elif event.value == 'PRESS' and (event.unicode in "0123456789.-" and event.unicode):
            self.typed += event.unicode
            try:
                self.distance = float(self.typed)
                self._show(self.distance)
            except ValueError:
                pass
        elif event.type == 'BACK_SPACE' and event.value == 'PRESS':
            self.typed = self.typed[:-1]
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self._armed = True  # confirm on the release, so the click doesn't leak (see tools.py)
        elif ((event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS')
              or (event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and getattr(self, "_armed", False))):
            self._restore()
            self._clear(context)
            if abs(self.distance) > 1e-6:
                api.pushpull(self.ob, (tuple(self.pt), tuple(self.n)), self.distance)
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._restore()
            self._clear(context)
            return {'CANCELLED'}
        self._header(context)
        return {'RUNNING_MODAL'}


class FK_OT_merge(bpy.types.Operator):
    bl_idname = "forgekit.merge"
    bl_label = "Merge Selected"
    bl_options = {'REGISTER', 'UNDO'}

    op: bpy.props.EnumProperty(name="Operation", items=[(o, o.replace("_", " ").title(), "")
                                                      for o in ("smooth_union", "union",
                                                                "smooth_subtract", "subtract",
                                                                "intersect", "weld_bead")])
    radius: bpy.props.FloatProperty(name="Blend radius", default=2, min=0.01)
    voxel: bpy.props.FloatProperty(name="Voxel size (0 = auto)", default=0, min=0)

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type in {'MESH', 'CURVE'}]
        if len(objs) < 2:
            self.report({'ERROR'}, "select at least two mesh/curve objects")
            return {'CANCELLED'}
        act = context.view_layer.objects.active
        if act in objs:  # active object first: it is the one subtracted from
            objs.remove(act)
            objs.insert(0, act)
        ob = api.merge(objs, op=self.op, radius=self.radius, voxel=self.voxel or None)
        context.view_layer.objects.active = ob
        ob.select_set(True)
        return {'FINISHED'}


class FK_OT_rebuild(bpy.types.Operator):
    bl_idname = "forgekit.rebuild"
    bl_label = "Rebuild Merge"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        r = ob and recipe.load(ob)
        return bool(r and r["kind"] == "merge")

    def execute(self, context):
        api.rebuild(context.active_object)
        return {'FINISHED'}


class _FKPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Forge Kit"


class FK_PT_main(_FKPanel, bpy.types.Panel):
    bl_label = "Forge Kit"

    def draw(self, context):
        layout = self.layout
        if not workspace.is_ready(context.scene):
            col = layout.column()
            col.scale_y = 2.0
            col.alert = True
            col.operator("forgekit.setup", text="Start Forge Kit", icon='TOOL_SETTINGS')
            layout.label(text="Sets millimetres, opens the tools", icon='INFO')
            layout.separator()

        # Instructor: what the active tool does, in three steps (SketchUp's Instructor)
        box = layout.box()
        current = workspace.active_tool(context)
        tool = next((t for t in workspace.TOOLS if t[0] == current), None)
        if tool:
            box.label(text=tool[1], icon=tool[3])
            for i, step in enumerate(tool[5], 1):
                box.label(text=f"{i}. {step}")
        else:
            box.label(text="Pick a tool below (or on the left toolbar)", icon='HAND')
            box.label(text="Draw a shape, then Push/Pull it into 3D")

        layout.label(text="Draw & Shape")
        col = layout.column()
        col.scale_y = 1.3
        workspace.draw_tool_buttons(col, context, columns=2)


class FK_PT_modify(_FKPanel, bpy.types.Panel):
    bl_label = "Modify"
    bl_parent_id = "FK_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        if context.active_object is None:
            self.layout.label(text="Select a part first", icon='INFO')
        grid = self.layout.grid_flow(columns=2, even_columns=True, align=True)
        for kind, label, _ in MOD_KINDS:
            grid.operator("forgekit.modify", text=label).kind = kind
        self.layout.label(text="Tweak them in Modifier properties", icon='MODIFIER')


class FK_PT_parts(_FKPanel, bpy.types.Panel):
    bl_label = "Import & Parts"
    bl_parent_id = "FK_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        col = self.layout.column(align=True)
        col.operator("forgekit.import_svg", text="SVG Solid…", icon='FILE_IMAGE')
        col.operator("forgekit.bracket", text="Bracket", icon='MOD_BUILD')


class FK_PT_merge(_FKPanel, bpy.types.Panel):
    bl_label = "Merge"
    bl_parent_id = "FK_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="Select 2+ parts, then:")
        col.operator("forgekit.merge", icon='AUTOMERGE_ON')
        col.operator("forgekit.rebuild", icon='FILE_REFRESH')


class FK_PT_selected(_FKPanel, bpy.types.Panel):
    bl_label = "Selected Part"
    bl_parent_id = "FK_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        ob = context.active_object
        r = ob and recipe.load(ob)
        if not r:
            self.layout.label(text="No Forge Kit part selected")
            return
        box = self.layout.box()
        box.label(text=f"{ob.name}  ({r['kind']}: {r['id']})")
        for k, v in r["params"].items():
            if k not in ("points", "svg"):
                box.label(text=f"{k} = {v}")
        for op in r.get("ops", []):
            if op["op"] == "pushpull":
                box.label(text=f"push/pull {op['distance']:+g} mm")
            elif op["op"] == "draw":
                box.label(text=f"draw {len(op['points'])}-point shape")
            elif op["op"] == "offset":
                box.label(text=f"offset {op['distance']:g} mm")


class FK_PT_keys(_FKPanel, bpy.types.Panel):
    bl_label = "Keys"
    bl_parent_id = "FK_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        col = self.layout.column(align=True)
        for keys, what in (("type numbers", "exact size in mm"), ("Ctrl", "snap to whole mm"),
                           ("Enter / click", "confirm"), ("Esc / right-click", "cancel"),
                           ("P", "push/pull from any tool"), ("+ / -, wheel", "circle/polygon sides"),
                           ("Home", "frame everything"), ("Ctrl+Z", "undo")):
            row = col.row()
            row.label(text=keys)
            row.label(text=what)


def _menu_import(self, context):
    self.layout.operator(FK_OT_import_svg.bl_idname, text="Forge Kit SVG Solid (.svg)")


CLASSES = (FK_OT_bracket, FK_OT_import_svg, FK_OT_modify, FK_OT_pushpull, FK_OT_merge,
           FK_OT_rebuild) + tools.CLASSES + (FK_PT_main, FK_PT_modify, FK_PT_parts, FK_PT_merge,
                                             FK_PT_selected, FK_PT_keys)
_keymaps = []


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    workspace.register()
    bpy.types.TOPBAR_MT_file_import.append(_menu_import)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:  # P in Object Mode, like SketchUp (unused by default there)
        km = kc.keymaps.new(name="Object Mode", space_type='EMPTY')
        _keymaps.append((km, km.keymap_items.new(FK_OT_pushpull.bl_idname, 'P', 'PRESS')))


def unregister():
    for km, kmi in _keymaps:
        km.keymap_items.remove(kmi)
    _keymaps.clear()
    bpy.types.TOPBAR_MT_file_import.remove(_menu_import)
    workspace.unregister()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
