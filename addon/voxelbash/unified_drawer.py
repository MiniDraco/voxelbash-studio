"""
Unified Single-UI Right Drawer for VoxelBash Studio.

Renders inside VoxelBash's ONE original clean HUD (never launches a second layered UI,
never hides VoxelBash's basic Place/Line/Shape/Curve/Prefab/Select, Grid, Mirror,
Left 14-Shape Palette, or Bottom Material Bar!).

Drawer tabs (toggled from the main Top Bar):
  - 'parts'      : 159k Visual Kitbash thumbnail grid + 1:1 voxel-coupled scale & stretch
  - 'generators' : Guided 4-step Game Assets wizard (Guns/Missiles/Mechs/Tanks/Ships/Buildings/City/Nature)
                   + [✓] Random checkbox + Delete-Last-Then-Make-Next + Save .GLB + Godot Unit Rig
  - 'cad'        : SketchUp-style ForgeKit Parametric CAD (WorkSpace Tools, 8 modifiers, Bracket, Merge)
"""

from __future__ import annotations

import random
from pathlib import Path

import bpy
from mathutils import Vector

from . import kitbash_studio as ks
from . import generators_bridge as gbr
from . import city_junction as cjun
from . import godot_unit_export as gunit
from .state import STATE as VB_STATE, fmt_grid_size

KB = ks.KB_STATE


def in_drawer(mx: float, my: float) -> bool:
    dx, dy, dw, dh = VB_STATE.right_drawer_rect
    return dw > 0 and (dx <= mx <= dx + dw) and (dy <= my <= dy + dh)


def hit_test_drawer(mx: float, my: float):
    if not VB_STATE.right_drawer:
        return None
    for b in KB.buttons:
        if b["x"] <= mx <= b["x"] + b["w"] and b["y"] <= my <= b["y"] + b["h"]:
            return b
    return None


def _toast(msg: str):
    VB_STATE.show_toast(msg)
    KB.toast(msg)


