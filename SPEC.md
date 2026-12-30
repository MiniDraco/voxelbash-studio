# VoxelBash — Design Specification

A **Voxel-Bash + Vector-CAD Hybrid** studio built on top of Blender, tailored for fast **Godot** game-asset creation.

## Core Pillars
1. **Dedicated Launcher & Custom Interface:** Launches via its own Windows shortcut (`VoxelBash.lnk`) into a clean, full-screen 3D viewport with a 60fps hardware-accelerated glassmorphic HUD — plus a 1-click `[Blender UI]` button to toggle back to standard Blender anytime.
2. **Dual-Layer `+`/`-` Grid:** Always renders the crisp active snapping grid (`1.0m`) with the next subdivision (`0.5m`) drawn faintly inside every cell. Pressing `+`/`-` smoothly cross-fades and steps up/down the powers-of-2 ladder (`4m ↔ 2m ↔ 1m ↔ 0.5m ↔ 0.25m ↔ 0.125m ↔ 0.0625m`).
3. **Space Engineers Blockout Palette:** Modular solid shapes (`Cube`, `Half`, `Slope 1x1`, `Slope 2x1`, `Corner`, `Inv-Corner`, `Wedge`, `Cylinder`) with live ghost snapping, `Q`/`E`/`R` 90° rotation + axis flash, `F` flip, **Solid vs. Cut (Boolean)** mode, and **hold `C` + click / radial wheel** in-place shape cycling.
4. **High-Speed Power Ops:**
   - **Phase 1 (Implemented):** Dual-layer morphing grid, animated glassmorphic HUD, 8-shape palette, ghost placement/erase, Solid/Cut booleans, `C` radial/click cycle, `Shift` multi-select + Push/Pull extrude & subtract, Voxel Line tool (Stepped & Auto-Sloped), dedicated launcher & `[Blender UI]` toggle.
   - **Phase 2 (Next):** Voxel-Bash Prefab Panel (save/redeploy multi-scale details, linked instances, smart socket cutters), Row/Ring & N-Row Loop selection, Easy Bridge & Tapered Ramp Bridge, Local Shatter/Subdivide, Voxel-Edge Chamfer, Corner Pen-Tool Bézier Spline Deform, 2-Curve Lofting, Live Symmetry Plane, Parametric Detailing Bar.
   - **Phase 3 (Planned):** Blockbench-style 1-click Texel-Locked Auto-UV, Palette Swatch & Crisp Pixel Paint, Cel-Shaded Viewport Mode, 1-click Godot `.glb` export (auto-weld & strip interior faces).
