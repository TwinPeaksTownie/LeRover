import json
import threading
import time
from pathlib import Path
from typing import Dict, Any, Optional
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from pi4b.media.audio_player import get_audio_file, play_audio, stop_audio
from pi4b.daemon.routers.system import get_cached_leader_status
from pi4b.daemon import network_resolver

_net_cache_lock = threading.Lock()
_net_cache_ts = 0.0
_net_cache_val = ({"mode": "OFFLINE_DIRECT_ETH", "ssid": None, "is_cloud_enabled": False, "is_offline": True}, "127.0.0.1")


def _get_cached_network_status():
    global _net_cache_ts, _net_cache_val
    now = time.monotonic()
    with _net_cache_lock:
        if (now - _net_cache_ts) < 3.0:
            return _net_cache_val
    try:
        cm = network_resolver.get_active_connection_mode()
        wlan_ip = (
            network_resolver.get_interface_ip("wlan0")
            or network_resolver.get_interface_ip("eth0")
            or "127.0.0.1"
        )
    except Exception:
        cm = {"mode": "OFFLINE_DIRECT_ETH", "ssid": None, "is_cloud_enabled": False, "is_offline": True}
        wlan_ip = "127.0.0.1"
    with _net_cache_lock:
        _net_cache_val = (cm, wlan_ip)
        _net_cache_ts = now
    return cm, wlan_ip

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

    if hasattr(request.app.state, "scene_motion") and request.app.state.scene_motion is not None:
        request.app.state.scene_motion.notify_external_motion(cmd.targets, duration=cmd.duration)
        
    if hasattr(backend, "set_multi_servo_targets"):
        backend.set_multi_servo_targets(cmd.targets, duration=cmd.duration, acc=cmd.acc, speed=cmd.speed)
    else:
        for sid, target in cmd.targets.items():
            backend.set_servo_target(int(sid), target)
    return {"status": "ok"}


class MultiServoRawCommand(BaseModel):
    app_name: str
    raw_targets: Dict[Any, int]
    duration: Optional[float] = None
    acc: Optional[int] = None
    speed: Optional[int] = None


@router.post("/multi_servo_raw")
async def set_multi_servo_raw(cmd: MultiServoRawCommand, request: Request):
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend

    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")

    if hasattr(request.app.state, "scene_motion") and request.app.state.scene_motion is not None:
        request.app.state.scene_motion.notify_external_motion(duration=cmd.duration)

    ok = backend.set_multi_servo_raw_targets(
        cmd.raw_targets,
        duration=cmd.duration,
        acc=cmd.acc,
        speed=cmd.speed,
    )
    return {"status": "ok" if ok else "error"}

_attack_stop_event = threading.Event()
_attack_thread: Optional[threading.Thread] = None

_JOINT_NAME_TO_ID = {
    "shoulder_pan": 1,
    "shoulder_lift": 2,
    "elbow_flex": 3,
    "wrist_flex": 4,
    "wrist_roll": 5,
    "gripper": 6,
}

_DEFAULT_ATTACK_POSES = {
    "lunge": {1: 30.0, 2: 19.4, 3: 97.1, 4: 30.9, 5: 50.3, 6: 41.0},
    "ready": {1: 50.0, 2: 37.5, 3: 72.5, 4: 40.0, 5: 50.0, 6: 20.0},
    "roar": {1: 50.0, 2: 25.0, 3: 80.0, 4: 25.0, 5: 50.0, 6: 100.0},
    "pose_1": {1: 49.8, 2: 19.3, 3: 54.5, 4: 84.7, 5: 50.1, 6: 9.0},
}


class AttackSequenceCommand(BaseModel):
    app_name: str = "scene_client_app"
    speed_pct: Optional[int] = None
    throttle: Optional[float] = None
    drive_duration_sec: Optional[float] = None
    accel_rate_us_per_sec: Optional[float] = None
    pre_trigger_audio_kind: Optional[str] = None
    pre_trigger_lockout_sec: Optional[float] = None
    pre_trigger_pose: Optional[str] = None
    pre_trigger_pose_duration: Optional[float] = None


