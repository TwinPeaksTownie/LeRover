import json
import logging
import os
import threading
import time
from typing import Optional, Dict, Any

# Ensure isolated lerobot usage, stub if not installed
try:
    from lerobot.motors import Motor, MotorCalibration, MotorNormMode
    from lerobot.motors.feetech import FeetechMotorsBus
    LEROBOT_AVAILABLE = True
except ImportError:
    Motor = Any
    MotorCalibration = Any
    MotorNormMode = Any
    FeetechMotorsBus = Any
    LEROBOT_AVAILABLE = False

logger = logging.getLogger("servo")

class ServoBackend:
    """Standalone, isolated controller for Waveshare/Feetech Servos on a separate hardware bus."""

    def __init__(self, config_dir: str = "config"):
        self.config_dir = config_dir
        self.net_cfg_path = os.path.join(self.config_dir, "network_config.json")
        self.follower_cfg_path = os.path.join(self.config_dir, "follower.json")
        
        self.net_config = self._load_json(self.net_cfg_path)
        self.follower_config = self._load_json(self.follower_cfg_path)
        
        # Dual-bus boundary: Servo bus is totally separate from drivetrain bus
        self.serial_port = self.net_config["hardware"]["serial_port"]
        
        self._lock = threading.RLock()
        self.bus: Optional[FeetechMotorsBus] = None
        self.hardware_active: bool = False
        self._shutdown_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        
        # Unify telemetry state for all servos (1-6 for arm, 7-8 for aux)
        self.servos: Dict[int, Dict[str, Any]] = {
            i: {
                "id": i,
                "normalized": None,
                "raw": None,
                "torque": False,
                "connected": False
            } for i in range(1, 9)
        }

    def _load_json(self, path: str) -> dict:
        if not os.path.exists(path):
            return {}
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def start(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        self._shutdown_event.clear()
        
        # Non-blocking connection attempt
        self._worker_thread = threading.Thread(target=self._connection_and_telemetry_loop, daemon=True, name="ServoLoop")
        self._worker_thread.start()
        logger.info("Started Servo hardware loop on %s", self.serial_port)

    def stop(self) -> None:
        self._shutdown_event.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=2.0)
            
        if self.bus:
            try:
                self.bus.disable_torque()
            except Exception as e:
                logger.debug("Disable torque error on stop: %s", e)
            try:
                self.bus.disconnect()
            except Exception as e:
                logger.debug("Disconnect error on stop: %s", e)

    def _make_bus(self) -> FeetechMotorsBus:
        # Re-build calibration object from follower config
        calib_dict = {}
        for motor_id_str, vals in self.follower_config.items():
            if not isinstance(vals, dict) or "id" not in vals:
                continue
            calib_dict[motor_id_str] = MotorCalibration(**vals)

        norm_mode_body = MotorNormMode.RANGE_0_100
        return FeetechMotorsBus(
            port=self.serial_port,
            motors={
                "shoulder_pan": Motor(1, "sts3215", norm_mode_body),
                "shoulder_lift": Motor(2, "sts3215", norm_mode_body),
                "elbow_flex": Motor(3, "sts3215", norm_mode_body),
                "wrist_flex": Motor(4, "sts3215", norm_mode_body),
                "wrist_roll": Motor(5, "sts3215", norm_mode_body),
                "gripper": Motor(6, "sts3215", MotorNormMode.RANGE_0_100),
                "aux_7": Motor(7, "sts3215", MotorNormMode.RANGE_0_100),
                "gantry_8": Motor(8, "sts3215", MotorNormMode.RANGE_0_100),
            },
            calibration=calib_dict,
        )

    def _connection_and_telemetry_loop(self) -> None:
        if not LEROBOT_AVAILABLE:
            logger.warning("lerobot not installed, mocking servo backend.")
            return

        while not self._shutdown_event.is_set():
            if not self.hardware_active:
                try:
                    self.bus = self._make_bus()
                    self.bus.connect()
                    self.hardware_active = True
                    logger.info("Servo bus connected on %s", self.serial_port)
                except Exception as e:
                    logger.warning("Failed to connect servo bus: %s", e)
                    time.sleep(2.0)
                    continue

            # 3Hz Telemetry Poller
            try:
                norm_dict = self.bus.sync_read("Present_Position")
                raw_dict = self.bus.sync_read("Present_Position", normalize=False)
                
                motor_ids = {
                    "shoulder_pan": 1, "shoulder_lift": 2, "elbow_flex": 3,
                    "wrist_flex": 4, "wrist_roll": 5, "gripper": 6,
                    "aux_7": 7, "gantry_8": 8
                }
                
                with self._lock:
                    if norm_dict:
                        for k, v in norm_dict.items():
                            k_str = str(k)
                            if k_str in motor_ids:
                                sid = motor_ids[k_str]
                                self.servos[sid]["normalized"] = round(float(v), 2)
                                self.servos[sid]["connected"] = True
                    if raw_dict:
                        for k, v in raw_dict.items():
                            k_str = str(k)
                            if k_str in motor_ids:
                                sid = motor_ids[k_str]
                                self.servos[sid]["raw"] = int(v)
            except Exception as e:
                logger.debug("Servo telemetry read error: %s", e)
                # Disconnect and retry next loop on serial loss
                self.hardware_active = False

            time.sleep(0.33)

    def get_telemetry(self) -> dict:
        with self._lock:
            return {
                "active": self.hardware_active,
                "servos": dict(self.servos)
            }

    def set_target(self, sid: int, norm_target: float) -> bool:
        """Sets a normalized target for a specific servo."""
        if not self.hardware_active or not self.bus:
            return False
        
        motor_names = {
            1: "shoulder_pan", 2: "shoulder_lift", 3: "elbow_flex",
            4: "wrist_flex", 5: "wrist_roll", 6: "gripper",
            7: "aux_7", 8: "gantry_8"
        }
        if sid not in motor_names:
            return False
        name = motor_names[sid]
            
        try:
            with self._lock:
                self.bus.write("Goal_Position", name, norm_target, num_retry=1)
                self.servos[sid]["torque"] = True
            return True
        except Exception as e:
            logger.warning("Error setting servo %d target: %s", sid, e)
            return False

    def set_torque(self, sid: int, enable: bool) -> bool:
        if not self.hardware_active or not self.bus:
            return False
            
        motor_names = {
            1: "shoulder_pan", 2: "shoulder_lift", 3: "elbow_flex",
            4: "wrist_flex", 5: "wrist_roll", 6: "gripper",
            7: "aux_7", 8: "gantry_8"
        }
        if sid not in motor_names:
            return False
        name = motor_names[sid]

        try:
            with self._lock:
                self.bus.write("Torque_Enable", name, 1 if enable else 0, num_retry=1)
                self.servos[sid]["torque"] = enable
            return True
        except Exception as e:
            logger.warning("Error setting servo %d torque: %s", sid, e)
            return False
