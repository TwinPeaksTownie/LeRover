import time
import logging
import threading
import httpx
from concurrent.futures import ThreadPoolExecutor

from joycon_service import JoyConService

logger = logging.getLogger("joycon.app")
logging.basicConfig(level=logging.INFO)

DAEMON_URL = "http://127.0.0.1:8085/api"
APP_NAME = "joycon_app"

class TeleopApp:
    def __init__(self):
        self.service = JoyConService()
        self.io_pool = ThreadPoolExecutor(max_workers=4)
        
        self.mode = "ROVER"
        self.was_active = False
        self.last_lock_time = 0.0
        
        self.x_offset = 0.0
        self.y_offset = 0.0
        
        self.gantry_target = 0.0
        self.pedestal_target = 0.0
        self.last_aux_action_time = 0.0
        
        # Subscribe to service
        self.service.subscribe("BUTTON_Y_CLICK", self.on_estop)
        self.service.subscribe("BUTTON_B_SINGLE_CLICK", self.on_mode_switch)
        self.service.subscribe("BUTTON_B_HOLD_2S", self.on_listener_app)
        self.service.subscribe("BUTTON_A_HELD_2S", self.on_rover_arm)
        self.service.subscribe("BUTTON_SR_CLICK", lambda: self.on_speed_step(5))
        self.service.subscribe("BUTTON_SL_CLICK", lambda: self.on_speed_step(-5))
        self.service.subscribe("MINUS_CLICK", self.on_minus_click)
        self.service.subscribe("STICK_UPDATE", self.on_stick)
        self.service.subscribe("THROTTLE_UPDATE", self.on_throttle)
        
        self.current_x = 0.0
        self.current_y = 0.0
        self.current_throttle = 0.0

    def _async_post(self, endpoint: str, payload: dict = None, timeout: float = 0.5) -> dict:
        try:
            with httpx.Client() as client:
                kwargs = {"timeout": timeout}
                if payload is not None:
                    kwargs["json"] = payload
                r = client.post(f"{DAEMON_URL}{endpoint}", **kwargs)
                if r.status_code == 200:
                    return r.json()
        except Exception as e:
            logger.warning(f"Async post to {endpoint} failed: {e}")
        return {}

    def request_lock(self, now: float):
        self.last_lock_time = now
        res = self._async_post("/apps/lock", {"app_name": APP_NAME, "priority": 10})
        if res.get("granted", False):
            self.was_active = True

    def release_lock(self):
        self._async_post("/apps/release", {"app_name": APP_NAME})
        self.was_active = False

    def on_estop(self):
        logger.info("[BUTTON Y CLICK] Universal EMERGENCY STOP triggered!")
        self.io_pool.submit(self._async_post, "/motor/estop")

    def on_mode_switch(self):
        if self.mode == "ROVER":
            self.mode = "AUX"
            logger.info("⚙️ [MODE SWITCH] Switched to AUX Mode. Drivetrain disarmed.")
            # Disarm drivetrain
            if self.was_active:
                self.io_pool.submit(self._async_post, "/motor/drive", {"app_name": APP_NAME, "x": 0.0, "y": 0.0})
                self.release_lock()
        else:
            self.mode = "ROVER"
            logger.info("🏎️ [MODE SWITCH] Switched to ROVER Mode.")

    def on_rover_arm(self):
        self.mode = "ROVER"
        logger.info("🏎️ [MODE SWITCH] Button A Held -> Switched back to ROVER Mode and armed drivetrain.")

    def on_listener_app(self):
        logger.info("🎙️ [BUTTON B HOLD 2.0s] Launching listener_app...")
        self.io_pool.submit(self._async_post, "/apps/start", {"name": "listener_app"})

    def on_speed_step(self, delta: int):
        logger.info(f"🚀 [SPEED STEP {delta}%]")
        self.io_pool.submit(self._async_post, "/motor/speed", {"app_name": APP_NAME, "delta": delta})

    def on_minus_click(self):
        self.x_offset = self.current_x
        self.y_offset = self.current_y
        logger.info(f"🎯 Dynamic calibration updated offsets to X: {self.x_offset}, Y: {self.y_offset}")

    def on_stick(self, stick_data: dict):
        self.current_x = stick_data["norm_x"]
        self.current_y = stick_data["norm_y"]
        self.process_drive_logic()

    def on_throttle(self, throttle: float):
        self.current_throttle = throttle
        self.process_drive_logic()

    def process_drive_logic(self):
        now = time.time()
        x_norm = self.current_x - self.x_offset
        y_norm = self.current_y - self.y_offset
        
        if self.mode == "ROVER":
            is_active = abs(x_norm) > 0.0 or self.current_throttle != 0.0
            
            if is_active:
                if not self.was_active or (now - self.last_lock_time) >= 1.0:
                    self.io_pool.submit(self.request_lock, now)
                
                if self.was_active:
                    self.io_pool.submit(self._async_post, "/motor/drive", {"app_name": APP_NAME, "x": x_norm, "y": self.current_throttle}, 0.2)
            else:
                if self.was_active:
                    self.io_pool.submit(self._async_post, "/motor/drive", {"app_name": APP_NAME, "x": 0.0, "y": 0.0}, 0.2)
                    self.release_lock()
        else:
            # AUX Mode mapping
            if now - self.last_aux_action_time > 0.1:
                moved = False
                # Gantry X is servo 8, controlled by Y axis
                if y_norm > 0.35:
                    self.gantry_target = min(1.0, self.gantry_target + 0.1)
                    self.io_pool.submit(self._async_post, "/motor/servo", {"app_name": APP_NAME, "servo_id": 8, "target": self.gantry_target})
                    moved = True
                elif y_norm < -0.35:
                    self.gantry_target = max(-1.0, self.gantry_target - 0.1)
                    self.io_pool.submit(self._async_post, "/motor/servo", {"app_name": APP_NAME, "servo_id": 8, "target": self.gantry_target})
                    moved = True
                    
                # Pedestal is servo 7, controlled by X axis
                if x_norm > 0.35:
                    self.pedestal_target = min(1.0, self.pedestal_target + 0.1)
                    self.io_pool.submit(self._async_post, "/motor/servo", {"app_name": APP_NAME, "servo_id": 7, "target": self.pedestal_target})
                    moved = True
                elif x_norm < -0.35:
                    self.pedestal_target = max(-1.0, self.pedestal_target - 0.1)
                    self.io_pool.submit(self._async_post, "/motor/servo", {"app_name": APP_NAME, "servo_id": 7, "target": self.pedestal_target})
                    moved = True
                    
                if moved:
                    self.last_aux_action_time = now
                    # We need the lock to move servos too!
                    if not self.was_active or (now - self.last_lock_time) >= 1.0:
                        self.io_pool.submit(self.request_lock, now)

    def run(self):
        # Start the background pairing agent
        import subprocess, os, sys
        script_path = os.path.join(os.path.dirname(__file__), "pair_bluez.py")
        threading.Thread(target=lambda: subprocess.run([sys.executable, script_path], check=False), daemon=True).start()

        # Start the pubsub driver service blockingly
        self.service.start_polling()

if __name__ == "__main__":
    app = TeleopApp()
    app.run()
