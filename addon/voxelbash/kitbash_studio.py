"""
VoxelBash Kitbash Studio — Simplified, Visual Thumbnail-Grid Click-to-Snap Mode.

- Clean fullscreen studio viewport matching VoxelBash.
- Right-side collapsible category dock with a scrollable 3-column 3D thumbnail tile grid:
    * Tiny Hardware (14 procedural generators)
    * 150k Discs / Slabs / Blocks / Bars / Rods (real rendered 3D thumbnails + filter chips)
- Per-axis Scale & Stretch controls: Uniform Size + Stretch W(X) / D(Y) / H(Z) + 1:1 Reset,
  with a live 3D stretched bounding-box preview aligned to the hovered voxel surface!
- Voxel-grid alignment (`VoxSnap`), `MX`/`MY` mirror stamping, `Q`/`E` 45° spin, RMB delete,
  `Ctrl+Z` undo, `.glb` export, and 1-click `← Voxels` / `Blender UI` switching.
"""

from __future__ import annotations

import json
import math
import random
import sqlite3
from pathlib import Path

import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader
from bpy_extras import view3d_utils
from mathutils import Euler, Vector

from . import machine_kitbash as mkb
from . import generators_bridge as gbr
from . import city_junction as cjun
from . import godot_unit_export as gunit
from . import thumb_baker
from . import voxel_ops
from . import shapes as vb_shapes
from .state import STATE as VB_STATE, fmt_grid_size

VOXELBASH_ROOT = Path(__file__).resolve().parents[2]
_LOCAL_THUMBS = Path(__file__).resolve().parent / "thumbs"
THUMBS_DIR = _LOCAL_THUMBS if _LOCAL_THUMBS.is_dir() else (VOXELBASH_ROOT / "thumbs")
THUMBS_DIR.mkdir(parents=True, exist_ok=True)
CATALOG_PATH = THUMBS_DIR / "catalog.json"

COL_BG = (0.048, 0.058, 0.082, 0.93)
COL_BORDER = (0.26, 0.38, 0.52, 0.45)
COL_DIVIDER = (0.24, 0.34, 0.48, 0.28)
COL_CYAN = (0.24, 0.88, 1.0, 1.0)
COL_CYAN_SOFT = (0.14, 0.58, 0.76, 0.32)
COL_AMBER = (1.0, 0.70, 0.28, 1.0)
COL_AMBER_SOFT = (0.90, 0.56, 0.18, 0.28)
COL_BTN = (0.10, 0.13, 0.18, 0.88)
COL_BTN_HOV = (0.17, 0.23, 0.32, 0.96)
COL_TILE_BG = (0.08, 0.11, 0.16, 0.94)
COL_TEXT = (0.94, 0.97, 1.0, 1.0)
COL_MUTED = (0.60, 0.69, 0.80, 1.0)

EXTRA_CLASSES = [
    ("buildings", "Buildings (41)"),
    ("mechs", "Mechs (3.6k)"),
    ("weapons", "Weapons (894)"),
    ("vehicles", "Vehicles (150)"),
    ("ships", "Ships (354)"),
    ("foliage", "Foliage (43)"),
]

BASHKIT_CLASSES = [
    ("disc", "Discs (31k)"),
    ("slab", "Slabs (32k)"),
    ("block", "Blocks (30k)"),
    ("bar", "Bars (30k)"),
    ("rod", "Rods (31k)"),
]

FILTER_CHIPS = [
    ("ALL", "All"),
    ("fins", "Fins"),
    ("vents", "Vents"),
    ("studs", "Studs"),
    ("hardware", "HW"),
    ("hex", "Hex"),
    ("bore", "Bore"),
    ("slot", "Slot"),
]

WEAPON_CHIPS = [
    ("ALL", "All"),
    ("pistol", "Pistol"),
    ("rifle", "Rifle"),
    ("mortar", "Mortar"),
    ("launch", "Bazooka"),
    ("heavy", "Auto/HMG"),
    ("melee", "Blade"),
    ("shield", "Shield"),
]


class _KitbashStudioState:
    def __init__(self):
        self.active = False
        self.dock_mode = "parts"  # "parts" | "generators"
        self.open_cat = "hardware"
        self.filter_chip = "ALL"
        self.scroll_row = 0
        self.selected_kind = "hardware"  # "hardware" | "nature" | "bashkit" | "extra"
        self.selected_id = "pipe_flange"
        self.selected_label = "Pipe Flange"
        self.selected_shard = ""
        self.selected_filepath = ""
        self.gentropolis_seed = 1
        self.save_zone = "residential"
        # Guided Generator Wizard state
        self.gen_family = "guns"     # guns | missiles | mechs | tanks | bldgs | city | nature
        self.gen_type = "battle_rifle"
        self.gen_size = "medium"     # small | medium | giant
        self.gen_maker = "old_regime"  # old_regime | corporate | rebel_salvage | industrial
        self.random_seed = True      # Checkbox: pick a fresh random seed on every Generate click
        self.last_gen_obj_name = ""  # Track unsaved preview so rapid-fire Generate deletes it first
        self.last_gen_col_name = ""  # Track unsaved generated city collection
        self.bound_hull_name = ""    # Active Tank/Mech/Hull target for weapon binding
        self.unit_fire_type = "HOMING_MISSILE"
        self.active_fk_tool = ""     # Active ForgeKit WorkSpace Tool id
        # Unified Modeling Left Rail: Voxel Tools + Scene Presets stay active alongside Kitbash!
        self.modeling_tool = "kitbash"  # "voxel" | "kitbash"
        self.voxel_shape_id = "CUBE"
        self.voxel_cut = False
        self.left_rect: tuple[float, float, float, float] = (0, 0, 0, 0)
        # Infinite-recursion Voxel-Matched Scale: effective size = VB_STATE.grid_size * scale_mult
        self.scale_mult = 1.0
        self.stretch_x = 1.0
        self.stretch_y = 1.0
        self.stretch_z = 1.0
        self.rot_x = 0.0
        self.rot_y = 0.0
        self.rot_z = 0.0
        self.rot_step = 90.0         # 90° for crisp sideways/upright alignment, or 15° fine
        self.align_world = False     # False=Surface Normal | True=World XYZ (ignores curved donut normal!)
        self.pivot_center = False    # False=Base Z=0 | True=Mid Center (put rod straight through donut!)
        self.depth_offset = 0.0      # Push into (-) or pull out (+) in spawn_size fractions
        self.snap_div = 2            # 1 (1x), 2 (1/2), 4 (1/4), 0 (Free)
        self.spin_deg = 0.0
        self.tilt_x_deg = 0.0
        self.mirror_x = False
        self.mirror_y = False
        self.voxel_snap = True
        self.bypass_snap = False  # True while holding ALT to smoothly bypass voxel snap
        self.ghost_obj = None
        self.ghost_key = None
        self.toast_text = ""
        self.toast_frames = 0
        self.buttons: list[dict] = []
        self.dock_rect: tuple[float, float, float, float] = (0, 0, 0, 0)
        self.hover_hit: tuple[Vector, Vector] | None = None
        self.mouse = (0, 0)
        self.catalog: dict | None = None
        self.tex_cache: dict[str, object] = {}
        self.db_page_key: tuple | None = None
        self.db_total: int = 0
        self.db_rows: list[dict] = []
        self.pending_thumbs: list[tuple[str, str, str]] = []  # (thumb_name, mesh_filepath, label)
        self.placed_stack: list[list[str]] = []

    @property
    def spawn_size(self) -> float:
        return max(1e-4, float(VB_STATE.grid_size) * float(self.scale_mult))

    @spawn_size.setter
    def spawn_size(self, value: float):
        g = max(1e-4, float(VB_STATE.grid_size))
        self.scale_mult = max(0.0625, min(64.0, float(value) / g))

    def toast(self, msg: str):
        self.toast_text = msg
        self.toast_frames = 90

    def ensure_catalog(self) -> dict:
        if self.catalog is None:
            self.catalog = {
                "hardware": [
                    {"id": k, "label": lbl.split("/")[0].strip(), "thumb": f"hw_{k}.png"}
                    for k, lbl, _ in mkb.GENERATORS
                ],
                "nature": [
                    {"id": k, "label": lbl, "thumb": f"nat_{k}.png"}
                    for k, lbl, _ in gbr.NATURE_BUILD_GENERATORS
                ],
            }
        return self.catalog

    def query_visible_page(self, cat: str, start_idx: int, limit: int) -> tuple[int, list[dict]]:
        """Query ALL ~159k parts live from SQLite (bashkit-150k + Paladin 3 + VoidLancer + FoliageForge)."""
        if cat in ("hardware", "nature"):
            arr = self.ensure_catalog()[cat]
            return len(arr), arr[start_idx : start_idx + limit]

        key = (cat, self.filter_chip, start_idx, limit)
        if self.db_page_key == key:
            return self.db_total, self.db_rows

        db = Path(mkb.DEFAULT_DB_PATH)
        if not db.exists():
            return 0, []

        conn = sqlite3.connect(str(db))
        cur = conn.cursor()

        extra_ids = {c for c, _ in EXTRA_CLASSES}
        if cat in extra_ids:
            clauses = ["cat = ?"]
            params: list[object] = [cat]
            chip = self.filter_chip
            if cat == "weapons" and chip != "ALL":
                if chip == "pistol":
                    clauses.append("(subcat = 'pistol' OR name LIKE '%pistol%')")
                elif chip == "rifle":
                    clauses.append("(subcat IN ('rifle','long_rifle') OR name LIKE '%rifle%')")
                elif chip == "mortar":
                    clauses.append("(subcat IN ('mortar','howitzer') OR name LIKE '%mortar%' OR name LIKE '%howitzer%')")
                elif chip == "launch":
                    clauses.append("(subcat IN ('recoilless','launchers','munitions','agl') OR name LIKE '%atgm%' OR name LIKE '%rocket%' OR name LIKE '%missile%' OR name LIKE '%bazooka%')")
                elif chip == "heavy":
                    clauses.append("(subcat IN ('autocannon','hmg','rotary','flamethrower','gunarm','rivet_driver','canister'))")
                elif chip == "melee":
                    clauses.append("(subcat IN ('blade','hammer','saw','drill','grapple'))")
                elif chip == "shield":
                    clauses.append("(subcat = 'shield' OR name LIKE '%shield%')")
            where_sql = " AND ".join(clauses)
            total = cur.execute(f"SELECT COUNT(*) FROM extra_parts WHERE {where_sql}", params).fetchone()[0]
            raw_rows = cur.execute(
                f"SELECT subcat, name, filepath, ext FROM extra_parts WHERE {where_sql} ORDER BY id LIMIT ? OFFSET ?",
                [*params, limit, start_idx],
            ).fetchall()
            conn.close()
            rows = [
                {
                    "kind": "extra", "subcat": r[0], "name": r[1],
                    "filepath": r[2], "ext": r[3], "thumb": f"ex_{cat}_{r[1]}.png",
                }
                for r in raw_rows
            ]
        else:
            clauses = ["cls = ?"]
            params: list[object] = [cat]
            chip = self.filter_chip
            if chip != "ALL":
                clauses.append("(detail LIKE ? OR neg = ? OR body = ?)")
                params.extend([f"%{chip}%", chip, chip])
            where_sql = " AND ".join(clauses)
            total = cur.execute(f"SELECT COUNT(*) FROM parts WHERE {where_sql}", params).fetchone()[0]
            raw_rows = cur.execute(
                f"SELECT shard, name, body, neg, detail, tris FROM parts "
                f"WHERE {where_sql} ORDER BY idx LIMIT ? OFFSET ?",
                [*params, limit, start_idx],
            ).fetchall()
            conn.close()
            rows = [
                {
                    "kind": "bashkit", "shard": r[0], "name": r[1], "body": r[2], "neg": r[3],
                    "detail": r[4], "tris": r[5], "thumb": f"bk_{r[1]}.png",
                    "filepath": str(Path(mkb.DEFAULT_BASHKIT_ROOT) / "glb" / r[0] / f"{r[1]}.glb"),
                }
                for r in raw_rows
            ]

        self.db_page_key = key
        self.db_total = total
        self.db_rows = rows
        return total, rows

    def get_texture(self, thumb_name: str, mesh_filepath: str = ""):
        if thumb_name in self.tex_cache:
            return self.tex_cache[thumb_name]
        p = THUMBS_DIR / thumb_name
        if not p.exists():
            if mesh_filepath:
                entry = (thumb_name, mesh_filepath, thumb_name)
                if entry not in self.pending_thumbs and len(self.pending_thumbs) < 24:
                    self.pending_thumbs.append(entry)
            return None
        try:
            img = bpy.data.images.load(str(p), check_existing=True)
            img.colorspace_settings.name = "sRGB"
            tex = gpu.texture.from_image(img)
            self.tex_cache[thumb_name] = tex
            return tex
        except Exception:
            self.tex_cache[thumb_name] = None
            return None

    def bake_pending_thumbs(self, max_per_tick: int = 3) -> int:
        """Render up to N missing visible thumbnails (.glb or .obj) on GPUOffScreen and cache to disk."""
        baked = 0
        while self.pending_thumbs and baked < max_per_tick:
            thumb_name, mesh_fp, _ = self.pending_thumbs.pop(0)
            out_png = THUMBS_DIR / thumb_name
            if not out_png.exists():
                try:
                    thumb_baker.render_glb_thumbnail_to_png(Path(mesh_fp), out_png)
                except Exception as exc:
                    print(f"[Kitbash] Thumb render failed for {thumb_name}: {exc}")
                    self.tex_cache[thumb_name] = None
            baked += 1
        return baked


