from __future__ import annotations

bl_info = {
    "name": "Machine Kitbash Pro (150k + Procedural Hardware)",
    "author": "Colony Ship SDK / Kitbash Pipeline",
    "version": (2, 0, 0),
    "blender": (4, 5, 0),
    "location": "View3D > Sidebar (N) > Machine Kitbash",
    "description": "Instant SQLite browser & snap-spawner for all 154,201 bashkit-150k parts plus 14 procedural tiny machine-part generators.",
    "category": "Add Mesh",
}

import json
import math
import random
import sqlite3
from pathlib import Path

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

DEFAULT_BASHKIT_ROOT = r"K:\projects\SAMPLES\3d\bashkitv1"
DEFAULT_DB_PATH = r"C:\Users\gamma\.gemini\antigravity\scratch\blender-machine-kitbash\bashkit150k.sqlite"

# Cached query results so UI draw() is 0ms / zero-lag
_QUERY_CACHE: dict[str, object] = {
    "key": None,
    "total": 0,
    "rows": [],  # list of (idx, shard, name, cls, body, neg, detail, tris)
}


def _get_or_create_kitbash_mat(name: str = "MKB_Gunmetal"):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = (0.38, 0.42, 0.46, 1.0)
            bsdf.inputs["Metallic"].default_value = 0.78
            bsdf.inputs["Roughness"].default_value = 0.32
    return mat


def _build_where(props):
    clauses = ["tris <= ?"]
    params: list[object] = [int(props.max_tris)]
    if props.cls_filter != "ALL":
        clauses.append("cls = ?")
        params.append(props.cls_filter)
    if props.body_filter != "ALL":
        clauses.append("body = ?")
        params.append(props.body_filter)
    if props.neg_filter != "ALL":
        clauses.append("neg = ?")
        params.append(props.neg_filter)
    if props.detail_filter == "ANY_DETAIL":
        clauses.append("detail != 'none'")
    elif props.detail_filter != "ALL":
        clauses.append("detail LIKE ?")
        params.append(f"%{props.detail_filter}%")
    q = props.search_text.strip()
    if q:
        clauses.append("(name LIKE ? OR detail LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%"])
    return " AND ".join(clauses), params


def _refresh_query_cache(props, force: bool = False):
    db_path = Path(props.db_path)
    key = (
        str(db_path),
        props.cls_filter,
        props.body_filter,
        props.neg_filter,
        props.detail_filter,
        int(props.max_tris),
        props.search_text.strip(),
        int(props.page),
    )
    if not force and _QUERY_CACHE["key"] == key:
        return _QUERY_CACHE

    if not db_path.exists():
        _QUERY_CACHE.update({"key": key, "total": 0, "rows": []})
        return _QUERY_CACHE

    where_sql, params = _build_where(props)
    page_size = 12
    offset = max(0, int(props.page)) * page_size

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    total = cur.execute(f"SELECT COUNT(*) FROM parts WHERE {where_sql}", params).fetchone()[0]
    rows = cur.execute(
        f"SELECT idx, shard, name, cls, body, neg, detail, tris FROM parts "
        f"WHERE {where_sql} ORDER BY idx LIMIT ? OFFSET ?",
        [*params, page_size, offset],
    ).fetchall()
    conn.close()

    _QUERY_CACHE.update({"key": key, "total": total, "rows": rows})
    return _QUERY_CACHE


def _spawn_bashkit_glb(context, glb_path: Path, name: str, target_size_m: float,
                       location: Vector, apply_mat: bool, mark_asset: bool,
                       collection=None) -> bpy.types.Object | None:
    if not glb_path.exists():
        return None
    before = set(bpy.data.objects)
    # Critical per bashkit-150k README: NEVER weld/merge vertices on load!
    bpy.ops.import_scene.gltf(filepath=str(glb_path), merge_vertices=False)
    imported = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in imported if o.type == "MESH"]
    empties = [o for o in imported if o.type != "MESH"]
    if not meshes:
        for e in empties:
            bpy.data.objects.remove(e, do_unlink=True)
        return None

    for m in meshes:
        mw = m.matrix_world.copy()
        m.parent = None
        m.matrix_world = mw
    for e in empties:
        bpy.data.objects.remove(e, do_unlink=True)

    obj = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for m in meshes:
            m.select_set(True)
        context.view_layer.objects.active = obj
        bpy.ops.object.join()

    target_col = collection or context.collection
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    target_col.objects.link(obj)

    obj.name = name
    obj.data.name = f"{name}_mesh"

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    bbox = [Vector(c) for c in obj.bound_box]
    min_v = Vector((min(p.x for p in bbox), min(p.y for p in bbox), min(p.z for p in bbox)))
    max_v = Vector((max(p.x for p in bbox), max(p.y for p in bbox), max(p.z for p in bbox)))
    dims = max_v - min_v
    scale_factor = target_size_m / max(dims.x, dims.y, dims.z, 1e-6)
    cx = (min_v.x + max_v.x) * 0.5
    cy = (min_v.y + max_v.y) * 0.5
    min_z = min_v.z
    mesh = obj.data
    for v in mesh.vertices:
        v.co.x = (v.co.x - cx) * scale_factor
        v.co.y = (v.co.y - cy) * scale_factor
        v.co.z = (v.co.z - min_z) * scale_factor
    mesh.update()

    obj.location = location.copy()

    if apply_mat:
        mesh.materials.clear()
        mesh.materials.append(_get_or_create_kitbash_mat())
    if mark_asset:
        obj.asset_mark()
        if obj.asset_data:
            obj.asset_data.tags.new("bashkit-150k")

    return obj


# =============================================================================
# 14 PROCEDURAL TINY MACHINE-PART GENERATORS (Watertight, Beveled, Z=0 Snapped)
# =============================================================================

