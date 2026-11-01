import json
import logging
import os
import time
from typing import Dict, Any, Optional, Tuple, List

try:
    import hid
except ImportError:
    hid = None

logger = logging.getLogger("joycon.driver")

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def load_driver_config(config_path: str = CONFIG_PATH) -> Dict[str, Any]:
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Missing required Joy-Con driver config: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    _ = cfg["hardware"]["vendor_id"]
    _ = cfg["hardware"]["product_ids"]["joycon_l"]
    _ = cfg["hardware"]["product_ids"]["joycon_r"]
    _ = cfg["hardware"]["product_ids"]["pro_controller"]
    _ = cfg["hardware"]["init_step_delay_sec"]
    _ = cfg["hardware"]["mode_retry_interval_packets"]
    _ = cfg["hardware"]["init_retry_read_failures"]
    _ = cfg["control"]["deadzone"]
    _ = cfg["control"]["stick_center_default"]
    _ = cfg["control"]["stick_min_default"]
    _ = cfg["control"]["stick_max_default"]
    _ = cfg["control"]["stick_span"]
    _ = cfg["control"]["warmup_frames"]
    _ = cfg["control"]["auto_zero_samples"]
    _ = cfg["imu"]["gyro_offset_default"]
    return cfg


class JoyConDriver:
    """Manages raw HID communication with a Nintendo Switch Joy-Con."""

    RUMBLE_NEUTRAL = b"\x00\x01\x40\x40\x00\x01\x40\x40"

    def __init__(self, vendor_id: Optional[int] = None, product_id: Optional[int] = None, config_path: str = CONFIG_PATH):
        self.config = load_driver_config(config_path)
        hw_cfg = self.config["hardware"]
        ctrl_cfg = self.config["control"]
        pids = hw_cfg["product_ids"]

        self.vendor_id: int = int(vendor_id if vendor_id is not None else hw_cfg["vendor_id"])
        self.joycon_l_pid: int = int(pids["joycon_l"])
        self.joycon_r_pid: int = int(pids["joycon_r"])
        self.pro_ctrl_pid: int = int(pids["pro_controller"])
        self.joycon_pids: Tuple[int, int, int] = (self.joycon_l_pid, self.joycon_r_pid, self.pro_ctrl_pid)
        self.init_step_delay_sec: float = float(hw_cfg["init_step_delay_sec"])
        self.mode_retry_interval_packets: int = int(hw_cfg["mode_retry_interval_packets"])

        self.deadzone: float = float(ctrl_cfg["deadzone"])
        self.stick_center_default: int = int(ctrl_cfg["stick_center_default"])
        self.stick_span: float = float(ctrl_cfg["stick_span"])
        self.warmup_frames_target: int = int(ctrl_cfg["warmup_frames"])
        self.auto_zero_samples: int = int(ctrl_cfg["auto_zero_samples"])

        self.product_id = product_id
        self.device = None
        self.fd: Optional[int] = None
        self.mac_address: str = str(hw_cfg["mac_address"])
        self.controller_type: str = "UNKNOWN"
        self.is_left: bool = False
        self.packet_counter: int = 0

        self.accel_offset = [0, 0, 0]
        self.accel_coeff = [1.0, 1.0, 1.0]
        self.gyro_offset = list(self.config["imu"]["gyro_offset_default"])
        self.gyro_coeff = [1.0, 1.0, 1.0]
        self.stick_cal = {
            "center_x": self.stick_center_default,
            "center_y": self.stick_center_default,
            "min_x": int(ctrl_cfg["stick_min_default"]),
            "max_x": int(ctrl_cfg["stick_max_default"]),
            "min_y": int(ctrl_cfg["stick_min_default"]),
            "max_y": int(ctrl_cfg["stick_max_default"]),
        }

        self.zero_calibrated: bool = False
        self._warmup_frames: int = 0
        self._report_3f_count: int = 0
        self._calib_samples_x: List[int] = []
        self._calib_samples_y: List[int] = []
        self.center_x: int = self.stick_center_default
        self.center_y: int = self.stick_center_default

    def _reset_calibration_state(self, skip_warmup: bool = False) -> None:
        self.zero_calibrated = False
        self._warmup_frames = self.warmup_frames_target if skip_warmup else 0
        self._report_3f_count = 0
        self._calib_samples_x = []
        self._calib_samples_y = []
        self.center_x = self.stick_center_default
        self.center_y = self.stick_center_default

    @staticmethod
    def neutral_report() -> Dict[str, Any]:
        btn_names = (
            "a", "b", "x", "y", "r", "zr", "plus", "minus",
            "up", "down", "left", "right", "l", "zl", "sr", "sl", "r_sr", "r_sl", "stick_click"
        )
        return {
            "buttons": {k: False for k in btn_names},
            "stick": {
                "norm_x": 0.0,
                "norm_y": 0.0,
            }
        }

    def _find_linux_hidraw(self) -> Optional[Tuple[str, int]]:
        import glob
        vendor_hex = f"{self.vendor_id:08X}"
        for p in glob.glob("/sys/class/hidraw/hidraw*"):
            uevent_path = os.path.join(p, "device", "uevent")
            if os.path.exists(uevent_path):
                try:
                    with open(uevent_path, "r", encoding="utf-8") as f:
                        txt = f.read()
                    if vendor_hex in txt:
                        for pid in self.joycon_pids:
                            if f"{pid:04X}" in txt or f"{pid:08X}" in txt:
                                dev_name = os.path.basename(p)
                                return f"/dev/{dev_name}", pid
                except OSError as e:
                    logger.debug("Could not read uevent at %s: %s", uevent_path, e)
        return None

    def find_devices(self) -> List[Dict[str, Any]]:
        matched = []
        if hid is None:
            return matched

        try:
            raw_devices = hid.enumerate(self.vendor_id, 0)
        except Exception as e:
            logger.warning("hid.enumerate error: %s", e)
            return []

        for d in raw_devices:
            pid = d["product_id"]
            if pid in self.joycon_pids:
                matched.append(d)
        return matched

    def open(self) -> bool:
        if os.name != "nt":
            linux_dev = self._find_linux_hidraw()
            if linux_dev:
                dev_path, pid = linux_dev
                try:
                    self.fd = os.open(dev_path, os.O_RDWR | os.O_NONBLOCK)
                    self.product_id = pid
                    self.is_left = (self.product_id == self.joycon_l_pid)
                    self.controller_type = (
                        "Joy-Con (L)" if self.is_left
                        else ("Joy-Con (R)" if self.product_id == self.joycon_r_pid else "Pro Controller")
                    )
                    logger.info("Opened Linux hidraw device: %s (%s)", dev_path, self.controller_type)
                    self._reset_calibration_state(skip_warmup=False)
                    if not self._enable_sensors_and_full_reports():
                        self.close()
                        return False
                    return True
                except OSError as e:
                    logger.error("Failed to open Linux hidraw %s: %s", dev_path, e)
                    if self.fd is not None:
                        try:
                            os.close(self.fd)
                        except Exception as e_close:
                            logger.debug("Failed closing fd: %s", e_close)
                    self.fd = None

        devices = self.find_devices()
        if not devices:
            return False

        target_device = devices[0]
        self.product_id = int(target_device["product_id"])
        self.is_left = (self.product_id == self.joycon_l_pid)
        self.controller_type = (
            "Joy-Con (L)" if self.is_left
            else ("Joy-Con (R)" if self.product_id == self.joycon_r_pid else "Pro Controller")
        )

        try:
            self.device = hid.device()
            self.device.open_path(target_device["path"])
            self.device.set_nonblocking(False)
            logger.info("Opened HID device: %s", self.controller_type)
        except Exception as e:
            logger.error("Failed to open HID device: %s", e)
            self.device = None
            return False

        self._reset_calibration_state(skip_warmup=False)
        if not self._enable_sensors_and_full_reports():
            self.close()
            return False
        return True

    def close(self) -> None:
        self._reset_calibration_state(skip_warmup=False)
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
            os.write(self.fd, packet)
        elif self.device:
            self.device.write(packet)
        else:
            raise RuntimeError("Cannot write output report: Joy-Con device is not open")

    def _enable_sensors_and_full_reports(self) -> bool:
        try:
            self._write_output_report(b"\x01", b"\x40", b"\x01")
            time.sleep(self.init_step_delay_sec)
            self._write_output_report(b"\x01", b"\x03", b"\x30")
            time.sleep(self.init_step_delay_sec)
            self._write_output_report(b"\x01", b"\x30", b"\x01")
            time.sleep(self.init_step_delay_sec)
            logger.info("Enabled 60Hz standard 0x30 reporting mode and set Player 1 LED.")
            return True
        except Exception as e:
            logger.error("Failed to enable 60Hz report mode: %s", e)
            return False

    def read_report(self, timeout_ms: int) -> Optional[bytes]:
        if self.fd is not None:
            import select
            r, _, _ = select.select([self.fd], [], [], timeout_ms / 1000.0)
            if r:
                latest: Optional[bytes] = None
                while True:
                    try:
                        chunk = os.read(self.fd, 64)
                        if not chunk:
                            break
                        latest = bytes(chunk)
                    except BlockingIOError:
                        break
                    except OSError as e:
                        if latest is not None:
                            break
                        logger.debug("hidraw read error: %s", e)
                        return None
                return latest
            return None
        elif self.device:
            data = bytes(self.device.read(49, timeout_ms=timeout_ms))
            if not data:
                return None
            return data
        return None

    def parse_report_3F(self, raw: bytes) -> Optional[Dict[str, Any]]:
        if len(raw) < 8:
            return None

        self._report_3f_count += 1
        if self._report_3f_count == 1 or (self._report_3f_count % self.mode_retry_interval_packets) == 0:
            logger.warning("In 0x3F basic mode (packet #%d). Requesting 0x30 full 60Hz mode...", self._report_3f_count)
            self._enable_sensors_and_full_reports()

        b1, b2 = raw[1], raw[2]
        btn_sl = bool(b1 & 0x10)
        btn_sr = bool(b1 & 0x20)
        return {
            "buttons": {
                "a": bool(b1 & 0x01), "x": bool(b1 & 0x02), "b": bool(b1 & 0x04), "y": bool(b1 & 0x08),
                "r": bool(b2 & 0x40), "zr": bool(b2 & 0x80),
                "plus": bool(b2 & 0x02), "minus": bool(b2 & 0x01),
                "up": False, "down": False, "left": False, "right": False,
                "l": bool(b2 & 0x10), "zl": bool(b2 & 0x20),
                "sr": btn_sr, "sl": btn_sl,
                "r_sr": btn_sr, "r_sl": btn_sl,
                "stick_click": bool(b2 & (0x04 if self.is_left else 0x08)),
            },
            "stick": {
                "norm_x": 0.0,
                "norm_y": 0.0,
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
        btn_r_stick = bool(b4 & 0x04)
        btn_l_stick = bool(b4 & 0x08)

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
            if self.zero_calibrated:
                logger.info("🔄 Recalibrating stick zero on button press...")
            self._reset_calibration_state(skip_warmup=True)

        # Auto-zero center calibration; clamp stick output to 0.0 until calibration finishes
        if not self.zero_calibrated:
            self._warmup_frames += 1
            if self._warmup_frames > self.warmup_frames_target:
                self._calib_samples_x.append(raw_stick_x)
                self._calib_samples_y.append(raw_stick_y)
                if len(self._calib_samples_x) >= self.auto_zero_samples:
                    self.center_x = int(sum(self._calib_samples_x) / len(self._calib_samples_x))
                    avg_y = int(sum(self._calib_samples_y) / len(self._calib_samples_y))
                    if abs(avg_y - self.stick_center_default) <= (self.stick_span * 0.5):
                        self.center_y = avg_y
                    else:
                        self.center_y = self.stick_center_default
                    self.zero_calibrated = True
                    logger.info("🎯 Stick auto-zero calibrated: center_x=%d, center_y=%d", self.center_x, self.center_y)

        if not self.zero_calibrated:
            norm_x = 0.0
            norm_y = 0.0
        else:
            norm_x = max(-1.0, min(1.0, (raw_stick_x - self.center_x) / self.stick_span))
            norm_y = max(-1.0, min(1.0, (raw_stick_y - self.center_y) / self.stick_span))
            if abs(norm_x) < self.deadzone:
                norm_x = 0.0
            if abs(norm_y) < self.deadzone:
                norm_y = 0.0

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
                "stick_click": btn_l_stick if self.is_left else btn_r_stick,
            },
            "stick": {
                "norm_x": round(norm_x, 3),
                "norm_y": round(norm_y, 3),
            }
        }
