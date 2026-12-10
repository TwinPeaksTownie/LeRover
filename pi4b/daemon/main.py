import logging
import os
import subprocess
import uvicorn
from fastapi import FastAPI, Request
from contextlib import asynccontextmanager

from .backend import RobotBackend
from .app_manager import AppManager
from .scene_motion import SceneMotionController
from .stop_app import stop_app
from .routers import motors, apps, system, media, arm

import asyncio
import threading
import time
import urllib.request
import json

async def vosk_health_checker(app):
    app.state.vosk_ready = False
    
    def fetch_health():
        req = urllib.request.Request("http://127.0.0.1:8059/health", method="GET")
        with urllib.request.urlopen(req, timeout=0.5) as response:
            return response.status, response.read().decode()

    while True:
        try:
            status, body = await asyncio.to_thread(fetch_health)
            if status == 200:
                data = json.loads(body)
                app.state.vosk_ready = (data["status"] == "ready")
            else:
                app.state.vosk_ready = False
        except Exception:
            app.state.vosk_ready = False
        await asyncio.sleep(2.0)

app = FastAPI(title="Hardware Daemon API")
app.state.vosk_ready = False

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(vosk_health_checker(app))
    print("STARTING UP HARDWARE")
    from pathlib import Path
    config_path = "/home/carson/refactored_rover/config"
    app.state.backend = RobotBackend(config_dir=config_path)
    app.state.app_manager = AppManager(backend=app.state.backend)
    
    app.state.backend.start()
    app.state.scene_motion = SceneMotionController(
        backend=app.state.backend,
        app_manager=app.state.app_manager,
        config_dir=config_path,
    )
    app.state.app_manager.scene_motion = app.state.scene_motion
    app.state.scene_motion.start()

    def _startup_pose_worker(backend: RobotBackend) -> None:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not backend._stop_event.is_set():
            if backend.feetech.servo_hardware_active and all(backend.feetech.servos[sid]["raw"] is not None for sid in range(1, 8)):
                app.state.app_manager.move_to_transition_pose(backend.feetech.transition_pose_name)
                break
            time.sleep(0.1)

    threading.Thread(
        target=_startup_pose_worker,
        args=(app.state.backend,),
        daemon=True,
        name="StartupPoseWorker"
    ).start()

    try:
        blarg_path = media.get_audio_file("smw_blargg")
        if blarg_path:
            logging.info(f"Playing startup sound: {blarg_path}")
            
            env = dict(os.environ)
            env["XDG_RUNTIME_DIR"] = "/run/user/1000"
            env["PULSE_SERVER"] = "unix:/run/user/1000/pulse/native"
            # Use a shell retry loop to wait for PulseAudio to become available during boot
            subprocess.Popen([
                "bash", "-c",
                f"for i in {{1..15}}; do paplay --latency-msec=20 '{blarg_path}' && break || sleep 1; done"
            ], env=env)
        else:
            logging.warning("Startup sound 'smw_blargg' not found in audio config.")
    except Exception as e:
        logging.error(f"Failed to play startup sound: {e}")


@app.on_event("shutdown")
async def shutdown_event():
    print("SHUTTING DOWN HARDWARE")
    if hasattr(app.state, "scene_motion") and app.state.scene_motion is not None:
        app.state.scene_motion.shutdown()
    if hasattr(app.state, "app_manager"):
        stop_app(app.state.app_manager, send_sigint=True, move_to_transition=False)
    if hasattr(app.state, "backend"):
        app.state.backend.stop()

# Mount REST endpoints for the Two-Process Boundary
app.include_router(motors.router, prefix="/api")
app.include_router(apps.router, prefix="/api")
app.include_router(system.router, prefix="/api")
app.include_router(media.router, prefix="/api")
app.include_router(arm.router, prefix="/api")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8085)
    args = parser.parse_args()
    
    print(f"Starting Hardware Daemon on port {args.port}...")
    uvicorn.run("pi4b.daemon.main:app", host="0.0.0.0", port=args.port, reload=False)