def _new_mesh_obj(name: str, bm: bmesh.types.BMesh, collection=None,
                  material=None, mark_asset: bool = True, tags: list[str] | None = None) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    verts = list(bm.verts)
    if verts:
        cx = (min(v.co.x for v in verts) + max(v.co.x for v in verts)) * 0.5
        cy = (min(v.co.y for v in verts) + max(v.co.y for v in verts)) * 0.5
        min_z = min(v.co.z for v in verts)
        for v in verts:
            v.co.x -= cx
            v.co.y -= cy
            v.co.z -= min_z

    mesh = bpy.data.meshes.new(f"{name}_mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    target_col = collection or bpy.context.scene.collection
    target_col.objects.link(obj)
    if material is not None:
        mesh.materials.append(material)
    if mark_asset:
        obj.asset_mark()
        if obj.asset_data:
            obj.asset_data.description = f"Procedural snap-ready machine part: {name}"
            for t in (tags or ["kitbash", "hardware"]):
                obj.asset_data.tags.new(t)
    return obj


def _add_box(bm, sx, sy, sz, loc=(0, 0, 0), rot_xyz=(0, 0, 0), bevel=0.0):
    res = bmesh.ops.create_cube(bm, size=1.0)
    verts = res["verts"]
    rot = Euler(rot_xyz, "XYZ").to_matrix().to_4x4()
    mat = Matrix.Translation(loc) @ rot @ Matrix.Diagonal((sx, sy, sz, 1.0))
    bmesh.ops.transform(bm, matrix=mat, verts=verts)
    if bevel > 0.0:
        edges = list({e for v in verts for e in v.link_edges})
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=2, affect="EDGES", clamp_overlap=True)
    return verts


def _add_cyl(bm, radius, depth, segs=24, loc=(0, 0, 0), rot_xyz=(0, 0, 0), bevel=0.0):
    res = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=segs, radius1=radius, radius2=radius, depth=depth
    )
    verts = res["verts"]
    rot = Euler(rot_xyz, "XYZ").to_matrix().to_4x4()
    mat = Matrix.Translation(loc) @ rot
    bmesh.ops.transform(bm, matrix=mat, verts=verts)
    if bevel > 0.0:
        edges = [e for v in verts for e in v.link_edges]
        cap_edges = list({
            e for e in edges
            if len(e.link_faces) == 2 and abs(e.link_faces[0].normal.dot(e.link_faces[1].normal)) < 0.5
        })
        if cap_edges:
            bmesh.ops.bevel(bm, geom=cap_edges, offset=bevel, segments=2, affect="EDGES", clamp_overlap=True)
    return verts


def gen_hex_bolt(rng: random.Random, scale: float = 0.08, **kw):
    bm = bmesh.new()
    s = scale
    _add_cyl(bm, s * 0.72, s * 0.14, segs=24, loc=(0, 0, s * 0.07), bevel=s * 0.02)
    _add_cyl(bm, s * 0.54, s * 0.42, segs=6, loc=(0, 0, s * 0.34), bevel=s * 0.03)
    _add_cyl(bm, s * 0.28, s * 0.10, segs=12, loc=(0, 0, s * 0.57), bevel=s * 0.015)
    if rng.random() > 0.4:
        _add_cyl(bm, s * 0.20, s * 0.45, segs=16, loc=(0, 0, s * 0.78), bevel=s * 0.02)
    return _new_mesh_obj(f"HW_HexBolt_{rng.randint(100,999)}", bm, tags=["kitbash", "bolt"], **kw)


def gen_pipe_flange(rng: random.Random, scale: float = 0.14, **kw):
    bm = bmesh.new()
    s = scale
    bolts = rng.choice([4, 6, 8])
    _add_cyl(bm, s * 0.90, s * 0.18, segs=32, loc=(0, 0, s * 0.09), bevel=s * 0.02)
    _add_cyl(bm, s * 0.48, s * 0.58, segs=24, loc=(0, 0, s * 0.42), bevel=s * 0.02)
    _add_cyl(bm, s * 0.58, s * 0.16, segs=24, loc=(0, 0, s * 0.46), bevel=s * 0.02)
    r_ring = s * 0.72
    for i in range(bolts):
        ang = (2.0 * math.pi * i) / bolts
        _add_cyl(bm, s * 0.09, s * 0.14, segs=6, loc=(math.cos(ang) * r_ring, math.sin(ang) * r_ring, s * 0.22), bevel=s * 0.01)
    if rng.random() > 0.45:
        _add_cyl(bm, s * 0.14, s * 0.30, segs=16, loc=(0, 0, s * 0.80), bevel=s * 0.015)
        wheel_r = s * 0.56
        _add_box(bm, wheel_r * 1.9, s * 0.07, s * 0.07, loc=(0, 0, s * 0.94), bevel=s * 0.01)
        _add_box(bm, s * 0.07, wheel_r * 1.9, s * 0.07, loc=(0, 0, s * 0.94), bevel=s * 0.01)
        for i in range(16):
            a0 = (2.0 * math.pi * i) / 16
            _add_cyl(bm, s * 0.075, s * 0.10, segs=10, loc=(math.cos(a0) * wheel_r, math.sin(a0) * wheel_r, s * 0.94))
    return _new_mesh_obj(f"HW_PipeFlange_{rng.randint(100,999)}", bm, tags=["kitbash", "flange"], **kw)


