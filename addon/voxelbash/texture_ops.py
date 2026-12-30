"""
Auto-Loading Texture Folder & Texel-Locked Box UV Painter for VoxelBash.
Drop any .png / .jpg / .webp into `voxelbash/textures/` and click Reload (or restart)
to paint voxels with crisp, non-stretched textures just like colors!
"""

import os
import struct
import zlib
import subprocess
import bpy
import bmesh
from mathutils import Vector

from .state import STATE
from . import voxel_ops

TEXTURE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "textures",
)

_TEXTURE_LIST = None  # list of (display_name, full_path)


def _write_png_rgb(filepath: str, width: int, height: int, rows_rgb):
    """Pure-Python minimal PNG writer (zero external dependencies)."""
    raw = bytearray()
    for row in rows_rgb:
        raw.append(0)  # filter type 0
        raw.extend(row)

    def _chunk(ctype: bytes, data: bytes):
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")
    with open(filepath, "wb") as f:
        f.write(png)


def _ensure_starter_textures():
    os.makedirs(TEXTURE_DIR, exist_ok=True)
    existing = [f for f in os.listdir(TEXTURE_DIR) if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp"))]
    if existing:
        return

    w = h = 64
    # 1. Armor Plate (riveted sci-fi steel panel)
    rows = []
    for y in range(h):
        r = bytearray()
        for x in range(w):
            border = (x < 3 or x >= w - 3 or y < 3 or y >= h - 3)
            rivet = (x in (7, w - 8) and y in (7, h - 8))
            seam = (y == h // 2 and 6 < x < w - 6)
            if border or seam:
                c = (52, 62, 74)
            elif rivet:
                c = (155, 170, 185)
            else:
                v = 96 + ((x + y) % 3) * 2
                c = (v, v + 10, v + 22)
            r.extend(c)
        rows.append(r)
    _write_png_rgb(os.path.join(TEXTURE_DIR, "armor_plate.png"), w, h, rows)

    # 2. Hazard Stripes
    rows = []
    for y in range(h):
        r = bytearray()
        for x in range(w):
            band = ((x + y) // 10) % 2
            r.extend((235, 175, 25) if band == 0 else (34, 38, 44))
        rows.append(r)
    _write_png_rgb(os.path.join(TEXTURE_DIR, "hazard_stripes.png"), w, h, rows)

    # 3. Vent Grate
    rows = []
    for y in range(h):
        r = bytearray()
        for x in range(w):
            frame = (x < 4 or x >= w - 4 or y < 4 or y >= h - 4)
            slat = (y % 8 < 3)
            if frame:
                r.extend((85, 95, 108))
            elif slat:
                r.extend((24, 28, 34))
            else:
                r.extend((115, 126, 140))
        rows.append(r)
    _write_png_rgb(os.path.join(TEXTURE_DIR, "vent_grate.png"), w, h, rows)

    # 4. Carbon Grid
    rows = []
    for y in range(h):
        r = bytearray()
        for x in range(w):
            chk = ((x // 4) + (y // 4)) % 2
            r.extend((46, 52, 60) if chk == 0 else (28, 32, 38))
        rows.append(r)
    _write_png_rgb(os.path.join(TEXTURE_DIR, "carbon_grid.png"), w, h, rows)


def refresh_textures():
    global _TEXTURE_LIST
    _ensure_starter_textures()
    exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
    items = []
    for fname in sorted(os.listdir(TEXTURE_DIR)):
        if fname.lower().endswith(exts):
            label = os.path.splitext(fname)[0].replace("_", " ").title()[:14]
            items.append((label, os.path.join(TEXTURE_DIR, fname)))
    _TEXTURE_LIST = items
    return _TEXTURE_LIST


def list_textures():
    if _TEXTURE_LIST is None:
        return refresh_textures()
    return _TEXTURE_LIST


def apply_box_uv(obj, tex_scale: float = 1.0):
    """Apply clean texel-density-locked Box-Projected UVs to `obj` so textures never stretch."""
    if obj is None or obj.type != "MESH":
        return
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    uv_layer = bm.loops.layers.uv.verify()
    scale = max(0.05, tex_scale)
    for f in bm.faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for lp in f.loops:
            co = lp.vert.co
            if az >= ax and az >= ay:
                u, v = co.x, co.y
            elif ax >= ay and ax >= az:
                u, v = co.y, co.z
            else:
                u, v = co.x, co.z
            lp[uv_layer].uv = (u / scale + 0.5, v / scale + 0.5)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def get_texture_material(tex_idx: int):
    items = list_textures()
    if not items:
        return voxel_ops._get_default_material()
    idx = max(0, min(len(items) - 1, int(tex_idx)))
    label, fpath = items[idx]
    mat_name = f"VB_Tex_{os.path.basename(fpath)}"
    mat = bpy.data.materials.get(mat_name)
    if mat is None:
        mat = bpy.data.materials.new(mat_name)
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = nt.nodes.get("Principled BSDF")
        tex_node = nt.nodes.new("ShaderNodeTexImage")
        img = bpy.data.images.load(fpath, check_existing=True)
        tex_node.image = img
        if bsdf:
            nt.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])
            bsdf.inputs["Roughness"].default_value = 0.45
    return mat


def paint_texture_on_selected(context, tex_idx: int):
    """Select active texture (so new blocks use it) AND apply it with Box UVs to selected blocks!"""
    items = list_textures()
    if not items:
        STATE.show_toast("Drop PNG/JPG files into voxelbash/textures/")
        return
    STATE.active_texture_index = max(0, min(len(items) - 1, int(tex_idx)))
    mat = get_texture_material(STATE.active_texture_index)
    label = items[STATE.active_texture_index][0]

    # Switch viewport SOLID color_type to TEXTURE so painted textures show immediately!
    area, _reg, _rv3d = voxel_ops.get_active_view3d_region(context)
    if area and area.spaces and area.spaces.active:
        area.spaces.active.shading.color_type = "TEXTURE"

    objs = voxel_ops.get_selected_voxels()
    if objs:
        for o in objs:
            apply_box_uv(o, float(o.get("vb_grid_size", STATE.grid_size)))
            if o.data.materials:
                o.data.materials[0] = mat
            else:
                o.data.materials.append(mat)
        STATE.show_toast(f"Textured {len(objs)} block(s) -> {label}")
        voxel_ops.push_undo(f"VoxelBash Texture {label}")
    else:
        STATE.show_toast(f"Active Texture: {label}")


def open_textures_folder():
    _ensure_starter_textures()
    try:
        os.startfile(TEXTURE_DIR)
        STATE.show_toast("Opened textures/ — drop PNG/JPG & click Reload!")
    except Exception:
        STATE.show_toast(f"Folder: {TEXTURE_DIR}")
