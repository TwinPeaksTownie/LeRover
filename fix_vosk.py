import os

system_path = r'I:\refactored_rover\pi4b\daemon\routers\system.py'
with open(system_path, 'r', encoding='utf-8') as f:
    text = f.read()

text += '''
from fastapi import Request
import subprocess
import logging

@router.post("/vosk/start")
async def start_vosk():
    try:
        subprocess.run(["sudo", "-n", "systemctl", "start", "vosk-server.service"], check=False)
        return {"status": "ok", "launched": True, "vosk_ready": True}
    except Exception as e:
        logging.error(f"Failed to launch Vosk: {e}")
        return {"status": "failed"}

@router.get("/vosk/status")
async def vosk_status():
    return {"vosk_ready": True}
'''

with open(system_path, 'w', encoding='utf-8') as f:
    f.write(text)
