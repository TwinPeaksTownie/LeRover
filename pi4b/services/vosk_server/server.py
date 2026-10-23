#!/usr/bin/env python3
"""tools/vosk_server/server.py - Resident Vosk Standby Server for Pi 4B.

Pre-loads vosk-model-en-us-0.22 in a background thread (~120s cold-load time)
and exposes:
  GET /health     -> 503 while loading, 200 {"status": "ready", ...} when ready
  POST /recognize -> Ingests 16kHz 16-bit mono PCM, optional X-Grammar header,
                     and returns {"text": "<transcript>"} in <300ms.
Strict Fail-Fast schema compliance: Zero .get(k, default) fallbacks.
"""

from __future__ import annotations

import os
import sys

# Limit Kaldi and OpenBLAS worker threads to prevent CPU starvation on quad-core Pis
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("VECLIB_MAXIMUM_THREADS", "2")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "2")

import json
import asyncio
import logging
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Any, Optional, List
import urllib.parse
import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("VoskStandbyServer")

CONFIG_PATH_CANDIDATES = [
    Path(__file__).resolve().parent.parent.parent.parent / "config" / "vosk_config.json",
    Path("/home/carson/refactored_rover/config/vosk_config.json"),
    Path("/home/carson/vosk_server/vosk_config.json"),
    Path(__file__).resolve().parent / "vosk_config.json",
]


def load_vosk_config() -> Dict[str, Any]:
    target_path: Optional[Path] = None
    for p in CONFIG_PATH_CANDIDATES:
        if p.exists():
            target_path = p
            break
    if target_path is None:
        raise FileNotFoundError(f"Missing canonical Vosk configuration. Checked: {CONFIG_PATH_CANDIDATES}")

    with open(target_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    # Strict fail-fast schema validation
    _ = str(cfg["host"])
    _ = int(cfg["port"])
    _ = int(cfg["websocket_port"])
    _ = str(cfg["model_path"])
    _ = int(cfg["sample_rate"])
    _ = int(cfg["timeout_sec"])
    _ = bool(cfg["auto_start_on_boot"])
    # start_on_ui_ready removed (starts independently via systemd)
    _ = str(cfg["service_name"])
    return cfg


CONFIG = load_vosk_config()

# Global state
_model: Optional[Any] = None
_model_ready: bool = False
_model_error: Optional[str] = None
_start_time: float = time.time()
_loaded_time: Optional[float] = None
_model_lock = threading.Lock()
_cached_rec: Optional[Any] = None
_cached_grammar: Optional[str] = None
_rec_lock = threading.Lock()


def _load_model_background(model_path_str: str) -> None:
    global _model, _model_ready, _model_error, _loaded_time
    logger.info("Background model loading started for: %s (estimated ~120s on Pi 4B)...", model_path_str)
    t0 = time.time()
    try:
        import vosk
        vosk.SetLogLevel(-1)  # Mute C++ verbose kaldi logs
        mpath = Path(model_path_str)
        if not mpath.exists():
            raise FileNotFoundError(f"Vosk model path does not exist: {model_path_str}")
        loaded = vosk.Model(str(mpath))
        with _model_lock:
            _model = loaded
            _model_ready = True
            _loaded_time = time.time()
        dur = _loaded_time - t0
        logger.info("Vosk model successfully loaded in %.1f seconds! Server is READY.", dur)
    except Exception as e:
        logger.error("Failed to load Vosk model from %s: %s", model_path_str, e, exc_info=True)
        with _model_lock:
            _model_error = str(e)
            _model_ready = False


class VoskHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self.handle_health()
        elif parsed.path == "/status":
            self.handle_health()
        else:
            self.send_error(404, "Not Found")

    def handle_health(self) -> None:
        global _model_ready, _model_error, _start_time, _loaded_time
        if _model_ready:
            resp = {
                "status": "ready",
                "model": CONFIG["model_path"],
                "load_duration_sec": round(_loaded_time - _start_time, 1) if _loaded_time else 0.0,
                "sample_rate": CONFIG["sample_rate"],
                "websocket_port": CONFIG["websocket_port"],
            }
            body = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        elif _model_error:
            resp = {
                "status": "error",
                "error": _model_error,
                "elapsed_sec": round(time.time() - _start_time, 1),
            }
            body = json.dumps(resp).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        else:
            elapsed = time.time() - _start_time
            resp = {
                "status": "loading",
                "elapsed_sec": round(elapsed, 1),
                "estimated_sec": 120.0,
                "progress_pct": min(95.0, round((elapsed / 120.0) * 100.0, 1)),
            }
            body = json.dumps(resp).encode("utf-8")
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Retry-After", "5")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/recognize":
            self.handle_recognize()
        else:
            self.send_error(404, "Not Found")

    def handle_recognize(self) -> None:
        global _model, _model_ready, _cached_rec, _cached_grammar
        if not _model_ready or _model is None:
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", "5")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Vosk model is still loading into memory"}).encode("utf-8"))
            return

        if "Content-Length" not in self.headers:
            self.send_error(400, "Content-Length header required")
            return
        content_length_str = self.headers["Content-Length"]

        try:
            length = int(content_length_str)
            audio_bytes = self.rfile.read(length)
        except Exception as e:
            self.send_error(400, f"Failed to read audio payload: {e}")
            return

        sample_rate = CONFIG["sample_rate"]

        import vosk

        t_rec0 = time.time()
        with _rec_lock:
            if "X-Grammar" in self.headers:
                try:
                    words = [w.strip() for w in self.headers["X-Grammar"].split(",") if w.strip()]
                    grammar_json = json.dumps(words)
                    rec = vosk.KaldiRecognizer(_model, sample_rate, grammar_json)
                except Exception as e:
                    logger.warning("Failed to apply custom grammar, falling back to full vocab: %s", e)
                    rec = vosk.KaldiRecognizer(_model, sample_rate)
            else:
                rec = vosk.KaldiRecognizer(_model, sample_rate)

            rec.SetWords(False)
            rec.AcceptWaveform(audio_bytes)
            final_res = json.loads(rec.FinalResult())
            transcript = final_res["text"].strip()

        latency_ms = round((time.time() - t_rec0) * 1000.0, 1)
        resp = {
            "text": transcript,
            "latency_ms": latency_ms,
            "bytes_processed": len(audio_bytes),
        }
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)


