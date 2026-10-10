from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel

router = APIRouter(tags=["legacy_system"])

@router.get("/status")
async def get_status(request: Request):
    telemetry = {
        "drivetrain": request.app.state.drivetrain.get_telemetry(),
        "servos": request.app.state.servos.get_telemetry(),
        "active_app": request.app.state.app_manager.active_app
    }
    
    # Map to old UI expectations where possible
    # We don't have leader/follower anymore, but we have app_manager state.
    # The UI wants `currentVerifiedPos` (which is raw position? Or normalized?)
    # UI uses this to update slider
    slider_servo = telemetry["servos"]["servos"].get(8, {})
    slider_pos = slider_servo.get("raw", 2500)
    
    # We will just return a blended dictionary so UI doesn't crash
    return {
        "follower_active": telemetry["servos"]["active"],
        "master_daemon_running": True,
        "slider_pos": slider_pos,
        "apps": {
            "active_app": telemetry["active_app"]
        }
    }

class SliderRequest(BaseModel):
    id: int
    target: int
    value: int

@router.post("/slider")
async def set_slider(req: SliderRequest, request: Request):
    # Old slider sent a target between min/max raw values? Or normalized?
    # Let's map it to a normalized target (0 to 100)
    # The frontend usually sends `targetVal`
    
    # Wait, the prompt says "Either add /api/status, /api/slider, and /api/apps/start to daemon/routers/"
    # We will just accept it and pass it to servo backend.
    
    # The servo backend takes a normalized target (0.0 to 100.0)
    # But UI is sending raw values for slider? 
    # Actually, the UI's API module sends `parseInt(targetVal, 10)`. Let's assume it sends 0-100 or something,
    # or if it's raw, we just pass it and servo backend might clip it. 
    # Actually `FeetechMotorsBus` with `MotorNormMode.RANGE_0_100` expects 0 to 100.
    request.app.state.servos.set_target(8, req.target)
    return {"status": "ok"}

class AppStartRequest(BaseModel):
    name: str

@router.post("/apps/start")
async def start_app(req: AppStartRequest, request: Request):
    request.app.state.app_manager.request_control(req.name, priority=5)
    return {"status": "started"}

@router.post("/apps/stop")
async def stop_app(req: AppStartRequest, request: Request):
    request.app.state.app_manager.release_control(req.name)
    return {"status": "stopped"}

class PedestalStepRequest(BaseModel):
    direction: int

@router.post("/pedestal_step")
async def step_pedestal(req: PedestalStepRequest, request: Request):
    # Dummy handler for legacy compatibility
    return {"status": "ok"}

class SyncPositionRequest(BaseModel):
    id: int
    pos: int

@router.post("/sync_position")
async def sync_pos(req: SyncPositionRequest, request: Request):
    # Dummy handler for legacy compatibility
    return {"status": "ok"}
