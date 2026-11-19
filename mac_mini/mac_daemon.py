#!/usr/bin/env python3
"""Unified Mac HTTP API & Teleop Process Daemon for SO-101 Leader & Beat Bandit.
Runs on Mac Mini (192.168.0.149:8086) on Port 8086.
Strict Single Responsibility Principle (SRP):
  1. Low-latency Leader teleop process lifecycle control (<2ms).
  2. HTTP routing delegating audio analysis to audio_analyzer.py and lyrics to lyrics_service.py.
"""

from __future__ import annotations

import http.server
import json
import logging
import socketserver
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Optional

import torch

try:
    from mac_mini.audio_analyzer import (
        CACHE_DIR,
        download_audio_from_youtube,
        search_youtube_candidates,
        analyze_track_dual_engine,
        diarize_male_female_singers,
        load_duet_config,
        render_duet_stems,
    )
    from mac_mini.lyrics_service import (
        resolve_track_metadata,
        fetch_hybrid_lyrics,
    )
except ImportError:
    from audio_analyzer import (
        CACHE_DIR,
        download_audio_from_youtube,
        search_youtube_candidates,
        analyze_track_dual_engine,
        diarize_male_female_singers,
        load_duet_config,
        render_duet_stems,
    )
    from lyrics_service import (
        resolve_track_metadata,
        fetch_hybrid_lyrics,
    )

PORT = 8086
LEADER_SCRIPT = "/Users/twinpeakstownie/lerobot/so101_leader_client.py"
LEROBOT_PYTHON = "/Users/twinpeakstownie/lerobot/.venv/bin/python"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("unified_mac_daemon")


# Leader Arm Process Management
def check_leader_running():
    try:
        res = subprocess.run(
            ["pgrep", "-f", "so101_leader_client.py"],
            capture_output=True,
            text=True,
            timeout=1.0,
        )
        if res.returncode == 0 and res.stdout.strip():
            pid = res.stdout.strip().split()[0]
            return True, pid
        return False, ""
    except Exception:
        return False, ""


def kill_leader():
    try:
        subprocess.run(["pkill", "-9", "-f", "so101_leader_client.py"], check=False)
        subprocess.run(["pkill", "-9", "-f", "leader_webui_server.py"], check=False)
        res = subprocess.run(
            ["lsof", "-t", "/dev/cu.usbmodem5B415318721"],
            capture_output=True,
            text=True,
            timeout=1.0,
        )
        if res.returncode == 0 and res.stdout.strip():
            for p in res.stdout.strip().split():
                subprocess.run(["kill", "-9", p], check=False)
        time.sleep(0.3)
        return True
    except Exception as e:
        logger.error(f"Error in kill_leader: {e}")
        return False


def start_leader(target_host: Optional[str] = None):
    kill_leader()
    try:
        host_arg = f"--host {target_host}" if target_host else ""
        cmd = f"export PYTHONUNBUFFERED=1; nohup {LEROBOT_PYTHON} {LEADER_SCRIPT} {host_arg} > /tmp/leader.log 2>&1 &"
        subprocess.Popen(["zsh", "-c", cmd])
        time.sleep(0.5)
        running, pid = check_leader_running()
        return running, pid
    except Exception as e:
        logger.error(f"Error launching leader: {e}")
        return False, ""


class UnifiedDaemonHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, data, code=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/status":
            running, pid = check_leader_running()
            self._send_json({"running": running, "pid": pid, "host": "mac"})
        elif path == "/api/health":
            mps_avail = torch.backends.mps.is_available()
            self._send_json({
                "status": "ok",
                "service": "unified_mac_daemon",
                "mps_available": mps_avail,
                "device": "mps" if mps_avail else "cpu",
                "cache_dir": str(CACHE_DIR),
            })
        elif path.startswith("/api/manifest/"):
            track_id = path.replace("/api/manifest/", "").strip("/")
            manifest_path = CACHE_DIR / f"{track_id}_manifest.json"
            if manifest_path.exists():
                with open(manifest_path, "r", encoding="utf-8") as f:
                    self._send_json(json.load(f))
            else:
                self._send_json({"error": "Manifest not found"}, 404)
        elif path.startswith("/api/lyrics/"):
            track_id = path.replace("/api/lyrics/", "").strip("/")
            meta = resolve_track_metadata(track_id, cache_dir=CACHE_DIR)
            gt = fetch_hybrid_lyrics(track_id, meta.get("title", ""), meta.get("artist", ""), cache_dir=CACHE_DIR)
            if gt:
                self._send_json(gt)
            else:
                self._send_json({"error": "Lyrics not found"}, 404)
        elif path.startswith("/api/audio/"):
            track_id = path.replace("/api/audio/", "").strip("/")
            query_params = urllib.parse.parse_qs(parsed.query)
            stem = query_params.get("stem", [""])[0].strip()
            if track_id.endswith("_pi_mix"):
                base_id = track_id[:-7]
                wav_path = CACHE_DIR / f"{base_id}_pi_mix.wav"
            elif track_id.endswith("_reachy_vocals"):
                base_id = track_id[:-14]
                wav_path = CACHE_DIR / f"{base_id}_reachy_vocals.wav"
            elif track_id.endswith("_reachy_stream"):
                base_id = track_id[:-14]
                wav_path = CACHE_DIR / f"{base_id}_reachy_stream.wav"
            elif track_id.endswith("_vocals"):
                base_id = track_id[:-7]
                wav_path = CACHE_DIR / f"{base_id}_vocals.wav"
            elif stem == "pi_mix":
                wav_path = CACHE_DIR / f"{track_id}_pi_mix.wav"
            elif stem == "reachy_vocals":
                wav_path = CACHE_DIR / f"{track_id}_reachy_vocals.wav"
            elif stem == "reachy_stream":
                wav_path = CACHE_DIR / f"{track_id}_reachy_stream.wav"
            elif stem == "vocals":
                wav_path = CACHE_DIR / f"{track_id}_vocals.wav"
            else:
                wav_path = CACHE_DIR / f"{track_id}.wav"
            if wav_path.exists():
                data = wav_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(data)
            else:
                self._send_json({"error": f"Audio file not found: {wav_path.name}"}, 404)
        else:
            self._send_json({"status": "ok", "service": "unified_mac_daemon_8086"})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        content_length = int(self.headers.get("Content-Length", 0))
        body_bytes = self.rfile.read(content_length) if content_length > 0 else b"{}"
        try:
            body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
        except Exception:
            body = {}

        if parsed.path in ["/api/leader_toggle", "/api/start", "/api/stop"]:
            action = body.get("action", "toggle")
            if parsed.path == "/api/start":
                action = "start"
            elif parsed.path == "/api/stop":
                action = "stop"

            target_host = body.get("target_host")
            if not target_host:
                client_ip = ""
                if hasattr(self, "client_address") and self.client_address:
                    client_ip = self.client_address[0]
                if client_ip and client_ip not in ["127.0.0.1", "localhost"]:
                    target_host = client_ip
                else:
                    target_host = "192.168.0.86"

            running, pid = check_leader_running()
            if action == "toggle":
                action = "stop" if running else "start"

            if action == "start":
                run_ok, new_pid = start_leader(target_host=target_host)
                self._send_json({
                    "status": "ok",
                    "action": "start",
                    "running": run_ok,
                    "pid": new_pid,
                    "target_host": target_host,
                })
            elif action in ["stop", "kill"]:
                kill_leader()
                self._send_json({"status": "ok", "action": "stop", "running": False, "pid": ""})
            else:
                self._send_json({"error": f"Unknown action: {action}"}, 400)

        elif parsed.path == "/api/lyrics":
            track_id = str(body.get("track_id", "")).strip() or "custom_track"
            title = str(body.get("title", "")).strip()
            artist = str(body.get("artist", "")).strip()
            force_refresh = bool(body.get("force_refresh", False))
            meta = resolve_track_metadata(track_id, title=title, artist=artist, cache_dir=CACHE_DIR)
            gt = fetch_hybrid_lyrics(
                track_id,
                meta.get("title", ""),
                meta.get("artist", ""),
                force_refresh=force_refresh,
                cache_dir=CACHE_DIR,
            )
            if gt:
                self._send_json(gt)
            else:
                self._send_json({"error": "No ground-truth lyrics found"}, 404)

        elif parsed.path == "/api/analyze_track":
            url = body.get("url", "")
            track_id = body.get("track_id", "")
            title = str(body.get("title", "")).strip()
            artist = str(body.get("artist", "")).strip()
            force_recompute = body.get("force_recompute", False)

            if not track_id:
                if "v=" in url:
                    track_id = url.split("v=")[1].split("&")[0]
                elif "youtu.be/" in url:
                    track_id = url.split("youtu.be/")[1].split("?")[0]
                else:
                    track_id = "custom_track"

            manifest_path = CACHE_DIR / f"{track_id}_manifest.json"
            if manifest_path.exists() and not force_recompute:
                logger.info(f"Returning cached manifest for {track_id}")
                with open(manifest_path, "r", encoding="utf-8") as f:
                    self._send_json(json.load(f))
                return

            try:
                wav_path = download_audio_from_youtube(url, track_id)
                manifest = analyze_track_dual_engine(wav_path, track_id, title=title, artist=artist, url=url)
                self._send_json(manifest)
            except Exception as e:
                logger.error(f"Analysis error: {e}", exc_info=True)
                self._send_json({"error": str(e)}, 500)

        elif parsed.path == "/api/render_duet_stems":
            track_id = str(body.get("track_id", "")).strip()
            if not track_id:
                self._send_json({"error": "Missing required parameter 'track_id'"}, 400)
                return
            reachy_singer = int(body.get("reachy_singer", 2))
            manifest_path = CACHE_DIR / f"{track_id}_manifest.json"
            if not manifest_path.exists():
                self._send_json({"error": f"Manifest not found for {track_id}"}, 404)
                return
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
                lyrics_blocks = body.get("lyrics") or manifest.get("lyrics", [])
                vocals_wav = CACHE_DIR / f"{track_id}_vocals.wav"
                if not any("singer" in b for b in lyrics_blocks):
                    lyrics_blocks, singers_meta = diarize_male_female_singers(
                        lyrics_blocks,
                        vocals_wav,
                        female_f0_threshold_hz=float(load_duet_config()["female_f0_threshold_hz"]),
                    )
                    manifest["singers_meta"] = singers_meta
                manifest["lyrics"] = lyrics_blocks
                stems_info = render_duet_stems(track_id, lyrics_blocks, reachy_singer=reachy_singer)
                manifest["duet_stems"] = stems_info
                if "singers_meta" in manifest and isinstance(manifest["singers_meta"], dict):
                    manifest["singers_meta"]["reachy_singer"] = reachy_singer
                with open(manifest_path, "w", encoding="utf-8") as f:
                    json.dump(manifest, f, indent=2)
                self._send_json({
                    "status": "ok",
                    "track_id": track_id,
                    "singers_meta": manifest.get("singers_meta"),
                    "duet_stems": stems_info,
                })
            except Exception as e:
                logger.error(f"Duet stem render error for {track_id}: {e}", exc_info=True)
                self._send_json({"error": str(e)}, 500)

        elif parsed.path == "/api/search":
            if "query" not in body:
                self._send_json({"error": "Missing required parameter 'query'"}, 400)
                return
            query = str(body["query"]).strip()
            if not query:
                self._send_json({"error": "Query cannot be empty"}, 400)
                return
            if "limit" not in body:
                self._send_json({"error": "Missing required parameter 'limit'"}, 400)
                return
            limit = int(body["limit"])
            try:
                candidates = search_youtube_candidates(query, limit=limit)
                self._send_json({"status": "ok", "query": query, "candidates": candidates})
            except Exception as e:
                logger.error(f"Search API failure for '{query}': {e}", exc_info=True)
                self._send_json({"error": str(e)}, 500)
        else:
            self._send_json({"error": "Endpoint not found"}, 404)


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    print(f"Starting Unified Mac HTTP API & Teleop Daemon on port {PORT}...", flush=True)
    server = ThreadedHTTPServer(("0.0.0.0", PORT), UnifiedDaemonHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()
