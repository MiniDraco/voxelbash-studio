<div align="center">

# VoxelBash Studio

**A distraction-free 3D creation studio inside Blender 4.5 for indie game developers & non-modelers.**  
*Infinite-Recursion Voxel Blockout · 159k Visual Kitbash · 1-Click Game Asset Generators · SketchUp-Style Parametric CAD*

[![Blender 4.5+](https://img.shields.io/badge/Blender-4.5%2B-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/)
[![Godot 4 Ready](https://img.shields.io/badge/Godot%204-GLB%20%2B%20City%20JSON-478CBF?logo=godotengine&logoColor=white)](https://godotengine.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e.svg)](#license)

![VoxelBash Studio — Generated Mechs, Power Armor, Tanks, Weapons, Missile Pods & Buildings](docs/hero_showcase.png)

</div>

---

## Why VoxelBash Studio?

Standard 3D modeling tools bury indie devs in menus when you just want to block out a ship, snap mechanical greebles onto walls, pop out a mech or hardware store, or push/pull a quick CAD bracket. **VoxelBash Studio** wraps Blender 4.5 in a clean, rounded-glass fullscreen HUD with **three dedicated workspaces** right on the top bar:

| Workspace | What It Does | Best For |
| :--- | :--- | :--- |
| **1. Modeling (`Voxels` + `Kitbash`)** | Infinite-recursion voxel grid (`km → m → cm → mm`) with 14 shapes, slope-aligned building, boolean cut, plus a visual 3-column thumbnail Kitbash dock (`159k+` parts) with live 3D mesh ghosts. | Hulls, vehicles, props, interior blockouts, greebling walls |
| **2. Game Assets (`Generators`)** | Guided 4-step wizard (**Family → Type → Options & Seed → `★ GENERATE & SPAWN`**) for Guns, Missiles, Full Mechs, Power Armor, Tanks, Townhouses, Big-Box Stores, Nature, and Full Cities. | Instant game-ready assets without starting from a cube |
| **3. Parametric CAD (`ForgeKit`)** | Full SketchUp-style parametric CAD right inside the clean HUD: 2D Sketch (`Rectangle`, `Circle`, `Polygon`, `Line`, `Offset`), `Push/Pull (P)`, 8 live modifiers, `L-Bracket`, `SVG Solid`, and volumetric `Merge`. | Precision parts, brackets, clean boolean merges |

---

## Infinite-Recursion Voxel-to-Prop Scaling

Slice the voxel grid downward as far as you want (`1m → 0.5m → 0.25m → 0.125m → 15.6mm ...`) — **Kitbash props automatically shrink 1:1 end-to-end with your active voxel grid** and snap flush onto voxel walls (hold **`Alt`** anytime to bypass snap smoothly).

![Infinite Voxel-to-Prop 1:1 Scaling](docs/voxel_scale_showcase.png)

---

## City + Building Junction (Blender → Godot 4)

Build or tweak any house, store, or tower, click **`Save Sel. -> RES/COM/DTN/RUR`**, and click **`★ GENERATE & SPAWN`** in the **City** workspace to generate a complete street-hierarchy town with asphalt highways, yellow centerlines, sidewalks, **standalone striped parking lots**, intersection signs, streetlights, residential driveways, and a Godot 4 `.city.json` manifest.

![City Junction — Roads, Striped Parking Lots, Street Signs, Houses & Commercial Stores](docs/city_junction_showcase.png)

---

## Bulletproof Installation (2 Ways)

### Option A — Standard Blender 4.5 Add-on Zip (Recommended)
1. Download **`VoxelBash_Studio_v1.0.zip`** from Releases (or `dist/VoxelBash_Studio_v1.0.zip`).
2. In Blender 4.5: **`Edit → Preferences → Add-ons → Install from Disk…`** and pick the `.zip`.
3. Enable **`3D View: VoxelBash Studio`**.
4. Open the `N`-panel → **`VoxelBash`** tab → click **`Enter VoxelBash Studio`**.

### Option B — One-Click Fullscreen Desktop Launcher (Windows)
```powershell
# Launch directly into clean fullscreen VoxelBash Studio
.\Launch_VoxelBash.bat

# Optional: add a Desktop shortcut
powershell -ExecutionPolicy Bypass -File .\install_shortcut.ps1
```

> **100% Standalone Safe:** Works out of the box on any machine with Blender 4.5 — all 14 procedural tiny-hardware generators, 8 procedural nature/structure generators, the infinite voxel engine, and bundled ForgeKit Parametric CAD require zero external files. Optional external libraries (BashKit-150k, Paladin 3, Gentropolis, pzmapforge) light up automatically when present.

---

## Controls Cheat Sheet

- **Kitbash Ghost:** `LMB` Stamp · `RMB` Delete · `R`/`Q`/`E` Spin · `T` Tilt 90° · `[`/`]` or `Shift+Wheel` Scale · **Hold `Alt`** Bypass Snap · `MMB` Orbit
- **ForgeKit CAD:** Type numbers for exact `mm` · `Ctrl` Snap 1 mm · `P` Push/Pull any face · `Enter` Confirm · `Esc` Cancel

---

### Part of the MiniDraco Open Indie Dev Stack
- **[humanoit-gnm](https://github.com/MiniDraco/humanoit-gnm)** — Commercial-safe 3D character & clothing creator (Humanoit MIT + Google GNM Apache 2.0)
- **[voxelbash-studio](https://github.com/MiniDraco/voxelbash-studio)** — Non-modeler Blender 4.5 studio: Infinite Voxels + 159k Kitbash + Game Asset Generators + ForgeKit Parametric CAD
- **[godot-master-vault](https://github.com/MiniDraco/godot-master-vault)** — Self-contained SQLite vault of 1,000+ modular Godot 4 GDScript mechanics & 11k 3D assets (LLM/Mistral-ready)
