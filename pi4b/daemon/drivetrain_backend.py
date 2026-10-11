import json
import logging
import os
import threading
import time
from typing import Optional, Dict, Any

from utils.math import apply_asymmetric_slew

logger = logging.getLogger("drivetrain")

class DrivetrainBackend:
    """Standalone thread-safe controller for Overlander-4 PWM wheel motors via Adafruit KB2040."""

    def __init__(self, config_dir: str = "config"):
        self.config_dir = config_dir
        self.rover_cfg_path = os.path.join(self.config_dir, "rover_config.json")
        self.net_cfg_path = os.path.join(self.config_dir, "network_config.json")
        
        self.config = self._load_json(self.rover_cfg_path)
        self.net_config = self._load_json(self.net_cfg_path)
        
        self.serial_port = self.net_config["hardware"]["rover_serial_port"]
        self.baudrate = self.net_config["hardware"]["rover_baudrate"]

        # PWM and Control limits
        self.neutral_pulse_us = int(self.config["pwm"]["neutral_pulse_us"])
        self.min_pulse_us = int(self.config["pwm"]["min_pulse_us"])
        self.max_pulse_us = int(self.config["pwm"]["max_pulse_us"])
        self.max_pulse_offset = int(self.config["pwm"]["max_pulse_offset"])
        self.max_speed_pct = int(self.config["pwm"]["max_speed_pct"])
        self.accel_time_sec = float(self.config["control"]["accel_time_sec"])
        self.decel_time_sec = float(self.config["control"]["decel_time_sec"])
        self.command_timeout_sec = float(self.config["control"]["command_timeout_sec"])
        self.steering_trim = float(self.config["control"]["steering_trim"])
        self.loop_rate_hz = float(self.config["control"]["loop_rate_hz"])
        
        # Hardware limits
        self.assert_dtr = bool(self.config["hardware_interface"]["assert_dtr"])
        self.assert_rts = bool(self.config["hardware_interface"]["assert_rts"])
        self.serial_timeout = float(self.config["hardware_interface"]["serial_timeout_sec"])
        self.write_timeout = float(self.config["hardware_interface"]["write_timeout_sec"])
        self.max_consecutive_write_failures = int(self.config["hardware_interface"]["max_consecutive_write_failures"])
        
        # Safety
        self.runaway_enabled = bool(self.config["safety"]["runaway_detection_enabled"])
        self.runaway_timeout_sec = float(self.config["safety"]["runaway_timeout_sec"])
        self.neutral_deadband_us = int(self.config["safety"]["neutral_deadband_us"])
        
        self.max_unchanged_cycles = max(1, int(self.runaway_timeout_sec * self.loop_rate_hz))
        self.unchanged_pulse_cycles = 0
        self.runaway_triggered = False
        
        self._last_tracked_left = self.neutral_pulse_us
        self._last_tracked_right = self.neutral_pulse_us

        self._lock = threading.Lock()
        self._target_x: float = 0.0
        self._target_y: float = 0.0
        self._last_drive_update: float = 0.0
        
        self._current_left_val: float = 0.0
        self._current_right_val: float = 0.0
        
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        
        self.telemetry: Dict[str, Any] = {
            "mode": "DISCONNECTED",
            "left_out": self.neutral_pulse_us,
            "right_out": self.neutral_pulse_us,
            "runaway_triggered": False
        }

    def _load_json(self, path: str) -> dict:
        if not os.path.exists(path):
            return {}
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def start(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_thread = threading.Thread(target=self._uart_loop, daemon=True, name="DrivetrainLoop")
        self._worker_thread.start()
        logger.info("Started Drivetrain hardware loop on %s", self.serial_port)

    def stop(self) -> None:
        with self._lock:
            self._target_x = 0.0
            self._target_y = 0.0
            self._last_drive_update = time.time()
        self._stop_event.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=2.0)

    def emergency_stop(self) -> None:
        with self._lock:
            self._target_x = 0.0
            self._target_y = 0.0
            self._current_left_val = 0.0
            self._current_right_val = 0.0
            self.runaway_triggered = True
            self.telemetry["runaway_triggered"] = True
        logger.critical("EMERGENCY STOP on Drivetrain! Clamped to neutral.")

    def reset_runaway(self) -> None:
        with self._lock:
            self.runaway_triggered = False
            self.unchanged_pulse_cycles = 0
            self._last_tracked_left = self.neutral_pulse_us
            self._last_tracked_right = self.neutral_pulse_us
            self.telemetry["runaway_triggered"] = False
        logger.info("Drivetrain runaway failsafe latch reset.")

    def change_speed_limit(self, delta: int) -> int:
        with self._lock:
            self.max_speed_pct = max(10, min(100, self.max_speed_pct + delta))
            return self.max_speed_pct

    def set_drive(self, x: float, y: float) -> None:
        """Sets normalized drive targets (-1.0 to 1.0)."""
        x_clamped = max(-1.0, min(1.0, float(x)))
        y_clamped = max(-1.0, min(1.0, float(y)))
        
        with self._lock:
            self._target_x = x_clamped
            self._target_y = y_clamped
            self._last_drive_update = time.time()

    def get_telemetry(self) -> dict:
        with self._lock:
            data = dict(self.telemetry)
            data["target_x"] = self._target_x
            data["target_y"] = self._target_y
            data["max_speed_pct"] = self.max_speed_pct
            return data

    def _uart_loop(self) -> None:
        ser = None
        consecutive_write_failures = 0
        
        while not self._stop_event.is_set():
            if ser is None:
                try:
                    import serial
                    ser = serial.Serial(self.serial_port, self.baudrate, timeout=self.serial_timeout, write_timeout=self.write_timeout)
                    ser.dtr = self.assert_dtr
                    if self.assert_rts:
                        ser.rts = True
                    consecutive_write_failures = 0
                    self.telemetry["mode"] = "CONNECTED"
                except Exception as e:
                    logger.warning("Failed to open Drivetrain port %s: %s", self.serial_port, e)
                    time.sleep(2.0)
                    continue

            loop_start = time.time()
            now = loop_start

            with self._lock:
                # Command timeout watchdog
                if (now - self._last_drive_update) > self.command_timeout_sec:
                    self._target_x = 0.0
                    self._target_y = 0.0
                
                x = self._target_x
                y = self._target_y
                trim = self.steering_trim

            # Arcade kinematics
            throttle = y
            steering = x + (trim * throttle)
            
            target_left = max(-1.0, min(1.0, throttle + steering))
            target_right = max(-1.0, min(1.0, throttle - steering))

            # Apply slew rate (optional, can be bypassed if direct control preferred)
            # using math util for linear slew rate limiting
            accel_step = 1.0 / (self.accel_time_sec * self.loop_rate_hz) if self.accel_time_sec > 0 else 1.0
            decel_step = 1.0 / (self.decel_time_sec * self.loop_rate_hz) if self.decel_time_sec > 0 else 1.0
            
            self._current_left_val = apply_asymmetric_slew(self._current_left_val, target_left, accel_step, decel_step)
            self._current_right_val = apply_asymmetric_slew(self._current_right_val, target_right, accel_step, decel_step)
            
            left_pulse = self.neutral_pulse_us + int(self._current_left_val * self.max_pulse_offset)
            right_pulse = self.neutral_pulse_us - int(self._current_right_val * self.max_pulse_offset)
            
            left_pulse = max(self.min_pulse_us, min(self.max_pulse_us, left_pulse))
            right_pulse = max(self.min_pulse_us, min(self.max_pulse_us, right_pulse))

            # Runaway watchdog
            is_active_non_neutral = (abs(left_pulse - self.neutral_pulse_us) > self.neutral_deadband_us or
                                     abs(right_pulse - self.neutral_pulse_us) > self.neutral_deadband_us)

            if self.runaway_enabled and is_active_non_neutral:
                if left_pulse == self._last_tracked_left and right_pulse == self._last_tracked_right:
                    self.unchanged_pulse_cycles += 1
                    if self.unchanged_pulse_cycles >= self.max_unchanged_cycles and not self.runaway_triggered:
                        self.runaway_triggered = True
                        logger.critical("Runaway detected! Static cmd held for %.1fs. Failsafe to neutral.", self.runaway_timeout_sec)
                else:
                    self._last_tracked_left = left_pulse
                    self._last_tracked_right = right_pulse
                    self.unchanged_pulse_cycles = 0
            else:
                self._last_tracked_left = left_pulse
                self._last_tracked_right = right_pulse
                self.unchanged_pulse_cycles = 0

            if self.runaway_triggered:
                left_pulse = self.neutral_pulse_us
                right_pulse = self.neutral_pulse_us
                self._current_left_val = 0.0
                self._current_right_val = 0.0

            cmd_str = f"CMD:{left_pulse},{right_pulse},{self.neutral_pulse_us},0\n"

            with self._lock:
                self.telemetry["left_out"] = left_pulse
                self.telemetry["right_out"] = right_pulse
                self.telemetry["runaway_triggered"] = self.runaway_triggered

            if ser and ser.is_open:
                try:
                    ser.write(cmd_str.encode('utf-8'))
                    if hasattr(ser, 'reset_input_buffer'):
                        ser.reset_input_buffer()
                    elif hasattr(ser, 'read_all'):
                        ser.read_all()
                    consecutive_write_failures = 0
                except Exception as e:
                    consecutive_write_failures += 1
                    logger.warning("Serial write error: %s", e)
                    if consecutive_write_failures >= self.max_consecutive_write_failures:
                        logger.error("Max write failures exceeded. Closing port.")
                        ser.close()
                        ser = None

            elapsed = time.time() - loop_start
            sleep_time = max(0.005, (1.0 / self.loop_rate_hz) - elapsed)
            time.sleep(sleep_time)

        if ser and ser.is_open:
            neutral_cmd = f"CMD:{self.neutral_pulse_us},{self.neutral_pulse_us},{self.neutral_pulse_us},0\n"
            try:
                ser.write(neutral_cmd.encode('utf-8'))
                ser.flush()
            finally:
                ser.close()
