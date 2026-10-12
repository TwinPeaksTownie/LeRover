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
        self.fd: Optional[int] = None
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
    def _find_linux_hidraw() -> Optional[Tuple[str, int]]:
        import glob
        for p in glob.glob("/sys/class/hidraw/hidraw*"):
            uevent_path = os.path.join(p, "device", "uevent")
            if os.path.exists(uevent_path):
                try:
                    with open(uevent_path, "r", encoding="utf-8") as f:
                        txt = f.read()
                    if "0000057E" in txt:
                        for pid in JOYCON_PIDS:
                            if f"{pid:04X}" in txt or f"{pid:08X}" in txt:
                                dev_name = os.path.basename(p)
                                return f"/dev/{dev_name}", pid
                except OSError as e:
                    logger.debug("Could not read uevent at %s: %s", uevent_path, e)
        return None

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
            pid = d["product_id"]
            if pid in JOYCON_PIDS:
                matched.append(d)
        return matched

    def open(self) -> bool:
        # First priority on Linux: direct /dev/hidraw character device (no C library dependencies)
        if os.name != "nt":
            linux_dev = self._find_linux_hidraw()
            if linux_dev:
                dev_path, pid = linux_dev
                try:
                    self.fd = os.open(dev_path, os.O_RDWR | os.O_NONBLOCK)
                    self.product_id = pid
                    self.is_left = (self.product_id == JOYCON_L_PID)
                    self.controller_type = "Joy-Con (L)" if self.is_left else ("Joy-Con (R)" if self.product_id == JOYCON_R_PID else "Pro Controller")
                    logger.info("Opened Linux hidraw device: %s (%s)", dev_path, self.controller_type)
                    self.zero_calibrated = False
                    self._calib_samples_x = []
                    self._calib_samples_y = []
                    self._enable_sensors_and_full_reports()
                    return True
                except OSError as e:
                    logger.error("Failed to open Linux hidraw %s: %s", dev_path, e)
                    if self.fd is not None:
                        try:
                            os.close(self.fd)
                        except Exception as e_close:
                            logger.debug("Failed closing fd: %s", e_close)
                    self.fd = None

        # Fallback to hidapi (Windows or fallback environments)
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

        self.zero_calibrated = False
        self._calib_samples_x = []
        self._calib_samples_y = []
        self._enable_sensors_and_full_reports()
        return True

    def close(self) -> None:
        self.zero_calibrated = False
        self._calib_samples_x = []
        self._calib_samples_y = []
        if self.fd is not None:
            try:
                os.close(self.fd)
            except Exception as e:
                logger.debug("Close fd error: %s", e)
            self.fd = None

        if self.device:
            try:
                self.device.close()
            except Exception as e:
                logger.debug("Close device error: %s", e)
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

        if self.fd is not None:
            try:
                os.write(self.fd, packet)
            except Exception as e:
                logger.error("Failed to write to hidraw fd: %s", e)
        elif self.device:
            self.device.write(packet)

    def _enable_sensors_and_full_reports(self) -> None:
        try:
            self._write_output_report(b"\x01", b"\x40", b"\x01")
            time.sleep(0.02)
            self._write_output_report(b"\x01", b"\x03", b"\x30")
            time.sleep(0.02)
            # Set Player 1 LED to stop the sync flashing pattern
            self._write_output_report(b"\x01", b"\x30", b"\x01")
            time.sleep(0.02)
            logger.info("Enabled 60Hz standard 0x30 reporting mode and set Player 1 LED.")
        except Exception as e:
            logger.error("Failed to enable 60Hz report mode: %s", e)

    def read_report(self, timeout_ms: int = 50) -> Optional[bytes]:
        if self.fd is not None:
            import select
            r, _, _ = select.select([self.fd], [], [], timeout_ms / 1000.0)
            if r:
                try:
                    data = os.read(self.fd, 64)
                    return bytes(data) if data else None
                except Exception as e:
                    logger.debug("hidraw read error: %s", e)
                    return None
            return None
        elif self.device:
            data = bytes(self.device.read(49, timeout_ms=timeout_ms))
            if not data:
                return None
            return data
        return None

    def parse_report_3F(self, raw: bytes) -> Dict[str, Any]:
        if len(raw) < 8:
            return None
        
        # Periodic attempt to re-enable 60Hz mode
        if self.packet_counter % 60 == 0:
            logger.warning("In 0x3F mode. Trying to request 0x30...")
            self._enable_sensors_and_full_reports()

        # Simple HID format parsing
        b1, b2 = raw[1], raw[2]
        
        # This is a functional mapping based on standard HID
        return {
            "buttons": {
                "a": bool(b1 & 0x08), "b": bool(b1 & 0x04), "x": bool(b1 & 0x02), "y": bool(b1 & 0x01),
                "r": bool(b2 & 0x40), "zr": bool(b2 & 0x80),
                "plus": bool(b2 & 0x02), "minus": bool(b2 & 0x01),
                "sr": False, "sl": False
            },
            "stick": {
                "norm_x": max(-1.0, min(1.0, (raw[4] - 128) / 128.0)) if len(raw) > 4 else 0.0,
                "norm_y": max(-1.0, min(1.0, (raw[5] - 128) / 128.0)) if len(raw) > 5 else 0.0,
            }
        }

    def parse_report_30(self, raw: bytes) -> Dict[str, Any]:
        if len(raw) < 49:
            raise ValueError(f"Report 0x30 requires 49 bytes, received: {len(raw)}")

        # Byte 3: Right buttons
        b3 = raw[3]
        btn_y = bool(b3 & 0x01)
        btn_x = bool(b3 & 0x02)
        btn_b = bool(b3 & 0x04)
        btn_a = bool(b3 & 0x08)
        btn_r_sr = bool(b3 & 0x10)
        btn_r_sl = bool(b3 & 0x20)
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
        btn_l_sr = bool(b5 & 0x10)
        btn_l_sl = bool(b5 & 0x20)
        btn_l = bool(b5 & 0x40)
        btn_zl = bool(b5 & 0x80)

        # Stick reading
        raw_l_x = raw[6] | ((raw[7] & 0x0F) << 8)
        raw_l_y = (raw[7] >> 4) | (raw[8] << 4)
        raw_r_x = raw[9] | ((raw[10] & 0x0F) << 8)
        raw_r_y = (raw[10] >> 4) | (raw[11] << 4)

        raw_stick_x, raw_stick_y = (raw_l_x, raw_l_y) if self.is_left else (raw_r_x, raw_r_y)

        # Recalibrate stick on Plus or Minus press
        if btn_plus or btn_minus:
            if getattr(self, "zero_calibrated", False):
                logger.info("🔄 Recalibrating stick zero on button press...")
            self.zero_calibrated = False
            self._warmup_frames = 25
            self._calib_samples_x = []
            self._calib_samples_y = []

        # Auto-zero center calibration
        if not getattr(self, "zero_calibrated", False):
            if not hasattr(self, "_warmup_frames"):
                self._warmup_frames = 0
                self._calib_samples_x = []
                self._calib_samples_y = []
            
            self._warmup_frames += 1
            if self._warmup_frames > 25:
                self._calib_samples_x.append(raw_stick_x)
                self._calib_samples_y.append(raw_stick_y)
                if len(self._calib_samples_x) >= 20:
                    self.center_x = int(sum(self._calib_samples_x) / len(self._calib_samples_x))
                    self.center_y = int(sum(self._calib_samples_y) / len(self._calib_samples_y))
                    self.zero_calibrated = True
                    logger.info("🎯 Stick auto-zero calibrated: center_x=%d, center_y=%d", self.center_x, self.center_y)

        center_x = getattr(self, "center_x", 2048)
        center_y = getattr(self, "center_y", 2048)
        span_x = 1400.0
        span_y = 1400.0

        # Calibrated norm
        norm_x = max(-1.0, min(1.0, (raw_stick_x - center_x) / span_x))
        norm_y = max(-1.0, min(1.0, (raw_stick_y - center_y) / span_y))
        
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
                "sr": btn_l_sr if self.is_left else btn_r_sr,
                "sl": btn_l_sl if self.is_left else btn_r_sl,
                "r_sr": btn_r_sr, "r_sl": btn_r_sl,
                # Uppercase convenience aliases
                "A": btn_a, "B": btn_b, "X": btn_x, "Y": btn_y,
                "R": btn_r, "ZR": btn_zr, "L": btn_l, "ZL": btn_zl,
                "PLUS": btn_plus, "MINUS": btn_minus,
                "UP": btn_up, "DOWN": btn_down,
                "LEFT": btn_left, "RIGHT": btn_right,
                "SR": btn_l_sr if self.is_left else btn_r_sr,
                "SL": btn_l_sl if self.is_left else btn_r_sl,
            },
            "stick": {
                "norm_x": round(norm_x, 3),
                "norm_y": round(norm_y, 3),
            }
        }
