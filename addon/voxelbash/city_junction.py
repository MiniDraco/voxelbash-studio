"""
City + Building Junction Pipeline for VoxelBash Kitbash Studio & Godot 4.

Connects:
  1. pzmapforge street-hierarchy town layout (K:\projects\pzmapforge, 100% read-only)
     -> highway / arterial / collector / local streets + zoned street-facing lots
  2. User-saved custom buildings in `voxelbash/saved_buildings/<zone>/` (.glb/.obj)
  3. Gentropolis procedural buildings (ranch_house, lshape_house, bigbox, grocery,
     stripmall, office, warehouse, perry_retail_v1)

Outputs:
  - Live Blender 3D city collection (`City_s<seed>`) using fast mesh instancing
  - Godot-ready `voxelbash/generated/cities/city_s<seed>.city.json` manifest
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

# Default Gentropolis buildings per zone (read-only)
GENTROPOLIS_BY_ZONE = {
    "residential": ["ranch_house.obj", "lshape_house.obj", "res_house.obj"],
    "commercial": ["bigbox.obj", "grocery.obj", "stripmall.obj", "stripmall_tenants.obj"],
    "downtown": ["office.obj", "stripmall.obj", "real_perry_plaza.obj"],
    "rural": ["warehouse.obj", "ranch_house.obj", "lshape_house.obj"],
}

FACING_TO_YAW = {
    "N": 0.0,
    "E": -math.pi * 0.5,
    "S": math.pi,
    "W": math.pi * 0.5,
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


def _zone_asset_pool(zone: str) -> list[tuple[Path, bool]]:
    """Return list of (asset_path, is_custom) for a zone. Custom saved buildings come first!"""
    ensure_saved_dirs()
    pool: list[tuple[Path, bool]] = []
    zdir = SAVED_BUILDINGS_DIR / zone
    for ext in ("*.glb", "*.obj"):
        for p in sorted(zdir.glob(ext)):
            pool.append((p, True))
    for fname in GENTROPOLIS_BY_ZONE.get(zone, []):
        p = GENTROPOLIS_OUT / fname
        if p.exists():
            pool.append((p, False))
    if zone in ("commercial", "downtown") and GENTROPOLIS_PACK.exists():
        for p in sorted(GENTROPOLIS_PACK.glob("*_lod0.obj"))[:6]:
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
        if w <= 0 or h <= 0:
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


def generate_city_scene(context, seed: int = 1, size: int = 140, scale_m: float = 0.35, max_buildings: int = 28) -> dict:
    """Generate a pzmapforge street-hierarchy city populated with Saved + Gentropolis buildings."""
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

    # 1. Ground slab + Sidewalks + Asphalt road network + Road markings
    ground_rect = [(-cx_off, -cy_off, size * scale_m, size * scale_m, -0.08)]
    _make_flat_mesh(f"City_Ground_s{seed}", ground_rect, 0.08, _mat("City_Grass", (0.20, 0.28, 0.16, 1.0), 0.92), col)

    sidewalk_rects = []
    road_rects = []
    stripe_rects = []
    roads_json = []
    sw_pad = 0.22
    for rd in town.roads:
        rx = rd.rect.x * scale_m - cx_off
        ry = rd.rect.y * scale_m - cy_off
        rw = rd.rect.w * scale_m
        rh = rd.rect.h * scale_m
        road_rects.append((rx, ry, rw, rh, 0.0))
        sidewalk_rects.append((rx - sw_pad, ry - sw_pad, rw + sw_pad * 2, rh + sw_pad * 2, -0.01))
        # Dashed yellow centerline on highways & arterials
        if rd.rank <= 1:
            if rd.axis == "v":
                y_cur = ry + 0.6
                while y_cur + 0.9 < ry + rh - 0.6:
                    stripe_rects.append((rx + rw * 0.5 - 0.04, y_cur, 0.08, 0.75, 0.042))
                    y_cur += 1.6
            else:
                x_cur = rx + 0.6
                while x_cur + 0.9 < rx + rw - 0.6:
                    stripe_rects.append((x_cur, ry + rh * 0.5 - 0.04, 0.75, 0.08, 0.042))
                    x_cur += 1.6
        roads_json.append({"x": round(rx, 2), "y": round(ry, 2), "w": round(rw, 2), "h": round(rh, 2), "rank": rd.name, "axis": rd.axis})

    _make_flat_mesh(f"City_Sidewalks_s{seed}", sidewalk_rects, 0.03, _mat("City_Concrete", (0.56, 0.55, 0.52, 1.0), 0.88), col)
    _make_flat_mesh(f"City_Roads_s{seed}", road_rects, 0.04, _mat("City_Asphalt", (0.14, 0.15, 0.17, 1.0), 0.88), col)
    if stripe_rects:
        _make_flat_mesh(f"City_Centerlines_s{seed}", stripe_rects, 0.01, _mat("City_YellowPaint", (0.92, 0.74, 0.14, 1.0), 0.65), col)

    # 1b. Street signs & streetlights at road intersections
    v_roads = [r for r in roads_json if r["axis"] == "v"]
    h_roads = [r for r in roads_json if r["axis"] == "h"]
    sign_posts: list[tuple[float, float]] = []
    streetlights: list[dict] = []
    street_signs: list[dict] = []
    for vr in v_roads:
        for hr in h_roads:
            ix = vr["x"] + vr["w"] * 0.5
            iy = hr["y"] + hr["h"] * 0.5
            tol = 0.75
            if (hr["x"] - tol <= ix <= hr["x"] + hr["w"] + tol) and (vr["y"] - tol <= iy <= vr["y"] + vr["h"] + tol):
                sx = vr["x"] + vr["w"] + 0.18
                sy = hr["y"] + hr["h"] + 0.18
                sign_posts.append((sx, sy))
                street_signs.append({"type": "stop_and_street", "pos": [round(sx, 2), round(sy, 2), 0.02]})
                lx = vr["x"] - 0.18
                ly = hr["y"] - 0.18
                streetlights.append({"pos": [round(lx, 2), round(ly, 2), 0.02]})

    if sign_posts:
        bm_s = bmesh.new()
        for sx, sy in sign_posts[:32]:
            # Pole
            r1 = bmesh.ops.create_cone(bm_s, cap_ends=True, segments=6, radius1=0.022, radius2=0.022, depth=0.85)
            bmesh.ops.transform(bm_s, matrix=Matrix.Translation((sx, sy, 0.44)), verts=r1["verts"])
            # Sign blade (stop/street sign plate)
            r2 = bmesh.ops.create_cube(bm_s, size=1.0)
            bmesh.ops.transform(bm_s, matrix=Matrix.Translation((sx, sy, 0.80)) @ Matrix.Diagonal((0.22, 0.03, 0.22, 1.0)), verts=r2["verts"])
        ms = bpy.data.meshes.new(f"City_StreetSigns_s{seed}")
        bm_s.to_mesh(ms)
        bm_s.free()
        os_obj = bpy.data.objects.new(f"City_StreetSigns_s{seed}", ms)
        os_obj.data.materials.append(_mat("City_SignRed", (0.76, 0.14, 0.12, 1.0), 0.45))
        col.objects.link(os_obj)

    if streetlights:
        bm_l = bmesh.new()
        for sl in streetlights[:32]:
            lx, ly, _ = sl["pos"]
            r1 = bmesh.ops.create_cone(bm_l, cap_ends=True, segments=6, radius1=0.03, radius2=0.02, depth=1.65)
            bmesh.ops.transform(bm_l, matrix=Matrix.Translation((lx, ly, 0.84)), verts=r1["verts"])
            r2 = bmesh.ops.create_cube(bm_l, size=1.0)
            bmesh.ops.transform(bm_l, matrix=Matrix.Translation((lx + 0.16, ly, 1.62)) @ Matrix.Diagonal((0.36, 0.08, 0.05, 1.0)), verts=r2["verts"])
        ml = bpy.data.meshes.new(f"City_Streetlights_s{seed}")
        bm_l.to_mesh(ml)
        bm_l.free()
        ol_obj = bpy.data.objects.new(f"City_Streetlights_s{seed}", ml)
        ol_obj.data.materials.append(_mat("City_LampSteel", (0.42, 0.46, 0.50, 1.0), 0.40))
        col.objects.link(ol_obj)

    # 2. Load prototype meshes once per asset path, then instance across lots!
    proto_cache: dict[str, tuple[bpy.types.Mesh, tuple[float, float, float]]] = {}
    placed_json = []
    parking_rects = []
    stall_rects = []
    driveway_rects = []
    parking_json = []
    custom_used = 0

    lots = [l for l in town.lots if l.build is not None and l.build.w >= 4 and l.build.h >= 4]
    rng.shuffle(lots)
    lots = lots[:max_buildings + 6]

    for idx, lot in enumerate(lots):
        # Turn ~15-20% of commercial/downtown (or large arterial) lots into standalone striped parking lots!
        if (lot.zone in ("commercial", "downtown") or lot.road_rank <= 1) and idx % 5 == 0 and len(parking_json) < 6:
            lr = lot.rect
            px = (lr.x + 0.5) * scale_m - cx_off
            py = (lr.y + 0.5) * scale_m - cy_off
            pw = max(1.0, (lr.w - 1.0) * scale_m)
            ph = max(1.0, (lr.h - 1.0) * scale_m)
            parking_rects.append((px, py, pw, ph, 0.005))
            # Painted parking stall stripes
            st_x = px + 0.55
            stalls = 0
            while st_x < px + pw - 0.55:
                stall_rects.append((st_x, py + 0.25, 0.04, min(1.1, ph * 0.35), 0.036))
                if ph > 2.6:
                    stall_rects.append((st_x, py + ph - 0.25 - min(1.1, ph * 0.35), 0.04, min(1.1, ph * 0.35), 0.036))
                st_x += 0.72
                stalls += 1
            parking_json.append({"zone": lot.zone, "x": round(px, 2), "y": round(py, 2), "w": round(pw, 2), "h": round(ph, 2), "stalls": stalls})
            continue

        if len(placed_json) >= max_buildings:
            continue

        pool = _zone_asset_pool(lot.zone)
        if not pool:
            continue
        customs = [p for p in pool if p[1]]
        if customs and rng.random() < 0.65:
            asset_path, is_custom = rng.choice(customs)
        else:
            asset_path, is_custom = rng.choice(pool)

        key = str(asset_path)
        if key not in proto_cache:
            ob_tmp = gbr.spawn_external_mesh(context, asset_path, f"_CityProto_{asset_path.stem}", 1.0, Vector((0, 0, 0)), collection=col, apply_mat=False)
            if ob_tmp is None:
                continue
            pts = [v.co for v in ob_tmp.data.vertices]
            dx = max(p.x for p in pts) - min(p.x for p in pts) if pts else 1.0
            dy = max(p.y for p in pts) - min(p.y for p in pts) if pts else 1.0
            dz = max(p.z for p in pts) - min(p.z for p in pts) if pts else 1.0
            mesh_data = ob_tmp.data
            bpy.data.objects.remove(ob_tmp, do_unlink=True)
            proto_cache[key] = (mesh_data, (max(dx, 1e-4), max(dy, 1e-4), max(dz, 1e-4)))

        mesh_data, (mdx, mdy, _mdz) = proto_cache[key]
        b = lot.build
        bx = (b.x + b.w * 0.5) * scale_m - cx_off
        by = (b.y + b.h * 0.5) * scale_m - cy_off
        bw = b.w * scale_m * 0.88
        bh = b.h * scale_m * 0.88

        # Residential concrete driveway apron connecting house toward facing street
        if lot.zone == "residential":
            dw = 0.55
            dl = max(0.6, (lot.rect.h - b.h) * 0.5 * scale_m)
            driveway_rects.append((bx - dw * 0.5, by - bh * 0.5 - dl * 0.4, dw, dl, 0.005))

        yaw = FACING_TO_YAW.get(lot.facing, 0.0)
        rotated = lot.facing in ("E", "W")
        fit_w, fit_d = (bh, bw) if rotated else (bw, bh)
        sf = min(fit_w / mdx, fit_d / mdy)

        inst = bpy.data.objects.new(f"Bldg_{lot.zone}_{idx:02d}_{asset_path.stem[:14]}", mesh_data)
        inst.location = Vector((bx, by, 0.02))
        inst.rotation_euler = Euler((0.0, 0.0, yaw), "XYZ")
        inst.scale = Vector((sf, sf, sf))
        col.objects.link(inst)

        if is_custom:
            custom_used += 1
        placed_json.append({
            "name": inst.name,
            "zone": lot.zone,
            "facing": lot.facing,
            "custom": is_custom,
            "asset": str(asset_path),
            "pos": [round(bx, 3), round(by, 3), 0.02],
            "yaw_deg": round(math.degrees(yaw), 1),
            "scale": round(sf, 4),
        })

    if parking_rects:
        _make_flat_mesh(f"City_ParkingLots_s{seed}", parking_rects, 0.03, _mat("City_ParkingAsphalt", (0.17, 0.18, 0.20, 1.0), 0.86), col)
    if stall_rects:
        _make_flat_mesh(f"City_ParkingStripes_s{seed}", stall_rects, 0.01, _mat("City_WhitePaint", (0.94, 0.94, 0.92, 1.0), 0.65), col)
    if driveway_rects:
        _make_flat_mesh(f"City_Driveways_s{seed}", driveway_rects, 0.025, _mat("City_Concrete", (0.56, 0.55, 0.52, 1.0), 0.88), col)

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
