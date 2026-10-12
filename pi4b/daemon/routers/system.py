from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from typing import Optional
import subprocess
import logging
import urllib.request
import json

router = APIRouter()

@router.post("/vosk/start")
async def start_vosk():
    try:
        subprocess.run(["sudo", "-n", "systemctl", "start", "vosk-server.service"], check=False)
        return {"status": "ok", "launched": True, "vosk_ready": False}
    except Exception as e:
        logging.error(f"Failed to launch Vosk: {e}")
        return {"status": "failed"}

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

    s_tel = backend.get_servo_telemetry()
    s7 = s_tel["servos"][7]
    curr_norm = s7["normalized"] if s7["normalized"] is not None else 50.0

    step_pct = 12.5  # 12.5% step (1/8th of span)
    if cmd.direction == "left":
        target = max(0.0, curr_norm - step_pct)
    elif cmd.direction == "right":
        target = min(100.0, curr_norm + step_pct)
    elif cmd.ticks is not None:
        rmin = backend.follower_config["aux_7"]["range_min"]
        rmax = backend.follower_config["aux_7"]["range_max"]
        span = float(abs(rmax - rmin))
        target = max(0.0, min(100.0, curr_norm + (cmd.ticks / span * 100.0)))
    else:
        target = curr_norm

    success = backend.set_servo_target(7, target)
    at_limit = (target <= 0.0 or target >= 100.0)
    return {
        "status": "ok" if success else "error",
        "target": target,
        "at_limit": at_limit,
        "message": "limit reached" if at_limit else "stepped"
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

