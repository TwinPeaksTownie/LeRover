#!/usr/bin/env python3
"""
Overlander 4 Rover - Scene Manager Client Application (scene_client_app).
Connects the Rover ('rover') to the Scene Manager Orchestrator Hub via WebSocket,
stages incoming dialogue/SFX turns, executes synchronized Bowser/Piranha/Mario
audio and 6-DOF arm expressions under AppManager lock control, and reports real-time
telemetry to the Rover Touchscreen UI.
"""

import asyncio
import json
import logging
import os
import signal
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("scene_client_app")

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")


def load_app_config() -> Dict[str, Any]:
    if not os.path.isfile(CONFIG_PATH):
        raise FileNotFoundError(f"Missing required configuration file: {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


@dataclass
class StagedSceneTurn:
    turn: int
    text: str
    mood: str
    sound_event: str
    wav_path: str
    duration_sec: float
    motion_payload: Optional[Dict[str, Any]]
    played: bool = False


class RoverSceneClientApp:
    """Daemon-compliant Scene Manager WebSocket client for Overlander 4 Rover."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        self.app_name = str(cfg["name"])
        self.startup_pose = str(cfg["startup_pose"])
        self.default_mood = str(cfg["default_mood"])

        hub_cfg = cfg["hub"]
        self.ws_url = str(hub_cfg["ws_url"])
        self.speaker_identity = str(hub_cfg["speaker_identity"])
        self.reconnect_delay_sec = float(hub_cfg["reconnect_delay_sec"])
        self.ping_interval_sec = float(hub_cfg["ping_interval_sec"])
        self.ping_timeout_sec = float(hub_cfg["ping_timeout_sec"])
        self.post_turn_pad_sec = float(hub_cfg["post_turn_pad_sec"])

        daemon_cfg = cfg["daemon"]
        self.api_base = str(daemon_cfg["api_base"])
        self.http_timeout_sec = float(daemon_cfg["http_timeout_sec"])
        self.telemetry_push_interval_sec = float(daemon_cfg["telemetry_push_interval_sec"])

        interlock_cfg = cfg["interlock"]
        self.lock_priority = int(interlock_cfg["lock_priority"])
        self.lock_http_timeout_sec = float(interlock_cfg["lock_http_timeout_sec"])
        self.lock_refresh_interval_sec = float(interlock_cfg["lock_refresh_interval_sec"])

        self.chimes = cfg["chimes"]
        self.mood_sound_pools: Dict[str, List[Dict[str, Any]]] = cfg["mood_sound_pools"]
        self.mood_motions: Dict[str, Dict[str, Any]] = cfg["mood_motions"]
        self.mood_pool_cursors: Dict[str, int] = {m: 0 for m in self.mood_sound_pools}

        self.websocket: Optional[Any] = None
        self.ws_connected: bool = False
        self.dialogue_queue: Dict[int, StagedSceneTurn] = {}
        self.current_turn_to_play: int = 1
        self.play_next_turn_event = asyncio.Event()
        self.stop_playback = asyncio.Event()
        self.shutdown_event = asyncio.Event()
        self.playback_lock = asyncio.Lock()

        # Live telemetry state for Touchscreen UI
        self.state: str = "CONNECTING"
        self.last_turn_id: int = 0
        self.last_mood: str = self.default_mood
        self.last_sound_event: str = "(none)"
        self.last_gesture_label: str = "STAND READY"
        self.last_text: str = "Waiting for Scene Manager Hub..."
        self.turns_completed: int = 0
        self.reset_count: int = 0
        self.last_error: str = ""

    # =========================================================================
    # DAEMON HTTP HELPERS
    # =========================================================================

    def _post_daemon_sync(self, path: str, payload: Dict[str, Any], timeout: float) -> Optional[Dict[str, Any]]:
        url = f"{self.api_base}{path}"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                if raw:
                    return json.loads(raw)
                return {}
        except Exception as e:
            logger.warning("Daemon POST %s failed: %s", path, e)
            return None

    async def _post_daemon(self, path: str, payload: Dict[str, Any], timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
        t = timeout if timeout is not None else self.http_timeout_sec
        return await asyncio.to_thread(self._post_daemon_sync, path, payload, t)

    def acquire_lock_sync(self) -> bool:
        res = self._post_daemon_sync(
            "/apps/lock",
            {"app_name": self.app_name, "priority": self.lock_priority},
            self.lock_http_timeout_sec
        )
        if res is not None and "granted" in res:
            return bool(res["granted"])
        return False

    def release_lock_sync(self) -> None:
        self._post_daemon_sync(
            "/apps/release",
            {"app_name": self.app_name, "priority": 0},
            self.lock_http_timeout_sec
        )

    def stop_audio_and_drive_sync(self) -> None:
        self._post_daemon_sync(
            "/play_sound",
            {"action": "stop"},
            self.lock_http_timeout_sec
        )
        self._post_daemon_sync(
            "/motor/drive",
            {"app_name": self.app_name, "x": 0.0, "y": 0.0},
            self.lock_http_timeout_sec
        )

    # =========================================================================
    # SOUND & MOTION SELECTION / EXECUTION
    # =========================================================================

    def _resolve_mood_key(self, raw_mood: str) -> str:
        cleaned = raw_mood.strip().lower()
        if cleaned in self.mood_sound_pools:
            return cleaned
        return self.default_mood

    def _select_sound_for_mood(self, mood_key: str) -> Dict[str, Any]:
        pool = self.mood_sound_pools[mood_key]
        idx = self.mood_pool_cursors[mood_key] % len(pool)
        self.mood_pool_cursors[mood_key] = idx + 1
        return pool[idx]

    async def execute_turn(self, entry: StagedSceneTurn) -> None:
        mood_key = self._resolve_mood_key(entry.mood)
        sound_event = entry.sound_event
        wav_path = entry.wav_path
        duration_sec = entry.duration_sec

        if not sound_event and not wav_path:
            chosen = self._select_sound_for_mood(mood_key)
            sound_event = str(chosen["event"])
            if duration_sec <= 0.0:
                duration_sec = float(chosen["duration_sec"])

        if duration_sec <= 0.0:
            duration_sec = 1.5

        motion_def = self.mood_motions[mood_key] if mood_key in self.mood_motions else self.mood_motions[self.default_mood]
        gesture_label = str(motion_def["label"])

        self.state = "PLAYING"
        self.last_turn_id = entry.turn
        self.last_mood = mood_key
        self.last_sound_event = sound_event if sound_event else os.path.basename(wav_path)
        self.last_gesture_label = gesture_label
        if entry.text:
            self.last_text = entry.text
        await self.push_telemetry()

        # 1. Trigger audio playback via Daemon (skip when sound_event is 'none')
        if sound_event.lower() != "none" or wav_path:
            sound_payload = {
                "event": sound_event,
                "wav_path": wav_path,
                "stop_previous": True,
                "delay_sec": 0.0,
                "blocking": False
            }
            await self._post_daemon("/play_sound", sound_payload)
        logger.info(
            "Executing turn %d: mood=%s, sound=%s, gesture=%s, duration=%.2fs",
            entry.turn,
            mood_key,
            self.last_sound_event,
            gesture_label,
            duration_sec
        )

        # 2. Execute stateful SceneMotionController command or custom motion_payload
        start_time = time.monotonic()
        if entry.motion_payload is not None and isinstance(entry.motion_payload, dict):
            mp = entry.motion_payload
            mp_tool = str(mp["tool"]) if "tool" in mp and mp["tool"] else ""
            if mp_tool == "rover_stance" and "stance" in mp:
                await self._post_daemon(
                    "/apps/scene_client/stance",
                    {
                        "app_name": self.app_name,
                        "stance": str(mp["stance"]),
                        "duration": float(mp["duration"]) if "duration" in mp and mp["duration"] else None,
                    }
                )
            elif mp_tool == "rover_gesture" and "gesture" in mp:
                await self._post_daemon(
                    "/apps/scene_client/gesture",
                    {
                        "app_name": self.app_name,
                        "gesture": str(mp["gesture"]),
                        "duration_sec": duration_sec,
                        "repeat_to_fill": True,
                        "return_to_stance": True,
                    }
                )
            elif mp_tool == "rover_breathing" and "enabled" in mp:
                await self._post_daemon(
                    "/apps/scene_client/breathing",
                    {
                        "app_name": self.app_name,
                        "enabled": bool(mp["enabled"]),
                    }
                )
            elif mp_tool == "rover_aux":
                await self._post_daemon(
                    "/apps/scene_client/aux",
                    {
                        "app_name": self.app_name,
                        "pedestal_pct": float(mp["pedestal_pct"]) if "pedestal_pct" in mp and mp["pedestal_pct"] is not None else None,
                        "gantry_pct": float(mp["gantry_pct"]) if "gantry_pct" in mp and mp["gantry_pct"] is not None else None,
                        "duration": float(mp["duration"]) if "duration" in mp and mp["duration"] else None,
                    }
                )
            elif mp_tool == "rover_drive_nudge":
                await self._post_daemon(
                    "/apps/scene_client/drive_nudge",
                    {
                        "app_name": self.app_name,
                        "x": float(mp["x"]) if "x" in mp else 0.0,
                        "y": float(mp["y"]) if "y" in mp else 0.0,
                        "duration_sec": float(mp["duration_sec"]) if "duration_sec" in mp else duration_sec,
                        "speed_pct": int(mp["speed_pct"]) if "speed_pct" in mp and mp["speed_pct"] is not None else None,
                    }
                )
            elif mp_tool == "rover_tracking" and "mode" in mp:
                await self._post_daemon(
                    "/apps/scene_client/tracking",
                    {
                        "app_name": self.app_name,
                        "mode": str(mp["mode"]),
                    }
                )
            elif "targets" in mp:
                move_dur = float(mp["duration"]) if "duration" in mp else 0.6
                await self._post_daemon(
                    "/motor/multi_servo",
                    {
                        "app_name": self.app_name,
                        "targets": mp["targets"],
                        "duration": move_dur
                    }
                )
            if "x" in mp and "y" in mp and mp_tool != "rover_drive_nudge":
                await self._post_daemon(
                    "/motor/drive",
                    {
                        "app_name": self.app_name,
                        "x": float(mp["x"]),
                        "y": float(mp["y"])
                    }
                )
        else:
            res = await self._post_daemon(
                "/apps/scene_client/gesture",
                {
                    "app_name": self.app_name,
                    "gesture": mood_key,
                    "duration_sec": duration_sec,
                    "repeat_to_fill": True,
                    "return_to_stance": True,
                }
            )
            if res is None:
                steps = motion_def["steps"]
                for step_spec in steps:
                    if self.stop_playback.is_set() or self.shutdown_event.is_set():
                        break
                    step_dur = float(step_spec["duration"])
                    await self._post_daemon(
                        "/motor/multi_servo",
                        {
                            "app_name": self.app_name,
                            "targets": step_spec["targets"],
                            "duration": step_dur
                        }
                    )
                    await self._interruptible_sleep(step_dur)

        # 3. Wait any remaining audio duration window unless interrupted
        elapsed = time.monotonic() - start_time
        remaining = (duration_sec + self.post_turn_pad_sec) - elapsed
        if remaining > 0.0 and not self.stop_playback.is_set() and not self.shutdown_event.is_set():
            await self._interruptible_sleep(remaining)

        # Ensure drivetrain is zeroed if drive was used
        if entry.motion_payload is not None and isinstance(entry.motion_payload, dict):
            if "x" in entry.motion_payload or "y" in entry.motion_payload:
                await self._post_daemon(
                    "/motor/drive",
                    {"app_name": self.app_name, "x": 0.0, "y": 0.0}
                )

    async def _interruptible_sleep(self, total_sec: float) -> None:
        end_t = time.monotonic() + total_sec
        while time.monotonic() < end_t:
            if self.stop_playback.is_set() or self.shutdown_event.is_set():
                return
            step = min(0.05, end_t - time.monotonic())
            if step > 0.0:
                await asyncio.sleep(step)

    # =========================================================================
    # TURN QUEUE & CONVERSATION RESET
    # =========================================================================

    def stage_dialogue(self, data: Dict[str, Any]) -> None:
        if "speaker" in data and str(data["speaker"]) != self.speaker_identity:
            return

        turn_num = int(data["turn"]) if "turn" in data else (int(data["turn_id"]) if "turn_id" in data else 1)
        text = str(data["text"]) if "text" in data and data["text"] is not None else ""
        is_first = bool(data["is_first"]) if "is_first" in data else False

        raw_mood = self.default_mood
        if "mood" in data and data["mood"] is not None:
            raw_mood = str(data["mood"])
        elif "emotion" in data and data["emotion"] is not None:
            raw_mood = str(data["emotion"])

        sound_event = str(data["sound_event"]) if "sound_event" in data and data["sound_event"] is not None else ""
        wav_path = str(data["wav_path"]) if "wav_path" in data and data["wav_path"] is not None else ""
        duration_sec = float(data["duration_sec"]) if "duration_sec" in data and data["duration_sec"] is not None else 0.0
        motion_payload = data["motion_payload"] if "motion_payload" in data else None

        if not self.dialogue_queue:
            self.current_turn_to_play = turn_num

        entry = StagedSceneTurn(
            turn=turn_num,
            text=text,
            mood=raw_mood,
            sound_event=sound_event,
            wav_path=wav_path,
            duration_sec=duration_sec,
            motion_payload=motion_payload
        )
        self.dialogue_queue[turn_num] = entry
        if self.state != "PLAYING":
            self.state = "STAGED"
        if text:
            self.last_text = f"[Staged Turn {turn_num}] {text}"
        logger.info("Staged turn %d for '%s' (mood=%s, is_first=%s)", turn_num, self.speaker_identity, raw_mood, is_first)

        if is_first or turn_num == self.current_turn_to_play:
            self.play_next_turn_event.set()

    async def handle_conversation_reset(self) -> None:
        logger.info("Executing conversation_reset (Stop & Pivot) on '%s'", self.speaker_identity)
        self.stop_playback.set()
        self.dialogue_queue.clear()
        self.current_turn_to_play = 1
        self.play_next_turn_event.clear()
        self.reset_count += 1
        self.state = "RESET"
        self.last_text = "Conversation Reset (Stop & Pivot)"

        await self._post_daemon("/play_sound", {"action": "stop"})
        await self._post_daemon("/motor/drive", {"app_name": self.app_name, "x": 0.0, "y": 0.0})
        await self.push_telemetry()

    async def send_completion_signal(self, turn: int) -> None:
        if self.websocket is not None and self.ws_connected:
            payload = {
                "type": "playback_complete",
                "from_device": self.speaker_identity,
                "speaker": self.speaker_identity,
                "turn": turn
            }
            try:
                await self.websocket.send(json.dumps(payload))
                logger.info("Sent playback_complete for turn %d from '%s'", turn, self.speaker_identity)
            except Exception as e:
                logger.error("Failed to send playback_complete for turn %d: %s", turn, e)

    # =========================================================================
    # ASYNC WORKERS: PLAYBACK, WEBSOCKET, LOCK & TELEMETRY
    # =========================================================================

    async def playback_worker(self) -> None:
        logger.info("Scene Playback Worker started for '%s'", self.speaker_identity)
        while not self.shutdown_event.is_set():
            await self.play_next_turn_event.wait()
            self.play_next_turn_event.clear()
            if self.shutdown_event.is_set():
                break

            async with self.playback_lock:
                if self.current_turn_to_play not in self.dialogue_queue:
                    continue

                entry = self.dialogue_queue[self.current_turn_to_play]
                if entry.played:
                    continue

                self.stop_playback.clear()
                await self.execute_turn(entry)

                if not self.stop_playback.is_set() and not self.shutdown_event.is_set():
                    entry.played = True
                    self.turns_completed += 1
                    await self.send_completion_signal(entry.turn)
                    del self.dialogue_queue[entry.turn]
                    self.state = "STAGED" if len(self.dialogue_queue) > 0 else ("READY" if self.ws_connected else "CONNECTING")
                    await self.push_telemetry()

    async def execute_local_test_reaction(self, req_data: Dict[str, Any]) -> None:
        mood = str(req_data["mood"]) if "mood" in req_data and req_data["mood"] is not None else self.default_mood
        sound_event = str(req_data["sound_event"]) if "sound_event" in req_data and req_data["sound_event"] is not None else ""
        label = str(req_data["label"]) if "label" in req_data and req_data["label"] is not None else f"Touchscreen Test ({mood.upper()})"

        async with self.playback_lock:
            self.stop_playback.clear()
            test_turn = StagedSceneTurn(
                turn=self.last_turn_id + 1,
                text=label,
                mood=mood,
                sound_event=sound_event,
                wav_path="",
                duration_sec=0.0,
                motion_payload=None
            )
            await self.execute_turn(test_turn)
            self.turns_completed += 1
            self.state = "READY" if self.ws_connected else "CONNECTING"
            await self.push_telemetry()

    async def push_telemetry(self) -> Optional[Dict[str, Any]]:
        payload = {
            "running": not self.shutdown_event.is_set(),
            "ws_connected": self.ws_connected,
            "ws_url": self.ws_url,
            "speaker": self.speaker_identity,
            "state": self.state,
            "staged_count": len(self.dialogue_queue),
            "current_turn_to_play": self.current_turn_to_play,
            "last_turn_id": self.last_turn_id,
            "last_mood": self.last_mood,
            "last_sound_event": self.last_sound_event,
            "last_gesture_label": self.last_gesture_label,
            "last_text": self.last_text,
            "turns_completed": self.turns_completed,
            "reset_count": self.reset_count,
            "last_error": self.last_error,
            "timestamp": time.time()
        }
        return await self._post_daemon("/apps/scene_client/telemetry", payload, timeout=1.0)

    async def lock_and_telemetry_worker(self) -> None:
        last_lock_time = 0.0
        while not self.shutdown_event.is_set():
            now = time.monotonic()
            if (now - last_lock_time) >= self.lock_refresh_interval_sec:
                await self._post_daemon(
                    "/apps/lock",
                    {"app_name": self.app_name, "priority": self.lock_priority},
                    timeout=self.lock_http_timeout_sec
                )
                last_lock_time = now

            resp = await self.push_telemetry()
            if resp is not None and "pending_test_reaction" in resp and resp["pending_test_reaction"] is not None:
                reaction = resp["pending_test_reaction"]
                if isinstance(reaction, dict):
                    asyncio.create_task(self.execute_local_test_reaction(reaction))

            await asyncio.sleep(self.telemetry_push_interval_sec)

    async def websocket_worker(self) -> None:
        while not self.shutdown_event.is_set():
            try:
                self.state = "CONNECTING"
                await self.push_telemetry()
                logger.info("Connecting to Scene Manager Hub at %s as '%s'...", self.ws_url, self.speaker_identity)

                async with websockets.connect(
                    self.ws_url,
                    ping_interval=self.ping_interval_sec,
                    ping_timeout=self.ping_timeout_sec
                ) as ws:
                    self.websocket = ws
                    self.ws_connected = True
                    self.last_error = ""
                    self.state = "READY"
                    self.last_text = "Connected to Scene Manager Hub — awaiting scene turns"

                    await ws.send(json.dumps({
                        "type": "device_registration",
                        "speaker": self.speaker_identity
                    }))
                    logger.info("Registered '%s' with Scene Manager Hub at %s", self.speaker_identity, self.ws_url)
                    await self._post_daemon(
                        "/play_sound",
                        {
                            "event": str(self.chimes["connect"]),
                            "wav_path": "",
                            "stop_previous": False,
                            "delay_sec": 0.0,
                            "blocking": False
                        }
                    )
                    await self.push_telemetry()

                    async for raw_message in ws:
                        if self.shutdown_event.is_set():
                            break
                        data = json.loads(raw_message)
                        if "type" not in data:
                            continue
                        msg_type = str(data["type"])

                        if msg_type == "dialogue":
                            self.stage_dialogue(data)
                            await self.push_telemetry()

                        elif msg_type in ("play_signal", "play"):
                            if "turn" in data and data["turn"] is not None:
                                self.current_turn_to_play = int(data["turn"])
                            elif "turn_id" in data and data["turn_id"] is not None:
                                self.current_turn_to_play = int(data["turn_id"])
                            self.play_next_turn_event.set()

                        elif msg_type == "playback_complete":
                            if "turn" in data and data["turn"] is not None:
                                completed_turn = int(data["turn"])
                                self.current_turn_to_play = completed_turn + 1
                                self.play_next_turn_event.set()

                        elif msg_type == "conversation_reset":
                            await self.handle_conversation_reset()

            except asyncio.CancelledError:
                logger.info("WebSocket worker cancelled during shutdown.")
                break
            except Exception as e:
                self.ws_connected = False
                self.websocket = None
                self.state = "RECONNECTING"
                self.last_error = str(e)
                logger.warning("Hub WebSocket disconnected (%s). Retrying in %.1fs...", e, self.reconnect_delay_sec)
                await self.push_telemetry()
                await self._interruptible_sleep(self.reconnect_delay_sec)

        self.ws_connected = False
        self.websocket = None

    async def run(self) -> None:
        granted = self.acquire_lock_sync()
        logger.info("Acquired daemon hardware lock for '%s': %s", self.app_name, granted)

        workers = [
            asyncio.create_task(self.websocket_worker()),
            asyncio.create_task(self.playback_worker()),
            asyncio.create_task(self.lock_and_telemetry_worker())
        ]
        try:
            await self.shutdown_event.wait()
        finally:
            self.stop_playback.set()
            for w in workers:
                w.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            self.ws_connected = False
            self.state = "IDLE"
            await self.push_telemetry()
            self.stop_audio_and_drive_sync()
            self.release_lock_sync()
            logger.info("Scene Manager Client App ('%s') shut down cleanly.", self.app_name)


def main() -> None:
    cfg = load_app_config()
    app = RoverSceneClientApp(cfg)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %d, initiating clean shutdown...", signum)
        loop.call_soon_threadsafe(app.shutdown_event.set)
        loop.call_soon_threadsafe(app.play_next_turn_event.set)

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        loop.run_until_complete(app.run())
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received, exiting.")
    finally:
        loop.close()


if __name__ == "__main__":
    main()