def gen_l_bracket(rng: random.Random, scale: float = 0.15, **kw):
    bm = bmesh.new()
    s = scale
    t = s * 0.14
    w, h, d = s * rng.uniform(0.7, 1.2), s * rng.uniform(0.8, 1.3), s * rng.uniform(0.8, 1.2)
    _add_box(bm, w, d, t, loc=(0, 0, t * 0.5), bevel=t * 0.14)
    _add_box(bm, w, t, h, loc=(0, -d * 0.5 + t * 0.5, h * 0.5), bevel=t * 0.14)
    for sx in (-w * 0.34, w * 0.34):
        _add_box(bm, t * 0.7, d * 0.65, h * 0.55, loc=(sx, -d * 0.12, h * 0.32), bevel=t * 0.1)
    for sx in (-w * 0.25, w * 0.25):
        _add_cyl(bm, t * 0.55, t * 0.7, segs=6, loc=(sx, d * 0.24, t * 1.15), bevel=t * 0.08)
    return _new_mesh_obj(f"HW_LBracket_{rng.randint(100,999)}", bm, tags=["kitbash", "bracket"], **kw)


def gen_heatsink(rng: random.Random, scale: float = 0.18, **kw):
    bm = bmesh.new()
    s = scale
    w, d = s * rng.uniform(1.0, 1.45), s * rng.uniform(0.8, 1.2)
    fins = rng.randint(5, 9)
    base_h, fin_h = s * 0.14, s * rng.uniform(0.35, 0.62)
    _add_box(bm, w, d, base_h, loc=(0, 0, base_h * 0.5), bevel=s * 0.015)
    fin_t = (w * 0.84) / (fins * 2.1)
    for i in range(fins):
        fx = -w * 0.42 + (i + 0.5) * (w * 0.84 / fins)
        _add_box(bm, fin_t, d * 0.90, fin_h, loc=(fx, 0, base_h + fin_h * 0.5), bevel=fin_t * 0.15)
    for sx in (-w * 0.48, w * 0.48):
        for sy in (-d * 0.42, d * 0.42):
            _add_cyl(bm, s * 0.075, base_h * 1.25, segs=8, loc=(sx, sy, base_h * 0.62), bevel=s * 0.01)
    return _new_mesh_obj(f"HW_Heatsink_{rng.randint(100,999)}", bm, tags=["kitbash", "heatsink"], **kw)


def gen_hydraulic_piston(rng: random.Random, scale: float = 0.22, **kw):
    bm = bmesh.new()
    s = scale
    _add_box(bm, s * 0.34, s * 0.22, s * 0.18, loc=(0, 0, s * 0.09), bevel=s * 0.02)
    _add_cyl(bm, s * 0.11, s * 0.28, segs=16, loc=(0, 0, s * 0.10), rot_xyz=(math.pi * 0.5, 0, 0))
    _add_cyl(bm, s * 0.18, s * 0.68, segs=24, loc=(0, 0, s * 0.52), bevel=s * 0.02)
    _add_cyl(bm, s * 0.22, s * 0.12, segs=24, loc=(0, 0, s * 0.86), bevel=s * 0.015)
    _add_cyl(bm, s * 0.095, s * 0.48, segs=18, loc=(0, 0, s * 1.12), bevel=s * 0.01)
    _add_cyl(bm, s * 0.13, s * 0.16, segs=16, loc=(0, 0, s * 1.38), rot_xyz=(math.pi * 0.5, 0, 0), bevel=s * 0.015)
    for z_off in (s * 0.28, s * 0.74):
        _add_cyl(bm, s * 0.055, s * 0.16, segs=8, loc=(s * 0.22, 0, z_off), rot_xyz=(0, math.pi * 0.5, 0))
    return _new_mesh_obj(f"HW_Piston_{rng.randint(100,999)}", bm, tags=["kitbash", "piston"], **kw)


def gen_spur_gear(rng: random.Random, scale: float = 0.16, **kw):
    bm = bmesh.new()
    s = scale
    teeth = rng.choice([10, 12, 16, 20])
    thick = s * rng.uniform(0.18, 0.30)
    r_base = s * 0.68
    _add_cyl(bm, r_base, thick, segs=teeth * 2, loc=(0, 0, thick * 0.5), bevel=thick * 0.08)
    _add_cyl(bm, r_base * 0.42, thick * 1.65, segs=20, loc=(0, 0, thick * 0.82), bevel=thick * 0.07)
    tooth_w = (2.0 * math.pi * r_base / teeth) * 0.44
    tooth_d = s * 0.18
    for i in range(teeth):
        ang = (2.0 * math.pi * i) / teeth
        _add_box(
            bm, tooth_d, tooth_w, thick * 0.92,
            loc=(math.cos(ang) * (r_base + tooth_d * 0.38), math.sin(ang) * (r_base + tooth_d * 0.38), thick * 0.5),
            rot_xyz=(0, 0, ang),
        )
    return _new_mesh_obj(f"HW_Gear_{teeth}T_{rng.randint(100,999)}", bm, tags=["kitbash", "gear"], **kw)


def gen_junction_box(rng: random.Random, scale: float = 0.18, **kw):
    bm = bmesh.new()
    s = scale
    w, d, h = s * rng.uniform(0.95, 1.35), s * rng.uniform(0.75, 1.05), s * rng.uniform(0.38, 0.55)
    _add_box(bm, w, d, h, loc=(0, 0, h * 0.5), bevel=s * 0.025)
    _add_box(bm, w * 0.88, d * 0.84, h * 0.16, loc=(0, 0, h + h * 0.06), bevel=s * 0.015)
    switches = rng.randint(2, 4)
    for i in range(switches):
        sx = -w * 0.28 + (i / max(1, switches - 1)) * (w * 0.56)
        _add_cyl(bm, s * 0.055, s * 0.05, segs=12, loc=(sx, d * 0.12, h + h * 0.16))
        _add_cyl(bm, s * 0.022, s * 0.11, segs=8, loc=(sx, d * 0.12, h + h * 0.22), rot_xyz=(rng.uniform(-0.35, 0.35), 0, 0))
    glands = rng.randint(2, 3)
    for i in range(glands):
        gx = -w * 0.26 + (i / max(1, glands - 1)) * (w * 0.52)
        _add_cyl(bm, s * 0.065, s * 0.16, segs=8, loc=(gx, -d * 0.54, h * 0.45), rot_xyz=(math.pi * 0.5, 0, 0))
    return _new_mesh_obj(f"HW_JunctionBox_{rng.randint(100,999)}", bm, tags=["kitbash", "junction"], **kw)


