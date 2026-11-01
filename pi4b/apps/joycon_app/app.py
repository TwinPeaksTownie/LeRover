#!/usr/bin/env python3
import concurrent.futures
import json
import logging
import os
import signal
import sys
import threading
import time
import urllib.request
from typing import Optional
import zmq

logger = logging.getLogger("joycon.app")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(APP_DIR)))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
NETWORK_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "network_config.json")
FOLLOWER_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "follower.json")


class TeleopApp:
    def __init__(
        self,
        config_path: str = CONFIG_PATH,
        net_config_path: str = NETWORK_CONFIG_PATH,
        follower_config_path: str = FOLLOWER_CONFIG_PATH,
    ):
        if not os.path.exists(config_path):
            raise FileNotFoundError(f"Missing required Joy-Con app config: {config_path}")
        if not os.path.exists(net_config_path):
            raise FileNotFoundError(f"Missing required network config: {net_config_path}")
        if not os.path.exists(follower_config_path):
            raise FileNotFoundError(f"Missing required follower config: {follower_config_path}")

        with open(config_path, "r", encoding="utf-8") as f:
            self.config = json.load(f)
        with open(net_config_path, "r", encoding="utf-8") as f:
            self.net_config = json.load(f)
        with open(follower_config_path, "r", encoding="utf-8") as f:
            self.follower_config = json.load(f)

        self.app_name = str(self.config["name"])
        self.startup_pose = str(self.config["startup_pose"])
        hw_cfg = self.config["hardware"]
        control_cfg = self.config["control"]
        gesture_cfg = self.config["gestures"]
        motion_defs = self.follower_config["motion_defaults"]

        self.packet_timeout_sec = float(hw_cfg["packet_timeout_sec"])
        self.deadzone = float(control_cfg["deadzone"])
        self.speed_step_pct = int(control_cfg["speed_step_pct"])
        self.speed_step_cooldown_sec = float(control_cfg["speed_step_cooldown_sec"])
        self.drive_send_interval_sec = float(control_cfg["drive_send_interval_sec"])
        self.aux_lock_duration_sec = float(control_cfg["aux_lock_duration_sec"])
        self.pedestal_cooldown_sec = float(control_cfg["pedestal_cooldown_sec"])
        self.posture_order = [str(p) for p in control_cfg["posture_order"]]
        self.posture_cooldown_sec = float(control_cfg["posture_cooldown_sec"])
        self.transition_duration_sec = float(motion_defs["transition_duration_sec"])
        self.poses = self.follower_config["poses"]
        for pose_name in self.posture_order:
            _ = self.poses[pose_name]
        self.posture_index = self.posture_order.index(self.startup_pose)
        self.lock_refresh_sec = float(control_cfg["lock_refresh_sec"])
        self.lock_priority = int(control_cfg["lock_priority"])
        self.http_timeout_sec = float(control_cfg["http_timeout_sec"])
        self.idle_sleep_sec = float(control_cfg["idle_sleep_sec"])
        self.error_sleep_sec = float(control_cfg["error_sleep_sec"])
        self.x_click_max_sec = float(gesture_cfg["x_click_max_sec"])

        backend_ep = self.net_config["endpoints"]["master_backend"]
        self.api_base = f"http://{backend_ep['host']}:{backend_ep['port']}/api"
        zmq_port = int(self.net_config["ports"]["teleop_zmq_heartbeat"])

        # ZMQ state subscription
        self.context = zmq.Context()
        self.sub_socket = self.context.socket(zmq.SUB)
        self.sub_socket.connect(f"tcp://{backend_ep['host']}:{zmq_port}")
        self.sub_socket.setsockopt_string(zmq.SUBSCRIBE, "")

        self.mode = "ROVER"
        self.is_armed = True
        self.joycon_connected = False
        self.last_packet_time = 0.0
        self.was_active = False
        self.last_lock_time = 0.0

        self.last_aux_action_time = 0.0
        self.last_pedestal_step_time = 0.0
        self.last_speed_step_time = 0.0
        self.last_posture_step_time = 0.0

        self.current_x = 0.0
        self.current_y = 0.0
        self.btn_r = False
        self.btn_zr = False
        self.btn_b = False
        self.btn_stick_click = False
        self.posture_latched = False
        self.prev_btn_r = False
        self.prev_btn_zr = False
        self.prev_btn_b = False
        self.running = False
        self.last_drive_send = 0.0
        self.neutral_sent = False
        self.x_press_time = 0.0

        # Single-worker FIFO thread pool with latest-command mailbox for /motor/drive
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="joycon_post")
        self._drive_mailbox_lock = threading.Lock()
        self._pending_drive_payload: Optional[dict] = None
        self._drive_flush_scheduled: bool = False
        self.prev_buttons: dict[str, bool] = {
            "x": False,
            "sr": False,
            "sl": False,
            "recal": False,
        }

    def _post_sync(self, endpoint: str, data: dict) -> bool:
        try:
            payload = json.dumps(data).encode("utf-8")
            req = urllib.request.Request(
                f"{self.api_base}{endpoint}",
                data=payload,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=self.http_timeout_sec):
                return True
        except Exception as e:
            logger.debug("POST %s failed: %s", endpoint, e)
            return False

    def _flush_drive_mailbox(self) -> None:
        while True:
            with self._drive_mailbox_lock:
                payload = self._pending_drive_payload
                self._pending_drive_payload = None
                if payload is None:
                    self._drive_flush_scheduled = False
                    return
            self._post_sync("/motor/drive", payload)

    def _post(self, endpoint: str, data: dict) -> None:
        if self.executor is None:
            return
        if endpoint == "/motor/drive":
            with self._drive_mailbox_lock:
                self._pending_drive_payload = dict(data)
                if not self._drive_flush_scheduled:
                    self._drive_flush_scheduled = True
                    self.executor.submit(self._flush_drive_mailbox)
        else:
            self.executor.submit(self._post_sync, endpoint, data)

    def play_chime(self, event_name: str) -> None:
        chimes = self.config["chimes"]
        mapped = chimes[event_name]
        self._post("/play_sound", {"event": mapped})

    def request_lock(self, now: float) -> None:
        self.last_lock_time = now
        self._post("/apps/lock", {"app_name": self.app_name, "priority": self.lock_priority})
        self.was_active = True

    def release_lock(self) -> None:
        self._post("/apps/release", {"app_name": self.app_name, "priority": 0})
        self.was_active = False

    def on_mode_switch(self) -> None:
        if self.mode == "ROVER":
            self.mode = "AUX"
            self.is_armed = False
            self.neutral_sent = True
            logger.info("⚙️ [MODE SWITCH] AUX Mode (Pedestal / Gantry). Drivetrain disarmed.")
            self._post("/motor/drive", {"app_name": self.app_name, "x": 0.0, "y": 0.0, "brake": False, "armed": False})
            self.play_chime("mode_switch_aux")
        else:
            self.mode = "ROVER"
            self.is_armed = True
            self.neutral_sent = False
            logger.info("🏎️ [MODE SWITCH] ROVER Mode (Drivetrain armed).")
            self._post("/motor/drive", {"app_name": self.app_name, "x": 0.0, "y": 0.0, "brake": False, "armed": True})
            self.play_chime("mode_switch_rover")

    def on_speed_step(self, delta: int) -> None:
        now = time.monotonic()
        if (now - self.last_speed_step_time) < self.speed_step_cooldown_sec:
            return
        self.last_speed_step_time = now
        logger.info("🚀 [SPEED STEP %d%%]", delta)
        self._post("/motor/speed", {"app_name": self.app_name, "delta": delta})
        self.play_chime("speed_up" if delta > 0 else "speed_down")

    def on_recalibrate(self) -> None:
        # Stick auto-zero is handled directly in joycon_driver.py on Plus/Minus press;
        # reset local stick state and zero drivetrain while the driver collects new samples.
        self.current_x = 0.0
        self.current_y = 0.0
        self._post("/motor/drive", {"app_name": self.app_name, "x": 0.0, "y": 0.0, "brake": False, "armed": self.is_armed})
        logger.info("🎯 Stick recalibration requested; zeroing local state.")

    def process_drive_logic(self) -> None:
        now = time.monotonic()
        x_norm = self.current_x if abs(self.current_x) >= self.deadzone else 0.0
        y_norm = self.current_y if abs(self.current_y) >= self.deadzone else 0.0

        if self.mode == "ROVER":
            # Explicit Architecture:
            # - ZR Button = Forward throttle (+1.0)
            # - R Button = Reverse throttle (-1.0)
            # - B Button (Hold) = Active Brake (0.25s fast ramp to 1500 us)
            # - Stick X = Steering
            # - Stick Click + Stick Y (while Stick X is neutral) = Step Arm Posture (tuck <-> sit <-> stand)
            if not self.btn_stick_click or y_norm == 0.0:
                self.posture_latched = False
            elif x_norm == 0.0 and not self.posture_latched:
                self.posture_latched = True
                if (now - self.last_posture_step_time) >= self.posture_cooldown_sec:
                    delta = 1 if y_norm > 0.0 else -1
                    next_idx = self.posture_index + delta
                    if 0 <= next_idx < len(self.posture_order):
                        self.posture_index = next_idx
                        self.last_posture_step_time = now
                        pose_name = self.posture_order[self.posture_index]
                        pose = self.poses[pose_name]
                        arm_targets = {str(sid): float(pose[str(sid)]) for sid in range(1, 7)}
                        logger.info("🦾 [POSTURE STEP] %s", pose_name)
                        self._post(
                            "/motor/multi_servo",
                            {
                                "app_name": self.app_name,
                                "targets": arm_targets,
                                "duration": self.transition_duration_sec,
                            },
                        )
                        self.play_chime("posture_step")
                    else:
                        self.last_posture_step_time = now
                        self.play_chime("posture_limit")

            brake = self.btn_b
            if brake:
                throttle = 0.0
            elif self.btn_zr and not self.btn_r:
                throttle = 1.0
            elif self.btn_r and not self.btn_zr:
                throttle = -1.0
            else:
                throttle = 0.0

            steering = x_norm
            is_active = (throttle != 0.0 or steering != 0.0 or brake)
            state_changed = (
                (self.btn_r != self.prev_btn_r)
                or (self.btn_zr != self.prev_btn_zr)
                or (self.btn_b != self.prev_btn_b)
            )

            if is_active:
                self.neutral_sent = False
                if state_changed or (now - self.last_drive_send) >= self.drive_send_interval_sec:
                    self.last_drive_send = now
                    self._post(
                        "/motor/drive",
                        {"app_name": self.app_name, "x": steering, "y": throttle, "brake": brake, "armed": True},
                    )
            else:
                if not self.neutral_sent:
                    self._post(
                        "/motor/drive",
                        {"app_name": self.app_name, "x": 0.0, "y": 0.0, "brake": False, "armed": True},
                    )
                    self.neutral_sent = True
                    self.last_drive_send = now
        else:
            # AUX Mode:
            # - Stick X = Gantry (servo 8) bounded step left/right within JSON limits
            # - R Button Click = Pedestal (servo 7) step clockwise / right
            # - ZR Button Click = Pedestal (servo 7) step counter-clockwise / left
            if x_norm != 0.0:
                if (now - self.last_aux_action_time) >= self.aux_lock_duration_sec:
                    direction = "right" if x_norm > 0.0 else "left"
                    self._post("/gantry_step", {"app_name": self.app_name, "direction": direction})
                    self.last_aux_action_time = now

            r_click = self.btn_r and not self.prev_btn_r
            zr_click = self.btn_zr and not self.prev_btn_zr

            if r_click and not self.btn_zr:
                if (now - self.last_pedestal_step_time) >= self.pedestal_cooldown_sec:
                    self.last_pedestal_step_time = now
                    self._post("/pedestal_step", {"app_name": self.app_name, "direction": "right"})
            elif zr_click and not self.btn_r:
                if (now - self.last_pedestal_step_time) >= self.pedestal_cooldown_sec:
                    self.last_pedestal_step_time = now
                    self._post("/pedestal_step", {"app_name": self.app_name, "direction": "left"})

    def handle_disconnect(self) -> None:
        self.joycon_connected = False
        self.current_x = 0.0
        self.current_y = 0.0
        self.btn_r = False
        self.btn_zr = False
        self.btn_b = False
        self.btn_stick_click = False
        self.posture_latched = False
        self.prev_btn_r = False
        self.prev_btn_zr = False
        self.prev_btn_b = False
        self.neutral_sent = False
        logger.warning("Joy-Con disconnected or timed out; disarming drivetrain to 0 duty cycle.")
        self._post("/motor/drive", {"app_name": self.app_name, "x": 0.0, "y": 0.0, "brake": False, "armed": False})

    def process_report(self, report: dict) -> None:
        now = time.monotonic()
        self.last_packet_time = now
        self.joycon_connected = True
        stick = report["stick"]
        self.current_x = float(stick["norm_x"])
        self.current_y = float(stick["norm_y"])

        btn = report["buttons"]
        self.btn_r = bool(btn["r"])
        self.btn_zr = bool(btn["zr"])
        self.btn_b = bool(btn["b"])
        self.btn_stick_click = bool(btn["stick_click"])

        # Detect X release for X Click mode switch
        x_pressed = bool(btn["x"])
        was_x_pressed = self.prev_buttons["x"]
        if x_pressed and not was_x_pressed:
            self.x_press_time = now
        elif not x_pressed and was_x_pressed:
            press_duration = now - self.x_press_time
            if press_duration < self.x_click_max_sec:
                self.on_mode_switch()

        # Rising edge for canonical app buttons
        sr_pressed = bool(btn["sr"])
        sl_pressed = bool(btn["sl"])
        recal_pressed = bool(btn["minus"] or btn["plus"])

        if sr_pressed and not self.prev_buttons["sr"]:
            self.on_speed_step(self.speed_step_pct)
        if sl_pressed and not self.prev_buttons["sl"]:
            self.on_speed_step(-self.speed_step_pct)
        if recal_pressed and not self.prev_buttons["recal"]:
            self.on_recalibrate()

        self.prev_buttons["x"] = x_pressed
        self.prev_buttons["sr"] = sr_pressed
        self.prev_buttons["sl"] = sl_pressed
        self.prev_buttons["recal"] = recal_pressed

        self.process_drive_logic()
        self.prev_btn_r = self.btn_r
        self.prev_btn_zr = self.btn_zr
        self.prev_btn_b = self.btn_b

    def shutdown(self) -> None:
        self.running = False
        logger.info("TeleopApp shutting down. Safe stop motors & release lock.")
        try:
            self._post_sync("/motor/drive", {"app_name": self.app_name, "x": 0.0, "y": 0.0, "brake": False, "armed": False})
            self._post_sync("/apps/release", {"app_name": self.app_name, "priority": 0})
        except Exception as e:
            logger.debug("Shutdown safe stop error: %s", e)
        finally:
            if self.executor is not None:
                self.executor.shutdown(wait=False)
                self.executor = None
            self.sub_socket.close()
            self.context.term()

    def run(self) -> None:
        self.running = True
        logger.info("JoyCon App started in ROVER mode (disarmed until Joy-Con packet arrives), listening to ZMQ...")
        self.request_lock(time.monotonic())
        self._post("/motor/drive", {"app_name": self.app_name, "x": 0.0, "y": 0.0, "brake": False, "armed": False})
        last_lock_refresh = time.monotonic()

        while self.running:
            now = time.monotonic()
            if now - last_lock_refresh >= self.lock_refresh_sec:
                self.request_lock(now)
                last_lock_refresh = now

            try:
                msg = self.sub_socket.recv_json(flags=zmq.NOBLOCK)
                endpoint = msg["endpoint"]
                if endpoint == "/joycon/state":
                    self.process_report(msg["payload"])
                elif endpoint == "/joycon/heartbeat":
                    status = msg["payload"]["status"]
                    if status == "disconnected":
                        self.handle_disconnect()
                    elif self.joycon_connected:
                        self.last_packet_time = now
            except zmq.Again:
                if self.joycon_connected and (now - self.last_packet_time) > self.packet_timeout_sec:
                    self.handle_disconnect()
                elif self.joycon_connected and self.mode == "ROVER":
                    self.process_drive_logic()
                time.sleep(self.idle_sleep_sec)
            except Exception as e:
                if self.running:
                    logger.error("ZMQ receive error: %s", e)
                    time.sleep(self.error_sleep_sec)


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
