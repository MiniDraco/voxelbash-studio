#!/usr/bin/env python3
"""
VoxelBash Model Context Protocol (MCP) Stdio Server (JSON-RPC 2.0, zero external dependencies).
Connects any MCP client (Antigravity, Claude, Cursor, Godot AI tools) directly to a live
VoxelBash Studio session running on 127.0.0.1:9877.
"""

import json
import os
import socket
import sys

BRIDGE_HOST = os.environ.get("VOXELBASH_MCP_HOST", "127.0.0.1")
BRIDGE_PORT = int(os.environ.get("VOXELBASH_MCP_PORT", "9877"))

TOOLS = [
    {
        "name": "voxelbash_get_scene_info",
        "description": "Get current VoxelBash grid state, available shapes/colors, and all placed voxels.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "voxelbash_place_voxel",
        "description": "Place a single VoxelBash block (or boolean cut) at (x, y, z) with shape, size, rotation, and color.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "z": {"type": "number"},
                "shape": {"type": "string", "description": "CUBE, HALF, SLOPE_1X1, SLOPE_2X1, CORNER, INV_CORNER, WEDGE, CYLINDER, SLOPE_CYL, NEG_CYL, PYRAMID, BEVEL_CUBE, ARCH, STAIRS"},
                "size": {"type": "number", "description": "Block size in meters (e.g. 1.0, 0.5, 0.25)"},
                "rot_z": {"type": "number", "description": "Z rotation in degrees (0, 90, 180, 270)"},
                "color_idx": {"type": "integer", "description": "Color swatch index 0..19"},
                "cut_mode": {"type": "boolean", "description": "If true, carves a live boolean cutout"},
            },
            "required": ["x", "y", "z"],
        },
    },
    {
        "name": "voxelbash_place_batch",
        "description": "Rapidly place a batch of voxels in one call (ideal for walls, hulls, and conduit runs).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "size": {"type": "number"},
                "color_idx": {"type": "integer"},
                "voxels": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "z": {"type": "number"},
                            "shape": {"type": "string"},
                            "rot_z": {"type": "number"},
                        },
                        "required": ["x", "y", "z"],
                    },
                },
            },
            "required": ["voxels"],
        },
    },
    {
        "name": "voxelbash_erase_voxel",
        "description": "Erase a placed voxel by object name or (x, y, z) coordinate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "z": {"type": "number"},
            },
        },
    },
    {
        "name": "voxelbash_clear_scene",
        "description": "Remove all placed VoxelBash blocks from the active scene.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "voxelbash_solve_corners",
        "description": "Run the 3D Auto-Corner Solver on specified block names (or all blocks if omitted).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "names": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "voxelbash_paint_voxels",
        "description": "Paint specified blocks (or current selection) with a color swatch index (0..19).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "color_idx": {"type": "integer"},
                "names": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["color_idx"],
        },
    },
    {
        "name": "voxelbash_export_raw_voxels",
        "description": "Export raw multi-scale voxel data (.vbash.json) for runtime Godot voxel/conduit systems.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "default": "voxelbash_raw.vbash.json"},
            },
        },
    },
    {
        "name": "voxelbash_export_godot_glb",
        "description": "Export the current VoxelBash model to a Godot-ready .glb file.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "voxelbash_save_project",
        "description": "Save the current VoxelBash .blend project.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _call_bridge(cmd: str, args: dict):
    try:
        with socket.create_connection((BRIDGE_HOST, BRIDGE_PORT), timeout=15.0) as sock:
            payload = (json.dumps({"cmd": cmd, "args": args}) + "\n").encode("utf-8")
            sock.sendall(payload)
            buf = b""
            while b"\n" not in buf:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
            if not buf.strip():
                return {"ok": False, "error": "No response from VoxelBash"}
            return json.loads(buf.decode("utf-8").splitlines()[0])
    except ConnectionRefusedError:
        return {
            "ok": False,
            "error": "VoxelBash is not running (could not connect to 127.0.0.1:9876). Launch VoxelBash first.",
        }
    except Exception as ex:
        return {"ok": False, "error": str(ex)}


def _send(obj: dict):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue

        msg_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}

        if method == "initialize":
            _send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "voxelbash-mcp", "version": "0.1.0"},
                },
            })
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            tname = params.get("name", "")
            targs = params.get("arguments") or {}
            cmd = tname[len("voxelbash_"):] if tname.startswith("voxelbash_") else tname
            res = _call_bridge(cmd, targs)
            _send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, indent=2)}],
                    "isError": not res.get("ok", False),
                },
            })
        elif msg_id is not None:
            _send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })


if __name__ == "__main__":
    main()
