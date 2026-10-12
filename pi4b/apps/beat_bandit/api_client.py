import httpx
import time
import logging

logger = logging.getLogger("api_client")

class DaemonApiClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8085/api", app_name: str = "beat_bandit"):
        self.base_url = base_url
        self.app_name = app_name
        self.client = httpx.Client(timeout=0.5)

    def _post(self, endpoint: str, json: dict):
        try:
            self.client.post(f"{self.base_url}{endpoint}", json=json)
        except Exception as e:
            logger.debug("API Client post error: %s", e)

    def set_arm_torque(self, enable: bool):
        # We don't have a batch torque endpoint, so we just loop or we could add one.
        # But for the player, it's just a startup step.
        pass # Optional, could be implemented if really needed

    def set_aux_torque(self, sid: int, enable: bool):
        pass

    def interpolate_arm_norm(self, target_rom: dict, duration: float, steps: int = 25):
        # For simplicity, just snap to it or do a simple client-side loop
        step_time = duration / steps
        for _ in range(steps):
            self.dispatch_dance_frame(target_rom)
            time.sleep(step_time)

    def dispatch_dance_frame(self, arm_rom: dict, s7_rom: float = None, s8_goal: float = None, s8_is_rom: bool = False, s8_speed: int = 0):
        # Translate the dictionary of motor IDs to a multi_servo command
        targets = {}
        # Assuming arm_rom keys are '1', '2', etc. strings or ints
        for k, v in arm_rom.items():
            targets[int(k)] = float(v)
        if s7_rom is not None:
            targets[7] = float(s7_rom)
        if s8_goal is not None:
            targets[8] = float(s8_goal)

        self._post("/motor/multi_servo", {
            "app_name": self.app_name,
            "targets": targets
        })

def dispatch_audio_event(kind: str = "incorrect", wav_path: str = None, stop_previous: bool = True, delay_sec: float = 0.0) -> float:
    try:
        httpx.post("http://127.0.0.1:8085/api/play_sound", json={
            "event": kind,
            "wav_path": wav_path or "",
            "stop_previous": stop_previous,
            "delay_sec": delay_sec,
            "action": ""
        }, timeout=1.0)
    except Exception as e:
        logger.warning("Failed to dispatch audio event: %s", e)
    return 0.0
