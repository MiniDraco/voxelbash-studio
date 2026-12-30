"""
Core VoxelBash modeling operations:
- Raycast snapping (face-to-face & ground plane)
- Solid block placement & live Boolean Cut placement
- Erase, in-place shape cycling
- Shift multi-select Push/Pull extrude & subtract
- Voxel Line (Stepped & Auto-Slope)
- Clean UI <-> Standard Blender UI toggle
- 1-click Godot .glb export
"""

import math
import os
import bpy
from bpy_extras import view3d_utils
from mathutils import Vector, Matrix, Euler

from . import shapes
from .state import STATE

BLOCK_COLLECTION = "VoxelBash_Blocks"
CUTTER_COLLECTION = "VoxelBash_Cutters"
DEFAULT_MAT_NAME = "VB_Armor_Slate"

# Curated 20-swatch Color Palette (name, RGBA, metallic, roughness)
COLOR_SWATCHES = [
    ("Slate",     (0.34, 0.42, 0.50, 1.0), 0.25, 0.42),
    ("Steel",     (0.55, 0.60, 0.66, 1.0), 0.65, 0.30),
    ("Charcoal",  (0.14, 0.16, 0.20, 1.0), 0.30, 0.48),
    ("Obsidian",  (0.05, 0.06, 0.08, 1.0), 0.20, 0.35),
    ("White",     (0.90, 0.92, 0.95, 1.0), 0.10, 0.32),
    ("Sand",      (0.76, 0.68, 0.52, 1.0), 0.05, 0.60),
    ("Olive",     (0.30, 0.38, 0.24, 1.0), 0.12, 0.55),
    ("Rust",      (0.54, 0.24, 0.14, 1.0), 0.35, 0.65),
    ("Crimson",   (0.82, 0.14, 0.16, 1.0), 0.22, 0.28),
    ("Coral",     (0.96, 0.34, 0.26, 1.0), 0.15, 0.36),
    ("Orange",    (0.94, 0.46, 0.10, 1.0), 0.18, 0.34),
    ("Amber",     (0.96, 0.68, 0.12, 1.0), 0.40, 0.30),
    ("Gold",      (0.92, 0.76, 0.24, 1.0), 0.80, 0.22),
    ("Lime",      (0.42, 0.82, 0.20, 1.0), 0.12, 0.38),
    ("Emerald",   (0.14, 0.64, 0.36, 1.0), 0.20, 0.35),
    ("Teal",      (0.10, 0.62, 0.62, 1.0), 0.25, 0.32),
    ("Cyan",      (0.14, 0.82, 0.96, 1.0), 0.20, 0.26),
    ("Cobalt",    (0.16, 0.34, 0.84, 1.0), 0.30, 0.28),
    ("Violet",    (0.54, 0.24, 0.84, 1.0), 0.22, 0.32),
    ("Glass",     (0.52, 0.84, 0.96, 1.0), 0.05, 0.06),
]


def get_swatch_material(color_idx: int = None):
    """Return (creating once) the Blender material for swatch `color_idx`."""
    idx = STATE.color_index if color_idx is None else color_idx
    idx = max(0, min(len(COLOR_SWATCHES) - 1, int(idx)))
    name, rgba, met, rough = COLOR_SWATCHES[idx]
    mat_name = f"VB_Mat_{name}"
    mat = bpy.data.materials.get(mat_name)
    if mat is None:
        mat = bpy.data.materials.new(mat_name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Metallic"].default_value = met
            bsdf.inputs["Roughness"].default_value = rough
        mat.diffuse_color = rgba
    return mat


def _get_default_material():
    if STATE.active_texture_index >= 0:
        from . import texture_ops
        return texture_ops.get_texture_material(STATE.active_texture_index)
    return get_swatch_material(STATE.color_index)


def paint_selected_voxels(color_idx: int):
    """Set active swatch color (disabling texture override) AND immediately paint selected voxels."""
    STATE.active_texture_index = -1
    STATE.color_index = max(0, min(len(COLOR_SWATCHES) - 1, int(color_idx)))
    mat = get_swatch_material(STATE.color_index)
    cname = COLOR_SWATCHES[STATE.color_index][0]
    objs = get_selected_voxels()
    if objs:
        for o in objs:
            if o.data.materials:
                o.data.materials[0] = mat
            else:
                o.data.materials.append(mat)
            o["vb_color_idx"] = STATE.color_index
        STATE.show_toast(f"Painted {len(objs)} block(s) -> {cname}")
        push_undo(f"VoxelBash Paint {cname}")
    else:
        STATE.show_toast(f"Active Color: {cname}")


def ghost_selected_voxels():
    """Turn selected outer blocks into translucent wireframes that raycasts pass straight through (build INSIDE!)."""
    objs = get_selected_voxels()
    if not objs:
        STATE.show_toast("Select outer blocks first, then Ghost (H)")
        return 0
    for o in objs:
        o["vb_ghosted"] = True
        o.display_type = "WIRE"
    STATE.selected_names.clear()
    STATE.show_toast(f"Ghosted {len(objs)} block(s) — build freely inside! (Alt+H to Unghost)")
    return len(objs)


def unghost_all_voxels():
    """Restore all ghosted wireframe blocks back to solid."""
    count = 0
    for o in _all_voxels():
        if o.get("vb_ghosted"):
            o["vb_ghosted"] = False
            o.display_type = "TEXTURED"
            count += 1
    STATE.show_toast(f"Unghosted {count} block(s)" if count else "No ghosted blocks")
    return count


def save_project():
    """1-click Save .blend project to current path or voxelbash/saves/voxelbash_project.blend."""
    save_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "saves")
    os.makedirs(save_dir, exist_ok=True)
    filepath = bpy.data.filepath or os.path.join(save_dir, "voxelbash_project.blend")
    try:
        bpy.ops.wm.save_as_mainfile(filepath=filepath)
        STATE.show_toast(f"Saved -> {os.path.basename(filepath)}")
        return filepath
    except Exception as ex:
        STATE.show_toast(f"Save error: {ex}")
        return None


def convert_to_clean_mesh(context):
    """
    Convert selected blocks (or entire VoxelBash build if nothing selected) into ONE clean,
    watertight, multi-material Blender Mesh object with internal hidden faces stripped
    and all live Boolean/Subdiv/Bevel modifiers cleanly applied — ready to finish in Blender or Godot!
    """
    import bmesh
    objs = get_selected_voxels()
    if not objs:
        objs = _all_voxels()
    if not objs:
        STATE.show_toast("No blocks to convert to mesh")
        return None

    depsgraph = context.evaluated_depsgraph_get()
    centroid = sum((o.matrix_world.translation for o in objs), Vector((0, 0, 0))) / len(objs)
    inv_origin = Matrix.Translation(-centroid)

    # Collect unique materials in order
    mat_list = []
    mat_to_slot = {}

    bm = bmesh.new()
    for o in objs:
        ev = o.evaluated_get(depsgraph)
        tmp_mesh = ev.to_mesh()
        if tmp_mesh is None:
            continue
        mat = o.data.materials[0] if o.data.materials else _get_default_material()
        if mat.name not in mat_to_slot:
            mat_to_slot[mat.name] = len(mat_list)
            mat_list.append(mat)
        slot_idx = mat_to_slot[mat.name]

        tmp_bm = bmesh.new()
        tmp_bm.from_mesh(tmp_mesh)
        ev.to_mesh_clear()

        bmesh.ops.transform(tmp_bm, matrix=(inv_origin @ o.matrix_world), verts=tmp_bm.verts)
        vmap = [bm.verts.new(v.co) for v in tmp_bm.verts]
        for f in tmp_bm.faces:
            try:
                nf = bm.faces.new([vmap[v.index] for v in f.verts])
                nf.material_index = slot_idx
                nf.smooth = f.smooth
            except ValueError:
                pass
        tmp_bm.free()

    # Strip internal coincident faces between touching voxels BEFORE welding
    face_groups = {}
    for f in bm.faces:
        c = f.calc_center_median()
        key = (round(c.x, 3), round(c.y, 3), round(c.z, 3))
        face_groups.setdefault(key, []).append(f)
    internal = [f for flist in face_groups.values() if len(flist) >= 2 for f in flist]
    if internal:
        bmesh.ops.delete(bm, geom=internal, context="FACES_ONLY")

    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.004)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    out_mesh = bpy.data.meshes.new("VoxelBash_FinalMesh")
    bm.to_mesh(out_mesh)
    bm.free()
    out_mesh.update()

    for m in mat_list:
        out_mesh.materials.append(m)

    out_obj = bpy.data.objects.new("VoxelBash_Mesh", out_mesh)
    out_obj.matrix_world = Matrix.Translation(centroid)
    context.scene.collection.objects.link(out_obj)

    # Remove source voxel blocks that were converted
    for o in objs:
        if o.name in STATE.selected_names:
            STATE.selected_names.remove(o.name)
        m = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if m and m.users == 0:
            bpy.data.meshes.remove(m)

    bpy.ops.object.select_all(action="DESELECT")
    out_obj.select_set(True)
    context.view_layer.objects.active = out_obj

    STATE.show_toast(f"Converted {len(objs)} blocks -> Clean Mesh ({len(out_mesh.polygons)} faces)")
    push_undo("VoxelBash Convert to Mesh")
    return out_obj


def push_undo(label: str = "VoxelBash Action"):
    """Record a Blender undo step so Ctrl+Z / Ctrl+Shift+Z works cleanly inside modal mode."""
    try:
        bpy.ops.ed.undo_push(message=label)
    except Exception:
        pass


def do_undo():
    try:
        bpy.ops.ed.undo()
        STATE.selected_names = [n for n in STATE.selected_names if n in bpy.data.objects]
        STATE.show_toast("Undo")
    except Exception:
        STATE.show_toast("Nothing to undo")


def do_redo():
    try:
        bpy.ops.ed.redo()
        STATE.selected_names = [n for n in STATE.selected_names if n in bpy.data.objects]
        STATE.show_toast("Redo")
    except Exception:
        STATE.show_toast("Nothing to redo")


def _get_or_create_collection(name: str, hide_viewport: bool = False):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    if hide_viewport:
        col.hide_viewport = True
        col.hide_render = True
    return col


