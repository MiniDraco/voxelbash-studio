"""
Index Paladin 3 (mechs, power-armor, weapons, handhelds, missiles, vehicles)
and FoliageForge pre-baked trees/grass into the `extra_parts` table inside
`bashkit150k.sqlite` so Kitbash Studio can browse, filter, thumbnail, and
click-to-snap all ~159,000+ parts seamlessly.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

DB_PATH = Path(r"C:\Users\gamma\.gemini\antigravity\scratch\blender-machine-kitbash\bashkit150k.sqlite")

SOURCES = [
    # (category, root_path, preferred_ext_order)
    ("mechs", Path(r"K:\projects\Palidin 3\parts"), (".glb", ".obj")),
    ("mechs", Path(r"K:\projects\Palidin 3\power-armor"), (".glb", ".obj")),
    ("weapons", Path(r"K:\projects\Palidin 3\weapons"), (".glb", ".obj")),
    ("weapons", Path(r"K:\projects\Palidin 3\handheld"), (".glb", ".obj")),
    ("weapons", Path(r"K:\projects\Palidin 3\missiles"), (".glb", ".obj")),
    ("vehicles", Path(r"K:\projects\Palidin 3\vehicles"), (".glb", ".obj")),
    ("ships", Path(r"K:\projects\voidlancer\fleet"), (".glb", ".obj")),
    ("ships", Path(r"K:\projects\voidlancer\kitbash"), (".glb", ".obj")),
    ("foliage", Path(r"K:\projects\foliageforge\out"), (".glb",)),
]


def main() -> None:
    t0 = time.perf_counter()
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS extra_parts")
    cur.execute(
        """
        CREATE TABLE extra_parts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cat TEXT NOT NULL,
            subcat TEXT NOT NULL,
            name TEXT NOT NULL,
            filepath TEXT NOT NULL,
            ext TEXT NOT NULL
        )
        """
    )

    counts: dict[str, int] = {}
    batch = []
    seen_stems: set[tuple[str, str]] = set()

    for cat, root, exts in SOURCES:
        if not root.exists():
            continue
        # Prefer .glb over .obj when both exist for the same stem
        for ext in exts:
            for p in sorted(root.rglob(f"*{ext}")):
                if any(skip in p.parts for skip in (".git", ".handoff", "node_modules", "__pycache__", "tmp", "broken")):
                    continue
                if p.stat().st_size < 512:
                    continue
                stem_key = (cat, p.stem.lower())
                if stem_key in seen_stems:
                    continue
                seen_stems.add(stem_key)
                rel = p.relative_to(root)
                subcat = rel.parts[0] if len(rel.parts) > 1 else root.name
                batch.append((cat, subcat.lower(), p.stem, str(p), ext.lower()))
                counts[cat] = counts.get(cat, 0) + 1

    cur.executemany("INSERT INTO extra_parts (cat, subcat, name, filepath, ext) VALUES (?,?,?,?,?)", batch)
    cur.execute("CREATE INDEX idx_extra_cat ON extra_parts(cat, subcat, name)")
    conn.commit()
    conn.close()

    print(f"[EXTRA INDEX] Indexed {len(batch):,} extra parts in {time.perf_counter() - t0:.2f}s:")
    for k, v in sorted(counts.items()):
        print(f"  {k:10s}: {v:,}")


if __name__ == "__main__":
    main()
