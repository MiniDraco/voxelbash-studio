"""
Localhost TCP Bridge for VoxelBash MCP Server (127.0.0.1:9877).
Receives JSON-RPC-like commands from `mcp_server.py` on a background thread
and executes all Blender bpy/bmesh operations safely on Blender's main thread
via a `bpy.app.timers` queue.
"""

import json
import math
import os
import queue
import socket
import threading
import bpy
from mathutils import Vector, Euler

from .state import STATE
from . import voxel_ops, shapes

MCP_HOST = "127.0.0.1"
MCP_PORT = 9877

_SERVER_SOCK = None
_SERVER_THREAD = None
_RUNNING = False
_CMD_QUEUE = queue.Queue()


def _execute_command(cmd: str, args: dict):
    """Runs strictly on Blender's main thread."""
    if cmd == "get_scene_info":
        blocks = []
        for o in voxel_ops._all_voxels():
            p = o.matrix_world.translation
            blocks.append({
                "name": o.name,
                "shape": o.get("vb_shape", "CUBE"),
                "pos": [round(p.x, 4), round(p.y, 4), round(p.z, 4)],
                "size": float(o.get("vb_grid_size", 1.0)),
                "color_idx": int(o.get("vb_color_idx", 0)),
                "ghosted": bool(o.get("vb_ghosted", False)),
            })
        return {
            "grid_size": STATE.grid_size,
            "sub_grid_size": STATE.sub_grid_size,
            "grid_divisor": STATE.grid_divisor,
            "tool_mode": STATE.tool_mode,
            "block_count": len(blocks),
            "blocks": blocks[:500],
            "shapes": shapes.SHAPE_ORDER,
            "colors": [c[0] for c in voxel_ops.COLOR_SWATCHES],
        }

    elif cmd == "place_voxel":
        pos = Vector((float(args["x"]), float(args["y"]), float(args["z"])))
        sh = str(args.get("shape", "CUBE")).upper()
        if sh not in shapes.SHAPE_META:
            sh = "CUBE"
        sz = float(args.get("size", STATE.grid_size))
        rot_z = float(args.get("rot_z", 0.0))
        rot_mat = Euler((0.0, 0.0, math.radians(rot_z)), "XYZ").to_matrix().to_4x4()
        cut = bool(args.get("cut_mode", False))
        if "color_idx" in args:
            STATE.active_texture_index = -1
            STATE.color_index = max(0, min(len(voxel_ops.COLOR_SWATCHES) - 1, int(args["color_idx"])))
        obj = voxel_ops.place_block(pos, shape_id=sh, size=sz, rot_mat=rot_mat, cut_mode=cut, allow_mirror=False)
        voxel_ops.push_undo("MCP Place Voxel")
        return {"ok": obj is not None, "name": obj.name if obj else None}

    elif cmd == "place_batch":
        items = args.get("voxels", [])
        sz = float(args.get("size", STATE.grid_size))
        if "color_idx" in args:
            STATE.active_texture_index = -1
            STATE.color_index = max(0, min(len(voxel_ops.COLOR_SWATCHES) - 1, int(args["color_idx"])))
        cells = []
        for it in items:
            pos = Vector((float(it["x"]), float(it["y"]), float(it["z"])))
            sh = str(it.get("shape", "CUBE")).upper()
            if sh not in shapes.SHAPE_META:
                sh = "CUBE"
            rot_z = float(it.get("rot_z", 0.0))
            rmat = Euler((0.0, 0.0, math.radians(rot_z)), "XYZ").to_matrix().to_4x4()
            cells.append((pos, sh, rmat))
        prev_mx, prev_my, prev_mz = STATE.mirror_x, STATE.mirror_y, STATE.mirror_z
        STATE.mirror_x = STATE.mirror_y = STATE.mirror_z = False
        placed = voxel_ops.place_blocks_batch(cells, sz, cut_mode=False)
        STATE.mirror_x, STATE.mirror_y, STATE.mirror_z = prev_mx, prev_my, prev_mz
        voxel_ops.push_undo("MCP Place Batch")
        return {"placed": placed}

    elif cmd == "erase_voxel":
        name = args.get("name")
        target = bpy.data.objects.get(name) if name else None
        if target is None and all(k in args for k in ("x", "y", "z")):
            p = Vector((float(args["x"]), float(args["y"]), float(args["z"])))
            for o in voxel_ops._all_voxels():
                if (o.matrix_world.translation - p).length < float(o.get("vb_grid_size", 1.0)) * 0.4:
                    target = o
                    break
        ok = voxel_ops.erase_block(target, allow_mirror=False) if target else False
        if ok:
            voxel_ops.push_undo("MCP Erase Voxel")
        return {"erased": ok}

    elif cmd == "clear_scene":
        removed = 0
        for o in list(voxel_ops._all_voxels()):
            if voxel_ops.erase_block(o, allow_mirror=False):
                removed += 1
        STATE.selected_names.clear()
        voxel_ops.push_undo("MCP Clear Scene")
        return {"removed": removed}

    elif cmd == "solve_corners":
        names = args.get("names")
        if names:
            STATE.selected_names = [n for n in names if n in bpy.data.objects]
        else:
            STATE.selected_names = [o.name for o in voxel_ops._all_voxels()]
        count = voxel_ops.solve_selected_corners()
        return {"solved": count}

    elif cmd == "paint_voxels":
        names = args.get("names")
        cidx = int(args.get("color_idx", 0))
        if names:
            STATE.selected_names = [n for n in names if n in bpy.data.objects]
        voxel_ops.paint_selected_voxels(cidx)
        return {"painted": len(STATE.selected_names), "color": voxel_ops.COLOR_SWATCHES[STATE.color_index][0]}

    elif cmd == "export_raw_voxels":
        export_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "exports")
        os.makedirs(export_dir, exist_ok=True)
        fname = str(args.get("filename", "voxelbash_raw.vbash.json"))
        fpath = os.path.join(export_dir, fname)
        voxels = []
        for o in voxel_ops._all_voxels():
            p = o.matrix_world.translation
            r = o.matrix_world.to_euler("XYZ")
            voxels.append({
                "name": o.name,
                "shape": o.get("vb_shape", "CUBE"),
                "pos": [round(p.x, 5), round(p.y, 5), round(p.z, 5)],
                "rot_deg": [round(math.degrees(r.x), 2), round(math.degrees(r.y), 2), round(math.degrees(r.z), 2)],
                "size": float(o.get("vb_grid_size", 1.0)),
                "color_idx": int(o.get("vb_color_idx", 0)),
                "color_name": voxel_ops.COLOR_SWATCHES[int(o.get("vb_color_idx", 0)) % len(voxel_ops.COLOR_SWATCHES)][0],
            })
        with open(fpath, "w", encoding="utf-8") as f:
            json.dump({"format": "voxelbash_v1", "voxel_count": len(voxels), "voxels": voxels}, f, indent=2)
        return {"path": fpath, "voxel_count": len(voxels)}

    elif cmd == "export_godot_glb":
        fpath = voxel_ops.export_godot_glb(bpy.context)
        return {"path": fpath}

    elif cmd == "save_project":
        fpath = voxel_ops.save_project()
        return {"path": fpath}

    raise ValueError(f"Unknown VoxelBash MCP command: {cmd}")