def snap_to_grid_center(pos: Vector, size: float) -> Vector:
    """Snap a 3D world point to the nearest grid cell center of scale `size`."""
    return Vector((
        (math.floor(pos.x / size) + 0.5) * size,
        (math.floor(pos.y / size) + 0.5) * size,
        (math.floor(pos.z / size) + 0.5) * size,
    ))


def get_active_view3d_region(context):
    """Reliably find the active VIEW_3D (area, WINDOW region, region_3d) even after screen switches."""
    area = getattr(context, "area", None)
    if not area or area.type != "VIEW_3D":
        screen = getattr(context, "screen", None)
        if not screen and bpy.context.window_manager and bpy.context.window_manager.windows:
            screen = bpy.context.window_manager.windows[0].screen
        if screen:
            for a in screen.areas:
                if a.type == "VIEW_3D":
                    area = a
                    break
    if not area:
        return None, None, None

    region = None
    for r in area.regions:
        if r.type == "WINDOW":
            region = r
            break
    rv3d = area.spaces.active.region_3d if area.spaces and area.spaces.active else None
    return area, region, rv3d


def raycast_scene(context, mouse_2d):
    """
    Raycast from 2D viewport coords into the scene.
    - Passes straight through GHOSTED blocks (vb_ghosted=True) so you can build INSIDE a model!
    - Supports Build-on-Slope: hovering a 45-deg slope face aligns the ghost flush on the slope!
    Returns (valid, place_pos, normal, hit_obj).
    """
    _area, region, rv3d = get_active_view3d_region(context)
    if not region or not rv3d:
        STATE.ghost_slope_rot = None
        return False, Vector((0, 0, 0)), Vector((0, 0, 1)), None

    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse_2d)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse_2d)
    depsgraph = context.evaluated_depsgraph_get()

    # Step past any ghosted blocks so cursor interacts cleanly with interior geometry
    ray_orig = origin
    hit, loc, normal, obj = False, Vector((0, 0, 0)), Vector((0, 0, 1)), None
    for _ in range(12):
        h, l, n, _idx, o, _mat = context.scene.ray_cast(depsgraph, ray_orig, direction)
        if not h:
            break
        if o is not None and o.get("vb_ghosted"):
            ray_orig = l + direction * 0.002
            continue
        hit, loc, normal, obj = h, l, n, o
        break

    size = STATE.grid_size
    if hit and obj is not None and obj.get("vb_voxel"):
        # Case A: Hit a block that already sits on a tilted local grid (e.g. built ON a slope!)
        # -> Snap strictly in that parent block's LOCAL voxel grid so voxel-to-voxel lock NEVER breaks!
        if obj.get("vb_local_grid") and STATE.slope_align:
            mw = obj.matrix_world
            inv_mw = mw.inverted()
            parent_rot = mw.to_3x3().normalized().to_4x4()
            local_loc = inv_mw @ loc
            local_n = (inv_mw.to_3x3() @ normal).normalized()

            ax = max(range(3), key=lambda i: abs(local_n[i]))
            l_card = Vector((0.0, 0.0, 0.0))
            l_card[ax] = 1.0 if local_n[ax] >= 0 else -1.0

            offset_dir = -l_card if STATE.cut_mode else l_card
            parent_size = float(obj.get("vb_grid_size", size))
            # Snap in parent's local grid aligned to parent's center (0, 0, 0)
            l_probe = local_loc + offset_dir * (size * 0.25)
            # Offset by half parent size so child sub-cells align cleanly with parent faces
            half_p = parent_size * 0.5
            snapped_local = Vector((
                (math.floor((l_probe.x + half_p) / size) + 0.5) * size - half_p,
                (math.floor((l_probe.y + half_p) / size) + 0.5) * size - half_p,
                (math.floor((l_probe.z + half_p) / size) + 0.5) * size - half_p,
            ))
            place_pos = mw @ snapped_local
            world_card = (parent_rot.to_3x3() @ l_card).normalized()
            STATE.ghost_slope_rot = parent_rot
            return True, place_pos, world_card, obj

        n = normal.normalized()
        max_comp = max(abs(n.x), abs(n.y), abs(n.z))

        # Case B: Hit a diagonal slope face -> Build orthonormal tangent grid ON the slope face
        # and snap strictly to grid cells (zero free-placement drift)!
        if STATE.slope_align and max_comp < 0.92 and not STATE.cut_mode:
            # Build clean right-handed basis (tu, tv, n) on the slope plane
            ref = Vector((0.0, 0.0, 1.0)) if abs(n.z) < 0.95 else Vector((1.0, 0.0, 0.0))
            tu = ref.cross(n).normalized()
            tv = n.cross(tu).normalized()

            # Anchor slope grid to the hit slope block's center projected onto the slope plane
            obj_c = obj.matrix_world.translation
            parent_size = float(obj.get("vb_grid_size", size))
            plane_d = (loc - obj_c).dot(n)
            face_origin = obj_c + n * plane_d

            rel = loc - face_origin
            u = rel.dot(tu)
            v = rel.dot(tv)
            half_p = parent_size * 0.5
            su = (math.floor((u + half_p) / size) + 0.5) * size - half_p
            sv = (math.floor((v + half_p) / size) + 0.5) * size - half_p

            place_pos = face_origin + tu * su + tv * sv + n * (size * 0.5)
            slope_rot = Matrix((
                (tu.x, tv.x, n.x, 0.0),
                (tu.y, tv.y, n.y, 0.0),
                (tu.z, tv.z, n.z, 0.0),
                (0.0,  0.0,  0.0, 1.0),
            ))
            STATE.ghost_slope_rot = slope_rot
            return True, place_pos, n, obj

        STATE.ghost_slope_rot = None
        ax = max(range(3), key=lambda i: abs(n[i]))
        cardinal = Vector((0.0, 0.0, 0.0))
        cardinal[ax] = 1.0 if n[ax] >= 0 else -1.0

        offset_dir = -cardinal if STATE.cut_mode else cardinal
        probe = loc + offset_dir * (size * 0.25)
        place_pos = snap_to_grid_center(probe, size)
        return True, place_pos, cardinal, obj

    STATE.ghost_slope_rot = None
    # Otherwise intersect ground plane Z = 0 (works in both Perspective & Orthographic)
    if abs(direction.z) > 1e-5:
        t = -origin.z / direction.z
        if (not rv3d.is_perspective) or t > 0.0:
            g = origin + direction * t
            place_pos = Vector((
                (math.floor(g.x / size) + 0.5) * size,
                (math.floor(g.y / size) + 0.5) * size,
                size * 0.5,
            ))
            return True, place_pos, Vector((0.0, 0.0, 1.0)), None

    return False, Vector((0, 0, 0)), Vector((0, 0, 1)), None


def solve_corner_at(pos: Vector, size: float, ignore_obj=None):
    """
    Expanded 3D Voxel-to-Voxel Corner & Surface Solver:
    Inspects all 6 orthogonal neighbors (+X, -X, +Y, -Y, +Z, -Z) around `pos` at scale `size`
    and picks the exact matching CORNER, INV_CORNER, SLOPE_1X1, WEDGE, or PYRAMID +
    exact 3D orientation (including upside-down ceiling transitions when +Z is occupied!).
    """
    all_v = _all_voxels()
    tol = size * 0.35

    def _find_nb(dx, dy, dz):
        target = pos + Vector((dx * size, dy * size, dz * size))
        for o in all_v:
            if o is ignore_obj or o.get("vb_ghosted"):
                continue
            if (o.matrix_world.translation - target).length < tol:
                return o
        return None

    px = _find_nb( 1, 0, 0)
    nx = _find_nb(-1, 0, 0)
    py = _find_nb( 0, 1, 0)
    ny = _find_nb( 0,-1, 0)
    pz = _find_nb( 0, 0, 1)
    nz = _find_nb( 0, 0,-1)

    # Flip upside-down if attached to ceiling (+Z) with no floor (-Z)
    flip_z = (pz is not None and nz is None)
    roll_mat = Euler((math.pi, 0.0, 0.0), "XYZ").to_matrix().to_4x4() if flip_z else Matrix.Identity(4)

    h_nbs = [(px, "+X"), (nx, "-X"), (py, "+Y"), (ny, "-Y")]
    present = [(o, tag) for (o, tag) in h_nbs if o is not None]

    pair_yaw = {
        frozenset({"+X", "+Y"}): 0.0,
        frozenset({"-X", "+Y"}): math.pi * 0.5,
        frozenset({"-X", "-Y"}): math.pi,
        frozenset({"+X", "-Y"}): -math.pi * 0.5,
    }
    single_yaw = {"+Y": 0.0, "-X": math.pi * 0.5, "-Y": math.pi, "+X": -math.pi * 0.5}

    if len(present) == 2:
        tags = frozenset(t for _, t in present)
        if tags in pair_yaw:
            yaw = pair_yaw[tags]
            any_slope = any(o.get("vb_shape", "CUBE") in ("SLOPE_1X1", "SLOPE_2X1", "WEDGE") for o, _ in present)
            sh = "CORNER" if any_slope else "INV_CORNER"
            return sh, Euler((0.0, 0.0, yaw), "XYZ").to_matrix().to_4x4() @ roll_mat
        else:
            # Opposite neighbors (e.g. +X and -X) -> clean ridge WEDGE bridging them!
            yaw = 0.0 if ("+X" in tags) else math.pi * 0.5
            return "WEDGE", Euler((0.0, 0.0, yaw), "XYZ").to_matrix().to_4x4() @ roll_mat

    if len(present) == 1:
        yaw = single_yaw[present[0][1]]
        return "SLOPE_1X1", Euler((0.0, 0.0, yaw), "XYZ").to_matrix().to_4x4() @ roll_mat

    if len(present) == 0:
        return "PYRAMID", roll_mat

    return "CUBE", Matrix.Identity(4)


