from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(prefix="/apps", tags=["apps"])

class LockRequest(BaseModel):
    app_name: str
    priority: int = 0

@router.post("/lock")
async def request_lock(req: LockRequest, request: Request):
    granted = request.app.state.app_manager.request_control(req.app_name, req.priority)
    return {"granted": granted}

@router.post("/release")
async def release_lock(req: LockRequest, request: Request):
    request.app.state.app_manager.release_control(req.app_name)
    return {"status": "released"}

class AppStartRequest(BaseModel):
    name: str

@router.post("/start")
async def start_app(req: AppStartRequest):
    # Process launching logic placeholder
    return {"status": "started", "app": req.name}

@router.post("/stop")
async def stop_app(req: AppStartRequest):
    # Process stopping logic placeholder
    return {"status": "stopped", "app": req.name}

@router.get("")
async def list_apps():
    return {"apps": [
        {"name": "joycon_app", "title": "Joy-Con Driver", "icon": "🎮"},
        {"name": "teleop_app", "title": "Teleop Controller", "icon": "🕹️"},
        {"name": "beat_bandit", "title": "Beat Bandit", "icon": "🎵"},
        {"name": "listener_app", "title": "Voice Assistant", "icon": "🎙️"}
    ]}
