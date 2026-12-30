"""
Companion Bridge between VoxelBash Studio and Master Godot Vault (`MiniDraco/godot-master-vault`).

Allows VoxelBash Studio (and AI agents) to detect the companion `godot-master-vault/vault.sqlite`
database alongside VoxelBash without coupling the two repositories.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

VAULT_REPO_URL = "https://github.com/MiniDraco/godot-master-vault"
_CANDIDATES = [
    Path(__file__).resolve().parents[3] / "godot-master-vault" / "vault.sqlite",
    Path(r"C:\Users\gamma\.gemini\antigravity\scratch\godot-master-vault\vault.sqlite"),
]


def find_vault_db() -> Path | None:
    for p in _CANDIDATES:
        if p.is_file():
            return p
    return None


def vault_status() -> dict:
    db = find_vault_db()
    if db is None:
        return {"connected": False, "repo_url": VAULT_REPO_URL, "chunks": 0, "assets": 0}
    try:
        conn = sqlite3.connect(str(db))
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        assets = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        conn.close()
        return {"connected": True, "db_path": str(db), "repo_url": VAULT_REPO_URL, "chunks": chunks, "assets": assets}
    except Exception as exc:
        return {"connected": False, "error": str(exc), "repo_url": VAULT_REPO_URL}
