"""
Weapon-to-Hull Binder & Working Godot 4 Unit Exporter for VoxelBash Studio.

Workflow:
  1. Generate or select a Tank / Mech / Vehicle / Voxel Hull.
  2. Generate or select a Weapon System (Missile Pod, ATGM, Mortar, Rifle, etc.).
  3. Click `Bind Weapon` -> cleanly mounts & parents the weapon onto the hull's top/turret
     hardpoint (with a named `Muzzle_<N>` empty at the barrel front) and tags editable
     fire-type / turret-rotation metadata.
  4. Click `Export Godot Unit` -> outputs a drop-in Godot 4 package into
     `voxelbash/exports/godot_units/<unit_name>/`:
       - `<unit_name>.glb`            (Hull + mounted WeaponMount_* + Muzzle_* hierarchy)
       - `<unit_name>.tscn`           (Ready-to-instance Godot 4 scene with script attached)
       - `<unit_name>_controller.gd`  (Editable @export turret rotation & 5 fire types)
       - `unit_manifest.json`         (Machine-readable spec for Godot / Mistral)
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import bpy
from mathutils import Vector

VOXELBASH_ROOT = Path(__file__).resolve().parents[2]
GODOT_UNITS_DIR = VOXELBASH_ROOT / "exports" / "godot_units"

FIRE_TYPES = ("BALLISTIC", "HOMING_MISSILE", "BEAM", "BURST_SALVO", "MORTAR_ARC")


def _safe_name(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", raw).strip("_")
    return s or "GodotUnit"


def _world_bounds(obj) -> tuple[Vector, Vector]:
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _guess_fire_type(weapon_name: str) -> str:
    n = weapon_name.lower()
    if any(k in n for k in ("atgm", "homing", "vls", "lrm")):
        return "HOMING_MISSILE"
    if any(k in n for k in ("missile", "rocket", "pod", "box_launcher")):
        return "BURST_SALVO"
    if "mortar" in n:
        return "MORTAR_ARC"
    if "laser" in n or "beam" in n:
        return "BEAM"
    return "BALLISTIC"


def bind_weapon_to_hull(context, hull_obj, weapon_obj, fire_type: str | None = None) -> dict:
    """Mount and parent weapon_obj onto hull_obj's top/turret hardpoint with a Muzzle empty."""
    if hull_obj is None or weapon_obj is None or hull_obj == weapon_obj:
        raise ValueError("Need two distinct mesh objects (hull and weapon).")

    context.view_layer.update()
    h_lo, h_hi = _world_bounds(hull_obj)
    w_lo, w_hi = _world_bounds(weapon_obj)
    h_center = (h_lo + h_hi) * 0.5
    h_size = h_hi - h_lo

    # Count existing bound weapons on this hull so multiple mounts offset cleanly
    existing = [c for c in hull_obj.children if c.get("vb_role") == "weapon_mount"]
    mount_idx = len(existing) + 1
    side_offset = 0.0
    if mount_idx > 1:
        sgn = 1.0 if (mount_idx % 2 == 0) else -1.0
        side_offset = sgn * max(0.18, h_size.x * 0.24) * ((mount_idx) // 2)

    # Create a clean turret pivot Empty right on top of the hull so Godot rotates cleanly around it!
    pivot = bpy.data.objects.new(f"WeaponMount_{mount_idx:02d}", None)
    pivot.empty_display_type = "ARROWS"
    pivot.empty_display_size = max(0.15, h_size.z * 0.25)
    for col in hull_obj.users_collection:
        col.objects.link(pivot)
        break
    else:
        context.scene.collection.objects.link(pivot)

    pivot.location = Vector((h_center.x + side_offset, h_center.y, h_hi.z + 0.02))
    pivot.parent = hull_obj
    pivot.matrix_parent_inverse = hull_obj.matrix_world.inverted()

    # Place weapon cleanly on the pivot (base resting at pivot Z=0)
    w_center = (w_lo + w_hi) * 0.5
    w_size = w_hi - w_lo
    weapon_obj.location = Vector((
        pivot.location.x + (weapon_obj.location.x - w_center.x),
        pivot.location.y + (weapon_obj.location.y - w_center.y),
        pivot.location.z + (weapon_obj.location.z - w_lo.z),
    ))
    context.view_layer.update()
    weapon_obj.parent = pivot
    weapon_obj.matrix_parent_inverse = pivot.matrix_world.inverted()

    # Add a Muzzle empty at the forward tip of the weapon (+Y in Blender -> -Z in Godot)
    muzzle = bpy.data.objects.new(f"Muzzle_{mount_idx:02d}", None)
    muzzle.empty_display_type = "PLAIN_AXES"
    muzzle.empty_display_size = max(0.08, w_size.length * 0.12)
    for col in pivot.users_collection:
        col.objects.link(muzzle)
        break
    muzzle.location = Vector((pivot.location.x, pivot.location.y + max(0.25, w_size.y * 0.55), pivot.location.z + w_size.z * 0.5))
    muzzle.parent = pivot
    muzzle.matrix_parent_inverse = pivot.matrix_world.inverted()

    ftype = fire_type if fire_type in FIRE_TYPES else _guess_fire_type(weapon_obj.name)
    hull_obj["vb_role"] = "unit_hull"
    pivot["vb_role"] = "weapon_mount"
    pivot["vb_weapon_name"] = weapon_obj.name
    pivot["vb_fire_type"] = ftype
    pivot["vb_yaw_speed_deg"] = 90.0
    pivot["vb_pitch_min_deg"] = -10.0
    pivot["vb_pitch_max_deg"] = 45.0
    pivot["vb_fire_rate_rps"] = 2.0 if ftype != "BURST_SALVO" else 0.8
    pivot["vb_salvo_count"] = 4 if ftype == "BURST_SALVO" else 1
    pivot["vb_projectile_speed"] = 65.0
    pivot["vb_damage"] = 35.0
    weapon_obj["vb_role"] = "weapon_mesh"

    return {
        "hull": hull_obj.name,
        "pivot": pivot.name,
        "weapon": weapon_obj.name,
        "muzzle": muzzle.name,
        "fire_type": ftype,
        "mount_index": mount_idx,
    }


def _collect_hierarchy(root_obj) -> list:
    out = [root_obj]
    for child in root_obj.children:
        out.extend(_collect_hierarchy(child))
    return out


def _generate_gdscript(unit_name: str, default_fire_type: str, mounts: list[dict]) -> str:
    ft_idx = FIRE_TYPES.index(default_fire_type) if default_fire_type in FIRE_TYPES else 0
    mount_names = json.dumps([m["pivot"] for m in mounts])
    return f'''extends Node3D
class_name {unit_name}Unit
## Auto-generated by VoxelBash Studio — Ready-to-use Godot 4 Combat Unit Controller.
## Edit Fire Type, Turret Rotation Speed, Pitch Limits, Fire Rate & Damage directly in the Inspector!

enum FireType {{
\tBALLISTIC,
\tHOMING_MISSILE,
\tBEAM,
\tBURST_SALVO,
\tMORTAR_ARC,
}}

@export_group("Weapon System")
@export var fire_type: FireType = FireType.{FIRE_TYPES[ft_idx]}
@export var fire_rate_rps: float = 2.0
@export var salvo_count: int = 4
@export var salvo_delay_s: float = 0.09
@export var projectile_speed: float = 65.0
@export var missile_turn_rate_deg: float = 120.0
@export var damage: float = 35.0
@export var max_range: float = 250.0
@export var projectile_scene: PackedScene

@export_group("Turret Rotation")
@export var turret_yaw_speed_deg: float = 90.0
@export var turret_pitch_speed_deg: float = 60.0
@export var turret_pitch_min_deg: float = -10.0
@export var turret_pitch_max_deg: float = 45.0
@export var auto_track_target: bool = true

@export_group("Target & Test Controls")
@export var target_node: Node3D
@export var test_fire_action: StringName = &"ui_accept"

signal weapon_fired(mount_name: String, fire_type_name: String, origin: Vector3, direction: Vector3)

var _mounts: Array[Node3D] = []
var _muzzles: Dictionary = {{}}
var _cooldown: float = 0.0
var _active_projectiles: Array[Dictionary] = []

const _MOUNT_NAMES := {mount_names}


func _ready() -> void:
\t_discover_mounts()


func _discover_mounts() -> void:
\t_mounts.clear()
\t_muzzles.clear()
\tfor mname in _MOUNT_NAMES:
\t\tvar n := find_child(mname, true, false) as Node3D
\t\tif n != null:
\t\t\t_mounts.append(n)
\t\t\tvar mz := n.find_child("Muzzle*", false, false) as Node3D
\t\t\t_muzzles[n.name] = mz if mz != null else n
\tif _mounts.is_empty():
\t\tfor child in find_children("WeaponMount*", "Node3D", true, false):
\t\t\tvar n := child as Node3D
\t\t\t_mounts.append(n)
\t\t\tvar mz := n.find_child("Muzzle*", false, false) as Node3D
\t\t\t_muzzles[n.name] = mz if mz != null else n


func _physics_process(delta: float) -> void:
\tif _cooldown > 0.0:
\t\t_cooldown = maxf(0.0, _cooldown - delta)

\tif auto_track_target and is_instance_valid(target_node):
\t\taim_at(target_node.global_position, delta)

\tif test_fire_action != &"" and Input.is_action_pressed(test_fire_action):
\t\tfire(target_node)

\t_step_projectiles(delta)


func aim_at(world_target: Vector3, delta: float) -> void:
\t## Smoothly rotates every bound WeaponMount toward world_target with Inspector yaw/pitch limits.
\tvar max_yaw := deg_to_rad(turret_yaw_speed_deg) * delta
\tvar max_pitch := deg_to_rad(turret_pitch_speed_deg) * delta
\tfor m in _mounts:
\t\tvar local_dir := m.get_parent_node_3d().to_local(world_target) - m.position
\t\tif local_dir.length_squared() < 1e-6:
\t\t\tcontinue
\t\tvar desired_yaw := atan2(-local_dir.x, -local_dir.z)
\t\tvar flat_len := maxf(0.001, Vector2(local_dir.x, local_dir.z).length())
\t\tvar desired_pitch := clampf(
\t\t\tatan2(local_dir.y, flat_len),
\t\t\tdeg_to_rad(turret_pitch_min_deg),
\t\t\tdeg_to_rad(turret_pitch_max_deg),
\t\t)
\t\tm.rotation.y = _move_angle(m.rotation.y, desired_yaw, max_yaw)
\t\tm.rotation.x = _move_angle(m.rotation.x, desired_pitch, max_pitch)


func fire(target: Node3D = null) -> void:
\tif _cooldown > 0.0 or _mounts.is_empty():
\t\treturn
\t_cooldown = 1.0 / maxf(0.05, fire_rate_rps)
\tvar count := salvo_count if fire_type == FireType.BURST_SALVO else 1
\tfor m in _mounts:
\t\tvar mz: Node3D = _muzzles.get(m.name, m)
\t\tif count > 1:
\t\t\t_fire_salvo(m, mz, count, target)
\t\telse:
\t\t\t_spawn_round(m, mz, target)


func _fire_salvo(mount: Node3D, muzzle: Node3D, count: int, target: Node3D) -> void:
\tfor i in range(count):
\t\tif not is_inside_tree():
\t\t\treturn
\t\t_spawn_round(mount, muzzle, target)
\t\tif i < count - 1:
\t\t\tawait get_tree().create_timer(salvo_delay_s).timeout


func _spawn_round(mount: Node3D, muzzle: Node3D, target: Node3D) -> void:
\tvar origin := muzzle.global_position
\tvar dir := -muzzle.global_transform.basis.z.normalized()
\tweapon_fired.emit(mount.name, FireType.keys()[fire_type], origin, dir)

\tif fire_type == FireType.BEAM:
\t\t_fire_beam_ray(origin, dir)
\t\treturn

\tvar node: Node3D
\tif projectile_scene != null:
\t\tnode = projectile_scene.instantiate() as Node3D
\telse:
\t\tnode = _make_ballistic_missile_mesh(fire_type)
\tget_tree().current_scene.add_child(node)
\tnode.global_position = origin
\tnode.look_at(origin + dir, Vector3.UP)

\tvar vel := dir * projectile_speed
\tif fire_type == FireType.MORTAR_ARC:
\t\tvel = (dir + Vector3.UP * 0.65).normalized() * (projectile_speed * 0.7)

\t_active_projectiles.append({{
\t\t"node": node,
\t\t"vel": vel,
\t\t"target": target,
\t\t"type": fire_type,
\t\t"age": 0.0,
\t\t"max_age": max_range / maxf(1.0, projectile_speed),
\t}})


func _step_projectiles(delta: float) -> void:
\tvar space := get_world_3d().direct_space_state
\tfor i in range(_active_projectiles.size() - 1, -1, -1):
\t\tvar p: Dictionary = _active_projectiles[i]
\t\tvar n: Node3D = p["node"]
\t\tp["age"] += delta
\t\tif not is_instance_valid(n) or p["age"] >= p["max_age"]:
\t\t\tif is_instance_valid(n):
\t\t\t\tn.queue_free()
\t\t\t_active_projectiles.remove_at(i)
\t\t\tcontinue

\t\tvar vel: Vector3 = p["vel"]
\t\tif p["type"] == FireType.HOMING_MISSILE and is_instance_valid(p["target"]):
\t\t\tvar to_t := (p["target"].global_position - n.global_position).normalized()
\t\t\tvar spd := vel.length()
\t\t\tvel = vel.normalized().slerp(to_t, minf(1.0, deg_to_rad(missile_turn_rate_deg) * delta)).normalized() * spd
\t\telif p["type"] == FireType.MORTAR_ARC or p["type"] == FireType.BALLISTIC:
\t\t\tvel.y -= (14.0 if p["type"] == FireType.MORTAR_ARC else 2.5) * delta

\t\tvar next_pos := n.global_position + vel * delta
\t\tvar q := PhysicsRayQueryParameters3D.create(n.global_position, next_pos)
\t\tvar hit := space.intersect_ray(q)
\t\tif not hit.is_empty():
\t\t\tvar col = hit.get("collider")
\t\t\tif col != null and col.has_method("apply_damage"):
\t\t\t\tcol.apply_damage(damage)
\t\t\tn.queue_free()
\t\t\t_active_projectiles.remove_at(i)
\t\t\tcontinue

\t\tn.global_position = next_pos
\t\tif vel.length_squared() > 0.01:
\t\t\tn.look_at(next_pos + vel, Vector3.UP)
\t\tp["vel"] = vel


func _fire_beam_ray(origin: Vector3, dir: Vector3) -> void:
\tvar q := PhysicsRayQueryParameters3D.create(origin, origin + dir * max_range)
\tvar hit := get_world_3d().direct_space_state.intersect_ray(q)
\tif not hit.is_empty():
\t\tvar col = hit.get("collider")
\t\tif col != null and col.has_method("apply_damage"):
\t\t\tcol.apply_damage(damage)


func _make_ballistic_missile_mesh(ptype: FireType) -> Node3D:
\t## Builds an actual 3D ballistic missile shape (ogive nosecone + fuselage + 4 tail fins + thruster glow).
\tvar root := Node3D.new()
\tvar body_mat := StandardMaterial3D.new()
\tbody_mat.albedo_color = Color(0.76, 0.78, 0.80)
\tbody_mat.metallic = 0.45
\tbody_mat.roughness = 0.38

\tvar warhead_mat := StandardMaterial3D.new()
\twarhead_mat.albedo_color = Color(0.85, 0.24, 0.16) if ptype != FireType.BALLISTIC else Color(0.92, 0.72, 0.18)
\twarhead_mat.roughness = 0.35

\tvar glow_mat := StandardMaterial3D.new()
\tglow_mat.albedo_color = Color(1.0, 0.55, 0.15)
\tglow_mat.emission_enabled = true
\tglow_mat.emission = Color(1.0, 0.48, 0.12)
\tglow_mat.emission_energy_multiplier = 3.0

\t# Cylindrical fuselage (oriented along -Z forward)
\tvar body := MeshInstance3D.new()
\tvar cyl := CylinderMesh.new()
\tcyl.top_radius = 0.055
\tcyl.bottom_radius = 0.055
\tcyl.height = 0.58
\tcyl.radial_segments = 12
\tbody.mesh = cyl
\tbody.material_override = body_mat
\tbody.rotation_degrees.x = 90.0
\troot.add_child(body)

\t# Pointed ballistic nosecone
\tvar nose := MeshInstance3D.new()
\tvar cone := CylinderMesh.new()
\tcone.top_radius = 0.004
\tcone.bottom_radius = 0.055
\tcone.height = 0.24
\tcone.radial_segments = 12
\tnose.mesh = cone
\tnose.material_override = warhead_mat
\tnose.rotation_degrees.x = -90.0
\tnose.position = Vector3(0.0, 0.0, -0.41)
\troot.add_child(nose)

\t# 4 cruciform tail stabilizer fins
\tvar fin_mesh := BoxMesh.new()
\tfin_mesh.size = Vector3(0.012, 0.18, 0.16)
\tfor i in range(4):
\t\tvar fin := MeshInstance3D.new()
\t\tfin.mesh = fin_mesh
\t\tfin.material_override = body_mat
\t\tfin.position = Vector3(0.0, 0.0, 0.22)
\t\tfin.rotation_degrees.z = i * 45.0
\t\troot.add_child(fin)

\t# Glowing rocket exhaust nozzle
\tvar nozzle := MeshInstance3D.new()
\tvar nmesh := CylinderMesh.new()
\tnmesh.top_radius = 0.042
\tnmesh.bottom_radius = 0.025
\tnmesh.height = 0.09
\tnozzle.mesh = nmesh
\tnozzle.material_override = glow_mat
\tnozzle.rotation_degrees.x = 90.0
\tnozzle.position = Vector3(0.0, 0.0, 0.33)
\troot.add_child(nozzle)
\treturn root


static func _move_angle(cur: float, target: float, max_step: float) -> float:
\tvar diff := wrapf(target - cur, -PI, PI)
\treturn cur + clampf(diff, -max_step, max_step)
'''


def _generate_tscn(unit_name: str) -> str:
    return f'''[gd_scene load_steps=3 format=3]

[ext_resource type="PackedScene" path="./{unit_name}.glb" id="1_model"]
[ext_resource type="Script" path="./{unit_name}_controller.gd" id="2_ctrl"]

[node name="{unit_name}" type="Node3D"]
script = ExtResource("2_ctrl")

[node name="Model" parent="." instance=ExtResource("1_model")]
'''


def export_godot_unit(context, hull_obj, fire_type_override: str | None = None) -> dict:
    """Export hull_obj + all bound weapons as a working Godot 4 unit (.glb + .tscn + .gd + manifest.json)."""
    if hull_obj is None:
        raise ValueError("Select a tank/hull object to export.")

    # Walk up to root hull if user clicked a bound weapon or pivot
    root = hull_obj
    while root.parent is not None:
        root = root.parent

    unit_name = _safe_name(root.name)
    out_dir = GODOT_UNITS_DIR / unit_name
    out_dir.mkdir(parents=True, exist_ok=True)

    objs = _collect_hierarchy(root)
    mounts = []
    for o in objs:
        if o.get("vb_role") == "weapon_mount":
            mounts.append({
                "pivot": o.name,
                "weapon": str(o.get("vb_weapon_name", "")),
                "fire_type": fire_type_override or str(o.get("vb_fire_type", "BALLISTIC")),
                "yaw_speed_deg": float(o.get("vb_yaw_speed_deg", 90.0)),
                "fire_rate_rps": float(o.get("vb_fire_rate_rps", 2.0)),
                "salvo_count": int(o.get("vb_salvo_count", 1)),
                "damage": float(o.get("vb_damage", 35.0)),
            })

    default_ft = fire_type_override or (mounts[0]["fire_type"] if mounts else "BALLISTIC")

    # 1. Export combined GLB with hierarchy preserved (WeaponMount_* + Muzzle_* + meshes)
    glb_path = out_dir / f"{unit_name}.glb"
    prev_sel = list(context.selected_objects)
    prev_act = context.view_layer.objects.active
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    context.view_layer.objects.active = root
    bpy.ops.export_scene.gltf(
        filepath=str(glb_path),
        export_format="GLB",
        use_selection=True,
        export_extras=True,
    )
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

    # 2. Write editable Godot 4 GDScript controller & drop-in .tscn scene
    gd_path = out_dir / f"{unit_name}_controller.gd"
    tscn_path = out_dir / f"{unit_name}.tscn"
    manifest_path = out_dir / "unit_manifest.json"

    gd_path.write_text(_generate_gdscript(unit_name, default_ft, mounts), encoding="utf-8")
    tscn_path.write_text(_generate_tscn(unit_name), encoding="utf-8")

    manifest = {
        "unit_name": unit_name,
        "glb": glb_path.name,
        "tscn": tscn_path.name,
        "controller": gd_path.name,
        "default_fire_type": default_ft,
        "mounts": mounts,
        "total_nodes": len(objs),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["out_dir"] = str(out_dir)
    return manifest
