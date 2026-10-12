from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import logging

from pi4b.media.audio_player import get_audio_file, play_audio, stop_audio
from pi4b.media.audio_capture import generate_audio_stream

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
        stop_audio()
        return {"status": "ok", "action": "stopped"}

    target_wav = req.wav_path
    if req.event and not target_wav:
        target_wav = get_audio_file(req.event)

    if target_wav:
        if req.stop_previous:
            stop_audio()
        play_audio(target_wav)

    return {"status": "ok", "sound": req.event or target_wav}

@router.get("/microphone/stream")
async def stream_microphone():
    """Streams live microphone audio as raw PCM."""
    return StreamingResponse(
        generate_audio_stream(),
        media_type="application/octet-stream"
    )