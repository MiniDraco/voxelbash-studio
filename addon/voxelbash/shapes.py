"""
Space Engineers-inspired Voxel+ shape palette.
Every shape is generated cleanly via bmesh in normalized [-0.5, 0.5]^3 unit space
with outward-facing normals and crisp flat shading.
"""

import math
import bmesh
from mathutils import Vector

# Ordered list of starter shapes
SHAPE_ORDER = [
    "CUBE",
    "HALF",
    "SLOPE_1X1",
    "SLOPE_2X1",
    "CORNER",
    "INV_CORNER",
    "WEDGE",
    "CYLINDER",
    "SLOPE_CYL",
    "NEG_CYL",
    "PYRAMID",
    "BEVEL_CUBE",
    "ARCH",
    "STAIRS",
]

SHAPE_META = {
    "CUBE":       {"label": "Cube",       "short": "CUBE", "hotkey": "1"},
    "HALF":       {"label": "Half Block", "short": "HALF", "hotkey": "2"},
    "SLOPE_1X1":  {"label": "Slope 1x1",  "short": "SLP1", "hotkey": "3"},
    "SLOPE_2X1":  {"label": "Slope 2x1",  "short": "SLP2", "hotkey": "4"},
    "CORNER":     {"label": "Corner",     "short": "CRNR", "hotkey": "5"},
    "INV_CORNER": {"label": "Inv Corner", "short": "INVC", "hotkey": "6"},
    "WEDGE":      {"label": "Wedge",      "short": "WDGE", "hotkey": "7"},
    "CYLINDER":   {"label": "Cylinder",   "short": "CYL",  "hotkey": "8"},
    "SLOPE_CYL":  {"label": "Sloped Cyl", "short": "SCYL", "hotkey": "9"},
    "NEG_CYL":    {"label": "Neg Cyl",    "short": "NCYL", "hotkey": "0"},
    "PYRAMID":    {"label": "Pyramid",    "short": "PYR",  "hotkey": ""},
    "BEVEL_CUBE": {"label": "Bevel Cube", "short": "BCUB", "hotkey": ""},
    "ARCH":       {"label": "Quarter Arch","short": "ARCH","hotkey": ""},
    "STAIRS":     {"label": "Stairs",     "short": "STRS", "hotkey": ""},
}