def _load_attack_sequence_config() -> Dict[str, Any]:
    seq_file = Path(__file__).resolve().parents[2] / "apps" / "preset_app" / "sequences" / "sequence_attack.json"
    if not seq_file.exists():
        raise FileNotFoundError(f"Missing required attack sequence config: {seq_file}")
    raw = json.loads(seq_file.read_text(encoding="utf-8"))
    pre_audio = raw["pre_trigger_audio"]
    step1_rover = raw["steps"][0]["rover"]
    return {
        "pre_trigger_audio_kind": str(pre_audio["kind"]),
        "pre_trigger_lockout_sec": float(pre_audio["lockout_sec"]),
        "pre_trigger_pose": str(pre_audio["pose"]),
        "pre_trigger_pose_duration": float(pre_audio["pose_duration"]),
        "speed_pct": int(step1_rover["speed_pct"]),
        "throttle": float(step1_rover["throttle"]),
        "drive_duration_sec": float(step1_rover["duration_sec"]),
        "accel_rate_us_per_sec": float(step1_rover["accel_rate_us_per_sec"]),
    }


def _load_attack_poses() -> Dict[str, Dict[int, float]]:
    poses = {k: dict(v) for k, v in _DEFAULT_ATTACK_POSES.items()}
    preset_file = Path(__file__).resolve().parents[2] / "apps" / "preset_app" / "presets" / "presets_demo.json"
    if preset_file.exists():
        try:
            raw = json.loads(preset_file.read_text(encoding="utf-8"))
            for name in poses:
                norm = raw.get(name, {}).get("normalized")
                if isinstance(norm, dict):
                    mapped = {}
                    for jname, jid in _JOINT_NAME_TO_ID.items():
                        if jname in norm:
                            mapped[jid] = float(norm[jname])
                    if len(mapped) == 6:
                        poses[name] = mapped
        except Exception:
            pass
    return poses


def _play_attack_sound(event_name: str) -> None:
    try:
        wav = get_audio_file(event_name)
        if wav:
            stop_audio()
            play_audio(wav)
    except Exception:
        pass


