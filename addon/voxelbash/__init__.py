"""
VoxelBash — Voxel-Bash + Vector-CAD Hybrid Studio for Blender & Godot.
"""

bl_info = {
    "name": "VoxelBash Studio",
    "author": "MiniDraco Studio",
    "version": (1, 0, 0),
    "blender": (4, 5, 0),
    "location": "3D Viewport > N-Panel > VoxelBash",
    "description": "Non-modeler 3D Studio: Infinite Voxels, 159k Visual Kitbash, 1-Click Game Asset Generators & SketchUp-Style Parametric CAD (ForgeKit)",
    "category": "3D View",
}

import sys
from pathlib import Path
import bpy

# Ensure bundled ForgeKit works cleanly when installed via Blender 'Install from Disk...' (.zip)
_BUNDLED_DIR = Path(__file__).resolve().parent / "_bundled"
if _BUNDLED_DIR.is_dir() and str(_BUNDLED_DIR) not in sys.path:
    sys.path.insert(0, str(_BUNDLED_DIR))

from . import modal_controller
from . import voxel_ops
from . import bashkit_mesh
from . import machine_kitbash
from . import kitbash_studio
from . import mcp_bridge

try:
    import forgekit as _forgekit
except Exception:
    _forgekit = None


class VOXELBASH_PT_QuickLaunch(bpy.types.Panel):
    """Minimal N-panel fallback so user can always re-enter VoxelBash from standard Blender UI."""
    bl_label = "VoxelBash Studio"
    bl_idname = "VOXELBASH_PT_quick_launch"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "VoxelBash"

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.scale_y = 1.5
        col.operator("voxelbash.start_studio", text="Enter VoxelBash Studio", icon="MESH_CUBE")
        col.operator("voxelbash.kitbash_studio", text="Enter Kitbash 150k Studio", icon="SNAP_ON")
        col.separator()
        col.operator("voxelbash.toggle_blender_ui", text="Toggle Clean / Blender UI", icon="WINDOW")


CLASSES = (
    modal_controller.VOXELBASH_OT_StartStudio,
    voxel_ops.VOXELBASH_OT_ToggleBlenderUI,
    VOXELBASH_PT_QuickLaunch,
) + bashkit_mesh.CLASSES + machine_kitbash.CLASSES + kitbash_studio.CLASSES


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.voxelbash_bk = bpy.props.PointerProperty(type=bashkit_mesh.VOXELBASH_PG_BashKitProps)
    bpy.types.Scene.mkb_props = bpy.props.PointerProperty(type=machine_kitbash.MKB_Properties)
    if _forgekit is not None:
        try:
            _forgekit.register()
        except Exception as exc:
            print("[VoxelBash] ForgeKit register warning:", exc)
    mcp_bridge.start_bridge()


def unregister():
    mcp_bridge.stop_bridge()
    kitbash_studio.stop_kitbash_session()
    modal_controller.stop_active_session()
    if _forgekit is not None:
        try:
            _forgekit.unregister()
        except Exception:
            pass
    if hasattr(bpy.types.Scene, "mkb_props"):
        del bpy.types.Scene.mkb_props
    if hasattr(bpy.types.Scene, "voxelbash_bk"):
        del bpy.types.Scene.voxelbash_bk
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass


if __name__ == "__main__":
    register()
