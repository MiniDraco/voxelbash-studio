"""
VoxelBash Studio Launcher Script for Blender.
Clears default scene, registers the VoxelBash addon, and boots directly
into the full-screen animated VoxelBash Studio interface.
"""

import os
import sys
import bpy

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.join(ROOT_DIR, "addon")
if ADDON_DIR not in sys.path:
    sys.path.insert(0, ADDON_DIR)

import voxelbash  # noqa: E402


def _clear_default_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def _find_view3d():
    wm = bpy.context.window_manager
    if not wm or not wm.windows:
        return None, None, None
    win = wm.windows[0]
    for area in win.screen.areas:
        if area.type == "VIEW_3D":
            for region in area.regions:
                if region.type == "WINDOW":
                    return win, area, region
    return None, None, None


def _boot_step_1_maximize():
    win, area, region = _find_view3d()
    if not area:
        return 0.15

    # Position camera nicely over the build plate
    rv3d = area.spaces.active.region_3d
    if rv3d:
        rv3d.view_location = (0.0, 0.0, 0.5)
        rv3d.view_distance = 12.0

    # Maximize 3D viewport FIRST so the new fullscreen area/region exists before modal start
    try:
        if not win.screen.show_fullscreen:
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.screen.screen_full_area(use_hide_panels=True)
    except Exception:
        pass

    bpy.app.timers.register(_boot_step_2_start_studio, first_interval=0.15)
    return None


def _boot_step_2_start_studio():
    win, area, region = _find_view3d()
    if not area:
        return 0.15

    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.voxelbash.start_studio("INVOKE_DEFAULT")
    return None


def main():
    _clear_default_scene()
    voxelbash.register()
    bpy.app.timers.register(_boot_step_1_maximize, first_interval=0.2)


if __name__ == "__main__":
    main()