def solve_selected_corners():
    """
    Batch Auto-Corner Solver on all selected voxels:
    Inspects every selected block's 6 neighbors and morphs outer edges into SLOPE_1X1,
    outer corners into CORNER, inside corners into INV_CORNER, and tips into PYRAMID!
    """
    objs = get_selected_voxels()
    if not objs:
        STATE.show_toast("Select blocks first to Solve Corners (or press J over an empty corner)")
        return 0

    # Solve all before mutating so neighbor checks see the original topology
    plan = []
    for o in objs:
        sz = float(o.get("vb_grid_size", STATE.grid_size))
        sh, rmat = solve_corner_at(o.matrix_world.translation, sz, ignore_obj=o)
        plan.append((o, sh, sz, rmat))

    changed = 0
    for o, sh, sz, rmat in plan:
        bm = shapes.build_shape_bmesh(sh, sz)
        bm.to_mesh(o.data)
        bm.free()
        o.data.update()
        o["vb_shape"] = sh
        pos = o.location.copy()
        o.matrix_world = Matrix.Translation(pos) @ rmat
        changed += 1

    STATE.show_toast(f"Solved {changed} corner/edge block(s)!")
    push_undo("VoxelBash Solve Corners")
    return changed


def place_solved_corner(pos: Vector):
    sh, rmat = solve_corner_at(pos, STATE.grid_size)
    obj = place_block(pos, shape_id=sh, size=STATE.grid_size, rot_mat=rmat, cut_mode=False)
    STATE.show_toast(f"Corner Solver -> {shapes.SHAPE_META[sh]['label']}")
    push_undo("VoxelBash Corner Solver")
    return obj


def get_mirror_transforms(pos: Vector, rot_mat: Matrix):
    """
    Expand (pos, rot_mat) across all active mirror axes (STATE.mirror_x/y/z)
    around STATE.mirror_center, deduplicating blocks that sit on the symmetry plane.
    Returns list of (mirrored_pos, mirrored_rot_mat, is_reflected).
    """
    xs = [False, True] if STATE.mirror_x else [False]
    ys = [False, True] if STATE.mirror_y else [False]
    zs = [False, True] if STATE.mirror_z else [False]
    c = STATE.mirror_center

    results = []
    seen = set()
    for fx in xs:
        for fy in ys:
            for fz in zs:
                mp = Vector((
                    (2.0 * c.x - pos.x) if fx else pos.x,
                    (2.0 * c.y - pos.y) if fy else pos.y,
                    (2.0 * c.z - pos.z) if fz else pos.z,
                ))
                key = (round(mp.x, 3), round(mp.y, 3), round(mp.z, 3))
                if key in seen:
                    continue
                seen.add(key)
                smat = Matrix.Diagonal((
                    -1.0 if fx else 1.0,
                    -1.0 if fy else 1.0,
                    -1.0 if fz else 1.0,
                    1.0,
                ))
                mrot = smat @ rot_mat
                is_refl = ((int(fx) + int(fy) + int(fz)) % 2) == 1
                results.append((mp, mrot, is_refl))
    return results


def _create_voxel_object(shape_id: str, size: float, pos: Vector, rot_mat: Matrix, collection, is_cutter: bool = False):
    mesh = bpy.data.meshes.new(f"VB_{shape_id}_Mesh")
    bm = shapes.build_shape_bmesh(shape_id, size)
    # If rot_mat has negative determinant (mirrored reflection), bake it into bmesh & recalc normals
    # so Godot .glb export NEVER gets inverted normals!
    if rot_mat.determinant() < 0.0:
        import bmesh as _bm
        _bm.ops.transform(bm, matrix=rot_mat, verts=bm.verts)
        _bm.ops.recalc_face_normals(bm, faces=bm.faces)
        obj_rot = Matrix.Identity(4)
    else:
        obj_rot = rot_mat
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    prefix = "VB_Cut_" if is_cutter else "VB_Block_"
    obj = bpy.data.objects.new(f"{prefix}{shape_id}", mesh)
    obj.matrix_world = Matrix.Translation(pos) @ obj_rot
    collection.objects.link(obj)

    if not is_cutter:
        obj["vb_voxel"] = True
        obj["vb_shape"] = shape_id
        obj["vb_grid_size"] = float(size)
        if STATE.slope_align and STATE.ghost_slope_rot is not None:
            obj["vb_local_grid"] = True
        mat = _get_default_material()
        if obj.data.materials:
            obj.data.materials[0] = mat
        else:
            obj.data.materials.append(mat)
        if STATE.active_texture_index >= 0:
            from . import texture_ops
            texture_ops.apply_box_uv(obj, float(size))
    else:
        obj["vb_cutter"] = True
        obj.display_type = "WIRE"
        obj.hide_viewport = True
        obj.hide_render = True

    return obj


def _aabb_overlap(obj_a, obj_b) -> bool:
    sa = float(obj_a.get("vb_grid_size", STATE.grid_size))
    sb = float(obj_b.get("vb_grid_size", STATE.grid_size))
    margin = min(sa, sb) * 0.02
    bb_a = [obj_a.matrix_world @ Vector(c) for c in obj_a.bound_box]
    bb_b = [obj_b.matrix_world @ Vector(c) for c in obj_b.bound_box]
    for axis in range(3):
        min_a = min(v[axis] for v in bb_a) - margin
        max_a = max(v[axis] for v in bb_a) + margin
        min_b = min(v[axis] for v in bb_b) - margin
        max_b = max(v[axis] for v in bb_b) + margin
        if max_a < min_b or max_b < min_a:
            return False
    return True


def _aabb_contains(outer_pos: Vector, outer_size: float, inner_obj) -> bool:
    """
    Scale-safe octree containment check (works from 0.06mm to 16km!).
    Returns True ONLY if inner_obj is strictly smaller and enclosed by outer_pos/outer_size,
    OR is an exact duplicate at the same cell center. Never eats adjacent neighbors!
    """
    inner_size = float(inner_obj.get("vb_grid_size", outer_size))
    inner_pos = inner_obj.matrix_world.translation
    # Exact same-cell duplicate check (scale-relative)
    if abs(inner_size - outer_size) < outer_size * 0.05:
        return (inner_pos - outer_pos).length < outer_size * 0.15
    # Only absorb strictly smaller sub-blocks enclosed inside this larger cell
    if inner_size > outer_size * 0.95:
        return False
    eps = outer_size * 0.02
    oh = outer_size * 0.5 + eps
    bb = [inner_obj.matrix_world @ Vector(c) for c in inner_obj.bound_box]
    for axis in range(3):
        lo = min(v[axis] for v in bb)
        hi = max(v[axis] for v in bb)
        if lo < (outer_pos[axis] - oh) or hi > (outer_pos[axis] + oh):
            return False
    return True


def _place_single_block(pos: Vector, shape_id: str, size: float, rot_mat: Matrix, cut_mode: bool):
    """Internal single-cell placement (Solid with octree absorb, or live Boolean Cut)."""
    if not cut_mode:
        col = _get_or_create_collection(BLOCK_COLLECTION)

        # Octree cleanup: absorb any existing smaller or duplicate solid blocks enclosed by this cell
        absorbed = 0
        for existing in list(col.objects):
            if existing.get("vb_voxel") and _aabb_contains(pos, size, existing):
                if existing.name in STATE.selected_names:
                    STATE.selected_names.remove(existing.name)
                old_mesh = existing.data
                bpy.data.objects.remove(existing, do_unlink=True)
                if old_mesh and old_mesh.users == 0:
                    bpy.data.meshes.remove(old_mesh)
                absorbed += 1

        obj = _create_voxel_object(shape_id, size, pos, rot_mat, col, is_cutter=False)
        STATE.trigger_pulse(pos, color=(0.20, 0.90, 1.0))
        if absorbed > 0:
            STATE.show_toast(f"Absorbed {absorbed} sub-block(s) into {size:g}m {shapes.SHAPE_META[shape_id]['label']}")
        return obj
    else:
        cut_col = _get_or_create_collection(CUTTER_COLLECTION, hide_viewport=True)
        cutter = _create_voxel_object(shape_id, size * 1.002, pos, rot_mat, cut_col, is_cutter=True)
        block_col = _get_or_create_collection(BLOCK_COLLECTION)
        affected = 0
        for target in list(block_col.objects):
            if target.get("vb_voxel") and _aabb_overlap(cutter, target):
                mod = target.modifiers.new(name=f"VB_Cut_{cutter.name}", type="BOOLEAN")
                mod.operation = "DIFFERENCE"
                mod.solver = "EXACT"
                mod.object = cutter
                affected += 1
        STATE.trigger_pulse(pos, color=(1.0, 0.34, 0.28))
        if affected == 0:
            bpy.data.objects.remove(cutter, do_unlink=True)
            return None
        return cutter


def place_block(pos: Vector, shape_id: str = None, size: float = None, rot_mat: Matrix = None, cut_mode: bool = None, allow_mirror: bool = True):
    """Place a Solid block or carve a live Boolean Cut at `pos` (automatically mirrored if MX/MY/MZ active)."""
    shape_id = shape_id or STATE.shape_id
    size = size or STATE.grid_size
    rot_mat = rot_mat if rot_mat is not None else STATE.get_rotation_matrix()
    cut_mode = STATE.cut_mode if cut_mode is None else cut_mode

    if allow_mirror and (STATE.mirror_x or STATE.mirror_y or STATE.mirror_z):
        transforms = get_mirror_transforms(pos, rot_mat)
        first = None
        for mpos, mrot, _refl in transforms:
            res = _place_single_block(mpos, shape_id, size, mrot, cut_mode)
            if first is None and res is not None:
                first = res
        return first
    return _place_single_block(pos, shape_id, size, rot_mat, cut_mode)


