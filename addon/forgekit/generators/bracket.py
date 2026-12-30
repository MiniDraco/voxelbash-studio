"""L-bracket: a base plate and an upright plate sharing a corner, with bolt holes.

Units are millimetres (1 Blender unit = 1 mm). The base lies on XY from x=0 to
leg_a, the upright rises along Z from z=0 to leg_b; both span `width` in Y,
centred on Y=0. Holes are split between the two legs (base gets the extra one).
"""
import math
import random

from mathutils import Vector

from ..core import meshutil
from ..core.registry import generator


def _hole_layout(n, leg_len, thick, width, hole_d, rng, jitter):
    """Hole centres for one leg as (along, across) pairs, along measured from the corner."""
    if n <= 0:
        return []
    cols = 2 if n % 2 == 0 and width >= 4 * hole_d else 1
    rows = n // cols if cols == 2 else n
    start, end = thick + hole_d, leg_len - hole_d
    if end <= start:
        raise ValueError(f"leg of {leg_len} mm too short for {hole_d} mm holes")
    alongs = [(start + end) / 2] if rows == 1 else \
        [start + (end - start) * r / (rows - 1) for r in range(rows)]
    acrosses = [0.0] if cols == 1 else [-width / 4, width / 4]
    return [(a + rng.uniform(-jitter, jitter), c + rng.uniform(-jitter, jitter))
            for a in alongs for c in acrosses]


@generator("bracket", defaults=dict(
    width=30.0, leg_a=40.0, leg_b=30.0, thickness=4.0,
    holes=4, hole_d=5.0, bevel=0.6, seed=0, jitter=0.3, segments=32))
def build(p):
    """Returns (Mesh, meta)."""
    rng = random.Random(p["seed"])
    w, t, a, b = p["width"], p["thickness"], p["leg_a"], p["leg_b"]
    coll = meshutil.temp_collection()
    temps = []
    try:
        base = meshutil.rounded_box("fk_base", (0, -w / 2, 0), (a, w / 2, t), p["bevel"], coll)
        upright = meshutil.rounded_box("fk_up", (0, -w / 2, 0), (t, w / 2, b), p["bevel"], coll)
        temps += [base, upright]
        ops = [('UNION', upright)]

        n_base = math.ceil(p["holes"] / 2)
        n_up = p["holes"] - n_base
        sockets = []
        r, depth = p["hole_d"] / 2, t * 4
        for along, across in _hole_layout(n_base, a, t, w, p["hole_d"], rng, p["jitter"]):
            c = Vector((along, across, t / 2))
            cyl = meshutil.cylinder("fk_hole", c, (0, 0, 1), r, depth, coll, p["segments"])
            temps.append(cyl)
            ops.append(('DIFFERENCE', cyl))
            sockets.append({"type": "bolt", "pos": [c.x, c.y, t], "normal": [0, 0, 1], "d": p["hole_d"]})
        for along, across in _hole_layout(n_up, b, t, w, p["hole_d"], rng, p["jitter"]):
            c = Vector((t / 2, across, along))
            cyl = meshutil.cylinder("fk_hole", c, (1, 0, 0), r, depth, coll, p["segments"])
            temps.append(cyl)
            ops.append(('DIFFERENCE', cyl))
            sockets.append({"type": "bolt", "pos": [t, c.y, c.z], "normal": [1, 0, 0], "d": p["hole_d"]})

        # smooth hole walls and bevels, flat plates; merges copy these normals
        me = meshutil.weighted_normals(meshutil.boolean_chain(base, ops), sharp_deg=35)
    finally:
        meshutil.purge(temps)
    meta = {"part_type": "mounting", "sockets": sockets,
            "bbox_mm": [max(a, t), w, max(b, t)]}
    return me, meta
