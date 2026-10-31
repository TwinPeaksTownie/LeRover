import copy
import json
import logging
import os
import threading
import time
from typing import Optional, Dict, Any, Tuple

try:
    from pi4b.utils.math import apply_asymmetric_slew
except ImportError:
    from utils.math import apply_asymmetric_slew

try:
    import serial
except ImportError:
    serial = None

logger = logging.getLogger("drivetrain")


class DrivetrainController:
    """
    Standalone hardware controller for the Overlander-4 differential-drive wheels via Adafruit KB2040.
    Owns wheel kinematics, linear steering trim, constant-rate physical acceleration management
    (50 us/sec across the 500 us span, taking 10s to reach 100% full speed and decoupled from the
    max_speed_pct ceiling for both driving and stationary turning, with 1.5s coast and 0.25s brake),
    config persistence, and the 30 Hz serial loop.
    """

    def __init__(self, config_dir: str = "config"):
        self.config_dir = config_dir
        self.rover_cfg_path = os.path.join(self.config_dir, "rover_config.json")
        self.net_cfg_path = os.path.join(self.config_dir, "network_config.json")

        self.rover_config = self._load_json(self.rover_cfg_path)
        self.net_config = self._load_json(self.net_cfg_path)

        # Hardware serial port settings
        self.serial_port = self.net_config["hardware"]["rover_serial_port"]
        self.baudrate = int(self.net_config["hardware"]["rover_baudrate"])

        # PWM limits
        self.neutral_pulse_us = int(self.rover_config["pwm"]["neutral_pulse_us"])
        self.min_pulse_us = int(self.rover_config["pwm"]["min_pulse_us"])
        self.max_pulse_us = int(self.rover_config["pwm"]["max_pulse_us"])
        self.max_pulse_offset = int(self.rover_config["pwm"]["max_pulse_offset"])
        self.max_speed_pct = int(self.rover_config["pwm"]["max_speed_pct"])

        # Control & Slew parameters
        self.command_timeout_sec = float(self.rover_config["control"]["command_timeout_sec"])
        self.accel_rate_us_per_sec = float(self.rover_config["control"]["accel_rate_us_per_sec"])
        self.accel_time_sec = float(self.rover_config["control"]["accel_time_sec"])
        self.decel_time_sec = float(self.rover_config["control"]["decel_time_sec"])
        self.coast_decel_time_sec = float(self.rover_config["control"]["coast_decel_time_sec"])
        self.steering_trim = float(self.rover_config["control"]["steering_trim"])
        self.speed_step_pct = int(self.rover_config["control"]["speed_step_pct"])
        self.min_speed_pct = int(self.rover_config["control"]["min_speed_pct"])
        self.max_speed_pct_limit = int(self.rover_config["control"]["max_speed_pct_limit"])
        self.loop_rate_hz = float(self.rover_config["control"]["loop_rate_hz"])

        # Serial hardware interface settings
        self.assert_dtr = bool(self.rover_config["hardware_interface"]["assert_dtr"])
        self.assert_rts = bool(self.rover_config["hardware_interface"]["assert_rts"])
        self.serial_timeout = float(self.rover_config["hardware_interface"]["serial_timeout_sec"])
        self.write_timeout = float(self.rover_config["hardware_interface"]["write_timeout_sec"])
        self.max_consecutive_write_failures = int(self.rover_config["hardware_interface"]["max_consecutive_write_failures"])
        self.stat_timeout_sec = float(self.rover_config["hardware_interface"]["stat_timeout_sec"])

        # Live Drivetrain State
        self._target_x: float = 0.0
        self._target_y: float = 0.0
        self._target_brake: bool = False
        self._armed: bool = False
        self._last_drive_update: float = 0.0
        self._last_stat_time: float = 0.0
        self._rx_buffer: str = ""
        self._current_left_val: float = 0.0
        self._current_right_val: float = 0.0
        self.telemetry: Dict[str, Any] = {
            "mode": "DISCONNECTED",
            "left_out": 0,
            "right_out": 0,
        }

        # Isolated locks: _lock for fast in-memory state, _save_lock for SD card persistence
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

    def start(self) -> None:
        self._stop_event.clear()
        if not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._loop, daemon=True, name="DrivetrainLoop")
            self._thread.start()
            logger.info("Started Drivetrain hardware loop on %s", self.serial_port)

    def stop(self) -> None:
        with self._lock:
            self._target_x = 0.0
            self._target_y = 0.0
            self._target_brake = False
            self._armed = False
            self._last_drive_update = time.monotonic()
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def emergency_stop(self) -> None:
        with self._lock:
            self._target_x = 0.0
            self._target_y = 0.0
            self._target_brake = False
            self._armed = False
            self._current_left_val = 0.0
            self._current_right_val = 0.0
            self.telemetry["left_out"] = 0
            self.telemetry["right_out"] = 0
        logger.critical("EMERGENCY STOP on Drivetrain! Disarmed to 0 duty cycle.")

    def set_max_speed_pct(self, val: float) -> int:
        with self._lock:
            clamped = int(round(float(val)))
            self.max_speed_pct = max(self.min_speed_pct, min(self.max_speed_pct_limit, clamped))
            self.max_pulse_offset = int(round((self.max_pulse_us - self.neutral_pulse_us) * (self.max_speed_pct / 100.0)))
            self.rover_config["pwm"]["max_speed_pct"] = self.max_speed_pct
            self.rover_config["pwm"]["max_pulse_offset"] = self.max_pulse_offset
            snapshot = copy.deepcopy(self.rover_config)
            new_speed = self.max_speed_pct
        self._save_json_atomic(self.rover_cfg_path, snapshot)
        return new_speed

    def change_speed_limit(self, delta: int) -> int:
        with self._lock:
            target_pct = self.max_speed_pct + int(delta)
        return self.set_max_speed_pct(target_pct)

    def set_drive(self, x: float, y: float, brake: bool = False, armed: bool = True) -> None:
        x_clamped = max(-1.0, min(1.0, float(x)))
        y_clamped = max(-1.0, min(1.0, float(y)))
        with self._lock:
            self._target_x = x_clamped
            self._target_y = y_clamped
            self._target_brake = bool(brake)
            self._armed = bool(armed)
            self._last_drive_update = time.monotonic()

    def step_values(self, x: float, y: float, brake: bool = False, armed: bool = True) -> Tuple[int, int]:
        """Advances the linear drivetrain slew ramp by one control cycle while preserving mechanical steering trim."""
        with self._lock:
            if not armed:
                self._current_left_val = 0.0
                self._current_right_val = 0.0
                return 0, 0

            trim = self.steering_trim
            decel_time = self.decel_time_sec if brake else self.coast_decel_time_sec
            loop_hz = max(1.0, self.loop_rate_hz)
            full_span_us = max(1, self.max_pulse_us - self.neutral_pulse_us)
            speed_cap_norm = self.max_speed_pct / 100.0

            if brake:
                target_left = 0.0
                target_right = 0.0
            else:
                throttle = float(y)
                steering = float(x) + (trim * throttle)
                raw_left = max(-1.0, min(1.0, throttle + steering))
                raw_right = max(-1.0, min(1.0, throttle - steering))
                target_left = raw_left * speed_cap_norm
                target_right = raw_right * speed_cap_norm

            accel_step = (
                self.accel_rate_us_per_sec / (full_span_us * loop_hz)
                if self.accel_rate_us_per_sec > 0.0
                else 1.0
            )
            decel_step = (1.0 / (decel_time * loop_hz)) if decel_time > 0.0 else 1.0

            self._current_left_val = apply_asymmetric_slew(
                self._current_left_val, target_left, accel_step, decel_step
            )
            if abs(self._current_left_val - target_left) < 1e-9:
                self._current_left_val = target_left

            self._current_right_val = apply_asymmetric_slew(
                self._current_right_val, target_right, accel_step, decel_step
            )
            if abs(self._current_right_val - target_right) < 1e-9:
                self._current_right_val = target_right

            left_pulse = self.neutral_pulse_us + int(round(self._current_left_val * full_span_us))
            right_pulse = self.neutral_pulse_us - int(round(self._current_right_val * full_span_us))

            left_pulse = max(self.min_pulse_us, min(self.max_pulse_us, left_pulse))
            right_pulse = max(self.min_pulse_us, min(self.max_pulse_us, right_pulse))
            return left_pulse, right_pulse

    def get_telemetry(self) -> Dict[str, Any]:
        with self._lock:
            data = dict(self.telemetry)
            data["target_x"] = self._target_x
            data["target_y"] = self._target_y
            data["current_left_val"] = round(self._current_left_val, 4)
            data["current_right_val"] = round(self._current_right_val, 4)
            data["max_speed_pct"] = self.max_speed_pct
            data["connected"] = (data["mode"] == "CONNECTED")
            return data

    def _reset_usb_device(self) -> None:
        """Issues USBDEVFS_RESET ioctl on the underlying Linux USB device when CDC ACM stalls."""
        try:
            import fcntl  # type: ignore
            tty_name = os.path.basename(os.path.realpath(self.serial_port))
            usb_dev_dir = os.path.realpath(f"/sys/class/tty/{tty_name}/device/..")
            bus_path = os.path.join(usb_dev_dir, "busnum")
            dev_path = os.path.join(usb_dev_dir, "devnum")
            if os.path.exists(bus_path) and os.path.exists(dev_path):
                with open(bus_path, "r", encoding="utf-8") as fb:
                    busnum = int(fb.read().strip())
                with open(dev_path, "r", encoding="utf-8") as fd_num:
                    devnum = int(fd_num.read().strip())
                usb_node = f"/dev/bus/usb/{busnum:03d}/{devnum:03d}"
                fd = os.open(usb_node, os.O_WRONLY)
                try:
                    fcntl.ioctl(fd, 21780, 0)
                    logger.info("Issued USBDEVFS_RESET on %s for %s", usb_node, self.serial_port)
                finally:
                    os.close(fd)
        except Exception as e_usb:
            logger.debug("USBDEVFS_RESET skipped or failed: %s", e_usb)

    def _ingest_serial_chunk(self, chunk: str, now: float) -> None:
        with self._lock:
            self._rx_buffer += chunk
            while "\n" in self._rx_buffer:
                line, self._rx_buffer = self._rx_buffer.split("\n", 1)
                if line.strip().startswith("STAT:"):
                    self._last_stat_time = now
            self._update_connection_mode(now)

    def _update_connection_mode(self, now: float) -> None:
        with self._lock:
            is_alive = (self._last_stat_time > 0.0) and ((now - self._last_stat_time) <= self.stat_timeout_sec)
            self.telemetry["mode"] = "CONNECTED" if is_alive else "DISCONNECTED"

    def _loop(self) -> None:
        ser = None
        consecutive_write_failures = 0

        while not self._stop_event.is_set():
            if ser is None:
                try:
                    if serial is None:
                        raise ImportError("pyserial is not installed")
                    ser = serial.Serial(
                        self.serial_port,
                        self.baudrate,
                        timeout=self.serial_timeout,
                        write_timeout=self.write_timeout,
                    )
                    ser.dtr = self.assert_dtr
                    if self.assert_rts:
                        ser.rts = True
                    # Allow USB CDC ACM line state handshake to settle
                    time.sleep(0.3)
                    if hasattr(ser, "reset_input_buffer"):
                        ser.reset_input_buffer()
                    if hasattr(ser, "reset_output_buffer"):
                        ser.reset_output_buffer()
                    consecutive_write_failures = 0
                    with self._lock:
                        self._rx_buffer = ""
                        self._update_connection_mode(time.monotonic())
                    logger.info("Successfully opened Drivetrain port %s (awaiting KB2040 STAT heartbeat)", self.serial_port)
                except Exception as e:
                    logger.warning("Failed to open Drivetrain port %s: %s", self.serial_port, e)
                    with self._lock:
                        self.telemetry["mode"] = "DISCONNECTED"
                    time.sleep(1.0)
                if ser is None:
                    continue

            loop_start = time.monotonic()
            now = loop_start

            with self._lock:
                if (now - self._last_drive_update) > self.command_timeout_sec:
                    self._target_x = 0.0
                    self._target_y = 0.0
                    self._target_brake = False
                x = self._target_x
                y = self._target_y
                brake = self._target_brake
                armed = self._armed

            left_pulse, right_pulse = self.step_values(x, y, brake=brake, armed=armed)
            cmd_str = f"CMD:{left_pulse},{right_pulse},{self.neutral_pulse_us},0\n"

            with self._lock:
                self.telemetry["left_out"] = left_pulse
                self.telemetry["right_out"] = right_pulse

            if ser and ser.is_open:
                try:
                    waiting = ser.in_waiting
                    if waiting > 0:
                        raw_in = ser.read(waiting).decode("utf-8", errors="ignore")
                        self._ingest_serial_chunk(raw_in, now)
                    else:
                        self._update_connection_mode(now)
                    ser.write(cmd_str.encode("utf-8"))
                    consecutive_write_failures = 0
                except Exception as e:
                    consecutive_write_failures += 1
                    logger.warning(
                        "Serial write error (%d/%d): %s",
                        consecutive_write_failures,
                        self.max_consecutive_write_failures,
                        e,
                    )
                    if consecutive_write_failures >= self.max_consecutive_write_failures:
                        logger.error("Too many consecutive write failures (%d). Reconnecting port.", consecutive_write_failures)
                        try:
                            if hasattr(ser, "reset_output_buffer"):
                                ser.reset_output_buffer()
                            ser.dtr = False
                            ser.rts = False
                            ser.close()
                        except Exception as e_close:
                            logger.debug("Serial close exception: %s", e_close)
                        ser = None
                        self._reset_usb_device()
                        with self._lock:
                            self.telemetry["mode"] = "DISCONNECTED"
                        time.sleep(1.0)

            elapsed = time.monotonic() - loop_start
            sleep_time = max(0.005, (1.0 / max(1.0, self.loop_rate_hz)) - elapsed)
            time.sleep(sleep_time)

        if ser and ser.is_open:
            disarm_cmd = f"CMD:0,0,{self.neutral_pulse_us},0\n"
            try:
                ser.write(disarm_cmd.encode("utf-8"))
                ser.flush()
            except Exception as e_stop:
                logger.warning("Failed to write disarm stop on Drivetrain shutdown: %s", e_stop)
            finally:
                ser.close()