def draw_embedded_right_drawer(shader, img_shader, rw: float, rh: float, mode: str):
    """Draw ONE clean right-side glass drawer inside VoxelBash's single HUD."""
    KB.buttons.clear()
    KB.ensure_catalog()
    KB.mouse = VB_STATE.mouse_2d

    dock_w = 304.0
    dock_x = rw - dock_w - 12.0
    dock_top = rh - 66.0   # cleanly below VoxelBash's original top bar
    dock_y = 74.0          # cleanly above VoxelBash's bottom material & hint bar
    dock_h = max(260.0, dock_top - dock_y)
    VB_STATE.right_drawer_rect = (dock_x, dock_y, dock_w, dock_h)
    KB.dock_rect = VB_STATE.right_drawer_rect

    ks._draw_rect(shader, dock_x, dock_y, dock_w, dock_h, ks.COL_BG, radius=12.0)
    ks._draw_outline(shader, dock_x, dock_y, dock_w, dock_h, ks.COL_BORDER, radius=12.0)

    y = dock_top - 26.0
    # Header with compact tab switcher + close [×]
    tab_w = (dock_w - 46.0) / 3.0
    for ti, (tmode, tlbl, tacc, tsoft) in enumerate([
        ("parts", "Parts 159k", ks.COL_CYAN, ks.COL_CYAN_SOFT),
        ("generators", "Generators", ks.COL_AMBER, ks.COL_AMBER_SOFT),
        ("cad", "CAD", (0.78, 0.52, 1.0, 1.0), (0.55, 0.30, 0.85, 0.34)),
    ]):
        tx = dock_x + 8.0 + ti * (tab_w + 4.0)
        ks._btn(shader, f"ud_tab_{tmode}", tlbl, tx, y, tab_w, 22, "UD_SET_TAB", tmode, active=(mode == tmode), accent=tacc, accent_soft=tsoft)
    ks._btn(shader, "ud_close", "×", dock_x + dock_w - 28.0, y, 20, 22, "UD_CLOSE", None)
    y -= 8.0
    ks._draw_divider(shader, dock_x + 10.0, y, dock_w - 20.0)
    y -= 18.0

    pw = (dock_w - 22.0) * 0.5

    if mode == "cad":
        ks._draw_text("FORGEKIT PARAMETRIC CAD", dock_x + 10, y + 4, size=10, col=(0.82, 0.65, 1.0, 1.0))
        y -= 22.0
        ks._btn(shader, "fk_setup", "Set Millimetres", dock_x + 8, y, pw, 21, "RUN_FK_OP", ("forgekit.setup", "Millimetre Setup"), accent=ks.COL_CYAN, accent_soft=ks.COL_CYAN_SOFT)
        ks._btn(shader, "fk_sel", "Select Tool", dock_x + 8 + pw + 6, y, pw, 21, "RUN_FK_TOOL", ("builtin.select_box", "Select"), active=(KB.active_fk_tool == "builtin.select_box"))
        y -= 25.0
        ks._draw_text("1. Sketch & Push/Pull (Click tool -> viewport):", dock_x + 10, y + 4, size=9, col=ks.COL_CYAN)
        y -= 21.0
        for i, (tid, lbl) in enumerate([
            ("forgekit.tool_rect", "Rectangle"), ("forgekit.tool_circle", "Circle"),
            ("forgekit.tool_polygon", "Polygon"), ("forgekit.tool_line", "Line"),
            ("forgekit.tool_offset", "Offset"), ("forgekit.tool_pushpull", "Push/Pull (P)"),
        ]):
            ci = i % 2
            ks._btn(shader, f"fk_{i}", lbl, dock_x + 8 + ci * (pw + 6), y, pw, 21, "RUN_FK_TOOL", (tid, lbl), active=(KB.active_fk_tool == tid), accent=(0.78, 0.52, 1.0, 1.0), accent_soft=(0.55, 0.30, 0.85, 0.34))
            if ci == 1:
                y -= 23.0
        fk_hints = {
            "forgekit.tool_rect": "1. Click corner · 2. Opposite · Type mm",
            "forgekit.tool_circle": "1. Click centre · 2. Radius · +/- sides",
            "forgekit.tool_polygon": "1. Click centre · 2. Corner · +/- sides",
            "forgekit.tool_line": "Click points · Close on 1st · Type mm",
            "forgekit.tool_offset": "1. Click face · 2. Drag/type mm",
            "forgekit.tool_pushpull": "1. Click mesh face · 2. Drag/type mm",
        }
        ks._draw_text(fk_hints.get(KB.active_fk_tool, "Pick a Sketch tool, then click in viewport"), dock_x + 10, y + 3, size=9, col=ks.COL_AMBER)
        y -= 18.0
        ks._draw_text("2. Parametric Modifiers (Selected Mesh):", dock_x + 10, y + 4, size=9, col=ks.COL_AMBER)
        y -= 21.0
        for i, (mkind, lbl) in enumerate([
            ("bevel", "Bevel"), ("array", "Array"), ("mirror", "Mirror"), ("solidify", "Shell"),
            ("subdivide", "Smooth"), ("twist", "Twist"), ("bend", "Bend"), ("taper", "Taper"),
        ]):
            ci = i % 2
            ks._btn(shader, f"fkm_{mkind}", lbl, dock_x + 8 + ci * (pw + 6), y, pw, 20, "RUN_FK_MOD", (mkind, lbl), accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
            if ci == 1:
                y -= 22.0
        y -= 4.0
        ks._draw_text("3. Parts & Volumetric Merge:", dock_x + 10, y + 4, size=9, col=ks.COL_MUTED)
        y -= 21.0
        for i, (op_id, lbl) in enumerate([
            ("forgekit.bracket", "L-Bracket"), ("forgekit.import_svg", "SVG Solid"),
            ("forgekit.merge", "Merge Sel."), ("forgekit.rebuild", "Rebuild Merge"),
        ]):
            ci = i % 2
            ks._btn(shader, f"fkp_{i}", lbl, dock_x + 8 + ci * (pw + 6), y, pw, 20, "RUN_FK_OP", (op_id, lbl))
            if ci == 1:
                y -= 22.0

    elif mode == "generators":
        ks._draw_text("1. FAMILY", dock_x + 10, y + 4, size=9, col=ks.COL_CYAN)
        y -= 20.0
        fams = [
            ("guns", "Guns"), ("missiles", "Missiles"), ("mechs", "Mechs"), ("tanks", "Tanks"),
            ("ships", "Ships"), ("bldgs", "Buildings"), ("city", "City"), ("nature", "Nature"),
        ]
        fw = (dock_w - 28.0) / 4.0
        for fi, (fid, flbl) in enumerate(fams):
            ci = fi % 4
            ks._btn(shader, f"gf_{fid}", flbl, dock_x + 8.0 + ci * (fw + 4.0), y, fw, 19, "SET_GEN_FAMILY", fid, active=(KB.gen_family == fid), accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
            if ci == 3:
                y -= 21.0
        y -= 4.0
        ks._draw_text("2. TYPE", dock_x + 10, y + 4, size=9, col=ks.COL_CYAN)
        y -= 20.0
        type_map = {
            "guns": [
                ("pistol", "Pistol"), ("revolver", "Revolver"), ("smg", "SMG"), ("carbine", "Carbine"),
                ("battle_rifle", "Battle Rifle"), ("dmr", "DMR Sniper"), ("lmg", "LMG"), ("shotgun", "Shotgun"),
                ("at_launcher", "Bazooka"), ("blade", "Blade"), ("shield", "Shield"),
            ],
            "missiles": [
                ("ballistic_missile", "Ballistic Msl"), ("atgm_round", "ATGM Round"),
                ("artillery_shell", "Mortar Shell"), ("micro_rocket", "Micro Rocket"),
                ("rocket_pod", "Rocket Pod"), ("box_launcher", "Box Launcher"),
                ("atgm_tube", "ATGM Tube"), ("vls_cells", "VLS Pack"),
                ("mortar_rack", "Mortar Rack"), ("canister_lrm", "LRM Canister"),
            ],
            "mechs": [("mech", "Full Mech"), ("suit", "Power Armor")],
            "tanks": [
                ("mbt", "Heavy MBT"), ("tank_destroyer", "Tank Destr."), ("apc", "Heavy APC"),
                ("spg", "Artillery SPG"), ("spaa", "Anti-Air SPAA"), ("atgm", "ATGM 4x4"), ("rocket", "Rocket Truck"),
            ],
            "ships": [
                ("interceptor", "Interceptor"), ("fighter", "Fighter"), ("gunship", "Gunship"),
                ("corvette", "Corvette"), ("frigate", "Frigate"), ("destroyer", "Destroyer"),
                ("cruiser", "Cruiser"), ("dreadnought", "Dreadnought"), ("space_station", "Space Station"),
            ],
            "bldgs": list(gbr.GENTROPOLIS_ARCHETYPES),
            "city": [("small", "Small 160m"), ("medium", "Med 260m"), ("large", "Large 400m"), ("mega", "Mega 600m")],
            "nature": [
                ("ff_oak", "FF Oak Tree"), ("ff_spruce", "FF Spruce"), ("ff_pine", "FF Pine"), ("ff_birch", "FF Birch"),
            ] + [(gid, glbl) for gid, glbl, _ in gbr.NATURE_BUILD_GENERATORS[:6]],
        }
        tlist = type_map.get(KB.gen_family, [])
        for ti, (tid, tlbl) in enumerate(tlist):
            ci = ti % 2
            ks._btn(shader, f"gtp_{tid}", tlbl[:14], dock_x + 8 + ci * (pw + 6), y, pw, 19, "SET_GEN_TYPE", tid, active=(KB.gen_type == tid))
            if ci == 1 or ti == len(tlist) - 1:
                y -= 21.0
        y -= 4.0

        # Options: Size/Maker or City Save Zone + Seed + [✓] Random
        if KB.gen_family in ("guns", "missiles"):
            sw3 = (dock_w - 24.0) / 3.0
            for si, (sid, slbl) in enumerate([("small", "Small"), ("medium", "Medium"), ("giant", "Giant")]):
                ks._btn(shader, f"gsz_{sid}", slbl, dock_x + 8 + si * (sw3 + 4), y, sw3, 18, "SET_GEN_SIZE", sid, active=(KB.gen_size == sid))
            y -= 21.0
        elif KB.gen_family == "city":
            ks._btn(shader, "save_bldg", f"Save Bldg -> {KB.save_zone.upper()}", dock_x + 8, y, dock_w - 44, 20, "SAVE_BLDG", None, accent=ks.COL_CYAN, accent_soft=ks.COL_CYAN_SOFT)
            ks._btn(shader, "cyc_zone", "Z", dock_x + dock_w - 30, y, 22, 20, "CYCLE_ZONE", None, accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
            y -= 23.0

        ks._btn(shader, "gt_sd_dn", "-", dock_x + 8, y, 22, 20, "GT_SEED", -1, accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
        ks._draw_text(f"Seed:{KB.gentropolis_seed}", dock_x + 34, y + 5, size=10, col=ks.COL_TEXT)
        ks._btn(shader, "gt_sd_up", "+", dock_x + 110, y, 22, 20, "GT_SEED", +1, accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
        chk_lbl = "[✓] Random" if KB.random_seed else "[ ] Random"
        ks._btn(shader, "gt_sd_chk", chk_lbl, dock_x + 138, y, dock_w - 146, 20, "TOGGLE_RANDOM_SEED", None, active=KB.random_seed, accent=ks.COL_CYAN, accent_soft=ks.COL_CYAN_SOFT)
        y -= 30.0

        gen_w = (dock_w - 22.0) * 0.60
        sav_w = (dock_w - 22.0) * 0.40
        ks._btn(shader, "gen_go", "★  GENERATE", dock_x + 8, y, gen_w, 28, "RUN_GUIDED_GEN", None, active=True, accent=(0.32, 0.96, 0.56, 1.0), accent_soft=(0.16, 0.68, 0.36, 0.45))
        ks._btn(shader, "gen_save", "SAVE .GLB", dock_x + 8 + gen_w + 6, y, sav_w, 28, "SAVE_GEN_ASSET", None, accent=ks.COL_CYAN, accent_soft=ks.COL_CYAN_SOFT)
        y -= 14.0
        ks._draw_divider(shader, dock_x + 10.0, y, dock_w - 20.0)
        y -= 16.0

        # Godot Unit Rig (Bind Weapon -> Tank/Hull + Export Godot Unit)
        hull_lbl = KB.bound_hull_name[:16] if KB.bound_hull_name else "Auto/Sel"
        ks._draw_text(f"GODOT UNIT · Hull: {hull_lbl}", dock_x + 10, y + 3, size=9, col=ks.COL_CYAN)
        y -= 20.0
        ks._btn(shader, "u_ft", f"Fire: {KB.unit_fire_type[:11]}", dock_x + 8, y, pw, 19, "CYCLE_FIRE_TYPE", None, accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
        ks._btn(shader, "u_sethull", "Set Hull", dock_x + 8 + pw + 6, y, pw, 19, "SET_UNIT_HULL", None)
        y -= 22.0
        if y > dock_y + 8:
            ks._btn(shader, "u_bind", "Bind Weapon -> Hull", dock_x + 8, y, pw, 21, "BIND_WEAPON_HULL", None, accent=(0.78, 0.52, 1.0, 1.0), accent_soft=(0.55, 0.30, 0.85, 0.34))
            ks._btn(shader, "u_exp", "Export Godot Unit", dock_x + 8 + pw + 6, y, pw, 21, "EXPORT_GODOT_UNIT", None, accent=(0.32, 0.96, 0.56, 1.0), accent_soft=(0.16, 0.68, 0.36, 0.36))

    else:
        # PARTS 159K DRAWER — Alignment, 3-Axis Rotation, Pivot/Sink, Spacing & Stretch Toolbox!
        # Row 1: 3-Axis Rotation (RX / RY / RZ) + Step (90°/15°) + Reset
        ks._btn(shader, "kb_rx", f"RX {int(KB.rot_x)}°", dock_x + 8, y, 56, 20, "KB_ROT", "X", active=(KB.rot_x != 0), accent=(1.0, 0.48, 0.48, 1.0), accent_soft=(0.8, 0.25, 0.25, 0.30))
        ks._btn(shader, "kb_ry", f"RY {int(KB.rot_y)}°", dock_x + 68, y, 56, 20, "KB_ROT", "Y", active=(KB.rot_y != 0), accent=(0.42, 0.95, 0.56, 1.0), accent_soft=(0.20, 0.72, 0.36, 0.30))
        ks._btn(shader, "kb_rz", f"RZ {int(KB.rot_z)}°", dock_x + 128, y, 56, 20, "KB_ROT", "Z", active=(KB.rot_z != 0), accent=ks.COL_CYAN, accent_soft=ks.COL_CYAN_SOFT)
        ks._btn(shader, "kb_rstep", f"{int(KB.rot_step)}°", dock_x + 188, y, 44, 20, "KB_ROT_STEP", None, accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
        ks._btn(shader, "kb_rst", "Reset", dock_x + 236, y, 60, 20, "KB_RST", None)
        y -= 23.0

        # Row 2: Surface/World Lock + Base/Mid Pivot + Depth Sink (-/+) (slide a rod straight through a donut!)
        ks._btn(shader, "kb_aln", "World" if KB.align_world else "Surf", dock_x + 8, y, 58, 20, "KB_ALIGN_MODE", None, active=KB.align_world, accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
        ks._btn(shader, "kb_piv", "Mid" if KB.pivot_center else "Base", dock_x + 70, y, 52, 20, "KB_PIVOT_MODE", None, active=KB.pivot_center, accent=ks.COL_CYAN, accent_soft=ks.COL_CYAN_SOFT)
        ks._btn(shader, "kb_snk_m", "In-", dock_x + 126, y, 32, 20, "KB_SINK", -0.25)
        ks._draw_text(f"D:{KB.depth_offset:+.2f}", dock_x + 162, y + 5, size=9, col=ks.COL_TEXT)
        ks._btn(shader, "kb_snk_p", "Out+", dock_x + 214, y, 36, 20, "KB_SINK", +0.25)
        snap_lbl = {1: "1x", 2: "1/2", 4: "1/4", 0: "Free"}.get(KB.snap_div, "1/2")
        ks._btn(shader, "kb_snap", f"Sp:{snap_lbl}", dock_x + 254, y, 42, 20, "KB_SNAP_DIV", None, active=(KB.snap_div > 0))
        y -= 23.0

        # Row 3: Uniform Scale + Per-Axis Stretch (W / D / H)
        ks._btn(shader, "kb_sz_dn", "-", dock_x + 8, y, 18, 19, "KB_SIZE", -1)
        ks._draw_text(f"{KB.scale_mult:g}x", dock_x + 29, y + 4, size=9, col=ks.COL_TEXT)
        ks._btn(shader, "kb_sz_up", "+", dock_x + 56, y, 18, 19, "KB_SIZE", +1)
        sx_cur = dock_x + 80
        for ax_k, ax_l, ax_v, ax_c in [
            ("X", "W", KB.stretch_x, (1.0, 0.48, 0.48, 1.0)),
            ("Y", "D", KB.stretch_y, (0.45, 0.95, 0.58, 1.0)),
            ("Z", "H", KB.stretch_z, (0.45, 0.78, 1.0, 1.0)),
        ]:
            ks._btn(shader, f"kb_s{ax_k}_m", "-", sx_cur, y, 15, 19, "KB_STRETCH", (ax_k, -0.25))
            ks._draw_text(f"{ax_l}{ax_v:g}", sx_cur + 17, y + 4, size=9, col=ax_c)
            ks._btn(shader, f"kb_s{ax_k}_p", "+", sx_cur + 52, y, 15, 19, "KB_STRETCH", (ax_k, +0.25))
            sx_cur += 72
        y -= 23.0

        all_cats = [("hardware", "Hardware (14)"), ("nature", "Nature (8)")] + list(ks.EXTRA_CLASSES) + list(ks.BASHKIT_CLASSES)
        for idx_c, (cid, ctitle) in enumerate(all_cats):
            ci = idx_c % 2
            is_open = KB.open_cat == cid
            ks._btn(shader, f"cat_{cid}", ("▼ " if is_open else "▶ ") + ctitle, dock_x + 8 + ci * (pw + 6), y, pw, 19, "TOGGLE_CAT", cid, active=is_open)
            if ci == 1 or idx_c == len(all_cats) - 1:
                y -= 21.0
        y -= 3.0

        bk_ids = {c for c, _ in ks.BASHKIT_CLASSES}
        active_chips = ks.FILTER_CHIPS if KB.open_cat in bk_ids else (ks.WEAPON_CHIPS if KB.open_cat == "weapons" else None)
        if active_chips:
            cw = (dock_w - 28.0) / 4.0
            for idx_f, (fid, flbl) in enumerate(active_chips):
                ci = idx_f % 4
                ks._btn(shader, f"flt_{fid}", flbl, dock_x + 8 + ci * (cw + 4), y, cw, 17, "SET_FILTER", fid, active=(KB.filter_chip == fid), accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
                if ci == 3:
                    y -= 19.0
            y -= 2.0

        if KB.open_cat:
            cols = 3
            gap = 6.0
            tile_s = (dock_w - 16.0 - gap * (cols - 1)) / cols
            avail_h = max(tile_s, y - (dock_y + 22.0))
            vis_rows = max(1, int(avail_h // (tile_s + gap)))
            start_idx = KB.scroll_row * cols
            total_count, page_items = KB.query_visible_page(KB.open_cat, start_idx, vis_rows * cols)
            total_rows = max(1, (total_count + cols - 1) // cols)
            max_scroll = max(0, total_rows - vis_rows)
            if KB.scroll_row > max_scroll:
                KB.scroll_row = max_scroll
                start_idx = KB.scroll_row * cols
                total_count, page_items = KB.query_visible_page(KB.open_cat, start_idx, vis_rows * cols)

            ks._draw_text(f"{total_count:,} · r.{KB.scroll_row + 1}/{total_rows}", dock_x + 8, y + 3, size=9, col=ks.COL_MUTED)
            if max_scroll > 0:
                ks._btn(shader, "scr_up", "▲", dock_x + dock_w - 92, y, 20, 17, "SCROLL", -1)
                ks._btn(shader, "scr_dn", "▼", dock_x + dock_w - 70, y, 20, 17, "SCROLL", +1)
                ks._btn(shader, "scr_jup", "+50", dock_x + dock_w - 46, y, 38, 17, "SCROLL", +50, accent=ks.COL_AMBER, accent_soft=ks.COL_AMBER_SOFT)
            y -= 5.0

            mx, my = KB.mouse
            for local_i, item in enumerate(page_items):
                r_i, c_i = local_i // cols, local_i % cols
                tx = dock_x + 8.0 + c_i * (tile_s + gap)
                ty_tile = y - (r_i + 1) * tile_s - r_i * gap
                if ty_tile < dock_y + 6.0:
                    break
                cat = KB.open_cat
                is_hw, is_nat, is_extra = (cat == "hardware"), (cat == "nature"), (item.get("kind") == "extra")
                item_id = item["id"] if (is_hw or is_nat) else item["name"]
                item_lbl = item["label"] if (is_hw or is_nat) else (item["name"][:11] if is_extra else f"{item.get('body','')[:5]}·{item.get('neg','')[:5]}")
                expected_kind = "hardware" if is_hw else ("nature" if is_nat else ("extra" if is_extra else "bashkit"))
                sel = (VB_STATE.tool_mode == "KITBASH" and KB.selected_kind == expected_kind and KB.selected_id == item_id)
                hov = (tx <= mx <= tx + tile_s) and (ty_tile <= my <= ty_tile + tile_s)

                ks._draw_rect(shader, tx, ty_tile, tile_s, tile_s, ks.COL_CYAN_SOFT if sel else (ks.COL_BTN_HOV if hov else ks.COL_TILE_BG))
                tex = KB.get_texture(item.get("thumb", ""), mesh_filepath=item.get("filepath", ""))
                if tex is not None:
                    ks._draw_textured_rect(img_shader, tex, tx + 4.0, ty_tile + 13.0, tile_s - 8.0, tile_s - 16.0)
                else:
                    ks._draw_text("...", tx + tile_s * 0.42, ty_tile + tile_s * 0.52, size=10, col=ks.COL_MUTED)
                ks._draw_outline(shader, tx, ty_tile, tile_s, tile_s, ks.COL_CYAN if (sel or hov) else ks.COL_BORDER)
                ks._draw_text(item_lbl[:11], tx + 4, ty_tile + 3, size=9, col=ks.COL_CYAN if sel else ks.COL_TEXT)

                if is_hw:
                    KB.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_HW", "payload": (item_id, item["label"])})
                elif is_nat:
                    KB.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_NATURE", "payload": (item_id, item["label"])})
                elif is_extra:
                    KB.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_EXTRA", "payload": (item["filepath"], item_id, item_lbl)})
                else:
                    KB.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_BK", "payload": (item["shard"], item_id, item_lbl)})


def handle_drawer_action(context, act: str, pay) -> None:
    """Handle any click inside the unified Right Drawer without ever leaving VoxelBash Studio!"""
    if act == "UD_CLOSE":
        VB_STATE.right_drawer = ""
        if VB_STATE.tool_mode == "KITBASH":
            VB_STATE.tool_mode = "PLACE"
        ks._clear_ghost()
    elif act == "UD_SET_TAB":
        VB_STATE.right_drawer = pay
        if pay != "parts":
            ks._clear_ghost()
    elif act == "TOGGLE_CAT":
        KB.open_cat = "" if KB.open_cat == pay else pay
        KB.filter_chip = "ALL"
        KB.scroll_row = 0
    elif act == "SET_FILTER":
        KB.filter_chip = pay
        KB.scroll_row = 0
    elif act == "SCROLL":
        KB.scroll_row = max(0, KB.scroll_row + pay)
    elif act == "KB_ROT":
        if pay == "X":
            KB.rot_x = (KB.rot_x + KB.rot_step) % 360.0
        elif pay == "Y":
            KB.rot_y = (KB.rot_y + KB.rot_step) % 360.0
        else:
            KB.rot_z = (KB.rot_z + KB.rot_step) % 360.0
        ks._update_ghost_transform(context)
        _toast(f"Prop Rot: X={int(KB.rot_x)}° Y={int(KB.rot_y)}° Z={int(KB.rot_z)}°")
    elif act == "KB_ROT_STEP":
        KB.rot_step = 15.0 if KB.rot_step >= 45.0 else 90.0
        _toast(f"Rotation Step: {int(KB.rot_step)}°")
    elif act == "KB_ALIGN_MODE":
        KB.align_world = not KB.align_world
        ks._update_ghost_transform(context)
        _toast("Align: WORLD XYZ (level sideways placement)" if KB.align_world else "Align: SURFACE NORMAL")
    elif act == "KB_PIVOT_MODE":
        KB.pivot_center = not KB.pivot_center
        ks._update_ghost_transform(context)
        _toast("Pivot: CENTER/MID (passes through holes!)" if KB.pivot_center else "Pivot: BASE (flush on wall)")
    elif act == "KB_SINK":
        KB.depth_offset = max(-2.0, min(2.0, round(KB.depth_offset + pay, 2)))
        ks._update_ghost_transform(context)
        _toast(f"Depth Offset: {KB.depth_offset:+.2f}x")
    elif act == "KB_SNAP_DIV":
        order = [1, 2, 4, 0]
        KB.snap_div = order[(order.index(KB.snap_div) + 1) % len(order)] if KB.snap_div in order else 2
        KB.voxel_snap = KB.snap_div > 0
        lbl = {1: "1x Grid", 2: "1/2 Grid", 4: "1/4 Grid", 0: "Free"}.get(KB.snap_div, "1/2 Grid")
        _toast(f"Spacing Snap: {lbl}")
    elif act == "KB_STRETCH":
        ax, d = pay
        if ax == "X":
            KB.stretch_x = max(0.25, min(6.0, round(KB.stretch_x + d, 2)))
        elif ax == "Y":
            KB.stretch_y = max(0.25, min(6.0, round(KB.stretch_y + d, 2)))
        else:
            KB.stretch_z = max(0.25, min(6.0, round(KB.stretch_z + d, 2)))
        ks._update_ghost_transform(context)
        _toast(f"Stretch: W={KB.stretch_x:g} D={KB.stretch_y:g} H={KB.stretch_z:g}")
    elif act == "KB_SIZE":
        KB.scale_mult = max(0.0625, min(64.0, round(KB.scale_mult * (1.25 if pay > 0 else 0.8), 4)))
        ks._update_ghost_transform(context)
        _toast(f"Prop Scale: {KB.scale_mult:g}x ({fmt_grid_size(KB.spawn_size)})")
    elif act == "KB_RST":
        KB.scale_mult = 1.0
        KB.stretch_x = KB.stretch_y = KB.stretch_z = 1.0
        KB.rot_x = KB.rot_y = KB.rot_z = 0.0
        KB.spin_deg = KB.tilt_x_deg = 0.0
        KB.depth_offset = 0.0
        KB.align_world = False
        KB.pivot_center = False
        ks._update_ghost_transform(context)
        _toast("Reset Rotation, Stretch, Pivot & Depth")
    elif act in ("PICK_HW", "PICK_NATURE", "PICK_EXTRA", "PICK_BK"):
        VB_STATE.tool_mode = "KITBASH"
        if act == "PICK_HW":
            KB.selected_kind = "hardware"
            KB.selected_id, KB.selected_label = pay
        elif act == "PICK_NATURE":
            KB.selected_kind = "nature"
            KB.selected_id, KB.selected_label = pay
        elif act == "PICK_EXTRA":
            KB.selected_kind = "extra"
            KB.selected_filepath, KB.selected_id, KB.selected_label = pay
        else:
            KB.selected_kind = "bashkit"
            KB.selected_shard, KB.selected_id, KB.selected_label = pay
        _toast(f"Kitbash Stamp Armed: {KB.selected_label} (Click voxel/floor to place, Q/E spin)")
    elif act == "RUN_FK_TOOL":
        tool_id, lbl = pay
        ks._clear_ghost()
        try:
            if tool_id.startswith("forgekit."):
                from forgekit import workspace as fk_ws
                if not fk_ws.is_ready(context.scene):
                    bpy.ops.forgekit.setup()
            bpy.ops.wm.tool_set_by_id(name=tool_id)
            KB.active_fk_tool = tool_id
            _toast(f"CAD Tool Active: {lbl} — Click in the 3D viewport!")
        except Exception as exc:
            _toast(f"CAD {lbl}: {str(exc)[:48]}")
    elif act == "RUN_FK_OP":
        op_id, lbl = pay
        ks._clear_ghost()
        try:
            mod_name, fn_name = op_id.split(".", 1)
            getattr(getattr(bpy.ops, mod_name), fn_name)("INVOKE_DEFAULT")
            _toast(f"CAD: {lbl}")
        except Exception as exc:
            _toast(f"CAD {lbl}: {str(exc)[:48]}")
    elif act == "RUN_FK_MOD":
        mkind, lbl = pay
        obj = context.active_object
        if obj and obj.type in {"MESH", "CURVE"}:
            try:
                bpy.ops.forgekit.modify(kind=mkind)
                _toast(f"Added {lbl} to {obj.name}")
            except Exception as exc:
                _toast(f"Modifier error: {str(exc)[:44]}")
        else:
            _toast("Select a mesh first to add modifier!")
    elif act == "SET_GEN_FAMILY":
        KB.gen_family = pay
        defaults = {
            "guns": "battle_rifle", "missiles": "ballistic_missile", "mechs": "mech",
            "tanks": "mbt", "ships": "interceptor", "bldgs": "ranch_house",
            "city": "medium", "nature": "ff_oak",
        }
        KB.gen_type = defaults.get(pay, "battle_rifle")
    elif act == "SET_GEN_TYPE":
        KB.gen_type = pay
    elif act == "SET_GEN_SIZE":
        KB.gen_size = pay
    elif act == "GT_SEED":
        KB.gentropolis_seed = max(1, KB.gentropolis_seed + pay)
    elif act == "TOGGLE_RANDOM_SEED":
        KB.random_seed = not KB.random_seed
        _toast(f"Random Seed: {'ON' if KB.random_seed else 'OFF'}")
    elif act == "CYCLE_ZONE":
        KB.save_zone = cjun.ZONES[(cjun.ZONES.index(KB.save_zone) + 1) % len(cjun.ZONES)]
        _toast(f"City Building Zone: {KB.save_zone}")
    elif act == "SAVE_BLDG":
        saved = cjun.save_selection_as_building(context, zone=KB.save_zone)
        _toast(f"Saved -> saved_buildings/{KB.save_zone}/{saved.name}" if saved else "Nothing selected to save!")
    elif act == "CYCLE_FIRE_TYPE":
        KB.unit_fire_type = gunit.FIRE_TYPES[(gunit.FIRE_TYPES.index(KB.unit_fire_type) + 1) % len(gunit.FIRE_TYPES)]
        _toast(f"Godot Fire Type: {KB.unit_fire_type}")
    elif act == "SET_UNIT_HULL":
        ob = bpy.data.objects.get(KB.last_gen_obj_name) if KB.last_gen_obj_name else context.active_object
        if ob and ob.type == "MESH":
            KB.bound_hull_name = ob.name
            if KB.last_gen_obj_name == ob.name:
                KB.last_gen_obj_name = ""
            _toast(f"Locked Hull: {ob.name} — Now generate/select a Weapon & Bind!")
        else:
            _toast("Generate or select a Tank/Mech hull first!")
    elif act == "BIND_WEAPON_HULL":
        hull = bpy.data.objects.get(KB.bound_hull_name) if KB.bound_hull_name else None
        weapon = bpy.data.objects.get(KB.last_gen_obj_name) if KB.last_gen_obj_name else None
        sel_meshes = [o for o in context.selected_objects if o.type == "MESH" and not o.name.startswith("_MKB_")]
        if hull is None and len(sel_meshes) >= 2:
            hull = context.active_object if context.active_object in sel_meshes else sel_meshes[0]
            weapon = next((o for o in sel_meshes if o != hull), None)
        elif hull is not None and (weapon is None or weapon == hull):
            weapon = next((o for o in sel_meshes if o != hull), None)
        if hull is None or weapon is None or hull == weapon:
            _toast("Click 'Set Hull' on your Tank, then generate/select a Weapon & click Bind!")
        else:
            info = gunit.bind_weapon_to_hull(context, hull, weapon, fire_type=KB.unit_fire_type)
            KB.last_gen_obj_name = ""
            _toast(f"Bound {info['weapon']} -> {info['hull']} ({info['pivot']}, {info['fire_type']})")
    elif act == "EXPORT_GODOT_UNIT":
        hull = bpy.data.objects.get(KB.bound_hull_name) if KB.bound_hull_name else context.active_object
        if hull is None:
            _toast("Select or set a Tank/Unit hull first!")
        else:
            res = gunit.export_godot_unit(context, hull, fire_type_override=KB.unit_fire_type)
            _toast(f"Exported Godot Unit -> exports/godot_units/{res['unit_name']}/")
    elif act == "SAVE_GEN_ASSET":
        ob = bpy.data.objects.get(KB.last_gen_obj_name) if KB.last_gen_obj_name else context.active_object
        if ob is None or ob.type != "MESH":
            _toast("Generate or select a mesh first to save!")
        else:
            out_dir = ks.VOXELBASH_ROOT / "exports" / "saved_assets"
            out_dir.mkdir(parents=True, exist_ok=True)
            prefix = f"{KB.gen_family}_{KB.gen_type}"
            seq = len(list(out_dir.glob(f"{prefix}_*.glb"))) + 1
            out_glb = out_dir / f"{prefix}_{seq:03d}.glb"
            while out_glb.exists():
                seq += 1
                out_glb = out_dir / f"{prefix}_{seq:03d}.glb"
            bpy.ops.object.select_all(action="DESELECT")
            ob.select_set(True)
            context.view_layer.objects.active = ob
            bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", use_selection=True)
            KB.last_gen_obj_name = ""
            KB.last_gen_col_name = ""
            _toast(f"Saved -> exports/saved_assets/{out_glb.name}")
    elif act == "RUN_GUIDED_GEN":
        fam, gtype = KB.gen_family, KB.gen_type
        loc = context.scene.cursor.location.copy()
        if KB.last_gen_obj_name:
            prev_ob = bpy.data.objects.get(KB.last_gen_obj_name)
            if prev_ob is not None:
                try:
                    pm = prev_ob.data
                    bpy.data.objects.remove(prev_ob, do_unlink=True)
                    if pm and pm.users == 0:
                        bpy.data.meshes.remove(pm)
                except Exception:
                    pass
            KB.last_gen_obj_name = ""
        if KB.last_gen_col_name:
            prev_col = bpy.data.collections.get(KB.last_gen_col_name)
            if prev_col is not None:
                try:
                    for co in list(prev_col.objects):
                        bpy.data.objects.remove(co, do_unlink=True)
                    bpy.data.collections.remove(prev_col)
                except Exception:
                    pass
            KB.last_gen_col_name = ""

        if KB.random_seed:
            KB.gentropolis_seed = random.randint(1, 99999)
        sd = KB.gentropolis_seed

        REL_SCALE = {
            "pistol": 0.28, "revolver": 0.30, "smg": 0.52, "carbine": 0.78, "shotgun": 0.85,
            "battle_rifle": 1.00, "dmr": 1.12, "lmg": 1.10, "at_launcher": 1.25, "blade": 0.65, "shield": 0.90,
            "rocket_pod": 1.10, "box_launcher": 1.15, "atgm_tube": 1.20, "vls_cells": 1.15,
            "mortar_rack": 1.05, "canister_lrm": 1.20, "ballistic_missile": 0.75, "atgm_round": 0.65,
            "artillery_shell": 0.45, "micro_rocket": 0.40, "suit": 2.10, "mech": 3.50,
            "mbt": 4.20, "tank_destroyer": 4.00, "apc": 3.60, "spg": 4.20, "spaa": 3.80, "atgm": 2.80, "rocket": 3.40,
        }
        base_sz = KB.spawn_size

        if fam == "city":
            c_sz, c_max, c_lbl = cjun.CITY_SIZES.get(gtype, (260, 180, "Med 260m"))
            res = cjun.generate_city_scene(context, seed=sd, size=c_sz, scale_m=1.0, max_buildings=c_max)
            KB.last_gen_col_name = f"City_s{sd}"
            _toast(f"City {c_lbl} s{sd}: {res['road_count']} rds, {res['building_count']} bldgs, {res['parking_lot_count']} lots")
        elif fam == "nature":
            if gtype.startswith("ff_"):
                out_tree = gbr.generate_foliageforge_tree(gtype, seed=sd)
                if out_tree:
                    ob = gbr.spawn_external_mesh(context, out_tree, f"FF_{gtype}_s{sd}", base_sz * 3.0, loc)
                    if ob:
                        KB.last_gen_obj_name = ob.name
                    _toast(f"Generated FoliageForge {gtype} s{sd}!")
            else:
                fn = dict((k, f) for k, _, f in gbr.NATURE_BUILD_GENERATORS).get(gtype)
                if fn:
                    ob = fn(random.Random(sd), scale=1.0, collection=context.scene.collection)
                    ks._normalize_end_to_end(ob, base_sz * 1.5)
                    ob.location = loc
                    KB.last_gen_obj_name = ob.name
                    _toast(f"Generated {ob.name} (Seed {sd})")
        elif fam == "ships":
            out_obj = gbr.generate_paladin_asset(gtype, seed=sd)
            if out_obj:
                sz = base_sz * (6.0 if gtype in ("cruiser", "dreadnought", "space_station") else 4.0)
                ob = gbr.spawn_external_mesh(context, out_obj, f"VL_{gtype}_s{sd}", sz, loc)
                if ob:
                    KB.last_gen_obj_name = ob.name
                    if not KB.bound_hull_name:
                        KB.bound_hull_name = ob.name
                _toast(f"Generated VoidLancer {gtype} s{sd}")
        elif fam == "bldgs":
            out_obj = gbr.generate_gentropolis_building(gtype, seed=sd, detail=0)
            if out_obj:
                ob = gbr.spawn_external_mesh(context, out_obj, f"GT_{gtype}_s{sd}", base_sz * 6.0, loc)
                if ob:
                    KB.last_gen_obj_name = ob.name
                _toast(f"Generated {gtype} s{sd}")
        else:
            sz = base_sz * REL_SCALE.get(gtype, 1.0)
            if fam == "tanks":
                out_obj = gbr.generate_paladin_asset("tank", seed=sd, sub=gtype)
            elif fam == "mechs":
                out_obj = gbr.generate_paladin_asset(gtype, seed=sd)
            else:
                out_obj = gbr.generate_paladin_asset(gtype, seed=sd, cls=KB.gen_size, maker=KB.gen_maker)
            if out_obj:
                ob = gbr.spawn_external_mesh(context, out_obj, f"P3_{gtype}_s{sd}", sz, loc)
                if ob:
                    KB.last_gen_obj_name = ob.name
                    if fam in ("tanks", "mechs") and not KB.bound_hull_name:
                        KB.bound_hull_name = ob.name
                _toast(f"Generated {gtype} s{sd} ({fmt_grid_size(sz)})")
            else:
                _toast(f"Generation failed for {gtype}")