def subdivide_voxel(obj, target_size: float = None, divisor: int = None):
    """
    Split a larger CUBE voxel into divisor^3 (8 for ÷2, 27 for ÷3) smaller cubes in place.
    Returns list of newly created child objects.
    """
    if obj is None or not obj.get("vb_voxel"):
        return []
    if obj.get("vb_shape", "CUBE") != "CUBE":
        return []

    cur_size = float(obj.get("vb_grid_size", STATE.grid_size))
    div = divisor or STATE.grid_divisor
    new_size = target_size if target_size is not None else (cur_size / float(div))
    if cur_size <= new_size * 1.05:
        return []

    # Compute exact integer subdivisions per axis (2 or 3)
    n = max(2, min(3, int(round(cur_size / new_size))))
    child_size = cur_size / float(n)
    center = obj.matrix_world.translation.copy()
    rot_mat = obj.matrix_world.to_3x3().normalized().to_4x4()
    mat = obj.data.materials[0] if obj.data.materials else _get_default_material()
    col = _get_or_create_collection(BLOCK_COLLECTION)

    # Remove parent cube
    was_selected = obj.name in STATE.selected_names
    if was_selected:
        STATE.selected_names.remove(obj.name)
    old_mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if old_mesh and old_mesh.users == 0:
        bpy.data.meshes.remove(old_mesh)

    # Spawn n x n x n child cubes filling the exact same volume
    children = []
    start_off = -0.5 * cur_size + 0.5 * child_size
    for ix in range(n):
        for iy in range(n):
            for iz in range(n):
                local_off = Vector((
                    start_off + ix * child_size,
                    start_off + iy * child_size,
                    start_off + iz * child_size,
                ))
                cpos = center + (rot_mat @ local_off)
                child = _create_voxel_object("CUBE", child_size, cpos, rot_mat, col, is_cutter=False)
                if child.data.materials:
                    child.data.materials[0] = mat
                else:
                    child.data.materials.append(mat)
                children.append(child)
                if was_selected:
                    STATE.selected_names.append(child.name)

    return children


def auto_subdivide_on_step_down(max_total_blocks: int = 400):
    """
    When stepping the grid finer (-), automatically turn larger CUBE voxels into
    smaller sub-voxels matching STATE.grid_size (scoped to selection if blocks are selected,
    or whole scene while total stays within `max_total_blocks`).
    """
    target = STATE.grid_size
    div = STATE.grid_divisor

    selected = get_selected_voxels()
    candidates = selected if selected else _all_voxels()
    to_split = [
        o for o in candidates
        if o.get("vb_shape", "CUBE") == "CUBE"
        and float(o.get("vb_grid_size", target)) > target * 1.05
    ]
    if not to_split:
        return 0

    current_total = len(_all_voxels())
    projected = current_total + len(to_split) * (div ** 3 - 1)
    if projected > max_total_blocks:
        STATE.show_toast(f"Grid {STATE.grid_size:.2f}m (RMB/C splits hovered block)")
        return 0

    total_created = 0
    for o in to_split:
        # Step down one level at a time cleanly
        cur_s = float(o.get("vb_grid_size", target))
        kids = subdivide_voxel(o, target_size=cur_s / float(div), divisor=div)
        total_created += len(kids)

    if total_created > 0:
        STATE.show_toast(f"Subdivided {len(to_split)} block(s) -> {total_created} × {target:.2f}m")
        push_undo("VoxelBash Auto-Subdivide")
    return total_created


def octree_erase_at_ray(context, mx: float, my: float):
    """
    Recursive Octree Drill-Down Erase:
    If right-clicking a MAX cube (e.g. 4m) while on a MIN grid (e.g. 0.0625m),
    recursively splits ONLY the single sub-cube under the cursor ray until it matches
    STATE.grid_size, then erases that exact MIN-sized voxel (~42 blocks total, <5ms!).
    """
    target_size = STATE.grid_size
    div = STATE.grid_divisor

    valid, _pos, _n, hit_obj = raycast_scene(context, (mx, my))
    if hit_obj is None or not hit_obj.get("vb_voxel"):
        return False

    # Drill down octree levels one-by-one along the cursor ray
    max_depth = 8
    cur_obj = hit_obj
    for _ in range(max_depth):
        if cur_obj is None or not cur_obj.get("vb_voxel"):
            return False
        cur_size = float(cur_obj.get("vb_grid_size", target_size))
        if cur_obj.get("vb_shape", "CUBE") != "CUBE" or cur_size <= target_size * 1.05:
            break
        kids = subdivide_voxel(cur_obj, divisor=div)
        if not kids:
            break
        # Update depsgraph so the next raycast sees the newly created child cubes!
        context.view_layer.update()
        _v2, _p2, _n2, sub_hit = raycast_scene(context, (mx, my))
        if sub_hit is None:
            return False
        cur_obj = sub_hit

    return erase_block(cur_obj)


def erase_block(obj, allow_mirror: bool = True):
    if obj is None or not obj.get("vb_voxel"):
        return False
    pos = obj.matrix_world.translation.copy()
    targets = [obj]

    if allow_mirror and (STATE.mirror_x or STATE.mirror_y or STATE.mirror_z):
        tol = float(obj.get("vb_grid_size", STATE.grid_size)) * 0.15
        m_positions = [mp for mp, _mr, _rf in get_mirror_transforms(pos, Matrix.Identity(4))]
        for cand in _all_voxels():
            if cand is obj:
                continue
            for mp in m_positions:
                if (cand.matrix_world.translation - mp).length < tol:
                    targets.append(cand)
                    break

    for t in targets:
        tpos = t.matrix_world.translation.copy()
        name = t.name
        if name in STATE.selected_names:
            STATE.selected_names.remove(name)
        mesh = t.data
        bpy.data.objects.remove(t, do_unlink=True)
        if mesh and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        STATE.trigger_pulse(tpos, color=(1.0, 0.40, 0.30))
    return True


def mirror_selected_voxels():
    """1-click mirror-clone all currently selected blocks across active MX/MY/MZ planes."""
    objs = get_selected_voxels()
    if not objs:
        STATE.show_toast("Select 1+ blocks first to Mirror")
        return
    if not (STATE.mirror_x or STATE.mirror_y or STATE.mirror_z):
        STATE.mirror_x = True  # Default to X mirror if none toggled yet

    col = _get_or_create_collection(BLOCK_COLLECTION)
    created = 0
    for src in objs:
        pos = src.matrix_world.translation
        rot_mat = src.matrix_world.to_3x3().normalized().to_4x4()
        sh = src.get("vb_shape", "CUBE")
        sz = float(src.get("vb_grid_size", STATE.grid_size))
        transforms = get_mirror_transforms(pos, rot_mat)
        # Skip index 0 (the original block itself)
        for mpos, mrot, _refl in transforms[1:]:
            if sh == "HULL":
                # Clone fused/curved mesh cleanly with reflection + recalc normals
                import bmesh as _bm
                bm = _bm.new()
                bm.from_mesh(src.data)
                if mrot.determinant() < 0.0:
                    _bm.ops.transform(bm, matrix=mrot, verts=bm.verts)
                    _bm.ops.recalc_face_normals(bm, faces=bm.faces)
                    obj_rot = Matrix.Identity(4)
                else:
                    obj_rot = mrot
                mesh = bpy.data.meshes.new(f"{src.name}_MirMesh")
                bm.to_mesh(mesh)
                bm.free()
                mesh.update()
                dup = bpy.data.objects.new(f"{src.name}_Mir", mesh)
                dup.matrix_world = Matrix.Translation(mpos) @ obj_rot
                col.objects.link(dup)
                for k in ("vb_voxel", "vb_shape", "vb_grid_size", "vb_subdiv", "vb_bevel", "vb_z_sharp", "vb_xy_sharp", "vb_corner_pin", "vb_cyl_axis"):
                    if k in src:
                        dup[k] = src[k]
                if src.data.materials:
                    dup.data.materials.append(src.data.materials[0])
                created += 1
            else:
                _place_single_block(mpos, sh, sz, mrot, cut_mode=False)
                created += 1
    STATE.show_toast(f"Mirrored {created} block(s)")
    push_undo("VoxelBash Mirror Selection")


def cycle_voxel_shape(obj, new_shape_id: str = None):
    """Replace a placed voxel's shape in-place, preserving position, rotation, and scale."""
    if obj is None or not obj.get("vb_voxel"):
        return False

    cur_shape = obj.get("vb_shape", "CUBE")
    if new_shape_id is None:
        idx = shapes.SHAPE_ORDER.index(cur_shape) if cur_shape in shapes.SHAPE_ORDER else 0
        new_shape_id = shapes.SHAPE_ORDER[(idx + 1) % len(shapes.SHAPE_ORDER)]

    size = float(obj.get("vb_grid_size", STATE.grid_size))
    bm = shapes.build_shape_bmesh(new_shape_id, size)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    obj["vb_shape"] = new_shape_id

    STATE.trigger_pulse(obj.matrix_world.translation.copy(), color=(0.25, 0.95, 1.0))
    STATE.show_toast(f"Cycled -> {shapes.SHAPE_META[new_shape_id]['label']}")
    return True


def _all_voxels():
    col = bpy.data.collections.get(BLOCK_COLLECTION)
    if not col:
        return []
    return [o for o in col.objects if o.get("vb_voxel")]


def _voxels_touch(a, b) -> bool:
    sa = float(a.get("vb_grid_size", STATE.grid_size))
    sb = float(b.get("vb_grid_size", STATE.grid_size))
    tol = min(sa, sb) * 0.15
    d = a.matrix_world.translation - b.matrix_world.translation
    reach = (sa + sb) * 0.5 + tol
    diffs = sorted([abs(d.x), abs(d.y), abs(d.z)])
    return diffs[0] < tol and diffs[1] < tol and diffs[2] <= reach


def select_by_marquee(context, p0, p1, additive: bool = False):
    """Select all voxels whose 3D center projects inside the 2D screen rectangle [p0, p1]."""
    _a, region, rv3d = get_active_view3d_region(context)
    if not region or not rv3d:
        return
    x0, x1 = min(p0[0], p1[0]), max(p0[0], p1[0])
    y0, y1 = min(p0[1], p1[1]), max(p0[1], p1[1])
    if not additive:
        STATE.selected_names.clear()
    added = 0
    for o in _all_voxels():
        proj = view3d_utils.location_3d_to_region_2d(region, rv3d, o.matrix_world.translation)
        if proj is not None and x0 <= proj.x <= x1 and y0 <= proj.y <= y1:
            if o.name not in STATE.selected_names:
                STATE.selected_names.append(o.name)
                added += 1
    STATE.show_toast(f"Box selected {len(STATE.selected_names)} block(s)")


