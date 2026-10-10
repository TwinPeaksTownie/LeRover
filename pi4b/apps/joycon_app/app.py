#!/usr/bin/env python3
import os
import sys
import json
import math
import logging
import threading
import time
import urllib.request
from typing import Optional, Any, Tuple, Dict, List
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

# App metadata & root paths
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
workspace_root = os.path.abspath(os.path.join(APP_DIR, "..", ".."))

for p in [workspace_root, os.path.join(workspace_root, "config"), os.path.join(workspace_root, "pi4b")]:
    if os.path.isdir(p) and p not in sys.path:
        sys.path.append(p)

def load_joycon_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def load_joycon_calibration() -> tuple[int, int, int, int, int, int]:
    """Loads empirical Joy-Con stick bounds and center calibrations from calibration_aux.json."""
    aux_candidates = [
        Path(APP_DIR).resolve().parent.parent / "calibration_aux.json",
        Path.home() / "so101" / "calibration_aux.json",
        Path("/home/carson/touch_ui/calibration_aux.json"),
        Path("/home/carson/so101/calibration_aux.json"),
        Path(workspace_root) / "calibration_aux.json",
    ]
    for p in aux_candidates:
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                calib = json.load(f)
            sec = calib["joycon_joystick"]
            center_x = int(sec["center_x"])
            center_y = int(sec["center_y"])
            span_x = int(sec["span_x"])
            span_y = int(sec["span_y"])
            min_raw = int(sec["min_calib_raw"])
            max_raw = int(sec["max_calib_raw"])
            return center_x, center_y, span_x, span_y, min_raw, max_raw
    raise FileNotFoundError(f"Missing required calibration file: calibration_aux.json (searched: {aux_candidates})")

def load_joystick_calibration() -> tuple[int, int]:
    """Loads empirical joystick center calibrations for backward-compatible tests."""
    center_x, center_y, _, _, _, _ = load_joycon_calibration()
    return center_x, center_y

def load_shake_detector_config() -> dict[str, Any]:
    """Loads fail-fast shake detector configuration from preset_app/config.json."""
    candidates = [
        Path(APP_DIR).resolve().parent / "preset_app" / "config.json",
        Path("/home/carson/touch_ui/apps/preset_app/config.json"),
        Path("/home/user/so101/apps/preset_app/config.json"),
        Path(workspace_root) / "apps" / "preset_app" / "config.json",
    ]
    for p in candidates:
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            sec = cfg["shake_detector"]
            _ = float(sec["shake_threshold_g"])
            _ = float(sec["shake_cooldown_sec"])
            _ = float(sec["shake_window_sec"])
            _ = float(sec["baseline_alpha"])
            return sec
    raise FileNotFoundError(f"Missing required shake detector config: preset_app/config.json (searched: {candidates})")

_CONFIG = load_joycon_config()
MAC_ADDRESS = _CONFIG["hardware"]["mac_address"]
API_URL = "http://127.0.0.1:8085"
TELEMETRY_FILE = "/dev/shm/joycon_telemetry.json"
LEGACY_TELEMETRY_FILE = "/dev/shm/pokeball_telemetry.json"

from app_manager import BaseApp, AppMetadata
from robot_backend import RobotBackend
import audio_resolver
import network_resolver

try:
    from rover.rover_controller import RoverController
except ImportError:
    try:
        from rover_controller import RoverController
    except ImportError:
        RoverController = None

from pi4b.joycon_service import JoyConServiceDaemon
from pi4b.joycon_driver import JoyConDriver, JoyConState
from pi4b.gesture_engine import GestureEngine, JoyConEvent

def get_pi4b_sound_url() -> str:
    port = int(network_resolver.get_ports()["pi4b_http"])
    return f"http://{network_resolver.get_master_backend_ip()}:{port}/api/play_sound"

