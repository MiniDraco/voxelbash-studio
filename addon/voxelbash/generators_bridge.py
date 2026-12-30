"""
Isolated Generators Bridge for VoxelBash Kitbash Studio.

1. Eight instant, self-contained in-Blender procedural Nature & Building/Structure
   generators (zero external dependencies, bottom-center Z=0 snapped):
     - Pine Tree, Canopy Tree, Shrub/Bush, Rock/Boulder, Bio-Planter,
       Modular Building, Watchtower, Cargo Container
2. Read-only external CLI bridges to your local generator repos (outputting strictly
   into `voxelbash/generated/` so original repos on K:\projects are NEVER modified):
     - FoliageForge (trees & grass)
     - Paladin 3 (handheld weapons, heavy weapons, missiles, mechs, power armor, vehicles)
     - Studio2 (procedural building plans)
     - VoidLancer (ship hulls)
"""

from __future__ import annotations

import math
import random
import subprocess
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

from . import machine_kitbash as mkb

GENERATED_OUT = Path(__file__).resolve().parents[2] / "generated"
GENERATED_OUT.mkdir(parents=True, exist_ok=True)


def _mat(name: str, rgba: tuple[float, float, float, float], metallic: float = 0.05, roughness: float = 0.72):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Metallic"].default_value = metallic
            bsdf.inputs["Roughness"].default_value = roughness
    return m


def _add_cone(bm, r1, r2, depth, segs=10, loc=(0, 0, 0), rot_xyz=(0, 0, 0)):
    res = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r1, radius2=r2, depth=depth)
    rot = Euler(rot_xyz, "XYZ").to_matrix().to_4x4()
    bmesh.ops.transform(bm, matrix=Matrix.Translation(loc) @ rot, verts=res["verts"])
    return res["verts"]


def _add_ico(bm, radius, subdiv=2, scale_xyz=(1, 1, 1), loc=(0, 0, 0), jitter=0.0, rng=None):
    res = bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=radius)
    verts = res["verts"]
    mat = Matrix.Translation(loc) @ Matrix.Diagonal((scale_xyz[0], scale_xyz[1], scale_xyz[2], 1.0))
    bmesh.ops.transform(bm, matrix=mat, verts=verts)
    if jitter > 0.0 and rng is not None:
        for v in verts:
            v.co.x += rng.uniform(-jitter, jitter) * radius
            v.co.y += rng.uniform(-jitter, jitter) * radius
            v.co.z += rng.uniform(-jitter, jitter) * radius
    return verts


def gen_pine_tree(rng: random.Random, scale: float = 1.0, **kw):
    bm = bmesh.new()
    s = scale
    trunk_h = s * rng.uniform(0.38, 0.52)
    _add_cone(bm, s * 0.08, s * 0.04, trunk_h, segs=8, loc=(0, 0, trunk_h * 0.5))
    tiers = rng.randint(4, 6)
    for i in range(tiers):
        t = i / max(1, tiers - 1)
        r = s * (0.42 * (1.0 - t * 0.68)) * rng.uniform(0.92, 1.08)
        h = s * (0.36 * (1.0 - t * 0.35))
        z = trunk_h * 0.75 + i * (s * 0.22)
        _add_cone(bm, r, r * 0.08, h, segs=rng.choice([7, 8, 9]), loc=(0, 0, z), rot_xyz=(0, 0, rng.uniform(0, 1.0)))
    kw.setdefault("material", _mat("MKB_Foliage_Pine", (0.14, 0.30, 0.16, 1.0), 0.0, 0.82))
    return mkb._new_mesh_obj(f"NAT_PineTree_{rng.randint(100,999)}", bm, tags=["kitbash", "nature", "tree"], **kw)


