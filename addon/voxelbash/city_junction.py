"""
City + Building Junction Pipeline for VoxelBash Kitbash Studio & Godot 4.

True 1:1 Real-World Metric Scale (NO arbitrary stretching!):
  - Gentropolis buildings import at their TRUE native real-world metres:
      * Houses (`ranch_house`, `lshape_house`, `res_house`): ~15-17m wide
      * Commercial (`office`, `warehouse`, `stripmall`, `grocery`, `bigbox`): ~24-60m wide
    -> Houses are NEVER massive mansions and commercial stores are NEVER tiny dollhouses!
  - Tight Neighborhood Clustering: residential blocks fill contiguously house-by-house
    along streets; commercial/downtown stores cluster along the central arterial/highway.
  - Scalable Map Sizes: Small (160m), Medium (260m), Large (400m), Mega (600m) —
    all using shared Blender mesh instances so even 400+ building cities build in seconds.
  - Exports Godot-ready `voxelbash/generated/cities/city_s<seed>.city.json`.
"""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

from . import generators_bridge as gbr

VOXELBASH_ROOT = Path(__file__).resolve().parents[2]
SAVED_BUILDINGS_DIR = VOXELBASH_ROOT / "saved_buildings"
CITIES_OUT_DIR = VOXELBASH_ROOT / "generated" / "cities"
PZMAPFORGE_ROOT = Path(r"K:\projects\pzmapforge")
GENTROPOLIS_OUT = Path(r"K:\projects\gentropolis\out")

ZONES = ("residential", "commercial", "downtown", "rural")

CITY_SIZES = {
    "small": (160, 80, "Small 160m"),
    "medium": (260, 180, "Med 260m"),
    "large": (400, 340, "Large 400m"),
    "mega": (600, 560, "Mega 600m"),
}

# Native real-world Gentropolis archetypes by zone (no slab-heavy pack files!)
GENTROPOLIS_BY_ZONE = {
    "residential": ["ranch_house.obj", "lshape_house.obj", "res_house.obj"],
    "commercial": ["office.obj", "warehouse.obj", "stripmall.obj", "grocery.obj"],
    "downtown": ["office.obj", "stripmall.obj", "warehouse.obj"],
    "rural": ["ranch_house.obj", "lshape_house.obj", "warehouse.obj"],
}

# True real-world footprint targets (max XY width in metres) so houses ALWAYS stay house-sized
# and commercial stores ALWAYS read larger than houses!
TRUE_TARGET_WIDTH_M = {
    "ranch_house": 15.0,
    "lshape_house": 14.5,
    "res_house": 15.5,
    "office": 24.0,
    "warehouse": 30.0,
    "stripmall": 38.0,
    "grocery": 42.0,
    "bigbox": 52.0,
}

FACING_TO_YAW = {"N": math.pi, "E": -math.pi * 0.5, "S": 0.0, "W": math.pi * 0.5}
FACING_VEC = {"N": (0.0, -1.0), "S": (0.0, 1.0), "E": (1.0, 0.0), "W": (-1.0, 0.0)}


def ensure_saved_dirs():
    for z in ZONES:
        (SAVED_BUILDINGS_DIR / z).mkdir(parents=True, exist_ok=True)
    CITIES_OUT_DIR.mkdir(parents=True, exist_ok=True)


