#!/usr/bin/env python3
"""apps/listener_app/dispatcher.py - Intent Action Dispatcher & Selection Manager.

Executes parsed voice intents and manages track selection state:
  1. POSTURE: Executes normalized joint interpolations via load_dance_presets() with torque control.
  2. DOWNLOAD_SONG: Queries YouTube candidates and transitions state to SELECTING.
  3. PLAY_SONG: Transitions to Beat Bandit track or compiled preset sequence.
  4. SWITCH_APP: Delegates app transition to AppManager.
  5. EXIT: Terminates listener or returns to caller app.
  6. Track Selection: Cursor navigation, candidate selection, Mac analysis offload, and cancel.

Strict Fail-Fast Schema: Zero .get(k, default) fallbacks.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from typing import Dict, Any, Optional, List

try:
    from robot_backend import RobotBackend
except ImportError:
    try:
        from pi4b.apps.beat_bandit.api_client import DaemonApiClient as RobotBackend
    except ImportError:
        try:
            from apps.beat_bandit.api_client import DaemonApiClient as RobotBackend
        except ImportError:
            try:
                from pi4b.daemon.backend import RobotBackend
            except ImportError:
                RobotBackend = None

try:
    from apps.listener_app.song_pipeline import (
        find_compiled_sequence,
        find_beat_bandit_track,
        fetch_search_candidates,
        load_dance_presets,
        execute_mac_analysis,
    )
except ImportError:
    from pi4b.apps.listener_app.song_pipeline import (
        find_compiled_sequence,
        find_beat_bandit_track,
        fetch_search_candidates,
        load_dance_presets,
        execute_mac_analysis,
    )

logger = logging.getLogger("so101.listener_app.dispatcher")


class ActionDispatcher:
    """Dispatches recognized voice intents to physical hardware and application manager."""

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

    def __init__(self, config: Dict[str, Any], play_chime_fn) -> None:
        self.config = config
        self.play_chime = play_chime_fn
        self.dance_presets: Optional[Dict[str, Any]] = None
        self.interp_dur = float(self.config["motion"]["interpolation_duration_sec"])
        self.interp_steps = int(self.config["motion"]["interpolation_steps"])

        # Track selection state
        self.selection_lock = threading.Lock()
        self.selected_index: int = 0
        self.search_query: str = ""
        self.search_results: List[Dict[str, Any]] = []
        self.last_analyzed_track: Optional[Dict[str, Any]] = None

    def _post_daemon_api(self, endpoint: str, payload: Dict[str, Any], timeout: float = 2.0) -> None:
        """Dispatches a fail-fast JSON POST request to the local daemon HTTP API."""
        port = int(self.config["network"]["pi4b_port"])
        url = f"http://127.0.0.1:{port}/api{endpoint}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Daemon API {endpoint} returned HTTP {resp.status}")

    def _set_arm_torque(self, backend: Optional[RobotBackend], enable: bool) -> None:
        """Enables or disables arm servo torque via in-process backend or daemon HTTP API."""
        if backend is not None:
            backend.set_arm_torque(enable=enable)
            return
        app_name = str(self.config["name"])
        self._post_daemon_api("/motor/torque", {
            "app_name": app_name,
            "enable": bool(enable),
        })

    def _interpolate_arm_norm(
        self,
        backend: Optional[RobotBackend],
        target_rom: Dict[str, Any],
        duration: float,
        steps: int,
    ) -> None:
        """Interpolates arm joints to normalized targets via in-process backend or daemon HTTP API."""
        if backend is not None:
            backend.interpolate_arm_norm(target_rom, duration=duration, steps=steps)
            return
        targets: Dict[int, float] = {}
        for k, v in target_rom.items():
            sid = self.MOTOR_NAME_TO_ID[k] if k in self.MOTOR_NAME_TO_ID else int(k)
            targets[sid] = float(v)
        app_name = str(self.config["name"])
        acc = int(self.config["motion"]["acceleration"])
        self._post_daemon_api("/motor/multi_servo", {
            "app_name": app_name,
            "targets": targets,
            "duration": float(duration),
            "acc": acc,
        })
        time.sleep(max(0.05, float(duration)))

    def execute_posture(self, backend: Optional[RobotBackend], action: str, app=None) -> None:
        """Executes calibrated arm posture movement on RobotBackend or via daemon HTTP API."""
        logger.info("Executing posture action: '%s' (duration=%.1fs, steps=%d)",
                    action, self.interp_dur, self.interp_steps)

        if not self.dance_presets:
            if app is not None and hasattr(app, "dance_presets") and bool(app.dance_presets):
                self.dance_presets = app.dance_presets
            else:
                self.dance_presets = load_dance_presets()

        if action == "stand":
            self._set_arm_torque(backend, enable=True)
            target = self.dance_presets["stand"]["normalized"]
            self._interpolate_arm_norm(backend, target, duration=self.interp_dur, steps=self.interp_steps)
            if app is not None:
                app.action_taken = "Moved to stand"
        elif action == "sit":
            self._set_arm_torque(backend, enable=True)
            sit_key = "sit" if "sit" in self.dance_presets else "squat"
            target = self.dance_presets[sit_key]["normalized"]
            self._interpolate_arm_norm(backend, target, duration=self.interp_dur, steps=self.interp_steps)
            if app is not None:
                app.action_taken = "Moved to sit"
        elif action == "tiptoes":
            self._set_arm_torque(backend, enable=True)
            tiptoe_key = "tiptoe" if "tiptoe" in self.dance_presets else "tiptoes"
            target = self.dance_presets[tiptoe_key]["normalized"]
            self._interpolate_arm_norm(backend, target, duration=self.interp_dur, steps=self.interp_steps)
            if app is not None:
                app.action_taken = "Moved to tiptoes"
        elif action == "play_dead":
            self._set_arm_torque(backend, enable=True)
            dead_key = str(self.config["motion"]["dead_posture"])
            target = self.dance_presets[dead_key]["normalized"]
            self._interpolate_arm_norm(backend, target, duration=self.interp_dur, steps=self.interp_steps)
            self._set_arm_torque(backend, enable=False)
            if app is not None:
                app.action_taken = "Playing dead (torque relaxed)"
            self.play_chime("play_dead")
        else:
            raise KeyError(f"Unsupported posture action: '{action}'")

    def navigate_selection(self, step: int, app=None) -> int:
        """Navigates track selection cursor up (-1) or down (+1)."""
        with self.selection_lock:
            if not self.search_results:
                return 0
            n = len(self.search_results)
            self.selected_index = max(0, min(n - 1, self.selected_index + step))
            track_title = str(self.search_results[self.selected_index]["title"])
            if app is not None:
                app.selected_index = self.selected_index
                app.action_taken = f"Selecting: {track_title}"
            logger.info("Track selection navigated to index %d: %s", self.selected_index, track_title)
            return self.selected_index

    def select_track(self, index: int, app=None) -> Dict[str, Any]:
        """Selects a candidate track by index without triggering download."""
        with self.selection_lock:
            if not self.search_results:
                raise ValueError("select_track called with empty search_results")
            if index < 0 or index >= len(self.search_results):
                raise IndexError(f"Track selection index {index} out of bounds (total: {len(self.search_results)})")
            self.selected_index = index
            target_track = self.search_results[index]
            _ = target_track["video_id"]
            _ = target_track["title"]
            if app is not None:
                app.selected_index = index
            logger.info("Track selected at index %d: '%s' (%s)", index, target_track["title"], target_track["video_id"])
            return target_track

    def cancel_selection(self, app=None) -> None:
        """Cleanly escapes SELECTING or ANALYZING state back to IDLE."""
        with self.selection_lock:
            self.search_results = []
            self.selected_index = 0
            if app is not None:
                with app._selection_lock:
                    app.state = "IDLE"
                    app.search_results = []
                    app.selected_index = 0
                    app.action_taken = "Selection cancelled. Press Button B to speak"
        self.play_chime("cancel")
        logger.info("Track selection cleanly cancelled. Returned to IDLE.")

    def trigger_analysis(self, index: Optional[int] = None, app=None) -> Dict[str, Any]:
        """Triggers neural rhythm analysis on Mac Mini for chosen track in background thread."""
        with self.selection_lock:
            if app is not None and app.state == "ANALYZING":
                raise RuntimeError("trigger_analysis rejected: Mac analysis already active")
            if not self.search_results:
                raise ValueError("trigger_analysis called with empty search_results")

            if index is None:
                index = self.selected_index
            if index < 0 or index >= len(self.search_results):
                raise IndexError(f"Analysis index {index} out of bounds (total: {len(self.search_results)})")

            self.selected_index = index
            target_track = self.search_results[index]
            _ = target_track["video_id"]
            _ = target_track["title"]

            logger.info("Triggering Mac analysis for track index %d: '%s' (%s)...",
                        index, target_track["title"], target_track["video_id"])
            if app is not None:
                with app._selection_lock:
                    app.selected_index = index
                    app.state = "ANALYZING"
            self.play_chime("commit")

        def _worker():
            try:
                entry = execute_mac_analysis(target_track)
                with self.selection_lock:
                    self.last_analyzed_track = entry
                    if app is not None:
                        with app._selection_lock:
                            app.last_analyzed_track = entry
                            app.state = "IDLE"
                self.play_chime("commit")
            except Exception as e:
                logger.error("Mac analysis error for track '%s': %s", target_track["title"], e, exc_info=True)
                with self.selection_lock:
                    if app is not None:
                        with app._selection_lock:
                            app.error = str(e)
                            app.state = "IDLE"
                self.play_chime("cancel")

        threading.Thread(target=_worker, daemon=True).start()
        return target_track

    def dispatch(self, intent: Dict[str, Any], app, backend: Optional[RobotBackend] = None) -> bool:
        """Dispatches intent to appropriate subsystem. Returns True if handled."""
        intent_type = intent["intent"]

        if intent_type == "SWITCH_APP":
            target_app = intent["app"]
            app.action_taken = f"Switching to {target_app}"
            logger.info("Switching to app '%s', terminating listener...", target_app)
            if hasattr(app, "app_manager") and app.app_manager is not None:
                def _switch_app():
                    try:
                        app.app_manager.start_app_by_name(target_app)
                    except Exception as ex:
                        logger.error("Failed switching to app '%s': %s", target_app, ex, exc_info=True)
                threading.Thread(target=_switch_app, daemon=True).start()
            else:
                def _switch_app_rest():
                    try:
                        port = int(self.config["network"]["pi4b_port"])
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/apps/start",
                            data=json.dumps({"name": target_app}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        )
                        with urllib.request.urlopen(req, timeout=2.0):
                            pass
                    except Exception as e:
                        logger.error("Failed switching app via REST: %s", e)
                threading.Thread(target=_switch_app_rest, daemon=True).start()
            app.stop()
            return True

        elif intent_type == "POSTURE":
            action = intent["action"]
            self.execute_posture(backend, action, app=app)
            return True

        elif intent_type == "SEQUENCE":
            sequence = str(intent["sequence"])
            if sequence == "sequence_attack":
                app_name = str(self.config["name"])
                lock_priority = int(self.config["interlock"]["lock_priority"])
                self._post_daemon_api(
                    "/apps/lock",
                    {"app_name": app_name, "priority": lock_priority},
                    timeout=1.0,
                )
                self._post_daemon_api(
                    "/motor/attack_sequence",
                    {"app_name": app_name},
                    timeout=3.0,
                )
                if app is not None:
                    app.action_taken = "Burnout attack triggered (Mario countdown)"
                logger.info("Dispatched '%s' via /api/motor/attack_sequence", sequence)
                return True
            raise KeyError(f"Unsupported voice sequence: '{sequence}'")

        elif intent_type == "DOWNLOAD_SONG":
            with self.selection_lock:
                if app.state == "ANALYZING":
                    logger.warning("Rejecting search query: track analysis active on Mac")
                    self.play_chime("cancel")
                    return False
            title = intent["title"]
            artist = intent["artist"]
            query_str = f"{title} {artist}".strip()
            app.action_taken = f"Searching tracks: '{query_str}'"
            with self.selection_lock:
                self.search_query = query_str
                with app._selection_lock:
                    app.search_query = query_str
                    app.state = "SEARCHING"
            logger.info("Querying top 4 tracks for '%s'...", query_str)
            try:
                candidates = fetch_search_candidates(query_str, limit=4)
                with self.selection_lock:
                    self.search_results = candidates
                    self.selected_index = 0
                    with app._selection_lock:
                        app.search_results = candidates
                        app.selected_index = 0
                        app.state = "SELECTING"
                logger.info("Retrieved %d candidates for selection: %s",
                            len(candidates), [c["title"] for c in candidates])
            except Exception as e:
                logger.error("Search query failed for '%s': %s", query_str, e, exc_info=True)
                with self.selection_lock:
                    with app._selection_lock:
                        app.error = str(e)
                        app.state = "IDLE"
                self.play_chime("cancel")
            return True

        elif intent_type == "PLAY_SONG":
            title = intent["title"]
            bb_track = find_beat_bandit_track(title)
            if bb_track is not None:
                track_id = str(bb_track["track_id"])
                track_title = str(bb_track["title"])
                app.action_taken = f"Playing Beat Bandit: '{track_title}'"
                logger.info("Found Beat Bandit track '%s' (ID: %s), transitioning...", track_title, track_id)
                if hasattr(app, "app_manager") and app.app_manager is not None:
                    def _on_bb_started(bb_app):
                        if hasattr(bb_app, "start_track_by_url_or_id"):
                            logger.info("Triggering Beat Bandit playback for '%s'...", track_id)
                            bb_app.start_track_by_url_or_id(app.app_manager.backend, track_id)
                    app.app_manager.switch_app("beat_bandit_app", on_started=_on_bb_started)
                    return True
                else:
                    try:
                        port = int(self.config["network"]["pi4b_port"])
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/apps/start",
                            data=json.dumps({"name": "beat_bandit_app", "track_id": track_id}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        )
                        with urllib.request.urlopen(req, timeout=5.0):
                            pass
                        logger.info("Successfully requested transition to beat_bandit_app for track '%s'", track_id)
                    except Exception as e:
                        logger.error("Failed launching beat_bandit_app via REST: %s", e)
                    app.stop()
                    return True
            else:
                seq_file = find_compiled_sequence(title)
                if seq_file is not None:
                    app.action_taken = f"Playing Preset: '{title}'"
                    logger.info("Found compiled sequence '%s', launching preset_app...", seq_file)
                    if hasattr(app, "app_manager") and app.app_manager is not None:
                        def _launch_preset():
                            try:
                                app.app_manager.start_app_by_name("preset_app")
                            except Exception as ex:
                                logger.error("Failed to start preset_app: %s", ex, exc_info=True)
                        threading.Thread(target=_launch_preset, daemon=True).start()
                    else:
                        def _launch_preset_rest():
                            try:
                                port = int(self.config["network"]["pi4b_port"])
                                req = urllib.request.Request(
                                    f"http://127.0.0.1:{port}/api/apps/start",
                                    data=json.dumps({"name": "preset_app"}).encode("utf-8"),
                                    headers={"Content-Type": "application/json"}
                                )
                                with urllib.request.urlopen(req, timeout=2.0):
                                    pass
                            except Exception as e:
                                logger.error("Failed launching preset_app via REST: %s", e)
                        threading.Thread(target=_launch_preset_rest, daemon=True).start()
                    app.stop()
                    return True
                else:
                    logger.info("Song '%s' not cached in Beat Bandit. Querying candidates for download...", title)
                    app.action_taken = f"Searching tracks: '{title}'"
                    with self.selection_lock:
                        self.search_query = title
                        with app._selection_lock:
                            app.search_query = title
                            app.state = "SEARCHING"
                    try:
                        candidates = fetch_search_candidates(title, limit=4)
                        with self.selection_lock:
                            self.search_results = candidates
                            self.selected_index = 0
                            with app._selection_lock:
                                app.search_results = candidates
                                app.selected_index = 0
                                app.state = "SELECTING"
                        logger.info("Retrieved %d candidates for '%s'", len(candidates), title)
                        return True
                    except Exception as e:
                        logger.error("Candidate search failed for '%s': %s", title, e)
                        app.action_taken = str(self.config["feedback"]["unmatched_action"])
                        self.play_chime("cancel")
                        return False

        elif intent_type == "EXIT":
            app.action_taken = "Exiting Voice Listener"
            logger.info("Exit command received, stopping listener app...")
            if hasattr(app, "caller_app") and app.caller_app and hasattr(app, "app_manager") and app.app_manager is not None:
                caller = str(app.caller_app)
                def _return_to_caller_exit():
                    try:
                        logger.info("Returning to caller app '%s' on exit...", caller)
                        app.app_manager.start_app_by_name(caller)
                    except Exception as ex:
                        logger.error("Failed to return to caller app '%s': %s", caller, ex)
                threading.Thread(target=_return_to_caller_exit, daemon=True).start()
            app.stop()
            return True

        else:
            app.action_taken = str(self.config["feedback"]["unmatched_action"])
            logger.warning("Unrecognized voice intent '%s'.", intent_type)
            self.play_chime("cancel")
            return True
