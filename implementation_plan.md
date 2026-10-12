# Refactored Rover Missing Subsystem Restoration Plan

## 1. Consolidate the Daemon (Hardware Lock)
- **Action**: Merge `i:\refactored_rover\pi4b\daemon\drivetrain_backend.py` and `servo_backend.py` into a unified `backend.py`.
- **Reason**: The Single Hardware Lock rule dictates that only one file holds `/dev/ttyACM0` and runs the deterministic 50 Hz loop.
- **Architectural Update**: Ensure `power_manager.py` and `network_resolver.py` are properly decoupled and documented in `architecture.md`.

## 2. Port Media & Audio Engine (45KB+)
- **Action**: Port the deleted audio logic from `i:\aux_servo_interface\pi4b\` (`audio_resolver.py`, `audio_tap_detector.py`, `beat_bandit_audio.py`, `beat_studio.py`) into `i:\refactored_rover`.
- **Restructuring**:
  - Implement `pi4b/media/audio_player.py` and `pi4b/media/audio_capture.py` as pure hardware interfaces without application logic.
  - Refactor `beat_bandit_audio.py` and `beat_studio.py` into isolated application scripts under `pi4b/apps/beat_bandit/` that ingest inputs and send dispatch commands to the daemon strictly via network requests (ZMQ/REST).

## 3. Port Motion Subsystem (70KB+)
- **Action**: Port `choreography_compiler.py` and `choreography_player.py` from `i:\aux_servo_interface\pi4b\` to `i:\refactored_rover\pi4b\motion\compiler.py` and `player.py`.
- **Restructuring**: Rewrite `player.py` to decouple it from direct hardware imports. It must calculate goals and send REST/ZMQ trajectories to the 50 Hz loop in `backend.py`.

## 4. Implement Missing Tests
- **Action**: Actually write the tests that were fabricated in `architecture.md`.
  - `tests/test_joycon_modes.py`: Verify HID parsing (Standard Full Mode `0x30` vs Simple HID Mode `0x3F`) and time-based debouncing.
  - `tests/test_audio_isolation.py`: Verify mutual exclusion in the A/V stack lock logic.

## 5. Address Hardware Constraints (Rules 1 & 3)
- Ensure all logic uses strict bracket indexing (`config["key"]`) instead of `.get()`.
- Ensure poses/limits are dynamically resolved from `config/*.json` (no hardcoded 2048 ticks).
- Implement dynamic zero-angle calibration in Joy-Con logic (e.g. via the `-` button).
