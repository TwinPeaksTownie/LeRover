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