KB_STATE = _KitbashStudioState()
_HUD_HANDLE = None
_VIEW3D_HANDLE = None


def _rounded_pts(x: float, y: float, w: float, h: float, r: float = 6.0, segs: int = 4):
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    if r <= 0.5:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    pts = []
    corners = [
        (x + w - r, y + r, -math.pi * 0.5, 0.0),
        (x + w - r, y + h - r, 0.0, math.pi * 0.5),
        (x + r, y + h - r, math.pi * 0.5, math.pi),
        (x + r, y + r, math.pi, math.pi * 1.5),
    ]
    for cx, cy, a0, a1 in corners:
        for i in range(segs + 1):
            a = a0 + (a1 - a0) * (i / segs)
            pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    return pts


def _draw_rect(shader, x, y, w, h, col, radius: float = 6.0):
    pts = _rounded_pts(x, y, w, h, radius)
    cx, cy = x + w * 0.5, y + h * 0.5
    verts = [(cx, cy)] + pts
    n = len(pts)
    indices = [(0, i + 1, (i + 1) % n + 1) for i in range(n)]
    batch = batch_for_shader(shader, "TRIS", {"pos": verts}, indices=indices)
    shader.bind()
    shader.uniform_float("color", col)
    batch.draw(shader)


def _draw_outline(shader, x, y, w, h, col, radius: float = 6.0):
    pts = _rounded_pts(x, y, w, h, radius)
    pts.append(pts[0])
    batch = batch_for_shader(shader, "LINE_STRIP", {"pos": pts})
    shader.bind()
    shader.uniform_float("color", col)
    batch.draw(shader)


def _draw_divider(shader, x, y, w):
    _draw_rect(shader, x, y, w, 1.0, COL_DIVIDER, radius=0.0)


def _draw_textured_rect(img_shader, tex, x, y, w, h):
    verts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1)]
    batch = batch_for_shader(img_shader, "TRIS", {"pos": verts, "texCoord": uvs}, indices=[(0, 1, 2), (0, 2, 3)])
    img_shader.bind()
    img_shader.uniform_sampler("image", tex)
    batch.draw(img_shader)


def _draw_text(text: str, x: float, y: float, size: int = 11, col=COL_TEXT):
    blf.size(0, size)
    blf.color(0, *col)
    blf.position(0, x, y, 0)
    blf.draw(0, text)


def _btn(shader, bid, label, x, y, w, h, action, payload=None, active=False, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT):
    mx, my = KB_STATE.mouse
    hov = (x <= mx <= x + w) and (y <= my <= y + h)
    bg = accent_soft if active else (COL_BTN_HOV if hov else COL_BTN)
    border = accent if (active or hov) else COL_BORDER
    _draw_rect(shader, x, y, w, h, bg)
    _draw_outline(shader, x, y, w, h, border)
    _draw_text(label, x + 7, y + (h - 10) * 0.5, size=11, col=accent if active else COL_TEXT)
    KB_STATE.buttons.append({"id": bid, "x": x, "y": y, "w": w, "h": h, "action": action, "payload": payload})