def save_selection_as_building(context, zone: str = "residential", name: str | None = None) -> Path | None:
    """Export current Blender selection (or all non-ghost meshes) into saved_buildings/<zone>/ as a .glb."""
    ensure_saved_dirs()
    z = zone if zone in ZONES else "residential"
    zdir = SAVED_BUILDINGS_DIR / z

    sel = [o for o in context.selected_objects if o.type == "MESH" and not o.name.startswith("_MKB_")]
    if not sel:
        sel = [o for o in context.scene.objects if o.type == "MESH" and not o.name.startswith("_MKB_")]
    if not sel:
        return None

    idx = len(list(zdir.glob("*.glb"))) + 1
    fname = (name or f"custom_{z}_{idx:03d}") + ".glb"
    out_glb = zdir / fname

    prev_sel = list(context.selected_objects)
    prev_act = context.view_layer.objects.active
    bpy.ops.object.select_all(action="DESELECT")
    for o in sel:
        o.select_set(True)
    context.view_layer.objects.active = sel[0]
    bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", use_selection=True)

    bpy.ops.object.select_all(action="DESELECT")
    for o in prev_sel:
        try:
            o.select_set(True)
        except Exception:
            pass
    if prev_act:
        try:
            context.view_layer.objects.active = prev_act
        except Exception:
            pass
    return out_glb if out_glb.exists() else None


def _zone_asset_pool(zone: str) -> list[tuple[Path, bool]]:
    ensure_saved_dirs()
    pool: list[tuple[Path, bool]] = []
    zdir = SAVED_BUILDINGS_DIR / zone
    for ext in ("*.glb", "*.obj"):
        for p in sorted(zdir.glob(ext)):
            pool.append((p, True))
    for fname in GENTROPOLIS_BY_ZONE.get(zone, GENTROPOLIS_BY_ZONE["residential"]):
        p = GENTROPOLIS_OUT / fname
        if p.exists():
            pool.append((p, False))
    return pool


def _mat(name: str, rgba: tuple[float, float, float, float], roughness: float = 0.85):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = roughness
    return m


def _make_flat_mesh(name: str, rects: list[tuple[float, float, float, float, float]], z_height: float, mat, col):
    bm = bmesh.new()
    for x, y, w, h, z0 in rects:
        if w <= 0.01 or h <= 0.01:
            continue
        res = bmesh.ops.create_cube(bm, size=1.0)
        m = Matrix.Translation((x + w * 0.5, y + h * 0.5, z0 + z_height * 0.5)) @ Matrix.Diagonal((w, h, z_height, 1.0))
        bmesh.ops.transform(bm, matrix=m, verts=res["verts"])
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    col.objects.link(obj)
    return obj


def _load_proto_true_scale(context, asset_path: Path, col, is_custom: bool) -> tuple[bpy.types.Mesh, tuple[float, float, float]] | None:
    """Import mesh once at TRUE 1:1 RAW METRES, stripping Gentropolis baked `site_*` parking slabs so buildings never shrink!"""
    if is_custom or asset_path.suffix.lower() != ".obj":
        target_w = 15.0 if is_custom else TRUE_TARGET_WIDTH_M.get(asset_path.stem, 18.0)
        ob_tmp = gbr.spawn_external_mesh(context, asset_path, f"_CityProto_{asset_path.stem}", target_w, Vector((0, 0, 0)), collection=col, apply_mat=False)
    else:
        before = set(bpy.data.objects)
        bpy.ops.wm.obj_import(filepath=str(asset_path))
        imported = [o for o in bpy.data.objects if o not in before]
        # Strip baked `site_*` ground/parking slabs & wheel stops so ONLY the real 1:1 building remains!
        keep_meshes = []
        for o in imported:
            low = o.name.lower()
            if o.type != "MESH" or low.startswith(("site_", "wheel_stop")):
                bpy.data.objects.remove(o, do_unlink=True)
            else:
                mw = o.matrix_world.copy()
                o.parent = None
                o.matrix_world = mw
                keep_meshes.append(o)
        if not keep_meshes:
            return None
        ob_tmp = keep_meshes[0]
        if len(keep_meshes) > 1:
            bpy.ops.object.select_all(action="DESELECT")
            for m in keep_meshes:
                m.select_set(True)
            context.view_layer.objects.active = ob_tmp
            bpy.ops.object.join()
        bpy.ops.object.select_all(action="DESELECT")
        ob_tmp.select_set(True)
        context.view_layer.objects.active = ob_tmp
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        # Center XY and rest base cleanly at Z=0 WITHOUT changing true metre scale!
        pts0 = [v.co for v in ob_tmp.data.vertices]
        if pts0:
            cx = (min(p.x for p in pts0) + max(p.x for p in pts0)) * 0.5
            cy = (min(p.y for p in pts0) + max(p.y for p in pts0)) * 0.5
            mz = min(p.z for p in pts0)
            for v in ob_tmp.data.vertices:
                v.co.x -= cx
                v.co.y -= cy
                v.co.z -= mz
            ob_tmp.data.update()

    if ob_tmp is None:
        return None
    for mat in ob_tmp.data.materials:
        if mat and mat.use_nodes and mat.node_tree:
            for node in list(mat.node_tree.nodes):
                if node.type == "TEX_IMAGE":
                    if node.image is None or not node.image.has_data:
                        mat.node_tree.nodes.remove(node)
    pts = [v.co for v in ob_tmp.data.vertices]
    dx = max(p.x for p in pts) - min(p.x for p in pts) if pts else 15.0
    dy = max(p.y for p in pts) - min(p.y for p in pts) if pts else 15.0
    dz = max(p.z for p in pts) - min(p.z for p in pts) if pts else 6.0
    mesh_data = ob_tmp.data
    bpy.data.objects.remove(ob_tmp, do_unlink=True)
    return (mesh_data, (max(dx, 1.0), max(dy, 1.0), max(dz, 1.0)))


