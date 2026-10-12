import time
import logging
import zmq
import threading
import subprocess
import sys
import os

from joycon_driver import JoyConDriver

logger = logging.getLogger("joycon.service")

class JoyConPoller:
    """The Daemon & PubSub Layer for hardware polling."""
    def __init__(self):
        self.driver = JoyConDriver()
        self.running = False
        self.context = zmq.Context()
        self.pub_socket = self.context.socket(zmq.PUB)
        self.pub_socket.bind("tcp://0.0.0.0:5556")

    def _play_chime(self, event_name: str):
        def _post():
            try:
                import urllib.request, json
                req = urllib.request.Request(
                    "http://127.0.0.1:8085/api/play_sound",
                    data=json.dumps({"event": event_name}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=1.5):
                    pass
            except Exception as e:
                logger.debug("Failed to dispatch chime '%s': %s", event_name, e)
        threading.Thread(target=_post, daemon=True, name=f"Chime-{event_name}").start()

    def start_polling(self):
        self.running = True
        pairing_thread = None
        while self.running:
            logger.info("Searching for Joy-Con...")
            search_start = time.time()
            while self.running and not self.driver.open():
                # If searching for more than 3 seconds and no pairing agent is running, start pairing agent
                if time.time() - search_start > 3.0 and (pairing_thread is None or not pairing_thread.is_alive()):
                    logger.info("Joy-Con not found on /dev/hidraw. Starting BlueZ pairing agent in background...")
                    script_path = os.path.join(os.path.dirname(__file__), "pair_bluez.py")
                    pairing_thread = threading.Thread(
                        target=lambda: subprocess.run([sys.executable, script_path], check=False),
                        daemon=True
                    )
                    pairing_thread.start()
                    search_start = time.time()
                time.sleep(1.0)
                
            if not self.running:
                return
                
            logger.info(f"Connected to {self.driver.controller_type}. Starting 60Hz loop...")
            self._play_chime("device_connect")
            
            last_heartbeat = 0.0
            consecutive_read_failures = 0
            while self.running:
                now = time.time()
                if now - last_heartbeat >= 1.0:
                    self.pub_socket.send_json({"endpoint": "/joycon/heartbeat", "payload": {"status": "alive"}})
                    last_heartbeat = now

                raw_report = self.driver.read_report(timeout_ms=50)
                if not raw_report:
                    consecutive_read_failures += 1
                    if consecutive_read_failures > 60:  # ~3 seconds without a report
                        logger.warning("Lost connection to Joy-Con. Reconnecting...")
                        self.driver.close()
                        self._play_chime("disconnect")
                        break
                    continue
                    
                consecutive_read_failures = 0
                report = None
                if raw_report[0] == 0x30:
                    report = self.driver.parse_report_30(raw_report)
                elif raw_report[0] == 0x3F:
                    report = self.driver.parse_report_3F(raw_report)
                    
                if report:
                    self.pub_socket.send_json({"endpoint": "/joycon/state", "payload": report})
                
                time.sleep(1/60.0)

    def stop(self):
        self.running = False
        self.driver.close()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    poller = JoyConPoller()
    try:
        poller.start_polling()
    except KeyboardInterrupt:
        poller.stop()