def build_shape_bmesh(shape_id: str, size: float = 1.0) -> bmesh.types.BMesh:
    """Create a BMesh for the given shape_id scaled to `size` centered at origin."""
    bm = bmesh.new()
    h = size * 0.5

    if shape_id == "CUBE":
        bmesh.ops.create_cube(bm, size=size)

    elif shape_id == "HALF":
        # Bottom half slab: Z in [-h, 0]
        verts = [
            bm.verts.new((-h, -h, -h)),
            bm.verts.new(( h, -h, -h)),
            bm.verts.new(( h,  h, -h)),
            bm.verts.new((-h,  h, -h)),
            bm.verts.new((-h, -h,  0.0)),
            bm.verts.new(( h, -h,  0.0)),
            bm.verts.new(( h,  h,  0.0)),
            bm.verts.new((-h,  h,  0.0)),
        ]
        faces = [
            (0, 3, 2, 1),  # bottom
            (4, 5, 6, 7),  # top
            (0, 1, 5, 4),  # front (-Y)
            (2, 3, 7, 6),  # back (+Y)
            (1, 2, 6, 5),  # right (+X)
            (3, 0, 4, 7),  # left (-X)
        ]
        for f in faces:
            bm.faces.new([verts[i] for i in f])

    elif shape_id == "SLOPE_1X1":
        # Full 45-degree armor slope: high at +Y (Z=+h), low at -Y (Z=-h)
        v0 = bm.verts.new((-h, -h, -h))
        v1 = bm.verts.new(( h, -h, -h))
        v2 = bm.verts.new(( h,  h, -h))
        v3 = bm.verts.new((-h,  h, -h))
        v4 = bm.verts.new(( h,  h,  h))
        v5 = bm.verts.new((-h,  h,  h))
        bm.faces.new((v0, v3, v2, v1))  # bottom
        bm.faces.new((v3, v5, v4, v2))  # back (+Y)
        bm.faces.new((v0, v1, v4, v5))  # diagonal slope
        bm.faces.new((v1, v2, v4))      # right (+X)
        bm.faces.new((v3, v0, v5))      # left (-X)

    elif shape_id == "SLOPE_2X1":
        # Sleek shallow armor ramp: Z=0 at +Y down to Z=-h at -Y
        v0 = bm.verts.new((-h, -h, -h))
        v1 = bm.verts.new(( h, -h, -h))
        v2 = bm.verts.new(( h,  h, -h))
        v3 = bm.verts.new((-h,  h, -h))
        v4 = bm.verts.new(( h,  h,  0.0))
        v5 = bm.verts.new((-h,  h,  0.0))
        bm.faces.new((v0, v3, v2, v1))  # bottom
        bm.faces.new((v3, v5, v4, v2))  # back (+Y)
        bm.faces.new((v0, v1, v4, v5))  # shallow slope
        bm.faces.new((v1, v2, v4))      # right
        bm.faces.new((v3, v0, v5))      # left

    elif shape_id == "CORNER":
        # Space Engineers armor corner (tetrahedron on back-right-bottom corner)
        v_bl = bm.verts.new((-h,  h, -h))
        v_br = bm.verts.new(( h,  h, -h))
        v_fr = bm.verts.new(( h, -h, -h))
        v_top = bm.verts.new(( h,  h,  h))
        bm.faces.new((v_bl, v_fr, v_br))    # bottom triangle
        bm.faces.new((v_br, v_fr, v_top))   # right (+X)
        bm.faces.new((v_bl, v_br, v_top))   # back (+Y)
        bm.faces.new((v_bl, v_top, v_fr))   # diagonal face

    elif shape_id == "INV_CORNER":
        # Inverted armor corner: full cube minus one diagonal front-left-top corner
        v0 = bm.verts.new((-h, -h, -h))  # front-left-bottom
        v1 = bm.verts.new(( h, -h, -h))  # front-right-bottom
        v2 = bm.verts.new(( h,  h, -h))  # back-right-bottom
        v3 = bm.verts.new((-h,  h, -h))  # back-left-bottom
        v5 = bm.verts.new(( h, -h,  h))  # front-right-top
        v6 = bm.verts.new(( h,  h,  h))  # back-right-top
        v7 = bm.verts.new((-h,  h,  h))  # back-left-top
        bm.faces.new((v0, v3, v2, v1))  # bottom
        bm.faces.new((v1, v2, v6, v5))  # right (+X)
        bm.faces.new((v2, v3, v7, v6))  # back (+Y)
        bm.faces.new((v5, v6, v7))      # top triangle
        bm.faces.new((v0, v1, v5))      # front (-Y) triangle
        bm.faces.new((v3, v0, v7))      # left (-X) triangle
        bm.faces.new((v0, v5, v7))      # inner chamfer triangle

    elif shape_id == "WEDGE":
        # Symmetrical ridge / beveled wedge peaking along X axis at Z=+h, Y=0
        v0 = bm.verts.new((-h, -h, -h))
        v1 = bm.verts.new(( h, -h, -h))
        v2 = bm.verts.new(( h,  h, -h))
        v3 = bm.verts.new((-h,  h, -h))
        v4 = bm.verts.new((-h,  0.0,  h))
        v5 = bm.verts.new(( h,  0.0,  h))
        bm.faces.new((v0, v3, v2, v1))  # bottom
        bm.faces.new((v0, v1, v5, v4))  # front slope
        bm.faces.new((v2, v3, v4, v5))  # back slope
        bm.faces.new((v1, v2, v5))      # right cap
        bm.faces.new((v3, v0, v4))      # left cap

    elif shape_id == "CYLINDER":
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=12,
            radius1=h,
            radius2=h,
            depth=size,
        )

    elif shape_id == "SLOPE_CYL":
        # 45-degree sloped cylinder: bottom at z=-h, top sliced along plane z = y (high at +Y, low at -Y)
        segs = 16
        bot_verts = []
        top_verts = []
        for i in range(segs):
            a = 2.0 * math.pi * i / segs
            x = math.cos(a) * h
            y = math.sin(a) * h
            bot_verts.append(bm.verts.new((x, y, -h)))
            # Keep a tiny 2% lip at the very bottom edge (-Y) so faces never degenerate
            z_top = max(-h + size * 0.02, y)
            top_verts.append(bm.verts.new((x, y, z_top)))
        bm.faces.new(list(reversed(bot_verts)))  # bottom cap
        bm.faces.new(top_verts)                  # 45-deg sloped elliptical cap
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((bot_verts[i], bot_verts[j], top_verts[j], top_verts[i]))

    elif shape_id == "NEG_CYL":
        # Negative Cylinder: exact 1x1x1 voxel cube outer walls with a clean cylindrical bore through the center!
        segs = 16
        r_in = size * 0.38
        ob, ot, ib, it = [], [], [], []
        for i in range(segs):
            # Offset by pi/8 so corners of the square fall cleanly on vertices (i = 1, 5, 9, 13 -> 45, 135, 225, 315 deg)
            a = 2.0 * math.pi * i / segs + math.pi / 4.0
            ca, sa = math.cos(a), math.sin(a)
            m = max(abs(ca), abs(sa))
            ox, oy = (ca / m) * h, (sa / m) * h
            ix, iy = ca * r_in, sa * r_in
            ob.append(bm.verts.new((ox, oy, -h)))
            ot.append(bm.verts.new((ox, oy,  h)))
            ib.append(bm.verts.new((ix, iy, -h)))
            it.append(bm.verts.new((ix, iy,  h)))
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((ob[i], ob[j], ot[j], ot[i]))  # outer cube walls
            bm.faces.new((ib[j], ib[i], it[i], it[j]))  # inner circular bore wall
            bm.faces.new((ot[i], ot[j], it[j], it[i]))  # top ring cap
            bm.faces.new((ob[j], ob[i], ib[i], ib[j]))  # bottom ring cap

    elif shape_id == "PYRAMID":
        v0 = bm.verts.new((-h, -h, -h))
        v1 = bm.verts.new(( h, -h, -h))
        v2 = bm.verts.new(( h,  h, -h))
        v3 = bm.verts.new((-h,  h, -h))
        vt = bm.verts.new((0.0, 0.0, h))
        bm.faces.new((v0, v3, v2, v1))
        bm.faces.new((v0, v1, vt))
        bm.faces.new((v1, v2, vt))
        bm.faces.new((v2, v3, vt))
        bm.faces.new((v3, v0, vt))

    elif shape_id == "BEVEL_CUBE":
        bmesh.ops.create_cube(bm, size=size)
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=size * 0.16, segments=1, affect="EDGES", clamp_overlap=True)

    elif shape_id == "ARCH":
        # Concave quarter-pipe arch (fits into wheel wells / inside corners: solid at +Y and +Z, curved inner cutout)
        segs = 8
        prof = [(-h, h), (h, h), (h, -h)]
        # Quarter-circle from (h, -h) to (-h, h) centered at (-h, -h) with radius size? No, center at (-h, -h) cuts concave!
        arc_pts = []
        for i in range(segs + 1):
            a = (math.pi * 0.5) * (i / segs)
            # Center at (-h, -h), radius = size -> from (h, -h) at a=0 to (-h, h) at a=pi/2
            # Wait: concave arch has center at (-h, -h), solid outside radius -> keep top-right (+Y, +Z) solid!
            y = -h + math.cos(a) * size
            z = -h + math.sin(a) * size
            arc_pts.append((y, z))
        # Build clean prism extruded along X in [-h, +h]
        ring_l = [bm.verts.new((-h, h, h))] + [bm.verts.new((-h, y, z)) for (y, z) in arc_pts]
        ring_r = [bm.verts.new(( h, h, h))] + [bm.verts.new(( h, y, z)) for (y, z) in arc_pts]
        bm.faces.new(list(reversed(ring_l)))
        bm.faces.new(ring_r)
        n_p = len(ring_l)
        for i in range(n_p):
            j = (i + 1) % n_p
            bm.faces.new((ring_l[i], ring_l[j], ring_r[j], ring_r[i]))

    elif shape_id == "STAIRS":
        # 3-step clean modular staircase ascending toward +Y
        steps = 3
        dy = size / steps
        dz = size / steps
        for s in range(steps):
            y0 = -h + s * dy
            y1 = h
            z0 = -h + s * dz
            z1 = -h + (s + 1) * dz
            vs = [
                bm.verts.new((-h, y0, z0)), bm.verts.new(( h, y0, z0)),
                bm.verts.new(( h, y1, z0)), bm.verts.new((-h, y1, z0)),
                bm.verts.new((-h, y0, z1)), bm.verts.new(( h, y0, z1)),
                bm.verts.new(( h, y1, z1)), bm.verts.new((-h, y1, z1)),
            ]
            for f in ((0,3,2,1), (4,5,6,7), (0,1,5,4), (2,3,7,6), (1,2,6,5), (3,0,4,7)):
                bm.faces.new([vs[i] for i in f])
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=size * 0.002)

    else:
        bmesh.ops.create_cube(bm, size=size)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def get_shape_wire_and_tris(shape_id: str, size: float = 1.0):
    """
    Returns (tri_verts, edge_verts) in local space as lists of Vector
    for fast 3D GPU ghost rendering.
    """
    bm = build_shape_bmesh(shape_id, size)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()

    edge_verts = []
    for e in bm.edges:
        edge_verts.append(e.verts[0].co.copy())
        edge_verts.append(e.verts[1].co.copy())

    tri_loops = bm.calc_loop_triangles()
    tri_verts = []
    for tri in tri_loops:
        for loop in tri:
            tri_verts.append(loop.vert.co.copy())

    bm.free()
    return tri_verts, edge_verts


