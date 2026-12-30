"""
Fast batch 3D thumbnail renderer for VoxelBash Kitbash Studio.
Renders 128x128 rim-lit dark-studio PNG thumbnails for:
  - All 14 procedural tiny hardware parts (`thumbs/hw_<id>.png`)
  - 100 curated, diverse bashkit-150k parts (20 per class: disc, slab, block, bar, rod)
    and writes `thumbs/catalog.json` so the Kitbash Studio 3-column tile grid loads
    instantly with zero lag!

Run with Blender 4.5 headless:
  "C:\\Program Files\\Blender Foundation\\Blender 4.5\\blender.exe" --background --python render_kitbash_thumbs.py
"""

from __future__ import annotations

import json
import math
import random
import sqlite3
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

VOXELBASH_ROOT = Path(r"C:\Users\gamma\.gemini\antigravity\scratch\voxelbash")
ADDON_DIR = VOXELBASH_ROOT / "addon"
THUMBS_DIR = VOXELBASH_ROOT / "thumbs"
THUMBS_DIR.mkdir(parents=True, exist_ok=True)

if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))

from voxelbash import machine_kitbash as mkb

CLASSES = ["disc", "slab", "block", "bar", "rod"]


def setup_thumb_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.eevee.taa_render_samples = 16
    scene.render.resolution_x = 128
    scene.render.resolution_y = 128
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"

    world = bpy.data.worlds.new("ThumbWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.12, 0.16, 0.22, 1.0)
        bg.inputs["Strength"].default_value = 0.75

    # Studio 3-point lighting for crisp hard-surface silhouettes
    lights = [
        ("Key", (1.2, -1.3, 1.4), 65.0, (1.0, 0.96, 0.92), 1.0),
        ("Rim", (-1.1, 1.2, 1.0), 55.0, (0.55, 0.85, 1.0), 0.9),
        ("Fill", (-1.0, -0.9, 0.6), 22.0, (0.85, 0.90, 1.0), 1.2),
    ]
    for name, loc, energy, col, size in lights:
        ld = bpy.data.lights.new(name, type="AREA")
        ld.energy = energy
        ld.color = col
        ld.size = size
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        lo.rotation_euler = (Vector((0, 0, 0.1)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lo)

    cam_d = bpy.data.cameras.new("ThumbCam")
    cam_d.lens = 55
    cam_o = bpy.data.objects.new("ThumbCam", cam_d)
    cam_o.location = (0.42, -0.46, 0.36)
    cam_o.rotation_euler = (Vector((0, 0, 0.08)) - cam_o.location).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(cam_o)
    scene.camera = cam_o
    return scene, cam_o


def frame_object(cam_o, obj):
    bpy.context.view_layer.update()
    pts = [obj.matrix_world @ v.co for v in obj.data.vertices]
    if not pts:
        return
    min_v = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    max_v = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (min_v + max_v) * 0.5
    radius = max((max_v - min_v).length * 0.5, 0.03)
    view_dir = Vector((0.68, -0.78, 0.56)).normalized()
    dist = radius * 2.45
    cam_o.location = center + view_dir * dist
    cam_o.rotation_euler = (center - cam_o.location).to_track_quat("-Z", "Y").to_euler()


def pick_diverse_150k(per_class: int = 20) -> dict[str, list[dict]]:
    db = Path(mkb.DEFAULT_DB_PATH)
    conn = sqlite3.connect(str(db))
    cur = conn.cursor()
    out: dict[str, list[dict]] = {}
    for cls_id in CLASSES:
        rows = cur.execute(
            "SELECT idx, shard, name, body, neg, detail, tris FROM parts "
            "WHERE cls = ? AND detail != 'none' AND tris BETWEEN 180 AND 5500 "
            "ORDER BY idx LIMIT 600",
            (cls_id,),
        ).fetchall()
        picked = []
        seen = set()
        for idx, shard, name, body, neg, detail, tris in rows:
            if len(picked) >= per_class:
                break
            sig = (body, neg, detail.split("+")[0])
            if sig in seen and len(rows) > per_class * 2:
                continue
            glb = Path(mkb.DEFAULT_BASHKIT_ROOT) / "glb" / shard / f"{name}.glb"
            if not glb.exists():
                continue
            seen.add(sig)
            picked.append({
                "idx": idx, "shard": shard, "name": name, "cls": cls_id,
                "body": body, "neg": neg, "detail": detail, "tris": tris,
            })
        out[cls_id] = picked
    conn.close()
    return out


def main() -> None:
    t0 = time.perf_counter()
    scene, cam_o = setup_thumb_scene()

    hw_mat = bpy.data.materials.new("Thumb_HW")
    hw_mat.use_nodes = True
    bsdf = hw_mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.52, 0.56, 0.62, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.78
    bsdf.inputs["Roughness"].default_value = 0.30

    bk_mat = bpy.data.materials.new("Thumb_BK")
    bk_mat.use_nodes = True
    bsdf2 = bk_mat.node_tree.nodes.get("Principled BSDF")
    bsdf2.inputs["Base Color"].default_value = (0.44, 0.52, 0.60, 1.0)
    bsdf2.inputs["Metallic"].default_value = 0.75
    bsdf2.inputs["Roughness"].default_value = 0.32

    catalog = {"hardware": [], "bashkit": {c: [] for c in CLASSES}}

    # 1. Render all 14 procedural tiny hardware thumbnails
    rng = random.Random(101)
    for key, label, fn in mkb.GENERATORS:
        obj = fn(rng, scale=0.22, collection=scene.collection, material=hw_mat, mark_asset=False)
        frame_object(cam_o, obj)
        thumb_name = f"hw_{key}.png"
        scene.render.filepath = str(THUMBS_DIR / thumb_name)
        bpy.ops.render.render(write_still=True)
        bpy.data.objects.remove(obj, do_unlink=True)
        catalog["hardware"].append({
            "id": key,
            "label": label.split("/")[0].strip(),
            "thumb": thumb_name,
        })

    # 2. Render 100 diverse bashkit-150k thumbnails (20 per class)
    picked = pick_diverse_150k(per_class=20)
    for cls_id, items in picked.items():
        for row in items:
            glb = Path(mkb.DEFAULT_BASHKIT_ROOT) / "glb" / row["shard"] / f"{row['name']}.glb"
            obj = mkb._spawn_bashkit_glb(
                bpy.context, glb, row["name"], 0.24, Vector((0, 0, 0)),
                apply_mat=False, mark_asset=False, collection=scene.collection,
            )
            if obj is None:
                continue
            obj.data.materials.clear()
            obj.data.materials.append(bk_mat)
            frame_object(cam_o, obj)
            thumb_name = f"bk_{row['name']}.png"
            scene.render.filepath = str(THUMBS_DIR / thumb_name)
            bpy.ops.render.render(write_still=True)
            mesh_data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh_data and mesh_data.users == 0:
                bpy.data.meshes.remove(mesh_data)
            row["thumb"] = thumb_name
            catalog["bashkit"][cls_id].append(row)

    cat_path = THUMBS_DIR / "catalog.json"
    cat_path.write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    total_thumbs = len(catalog["hardware"]) + sum(len(v) for v in catalog["bashkit"].values())
    print(f"[THUMBS] Rendered {total_thumbs} thumbnails -> {THUMBS_DIR} in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
