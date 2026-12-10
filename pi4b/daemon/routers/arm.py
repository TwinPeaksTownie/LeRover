import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

router = APIRouter(prefix="/arm", tags=["arm"])

_PRESETS_DIR = Path(__file__).resolve().parents[2] / "apps" / "preset_app" / "presets"
_VALID_MODES = {"normal", "demo", "angry", "dance", "scene"}
_ID_TO_JOINT_NAME = {
    1: "shoulder_pan",
    2: "shoulder_lift",
    3: "elbow_flex",
    4: "wrist_flex",
    5: "wrist_roll",
    6: "gripper",
}


def _clean_mode(mode: Optional[str]) -> str:
    m = str(mode or "normal").strip().lower()
    return m if m in _VALID_MODES else "normal"


def _presets_path(mode: str) -> Path:
    return _PRESETS_DIR / f"presets_{_clean_mode(mode)}.json"


def _load_presets(mode: str) -> Dict[str, Any]:
    fpath = _presets_path(mode)
    if not fpath.exists():
        return {}
    return json.loads(fpath.read_text(encoding="utf-8"))


def _save_presets(mode: str, presets: Dict[str, Any]) -> None:
    fpath = _presets_path(mode)
    fpath.parent.mkdir(parents=True, exist_ok=True)
    fpath.write_text(json.dumps(presets, indent=2) + "\n", encoding="utf-8")


def _capture_live_pose(request: Request) -> Dict[str, Any]:
    backend = request.app.state.backend
    s_tel = backend.get_servo_telemetry()
    servos = s_tel.get("servos", {})

    norm_by_name: Dict[str, float] = {}
    norm_by_id: Dict[int, float] = {}
    raw_ticks: Dict[str, int] = {}

    for sid in range(1, 7):
        info = servos.get(sid) or servos.get(str(sid))
        if not info or info.get("normalized") is None or info.get("raw") is None:
            raise HTTPException(status_code=503, detail=f"Servo {sid} telemetry unavailable")
        norm_val = round(float(info["normalized"]), 2)
        raw_val = int(info["raw"])
        norm_by_name[_ID_TO_JOINT_NAME[sid]] = norm_val
        norm_by_id[sid] = norm_val
        raw_ticks[str(sid)] = raw_val

    s7 = servos.get(7) or servos.get("7") or {}
    s8 = servos.get(8) or servos.get("8") or {}
    aux = {
        "7": int(s7.get("raw") if s7.get("raw") is not None else 2048),
        "8": int(s8.get("raw") if s8.get("raw") is not None else 2425),
    }

    # Re-engage torque holding the exact captured positions so the arm does not sag
    backend.set_multi_servo_targets(norm_by_id, duration=0.25)

    pose_data = {
        "timestamp": time.time(),
        "normalized": norm_by_name,
        "raw_ticks": raw_ticks,
        "aux": aux,
    }
    request.app.state.last_saved_arm_pose = pose_data
    return pose_data


class ArmTorqueCommand(BaseModel):
    app_name: str = "ui"
    enable: bool
    servo_id: Optional[int] = None


class CommitPresetRequest(BaseModel):
    mode: str = "normal"
    name: Optional[str] = None


class OverwritePresetRequest(BaseModel):
    name: str
    mode: str = "normal"


class MoveToPresetRequest(BaseModel):
    name: str
    duration: float = 1.0
    mode: str = "normal"


class ResumePoseRequest(BaseModel):
    duration: float = 1.0
    mode: str = "normal"


@router.post("/torque")
async def arm_torque(cmd: ArmTorqueCommand, request: Request):
    backend = request.app.state.backend
    app_manager = request.app.state.app_manager
    if cmd.app_name != "ui" and not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
    if cmd.servo_id is not None:
        ok = backend.set_servo_torque(cmd.servo_id, cmd.enable)
    else:
        ok = backend.set_arm_torque(cmd.enable)
    return {"status": "ok" if ok else "error", "enable": cmd.enable}


@router.post("/capture_pose")
async def capture_pose(request: Request):
    pose_data = _capture_live_pose(request)
    return {
        "status": "ok",
        "action": "temporary_saved",
        "normalized": pose_data["normalized"],
        "raw_ticks": pose_data["raw_ticks"],
        "aux": pose_data["aux"],
    }


