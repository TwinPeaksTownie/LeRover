import os
import subprocess
import logging
from typing import Generator

logger = logging.getLogger("audio_capture")

def generate_audio_stream() -> Generator[bytes, None, None]:
    """Streams 16k 16-bit mono audio using parecord over PulseAudio."""
    env = dict(os.environ)
    env["XDG_RUNTIME_DIR"] = "/run/user/1000"
    env["PULSE_SERVER"] = "unix:/run/user/1000/pulse/native"

    # parecord 16kHz, 16-bit, mono, raw PCM
    cmd = [
        "parecord",
        "--rate=16000",
        "--format=s16le",
        "--channels=1",
        "--raw"
    ]
    
    process = None
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            bufsize=4096
        )
        
        while True:
            chunk = process.stdout.read(4096)
            if not chunk:
                break
            yield chunk
            
    except Exception as e:
        logger.error("parecord stream error: %s", e)
    finally:
        if process:
            try:
                process.terminate()
                process.wait(timeout=1.0)
            except Exception:
                process.kill()