def _run_attack_sequence_worker(
    backend,
    app_manager,
    source_app: str,
    speed_pct: int,
    throttle: float,
    drive_duration_sec: float,
    accel_rate_us_per_sec: float,
    pre_trigger_audio_kind: str,
    pre_trigger_lockout_sec: float,
    pre_trigger_pose: str,
    pre_trigger_pose_duration: float,
    stop_ev: threading.Event,
) -> None:
    poses = _load_attack_poses()
    dt = getattr(backend, "drivetrain", None)
    orig_max_speed = None
    orig_accel_rate = None

    def _restore_drivetrain_limits() -> None:
        if dt is not None and orig_max_speed is not None and orig_accel_rate is not None:
            with dt._lock:
                dt.max_speed_pct = orig_max_speed
                dt.accel_rate_us_per_sec = orig_accel_rate

    do_drive = (abs(float(throttle)) >= 0.01 and float(drive_duration_sec) > 0.01)

    try:
        # Step 0: Play Mario Kart countdown and drop to tuck during lockout before bolt fires
        if stop_ev.is_set():
            return
        countdown_start = time.monotonic()
        if pre_trigger_audio_kind:
            _play_attack_sound(pre_trigger_audio_kind)
        if pre_trigger_pose:
            tuck_pose = backend.poses[pre_trigger_pose]
            backend.set_multi_servo_targets(tuck_pose, duration=float(pre_trigger_pose_duration))
        if float(pre_trigger_lockout_sec) > 0.0:
            remaining = float(pre_trigger_lockout_sec) - (time.monotonic() - countdown_start)
            if remaining > 0.0 and stop_ev.wait(remaining):
                return

        if do_drive and dt is not None:
            with dt._lock:
                orig_max_speed = dt.max_speed_pct
                orig_accel_rate = dt.accel_rate_us_per_sec
                dt.max_speed_pct = max(dt.min_speed_pct, min(dt.max_speed_pct_limit, int(speed_pct)))
                dt.accel_rate_us_per_sec = float(accel_rate_us_per_sec)

        # Step 1: Lunge forward + 100% speed forward drive bolt
        if stop_ev.is_set():
            return
        backend.set_multi_servo_targets(poses["lunge"], duration=1.0)

        if do_drive:
            drive_end = time.monotonic() + max(0.1, float(drive_duration_sec))
            while time.monotonic() < drive_end and not stop_ev.is_set():
                backend.set_drive(0.0, float(throttle), brake=False, armed=True)
                time.sleep(0.05)
            backend.set_drive(0.0, 0.0, brake=True, armed=True)
            time.sleep(0.15)
            backend.set_drive(0.0, 0.0, brake=False, armed=True)
            _restore_drivetrain_limits()
        else:
            if stop_ev.wait(1.0):
                return

        # Step 2: Pedestal right snap (100%)
        if stop_ev.is_set():
            return
        backend.set_servo_target(7, 100.0)
        if stop_ev.wait(0.4):
            return

        # Step 3: Pedestal center (50%) + smw_blargg
        _play_attack_sound("smw_blargg")
        backend.set_servo_target(7, 50.0)
        if stop_ev.wait(0.5):
            return

        # Step 4: Sweep pedestal left (0%) while moving arm to ready
        backend.set_multi_servo_targets({**poses["ready"], 7: 0.0}, duration=2.0)
        if stop_ev.wait(2.0):
            return

        # Step 5: Transition arm to roar posture
        backend.set_multi_servo_targets(poses["roar"], duration=0.8)
        if stop_ev.wait(0.8):
            return

        # Step 6: T-Rex roar + pedestal center + Motor 1 full pan sweep
        _play_attack_sound("trex_roar")
        backend.set_multi_servo_targets({1: 100.0, 7: 50.0}, duration=1.0)
        if stop_ev.wait(1.0):
            return
        backend.set_multi_servo_targets({1: 0.0}, duration=1.0)
        if stop_ev.wait(1.0):
            return
        backend.set_multi_servo_targets({1: 50.0}, duration=0.8)
        if stop_ev.wait(0.8):
            return

        # Step 7: Settle pause
        if stop_ev.wait(1.2):
            return

        # Step 8: Return to pose_1 + center pedestal
        backend.set_multi_servo_targets({**poses["pose_1"], 7: 50.0}, duration=1.2)
        if stop_ev.wait(1.2):
            return

        # When triggered from listener_app, cleanly stop listener and return home
        if source_app == "listener_app" and app_manager is not None:
            app_manager.stop_active_app(send_sigint=True, move_to_transition=True)
            app_manager._play_chime("app_exit_idle")
    finally:
        _restore_drivetrain_limits()
        try:
            backend.set_drive(0.0, 0.0, brake=True, armed=True)
        except Exception:
            pass


@router.post("/attack_sequence")
async def trigger_attack_sequence(cmd: AttackSequenceCommand, request: Request):
    global _attack_thread
    app_manager = request.app.state.app_manager
    backend = request.app.state.backend

    if not app_manager.has_control(cmd.app_name):
        raise HTTPException(status_code=403, detail="App does not have control lock")

    if hasattr(request.app.state, "scene_motion") and request.app.state.scene_motion is not None:
        request.app.state.scene_motion.notify_external_motion(duration=9.5)

    seq_cfg = _load_attack_sequence_config()
    speed_pct = int(cmd.speed_pct) if cmd.speed_pct is not None else seq_cfg["speed_pct"]
    throttle = float(cmd.throttle) if cmd.throttle is not None else seq_cfg["throttle"]
    drive_duration_sec = float(cmd.drive_duration_sec) if cmd.drive_duration_sec is not None else seq_cfg["drive_duration_sec"]
    accel_rate = float(cmd.accel_rate_us_per_sec) if cmd.accel_rate_us_per_sec is not None else seq_cfg["accel_rate_us_per_sec"]
    pre_audio_kind = str(cmd.pre_trigger_audio_kind) if cmd.pre_trigger_audio_kind is not None else seq_cfg["pre_trigger_audio_kind"]
    pre_lockout_sec = float(cmd.pre_trigger_lockout_sec) if cmd.pre_trigger_lockout_sec is not None else seq_cfg["pre_trigger_lockout_sec"]
    pre_pose = str(cmd.pre_trigger_pose) if cmd.pre_trigger_pose is not None else seq_cfg["pre_trigger_pose"]
    pre_pose_dur = float(cmd.pre_trigger_pose_duration) if cmd.pre_trigger_pose_duration is not None else seq_cfg["pre_trigger_pose_duration"]

    _attack_stop_event.set()
    if _attack_thread and _attack_thread.is_alive():
        _attack_thread.join(timeout=0.5)

    _attack_stop_event.clear()
    _attack_thread = threading.Thread(
        target=_run_attack_sequence_worker,
        args=(
            backend,
            app_manager,
            cmd.app_name,
            speed_pct,
            throttle,
            drive_duration_sec,
            accel_rate,
            pre_audio_kind,
            pre_lockout_sec,
            pre_pose,
            pre_pose_dur,
            _attack_stop_event,
        ),
        daemon=True,
    )
    _attack_thread.start()
    return {
        "status": "started",
        "speed_pct": speed_pct,
        "throttle": throttle,
        "drive_duration_sec": drive_duration_sec,
        "accel_rate_us_per_sec": accel_rate,
        "pre_trigger_audio_kind": pre_audio_kind,
        "pre_trigger_lockout_sec": pre_lockout_sec,
        "pre_trigger_pose": pre_pose,
        "pre_trigger_pose_duration": pre_pose_dur,
    }


