from fastapi import APIRouter
router = APIRouter()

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
    try:
        res = subprocess.run(
            ["systemctl", "is-active", "vosk-server.service"],
            capture_output=True,
            text=True,
            check=False
        )
        is_ready = res.stdout.strip() == "active"
        return {"vosk_ready": is_ready}
    except Exception as e:
        logging.error(f"Failed to check Vosk status: {e}")
        return {"vosk_ready": False}