def gen_canopy_tree(rng: random.Random, scale: float = 1.0, **kw):
    bm = bmesh.new()
    s = scale
    trunk_h = s * rng.uniform(0.55, 0.75)
    _add_cone(bm, s * 0.10, s * 0.055, trunk_h, segs=8, loc=(0, 0, trunk_h * 0.5))
    # 3-5 organic crown puffs
    puffs = rng.randint(3, 5)
    _add_ico(bm, s * 0.36, subdiv=2, scale_xyz=(1.1, 1.0, 0.78), loc=(0, 0, trunk_h + s * 0.22), jitter=0.14, rng=rng)
    for i in range(puffs):
        ang = (2.0 * math.pi * i) / puffs + rng.uniform(-0.3, 0.3)
        rad = s * rng.uniform(0.20, 0.28)
        dist = s * rng.uniform(0.18, 0.28)
        _add_ico(bm, rad, subdiv=2, scale_xyz=(1.0, 1.0, 0.82), loc=(math.cos(ang) * dist, math.sin(ang) * dist, trunk_h + s * rng.uniform(0.12, 0.30)), jitter=0.12, rng=rng)
    kw.setdefault("material", _mat("MKB_Foliage_Oak", (0.19, 0.38, 0.17, 1.0), 0.0, 0.80))
    return mkb._new_mesh_obj(f"NAT_CanopyTree_{rng.randint(100,999)}", bm, tags=["kitbash", "nature", "tree"], **kw)


def gen_shrub(rng: random.Random, scale: float = 0.6, **kw):
    bm = bmesh.new()
    s = scale
    clusters = rng.randint(4, 6)
    for i in range(clusters):
        ang = (2.0 * math.pi * i) / clusters
        dist = s * rng.uniform(0.05, 0.24)
        _add_ico(bm, s * rng.uniform(0.22, 0.34), subdiv=2, scale_xyz=(1.15, 1.0, 0.72), loc=(math.cos(ang) * dist, math.sin(ang) * dist, s * 0.20), jitter=0.18, rng=rng)
    kw.setdefault("material", _mat("MKB_Foliage_Shrub", (0.18, 0.34, 0.15, 1.0), 0.0, 0.84))
    return mkb._new_mesh_obj(f"NAT_Shrub_{rng.randint(100,999)}", bm, tags=["kitbash", "nature", "bush"], **kw)


def gen_boulder(rng: random.Random, scale: float = 0.7, **kw):
    bm = bmesh.new()
    s = scale
    _add_ico(bm, s * 0.48, subdiv=2, scale_xyz=(rng.uniform(0.9, 1.4), rng.uniform(0.8, 1.2), rng.uniform(0.55, 0.95)), loc=(0, 0, s * 0.32), jitter=0.22, rng=rng)
    kw.setdefault("material", _mat("MKB_Rock_Slate", (0.30, 0.31, 0.33, 1.0), 0.04, 0.88))
    return mkb._new_mesh_obj(f"NAT_Boulder_{rng.randint(100,999)}", bm, tags=["kitbash", "nature", "rock"], **kw)


def gen_bio_planter(rng: random.Random, scale: float = 0.6, **kw):
    bm = bmesh.new()
    s = scale
    mkb._add_box(bm, s * 1.2, s * 0.7, s * 0.32, loc=(0, 0, s * 0.16), bevel=s * 0.03)
    for sx in (-s * 0.32, 0.0, s * 0.32):
        _add_ico(bm, s * 0.20, subdiv=2, scale_xyz=(1.0, 1.0, 0.8), loc=(sx, 0, s * 0.40), jitter=0.16, rng=rng)
    kw.setdefault("material", _mat("MKB_BioPlanter", (0.24, 0.42, 0.24, 1.0), 0.15, 0.60))
    return mkb._new_mesh_obj(f"NAT_BioPlanter_{rng.randint(100,999)}", bm, tags=["kitbash", "nature", "planter"], **kw)


