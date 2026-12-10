import asyncio
import os
import re
from typing import Any, Dict, Optional, Tuple
from fastapi import APIRouter, HTTPException, Request, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from pi4b.apps.beat_bandit.app import BeatBanditApp
from pi4b.daemon.scene_motion import SceneMotionController
from pi4b.daemon.stop_app import stop_app as execute_stop_app
from pi4b.media.audio_player import get_audio_file

router = APIRouter(prefix="/apps", tags=["apps"])

_SAFE_STEM_RE = re.compile(r"^[0-9A-Za-z_-]+$")


def _extract_request_hosts(
    request: Request,
    explicit_reachy_host: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Extracts (reachy_host, rover_host) from request metadata for hotspot-safe callbacks."""
    reachy_host = (explicit_reachy_host or "").strip() or None
    if not reachy_host and request.client is not None:
        peer = str(request.client.host or "").strip()
        if peer and peer not in ("127.0.0.1", "::1", "localhost"):
            reachy_host = peer

    rover_host: Optional[str] = None
    host_hdr = str(request.headers.get("host") or "").strip()
    if host_hdr:
        host_only = host_hdr.split(":")[0].strip()
        if host_only and host_only not in ("127.0.0.1", "localhost", "0.0.0.0"):
            rover_host = host_only
    return reachy_host, rover_host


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
    reachy_host: Optional[str] = None
    reachy_port: Optional[int] = None

@router.post("/start")
async def start_app(req: AppStartRequest, request: Request):
    reachy_host, rover_host = _extract_request_hosts(request, req.reachy_host)

    def _run_launch():
        ok_val = request.app.state.app_manager.launch_app(req.name)
        track_res = None
        if ok_val and req.track_id and req.name in ("beat_bandit", "beat_bandit_app"):
            bb_app = get_beat_bandit_app(request)
            backend = request.app.state.backend
            request.app.state.app_manager.request_control("beat_bandit_app", priority=10)
            track_res = bb_app.start_track_by_url_or_id(
                backend=backend,
                url_or_id=req.track_id,
                reachy_host=reachy_host,
                reachy_port=req.reachy_port,
                rover_host=rover_host,
            )
        return ok_val, track_res

    ok, track_res = await asyncio.to_thread(_run_launch)
    out: Dict[str, Any] = {"status": "started" if ok else "failed", "app": req.name}
    if track_res is not None:
        out["beat_bandit"] = track_res
    return out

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
    reachy_host: Optional[str] = None
    reachy_port: Optional[int] = None
    force_duet: bool = False
    keep_scene_control: bool = False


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


@router.get("/beat_bandit/audio/{stem_name}")
async def get_beat_bandit_audio(stem_name: str, request: Request):
    clean = stem_name.strip()
    if clean.lower().endswith(".wav"):
        clean = clean[:-4]
    if not clean or not _SAFE_STEM_RE.match(clean):
        raise HTTPException(status_code=400, detail="Invalid audio stem name")
    bb_app = get_beat_bandit_app(request)
    wav_path = os.path.join(str(bb_app.library_dir), f"{clean}.wav")
    if not os.path.isfile(wav_path):
        raise HTTPException(status_code=404, detail=f"Audio stem not found: {clean}.wav")
    return FileResponse(wav_path, media_type="audio/wav")


@router.post("/beat_bandit/start")
async def start_beat_bandit_track(req: BeatBanditStartRequest, request: Request):
    bb_app = get_beat_bandit_app(request)
    backend = request.app.state.backend
    target = req.url or req.track_id
    if not target:
        return {"status": "error", "message": "Missing url or track_id"}
    reachy_host, rover_host = _extract_request_hosts(request, req.reachy_host)
    app_manager = request.app.state.app_manager
    preserve_scene = bool(req.keep_scene_control and app_manager.active_app == "scene_client_app")
    if preserve_scene:
        if hasattr(request.app.state, "scene_motion") and request.app.state.scene_motion is not None:
            request.app.state.scene_motion.set_breathing(enabled=False, return_to_stance=False)
            request.app.state.scene_motion._cancel_gesture()
    else:
        app_manager.request_control("beat_bandit", priority=10)
    return await asyncio.to_thread(
        bb_app.start_track_by_url_or_id,
        backend=backend,
        url_or_id=target,
        start_sec=req.start_sec,
        end_sec=req.end_sec,
        loop=req.loop,
        reachy_host=reachy_host,
        reachy_port=req.reachy_port,
        rover_host=rover_host,
        force_duet=req.force_duet,
    )


@router.post("/beat_bandit/stop")
async def stop_beat_bandit_track(request: Request):
    bb_app = get_beat_bandit_app(request)
    app_manager = request.app.state.app_manager
    preserve_scene = (app_manager.active_app == "scene_client_app")
    bb_app.stop_dance(release_control=not preserve_scene)
    app_manager.move_to_transition_pose(str(bb_app.config["startup_pose"]))
    if not preserve_scene:
        app_manager.release_control("beat_bandit")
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



# ==========================================
# Scene Manager Client Application Endpoints
# ==========================================

class SceneClientTelemetryRequest(BaseModel):
    running: bool = True
    ws_connected: bool = False
    ws_url: str = "ws://192.168.0.194:1025/ws"
    speaker: str = "rover"
    state: str = "IDLE"
    staged_count: int = 0
    current_turn_to_play: int = 1
    last_turn_id: int = 0
    last_mood: str = "neutral"
    last_sound_event: str = "(none)"
    last_gesture_label: str = "STAND READY"
    last_text: str = ""
    turns_completed: int = 0
    reset_count: int = 0
    last_error: str = ""
    timestamp: float = 0.0


class SceneClientTestReactionRequest(BaseModel):
    mood: str = "neutral"
    sound_event: str = "smw_message_block"
    label: str = "Touchscreen Test"


def get_scene_client_state(request: Request) -> Dict[str, Any]:
    if not hasattr(request.app.state, "scene_client_telemetry") or request.app.state.scene_client_telemetry is None:
        request.app.state.scene_client_telemetry = {
            "running": False,
            "ws_connected": False,
            "ws_url": "ws://192.168.0.194:1025/ws",
            "speaker": "rover",
            "state": "IDLE",
            "staged_count": 0,
            "current_turn_to_play": 1,
            "last_turn_id": 0,
            "last_mood": "neutral",
            "last_sound_event": "(none)",
            "last_gesture_label": "STAND READY",
            "last_text": "Waiting for Scene Manager Hub...",
            "turns_completed": 0,
            "reset_count": 0,
            "last_error": "",
            "timestamp": 0.0,
        }
    is_active = (request.app.state.app_manager.active_app == "scene_client_app")
    request.app.state.scene_client_telemetry["running"] = is_active
    if not is_active:
        request.app.state.scene_client_telemetry["ws_connected"] = False
        request.app.state.scene_client_telemetry["state"] = "IDLE"
    return request.app.state.scene_client_telemetry


@router.post("/scene_client/telemetry")
async def update_scene_client_telemetry(req: SceneClientTelemetryRequest, request: Request):
    request.app.state.scene_client_telemetry = {
        "running": req.running,
        "ws_connected": req.ws_connected,
        "ws_url": req.ws_url,
        "speaker": req.speaker,
        "state": req.state,
        "staged_count": req.staged_count,
        "current_turn_to_play": req.current_turn_to_play,
        "last_turn_id": req.last_turn_id,
        "last_mood": req.last_mood,
        "last_sound_event": req.last_sound_event,
        "last_gesture_label": req.last_gesture_label,
        "last_text": req.last_text,
        "turns_completed": req.turns_completed,
        "reset_count": req.reset_count,
        "last_error": req.last_error,
        "timestamp": req.timestamp,
    }
    pending = None
    if hasattr(request.app.state, "scene_client_pending_reaction"):
        pending = request.app.state.scene_client_pending_reaction
        request.app.state.scene_client_pending_reaction = None
    return {"status": "ok", "pending_test_reaction": pending}


@router.get("/scene_client/status")
async def get_scene_client_status(request: Request):
    motion_status = None
    if hasattr(request.app.state, "scene_motion") and request.app.state.scene_motion is not None:
        motion_status = request.app.state.scene_motion.get_status()
    return {
        "status": "ok",
        "scene_client": get_scene_client_state(request),
        "scene_motion": motion_status,
    }


def _get_scene_motion(request: Request) -> SceneMotionController:
    if not hasattr(request.app.state, "scene_motion") or request.app.state.scene_motion is None:
        backend = request.app.state.backend
        app_manager = request.app.state.app_manager
        ctrl = SceneMotionController(
            backend=backend,
            app_manager=app_manager,
            config_dir=backend.config_dir,
        )
        ctrl.start()
        request.app.state.scene_motion = ctrl
    return request.app.state.scene_motion


def _require_scene_control(app_name: str, request: Request) -> None:
    if not request.app.state.app_manager.has_control(app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")


class SceneStanceRequest(BaseModel):
    app_name: str = "scene_client_app"
    stance: str
    duration: Optional[float] = None
    include_aux: bool = False


class SceneGestureRequest(BaseModel):
    app_name: str = "scene_client_app"
    gesture: str
    duration_sec: Optional[float] = None
    repeat_to_fill: bool = True
    return_to_stance: bool = True


class SceneAuxRequest(BaseModel):
    app_name: str = "scene_client_app"
    pedestal_pct: Optional[float] = None
    gantry_pct: Optional[float] = None
    duration: Optional[float] = None
    gantry_speed: Optional[int] = None


class SceneDriveNudgeRequest(BaseModel):
    app_name: str = "scene_client_app"
    x: float = 0.0
    y: float = 0.0
    duration_sec: float = 1.0
    speed_pct: Optional[int] = None
    allow_long_duration: bool = False


class SceneBreathingRequest(BaseModel):
    app_name: str = "scene_client_app"
    enabled: bool
    return_to_stance: bool = False


class SceneTrackingModeRequest(BaseModel):
    app_name: str = "scene_client_app"
    mode: str


class SceneTrackingTargetRequest(BaseModel):
    app_name: str = "scene_client_app"
    x_norm: float
    y_norm: float
    confidence: float = 1.0


@router.get("/scene_client/motion/status")
async def get_scene_motion_status(request: Request):
    ctrl = _get_scene_motion(request)
    return {"status": "ok", "scene_motion": ctrl.get_status()}


@router.post("/scene_client/stance")
async def set_scene_stance(req: SceneStanceRequest, request: Request):
    _require_scene_control(req.app_name, request)
    ctrl = _get_scene_motion(request)
    try:
        return ctrl.set_stance(
            stance_name=req.stance,
            duration=req.duration,
            include_aux=req.include_aux,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/scene_client/gesture")
async def trigger_scene_gesture(req: SceneGestureRequest, request: Request):
    _require_scene_control(req.app_name, request)
    ctrl = _get_scene_motion(request)
    try:
        return ctrl.play_gesture(
            gesture_name=req.gesture,
            duration_sec=req.duration_sec,
            repeat_to_fill=req.repeat_to_fill,
            return_to_stance=req.return_to_stance,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/scene_client/aux")
async def set_scene_aux(req: SceneAuxRequest, request: Request):
    _require_scene_control(req.app_name, request)
    ctrl = _get_scene_motion(request)
    try:
        return ctrl.set_aux(
            pedestal_pct=req.pedestal_pct,
            gantry_pct=req.gantry_pct,
            duration=req.duration,
            gantry_speed=req.gantry_speed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/scene_client/drive_nudge")
async def trigger_scene_drive_nudge(req: SceneDriveNudgeRequest, request: Request):
    _require_scene_control(req.app_name, request)
    ctrl = _get_scene_motion(request)
    return ctrl.drive_nudge(
        x=req.x,
        y=req.y,
        duration_sec=req.duration_sec,
        speed_pct=req.speed_pct,
        allow_long_duration=req.allow_long_duration,
    )


@router.post("/scene_client/breathing")
async def set_scene_breathing(req: SceneBreathingRequest, request: Request):
    _require_scene_control(req.app_name, request)
    ctrl = _get_scene_motion(request)
    return ctrl.set_breathing(
        enabled=req.enabled,
        return_to_stance=req.return_to_stance,
    )


@router.post("/scene_client/tracking")
async def set_scene_tracking(req: SceneTrackingModeRequest, request: Request):
    _require_scene_control(req.app_name, request)
    ctrl = _get_scene_motion(request)
    try:
        return ctrl.set_tracking(req.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/scene_client/tracking/target")
async def post_scene_tracking_target(req: SceneTrackingTargetRequest, request: Request):
    _require_scene_control(req.app_name, request)
    ctrl = _get_scene_motion(request)
    return ctrl.update_tracking_target(
        x_norm=req.x_norm,
        y_norm=req.y_norm,
        confidence=req.confidence,
    )


@router.post("/scene_client/test_reaction")
async def trigger_scene_client_test_reaction(req: SceneClientTestReactionRequest, request: Request):
    app_manager = request.app.state.app_manager
    reaction_payload = {
        "mood": req.mood,
        "sound_event": req.sound_event,
        "label": req.label,
    }
    if app_manager.active_app == "scene_client_app":
        request.app.state.scene_client_pending_reaction = reaction_payload
        return {"status": "queued", "mode": "active_app", "reaction": reaction_payload}

    wav = get_audio_file(req.sound_event)
    if wav:
        request.app.state.audio.play(wav, stop_previous=True, delay_sec=0.0, blocking=False)
    sc_state = get_scene_client_state(request)
    sc_state["last_mood"] = req.mood
    sc_state["last_sound_event"] = req.sound_event
    sc_state["last_gesture_label"] = req.label.upper()
    sc_state["last_text"] = f"[Preview] {req.label}"
    return {"status": "played_sound", "mode": "preview", "reaction": reaction_payload}
