from typing import Any, Dict, Optional
from fastapi import APIRouter, Request, Query
from pydantic import BaseModel

from pi4b.apps.beat_bandit.app import BeatBanditApp
from pi4b.daemon.stop_app import stop_app as execute_stop_app

router = APIRouter(prefix="/apps", tags=["apps"])


def get_beat_bandit_app(request: Request) -> BeatBanditApp:
    if not hasattr(request.app.state, "beat_bandit_app") or request.app.state.beat_bandit_app is None:
        request.app.state.beat_bandit_app = BeatBanditApp(running_on_pi=True)
    if hasattr(request.app.state, "app_manager"):
        request.app.state.beat_bandit_app.app_manager = request.app.state.app_manager
        request.app.state.app_manager.beat_bandit_app = request.app.state.beat_bandit_app
    return request.app.state.beat_bandit_app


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
    track_id: Optional[str] = None

@router.post("/start")
async def start_app(req: AppStartRequest, request: Request):
    ok = request.app.state.app_manager.launch_app(req.name)
    if ok and req.track_id and req.name in ("beat_bandit", "beat_bandit_app"):
        bb_app = get_beat_bandit_app(request)
        backend = request.app.state.backend
        request.app.state.app_manager.request_control("beat_bandit_app", priority=10)
        bb_app.start_track_by_url_or_id(backend=backend, url_or_id=req.track_id)
    return {"status": "started" if ok else "failed", "app": req.name}

@router.post("/stop")
async def stop_app(req: AppStartRequest, request: Request):
    execute_stop_app(request.app.state.app_manager, send_sigint=True, move_to_transition=True)
    return {"status": "stopped", "app": req.name}

@router.get("/active")
async def get_active_app(request: Request):
    return {"active_app": request.app.state.app_manager.active_app}

@router.get("")
async def list_apps(request: Request):
    import os
    app_manager = request.app.state.app_manager
    discovered = app_manager.discover_apps()
    return {"apps": [
        {
            "name": a["name"],
            "folder": a["folder"],
            "title": a["title"],
            "icon": a["icon"],
            "description": a["description"],
            "tags": a["tags"],
            "is_running": a["is_running"],
            "has_view": os.path.isfile(os.path.join(app_manager.repo_root, "pi4b", "apps", a["folder"], "view.html")),
            "has_ui_js": os.path.isfile(os.path.join(app_manager.repo_root, "pi4b", "apps", a["folder"], "ui.js")),
        }
        for a in discovered
    ]}


# ==========================================
# Beat Bandit Application Endpoints
# ==========================================

class BeatBanditStartRequest(BaseModel):
    url: Optional[str] = None
    track_id: Optional[str] = None
    start_sec: float = 0.0
    end_sec: Optional[float] = None
    loop: bool = False


class BeatBanditSaveChoreoRequest(BaseModel):
    track_id: str
    choreography: Dict[str, Any]


class BeatBanditAutoGenerateRequest(BaseModel):
    track_id: str
    style: str = "balanced"


class BeatBanditProbabilitiesRequest(BaseModel):
    probabilities: Dict[str, Any]
    track_id: Optional[str] = None


class BeatBanditPreviewPoseRequest(BaseModel):
    pose: Dict[str, float]


class BeatBanditCapturePoseRequest(BaseModel):
    name: str


class BeatBanditPreviewMovementRequest(BaseModel):
    channel: str
    target: Any


class BeatBanditPreviewBlockRequest(BaseModel):
    track_id: str
    channel: str
    block: Dict[str, Any]


@router.get("/beat_bandit/tracks")
async def get_beat_bandit_tracks(request: Request):
    bb_app = get_beat_bandit_app(request)
    return {"status": "ok", "tracks": bb_app.list_tracks()}


@router.get("/beat_bandit/status")
async def get_beat_bandit_status(request: Request):
    bb_app = get_beat_bandit_app(request)
    return bb_app.get_status()


@router.get("/beat_bandit/probabilities")
async def get_beat_bandit_probabilities(request: Request):
    bb_app = get_beat_bandit_app(request)
    probs = bb_app.studio_manager.get_probabilities()
    return {"status": "ok", "probabilities": probs}


@router.post("/beat_bandit/probabilities")
async def save_beat_bandit_probabilities(req: BeatBanditProbabilitiesRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    bb_app.studio_manager.save_probabilities(req.probabilities)
    choreo = None
    if req.track_id:
        choreo = bb_app.studio_manager.auto_generate_choreography(req.track_id)
    return {"status": "ok", "probabilities": req.probabilities, "choreography": choreo}


@router.get("/beat_bandit/choreo")
@router.get("/beat_bandit/choreography")
async def get_beat_bandit_choreo(request: Request, track_id: Optional[str] = Query(default=None)):
    bb_app = get_beat_bandit_app(request)
    tid = track_id
    if not tid:
        tracks = bb_app.list_tracks()
        if not tracks:
            return {"status": "error", "message": "No tracks available in Beat Bandit library"}
        tid = tracks[0]["track_id"]
    choreo = bb_app.studio_manager.get_track_choreography(tid)
    return {"status": "ok", "track_id": tid, "choreography": choreo}


@router.post("/beat_bandit/save_choreo")
async def save_beat_bandit_choreo(req: BeatBanditSaveChoreoRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    return bb_app.studio_manager.save_track_choreography(req.track_id, req.choreography)


@router.post("/beat_bandit/auto_generate")
async def auto_generate_beat_bandit_choreo(req: BeatBanditAutoGenerateRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    choreo = bb_app.studio_manager.auto_generate_choreography(req.track_id, style=req.style)
    return {"status": "ok", "track_id": req.track_id, "choreography": choreo}


@router.post("/beat_bandit/start")
async def start_beat_bandit_track(req: BeatBanditStartRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    backend = request.app.state.backend
    target = req.url or req.track_id
    if not target:
        return {"status": "error", "message": "Missing url or track_id"}
    request.app.state.app_manager.request_control("beat_bandit", priority=10)
    return bb_app.start_track_by_url_or_id(
        backend=backend,
        url_or_id=target,
        start_sec=req.start_sec,
        end_sec=req.end_sec,
        loop=req.loop,
    )


@router.post("/beat_bandit/stop")
async def stop_beat_bandit_track(request: Request):
    bb_app = get_beat_bandit_app(request)
    bb_app.stop_dance(release_control=True)
    request.app.state.app_manager.move_to_transition_pose(str(bb_app.config["startup_pose"]))
    request.app.state.app_manager.release_control("beat_bandit")
    return {"status": "ok"}


@router.post("/beat_bandit/preview_pose")
async def preview_beat_bandit_pose(req: BeatBanditPreviewPoseRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    backend = request.app.state.backend
    return bb_app.studio_manager.preview_pose_on_robot(backend, req.pose)


@router.post("/beat_bandit/capture_pose")
async def capture_beat_bandit_pose(req: BeatBanditCapturePoseRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    backend = request.app.state.backend
    return bb_app.studio_manager.capture_arm_current_pose(backend, req.name)


@router.post("/beat_bandit/preview_movement")
async def preview_beat_bandit_movement(req: BeatBanditPreviewMovementRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    backend = request.app.state.backend
    return bb_app.studio_manager.preview_movement_block(backend, req.channel, req.target)


@router.post("/beat_bandit/preview_block")
async def preview_beat_bandit_block(req: BeatBanditPreviewBlockRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    backend = request.app.state.backend
    return bb_app.preview_isolated_block(backend, req.track_id, req.channel, req.block)