def gen_modular_building(rng: random.Random, scale: float = 1.2, **kw):
    bm = bmesh.new()
    s = scale
    floors = rng.randint(2, 4)
    w = s * rng.uniform(0.85, 1.25)
    d = s * rng.uniform(0.75, 1.15)
    fh = s * 0.36
    # Base plinth
    mkb._add_box(bm, w * 1.06, d * 1.06, s * 0.12, loc=(0, 0, s * 0.06), bevel=s * 0.015)
    # Stacked stories with recessed window bands
    for fl in range(floors):
        z0 = s * 0.12 + fl * fh
        mkb._add_box(bm, w, d, fh * 0.82, loc=(0, 0, z0 + fh * 0.41), bevel=s * 0.012)
        mkb._add_box(bm, w * 1.04, d * 1.04, fh * 0.18, loc=(0, 0, z0 + fh * 0.91), bevel=s * 0.008)
    # Rooftop HVAC + parapet
    top_z = s * 0.12 + floors * fh
    mkb._add_box(bm, w * 0.36, d * 0.32, s * 0.18, loc=(w * 0.18, -d * 0.15, top_z + s * 0.09), bevel=s * 0.015)
    mkb._add_cyl(bm, s * 0.03, s * 0.45, segs=8, loc=(-w * 0.28, d * 0.22, top_z + s * 0.22))
    kw.setdefault("material", _mat("MKB_Building_Concrete", (0.44, 0.46, 0.49, 1.0), 0.22, 0.62))
    return mkb._new_mesh_obj(f"BLD_Modular_{floors}F_{rng.randint(100,999)}", bm, tags=["kitbash", "building"], **kw)


def gen_watchtower(rng: random.Random, scale: float = 1.2, **kw):
    bm = bmesh.new()
    s = scale
    h = s * rng.uniform(1.1, 1.5)
    # 4 corner legs
    for sx in (-s * 0.26, s * 0.26):
        for sy in (-s * 0.26, s * 0.26):
            mkb._add_box(bm, s * 0.09, s * 0.09, h * 0.72, loc=(sx, sy, h * 0.36), bevel=s * 0.01)
    # Mid platform + top cab
    mkb._add_box(bm, s * 0.68, s * 0.68, s * 0.08, loc=(0, 0, h * 0.42), bevel=s * 0.01)
    mkb._add_box(bm, s * 0.78, s * 0.78, s * 0.38, loc=(0, 0, h * 0.78), bevel=s * 0.02)
    mkb._add_box(bm, s * 0.88, s * 0.88, s * 0.08, loc=(0, 0, h * 0.99), bevel=s * 0.015)
    kw.setdefault("material", _mat("MKB_Building_Steel", (0.38, 0.42, 0.46, 1.0), 0.55, 0.45))
    return mkb._new_mesh_obj(f"BLD_Watchtower_{rng.randint(100,999)}", bm, tags=["kitbash", "building", "tower"], **kw)


def gen_cargo_container(rng: random.Random, scale: float = 1.0, **kw):
    bm = bmesh.new()
    s = scale
    w, d, h = s * 1.45, s * 0.68, s * 0.68
    mkb._add_box(bm, w, d, h, loc=(0, 0, h * 0.5), bevel=s * 0.02)
    # Corrugated side ribs
    ribs = 7
    for i in range(ribs):
        rx = -w * 0.42 + (i / (ribs - 1)) * (w * 0.84)
        mkb._add_box(bm, s * 0.055, d * 1.04, h * 0.82, loc=(rx, 0, h * 0.5))
    # Corner castings
    for sx in (-w * 0.48, w * 0.48):
        for sy in (-d * 0.48, d * 0.48):
            mkb._add_box(bm, s * 0.10, s * 0.10, h * 1.03, loc=(sx, sy, h * 0.5))
    kw.setdefault("material", _mat("MKB_Cargo_Amber", (0.58, 0.40, 0.22, 1.0), 0.35, 0.52))
    return mkb._new_mesh_obj(f"BLD_Container_{rng.randint(100,999)}", bm, tags=["kitbash", "building", "cargo"], **kw)


NATURE_BUILD_GENERATORS = [
    ("pine_tree", "Pine Tree", gen_pine_tree),
    ("canopy_tree", "Canopy Tree", gen_canopy_tree),
    ("shrub", "Shrub / Bush", gen_shrub),
    ("boulder", "Rock / Boulder", gen_boulder),
    ("bio_planter", "Bio-Planter", gen_bio_planter),
    ("modular_bldg", "Modular Building", gen_modular_building),
    ("watchtower", "Watchtower", gen_watchtower),
    ("cargo_box", "Cargo Container", gen_cargo_container),
]


GENTROPOLIS_ROOT = Path(r"K:\projects\gentropolis")
FOLIAGEFORGE_ROOT = Path(r"K:\projects\foliageforge")
PALADIN_RUNNER = Path(__file__).resolve().parents[2] / "tools" / "run_paladin_gen.py"

