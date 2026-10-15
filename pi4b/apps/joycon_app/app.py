#!/usr/bin/env python3
import time
import logging
import json
import os
import sys
import signal
import threading
import concurrent.futures
import urllib.request
import zmq

logger = logging.getLogger("joycon.app")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

APP_NAME = "joycon_app"
API_BASE = "http://127.0.0.1:8085/api"

class TeleopApp:
    def __init__(self):
        app_dir = os.path.dirname(os.path.abspath(__file__))
        config_path = os.path.join(app_dir, "config.json")
        gestures_path = os.path.join(app_dir, "gestures.json")
        
        with open(config_path, "r", encoding="utf-8") as f:
            self.config = json.load(f)

        self.gestures = {}
        if os.path.exists(gestures_path):
            with open(gestures_path, "r", encoding="utf-8") as f:
                self.gestures = json.load(f)["gestures"]

        control_cfg = self.config["control"]
        self.deadzone = float(control_cfg["deadzone"])
        self.speed_step_pct = int(control_cfg["speed_step_pct"])
        self.gantry_step = float(control_cfg["gantry_step_pct"])
        self.gantry_min = float(control_cfg["gantry_min_pct"])
        self.gantry_max = float(control_cfg["gantry_max_pct"])
        self.pedestal_step = float(control_cfg["pedestal_step_pct"])
        self.pedestal_min = float(control_cfg["pedestal_min_pct"])
        self.pedestal_max = float(control_cfg["pedestal_max_pct"])

        # ZMQ state subscription
        self.context = zmq.Context()
        self.sub_socket = self.context.socket(zmq.SUB)
        self.sub_socket.connect("tcp://127.0.0.1:5556")
        self.sub_socket.setsockopt_string(zmq.SUBSCRIBE, "")

        self.mode = "ROVER"
        self.is_armed = True
        self.was_active = False
        self.last_lock_time = 0.0

        self.x_offset = 0.0
        self.y_offset = 0.0

        self.gantry_target = (self.gantry_min + self.gantry_max) / 2.0
        self.pedestal_target = (self.pedestal_min + self.pedestal_max) / 2.0
        self.last_aux_action_time = 0.0

        self.current_x = 0.0
        self.current_y = 0.0
        self.btn_r = False
        self.btn_zr = False
        self.prev_btn_r = False
        self.prev_btn_zr = False
        self.last_pedestal_step_time = 0.0
        self.pedestal_cooldown = 0.4
        self.running = False
        self.last_drive_send = 0.0
        self.neutral_sent = False
        self.b_press_time = 0.0

        # Thread pool for non-blocking HTTP requests
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="joycon_post")
        self.prev_buttons: dict[str, bool] = {}

    def _post(self, endpoint: str, data: dict):
        def _send():
            try:
                payload = json.dumps(data).encode("utf-8")
                req = urllib.request.Request(
                    f"{API_BASE}{endpoint}",
                    data=payload,
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=0.5):
                    pass
            except Exception as e:
                logger.debug("POST %s failed: %s", endpoint, e)
        if hasattr(self, "executor") and self.executor:
            self.executor.submit(_send)

    def play_chime(self, event_name: str):
        chimes = self.config["chimes"]
        mapped = chimes[event_name]
        self._post("/play_sound", {"event": mapped})

    def request_lock(self, now: float):
        self.last_lock_time = now
        self._post("/apps/lock", {"app_name": APP_NAME, "priority": 10})
        self.was_active = True

    def release_lock(self):
        self._post("/apps/release", {"app_name": APP_NAME, "priority": 0})
        self.was_active = False

    def on_mode_switch(self):
        if self.mode == "ROVER":
            self.mode = "AUX"
            self.is_armed = False
            logger.info("⚙️ [MODE SWITCH] AUX Mode (Pedestal / Gantry). Drivetrain disarmed.")
            self._post("/motor/drive", {"app_name": APP_NAME, "x": 0.0, "y": 0.0})
            self.play_chime("mode_switch_aux")
        else:
            self.mode = "ROVER"
            self.is_armed = True
            logger.info("🏎️ [MODE SWITCH] ROVER Mode (Drivetrain armed).")
            self.play_chime("mode_switch_rover")

    def on_speed_step(self, delta: int):
        logger.info("🚀 [SPEED STEP %d%%]", delta)
        self._post("/motor/speed", {"app_name": APP_NAME, "delta": delta})
        self.play_chime("speed_up" if delta > 0 else "speed_down")

    def on_recalibrate(self):
        self.x_offset = self.current_x
        self.y_offset = self.current_y
        logger.info("🎯 Stick recalibrated to center (X: %.3f, Y: %.3f)", self.x_offset, self.y_offset)

    def process_drive_logic(self):
        now = time.time()
        x_norm = self.current_x - self.x_offset
        # Stick Y is intentionally disabled across all modes due to Joy-Con vertical drift
        y_norm = 0.0

        if abs(x_norm) < self.deadzone:
            x_norm = 0.0

        if self.mode == "ROVER":
            # Explicit Architecture:
            # - R Button = Forward throttle (+1.0)
            # - ZR Button = Reverse throttle (-1.0)
            # - Stick X = Steering
            if self.btn_r and not self.btn_zr:
                throttle = 1.0
            elif self.btn_zr and not self.btn_r:
                throttle = -1.0
            else:
                throttle = 0.0

            steering = x_norm
            is_active = (throttle != 0.0 or steering != 0.0)

            if is_active:
                self.neutral_sent = False
                if (now - self.last_drive_send) >= 0.05:
                    self.last_drive_send = now
                    self._post("/motor/drive", {"app_name": APP_NAME, "x": steering, "y": throttle})
            else:
                if not self.neutral_sent:
                    self._post("/motor/drive", {"app_name": APP_NAME, "x": 0.0, "y": 0.0})
                    self.neutral_sent = True
                    self.last_drive_send = now
        else:
            # AUX Mode:
            # - Stick X = Gantry (servo 8) travel left/right
            # - R Button Click = Pedestal (servo 7) step clockwise / right
            # - ZR Button Click = Pedestal (servo 7) step counter-clockwise / left
            if (now - self.last_aux_action_time) > 0.08:
                if x_norm != 0.0:
                    self.gantry_target = max(self.gantry_min, min(self.gantry_max, self.gantry_target + (x_norm * self.gantry_step)))
                    self._post("/motor/servo", {"app_name": APP_NAME, "servo_id": 8, "target": round(self.gantry_target, 1)})
                    self.last_aux_action_time = now

            r_click = self.btn_r and not self.prev_btn_r
            zr_click = self.btn_zr and not self.prev_btn_zr

            if r_click and not self.btn_zr:
                if (now - self.last_pedestal_step_time) >= self.pedestal_cooldown:
                    self.last_pedestal_step_time = now
                    self._post("/pedestal_step", {"app_name": APP_NAME, "direction": "right"})
            elif zr_click and not self.btn_r:
                if (now - self.last_pedestal_step_time) >= self.pedestal_cooldown:
                    self.last_pedestal_step_time = now
                    self._post("/pedestal_step", {"app_name": APP_NAME, "direction": "left"})

    def process_report(self, report: dict):
        now = time.time()
        if "stick" in report:
            stick = report["stick"]
            self.current_x = stick["norm_x"] if "norm_x" in stick else 0.0
            self.current_y = stick["norm_y"] if "norm_y" in stick else 0.0

        if "buttons" in report:
            btn = report["buttons"]
            self.btn_r = bool(btn["r"] if "r" in btn else (btn["R"] if "R" in btn else False))
            self.btn_zr = bool(btn["zr"] if "zr" in btn else (btn["ZR"] if "ZR" in btn else False))

            # Detect B release for B Click mode switch
            b_pressed = bool(btn["b"] if "b" in btn else (btn["B"] if "B" in btn else False))
            was_b_pressed = bool(self.prev_buttons["b"] if "b" in self.prev_buttons else (self.prev_buttons["B"] if "B" in self.prev_buttons else False))
            if b_pressed and not was_b_pressed:
                self.b_press_time = now
            elif not b_pressed and was_b_pressed:
                press_duration = now - getattr(self, "b_press_time", now)
                if press_duration < 1.0:
                    self.on_mode_switch()

            # Rising edge for other app buttons
            for name, pressed in btn.items():
                was_pressed = self.prev_buttons[name] if name in self.prev_buttons else False
                if pressed and not was_pressed:
                    if name in ("sr", "SR", "r_sr"):
                        self.on_speed_step(self.speed_step_pct)
                    elif name in ("sl", "SL", "r_sl"):
                        self.on_speed_step(-self.speed_step_pct)
                    elif name in ("minus", "MINUS", "plus", "PLUS"):
                        self.on_recalibrate()
                self.prev_buttons[name] = pressed

        self.process_drive_logic()
        self.prev_btn_r = self.btn_r
        self.prev_btn_zr = self.btn_zr

    def shutdown(self):
        self.running = False
        logger.info("TeleopApp shutting down. Safe stop motors & release lock.")
        try:
            # Immediate synchronous safe stop
            payload = json.dumps({"app_name": APP_NAME, "x": 0.0, "y": 0.0}).encode("utf-8")
            req = urllib.request.Request(f"{API_BASE}/motor/drive", data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=0.5):
                pass
            payload = json.dumps({"app_name": APP_NAME, "priority": 0}).encode("utf-8")
            req = urllib.request.Request(f"{API_BASE}/apps/release", data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=0.5):
                pass
        except Exception as e:
            logger.debug("Shutdown safe stop error: %s", e)
        finally:
            if hasattr(self, "executor") and self.executor:
                self.executor.shutdown(wait=False)
            self.sub_socket.close()
            self.context.term()

    def run(self):
        self.running = True
        logger.info("JoyCon App started in ROVER mode, listening to ZMQ...")
        self.request_lock(time.time())
        last_lock_refresh = time.time()

        while self.running:
            now = time.time()
            if now - last_lock_refresh >= 1.0:
                self.request_lock(now)
                last_lock_refresh = now

            try:
                msg = self.sub_socket.recv_json(flags=zmq.NOBLOCK)
                if "endpoint" in msg and msg["endpoint"] == "/joycon/state":
                    self.process_report(msg["payload"] if "payload" in msg else {})
            except zmq.Again:
                time.sleep(0.01)
            except Exception as e:
                if self.running:
                    logger.error("ZMQ receive error: %s", e)
                    time.sleep(0.1)

if __name__ == "__main__":
    app = TeleopApp()

    def sigint_handler(sig, frame):
        logger.info("Caught SIGINT / universal interrupt. Graceful exit.")
        app.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, sigint_handler)
    signal.signal(signal.SIGTERM, sigint_handler)

    try:
        app.run()
    except KeyboardInterrupt:
        app.shutdown()
