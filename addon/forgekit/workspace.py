"""Getting started: the Start button in the 3D view header, one-click scene set-up,
the tools on Blender's left toolbar, and the per-tool Instructor text.
See docs/UX.md for why it is built this way."""
import bpy

READY_KEY = "forgekit_ready"

# toolbar tool id, label, toolbar icon (Blender's own tool icons), UI icon, operator, Instructor steps
TOOLS = [
    ("forgekit.tool_rect", "Rectangle", "ops.gpencil.primitive_box", 'MESH_PLANE', "forgekit.draw_rect",
     ["Click a corner (face or ground)", "Click the opposite corner",
      "Or type 40,20 + Enter"]),
    ("forgekit.tool_circle", "Circle", "ops.gpencil.primitive_circle", 'MESH_CIRCLE', "forgekit.draw_circle",
     ["Click the centre", "Click again for the radius", "Or type the radius · +/- sides"]),
    ("forgekit.tool_polygon", "Polygon", "ops.mesh.primitive_cylinder_add_gizmo", 'SEQ_CHROMA_SCOPE',
     "forgekit.draw_polygon",
     ["Click the centre", "Click a corner (or type radius)", "+ / - or wheel: sides"]),
    ("forgekit.tool_line", "Line", "ops.gpencil.primitive_polyline", 'IPO_LINEAR', "forgekit.draw_line",
     ["Click point after point", "Click the first point to close", "Type a number: segment length"]),
    ("forgekit.tool_offset", "Offset", "ops.mesh.inset", 'MOD_OFFSET', "forgekit.offset",
     ["Click a face", "Move in, click (or type mm)", "Then Push/Pull the inner face"]),
    ("forgekit.tool_pushpull", "Push/Pull", "ops.mesh.extrude_region_move", 'MOD_SOLIDIFY', "forgekit.pushpull",
     ["Click a face", "Move out or in (or type mm)", "Click to finish · P any time"]),
]
TOOL_IDS = [t[0] for t in TOOLS]


def is_ready(scene):
    us = scene.unit_settings
    return bool(scene.get(READY_KEY)) and us.length_unit == 'MILLIMETERS' and abs(us.scale_length - 0.001) < 1e-9


def active_tool(context):
    ws = context.workspace
    try:
        t = ws.tools.from_space_view3d_mode('OBJECT', create=False)
    except (TypeError, AttributeError):
        return None
    return t.idname if t else None


def _is_factory_cube(ob):
    """True only for Blender's untouched startup cube: nothing else is ever removed."""
    if ob.name != "Cube" or ob.type != 'MESH' or ob.modifiers or ob.data.users != 1:
        return False
    if len(ob.data.vertices) != 8 or len(ob.data.polygons) != 6:
        return False
    return (ob.location.length < 1e-6 and ob.rotation_euler.to_quaternion().angle < 1e-6
            and all(abs(d - 2.0) < 1e-6 for d in ob.dimensions))


def _focus_forgekit_tab():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for region in area.regions:
                if region.type == 'UI':
                    try:
                        region.active_panel_category = "Forge Kit"
                    except (TypeError, ValueError):
                        pass
                    area.tag_redraw()
    return None