async def ws_handler(websocket):
    global _model, _model_ready
    if not _model_ready or _model is None:
        await websocket.send(json.dumps({"error": "Model loading", "status": "loading"}))
        await websocket.close(1013, "Model not ready")
        return

    import vosk
    rec = vosk.KaldiRecognizer(_model, CONFIG["sample_rate"])
    rec.SetWords(False)

    try:
        async for message in websocket:
            if isinstance(message, bytes):
                if rec.AcceptWaveform(message):
                    res = json.loads(rec.Result())
                    text = res["text"]
                    await websocket.send(json.dumps({"partial": False, "type": "final_result", "text": text}))
                else:
                    partial = json.loads(rec.PartialResult())
                    p_text = partial["partial"]
                    await websocket.send(json.dumps({"partial": True, "type": "partial_result", "partial": p_text, "text": p_text}))
            elif isinstance(message, str):
                if message == "RESET":
                    rec = vosk.KaldiRecognizer(_model, CONFIG["sample_rate"])
                elif message == "FINAL":
                    res = json.loads(rec.FinalResult())
                    text = res["text"]
                    await websocket.send(json.dumps({"partial": False, "type": "final_result", "text": text}))
                    break
                elif message.startswith("{"):
                    try:
                        cmd = json.loads(message)
                        is_final = False
                        is_reset = False
                        if "type" in cmd and cmd["type"] in ("final", "final_result"):
                            is_final = True
                        elif "eof" in cmd and cmd["eof"]:
                            is_final = True
                        elif "type" in cmd and cmd["type"] == "reset":
                            is_reset = True

                        if is_reset:
                            rec = vosk.KaldiRecognizer(_model, CONFIG["sample_rate"])
                        elif is_final:
                            res = json.loads(rec.FinalResult())
                            text = res["text"]
                            await websocket.send(json.dumps({"partial": False, "type": "final_result", "text": text}))
                            break
                        else:
                            logger.warning("Unrecognized WebSocket JSON command: %s", cmd)
                    except json.JSONDecodeError as err:
                        logger.warning("Malformed JSON received over WebSocket: %s (%s)", message, err)
                else:
                    logger.warning("Unrecognized WebSocket text message: %s", message)
    except websockets.exceptions.ConnectionClosed:
        logger.debug("Vosk WebSocket client disconnected normally.")


async def _run_ws():
    ws_port = CONFIG["websocket_port"]
    async with websockets.serve(ws_handler, "0.0.0.0", ws_port):
        logger.info("Vosk WebSocket Streaming Server listening on ws://0.0.0.0:%d", ws_port)
        await asyncio.Future()


def run_ws_server():
    try:
        asyncio.run(_run_ws())
    except Exception as e:
        logger.error("Vosk WebSocket server error: %s", e)



def main():
    threading.Thread(target=_load_model_background, args=(CONFIG["model_path"],), daemon=True).start()

    ws_thread = threading.Thread(target=run_ws_server, daemon=True)
    ws_thread.start()

    host = CONFIG["host"]
    port = CONFIG["port"]
    logger.info("Vosk Standby Server HTTP listening on http://%s:%d", host, port)
    httpd = ThreadingHTTPServer((host, port), VoskHTTPHandler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down Vosk Standby Server...")
        httpd.shutdown()


if __name__ == "__main__":
    main()
