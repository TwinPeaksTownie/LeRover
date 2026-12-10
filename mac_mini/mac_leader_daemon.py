#!/usr/bin/env python3
"""Native macOS HTTP daemon on port 8087 for SO-101 Leader Arm control."""

import http.server
import json
import logging
import os
import subprocess
import time
import urllib.parse
from typing import Optional, Tuple

PORT = 8087
LEADER_SCRIPT = "/Users/twinpeakstownie/lerobot/so101_leader_client.py"
LEROBOT_PYTHON = "/Users/twinpeakstownie/lerobot/.venv/bin/python"
LEADER_SERIAL_PORT = "/dev/cu.usbmodem5B415318721"
LEADER_LOG = "/tmp/leader.log"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("mac_leader_daemon")


def check_leader_running() -> Tuple[bool, str]:
    try:
        res = subprocess.run(
            ["pgrep", "-f", "so101_leader_client.py"],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            pid = res.stdout.strip().splitlines()[0]
            return True, pid
        return False, ""
    except Exception:
        return False, ""


def kill_leader() -> bool:
    try:
        subprocess.run(["pkill", "-9", "-f", "so101_leader_client.py"], check=False)
        res = subprocess.run(
            ["lsof", "-t", LEADER_SERIAL_PORT],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            for pid in res.stdout.strip().splitlines():
                subprocess.run(["kill", "-9", pid], check=False)
        time.sleep(0.3)
        return True
    except Exception as exc:
        logger.error("Error in kill_leader: %s", exc)
        return False


def start_leader(target_host: str) -> Tuple[bool, str]:
    kill_leader()
    try:
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        log_file = open(LEADER_LOG, "w", encoding="utf-8")
        proc = subprocess.Popen(
            [LEROBOT_PYTHON, LEADER_SCRIPT, "--host", target_host, "--port", LEADER_SERIAL_PORT],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )
        time.sleep(1.2)
        if proc.poll() is not None:
            logger.error("so101_leader_client exited immediately with code %s", proc.returncode)
            return False, ""
        running, pid = check_leader_running()
        return running, pid
    except Exception as exc:
        logger.error("Error launching leader: %s", exc)
        return False, ""


class LeaderDaemonHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, data: dict, code: int = 200) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self._send_json({}, 200)

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path in ("/api/status", "/status"):
            running, pid = check_leader_running()
            self._send_json({"running": running, "pid": pid, "host": "mac"})
        else:
            self._send_json({"status": "ok", "service": "mac_leader_daemon_8087"})

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        content_length = int(self.headers.get("Content-Length", 0))
        body_bytes = self.rfile.read(content_length) if content_length > 0 else b"{}"
        try:
            body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
        except Exception:
            body = {}

        if path not in ("/api/leader_toggle", "/api/start", "/api/stop"):
            self._send_json({"error": f"Not found: {path}"}, 404)
            return

        action = body.get("action", "toggle")
        if path == "/api/start":
            action = "start"
        elif path == "/api/stop":
            action = "stop"

        target_host: Optional[str] = body.get("target_host")
        if not target_host:
            client_ip = self.client_address[0] if self.client_address else ""
            if client_ip and client_ip not in ("127.0.0.1", "localhost"):
                target_host = client_ip
            else:
                target_host = "192.168.0.68"

        running, _ = check_leader_running()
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
        elif action in ("stop", "kill"):
            kill_leader()
            self._send_json({"status": "ok", "action": "stop", "running": False, "pid": ""})
        else:
            self._send_json({"error": f"Unknown action: {action}"}, 400)


if __name__ == "__main__":
    logger.info("Starting Native Mac Leader Daemon on port %d...", PORT)
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), LeaderDaemonHandler)
    server.serve_forever()