def gen_latch_clasp(rng: random.Random, scale: float = 0.14, **kw):
    bm = bmesh.new()
    s = scale
    _add_box(bm, s * 1.15, s * 0.48, s * 0.10, loc=(0, 0, s * 0.05), bevel=s * 0.015)
    for sx in (-s * 0.32, s * 0.32):
        _add_box(bm, s * 0.16, s * 0.36, s * 0.22, loc=(sx, 0, s * 0.18), bevel=s * 0.015)
    _add_cyl(bm, s * 0.065, s * 0.92, segs=14, loc=(0, 0, s * 0.22), rot_xyz=(0, math.pi * 0.5, 0))
    _add_box(bm, s * 0.44, s * 0.52, s * 0.10, loc=(0, s * 0.16, s * 0.26), bevel=s * 0.015)
    for sx in (-s * 0.48, s * 0.48):
        _add_cyl(bm, s * 0.06, s * 0.08, segs=10, loc=(sx, 0, s * 0.12))
    return _new_mesh_obj(f"HW_LatchClasp_{rng.randint(100,999)}", bm, tags=["kitbash", "latch"], **kw)


def gen_louvered_vent(rng: random.Random, scale: float = 0.20, **kw):
    bm = bmesh.new()
    s = scale
    w, d, h = s * rng.uniform(1.0, 1.4), s * rng.uniform(0.8, 1.1), s * 0.16
    frame_t = s * 0.10
    # Outer 4-bar frame
    _add_box(bm, w, frame_t, h, loc=(0, -d * 0.5 + frame_t * 0.5, h * 0.5), bevel=s * 0.015)
    _add_box(bm, w, frame_t, h, loc=(0, d * 0.5 - frame_t * 0.5, h * 0.5), bevel=s * 0.015)
    _add_box(bm, frame_t, d, h, loc=(-w * 0.5 + frame_t * 0.5, 0, h * 0.5), bevel=s * 0.015)
    _add_box(bm, frame_t, d, h, loc=(w * 0.5 - frame_t * 0.5, 0, h * 0.5), bevel=s * 0.015)
    # Recessed backplate
    _add_box(bm, w * 0.92, d * 0.92, h * 0.25, loc=(0, 0, h * 0.15))
    # Angled louver slats
    slats = rng.randint(5, 8)
    inner_d = d - frame_t * 2.1
    for i in range(slats):
        sy = -inner_d * 0.44 + (i / max(1, slats - 1)) * (inner_d * 0.88)
        _add_box(bm, w - frame_t * 1.8, s * 0.09, s * 0.025, loc=(0, sy, h * 0.62), rot_xyz=(0.48, 0, 0))
    # Corner rivets
    for sx in (-w * 0.44, w * 0.44):
        for sy in (-d * 0.42, d * 0.42):
            _add_cyl(bm, s * 0.032, s * 0.04, segs=8, loc=(sx, sy, h + s * 0.015))
    return _new_mesh_obj(f"HW_LouverVent_{rng.randint(100,999)}", bm, tags=["kitbash", "vent", "louvre"], **kw)


def gen_pressure_gauge(rng: random.Random, scale: float = 0.14, **kw):
    bm = bmesh.new()
    s = scale
    # Bottom threaded NPT mounting stem + hex nut
    _add_cyl(bm, s * 0.14, s * 0.26, segs=16, loc=(0, 0, s * 0.13), bevel=s * 0.01)
    _add_cyl(bm, s * 0.24, s * 0.14, segs=6, loc=(0, 0, s * 0.28), bevel=s * 0.015)
    # Gauge drum housing (facing +Y)
    _add_cyl(bm, s * 0.56, s * 0.28, segs=32, loc=(0, 0, s * 0.82), rot_xyz=(math.pi * 0.5, 0, 0), bevel=s * 0.02)
    # Front bezel ring
    _add_cyl(bm, s * 0.59, s * 0.08, segs=32, loc=(0, s * 0.14, s * 0.82), rot_xyz=(math.pi * 0.5, 0, 0), bevel=s * 0.015)
    # Center needle pin + angled needle
    _add_cyl(bm, s * 0.06, s * 0.06, segs=12, loc=(0, s * 0.19, s * 0.82), rot_xyz=(math.pi * 0.5, 0, 0))
    _add_box(bm, s * 0.04, s * 0.03, s * 0.42, loc=(0, s * 0.20, s * 0.82), rot_xyz=(0, rng.uniform(-1.1, 1.1), 0))
    return _new_mesh_obj(f"HW_PressureGauge_{rng.randint(100,999)}", bm, tags=["kitbash", "gauge", "dial"], **kw)