@router.post("/commit_preset")
async def commit_preset(cmd: CommitPresetRequest, request: Request):
    mode = _clean_mode(cmd.mode)
    pose_data = getattr(request.app.state, "last_saved_arm_pose", None)
    if not isinstance(pose_data, dict):
        pose_data = _capture_live_pose(request)

    presets = _load_presets(mode)
    if cmd.name:
        pose_name = cmd.name.strip()
    else:
        existing_indices = [
            int(k.split("_")[1])
            for k in presets.keys()
            if k.startswith("pose_") and len(k.split("_")) == 2 and k.split("_")[1].isdigit()
        ]
        pose_name = f"pose_{max(existing_indices, default=0) + 1}"

    presets[pose_name] = dict(pose_data)
    _save_presets(mode, presets)
    return {
        "status": "ok",
        "action": "preset_committed",
        "name": pose_name,
        "mode": mode,
        "normalized": pose_data["normalized"],
        "raw_ticks": pose_data["raw_ticks"],
        "aux": pose_data["aux"],
        "total_presets": len(presets),
    }


@router.post("/overwrite_preset")
async def overwrite_preset(cmd: OverwritePresetRequest, request: Request):
    if not cmd.name or not cmd.name.strip():
        raise HTTPException(status_code=400, detail="Preset name is required")
    mode = _clean_mode(cmd.mode)
    pose_data = _capture_live_pose(request)
    presets = _load_presets(mode)
    presets[cmd.name.strip()] = dict(pose_data)
    _save_presets(mode, presets)
    return {
        "status": "ok",
        "action": "preset_overwritten",
        "name": cmd.name.strip(),
        "mode": mode,
        "normalized": pose_data["normalized"],
        "raw_ticks": pose_data["raw_ticks"],
        "aux": pose_data["aux"],
        "total_presets": len(presets),
    }


@router.get("/presets")
async def get_presets(mode: str = Query("normal")):
    clean = _clean_mode(mode)
    return {"status": "ok", "mode": clean, "presets": _load_presets(clean)}


@router.post("/move_to_preset")
async def move_to_preset(cmd: MoveToPresetRequest, request: Request):
    mode = _clean_mode(cmd.mode)
    presets = _load_presets(mode)
    if cmd.name not in presets or "normalized" not in presets[cmd.name]:
        raise HTTPException(status_code=404, detail=f"Preset '{cmd.name}' not found in mode '{mode}'")
    dur = max(0.25, min(5.0, float(cmd.duration or 1.0)))
    ok = request.app.state.backend.interpolate_arm_norm(presets[cmd.name]["normalized"], duration=dur)
    return {"status": "ok" if ok else "error", "name": cmd.name, "mode": mode, "duration": dur}


@router.post("/resume_last_pose")
async def resume_last_pose(cmd: ResumePoseRequest, request: Request):
    mode = _clean_mode(cmd.mode)
    pose_data = getattr(request.app.state, "last_saved_arm_pose", None)
    target_norm = pose_data.get("normalized") if isinstance(pose_data, dict) else None
    target_name = "last_saved_position"

    if not target_norm:
        presets = _load_presets(mode)
        if presets:
            target_name = list(presets.keys())[-1]
            target_norm = presets[target_name].get("normalized")

    if not target_norm:
        raise HTTPException(status_code=404, detail="No saved pose found in memory or presets")

    dur = max(0.25, min(5.0, float(cmd.duration or 1.0)))
    ok = request.app.state.backend.interpolate_arm_norm(target_norm, duration=dur)
    return {"status": "ok" if ok else "error", "name": target_name, "duration": dur}


class ServoCalibRequest(BaseModel):
    servo_id: Optional[int] = None


@router.get("/calibration")
async def get_arm_calibration(request: Request):
    return {
        "status": "ok",
        "calibration": request.app.state.backend.feetech.get_calibration_snapshot(),
    }


@router.post("/calibration/set_home")
async def set_arm_calibration_home(cmd: ServoCalibRequest, request: Request):
    if cmd.servo_id is None:
        raise HTTPException(status_code=400, detail="servo_id is required")
    try:
        return request.app.state.backend.feetech.calibrate_servo_home(int(cmd.servo_id))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/calibration/set_min")
async def set_arm_calibration_min(cmd: ServoCalibRequest, request: Request):
    if cmd.servo_id is None:
        raise HTTPException(status_code=400, detail="servo_id is required")
    try:
        return request.app.state.backend.feetech.calibrate_servo_limit(int(cmd.servo_id), "min")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/calibration/set_max")
async def set_arm_calibration_max(cmd: ServoCalibRequest, request: Request):
    if cmd.servo_id is None:
        raise HTTPException(status_code=400, detail="servo_id is required")
    try:
        return request.app.state.backend.feetech.calibrate_servo_limit(int(cmd.servo_id), "max")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/calibration/commit")
async def commit_arm_calibration(cmd: ServoCalibRequest, request: Request):
    try:
        return request.app.state.backend.feetech.commit_servo_calibration(cmd.servo_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
