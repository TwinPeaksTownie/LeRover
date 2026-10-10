import os

apps_path = r'I:\refactored_rover\pi4b\daemon\routers\apps.py'
with open(apps_path, 'r', encoding='utf-8') as f:
    text = f.read()

apps_json = '''[
        {"name": "joycon_app", "title": "Joy-Con Driver", "icon": "??"},
        {"name": "teleop_app", "title": "Teleop Controller", "icon": "???"},
        {"name": "beat_bandit", "title": "Beat Bandit", "icon": "??"},
        {"name": "listener_app", "title": "Voice Assistant", "icon": "???"}
    ]'''

text = text.replace('["joycon_app", "teleop_app", "beat_bandit", "listener_app"]', apps_json)

with open(apps_path, 'w', encoding='utf-8') as f:
    f.write(text)

media_path = r'I:\refactored_rover\pi4b\daemon\routers\media.py'
media_code = '''
from fastapi import APIRouter, Request
from pydantic import BaseModel
import subprocess
import logging

router = APIRouter(tags=["media"])

class PlaySoundRequest(BaseModel):
    event: str = ""
    stop_previous: bool = False
    delay_sec: float = 0.0
    wav_path: str = ""
    blocking: bool = False
    action: str = ""

@router.post("/play_sound")
async def play_sound(req: PlaySoundRequest):
    if req.action in ("stop", "clear"):
        try:
            subprocess.run(["killall", "aplay"], check=False)
        except Exception:
            pass
        return {"status": "ok", "action": "stopped"}

    if req.wav_path:
        # We just run aplay in the background
        try:
            subprocess.Popen(["aplay", "-q", req.wav_path])
        except Exception as e:
            logging.debug("aplay failed: %s", e)

    return {"status": "ok", "sound": req.event or req.wav_path}
'''

with open(media_path, 'w', encoding='utf-8') as f:
    f.write(media_code.strip())