FOLIAGEFORGE_SPECIES = {
    "ff_oak": ("wp-quercus-robur", "oak"),
    "ff_spruce": ("wp-picea-abies", "spruce"),
    "ff_pine": ("wp-pinus-sylvestris", "pine"),
    "ff_birch": ("wp-betula-pendula", "birch"),
}


def generate_foliageforge_tree(kind: str, seed: int = 1) -> Path | None:
    """Generate a botanical tree via K:\\projects\\foliageforge read-only into voxelbash/generated/foliageforge/."""
    if not FOLIAGEFORGE_ROOT.exists():
        return None
    preset_id, kw = FOLIAGEFORGE_SPECIES.get(kind, ("wp-quercus-robur", "oak"))
    out_dir = GENERATED_OUT / "foliageforge"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_stem = out_dir / f"{kind}_s{seed}"
    out_glb = out_stem.with_suffix(".glb")
    if out_glb.exists() and out_glb.stat().st_size > 1024:
        return out_glb
    py = _find_external_python()
    cmd = [py, "-m", "foliageforge", "grow", preset_id, "--out", str(out_stem), "--seed", str(int(seed)), "--leaf-budget", "4000"]
    try:
        subprocess.run(cmd, cwd=str(FOLIAGEFORGE_ROOT), capture_output=True, text=True, timeout=60)
    except Exception:
        pass
    if out_glb.exists() and out_glb.stat().st_size > 1024:
        return out_glb
    # Graceful fallback to pre-baked FoliageForge GLBs in K:\projects\foliageforge\out\
    prebaked = FOLIAGEFORGE_ROOT / "out"
    if prebaked.is_dir():
        matches = sorted(p for p in prebaked.glob("*.glb") if kw in p.stem.lower())
        pool = matches or sorted(prebaked.glob("*.glb"))
        if pool:
            return pool[int(seed) % len(pool)]
    return None

GENTROPOLIS_ARCHETYPES = [
    ("ranch_house", "Ranch House"),
    ("lshape_house", "L-Shape House"),
    ("bigbox", "Big-Box / HW"),
    ("grocery", "Grocery Store"),
    ("stripmall", "Strip Mall"),
    ("warehouse", "Warehouse"),
    ("office", "2-Story Office"),
]

PALADIN_LIVE_GENERATORS = [
    ("mech", "Full Mech"),
    ("suit", "Power Armor"),
    ("tank", "Tank / Armor"),
    ("pistol", "Handgun"),
    ("rifle", "Rifle"),
    ("launcher", "Bazooka"),
    ("missile_pod", "Missile Pod"),
    ("mortar", "Mortar Rack"),
]