def gen_conduit_elbow(rng: random.Random, scale: float = 0.18, **kw):
    bm = bmesh.new()
    s = scale
    r_bend = s * 0.55
    r_pipe = s * 0.18
    ribs = rng.randint(6, 10)
    # Base mounting flange
    _add_cyl(bm, r_pipe * 1.45, s * 0.10, segs=20, loc=(0, 0, s * 0.05), bevel=s * 0.015)
    # 90-degree ribbed arc
    for i in range(ribs + 1):
        t = i / ribs
        ang = t * (math.pi * 0.5)
        cx = r_bend * (1.0 - math.cos(ang))
        cz = s * 0.10 + r_bend * math.sin(ang)
        rr = r_pipe * (1.14 if i % 2 == 0 else 0.94)
        _add_cyl(bm, rr, (r_bend * math.pi * 0.5 / ribs) * 1.18, segs=18, loc=(cx, 0, cz), rot_xyz=(0, ang, 0))
    # End coupling collar
    _add_cyl(bm, r_pipe * 1.40, s * 0.12, segs=20, loc=(r_bend + s * 0.06, 0, s * 0.10 + r_bend), rot_xyz=(0, math.pi * 0.5, 0), bevel=s * 0.015)
    return _new_mesh_obj(f"HW_ConduitElbow_{rng.randint(100,999)}", bm, tags=["kitbash", "pipe", "conduit"], **kw)


def gen_pipe_clamp(rng: random.Random, scale: float = 0.14, **kw):
    bm = bmesh.new()
    s = scale
    w = s * 0.36
    r = s * 0.44
    # Two bolted mounting feet
    for sx in (-r * 1.38, r * 1.38):
        _add_box(bm, s * 0.34, w, s * 0.09, loc=(sx, 0, s * 0.045), bevel=s * 0.012)
        _add_cyl(bm, s * 0.07, s * 0.10, segs=6, loc=(sx, 0, s * 0.12))
    # Arched U-saddle segments
    segs = 10
    for i in range(segs + 1):
        ang = math.pi * (i / segs)
        px = math.cos(ang) * r
        pz = s * 0.09 + math.sin(ang) * r
        _add_box(bm, s * 0.16, w, s * 0.08, loc=(px, 0, pz), rot_xyz=(0, ang - math.pi * 0.5, 0))
    return _new_mesh_obj(f"HW_PipeClamp_{rng.randint(100,999)}", bm, tags=["kitbash", "clamp", "saddle"], **kw)


def gen_rivet_strip(rng: random.Random, scale: float = 0.24, **kw):
    bm = bmesh.new()
    s = scale
    length = s * rng.uniform(1.2, 1.8)
    width = s * rng.uniform(0.24, 0.36)
    thick = s * 0.055
    _add_box(bm, length, width, thick, loc=(0, 0, thick * 0.5), bevel=thick * 0.22)
    rivets = rng.randint(5, 9)
    for i in range(rivets):
        rx = -length * 0.43 + (i / max(1, rivets - 1)) * (length * 0.86)
        _add_cyl(bm, width * 0.18, thick * 0.85, segs=10, loc=(rx, 0, thick * 1.15), bevel=thick * 0.15)
    return _new_mesh_obj(f"HW_RivetStrip_{rng.randint(100,999)}", bm, tags=["kitbash", "rivet", "strip"], **kw)


def gen_sensor_pod(rng: random.Random, scale: float = 0.18, **kw):
    bm = bmesh.new()
    s = scale
    # Stepped base housing
    _add_box(bm, s * 1.15, s * 0.85, s * 0.24, loc=(0, 0, s * 0.12), bevel=s * 0.025)
    _add_box(bm, s * 0.86, s * 0.64, s * 0.26, loc=(0, 0, s * 0.34), bevel=s * 0.025)
    # Dual optic lens barrels on front (+Y)
    for sx, rad in ((-s * 0.22, s * 0.14), (s * 0.20, s * 0.10)):
        _add_cyl(bm, rad, s * 0.22, segs=20, loc=(sx, s * 0.38, s * 0.35), rot_xyz=(math.pi * 0.5, 0, 0), bevel=s * 0.015)
    # Side cooling ribs
    for sy in (-s * 0.18, 0.0, s * 0.18):
        _add_box(bm, s * 1.24, s * 0.05, s * 0.14, loc=(0, sy, s * 0.16))
    # Stub antenna
    _add_cyl(bm, s * 0.035, s * 0.42, segs=12, loc=(s * 0.32, -s * 0.20, s * 0.66))
    return _new_mesh_obj(f"HW_SensorPod_{rng.randint(100,999)}", bm, tags=["kitbash", "greeble", "sensor"], **kw)


GENERATORS = [
    ("hex_bolt", "Hex Bolt / Fastener", gen_hex_bolt),
    ("pipe_flange", "Pipe Flange & Valve", gen_pipe_flange),
    ("l_bracket", "L-Bracket & Gusset", gen_l_bracket),
    ("heatsink", "Heatsink / Cooling Fins", gen_heatsink),
    ("piston", "Hydraulic Piston", gen_hydraulic_piston),
    ("spur_gear", "Spur Gear / Sprocket", gen_spur_gear),
    ("junction_box", "Junction Box / Switches", gen_junction_box),
    ("latch_clasp", "Bulkhead Latch Clasp", gen_latch_clasp),
    ("louver_vent", "Louvered Air Vent", gen_louvered_vent),
    ("pressure_gauge", "Pressure Gauge / Dial", gen_pressure_gauge),
    ("conduit_elbow", "Ribbed Conduit Elbow", gen_conduit_elbow),
    ("pipe_clamp", "Pipe Saddle Clamp", gen_pipe_clamp),
    ("rivet_strip", "Rivet Seam Strip", gen_rivet_strip),
    ("sensor_pod", "Sci-Fi Sensor / Greeble Pod", gen_sensor_pod),
]


# =============================================================================
# PROPERTIES, OPERATORS & SIDEBAR UI
# =============================================================================

def _reset_page(self, context):
    self.page = 0
    _QUERY_CACHE["key"] = None