class FK_OT_setup(bpy.types.Operator):
    """Get this scene ready for Forge Kit: millimetres, view and grid for small parts,
    the drawing tools on the left toolbar and the Forge Kit panel open"""
    bl_idname = "forgekit.setup"
    bl_label = "Start Forge Kit"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        if context.mode != 'OBJECT' and context.active_object is not None:
            bpy.ops.object.mode_set(mode='OBJECT')
        us = scene.unit_settings
        us.system, us.scale_length, us.length_unit = 'METRIC', 0.001, 'MILLIMETERS'
        removed = []
        for ob in list(scene.objects):
            if _is_factory_cube(ob):
                me = ob.data
                bpy.data.objects.remove(ob, do_unlink=True)
                bpy.data.meshes.remove(me)
                removed.append("default cube")
        for area in context.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            space = area.spaces.active
            space.clip_start, space.clip_end = 0.1, 100000.0
            space.show_region_toolbar = True
            space.show_region_ui = True
            rv3d = space.region_3d
            rv3d.view_location = (0.0, 0.0, 0.0)
            rv3d.view_distance = 300.0
            window_region = next((r for r in area.regions if r.type == 'WINDOW'), None)
            if window_region is not None:
                with context.temp_override(area=area, region=window_region):
                    bpy.ops.wm.tool_set_by_id(name="forgekit.tool_rect", space_type='VIEW_3D')
        # the sidebar was only just opened: its tabs exist after the next redraw, so
        # bring the Forge Kit tab to the front a moment later
        bpy.app.timers.register(_focus_forgekit_tab, first_interval=0.15)
        scene[READY_KEY] = 1
        msg = "Forge Kit ready: millimetres, tools on the left toolbar"
        if removed:
            msg += " (removed the " + ", ".join(removed) + ")"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class FK_PT_header_tools(bpy.types.Panel):
    """The Forge Kit ▾ dropdown in the 3D view header."""
    bl_label = "Forge Kit"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'

    def draw(self, context):
        draw_tool_buttons(self.layout, context, columns=1)
        self.layout.separator()
        self.layout.operator("forgekit.import_svg", text="Import SVG Solid…", icon='FILE_IMAGE')
        self.layout.operator("forgekit.setup", text="Set Up Scene Again", icon='FILE_REFRESH')


def draw_tool_buttons(layout, context, columns=2):
    """Buttons that switch the toolbar tool (lit up when active)."""
    current = active_tool(context)
    grid = layout.grid_flow(columns=columns, even_columns=True, align=True)
    for tid, label, _icon, ui_icon, _op, _steps in TOOLS:
        op = grid.operator("wm.tool_set_by_id", text=label, icon=ui_icon, depress=(current == tid))
        op.name = tid
        op.space_type = 'VIEW_3D'


def draw_header(self, context):
    """Appended to the View / Select / Add / Object row of every 3D view header."""
    if context.area is None or context.area.type != 'VIEW_3D':
        return
    layout = self.layout
    layout.separator()
    if is_ready(context.scene):
        layout.popover(panel="FK_PT_header_tools", text="Forge Kit", icon='TOOL_SETTINGS')
    else:
        row = layout.row()
        row.alert = True  # highlighted until the scene is set up
        row.operator("forgekit.setup", text="Start Forge Kit", icon='TOOL_SETTINGS')


def _make_tool(tid, label, icon, op, steps):
    def draw_settings(context, layout, tool):
        layout.label(text=f"{label}:  " + "  ·  ".join(steps))
    return type(f"FK_TOOL_{tid.split('.')[-1]}", (bpy.types.WorkSpaceTool,), {
        "bl_space_type": 'VIEW_3D',
        "bl_context_mode": 'OBJECT',
        "bl_idname": tid,
        "bl_label": label,
        "bl_description": f"{label}: " + ". ".join(steps),
        "bl_icon": icon,
        "bl_widget": None,
        "bl_keymap": ((op, {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),),
        "draw_settings": staticmethod(draw_settings),
    })


TOOL_CLASSES = [_make_tool(tid, label, icon, op, steps) for tid, label, icon, _ui, op, steps in TOOLS]
CLASSES = (FK_OT_setup, FK_PT_header_tools)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    prev = None
    for i, cls in enumerate(TOOL_CLASSES):
        bpy.utils.register_tool(cls, after={prev} if prev else None, separator=(i == 0), group=False)
        prev = cls.bl_idname
    bpy.types.VIEW3D_MT_editor_menus.append(draw_header)


def unregister():
    bpy.types.VIEW3D_MT_editor_menus.remove(draw_header)
    for cls in reversed(TOOL_CLASSES):
        bpy.utils.unregister_tool(cls)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