def select_coplanar_plane(seed_obj, normal: Vector, additive: bool = False):
    """Flood-fill select all connected blocks lying on the same plane as seed_obj (perpendicular to normal)."""
    if seed_obj is None or not seed_obj.get("vb_voxel"):
        return
    n = normal.normalized()
    ax = max(range(3), key=lambda i: abs(n[i]))
    plane_val = seed_obj.matrix_world.translation[ax]
    all_v = _all_voxels()
    # Pre-filter to blocks on the same plane
    on_plane = [o for o in all_v if abs(o.matrix_world.translation[ax] - plane_val) < 0.08]

    visited = {seed_obj}
    queue = [seed_obj]
    while queue:
        cur = queue.pop(0)
        for cand in on_plane:
            if cand not in visited and _voxels_touch(cur, cand):
                visited.add(cand)
                queue.append(cand)

    if not additive:
        STATE.selected_names.clear()
    for o in visited:
        if o.name not in STATE.selected_names:
            STATE.selected_names.append(o.name)
    STATE.push_pull_normal = n
    STATE.show_toast(f"Plane selected {len(visited)} block(s)")


def select_connected_island(seed_obj, additive: bool = False):
    """
    OBJECT Selection: Fast O(N) spatial-hash BFS that selects everything attached
    to `seed_obj` (even across 500+ blocks in <2ms!).
    """
    if seed_obj is None or not seed_obj.get("vb_voxel"):
        return
    all_v = _all_voxels()
    # Spatial hash bucket by rounded cell coordinate for O(1) neighbor lookups
    bucket_size = max(0.25, float(seed_obj.get("vb_grid_size", STATE.grid_size)))
    buckets = {}
    for o in all_v:
        p = o.matrix_world.translation
        key = (int(math.floor(p.x / bucket_size)), int(math.floor(p.y / bucket_size)), int(math.floor(p.z / bucket_size)))
        buckets.setdefault(key, []).append(o)

    visited = {seed_obj}
    queue = [seed_obj]
    while queue:
        cur = queue.pop()
        cp = cur.matrix_world.translation
        bx, by, bz = int(math.floor(cp.x / bucket_size)), int(math.floor(cp.y / bucket_size)), int(math.floor(cp.z / bucket_size))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for cand in buckets.get((bx + dx, by + dy, bz + dz), ()):
                        if cand not in visited and _voxels_touch(cur, cand):
                            visited.add(cand)
                            queue.append(cand)

    if not additive:
        STATE.selected_names.clear()
    for o in visited:
        if o.name not in STATE.selected_names:
            STATE.selected_names.append(o.name)
    STATE.show_toast(f"Object selected {len(visited)} attached block(s)")


def select_row_or_loop(seed_obj, normal: Vector, additive: bool = False):
    """
    Smart Row / N-Row Loop selection:
    - If 2+ blocks are already selected in a row, extends that N-wide band along the perpendicular/active axis!
    - Otherwise selects the full contiguous row passing through seed_obj along the active axis.
    """
    if seed_obj is None or not seed_obj.get("vb_voxel"):
        return
    all_v = _all_voxels()
    existing = get_selected_voxels()

    # Determine walk axis (use push_pull_normal if perpendicular to clicked face, else dominant horizontal)
    n = STATE.push_pull_normal.normalized()
    walk_ax = max(range(3), key=lambda i: abs(n[i]))

    # If user already selected a multi-block seed (e.g. 3 in a row), extend EVERY block in that seed along walk_ax!
    seeds = existing if (len(existing) >= 2 and seed_obj in existing) else [seed_obj]
    selected_set = set(seeds)

    for s in seeds:
        sp = s.matrix_world.translation
        # All blocks aligned on the other 2 axes
        other_axes = [i for i in range(3) if i != walk_ax]
        collinear = [
            o for o in all_v
            if abs(o.matrix_world.translation[other_axes[0]] - sp[other_axes[0]]) < 0.08
            and abs(o.matrix_world.translation[other_axes[1]] - sp[other_axes[1]]) < 0.08
        ]
        # BFS along the contiguous line
        vis = {s}
        q = [s]
        while q:
            cur = q.pop(0)
            for cand in collinear:
                if cand not in vis and _voxels_touch(cur, cand):
                    vis.add(cand)
                    q.append(cand)
        selected_set.update(vis)

    if not additive:
        STATE.selected_names.clear()
    for o in selected_set:
        if o.name not in STATE.selected_names:
            STATE.selected_names.append(o.name)
    ax_lbl = ("X", "Y", "Z")[walk_ax]
    STATE.show_toast(f"Row/Loop ({ax_lbl}) selected {len(selected_set)} block(s)")


def select_all_toggle():
    all_v = _all_voxels()
    if len(STATE.selected_names) == len(all_v) and len(all_v) > 0:
        STATE.selected_names.clear()
        STATE.show_toast("Selection cleared")
    else:
        STATE.selected_names = [o.name for o in all_v]
        STATE.show_toast(f"Selected all {len(STATE.selected_names)} block(s)")


def get_move_gizmo_axes():
    """Return (centroid, axis_len, {'X': (p0, p1), 'Y': (p0, p1), 'Z': (p0, p1)}) for selected blocks."""
    objs = get_selected_voxels()
    if not objs:
        return None
    centroid = sum((o.matrix_world.translation for o in objs), Vector((0, 0, 0))) / len(objs)
    alen = max(STATE.grid_size * 1.4, 0.25)
    axes = {
        "X": (centroid, centroid + Vector((alen, 0.0, 0.0))),
        "Y": (centroid, centroid + Vector((0.0, alen, 0.0))),
        "Z": (centroid, centroid + Vector((0.0, 0.0, alen))),
    }
    return centroid, alen, axes


def pick_move_gizmo_axis_2d(context, mx: float, my: float, radius_px: float = 12.0):
    """Return 'X', 'Y', or 'Z' if mouse (mx, my) is over one of the 3D Move Gizmo arrows."""
    info = get_move_gizmo_axes()
    if not info:
        return None
    _area, reg, rv3d = get_active_view3d_region(context)
    if not reg or not rv3d:
        return None
    _c, _alen, axes = info
    mvec = Vector((mx, my))
    best_ax, best_d = None, radius_px
    for ax, (p0, p1) in axes.items():
        s0 = view3d_utils.location_3d_to_region_2d(reg, rv3d, p0)
        s1 = view3d_utils.location_3d_to_region_2d(reg, rv3d, p1)
        if s0 is None or s1 is None:
            continue
        seg = s1 - s0
        slen2 = seg.length_squared
        if slen2 < 9.0:
            continue
        t = max(0.15, min(1.0, (mvec - s0).dot(seg) / slen2))
        d = (mvec - (s0 + seg * t)).length
        if d < best_d:
            best_d = d
            best_ax = ax
    return best_ax


def drag_move_gizmo(context, axis: str, start_mx: float, start_my: float, start_positions: dict, centroid: Vector, mx: float, my: float, fine: bool = False):
    """Move all selected blocks along `axis` snapped to grid_size (or sub_grid_size when fine=True)."""
    _area, reg, rv3d = get_active_view3d_region(context)
    ax_vec = {"X": Vector((1, 0, 0)), "Y": Vector((0, 1, 0)), "Z": Vector((0, 0, 1))}[axis]
    step = STATE.sub_grid_size if fine else STATE.grid_size

    p0 = view3d_utils.location_3d_to_region_2d(reg, rv3d, centroid) if (reg and rv3d) else None
    p1 = view3d_utils.location_3d_to_region_2d(reg, rv3d, centroid + ax_vec * step) if (reg and rv3d) else None
    if p0 is not None and p1 is not None and (p1 - p0).length > 2.0:
        dir2d = (p1 - p0).normalized()
        px_per_step = max(8.0, (p1 - p0).length)
        proj = (mx - start_mx) * dir2d.x + (my - start_my) * dir2d.y
        steps = round(proj / px_per_step)
    else:
        steps = round(((mx - start_mx) + (my - start_my)) / 24.0)

    offset = ax_vec * (steps * step)
    for name, orig_pos in start_positions.items():
        obj = bpy.data.objects.get(name)
        if obj is not None:
            obj.location = orig_pos + offset
    STATE.show_toast(f"Move {axis}: {steps * step:+.3g}m")


def toggle_select_block(obj, normal: Vector, additive: bool = True):
    if obj is None or not obj.get("vb_voxel"):
        return
    if not additive:
        STATE.selected_names.clear()
    if obj.name in STATE.selected_names:
        STATE.selected_names.remove(obj.name)
    else:
        STATE.selected_names.append(obj.name)
    if normal is not None and normal.length > 0.1:
        STATE.push_pull_normal = normal.normalized()


def get_selected_voxels():
    """Return list of valid Blender objects currently in STATE.selected_names."""
    objs = []
    for n in STATE.selected_names:
        o = bpy.data.objects.get(n)
        if o is not None and o.get("vb_voxel"):
            objs.append(o)
    return objs


def get_selected_cluster_data():
    """
    Capture the multi-selected blocks as relative offsets around their first block's anchor:
    Returns list of (rel_offset_vec, shape_id, size, rot_mat).
    """
    objs = get_selected_voxels()
    if not objs:
        return []
    anchor = objs[0].matrix_world.translation.copy()
    cluster = []
    for o in objs:
        rel = o.matrix_world.translation - anchor
        sh = o.get("vb_shape", "CUBE")
        sz = float(o.get("vb_grid_size", STATE.grid_size))
        rmat = o.matrix_world.to_3x3().normalized().to_4x4()
        cluster.append((rel, sh, sz, rmat))
    return cluster


def cycle_push_pull_axis(axis: str):
    """Set or flip STATE.push_pull_normal along X, Y, or Z."""
    idx = {"X": 0, "Y": 1, "Z": 2}[axis]
    cur = STATE.push_pull_normal
    if abs(cur[idx]) > 0.5:
        # Flip sign on same axis
        new_n = Vector((0.0, 0.0, 0.0))
        new_n[idx] = -1.0 if cur[idx] > 0 else 1.0
    else:
        new_n = Vector((0.0, 0.0, 0.0))
        new_n[idx] = 1.0
    STATE.push_pull_normal = new_n
    sign = "+" if new_n[idx] > 0 else "-"
    STATE.show_toast(f"Extrude Axis: {sign}{axis}" + (" (BOTH)" if STATE.extrude_both_sides else ""))


