#!/usr/bin/env python3
"""apps/listener_app/app.py - Push-to-Talk Voice Listener for Rover.

Coordinates push-to-talk voice interface:
  IDLE -> Button B Tap -> Wake Chime -> AudioStreamClient & VAD -> Vosk ASR -> Commit Chime -> ActionDispatcher

Strict Fail-Fast schema compliance.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional, Dict, Any

import zmq

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"

try:
    from apps.listener_app.intent_parser import parse_intent
    from apps.listener_app.audio_client import AudioStreamClient, VoiceActivityDetector
    from apps.listener_app.vosk_client import VoskClient
    from apps.listener_app.dispatcher import ActionDispatcher
except ImportError:
    try:
        from pi4b.apps.listener_app.intent_parser import parse_intent
        from pi4b.apps.listener_app.audio_client import AudioStreamClient, VoiceActivityDetector
        from pi4b.apps.listener_app.vosk_client import VoskClient
        from pi4b.apps.listener_app.dispatcher import ActionDispatcher
    except ImportError:
        from intent_parser import parse_intent
        from audio_client import AudioStreamClient, VoiceActivityDetector
        from vosk_client import VoskClient
        from dispatcher import ActionDispatcher

APP_NAME = "listener_app"
logger = logging.getLogger("so101.app.listener_app")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


def load_listener_config() -> Dict[str, Any]:
    """Loads listener_app config with strict fail-fast validation."""
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Missing required ListenerApp config: {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    _ = cfg["name"]
    _ = cfg["title"]
    _ = cfg["chimes"]["wake"]
    _ = cfg["chimes"]["commit"]
    _ = cfg["chimes"]["error"]
    _ = cfg["network"]["pi4b_port"]
    _ = cfg["network"]["vosk_websocket_port"]
    _ = cfg["network"]["joycon_zmq_host"]
    _ = cfg["network"]["joycon_zmq_port"]
    _ = cfg["interlock"]["lock_priority"]
    _ = cfg["interlock"]["lock_http_timeout_sec"]
    _ = cfg["interlock"]["lock_refresh_interval_sec"]
    _ = cfg["vad"]["audio_stream_connect_timeout_sec"]
    _ = cfg["feedback"]["idle_action"]
    _ = cfg["feedback"]["listening_action"]
    _ = cfg["feedback"]["unrecognized_prompt"]
    _ = cfg["app_aliases"]
    return cfg


class ListenerApp:
    """Standalone Push-to-Talk Voice Listener."""

    def __init__(self) -> None:
        self.config = load_listener_config()
        self.api_port = int(self.config["network"]["pi4b_port"])
        self.api_base = f"http://127.0.0.1:{self.api_port}/api"
        self.lock_priority = int(self.config["interlock"]["lock_priority"])
        self.lock_http_timeout_sec = float(self.config["interlock"]["lock_http_timeout_sec"])
        self.lock_refresh_interval_sec = float(self.config["interlock"]["lock_refresh_interval_sec"])

        # Modular Subsystems
        self.audio_client = AudioStreamClient(self.config)
        self.vad = VoiceActivityDetector(self.config)
        self.vosk_client = VoskClient(self.config)
        self.dispatcher = ActionDispatcher(self.config, self._play_chime)

        # State
        self.state: str = "IDLE"
        self.transcript: str = str(self.config["feedback"]["idle_transcript"])
        self.action_taken: str = str(self.config["feedback"]["idle_action"])
        self.error: Optional[str] = None

        self.running = False
        self.stop_event = threading.Event()
        self.start_listen_event = threading.Event()
        self.abort_listen_event = threading.Event()

        # Joy-Con ZMQ Subscriber
        zmq_host = str(self.config["network"]["joycon_zmq_host"])
        zmq_port = int(self.config["network"]["joycon_zmq_port"])
        self.zmq_context = zmq.Context()
        self.sub_socket = self.zmq_context.socket(zmq.SUB)
        self.sub_socket.connect(f"tcp://{zmq_host}:{zmq_port}")
        self.sub_socket.setsockopt_string(zmq.SUBSCRIBE, "")

        self._selection_lock = threading.Lock()
        self.prev_btn_b = True  # Assume pressed on startup until proven released
        self.prev_btn_a = False
        self.prev_dpad_up = False
        self.prev_dpad_down = False
        self.release_guarded = False  # Armed only after seeing explicit release
        self.last_trigger_time = 0.0
        self.debounce_sec = float(self.config["execution"]["btn_debounce_sec"])
        self.last_lock_refresh = 0.0

    @property
    def search_results(self) -> list:
        return self.dispatcher.search_results

    @search_results.setter
    def search_results(self, val: list) -> None:
        self.dispatcher.search_results = val

    @property
    def selected_index(self) -> int:
        return self.dispatcher.selected_index

    @selected_index.setter
    def selected_index(self, val: int) -> None:
        self.dispatcher.selected_index = val

    @property
    def search_query(self) -> str:
        return self.dispatcher.search_query

    @search_query.setter
    def search_query(self, val: str) -> None:
        self.dispatcher.search_query = val

    @property
    def last_analyzed_track(self) -> Optional[dict]:
        return self.dispatcher.last_analyzed_track

    @last_analyzed_track.setter
    def last_analyzed_track(self, val: Optional[dict]) -> None:
        self.dispatcher.last_analyzed_track = val

    def _post(self, endpoint: str, data: dict, timeout: float = 0.5) -> None:
        def _send():
            try:
                payload = json.dumps(data).encode("utf-8")
                req = urllib.request.Request(
                    f"{self.api_base}{endpoint}",
                    data=payload,
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=timeout):
                    pass
            except Exception as e:
                logger.debug("POST %s failed: %s", endpoint, e)

        threading.Thread(target=_send, daemon=True).start()

    def _play_chime(self, chime_key: str) -> None:
        event_name = str(self.config["chimes"][chime_key])
        logger.info("Playing chime '%s' (event: '%s')", chime_key, event_name)
        self._post("/play_sound", {"event": event_name})

    def request_lock(self) -> None:
        self._post(
            "/apps/lock",
            {"app_name": APP_NAME, "priority": self.lock_priority},
            timeout=self.lock_http_timeout_sec,
        )

    def release_lock(self) -> None:
        try:
            payload = json.dumps({"app_name": APP_NAME, "priority": self.lock_priority}).encode("utf-8")
            req = urllib.request.Request(
                f"{self.api_base}/apps/release",
                data=payload,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=self.lock_http_timeout_sec):
                pass
        except Exception as e:
            logger.debug("Lock release error: %s", e)

    def _process_joycon_report(self, state: dict) -> None:
        btns = state["buttons"] if "buttons" in state else {}
        btn_b = bool(btns["b"] if "b" in btns else (btns["B"] if "B" in btns else False))
        btn_a = bool(btns["a"] if "a" in btns else (btns["A"] if "A" in btns else False))
        dpad_up = bool(btns["dpad_up"] if "dpad_up" in btns else (btns["up"] if "up" in btns else False))
        dpad_down = bool(btns["dpad_down"] if "dpad_down" in btns else (btns["down"] if "down" in btns else False))
        now = time.time()

        if self.state == "SELECTING":
            if btn_a and not self.prev_btn_a:
                logger.info("🔘 Button A pressed in SELECTING state: confirming track analysis")
                self.dispatcher.trigger_analysis(app=self)
            elif btn_b and not self.prev_btn_b:
                logger.info("🔘 Button B pressed in SELECTING state: cancelling selection")
                self.dispatcher.cancel_selection(app=self)
            elif dpad_up and not self.prev_dpad_up:
                self.dispatcher.navigate_selection(-1, app=self)
            elif dpad_down and not self.prev_dpad_down:
                self.dispatcher.navigate_selection(1, app=self)

        # Arm trigger only after seeing an explicit release (release guard)
        if not btn_b:
            self.release_guarded = True

        # Rising edge trigger with release guard, debounce cooldown, and IDLE state check
        if self.release_guarded and self.state == "IDLE":
            if btn_b and not self.prev_btn_b and (now - self.last_trigger_time > self.debounce_sec):
                logger.info("🔘 Joy-Con Button B pressed! Triggering Push-to-Talk...")
                self.last_trigger_time = now
                self.release_guarded = False  # Require release after this press
                self.start_listen_event.set()

        self.prev_btn_b = btn_b
        self.prev_btn_a = btn_a
        self.prev_dpad_up = dpad_up
        self.prev_dpad_down = dpad_down

    def _zmq_listener_loop(self) -> None:
        """Background listener draining Joy-Con ZMQ state."""
        while not self.stop_event.is_set():
            try:
                msg = self.sub_socket.recv_json(flags=zmq.NOBLOCK)
                if "endpoint" in msg and msg["endpoint"] == "/joycon/state":
                    self._process_joycon_report(msg["payload"] if "payload" in msg else {})
            except zmq.Again:
                time.sleep(0.01)
            except Exception as e:
                if not self.stop_event.is_set():
                    logger.debug("ZMQ read error: %s", e)
                    time.sleep(0.05)

    def _execute_voice_turn(self) -> None:
        """Executes a single push-to-talk speech capture and intent handling turn."""
        max_retries = int(self.config["execution"]["max_retries"])
        settle_delay = float(self.config["vad"]["settle_delay_sec"])

        attempt = 0
        turn_success = False

        while attempt <= max_retries and not self.stop_event.is_set() and not self.abort_listen_event.is_set():
            self._play_chime("wake")
            time.sleep(settle_delay)

            self.state = "LISTENING"
            self.action_taken = str(self.config["feedback"]["listening_action"])

            stream_resp = None
            stream_timeout = float(self.config["vad"]["audio_stream_connect_timeout_sec"])
            try:
                stream_resp = self.audio_client.connect_stream(timeout_sec=stream_timeout)
            except Exception as conn_err:
                logger.error("Failed to connect to audio stream: %s", conn_err)
                self.error = str(conn_err)

            if stream_resp is None:
                attempt += 1
                continue

            session = self.vosk_client.create_session()
            captured = False
            try:
                session.start()
                captured = self.vad.capture_utterance(
                    stream_resp=stream_resp,
                    on_chunk=session.send_chunk,
                    on_speech_start=lambda: setattr(self, "state", "CAPTURING"),
                    stop_event=self.stop_event,
                    abort_event=self.abort_listen_event,
                )
            except Exception as cap_err:
                logger.error("Capture streaming error: %s", cap_err)
            finally:
                self.audio_client.close_stream(stream_resp)

            if self.stop_event.is_set() or self.abort_listen_event.is_set():
                session.finish()
                break

            if captured:
                self.state = "PROCESSING"
                self._play_chime("commit")
                drain_sec = float(self.config["asr"]["drain_timeout_sec"])
                transcript = session.finish(drain_timeout_sec=drain_sec)

                if transcript:
                    self.transcript = transcript
                    logger.info("Finalized transcript: '%s'", transcript)
                    intent = parse_intent(transcript)
                    logger.info("Parsed intent: %s", intent)

                    handled = self.dispatcher.dispatch(intent, app=self)
                    if handled:
                        turn_success = True
                        break
                    else:
                        logger.warning("Intent could not be handled (attempt %d/%d)", attempt + 1, max_retries + 1)
                        attempt += 1
                else:
                    logger.warning("Empty transcript returned from Vosk (attempt %d/%d)", attempt + 1, max_retries + 1)
                    attempt += 1
            else:
                logger.info("No speech detected by VAD (attempt %d/%d)", attempt + 1, max_retries + 1)
                session.finish()
                attempt += 1

        if not turn_success and not self.stop_event.is_set() and not self.abort_listen_event.is_set():
            logger.info("Voice turn unhandled or timed out.")
            self._play_chime("error")
            self.action_taken = str(self.config["feedback"]["unrecognized_prompt"])
        elif turn_success:
            if self.state not in ("SELECTING", "SEARCHING", "ANALYZING"):
                idle_prompt = str(self.config["feedback"]["idle_action"])
                self.action_taken = f"{self.action_taken}. {idle_prompt}"

        if self.state not in ("SELECTING", "SEARCHING", "ANALYZING"):
            self.state = "IDLE"
        self.abort_listen_event.clear()
        self.start_listen_event.clear()

    def run(self) -> None:
        self.running = True
        logger.info("🎧 ListenerApp started! Initializing services...")

        # Request initial lock
        self.request_lock()
        self.last_lock_refresh = time.time()

        # Start ZMQ subscriber background thread
        zmq_thread = threading.Thread(target=self._zmq_listener_loop, daemon=True)
        zmq_thread.start()

        # Verify Vosk health
        if not self.vosk_client.verify_health():
            logger.warning("Vosk server not ready on ws://127.0.0.1:2700, continuing in standby...")
        else:
            logger.info("Vosk ASR server healthy and ready.")

        logger.info("Awaiting Button B single tap to start Push-to-Talk speech capture...")

        while not self.stop_event.is_set():
            now = time.time()
            if now - self.last_lock_refresh >= self.lock_refresh_interval_sec:
                self.request_lock()
                self.last_lock_refresh = now

            if self.start_listen_event.is_set():
                self.start_listen_event.clear()
                self._execute_voice_turn()

            time.sleep(0.02)

        self.shutdown()

    def stop(self) -> None:
        logger.info("Stopping ListenerApp...")
        self.stop_event.set()
        self.abort_listen_event.set()

    def shutdown(self) -> None:
        self.stop()
        self.release_lock()
        try:
            self.sub_socket.close()
            self.zmq_context.term()
        except Exception as e:
            logger.debug("Error during zmq teardown: %s", e)
        logger.info("ListenerApp shutdown complete.")


if __name__ == "__main__":
    app = ListenerApp()

    def sig_handler(sig, frame):
        logger.info("Caught signal %s. Shutting down cleanly...", sig)
        app.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    try:
        app.run()
    except KeyboardInterrupt:
        app.shutdown()
