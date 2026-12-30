"""
Isolated Read-Only Runner for Paladin 3 Procedural Generators.
Runs on C:\\Python314\\python.exe (with numpy + trimesh) and writes strictly
to the --out path inside voxelbash/generated/. NEVER modifies K:\\projects\\Palidin 3.

Usage:
  python run_paladin_gen.py --kind mech --seed 7 --out C:\\...\\mech_s7.obj
  python run_paladin_gen.py --kind suit --seed 3 --out C:\\...\\suit_s3.obj
  python run_paladin_gen.py --kind rifle --seed 5 --out C:\\...\\rifle_s5.obj
  python run_paladin_gen.py --kind missile_pod --seed 2 --out C:\\...\\pod_s2.obj
"""

from __future__ import annotations

import argparse
import os
import random
import sys
from pathlib import Path

P3_ROOT = Path(r"K:\projects\Palidin 3")


def gen_mech(seed: int, out_obj: Path):
    parts_dir = P3_ROOT / "parts"
    sys.path.insert(0, str(parts_dir))
    sys.path.insert(0, str(P3_ROOT / "importer"))
    os.chdir(str(parts_dir))
    import random_assembly as ra
    rng = random.Random(seed)
    m = ra.random_mech(rng, seed)
    W = ra.world(m)
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    stem = str(out_obj.with_suffix(""))
    ra.write(m, W, stem)
    print(f"[Paladin3] Generated Mech ({m.cls} {m.tmpl}, {len(m.parts)} parts) -> {out_obj}")


def gen_suit(seed: int, out_obj: Path):
    import importlib.util
    pa_dir = P3_ROOT / "power-armor"
    sys.path.insert(0, str(pa_dir))
    sys.path.insert(1, str(P3_ROOT / "parts"))
    os.chdir(str(pa_dir))
    import numpy as np
    spec_mod = importlib.util.spec_from_file_location("pa_random_assembly", str(pa_dir / "random_assembly.py"))
    pa_ra = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(pa_ra)
    from pakit.assembly import Assembly
    from mechkit.io import obj_object_lines

    rng = np.random.default_rng(9000 + seed)
    kind, spec = pa_ra.pick(rng, seed)
    asm = Assembly(f"suit_s{seed}", spec)
    lines, voff = ["mtllib ../mech_parts.mtl"], 0
    for n in asm.order:
        p = asm.parts[n]
        lines += obj_object_lines(n, p.verts, p.faces, p.mats, voff)
        voff += len(p.verts)
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    out_obj.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[Paladin3] Generated Power-Armor Suit ({kind}, {len(asm.order)} parts) -> {out_obj}")


def gen_tank(seed: int, out_obj: Path, sub: str = ""):
    veh_dir = P3_ROOT / "vehicles"
    sys.path.insert(0, str(veh_dir))
    os.chdir(str(veh_dir))
    from vkit import fleet, export as EX

    all_entries = list(fleet.FLEET)
    if sub:
        matched = [e for e in all_entries if sub.lower() in str(e[0]).lower()]
        pool = matched or all_entries
    else:
        armor = [e for e in all_entries if any(k in str(e[0]).lower() for k in ("mbt", "tank", "apc", "ifv", "spg", "spaa", "atgm", "rocket", "armored"))]
        pool = armor or all_entries
    vid, fn, cfg = pool[seed % len(pool)]
    kw = dict(cfg)
    kw["seed"] = int(seed) + int(cfg.get("seed", 0))
    v = fn(vid, **kw)
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    EX.write_obj(str(out_obj), v)
    print(f"[Paladin3] Generated Vehicle/Tank ({vid}, seed={kw['seed']}) -> {out_obj}")


