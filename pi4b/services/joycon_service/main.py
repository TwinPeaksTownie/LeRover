import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zmq

from joycon_driver import JoyConDriver, load_driver_config

logger = logging.getLogger("joycon.service")

SERVICE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SERVICE_DIR)))
NETWORK_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "network_config.json")


class JoyConPoller:
    """The Daemon & PubSub Layer for hardware polling."""

    def __init__(self):
        self.config = load_driver_config()
        if not os.path.exists(NETWORK_CONFIG_PATH):
            raise FileNotFoundError(f"Missing required network config: {NETWORK_CONFIG_PATH}")
        with open(NETWORK_CONFIG_PATH, "r", encoding="utf-8") as f:
            self.net_config = json.load(f)

        hw_cfg = self.config["hardware"]
        ctrl_cfg = self.config["control"]
        self.poll_rate_hz = float(hw_cfg["poll_rate_hz"])
        self.read_timeout_ms = int(hw_cfg["read_timeout_ms"])
        self.packet_timeout_sec = float(hw_cfg["packet_timeout_sec"])
        self.reconnect_delay_sec = float(hw_cfg["reconnect_delay_sec"])
        self.pairing_search_delay_sec = float(hw_cfg["pairing_search_delay_sec"])
        self.heartbeat_interval_sec = float(hw_cfg["heartbeat_interval_sec"])
        self.init_retry_read_failures = int(hw_cfg["init_retry_read_failures"])
        self.http_timeout_sec = float(ctrl_cfg["http_timeout_sec"])
        self.chimes = self.config["chimes"]

        read_cycle_sec = max(0.001, self.read_timeout_ms / 1000.0)
        self.max_read_failures = max(1, int(self.packet_timeout_sec / read_cycle_sec))

        backend_ep = self.net_config["endpoints"]["master_backend"]
        self.api_base = f"http://{backend_ep['host']}:{backend_ep['port']}/api"
        zmq_port = int(self.net_config["ports"]["teleop_zmq_heartbeat"])

        self.driver = JoyConDriver()
        self.running = False
        self.context = zmq.Context()
        self.pub_socket = self.context.socket(zmq.PUB)
        self.pub_socket.bind(f"tcp://0.0.0.0:{zmq_port}")

    def _play_chime(self, chime_key: str):
        mapped_event = self.chimes[chime_key]

        def _post():
            try:
                req = urllib.request.Request(
                    f"{self.api_base}/play_sound",
                    data=json.dumps({"event": mapped_event}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=self.http_timeout_sec):
                    pass
            except Exception as e:
                logger.debug("Failed to dispatch chime '%s': %s", mapped_event, e)

        threading.Thread(target=_post, daemon=True, name=f"Chime-{mapped_event}").start()

    def start_polling(self):
        self.running = True
        pairing_thread = None
        while self.running:
            logger.info("Searching for Joy-Con...")
            search_start = time.monotonic()
            while self.running and not self.driver.open():
                if (time.monotonic() - search_start > self.pairing_search_delay_sec) and (
                    pairing_thread is None or not pairing_thread.is_alive()
                ):
                    logger.info("Joy-Con not found on /dev/hidraw. Starting BlueZ pairing agent in background...")
                    script_path = os.path.join(SERVICE_DIR, "pair_bluez.py")
                    pairing_thread = threading.Thread(
                        target=lambda: subprocess.run([sys.executable, script_path], check=False),
                        daemon=True
                    )
                    pairing_thread.start()
                    search_start = time.monotonic()
                time.sleep(self.reconnect_delay_sec)

            if not self.running:
                return

            logger.info("Opened %s hidraw handle. Waiting for verified 0x30 full HID report before announcing connection...", self.driver.controller_type)

            last_heartbeat = 0.0
            consecutive_read_failures = 0
            verified_connected = False
            loop_sleep_sec = 1.0 / self.poll_rate_hz
            while self.running:
                raw_report = self.driver.read_report(timeout_ms=self.read_timeout_ms)
                if not raw_report:
                    consecutive_read_failures += 1
                    if not verified_connected and (consecutive_read_failures % self.init_retry_read_failures) == 0:
                        logger.info("Waiting for 0x30 stream; re-sending 60Hz full report mode command...")
                        if not self.driver._enable_sensors_and_full_reports():
                            self.driver.close()
                            break
                    if consecutive_read_failures > self.max_read_failures:
                        logger.warning("Lost connection to Joy-Con. Publishing disconnected heartbeat and reconnecting...")
                        self.pub_socket.send_json({"endpoint": "/joycon/heartbeat", "payload": {"status": "disconnected"}})
                        self.driver.close()
                        if verified_connected:
                            self._play_chime("disconnect")
                        break
                    continue

                if raw_report[0] == 0x3F:
                    consecutive_read_failures = 0
                    self.driver.parse_report_3F(raw_report)
                    time.sleep(loop_sleep_sec)
                    continue

                report = None
                if raw_report[0] in (0x30, 0x21) and len(raw_report) >= 49:
                    report = self.driver.parse_report_30(raw_report)

                if report:
                    consecutive_read_failures = 0
                    now = time.monotonic()
                    if not verified_connected:
                        verified_connected = True
                        logger.info("Verified active 0x30 full HID stream from %s. Starting %.0fHz loop...", self.driver.controller_type, self.poll_rate_hz)
                        self._play_chime("device_connect")
                    if now - last_heartbeat >= self.heartbeat_interval_sec:
                        self.pub_socket.send_json({"endpoint": "/joycon/heartbeat", "payload": {"status": "alive"}})
                        last_heartbeat = now
                    self.pub_socket.send_json({"endpoint": "/joycon/state", "payload": report})

                time.sleep(loop_sleep_sec)

    def stop(self):
        self.running = False
        self.pub_socket.send_json({"endpoint": "/joycon/heartbeat", "payload": {"status": "disconnected"}})
        self.driver.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    poller = JoyConPoller()
    try:
        poller.start_polling()
    except KeyboardInterrupt:
        poller.stop()