def get_icon_segments_2d(shape_id: str):
    """
    Returns crisp normalized 2D line segments [(x0, y0, x1, y1), ...] in [0..1]^2
    for vector-drawn shape icons in the GPU HUD.
    """
    if shape_id == "CUBE":
        return [
            (0.20, 0.25, 0.50, 0.12), (0.50, 0.12, 0.80, 0.25),
            (0.80, 0.25, 0.80, 0.65), (0.80, 0.65, 0.50, 0.82),
            (0.50, 0.82, 0.20, 0.65), (0.20, 0.65, 0.20, 0.25),
            (0.20, 0.65, 0.50, 0.52), (0.80, 0.65, 0.50, 0.52),
            (0.50, 0.52, 0.50, 0.12),
        ]
    elif shape_id == "HALF":
        return [
            (0.18, 0.25, 0.50, 0.14), (0.50, 0.14, 0.82, 0.25),
            (0.82, 0.25, 0.82, 0.45), (0.82, 0.45, 0.50, 0.58),
            (0.50, 0.58, 0.18, 0.45), (0.18, 0.45, 0.18, 0.25),
            (0.18, 0.45, 0.50, 0.34), (0.82, 0.45, 0.50, 0.34),
            (0.50, 0.34, 0.50, 0.14),
        ]
    elif shape_id == "SLOPE_1X1":
        return [
            (0.20, 0.20, 0.80, 0.20),
            (0.80, 0.20, 0.80, 0.80),
            (0.80, 0.80, 0.20, 0.20),
            (0.20, 0.20, 0.35, 0.32),
            (0.80, 0.80, 0.65, 0.86),
            (0.35, 0.32, 0.65, 0.86),
        ]
    elif shape_id == "SLOPE_2X1":
        return [
            (0.14, 0.24, 0.86, 0.24),
            (0.86, 0.24, 0.86, 0.56),
            (0.86, 0.56, 0.14, 0.24),
            (0.30, 0.36, 0.72, 0.62),
            (0.86, 0.56, 0.72, 0.62),
        ]
    elif shape_id == "CORNER":
        return [
            (0.20, 0.22, 0.80, 0.22),
            (0.80, 0.22, 0.68, 0.82),
            (0.68, 0.82, 0.20, 0.22),
            (0.52, 0.38, 0.68, 0.82),
            (0.52, 0.38, 0.20, 0.22),
            (0.52, 0.38, 0.80, 0.22),
        ]
    elif shape_id == "INV_CORNER":
        return [
            (0.20, 0.20, 0.80, 0.20), (0.80, 0.20, 0.80, 0.80),
            (0.80, 0.80, 0.20, 0.80), (0.20, 0.80, 0.20, 0.20),
            (0.20, 0.20, 0.80, 0.55), (0.20, 0.20, 0.55, 0.80),
            (0.55, 0.80, 0.80, 0.55),
        ]
    elif shape_id == "WEDGE":
        return [
            (0.16, 0.22, 0.84, 0.22),
            (0.16, 0.22, 0.50, 0.78),
            (0.84, 0.22, 0.50, 0.78),
            (0.50, 0.78, 0.50, 0.22),
        ]
    elif shape_id == "CYLINDER":
        segs = []
        n = 12
        for i in range(n):
            a0 = 2 * math.pi * i / n
            a1 = 2 * math.pi * (i + 1) / n
            # Top ellipse
            segs.append((
                0.50 + 0.28 * math.cos(a0), 0.72 + 0.10 * math.sin(a0),
                0.50 + 0.28 * math.cos(a1), 0.72 + 0.10 * math.sin(a1),
            ))
            # Bottom ellipse (front half)
            if i >= n // 2:
                segs.append((
                    0.50 + 0.28 * math.cos(a0), 0.28 + 0.10 * math.sin(a0),
                    0.50 + 0.28 * math.cos(a1), 0.28 + 0.10 * math.sin(a1),
                ))
        segs.append((0.22, 0.28, 0.22, 0.72))
        segs.append((0.78, 0.28, 0.78, 0.72))
        return segs
    elif shape_id == "SLOPE_CYL":
        segs = []
        n = 12
        for i in range(n):
            a0 = 2 * math.pi * i / n
            a1 = 2 * math.pi * (i + 1) / n
            # Tilted top ellipse (sloped 45 deg)
            x0, x1 = 0.50 + 0.26 * math.cos(a0), 0.50 + 0.26 * math.cos(a1)
            y0 = 0.52 + 0.24 * math.cos(a0) + 0.08 * math.sin(a0)
            y1 = 0.52 + 0.24 * math.cos(a1) + 0.08 * math.sin(a1)
            segs.append((x0, y0, x1, y1))
            if i >= n // 2:
                segs.append((
                    0.50 + 0.26 * math.cos(a0), 0.24 + 0.08 * math.sin(a0),
                    0.50 + 0.26 * math.cos(a1), 0.24 + 0.08 * math.sin(a1),
                ))
        segs.append((0.24, 0.24, 0.24, 0.28))
        segs.append((0.76, 0.24, 0.76, 0.76))
        return segs
    elif shape_id == "NEG_CYL":
        # Square outer voxel + circular center bore icon
        segs = [
            (0.18, 0.18, 0.82, 0.18), (0.82, 0.18, 0.82, 0.82),
            (0.82, 0.82, 0.18, 0.82), (0.18, 0.82, 0.18, 0.18),
        ]
        n = 12
        for i in range(n):
            a0 = 2 * math.pi * i / n
            a1 = 2 * math.pi * (i + 1) / n
            segs.append((
                0.50 + 0.21 * math.cos(a0), 0.50 + 0.21 * math.sin(a0),
                0.50 + 0.21 * math.cos(a1), 0.50 + 0.21 * math.sin(a1),
            ))
        return segs
    elif shape_id == "PYRAMID":
        return [
            (0.18, 0.22, 0.82, 0.22), (0.18, 0.22, 0.50, 0.84),
            (0.82, 0.22, 0.50, 0.84), (0.50, 0.84, 0.50, 0.22),
            (0.18, 0.22, 0.34, 0.36), (0.82, 0.22, 0.66, 0.36),
        ]
    elif shape_id == "BEVEL_CUBE":
        return [
            (0.32, 0.16, 0.68, 0.16), (0.68, 0.16, 0.84, 0.32),
            (0.84, 0.32, 0.84, 0.68), (0.84, 0.68, 0.68, 0.84),
            (0.68, 0.84, 0.32, 0.84), (0.32, 0.84, 0.16, 0.68),
            (0.16, 0.68, 0.16, 0.32), (0.16, 0.32, 0.32, 0.16),
        ]
    elif shape_id == "ARCH":
        segs = [(0.18, 0.82, 0.82, 0.82), (0.82, 0.82, 0.82, 0.18)]
        n = 8
        for i in range(n):
            a0 = (math.pi * 0.5) * (i / n)
            a1 = (math.pi * 0.5) * ((i + 1) / n)
            segs.append((
                0.18 + 0.64 * math.cos(a0), 0.18 + 0.64 * math.sin(a0),
                0.18 + 0.64 * math.cos(a1), 0.18 + 0.64 * math.sin(a1),
            ))
        return segs
    elif shape_id == "STAIRS":
        return [
            (0.16, 0.18, 0.84, 0.18), (0.84, 0.18, 0.84, 0.82),
            (0.16, 0.18, 0.16, 0.39), (0.16, 0.39, 0.39, 0.39),
            (0.39, 0.39, 0.39, 0.60), (0.39, 0.60, 0.61, 0.60),
            (0.61, 0.60, 0.61, 0.82), (0.61, 0.82, 0.84, 0.82),
        ]
    return []
