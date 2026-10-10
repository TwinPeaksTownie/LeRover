from fastapi import APIRouter
router = APIRouter()

from fastapi import Request
import subprocess
import logging

@router.post("/vosk/start")
async def start_vosk():
    try:
        subprocess.run(["sudo", "-n", "systemctl", "start", "vosk-server.service"], check=False)
        return {"status": "ok", "launched": True, "vosk_ready": False}
    except Exception as e:
        logging.error(f"Failed to launch Vosk: {e}")
        return {"status": "failed"}

import urllib.request
import json

@router.get("/vosk/status")
async def vosk_status():
    try:
        req = urllib.request.Request("http://127.0.0.1:8059/health", method="GET")
        with urllib.request.urlopen(req, timeout=1.0) as response:
            if response.status == 200:
                data = json.loads(response.read().decode())
                return {"vosk_ready": data.get("status") == "ready"}
    except Exception as e:
        logging.error(f"Failed to check Vosk status: {e}")
    return {"vosk_ready": False}

