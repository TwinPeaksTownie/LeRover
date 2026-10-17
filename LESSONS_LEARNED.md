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