class MKB_Properties(bpy.types.PropertyGroup):
    bashkit_root: bpy.props.StringProperty(
        name="Bashkit 150k Dir",
        subtype="DIR_PATH",
        default=DEFAULT_BASHKIT_ROOT,
    )
    db_path: bpy.props.StringProperty(
        name="Index DB",
        subtype="FILE_PATH",
        default=DEFAULT_DB_PATH,
    )
    cls_filter: bpy.props.EnumProperty(
        name="Class",
        items=[
            ("ALL", "All Classes", ""),
            ("disc", "Disc / Flange", ""),
            ("slab", "Slab / Plate", ""),
            ("block", "Block / Housing", ""),
            ("bar", "Bar / Strut", ""),
            ("rod", "Rod / Shaft", ""),
        ],
        default="ALL",
        update=_reset_page,
    )
    body_filter: bpy.props.EnumProperty(
        name="Body",
        items=[
            ("ALL", "All Bodies", ""),
            ("prism", "Prism", ""),
            ("frustum", "Frustum", ""),
            ("loft", "Loft", ""),
            ("revolve", "Revolve", ""),
            ("capsule", "Capsule", ""),
            ("stack", "Stack", ""),
            ("box", "Box", ""),
        ],
        default="ALL",
        update=_reset_page,
    )
    neg_filter: bpy.props.EnumProperty(
        name="Cut / Hole",
        items=[
            ("ALL", "Any Cut", ""),
            ("bore", "Bore", ""),
            ("counterbore", "Counterbore", ""),
            ("countersink", "Countersink", ""),
            ("hex", "Hex", ""),
            ("keyway", "Keyway", ""),
            ("dovetail", "Dovetail", ""),
            ("slot", "Slot", ""),
            ("vee", "Vee", ""),
            ("dshape", "D-Shape", ""),
            ("square", "Square", ""),
            ("triangle", "Triangle", ""),
            ("star", "Star", ""),
            ("oblong", "Oblong", ""),
            ("none", "Solid (None)", ""),
        ],
        default="ALL",
        update=_reset_page,
    )
    detail_filter: bpy.props.EnumProperty(
        name="Detail",
        items=[
            ("ALL", "Any", ""),
            ("ANY_DETAIL", "Has Detail (Not Plain)", ""),
            ("fins", "Fins", ""),
            ("louvre", "Louvre", ""),
            ("vents", "Vents", ""),
            ("studs", "Studs", ""),
            ("hardware", "Hardware", ""),
            ("ribs", "Ribs", ""),
            ("band", "Band", ""),
            ("panel", "Panel", ""),
            ("plate", "Plate", ""),
        ],
        default="ANY_DETAIL",
        update=_reset_page,
    )
    max_tris: bpy.props.IntProperty(
        name="Max Tris",
        default=6000,
        min=100,
        max=12000,
        step=250,
        update=_reset_page,
    )
    search_text: bpy.props.StringProperty(
        name="Search",
        default="",
        update=_reset_page,
    )
    page: bpy.props.IntProperty(name="Page", default=0, min=0)
    target_size: bpy.props.FloatProperty(
        name="Spawn Size (m)",
        default=0.18,
        min=0.02,
        max=2.0,
    )
    apply_material: bpy.props.BoolProperty(name="Apply Gunmetal Mat", default=True)
    mark_asset: bpy.props.BoolProperty(name="Mark as Asset", default=True)