def get_extrude_ghost_cells():
    """
    Build live ghost preview list [(pos, shape_id, size, rot_mat, is_sub), ...]
    for the active interactive grab-drag extrusion.
    """
    objs = get_selected_voxels()
    if not objs or STATE.extrude_drag_steps == 0:
        return []

    n = STATE.push_pull_normal.normalized()
    steps = STATE.extrude_drag_steps
    ghosts = []

    if steps > 0:
        dirs = [n, -n] if STATE.extrude_both_sides else [n]
        for d in dirs:
            for k in range(1, steps + 1):
                for src in objs:
                    sh = src.get("vb_shape", "CUBE")
                    sz = float(src.get("vb_grid_size", STATE.grid_size))
                    rmat = src.matrix_world.to_3x3().normalized().to_4x4()
                    pos = src.matrix_world.translation + d * (sz * k)
                    ghosts.append((pos, sh, sz, rmat, False))
    else:
        # Negative drag -> crimson subtract preview on selected layer
        for src in objs:
            sh = src.get("vb_shape", "CUBE")
            sz = float(src.get("vb_grid_size", STATE.grid_size))
            rmat = src.matrix_world.to_3x3().normalized().to_4x4()
            ghosts.append((src.matrix_world.translation.copy(), sh, sz, rmat, True))

    return ghosts


def commit_drag_extrude():
    """Commit the interactive grab-drag extrusion (or subtraction) in one clean step."""
    steps = STATE.extrude_drag_steps
    STATE.extrude_dragging = False
    STATE.extrude_drag_steps = 0

    if steps == 0:
        return

    if steps > 0:
        objs = get_selected_voxels()
        if not objs:
            return
        n = STATE.push_pull_normal.normalized()
        col = _get_or_create_collection(BLOCK_COLLECTION)
        dirs = [n, -n] if STATE.extrude_both_sides else [n]
        created = 0
        last_layer = []
        for d in dirs:
            for k in range(1, steps + 1):
                layer = []
                for src in objs:
                    sh = src.get("vb_shape", "CUBE")
                    sz = float(src.get("vb_grid_size", STATE.grid_size))
                    rmat = src.matrix_world.to_3x3().normalized().to_4x4()
                    new_pos = src.matrix_world.translation + d * (sz * k)
                    new_obj = _create_voxel_object(sh, sz, new_pos, rmat, col, is_cutter=False)
                    layer.append(new_obj.name)
                    created += 1
                if k == steps:
                    last_layer.extend(layer)
        STATE.selected_names = last_layer
        mode_lbl = "both sides" if STATE.extrude_both_sides else f"+{steps} layer(s)"
        STATE.show_toast(f"Extruded {created} blocks ({mode_lbl})")
        push_undo("VoxelBash Drag Extrude")
    else:
        for _ in range(abs(steps)):
            if not STATE.selected_names:
                break
            push_pull_selection(-1)
        push_undo("VoxelBash Drag Subtract")


def push_pull_selection(direction: int):
    """
    direction = +1 -> Extrude selected voxels by +1 grid step (both sides if STATE.extrude_both_sides).
    direction = -1 -> Subtract/delete selected voxels and step selection inward.
    """
    valid_objs = get_selected_voxels()
    if not valid_objs:
        STATE.show_toast("Shift+Click blocks first to Push/Pull")
        return

    n = STATE.push_pull_normal.normalized()
    step = STATE.grid_size

    if direction > 0:
        col = _get_or_create_collection(BLOCK_COLLECTION)
        dirs = [n, -n] if STATE.extrude_both_sides else [n]
        new_sel = []
        for d in dirs:
            for src in valid_objs:
                shape_id = src.get("vb_shape", "CUBE")
                size = float(src.get("vb_grid_size", step))
                rot_mat = src.matrix_world.to_3x3().normalized().to_4x4()
                new_pos = src.matrix_world.translation + d * size
                new_obj = _create_voxel_object(shape_id, size, new_pos, rot_mat, col, is_cutter=False)
                new_sel.append(new_obj.name)
        STATE.selected_names = new_sel
        STATE.push_pull_count += 1
        side_txt = " (BOTH)" if STATE.extrude_both_sides else ""
        STATE.show_toast(f"Extruded +{len(new_sel)} blocks{side_txt}")
    else:
        block_col = _get_or_create_collection(BLOCK_COLLECTION)
        next_targets = []
        for src in valid_objs:
            size = float(src.get("vb_grid_size", step))
            behind_pos = src.matrix_world.translation - n * size
            for cand in block_col.objects:
                if cand.get("vb_voxel") and cand not in valid_objs:
                    if (cand.matrix_world.translation - behind_pos).length < size * 0.35:
                        next_targets.append(cand.name)
                        break
        for src in valid_objs:
            erase_block(src)
        STATE.selected_names = next_targets
        STATE.push_pull_count -= 1
        STATE.show_toast(f"Subtracted {len(valid_objs)} blocks")


def _slope_rotation_for_vertical_ramp(dx: int, dy: int, dz: int) -> Matrix:
    """
    SLOPE_1X1 & SLOPE_CYL default orientation: high at +Y, low at -Y (ascending toward +Y).
    Rotate cleanly around Z so the ramp ascends along the dominant horizontal axis.
    """
    # Direction of ascent in XY
    ux = dx if dz > 0 else -dx
    uy = dy if dz > 0 else -dy
    if abs(uy) >= abs(ux):
        yaw = 0.0 if uy >= 0 else math.pi
    else:
        yaw = -math.pi * 0.5 if ux > 0 else math.pi * 0.5
    return Euler((0.0, 0.0, yaw), "XYZ").to_matrix().to_4x4()


def _slope_rotation_for_horizontal_diag(sx: int, sy: int) -> Matrix:
    """
    Orient a SLOPE_1X1 vertically (standing on edge) so its 45-deg face runs cleanly
    along a flat XY diagonal with step sign (sx, sy) in {-1, +1}^2.
    """
    # Rotate SLOPE_1X1 around Y by 90 deg so the slope lies in the XY plane, then yaw per quadrant
    base = Euler((0.0, math.pi * 0.5, 0.0), "XYZ").to_matrix().to_4x4()
    if sx > 0 and sy > 0:
        yaw = 0.0
    elif sx < 0 and sy > 0:
        yaw = math.pi * 0.5
    elif sx < 0 and sy < 0:
        yaw = math.pi
    else:
        yaw = -math.pi * 0.5
    return Euler((0.0, 0.0, yaw), "XYZ").to_matrix().to_4x4() @ base


def compute_line_cells(start: Vector, end: Vector, size: float, auto_slope: bool):
    """
    Build a consistent list of (pos, shape_id, rot_matrix) along the grid line from start -> end.
    - If blocks are multi-selected, stamps the ENTIRE selected cluster along the line!
    - Otherwise uses single shape with consistent Auto-Slope on vertical & horizontal 45-deg diagonals.
    """
    dx = round((end.x - start.x) / size)
    dy = round((end.y - start.y) / size)
    dz = round((end.z - start.z) / size)
    steps = max(abs(dx), abs(dy), abs(dz))

    base_rot = STATE.get_rotation_matrix()

    # Multi-select cluster sweep in LINE mode!
    cluster = get_selected_cluster_data()
    if cluster:
        cells = []
        seen_anchor = set()
        seen_world = set()
        count = max(1, steps + 1)
        for i in range(count):
            t = 0.0 if steps == 0 else (i / steps)
            akey = (round(dx * t), round(dy * t), round(dz * t))
            if akey in seen_anchor:
                continue
            seen_anchor.add(akey)
            anchor_pos = start + Vector((akey[0] * size, akey[1] * size, akey[2] * size))
            for rel, sh, _sz, rmat in cluster:
                wpos = anchor_pos + (base_rot @ rel)
                wkey = (round(wpos.x, 3), round(wpos.y, 3), round(wpos.z, 3))
                if wkey in seen_world:
                    continue
                seen_world.add(wkey)
                cells.append((wpos, sh, base_rot @ rmat))
        return cells

    if steps == 0:
        return [(start.copy(), STATE.shape_id, base_rot)]

    is_cyl = STATE.shape_id in ("CYLINDER", "SLOPE_CYL")
    slope_shape = "SLOPE_CYL" if is_cyl else "SLOPE_1X1"

    is_vert_diag = (dz != 0) and (dx != 0 or dy != 0)
    is_horiz_diag = (dz == 0) and (dx != 0 and dy != 0)

    if auto_slope and is_vert_diag:
        ramp_rot = _slope_rotation_for_vertical_ramp(dx, dy, dz)
        cells = []
        seen = set()
        for i in range(steps + 1):
            t = i / steps
            key = (round(dx * t), round(dy * t), round(dz * t))
            if key in seen:
                continue
            seen.add(key)
            pos = start + Vector((key[0] * size, key[1] * size, key[2] * size))
            cells.append((pos, slope_shape, ramp_rot))
        return cells

    if auto_slope and is_horiz_diag:
        sx = 1 if dx > 0 else -1
        sy = 1 if dy > 0 else -1
        diag_rot = _slope_rotation_for_horizontal_diag(sx, sy)
        cells = []
        seen = set()
        for i in range(steps + 1):
            t = i / steps
            key = (round(dx * t), round(dy * t), 0)
            if key in seen:
                continue
            seen.add(key)
            pos = start + Vector((key[0] * size, key[1] * size, 0.0))
            cells.append((pos, slope_shape, diag_rot))
        return cells

    # Pure orthogonal line (or auto_slope OFF)
    cells = []
    seen = set()
    for i in range(steps + 1):
        t = i / steps
        key = (round(dx * t), round(dy * t), round(dz * t))
        if key in seen:
            continue
        seen.add(key)
        pos = start + Vector((key[0] * size, key[1] * size, key[2] * size))
        cells.append((pos, STATE.shape_id, base_rot))
    return cells


def commit_line():
    if not STATE.line_preview_cells:
        return
    placed = place_blocks_batch(STATE.line_preview_cells, STATE.grid_size)
    STATE.line_start = None
    STATE.line_end = None
    STATE.line_preview_cells.clear()
    STATE.show_toast(f"Line placed ({placed} blocks)")


