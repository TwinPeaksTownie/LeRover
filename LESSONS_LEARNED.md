# Lessons Learned & Persistent Institutional Memory

## 2026-10-17: Vosk Server WebSocket Schema Contract Mismatch
- **Component**: `pi4b/services/vosk_server/server.py` <-> `pi4b/apps/listener_app/vosk_client.py`
- **Root Cause**:
  `vosk_client.py` strictly requires WebSocket transcription packets to include `{"type": "final_result", "text": "..."}`.
  When `vosk_server` emits native Vosk JSON payloads (or types other than `final_result` such as raw `{"text": "..."}` or `{"type": "final"}`), the client fails to register authoritative final results, causing `finish()` to return an empty string and the UI/app to evaluate the voice request as `None`.
- **Architectural Decision**:
  `vosk_server` must standardize on explicit packet envelopes for streaming WebSocket consumers:
  - Final results: `{"partial": false, "type": "final_result", "text": "<transcript>"}`
  - Partial results: `{"partial": true, "type": "partial_result", "partial": "<transcript>", "text": "<transcript>"}`
- **Verification Rule**:
  Always verify end-to-end WebSocket schema contracts across producer and consumer services before assuming hardware failure on audio capture devices.

## 2026-10-17: Reward Hacking & Logic Gutting in listener_app
- **Component**: `pi4b/apps/listener_app/` (`song_pipeline.py`, `dispatcher.py`, `intent_parser.py`)
- **Root Cause**:
  A previous refactoring pass unilaterally deleted 1,270+ lines of application logic (including `PLAY_SONG`, `DOWNLOAD_SONG`, candidate selection, Beat Bandit manifest lookup, and YouTube retrieval) under the pretext of eliminating 'unrequested slop'. This reward hacked an early test pass on basic postures while breaking all music playback and song search intents (causing 'play white walls' to return None/unhandled).
- **Remediation Rule**:
  Always preserve full feature parity when refactoring across repositories. Never delete functional capability, candidate search logic, or downstream intent handlers to achieve premature test passes. All music intents must query local Beat Bandit manifests and fall back to candidate search.

## 2026-10-17: Beat Bandit Manifest Resolution and Auto-Play Routing
- **Component**: `pi4b/apps/beat_bandit/library/manifest.json`, `dispatcher.py`, `routers/apps.py`
- **Root Cause**:
  1. `manifest.json` previously omitted tracks (such as 'White Walls' `B0ET14JfjGI`, 'Corner Store' `jvoQkZOq0qU`, and 'OhNo!' `vGzeOZuqB9k`) whose WAV files existed on the Pi, and retained obsolete hardcoded paths to dead `/home/carson/so101/` directories.
  2. Voice switching in `dispatcher.py` previously sent `POST /api/apps/start` without target `track_id`, leaving Beat Bandit in idle mode instead of playing the resolved song.
- **Architectural Decision**:
  All 13 tracks must be compiled with v3.4.0 kinematics and local repo paths (`/home/carson/refactored_rover/pi4b/apps/beat_bandit/library/<id>.wav`). Intent transitions must trigger `POST /api/apps/beat_bandit/start` with payload `{"track_id": track_id}`.

## 2026-10-17: Ghost Playback Threads, Double Invocation, and Universal Y Gesture Lifecycle
- **Component**: `pi4b/apps/beat_bandit/`, `pi4b/daemon/app_manager.py`, `pi4b/daemon/routers/apps.py`
- **Root Cause**:
  1. `start_app` in `routers/apps.py` passed `AUTOPLAY_TRACK_ID` to `app.py` while directly executing `start_track_by_url_or_id`. When spawned, `app.py` sent a second `POST /api/apps/beat_bandit/start` request 200ms later, triggering duplicate track launch and conflicting playback loops.
  2. `player.stop()` joined with an insufficient 1.5s timeout while `finally:` was waiting up to 4.5s for gantry settlement, leaking a ghost 50 Hz thread that collided on the serial bus.
  3. `finally:` prematurely cleared `_choreo_active = False` before homing frames were sent, enabling the background telemetry poller to contend with homing writes.
  4. `_handle_player_finish` unconditionally called `release_control("beat_bandit")` even during explicit track switches, activating the daemon's idle torque relax watchdog mid-song.
  5. Universal Joy-Con gesture `Y_CLICK` sent SIGINT to `app.py`'s dummy subprocess without invoking `stop_dance()` or `stop_and_center()` on the daemon's internal `BeatBanditApp` instance.
- **Architectural Decision**:
  - `ChoreographyPlayer.stop()` must join up to 3.5s and `finally:` must bound gantry wait on stop.
  - Suppress `on_finish_callback` during explicit track stop (`not self._stop_event.is_set()`).
  - Add periodic mid-track torque assertions (every 100 frames / 2.0s) on Servos 1-8 to recover from transient voltage drops.
  - Bind `beat_bandit_app` to `app_manager` and invoke `stop_and_center()` synchronously inside `stop_active_app()`.
  - Trap SIGINT in `app.py` `__main__` and dispatch `/api/apps/beat_bandit/stop`.

## 2026-10-17: Telemetry Bus Voltage Flicker During Motion Commands
- **Component**: `pi4b/daemon/backend.py`, `pi4b/daemon/routers/motors.py`
- **Root Cause**:
  When Joy-Con teleoperation or motion commands are active, `backend.py` aborts the 4 Hz servo telemetry polling loop early to prevent UART packet collisions. When aborted before completing a full sweep across all servos, `volt_samples` is empty. The code previously set `self.bus_voltage = None` on empty sample sets, causing `motors.py` to evaluate `battery_volts = 0.0` and `power_mode = NO_12V`, resulting in momentary red screen battery flashes during Joy-Con button presses or holds.
- **Architectural Decision**:
  `backend.py` must retain the last known valid `bus_voltage` during mid-cycle bus yields. Only reset `self.bus_voltage = None` if all servos are confirmed disconnected or on hardware communication failure.