@router.post("/estop")
async def emergency_stop(request: Request):
    """Global emergency stop bypasses all locks."""
    _attack_stop_event.set()
    if hasattr(request.app.state, "scene_motion") and request.app.state.scene_motion is not None:
        request.app.state.scene_motion.stop_all()
    request.app.state.backend.emergency_stop()
    for i in range(1, 9):
        request.app.state.backend.set_servo_torque(i, False)
    return {"status": "estopped"}

@router.get("/telemetry")
async def get_telemetry(request: Request):
    backend = request.app.state.backend
    app_manager = request.app.state.app_manager
    d_tel = backend.get_drivetrain_telemetry()
    s_tel = backend.get_servo_telemetry()
    p_eval = backend.power_manager.evaluate_servo_telemetry(s_tel)

    bus_volt = p_eval["battery_volts"]
    power = {
        "battery_volts": bus_volt,
        "power_mode": p_eval["power_mode"],
    }

    drivetrain_connected = bool(d_tel["connected"])
    servos_powered = bool(p_eval["servos_powered"])
    robot_ready = bool(drivetrain_connected and servos_powered)
    pogo_connected = bool(p_eval["pogo_connected"])
    joycon_connected = bool(app_manager.is_joycon_connected())

    hardware_telemetry = {
        "drivetrain": d_tel,
        "servos": s_tel,
        "bus_voltage": bus_volt,
        "pogo_connected": pogo_connected,
        "joycon_connected": joycon_connected,
    }

    bb_status = None
    if hasattr(request.app.state, "beat_bandit_app") and request.app.state.beat_bandit_app is not None:
        bb_status = request.app.state.beat_bandit_app.get_status()

    sc_status = None
    if hasattr(request.app.state, "scene_client_telemetry") and request.app.state.scene_client_telemetry is not None:
        sc_status = dict(request.app.state.scene_client_telemetry)
        is_sc_running = (app_manager.active_app == "scene_client_app")
        sc_status["running"] = is_sc_running
        if not is_sc_running:
            sc_status["ws_connected"] = False
            sc_status["state"] = "IDLE"

    conn_mode, wlan_ip = _get_cached_network_status()

    return {
        "backend_online": True,
        "daemon_running": True,
        "robot_ready": robot_ready,
        "bus_voltage": bus_volt,
        "drivetrain_connected": drivetrain_connected,
        "servos_powered": servos_powered,
        "joycon_connected": joycon_connected,
        "vosk_ready": getattr(request.app.state, "vosk_ready", False),
        "connection_mode": conn_mode,
        "pi4b_wlan_ip": wlan_ip,
        "power": power,
        "hardware_telemetry": hardware_telemetry,
        "config": backend.get_system_config(),
        "config_limits": backend.get_config_limits(),
        "active_app": app_manager.active_app,
        "leader": get_cached_leader_status(),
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

@router.get("/eeprom_calibration")
async def get_eeprom_calibration(request: Request):
    backend = request.app.state.backend
    return backend.feetech.read_arm_eeprom_calibration()

@router.get("/debug")
async def debug_source():
    import inspect
    return {"source": inspect.getsource(get_telemetry)}
