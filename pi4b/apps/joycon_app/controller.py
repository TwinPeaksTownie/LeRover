import time
import httpx
import logging

from joycon_driver import JoyConDriver

from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger("joycon.app")

DAEMON_URL = "http://127.0.0.1:8085/api"
APP_NAME = "joycon_app"

io_pool = ThreadPoolExecutor(max_workers=4)

def request_lock(client: httpx.Client) -> bool:
    try:
        r = client.post(f"{DAEMON_URL}/apps/lock", json={"app_name": APP_NAME, "priority": 10}, timeout=0.5)
        return r.json().get("granted", False)
    except Exception as e:
        logger.warning(f"Failed to request lock: {e}")
        return False

def _async_send_drive(x: float, y: float):
    try:
        with httpx.Client() as client:
            client.post(f"{DAEMON_URL}/motor/drive", json={"app_name": APP_NAME, "x": x, "y": y}, timeout=0.2)
    except Exception as e:
        logger.warning(f"Failed to send drive target: {e}")

def send_drive_command(x: float, y: float):
    io_pool.submit(_async_send_drive, x, y)

def _async_send_speed(delta: int):
    try:
        with httpx.Client() as client:
            client.post(f"{DAEMON_URL}/motor/speed", json={"app_name": APP_NAME, "delta": delta}, timeout=0.5)
    except Exception as e:
        logger.warning(f"Failed to change speed: {e}")

def send_speed_command(delta: int):
    io_pool.submit(_async_send_speed, delta)

def _async_release_lock():
    try:
        with httpx.Client() as client:
            client.post(f"{DAEMON_URL}/apps/release", json={"app_name": APP_NAME}, timeout=0.5)
    except Exception as e:
        logger.warning(f"Failed to release lock: {e}")

def release_lock():
    io_pool.submit(_async_release_lock)

import threading
import subprocess
import sys
import os

def run_pair_agent():
    try:
        script_path = os.path.join(os.path.dirname(__file__), "pair_bluez.py")
        subprocess.run([sys.executable, script_path], check=False)
    except Exception as e:
        logger.error(f"Pairing agent failed: {e}")

def main():
    threading.Thread(target=run_pair_agent, daemon=True).start()
    driver = JoyConDriver()
    
    print("Searching for Joy-Con...")
    while not driver.open():
        time.sleep(1.0)
        
    print(f"Connected to {driver.controller_type}. Starting 60Hz loop...")
    
    with httpx.Client() as client:
        was_active = False
        x_offset = 0.0
        y_offset = 0.0
        was_minus_pressed = False
        
        # --- Speed Debounce State Variables ---
        last_speed_cmd_time = 0.0
        sr_release_time = 0.0
        sl_release_time = 0.0
        was_sr_pressed = False
        was_sl_pressed = False
        
        # Loop at 60Hz
        while True:
            raw_report = driver.read_report(timeout_ms=50)
            if not raw_report:
                continue
                
            report = None
            if raw_report[0] == 0x30:
                report = driver.parse_report_30(raw_report)
            elif raw_report[0] == 0x3F:
                report = driver.parse_report_3F(raw_report)
                
            if not report:
                continue
                
            now = time.time()
            sr_pressed = report["buttons"]["r_sr"] or report["buttons"]["sr"]
            sl_pressed = report["buttons"]["r_sl"] or report["buttons"]["sl"]
            
            # [AUTHORIZATION: USER EXPLICITLY DIRECTED]
            # These values (1.0s cooldown, 0.25s physical release gap) MUST remain hardcoded as immutables.
            # DO NOT move these to config.json. They are critical physical safety boundaries.
            # --- SR Speed Increase (Bulletproof Debounce) ---
            if sr_pressed and not was_sr_pressed:
                time_since_last_cmd = now - last_speed_cmd_time
                time_since_release = now - sr_release_time
                if time_since_last_cmd >= 1.0 and time_since_release >= 0.25:
                    send_speed_command(5)
                    last_speed_cmd_time = now
            elif not sr_pressed and was_sr_pressed:
                sr_release_time = now
            was_sr_pressed = sr_pressed
            
            # --- SL Speed Decrease (Bulletproof Debounce) ---
            if sl_pressed and not was_sl_pressed:
                time_since_last_cmd = now - last_speed_cmd_time
                time_since_release = now - sl_release_time
                if time_since_last_cmd >= 1.0 and time_since_release >= 0.25:
                    send_speed_command(-5)
                    last_speed_cmd_time = now
            elif not sl_pressed and was_sl_pressed:
                sl_release_time = now
            was_sl_pressed = sl_pressed

            # --- Drive Control (X-Axis Turn, R/ZR Throttle) ---
            # Y-axis is intentionally ignored to prevent downward drift runaway.
            
            # --- Dynamic Calibration ---
            minus_pressed = report["buttons"]["minus"]
            if minus_pressed and not was_minus_pressed:
                x_offset = report["stick"]["norm_x"]
                y_offset = report["stick"]["norm_y"]
                logger.info(f"Dynamic calibration updated offsets to X: {x_offset}, Y: {y_offset}")
            was_minus_pressed = minus_pressed
            
            x_turn = report["stick"]["norm_x"] - x_offset
            
            
            btn_r = report["buttons"]["r"]
            btn_zr = report["buttons"]["zr"]
            
            y_throttle = 0.0
            if btn_r and not btn_zr:
                y_throttle = 1.0
            elif btn_zr and not btn_r:
                y_throttle = -1.0
                
            # App is "active" if steering past deadzone OR requesting throttle
            is_active = abs(x_turn) > 0.0 or y_throttle != 0.0
            
            if is_active:
                if not was_active:
                    if request_lock(client):
                        was_active = True
                
                if was_active:
                    send_drive_command(x_turn, y_throttle)
            else:
                if was_active:
                    if request_lock(client):
                        send_drive_command(0.0, 0.0)
                    release_lock()
                    was_active = False
            
            time.sleep(1/60.0)

if __name__ == "__main__":
    main()