def _find_external_python() -> str:
    """Return Python 3.14/3.13/3.12 with numpy+trimesh+3.12 f-strings (for Gentropolis & Paladin 3)."""
    import shutil
    candidates = [
        r"C:\Python314\python.exe",
        r"C:\Users\gamma\AppData\Local\Programs\Python\Python313\python.exe",
        r"C:\Users\gamma\AppData\Local\Programs\Python\Python312\python.exe",
        shutil.which("python") or "",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return sys.executable


def generate_gentropolis_building(kind: str, seed: int = 1, detail: int = 0) -> Path | None:
    """Invoke K:\\projects\\gentropolis\\geo\\building.py read-only, outputting strictly to voxelbash/generated/gentropolis/."""
    script = GENTROPOLIS_ROOT / "geo" / "building.py"
    if not script.exists():
        return None
    out_dir = GENERATED_OUT / "gentropolis"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_obj = out_dir / f"{kind}_s{seed}.obj"
    if out_obj.exists() and out_obj.stat().st_size > 1024:
        return out_obj
    py = _find_external_python()
    cmd = [
        py, str(script),
        "--kind", kind,
        "--seed", str(int(seed)),
        "--detail", str(int(detail)),
        "--out", str(out_obj),
    ]
    res = subprocess.run(cmd, cwd=str(GENTROPOLIS_ROOT / "geo"), capture_output=True, text=True, timeout=120)
    if out_obj.exists() and out_obj.stat().st_size > 1024:
        return out_obj
    print(f"[Gentropolis] Build failed ({res.returncode}): {res.stderr[-300:]}")
    return None


def generate_paladin_asset(kind: str, seed: int = 1, sub: str = "", cls: str = "", maker: str = "") -> Path | None:
    """Invoke Paladin 3 live procedural generator read-only, outputting strictly to voxelbash/generated/paladin3/."""
    if not PALADIN_RUNNER.exists():
        return None
    out_dir = GENERATED_OUT / "paladin3"
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = "_".join(x for x in (kind, sub, cls, maker, f"s{seed}") if x)
    out_obj = out_dir / f"p3_{tag}.obj"
    if out_obj.exists() and out_obj.stat().st_size > 512:
        return out_obj
    py = _find_external_python()
    cmd = [py, str(PALADIN_RUNNER), "--kind", kind, "--seed", str(int(seed)), "--out", str(out_obj)]
    if sub:
        cmd += ["--sub", sub]
    if cls:
        cmd += ["--cls", cls]
    if maker:
        cmd += ["--maker", maker]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if out_obj.exists() and out_obj.stat().st_size > 512:
        return out_obj
    print(f"[Paladin3] Build failed ({res.returncode}): {res.stderr[-300:]}")
    return None


# Read-only external generator catalog (runs into voxelbash/generated/, NEVER modifies K:\projects!)
EXTERNAL_GENERATORS = [
    ("gentropolis_bldg", "Gentropolis · Random Building", r"K:\projects\gentropolis\out", "buildings"),
    ("foliage_oak", "FoliageForge · Oak Tree", r"K:\projects\foliageforge", "foliage"),
    ("foliage_spruce", "FoliageForge · Spruce Tree", r"K:\projects\foliageforge", "foliage"),
    ("p3_handheld", "Paladin 3 · Handheld Gun", r"K:\projects\Palidin 3\handheld", "weapons"),
    ("p3_weapon", "Paladin 3 · Heavy Weapon", r"K:\projects\Palidin 3\weapons", "weapons"),
    ("p3_missile", "Paladin 3 · Missile Pod", r"K:\projects\Palidin 3\missiles", "weapons"),
    ("p3_mech", "Paladin 3 · Mech Part", r"K:\projects\Palidin 3\parts", "mechs"),
    ("p3_vehicle", "Paladin 3 · Vehicle", r"K:\projects\Palidin 3\vehicles", "vehicles"),
    ("vl_ship", "VoidLancer · Ship Hull", r"K:\projects\voidlancer\fleet", "ships"),
]


def spawn_external_mesh(context, mesh_path: Path, name: str, target_size_m: float,
                        location: Vector, collection=None, apply_mat: bool = False) -> bpy.types.Object | None:
    """Import either .glb or .obj cleanly WITHOUT touching source files, normalize to target_size_m, ground at Z=0."""
    if not mesh_path.exists():
        return None
    ext = mesh_path.suffix.lower()
    if ext == ".glb":
        return mkb._spawn_bashkit_glb(
            context, mesh_path, name, target_size_m, location,
            apply_mat=apply_mat, mark_asset=True, collection=collection,
        )
    if ext != ".obj":
        return None

    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=str(mesh_path))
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

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    pts = [v.co for v in obj.data.vertices]
    if pts:
        min_x, max_x = min(p.x for p in pts), max(p.x for p in pts)
        min_y, max_y = min(p.y for p in pts), max(p.y for p in pts)
        min_z, max_z = min(p.z for p in pts), max(p.z for p in pts)
        peak = max(max_x - min_x, max_y - min_y, max_z - min_z, 1e-6)
        sf = target_size_m / peak
        cx, cy = (min_x + max_x) * 0.5, (min_y + max_y) * 0.5
        for v in obj.data.vertices:
            v.co.x = (v.co.x - cx) * sf
            v.co.y = (v.co.y - cy) * sf
            v.co.z = (v.co.z - min_z) * sf
        obj.data.update()

    obj.location = location.copy()
    if apply_mat:
        obj.data.materials.clear()
        obj.data.materials.append(mkb._get_or_create_kitbash_mat())
    obj.asset_mark()
    return obj