def _pump_main_thread():
    if not _RUNNING:
        return None
    while not _CMD_QUEUE.empty():
        try:
            req, resp_evt, box = _CMD_QUEUE.get_nowait()
        except queue.Empty:
            break
        try:
            res = _execute_command(req.get("cmd", ""), req.get("args", {}))
            box["resp"] = {"ok": True, "result": res}
        except Exception as ex:
            box["resp"] = {"ok": False, "error": str(ex)}
        resp_evt.set()
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    return 0.03


def _handle_client(conn):
    try:
        buf = b""
        while _RUNNING:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if not line.strip():
                    continue
                req = json.loads(line.decode("utf-8"))
                evt = threading.Event()
                box = {}
                _CMD_QUEUE.put((req, evt, box))
                if evt.wait(timeout=15.0):
                    resp = box.get("resp", {"ok": False, "error": "Empty response"})
                else:
                    resp = {"ok": False, "error": "Timed out waiting for Blender main thread"}
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _server_loop():
    global _SERVER_SOCK
    while _RUNNING and _SERVER_SOCK is not None:
        try:
            conn, _addr = _SERVER_SOCK.accept()
            t = threading.Thread(target=_handle_client, args=(conn,), daemon=True)
            t.start()
        except OSError:
            break


def start_bridge():
    global _SERVER_SOCK, _SERVER_THREAD, _RUNNING
    if _RUNNING:
        return True
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((MCP_HOST, MCP_PORT))
        sock.listen(8)
        _SERVER_SOCK = sock
        _RUNNING = True
        _SERVER_THREAD = threading.Thread(target=_server_loop, daemon=True)
        _SERVER_THREAD.start()
        bpy.app.timers.register(_pump_main_thread, first_interval=0.05)
        return True
    except Exception:
        return False


def stop_bridge():
    global _SERVER_SOCK, _RUNNING
    _RUNNING = False
    if _SERVER_SOCK is not None:
        try:
            _SERVER_SOCK.close()
        except Exception:
            pass
        _SERVER_SOCK = None
