from fastapi import APIRouter, Request
from pydantic import BaseModel
import subprocess
import logging
import json
import os

router = APIRouter(tags=["media"])

class PlaySoundRequest(BaseModel):
    event: str = ""
    stop_previous: bool = False
    delay_sec: float = 0.0
    wav_path: str = ""
    blocking: bool = False
    action: str = ""

def get_audio_file(event_name: str) -> str:
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    config_path = os.path.join(base_dir, "config", "audio_files.json")
    if not os.path.exists(config_path):
        config_path = os.path.join(os.path.dirname(base_dir), "config", "audio_files.json")
    if not os.path.exists(config_path):
        return ""
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            file_name = cfg["events"].get(event_name, {}).get("file", "")
            if file_name:
                
                search_dirs = [
                    "/home/carson/so101/assets/sounds",
                    "/home/carson/touch_ui/assets/sounds",
                    "/home/carson/mario_sounds"
                ]
                for d in search_dirs:
                    cand = os.path.join(d, file_name)
                    if os.path.exists(cand):
                        return cand
                # Fallback to touch_ui if we can't find it locally (maybe not mounted)
                return f"/home/carson/touch_ui/assets/sounds/{file_name}"

    except Exception as e:
        logging.error("Failed to read audio config: %s", e)
    return ""

@router.post("/play_sound")
async def play_sound(req: PlaySoundRequest):
    if req.action in ("stop", "clear"):
        try:
            subprocess.run(["killall", "paplay"], check=False)
        except Exception:
            pass
        return {"status": "ok", "action": "stopped"}

    target_wav = req.wav_path
    if req.event and not target_wav:
        target_wav = get_audio_file(req.event)

    if target_wav:
        # We just run aplay in the background
        try:
            
            env = dict(os.environ)
            env["XDG_RUNTIME_DIR"] = "/run/user/1000"
            env["PULSE_SERVER"] = "unix:/run/user/1000/pulse/native"
            subprocess.Popen(["paplay", "--latency-msec=20", target_wav], env=env)

        except Exception as e:
            logging.debug("aplay failed: %s", e)

    return {"status": "ok", "sound": req.event or target_wav}