class MKB_OT_RebuildIndex(bpy.types.Operator):
    bl_idname = "mkb.rebuild_index"
    bl_label = "Rebuild 150k Index"

    def execute(self, context):
        props = context.scene.mkb_props
        root = Path(bpy.path.abspath(props.bashkit_root))
        out_db = Path(bpy.path.abspath(props.db_path))
        manifests = sorted(root.glob("manifest.*.jsonl"))
        if not manifests:
            self.report({"ERROR"}, f"No manifest.*.jsonl in {root}")
            return {"CANCELLED"}
        if out_db.exists():
            out_db.unlink()
        conn = sqlite3.connect(str(out_db))
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=OFF")
        cur.execute("PRAGMA synchronous=OFF")
        cur.execute(
            "CREATE TABLE parts (idx INTEGER PRIMARY KEY, shard TEXT, name TEXT, cls TEXT, body TEXT, "
            "neg TEXT, detail TEXT, sides INTEGER, tris INTEGER, ex REAL, ey REAL, ez REAL)"
        )
        batch, total = [], 0
        for mf in manifests:
            with mf.open("r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if not row.get("ok", True):
                        continue
                    idx = int(row["index"])
                    ext = row.get("extent") or [0.0, 0.0, 0.0]
                    batch.append((
                        idx, f"{idx // 2000:03d}", row["name"], row.get("cls", ""),
                        row.get("body", ""), row.get("neg", "none"), row.get("detail", "none"),
                        int(row.get("sides", 0)), int(row.get("tris", 0)),
                        float(ext[0]), float(ext[1]), float(ext[2]),
                    ))
                    total += 1
                    if len(batch) >= 10000:
                        cur.executemany("INSERT OR IGNORE INTO parts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)
                        batch.clear()
        if batch:
            cur.executemany("INSERT OR IGNORE INTO parts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)
        cur.execute("CREATE INDEX idx_cls_body_neg ON parts(cls, body, neg, tris)")
        cur.execute("CREATE INDEX idx_cls_tris ON parts(cls, tris)")
        cur.execute("CREATE INDEX idx_detail ON parts(detail)")
        cur.execute("CREATE INDEX idx_name ON parts(name)")
        conn.commit()
        conn.close()
        _QUERY_CACHE["key"] = None
        self.report({"INFO"}, f"Indexed {total:,} parts into {out_db.name}")
        return {"FINISHED"}


class MKB_OT_PageNav(bpy.types.Operator):
    bl_idname = "mkb.page_nav"
    bl_label = "Navigate Page"
    delta: bpy.props.IntProperty(default=1)
    random_page: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        props = context.scene.mkb_props
        cache = _refresh_query_cache(props)
        max_page = max(0, (cache["total"] - 1) // 12)
        if self.random_page:
            props.page = random.randint(0, max_page) if max_page > 0 else 0
        else:
            props.page = max(0, min(max_page, props.page + self.delta))
        _QUERY_CACHE["key"] = None
        return {"FINISHED"}


class MKB_OT_SpawnIndexedPart(bpy.types.Operator):
    bl_idname = "mkb.spawn_indexed"
    bl_label = "Spawn Bashkit Part"
    bl_options = {"REGISTER", "UNDO"}

    shard: bpy.props.StringProperty()
    part_name: bpy.props.StringProperty()

    def execute(self, context):
        props = context.scene.mkb_props
        glb_path = Path(bpy.path.abspath(props.bashkit_root)) / "glb" / self.shard / f"{self.part_name}.glb"
        obj = _spawn_bashkit_glb(
            context, glb_path, self.part_name, props.target_size,
            context.scene.cursor.location, props.apply_material, props.mark_asset,
        )
        if obj is None:
            self.report({"ERROR"}, f"GLB not found: {glb_path}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Spawned {self.part_name}")
        return {"FINISHED"}


class MKB_OT_SpawnRandomMatch(bpy.types.Operator):
    bl_idname = "mkb.spawn_random_match"
    bl_label = "Spawn Random Match"
    bl_options = {"REGISTER", "UNDO"}

    count: bpy.props.IntProperty(default=1, min=1, max=32)

    def execute(self, context):
        props = context.scene.mkb_props
        db_path = Path(bpy.path.abspath(props.db_path))
        if not db_path.exists():
            self.report({"ERROR"}, "SQLite index missing — click Rebuild 150k Index first.")
            return {"CANCELLED"}
        where_sql, params = _build_where(props)
        conn = sqlite3.connect(str(db_path))
        rows = conn.execute(
            f"SELECT shard, name FROM parts WHERE {where_sql} ORDER BY RANDOM() LIMIT ?",
            [*params, self.count],
        ).fetchall()
        conn.close()
        if not rows:
            self.report({"WARNING"}, "No parts match current filters.")
            return {"CANCELLED"}

        origin = context.scene.cursor.location.copy()
        step = props.target_size * 1.45
        cols = max(1, int(math.ceil(math.sqrt(len(rows)))))
        root = Path(bpy.path.abspath(props.bashkit_root)) / "glb"
        spawned = 0
        for i, (shard, name) in enumerate(rows):
            loc = origin + Vector(((i % cols) * step, (i // cols) * step, 0.0))
            if _spawn_bashkit_glb(context, root / shard / f"{name}.glb", name, props.target_size, loc, props.apply_material, props.mark_asset):
                spawned += 1
        self.report({"INFO"}, f"Spawned {spawned} part(s) from bashkit-150k")
        return {"FINISHED"}


class MKB_OT_GeneratePart(bpy.types.Operator):
    bl_idname = "mkb.generate_part"
    bl_label = "Generate Machine Part"
    bl_options = {"REGISTER", "UNDO"}

    part_type: bpy.props.EnumProperty(
        name="Part Type",
        items=[(k, label, "") for k, label, _ in GENERATORS],
        default="pipe_flange",
    )

    def execute(self, context):
        props = context.scene.mkb_props
        rng = random.Random(random.randint(1, 999999))
        fn = dict((k, f) for k, _, f in GENERATORS)[self.part_type]
        mat = _get_or_create_kitbash_mat() if props.apply_material else None
        obj = fn(rng, scale=props.target_size, collection=context.collection, material=mat, mark_asset=props.mark_asset)
        obj.location = context.scene.cursor.location.copy()
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


class MKB_OT_GenerateAllRack(bpy.types.Operator):
    bl_idname = "mkb.generate_all_rack"
    bl_label = "Spawn All 14 Hardware Parts (Rack)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.mkb_props
        rng = random.Random(random.randint(1, 999999))
        mat = _get_or_create_kitbash_mat() if props.apply_material else None
        col = bpy.data.collections.new("Generated_Hardware_Rack")
        context.scene.collection.children.link(col)
        origin = context.scene.cursor.location.copy()
        step = props.target_size * 1.65
        for i, (_, _, fn) in enumerate(GENERATORS):
            obj = fn(rng, scale=props.target_size, collection=col, material=mat, mark_asset=props.mark_asset)
            obj.location = origin + Vector(((i % 7) * step, (i // 7) * step, 0.0))
        self.report({"INFO"}, f"Generated all {len(GENERATORS)} tiny hardware families.")
        return {"FINISHED"}


class MKB_OT_EnableFaceSnap(bpy.types.Operator):
    bl_idname = "mkb.enable_face_snap"
    bl_label = "Enable Surface Face-Snap"

    def execute(self, context):
        ts = context.scene.tool_settings
        ts.use_snap = True
        ts.snap_elements = {"FACE"}
        ts.use_snap_align_rotation = True
        ts.use_snap_backface_culling = False
        self.report({"INFO"}, "Face-Snap + Align Rotation enabled (drag parts onto any surface!).")
        return {"FINISHED"}


class MKB_OT_MirrorX(bpy.types.Operator):
    bl_idname = "mkb.mirror_x"
    bl_label = "Mirror X"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if context.selected_objects:
            bpy.ops.object.duplicate()
            bpy.ops.transform.mirror(constraint_axis=(True, False, False))
        return {"FINISHED"}


class MKB_OT_ApplyScale(bpy.types.Operator):
    bl_idname = "mkb.apply_scale"
    bl_label = "Apply Scale"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if context.selected_objects:
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        return {"FINISHED"}


class MKB_PT_BrowserPanel(bpy.types.Panel):
    bl_label = "Bashkit 150k Browser"
    bl_idname = "MKB_PT_browser"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Machine Kitbash"

    def draw(self, context):
        layout = self.layout
        props = context.scene.mkb_props

        # Isolated mode toggle back to VoxelBash Studio
        top = layout.column(align=True)
        top.scale_y = 1.35
        top.operator("voxelbash.start_studio", text="Return to VoxelBash Studio", icon="LOOP_BACK")

        # Standard Blender quick edit tools
        ed = layout.box()
        ed.label(text="Basic Blender Edits:", icon="TOOL_SETTINGS")
        r1 = ed.row(align=True)
        r1.operator("transform.translate", text="Move", icon="OBJECT_ORIGIN")
        r1.operator("transform.rotate", text="Rot", icon="FILE_REFRESH")
        r1.operator("transform.resize", text="Scale", icon="FULLSCREEN_ENTER")
        r2 = ed.row(align=True)
        r2.operator("object.duplicate_move", text="Dup", icon="DUPLICATE")
        r2.operator("mkb.mirror_x", text="Mir X", icon="MOD_MIRROR")
        r2.operator("object.join", text="Join", icon="AUTOMERGE_ON")
        r3 = ed.row(align=True)
        r3.operator("object.editmode_toggle", text="Edit Mode", icon="EDITMODE_HLT")
        r3.operator("mkb.apply_scale", text="Apply Scale", icon="CHECKMARK")
        r3.operator("object.delete", text="Del", icon="TRASH")

        row = layout.row(align=True)
        row.operator("mkb.enable_face_snap", icon="SNAP_ON")
        row.operator("mkb.rebuild_index", text="Index", icon="FILE_REFRESH")

        box = layout.box()
        box.prop(props, "target_size")
        row = box.row(align=True)
        row.prop(props, "apply_material", text="Gunmetal")
        row.prop(props, "mark_asset", text="Asset")

        flt = layout.box()
        flt.label(text="Filter 154,201 Parts:", icon="FILTER")
        flt.prop(props, "cls_filter")
        flt.prop(props, "body_filter")
        flt.prop(props, "neg_filter")
        flt.prop(props, "detail_filter")
        flt.prop(props, "max_tris")
        flt.prop(props, "search_text", icon="VIEWZOOM")

        cache = _refresh_query_cache(props)
        total = cache["total"]
        rows = cache["rows"]
        max_page = max(0, (total - 1) // 12)

        act = layout.row(align=True)
        op1 = act.operator("mkb.spawn_random_match", text="Random 1", icon="IMPORT")
        op1.count = 1
        op16 = act.operator("mkb.spawn_random_match", text="Rack 16 (4x4)", icon="MESH_GRID")
        op16.count = 16

        nav = layout.row(align=True)
        nav.label(text=f"{total:,} matches (p.{props.page + 1}/{max_page + 1})")
        p_prev = nav.operator("mkb.page_nav", text="", icon="TRIA_LEFT")
        p_prev.delta = -1
        p_prev.random_page = False
        p_rnd = nav.operator("mkb.page_nav", text="", icon="FILE_REFRESH")
        p_rnd.random_page = True
        p_next = nav.operator("mkb.page_nav", text="", icon="TRIA_RIGHT")
        p_next.delta = 1
        p_next.random_page = False

        res_box = layout.box()
        if not rows:
            res_box.label(text="No matches (or click Index).", icon="INFO")
        else:
            for idx, shard, name, cls, body, neg, detail, tris in rows:
                r = res_box.row(align=True)
                label = f"{cls}/{body}/{neg} ({tris}t)"
                if detail and detail != "none":
                    label += f" [{detail[:12]}]"
                op = r.operator("mkb.spawn_indexed", text=label, icon="ADD")
                op.shard = shard
                op.part_name = name


class MKB_PT_GeneratorPanel(bpy.types.Panel):
    bl_label = "Tiny Machine-Part Generator (14)"
    bl_idname = "MKB_PT_generator"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Machine Kitbash"

    def draw(self, context):
        layout = self.layout
        layout.operator("mkb.generate_all_rack", icon="OUTLINER_COLLECTION")
        grid = layout.grid_flow(columns=2, even_columns=True, align=True)
        for k, label, _ in GENERATORS:
            op = grid.operator("mkb.generate_part", text=label.split("/")[0].strip(), icon="MESH_CUBE")
            op.part_type = k


class MKB_PT_PathsPanel(bpy.types.Panel):
    bl_label = "Paths & Settings"
    bl_idname = "MKB_PT_paths"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Machine Kitbash"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        props = context.scene.mkb_props
        self.layout.prop(props, "bashkit_root")
        self.layout.prop(props, "db_path")


CLASSES = (
    MKB_Properties,
    MKB_OT_RebuildIndex,
    MKB_OT_PageNav,
    MKB_OT_SpawnIndexedPart,
    MKB_OT_SpawnRandomMatch,
    MKB_OT_GeneratePart,
    MKB_OT_GenerateAllRack,
    MKB_OT_EnableFaceSnap,
    MKB_OT_MirrorX,
    MKB_OT_ApplyScale,
    MKB_PT_BrowserPanel,
    MKB_PT_GeneratorPanel,
    MKB_PT_PathsPanel,
)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.mkb_props = bpy.props.PointerProperty(type=MKB_Properties)


def unregister():
    del bpy.types.Scene.mkb_props
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
