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

    MOTOR_NAME_TO_ID = {
        "shoulder_pan": 1,
        "shoulder_lift": 2,
        "elbow_flex": 3,
        "wrist_flex": 4,
        "wrist_roll": 5,
        "gripper": 6,
        "aux_7": 7,
        "gantry_8": 8,
    }

    def set_arm_torque(self, enable: bool):
        self._post("/motor/torque", {"app_name": self.app_name, "enable": bool(enable)})

    def set_aux_torque(self, sid: int, enable: bool):
        self._post("/motor/torque", {"app_name": self.app_name, "servo_id": int(sid), "enable": bool(enable)})

    def interpolate_arm_norm(self, target_rom: dict, duration: float, steps: int = 25):
        targets = {}
        for k, v in target_rom.items():
            sid = self.MOTOR_NAME_TO_ID[k] if k in self.MOTOR_NAME_TO_ID else int(k)
            targets[sid] = float(v)
        self._post("/motor/multi_servo", {
            "app_name": self.app_name,
            "targets": targets,
            "duration": float(duration)
        })
        time.sleep(max(0.05, float(duration)))

    def dispatch_dance_frame(self, arm_rom: dict, s7_rom: float = None, s8_goal: float = None, s8_is_rom: bool = False, s8_speed: int = 0):
        targets = {}
        for k, v in arm_rom.items():
            sid = self.MOTOR_NAME_TO_ID[k] if k in self.MOTOR_NAME_TO_ID else int(k)
            targets[sid] = float(v)
        if s7_rom is not None:
            targets[7] = float(s7_rom)

        if targets:
            self._post("/motor/multi_servo", {
                "app_name": self.app_name,
                "targets": targets
            })

        if s8_goal is not None:
            if s8_is_rom:
                self._post("/motor/servo", {
                    "app_name": self.app_name,
                    "servo_id": 8,
                    "target": float(s8_goal)
                })
            else:
                self._post("/motor/servo", {
                    "app_name": self.app_name,
                    "servo_id": 8,
                    "ticks": int(s8_goal)
                })

try:
    from pi4b.media import audio_player as _inproc_audio_player
except ImportError:
    try:
        from media import audio_player as _inproc_audio_player  # type: ignore[no-redef]
    except ImportError:
        _inproc_audio_player = None  # type: ignore[assignment]


def dispatch_audio_event(kind: str = "incorrect", wav_path: str = None, stop_previous: bool = True, delay_sec: float = 0.0) -> float:
    if _inproc_audio_player is not None:
        try:
            if stop_previous:
                _inproc_audio_player.stop_audio()
            target_wav = wav_path or _inproc_audio_player.get_audio_file(kind)
            if target_wav:
                _inproc_audio_player.play_audio(target_wav)
            return 0.0
        except Exception as e:
            logger.debug("In-process audio dispatch notice: %s", e)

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
