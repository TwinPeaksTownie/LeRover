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
    drivetrain = request.app.state.drivetrain
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    drivetrain.set_drive(cmd.x, cmd.y)
    return {"status": "ok"}

@router.post("/speed")
async def set_speed(cmd: SpeedCommand, request: Request):
    drivetrain = request.app.state.drivetrain
    new_speed = drivetrain.change_speed_limit(cmd.delta)
    return {"status": "ok", "new_speed": new_speed}

@router.post("/servo")
async def set_servo(cmd: ServoCommand, request: Request):
    app_manager = request.app.state.app_manager
    servos = request.app.state.servos
    
    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")
        
    success = servos.set_target(cmd.servo_id, cmd.target)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to set servo target")
    return {"status": "ok"}

@router.post("/estop")
async def emergency_stop(request: Request):
    """Global emergency stop bypasses all locks."""
    request.app.state.drivetrain.emergency_stop()
    for i in range(1, 9):
        request.app.state.servos.set_torque(i, False)
    return {"status": "estopped"}

@router.get("/telemetry")
async def get_telemetry(request: Request):
    d_tel = request.app.state.drivetrain.get_telemetry()
    s_tel = request.app.state.servos.get_telemetry()
    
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
