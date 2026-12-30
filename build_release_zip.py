"""
Build a bulletproof, self-contained Blender 4.5 Add-on release zip:
  dist/VoxelBash_Studio_v1.0.zip

Structure inside the zip (100% compatible with Blender's 'Install from Disk...'):
  voxelbash/
    __init__.py (+ all voxelbash/*.py modules)
    _bundled/forgekit/  (complete ForgeKit Parametric CAD engine)
    thumbs/             (pre-rendered Hardware + Nature thumbnails + catalog.json)
    tools/run_paladin_gen.py
    README.md
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ADDON_VB = ROOT / "addon" / "voxelbash"
ADDON_FK = ROOT / "addon" / "forgekit"
THUMBS = ROOT / "thumbs"
TOOLS = ROOT / "tools"
DIST = ROOT / "dist"
DIST.mkdir(parents=True, exist_ok=True)

OUT_ZIP = DIST / "VoxelBash_Studio_v1.0.zip"
SKIP_PARTS = {"__pycache__", ".git", ".pytest_cache", ".DS_Store"}


def _should_skip(p: Path) -> bool:
    if any(part in SKIP_PARTS for part in p.parts):
        return True
    if p.suffix.lower() in {".pyc", ".pyo", ".blend1", ".tmp"}:
        return True
    return False


def build():
    count = 0
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        # 1. Core voxelbash addon Python files
        for p in sorted(ADDON_VB.rglob("*")):
            if p.is_file() and not _should_skip(p):
                arc = Path("voxelbash") / p.relative_to(ADDON_VB)
                zf.write(p, arc.as_posix())
                count += 1

        # 2. Bundled ForgeKit CAD inside voxelbash/_bundled/forgekit/
        for p in sorted(ADDON_FK.rglob("*")):
            if p.is_file() and not _should_skip(p):
                arc = Path("voxelbash/_bundled/forgekit") / p.relative_to(ADDON_FK)
                zf.write(p, arc.as_posix())
                count += 1

        # 3. Pre-rendered standalone thumbnails (hw_*.png, nat_*.png, catalog.json)
        if THUMBS.is_dir():
            for p in sorted(THUMBS.iterdir()):
                if p.is_file() and (p.name.startswith(("hw_", "nat_")) or p.name == "catalog.json"):
                    arc = Path("voxelbash/thumbs") / p.name
                    zf.write(p, arc.as_posix())
                    count += 1

        # 4. Tools & README
        runner = TOOLS / "run_paladin_gen.py"
        if runner.is_file():
            zf.write(runner, "voxelbash/tools/run_paladin_gen.py")
            count += 1
        readme = ROOT / "README.md"
        if readme.is_file():
            zf.write(readme, "voxelbash/README.md")
            count += 1

    size_kb = OUT_ZIP.stat().st_size / 1024.0
    print(f"[ZIP] Built bulletproof release -> {OUT_ZIP} ({count} files, {size_kb:.1f} KB)")


if __name__ == "__main__":
    build()
