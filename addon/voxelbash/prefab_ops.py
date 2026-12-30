"""
Persistent Cross-Scene Prefab Library for VoxelBash.
Saves any selected cluster of blocks (primitives, smooth cylinders, or fused curved hulls)
to disk under `voxelbash/prefabs/*.json` so you can pull them out and stamp them
with a live holographic ghost across any future scene or session.
"""

import json
import os
import bpy
import bmesh
from mathutils import Vector, Matrix

from .state import STATE
from . import voxel_ops, curve_ops, shapes

PREFAB_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "prefabs",
)

_PREFAB_CACHE = None  # list of dicts loaded from disk
_HULL_PREVIEW_CACHE = {}  # (prefab_file, block_idx) -> (tri_verts, edge_verts)


def _ensure_prefab_dir():
    os.makedirs(PREFAB_DIR, exist_ok=True)


def refresh_prefabs():
    """Reload all saved prefabs from disk."""
    global _PREFAB_CACHE
    _ensure_prefab_dir()
    items = []
    for fname in sorted(os.listdir(PREFAB_DIR)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(PREFAB_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            data["_file"] = fname
            items.append(data)
        except Exception:
            pass
    _PREFAB_CACHE = items
    _HULL_PREVIEW_CACHE.clear()
    return _PREFAB_CACHE


def list_prefabs():
    if _PREFAB_CACHE is None:
        return refresh_prefabs()
    return _PREFAB_CACHE


def get_active_prefab():
    items = list_prefabs()
    if not items:
        return None
    idx = max(0, min(len(items) - 1, STATE.prefab_index))
    STATE.prefab_index = idx
    return items[idx]


def save_selection_as_prefab(custom_name: str = None):
    """
    Capture all currently selected vb_voxel objects (primitives or fused curved hulls)
    anchored at the bottom-center of their bounding box, and persist to disk.
    """
    objs = voxel_ops.get_selected_voxels()
    if not objs:
        STATE.show_toast("Select 1+ blocks first to Save Prefab")
        return None

    _ensure_prefab_dir()
    existing = list_prefabs()
    next_num = len(existing) + 1
    while os.path.exists(os.path.join(PREFAB_DIR, f"prefab_{next_num:02d}.json")):
        next_num += 1

    name = custom_name or f"Prefab {next_num}"
    fname = f"prefab_{next_num:02d}.json"

    # Compute bottom-center anchor so prefab sits flush on the grid / hovered face
    all_pts = []
    for o in objs:
        for c in o.bound_box:
            all_pts.append(o.matrix_world @ Vector(c))
    min_x = min(p.x for p in all_pts)
    max_x = max(p.x for p in all_pts)
    min_y = min(p.y for p in all_pts)
    max_y = max(p.y for p in all_pts)
    min_z = min(p.z for p in all_pts)

    base_size = float(objs[0].get("vb_grid_size", STATE.grid_size))
    anchor = Vector(((min_x + max_x) * 0.5, (min_y + max_y) * 0.5, min_z + base_size * 0.5))

    blocks_data = []
    for o in objs:
        sh = o.get("vb_shape", "CUBE")
        sz = float(o.get("vb_grid_size", base_size))
        rel = o.matrix_world.translation - anchor
        r3 = o.matrix_world.to_3x3().normalized()
        entry = {
            "shape": sh,
            "size": sz,
            "rel_pos": [round(rel.x, 5), round(rel.y, 5), round(rel.z, 5)],
            "rot_3x3": [[round(r3[r][c], 5) for c in range(3)] for r in range(3)],
            "curve": curve_ops.get_curve_params(o),
        }
        # Store exact mesh geometry for fused hulls / curved cages / smooth multi-cell cylinders
        if sh == "HULL" or o.get("vb_cage_ready") or o.name.startswith("VB_Cyl_R"):
            entry["custom_mesh"] = True
            entry["verts"] = [[round(v.co.x, 5), round(v.co.y, 5), round(v.co.z, 5)] for v in o.data.vertices]
            entry["faces"] = [list(p.vertices) for p in o.data.polygons]
        blocks_data.append(entry)

    payload = {
        "name": name,
        "base_grid_size": base_size,
        "blocks": blocks_data,
    }
    fpath = os.path.join(PREFAB_DIR, fname)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    items = refresh_prefabs()
    STATE.prefab_index = max(0, len(items) - 1)
    STATE.show_toast(f"Saved '{name}' ({len(blocks_data)} blocks) to library!")
    return payload


def delete_active_prefab():
    pf = get_active_prefab()
    if pf is None:
        return False
    fpath = os.path.join(PREFAB_DIR, pf["_file"])
    try:
        if os.path.exists(fpath):
            os.remove(fpath)
    except Exception:
        return False
    name = pf.get("name", "Prefab")
    refresh_prefabs()
    STATE.prefab_index = max(0, min(STATE.prefab_index, len(list_prefabs()) - 1))
    STATE.show_toast(f"Deleted prefab '{name}'")
    return True


def _get_custom_mesh_wire_and_tris(pf_file: str, bidx: int, blk: dict):
    key = (pf_file, bidx)
    if key not in _HULL_PREVIEW_CACHE:
        bm = bmesh.new()
        bverts = [bm.verts.new(v) for v in blk["verts"]]
        for face in blk["faces"]:
            try:
                bm.faces.new([bverts[i] for i in face])
            except ValueError:
                pass
        bm.edges.ensure_lookup_table()
        edges = []
        for e in bm.edges:
            edges.append(e.verts[0].co.copy())
            edges.append(e.verts[1].co.copy())
        tris = []
        for tri in bm.calc_loop_triangles():
            for lp in tri:
                tris.append(lp.vert.co.copy())
        bm.free()
        _HULL_PREVIEW_CACHE[key] = (tris, edges)
    return _HULL_PREVIEW_CACHE[key]


def get_prefab_ghost_items(pf: dict, anchor_pos: Vector, rot_mat: Matrix, fit_to_grid: bool):
    """
    Returns list of (world_mat, tri_verts, edge_verts) for rendering the live
    holographic ghost of the entire prefab (including active mirror axes!).
    """
    if pf is None:
        return []
    base_size = float(pf.get("base_grid_size", 1.0))
    scale = (STATE.grid_size / base_size) if (fit_to_grid and base_size > 1e-5) else 1.0

    # Expand across active mirror planes
    mirror_xforms = voxel_ops.get_mirror_transforms(anchor_pos, rot_mat)
    items = []
    pf_file = pf.get("_file", "mem")

    for m_idx, (mpos, mrot, _refl) in enumerate(mirror_xforms):
        for bidx, blk in enumerate(pf.get("blocks", [])):
            rel = Vector(blk["rel_pos"]) * scale
            b_rot = Matrix(blk["rot_3x3"]).to_4x4()
            wpos = mpos + (mrot @ rel)
            wrot = mrot @ b_rot
            wmat = Matrix.Translation(wpos) @ wrot

            if blk.get("custom_mesh"):
                tris, edges = _get_custom_mesh_wire_and_tris(pf_file, bidx, blk)
                if abs(scale - 1.0) > 1e-4:
                    wmat = wmat @ Matrix.Scale(scale, 4)
            else:
                sh = blk.get("shape", "CUBE")
                sz = float(blk.get("size", 1.0)) * scale
                tris, edges = shapes.get_shape_wire_and_tris(sh, sz)
            items.append((wmat, tris, edges, m_idx == 0))
    return items


def stamp_prefab(pf: dict, anchor_pos: Vector, rot_mat: Matrix, fit_to_grid: bool):
    """Stamp all blocks of `pf` into the scene at `anchor_pos` (honoring active mirror axes!)."""
    if pf is None:
        STATE.show_toast("No prefab saved yet — select blocks & click '+ Save Prefab'")
        return 0

    base_size = float(pf.get("base_grid_size", 1.0))
    scale = (STATE.grid_size / base_size) if (fit_to_grid and base_size > 1e-5) else 1.0
    col = voxel_ops._get_or_create_collection(voxel_ops.BLOCK_COLLECTION)
    mat = voxel_ops._get_default_material()

    mirror_xforms = voxel_ops.get_mirror_transforms(anchor_pos, rot_mat)
    created = 0

    for mpos, mrot, _refl in mirror_xforms:
        for blk in pf.get("blocks", []):
            rel = Vector(blk["rel_pos"]) * scale
            b_rot = Matrix(blk["rot_3x3"]).to_4x4()
            wpos = mpos + (mrot @ rel)
            wrot = mrot @ b_rot

            if blk.get("custom_mesh"):
                bm = bmesh.new()
                bverts = [bm.verts.new(Vector(v) * scale) for v in blk["verts"]]
                for face in blk["faces"]:
                    try:
                        bm.faces.new([bverts[i] for i in face])
                    except ValueError:
                        pass
                if wrot.determinant() < 0.0:
                    bmesh.ops.transform(bm, matrix=wrot, verts=bm.verts)
                    obj_rot = Matrix.Identity(4)
                else:
                    obj_rot = wrot
                bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
                mesh = bpy.data.meshes.new(f"VB_PF_{pf['name']}_Mesh")
                bm.to_mesh(mesh)
                bm.free()
                mesh.update()

                obj = bpy.data.objects.new(f"VB_PF_{pf['name']}", mesh)
                obj.matrix_world = Matrix.Translation(wpos) @ obj_rot
                col.objects.link(obj)
                obj["vb_voxel"] = True
                obj["vb_shape"] = blk.get("shape", "HULL")
                obj["vb_grid_size"] = float(blk.get("size", 1.0)) * scale
                obj.data.materials.append(mat)
            else:
                sh = blk.get("shape", "CUBE")
                sz = float(blk.get("size", 1.0)) * scale
                obj = voxel_ops._create_voxel_object(sh, sz, wpos, wrot, col, is_cutter=False)

            # Re-apply any saved non-destructive curve / bevel constraints
            cp = blk.get("curve")
            if cp and (cp.get("subdiv", 0) > 0 or cp.get("bevel", 0.0) > 0.0):
                curve_ops.apply_curve_constraints(
                    obj,
                    subdiv=cp.get("subdiv", 0),
                    bevel=cp.get("bevel", 0.0) * scale,
                    z_sharp=cp.get("z_sharp", 0.0),
                    xy_sharp=cp.get("xy_sharp", 0.0),
                    corner_pin=cp.get("corner_pin", 0.0),
                    cyl_axis=cp.get("cyl_axis", "Z"),
                    keep_custom_verts=False,
                )
            created += 1

    STATE.trigger_pulse(anchor_pos, color=(0.30, 0.96, 0.72))
    STATE.show_toast(f"Stamped '{pf['name']}' ({created} blocks)")
    voxel_ops.push_undo(f"VoxelBash Stamp {pf['name']}")
    return created
