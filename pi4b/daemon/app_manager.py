import time
import threading
import json
import logging
import os
import sys
import subprocess
import zmq
from typing import Optional

try:
    from .stop_app import stop_app as execute_stop_app
except ImportError:
    from pi4b.daemon.stop_app import stop_app as execute_stop_app

logger = logging.getLogger("daemon.app_manager")

class AppMetadata:
    def __init__(self, name: str = "", title: str = "", description: str = "", version: str = "", tags: list = None, icon: str = ""):
        self.name = name
        self.title = title
        self.description = description
        self.version = version
        self.tags = tags or []
        self.icon = icon

class BaseApp:
    def __init__(self, running_on_pi: bool = True):
        self.running_on_pi = running_on_pi

class AppManager:
    """Traffic cop that manages which app has priority to drive the hardware."""
    def __init__(self, backend=None, scene_motion=None):
        self._lock = threading.Lock()
        self.active_app: Optional[str] = None
        self.active_proc: Optional[subprocess.Popen] = None
        self.backend = backend
        self.scene_motion = scene_motion
        self.last_ping: float = 0.0
        self.timeout_sec = 2.0
        self.joycon_heartbeat = 0.0

        self.repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        joycon_cfg_path = os.path.join(self.repo_root, "pi4b", "services", "joycon_service", "config.json")
        with open(joycon_cfg_path, "r", encoding="utf-8") as f_jc:
            self.joycon_timeout_sec = float(json.load(f_jc)["hardware"]["packet_timeout_sec"])
        gestures_path = os.path.join(self.repo_root, "config", "gestures_universal.json")
        try:
            with open(gestures_path, "r", encoding="utf-8") as f:
                self.universal_gestures = json.load(f)["gestures"]
        except Exception as e:
            logger.error("Failed to load universal gestures from %s: %s", gestures_path, e)
            raise

        # Button edge & hold detection state
        self.btn_prev: dict[str, bool] = {}
        self.press_start: dict[str, float] = {}
        self.hold_triggered: dict[str, bool] = {}

        self.context = zmq.Context()
        self.sub_socket = self.context.socket(zmq.SUB)
        self.sub_socket.connect("tcp://127.0.0.1:5556")
        self.sub_socket.setsockopt_string(zmq.SUBSCRIBE, "")

        self.listener_thread = threading.Thread(target=self._zmq_listener, daemon=True)
        self.listener_thread.start()

    def _play_chime(self, event_name: str):
        def _post():
            try:
                import urllib.request
                req = urllib.request.Request(
                    "http://127.0.0.1:8085/api/play_sound",
                    data=json.dumps({"event": event_name}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=1.5):
                    pass
            except Exception as e:
                logger.debug("Failed to dispatch chime '%s': %s", event_name, e)
        threading.Thread(target=_post, daemon=True, name=f"Chime-{event_name}").start()

    def _zmq_listener(self):
        logger.info("AppManager JoyCon ZMQ listener started.")
        while True:
            try:
                msg = self.sub_socket.recv_json()
                endpoint = msg["endpoint"] if "endpoint" in msg else None
                payload = msg["payload"] if "payload" in msg else {}

                if endpoint == "/joycon/heartbeat":
                    status = payload["status"]
                    if status == "disconnected":
                        self.joycon_heartbeat = 0.0
                        self.btn_prev.clear()
                        self.press_start.clear()
                        self.hold_triggered.clear()
                    elif status == "alive":
                        self.joycon_heartbeat = time.monotonic()
                
                elif endpoint == "/joycon/state":
                    self.joycon_heartbeat = time.monotonic()
                    self._process_joycon_state(payload)
                    
            except Exception as e:
                logger.error(f"ZMQ listener error: {e}")
                time.sleep(1)

    def is_joycon_connected(self) -> bool:
        return (self.joycon_heartbeat > 0.0) and ((time.monotonic() - self.joycon_heartbeat) <= self.joycon_timeout_sec)

    def _process_joycon_state(self, state: dict):
        if "buttons" not in state:
            return
            
        now = time.monotonic()
        btns = state["buttons"]
        
        # Check universal buttons (supporting both lower and uppercase keys)
        btn_y = bool(btns["y"] if "y" in btns else (btns["Y"] if "Y" in btns else False))
        btn_a = bool(btns["a"] if "a" in btns else (btns["A"] if "A" in btns else False))
        btn_b = bool(btns["b"] if "b" in btns else (btns["B"] if "B" in btns else False))
        btn_plus = bool(btns["plus"] if "plus" in btns else (btns["PLUS"] if "PLUS" in btns else False))

        for key, pressed in [("Y", btn_y), ("A", btn_a), ("B", btn_b), ("PLUS", btn_plus)]:
            prev = self.btn_prev[key] if key in self.btn_prev else False
            if pressed and not prev:
                # Button pressed down
                self.press_start[key] = now
                self.hold_triggered[key] = False
                if key == "PLUS":
                    logger.info("➕ Detected PLUS_PRESS on Joy-Con")
                    self.execute_universal_action("PLUS_PRESS")
            elif pressed and prev:
                # Button being held
                duration = now - (self.press_start[key] if key in self.press_start else now)
                is_held = self.hold_triggered[key] if key in self.hold_triggered else False
                if duration >= 2.0 and not is_held:
                    self.hold_triggered[key] = True
                    if key == "A":
                        logger.info("⏱️ Detected A_HOLD_2S on Joy-Con")
                        self.execute_universal_action("A_HOLD_2S")
                    elif key == "B":
                        logger.info("⏱️ Detected B_HOLD_2S on Joy-Con")
                        self.execute_universal_action("B_HOLD_2S")
            elif not pressed and prev:
                # Button released
                duration = now - (self.press_start[key] if key in self.press_start else now)
                is_held = self.hold_triggered[key] if key in self.hold_triggered else False
                if not is_held:
                    if key == "Y" and duration < 1.0:
                        logger.info("👆 Detected Y_CLICK on Joy-Con")
                        self.execute_universal_action("Y_CLICK")
            self.btn_prev[key] = pressed

    def move_to_transition_pose(self, pose_name: str, duration: Optional[float] = None) -> bool:
        if self.backend is None:
            return False
        if pose_name == "disable_torque":
            return bool(self.backend.set_arm_torque(False))
        target_pose = self.backend.poses[pose_name]
        move_dur = float(duration) if duration is not None else float(self.backend.transition_duration_sec)
        return bool(self.backend.set_multi_servo_targets(target_pose, duration=move_dur))

    def stop_active_app(
        self,
        send_sigint: bool = True,
        move_to_transition: bool = True,
        transition_pose: Optional[str] = None,
    ):
        execute_stop_app(
            self,
            send_sigint=send_sigint,
            move_to_transition=move_to_transition,
            transition_pose=transition_pose,
        )

    def _get_app_start_chime(self, app_name: str) -> Optional[str]:
        cfg_path = os.path.join(self.repo_root, "pi4b", "apps", app_name, "config.json")
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    if "chimes" in cfg and "app_start" in cfg["chimes"]:
                        return cfg["chimes"]["app_start"]
            except Exception as e:
                logger.debug(f"Failed to read chime from {cfg_path}: {e}")
        return "app_start"

    def discover_apps(self) -> list[dict]:
        apps_root = os.path.join(self.repo_root, "pi4b", "apps")
        discovered = []
        if not os.path.exists(apps_root):
            return discovered
        for entry in sorted(os.listdir(apps_root)):
            app_dir = os.path.join(apps_root, entry)
            cfg_path = os.path.join(app_dir, "config.json")
            if os.path.isdir(app_dir) and os.path.isfile(cfg_path):
                try:
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                    name = cfg["name"]
                    script_path = os.path.join(app_dir, "app.py")
                    discovered.append({
                        "name": name,
                        "folder": entry,
                        "title": cfg["title"],
                        "startup_pose": str(cfg["startup_pose"]),
                        "icon": cfg["icon"],
                        "description": cfg["description"],
                        "tags": cfg["tags"],
                        "script": script_path if os.path.exists(script_path) else None,
                        "is_running": (self.active_app in (name, entry))
                    })
                except Exception as e:
                    logger.error("Failed to load app config from %s: %s", cfg_path, e)
        return discovered

    def launch_app(self, app_name: str, extra_env: Optional[dict] = None) -> bool:
        self.stop_active_app(send_sigint=True, move_to_transition=False)

        script = None
        startup_pose = None
        target_name = app_name
        for app in self.discover_apps():
            if app_name in (app["name"], app["folder"]):
                script = app["script"]
                target_name = app["name"]
                startup_pose = app["startup_pose"]
                break

        if not script or not os.path.exists(script):
            logger.error(f"Cannot launch app: unknown or missing script '{script}' for app '{app_name}'")
            return False

        self.move_to_transition_pose(startup_pose)
        logger.info(f"🚀 Spawning '{target_name}' from {script}...")
        try:
            env = dict(os.environ)
            env["PYTHONPATH"] = f"{self.repo_root}:{os.path.join(self.repo_root, 'pi4b')}"
            if extra_env:
                env.update(extra_env)
            proc = subprocess.Popen([sys.executable, script], env=env)
            with self._lock:
                self.active_proc = proc
                self.active_app = target_name
                self.last_ping = time.monotonic()

            # Confirm process startup using the app's scoped config variable
            chime = self._get_app_start_chime(app_name)
            if chime:
                self._play_chime(chime)
            return True
        except Exception as e:
            logger.error(f"Failed to spawn app '{app_name}': {e}")
            return False

    def execute_universal_action(self, gesture_key: str):
        if gesture_key not in self.universal_gestures:
            return
            
        action_def = self.universal_gestures[gesture_key]
        action = action_def["action"]
        
        if action == "sigint":
            logger.warning(f"🚨 [UNIVERSAL INTERRUPT] Caught {gesture_key}. Tearing down active app: {self.active_app}")
            self.stop_active_app(send_sigint=True)
            self._play_chime("app_exit_idle")
        
        elif action == "sigint_and_launch":
            target = action_def["target_app"]
            logger.warning(f"🚨 [UNIVERSAL INTERRUPT] Caught {gesture_key}. Tearing down active app and launching {target}")
            self.launch_app(target)

        elif action == "scene_gesture":
            skip_apps = action_def["skip_when_apps"] if "skip_when_apps" in action_def else []
            if self.active_app in skip_apps:
                return
            if self.scene_motion is None:
                logger.warning("SceneMotionController unavailable for %s", gesture_key)
                return
            gesture_name = str(action_def["gesture"])
            return_to_stance = bool(action_def["return_to_stance"]) if "return_to_stance" in action_def else True
            return_preset = str(action_def["return_preset"]) if "return_preset" in action_def else None
            if return_preset:
                with self.scene_motion._lock:
                    self.scene_motion.current_stance = return_preset
                    self.scene_motion.stance_targets.update(self.scene_motion._build_stance_targets(return_preset))
            logger.info("🐍 [UNIVERSAL GESTURE] Caught %s -> firing %s", gesture_key, gesture_name)
            self.scene_motion.play_gesture(gesture_name, return_to_stance=return_to_stance)

    def request_control(self, app_name: str, priority: int = 0) -> bool:
        now = time.monotonic()
        with self._lock:
            if self.active_proc is not None and self.active_proc.poll() is not None:
                logger.info(f"Active app '{self.active_app}' process terminated.")
                self.active_proc = None
                self.active_app = None

            if self.active_app is None or (now - self.last_ping) > self.timeout_sec:
                self.active_app = app_name
                self.last_ping = now
                return True
            if self.active_app == app_name or (
                app_name in ("beat_bandit", "beat_bandit_app")
                and self.active_app in ("beat_bandit", "beat_bandit_app")
            ):
                self.last_ping = now
                return True
            if priority >= 10:
                self.active_app = app_name
                self.last_ping = now
                return True
            return False

    def release_control(self, app_name: str) -> None:
        with self._lock:
            if self.active_proc is not None and self.active_proc.poll() is None:
                if app_name == "ALL":
                    self.active_app = None
                return
            if (
                self.active_app == app_name
                or app_name == "ALL"
                or (
                    app_name in ("beat_bandit", "beat_bandit_app")
                    and self.active_app in ("beat_bandit", "beat_bandit_app")
                )
            ):
                self.active_app = None

    def has_control(self, app_name: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if self.active_proc is not None:
                if self.active_proc.poll() is not None:
                    logger.info(f"Active app '{self.active_app}' process terminated.")
                    self.active_proc = None
                    self.active_app = None
                    return False
                if app_name in ("beat_bandit", "beat_bandit_app"):
                    return self.active_app in ("beat_bandit", "beat_bandit_app")
                return self.active_app == app_name

            # In-process or ping-based apps: release lock if timeout expired
            if self.active_app is not None and (now - self.last_ping) > self.timeout_sec:
                logger.info(f"Active app '{self.active_app}' timed out without ping. Releasing lock.")
                self.active_app = None

            if self.active_app == app_name or (
                app_name in ("beat_bandit", "beat_bandit_app")
                and self.active_app in ("beat_bandit", "beat_bandit_app")
            ):
                return True
            if self.active_app is None and app_name in ("ui", "system", "manual"):
                return True
            return False

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logger.info("Starting App Manager ZMQ Daemon...")
    manager = AppManager()
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        logger.info("App Manager shutting down.")
