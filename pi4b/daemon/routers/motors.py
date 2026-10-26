from typing import Dict, Any, Optional
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from pi4b.media.audio_player import get_audio_file

router = APIRouter(prefix="/motor", tags=["motor"])

class DriveCommand(BaseModel):
    app_name: str
    x: float
    y: float
    brake: bool = False
    armed: bool = True

class ServoCommand(BaseModel):
    app_name: str
    servo_id: int
    target: Optional[float] = None
    ticks: Optional[int] = None

class SpeedCommand(BaseModel):
    app_name: str
    delta: int

class TorqueCommand(BaseModel):
    app_name: str
    enable: bool
    servo_id: Optional[int] = None

@router.post("/torque")
async def set_torque(cmd: TorqueCommand, request: Request):
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    if cmd.servo_id is not None:
        success = backend.set_servo_torque(cmd.servo_id, cmd.enable)
    else:
        success = backend.set_arm_torque(cmd.enable)
        
    return {"status": "ok" if success else "error"}

@router.post("/drive")
async def set_drive(cmd: DriveCommand, request: Request):
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    backend.set_drive(cmd.x, cmd.y, brake=cmd.brake, armed=cmd.armed)
    return {"status": "ok"}

@router.post("/speed")
async def set_speed(cmd: SpeedCommand, request: Request):
    backend = request.app.state.backend
    new_speed = backend.change_speed_limit(cmd.delta)
    return {"status": "ok", "new_speed": new_speed}

@router.post("/servo")
async def set_servo(cmd: ServoCommand, request: Request):
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    target_norm = cmd.target
    if cmd.ticks is not None:
        motor_name = backend.motor_id_to_name[cmd.servo_id]
        rmin = int(backend.follower_config[motor_name]["range_min"])
        rmax = int(backend.follower_config[motor_name]["range_max"])
        if cmd.servo_id == 8 and (cmd.ticks < rmin or cmd.ticks > rmax):
            request.app.state.audio.play(get_audio_file("incorrect"), stop_previous=False, delay_sec=0.0, blocking=False)
            return {
                "status": "error",
                "at_limit": True,
                "message": f"Gantry limit reached ({rmin}-{rmax} ticks)"
            }
        target_norm = max(0.0, min(100.0, ((cmd.ticks - rmin) / float(rmax - rmin)) * 100.0))
    elif cmd.servo_id == 8 and target_norm is not None and (target_norm < 0.0 or target_norm > 100.0):
        request.app.state.audio.play(get_audio_file("incorrect"), stop_previous=False, delay_sec=0.0, blocking=False)
        return {
            "status": "error",
            "at_limit": True,
            "message": "Gantry limit reached (0.0-100.0%)"
        }

    if target_norm is None:
        raise HTTPException(status_code=400, detail="Missing target or ticks")

    success = backend.set_servo_target(cmd.servo_id, target_norm)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to set servo target")
    return {"status": "ok", "normalized": target_norm}

class MultiServoCommand(BaseModel):
    app_name: str
    targets: Dict[Any, float]
    duration: Optional[float] = None
    acc: Optional[int] = None
    speed: Optional[int] = None

@router.post("/multi_servo")
async def set_multi_servo(cmd: MultiServoCommand, request: Request):
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    if hasattr(backend, "set_multi_servo_targets"):
        backend.set_multi_servo_targets(cmd.targets, duration=cmd.duration, acc=cmd.acc, speed=cmd.speed)
    else:
        for sid, target in cmd.targets.items():
            backend.set_servo_target(int(sid), target)
    return {"status": "ok"}

@router.post("/estop")
async def emergency_stop(request: Request):
    """Global emergency stop bypasses all locks."""
    request.app.state.backend.emergency_stop()
    for i in range(1, 9):
        request.app.state.backend.set_servo_torque(i, False)
    return {"status": "estopped"}

@router.get("/telemetry")
async def get_telemetry(request: Request):
    backend = request.app.state.backend
    d_tel = backend.get_drivetrain_telemetry()
    s_tel = backend.get_servo_telemetry()
    
    bus_volt = s_tel["bus_voltage"]
    power = {
        "battery_volts": bus_volt if bus_volt is not None else 0.0,
        "power_mode": "12V_ACTIVE" if (bus_volt is not None and bus_volt >= 10.5) else "NO_12V"
    }

    # Strict physical readiness requirements:
    # 1. 12V power supplied to Waveshare/servos and reported to Pi (>= 10.5V)
    # 2. KB2040 microcontroller connected
    drivetrain_connected = bool(d_tel["connected"])
    servos_powered = bool(s_tel["active"] and bus_volt is not None and bus_volt >= 10.5)
    robot_ready = bool(drivetrain_connected and servos_powered)
    pogo_connected = bool(
        servos_powered
        and all(s_tel["servos"][sid]["connected"] for sid in range(1, 7))
    )

    hardware_telemetry = {
        "drivetrain": d_tel,
        "servos": s_tel,
        "bus_voltage": bus_volt if bus_volt is not None else 0.0,
        "pogo_connected": pogo_connected,
    }

    bb_status = None
    if hasattr(request.app.state, "beat_bandit_app") and request.app.state.beat_bandit_app is not None:
        bb_status = request.app.state.beat_bandit_app.get_status()

    sc_status = None
    if hasattr(request.app.state, "scene_client_telemetry") and request.app.state.scene_client_telemetry is not None:
        sc_status = dict(request.app.state.scene_client_telemetry)
        is_sc_running = (request.app.state.app_manager.active_app == "scene_client_app")
        sc_status["running"] = is_sc_running
        if not is_sc_running:
            sc_status["ws_connected"] = False
            sc_status["state"] = "IDLE"

    return {
        "backend_online": True,
        "daemon_running": True,
        "robot_ready": robot_ready,
        "bus_voltage": bus_volt if bus_volt is not None else 0.0,
        "drivetrain_connected": drivetrain_connected,
        "servos_powered": servos_powered,
        "vosk_ready": getattr(request.app.state, "vosk_ready", False),
        "power": power,
        "hardware_telemetry": hardware_telemetry,
        "config": backend.get_system_config(),
        "config_limits": backend.get_config_limits(),
        "active_app": request.app.state.app_manager.active_app,
        "beat_bandit": bb_status,
        "scene_client": sc_status,
    }

@router.get("/status")
async def legacy_status(request: Request):
    # Backward compatibility alias for cached UI clients
    return await get_telemetry(request)

@router.get("/limits")
async def get_motor_limits(request: Request):
    backend = request.app.state.backend
    gantry_cfg = backend.follower_config["gantry_8"]
    rmin = int(gantry_cfg["range_min"])
    rmax = int(gantry_cfg["range_max"])
    return {
        "gantry_8": {
            "min": rmin,
            "max": rmax,
            "center": (rmin + rmax) // 2
        }
    }

@router.get("/debug")
async def debug_source():
    import inspect
    return {"source": inspect.getsource(get_telemetry)}
