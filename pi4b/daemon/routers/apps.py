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
async def start_app(req: AppStartRequest, request: Request):
    ok = request.app.state.app_manager.launch_app(req.name)
    return {"status": "started" if ok else "failed", "app": req.name}

@router.post("/stop")
async def stop_app(req: AppStartRequest, request: Request):
    request.app.state.app_manager.stop_active_app(send_sigint=True)
    return {"status": "stopped", "app": req.name}

@router.get("/active")
async def get_active_app(request: Request):
    return {"active_app": request.app.state.app_manager.active_app}

@router.get("")
async def list_apps(request: Request):
    app_manager = request.app.state.app_manager
    discovered = app_manager.discover_apps()
    return {"apps": [
        {
            "name": a["name"],
            "title": a["title"],
            "icon": a["icon"],
            "description": a["description"],
            "tags": a["tags"],
            "is_running": a["is_running"]
        }
        for a in discovered
    ]}
