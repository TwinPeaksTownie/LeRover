#!/usr/bin/env python3
"""Native BlueZ Bluetooth Joy-Con Pairing & Device Lifecycle Management Module.

Features:
- Universal JSON configuration loaded fail-fast from config.json.
- Preserves paired/trusted Joy-Con state when the controller is asleep.
- Purges half-connected ACL links only when /dev/hidraw fails to bind.
- Persistent interactive bluetoothctl session keeping default-agent and scan active.
- Post-pairing /dev/hidraw verification and permissions enforcement (0666).
"""

import glob
import json
import logging
import os
import re
import select
import subprocess
import sys
import time
from typing import Tuple, Optional, Callable, Dict, Any

logger = logging.getLogger("joycon.pair")

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
MAC_RE = re.compile(r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})")


def load_pairing_config(config_path: str = CONFIG_PATH) -> Dict[str, Any]:
    """Loads pairing and hardware configuration fail-fast with direct bracket indexing."""
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Missing required Joy-Con config: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    _ = int(cfg["hardware"]["vendor_id"])
    _ = int(cfg["hardware"]["product_ids"]["joycon_l"])
    _ = int(cfg["hardware"]["product_ids"]["joycon_r"])
    _ = int(cfg["hardware"]["product_ids"]["pro_controller"])
    _ = str(cfg["hardware"]["mac_address"])
    _ = int(cfg["pairing"]["timeout_sec"])
    _ = int(cfg["pairing"]["scan_timeout_sec"])
    _ = bool(cfg["pairing"]["auto_remove_stale"])
    _ = bool(cfg["pairing"]["hard_reset_bluez"])
    _ = int(cfg["pairing"]["handshake_retries"])
    _ = float(cfg["pairing"]["hidraw_verify_timeout_sec"])
    _ = float(cfg["pairing"]["hidraw_poll_interval_sec"])
    return cfg


def _get_joycon_ids(cfg: Dict[str, Any]) -> Tuple[int, Tuple[int, int, int]]:
    hw = cfg["hardware"]
    pids = hw["product_ids"]
    return (
        int(hw["vendor_id"]),
        (int(pids["joycon_l"]), int(pids["joycon_r"]), int(pids["pro_controller"])),
    )


def _strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def _find_joycon_hidraw(vendor_id: int, product_ids: Tuple[int, ...]) -> Optional[str]:
    """Returns /dev/hidrawX only if a real kernel hidraw node is bound to a Joy-Con."""
    if os.name == "nt":
        return None
    vendor_hex = f"{vendor_id:08X}"
    for sys_path in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        uevent_path = os.path.join(sys_path, "device", "uevent")
        if not os.path.exists(uevent_path):
            continue
        try:
            with open(uevent_path, "r", encoding="utf-8") as f:
                txt = f.read().upper()
            if vendor_hex in txt:
                for pid in product_ids:
                    if f"{pid:04X}" in txt or f"{pid:08X}" in txt:
                        dev_node = f"/dev/{os.path.basename(sys_path)}"
                        if os.path.exists(dev_node):
                            return dev_node
        except OSError as e:
            logger.debug("Could not inspect uevent at %s: %s", uevent_path, e)
    return None


def _wait_for_hidraw(
    vendor_id: int,
    product_ids: Tuple[int, ...],
    timeout_sec: float,
    poll_interval_sec: float,
) -> Optional[str]:
    """Polls for a bound Joy-Con /dev/hidraw node and enforces 0666 permissions."""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        dev_node = _find_joycon_hidraw(vendor_id, product_ids)
        if dev_node is not None:
            try:
                subprocess.run(["sudo", "chmod", "666", dev_node], capture_output=True, timeout=3, check=False)
            except Exception as e:
                logger.warning("Failed to chmod %s: %s", dev_node, e)
            return dev_node
        time.sleep(poll_interval_sec)
    return None


