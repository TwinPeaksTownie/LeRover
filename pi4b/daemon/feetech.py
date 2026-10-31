import copy
import json
import logging
import os
import sys
import threading
import time
from typing import Optional, Dict, Any, List, Tuple

try:
    sys.path.append("/home/carson/.local/lib/python3.11/site-packages")
    from scservo_sdk import PortHandler, PacketHandler, GroupSyncWrite  # type: ignore
    SCSERVO_AVAILABLE = True
except ImportError:
    class PortHandler:  # type: ignore
        def __init__(self, *args, **kwargs): pass
        def openPort(self): return False
        def closePort(self): pass
        def setBaudRate(self, baud): return False

    class PacketHandler:  # type: ignore
        def __init__(self, *args, **kwargs): pass
        def write1ByteTxOnly(self, *args, **kwargs): return 0
        def writeTxOnly(self, *args, **kwargs): return 0
        def readTxRx(self, *args, **kwargs): return [], -1, 0

    class GroupSyncWrite:  # type: ignore
        def __init__(self, *args, **kwargs): pass
        def addParam(self, *args, **kwargs): pass
        def txPacket(self): return -1

    SCSERVO_AVAILABLE = False

logger = logging.getLogger("feetech")


class FeetechController:
    """
    Standalone hardware controller for the 8-bus Feetech STS3215 servos (Arm 1-6, Pedestal 7, Gantry 8).
    Owns low-level UART register packing, bus turnaround timing, dead-reckoning gantry tracking, and pedestal presets.
    """

    def __init__(self, config_dir: str = "config"):
        self.config_dir = config_dir
        self.follower_cfg_path = os.path.join(self.config_dir, "follower.json")
        self.net_cfg_path = os.path.join(self.config_dir, "network_config.json")

        self.follower_config = self._load_json(self.follower_cfg_path)
        self.net_config = self._load_json(self.net_cfg_path)

        # Dynamic motor ID to name mapping from follower.json
        self.motor_id_to_name: Dict[int, str] = {
            cfg["id"]: name
            for name, cfg in self.follower_config.items()
            if isinstance(cfg, dict) and "id" in cfg
        }
        motion_defs = self.follower_config["motion_defaults"]
        self.default_speed = int(motion_defs["default_speed"])
        self.default_acc = int(motion_defs["default_acceleration"])
        self.min_coordinated_speed = int(motion_defs["min_coordinated_speed"])
        self.max_coordinated_speed = int(motion_defs["max_coordinated_speed"])
        self.min_step_duration_sec = float(motion_defs["min_step_duration_sec"])
        self.max_step_duration_sec = float(motion_defs["max_step_duration_sec"])
        self.transition_pose_name = str(motion_defs["transition_pose"])
        self.transition_duration_sec = float(motion_defs["transition_duration_sec"])
        self.poses: Dict[str, Dict[int, float]] = {
            str(pose_key): {int(k): float(v) for k, v in pose_dict.items()}
            for pose_key, pose_dict in self.follower_config["poses"].items()
        }
        _ = self.poses[self.transition_pose_name]

        aux7_cfg = self.follower_config["aux_7"]
        self.pedestal_presets: List[float] = [float(p) for p in aux7_cfg["presets_pct"]]
        self.pedestal_tolerance_pct: float = float(aux7_cfg["limit_tolerance_pct"])
        self.pedestal_settling_tail_sec: float = float(aux7_cfg["settling_tail_sec"])

        gantry_cfg = self.follower_config["gantry_8"]
        self.gantry_step_ticks: int = int(gantry_cfg["step_ticks"])
        self.gantry_settling_tail_sec: float = float(gantry_cfg["settling_tail_sec"])
        self.gantry_target_deadband_ticks: int = int(gantry_cfg["target_deadband_ticks"])

        # Hardware serial port settings
        self.servo_serial_port = self.net_config["hardware"]["serial_port"]
        self.servo_baudrate = int(self.net_config["hardware"]["baudrate"])

        # Servo Bus State
        self.port_handler: Optional[PortHandler] = None
        self.packet_handler: Optional[PacketHandler] = None
        self.servo_hardware_active: bool = False
        self._torque_asserted: bool = False
        self._choreo_active: bool = False
        self._last_servo_cmd_time: float = 0.0
        self._motion_duration: float = self.min_step_duration_sec

        # Gantry State (Persistent Kinematic Dead-Reckoning for Mode 3 Motor 8)
        self.gantry_state_path = os.path.join(self.config_dir, "gantry_state.json")
        self._gantry_pos: int = self._load_gantry_state()
        self._gantry_motion_start_pos: int = self._gantry_pos
        self._gantry_motion_target_pos: int = self._gantry_pos
        self._gantry_motion_speed: int = int(self.follower_config["gantry_8"]["default_speed"])
        self._gantry_motion_start_time: float = 0.0

        # Pedestal State (Single-Step Lockout Tracking for Motor 7)
        self._pedestal_motion_start_pos: int = 0
        self._pedestal_motion_target_pos: int = 0
        self._pedestal_motion_speed: int = int(self.follower_config["aux_7"]["default_speed"])
        self._pedestal_motion_start_time: float = 0.0

        self.servos: Dict[int, Dict[str, Any]] = {
            i: {
                "id": i,
                "normalized": None,
                "raw": self._gantry_pos if i == 8 else None,
                "pos": self._gantry_pos if i == 8 else None,
                "torque": False,
                "voltage": None,
                "connected": False,
            }
            for i in range(1, 9)
        }
        self.bus_voltage: Optional[float] = None

        self._lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def _load_json(self, path: str) -> dict:
        if not os.path.exists(path):
            raise KeyError(f"Missing config file: {path}")
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save_json_atomic(self, path: str, data: dict) -> None:
        with self._save_lock:
            tmp_path = path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)

    def set_transition_duration_sec(self, val: float) -> float:
        with self._lock:
            val_f = round(float(val), 2)
            self.transition_duration_sec = max(self.min_step_duration_sec, min(self.max_step_duration_sec, val_f))
            self.follower_config["motion_defaults"]["transition_duration_sec"] = self.transition_duration_sec
            snapshot = copy.deepcopy(self.follower_config)
            updated = self.transition_duration_sec
        self._save_json_atomic(self.follower_cfg_path, snapshot)
        return updated

    def _load_gantry_state(self) -> int:
        rmin = self.follower_config["gantry_8"]["range_min"]
        rmax = self.follower_config["gantry_8"]["range_max"]
        if hasattr(self, "gantry_state_path") and os.path.exists(self.gantry_state_path):
            try:
                with open(self.gantry_state_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if "8" in data:
                        pos = int(data["8"])
                        logger.info("Loaded persistent Gantry Motor 8 state from %s: %d ticks", self.gantry_state_path, pos)
                        return max(rmin, min(rmax, pos))
            except Exception as e:
                logger.error("Failed to load gantry state: %s", e)
        return rmax

    def _save_gantry_state(self, pos_override: Optional[int] = None) -> None:
        if not hasattr(self, "gantry_state_path"):
            return
        rmin = self.follower_config["gantry_8"]["range_min"]
        rmax = self.follower_config["gantry_8"]["range_max"]
        save_val = int(pos_override if pos_override is not None else self._gantry_pos)
        save_val = max(rmin, min(rmax, save_val))
        tmp_path = self.gantry_state_path + ".tmp"
        try:
            with self._save_lock:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump({"8": save_val}, f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, self.gantry_state_path)
        except Exception as e:
            logger.error("Failed to save gantry state: %s", e)

    def _get_current_gantry_pos(self) -> int:
        """Calculates physical instantaneous gantry position based on elapsed motion time and velocity."""
        rmin = self.follower_config["gantry_8"]["range_min"]
        rmax = self.follower_config["gantry_8"]["range_max"]
        if self._gantry_motion_start_time <= 0.0 or self._gantry_motion_start_pos == self._gantry_motion_target_pos:
            self._gantry_pos = max(rmin, min(rmax, self._gantry_pos))
            return self._gantry_pos
        dt = time.monotonic() - self._gantry_motion_start_time
        total_delta = self._gantry_motion_target_pos - self._gantry_motion_start_pos
        travel_dist = int(round(self._gantry_motion_speed * dt))
        duration_sec = (abs(total_delta) / float(max(1, self._gantry_motion_speed))) + self.gantry_settling_tail_sec
        if travel_dist >= abs(total_delta):
            self._gantry_pos = max(rmin, min(rmax, self._gantry_motion_target_pos))
            if dt >= duration_sec:
                self._gantry_motion_start_pos = self._gantry_pos
                self._gantry_motion_target_pos = self._gantry_pos
                self._gantry_motion_start_time = 0.0
            return self._gantry_pos
        sign = 1 if total_delta > 0 else -1
        est_pos = self._gantry_motion_start_pos + (sign * travel_dist)
        self._gantry_pos = max(rmin, min(rmax, est_pos))
        return self._gantry_pos

    def get_current_gantry_pos(self) -> int:
        """Thread-safe accessor for live kinematic gantry position in ticks."""
        with self._lock:
            return self._get_current_gantry_pos()

    def is_gantry_moving(self) -> bool:
        """Returns True if Gantry Motor 8 is currently executing an active step trajectory."""
        with self._lock:
            if self._gantry_motion_start_time <= 0.0 or self._gantry_motion_start_pos == self._gantry_motion_target_pos:
                return False
            dt = time.monotonic() - self._gantry_motion_start_time
            total_delta = abs(self._gantry_motion_target_pos - self._gantry_motion_start_pos)
            duration_sec = (total_delta / float(max(1, self._gantry_motion_speed))) + self.gantry_settling_tail_sec
            if dt >= duration_sec:
                self._gantry_pos = self._gantry_motion_target_pos
                self._gantry_motion_start_pos = self._gantry_motion_target_pos
                self._gantry_motion_start_time = 0.0
                return False
            return True

    def is_pedestal_moving(self) -> bool:
        """Returns True if Pedestal Motor 7 is currently executing an active step trajectory."""
        with self._lock:
            if self._pedestal_motion_start_time <= 0.0 or self._pedestal_motion_start_pos == self._pedestal_motion_target_pos:
                return False
            dt = time.monotonic() - self._pedestal_motion_start_time
            total_delta = abs(self._pedestal_motion_target_pos - self._pedestal_motion_start_pos)
            duration_sec = (total_delta / float(max(1, self._pedestal_motion_speed))) + self.pedestal_settling_tail_sec
            if dt >= duration_sec:
                self._pedestal_motion_start_pos = self._pedestal_motion_target_pos
                self._pedestal_motion_start_time = 0.0
                return False
            return True

    def sync_gantry_position(self, pos: int) -> int:
        with self._lock:
            rmin = self.follower_config["gantry_8"]["range_min"]
            rmax = self.follower_config["gantry_8"]["range_max"]
            clamped = max(rmin, min(rmax, int(pos)))
            self._gantry_pos = clamped
            self._gantry_motion_start_pos = clamped
            self._gantry_motion_target_pos = clamped
            self._gantry_motion_start_time = 0.0
            norm = round(((clamped - rmin) / float(rmax - rmin)) * 100.0, 2)
            self.servos[8]["raw"] = clamped
            self.servos[8]["pos"] = clamped
            self.servos[8]["normalized"] = norm
            self.servos[8]["connected"] = True
        self._save_gantry_state(clamped)
        logger.info("Synchronized Gantry dead-reckoning baseline: %d ticks (%.1f%%)", clamped, norm)
        return clamped

    def start(self) -> None:
        self._stop_event.clear()
        if not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._loop, daemon=True, name="ServoLoop")
            self._thread.start()
            logger.info("Started Servo hardware loop on %s", self.servo_serial_port)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

        if self.port_handler:
            try:
                with self._lock:
                    cur_gantry = self._get_current_gantry_pos()
                    self._gantry_pos = cur_gantry
                    self._gantry_motion_start_pos = cur_gantry
                    self._gantry_motion_target_pos = cur_gantry
                    self._gantry_motion_start_time = 0.0
                    if self.packet_handler:
                        for sid in range(1, 9):
                            self.packet_handler.write1ByteTxOnly(self.port_handler, sid, 40, 0)
                    self.port_handler.closePort()
                self._save_gantry_state(cur_gantry)
            except Exception as e:
                logger.debug("Servo stop error: %s", e)
            self.port_handler = None
            self.packet_handler = None
            self.servo_hardware_active = False

    def _make_bus(self):
        port_handler = PortHandler(self.servo_serial_port)
        packet_handler = PacketHandler(1)
        if not port_handler.openPort():
            raise RuntimeError(f"Failed to open servo serial port: {self.servo_serial_port}")
        if not port_handler.setBaudRate(self.servo_baudrate):
            port_handler.closePort()
            raise RuntimeError(f"Failed to set baudrate {self.servo_baudrate}")
        return port_handler, packet_handler

    def _loop(self) -> None:
        if not SCSERVO_AVAILABLE:
            logger.warning("scservo_sdk not installed, mocking servo backend.")
            return

        while not self._stop_event.is_set():
            if not self.servo_hardware_active:
                try:
                    self.port_handler, self.packet_handler = self._make_bus()
                    self.servo_hardware_active = True
                    logger.info("Servo bus connected on %s at %d baud", self.servo_serial_port, self.servo_baudrate)
                except Exception as e:
                    logger.warning("Failed to connect servo bus: %s", e)
                    with self._lock:
                        for s in self.servos.values():
                            s["connected"] = False
                            s["voltage"] = None
                            s["raw"] = None
                            s["normalized"] = None
                        self.bus_voltage = None
                    time.sleep(2.0)
                if not self.servo_hardware_active:
                    continue

            try:
                if self._choreo_active or (time.monotonic() - self._last_servo_cmd_time) < self._motion_duration or self.is_gantry_moving() or self.is_pedestal_moving():
                    time.sleep(0.05)
                    continue

                volt_samples = []
                for sid in range(1, 9):
                    if self._stop_event.is_set():
                        break
                    if self._choreo_active or (time.monotonic() - self._last_servo_cmd_time) < self._motion_duration or self.is_gantry_moving() or self.is_pedestal_moving():
                        break
                    with self._lock:
                        if not self.port_handler or not self.packet_handler:
                            break
                        data, res, err = self.packet_handler.readTxRx(self.port_handler, sid, 56, 7)
                    if res == 0 and len(data) >= 7:
                        raw_ticks = data[0] | (data[1] << 8)
                        v_val = round(data[6] / 10.0, 1)
                        if v_val > 1.0:
                            volt_samples.append(v_val)

                        norm_val = None
                        if sid in self.motor_id_to_name:
                            sid_name = self.motor_id_to_name[sid]
                            if sid_name in self.follower_config:
                                rmin = self.follower_config[sid_name]["range_min"]
                                rmax = self.follower_config[sid_name]["range_max"]
                                norm_val = round(max(0.0, min(100.0, (raw_ticks - rmin) / float(rmax - rmin) * 100.0)), 2)

                        if sid == 8:
                            rmin = self.follower_config["gantry_8"]["range_min"]
                            rmax = self.follower_config["gantry_8"]["range_max"]
                            cur_gantry = self._get_current_gantry_pos()
                            norm_val = round(max(0.0, min(100.0, (cur_gantry - rmin) / float(rmax - rmin) * 100.0)), 2)
                            with self._lock:
                                self.servos[8]["raw"] = cur_gantry
                                self.servos[8]["pos"] = cur_gantry
                                self.servos[8]["normalized"] = norm_val
                                self.servos[8]["voltage"] = v_val
                                self.servos[8]["connected"] = True
                        else:
                            with self._lock:
                                self.servos[sid]["raw"] = raw_ticks
                                self.servos[sid]["pos"] = raw_ticks
                                self.servos[sid]["normalized"] = norm_val
                                self.servos[sid]["voltage"] = v_val
                                self.servos[sid]["connected"] = True
                    elif res == 0 and len(data) >= 2:
                        raw_ticks = data[0] | (data[1] << 8)
                        norm_val = None
                        if sid in self.motor_id_to_name:
                            sid_name = self.motor_id_to_name[sid]
                            if sid_name in self.follower_config:
                                rmin = self.follower_config[sid_name]["range_min"]
                                rmax = self.follower_config[sid_name]["range_max"]
                                norm_val = round(max(0.0, min(100.0, (raw_ticks - rmin) / float(rmax - rmin) * 100.0)), 2)

                        if sid == 8:
                            rmin = self.follower_config["gantry_8"]["range_min"]
                            rmax = self.follower_config["gantry_8"]["range_max"]
                            cur_gantry = self._get_current_gantry_pos()
                            norm_val = round(max(0.0, min(100.0, (cur_gantry - rmin) / float(rmax - rmin) * 100.0)), 2)
                            with self._lock:
                                self.servos[8]["raw"] = cur_gantry
                                self.servos[8]["pos"] = cur_gantry
                                self.servos[8]["normalized"] = norm_val
                                self.servos[8]["connected"] = True
                        else:
                            with self._lock:
                                self.servos[sid]["raw"] = raw_ticks
                                self.servos[sid]["pos"] = raw_ticks
                                self.servos[sid]["normalized"] = norm_val
                                self.servos[sid]["connected"] = True
                    else:
                        with self._lock:
                            self.servos[sid]["connected"] = False

                with self._lock:
                    if volt_samples:
                        self.bus_voltage = round(sum(volt_samples) / len(volt_samples), 1)
                    elif not any(s["connected"] for s in self.servos.values()) and not self.is_gantry_moving():
                        self.bus_voltage = None
            except Exception as e:
                logger.debug("Servo telemetry read error: %s", e)
                with self._lock:
                    if self.port_handler:
                        try:
                            self.port_handler.closePort()
                        except Exception as close_err:
                            logger.debug("PortHandler closePort exception: %s", close_err)
                    self.port_handler = None
                    self.packet_handler = None
                    self.servo_hardware_active = False
                    self.bus_voltage = None
                    for s in self.servos.values():
                        s["connected"] = False

            time.sleep(0.25)

    def get_telemetry(self) -> dict:
        with self._lock:
            if self.servos[8]["connected"]:
                rmin = self.follower_config["gantry_8"]["range_min"]
                rmax = self.follower_config["gantry_8"]["range_max"]
                cur_gantry = self._get_current_gantry_pos()
                norm_gantry = round(max(0.0, min(100.0, (cur_gantry - rmin) / float(rmax - rmin) * 100.0)), 2)
                self.servos[8]["raw"] = cur_gantry
                self.servos[8]["pos"] = cur_gantry
                self.servos[8]["normalized"] = norm_gantry
            else:
                self.servos[8]["raw"] = None
                self.servos[8]["pos"] = None
                self.servos[8]["normalized"] = None
            any_connected = any(s["connected"] for s in self.servos.values())
            return {
                "active": self.servo_hardware_active and any_connected,
                "bus_voltage": self.bus_voltage,
                "servos": dict(self.servos),
            }

    def set_multi_servo_targets(
        self,
        targets: dict[Any, float],
        duration: Optional[float] = None,
        acc: Optional[int] = None,
        speed: Optional[int] = None,
    ) -> bool:
        """Atomically commands all servos via GroupSyncWrite with Feetech hardware acceleration profiling."""
        if not self.servo_hardware_active or not self.port_handler or not self.packet_handler:
            return False

        with self._lock:
            self._last_servo_cmd_time = time.monotonic()
            self._motion_duration = float(duration) if duration and duration > 0.05 else self.min_step_duration_sec
            try:
                needs_torque = (not self._torque_asserted) or any(
                    not self.servos[int(sid_k)]["torque"]
                    for sid_k in targets.keys()
                    if int(sid_k) != 8 and int(sid_k) in self.servos
                )
                if needs_torque:
                    torque_sync = GroupSyncWrite(self.port_handler, self.packet_handler, 40, 1)
                    for sid_k in targets.keys():
                        sid = int(sid_k)
                        if sid == 8:
                            continue
                        torque_sync.addParam(sid, [1])
                        self.servos[sid]["torque"] = True
                    torque_sync.txPacket()
                    self._torque_asserted = True
                    time.sleep(0.002)

                sync_write = GroupSyncWrite(self.port_handler, self.packet_handler, 41, 7)
                acc_val = int(acc) if acc is not None else self.default_acc
                acc_val = max(0, min(254, acc_val))

                s8_target_norm = None
                for sid_k, norm_val in targets.items():
                    sid = int(sid_k)
                    if sid == 8:
                        s8_target_norm = float(norm_val)
                        continue
                    if sid not in self.motor_id_to_name:
                        continue
                    name = self.motor_id_to_name[sid]
                    if name not in self.follower_config:
                        continue
                    rmin = self.follower_config[name]["range_min"]
                    rmax = self.follower_config[name]["range_max"]
                    raw_tgt = int(rmin + (norm_val / 100.0) * (rmax - rmin))
                    raw_tgt = max(min(rmin, rmax), min(max(rmin, rmax), raw_tgt))

                    cur_raw = self.servos[sid]["raw"]
                    if duration is not None and duration > 0.05 and cur_raw is not None:
                        delta = abs(raw_tgt - cur_raw)
                        s_val = max(self.min_coordinated_speed, min(self.max_coordinated_speed, int(delta / float(duration))))
                    elif speed is not None:
                        s_val = max(50, min(self.max_coordinated_speed, int(speed)))
                    else:
                        s_val = self.default_speed

                    if sid == 6:
                        servo_acc = 0
                        servo_speed = self.max_coordinated_speed
                    else:
                        servo_acc = acc_val
                        servo_speed = s_val

                    param_data = [
                        servo_acc & 0xFF,
                        raw_tgt & 0xFF, (raw_tgt >> 8) & 0xFF,
                        0, 0,
                        servo_speed & 0xFF, (servo_speed >> 8) & 0xFF,
                    ]
                    sync_write.addParam(sid, param_data)
                    self.servos[sid]["normalized"] = norm_val
                    self.servos[sid]["raw"] = raw_tgt

                res = sync_write.txPacket()
                if s8_target_norm is not None:
                    time.sleep(0.002)
                    self.set_servo_target(8, s8_target_norm, speed=speed)
                return (res == 0)
            except Exception as e:
                logger.warning("Error in set_multi_servo_targets: %s", e)
                return False

    def set_servo_target(self, sid: int, norm_target: float, speed: Optional[int] = None) -> bool:
        if not self.servo_hardware_active or not self.port_handler or not self.packet_handler:
            return False

        if sid not in self.motor_id_to_name:
            return False
        name = self.motor_id_to_name[sid]

        if name not in self.follower_config:
            return False

        rmin = self.follower_config[name]["range_min"]
        rmax = self.follower_config[name]["range_max"]
        raw_target = int(round(rmin + (norm_target / 100.0) * (rmax - rmin)))
        raw_target = max(min(rmin, rmax), min(max(rmin, rmax), raw_target))
        motor_cfg = self.follower_config[name]
        if speed is not None and speed > 0:
            target_speed = int(speed)
        elif sid == 6:
            target_speed = self.max_coordinated_speed
        else:
            target_speed = int(motor_cfg["default_speed"])

        try:
            gantry_save_target = None
            with self._lock:
                self._last_servo_cmd_time = time.monotonic()

                if sid == 8:
                    if self.is_gantry_moving() and abs(raw_target - self._gantry_motion_target_pos) <= self.gantry_target_deadband_ticks:
                        return True

                    cur_pos = self._get_current_gantry_pos()
                    delta = raw_target - cur_pos

                    if (cur_pos + delta) < rmin:
                        delta = rmin - cur_pos
                    elif (cur_pos + delta) > rmax:
                        delta = rmax - cur_pos

                    if abs(delta) <= self.gantry_target_deadband_ticks and not self.is_gantry_moving():
                        norm_cur = round(max(0.0, min(100.0, (cur_pos - rmin) / float(rmax - rmin) * 100.0)), 2)
                        self.servos[8]["normalized"] = norm_cur
                        self.servos[8]["raw"] = cur_pos
                        self.servos[8]["pos"] = cur_pos
                        return True

                    if not self.servos[8]["torque"]:
                        t_sync = GroupSyncWrite(self.port_handler, self.packet_handler, 40, 1)
                        t_sync.addParam(8, [1])
                        t_sync.txPacket()
                        self.servos[8]["torque"] = True
                        time.sleep(0.002)

                    delta = max(-32768, min(32767, int(delta)))
                    if delta < 0:
                        raw_val = abs(delta) | 0x8000
                    else:
                        raw_val = delta & 0x7FFF
                    step_speed = max(100, min(self.max_coordinated_speed, int(target_speed)))
                    data_write = [
                        raw_val & 0xFF, (raw_val >> 8) & 0xFF,
                        0, 0,
                        step_speed & 0xFF, (step_speed >> 8) & 0xFF,
                    ]
                    s8_sync = GroupSyncWrite(self.port_handler, self.packet_handler, 42, 6)
                    s8_sync.addParam(8, data_write)
                    res = s8_sync.txPacket()
                    if res != 0:
                        logger.warning("UART GroupSyncWrite failed on Gantry Servo 8 (res=%d)", res)
                        return False

                    self._gantry_motion_start_pos = cur_pos
                    self._gantry_motion_target_pos = cur_pos + delta
                    self._gantry_motion_speed = step_speed
                    self._gantry_motion_start_time = time.monotonic()
                    self._gantry_pos = cur_pos
                    self._motion_duration = max(
                        self.min_step_duration_sec,
                        (abs(delta) / float(step_speed)) + self.gantry_settling_tail_sec,
                    )

                    norm_cur = round(max(0.0, min(100.0, (cur_pos - rmin) / float(rmax - rmin) * 100.0)), 2)
                    self.servos[8]["torque"] = True
                    self.servos[8]["normalized"] = norm_cur
                    self.servos[8]["raw"] = cur_pos
                    self.servos[8]["pos"] = cur_pos
                    gantry_save_target = self._gantry_motion_target_pos
                    logger.info(
                        "Gantry S8 step cmd: %d -> %d ticks (delta=%+d, speed=%d, est_dur=%.2fs)",
                        cur_pos, self._gantry_motion_target_pos, delta, step_speed, abs(delta) / float(step_speed),
                    )
                else:
                    if not self.servos[sid]["torque"]:
                        t_sync = GroupSyncWrite(self.port_handler, self.packet_handler, 40, 1)
                        t_sync.addParam(sid, [1])
                        t_sync.txPacket()
                        self.servos[sid]["torque"] = True
                        time.sleep(0.002)

                    servo_acc = int(self.default_acc) if sid != 6 else 0
                    data_write = [
                        servo_acc & 0xFF,
                        raw_target & 0xFF, (raw_target >> 8) & 0xFF,
                        0, 0,
                        target_speed & 0xFF, (target_speed >> 8) & 0xFF,
                    ]
                    s_sync = GroupSyncWrite(self.port_handler, self.packet_handler, 41, 7)
                    s_sync.addParam(sid, data_write)
                    s_sync.txPacket()
                    if sid == 7:
                        default_pct_7 = float(self.poses[self.transition_pose_name][7])
                        fallback_raw_7 = int(round(rmin + (default_pct_7 / 100.0) * (rmax - rmin)))
                        cur_raw_7 = int(self.servos[7]["raw"]) if self.servos[7]["raw"] is not None else fallback_raw_7
                        self._pedestal_motion_start_pos = cur_raw_7
                        self._pedestal_motion_target_pos = raw_target
                        self._pedestal_motion_speed = target_speed
                        self._pedestal_motion_start_time = time.monotonic()
                        self._motion_duration = max(
                            self.min_step_duration_sec,
                            (abs(raw_target - cur_raw_7) / float(max(1, target_speed))) + self.pedestal_settling_tail_sec,
                        )
                    self.servos[sid]["torque"] = True
                    self.servos[sid]["normalized"] = norm_target
                    self.servos[sid]["raw"] = raw_target
                    self.servos[sid]["pos"] = raw_target

            if gantry_save_target is not None:
                self._save_gantry_state(gantry_save_target)
            return True
        except Exception as e:
            logger.warning("Error setting servo %d target: %s", sid, e)
            return False

    def calc_next_s7_preset(self, curr_pct: float, direction: str) -> Tuple[float, bool]:
        direction = str(direction).lower()
        clamped_curr = max(0.0, min(100.0, float(curr_pct)))
        tolerance = self.pedestal_tolerance_pct
        presets = self.pedestal_presets

        if direction in ("right", "cw"):
            candidates = [p for p in presets if p > clamped_curr + tolerance]
            if candidates:
                target_pct = candidates[0]
                at_limit = (target_pct >= presets[-1])
            else:
                target_pct = presets[-1]
                at_limit = True
            return target_pct, at_limit
        elif direction in ("left", "ccw"):
            candidates = [p for p in presets if p < clamped_curr - tolerance]
            if candidates:
                target_pct = candidates[-1]
                at_limit = (target_pct <= presets[0])
            else:
                target_pct = presets[0]
                at_limit = True
            return target_pct, at_limit
        else:
            raise ValueError(f"Invalid direction: '{direction}'. Expected 'left'/'ccw' or 'right'/'cw'.")

    def step_pedestal_preset(self, direction: str) -> Tuple[bool, bool, str, float, bool]:
        with self._lock:
            s7 = self.servos[7]
            curr_pct = s7["normalized"]
            if curr_pct is None:
                if s7["raw"] is not None:
                    rmin = self.follower_config["aux_7"]["range_min"]
                    rmax = self.follower_config["aux_7"]["range_max"]
                    curr_pct = round(max(0.0, min(100.0, (s7["raw"] - rmin) / float(rmax - rmin) * 100.0)), 2)
                else:
                    curr_pct = float(self.poses[self.transition_pose_name][7])
            if self.is_pedestal_moving():
                return True, False, f"Pedestal step in progress ({curr_pct}%)", curr_pct, False

        target_pct, at_limit = self.calc_next_s7_preset(curr_pct, direction)

        if at_limit and abs(curr_pct - target_pct) <= self.pedestal_tolerance_pct:
            return True, False, f"Pedestal limit reached ({target_pct}%)", target_pct, True

        ok = self.set_servo_target(7, target_pct)
        if not ok:
            return False, False, "Hardware Error: Failed to write target to Servo 7", target_pct, at_limit
        return True, True, f"Pedestal moved to {target_pct}%", target_pct, at_limit

    def step_gantry(self, direction: str) -> Tuple[bool, bool, str, int, bool]:
        direction = str(direction).lower()
        rmin = int(self.follower_config["gantry_8"]["range_min"])
        rmax = int(self.follower_config["gantry_8"]["range_max"])

        with self._lock:
            if self.is_gantry_moving():
                cur_pos = self._get_current_gantry_pos()
                return True, False, f"Gantry step in progress ({cur_pos} ticks)", cur_pos, False
            cur_pos = self._get_current_gantry_pos()

        if direction in ("right", "cw"):
            if cur_pos >= rmax:
                return True, False, f"Gantry limit reached ({rmax} ticks)", rmax, True
            target_ticks = min(rmax, cur_pos + self.gantry_step_ticks)
            at_limit = (target_ticks >= rmax)
        elif direction in ("left", "ccw"):
            if cur_pos <= rmin:
                return True, False, f"Gantry limit reached ({rmin} ticks)", rmin, True
            target_ticks = max(rmin, cur_pos - self.gantry_step_ticks)
            at_limit = (target_ticks <= rmin)
        else:
            raise ValueError(f"Invalid gantry direction: '{direction}'. Expected 'left'/'ccw' or 'right'/'cw'.")

        norm_target = max(0.0, min(100.0, ((target_ticks - rmin) / float(rmax - rmin)) * 100.0))
        ok = self.set_servo_target(8, norm_target)
        if not ok:
            return False, False, "Hardware Error: Failed to write target to Servo 8", target_ticks, at_limit
        return True, True, f"Gantry moved to {target_ticks} ticks", target_ticks, at_limit

    def set_servo_torque(self, sid: int, enable: bool) -> bool:
        if not self.servo_hardware_active or not self.port_handler or not self.packet_handler:
            return False

        gantry_save_pos = None
        with self._lock:
            if sid == 8 and enable and self.servos[8]["torque"]:
                return True
            if sid == 8 and not enable:
                cur_pos = self._get_current_gantry_pos()
                self._gantry_pos = cur_pos
                self._gantry_motion_start_pos = cur_pos
                self._gantry_motion_target_pos = cur_pos
                self._gantry_motion_start_time = 0.0
                gantry_save_pos = cur_pos

            self._last_servo_cmd_time = time.monotonic()
            self._motion_duration = self.min_step_duration_sec
            res = self.packet_handler.write1ByteTxOnly(self.port_handler, sid, 40, 1 if enable else 0)
            if res != 0:
                logger.warning("Error setting servo %d torque to %s (comm code %d)", sid, enable, res)
                return False
            self.servos[sid]["torque"] = enable
            if not enable and sid != 8:
                self._torque_asserted = False

        if gantry_save_pos is not None:
            self._save_gantry_state(gantry_save_pos)
        return True

    def set_arm_torque(self, enable: bool) -> bool:
        all_ok = True
        for sid in range(1, 7):
            if not self.set_servo_torque(sid, enable):
                all_ok = False
        return all_ok

    def set_aux_torque(self, sid: int, enable: bool) -> bool:
        return self.set_servo_torque(int(sid), bool(enable))

    def interpolate_arm_norm(self, target_rom: Dict[Any, float], duration: float = 0.6, steps: int = 25) -> bool:
        name_to_id = {v: k for k, v in self.motor_id_to_name.items()}
        targets: Dict[int, float] = {}
        for k, v in target_rom.items():
            sid = name_to_id[k] if k in name_to_id else int(k)
            targets[sid] = float(v)
        return self.set_multi_servo_targets(targets, duration=float(duration))

    def capture_temporary_arm_pose(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            pose: Dict[str, float] = {}
            for sid in range(1, 7):
                if sid not in self.motor_id_to_name:
                    return None
                name = self.motor_id_to_name[sid]
                norm = self.servos[sid]["normalized"]
                if norm is None:
                    return None
                pose[name] = round(float(norm), 2)
            return {"normalized": pose}

    def dispatch_dance_frame(
        self,
        arm_rom: Dict[Any, float],
        s7_rom: Optional[float] = None,
        s8_goal: Optional[float] = None,
        s8_is_rom: bool = False,
        s8_speed: int = 0,
    ) -> bool:
        name_to_id = {v: k for k, v in self.motor_id_to_name.items()}
        targets: Dict[int, float] = {}
        for k, v in arm_rom.items():
            sid = name_to_id[k] if k in name_to_id else int(k)
            targets[sid] = float(v)
        if s7_rom is not None:
            targets[7] = float(s7_rom)

        ok = True
        if targets:
            ok = self.set_multi_servo_targets(targets)

        if s8_goal is not None:
            if targets:
                time.sleep(0.002)
            if s8_is_rom:
                s8_norm = max(0.0, min(100.0, float(s8_goal)))
            else:
                rmin = float(self.follower_config["gantry_8"]["range_min"])
                rmax = float(self.follower_config["gantry_8"]["range_max"])
                s8_norm = max(0.0, min(100.0, ((float(s8_goal) - rmin) / (rmax - rmin)) * 100.0))
            if not self.set_servo_target(8, s8_norm, speed=s8_speed if s8_speed > 0 else None):
                ok = False
        return ok
