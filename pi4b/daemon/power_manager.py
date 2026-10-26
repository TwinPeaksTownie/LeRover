#!/usr/bin/env python3
"""Single-responsibility BusPowerManager module for SO-101 robot hardware.
Monitors 12V bus voltage, manages connection state machine (CONNECTED, DISCONNECTED, POGO_DISCONNECTED),
and evaluates live servo telemetry against config/power_config.json.
"""

import json
import logging
import os
import threading
import time
from typing import Optional, Callable

logger = logging.getLogger("power_manager")


def load_power_config(config_dir: str = "config") -> dict:
    fpath = os.path.join(config_dir, "power_config.json")
    if not os.path.exists(fpath):
        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        fpath = os.path.join(repo_root, "config", "power_config.json")
    if not os.path.exists(fpath):
        raise FileNotFoundError(f"Missing required power config: {fpath}")
    with open(fpath, "r", encoding="utf-8") as f:
        return json.load(f)


class BusPowerManager:
    """Dedicated manager for servo bus power monitoring and auto-recovery state machine."""

    def __init__(
        self,
        config_dir: str = "config",
        ctrl=None,
        on_resync_callback: Optional[Callable[[], bool]] = None,
        is_busy_callback: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.config_dir = config_dir
        self.ctrl = ctrl
        self.on_resync_callback = on_resync_callback
        self.is_busy_callback = is_busy_callback
        self.config = load_power_config(self.config_dir)
        self.min_bus_voltage = float(self.config["min_bus_voltage"])
        self.poll_interval_sec = float(self.config["poll_interval_sec"])
        self.disconnect_fail_limit = int(self.config["disconnect_fail_limit"])
        self.pogo_fail_limit = int(self.config["pogo_fail_limit"])
        self.settle_delay_sec = float(self.config["settle_delay_sec"])

        self.state: str = "DISCONNECTED"
        self.error_msg: Optional[str] = "12V Main Power Supply OFF"
        self.pogo_connected: bool = False
        self.bus_voltage: float = 0.0
        self._pogo_fail_count: int = 0
        self._fail_count: int = 0
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._monitor_thread: Optional[threading.Thread] = None

    def evaluate_servo_telemetry(self, s_tel: dict) -> dict:
        """Evaluates live FeetechController telemetry against min_bus_voltage from power_config.json."""
        raw_volt = s_tel["bus_voltage"]
        bus_v = float(raw_volt) if raw_volt is not None else 0.0
        servos_dict = s_tel["servos"]
        is_powered = bool(s_tel["active"] and raw_volt is not None and bus_v >= self.min_bus_voltage)
        pogo_conn = bool(
            is_powered
            and all(bool(servos_dict[sid]["connected"]) for sid in range(1, 7) if sid in servos_dict)
        )

        with self._lock:
            self.bus_voltage = bus_v
            previous_state = self.state

            if is_powered:
                self._fail_count = 0
                if previous_state == "DISCONNECTED" and self.on_resync_callback:
                    try:
                        resync_ok = bool(self.on_resync_callback())
                        if not resync_ok:
                            logger.warning("Hardware resync callback reported failure during power restoration.")
                    except Exception as ex:
                        logger.error("Exception during power restoration resync callback: %s", ex)

                if pogo_conn:
                    self._pogo_fail_count = 0
                    self.pogo_connected = True
                    self.state = "CONNECTED"
                    self.error_msg = None
                else:
                    self._pogo_fail_count += 1
                    if self._pogo_fail_count >= self.pogo_fail_limit or not self.pogo_connected:
                        self.pogo_connected = False
                        self.state = "POGO_DISCONNECTED"
                        self.error_msg = "Pogo connector disconnected (Arm Servos 1-6 offline)"
            else:
                self._fail_count += 1
                if self._fail_count >= self.disconnect_fail_limit or previous_state == "DISCONNECTED":
                    self.pogo_connected = False
                    self.state = "DISCONNECTED"
                    self.error_msg = "12V Main Power Supply OFF"

            servos_powered = self.state in ("CONNECTED", "POGO_DISCONNECTED")
            return {
                "state": self.state,
                "servos_powered": servos_powered,
                "pogo_connected": self.pogo_connected,
                "battery_volts": self.bus_voltage,
                "power_mode": "12V_ACTIVE" if servos_powered else "NO_12V",
                "error": self.error_msg,
            }

    def is_connected(self) -> bool:
        """Returns True if 12V main bus power is present."""
        with self._lock:
            return self.state in ("CONNECTED", "POGO_DISCONNECTED")

    def get_state_summary(self) -> dict:
        """Returns current power state, voltage, and error string."""
        with self._lock:
            return {
                "state": self.state,
                "connected": self.state in ("CONNECTED", "POGO_DISCONNECTED"),
                "pogo_connected": self.pogo_connected,
                "voltage": self.bus_voltage,
                "error": self.error_msg,
            }
