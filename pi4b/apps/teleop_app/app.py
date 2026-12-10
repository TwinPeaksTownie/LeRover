#!/usr/bin/env python3
"""apps/teleop_app/app.py - Managed ZMQ Teleoperation Application.
Implements managed BaseApp interface for socket handling and high-frequency arm control.
Loads self-contained configuration from apps/teleop_app/config.json.
"""

import json
import logging
import math
import os
import signal
import sys
import threading
import time
from typing import Dict, Optional, Tuple
import httpx
import zmq

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("teleop_app")

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(APP_DIR, "..", "..", ".."))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
FOLLOWER_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "follower.json")

ARM_MOTOR_KEYS = (
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
)


def load_teleop_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        raise FileNotFoundError(f"Missing required Teleop config file: {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    _ = cfg["name"]
    _ = cfg["teleop"]["port_zmq_cmd"]
    _ = cfg["teleop"]["port_zmq_obs"]
    _ = cfg["teleop"]["watchdog_timeout_ms"]
    _ = cfg["teleop"]["max_loop_freq_hz"]
    _ = cfg["teleop"]["gripper_bounds"]
    _ = cfg["teleop"]["arm_bounds"]
    _ = cfg["teleop"]["servo_speed"]
    _ = cfg["teleop"]["servo_acc"]
    _ = cfg["daemon"]["api_base"]
    _ = cfg["daemon"]["http_timeout_sec"]
    _ = cfg["interlock"]["lock_priority"]
    _ = cfg["interlock"]["lock_http_timeout_sec"]
    _ = cfg["interlock"]["lock_refresh_interval_sec"]
    return cfg


def load_arm_motor_map() -> Dict[str, int]:
    if not os.path.exists(FOLLOWER_CONFIG_PATH):
        raise FileNotFoundError(f"Missing required follower config file: {FOLLOWER_CONFIG_PATH}")
    with open(FOLLOWER_CONFIG_PATH, "r", encoding="utf-8") as f:
        follower_cfg = json.load(f)
    return {motor: int(follower_cfg[motor]["id"]) for motor in ARM_MOTOR_KEYS}


_CONFIG = load_teleop_config()

def get_motor_norm_bounds(motor: str, cfg: dict = _CONFIG) -> Tuple[float, float]:
    """Returns normalized percentage bounds for SO-101 joints based on LeRobot norm mode."""
    if motor == "gripper":
        return tuple(cfg["teleop"]["gripper_bounds"])
    return tuple(cfg["teleop"]["arm_bounds"])

def validate_and_clamp_teleop_frame(action: dict, calibration: dict, cfg: dict = _CONFIG) -> Optional[dict]:
    """Strictly validates incoming ZMQ teleop frame against network contracts and local calibration bounds."""
    if not isinstance(action, dict) or not action:
        logging.warning("Teleop frame dropped: Invalid or empty JSON payload.")
        return None

    clamped_frame = {}
    for motor, raw_val in action.items():
        if motor not in calibration:
            logging.warning("Teleop frame dropped: Unrecognized or uncalibrated motor key '%s'", motor)
            return None

        try:
            val = float(raw_val)
        except (ValueError, TypeError):
            logging.warning("Teleop frame dropped: Non-numeric value for motor '%s': %s", motor, raw_val)
            return None

        if not math.isfinite(val):
            logging.warning("Teleop frame dropped: Non-finite float value for motor '%s': %s", motor, val)
            return None

        min_bound, max_bound = get_motor_norm_bounds(motor, cfg)
        clamped_frame[motor] = max(min_bound, min(max_bound, val))

    return clamped_frame


class TeleopSubprocessApp:
    """Daemon-managed ZMQ teleoperation subprocess."""

    def __init__(self, config: dict, motor_id_map: Dict[str, int]) -> None:
        self.config = config
        self.app_name = str(config["name"])
        self.motor_id_map = motor_id_map
        self.api_base = str(config["daemon"]["api_base"]).rstrip("/")
        self.http_timeout = float(config["daemon"]["http_timeout_sec"])
        self.lock_priority = int(config["interlock"]["lock_priority"])
        self.lock_timeout = float(config["interlock"]["lock_http_timeout_sec"])
        self.lock_refresh_sec = float(config["interlock"]["lock_refresh_interval_sec"])

        teleop_cfg = config["teleop"]
        self.port_cmd = int(teleop_cfg["port_zmq_cmd"])
        self.port_obs = int(teleop_cfg["port_zmq_obs"])
        self.watchdog_timeout_sec = float(teleop_cfg["watchdog_timeout_ms"]) / 1000.0
        self.loop_period = 1.0 / float(teleop_cfg["max_loop_freq_hz"])
        self.servo_speed = int(teleop_cfg["servo_speed"])
        self.servo_acc = int(teleop_cfg["servo_acc"])

        self.stop_event = threading.Event()
        self.last_arm_positions: Dict[str, float] = {}

    def _acquire_lock(self, client: httpx.Client) -> bool:
        try:
            resp = client.post(
                f"{self.api_base}/apps/lock",
                json={"app_name": self.app_name, "priority": self.lock_priority},
                timeout=self.lock_timeout,
            )
            return resp.status_code == 200 and bool(resp.json()["granted"])
        except Exception as exc:
            logger.error("Failed to acquire control lock: %s", exc)
            return False

    def _release_lock(self, client: httpx.Client) -> None:
        try:
            client.post(
                f"{self.api_base}/apps/release",
                json={"app_name": self.app_name, "priority": self.lock_priority},
                timeout=self.lock_timeout,
            )
        except Exception as exc:
            logger.debug("Release lock error during shutdown: %s", exc)

    def _lock_refresh_loop(self) -> None:
        with httpx.Client() as lock_client:
            while not self.stop_event.wait(self.lock_refresh_sec):
                self._acquire_lock(lock_client)

    def run(self) -> None:
        logger.info("Initializing ZMQ Teleop Subprocess...")
        ctx = zmq.Context()
        cmd_sock = ctx.socket(zmq.PULL)
        cmd_sock.setsockopt(zmq.CONFLATE, 1)
        cmd_sock.setsockopt(zmq.LINGER, 0)
        cmd_sock.bind(f"tcp://*:{self.port_cmd}")

        obs_sock = ctx.socket(zmq.PUSH)
        obs_sock.setsockopt(zmq.CONFLATE, 1)
        obs_sock.setsockopt(zmq.LINGER, 0)
        try:
            obs_sock.bind(f"tcp://*:{self.port_obs}")
            logger.info("ZMQ listening on ports %d/%d", self.port_cmd, self.port_obs)
        except zmq.error.ZMQError as exc:
            logger.warning("Observation port %d unavailable (%s); continuing with command port %d only.", self.port_obs, exc, self.port_cmd)
            obs_sock.close(linger=0)
            obs_sock = None

        http_client = httpx.Client()
        if not self._acquire_lock(http_client):
            logger.warning("Initial control lock not granted; retrying in background.")

        lock_thread = threading.Thread(target=self._lock_refresh_loop, daemon=True)
        lock_thread.start()

        last_cmd_time = time.monotonic()
        watchdog_active = False
        teleop_gate_unlocked = False

        try:
            while not self.stop_event.is_set():
                loop_start = time.monotonic()

                try:
                    msg = cmd_sock.recv_string(zmq.NOBLOCK)
                    action = json.loads(msg)
                    goal_pos = validate_and_clamp_teleop_frame(action, self.motor_id_map, self.config)
                    if goal_pos is not None:
                        id_targets = {str(self.motor_id_map[m]): val for m, val in goal_pos.items()}
                        resp = http_client.post(
                            f"{self.api_base}/motor/multi_servo",
                            json={
                                "app_name": self.app_name,
                                "targets": id_targets,
                                "speed": self.servo_speed,
                                "acc": self.servo_acc,
                            },
                            timeout=self.http_timeout,
                        )
                        if resp.status_code == 403:
                            self._acquire_lock(http_client)
                        elif resp.status_code != 200:
                            logger.warning("multi_servo HTTP %d: %s", resp.status_code, resp.text)
                        else:
                            self.last_arm_positions = goal_pos
                            last_cmd_time = time.monotonic()
                            teleop_gate_unlocked = True
                            if watchdog_active:
                                logger.info("Commands resumed.")
                            watchdog_active = False
                except zmq.Again:
                    pass
                except Exception as exc:
                    logger.error("Command handling failed: %s", exc)

                if teleop_gate_unlocked and (time.monotonic() - last_cmd_time > self.watchdog_timeout_sec) and not watchdog_active:
                    logger.warning("No commands for %.0fms, holding pose", self.watchdog_timeout_sec * 1000.0)
                    watchdog_active = True
                    teleop_gate_unlocked = False

                try:
                    if obs_sock is not None and self.last_arm_positions:
                        obs_sock.send_string(json.dumps(self.last_arm_positions), flags=zmq.NOBLOCK)
                except zmq.Again:
                    pass
                except Exception as exc:
                    logger.debug("Observation socket send error: %s", exc)

                elapsed = time.monotonic() - loop_start
                sleep_time = self.loop_period - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)
        finally:
            logger.info("Cleaning up ZMQ sockets and releasing lock...")
            self.stop_event.set()
            self._release_lock(http_client)
            http_client.close()
            cmd_sock.close(linger=0)
            if obs_sock is not None:
                obs_sock.close(linger=0)
            ctx.term()
            logger.info("ZMQ Teleop Subprocess stopped.")


def main() -> None:
    cfg = load_teleop_config()
    motor_id_map = load_arm_motor_map()
    app = TeleopSubprocessApp(cfg, motor_id_map)

    def _handle_signal(signum, _frame):
        logger.info("Received signal %s, shutting down teleop_app...", signum)
        app.stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    app.run()


if __name__ == "__main__":
    main()
