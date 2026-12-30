"""
City + Building Junction Pipeline for VoxelBash Kitbash Studio & Godot 4.

True 1:1 Metric Scale (1 tile = 1 metre):
  - Connected street hierarchy (pzmapforge): highway (10m) -> arterial (8m) -> collector (6m) -> street (5m)
  - Raised concrete sidewalks (+0.10m above asphalt, zero Z-fighting) + dashed yellow centerlines
  - Dense lot population (up to 65 buildings) matched by zone AND lot area so big-box stores
    land on large commercial parcels and houses land on residential parcels at consistent human scale
  - Properly oriented residential driveways pointing toward each lot's actual serving street (N/S/E/W)
  - Standalone striped commercial parking lots + human-scale streetlights (5.5m) & stop signs (2.4m)
  - Exports Godot-ready `voxelbash/generated/cities/city_s<seed>.city.json`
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
GENTROPOLIS_PACK = Path(r"K:\projects\gentropolis\geo\packs\perry_retail_v1\models")

ZONES = ("residential", "commercial", "downtown", "rural")

# Match building archetypes by zone + lot size so huge stores never shrink into dollhouses!
GENTROPOLIS_SMALL = ["ranch_house.obj", "lshape_house.obj", "res_house.obj"]
GENTROPOLIS_MEDIUM = ["office.obj", "stripmall_tenants.obj", "warehouse.obj"]
GENTROPOLIS_LARGE = ["grocery.obj", "stripmall.obj", "bigbox.obj", "warehouse.obj"]

# Target real-world height range (metres) per zone so every building reads at true human scale
TARGET_HEIGHT_M = {
    "residential": (5.2, 7.2),
    "commercial": (6.2, 8.8),
    "downtown": (9.5, 13.5),
    "rural": (5.5, 8.0),
}

FACING_TO_YAW = {
    "N": 0.0,
    "E": -math.pi * 0.5,
    "S": math.pi,
    "W": math.pi * 0.5,
}

FACING_VEC = {
    "N": (0.0, 1.0),
    "S": (0.0, -1.0),
    "E": (1.0, 0.0),
    "W": (-1.0, 0.0),
}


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


def _zone_asset_pool(zone: str, lot_area_m2: float) -> list[tuple[Path, bool]]:
    """Return list of (asset_path, is_custom) matched to zone AND lot footprint area."""
    ensure_saved_dirs()
    pool: list[tuple[Path, bool]] = []
    zdir = SAVED_BUILDINGS_DIR / zone
    for ext in ("*.glb", "*.obj"):
        for p in sorted(zdir.glob(ext)):
            pool.append((p, True))

    if zone == "residential":
        fnames = GENTROPOLIS_SMALL
    elif zone == "rural":
        fnames = ["warehouse.obj", "ranch_house.obj", "lshape_house.obj"]
    elif lot_area_m2 >= 420.0:
        fnames = GENTROPOLIS_LARGE
    else:
        fnames = GENTROPOLIS_MEDIUM

    for fname in fnames:
        p = GENTROPOLIS_OUT / fname
        if p.exists():
            pool.append((p, False))
    return pool


def _mat(name: str, rgba: tuple[float, float, float, float], roughness: float = 0.85, emission: tuple[float, float, float, float] | None = None):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = roughness
            if emission and "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = emission
                bsdf.inputs["Emission Strength"].default_value = 3.0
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


def generate_city_scene(context, seed: int = 1, size: int = 160, scale_m: float = 1.0, max_buildings: int = 64) -> dict:
    """Generate a dense, true-metric (1:1 m) street-hierarchy town populated with Saved + Gentropolis buildings."""
    ensure_saved_dirs()
    if str(PZMAPFORGE_ROOT) not in sys.path:
        sys.path.insert(0, str(PZMAPFORGE_ROOT))
    from pzmapforge.layout import TownGenerator

    town = TownGenerator(size, size, seed=int(seed)).generate()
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

    # 1. Layered ground / curbs / roads / markings (strictly separated in Z -> ZERO Z-fighting!)
    # Z layers: Grass [-0.20..0.00], Asphalt [0.00..0.04], Stripes [0.042..0.052], Sidewalk/Block [0.04..0.14], Buildings [0.14+]
    ground_rect = [(-cx_off - 4.0, -cy_off - 4.0, size * scale_m + 8.0, size * scale_m + 8.0, -0.20)]
    _make_flat_mesh(f"City_Ground_s{seed}", ground_rect, 0.20, _mat("City_Grass", (0.19, 0.27, 0.15, 1.0), 0.94), col)

    road_rects = []
    sidewalk_rects = []
    stripe_rects = []
    roads_json = []
    sw_pad = 1.6 * scale_m

    for rd in town.roads:
        rx = rd.rect.x * scale_m - cx_off
        ry = rd.rect.y * scale_m - cy_off
        rw = max(5.0 * scale_m, rd.rect.w * scale_m) if rd.axis == "v" else rd.rect.w * scale_m
        rh = max(5.0 * scale_m, rd.rect.h * scale_m) if rd.axis == "h" else rd.rect.h * scale_m
        road_rects.append((rx, ry, rw, rh, 0.0))
        # Dashed yellow centerline on highways & arterials
        if rd.rank <= 1:
            if rd.axis == "v":
                y_cur = ry + 2.0
                while y_cur + 2.5 < ry + rh - 2.0:
                    stripe_rects.append((rx + rw * 0.5 - 0.10, y_cur, 0.20, 2.4, 0.045))
                    y_cur += 5.2
            else:
                x_cur = rx + 2.0
                while x_cur + 2.5 < rx + rw - 2.0:
                    stripe_rects.append((x_cur, ry + rh * 0.5 - 0.10, 2.4, 0.20, 0.045))
                    x_cur += 5.2
        roads_json.append({"x": round(rx, 2), "y": round(ry, 2), "w": round(rw, 2), "h": round(rh, 2), "rank": rd.name, "axis": rd.axis})

    # Raised concrete sidewalks framing each city block cleanly (no overlap with road surface!)
    for blk in town.blocks:
        bx = blk.rect.x * scale_m - cx_off
        by = blk.rect.y * scale_m - cy_off
        bw = blk.rect.w * scale_m
        bh = blk.rect.h * scale_m
        if bw > sw_pad * 2 and bh > sw_pad * 2:
            # 4 crisp perimeter sidewalk strips around each block
            sidewalk_rects.append((bx, by, bw, sw_pad, 0.04))
            sidewalk_rects.append((bx, by + bh - sw_pad, bw, sw_pad, 0.04))
            sidewalk_rects.append((bx, by + sw_pad, sw_pad, bh - sw_pad * 2, 0.04))
            sidewalk_rects.append((bx + bw - sw_pad, by + sw_pad, sw_pad, bh - sw_pad * 2, 0.04))

    _make_flat_mesh(f"City_Roads_s{seed}", road_rects, 0.04, _mat("City_Asphalt", (0.12, 0.13, 0.15, 1.0), 0.88), col)
    if sidewalk_rects:
        _make_flat_mesh(f"City_Sidewalks_s{seed}", sidewalk_rects, 0.10, _mat("City_Concrete", (0.58, 0.57, 0.54, 1.0), 0.86), col)
    if stripe_rects:
        _make_flat_mesh(f"City_Centerlines_s{seed}", stripe_rects, 0.012, _mat("City_YellowPaint", (0.94, 0.74, 0.12, 1.0), 0.60), col)

    # 1b. Human-scale street signs (2.4m) & streetlights (5.5m) at intersections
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
                key_i = (int(round(ix / 4.0)), int(round(iy / 4.0)))
                if key_i in seen_int:
                    continue
                seen_int.add(key_i)
                sx = vr["x"] + vr["w"] + 0.85
                sy = hr["y"] + hr["h"] + 0.85
                street_signs.append({"type": "stop_sign", "pos": [round(sx, 2), round(sy, 2), 0.14]})
                lx = vr["x"] - 0.85
                ly = hr["y"] - 0.85
                streetlights.append({"pos": [round(lx, 2), round(ly, 2), 0.14]})

    if street_signs:
        bm_s = bmesh.new()
        for ss in street_signs[:36]:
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
        for sl in streetlights[:36]:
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

    # 2. Populate ALL valid lots densely with area-matched buildings & realistic human-scale heights!
    proto_cache: dict[str, tuple[bpy.types.Mesh, tuple[float, float, float]]] = {}
    placed_json = []
    parking_rects = []
    stall_rects = []
    driveway_rects = []
    parking_json = []
    custom_used = 0

    lots = [l for l in town.lots if l.build is not None and l.build.w >= 5 and l.build.h >= 5]
    rng.shuffle(lots)

    for idx, lot in enumerate(lots):
        lr = lot.rect
        lot_w = lr.w * scale_m
        lot_h = lr.h * scale_m
        lot_area = lot_w * lot_h

        # ~15% of commercial/downtown/arterial lots become crisp curbed striped parking lots
        if (lot.zone in ("commercial", "downtown") or lot.road_rank <= 1) and idx % 7 == 0 and len(parking_json) < 6:
            px = (lr.x + 1.8) * scale_m - cx_off
            py = (lr.y + 1.8) * scale_m - cy_off
            pw = max(4.0, (lr.w - 3.6) * scale_m)
            ph = max(4.0, (lr.h - 3.6) * scale_m)
            parking_rects.append((px, py, pw, ph, 0.02))
            st_x = px + 2.2
            stalls = 0
            while st_x < px + pw - 2.2:
                stall_len = min(4.8, ph * 0.32)
                stall_rects.append((st_x, py + 0.6, 0.12, stall_len, 0.062))
                if ph > 12.0:
                    stall_rects.append((st_x, py + ph - 0.6 - stall_len, 0.12, stall_len, 0.062))
                st_x += 2.75
                stalls += 1
            parking_json.append({"zone": lot.zone, "x": round(px, 2), "y": round(py, 2), "w": round(pw, 2), "h": round(ph, 2), "stalls": stalls})
            continue

        if len(placed_json) >= max_buildings:
            continue

        pool = _zone_asset_pool(lot.zone, lot_area)
        if not pool:
            continue
        customs = [p for p in pool if p[1]]
        if customs and rng.random() < 0.65:
            asset_path, is_custom = rng.choice(customs)
        else:
            asset_path, is_custom = rng.choice(pool)

        key = str(asset_path)
        if key not in proto_cache:
            # Load at unit normalized scale (peak = 1.0) and record true aspect ratios (mdx, mdy, mdz)
            ob_tmp = gbr.spawn_external_mesh(context, asset_path, f"_CityProto_{asset_path.stem}", 1.0, Vector((0, 0, 0)), collection=col, apply_mat=False)
            if ob_tmp is None:
                continue
            # Strip any broken/missing image textures so Blender never renders magenta fallback shaders!
            for mat in ob_tmp.data.materials:
                if mat and mat.use_nodes and mat.node_tree:
                    for node in list(mat.node_tree.nodes):
                        if node.type == "TEX_IMAGE":
                            if node.image is None or not node.image.has_data:
                                mat.node_tree.nodes.remove(node)
            pts = [v.co for v in ob_tmp.data.vertices]
            dx = max(p.x for p in pts) - min(p.x for p in pts) if pts else 1.0
            dy = max(p.y for p in pts) - min(p.y for p in pts) if pts else 1.0
            dz = max(p.z for p in pts) - min(p.z for p in pts) if pts else 1.0
            mesh_data = ob_tmp.data
            bpy.data.objects.remove(ob_tmp, do_unlink=True)
            proto_cache[key] = (mesh_data, (max(dx, 1e-4), max(dy, 1e-4), max(dz, 1e-4)))

        mesh_data, (mdx, mdy, mdz) = proto_cache[key]
        b = lot.build
        bx = (b.x + b.w * 0.5) * scale_m - cx_off
        by = (b.y + b.h * 0.5) * scale_m - cy_off
        bw = max(4.0, (b.w - 1.6) * scale_m)
        bh = max(4.0, (b.h - 1.6) * scale_m)

        yaw = FACING_TO_YAW.get(lot.facing, 0.0)
        rotated = lot.facing in ("E", "W")
        fit_w, fit_d = (bh, bw) if rotated else (bw, bh)

        # Fit cleanly inside lot footprint AND clamp height to realistic human metres!
        sf_foot = min(fit_w / mdx, fit_d / mdy)
        h_lo, h_hi = TARGET_HEIGHT_M.get(lot.zone, (6.0, 9.0))
        sf_max_h = (h_hi * scale_m) / mdz
        sf_min_h = (h_lo * scale_m) / mdz
        sf = min(sf_foot, sf_max_h)
        if sf * mdz < h_lo * 0.55 * scale_m:
            # Don't place a tiny shrunken dollhouse on an incompatible lot
            sf = min(sf_foot, max(sf, sf_min_h * 0.7))

        inst = bpy.data.objects.new(f"Bldg_{lot.zone}_{idx:02d}_{asset_path.stem[:14]}", mesh_data)
        inst.location = Vector((bx, by, 0.08))
        inst.rotation_euler = Euler((0.0, 0.0, yaw), "XYZ")
        inst.scale = Vector((sf, sf, sf))
        col.objects.link(inst)

        # Residential concrete driveway oriented toward the ACTUAL serving street (N/S/E/W)!
        if lot.zone == "residential":
            fx, fy = FACING_VEC.get(lot.facing, (0.0, 1.0))
            dw = 3.2 * scale_m
            if abs(fy) > 0.5:
                dl = max(3.0, (lr.h - b.h) * 0.55 * scale_m)
                dy_start = (by + bh * 0.45) if fy > 0 else (by - bh * 0.45 - dl)
                driveway_rects.append((bx - dw * 0.5, dy_start, dw, dl, 0.042))
            else:
                dl = max(3.0, (lr.w - b.w) * 0.55 * scale_m)
                dx_start = (bx + bw * 0.45) if fx > 0 else (bx - bw * 0.45 - dl)
                driveway_rects.append((dx_start, by - dw * 0.5, dl, dw, 0.042))

        if is_custom:
            custom_used += 1
        placed_json.append({
            "name": inst.name,
            "zone": lot.zone,
            "facing": lot.facing,
            "custom": is_custom,
            "asset": str(asset_path),
            "pos": [round(bx, 3), round(by, 3), 0.08],
            "yaw_deg": round(math.degrees(yaw), 1),
            "scale": round(sf, 4),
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
