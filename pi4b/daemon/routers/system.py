from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from typing import Optional
import logging
import threading
import time
import urllib.request
import json

from pi4b.media.audio_player import get_audio_file, play_audio
from pi4b.daemon import network_resolver

router = APIRouter()

@router.get("/vosk/status")
async def vosk_status():
    try:
        req = urllib.request.Request("http://127.0.0.1:8059/health", method="GET")
        with urllib.request.urlopen(req, timeout=1.0) as response:
            if response.status == 200:
                data = json.loads(response.read().decode())
                return {"vosk_ready": data["status"] == "ready"}
    except Exception as e:
        logging.error(f"Failed to check Vosk status: {e}")
    return {"vosk_ready": False}

class PedestalStepRequest(BaseModel):
    direction: Optional[str] = None
    ticks: Optional[int] = None
    app_name: Optional[str] = "ui"

@router.post("/pedestal_step")
async def step_pedestal(cmd: PedestalStepRequest, request: Request):
    backend = request.app.state.backend
    app_manager = request.app.state.app_manager
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")

    if not cmd.direction:
        raise HTTPException(status_code=400, detail="Missing required 'direction' parameter ('left' or 'right')")

    direction = cmd.direction.lower()
    ok, moved, msg, target_pct, at_limit = backend.step_pedestal_preset(direction)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)

    if not moved and at_limit:
        wav = get_audio_file("incorrect")
        if wav:
            play_audio(wav)
    elif moved:
        wav = get_audio_file("smw_pipe")
        if wav:
            play_audio(wav)

    return {
        "status": "ok",
        "target": target_pct,
        "moved": moved,
        "at_limit": at_limit,
        "message": msg
    }

class GantryStepRequest(BaseModel):
    direction: str
    app_name: Optional[str] = "ui"

@router.post("/gantry_step")
async def step_gantry(cmd: GantryStepRequest, request: Request):
    backend = request.app.state.backend
    app_manager = request.app.state.app_manager
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")

    direction = cmd.direction.lower()
    ok, moved, msg, target_ticks, at_limit = backend.step_gantry(direction)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)

    if not moved and at_limit:
        wav = get_audio_file("incorrect")
        if wav:
            play_audio(wav)

    return {
        "status": "ok",
        "target": target_ticks,
        "moved": moved,
        "at_limit": at_limit,
        "message": msg
    }

class SyncPositionRequest(BaseModel):
    id: int
    pos: int
    app_name: Optional[str] = "ui"

@router.post("/sync_position")
async def sync_position(cmd: SyncPositionRequest, request: Request):
    backend = request.app.state.backend
    app_manager = request.app.state.app_manager
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")

    if hasattr(backend, "sync_gantry_position") and cmd.id == 8:
        real_pos = backend.sync_gantry_position(cmd.pos)
        return {"status": "ok", "pos": real_pos}
    else:
        motor_name = backend.motor_id_to_name[cmd.id]
        rmin = backend.follower_config[motor_name]["range_min"]
        rmax = backend.follower_config[motor_name]["range_max"]
        norm = max(0.0, min(100.0, ((cmd.pos - rmin) / float(rmax - rmin)) * 100.0))
        success = backend.set_servo_target(cmd.id, norm)
        return {"status": "ok" if success else "error", "normalized": norm}


class SetConfigRequest(BaseModel):
    volume_pct: Optional[int] = None
    rover_max_speed_pct: Optional[int] = None
    arm_speed_sec: Optional[float] = None
    clack_threshold: Optional[int] = None


@router.get("/config")
async def get_config(request: Request):
    backend = request.app.state.backend
    return {
        "status": "ok",
        "config": backend.get_system_config(),
        "config_limits": backend.get_config_limits(),
    }


