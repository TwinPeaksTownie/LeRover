import time
import httpx
import logging

from joycon_driver import JoyConDriver

logger = logging.getLogger("joycon.app")

DAEMON_URL = "http://127.0.0.1:8085/api"
APP_NAME = "joycon_app"

def request_lock(client: httpx.Client) -> bool:
    try:
        r = client.post(f"{DAEMON_URL}/apps/lock", json={"app_name": APP_NAME, "priority": 10})
        return r.json().get("granted", False)
    except Exception as e:
        logger.warning(f"Failed to request lock: {e}")
        return False

def send_drive_command(client: httpx.Client, x: float, y: float):
    try:
        client.post(f"{DAEMON_URL}/motor/drive", json={"app_name": APP_NAME, "x": x, "y": y})
    except Exception as e:
        logger.warning(f"Failed to send drive target: {e}")

def release_lock(client: httpx.Client):
    try:
        client.post(f"{DAEMON_URL}/apps/release", json={"app_name": APP_NAME})
    except Exception as e:
        logger.warning(f"Failed to release lock: {e}")

def main():
    driver = JoyConDriver()
    
    print("Searching for Joy-Con...")
    while not driver.open():
        time.sleep(1.0)
        
    print(f"Connected to {driver.controller_type}. Starting 60Hz loop...")
    
    with httpx.Client() as client:
        was_active = False
        # Loop at 60Hz
        while True:
            raw_report = driver.read_report(timeout_ms=50)
            if not raw_report:
                continue
                
            report = None
            if raw_report[0] == 0x30:
                report = driver.parse_report_30(raw_report)
            elif raw_report[0] == 0x3F:
                driver.parse_report_3F(raw_report)
                continue
                
            if not report:
                continue
                
            # Check deadman switch (e.g. holding ZR or ZL to drive)
            is_active = report["buttons"]["zr"] or report["buttons"]["zl"]
            
            if is_active:
                if request_lock(client):
                    x = report["stick"]["norm_x"]
                    y = report["stick"]["norm_y"]
                    send_drive_command(client, x, y)
                was_active = True
            else:
                if was_active:
                    if request_lock(client):
                        send_drive_command(client, 0.0, 0.0)
                    release_lock(client)
                    was_active = False

            time.sleep(1/60.0)

if __name__ == "__main__":
    main()