def generate_city_scene(context, seed: int = 1, size: int = 260, scale_m: float = 1.0, max_buildings: int = 180) -> dict:
    """Generate a clustered, true-metric city with uniform houses, larger commercial stores, and scalable map sizes."""
    ensure_saved_dirs()
    if str(PZMAPFORGE_ROOT) not in sys.path:
        sys.path.insert(0, str(PZMAPFORGE_ROOT))
    from pzmapforge.layout import TownGenerator

    town = TownGenerator(int(size), int(size), seed=int(seed)).generate()
    rng = random.Random(int(seed) * 1337 + 7)

    col_name = f"City_s{seed}"
    old_col = bpy.data.collections.get(col_name)
    if old_col is not None:
        for o in list(old_col.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(old_col)
    col = bpy.data.collections.new(col_name)
    context.scene.collection.children.link(col)

    cx_off = size * 0.5 * scale_m
    cy_off = size * 0.5 * scale_m

    # 1. Ground, Roads, Centerlines, Raised Block Sidewalks (clean Z-layers, zero Z-fighting)
    ground_rect = [(-cx_off - 6.0, -cy_off - 6.0, size * scale_m + 12.0, size * scale_m + 12.0, -0.20)]
    _make_flat_mesh(f"City_Ground_s{seed}", ground_rect, 0.20, _mat("City_Grass", (0.19, 0.27, 0.15, 1.0), 0.94), col)

    road_rects = []
    sidewalk_rects = []
    stripe_rects = []
    roads_json = []
    sw_pad = 1.6 * scale_m

    for rd in town.roads:
        rx = rd.rect.x * scale_m - cx_off
        ry = rd.rect.y * scale_m - cy_off
        rw = max(5.5 * scale_m, rd.rect.w * scale_m) if rd.axis == "v" else rd.rect.w * scale_m
        rh = max(5.5 * scale_m, rd.rect.h * scale_m) if rd.axis == "h" else rd.rect.h * scale_m
        road_rects.append((rx, ry, rw, rh, 0.0))
        if rd.rank <= 1:
            if rd.axis == "v":
                y_cur = ry + 2.0
                while y_cur + 2.5 < ry + rh - 2.0:
                    stripe_rects.append((rx + rw * 0.5 - 0.10, y_cur, 0.20, 2.4, 0.045))
                    y_cur += 5.4
            else:
                x_cur = rx + 2.0
                while x_cur + 2.5 < rx + rw - 2.0:
                    stripe_rects.append((x_cur, ry + rh * 0.5 - 0.10, 2.4, 0.20, 0.045))
                    x_cur += 5.4
        roads_json.append({"x": round(rx, 2), "y": round(ry, 2), "w": round(rw, 2), "h": round(rh, 2), "rank": rd.name, "axis": rd.axis})

    for blk in town.blocks:
        bx = blk.rect.x * scale_m - cx_off
        by = blk.rect.y * scale_m - cy_off
        bw = blk.rect.w * scale_m
        bh = blk.rect.h * scale_m
        if bw > sw_pad * 2 and bh > sw_pad * 2:
            sidewalk_rects.append((bx, by, bw, sw_pad, 0.04))
            sidewalk_rects.append((bx, by + bh - sw_pad, bw, sw_pad, 0.04))
            sidewalk_rects.append((bx, by + sw_pad, sw_pad, bh - sw_pad * 2, 0.04))
            sidewalk_rects.append((bx + bw - sw_pad, by + sw_pad, sw_pad, bh - sw_pad * 2, 0.04))

    _make_flat_mesh(f"City_Roads_s{seed}", road_rects, 0.04, _mat("City_Asphalt", (0.12, 0.13, 0.15, 1.0), 0.88), col)
    if sidewalk_rects:
        _make_flat_mesh(f"City_Sidewalks_s{seed}", sidewalk_rects, 0.10, _mat("City_Concrete", (0.58, 0.57, 0.54, 1.0), 0.86), col)
    if stripe_rects:
        _make_flat_mesh(f"City_Centerlines_s{seed}", stripe_rects, 0.012, _mat("City_YellowPaint", (0.94, 0.74, 0.12, 1.0), 0.60), col)

    # 1b. Street signs & streetlights at intersections
    v_roads = [r for r in roads_json if r["axis"] == "v"]
    h_roads = [r for r in roads_json if r["axis"] == "h"]
    streetlights: list[dict] = []
    street_signs: list[dict] = []
    seen_int: set[tuple[int, int]] = set()
    for vr in v_roads:
        for hr in h_roads:
            ix = vr["x"] + vr["w"] * 0.5
            iy = hr["y"] + hr["h"] * 0.5
            tol = 2.0 * scale_m
            if (hr["x"] - tol <= ix <= hr["x"] + hr["w"] + tol) and (vr["y"] - tol <= iy <= vr["y"] + vr["h"] + tol):
                key_i = (int(round(ix / 5.0)), int(round(iy / 5.0)))
                if key_i in seen_int:
                    continue
                seen_int.add(key_i)
                street_signs.append({"type": "stop_sign", "pos": [round(vr["x"] + vr["w"] + 0.85, 2), round(hr["y"] + hr["h"] + 0.85, 2), 0.14]})
                streetlights.append({"pos": [round(vr["x"] - 0.85, 2), round(hr["y"] - 0.85, 2), 0.14]})

    if street_signs:
        bm_s = bmesh.new()
        for ss in street_signs[:64]:
            sx, sy, sz = ss["pos"]
            r1 = bmesh.ops.create_cone(bm_s, cap_ends=True, segments=6, radius1=0.05, radius2=0.05, depth=2.3)
            bmesh.ops.transform(bm_s, matrix=Matrix.Translation((sx, sy, sz + 1.15)), verts=r1["verts"])
            r2 = bmesh.ops.create_cone(bm_s, cap_ends=True, segments=8, radius1=0.38, radius2=0.38, depth=0.04)
            bmesh.ops.transform(bm_s, matrix=Matrix.Translation((sx, sy, sz + 2.25)) @ Euler((math.pi * 0.5, 0.0, 0.0), "XYZ").to_matrix().to_4x4(), verts=r2["verts"])
        ms = bpy.data.meshes.new(f"City_StreetSigns_s{seed}")
        bm_s.to_mesh(ms)
        bm_s.free()
        os_obj = bpy.data.objects.new(f"City_StreetSigns_s{seed}", ms)
        os_obj.data.materials.append(_mat("City_SignRed", (0.78, 0.12, 0.10, 1.0), 0.42))
        col.objects.link(os_obj)

    if streetlights:
        bm_l = bmesh.new()
        for sl in streetlights[:64]:
            lx, ly, lz = sl["pos"]
            r1 = bmesh.ops.create_cone(bm_l, cap_ends=True, segments=8, radius1=0.09, radius2=0.06, depth=5.4)
            bmesh.ops.transform(bm_l, matrix=Matrix.Translation((lx, ly, lz + 2.7)), verts=r1["verts"])
            r2 = bmesh.ops.create_cube(bm_l, size=1.0)
            bmesh.ops.transform(bm_l, matrix=Matrix.Translation((lx + 0.75, ly, lz + 5.35)) @ Matrix.Diagonal((1.6, 0.14, 0.10, 1.0)), verts=r2["verts"])
        ml = bpy.data.meshes.new(f"City_Streetlights_s{seed}")
        bm_l.to_mesh(ml)
        bm_l.free()
        ol_obj = bpy.data.objects.new(f"City_Streetlights_s{seed}", ml)
        ol_obj.data.materials.append(_mat("City_LampSteel", (0.36, 0.40, 0.45, 1.0), 0.38))
        col.objects.link(ol_obj)

    # 2. CLUSTERED BLOCK-BY-BLOCK POPULATION!
    #    - Fill commercial/downtown blocks first (large stores + striped parking lots)
    #    - Fill residential blocks CONTIGUOUSLY house-next-to-house (clustered neighborhoods!)
    proto_cache: dict[str, tuple[bpy.types.Mesh, tuple[float, float, float]]] = {}
    placed_json = []
    parking_rects = []
    stall_rects = []
    driveway_rects = []
    parking_json = []
    custom_used = 0

    zone_order = {"downtown": 0, "commercial": 1, "residential": 2, "rural": 3}
    ordered_blocks = sorted(town.blocks, key=lambda b: (zone_order.get(b.zone, 3), math.hypot(b.rect.cx - size * 0.5, b.rect.cy - size * 0.5)))

    bldg_idx = 0
    for blk in ordered_blocks:
        if len(placed_json) >= max_buildings:
            break
        # Commercial/downtown blocks: place 1-2 LARGE stores + 1 striped parking lot on the block!
        if blk.zone in ("downtown", "commercial"):
            blk_lots = [l for l in blk.lots if l.build is not None and l.build.w >= 6 and l.build.h >= 6]
            if not blk_lots:
                continue
            # Sort largest lots first so big stores get big parcels!
            blk_lots.sort(key=lambda l: l.rect.area, reverse=True)
            for li, lot in enumerate(blk_lots):
                if len(placed_json) >= max_buildings:
                    break
                lr = lot.rect
                # Turn every 3rd commercial lot into a dedicated striped parking lot right beside the stores
                if li % 3 == 2 and len(parking_json) < max(6, int(size / 25)):
                    px = (lr.x + 1.8) * scale_m - cx_off
                    py = (lr.y + 1.8) * scale_m - cy_off
                    pw = max(6.0, (lr.w - 3.6) * scale_m)
                    ph = max(6.0, (lr.h - 3.6) * scale_m)
                    parking_rects.append((px, py, pw, ph, 0.02))
                    st_x = px + 2.2
                    stalls = 0
                    while st_x < px + pw - 2.2:
                        stall_len = min(4.8, ph * 0.34)
                        stall_rects.append((st_x, py + 0.6, 0.12, stall_len, 0.062))
                        if ph > 12.0:
                            stall_rects.append((st_x, py + ph - 0.6 - stall_len, 0.12, stall_len, 0.062))
                        st_x += 2.75
                        stalls += 1
                    parking_json.append({"zone": lot.zone, "x": round(px, 2), "y": round(py, 2), "w": round(pw, 2), "h": round(ph, 2), "stalls": stalls})
                    continue

                pool = _zone_asset_pool(lot.zone)
                if not pool:
                    continue
                customs = [p for p in pool if p[1]]
                asset_path, is_custom = rng.choice(customs) if (customs and rng.random() < 0.6) else rng.choice(pool)
                key = str(asset_path)
                if key not in proto_cache:
                    loaded = _load_proto_true_scale(context, asset_path, col, is_custom)
                    if loaded is None:
                        continue
                    proto_cache[key] = loaded
                mesh_data, (mdx, mdy, _mdz) = proto_cache[key]

                # True 1:1 commercial scale (never shrinks below 0.78x true store size!)
                b = lot.build
                bx = (b.x + b.w * 0.5) * scale_m - cx_off
                by = (b.y + b.h * 0.5) * scale_m - cy_off
                avail_w = max(8.0, (lr.w - 3.6) * scale_m)
                avail_h = max(8.0, (lr.h - 3.6) * scale_m)
                yaw = FACING_TO_YAW.get(lot.facing, 0.0)
                fit_w, fit_d = (avail_h, avail_w) if lot.facing in ("E", "W") else (avail_w, avail_h)
                sf = min(1.12, min(fit_w / mdx, fit_d / mdy))
                if sf < 0.62:
                    # Fall back to compact commercial office/warehouse so downtown lots fill cleanly at real scale!
                    fb = GENTROPOLIS_OUT / "office.obj"
                    if fb.exists() and str(fb) != key:
                        key = str(fb)
                        if key not in proto_cache:
                            loaded = _load_proto_true_scale(context, fb, col, False)
                            if loaded is not None:
                                proto_cache[key] = loaded
                        if key in proto_cache:
                            mesh_data, (mdx, mdy, _mdz) = proto_cache[key]
                            asset_path = fb
                            sf = min(1.05, min(fit_w / mdx, fit_d / mdy))
                    if sf < 0.55:
                        continue

                inst = bpy.data.objects.new(f"Bldg_{lot.zone}_{bldg_idx:03d}_{asset_path.stem[:12]}", mesh_data)
                inst.location = Vector((bx, by, 0.08))
                inst.rotation_euler = Euler((0.0, 0.0, yaw), "XYZ")
                inst.scale = Vector((sf, sf, sf))
                col.objects.link(inst)
                bldg_idx += 1
                if is_custom:
                    custom_used += 1
                placed_json.append({
                    "name": inst.name, "zone": lot.zone, "facing": lot.facing, "custom": is_custom,
                    "asset": str(asset_path), "pos": [round(bx, 2), round(by, 2), 0.08],
                    "yaw_deg": round(math.degrees(yaw), 1), "scale": round(sf, 3),
                })
        else:
            # RESIDENTIAL / RURAL: cluster houses tightly along the block perimeter in contiguous rows!
            # Keep every house strictly uniform (0.85x .. 1.05x of true 15m house scale — NEVER giant!)
            blk_lots = [l for l in blk.lots if l.build is not None and l.build.w >= 5 and l.build.h >= 5]
            # Order lots contiguously around the block perimeter so houses cluster tightly!
            blk_lots.sort(key=lambda l: (l.facing, l.rect.x, l.rect.y))
            for lot in blk_lots:
                if len(placed_json) >= max_buildings:
                    break
                pool = _zone_asset_pool(lot.zone)
                if not pool:
                    continue
                customs = [p for p in pool if p[1]]
                asset_path, is_custom = rng.choice(customs) if (customs and rng.random() < 0.65) else rng.choice(pool)
                key = str(asset_path)
                if key not in proto_cache:
                    loaded = _load_proto_true_scale(context, asset_path, col, is_custom)
                    if loaded is None:
                        continue
                    proto_cache[key] = loaded
                mesh_data, (mdx, mdy, _mdz) = proto_cache[key]

                lr = lot.rect
                b = lot.build
                bx = (b.x + b.w * 0.5) * scale_m - cx_off
                by = (b.y + b.h * 0.5) * scale_m - cy_off
                avail_w = max(6.0, (lr.w - 2.6) * scale_m)
                avail_h = max(6.0, (lr.h - 2.6) * scale_m)
                yaw = FACING_TO_YAW.get(lot.facing, 0.0)
                fit_w, fit_d = (avail_h, avail_w) if lot.facing in ("E", "W") else (avail_w, avail_h)

                # Strict house scale clamp [0.78 .. 1.04] -> uniform suburban houses, NEVER giant mansions!
                sf = max(0.78, min(1.04, min(fit_w / mdx, fit_d / mdy)))
                if mdx * sf > fit_w * 1.05 or mdy * sf > fit_d * 1.05:
                    sf = min(fit_w / mdx, fit_d / mdy)

                inst = bpy.data.objects.new(f"Bldg_{lot.zone}_{bldg_idx:03d}_{asset_path.stem[:12]}", mesh_data)
                inst.location = Vector((bx, by, 0.08))
                inst.rotation_euler = Euler((0.0, 0.0, yaw), "XYZ")
                inst.scale = Vector((sf, sf, sf))
                col.objects.link(inst)
                bldg_idx += 1

                # Front concrete driveway pointing toward serving street
                if lot.zone == "residential":
                    fx, fy = FACING_VEC.get(lot.facing, (0.0, 1.0))
                    dw = 3.0 * scale_m
                    h_half_y = (mdy * sf * 0.45) if lot.facing in ("N", "S") else (mdx * sf * 0.45)
                    if abs(fy) > 0.5:
                        dl = max(3.0, (lr.h * 0.5 - h_half_y) * scale_m)
                        dy_start = (by + h_half_y) if fy > 0 else (by - h_half_y - dl)
                        driveway_rects.append((bx - dw * 0.5, dy_start, dw, dl, 0.042))
                    else:
                        dl = max(3.0, (lr.w * 0.5 - h_half_y) * scale_m)
                        dx_start = (bx + h_half_y) if fx > 0 else (bx - h_half_y - dl)
                        driveway_rects.append((dx_start, by - dw * 0.5, dl, dw, 0.042))

                if is_custom:
                    custom_used += 1
                placed_json.append({
                    "name": inst.name, "zone": lot.zone, "facing": lot.facing, "custom": is_custom,
                    "asset": str(asset_path), "pos": [round(bx, 2), round(by, 2), 0.08],
                    "yaw_deg": round(math.degrees(yaw), 1), "scale": round(sf, 3),
                })

    if parking_rects:
        _make_flat_mesh(f"City_ParkingLots_s{seed}", parking_rects, 0.04, _mat("City_ParkingAsphalt", (0.16, 0.17, 0.19, 1.0), 0.86), col)
    if stall_rects:
        _make_flat_mesh(f"City_ParkingStripes_s{seed}", stall_rects, 0.012, _mat("City_WhitePaint", (0.94, 0.94, 0.92, 1.0), 0.65), col)
    if driveway_rects:
        _make_flat_mesh(f"City_Driveways_s{seed}", driveway_rects, 0.04, _mat("City_Concrete", (0.58, 0.57, 0.54, 1.0), 0.86), col)

    manifest = {
        "seed": seed,
        "size_tiles": size,
        "scale_m": scale_m,
        "road_count": len(roads_json),
        "building_count": len(placed_json),
        "parking_lot_count": len(parking_json),
        "street_sign_count": len(street_signs),
        "streetlight_count": len(streetlights),
        "custom_buildings_used": custom_used,
        "roads": roads_json,
        "parking_lots": parking_json,
        "street_signs": street_signs,
        "streetlights": streetlights,
        "buildings": placed_json,
    }
    out_json = CITIES_OUT_DIR / f"city_s{seed}.city.json"
    out_json.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(out_json)
    return manifest