def play_chime(event_name: str) -> None:
    """Dispatches audio event over HTTP to Pi 4B audio server."""
    sound_file = audio_resolver.get_audio_filename(event_name)

    def _work():
        try:
            payload = json.dumps({
                "kind": sound_file,
                "event": event_name,
                "wav_path": "",
                "stop_previous": False,
                "delay_sec": 0.0
            }).encode('utf-8')
            req = urllib.request.Request(get_pi4b_sound_url(), data=payload, headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status != 200:
                    logging.warning("Audio request '%s' returned status: %d", event_name, resp.status)
        except Exception as e:
            logging.warning("Audio request '%s' failed: %s", event_name, e)

    threading.Thread(target=_work, daemon=True, name=f"Chime-{event_name}").start()


class JoyConService:
    """Unified service reading Joy-Con reports, dispatching events, and driving the rover."""

    def __init__(
        self,
        mac_address: str = MAC_ADDRESS,
        api_url: str = API_URL,
        backend: Optional[RobotBackend] = None,
        app_manager: Optional[Any] = None,
        config: Optional[dict] = None,
        calibration: Optional[tuple] = None
    ) -> None:
        self.mac_address = mac_address
        self.api_url = api_url
        self.backend = backend
        self.app_manager = app_manager
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self.logger = logging.getLogger("so101.joycon_service")
        self.config = config if config is not None else _CONFIG

        self.telemetry_write_rate_hz = float(self.config["hardware"]["telemetry_write_rate_hz"])
        self.last_telemetry_write_time = 0.0

        self.is_connected = False
        self.button_b_click_event = threading.Event()
        self.abort_audio_event = threading.Event()

        # Calibration
        if calibration is not None:
            c_x, c_y, s_x, s_y, min_raw, max_raw = calibration
        else:
            c_x, c_y, s_x, s_y, min_raw, max_raw = load_joycon_calibration()
        self.center_x = c_x
        self.center_y = c_y
        self.span_x = s_x
        self.span_y = s_y
        self.min_calib_raw = min_raw
        self.max_calib_raw = max_raw

        self.auto_zero_samples = int(self.config["control"]["auto_zero_samples"])
        self.calib_samples_x: list = []
        self.calib_samples_y: list = []
        self.zero_calibrated = False
        self.deadzone = float(self.config["control"]["deadzone"])

        # Teleop and Rover state
        self.teleop_enabled = False
        self.control_mode = "ROVER"
        self.is_armed = False
        self.rover_ctrl: Optional[Any] = None
        if RoverController is not None:
            try:
                self.rover_ctrl = RoverController()
                self.rover_ctrl.start()
            except Exception as e:
                self.logger.debug("Hardware RoverController not started: %s", e)
                self.rover_ctrl = None


        # Timing and gesture state
        self.btn_a_press_start_time: Optional[float] = None
        self.a_hold_triggered = False

        self.btn_b_press_start_time: Optional[float] = None
        self.b_hold_triggered = False
        self.last_btn_b_click_time: float = 0.0
        self.b_double_tap_sec = float(self.config["gestures"]["b_double_tap_sec"])

        self.both_ab_press_start_time: Optional[float] = None
        self.ab_hold_triggered = False
        self.chord_click_suppress_sec = float(self.config["gestures"]["chord_click_suppress_sec"])
        self.chord_suppress_until = 0.0

        self.last_btn_b = False
        self.last_btn_y = False
        self.last_btn_sr = False
        self.last_btn_sl = False
        self.speed_step_cooldown_sec = float(self.config["control"]["speed_step_cooldown_sec"])
        self.last_speed_step_sr_time: float = 0.0
        self.last_speed_step_sl_time: float = 0.0
        self.last_speed_step_time: float = 0.0
        self.last_x_direction = "center"
        self.last_y_direction = "center"
        self.last_listener_nav_time: float = 0.0
        self.last_btn_a_listener: bool = False

        self.is_busy = False
        self.busy_until = 0.0
        self.gantry_step_ticks = int(self.config["control"]["gantry_step_ticks"])
        self.aux_lock_duration_sec = float(self.config["control"]["aux_lock_duration_sec"])

        # IMU Scaling & Shake Detection Engine
        self.accel_scale_g = float(self.config["imu"]["accel_scale_g"])
        self.gyro_scale_dps = float(self.config["imu"]["gyro_scale_dps"])
        self.gyro_deadband_dps = float(self.config["imu"]["gyro_deadband_dps"])
        self.stationary_motion_threshold_g = float(self.config["imu"]["stationary_motion_threshold_g"])

        shake_cfg = load_shake_detector_config()
        self.shake_threshold = float(shake_cfg["shake_threshold_g"])
        self.shake_cooldown = float(shake_cfg["shake_cooldown_sec"])
        self.shake_window_sec = float(shake_cfg["shake_window_sec"])
        self.shake_baseline_alpha = float(shake_cfg["baseline_alpha"])

        self.baseline_accel_mag = 1.0
        self.shake_detected = False
        self.shake_count = 0
        self.last_shake_time = 0.0
        self.shake_callbacks: list = []

        self.telemetry = {
            "running": True,
            "connected": False,
            "status": "SEARCHING",
            "controller_type": "Joy-Con (R)",
            "mac": self.mac_address,
            "packet_count": 0,
            "last_seen": 0.0,
            "battery_level": 0,
            "control_mode": self.control_mode,
            "is_armed": self.is_armed,
            "buttons": {
                "r": False,
                "zr": False,
                "sr": False,
                "sl": False,
                "a": False,
                "b": False,
                "x": False,
                "y": False,
                "plus": False,
                "home": False,
                "r_stick": False
            },
            "stick": {"norm_x": 0.0, "norm_y": 0.0},
            "accel": {"x": 0.0, "y": 0.0, "z": 0.0, "mag": 1.0, "baseline": 1.0},
            "gyro": {"x": 0.0, "y": 0.0, "z": 0.0},
            "shake": {
                "detected": False,
                "count": 0,
                "threshold": self.shake_threshold,
                "delta": 0.0
            },
            "drivetrain": {
                "throttle": 0.0,
                "steering": 0.0,
                "gated_idle": True
            },
            "pairing": {
                "in_progress": False,
                "status": "IDLE",
                "message": ""
            }
        }
        self.write_telemetry()

    @property
    def joystick_center_x(self) -> int:
        return self.center_x

    @property
    def joystick_center_y(self) -> int:
        return self.center_y

    def notification_handler(self, sender: Any, data: Any) -> None:
        """Compatibility adapter translating synthetic/BLE test packets to Joy-Con report 0x30."""
        raw = bytearray(data)
        if len(raw) == 49 and raw[0] == 0x30:
            self._process_report_30(bytes(raw))
            return

        if len(raw) >= 5:
            buttons = raw[1]
            x_raw = raw[2] | ((raw[3] & 0x0F) << 8)
            y_raw = (raw[3] >> 4) | (raw[4] << 4)

            rep = bytearray(49)
            rep[0] = 0x30
            rep[1] = 0x01
            rep[2] = 0x80
            b3 = 0
            if buttons & 0x01:  # Button B
                b3 |= 0x04
            if buttons & 0x02:  # Button A
                b3 |= 0x08
            rep[3] = b3
            rep[9] = x_raw & 0xFF
            rep[10] = ((x_raw >> 8) & 0x0F) | ((y_raw & 0x0F) << 4)
            rep[11] = (y_raw >> 4) & 0xFF
            self._process_report_30(bytes(rep))

    def _send_aux_request(self, endpoint: str, payload: dict, lock_duration: float = 0.0) -> None:
        """Dispatches HTTP POST to master backend for AUX operations."""
        if lock_duration > 0.0:
            self.is_busy = True
            self.busy_until = time.time() + lock_duration

        def _work():
            try:
                url = f"{self.api_url}{endpoint}"
                data = json.dumps(payload).encode('utf-8')
                req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=2.5) as resp:
                    pass
            except Exception as e:
                self.logger.error("Aux API dispatch error (%s): %s", endpoint, e)
            finally:
                if lock_duration > 0.0:
                    self.is_busy = False

        threading.Thread(target=_work, daemon=True, name=f"AuxDispatch-{endpoint}").start()

    def _detect_shake(self, accel_mag: float, now: float) -> Tuple[bool, float]:
        """Detects sharp acceleration spikes beyond dynamic baseline."""
        self.baseline_accel_mag = self.baseline_accel_mag * (1.0 - self.shake_baseline_alpha) + accel_mag * self.shake_baseline_alpha
        delta = abs(accel_mag - self.baseline_accel_mag)

        if delta > self.shake_threshold and (now - self.last_shake_time) > self.shake_cooldown:
            self.shake_count += 1
            self.last_shake_time = now
            self.logger.info("👋 [JOYCON SHAKE] Detected shake #%d (mag=%.2fG, delta=%.2fG > thresh=%.2fG)",
                             self.shake_count, accel_mag, delta, self.shake_threshold)
            for cb in list(self.shake_callbacks):
                try:
                    cb(accel_mag, delta)
                except Exception as ex:
                    self.logger.error("Error executing shake callback: %s", ex, exc_info=True)
            return True, round(delta, 3)
        return False, round(delta, 3)

    def register_shake_callback(self, cb: Any) -> None:
        if cb not in self.shake_callbacks:
            self.shake_callbacks.append(cb)

    def unregister_shake_callback(self, cb: Any) -> None:
        if cb in self.shake_callbacks:
            self.shake_callbacks.remove(cb)

    def write_telemetry(self) -> None:
        now = time.time()
        if (now - self.last_telemetry_write_time) < (1.0 / self.telemetry_write_rate_hz):
            return
        self.last_telemetry_write_time = now
        try:
            for path in [TELEMETRY_FILE, LEGACY_TELEMETRY_FILE]:
                tmp_path = path + ".tmp"
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(self.telemetry, f)
                os.replace(tmp_path, path)
        except OSError as e:
            self.logger.debug("Telemetry write warning: %s", e)

    def _process_report_30(self, raw: bytes) -> None:
        """Parses Joy-Con reports dynamically (supporting standard 49-byte Report 0x30 and 12-byte simple Report 0x3F)."""
        if len(raw) < 4:
            return

        now = time.time()
        report_id = raw[0]

        if report_id == 0x3F:
            b1 = raw[1]
            btn_b = bool(b1 & 0x01)
            btn_a = bool(b1 & 0x02)
            btn_y = bool(b1 & 0x04)
            btn_x = bool(b1 & 0x08)
            btn_sl = bool(b1 & 0x10)
            btn_sr = bool(b1 & 0x20)

            b2 = raw[2]
            btn_plus = bool(b2 & 0x02)
            btn_r_stick = bool(b2 & 0x08)
            btn_home = bool(b2 & 0x10)
            btn_r = bool(b2 & 0x40)
            btn_zr = bool(b2 & 0x80)

            battery_level = 4

            hat = raw[3] if len(raw) > 3 else 8
            hat_map = {
                0: (0.0, 1.0),
                1: (0.707, 0.707),
                2: (1.0, 0.0),
                3: (0.707, -0.707),
                4: (0.0, -1.0),
                5: (-0.707, -0.707),
                6: (-1.0, 0.0),
                7: (-0.707, 0.707),
                8: (0.0, 0.0),
            }
            if hat in hat_map:
                norm_x, norm_y = hat_map[hat]
            else:
                norm_x, norm_y = (0.0, 0.0)

            if len(raw) >= 12 and (raw[4] != 0 or raw[5] != 0 or raw[6] != 0):
                raw_r_x = raw[4] | ((raw[5] & 0x0F) << 8)
                raw_r_y = (raw[5] >> 4) | (raw[6] << 4)
                if raw_r_x != 0 or raw_r_y != 0:
                    dx = raw_r_x - self.center_x
                    dy = raw_r_y - self.center_y
                    raw_norm_x = max(-1.0, min(1.0, dx / self.span_x))
                    raw_norm_y = max(-1.0, min(1.0, dy / self.span_y))
                    if abs(raw_norm_x) <= self.deadzone:
                        norm_x = 0.0
                    else:
                        sign_x = 1.0 if raw_norm_x > 0 else -1.0
                        norm_x = sign_x * ((abs(raw_norm_x) - self.deadzone) / (1.0 - self.deadzone))
                    if abs(raw_norm_y) <= self.deadzone:
                        norm_y = 0.0
                    else:
                        sign_y = 1.0 if raw_norm_y > 0 else -1.0
                        norm_y = sign_y * ((abs(raw_norm_y) - self.deadzone) / (1.0 - self.deadzone))

            ax, ay, az = 0.0, 0.0, 0.0
            accel_mag = 1.0
            gx, gy, gz = 0.0, 0.0, 0.0
            is_shake, shake_delta = False, 0.0

        else:
            if len(raw) < 12:
                return
            bat_raw = raw[2]
            battery_level = (bat_raw >> 5) & 0x07

            b3 = raw[3]
            btn_y = bool(b3 & 0x01)
            btn_x = bool(b3 & 0x02)
            btn_b = bool(b3 & 0x04)
            btn_a = bool(b3 & 0x08)
            btn_sr = bool(b3 & 0x10)
            btn_sl = bool(b3 & 0x20)
            btn_r = bool(b3 & 0x40)
            btn_zr = bool(b3 & 0x80)

            b4 = raw[4]
            btn_plus = bool(b4 & 0x02)
            btn_r_stick = bool(b4 & 0x04)
            btn_home = bool(b4 & 0x10)

            raw_r_x = raw[9] | ((raw[10] & 0x0F) << 8)
            raw_r_y = (raw[10] >> 4) | (raw[11] << 4)

            if not self.zero_calibrated:
                if not (btn_r or btn_zr or btn_a or btn_b):
                    if self.min_calib_raw <= raw_r_x <= self.max_calib_raw and self.min_calib_raw <= raw_r_y <= self.max_calib_raw:
                        self.calib_samples_x.append(raw_r_x)
                        self.calib_samples_y.append(raw_r_y)
                        if len(self.calib_samples_x) >= self.auto_zero_samples:
                            self.center_x = int(sum(self.calib_samples_x) / len(self.calib_samples_x))
                            self.center_y = int(sum(self.calib_samples_y) / len(self.calib_samples_y))
                            self.zero_calibrated = True
                            self.logger.info("🎯 Joy-Con stick auto-zero calibrated: center_x=%d, center_y=%d", self.center_x, self.center_y)

            dx = raw_r_x - self.center_x
            dy = raw_r_y - self.center_y

            raw_norm_x = max(-1.0, min(1.0, dx / self.span_x))
            raw_norm_y = max(-1.0, min(1.0, dy / self.span_y))

            if abs(raw_norm_x) <= self.deadzone:
                norm_x = 0.0
            else:
                sign_x = 1.0 if raw_norm_x > 0 else -1.0
                norm_x = sign_x * ((abs(raw_norm_x) - self.deadzone) / (1.0 - self.deadzone))

            if abs(raw_norm_y) <= self.deadzone:
                norm_y = 0.0
            else:
                sign_y = 1.0 if raw_norm_y > 0 else -1.0
                norm_y = sign_y * ((abs(raw_norm_y) - self.deadzone) / (1.0 - self.deadzone))

            if len(raw) >= 25:
                def _to_s16(low: int, high: int) -> int:
                    val = (high << 8) | low
                    return val - 65536 if val > 32767 else val

                raw_ax = _to_s16(raw[13], raw[14])
                raw_ay = _to_s16(raw[15], raw[16])
                raw_az = _to_s16(raw[17], raw[18])
                raw_gx = _to_s16(raw[19], raw[20])
                raw_gy = _to_s16(raw[21], raw[22])
                raw_gz = _to_s16(raw[23], raw[24])

                ime_coeff = -1.0
                ax = round(raw_ax / self.accel_scale_g, 3)
                ay = round((raw_ay / self.accel_scale_g) * ime_coeff, 3)
                az = round((raw_az / self.accel_scale_g) * ime_coeff, 3)
                accel_mag = round(math.sqrt(ax * ax + ay * ay + az * az), 3)

                gx = round(raw_gx / self.gyro_scale_dps, 2)
                gy = round((raw_gy / self.gyro_scale_dps) * ime_coeff, 2)
                gz = round((raw_gz / self.gyro_scale_dps) * ime_coeff, 2)
                if abs(gx) < self.gyro_deadband_dps: gx = 0.0
                if abs(gy) < self.gyro_deadband_dps: gy = 0.0
                if abs(gz) < self.gyro_deadband_dps: gz = 0.0

                is_shake, shake_delta = self._detect_shake(accel_mag, now)
            else:
                ax, ay, az = 0.0, 0.0, 0.0
                accel_mag = 1.0
                gx, gy, gz = 0.0, 0.0, 0.0
                is_shake, shake_delta = False, 0.0

        # Discrete stick directions for AUX mode manipulation
        if norm_x < -0.35:
            x_direction = "left"
        elif norm_x > 0.35:
            x_direction = "right"
        else:
            x_direction = "center"

        if norm_y < -0.35:
            y_direction = "down"
        elif norm_y > 0.35:
            y_direction = "up"
        else:
            y_direction = "center"

        # Check if listener_app is active and in SELECTING state
        is_listener_selecting = False
        l_app = None
        if self.app_manager and self.app_manager.current_app_name == "listener_app":
            l_app = self.app_manager.active_app
            if l_app and hasattr(l_app, "state") and l_app.state == "SELECTING":
                is_listener_selecting = True

        if is_listener_selecting and l_app is not None:
            if (now - self.last_listener_nav_time) >= 0.35:
                if norm_y > 0.4:
                    l_app.navigate_selection(-1)
                    self.last_listener_nav_time = now
                elif norm_y < -0.4:
                    l_app.navigate_selection(1)
                    self.last_listener_nav_time = now

            if btn_a and not self.last_btn_a_listener:
                self.logger.info("🔘 Button A click in SELECTING state: confirming selection...")
                if hasattr(l_app, "trigger_analysis"):
                    l_app.trigger_analysis(getattr(l_app, "selected_index", 0))
                elif hasattr(l_app, "select_track"):
                    l_app.select_track(getattr(l_app, "selected_index", 0))
                elif hasattr(l_app, "confirm_selection"):
                    l_app.confirm_selection()
            self.last_btn_a_listener = btn_a
        else:
            self.last_btn_a_listener = False

        # 0. BUTTON Y GESTURE: EMERGENCY STOP & CLOSE ACTIVE APP
        if btn_y and not self.last_btn_y:
            self.logger.info("[BUTTON Y CLICK] Universal EMERGENCY STOP triggered! Neutralizing drive...")
            if self.rover_ctrl:
                if hasattr(self.rover_ctrl, "emergency_stop"):
                    self.rover_ctrl.emergency_stop()
                elif hasattr(self.rover_ctrl, "stop"):
                    self.rover_ctrl.stop()
            self.is_armed = False
            self.teleop_enabled = False
            if self.app_manager:
                curr_app = self.app_manager.current_app_name
                if curr_app:
                    threading.Thread(target=self.app_manager.stop_app, args=(curr_app,), daemon=True).start()
            play_chime(self.config["chimes"]["emergency_stop"])
        self.last_btn_y = btn_y

        a_hold_sec = float(self.config["gestures"]["a_hold_sec"])
        b_hold_sec = float(self.config["gestures"]["b_hold_sec"])
        chord_abort_sec = float(self.config["gestures"]["chord_abort_sec"])

        # 0.5 CHORD ABORT GESTURE: SIMULTANEOUS A + B HOLD (1.0s)
        if btn_a and btn_b:
            if self.both_ab_press_start_time is None:
                self.both_ab_press_start_time = now
            hold_duration_ab = now - self.both_ab_press_start_time
            if hold_duration_ab >= chord_abort_sec and not self.ab_hold_triggered:
                self.ab_hold_triggered = True
                self.abort_audio_event.set()
                self.chord_suppress_until = now + self.chord_click_suppress_sec
                self.logger.info("🛑 [CHORD ABORT A+B 1.0s] Triggering immediate abort...")
                play_chime(self.config["chimes"]["chord_abort"])
        else:
            self.both_ab_press_start_time = None
            self.ab_hold_triggered = False

        # 1. BUTTON A GESTURES: HOLD -> ROVER MODE / APP LAUNCH
        if btn_a and not btn_b and not is_listener_selecting:
            if self.btn_a_press_start_time is None:
                self.btn_a_press_start_time = now
            hold_duration_a = now - self.btn_a_press_start_time
            if hold_duration_a >= a_hold_sec and not self.a_hold_triggered:
                is_neutral = not (btn_r or btn_zr) and (abs(norm_x) < 0.05 and abs(norm_y) < 0.05)
                if not is_neutral:
                    self.logger.warning("⚠️ [ARM INTERLOCK] Cannot arm rover: inputs not neutral")
                else:
                    self.a_hold_triggered = True
                    if self.rover_ctrl and hasattr(self.rover_ctrl, "reset_runaway"):
                        self.rover_ctrl.reset_runaway()
                    is_teleop_active = (
                        self.teleop_enabled or
                        (self.app_manager is not None and self.app_manager.current_app_name in ["joycon_teleop_app", "pokeball_teleop_app"])
                    )
                    if not is_teleop_active:
                        self.control_mode = "ROVER"
                        self.teleop_enabled = True
                        self.is_armed = True
                        if self.rover_ctrl:
                            self.rover_ctrl.set_drive(0.0, 0.0)
                        if self.app_manager:
                            def _launch_teleop():
                                try:
                                    self.app_manager.stop_all()
                                    self.app_manager.start_app_by_name("joycon_teleop_app")
                                except Exception as ex:
                                    self.logger.error("Failed launching joycon_teleop_app: %s", ex)
                            threading.Thread(target=_launch_teleop, daemon=True).start()
                        play_chime(self.config["chimes"]["arm_rover"])
                    else:
                        self.control_mode = "ROVER"
                        self.is_armed = True
                        if self.rover_ctrl:
                            self.rover_ctrl.set_drive(0.0, 0.0)
                        play_chime(self.config["chimes"]["arm_rover"])
        else:
            self.btn_a_press_start_time = None
            self.a_hold_triggered = False

        # 2. BUTTON B GESTURES: HOLD (2.0s) -> LISTENER APP / TAP -> AUX TOGGLE
        if btn_b and not btn_a:
            if not self.last_btn_b:
                self.button_b_click_event.set()
            if self.btn_b_press_start_time is None:
                self.btn_b_press_start_time = now
            hold_duration_b = now - self.btn_b_press_start_time
            if hold_duration_b >= b_hold_sec and not self.b_hold_triggered:
                self.b_hold_triggered = True
                self.logger.info("🎙️ [BUTTON B HOLD 2.0s] Stopping active apps and launching listener_app...")
                if self.app_manager:
                    def _launch_listener():
                        try:
                            self.app_manager.stop_all()
                            self.app_manager.start_app_by_name("listener_app")
                        except Exception as ex:
                            self.logger.error("Failed launching listener_app: %s", ex)
                    threading.Thread(target=_launch_listener, daemon=True).start()
                play_chime(self.config["chimes"]["app_start"])
        else:
            if self.btn_b_press_start_time is not None:
                duration_b = now - self.btn_b_press_start_time
                if 0.05 <= duration_b < b_hold_sec and not self.b_hold_triggered:
                    time_since_last_click = now - self.last_btn_b_click_time
                    is_double_tap = (time_since_last_click <= self.b_double_tap_sec)
                    self.last_btn_b_click_time = now

                    active_app_name = self.app_manager.current_app_name if self.app_manager else None

                    if active_app_name == "listener_app":
                        if is_double_tap:
                            if self.app_manager and self.app_manager.active_app:
                                l_app = self.app_manager.active_app
                                if hasattr(l_app, "abort_listen_event"):
                                    l_app.abort_listen_event.set()
                            play_chime(self.config["chimes"]["chord_abort"])
                        else:
                            if self.app_manager and self.app_manager.active_app:
                                l_app = self.app_manager.active_app
                                if hasattr(l_app, "start_listen_event"):
                                    l_app.start_listen_event.set()
                            self.button_b_click_event.set()
                    elif active_app_name == "beat_bandit_app":
                        self.button_b_click_event.set()
                    else:
                        is_teleop_active = (
                            self.teleop_enabled or
                            (self.app_manager is not None and self.app_manager.current_app_name in ["joycon_teleop_app", "pokeball_teleop_app"])
                        )
                        if is_teleop_active:
                            if self.control_mode == "ROVER":
                                self.control_mode = "AUX"
                                self.is_armed = False
                                if self.rover_ctrl:
                                    self.rover_ctrl.set_drive(0.0, 0.0)
                                self.logger.info("🔀 [MODE SWITCH] Button B clicked -> Switched to AUX Mode.")
                                play_chime(self.config["chimes"]["mode_switch_aux"])
                            else:
                                self.control_mode = "ROVER"
                                self.is_armed = True
                                if self.rover_ctrl:
                                    if hasattr(self.rover_ctrl, "reset_runaway"):
                                        self.rover_ctrl.reset_runaway()
                                    self.rover_ctrl.set_drive(0.0, 0.0)
                                self.logger.info("🏎️ [MODE SWITCH] Button B clicked -> Switched to ROVER Mode.")
                                play_chime(self.config["chimes"]["mode_switch_rover"])
                        self.button_b_click_event.set()
                self.btn_b_press_start_time = None
            self.b_hold_triggered = False

        # 3. TELEOPERATION ACTUATION
        if self.teleop_enabled or self.is_armed:
            if self.control_mode == "ROVER":
                # Speed Adjustments on rising edges of SR and SL with refractory debounce (250ms)
                if btn_sr and not self.last_btn_sr and (now - self.last_speed_step_sr_time) >= self.speed_step_cooldown_sec:
                    self.last_speed_step_sr_time = now
                    self.last_speed_step_time = now
                    if self.rover_ctrl:
                        new_pct = self.rover_ctrl.adjust_speed_pct(int(self.config["control"]["speed_step_pct"]))
                        self.logger.info("🚀 [SPEED STEP +5%%] Rover speed stepped up to %d%%", new_pct)
                        play_chime(self.config["chimes"]["speed_up"])

                if btn_sl and not self.last_btn_sl and (now - self.last_speed_step_sl_time) >= self.speed_step_cooldown_sec:
                    self.last_speed_step_sl_time = now
                    self.last_speed_step_time = now
                    if self.rover_ctrl:
                        new_pct = self.rover_ctrl.adjust_speed_pct(-int(self.config["control"]["speed_step_pct"]))
                        self.logger.info("🐢 [SPEED STEP -5%%] Rover speed stepped down to %d%%", new_pct)
                        play_chime(self.config["chimes"]["speed_down"])

                if btn_r and not btn_zr:
                    throttle = 1.0
                elif btn_zr and not btn_r:
                    throttle = -1.0
                else:
                    throttle = 0.0

                steering = norm_x
                gated_idle = (throttle == 0.0 and steering == 0.0)

                if self.rover_ctrl:
                    if self.is_armed:
                        self.rover_ctrl.set_drive(steering, throttle)
                    else:
                        self.rover_ctrl.set_drive(0.0, 0.0)

            elif self.control_mode == "AUX":
                throttle = 0.0
                steering = 0.0
                gated_idle = True
                if self.rover_ctrl:
                    self.rover_ctrl.set_drive(0.0, 0.0)

                if y_direction in ("up", "down") and abs(norm_y) >= abs(norm_x):
                    is_gantry_trigger = (self.last_y_direction == "center")
                    if is_gantry_trigger and not (self.is_busy or now < self.busy_until):
                        gantry_dir = "right" if y_direction == "up" else "left"
                        self._send_aux_request("/api/nudge_physical", {"id": 8, "direction": gantry_dir, "amount": self.gantry_step_ticks}, lock_duration=self.aux_lock_duration_sec)

                elif x_direction in ("left", "right") and abs(norm_x) > abs(norm_y):
                    is_pedestal_trigger = (self.last_x_direction == "center")
                    if is_pedestal_trigger and not (self.is_busy or now < self.busy_until):
                        self._send_aux_request("/api/pedestal_step", {"direction": x_direction}, lock_duration=self.aux_lock_duration_sec)

        else:
            throttle = 0.0
            steering = 0.0
            gated_idle = True
            if self.rover_ctrl:
                self.rover_ctrl.set_drive(0.0, 0.0)

        self.last_btn_b = btn_b
        self.last_btn_sr = btn_sr
        self.last_btn_sl = btn_sl
        self.last_x_direction = x_direction
        self.last_y_direction = y_direction

        self.telemetry["packet_count"] += 1
        self.telemetry["last_seen"] = now
        self.telemetry["battery_level"] = battery_level
        self.telemetry["control_mode"] = self.control_mode
        self.telemetry["is_armed"] = self.is_armed
        self.telemetry["buttons"] = {
            "r": btn_r, "zr": btn_zr, "sr": btn_sr, "sl": btn_sl,
            "a": btn_a, "b": btn_b, "x": btn_x, "y": btn_y,
            "plus": btn_plus, "home": btn_home, "r_stick": btn_r_stick
        }
        self.telemetry["stick"] = {"norm_x": round(norm_x, 3), "norm_y": round(norm_y, 3)}
        self.telemetry["accel"] = {"x": ax, "y": ay, "z": az, "mag": accel_mag, "baseline": round(self.baseline_accel_mag, 3)}
        self.telemetry["gyro"] = {"x": gx, "y": gy, "z": gz}
        self.telemetry["shake"] = {"detected": is_shake, "count": self.shake_count, "threshold": self.shake_threshold, "delta": shake_delta}
        self.telemetry["drivetrain"] = {"throttle": throttle, "steering": round(steering, 3), "gated_idle": gated_idle}
        self.write_telemetry()

    def start(self) -> None:
        if self.thread is None or not self.thread.is_alive():
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._run_loop, daemon=True, name="JoyConServiceWorker")
            self.thread.start()
            self.logger.info("JoyConService worker started.")

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2.0)
            self.thread = None
        self.logger.info("JoyConService worker stopped.")

    def _run_loop(self) -> None:
        # Intrinsic hardware worker loop for Linux /dev/hidraw
        pass


