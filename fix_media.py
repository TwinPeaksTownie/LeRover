import os
import json

media_path = r'I:\refactored_rover\pi4b\daemon\routers\media.py'
media_code = '''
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
    config_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "config", "audio_files.json")
    if not os.path.exists(config_path):
        return ""
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            file_name = cfg["events"].get(event_name, {}).get("file", "")
            if file_name:
                return f"/home/carson/so101/assets/sounds/{file_name}"
    except Exception as e:
        logging.error("Failed to read audio config: %s", e)
    return ""

@router.post("/play_sound")
async def play_sound(req: PlaySoundRequest):
    if req.action in ("stop", "clear"):
        try:
            subprocess.run(["killall", "aplay"], check=False)
        except Exception:
            pass
        return {"status": "ok", "action": "stopped"}

    target_wav = req.wav_path
    if req.event and not target_wav:
        target_wav = get_audio_file(req.event)

    if target_wav:
        # We just run aplay in the background
        try:
            subprocess.Popen(["aplay", "-q", target_wav])
        except Exception as e:
            logging.debug("aplay failed: %s", e)

    return {"status": "ok", "sound": req.event or target_wav}
'''

with open(media_path, 'w', encoding='utf-8') as f:
    f.write(media_code.strip())

# And add the blarg sound to main.py
main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

if "import subprocess" not in text:
    text = "import subprocess\n" + text

if "smw_blargg.wav" not in text:
    boot_sound = '''
    try:
        subprocess.Popen(["aplay", "-q", "/home/carson/so101/assets/sounds/smw_blargg.wav"])
    except Exception:
        pass
'''
    text = text.replace('app.state.servos.start()', 'app.state.servos.start()' + boot_sound)

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

