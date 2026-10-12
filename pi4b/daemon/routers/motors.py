from typing import Dict, Any, Optional
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/motor", tags=["motor"])

class DriveCommand(BaseModel):
    app_name: str
    x: float
    y: float

class ServoCommand(BaseModel):
    app_name: str
    servo_id: int
    target: float

class SpeedCommand(BaseModel):
    app_name: str
    delta: int

@router.post("/drive")
async def set_drive(cmd: DriveCommand, request: Request):
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    backend.set_drive(cmd.x, cmd.y)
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
        
    success = backend.set_servo_target(cmd.servo_id, cmd.target)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to set servo target")
    return {"status": "ok"}

class MultiServoCommand(BaseModel):
    app_name: str
    targets: Dict[Any, float]
    duration: Optional[float] = None
    acc: Optional[int] = 50
    speed: Optional[int] = None

@router.post("/multi_servo")
async def set_multi_servo(cmd: MultiServoCommand, request: Request):
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    if hasattr(backend, "set_multi_servo_targets"):
        backend.set_multi_servo_targets(cmd.targets, duration=cmd.duration, acc=cmd.acc or 50, speed=cmd.speed)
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
    d_tel = request.app.state.backend.get_drivetrain_telemetry()
    s_tel = request.app.state.backend.get_servo_telemetry()
    
    hardware_telemetry = {
        "drivetrain": d_tel,
        "servos": s_tel
    }
    
    # Try to get power stats if available, otherwise mock
    try:
        from daemon.power_manager import Pi500PowerManager
        power = Pi500PowerManager().get_power_telemetry()
    except Exception:
        power = {"battery_volts": 12.0, "power_mode": "UNKNOWN"}

    return {
        "backend_online": True,
        "vosk_ready": getattr(request.app.state, "vosk_ready", False),
        "power": power,
        "hardware_telemetry": hardware_telemetry,
        "active_app": request.app.state.app_manager.active_app
    }

@router.get("/status")
async def legacy_status(request: Request):
    # Backward compatibility alias for cached UI clients
    return await get_telemetry(request)

@router.get("/debug")
async def debug_source():
    import inspect
    return {"source": inspect.getsource(get_telemetry)}