def _get_device_info(mac: str) -> Dict[str, bool]:
    """Queries bluetoothctl info for the target MAC address."""
    try:
        res = subprocess.run(["bluetoothctl", "info", mac], capture_output=True, text=True, timeout=5, check=False)
        out = _strip_ansi(res.stdout or "")
        return {
            "known": f"Device {mac.upper()}" in out.upper(),
            "paired": "Paired: yes" in out,
            "trusted": "Trusted: yes" in out,
            "connected": "Connected: yes" in out,
        }
    except Exception as e:
        logger.debug("bluetoothctl info %s failed: %s", mac, e)
        return {"known": False, "paired": False, "trusted": False, "connected": False}


def cleanup_stale_devices(target_mac: Optional[str] = None) -> None:
    """Disconnects and removes stale or wedged Joy-Con device entries from BlueZ."""
    try:
        res = subprocess.run(["bluetoothctl", "devices"], capture_output=True, text=True, timeout=6, check=False)
        for raw_line in (res.stdout or "").splitlines():
            line = _strip_ansi(raw_line)
            line_upper = line.upper()
            is_joycon = "JOY-CON" in line_upper
            is_target = bool(target_mac and (target_mac.upper() in line_upper))
            if is_joycon or is_target:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "Device":
                    dev_mac = parts[1]
                    logger.info("Purging BlueZ device entry: %s", dev_mac)
                    subprocess.run(["bluetoothctl", "disconnect", dev_mac], capture_output=True, text=True, timeout=5, check=False)
                    subprocess.run(["bluetoothctl", "remove", dev_mac], capture_output=True, text=True, timeout=5, check=False)
    except Exception as e:
        logger.warning("Error during stale device cleanup: %s", e)


def purge_other_joycons(keep_mac: str) -> None:
    """Forgets any Joy-Con MAC address in BlueZ that is not keep_mac or not currently connected."""
    keep_upper = keep_mac.upper()
    try:
        res = subprocess.run(["bluetoothctl", "devices"], capture_output=True, text=True, timeout=6, check=False)
        for raw_line in (res.stdout or "").splitlines():
            line = _strip_ansi(raw_line)
            line_upper = line.upper()
            if "JOY-CON" not in line_upper:
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "Device":
                dev_mac = parts[1].upper()
                if dev_mac != keep_upper:
                    logger.info("Forgetting non-target Joy-Con MAC from BlueZ: %s (keeping %s)", dev_mac, keep_upper)
                    subprocess.run(["bluetoothctl", "disconnect", dev_mac], capture_output=True, text=True, timeout=5, check=False)
                    subprocess.run(["bluetoothctl", "remove", dev_mac], capture_output=True, text=True, timeout=5, check=False)
    except Exception as e:
        logger.warning("Error purging non-target Joy-Con devices: %s", e)


def _extract_live_discovery_mac(line: str, target_mac: Optional[str]) -> Optional[str]:
    """Extracts a Joy-Con MAC only from genuine live discovery or advertisement lines."""
    clean = _strip_ansi(line).strip()
    if not clean:
        return None
    upper = clean.upper()

    # Never match deletion or disconnect events
    if "[DEL]" in upper or "CONNECTED: NO" in upper or "PAIRED: NO" in upper:
        return None

    is_new_device = "[NEW] DEVICE" in upper
    is_live_chg = "[CHG] DEVICE" in upper and any(
        token in upper for token in ("RSSI:", "MANUFACTURERDATA", "TXPOWER", "NAME: JOY-CON", "ALIAS: JOY-CON", "CONNECTED: YES")
    )
    if not (is_new_device or is_live_chg):
        return None

    match = MAC_RE.search(clean)
    if not match:
        return None
    found_mac = match.group(1).upper()

    if target_mac:
        return found_mac if found_mac == target_mac.upper() else None
    if "JOY-CON" in upper:
        return found_mac
    return None


def _is_pair_output_successful(pair_out: str, mac: str) -> bool:
    """Evaluates bluetoothctl pair output, checking AlreadyExists before Failed."""
    clean = _strip_ansi(pair_out)
    if "Pairing successful" in clean or "AlreadyExists" in clean:
        return True
    if "Failed" in clean or "not available" in clean:
        return False
    return _get_device_info(mac)["paired"]


