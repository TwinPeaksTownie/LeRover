import copy
import json
import logging
import os
import subprocess
import threading
from typing import Optional, Dict, Any, Tuple

try:
    from .drivetrain import DrivetrainController
    from .feetech import FeetechController
    from .power_manager import BusPowerManager
except ImportError:
    from pi4b.daemon.drivetrain import DrivetrainController
    from pi4b.daemon.feetech import FeetechController
    from pi4b.daemon.power_manager import BusPowerManager

logger = logging.getLogger("backend")


class RobotBackend:
    """
    Lightweight Hardware Relay Board that routes daemon API requests to DrivetrainController and FeetechController.
    """

    def __init__(self, config_dir: str = "config"):
        self.config_dir = config_dir
        self.drivetrain = DrivetrainController(config_dir=self.config_dir)
        self.feetech = FeetechController(config_dir=self.config_dir)
        self.power_manager = BusPowerManager(config_dir=self.config_dir, ctrl=self.feetech)

        self.audio_cfg_path = os.path.join(self.config_dir, "audio_files.json")
        self.preset_cfg_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "apps",
            "preset_app",
            "config.json",
        )
        self.audio_config = self._load_json(self.audio_cfg_path)
        self.preset_config = self._load_json(self.preset_cfg_path)

        vol_cfg = self.audio_config["volume"]
        self.volume_pct = int(vol_cfg["volume_pct"])
        self.min_volume_pct = int(vol_cfg["min_volume_pct"])
        self.max_volume_pct = int(vol_cfg["max_volume_pct"])

        clack_cfg = self.preset_config["clack_detector"]
        self.clack_threshold = int(clack_cfg["peak_threshold"])
        self.min_clack_threshold = int(clack_cfg["min_peak_threshold"])
        self.max_clack_threshold = int(clack_cfg["max_peak_threshold"])

        self._lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._stop_event = threading.Event()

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

    def _apply_system_volume(self, volume_pct: int) -> None:
        if os.name == "nt":
            return
        try:
            env = dict(os.environ)
            env["XDG_RUNTIME_DIR"] = "/run/user/1000"
            env["PULSE_SERVER"] = "unix:/run/user/1000/pulse/native"
            subprocess.Popen(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{int(volume_pct)}%"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            logger.warning("Failed to apply PulseAudio sink volume: %s", e)

    # =========================================================================
    # LIFECYCLE & SYSTEM CONFIG RELAY
    # =========================================================================

    def start(self) -> None:
        self._stop_event.clear()
        self._apply_system_volume(self.volume_pct)
        self.drivetrain.start()
        self.feetech.start()

    def stop(self) -> None:
        self._stop_event.set()
        self.drivetrain.stop()
        self.feetech.stop()

    def get_system_config(self) -> dict:
        with self._lock:
            vol = self.volume_pct
            clack = self.clack_threshold
        return {
            "volume_pct": vol,
            "rover_max_speed_pct": self.drivetrain.max_speed_pct,
            "arm_speed_sec": self.feetech.transition_duration_sec,
            "clack_threshold": clack,
            "config_step_pct": self.drivetrain.speed_step_pct,
        }

    def get_config_limits(self) -> dict:
        with self._lock:
            min_vol = self.min_volume_pct
            max_vol = self.max_volume_pct
            min_clack = self.min_clack_threshold
            max_clack = self.max_clack_threshold
        return {
            "volume_pct": {
                "min": min_vol,
                "max": max_vol,
                "is_percentage": True,
            },
            "rover_max_speed_pct": {
                "min": self.drivetrain.min_speed_pct,
                "max": self.drivetrain.max_speed_pct_limit,
                "is_percentage": True,
            },
            "arm_speed_sec": {
                "min": self.feetech.min_step_duration_sec,
                "max": self.feetech.max_step_duration_sec,
                "is_percentage": False,
            },
            "clack_threshold": {
                "min": min_clack,
                "max": max_clack,
                "is_percentage": False,
            },
        }

    def update_system_config(self, updates: dict) -> dict:
        if "rover_max_speed_pct" in updates and updates["rover_max_speed_pct"] is not None:
            self.drivetrain.set_max_speed_pct(updates["rover_max_speed_pct"])

        if "arm_speed_sec" in updates and updates["arm_speed_sec"] is not None:
            self.feetech.set_transition_duration_sec(updates["arm_speed_sec"])

        if "volume_pct" in updates and updates["volume_pct"] is not None:
            with self._lock:
                val_v = int(round(float(updates["volume_pct"])))
                self.volume_pct = max(self.min_volume_pct, min(self.max_volume_pct, val_v))
                self.audio_config["volume"]["volume_pct"] = self.volume_pct
                audio_snap = copy.deepcopy(self.audio_config)
                vol_apply = self.volume_pct
            self._save_json_atomic(self.audio_cfg_path, audio_snap)
            self._apply_system_volume(vol_apply)

        if "clack_threshold" in updates and updates["clack_threshold"] is not None:
            with self._lock:
                val_c = int(round(float(updates["clack_threshold"])))
                self.clack_threshold = max(self.min_clack_threshold, min(self.max_clack_threshold, val_c))
                self.preset_config["clack_detector"]["peak_threshold"] = self.clack_threshold
                preset_snap = copy.deepcopy(self.preset_config)
            self._save_json_atomic(self.preset_cfg_path, preset_snap)

        return self.get_system_config()

    # =========================================================================
    # DRIVETRAIN PASSTHROUGHS
    # =========================================================================

    def emergency_stop(self) -> None:
        self.drivetrain.emergency_stop()

    def change_speed_limit(self, delta: int) -> int:
        return self.drivetrain.change_speed_limit(delta)

    def set_drive(self, x: float, y: float, brake: bool = False, armed: bool = True) -> None:
        self.drivetrain.set_drive(x, y, brake=brake, armed=armed)

    def _step_drivetrain_values(self, x: float, y: float, brake: bool = False, armed: bool = True) -> Tuple[int, int]:
        return self.drivetrain.step_values(x, y, brake=brake, armed=armed)

    def get_drivetrain_telemetry(self) -> dict:
        return self.drivetrain.get_telemetry()

    @property
    def rover_config(self) -> dict:
        return self.drivetrain.rover_config

    @property
    def max_speed_pct(self) -> int:
        return self.drivetrain.max_speed_pct

    @property
    def neutral_pulse_us(self) -> int:
        return self.drivetrain.neutral_pulse_us

    @property
    def min_pulse_us(self) -> int:
        return self.drivetrain.min_pulse_us

    @property
    def max_pulse_us(self) -> int:
        return self.drivetrain.max_pulse_us

    @property
    def steering_trim(self) -> float:
        return self.drivetrain.steering_trim

    @property
    def _current_left_val(self) -> float:
        return self.drivetrain._current_left_val

    @_current_left_val.setter
    def _current_left_val(self, val: float) -> None:
        self.drivetrain._current_left_val = float(val)

    @property
    def _current_right_val(self) -> float:
        return self.drivetrain._current_right_val

    @_current_right_val.setter
    def _current_right_val(self, val: float) -> None:
        self.drivetrain._current_right_val = float(val)

    # =========================================================================
    # FEETECH SERVO & AUX PASSTHROUGHS
    # =========================================================================

    def get_servo_telemetry(self) -> dict:
        return self.feetech.get_telemetry()

    def set_multi_servo_targets(
        self,
        targets: dict[Any, float],
        duration: Optional[float] = None,
        acc: Optional[int] = None,
        speed: Optional[int] = None,
    ) -> bool:
        return self.feetech.set_multi_servo_targets(targets, duration=duration, acc=acc, speed=speed)

    def set_multi_servo_raw_targets(
        self,
        raw_targets: dict[Any, int],
        duration: Optional[float] = None,
        acc: Optional[int] = None,
        speed: Optional[int] = None,
    ) -> bool:
        return self.feetech.set_multi_servo_raw_targets(raw_targets, duration=duration, acc=acc, speed=speed)

    def set_servo_target(self, sid: int, norm_target: float, speed: Optional[int] = None) -> bool:
        return self.feetech.set_servo_target(sid, norm_target, speed=speed)

    def set_servo_torque(self, sid: int, enable: bool) -> bool:
        return self.feetech.set_servo_torque(sid, enable)

    def set_arm_torque(self, enable: bool) -> bool:
        return self.feetech.set_arm_torque(enable)

    def set_aux_torque(self, sid: int, enable: bool) -> bool:
        return self.feetech.set_aux_torque(sid, enable)

    def interpolate_arm_norm(self, target_rom: Dict[Any, float], duration: float = 0.6, steps: int = 25) -> bool:
        return self.feetech.interpolate_arm_norm(target_rom, duration=duration, steps=steps)

    def capture_temporary_arm_pose(self) -> Optional[Dict[str, Any]]:
        return self.feetech.capture_temporary_arm_pose()

    def dispatch_dance_frame(
        self,
        arm_rom: Dict[Any, float],
        s7_rom: Optional[float] = None,
        s8_goal: Optional[float] = None,
        s8_is_rom: bool = False,
        s8_speed: int = 0,
    ) -> bool:
        return self.feetech.dispatch_dance_frame(
            arm_rom, s7_rom=s7_rom, s8_goal=s8_goal, s8_is_rom=s8_is_rom, s8_speed=s8_speed
        )

    def calc_next_s7_preset(self, curr_pct: float, direction: str) -> Tuple[float, bool]:
        return self.feetech.calc_next_s7_preset(curr_pct, direction)

    def step_pedestal_preset(self, direction: str) -> Tuple[bool, bool, str, float, bool]:
        return self.feetech.step_pedestal_preset(direction)

    def step_gantry(self, direction: str) -> Tuple[bool, bool, str, int, bool]:
        return self.feetech.step_gantry(direction)

    def get_current_gantry_pos(self) -> int:
        return self.feetech.get_current_gantry_pos()

    def is_gantry_moving(self) -> bool:
        return self.feetech.is_gantry_moving()

    def is_pedestal_moving(self) -> bool:
        return self.feetech.is_pedestal_moving()

    def sync_gantry_position(self, pos: int) -> int:
        return self.feetech.sync_gantry_position(pos)

    @property
    def follower_config(self) -> dict:
        return self.feetech.follower_config

    @property
    def motor_id_to_name(self) -> Dict[int, str]:
        return self.feetech.motor_id_to_name

    @property
    def poses(self) -> Dict[str, Dict[int, float]]:
        return self.feetech.poses

    @property
    def transition_pose_name(self) -> str:
        return self.feetech.transition_pose_name

    @property
    def transition_duration_sec(self) -> float:
        return self.feetech.transition_duration_sec

    @property
    def servos(self) -> Dict[int, Dict[str, Any]]:
        return self.feetech.servos

    @property
    def bus_voltage(self) -> Optional[float]:
        return self.feetech.bus_voltage

    @property
    def _pedestal_motion_start_pos(self) -> int:
        return self.feetech._pedestal_motion_start_pos

    @_pedestal_motion_start_pos.setter
    def _pedestal_motion_start_pos(self, val: int) -> None:
        self.feetech._pedestal_motion_start_pos = int(val)

    @property
    def _pedestal_motion_target_pos(self) -> int:
        return self.feetech._pedestal_motion_target_pos

    @_pedestal_motion_target_pos.setter
    def _pedestal_motion_target_pos(self, val: int) -> None:
        self.feetech._pedestal_motion_target_pos = int(val)

    @property
    def _pedestal_motion_start_time(self) -> float:
        return self.feetech._pedestal_motion_start_time

    @_pedestal_motion_start_time.setter
    def _pedestal_motion_start_time(self, val: float) -> None:
        self.feetech._pedestal_motion_start_time = float(val)

    @property
    def _choreo_active(self) -> bool:
        return self.feetech._choreo_active

    @_choreo_active.setter
    def _choreo_active(self, val: bool) -> None:
        self.feetech._choreo_active = bool(val)