def gen_handheld(kind: str, seed: int, out_obj: Path, cls_pref: str = "", maker_pref: str = ""):
    import importlib.util
    hh_dir = P3_ROOT / "handheld"
    sys.path.insert(0, str(hh_dir))
    sys.path.insert(1, str(P3_ROOT / "parts"))
    os.chdir(str(hh_dir))
    spec_mod = importlib.util.spec_from_file_location("hh_generate", str(hh_dir / "generate.py"))
    hh_gen = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(hh_gen)
    from hkit import families as FM
    from mechkit.io import obj_object_lines

    kind_map = {
        "pistol": ["pistol"],
        "revolver": ["revolver"],
        "smg": ["smg"],
        "carbine": ["carbine"],
        "rifle": ["battle_rifle", "carbine"],
        "battle_rifle": ["battle_rifle"],
        "dmr": ["dmr"],
        "lmg": ["lmg"],
        "shotgun": ["shotgun"],
        "launcher": ["at_launcher", "gl", "manpads"],
        "at_launcher": ["at_launcher"],
        "blade": ["blade", "axe", "sledge"],
        "shield": ["shield"],
    }
    pool = [t for t in kind_map.get(kind, [kind]) if t in FM.TYPES]
    if not pool:
        pool = list(FM.TYPES.keys())
    rng = random.Random(seed)
    typ = rng.choice(pool)
    t_info = FM.TYPES[typ]
    valid_classes = list(t_info.get("cal", {}).keys()) or list(getattr(FM, "CLASSES", ["small", "medium", "giant"]))
    cls = cls_pref if cls_pref in valid_classes else rng.choice(valid_classes)
    valid_makers = list(FM.MAKER_SHORT.keys())
    maker = maker_pref if maker_pref in valid_makers else rng.choice(valid_makers)
    b, _info = hh_gen.build(typ, cls, maker, seed)
    lines, voff = ["mtllib ../handheld.mtl"], 0
    for n, mesh in b.nodes.items():
        V, F, M = mesh.arrays()
        if not len(F):
            continue
        lines += obj_object_lines(n, V, F, M, voff)
        voff += len(V)
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    out_obj.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[Paladin3] Generated Handheld ({b.name}, {cls}, {maker}, {voff} verts) -> {out_obj}")


def gen_missile(kind: str, seed: int, out_obj: Path, cls_pref: str = "", maker_pref: str = ""):
    import importlib.util
    ms_dir = P3_ROOT / "missiles"
    sys.path.insert(0, str(ms_dir))
    sys.path.insert(1, str(P3_ROOT / "parts"))
    os.chdir(str(ms_dir))
    spec_mod = importlib.util.spec_from_file_location("ms_generate", str(ms_dir / "generate.py"))
    ms_gen = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(ms_gen)
    from missilekit.kit import CLASSES, MAKERS
    from missilekit.launchers import FAMILIES
    from missilekit.munitions import catalogue, codes_for
    from mechkit.io import obj_text

    fam_map = {
        "missile_pod": "rocket_pod",
        "rocket_pod": "rocket_pod",
        "box_launcher": "box_launcher",
        "atgm": "atgm_tube",
        "atgm_tube": "atgm_tube",
        "vls": "vls_cells",
        "vls_cells": "vls_cells",
        "mortar": "mortar_rack",
        "mortar_rack": "mortar_rack",
        "lrm": "canister_lrm",
        "canister_lrm": "canister_lrm",
    }
    family = fam_map.get(kind, "rocket_pod")
    if family not in FAMILIES:
        family = "rocket_pod"
    rng = random.Random(seed)
    cls = cls_pref if cls_pref in CLASSES else rng.choice(CLASSES)
    maker = maker_pref if maker_pref in MAKERS else rng.choice(MAKERS)
    cat = catalogue()
    codes = codes_for(family)
    mun_id = f"{rng.choice(codes)}_{cls}"
    mun = cat[mun_id]
    b, _exits = ms_gen.build_launcher(family, cls, maker, seed, mun)
    V, F, M = b.m.arrays()
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    out_obj.write_text(obj_text(f"{family}_{cls}_s{seed}", V, F, M), encoding="utf-8")
    print(f"[Paladin3] Generated Missile Launcher ({family} {cls} {maker}, {len(F)} tris) -> {out_obj}")