def _draw_2d_hud():
    if not KB_STATE.active:
        return
    region = bpy.context.region
    if not region:
        return
    rw, rh = region.width, region.height
    KB_STATE.buttons.clear()

    gpu.state.blend_set("ALPHA")
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    img_shader = gpu.shader.from_builtin("IMAGE")

    # 1. Top Bar (Mode + Transform + Snap + Export)
    bar_h = 40.0
    bar_w = min(rw - 24.0, 1020.0)
    bx = (rw - bar_w) * 0.5
    by = rh - bar_h - 10.0
    _draw_rect(shader, bx, by, bar_w, bar_h, COL_BG)
    _draw_outline(shader, bx, by, bar_w, bar_h, COL_BORDER)

    cx = bx + 8.0
    ty = by + 6.0
    bh = 28.0
    _btn(shader, "back_voxels", "← Voxels", cx, ty, 68, bh, "BACK_VOXELS", None, accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
    cx += 74.0
    _btn(shader, "top_parts", "Kitbash", cx, ty, 62, bh, "SET_DOCK_MODE", "parts", active=(KB_STATE.dock_mode == "parts"), accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
    cx += 66.0
    _btn(shader, "top_gens", "Game Assets", cx, ty, 88, bh, "SET_DOCK_MODE", "generators", active=(KB_STATE.dock_mode == "generators"), accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
    cx += 92.0
    _btn(shader, "top_fk", "Parametric CAD", cx, ty, 102, bh, "SET_DOCK_MODE", "forgekit", active=(KB_STATE.dock_mode == "forgekit"), accent=(0.78, 0.52, 1.0, 1.0), accent_soft=(0.55, 0.30, 0.85, 0.34))
    cx += 110.0

    if KB_STATE.dock_mode == "parts":
        _btn(shader, "spin_45", f"Spin {int(KB_STATE.spin_deg)}°", cx, ty, 66, bh, "SPIN", 45.0)
        cx += 70.0
        _btn(shader, "mir_x", "MX", cx, ty, 28, bh, "MIRROR", "X", active=KB_STATE.mirror_x, accent=(1.0, 0.36, 0.38, 1.0), accent_soft=(0.8, 0.22, 0.24, 0.32))
        cx += 32.0
        _btn(shader, "mir_y", "MY", cx, ty, 28, bh, "MIRROR", "Y", active=KB_STATE.mirror_y, accent=(0.30, 0.92, 0.52, 1.0), accent_soft=(0.2, 0.72, 0.38, 0.32))
        cx += 34.0
        _btn(shader, "vox_snap", "VoxSnap", cx, ty, 58, bh, "VOXEL_SNAP", None, active=KB_STATE.voxel_snap)
        cx += 62.0
    _btn(shader, "undo", "Undo", cx, ty, 44, bh, "UNDO", None)

    rx = bx + bar_w - 8.0
    _btn(shader, "blender_ui", "Blender UI", rx - 74, ty, 74, bh, "BLENDER_UI", None)
    rx -= 78.0
    _btn(shader, "export_glb", ".glb", rx - 44, ty, 44, bh, "EXPORT_GLB", None, accent=(0.32, 0.92, 0.56, 1.0), accent_soft=(0.20, 0.72, 0.42, 0.26))

    # 2. Compact Scale & Stretch Strip (only shown in Kitbash Parts mode so CAD & Game Assets stay clean!)
    if KB_STATE.dock_mode == "parts":
        sbar_h = 34.0
        sbar_w = min(rw - 336.0, 760.0)
        sbx = bx
        sby = by - sbar_h - 8.0
        _draw_rect(shader, sbx, sby, sbar_w, sbar_h, COL_BG, radius=9.0)
        _draw_outline(shader, sbx, sby, sbar_w, sbar_h, COL_BORDER, radius=9.0)

        sx = sbx + 8.0
        sy = sby + 5.0
        sh = 24.0
        # Infinite Voxel Grid Stepper (scales props + wall snap together end-to-end!)
        _btn(shader, "grd_dn", "-", sx, sy, 20, sh, "GRID_STEP", -1, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
        sx += 22
        _draw_text(f"Grid {fmt_grid_size(VB_STATE.grid_size)}", sx + 2, sy + 6, size=11, col=COL_CYAN)
        sx += 72
        _btn(shader, "grd_up", "+", sx, sy, 20, sh, "GRID_STEP", +1, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
        sx += 26

        # Prop Multiplier (1.0x = exact 1-voxel end-to-end size!)
        _btn(shader, "sz_dn", "-", sx, sy, 20, sh, "SIZE", -1)
        sx += 22
        _draw_text(f"{KB_STATE.scale_mult:g}x ({fmt_grid_size(KB_STATE.spawn_size)})", sx + 2, sy + 6, size=11, col=COL_TEXT)
        sx += 88
        _btn(shader, "sz_up", "+", sx, sy, 20, sh, "SIZE", +1)
        sx += 26

        for axis_key, label, val, col_ax in [
            ("X", "W", KB_STATE.stretch_x, (1.0, 0.48, 0.48, 1.0)),
            ("Y", "D", KB_STATE.stretch_y, (0.45, 0.95, 0.58, 1.0)),
            ("Z", "H", KB_STATE.stretch_z, (0.45, 0.78, 1.0, 1.0)),
        ]:
            _btn(shader, f"st_{axis_key}_dn", "-", sx, sy, 20, sh, "STRETCH", (axis_key, -0.25))
            sx += 22
            _draw_text(f"{label}:{val:.2f}x", sx + 2, sy + 6, size=11, col=col_ax)
            sx += 54
            _btn(shader, f"st_{axis_key}_up", "+", sx, sy, 20, sh, "STRETCH", (axis_key, +0.25))
            sx += 26

        _btn(shader, "st_reset", "1:1", sx, sy, 34, sh, "RESET_STRETCH", None, accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)

        # 2b. Persistent Left Voxel & Scene Preset Rail (Voxel tools NEVER go away in Kitbash!)
        lw = 142.0
        lx = 12.0
        ltop = sby - 8.0
        ly_bot = 36.0
        lh = max(240.0, ltop - ly_bot)
        KB_STATE.left_rect = (lx, ly_bot, lw, lh)
        _draw_rect(shader, lx, ly_bot, lw, lh, COL_BG, radius=12.0)
        _draw_outline(shader, lx, ly_bot, lw, lh, COL_BORDER, radius=12.0)

        ly = ltop - 24.0
        _draw_text("VOXEL + PRESETS", lx + 10, ly + 4, size=10, col=COL_CYAN)
        ly -= 24.0
        hw2 = (lw - 20.0) * 0.5
        _btn(shader, "mt_vox", "Voxel", lx + 8, ly, hw2, 22, "SET_MODEL_TOOL", "voxel", active=(KB_STATE.modeling_tool == "voxel"), accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
        _btn(shader, "mt_kb", "Kitbash", lx + 8 + hw2 + 4, ly, hw2, 22, "SET_MODEL_TOOL", "kitbash", active=(KB_STATE.modeling_tool == "kitbash"), accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
        ly -= 24.0
        _btn(shader, "v_cut", "CUT" if KB_STATE.voxel_cut else "SOLID", lx + 8, ly, hw2, 20, "TOGGLE_VOX_CUT", None, active=KB_STATE.voxel_cut, accent=(1.0, 0.36, 0.38, 1.0), accent_soft=(0.8, 0.22, 0.24, 0.32))
        _btn(shader, "v_tomesh", "To Mesh", lx + 8 + hw2 + 4, ly, hw2, 20, "VOX_TO_MESH", None)
        ly -= 24.0
        vox_shapes = [
            ("CUBE", "Cube"), ("SLOPE", "Slope"), ("CORNER", "Corner"), ("CYL", "Cylinder"),
            ("DOME", "Dome"), ("ARCH", "Arch"), ("PIPE", "Pipe"), ("STAIR", "Stair"),
        ]
        for vi, (vsid, vslbl) in enumerate(vox_shapes):
            ci = vi % 2
            vx = lx + 8 + ci * (hw2 + 4)
            _btn(shader, f"vs_{vsid}", vslbl, vx, ly, hw2, 19, "SET_VOX_SHAPE", vsid, active=(KB_STATE.modeling_tool == "voxel" and KB_STATE.voxel_shape_id == vsid), accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
            if ci == 1:
                ly -= 21.0
        ly -= 6.0
        _draw_divider(shader, lx + 10, ly, lw - 20)
        ly -= 18.0
        _draw_text("SCENE PRESETS", lx + 10, ly + 4, size=9, col=COL_MUTED)
        ly -= 22.0
        _btn(shader, "pre_save", "+ Save Preset", lx + 8, ly, lw - 16, 21, "SAVE_VOX_PRESET", None, accent=(0.32, 0.96, 0.56, 1.0), accent_soft=(0.16, 0.68, 0.36, 0.34))
        ly -= 24.0
        prefab_dir = VOXELBASH_ROOT / "prefabs"
        if prefab_dir.is_dir():
            for pf in sorted(prefab_dir.glob("*.glb"))[:8]:
                if ly < ly_bot + 16:
                    break
                sel_p = (KB_STATE.selected_kind == "extra" and KB_STATE.selected_filepath == str(pf))
                _btn(shader, f"pre_{pf.stem}", pf.stem[:14], lx + 8, ly, lw - 16, 19, "LOAD_VOX_PRESET", str(pf), active=sel_p)
                ly -= 21.0
    else:
        KB_STATE.left_rect = (0, 0, 0, 0)

    # 3. Right-Side Glass Studio Dock (wider 300px, rounded corners, generous padding)
    dock_w = 300.0
    dock_x = rw - dock_w - 12.0
    dock_top = by - 10.0
    dock_y = 26.0
    dock_h = max(260.0, dock_top - dock_y)
    KB_STATE.dock_rect = (dock_x, dock_y, dock_w, dock_h)
    _draw_rect(shader, dock_x, dock_y, dock_w, dock_h, COL_BG, radius=12.0)
    _draw_outline(shader, dock_x, dock_y, dock_w, dock_h, COL_BORDER, radius=12.0)

    y = dock_top - 28.0
    # Top 3-Tab Workspace Switcher (Kitbash | Game Assets | CAD)
    tab_w = (dock_w - 24.0) / 3.0
    for ti, (tmode, tlabel, tacc, tsoft) in enumerate([
        ("parts", "Kitbash", COL_CYAN, COL_CYAN_SOFT),
        ("generators", "Game Assets", COL_AMBER, COL_AMBER_SOFT),
        ("forgekit", "CAD", (0.78, 0.52, 1.0, 1.0), (0.55, 0.30, 0.85, 0.34)),
    ]):
        tx_tab = dock_x + 8.0 + ti * (tab_w + 4.0)
        _btn(shader, f"tab_{tmode}", tlabel, tx_tab, y, tab_w, 23, "SET_DOCK_MODE", tmode, active=(KB_STATE.dock_mode == tmode), accent=tacc, accent_soft=tsoft)
    y -= 10.0
    _draw_divider(shader, dock_x + 10.0, y, dock_w - 20.0)
    y -= 20.0

    if KB_STATE.dock_mode == "forgekit":
        pw = (dock_w - 22) * 0.5
        _draw_text("FORGEKIT PARAMETRIC CAD (SKETCHUP)", dock_x + 10, y + 5, size=10, col=(0.82, 0.65, 1.0, 1.0))
        y -= 23.0
        _btn(shader, "fk_setup", "Set Millimetres", dock_x + 8, y, pw, 21, "RUN_FK_OP", ("forgekit.setup", "Millimetre Setup"), accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
        _btn(shader, "fk_sel", "Select Tool", dock_x + 8 + pw + 6, y, pw, 21, "RUN_FK_TOOL", ("builtin.select_box", "Select"), active=(KB_STATE.active_fk_tool == "builtin.select_box"))
        y -= 25.0
        _draw_text("1. Sketch & Push/Pull (Click tool, then viewport):", dock_x + 10, y + 4, size=9, col=COL_CYAN)
        y -= 21.0
        fk_sketch = [
            ("forgekit.tool_rect", "Rectangle"),
            ("forgekit.tool_circle", "Circle"),
            ("forgekit.tool_polygon", "Polygon"),
            ("forgekit.tool_line", "Line"),
            ("forgekit.tool_offset", "Offset"),
            ("forgekit.tool_pushpull", "Push/Pull (P)"),
        ]
        for i, (tool_id, lbl) in enumerate(fk_sketch):
            ci = i % 2
            px = dock_x + 8 + ci * (pw + 6)
            _btn(shader, f"fk_{i}", lbl, px, y, pw, 21, "RUN_FK_TOOL", (tool_id, lbl), active=(KB_STATE.active_fk_tool == tool_id), accent=(0.78, 0.52, 1.0, 1.0), accent_soft=(0.55, 0.30, 0.85, 0.34))
            if ci == 1:
                y -= 23.0
        # Live SketchUp 3-Step Instructor for active ForgeKit tool
        fk_hints = {
            "forgekit.tool_rect": "1. Click corner · 2. Click opposite · Type mm",
            "forgekit.tool_circle": "1. Click centre · 2. Click radius · +/- sides",
            "forgekit.tool_polygon": "1. Click centre · 2. Click corner · +/- sides",
            "forgekit.tool_line": "Click points · Close on 1st point · Type mm",
            "forgekit.tool_offset": "1. Click face · 2. Drag/type mm · Push/Pull",
            "forgekit.tool_pushpull": "1. Click any mesh face · 2. Drag or type mm",
        }
        hint_line = fk_hints.get(KB_STATE.active_fk_tool, "Pick a Sketch tool above, then click in viewport")
        _draw_text(hint_line, dock_x + 10, y + 3, size=9, col=COL_AMBER)
        y -= 16.0
        y -= 4.0
        _draw_text("2. Parametric Modifiers (forgekit.modify):", dock_x + 10, y + 4, size=10, col=COL_AMBER)
        y -= 21.0
        fk_mods = [
            ("bevel", "Bevel"),
            ("array", "Array"),
            ("mirror", "Mirror"),
            ("solidify", "Shell"),
            ("subdivide", "Smooth"),
            ("twist", "Twist"),
            ("bend", "Bend"),
            ("taper", "Taper"),
        ]
        for i, (mkind, lbl) in enumerate(fk_mods):
            ci = i % 2
            px = dock_x + 8 + ci * (pw + 6)
            _btn(shader, f"fkm_{mkind}", lbl, px, y, pw, 20, "RUN_FK_MOD", (mkind, lbl), accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
            if ci == 1:
                y -= 22.0
        y -= 4.0
        _draw_text("3. Parts & Volumetric Merge:", dock_x + 10, y + 4, size=10, col=COL_MUTED)
        y -= 21.0
        fk_parts = [
            ("forgekit.bracket", "L-Bracket"),
            ("forgekit.import_svg", "SVG Solid"),
            ("forgekit.merge", "Merge Sel."),
            ("forgekit.rebuild", "Rebuild Merge"),
        ]
        for i, (op_id, lbl) in enumerate(fk_parts):
            ci = i % 2
            px = dock_x + 8 + ci * (pw + 6)
            _btn(shader, f"fkp_{i}", lbl, px, y, pw, 20, "RUN_FK_OP", (op_id, lbl))
            if ci == 1:
                y -= 22.0
        y -= 4.0
        # Live ForgeKit Parametric Recipe readout for selected part
        ob = bpy.context.active_object
        _draw_text(f"Selected: {ob.name[:22] if ob else 'None (Click mesh)'}", dock_x + 10, y + 4, size=10, col=COL_TEXT)
        y -= 16.0
        if ob is not None:
            try:
                from forgekit.core import recipe as fk_recipe
                rec = fk_recipe.load(ob)
                if rec:
                    _draw_text(f"Recipe: {rec.get('kind','')}/{rec.get('id','')}", dock_x + 10, y + 4, size=9, col=COL_CYAN)
                    y -= 14.0
                    for rk, rv in list(rec.get("params", {}).items())[:4]:
                        if rk not in ("points", "svg") and y > dock_y + 20:
                            _draw_text(f"  {rk} = {rv}", dock_x + 10, y + 4, size=9, col=COL_MUTED)
                            y -= 13.0
            except Exception:
                pass
        if y > dock_y + 24:
            _draw_text("Tip: Type mm, Ctrl=1mm, Enter=OK, P=PushPull", dock_x + 8, dock_y + 8, size=9, col=COL_MUTED)

    elif KB_STATE.dock_mode == "generators":
        pw = (dock_w - 22) * 0.5
        _draw_text("STEP 1 · PICK GENERATOR FAMILY", dock_x + 10, y + 5, size=10, col=COL_CYAN)
        y -= 22.0
        fams = [
            ("guns", "Guns"), ("missiles", "Missiles"), ("mechs", "Mechs"), ("tanks", "Tanks"),
            ("ships", "Ships"), ("bldgs", "Buildings"), ("city", "City"), ("nature", "Nature"),
        ]
        fw = (dock_w - 28.0) / 4.0
        for fi, (fid, flbl) in enumerate(fams):
            ci = fi % 4
            fx = dock_x + 8.0 + ci * (fw + 4.0)
            _btn(shader, f"gf_{fid}", flbl, fx, y, fw, 20, "SET_GEN_FAMILY", fid, active=(KB_STATE.gen_family == fid), accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
            if ci == 3 or fi == len(fams) - 1:
                y -= 23.0
        y -= 4.0

        # Step 2 · Pick Exact Type
        _draw_text("STEP 2 · PICK TYPE", dock_x + 10, y + 4, size=10, col=COL_CYAN)
        y -= 22.0
        type_map = {
            "guns": [
                ("pistol", "Pistol"), ("revolver", "Revolver"), ("smg", "SMG"),
                ("carbine", "Carbine"), ("battle_rifle", "Battle Rifle"), ("dmr", "DMR Sniper"),
                ("lmg", "LMG"), ("shotgun", "Shotgun"), ("at_launcher", "Bazooka"),
                ("blade", "Blade"), ("shield", "Shield"),
            ],
            "missiles": [
                ("ballistic_missile", "Ballistic Msl"), ("atgm_round", "ATGM Round"),
                ("artillery_shell", "Mortar Shell"), ("micro_rocket", "Micro Rocket"),
                ("rocket_pod", "Rocket Pod"), ("box_launcher", "Box Launcher"),
                ("atgm_tube", "ATGM Tube"), ("vls_cells", "VLS Pack"),
                ("mortar_rack", "Mortar Rack"), ("canister_lrm", "LRM Canister"),
            ],
            "mechs": [
                ("mech", "Full Mech"), ("suit", "Power Armor"),
            ],
            "tanks": [
                ("mbt", "Heavy MBT"), ("tank_destroyer", "Tank Destr."),
                ("apc", "Heavy APC"), ("spg", "Artillery SPG"),
                ("spaa", "Anti-Air SPAA"), ("atgm", "ATGM 4x4"), ("rocket", "Rocket Truck"),
            ],
            "ships": [
                ("interceptor", "Interceptor"), ("fighter", "Fighter"),
                ("gunship", "Gunship"), ("corvette", "Corvette"),
                ("frigate", "Frigate"), ("destroyer", "Destroyer"),
                ("cruiser", "Cruiser"), ("dreadnought", "Dreadnought"),
                ("space_station", "Space Station"),
            ],
            "bldgs": list(gbr.GENTROPOLIS_ARCHETYPES),
            "city": [
                ("small", "Small 160m"), ("medium", "Med 260m"),
                ("large", "Large 400m"), ("mega", "Mega 600m"),
            ],
            "nature": [
                ("ff_oak", "FF Oak Tree"), ("ff_spruce", "FF Spruce"),
                ("ff_pine", "FF Pine"), ("ff_birch", "FF Birch"),
            ] + [(gid, glbl) for gid, glbl, _ in gbr.NATURE_BUILD_GENERATORS[:6]],
        }
        tlist = type_map.get(KB_STATE.gen_family, [])
        for ti, (tid, tlbl) in enumerate(tlist):
            ci = ti % 2
            px = dock_x + 8 + ci * (pw + 6)
            _btn(shader, f"gtp_{tid}", tlbl[:14], px, y, pw, 20, "SET_GEN_TYPE", tid, active=(KB_STATE.gen_type == tid))
            if ci == 1 or ti == len(tlist) - 1:
                y -= 22.0
        y -= 6.0

        # Step 3 · Options (Size, Maker, Seed, or City Save Zone)
        _draw_text("STEP 3 · OPTIONS & SEED", dock_x + 10, y + 4, size=10, col=COL_CYAN)
        y -= 22.0
        if KB_STATE.gen_family in ("guns", "missiles"):
            sw3 = (dock_w - 24.0) / 3.0
            for si, (sid, slbl) in enumerate([("small", "Small"), ("medium", "Medium"), ("giant", "Giant")]):
                _btn(shader, f"gsz_{sid}", slbl, dock_x + 8 + si * (sw3 + 4), y, sw3, 19, "SET_GEN_SIZE", sid, active=(KB_STATE.gen_size == sid))
            y -= 22.0
            mw2 = (dock_w - 22.0) * 0.5
            for mi, (mid, mlbl) in enumerate([("old_regime", "Regime"), ("corporate", "Meridian"), ("rebel_salvage", "Salvage"), ("industrial", "Works")]):
                ci = mi % 2
                _btn(shader, f"gmk_{mid}", mlbl, dock_x + 8 + ci * (mw2 + 6), y, mw2, 19, "SET_GEN_MAKER", mid, active=(KB_STATE.gen_maker == mid), accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
                if ci == 1:
                    y -= 22.0
        elif KB_STATE.gen_family == "city":
            _btn(shader, "save_bldg", f"Save Sel. -> {KB_STATE.save_zone.upper()}", dock_x + 8, y, dock_w - 46, 21, "SAVE_BLDG", None, accent=COL_CYAN, accent_soft=COL_CYAN_SOFT)
            _btn(shader, "cyc_zone", "Z", dock_x + dock_w - 32, y, 24, 21, "CYCLE_ZONE", None, accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
            y -= 24.0

        # Seed row + [✓] Random checkbox
        _btn(shader, "gt_sd_dn", "-", dock_x + 8, y, 24, 21, "GT_SEED", -1, accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
        _draw_text(f"Seed:{KB_STATE.gentropolis_seed}", dock_x + 36, y + 5, size=10, col=COL_TEXT)
        _btn(shader, "gt_sd_up", "+", dock_x + 112, y, 24, 21, "GT_SEED", +1, accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
        chk_lbl = "[✓] Random" if KB_STATE.random_seed else "[ ] Random"
        _btn(
            shader, "gt_sd_chk", chk_lbl, dock_x + 142, y, dock_w - 150, 21,
            "TOGGLE_RANDOM_SEED", None, active=KB_STATE.random_seed,
            accent=COL_CYAN, accent_soft=COL_CYAN_SOFT,
        )
        y -= 34.0

        # Step 4 · RAPID ITERATE GENERATE + SERIALIZED SAVE BUTTONS!
        gen_w = (dock_w - 22.0) * 0.60
        sav_w = (dock_w - 22.0) * 0.40
        _btn(
            shader, "gen_go", "★  GENERATE", dock_x + 8, y, gen_w, 30,
            "RUN_GUIDED_GEN", None, active=True,
            accent=(0.32, 0.96, 0.56, 1.0), accent_soft=(0.16, 0.68, 0.36, 0.45),
        )
        _btn(
            shader, "gen_save", "SAVE .GLB", dock_x + 8 + gen_w + 6, y, sav_w, 30,
            "SAVE_GEN_ASSET", None,
            accent=COL_CYAN, accent_soft=COL_CYAN_SOFT,
        )
        y -= 18.0
        _draw_text("Generate replaces preview & bumps seed · Save keeps", dock_x + 10, y, size=9, col=COL_MUTED)
        y -= 12.0
        _draw_divider(shader, dock_x + 10.0, y, dock_w - 20.0)
        y -= 18.0
        hull_lbl = KB_STATE.bound_hull_name[:16] if KB_STATE.bound_hull_name else "Auto/Selected"
        _draw_text(f"GODOT UNIT RIG · Hull: {hull_lbl}", dock_x + 10, y + 4, size=9, col=COL_CYAN)
        y -= 21.0
        _btn(shader, "u_ft", f"Fire: {KB_STATE.unit_fire_type[:12]}", dock_x + 8, y, pw, 20, "CYCLE_FIRE_TYPE", None, accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
        _btn(shader, "u_sethull", "Set Hull", dock_x + 8 + pw + 6, y, pw, 20, "SET_UNIT_HULL", None)
        y -= 23.0
        _btn(shader, "u_bind", "Bind Weapon -> Hull", dock_x + 8, y, pw, 22, "BIND_WEAPON_HULL", None, accent=(0.78, 0.52, 1.0, 1.0), accent_soft=(0.55, 0.30, 0.85, 0.34))
        _btn(shader, "u_exp", "Export Godot Unit", dock_x + 8 + pw + 6, y, pw, 22, "EXPORT_GODOT_UNIT", None, accent=(0.32, 0.96, 0.56, 1.0), accent_soft=(0.16, 0.68, 0.36, 0.36))
    else:
        _draw_text("PARTS BIN (~159k PARTS · SCROLL)", dock_x + 10, y + 5, size=10, col=COL_MUTED)
        y -= 24.0

        # Collapsible Category Header Bar (Compact 2-col pills with exact counts)
        all_cats = [("hardware", "Hardware (14)"), ("nature", "Nature/Bldg (8)")] + list(EXTRA_CLASSES) + list(BASHKIT_CLASSES)
        pill_w = (dock_w - 22) * 0.5
        for idx_c, (cid, ctitle) in enumerate(all_cats):
            col_i = idx_c % 2
            px = dock_x + 8 + col_i * (pill_w + 6)
            is_open = KB_STATE.open_cat == cid
            prefix = "▼ " if is_open else "▶ "
            _btn(shader, f"cat_{cid}", prefix + ctitle, px, y, pill_w, 20, "TOGGLE_CAT", cid, active=is_open)
            if col_i == 1:
                y -= 23.0
        y -= 4.0

        # Filter Chips for bashkit-150k categories OR Paladin 3 Weapons sub-categories!
        bk_ids = {c for c, _ in BASHKIT_CLASSES}
        active_chips = FILTER_CHIPS if KB_STATE.open_cat in bk_ids else (WEAPON_CHIPS if KB_STATE.open_cat == "weapons" else None)
        if active_chips:
            chip_w = (dock_w - 28) / 4.0
            for idx_f, (fid, flabel) in enumerate(active_chips):
                ci = idx_f % 4
                fx = dock_x + 8 + ci * (chip_w + 4)
                _btn(shader, f"flt_{fid}", flabel, fx, y, chip_w, 18, "SET_FILTER", fid, active=(KB_STATE.filter_chip == fid), accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
                if ci == 3:
                    y -= 21.0
            y -= 3.0

        # Scrollable 3-Column Visual Thumbnail Tile Grid
        if KB_STATE.open_cat:
            cols = 3
            gap = 6.0
            tile_s = (dock_w - 16.0 - gap * (cols - 1)) / cols
            avail_h = max(tile_s, y - (dock_y + 28.0))
            vis_rows = max(1, int(avail_h // (tile_s + gap)))
            start_idx = KB_STATE.scroll_row * cols
            total_count, page_items = KB_STATE.query_visible_page(KB_STATE.open_cat, start_idx, vis_rows * cols)
            total_rows = max(1, (total_count + cols - 1) // cols)
            max_scroll = max(0, total_rows - vis_rows)
            if KB_STATE.scroll_row > max_scroll:
                KB_STATE.scroll_row = max_scroll
                start_idx = KB_STATE.scroll_row * cols
                total_count, page_items = KB_STATE.query_visible_page(KB_STATE.open_cat, start_idx, vis_rows * cols)

            _draw_text(f"{total_count:,} · r.{KB_STATE.scroll_row + 1}/{total_rows}", dock_x + 8, y + 4, size=10, col=COL_MUTED)
            if max_scroll > 0:
                _btn(shader, "scr_up", "▲", dock_x + dock_w - 94, y, 20, 18, "SCROLL", -1)
                _btn(shader, "scr_dn", "▼", dock_x + dock_w - 72, y, 20, 18, "SCROLL", +1)
                _btn(shader, "scr_jup", "+50", dock_x + dock_w - 48, y, 40, 18, "SCROLL", +50, accent=COL_AMBER, accent_soft=COL_AMBER_SOFT)
            y -= 6.0

            mx, my = KB_STATE.mouse
            for local_i, item in enumerate(page_items):
                r_i = local_i // cols
                c_i = local_i % cols
                tx = dock_x + 8.0 + c_i * (tile_s + gap)
                ty_tile = y - (r_i + 1) * tile_s - r_i * gap
                if ty_tile < dock_y + 6.0:
                    break

                cat = KB_STATE.open_cat
                is_hw = cat == "hardware"
                is_nat = cat == "nature"
                is_extra = item.get("kind") == "extra"
                item_id = item["id"] if (is_hw or is_nat) else item["name"]
                item_lbl = item["label"] if (is_hw or is_nat) else (item["name"][:11] if is_extra else f"{item.get('body','')[:5]}·{item.get('neg','')[:5]}")
                expected_kind = "hardware" if is_hw else ("nature" if is_nat else ("extra" if is_extra else "bashkit"))
                sel = (KB_STATE.selected_kind == expected_kind and KB_STATE.selected_id == item_id)
                hov = (tx <= mx <= tx + tile_s) and (ty_tile <= my <= ty_tile + tile_s)

                _draw_rect(shader, tx, ty_tile, tile_s, tile_s, COL_CYAN_SOFT if sel else (COL_BTN_HOV if hov else COL_TILE_BG))
                tex = KB_STATE.get_texture(item.get("thumb", ""), mesh_filepath=item.get("filepath", ""))
                if tex is not None:
                    pad = 4.0
                    _draw_textured_rect(img_shader, tex, tx + pad, ty_tile + 13.0, tile_s - pad * 2, tile_s - 16.0)
                else:
                    _draw_text("...", tx + tile_s * 0.42, ty_tile + tile_s * 0.52, size=11, col=COL_MUTED)
                _draw_outline(shader, tx, ty_tile, tile_s, tile_s, COL_CYAN if (sel or hov) else COL_BORDER)
                _draw_text(item_lbl[:11], tx + 4, ty_tile + 3, size=9, col=COL_CYAN if sel else COL_TEXT)

                if is_hw:
                    KB_STATE.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_HW", "payload": (item_id, item["label"])})
                elif is_nat:
                    KB_STATE.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_NATURE", "payload": (item_id, item["label"])})
                elif is_extra:
                    KB_STATE.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_EXTRA", "payload": (item["filepath"], item_id, item_lbl)})
                else:
                    KB_STATE.buttons.append({"id": f"tile_{item_id}", "x": tx, "y": ty_tile, "w": tile_s, "h": tile_s, "action": "PICK_BK", "payload": (item["shard"], item_id, item_lbl)})

    # Bottom hint + toast
    _draw_text("LMB: Place | RMB: Del | R/Q/E: Spin | T: Tilt 90° | [/] or +/- or Shift+Wheel: Scale | Hold ALT: Free (Bypass Snap) | MMB: Orbit", 14, 14, size=10, col=COL_MUTED)
    if KB_STATE.toast_frames > 0:
        _draw_text(KB_STATE.toast_text, 14, 32, size=12, col=COL_CYAN)
        KB_STATE.toast_frames -= 1

    gpu.state.blend_set("NONE")


def _get_ghost_material(free_mode: bool = False):
    name = "_MKB_Ghost_Amber" if free_mode else "_MKB_Ghost_Cyan"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            col = (1.0, 0.68, 0.22, 1.0) if free_mode else (0.20, 0.88, 1.0, 1.0)
            bsdf.inputs["Base Color"].default_value = col
            bsdf.inputs["Roughness"].default_value = 0.25
            bsdf.inputs["Alpha"].default_value = 0.42
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = col
                bsdf.inputs["Emission Strength"].default_value = 0.45
    return mat


def _clear_ghost():
    obj = KB_STATE.ghost_obj
    KB_STATE.ghost_obj = None
    KB_STATE.ghost_key = None
    if obj is not None:
        try:
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        except Exception:
            pass
    # Also sweep any orphan ghost object by name
    orphan = bpy.data.objects.get("_MKB_GHOST_PREVIEW")
    if orphan is not None:
        try:
            bpy.data.objects.remove(orphan, do_unlink=True)
        except Exception:
            pass


def _normalize_end_to_end(obj, target_size_m: float):
    """Normalize a procedural mesh so its largest dimension equals exact target_size_m and base rests at Z=0."""
    if obj is None or obj.type != "MESH" or not obj.data.vertices:
        return
    pts = [v.co for v in obj.data.vertices]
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


def _ensure_ghost_mesh(context):
    """Build or reuse a live translucent 3D mesh ghost of the currently selected part."""
    key = (KB_STATE.selected_kind, KB_STATE.selected_id, KB_STATE.selected_shard, KB_STATE.selected_filepath)
    if KB_STATE.ghost_obj is not None and KB_STATE.ghost_key == key:
        try:
            _ = KB_STATE.ghost_obj.name
            return KB_STATE.ghost_obj
        except ReferenceError:
            KB_STATE.ghost_obj = None

    _clear_ghost()
    obj = None
    try:
        if KB_STATE.selected_kind == "hardware":
            rng = random.Random(42)
            fn = dict((k, f) for k, _, f in mkb.GENERATORS)[KB_STATE.selected_id]
            obj = fn(rng, scale=1.0, collection=context.scene.collection, mark_asset=False)
            _normalize_end_to_end(obj, 1.0)
        elif KB_STATE.selected_kind == "nature":
            rng = random.Random(42)
            fn = dict((k, f) for k, _, f in gbr.NATURE_BUILD_GENERATORS)[KB_STATE.selected_id]
            obj = fn(rng, scale=1.0, collection=context.scene.collection, mark_asset=False)
            _normalize_end_to_end(obj, 1.0)
        elif KB_STATE.selected_kind == "extra":
            obj = gbr.spawn_external_mesh(
                context, Path(KB_STATE.selected_filepath), "_MKB_GHOST_PREVIEW",
                1.0, Vector((0, 0, 0)), collection=context.scene.collection, apply_mat=False,
            )
        else:
            glb_path = Path(mkb.DEFAULT_BASHKIT_ROOT) / "glb" / KB_STATE.selected_shard / f"{KB_STATE.selected_id}.glb"
            obj = mkb._spawn_bashkit_glb(
                context, glb_path, "_MKB_GHOST_PREVIEW", 1.0,
                Vector((0, 0, 0)), apply_mat=False, mark_asset=False, collection=context.scene.collection,
            )
    except Exception as exc:
        print("[Kitbash] Ghost build warning:", exc)
        return None

    if obj is None:
        return None

    obj.name = "_MKB_GHOST_PREVIEW"
    obj.hide_select = True
    obj.show_wire = True
    obj.data.materials.clear()
    obj.data.materials.append(_get_ghost_material(KB_STATE.bypass_snap))
    KB_STATE.ghost_obj = obj
    KB_STATE.ghost_key = key
    return obj


def _compute_prop_quat_and_loc(pos: Vector, normal: Vector, local_h_z: float):
    """Unified 3-axis rotation, World/Surface alignment, Mid/Base pivot, and Depth Sink math."""
    from mathutils import Quaternion
    q_base = Quaternion() if KB_STATE.align_world else normal.normalized().to_track_quat("Z", "Y")
    q_user = Euler((
        math.radians(KB_STATE.rot_x + KB_STATE.tilt_x_deg),
        math.radians(KB_STATE.rot_y),
        math.radians(KB_STATE.rot_z + KB_STATE.spin_deg),
    ), "XYZ").to_quaternion()
    q_final = q_base @ q_user
    loc = pos + normal.normalized() * (KB_STATE.depth_offset * KB_STATE.spawn_size)
    if KB_STATE.pivot_center:
        loc = loc - (q_final @ Vector((0.0, 0.0, local_h_z * 0.5)))
    return q_final, loc


def _update_ghost_transform(context):
    obj = _ensure_ghost_mesh(context)
    if obj is None:
        return
    if KB_STATE.hover_hit is None:
        obj.hide_viewport = True
        return
    pos, normal = KB_STATE.hover_hit
    obj.hide_viewport = False
    s = KB_STATE.spawn_size
    hz = max(v.co.z for v in obj.data.vertices) * s * KB_STATE.stretch_z if obj.data.vertices else s
    q_final, loc = _compute_prop_quat_and_loc(pos, normal, hz)
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = q_final
    obj.scale = (s * KB_STATE.stretch_x, s * KB_STATE.stretch_y, s * KB_STATE.stretch_z)
    obj.location = loc
    want_mat = _get_ghost_material(KB_STATE.bypass_snap)
    if not obj.data.materials or obj.data.materials[0] != want_mat:
        obj.data.materials.clear()
        obj.data.materials.append(want_mat)


def _draw_3d_snap_cursor():
    if not KB_STATE.active or KB_STATE.hover_hit is None:
        return
    pos, normal = KB_STATE.hover_hit
    n = normal.normalized()
    up = Vector((0, 0, 1)) if abs(n.z) < 0.95 else Vector((1, 0, 0))
    t1 = n.cross(up).normalized()
    t2 = n.cross(t1).normalized()
    r = KB_STATE.spawn_size * 0.45 * max(KB_STATE.stretch_x, KB_STATE.stretch_y)

    ring = []
    segs = 28
    for i in range(segs + 1):
        ang = (2.0 * math.pi * i) / segs
        p = pos + n * 0.003 + (t1 * math.cos(ang) + t2 * math.sin(ang)) * r
        ring.append((p.x, p.y, p.z))

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")
    gpu.state.line_width_set(2.0)
    batch = batch_for_shader(shader, "LINE_STRIP", {"pos": ring})
    shader.bind()
    shader.uniform_float("color", COL_AMBER if KB_STATE.bypass_snap else COL_CYAN)
    batch.draw(shader)

    stem_tip = pos + n * max(1e-4, KB_STATE.spawn_size * KB_STATE.stretch_z * 1.1)
    batch2 = batch_for_shader(shader, "LINES", {"pos": [(pos.x, pos.y, pos.z), (stem_tip.x, stem_tip.y, stem_tip.z)]})
    shader.uniform_float("color", COL_AMBER)
    batch2.draw(shader)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set("NONE")


def _snap_to_voxel_grid(pos: Vector, normal: Vector) -> Vector:
    if not KB_STATE.voxel_snap or KB_STATE.bypass_snap or KB_STATE.snap_div <= 0:
        return pos
    # Infinite-recursion wall snap using user-selected spacing divisor (1x, 1/2, 1/4)!
    step = max(1e-5, float(getattr(VB_STATE, "grid_size", 1.0)) / float(KB_STATE.snap_div))
    n = normal.normalized()
    ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
    sx = pos.x if (ax >= ay and ax >= az) else round(pos.x / step) * step
    sy = pos.y if (ay > ax and ay >= az) else round(pos.y / step) * step
    sz = pos.z if (az > ax and az > ay) else round(pos.z / step) * step
    return Vector((sx, sy, sz))


def _raycast_surface(context, mx, my):
    region = context.region
    rv3d = context.region_data
    if not region or not rv3d:
        return None
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my))
    # Temporarily hide the ghost mesh so we never raycast against our own ghost!
    ghost = KB_STATE.ghost_obj
    was_vis = False
    if ghost is not None:
        try:
            was_vis = not ghost.hide_viewport
            ghost.hide_viewport = True
        except ReferenceError:
            KB_STATE.ghost_obj = None
            ghost = None
    depsgraph = context.evaluated_depsgraph_get()
    hit, loc, norm, _idx, obj, _mat = context.scene.ray_cast(depsgraph, origin, direction)
    if ghost is not None and was_vis:
        try:
            ghost.hide_viewport = False
        except ReferenceError:
            pass
    if hit and obj is not None:
        n = norm.normalized()
        return (_snap_to_voxel_grid(loc, n), n, obj)
    if abs(direction.z) > 1e-5:
        t = -origin.z / direction.z
        if t > 0.0:
            p = origin + direction * t
            n = Vector((0.0, 0.0, 1.0))
            return (_snap_to_voxel_grid(Vector((p.x, p.y, 0.0)), n), n, None)
    return None


def _align_and_stretch_obj(obj, pos: Vector, normal: Vector, spin_deg: float):
    hz = max(v.co.z for v in obj.data.vertices) * KB_STATE.stretch_z if (obj.data and obj.data.vertices) else KB_STATE.spawn_size
    q_final, loc = _compute_prop_quat_and_loc(pos, normal, hz)
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = q_final
    obj.scale = (KB_STATE.stretch_x, KB_STATE.stretch_y, KB_STATE.stretch_z)
    obj.location = loc


def _stamp_selected_part(context, pos: Vector, normal: Vector):
    col = bpy.data.collections.get("Kitbash_Placed")
    if col is None:
        col = bpy.data.collections.new("Kitbash_Placed")
        context.scene.collection.children.link(col)

    mat = mkb._get_or_create_kitbash_mat()
    targets = [(pos, normal)]
    if KB_STATE.mirror_x and abs(pos.x) > 0.01:
        targets.append((Vector((-pos.x, pos.y, pos.z)), Vector((-normal.x, normal.y, normal.z))))
    if KB_STATE.mirror_y and abs(pos.y) > 0.01:
        extra = [(Vector((p.x, -p.y, p.z)), Vector((n.x, -n.y, n.z))) for p, n in targets]
        targets.extend(extra)

    placed_names = []
    for t_pos, t_norm in targets:
        obj = None
        if KB_STATE.selected_kind == "hardware":
            rng = random.Random(random.randint(1, 999999))
            fn = dict((k, f) for k, _, f in mkb.GENERATORS)[KB_STATE.selected_id]
            obj = fn(rng, scale=1.0, collection=col, material=mat, mark_asset=True)
            _normalize_end_to_end(obj, KB_STATE.spawn_size)
        elif KB_STATE.selected_kind == "nature":
            rng = random.Random(random.randint(1, 999999))
            fn = dict((k, f) for k, _, f in gbr.NATURE_BUILD_GENERATORS)[KB_STATE.selected_id]
            obj = fn(rng, scale=1.0, collection=col, mark_asset=True)
            _normalize_end_to_end(obj, KB_STATE.spawn_size)
        elif KB_STATE.selected_kind == "extra":
            obj = gbr.spawn_external_mesh(
                context, Path(KB_STATE.selected_filepath), KB_STATE.selected_id,
                KB_STATE.spawn_size, t_pos, collection=col, apply_mat=False,
            )
        else:
            glb_path = Path(mkb.DEFAULT_BASHKIT_ROOT) / "glb" / KB_STATE.selected_shard / f"{KB_STATE.selected_id}.glb"
            obj = mkb._spawn_bashkit_glb(
                context, glb_path, KB_STATE.selected_id, KB_STATE.spawn_size,
                t_pos, apply_mat=True, mark_asset=True, collection=col,
            )
        if obj is not None:
            _align_and_stretch_obj(obj, t_pos, t_norm, KB_STATE.spin_deg)
            placed_names.append(obj.name)

    if placed_names:
        KB_STATE.placed_stack.append(placed_names)
        KB_STATE.toast(f"Stamped {KB_STATE.selected_label} ({len(placed_names)}x)")


def stop_kitbash_session():
    global _HUD_HANDLE, _VIEW3D_HANDLE
    KB_STATE.active = False
    KB_STATE.hover_hit = None
    KB_STATE.bypass_snap = False
    _clear_ghost()
    if _HUD_HANDLE is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_HUD_HANDLE, "WINDOW")
        except Exception:
            pass
        _HUD_HANDLE = None
    if _VIEW3D_HANDLE is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_VIEW3D_HANDLE, "WINDOW")
        except Exception:
            pass
        _VIEW3D_HANDLE = None


class VOXELBASH_OT_KitbashStudio(bpy.types.Operator):
    """Simplified visual thumbnail-grid Kitbash Studio mode."""
    bl_idname = "voxelbash.kitbash_studio"
    bl_label = "Enter Kitbash 150k Studio"

    def _hit_button(self, mx, my):
        for b in KB_STATE.buttons:
            if b["x"] <= mx <= b["x"] + b["w"] and b["y"] <= my <= b["y"] + b["h"]:
                return b
        return None

    def _in_dock(self, mx, my):
        dx, dy, dw, dh = KB_STATE.dock_rect
        if (dx <= mx <= dx + dw) and (dy <= my <= dy + dh):
            return True
        lx, ly, lw, lh = KB_STATE.left_rect
        if lw > 0 and (lx <= mx <= lx + lw) and (ly <= my <= ly + lh):
            return True
        return False

    def invoke(self, context, event):
        global _HUD_HANDLE, _VIEW3D_HANDLE
        if KB_STATE.active:
            return {"CANCELLED"}
        KB_STATE.active = True
        KB_STATE.ensure_catalog()
        voxel_ops.apply_clean_viewport_ui(context, True, toggle_fullscreen=False)
        area = context.area
        if area and area.type == "VIEW_3D" and area.spaces.active:
            area.spaces.active.overlay.show_floor = True
            area.spaces.active.overlay.show_axis_x = True
            area.spaces.active.overlay.show_axis_y = True

        _VIEW3D_HANDLE = bpy.types.SpaceView3D.draw_handler_add(_draw_3d_snap_cursor, (), "WINDOW", "POST_VIEW")
        _HUD_HANDLE = bpy.types.SpaceView3D.draw_handler_add(_draw_2d_hud, (), "WINDOW", "POST_PIXEL")
        self._thumb_timer = context.window_manager.event_timer_add(0.06, window=context.window)
        KB_STATE.toast("Kitbash Studio — Browse all 154k parts with live thumbnails, Left-Click any surface to snap!")
        context.window_manager.modal_handler_add(self)
        if context.area:
            context.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def _cleanup_timer(self, context):
        t = getattr(self, "_thumb_timer", None)
        if t is not None:
            try:
                context.window_manager.event_timer_remove(t)
            except Exception:
                pass
            self._thumb_timer = None

    def modal(self, context, event):
        if not KB_STATE.active:
            self._cleanup_timer(context)
            stop_kitbash_session()
            return {"FINISHED"}

        if event.type == "TIMER":
            if KB_STATE.pending_thumbs:
                if KB_STATE.bake_pending_thumbs(max_per_tick=3) > 0 and context.area:
                    context.area.tag_redraw()
            return {"PASS_THROUGH"}

        mx, my = event.mouse_region_x, event.mouse_region_y
        KB_STATE.mouse = (mx, my)
        # Hold ALT anytime to smoothly bypass voxel snap!
        prev_bypass = KB_STATE.bypass_snap
        KB_STATE.bypass_snap = bool(event.alt)
        if prev_bypass != KB_STATE.bypass_snap and not self._in_dock(mx, my):
            res = _raycast_surface(context, mx, my)
            KB_STATE.hover_hit = (res[0], res[1]) if res else None
            _update_ghost_transform(context)
            if context.area:
                context.area.tag_redraw()

        # Mouse wheel: over right dock -> scroll tiles; with SHIFT over viewport -> scale ghost live!
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            if self._in_dock(mx, my):
                KB_STATE.scroll_row = max(0, KB_STATE.scroll_row + (-1 if event.type == "WHEELUPMOUSE" else 1))
                if context.area:
                    context.area.tag_redraw()
                return {"RUNNING_MODAL"}
            if event.shift:
                factor = 1.25 if event.type == "WHEELUPMOUSE" else 0.8
                KB_STATE.scale_mult = max(0.0625, min(64.0, round(KB_STATE.scale_mult * factor, 4)))
                _update_ghost_transform(context)
                if context.area:
                    context.area.tag_redraw()
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}

        if event.type == "MIDDLEMOUSE":
            return {"PASS_THROUGH"}

        if event.type == "MOUSEMOVE":
            if self._hit_button(mx, my) is not None or self._in_dock(mx, my):
                KB_STATE.hover_hit = None
            else:
                res = _raycast_surface(context, mx, my)
                KB_STATE.hover_hit = (res[0], res[1]) if res else None
            _update_ghost_transform(context)
            if context.area:
                context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            btn = self._hit_button(mx, my)
            if btn is not None:
                act, pay = btn["action"], btn["payload"]
                if act == "SET_DOCK_MODE":
                    KB_STATE.dock_mode = pay
                    if pay == "forgekit":
                        _clear_ghost()
                    KB_STATE.toast(f"Extras -> {pay.upper()}")
                elif act == "TOGGLE_DOCK_MODE":
                    KB_STATE.dock_mode = "generators" if KB_STATE.dock_mode == "parts" else "parts"
                elif act == "RUN_FK_TOOL":
                    tool_id, lbl = pay
                    _clear_ghost()
                    try:
                        # Auto-initialize ForgeKit mm units on first SketchUp tool click
                        if tool_id.startswith("forgekit."):
                            from forgekit import workspace as fk_ws
                            if not fk_ws.is_ready(context.scene):
                                bpy.ops.forgekit.setup()
                        bpy.ops.wm.tool_set_by_id(name=tool_id)
                        KB_STATE.active_fk_tool = tool_id
                        KB_STATE.toast(f"ForgeKit Tool Active: {lbl} — Click in the 3D viewport!")
                    except Exception as exc:
                        KB_STATE.toast(f"ForgeKit {lbl}: {str(exc)[:48]}")
                elif act == "RUN_FK_OP":
                    op_id, lbl = pay
                    _clear_ghost()
                    try:
                        mod_name, fn_name = op_id.split(".", 1)
                        op_fn = getattr(getattr(bpy.ops, mod_name), fn_name)
                        op_fn("INVOKE_DEFAULT")
                        KB_STATE.toast(f"ForgeKit: {lbl}")
                    except Exception as exc:
                        KB_STATE.toast(f"ForgeKit {lbl}: {str(exc)[:48]}")
                elif act == "RUN_FK_MOD":
                    mkind, lbl = pay
                    obj = context.active_object
                    if obj and obj.type in {"MESH", "CURVE"}:
                        try:
                            bpy.ops.forgekit.modify(kind=mkind)
                            KB_STATE.toast(f"ForgeKit {lbl} added to {obj.name}")
                        except Exception as exc:
                            KB_STATE.toast(f"Modifier error: {str(exc)[:44]}")
                    else:
                        KB_STATE.toast("Select a mesh in the viewport first!")
                elif act == "SET_MODEL_TOOL":
                    KB_STATE.modeling_tool = pay
                    if pay == "voxel":
                        _clear_ghost()
                    KB_STATE.toast(f"Modeling Tool: {pay.upper()}")
                elif act == "SET_VOX_SHAPE":
                    KB_STATE.modeling_tool = "voxel"
                    KB_STATE.voxel_shape_id = pay
                    _clear_ghost()
                    KB_STATE.toast(f"Voxel Shape: {pay} ({fmt_grid_size(VB_STATE.grid_size)})")
                elif act == "TOGGLE_VOX_CUT":
                    KB_STATE.voxel_cut = not KB_STATE.voxel_cut
                    KB_STATE.toast(f"Voxel Mode: {'CUT' if KB_STATE.voxel_cut else 'SOLID'}")
                elif act == "VOX_TO_MESH":
                    try:
                        voxel_ops.convert_voxels_to_mesh(context)
                        KB_STATE.toast("Converted voxels to clean mesh!")
                    except Exception as exc:
                        KB_STATE.toast(f"To Mesh: {str(exc)[:44]}")
                elif act == "SAVE_VOX_PRESET":
                    pdir = VOXELBASH_ROOT / "prefabs"
                    pdir.mkdir(parents=True, exist_ok=True)
                    sel = [o for o in context.selected_objects if o.type == "MESH" and not o.name.startswith("_MKB_")]
                    if not sel:
                        sel = [o for o in context.scene.objects if o.type == "MESH" and not o.name.startswith("_MKB_")]
                    if not sel:
                        KB_STATE.toast("Build or select a voxel/kitbash assembly first!")
                    else:
                        seq = len(list(pdir.glob("preset_*.glb"))) + 1
                        out_p = pdir / f"preset_{seq:03d}.glb"
                        while out_p.exists():
                            seq += 1
                            out_p = pdir / f"preset_{seq:03d}.glb"
                        bpy.ops.object.select_all(action="DESELECT")
                        for o in sel:
                            o.select_set(True)
                        context.view_layer.objects.active = sel[0]
                        bpy.ops.export_scene.gltf(filepath=str(out_p), export_format="GLB", use_selection=True)
                        KB_STATE.toast(f"Saved Voxel Preset -> prefabs/{out_p.name}")
                elif act == "LOAD_VOX_PRESET":
                    pp = Path(pay)
                    if pp.exists():
                        KB_STATE.modeling_tool = "kitbash"
                        KB_STATE.selected_kind = "extra"
                        KB_STATE.selected_id = pp.stem
                        KB_STATE.selected_filepath = str(pp)
                        KB_STATE.selected_label = pp.stem
                        KB_STATE.toast(f"Armed Preset: {pp.stem} — Click anywhere to stamp!")
                elif act == "SET_GEN_FAMILY":
                    KB_STATE.gen_family = pay
                    defaults = {
                        "guns": "battle_rifle", "missiles": "ballistic_missile", "mechs": "mech",
                        "tanks": "mbt", "ships": "interceptor", "bldgs": "ranch_house",
                        "city": "medium", "nature": "ff_oak",
                    }
                    KB_STATE.gen_type = defaults.get(pay, "battle_rifle")
                elif act == "SET_GEN_TYPE":
                    KB_STATE.gen_type = pay
                elif act == "SET_GEN_SIZE":
                    KB_STATE.gen_size = pay
                elif act == "SET_GEN_MAKER":
                    KB_STATE.gen_maker = pay
                elif act == "CYCLE_FIRE_TYPE":
                    idx_f = (gunit.FIRE_TYPES.index(KB_STATE.unit_fire_type) + 1) % len(gunit.FIRE_TYPES)
                    KB_STATE.unit_fire_type = gunit.FIRE_TYPES[idx_f]
                    KB_STATE.toast(f"Godot Weapon Fire Type: {KB_STATE.unit_fire_type}")
                elif act == "SET_UNIT_HULL":
                    ob = bpy.data.objects.get(KB_STATE.last_gen_obj_name) if KB_STATE.last_gen_obj_name else context.active_object
                    if ob and ob.type == "MESH":
                        KB_STATE.bound_hull_name = ob.name
                        # Lock hull so generating a weapon next won't delete the tank!
                        if KB_STATE.last_gen_obj_name == ob.name:
                            KB_STATE.last_gen_obj_name = ""
                        KB_STATE.toast(f"Locked Unit Hull: {ob.name} — Now generate/pick a weapon & Bind!")
                    else:
                        KB_STATE.toast("Generate or select a Tank/Mech hull first!")
                elif act == "BIND_WEAPON_HULL":
                    hull = bpy.data.objects.get(KB_STATE.bound_hull_name) if KB_STATE.bound_hull_name else None
                    weapon = bpy.data.objects.get(KB_STATE.last_gen_obj_name) if KB_STATE.last_gen_obj_name else None
                    sel_meshes = [o for o in context.selected_objects if o.type == "MESH" and not o.name.startswith("_MKB_")]
                    if hull is None and len(sel_meshes) >= 2:
                        hull = context.active_object if context.active_object in sel_meshes else sel_meshes[0]
                        weapon = next((o for o in sel_meshes if o != hull), None)
                    elif hull is not None and (weapon is None or weapon == hull):
                        weapon = next((o for o in sel_meshes if o != hull), None)
                    if hull is None or weapon is None or hull == weapon:
                        KB_STATE.toast("Click 'Set Hull' on your Tank, then generate/select a Weapon & click Bind!")
                    else:
                        info = gunit.bind_weapon_to_hull(context, hull, weapon, fire_type=KB_STATE.unit_fire_type)
                        KB_STATE.last_gen_obj_name = ""  # Mounted weapon stays permanently bound!
                        KB_STATE.toast(f"Bound {info['weapon']} -> {info['hull']} ({info['pivot']}, {info['fire_type']})")
                elif act == "EXPORT_GODOT_UNIT":
                    hull = bpy.data.objects.get(KB_STATE.bound_hull_name) if KB_STATE.bound_hull_name else context.active_object
                    if hull is None:
                        KB_STATE.toast("Select or set a Tank/Unit hull first!")
                    else:
                        res = gunit.export_godot_unit(context, hull, fire_type_override=KB_STATE.unit_fire_type)
                        KB_STATE.toast(f"Exported Godot Unit -> exports/godot_units/{res['unit_name']}/ ({len(res['mounts'])} mounts)")
                elif act == "TOGGLE_RANDOM_SEED":
                    KB_STATE.random_seed = not KB_STATE.random_seed
                    KB_STATE.toast(f"Random Seed on Generate: {'ON' if KB_STATE.random_seed else 'OFF'}")
                elif act == "GT_SEED_RND":
                    KB_STATE.gentropolis_seed = random.randint(1, 99999)
                    KB_STATE.toast(f"Random Seed: {KB_STATE.gentropolis_seed}")
                elif act == "SAVE_GEN_ASSET":
                    ob = bpy.data.objects.get(KB_STATE.last_gen_obj_name) if KB_STATE.last_gen_obj_name else context.active_object
                    if ob is None or ob.type != "MESH":
                        KB_STATE.toast("Generate or select a mesh first to save!")
                    else:
                        out_dir = VOXELBASH_ROOT / "exports" / "saved_assets"
                        out_dir.mkdir(parents=True, exist_ok=True)
                        prefix = f"{KB_STATE.gen_family}_{KB_STATE.gen_type}"
                        existing = sorted(out_dir.glob(f"{prefix}_*.glb"))
                        seq = len(existing) + 1
                        out_glb = out_dir / f"{prefix}_{seq:03d}.glb"
                        while out_glb.exists():
                            seq += 1
                            out_glb = out_dir / f"{prefix}_{seq:03d}.glb"
                        bpy.ops.object.select_all(action="DESELECT")
                        ob.select_set(True)
                        context.view_layer.objects.active = ob
                        bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", use_selection=True)
                        # Lock saved asset in scene so next GENERATE won't delete it!
                        KB_STATE.last_gen_obj_name = ""
                        KB_STATE.last_gen_col_name = ""
                        KB_STATE.toast(f"Saved -> exports/saved_assets/{out_glb.name}")
                elif act == "RUN_GUIDED_GEN":
                    fam = KB_STATE.gen_family
                    gtype = KB_STATE.gen_type
                    loc = context.scene.cursor.location.copy()

                    # 1. ALWAYS delete the last unsaved generated object/city FIRST!
                    if KB_STATE.last_gen_obj_name:
                        prev_ob = bpy.data.objects.get(KB_STATE.last_gen_obj_name)
                        if prev_ob is not None:
                            try:
                                prev_mesh = prev_ob.data
                                bpy.data.objects.remove(prev_ob, do_unlink=True)
                                if prev_mesh and prev_mesh.users == 0:
                                    bpy.data.meshes.remove(prev_mesh)
                            except Exception:
                                pass
                        KB_STATE.last_gen_obj_name = ""
                    if KB_STATE.last_gen_col_name:
                        prev_col = bpy.data.collections.get(KB_STATE.last_gen_col_name)
                        if prev_col is not None:
                            try:
                                for co in list(prev_col.objects):
                                    bpy.data.objects.remove(co, do_unlink=True)
                                bpy.data.collections.remove(prev_col)
                            except Exception:
                                pass
                        KB_STATE.last_gen_col_name = ""

                    # 2. If [✓] Random is checked, pick a brand-new random seed right now!
                    if KB_STATE.random_seed:
                        KB_STATE.gentropolis_seed = random.randint(1, 99999)
                    sd = KB_STATE.gentropolis_seed

                    # Consistent real-world relative proportions scaled by active voxel grid!
                    REL_SCALE = {
                        "pistol": 0.28, "revolver": 0.30, "smg": 0.52,
                        "carbine": 0.78, "shotgun": 0.85, "battle_rifle": 1.00,
                        "dmr": 1.12, "lmg": 1.10, "at_launcher": 1.25,
                        "blade": 0.65, "shield": 0.90,
                        "rocket_pod": 1.10, "box_launcher": 1.15, "atgm_tube": 1.20,
                        "vls_cells": 1.15, "mortar_rack": 1.05, "canister_lrm": 1.20,
                        "ballistic_missile": 0.75, "atgm_round": 0.65,
                        "artillery_shell": 0.45, "micro_rocket": 0.40,
                        "suit": 2.10, "mech": 3.50,
                        "mbt": 4.20, "tank_destroyer": 4.00, "apc": 3.60,
                        "spg": 4.20, "spaa": 3.80, "atgm": 2.80, "rocket": 3.40,
                    }
                    base_sz = KB_STATE.spawn_size

                    # 3. Generate & spawn the next one cleanly
                    if fam == "city":
                        c_sz, c_max, c_lbl = cjun.CITY_SIZES.get(gtype, (260, 180, "Med 260m"))
                        res = cjun.generate_city_scene(context, seed=sd, size=c_sz, scale_m=1.0, max_buildings=c_max)
                        KB_STATE.last_gen_col_name = f"City_s{sd}"
                        KB_STATE.toast(f"City {c_lbl} s{sd}: {res['road_count']} rds, {res['building_count']} bldgs, {res['parking_lot_count']} lots")
                    elif fam == "nature":
                        if gtype.startswith("ff_"):
                            out_tree = gbr.generate_foliageforge_tree(gtype, seed=sd)
                            if out_tree:
                                ob = gbr.spawn_external_mesh(context, out_tree, f"FF_{gtype}_s{sd}", base_sz * 3.0, loc)
                                if ob:
                                    KB_STATE.last_gen_obj_name = ob.name
                                KB_STATE.selected_kind = "extra"
                                KB_STATE.selected_id = out_tree.stem
                                KB_STATE.selected_filepath = str(out_tree)
                                KB_STATE.selected_label = f"{gtype} s{sd}"
                                KB_STATE.toast(f"Generated FoliageForge {gtype} s{sd}!")
                            else:
                                KB_STATE.toast(f"FoliageForge unavailable for {gtype}")
                        else:
                            fn = dict((k, f) for k, _, f in gbr.NATURE_BUILD_GENERATORS).get(gtype)
                            if fn:
                                ob = fn(random.Random(sd), scale=1.0, collection=context.scene.collection)
                                _normalize_end_to_end(ob, base_sz * 1.5)
                                ob.location = loc
                                KB_STATE.last_gen_obj_name = ob.name
                                KB_STATE.selected_kind = "nature"
                                KB_STATE.selected_id = gtype
                                KB_STATE.selected_label = gtype
                                KB_STATE.toast(f"Generated {ob.name} (Seed {sd})")
                    elif fam == "ships":
                        out_obj = gbr.generate_paladin_asset(gtype, seed=sd)
                        if out_obj:
                            sz = base_sz * (6.0 if gtype in ("cruiser", "dreadnought", "space_station") else 4.0)
                            ob = gbr.spawn_external_mesh(context, out_obj, f"VL_{gtype}_s{sd}", sz, loc)
                            if ob:
                                KB_STATE.last_gen_obj_name = ob.name
                                if not KB_STATE.bound_hull_name:
                                    KB_STATE.bound_hull_name = ob.name
                            KB_STATE.selected_kind = "extra"
                            KB_STATE.selected_id = out_obj.stem
                            KB_STATE.selected_filepath = str(out_obj)
                            KB_STATE.selected_label = f"{gtype} s{sd}"
                            KB_STATE.toast(f"Generated VoidLancer {gtype} s{sd} ({fmt_grid_size(sz)})")
                        else:
                            KB_STATE.toast(f"VoidLancer build failed for {gtype}")
                    elif fam == "bldgs":
                        out_obj = gbr.generate_gentropolis_building(gtype, seed=sd, detail=0)
                        if out_obj:
                            sz = base_sz * 6.0
                            ob = gbr.spawn_external_mesh(context, out_obj, f"GT_{gtype}_s{sd}", sz, loc)
                            if ob:
                                KB_STATE.last_gen_obj_name = ob.name
                            KB_STATE.selected_kind = "extra"
                            KB_STATE.selected_id = out_obj.stem
                            KB_STATE.selected_filepath = str(out_obj)
                            KB_STATE.selected_label = f"{gtype} s{sd}"
                            KB_STATE.toast(f"Generated {gtype} s{sd} ({fmt_grid_size(sz)})")
                    else:
                        sz = base_sz * REL_SCALE.get(gtype, 1.0)
                        if fam == "tanks":
                            out_obj = gbr.generate_paladin_asset("tank", seed=sd, sub=gtype)
                        elif fam == "mechs":
                            out_obj = gbr.generate_paladin_asset(gtype, seed=sd)
                        else:
                            out_obj = gbr.generate_paladin_asset(gtype, seed=sd, cls=KB_STATE.gen_size, maker=KB_STATE.gen_maker)
                        if out_obj:
                            ob = gbr.spawn_external_mesh(context, out_obj, f"P3_{gtype}_s{sd}", sz, loc)
                            if ob:
                                KB_STATE.last_gen_obj_name = ob.name
                                if fam in ("tanks", "mechs") and not KB_STATE.bound_hull_name:
                                    KB_STATE.bound_hull_name = ob.name
                            KB_STATE.selected_kind = "extra"
                            KB_STATE.selected_id = out_obj.stem
                            KB_STATE.selected_filepath = str(out_obj)
                            KB_STATE.selected_label = f"{gtype} s{sd}"
                            KB_STATE.toast(f"Generated {gtype} s{sd} ({fmt_grid_size(sz)})")
                        else:
                            KB_STATE.toast(f"Generation failed for {gtype}")
                elif act == "TOGGLE_CAT":
                    KB_STATE.open_cat = "" if KB_STATE.open_cat == pay else pay
                    KB_STATE.filter_chip = "ALL"
                    KB_STATE.scroll_row = 0
                elif act == "SET_FILTER":
                    KB_STATE.filter_chip = pay
                    KB_STATE.scroll_row = 0
                elif act == "SCROLL":
                    KB_STATE.scroll_row = max(0, KB_STATE.scroll_row + pay)
                elif act == "PICK_HW":
                    KB_STATE.selected_kind = "hardware"
                    KB_STATE.selected_id, KB_STATE.selected_label = pay
                    KB_STATE.toast(f"Armed: {KB_STATE.selected_label}")
                elif act == "PICK_NATURE":
                    KB_STATE.selected_kind = "nature"
                    KB_STATE.selected_id, KB_STATE.selected_label = pay
                    KB_STATE.toast(f"Armed: {KB_STATE.selected_label}")
                elif act == "PICK_EXTRA":
                    KB_STATE.selected_kind = "extra"
                    KB_STATE.selected_filepath, KB_STATE.selected_id, KB_STATE.selected_label = pay
                    KB_STATE.toast(f"Armed: {KB_STATE.selected_label}")
                elif act == "GT_SEED":
                    KB_STATE.gentropolis_seed = max(1, KB_STATE.gentropolis_seed + pay)
                    KB_STATE.toast(f"Gentropolis Seed: {KB_STATE.gentropolis_seed}")
                elif act == "CYCLE_ZONE":
                    idx_z = (cjun.ZONES.index(KB_STATE.save_zone) + 1) % len(cjun.ZONES)
                    KB_STATE.save_zone = cjun.ZONES[idx_z]
                    KB_STATE.toast(f"Save Building Zone: {KB_STATE.save_zone}")
                elif act == "SAVE_BLDG":
                    saved = cjun.save_selection_as_building(context, zone=KB_STATE.save_zone)
                    if saved is not None:
                        KB_STATE.toast(f"Saved -> saved_buildings/{KB_STATE.save_zone}/{saved.name}")
                    else:
                        KB_STATE.toast("Nothing selected to save as building!")
                elif act == "GEN_CITY":
                    res = cjun.generate_city_scene(context, seed=KB_STATE.gentropolis_seed, size=180, max_buildings=24)
                    KB_STATE.toast(
                        f"City_s{res['seed']}: {res['road_count']} rds, {res['building_count']} bldgs, "
                        f"{res['parking_lot_count']} lots, {res['street_sign_count']} signs"
                    )
                elif act == "GEN_PALADIN":
                    pk, plbl = pay
                    KB_STATE.toast(f"Generating Paladin 3 {plbl} (seed {KB_STATE.gentropolis_seed})...")
                    out_obj = gbr.generate_paladin_asset(pk, seed=KB_STATE.gentropolis_seed)
                    if out_obj is not None:
                        KB_STATE.selected_kind = "extra"
                        KB_STATE.selected_id = out_obj.stem
                        KB_STATE.selected_filepath = str(out_obj)
                        KB_STATE.selected_label = f"{plbl} s{KB_STATE.gentropolis_seed}"
                        if pk in ("mech", "suit") and KB_STATE.spawn_size < 0.8:
                            KB_STATE.spawn_size = 1.0
                        KB_STATE.toast(f"Paladin 3 Ready: {KB_STATE.selected_label} — Click to place!")
                    else:
                        KB_STATE.toast(f"Paladin 3 build failed for {pk}")
                elif act == "GEN_GENTROPOLIS":
                    gk, glbl = pay
                    KB_STATE.toast(f"Generating Gentropolis {glbl} (seed {KB_STATE.gentropolis_seed})...")
                    out_obj = gbr.generate_gentropolis_building(gk, seed=KB_STATE.gentropolis_seed, detail=0)
                    if out_obj is not None:
                        KB_STATE.selected_kind = "extra"
                        KB_STATE.selected_id = out_obj.stem
                        KB_STATE.selected_filepath = str(out_obj)
                        KB_STATE.selected_label = f"{glbl} s{KB_STATE.gentropolis_seed}"
                        if KB_STATE.spawn_size < 0.8:
                            KB_STATE.spawn_size = 1.2
                        KB_STATE.toast(f"Gentropolis Ready: {KB_STATE.selected_label} — Click to place!")
                    else:
                        KB_STATE.toast(f"Gentropolis build failed for {gk}")
                elif act == "ROLL_EXTERNAL":
                    cat_name, glbl = pay
                    db = Path(mkb.DEFAULT_DB_PATH)
                    if db.exists():
                        conn = sqlite3.connect(str(db))
                        row = conn.execute("SELECT name, filepath FROM extra_parts WHERE cat = ? ORDER BY RANDOM() LIMIT 1", (cat_name,)).fetchone()
                        conn.close()
                        if row:
                            KB_STATE.selected_kind = "extra"
                            KB_STATE.selected_id, KB_STATE.selected_filepath = row[0], row[1]
                            KB_STATE.selected_label = row[0][:16]
                            KB_STATE.toast(f"Armed from {glbl}: {row[0]}")
                elif act == "PICK_BK":
                    KB_STATE.selected_kind = "bashkit"
                    KB_STATE.selected_shard, KB_STATE.selected_id, KB_STATE.selected_label = pay
                    KB_STATE.toast(f"Selected: {KB_STATE.selected_label}")
                elif act == "GRID_STEP":
                    VB_STATE.step_grid(pay)
                    _update_ghost_transform(context)
                    KB_STATE.toast(f"Grid: {fmt_grid_size(VB_STATE.grid_size)} · Prop: {fmt_grid_size(KB_STATE.spawn_size)}")
                elif act == "SIZE":
                    factor = 1.25 if pay > 0 else 0.8
                    KB_STATE.scale_mult = max(0.0625, min(64.0, round(KB_STATE.scale_mult * factor, 4)))
                    _update_ghost_transform(context)
                    KB_STATE.toast(f"Prop Scale: {KB_STATE.scale_mult:g}x voxel ({fmt_grid_size(KB_STATE.spawn_size)})")
                elif act == "STRETCH":
                    axis, delta = pay
                    if axis == "X":
                        KB_STATE.stretch_x = max(0.25, min(4.0, round(KB_STATE.stretch_x + delta, 2)))
                    elif axis == "Y":
                        KB_STATE.stretch_y = max(0.25, min(4.0, round(KB_STATE.stretch_y + delta, 2)))
                    elif axis == "Z":
                        KB_STATE.stretch_z = max(0.25, min(4.0, round(KB_STATE.stretch_z + delta, 2)))
                elif act == "RESET_STRETCH":
                    KB_STATE.stretch_x = KB_STATE.stretch_y = KB_STATE.stretch_z = 1.0
                    KB_STATE.toast("Stretch reset to 1:1:1")
                elif act == "SPIN":
                    KB_STATE.spin_deg = (KB_STATE.spin_deg + pay) % 360.0
                elif act == "MIRROR":
                    if pay == "X":
                        KB_STATE.mirror_x = not KB_STATE.mirror_x
                    else:
                        KB_STATE.mirror_y = not KB_STATE.mirror_y
                elif act == "VOXEL_SNAP":
                    KB_STATE.voxel_snap = not KB_STATE.voxel_snap
                    KB_STATE.toast(f"Voxel Grid Snap: {'ON' if KB_STATE.voxel_snap else 'FREE'}")
                elif act == "UNDO":
                    if KB_STATE.placed_stack:
                        for n in KB_STATE.placed_stack.pop():
                            o = bpy.data.objects.get(n)
                            if o:
                                bpy.data.objects.remove(o, do_unlink=True)
                        KB_STATE.toast("Undid last stamp")
                elif act == "EXPORT_GLB":
                    voxel_ops.export_godot_glb(context)
                    KB_STATE.toast("Exported .glb!")
                elif act == "BACK_VOXELS":
                    self._cleanup_timer(context)
                    stop_kitbash_session()
                    def _reenter_voxels():
                        wm = bpy.context.window_manager
                        if wm and wm.windows:
                            win = wm.windows[0]
                            for a in win.screen.areas:
                                if a.type == "VIEW_3D":
                                    reg = next((r for r in a.regions if r.type == "WINDOW"), None)
                                    if reg:
                                        with bpy.context.temp_override(window=win, area=a, region=reg):
                                            bpy.ops.voxelbash.start_studio("INVOKE_DEFAULT")
                                        break
                        return None
                    bpy.app.timers.register(_reenter_voxels, first_interval=0.05)
                    return {"FINISHED"}
                elif act == "OPEN_FORGEKIT":
                    # Stay right inside the clean fullscreen Studio HUD — switch to ForgeKit tab!
                    KB_STATE.dock_mode = "forgekit"
                    _clear_ghost()
                    KB_STATE.toast("ForgeKit CAD active inside clean Studio HUD!")
                elif act == "BLENDER_UI":
                    self._cleanup_timer(context)
                    stop_kitbash_session()
                    voxel_ops.apply_clean_viewport_ui(context, False, toggle_fullscreen=True)
                    return {"FINISHED"}
                if context.area:
                    context.area.tag_redraw()
                return {"RUNNING_MODAL"}

            if self._in_dock(mx, my):
                return {"RUNNING_MODAL"}

            # In ForgeKit CAD mode, pass viewport clicks through so SketchUp Rectangle/PushPull & mesh selection work natively!
            if KB_STATE.dock_mode == "forgekit":
                return {"PASS_THROUGH"}

            res = _raycast_surface(context, mx, my)
            if res is not None:
                if KB_STATE.dock_mode == "parts" and KB_STATE.modeling_tool == "voxel":
                    # Stamp voxel directly from the unified Modeling workspace!
                    g = float(VB_STATE.grid_size)
                    pos_v = res[0] + res[1].normalized() * (g * 0.5)
                    snapped = Vector((round(pos_v.x / g) * g, round(pos_v.y / g) * g, round(pos_v.z / g) * g))
                    bpy.ops.mesh.primitive_cube_add(size=g, location=snapped)
                    v_ob = context.active_object
                    if v_ob:
                        v_ob.name = f"VB_{KB_STATE.voxel_shape_id}_{len(bpy.data.objects)}"
                        KB_STATE.placed_stack.append([v_ob.name])
                        KB_STATE.toast(f"Placed {KB_STATE.voxel_shape_id} ({fmt_grid_size(g)})")
                else:
                    _stamp_selected_part(context, res[0], res[1])
                if context.area:
                    context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "RIGHTMOUSE" and event.value == "PRESS":
            if KB_STATE.dock_mode == "forgekit":
                return {"PASS_THROUGH"}
            res = _raycast_surface(context, mx, my)
            if res is not None and res[2] is not None:
                target = res[2]
                name = target.name
                bpy.data.objects.remove(target, do_unlink=True)
                KB_STATE.toast(f"Deleted {name}")
                if context.area:
                    context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.value == "PRESS":
            if KB_STATE.dock_mode == "forgekit":
                return {"PASS_THROUGH"}
            step_rot = 15.0 if event.shift else 45.0
            if event.type == "Q":
                KB_STATE.spin_deg = (KB_STATE.spin_deg - step_rot) % 360.0
                _update_ghost_transform(context)
            elif event.type in {"E", "R"}:
                KB_STATE.spin_deg = (KB_STATE.spin_deg + step_rot) % 360.0
                _update_ghost_transform(context)
            elif event.type == "T":
                KB_STATE.tilt_x_deg = (KB_STATE.tilt_x_deg + 90.0) % 360.0
                _update_ghost_transform(context)
                KB_STATE.toast(f"Tilt: {int(KB_STATE.tilt_x_deg)}°")
            elif event.type in {"LEFT_BRACKET", "MINUS", "NUMPAD_MINUS"}:
                KB_STATE.scale_mult = max(0.0625, round(KB_STATE.scale_mult * 0.8, 4))
                _update_ghost_transform(context)
            elif event.type in {"RIGHT_BRACKET", "EQUAL", "NUMPAD_PLUS", "S"}:
                KB_STATE.scale_mult = min(64.0, round(KB_STATE.scale_mult * 1.25, 4))
                _update_ghost_transform(context)
            elif event.type == "Z" and event.ctrl:
                if KB_STATE.placed_stack:
                    for n in KB_STATE.placed_stack.pop():
                        o = bpy.data.objects.get(n)
                        if o:
                            bpy.data.objects.remove(o, do_unlink=True)
                    KB_STATE.toast("Undid last stamp")
            elif event.type == "ESC":
                self._cleanup_timer(context)
                stop_kitbash_session()
                voxel_ops.apply_clean_viewport_ui(context, False, toggle_fullscreen=True)
                return {"FINISHED"}
            if context.area:
                context.area.tag_redraw()

        return {"RUNNING_MODAL"}


CLASSES = (VOXELBASH_OT_KitbashStudio,)