@router.post("/set_config")
async def set_config(cmd: SetConfigRequest, request: Request):
    backend = request.app.state.backend
    updates = {}
    if cmd.volume_pct is not None:
        updates["volume_pct"] = cmd.volume_pct
    if cmd.rover_max_speed_pct is not None:
        updates["rover_max_speed_pct"] = cmd.rover_max_speed_pct
    if cmd.arm_speed_sec is not None:
        updates["arm_speed_sec"] = cmd.arm_speed_sec
    if cmd.clack_threshold is not None:
        updates["clack_threshold"] = cmd.clack_threshold

    updated_cfg = backend.update_system_config(updates)
    return {
        "status": "ok",
        "config": updated_cfg,
        "config_limits": backend.get_config_limits(),
    }


_leader_cache_lock = threading.Lock()
_leader_cache = {
    "running": False,
    "pid": "",
    "last_checked": 0.0,
    "polling": False,
}


def _refresh_leader_status_bg() -> None:
    try:
        mac_ip = network_resolver.get_mac_ip(prefer_port=8087)
        url = f"http://{mac_ip}:8087/api/status"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=0.8) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                with _leader_cache_lock:
                    _leader_cache["running"] = bool(data["running"])
                    _leader_cache["pid"] = str(data["pid"])
                    _leader_cache["last_checked"] = time.monotonic()
    except Exception as exc:
        logging.debug("Leader status poll failed: %s", exc)
        with _leader_cache_lock:
            _leader_cache["running"] = False
            _leader_cache["pid"] = ""
            _leader_cache["last_checked"] = time.monotonic()
    finally:
        with _leader_cache_lock:
            _leader_cache["polling"] = False


def get_cached_leader_status() -> dict:
    now = time.monotonic()
    should_spawn = False
    with _leader_cache_lock:
        if (now - _leader_cache["last_checked"] > 1.0) and not _leader_cache["polling"]:
            _leader_cache["polling"] = True
            should_spawn = True
        snapshot = {
            "running": _leader_cache["running"],
            "pid": _leader_cache["pid"],
        }
    if should_spawn:
        threading.Thread(target=_refresh_leader_status_bg, daemon=True).start()
    return snapshot


class TeleopToggleRequest(BaseModel):
    action: str = "start"


@router.post("/mac_leader_toggle")
async def mac_leader_toggle(cmd: TeleopToggleRequest):
    action = cmd.action.strip().lower()
    if action not in ("start", "stop"):
        raise HTTPException(status_code=400, detail="action must be 'start' or 'stop'")
    mac_ip = network_resolver.get_mac_ip(prefer_port=8087)
    url = f"http://{mac_ip}:8087/api/{action}"
    try:
        req = urllib.request.Request(
            url,
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            with _leader_cache_lock:
                _leader_cache["running"] = bool(data["running"])
                _leader_cache["pid"] = str(data["pid"])
                _leader_cache["last_checked"] = time.monotonic()
            return data
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Mac leader {action} failed ({url}): {exc}") from exc


@router.post("/follower_toggle")
async def follower_toggle(cmd: TeleopToggleRequest, request: Request):
    from pi4b.daemon.routers.apps import execute_stop_app
    action = cmd.action.strip().lower()
    app_manager = request.app.state.app_manager
    if action == "stop":
        execute_stop_app(app_manager, send_sigint=True, move_to_transition=True)
        return {"status": "stopped", "app": "teleop_app"}
    elif action == "start":
        ok = app_manager.launch_app("teleop_app")
        return {"status": "started" if ok else "failed", "app": "teleop_app"}
    else:
        raise HTTPException(status_code=400, detail="action must be 'start' or 'stop'")


@router.post("/clack_pose_toggle")
async def clack_pose_toggle(cmd: TeleopToggleRequest, request: Request):
    from pi4b.daemon.routers.apps import execute_stop_app
    action = cmd.action.strip().lower()
    app_manager = request.app.state.app_manager
    if action == "stop":
        execute_stop_app(app_manager, send_sigint=True, move_to_transition=True)
        return {"status": "stopped", "app": "piranha_pose_app", "running": False}
    elif action == "start":
        ok = app_manager.launch_app("piranha_pose_app")
        return {"status": "started" if ok else "failed", "app": "piranha_pose_app", "running": bool(ok)}
    else:
        raise HTTPException(status_code=400, detail="action must be 'start' or 'stop'")