def _point_in_poly_2d(px: float, py: float, poly) -> bool:
    """Ray-casting point-in-polygon test for 2D vertex list [(x, y), ...]."""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) + 1e-9) + xi):
            inside = not inside
        j = i
    return inside


def _rasterize_segment_2d(x0: float, y0: float, x1: float, y1: float, out_set: set):
    steps = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) * 2.5)))
    for i in range(steps + 1):
        t = i / steps
        out_set.add((round(x0 + (x1 - x0) * t), round(y0 + (y1 - y0) * t)))


def _rasterize_polygon_cells(poly, r_bound: int, filled: bool):
    """Rasterize a 2D polygon in grid-cell coordinates into a set of (gx, gy)."""
    cells = set()
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        _rasterize_segment_2d(x0, y0, x1, y1, cells)
    if filled:
        for gx in range(-r_bound, r_bound + 1):
            for gy in range(-r_bound, r_bound + 1):
                if _point_in_poly_2d(float(gx), float(gy), poly):
                    cells.add((gx, gy))
    return cells


def _build_poly_verts(r: float, sides: int):
    verts = []
    for i in range(sides):
        a = 2.0 * math.pi * i / sides + math.pi * 0.5
        verts.append((math.cos(a) * r, math.sin(a) * r))
    return verts


def _build_star_verts(r: float, points: int):
    verts = []
    r_in = r * 0.44
    total = points * 2
    for i in range(total):
        a = 2.0 * math.pi * i / total + math.pi * 0.5
        rad = r if (i % 2 == 0) else r_in
        verts.append((math.cos(a) * rad, math.sin(a) * rad))
    return verts


def _build_cog_cells(r_cells: int, teeth: int, filled: bool):
    """Build a crisp mechanical cogwheel with `teeth` protruding teeth around the perimeter."""
    r = float(max(2, r_cells))
    r_root = r * 0.76
    r_bore = r * 0.30 if not filled else 0.0
    cells = set()
    tooth_angle = 2.0 * math.pi / max(4, teeth)

    for gx in range(-r_cells - 1, r_cells + 2):
        for gy in range(-r_cells - 1, r_cells + 2):
            d = math.hypot(gx, gy)
            if d > r + 0.45:
                continue
            ang = math.atan2(gy, gx)
            if ang < 0:
                ang += 2.0 * math.pi
            phase = (ang % tooth_angle) / tooth_angle  # [0..1)
            in_tooth = (phase < 0.48)
            r_lim = (r + 0.35) if in_tooth else (r_root + 0.25)

            if d <= r_lim:
                if filled:
                    cells.add((gx, gy))
                else:
                    # Outline cog: outer toothed rim + optional inner bore ring
                    on_rim = d >= max(0.0, r_root - 0.95)
                    on_bore = (r_bore >= 1.0) and (abs(d - r_bore) <= 0.65)
                    if on_rim or on_bore:
                        cells.add((gx, gy))
    return cells


def _build_cross_cells(r_cells: int, arm_half: int, filled: bool):
    """Build a crisp symmetrical + cross of radius r_cells and arm half-width arm_half."""
    w = min(max(0, arm_half), max(0, r_cells - 1))
    cells = set()
    for gx in range(-r_cells, r_cells + 1):
        for gy in range(-r_cells, r_cells + 1):
            in_h = abs(gy) <= w and abs(gx) <= r_cells
            in_v = abs(gx) <= w and abs(gy) <= r_cells
            if not (in_h or in_v):
                continue
            if filled:
                cells.add((gx, gy))
            else:
                # Keep perimeter cells only
                edge = (
                    (in_h and (abs(gy) == w or abs(gx) == r_cells))
                    or (in_v and (abs(gx) == w or abs(gy) == r_cells))
                )
                # Exclude inner crossing lines inside the center square
                if abs(gx) < w and abs(gy) < w:
                    edge = False
                if edge:
                    cells.add((gx, gy))
    return cells


def _build_spiral_cells(r_cells: int, swirl_turns: float, filled: bool):
    """Build an Archimedean spiral (swirl) with `swirl_turns` revolutions."""
    r = float(max(1, r_cells))
    turns = max(0.5, swirl_turns)
    max_ang = 2.0 * math.pi * turns
    samples = max(60, int(r * turns * 28))
    cells = set()
    for i in range(samples + 1):
        t = i / samples
        ang = t * max_ang
        rad = r * t
        gx = round(math.cos(ang) * rad)
        gy = round(math.sin(ang) * rad)
        cells.add((gx, gy))
        if filled:
            # Thicker 2-block swirl ribbon in SOLID mode
            cells.add((gx + 1, gy))
            cells.add((gx, gy + 1))
    return cells


def compute_box_cells(start: Vector, end: Vector, size: float, filled: bool, wall: int = None):
    """
    Build a 2D rectangle or 3D box of grid cells from start -> end.
    - filled=False (HOLLOW): hollow walls with configurable `wall` thickness (1, 2, 3... blocks!).
    - filled=True  (SOLID):  solid filled volume.
    """
    dx = round((end.x - start.x) / size)
    dy = round((end.y - start.y) / size)
    dz = round((end.z - start.z) / size)

    x0, x1 = (0, dx) if dx >= 0 else (dx, 0)
    y0, y1 = (0, dy) if dy >= 0 else (dy, 0)
    z0, z1 = (0, dz) if dz >= 0 else (dz, 0)

    if (x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1) > 4096:
        return []

    w = max(1, int(STATE.shape_wall if wall is None else wall))
    base_rot = STATE.get_rotation_matrix()
    cells = []
    for gx in range(x0, x1 + 1):
        for gy in range(y0, y1 + 1):
            for gz in range(z0, z1 + 1):
                if not filled:
                    on_x = (gx - x0 < w) or (x1 - gx < w)
                    on_y = (gy - y0 < w) or (y1 - gy < w)
                    on_z = (gz - z0 < w) or (z1 - gz < w)
                    if z0 == z1:
                        if not (on_x or on_y):
                            continue
                    else:
                        if not (on_x or on_y or on_z):
                            continue
                pos = start + Vector((gx * size, gy * size, gz * size))
                cells.append((pos, STATE.shape_id, base_rot))
    return cells


def place_blocks_batch(cells, size: float, cut_mode: bool = None):
    """
    High-speed O(N) batch block placer for BOX, SHAPE, and LINE commits!
    Uses a spatial hash for duplicate avoidance and builds each shape template once.
    10x-50x faster than placing blocks one-by-one.
    """
    cut_mode = STATE.cut_mode if cut_mode is None else cut_mode
    if cut_mode:
        placed = 0
        for pos, sh, rmat in cells:
            if place_block(pos, shape_id=sh, size=size, rot_mat=rmat, cut_mode=True) is not None:
                placed += 1
        return placed

    col = _get_or_create_collection(BLOCK_COLLECTION)
    mat = _get_default_material()

    # Build O(1) lookup of existing block centers at same cell to skip duplicates instantly
    existing_keys = set()
    for o in col.objects:
        if o.get("vb_voxel"):
            p = o.matrix_world.translation
            existing_keys.add((round(p.x, 3), round(p.y, 3), round(p.z, 3)))

    # Pre-build template mesh data per shape_id once for this batch
    template_meshes = {}
    def _get_template_mesh(sh_id: str, rmat: Matrix):
        refl = rmat.determinant() < 0.0
        key = (sh_id, round(size, 5), refl)
        if key not in template_meshes:
            bm = shapes.build_shape_bmesh(sh_id, size)
            if refl:
                import bmesh as _bm
                _bm.ops.transform(bm, matrix=rmat, verts=bm.verts)
                _bm.ops.recalc_face_normals(bm, faces=bm.faces)
            m = bpy.data.meshes.new(f"VB_Batch_{sh_id}")
            bm.to_mesh(m)
            bm.free()
            m.materials.append(mat)
            template_meshes[key] = m
        return template_meshes[key], refl

    mirror_on = (STATE.mirror_x or STATE.mirror_y or STATE.mirror_z)
    placed = 0
    for pos, sh, rmat in cells:
        xforms = get_mirror_transforms(pos, rmat) if mirror_on else [(pos, rmat, False)]
        for mpos, mrot, _rf in xforms:
            pkey = (round(mpos.x, 3), round(mpos.y, 3), round(mpos.z, 3))
            if pkey in existing_keys:
                continue
            existing_keys.add(pkey)
            tmpl, is_refl = _get_template_mesh(sh, mrot)
            mesh_copy = tmpl.copy()
            obj = bpy.data.objects.new(f"VB_Block_{sh}", mesh_copy)
            obj.matrix_world = Matrix.Translation(mpos) @ (Matrix.Identity(4) if is_refl else mrot)
            obj["vb_voxel"] = True
            obj["vb_shape"] = sh
            obj["vb_grid_size"] = float(size)
            obj["vb_color_idx"] = STATE.color_index
            col.objects.link(obj)
            placed += 1

    # Clean up temporary template meshes
    for tm in template_meshes.values():
        if tm.users == 0:
            bpy.data.meshes.remove(tm)
    return placed


