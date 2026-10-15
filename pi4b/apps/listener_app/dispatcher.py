#!/usr/bin/env python3
"""apps/listener_app/dispatcher.py - Intent Action Dispatcher for Voice Assistant.

Executes parsed voice intents directly through the Hardware Daemon REST API:
  1. POSTURE: Smoothly interpolates arm servos via POST /api/motor/multi_servo
  2. SWITCH_APP: Transitions active app via POST /api/apps/start
  3. EXIT: Stops listener_app cleanly
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional, Dict, Any

logger = logging.getLogger("so101.listener_app.dispatcher")

DEFAULT_POSTURES = {
    "stand": {"1": 50.0, "2": 26.0, "3": 46.0, "4": 70.0, "5": 50.0, "6": 0.0},
    "sit": {"1": 50.0, "2": 4.0, "3": 69.0, "4": 70.0, "5": 50.0, "6": 0.0},
    "tiptoes": {"1": 50.0, "2": 43.0, "3": 19.0, "4": 70.0, "5": 50.0, "6": 0.0},
    "play_dead": {"1": 50.0, "2": 10.0, "3": 20.0, "4": 50.0, "5": 50.0, "6": 0.0},
}


class ActionDispatcher:
    """Dispatches recognized voice intents to physical hardware and application manager."""

    def __init__(self, config: Dict[str, Any], play_chime_fn) -> None:
        self.config = config
        self.play_chime = play_chime_fn
        self.interp_dur = float(self.config["motion"]["interpolation_duration_sec"])
        self.interp_steps = int(self.config["motion"]["interpolation_steps"])
        self.api_base = f"http://127.0.0.1:{self.config['network']['pi4b_port']}/api"
        self.postures = self._load_postures()

    def _load_postures(self) -> Dict[str, Dict[str, float]]:
        """Loads posture normalized servo targets from presets_dance.json with robust fallback."""
        candidates = [
            Path(__file__).resolve().parent.parent / "preset_app" / "presets" / "presets_dance.json",
            Path("/home/carson/refactored_rover/pi4b/apps/preset_app/presets/presets_dance.json"),
        ]
        motor_name_to_id = {
            "shoulder_pan": "1",
            "shoulder_lift": "2",
            "elbow_flex": "3",
            "wrist_flex": "4",
            "wrist_roll": "5",
            "gripper": "6",
        }

        for path in candidates:
            if path.exists():
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    loaded = {}
                    for pose_name, pose_data in data.items():
                        if "normalized" in pose_data:
                            norm_targets = {}
                            for m_name, val in pose_data["normalized"].items():
                                if m_name in motor_name_to_id:
                                    norm_targets[motor_name_to_id[m_name]] = float(val)
                            loaded[pose_name] = norm_targets
                    if "arch" in loaded and "play_dead" not in loaded:
                        loaded["play_dead"] = loaded["arch"]
                    if "squat" in loaded and "sit" not in loaded:
                        loaded["sit"] = loaded["squat"]
                    if "tiptoe" in loaded and "tiptoes" not in loaded:
                        loaded["tiptoes"] = loaded["tiptoe"]
                    logger.info("Successfully loaded posture presets from %s: %s", path, list(loaded.keys()))
                    return loaded
                except Exception as e:
                    logger.warning("Failed reading posture presets from %s: %s", path, e)

        logger.info("Using embedded default posture presets: %s", list(DEFAULT_POSTURES.keys()))
        return dict(DEFAULT_POSTURES)

    def _post(self, endpoint: str, data: dict, timeout: float = 3.0) -> dict:
        payload = json.dumps(data).encode("utf-8")
        req = urllib.request.Request(
            f"{self.api_base}{endpoint}",
            data=payload,
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                raise RuntimeError(f"POST {endpoint} returned HTTP status {resp.status}")
            return json.loads(resp.read().decode("utf-8"))

    def _get(self, endpoint: str, timeout: float = 2.0) -> dict:
        req = urllib.request.Request(f"{self.api_base}{endpoint}")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                raise RuntimeError(f"GET {endpoint} returned HTTP status {resp.status}")
            return json.loads(resp.read().decode("utf-8"))

    def execute_posture(self, action: str, app=None) -> bool:
        """Interpolates arm servos smoothly to the target posture using the daemon API."""
        if action not in self.postures:
            raise KeyError(f"Unsupported posture action '{action}'. Known: {list(self.postures.keys())}")

        target_norm = self.postures[action]
        logger.info("Executing posture '%s' -> %s", action, target_norm)

        # 1. Ensure arm torque is enabled prior to trajectory interpolation
        self._post("/motor/torque", {
            "app_name": "listener_app",
            "enable": True
        })

        acc = int(self.config["motion"]["acceleration"])
        self._post("/motor/multi_servo", {
            "app_name": "listener_app",
            "targets": target_norm,
            "duration": self.interp_dur,
            "acc": acc
        })

        # Wait for the continuous hardware trajectory to finish
        time.sleep(self.interp_dur)

        if action == "play_dead":
            # Immediately release arm torque upon reaching dead posture, then play chime
            self._post("/motor/torque", {
                "app_name": "listener_app",
                "enable": False
            })
            if app is not None:
                app.action_taken = "Playing dead (torque relaxed)"
            self.play_chime("play_dead")
            logger.info("💀 'play_dead' posture reached and arm torque relaxed.")
        else:
            if app is not None:
                app.action_taken = f"Moved to {action}"
            self.play_chime("commit")

        return True

    def dispatch(self, intent: Dict[str, Any], app) -> bool:
        """Dispatches intent to appropriate subsystem. Returns True if handled."""
        intent_type = intent["intent"] if "intent" in intent else "UNKNOWN"

        if intent_type == "SWITCH_APP":
            target_app = intent["app"]
            app.action_taken = f"Switching to {target_app}"
            logger.info("Switching to app '%s', terminating listener...", target_app)
            self.play_chime("commit")
            
            def _switch_app():
                time.sleep(0.3)
                self._post("/apps/start", {"name": target_app})
                
            threading.Thread(target=_switch_app, daemon=True).start()
            app.stop()
            return True

        elif intent_type == "POSTURE":
            action = intent["action"]
            success = self.execute_posture(action, app=app)
            return success

        elif intent_type == "EXIT":
            app.action_taken = "Exiting Voice Assistant"
            logger.info("Exit command received, stopping listener app...")
            self.play_chime("exit")
            app.stop()
            return True

        else:
            app.action_taken = str(self.config["feedback"]["unmatched_action"])
            logger.warning("Unrecognized voice intent '%s'.", intent_type)
            self.play_chime("cancel")
            return False
