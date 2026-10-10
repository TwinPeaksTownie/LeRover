import logging
import math
import os
import struct
import sys
import time
from typing import Dict, Any, Optional, Tuple, List

try:
    import hid
except ImportError:
    hid = None

logger = logging.getLogger("joycon.driver")

_CONFIG = {
    "hardware": {
        "vendor_id": 0x057E,
        "product_ids": {
            "joycon_l": 0x2006,
            "joycon_r": 0x2007,
            "pro_controller": 0x2009
        },
        "mac_address": "UNKNOWN"
    },
    "control": {
        "deadzone": 0.1,
        "stick_center_x": 2048,
        "stick_center_y": 2048,
        "stick_min_default": 0,
        "stick_max_default": 4095
    },
    "imu": {
        "accel_scale_g": 4096.0,
        "gyro_scale_dps": 13371.0,
        "gyro_deadband_dps": 2.0,
        "gyro_offset_default": [0, 0, 0]
    }
}

VENDOR_ID = _CONFIG["hardware"]["vendor_id"]
JOYCON_L_PID = _CONFIG["hardware"]["product_ids"]["joycon_l"]
JOYCON_R_PID = _CONFIG["hardware"]["product_ids"]["joycon_r"]
PRO_CTRL_PID = _CONFIG["hardware"]["product_ids"]["pro_controller"]
JOYCON_PIDS = (JOYCON_L_PID, JOYCON_R_PID, PRO_CTRL_PID)

class JoyConDriver:
    """Manages raw HID communication with a Nintendo Switch Joy-Con."""

    RUMBLE_NEUTRAL = b"\x00\x01\x40\x40\x00\x01\x40\x40"

    def __init__(self, vendor_id: int = VENDOR_ID, product_id: Optional[int] = None):
        self.config = _CONFIG
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.device = None
        self.mac_address: str = "UNKNOWN"
        self.controller_type: str = "UNKNOWN"
        self.is_left: bool = False
        self.packet_counter = 0

        self.accel_offset = [0, 0, 0]
        self.accel_coeff = [1.0, 1.0, 1.0]
        self.gyro_offset = list(self.config["imu"]["gyro_offset_default"])
        self.gyro_coeff = [1.0, 1.0, 1.0]
        self.stick_cal = {
            "center_x": self.config["control"]["stick_center_x"],
            "center_y": self.config["control"]["stick_center_y"],
            "min_x": self.config["control"]["stick_min_default"],
            "max_x": self.config["control"]["stick_max_default"],
            "min_y": self.config["control"]["stick_min_default"],
            "max_y": self.config["control"]["stick_max_default"],
        }

    @staticmethod
    def find_devices() -> List[Dict[str, Any]]:
        matched = []
        if hid is None:
            return matched
            
        try:
            raw_devices = hid.enumerate(VENDOR_ID, 0)
        except Exception as e:
            logger.warning("hid.enumerate error: %s", e)
            return []

        for d in raw_devices:
            pid = d.get("product_id")
            if pid in JOYCON_PIDS:
                matched.append(d)
        return matched

    def open(self) -> bool:
        devices = self.find_devices()
        if not devices:
            return False

        target_device = devices[0]
        self.product_id = int(target_device["product_id"])
        self.is_left = (self.product_id == JOYCON_L_PID)
        self.controller_type = "Joy-Con (L)" if self.is_left else ("Joy-Con (R)" if self.product_id == JOYCON_R_PID else "Pro Controller")

        try:
            self.device = hid.device()
            self.device.open_path(target_device["path"])
            self.device.set_nonblocking(False)
            logger.info("Opened HID device: %s", self.controller_type)
        except Exception as e:
            logger.error("Failed to open HID device: %s", e)
            self.device = None
            return False

        self._enable_sensors_and_full_reports()
        return True

    def close(self) -> None:
        if self.device:
            try:
                self.device.close()
            except Exception:
                pass
            self.device = None

    def _write_output_report(self, cmd: bytes, subcmd: bytes, args: bytes = b"", rumble: Optional[bytes] = None) -> None:
        if rumble is None:
            rumble = self.RUMBLE_NEUTRAL

        packet = b"".join([
            cmd,
            self.packet_counter.to_bytes(1, "little"),
            rumble,
            subcmd,
            args
        ])
        self.packet_counter = (self.packet_counter + 1) & 0x0F

        if self.device:
            self.device.write(packet)

    def _enable_sensors_and_full_reports(self) -> None:
        try:
            self._write_output_report(b"\x01", b"\x40", b"\x01")
            time.sleep(0.02)
            self._write_output_report(b"\x01", b"\x03", b"\x30")
            time.sleep(0.02)
            logger.info("Enabled 60Hz standard 0x30 reporting mode.")
        except Exception as e:
            logger.error("Failed to enable 60Hz report mode: %s", e)

    def read_report(self, timeout_ms: int = 50) -> Optional[bytes]:
        if not self.device:
            return None
        data = bytes(self.device.read(49, timeout_ms=timeout_ms))
        if not data:
            return None
        return data

    def parse_report_3F(self, raw: bytes) -> None:
        logger.warning("Received 0x3F report. Requesting 0x30 report mode...")
        self._enable_sensors_and_full_reports()
        return None

    def parse_report_30(self, raw: bytes) -> Dict[str, Any]:
        if len(raw) < 49:
            raise ValueError(f"Report 0x30 requires 49 bytes, received: {len(raw)}")

        # Byte 3: Right buttons
        b3 = raw[3]
        btn_y = bool(b3 & 0x01)
        btn_x = bool(b3 & 0x02)
        btn_b = bool(b3 & 0x04)
        btn_a = bool(b3 & 0x08)
        btn_r = bool(b3 & 0x40)
        btn_zr = bool(b3 & 0x80)

        # Byte 4: Shared buttons
        b4 = raw[4]
        btn_minus = bool(b4 & 0x01)
        btn_plus = bool(b4 & 0x02)

        # Byte 5: Left buttons
        b5 = raw[5]
        btn_down = bool(b5 & 0x01)
        btn_up = bool(b5 & 0x02)
        btn_right = bool(b5 & 0x04)
        btn_left = bool(b5 & 0x08)
        btn_l = bool(b5 & 0x40)
        btn_zl = bool(b5 & 0x80)

        # Stick reading
        raw_l_x = raw[6] | ((raw[7] & 0x0F) << 8)
        raw_l_y = (raw[7] >> 4) | (raw[8] << 4)
        raw_r_x = raw[9] | ((raw[10] & 0x0F) << 8)
        raw_r_y = (raw[10] >> 4) | (raw[11] << 4)

        raw_stick_x, raw_stick_y = (raw_l_x, raw_l_y) if self.is_left else (raw_r_x, raw_r_y)

        # Basic norm
        norm_x = max(-1.0, min(1.0, (raw_stick_x - 2048) / 2048.0))
        norm_y = max(-1.0, min(1.0, (raw_stick_y - 2048) / 2048.0))
        
        deadzone = float(self.config["control"]["deadzone"])
        if abs(norm_x) < deadzone: norm_x = 0.0
        if abs(norm_y) < deadzone: norm_y = 0.0

        return {
            "buttons": {
                "a": btn_a, "b": btn_b, "x": btn_x, "y": btn_y,
                "r": btn_r, "zr": btn_zr,
                "plus": btn_plus, "minus": btn_minus,
                "up": btn_up, "down": btn_down,
                "left": btn_left, "right": btn_right,
                "l": btn_l, "zl": btn_zl,
            },
            "stick": {
                "norm_x": round(norm_x, 3),
                "norm_y": round(norm_y, 3),
            }
        }