def gen_munition(kind: str, seed: int, out_obj: Path, cls_pref: str = ""):
    ms_dir = P3_ROOT / "missiles"
    sys.path.insert(0, str(ms_dir))
    sys.path.insert(1, str(P3_ROOT / "parts"))
    os.chdir(str(ms_dir))
    from missilekit.munitions import catalogue, munition_mesh
    from mechkit.io import obj_text

    cat = catalogue()
    cls_map = {"small": "small", "medium": "mid", "mid": "mid", "giant": "giant"}
    want_cls = cls_map.get(cls_pref, "")
    keys = [k for k in sorted(cat.keys()) if (not want_cls or k.endswith("_" + want_cls))]
    if kind == "artillery_shell":
        sub = [k for k in keys if any(t in k for t in ("kettle", "mortar", "shell", "ash"))]
        keys = sub or keys
    elif kind == "atgm_round":
        sub = [k for k in keys if any(t in k for t in ("lance", "spear", "dart", "atgm", "kite"))]
        keys = sub or keys
    elif kind == "micro_rocket":
        sub = [k for k in keys if any(t in k for t in ("hail", "ember", "spark"))]
        keys = sub or keys
    rng = random.Random(seed)
    mid = rng.choice(keys)
    s = cat[mid]
    V, F, M = munition_mesh(s).arrays()
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    out_obj.write_text(
        obj_text(f"{mid}_s{seed}", V, F, M, header=(f"{mid} {s.get('name', '')}",), mtllib="../missiles.mtl"),
        encoding="utf-8",
    )
    print(f"[Paladin3] Generated Ballistic Munition ({mid}, {len(F)} tris) -> {out_obj}")


def gen_voidlancer_ship(kind: str, seed: int, out_obj: Path):
    vl_fleet = Path(r"K:\projects\voidlancer\fleet")
    sys.path.insert(0, str(vl_fleet))
    os.chdir(str(vl_fleet))
    from kitbash import ship as vl_ship

    class_map = {
        "interceptor": "INTERCEPTOR",
        "fighter": "FIGHTER",
        "gunship": "GUNSHIP",
        "corvette": "CORVETTE",
        "frigate": "FRIGATE",
        "destroyer": "DESTROYER",
        "cruiser": "CRUISER",
        "dreadnought": "DREADNOUGHT",
    }
    if kind == "space_station":
        hull = vl_ship.generate_station(seed)
        lbl = "station"
    else:
        scls = class_map.get(kind, "FIGHTER")
        hull = vl_ship.generate(seed, ship_class=scls)
        lbl = scls
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    out_obj.write_text(hull.mesh.obj_text(), encoding="utf-8")
    print(f"[VoidLancer] Generated {lbl} (seed={seed}, {hull.mesh.tri_count()} tris) -> {out_obj}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True)
    ap.add_argument("--sub", default="")
    ap.add_argument("--cls", default="")
    ap.add_argument("--maker", default="")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out_obj = Path(a.out)

    if a.kind == "mech":
        gen_mech(a.seed, out_obj)
    elif a.kind == "suit":
        gen_suit(a.seed, out_obj)
    elif a.kind == "tank":
        gen_tank(a.seed, out_obj, sub=a.sub)
    elif a.kind in ("pistol", "revolver", "smg", "carbine", "rifle", "battle_rifle", "dmr", "lmg", "shotgun", "launcher", "at_launcher", "blade", "shield"):
        gen_handheld(a.kind, a.seed, out_obj, cls_pref=a.cls, maker_pref=a.maker)
    elif a.kind in ("missile_pod", "rocket_pod", "box_launcher", "atgm", "atgm_tube", "vls", "vls_cells", "mortar", "mortar_rack", "lrm", "canister_lrm"):
        gen_missile(a.kind, a.seed, out_obj, cls_pref=a.cls, maker_pref=a.maker)
    elif a.kind in ("ballistic_missile", "atgm_round", "artillery_shell", "micro_rocket"):
        gen_munition(a.kind, a.seed, out_obj, cls_pref=a.cls)
    elif a.kind in ("interceptor", "fighter", "gunship", "corvette", "frigate", "destroyer", "cruiser", "dreadnought", "space_station"):
        gen_voidlancer_ship(a.kind, a.seed, out_obj)
    else:
        raise SystemExit(f"Unknown generator kind: {a.kind}")


if __name__ == "__main__":
    main()