class JoyConApp(BaseApp):
    """Managed Teleoperation Application with Dual Rover / Aux Mode."""
    metadata = AppMetadata(
        name=_CONFIG["name"],
        title=_CONFIG["title"],
        description=_CONFIG["description"],
        version=_CONFIG["version"],
        tags=_CONFIG["tags"],
        icon=_CONFIG["icon"]
    )

    def __init__(self, rover_ctrl: Optional[Any] = None) -> None:
        super().__init__()
        self.config = _CONFIG
        self.api_url = f"http://{network_resolver.get_master_backend_ip()}:{network_resolver.get_ports()['master_api']}"
        self.rover_ctrl = rover_ctrl
        self.backend: Optional[RobotBackend] = None
        self.joycon_service: Optional[JoyConServiceDaemon] = None
        
        self.thread_pool = ThreadPoolExecutor(max_workers=2)
        self.control_mode = "ROVER"
        self.is_armed = False

        self.last_speed_step_time = 0.0
        self.speed_step_cooldown = float(self.config["control"]["speed_step_cooldown_sec"])

    def _play_chime(self, event_name: str) -> None:
        play_chime(event_name)

    def _send_aux_request(self, endpoint: str, payload: dict) -> None:
        def _work():
            try:
                url = f"{self.api_url}{endpoint}"
                data = json.dumps(payload).encode('utf-8')
                req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=2.5):
                    pass
            except Exception as e:
                self.logger.error("Aux API dispatch error (%s): %s", endpoint, e)
                raise RuntimeError(f"Aux API request failed for {endpoint}") from e
        self.thread_pool.submit(_work)

    def on_button_a_held(self):
        self.control_mode = "ROVER"
        self.is_armed = True
        if self.rover_ctrl:
            self.rover_ctrl.reset_runaway()
            self.rover_ctrl.set_drive(0.0, 0.0)
        self.logger.info("🏎️ [MODE SWITCH] Switched back to ROVER Mode and armed drivetrain.")
        self._play_chime(self.config["chimes"]["arm_rover"])

    def on_button_b_click(self):
        if self.control_mode == "ROVER":
            self.control_mode = "AUX"
            self.is_armed = False
            if self.rover_ctrl:
                self.rover_ctrl.set_drive(0.0, 0.0)
            self.logger.info("⚙️ [MODE SWITCH] Switched to AUX Mode. Drivetrain disarmed.")
            self._play_chime(self.config["chimes"]["mode_switch_aux"])
        else:
            self.control_mode = "ROVER"
            self.is_armed = True
            if self.rover_ctrl:
                self.rover_ctrl.reset_runaway()
            self.logger.info("🏎️ [MODE SWITCH] Switched to ROVER Mode.")
            self._play_chime(self.config["chimes"]["mode_switch_rover"])

    def on_button_b_hold(self):
        self.logger.info("🎙️ [BUTTON B HOLD 2.0s] Stopping active apps and launching listener_app...")
        if self.app_manager:
            self._play_chime(self.config["chimes"]["app_start"])
            self.thread_pool.submit(self._launch_listener)

    def _launch_listener(self):
        try:
            self.app_manager.stop_all()
            self.app_manager.start_app_by_name("listener_app")
        except Exception as ex:
            self.logger.error("Failed launching listener_app: %s", ex, exc_info=True)

    def on_button_y_click(self):
        self.logger.info("[BUTTON Y CLICK] Universal EMERGENCY STOP triggered! Neutralizing drive...")
        if self.rover_ctrl:
            self.rover_ctrl.emergency_stop()
        self.is_armed = False
        self._play_chime(self.config["chimes"]["emergency_stop"])
        if self.app_manager:
            curr_app = self.app_manager.current_app_name
            if curr_app:
                self.thread_pool.submit(self.app_manager.stop_app, curr_app)

    def on_state_update(self, state: JoyConState):
        if self.stop_event.is_set():
            return

        now = state.timestamp

        # Check runaway watchdog trip
        if self.rover_ctrl and getattr(self.rover_ctrl, "runaway_triggered", False):
            if self.is_armed:
                self.is_armed = False
                self.logger.critical("🚨 Drivetrain disarmed due to RUNAWAY WATCHDOG trip!")
                self._play_chime(self.config["chimes"]["runaway_stop"])
            return

        # Speed Stepping (SR / SL) with refractory debounce
        btn_sr = bool(state.buttons["sr"]) if "sr" in state.buttons else False
        btn_sl = bool(state.buttons["sl"]) if "sl" in state.buttons else False
        
        if (btn_sr or btn_sl) and (now - self.last_speed_step_time) > self.speed_step_cooldown:
            if self.rover_ctrl:
                delta = self.config["control"]["speed_step_pct"] if btn_sr else -self.config["control"]["speed_step_pct"]
                new_speed = self.rover_ctrl.adjust_speed_pct(delta)
                self.last_speed_step_time = now
                self._play_chime(self.config["chimes"]["speed_up"] if btn_sr else self.config["chimes"]["speed_down"])
                self.logger.info("Speed stepped to %d%%", new_speed)

        # Mode Actuation
        if self.control_mode == "ROVER" and self.is_armed and self.rover_ctrl:
            btn_r = bool(state.buttons["r"]) if "r" in state.buttons else False
            btn_zr = bool(state.buttons["zr"]) if "zr" in state.buttons else False
            throttle = 0.0
            if btn_r and not btn_zr:
                throttle = 1.0
            elif btn_zr and not btn_r:
                throttle = -1.0
            steering = state.stick_norm_x
            self.rover_ctrl.set_drive(steering, throttle)

        elif self.control_mode == "AUX":
            norm_x = state.stick_norm_x
            norm_y = state.stick_norm_y
            
            if norm_x < -0.35: x_dir = "left"
            elif norm_x > 0.35: x_dir = "right"
            else: x_dir = "center"
            
            if norm_y < -0.35: y_dir = "down"
            elif norm_y > 0.35: y_dir = "up"
            else: y_dir = "center"

            ticks = self.config["control"]["gantry_step_ticks"]
            if x_dir == "right":
                self._send_aux_request("/api/gantry_step", {"axis": "x", "ticks": ticks})
            elif x_dir == "left":
                self._send_aux_request("/api/gantry_step", {"axis": "x", "ticks": -ticks})
            if y_dir == "up":
                self._send_aux_request("/api/pedestal_step", {"ticks": ticks})
            elif y_dir == "down":
                self._send_aux_request("/api/pedestal_step", {"ticks": -ticks})

    def run(self, backend: RobotBackend, stop_event: threading.Event) -> None:
        self.backend = backend
        service = None
        if self.app_manager:
            if hasattr(self.app_manager, "joycon_service") and self.app_manager.joycon_service is not None:
                service = self.app_manager.joycon_service
            elif hasattr(self.app_manager, "pokeball_service") and self.app_manager.pokeball_service is not None:
                service = self.app_manager.pokeball_service

        if service is None:
            raise AttributeError("JoyConApp requires authoritative app_manager.joycon_service from daemon host")
        self.joycon_service = service

        if self.rover_ctrl is None:
            self.rover_ctrl = RoverController()
            self.rover_ctrl.start()

        self.is_armed = True
        self.control_mode = "ROVER"
        self.rover_ctrl.set_drive(0.0, 0.0)

        # Register pub/sub events
        self._cb_a_held = self.on_button_a_held
        self._cb_b_click = self.on_button_b_click
        self._cb_b_hold = self.on_button_b_hold
        self._cb_y_click = self.on_button_y_click
        self._cb_state = self.on_state_update

        self.joycon_service.register_event_callback(JoyConEvent.BUTTON_A_HELD_2S, self._cb_a_held)
        self.joycon_service.register_event_callback(JoyConEvent.BUTTON_B_SINGLE_CLICK, self._cb_b_click)
        self.joycon_service.register_event_callback(JoyConEvent.BUTTON_B_HOLD_2S, self._cb_b_hold)
        self.joycon_service.register_event_callback(JoyConEvent.BUTTON_Y_CLICK, self._cb_y_click)
        self.joycon_service.register_state_callback(self._cb_state)

        self.logger.info("JoyConApp enabled teleoperation on intrinsic JoyConServiceDaemon.")

        while not stop_event.is_set():
            stop_event.wait(0.1)

    def on_stop(self) -> None:
        if self.joycon_service:
            self.joycon_service.unregister_event_callback(JoyConEvent.BUTTON_A_HELD_2S, getattr(self, "_cb_a_held", self.on_button_a_held))
            self.joycon_service.unregister_event_callback(JoyConEvent.BUTTON_B_SINGLE_CLICK, getattr(self, "_cb_b_click", self.on_button_b_click))
            self.joycon_service.unregister_event_callback(JoyConEvent.BUTTON_B_HOLD_2S, getattr(self, "_cb_b_hold", self.on_button_b_hold))
            self.joycon_service.unregister_event_callback(JoyConEvent.BUTTON_Y_CLICK, getattr(self, "_cb_y_click", self.on_button_y_click))
            self.joycon_service.unregister_state_callback(getattr(self, "_cb_state", self.on_state_update))
            
        self.is_armed = False
        if self.rover_ctrl:
            self.rover_ctrl.emergency_stop()
        self.thread_pool.shutdown(wait=False)
        self.logger.info("JoyConApp stopped.")