def _is_connect_output_successful(conn_out: str, mac: str) -> bool:
    clean = _strip_ansi(conn_out)
    if "Connection successful" in clean:
        return True
    if "Failed to connect" in clean or "not available" in clean:
        return False
    return _get_device_info(mac)["connected"]


def _close_bt_proc(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.stdin:
            proc.stdin.write("scan off\nquit\n")
            proc.stdin.flush()
    except Exception as e:
        logger.debug("Error sending quit to bluetoothctl: %s", e)
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception as e:
        logger.debug("Error terminating bluetoothctl process: %s", e)


def pair_joycon(
    mac: Optional[str] = None,
    timeout_sec: Optional[int] = None,
    status_cb: Optional[Callable[[str], None]] = None,
    config_path: str = CONFIG_PATH,
) -> Tuple[bool, str]:
    """Manages Joy-Con Bluetooth reconnection, Sync-button pairing, and /dev/hidraw verification."""
    cfg = load_pairing_config(config_path)
    vendor_id, product_ids = _get_joycon_ids(cfg)
    target_mac = (mac or cfg["hardware"]["mac_address"]).upper()
    total_timeout = timeout_sec if timeout_sec is not None else int(cfg["pairing"]["timeout_sec"])
    auto_remove = bool(cfg["pairing"]["auto_remove_stale"])
    hard_reset = bool(cfg["pairing"]["hard_reset_bluez"])
    handshake_retries = int(cfg["pairing"]["handshake_retries"])
    hidraw_verify_timeout_sec = float(cfg["pairing"]["hidraw_verify_timeout_sec"])
    hidraw_poll_interval_sec = float(cfg["pairing"]["hidraw_poll_interval_sec"])

    logger.info("=== Starting BlueZ Lifecycle Check for Joy-Con [%s] ===", target_mac)

    def _notify(msg: str) -> None:
        logger.info("[PAIR STATUS] %s", msg)
        if status_cb:
            try:
                status_cb(msg)
            except Exception as cb_err:
                logger.debug("status_cb exception: %s", cb_err)

    # 1. Forget any non-target Joy-Con MACs and check current BlueZ / hidraw state
    purge_other_joycons(target_mac)
    info = _get_device_info(target_mac)
    existing_hidraw = _find_joycon_hidraw(vendor_id, product_ids)

    if info["connected"] and existing_hidraw is not None:
        subprocess.run(["bluetoothctl", "trust", target_mac], capture_output=True, timeout=3, check=False)
        subprocess.run(["sudo", "chmod", "666", existing_hidraw], capture_output=True, timeout=3, check=False)
        return True, f"Joy-Con [{target_mac}] is already connected on {existing_hidraw}."

    if info["connected"] and existing_hidraw is None:
        logger.info("Joy-Con [%s] is connected in BlueZ; waiting for /dev/hidraw node...", target_mac)
        bound_hidraw = _wait_for_hidraw(vendor_id, product_ids, hidraw_verify_timeout_sec, hidraw_poll_interval_sec)
        if bound_hidraw is not None:
            subprocess.run(["bluetoothctl", "trust", target_mac], capture_output=True, timeout=3, check=False)
            return True, f"Joy-Con [{target_mac}] bound to {bound_hidraw}."

        logger.warning(
            "Joy-Con [%s] reports Connected: yes in BlueZ without /dev/hidraw; attempting HID profile reconnect...",
            target_mac,
        )
        subprocess.run(["bluetoothctl", "connect", target_mac], capture_output=True, text=True, timeout=8, check=False)
        bound_hidraw = _wait_for_hidraw(vendor_id, product_ids, hidraw_verify_timeout_sec, hidraw_poll_interval_sec)
        if bound_hidraw is not None:
            subprocess.run(["bluetoothctl", "trust", target_mac], capture_output=True, timeout=3, check=False)
            return True, f"Joy-Con [{target_mac}] reconnected HID profile on {bound_hidraw}."

        logger.warning("Joy-Con [%s] stuck in half-connected ACL state without /dev/hidraw; purging entry.", target_mac)
        cleanup_stale_devices(target_mac)
        info = {"known": False, "paired": False, "trusted": False, "connected": False}

    elif not info["connected"] and (info["paired"] or info["trusted"]):
        # Controller is paired/trusted and asleep or waking up. Never delete its link key upfront.
        if auto_remove:
            cleanup_stale_devices(target_mac)
            info = {"known": False, "paired": False, "trusted": False, "connected": False}

    if hard_reset:
        _notify("Hard resetting BlueZ daemon...")
        try:
            subprocess.run(["sudo", "systemctl", "restart", "bluetooth"], capture_output=True, text=True, timeout=10, check=False)
            time.sleep(2.0)
        except Exception as e:
            logger.warning("Failed to restart BlueZ daemon: %s", e)

    # 2. Launch a persistent bluetoothctl session so default-agent and scan stay active continuously
    bt_proc: Optional[subprocess.Popen] = None
    try:
        bt_proc = subprocess.Popen(
            ["bluetoothctl"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        if bt_proc.stdin is None or bt_proc.stdout is None:
            raise RuntimeError("Failed to open bluetoothctl pipes")

        bt_proc.stdin.write("power on\nagent on\ndefault-agent\nscan on\n")
        bt_proc.stdin.flush()

        _notify("Waiting for Joy-Con wake or rail Sync broadcast...")
        t0 = time.time()
        found_mac: Optional[str] = None

        while (time.time() - t0) < total_timeout:
            # Check if a previously paired Joy-Con woke up and connected on its own
            existing_hidraw = _find_joycon_hidraw(vendor_id, product_ids)
            if existing_hidraw is not None:
                subprocess.run(["sudo", "chmod", "666", existing_hidraw], capture_output=True, timeout=3, check=False)
                subprocess.run(["bluetoothctl", "trust", target_mac], capture_output=True, timeout=3, check=False)
                msg = f"Joy-Con [{target_mac}] woke up and connected on {existing_hidraw}."
                _notify(msg)
                return True, msg

            if os.name != "nt":
                ready, _, _ = select.select([bt_proc.stdout], [], [], hidraw_poll_interval_sec)
                if ready:
                    line = bt_proc.stdout.readline()
                    if line:
                        discovered = _extract_live_discovery_mac(line, target_mac)
                        if discovered:
                            found_mac = discovered
                            logger.info("Discovered live Joy-Con broadcast at MAC: %s (%s)", found_mac, _strip_ansi(line).strip())
                            break
            else:
                time.sleep(hidraw_poll_interval_sec)

        if not found_mac:
            msg = f"No broadcasting Joy-Con discovered within {total_timeout}s scan window."
            logger.info(msg)
            return False, msg

        # 3. If the discovered device was already marked Paired, try connecting first; if that fails, purge for fresh Sync pair
        cur_info = _get_device_info(found_mac)
        if cur_info["paired"] or cur_info["trusted"]:
            logger.info("Joy-Con [%s] has existing pairing record; attempting direct connect first...", found_mac)
            conn_try = subprocess.run(["bluetoothctl", "connect", found_mac], capture_output=True, text=True, timeout=8, check=False)
            conn_try_out = (conn_try.stdout or "") + " " + (conn_try.stderr or "")
            if _is_connect_output_successful(conn_try_out, found_mac):
                bound_hidraw = _wait_for_hidraw(vendor_id, product_ids, hidraw_verify_timeout_sec, hidraw_poll_interval_sec)
                if bound_hidraw is not None:
                    subprocess.run(["bluetoothctl", "trust", found_mac], capture_output=True, timeout=3, check=False)
                    msg = f"Joy-Con [{found_mac}] reconnected on {bound_hidraw}."
                    _notify(msg)
                    return True, msg

            logger.info("Direct connect to [%s] failed during active broadcast; removing stale record for clean Sync pair...", found_mac)
            cleanup_stale_devices(found_mac)
            # Allow active scan in bt_proc to re-populate the device in BlueZ
            rediscover_deadline = time.time() + 5.0
            while time.time() < rediscover_deadline:
                if _get_device_info(found_mac)["known"]:
                    break
                if os.name != "nt":
                    ready, _, _ = select.select([bt_proc.stdout], [], [], 0.2)
                    if ready:
                        _ = bt_proc.stdout.readline()
                else:
                    time.sleep(0.2)

        # 4. Execute Pairing Handshake while bt_proc keeps scan and default-agent active
        paired_ok = False
        for attempt in range(1, handshake_retries + 1):
            _notify(f"Pairing with Joy-Con [{found_mac}] (Attempt {attempt}/{handshake_retries})...")
            try:
                pair_res = subprocess.run(["bluetoothctl", "pair", found_mac], capture_output=True, text=True, timeout=15, check=False)
                pair_out = (pair_res.stdout or "") + " " + (pair_res.stderr or "")
                logger.info("bluetoothctl pair output: %s", _strip_ansi(pair_out).strip())
                if _is_pair_output_successful(pair_out, found_mac):
                    paired_ok = True
                    break
                logger.warning("Pairing failed on attempt %d: %s", attempt, _strip_ansi(pair_out).strip())
            except Exception as e:
                logger.error("Exception pairing on attempt %d: %s", attempt, e)
            time.sleep(1.5)

        if not paired_ok:
            msg = f"Pairing handshake failed for Joy-Con [{found_mac}] after {handshake_retries} attempts."
            logger.warning(msg)
            return False, msg

        # 5. Trust Device
        _notify(f"Trusting Joy-Con [{found_mac}]...")
        trust_res = subprocess.run(["bluetoothctl", "trust", found_mac], capture_output=True, text=True, timeout=6, check=False)
        logger.info("bluetoothctl trust output: %s", _strip_ansi(trust_res.stdout or "").strip())

        # 6. Connect Device (with retries)
        _notify(f"Connecting to Joy-Con [{found_mac}]...")
        connected_ok = False
        for attempt in range(1, handshake_retries + 1):
            try:
                conn_res = subprocess.run(["bluetoothctl", "connect", found_mac], capture_output=True, text=True, timeout=12, check=False)
                conn_out = (conn_res.stdout or "") + " " + (conn_res.stderr or "")
                logger.info("bluetoothctl connect output (attempt %d): %s", attempt, _strip_ansi(conn_out).strip())
                if _is_connect_output_successful(conn_out, found_mac):
                    connected_ok = True
                    break
            except Exception as e:
                logger.warning("Exception connecting Joy-Con [%s] on attempt %d: %s", found_mac, attempt, e)
            time.sleep(1.0)

        if not connected_ok:
            msg = f"Failed to establish Bluetooth HID connection to Joy-Con [{found_mac}]."
            logger.warning(msg)
            return False, msg

    except Exception as e:
        msg = f"Bluetooth pairing session error: {e}"
        logger.error(msg)
        return False, msg
    finally:
        _close_bt_proc(bt_proc)

    # 7. Wait for kernel UHID / hidraw device node to appear and enforce permissions
    hidraw_dev = _wait_for_hidraw(vendor_id, product_ids, hidraw_verify_timeout_sec, hidraw_poll_interval_sec)

    # 8. Strictly verify both BlueZ state AND kernel /dev/hidraw node
    final_info = _get_device_info(found_mac)
    paired = final_info["paired"]
    trusted = final_info["trusted"]
    connected = final_info["connected"]

    if paired and trusted and connected and hidraw_dev is not None:
        msg = (
            f"Joy-Con [{found_mac}] paired, connected, and verified on {hidraw_dev} "
            f"(Paired={paired}, Trusted={trusted}, Connected={connected})."
        )
        logger.info("SUCCESS: %s", msg)
        _notify(msg)
        return True, msg

    msg = (
        f"Pairing verification failed for [{found_mac}]: "
        f"Paired={paired}, Trusted={trusted}, Connected={connected}, hidraw={hidraw_dev}"
    )
    logger.warning(msg)
    if connected and hidraw_dev is None:
        cleanup_stale_devices(found_mac)
    return False, msg


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    target = None
    if len(sys.argv) > 1:
        target = sys.argv[1]
    ok, result_msg = pair_joycon(target)
    print(f"Result: {ok} -> {result_msg}")
    sys.exit(0 if ok else 1)