def compute_shape_preview(origin: Vector, edge_pos: Vector, size: float):
    """Unified preview builder for all 7 parametric Shape tools."""
    STATE.shape_end = edge_pos.copy()
    stype = STATE.shape_type
    filled = STATE.shape_filled
    base_rot = STATE.get_rotation_matrix()
    STATE.circle_smooth_cyl_radius = 0.0

    if stype == "BOX":
        STATE.shape_preview_cells = compute_box_cells(origin, edge_pos, size, filled)
        return

    rx = round((edge_pos.x - origin.x) / size)
    ry = round((edge_pos.y - origin.y) / size)
    r_cells = max(0, min(28, int(round(math.hypot(rx, ry)))))
    STATE.shape_radius_cells = r_cells

    if stype == "CIRCLE":
        if STATE.shape_id in ("CYLINDER", "SLOPE_CYL") and r_cells >= 1:
            STATE.circle_smooth_cyl_radius = (r_cells + 0.5) * size
            STATE.shape_preview_cells = []
            return
        if r_cells == 0:
            STATE.shape_preview_cells = [(origin.copy(), STATE.shape_id, base_rot)]
            return
        r_outer = r_cells + 0.45
        r_inner = max(0.0, r_cells - 0.55)
        cells = []
        for gx in range(-r_cells, r_cells + 1):
            for gy in range(-r_cells, r_cells + 1):
                d = math.hypot(gx, gy)
                if (d <= r_outer) if filled else (r_inner <= d <= r_outer):
                    cells.append((origin + Vector((gx * size, gy * size, 0.0)), STATE.shape_id, base_rot))
        STATE.shape_preview_cells = cells
        return

    if r_cells == 0:
        STATE.shape_preview_cells = [(origin.copy(), STATE.shape_id, base_rot)]
        return

    if stype == "POLY":
        verts = _build_poly_verts(float(r_cells), max(3, STATE.shape_teeth))
        coords_2d = _rasterize_polygon_cells(verts, r_cells + 1, filled)
    elif stype == "STAR":
        verts = _build_star_verts(float(r_cells), max(3, STATE.shape_teeth))
        coords_2d = _rasterize_polygon_cells(verts, r_cells + 1, filled)
    elif stype == "CROSS":
        coords_2d = _build_cross_cells(r_cells, STATE.shape_arm, filled)
    elif stype == "COG":
        coords_2d = _build_cog_cells(r_cells, max(4, STATE.shape_teeth), filled)
    elif stype == "SPIRAL":
        coords_2d = _build_spiral_cells(r_cells, STATE.shape_swirl, filled)
    else:
        coords_2d = {(0, 0)}

    STATE.shape_preview_cells = [
        (origin + Vector((gx * size, gy * size, 0.0)), STATE.shape_id, base_rot)
        for (gx, gy) in coords_2d
    ]


def commit_shape():
    """Commit the active parametric Shape tool preview (BOX, CIRCLE, POLY, STAR, CROSS, COG, SPIRAL)."""
    if STATE.shape_origin is None:
        return

    size = STATE.grid_size
    if STATE.shape_type == "CIRCLE" and STATE.circle_smooth_cyl_radius > 0.0:
        import bmesh
        rad = STATE.circle_smooth_cyl_radius
        # Slightly blocky faceted sci-fi cylinder resolution (12-16 sides) to match voxel vibe!
        segs = 12 if STATE.shape_radius_cells <= 2 else 16
        bm = bmesh.new()
        if STATE.shape_id == "SLOPE_CYL":
            h = size * 0.5
            bot_v, top_v = [], []
            for i in range(segs):
                a = 2.0 * math.pi * i / segs
                x, y = math.cos(a) * rad, math.sin(a) * rad
                bot_v.append(bm.verts.new((x, y, -h)))
                t = (y + rad) / (2.0 * rad)
                top_v.append(bm.verts.new((x, y, -h + size * (0.02 + 0.98 * t))))
            bm.faces.new(list(reversed(bot_v)))
            bm.faces.new(top_v)
            for i in range(segs):
                j = (i + 1) % segs
                bm.faces.new((bot_v[i], bot_v[j], top_v[j], top_v[i]))
        elif not STATE.shape_filled and rad > size * 0.4:
            # Hollow pipe/tube with wall thickness = 2 subgrid steps down (e.g., 0.25m on 1m grid!)
            h = size * 0.5
            wall_thick = max(size / float(STATE.grid_divisor ** 2), size * 0.12)
            r_in = max(size * 0.12, rad - wall_thick)
            ob, ot, ib, it = [], [], [], []
            for i in range(segs):
                a = 2.0 * math.pi * i / segs
                ca, sa = math.cos(a), math.sin(a)
                ob.append(bm.verts.new((ca * rad, sa * rad, -h)))
                ot.append(bm.verts.new((ca * rad, sa * rad,  h)))
                ib.append(bm.verts.new((ca * r_in, sa * r_in, -h)))
                it.append(bm.verts.new((ca * r_in, sa * r_in,  h)))
            for i in range(segs):
                j = (i + 1) % segs
                bm.faces.new((ob[i], ob[j], ot[j], ot[i]))
                bm.faces.new((ib[j], ib[i], it[i], it[j]))
                bm.faces.new((ot[i], ot[j], it[j], it[i]))
                bm.faces.new((ob[j], ob[i], ib[i], ib[j]))
        else:
            bmesh.ops.create_cone(
                bm, cap_ends=True, cap_tris=False, segments=segs,
                radius1=rad, radius2=rad, depth=size,
            )
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        mesh = bpy.data.meshes.new("VB_SmoothCyl_Mesh")
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()

        col = _get_or_create_collection(CUTTER_COLLECTION if STATE.cut_mode else BLOCK_COLLECTION, hide_viewport=STATE.cut_mode)
        obj = bpy.data.objects.new(f"VB_Cyl_R{STATE.shape_radius_cells}", mesh)
        obj.matrix_world = Matrix.Translation(STATE.shape_origin) @ STATE.get_rotation_matrix()
        col.objects.link(obj)

        if STATE.cut_mode:
            obj["vb_cutter"] = True
            obj.display_type = "WIRE"
            obj.hide_viewport = True
            obj.hide_render = True
            block_col = _get_or_create_collection(BLOCK_COLLECTION)
            affected = 0
            for target in list(block_col.objects):
                if target.get("vb_voxel") and _aabb_overlap(obj, target):
                    mod = target.modifiers.new(name=f"VB_Cut_{obj.name}", type="BOOLEAN")
                    mod.operation = "DIFFERENCE"
                    mod.solver = "EXACT"
                    mod.object = obj
                    affected += 1
            STATE.show_toast(f"Cylinder carved {affected} block(s)")
        else:
            obj["vb_voxel"] = True
            obj["vb_shape"] = STATE.shape_id
            obj["vb_grid_size"] = float(size)
            obj.data.materials.append(_get_default_material())
            STATE.trigger_pulse(STATE.shape_origin, color=(0.20, 0.90, 1.0))
            kind = "Hollow Tube" if (not STATE.shape_filled and STATE.shape_id == "CYLINDER" and rad > size) else "Smooth Cylinder"
            STATE.show_toast(f"{kind} placed (R={rad:.2f}m)")
    else:
        placed = place_blocks_batch(STATE.shape_preview_cells, size)
        style = "Solid" if STATE.shape_filled else f"Hollow(w={STATE.shape_wall})" if STATE.shape_type == "BOX" else "Outline"
        STATE.show_toast(f"{style} {STATE.shape_type} placed ({placed} blocks)")

    STATE.shape_origin = None
    STATE.shape_end = None
    STATE.shape_radius_cells = 0
    STATE.circle_smooth_cyl_radius = 0.0
    STATE.shape_preview_cells.clear()


def export_godot_glb(context):
    """Export all VoxelBash blocks cleanly to a Godot-ready .glb file."""
    block_col = bpy.data.collections.get(BLOCK_COLLECTION)
    if not block_col or len(block_col.objects) == 0:
        STATE.show_toast("Nothing to export — place some blocks first!")
        return None

    export_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "exports")
    os.makedirs(export_dir, exist_ok=True)
    filepath = os.path.join(export_dir, "voxelbash_model.glb")

    prev_sel = list(context.selected_objects)
    prev_act = context.view_layer.objects.active

    bpy.ops.object.select_all(action="DESELECT")
    for obj in block_col.objects:
        if obj.get("vb_voxel"):
            obj.select_set(True)
    context.view_layer.objects.active = block_col.objects[0]

    bpy.ops.export_scene.gltf(
        filepath=filepath,
        export_format="GLB",
        use_selection=True,
        export_apply=True,
    )

    bpy.ops.object.select_all(action="DESELECT")
    for o in prev_sel:
        if o.name in bpy.data.objects:
            o.select_set(True)
    context.view_layer.objects.active = prev_act

    STATE.show_toast("Exported -> exports/voxelbash_model.glb")
    return filepath


def apply_clean_viewport_ui(context, enable_clean: bool, toggle_fullscreen: bool = True):
    """Switch between full-screen clean VoxelBash Studio and original Blender UI."""
    area, _region, _rv3d = get_active_view3d_region(context)
    if not area:
        return

    space = area.spaces.active
    if enable_clean:
        space.overlay.show_floor = False
        space.overlay.show_axis_x = False
        space.overlay.show_axis_y = False
        space.overlay.show_cursor = False
        space.overlay.show_object_origins = False
        space.show_gizmo = False
        space.show_region_toolbar = False
        space.show_region_ui = False
        space.show_region_header = False
        space.shading.type = "SOLID"
        space.shading.light = "STUDIO"
        space.shading.color_type = "MATERIAL"
        space.shading.show_cavity = True
        space.shading.background_type = "VIEWPORT"
        space.shading.background_color = (0.045, 0.055, 0.075)
        STATE.clean_ui_active = True
    else:
        space.overlay.show_floor = True
        space.overlay.show_axis_x = True
        space.overlay.show_axis_y = True
        space.overlay.show_cursor = True
        space.show_gizmo = True
        space.show_region_toolbar = True
        space.show_region_ui = True
        space.show_region_header = True
        space.shading.background_type = "THEME"
        STATE.clean_ui_active = False

    # Maximize / un-maximize 3D viewport via timer so it NEVER destroys context.screen
    # synchronously inside a running modal operator (which crashes Blender 4.5 in wm_operator_reports).
    if toggle_fullscreen:
        def _deferred_fullscreen():
            try:
                wm = bpy.context.window_manager
                if not wm or not wm.windows:
                    return None
                win = wm.windows[0]
                is_full = win.screen.show_fullscreen
                if (enable_clean and not is_full) or (not enable_clean and is_full):
                    v3d = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None)
                    if v3d is not None:
                        with bpy.context.temp_override(window=win, area=v3d):
                            bpy.ops.screen.screen_full_area(use_hide_panels=True)
            except Exception as exc:
                print("[VoxelBash] Fullscreen toggle warning:", exc)
            return None
        bpy.app.timers.register(_deferred_fullscreen, first_interval=0.02)


class VOXELBASH_OT_ToggleBlenderUI(bpy.types.Operator):
    bl_idname = "voxelbash.toggle_blender_ui"
    bl_label = "Toggle VoxelBash / Blender UI"

    def execute(self, context):
        apply_clean_viewport_ui(context, not STATE.clean_ui_active)
        return {"FINISHED"}
